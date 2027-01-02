# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""The standard sinks: they deliver the payloads producers put on an Event.

Payload key (= sink name) and what the producer puts there:

``gate``
    ``{"msg": chat dict, "mode": "handle" | "check"}``. Runs the chat moderation filters.
    ``handle`` (Twitch, on its EventSub loop) also schedules the Twitch action; ``check``
    only hides the message. A caught message sets ``Event.blocked``.
``overlay_chat``
    ``{"msg": new-message dict, "flag": optional chat-template toggle}``.
``socket``
    ``[(socket event name, data dict), ...]``: other overlay events (``game_tracker_event``,
    ``archipelago_message`` ...), sent with ``web_engine.safe_emit``.
``alert``
    ``{"obj": AlertObj or None, "stored": dict or None, "instant": dict or None,
    "feed": add_alert_to_feed kwargs or None, "abort_on_enqueue_failure": bool,
    "on_enqueue_failure": optional callable(exc)}``. Store, queue, instant alert, feed.
``stats``
    ``[(StatisticsManager method name, kwargs), ...]`` or ``(name, args, kwargs)``.
``chat_command``
    ``{"msg": chat dict, "lane": lane name, "origin": platform}``. Chatbot commands,
    mini-games, the viewer queue ...; replies go to the command's targets plus *origin*.
``chatbot_events``
    ``{"events": [(EventType or its value, data), ...], "lane": ..., "origin": ...,
    "add_origin": bool (default True), "default_targets": [...] (default [origin])}``.
    Donations pass ``add_origin=False`` so replies keep going where they always went.
    Discord passes ``"origin_channels": [{guild_id, channel_id}]``: its replies go to those
    channels (Discord has no single chat to name as a target).
