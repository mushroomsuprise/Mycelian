# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""The event bus: one place every inbound :class:`~modules.events.model.Event` goes through.

:meth:`EventBus.publish` drops duplicates (same platform and platform id), then hands the
event to each sink in stage order on the caller's thread. Every sink that exists today is
already thread-safe and quick (they queue), so there is no extra queue here and the order
Mycelian has always used is kept: moderation gate, overlay, alerts, statistics, chatbot,
connectors. A failing sink is logged and never stops the others.

:meth:`EventBus.publish_async` is the same, but awaits a per-platform hook just before the
connector stage (Twitch waits for queued chatbot replies, so connectors still run after
them).
"""

from __future__ import annotations

import collections
import dataclasses
import logging
import time
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable, Dict, List, Optional

from ..hub_safe_lock import HubSafeLock
from .model import Event

logger = logging.getLogger(__name__)

STAGE_GATE = 0
STAGE_OVERLAY = 10
STAGE_ALERT = 20
STAGE_STATS = 30
STAGE_CHATBOT = 40
STAGE_CONNECTOR = 50


# Where a message from the other channel of a Twitch shared chat still goes. It is on screen, but it
# isn't this channel's: it never counts, runs a command, enters a giveaway or fires a connector.
SHARED_CHAT_SINKS = frozenset({"gate", "overlay_chat", "socket", "alert"})


class Sink:
    """One destination for events. Subclasses set ``name`` and ``stage`` and implement deliver.

    During the migration a sink takes an event when the producer put a payload under the
    sink's name (``accepts``), and :meth:`deliver` gets its own shallow copy of that payload.
    """

    name: str = ""
    stage: int = STAGE_CONNECTOR

    def accepts(self, ev: Event) -> bool:
        return self.name in ev.payloads

    def receives_blocked(self, ev: Event) -> bool:
        """Whether this sink still runs for an event the moderation gate blocked."""
        return False

    def deliver(self, ev: Event, payload: Any) -> None:  # pragma: no cover - interface
        raise NotImplementedError


@dataclass
class DispatchReport:
    event_id: str
    duplicate: bool = False
    blocked: bool = False
    delivered: List[str] = field(default_factory=list)
    failed: List[str] = field(default_factory=list)
    skipped: List[str] = field(default_factory=list)


class Deduper:
    """Remembers recent dedup keys (LRU with a time limit). Thread-safe."""

    def __init__(self, max_keys: int = 2000, ttl_seconds: float = 1800.0,
                 clock: Callable[[], float] = time.monotonic) -> None:
        self.max_keys = max_keys
        self.ttl = ttl_seconds
        self._clock = clock
        self._seen: "collections.OrderedDict[str, float]" = collections.OrderedDict()
        self._lock = HubSafeLock()

    def first_time(self, key: str) -> bool:
        """True the first time *key* is seen (within the time limit). Empty keys always pass."""
        if not key:
            return True
        now = self._clock()
        with self._lock:
            seen_at = self._seen.get(key)
            if seen_at is not None and now - seen_at < self.ttl:
                self._seen.move_to_end(key)
                return False
            self._seen[key] = now
            self._seen.move_to_end(key)
            while len(self._seen) > self.max_keys:
                self._seen.popitem(last=False)
            while self._seen:
                oldest_key, oldest_at = next(iter(self._seen.items()))
                if now - oldest_at < self.ttl:
                    break
                self._seen.popitem(last=False)
            return True

    def forget(self, key: str) -> None:
        with self._lock:
            self._seen.pop(key, None)

    def clear(self) -> None:
        with self._lock:
            self._seen.clear()


def _copy_payload(payload: Any) -> Any:
    """A shallow copy so one sink changing its payload can't change another's."""
    if isinstance(payload, dict):
        return dict(payload)
    if isinstance(payload, list):
        return [dict(p) if isinstance(p, dict) else p for p in payload]
    return payload


OrderHook = Callable[[], Awaitable[None]]


class EventBus:
    def __init__(self, deduper: Optional[Deduper] = None) -> None:
        self.deduper = deduper or Deduper()
        self._sinks: List[Sink] = []
        self._order_hooks: Dict[str, OrderHook] = {}
        self._lock = HubSafeLock()

    # -- registration ------------------------------------------------------------------

    def register(self, sink: Sink) -> None:
        """Add *sink*, replacing any sink with the same name."""
        with self._lock:
            sinks = [s for s in self._sinks if s.name != sink.name]
            sinks.append(sink)
            sinks.sort(key=lambda s: s.stage)
            self._sinks = sinks

    def unregister(self, name: str) -> None:
        with self._lock:
            self._sinks = [s for s in self._sinks if s.name != name]

    def sinks(self) -> List[Sink]:
        return list(self._sinks)

    def register_order_hook(self, platform: str, hook: OrderHook) -> None:
        """An awaitable run before the connector stage in :meth:`publish_async`."""
        with self._lock:
            self._order_hooks[platform] = hook

    # -- publishing --------------------------------------------------------------------

    def claim(self, ev: Event) -> bool:
        """Record *ev* as seen. False when it is a duplicate (same platform id, recently)."""
        if self.deduper.first_time(ev.dedup_key):
            return True
        logger.debug("Duplicate %s %s event dropped (%s)", ev.platform, ev.kind, ev.dedup_key)
        return False

    def publish(self, ev: Event) -> DispatchReport:
        if not self.claim(ev):
            return DispatchReport(event_id=ev.event_id, duplicate=True)
        return self.dispatch(ev)

    async def publish_async(self, ev: Event) -> DispatchReport:
        if not self.claim(ev):
            return DispatchReport(event_id=ev.event_id, duplicate=True)
        return await self.dispatch_async(ev)

    def dispatch(self, ev: Event) -> DispatchReport:
        """Run the sinks for an event already claimed (no duplicate check)."""
        report = DispatchReport(event_id=ev.event_id)
        self._run(ev, self._sinks, report)
        return report

    async def dispatch_async(self, ev: Event) -> DispatchReport:
        """:meth:`dispatch`, awaiting the platform's order hook before the connector stage."""
        report = DispatchReport(event_id=ev.event_id)
        sinks = self._sinks
        early = [s for s in sinks if s.stage < STAGE_CONNECTOR]
        late = [s for s in sinks if s.stage >= STAGE_CONNECTOR]
        self._run(ev, early, report)
        hook = self._order_hooks.get(ev.platform)
        if hook is not None and any(self._wants(s, ev) for s in late):
            try:
                await hook()
            except Exception:
                logger.error("Order hook for %s failed (event %s)", ev.platform, ev.event_id, exc_info=True)
        self._run(ev, late, report)
        return report

    def deliver(self, ev: Event, payloads: Dict[str, Any]) -> DispatchReport:
        """Send extra *payloads* for an event that is already being handled.

        For producers that reach a destination part-way through handling one event (a Twitch
        handler firing a connector trigger mid-way). Same id, no duplicate check; whether the
        event is blocked is read from *ev*.
        """
        part = dataclasses.replace(ev, payloads=dict(payloads))
        report = DispatchReport(event_id=ev.event_id)
        self._run(part, self._sinks, report)
        return report

    @staticmethod
    def _wants(sink: Sink, ev: Event) -> bool:
        try:
            if ev.fields.get("from_shared_chat") and sink.name not in SHARED_CHAT_SINKS:
                return False
            if not sink.accepts(ev):
                return False
            return not ev.blocked or sink.receives_blocked(ev)
        except Exception:
            logger.error("Sink %s accepts() failed (event %s)", sink.name, ev.event_id, exc_info=True)
            return False

    def _run(self, ev: Event, sinks: List[Sink], report: DispatchReport) -> None:
        for sink in sinks:
            if not self._wants(sink, ev):
                if ev.blocked and sink.name in ev.payloads:
                    report.skipped.append(sink.name)
                continue
            try:
                sink.deliver(ev, _copy_payload(ev.payloads.get(sink.name)))
                report.delivered.append(sink.name)
            except Exception:
                report.failed.append(sink.name)
                logger.error("Event sink %s failed for %s %s (event %s)", sink.name, ev.platform, ev.kind,
                             ev.event_id, exc_info=True)
        report.blocked = ev.blocked


_bus: Optional[EventBus] = None
_bus_lock = HubSafeLock()


def get_bus() -> EventBus:
    """The app's event bus, with the standard sinks installed."""
    global _bus
    with _bus_lock:
        if _bus is None:
            from .sinks import install_default_sinks

            bus = EventBus()
            install_default_sinks(bus)
            _bus = bus
        return _bus


def publish(ev: Event) -> DispatchReport:
    return get_bus().publish(ev)


async def publish_async(ev: Event) -> DispatchReport:
    return await get_bus().publish_async(ev)
