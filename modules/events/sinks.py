# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""The standard sinks: they deliver the payloads producers put on an Event.

Payload key (= sink name) and what the producer puts there:

``gate``
    ``{"msg": chat dict, "mode": "handle" | "check"}``. Runs the chat moderation filters.
    ``handle`` (Twitch, on its EventSub loop) also schedules the Twitch action; ``check``
    hides the message (Kick) and, for YouTube when that is turned on, acts on it there.
    A caught message sets ``Event.blocked``.
``overlay_chat``
    ``{"msg": new-message dict, "flag": optional chat-template toggle}``.
``socket``
    ``[(socket event name, data dict), ...]``: other overlay events (``game_tracker_event``,
    ``archipelago_message`` ...), sent with ``web_engine.safe_emit``.
``alert``
    ``{"obj": AlertObj or None, "stored": dict or None, "instant": dict or None,
    "feed": add_alert_to_feed kwargs or None, "abort_on_enqueue_failure": bool,
    "on_enqueue_failure": optional callable(exc), "alert_id": needed without obj}``. Store, queue,
    instant alert, feed. With ``stored`` but no ``obj`` it is only kept for a replay, not queued.
``stats``
    ``[(StatisticsManager method name, kwargs), ...]`` or ``(name, args, kwargs)``.
``chat_command``
    ``{"msg": chat dict, "lane": lane name, "origin": platform}``. Chatbot commands,
    mini-games, the viewer queue ...; replies go to the command's targets plus *origin*.
    A message that ran no command can enter the giveaway, and a Kick message can vote in a poll
    (YouTube and Twitch register their votes themselves).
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
    the full connector event (``event_type``, ``source``, ``timestamp`` ...). Events that come
    in before the connectors run are kept for a moment (``ConnectorManager.hold_event``).

More sinks take no payload of their own. ``chat_pulse`` (``modules/chat_pulse.py``) counts chat
messages, ``stream_sessions`` (``modules/stream_sessions.py``) follows live, offline and title
events and ``minigames`` lets Kick's subs, gifts, Kicks and rewards count in a game: these read
the ``connector`` payload. ``chat_entries`` reads the ``gate`` one: giveaway entries and poll
votes on platforms where chat commands are turned off. ``overlay_numbers``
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
            if ev.platform == "youtube":
                moderation.act_on_youtube(verdict, msg)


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
        elif payload.get("stored") is not None and alert_id:
            # Nothing to play (no alert is set up for it), but the feed's Replay button needs the record.
            try:
                from .. import alertutils

                alertutils.alert_state_manager.store_completed_alert(alert_id, ev.stamp(dict(payload["stored"])))
            except Exception:
                logger.error("Could not keep the %s %s alert (event %s)", ev.platform, ev.kind, ev.event_id,
                             exc_info=True)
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


ENTRY_PLATFORMS = ("kick", "youtube")  # Twitch enters giveaways and counts votes in its own handler


def run_chat_entry(msg: Dict[str, Any], origin: str, *, giveaway: bool = True) -> None:
    """A chat message as a giveaway entry or a poll vote."""
    if origin not in ENTRY_PLATFORMS:
        return
    msg = dict(msg, platform=origin)
    if giveaway:
        try:
            from ..giveaway_manager import get_giveaway_manager

            get_giveaway_manager().try_register_entry(msg)
        except Exception:
            logger.error("%s giveaway entry failed", origin, exc_info=True)
    if origin != "youtube":  # youtube.py registers its own poll messages
        try:
            from ..poll_manager import get_poll_manager

            polls = get_poll_manager()
            polls.try_moderator_start(msg)
            polls.try_register_vote(msg)
        except Exception:
            logger.error("%s poll vote failed", origin, exc_info=True)


def run_chat_command(msg: Dict[str, Any], origin: str) -> bool:
    """Chatbot commands (and mini-games / the viewer queue, which read every message).

    True when the message was a command, also one that stays silent.
    """
    try:
        from ..chatbot_manager import get_manager

        result = get_manager().process_chat_message(msg)
    except Exception:
        logger.error("%s chat command failed", origin, exc_info=True)
        return False
    if not result:
        return False
    try:
        from ..chatbot import deliver_chatbot_output

        response = result[0]
        if not str(response or "").strip():
            return True
        targets = with_origin(result[2] if len(result) >= 3 else None, origin)
        discord_channels = result[3] if len(result) >= 4 else None
        output_mode = result[4] if len(result) >= 5 else "chat"
        deliver_chatbot_output(response, targets, discord_channels=discord_channels, output_mode=output_mode)
    except Exception:
        logger.error("%s chatbot reply failed", origin, exc_info=True)
    return True