``chatbot_run``
    ``{"fn": callable, "runner": optional callable(fn)}``. Platform-specific chatbot work
    (Twitch's ordered chatbot block).
``connector``
    ``{"events": [connector event dict, ...], "fire_when_blocked": bool}``. Each dict is
    the full connector event (``event_type``, ``source``, ``timestamp`` ...).

Two more sinks take no payload of their own and read the ``connector`` one: ``chat_pulse``
(``modules/chat_pulse.py``) counts chat messages, ``stream_sessions``
(``modules/stream_sessions.py``) follows live, offline and title events. ``overlay_numbers``
(``modules/overlay_numbers.py``) only looks at the kind of event.

``event_id`` is added to every payload that reaches an overlay, the alert store, the feed
or a connector, without overwriting a key the producer already set.
"""

from __future__ import annotations

import logging
import time
from typing import Any, Dict, Iterable, List, Optional

from .bus import (
    STAGE_ALERT,
    STAGE_CHATBOT,
    STAGE_CONNECTOR,
    STAGE_GATE,
    STAGE_OVERLAY,
    STAGE_STATS,
    EventBus,
    Sink,
)
from .lanes import run_on_lane
from .model import Event

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------- gate


class GateSink(Sink):
    name = "gate"
    stage = STAGE_GATE

    def deliver(self, ev: Event, payload: Any) -> None:
        msg = payload.get("msg") or {}
        from ..chat_moderation import get_moderation

        moderation = get_moderation()
        if payload.get("mode") == "handle":
            verdict = moderation.handle(msg)
        else:
            try:
                verdict = moderation.check(msg)
            except Exception:
                logger.error("Moderation check failed", exc_info=True)
                verdict = None
        if verdict is not None:
            ev.blocked = True
            ev.fields["moderation_verdict"] = verdict


# ---------------------------------------------------------------------- overlay


class OverlayChatSink(Sink):
    name = "overlay_chat"
    stage = STAGE_OVERLAY

    def deliver(self, ev: Event, payload: Any) -> None:
        flag = payload.get("flag")
        if flag:
            from ..live_platforms import chat_overlay_enabled

            if not chat_overlay_enabled(flag):
                return
        from .. import web_engine

        engine = web_engine.web_engine_instance
        if engine is None:
            return
        msg = ev.stamp(dict(payload.get("msg") or {}), platform=True)
        engine.new_message(msg)


class SocketSink(Sink):
    name = "socket"
    stage = STAGE_OVERLAY

    def deliver(self, ev: Event, payload: Any) -> None:
        from .. import web_engine

        engine = getattr(web_engine, "web_engine_instance", None)
        if not engine:
            return
        for socket_event, data in payload or ():
            out = ev.stamp(dict(data)) if isinstance(data, dict) else data
            engine.safe_emit(str(socket_event), out)


# ---------------------------------------------------------------------- alerts


class AlertSink(Sink):
    name = "alert"
    stage = STAGE_ALERT

    def deliver(self, ev: Event, payload: Any) -> None:
        obj = payload.get("obj")
        alert_id = str(payload.get("alert_id") or getattr(obj, "alert_id", "") or "")
        if obj is not None:
            try:
                obj.event_id = ev.event_id
                obj.platform = getattr(obj, "platform", "") or ev.platform
            except Exception:
                logger.debug("Could not tag alert %s with its event id", alert_id, exc_info=True)
            try:
                from .. import alert_processor, alertutils

                stored = payload.get("stored")
                if stored is not None:
                    alertutils.alert_state_manager.store_completed_alert(alert_id, ev.stamp(dict(stored)))
                alert_processor.enqueue_alert(obj)
            except Exception as exc:
                logger.error("Could not queue the %s %s alert (event %s)", ev.platform, ev.kind,
                             ev.event_id, exc_info=True)
                on_failure = payload.get("on_enqueue_failure")
                if callable(on_failure):
                    try:
                        on_failure(exc)
                    except Exception:
                        logger.debug("Alert failure callback failed", exc_info=True)
                if payload.get("abort_on_enqueue_failure"):
                    return
        instant = payload.get("instant")
        if instant is not None:
            try:
                from .. import web_engine

                engine = web_engine.web_engine_instance
                if engine is not None:
                    engine.instant_alert(ev.stamp(dict(instant), platform=True))
            except Exception:
                logger.debug("%s instant alert failed", ev.platform, exc_info=True)
        feed = payload.get("feed")
        if feed is not None:
            try:
                from ..uiwindows.activity_feed import add_alert_to_feed

                add_alert_to_feed(**ev.stamp(dict(feed)))
            except Exception:
                logger.error("%s activity feed entry failed (event %s)", ev.platform, ev.event_id, exc_info=True)


# ---------------------------------------------------------------------- statistics


class StatsSink(Sink):
    name = "stats"
    stage = STAGE_STATS

    def deliver(self, ev: Event, payload: Any) -> None:
        from ..statistics_manager import get_statistics_manager

        manager = get_statistics_manager()
        for call in payload or ():
            method, args, kwargs = (call[0], (), call[1]) if len(call) == 2 else call
            fn = getattr(manager, str(method), None)
            if not callable(fn):
                logger.debug("Statistics has no %s", method)
                continue
            try:
                fn(*list(args or ()), **dict(kwargs or {}))
            except Exception:
                logger.debug("Statistics %s failed (event %s)", method, ev.event_id, exc_info=True)


# ---------------------------------------------------------------------- chatbot


def with_origin(targets: Optional[Iterable[str]], origin: str) -> List[str]:
    """The configured reply targets plus the platform the message came from."""
    out = [str(t) for t in (targets or []) if t]
    if origin and origin not in out:
        out.append(origin)
    return out


def _with_channels(existing: Any, extra: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    out = [dict(c) for c in (existing or []) if isinstance(c, dict)]
    have = {str(c.get("channel_id")) for c in out}
    out.extend(dict(c) for c in extra if str(c.get("channel_id")) not in have)
    return out


def _result_with_origin(result: Any, origin: str, origin_channels: Optional[List[Dict[str, Any]]] = None) -> Any:
    """A process_event result with *origin* added to each reply's targets.

    With *origin_channels* (Discord) the reply also goes to those Discord channels.
    """
    if not result:
        return result
    if isinstance(result, list):
        return [_result_with_origin(item, origin, origin_channels) for item in result]
    if not isinstance(result, tuple):
        result = (result,)
    response = result[0]
    targets = list(result[1]) if len(result) > 1 and result[1] is not None else None
    rest = list(result[2:])
    if origin_channels:
        channels = _with_channels(rest[0] if rest else None, origin_channels)
        if rest:
            rest[0] = channels
        else:
            rest = [channels]
        # Configured targets stay; none configured means "only the Discord channel".
        return (response, targets if targets else []) + tuple(rest)
    return (response, with_origin(targets, origin)) + tuple(rest)


def run_chat_command(msg: Dict[str, Any], origin: str) -> None:
    """Chatbot commands (and mini-games / the viewer queue, which read every message)."""
    try:
        from ..chatbot_manager import get_manager

        result = get_manager().process_chat_message(msg)
    except Exception:
        logger.error("%s chat command failed", origin, exc_info=True)
        return
    if not result:
        return
    try:
        from ..chatbot import deliver_chatbot_output

        response = result[0]
        if not str(response or "").strip():
            return
        targets = with_origin(result[2] if len(result) >= 3 else None, origin)
        discord_channels = result[3] if len(result) >= 4 else None
        output_mode = result[4] if len(result) >= 5 else "chat"
        deliver_chatbot_output(response, targets, discord_channels=discord_channels, output_mode=output_mode)
    except Exception:
        logger.error("%s chatbot reply failed", origin, exc_info=True)


def run_chatbot_events(events: Iterable[Any], origin: str, *, add_origin: bool = True,
                       default_targets: Optional[Iterable[str]] = None,
                       origin_channels: Optional[List[Dict[str, Any]]] = None) -> None:
    from ..chatbot import dispatch_process_event_result
    from ..chatbot_core import EventType
    from ..chatbot_manager import get_manager

    manager = get_manager()
    targets = list(default_targets) if default_targets else [origin]
    for etype, data in events:
        try:
            if not isinstance(etype, EventType):
                etype = EventType(str(etype))
            result = manager.process_event(etype, data)
            if add_origin:
                result = _result_with_origin(result, origin, origin_channels)
            dispatch_process_event_result(result, default_targets=targets)
        except Exception:
            logger.error("%s chatbot event %s failed", origin, etype, exc_info=True)


class ChatCommandSink(Sink):
    name = "chat_command"
    stage = STAGE_CHATBOT

    def deliver(self, ev: Event, payload: Any) -> None:
        msg = dict(payload.get("msg") or {})
        origin = str(payload.get("origin") or ev.platform)
        run_on_lane(payload.get("lane"), lambda: run_chat_command(msg, origin))


class ChatbotEventsSink(Sink):
    name = "chatbot_events"
    stage = STAGE_CHATBOT

    def deliver(self, ev: Event, payload: Any) -> None:
        origin = str(payload.get("origin") or ev.platform)
        events = []
        for etype, data in payload.get("events") or ():
            data = ev.stamp(dict(data or {}))
            data.setdefault("source", origin)
            data.setdefault("platform", origin)
            data.setdefault("timestamp", time.time())
            events.append((etype, data))
        if events:
            add_origin = bool(payload.get("add_origin", True))
            default_targets = payload.get("default_targets")
            origin_channels = payload.get("origin_channels")
            run_on_lane(payload.get("lane"), lambda: run_chatbot_events(
                events, origin, add_origin=add_origin, default_targets=default_targets,
                origin_channels=origin_channels))


class ChatbotRunSink(Sink):
    name = "chatbot_run"
    stage = STAGE_CHATBOT

    def deliver(self, ev: Event, payload: Any) -> None:
        fn = payload.get("fn")
        if not callable(fn):
            return
        runner = payload.get("runner")
        if callable(runner):
            runner(fn)
        else:
            fn()


# ---------------------------------------------------------------------- connectors


class ConnectorSink(Sink):
    name = "connector"
    stage = STAGE_CONNECTOR

    def receives_blocked(self, ev: Event) -> bool:
        payload = ev.payloads.get(self.name)
        return bool(isinstance(payload, dict) and payload.get("fire_when_blocked"))

    def deliver(self, ev: Event, payload: Any) -> None:
        from ..connector_manager import get_manager

        manager = get_manager()
        if not getattr(manager, "is_running", False):
            return
        for event_data in payload.get("events") or ():
            data = ev.stamp(dict(event_data))
            data.setdefault("timestamp", time.time())
            if ev.blocked:
                data["blocked"] = True
            if not manager._schedule_event_on_connector_loop(data):
                logger.debug("Connector loop not ready, dropping %s", data.get("event_type"))


def connector_event(source: str, event_type: str, fields: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """A connector event dict built the way ``connector_integration.emit_event`` builds it."""
    data: Dict[str, Any] = dict(fields or {})
    data.update({"event_type": str(event_type), "timestamp": time.time(), "source": str(source)})
    return data


DEFAULT_SINKS = (
    GateSink,
    OverlayChatSink,
    SocketSink,
    AlertSink,
    StatsSink,
    ChatCommandSink,
    ChatbotEventsSink,
    ChatbotRunSink,
    ConnectorSink,
)


async def _twitch_chatbot_lane() -> None:
    """Twitch connectors run after chatbot replies still queued on Twitch's chatbot lane."""
    from ..twitch import wait_for_chatbot_lane

    await wait_for_chatbot_lane()


def install_default_sinks(bus: EventBus) -> None:
    from ..bingo import BingoSink
    from ..chat_pulse import ChatPulseSink
    from ..overlay_numbers import OverlayNumbersSink
    from ..stream_sessions import StreamSessionSink

    for sink_cls in (*DEFAULT_SINKS, ChatPulseSink, StreamSessionSink, BingoSink, OverlayNumbersSink):
        bus.register(sink_cls())
    bus.register_order_hook("twitch", _twitch_chatbot_lane)