def run_chatbot_events(events: Iterable[Any], origin: str, *, add_origin: bool = True,
                       default_targets: Optional[Iterable[str]] = None,
                       origin_channels: Optional[List[Dict[str, Any]]] = None) -> None:
    from ..chatbot import dispatch_process_event_result
    from ..chatbot_core import EventType
    from ..chatbot_manager import event_replies_through, get_manager

    manager = get_manager()
    targets = list(default_targets) if default_targets else [origin]

    def deliver(result: Any) -> None:
        if add_origin:
            result = _result_with_origin(result, origin, origin_channels)
        dispatch_process_event_result(result, default_targets=targets)

    for etype, data in events:
        try:
            if not isinstance(etype, EventType):
                etype = EventType(str(etype))
            # A reply that waits for a lookup is sent later, from another thread, in the same way.
            with event_replies_through(deliver):
                result = manager.process_event(etype, data)
            deliver(result)
        except Exception:
            logger.error("%s chatbot event %s failed", origin, etype, exc_info=True)


class ChatCommandSink(Sink):
    name = "chat_command"
    stage = STAGE_CHATBOT

    def deliver(self, ev: Event, payload: Any) -> None:
        msg = dict(payload.get("msg") or {})
        origin = str(payload.get("origin") or ev.platform)
        own = _own_message(ev)

        def work() -> None:
            was_command = run_chat_command(msg, origin)
            if not own:
                run_chat_entry(msg, origin, giveaway=not was_command)

        run_on_lane(payload.get("lane"), work)


def _own_message(ev: Event) -> bool:
    """Whether the app wrote this chat message itself: those come without a connector payload."""
    return "gate" in ev.payloads and "connector" not in ev.payloads


class ChatEntrySink(Sink):
    """Giveaway entries and poll votes where chat commands are off (with them on, ``chat_command`` does it)."""

    name = "chat_entries"
    stage = STAGE_CHATBOT

    def accepts(self, ev: Event) -> bool:
        return (ev.platform in ENTRY_PLATFORMS and ev.kind == "chat" and "gate" in ev.payloads
                and "chat_command" not in ev.payloads and not _own_message(ev))

    def deliver(self, ev: Event, payload: Any) -> None:
        run_chat_entry((ev.payloads.get("gate") or {}).get("msg") or {}, ev.platform)


class MiniGameSink(Sink):
    """Kick's subs, gifts, Kicks and rewards for a running mini-game, whether or not Kick's chatbot events are on.

    Twitch's reach the games through the chatbot (``ChatbotManager.process_event``).
    """

    name = "minigames"
    stage = STAGE_CHATBOT

    @staticmethod
    def _events(ev: Event) -> List[Dict[str, Any]]:
        from ..minigames import KICK_EVENTS

        payload = ev.payloads.get("connector")
        events = payload.get("events") if isinstance(payload, dict) else None
        return [e for e in events or () if isinstance(e, dict) and e.get("event_type") in KICK_EVENTS]

    def accepts(self, ev: Event) -> bool:
        return ev.platform == "kick" and bool(self._events(ev))

    def deliver(self, ev: Event, payload: Any) -> None:
        from ..minigames import get_minigames

        for event in self._events(ev):
            data = dict(event)
            if ev.user_id:
                data.setdefault("user_id", ev.user_id)
            get_minigames().on_event(str(event["event_type"]), data)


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
        running = getattr(manager, "is_running", False)
        for event_data in payload.get("events") or ():
            data = ev.stamp(dict(event_data))
            data.setdefault("timestamp", time.time())
            if ev.blocked:
                data["blocked"] = True
            if running and manager._schedule_event_on_connector_loop(data):
                continue
            hold = getattr(manager, "hold_event", None)
            if hold is None or not hold(data):
                logger.debug("Connectors aren't running, dropping %s", data.get("event_type"))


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
    ChatEntrySink,
    MiniGameSink,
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
