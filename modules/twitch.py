#!/usr/bin/env python3
"""
MIT License

Copyright (c) 2024-2026 Mycelian

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
"""

import asyncio
import functools
import logging
import multiprocessing
import os
import re
import sys
import threading
import time
from collections import OrderedDict
from contextlib import asynccontextmanager, nullcontext
from datetime import datetime, timedelta
from typing import Any, Dict, Optional

import aiohttp
from twitchAPI.eventsub.websocket import EventSubWebsocket
from twitchAPI.helper import first
from twitchAPI.oauth import UserAuthenticator
from twitchAPI.object.eventsub import (
    ChannelBitsUseEvent,
    ChannelChatMessageEvent,
    ChannelChatNotificationEvent,
    ChannelCheerEvent,
    ChannelFollowEvent,
    ChannelModerateEvent,
    ChannelPointsCustomRewardRedemptionAddEvent,
    ChannelRaidEvent,
    ChannelSubscribeEvent,
    ChannelSubscriptionEndEvent,
    ChannelSubscriptionGiftEvent,
    ChannelSubscriptionMessageEvent,
    ChannelUpdateEvent,
    HypeTrainEndEvent,
    HypeTrainEvent,
    StreamOfflineEvent,
    StreamOnlineEvent,
)
from twitchAPI.oauth import UserAuthenticator
from twitchAPI.type import AuthScope, InvalidRefreshTokenException, MissingScopeException
from urllib.parse import parse_qs, urlparse

from .events import Event, current_event, event_scope, get_bus, stamp_current
from .events.lanes import OrderedLane
from .hub_safe_lock import HubSafeLock
from .twitch_chat_commands import is_allowed_slash_message

from . import (
    alert_processor,
    alertutils,
    database_manager,
    dataobjects,
    statistics_manager,
)
from .chatbot_core import EventType
from .chatbot_manager import get_manager as get_chatbot_manager
from . import alert_template_ties
from .text_safe import safe_console_str
from .twitch_eventsub_patch import (
    ensure_channel_bits_use_custom_power_up_patch,
    ensure_channel_chat_message_gif_patch,
    ensure_channel_chat_notification_modiversary_patch,
    ensure_channel_chat_notification_source_patch,
    ensure_channel_chat_notification_watch_streak_patch,
    ensure_channel_moderate_shared_chat_patch,
    ensure_channel_subscription_message_streak_patch,
    ensure_hype_train_v2_patch,
    is_anonymous_cheerer,
    shared_chat_source,
    split_me_message,
)
from .twitch_oauth import run_user_authentication, stop_active_oauth
from .twitch_token_auth import (
    TOKEN_PROACTIVE_REFRESH_BUFFER,
    apply_user_authentication,
    attach_refresh_callback,
    compute_token_expiry,
    create_twitch_client,
    is_access_token_expired,
    is_credential_config_error,
    is_definitive_refresh_failure,
    legacy_expiry_needs_migration,
    refresh_user_token,
    token_scopes,
    CHANNEL_MANAGE_CLIPS,
    twitch_has_user_auth,
    validate_access_token,
)
ensure_channel_chat_notification_watch_streak_patch()
ensure_channel_chat_notification_modiversary_patch()
ensure_channel_chat_notification_source_patch()
ensure_channel_moderate_shared_chat_patch()
ensure_channel_chat_message_gif_patch()
ensure_channel_bits_use_custom_power_up_patch()
ensure_channel_subscription_message_streak_patch()
ensure_hype_train_v2_patch()

logger = logging.getLogger(__name__)


class _LazyWebEngine:
    """Load overlay Flask stack on first Twitch→browser-source emit."""

    def __init__(self):
        object.__setattr__(self, "_mod", None)

    def _load(self):
        mod = object.__getattribute__(self, "_mod")
        if mod is None:
            from . import web_engine as web_engine_module

            object.__setattr__(self, "_mod", web_engine_module)
            mod = web_engine_module
        return mod

    def __getattr__(self, name):
        return getattr(self._load(), name)

    def __setattr__(self, name, value):
        setattr(self._load(), name, value)


web_engine = _LazyWebEngine()


def _twitch_alerts_enabled() -> bool:
    """Whether Twitch events should enter the alert pipeline (queue/feed/instant)."""
    try:
        from .dataobjects import state_manager

        td = state_manager.get_twitch_data()
        if td is None:
            return True
        return bool(getattr(td, "alerts_enabled", True))
    except Exception:
        return True


def _queue_twitch_alert(alert, stored=None, *, play=True) -> bool:
    """Store the event and (when play) append it to ALERT_QUEUE.

    Only when Twitch alerts are enabled. The record is stored before queueing so
    replay/history always see the event as it arrived. play=False stores events
    that have no alert configured, so they can be replayed once one is.
    """
    if not _twitch_alerts_enabled():
        return False
    ev = current_event()
    if ev is not None and not getattr(alert, "event_id", None):
        alert.event_id = ev.event_id
        alert.platform = ev.platform
    payload = stamp_current(dict(stored if stored is not None else alert.__dict__))
    alertutils.alert_state_manager.store_completed_alert(alert.alert_id, payload)
    if play:
        alert_processor.enqueue_alert(alert)
    return True


def _viewer(event: Any, prefix: str = "") -> Dict[str, str]:
    """Who an EventSub event is about, for the statistics: their ID and login."""
    prefix += "user_"
    return {"user_id": str(getattr(event, prefix + "id", "") or ""), "login": str(getattr(event, prefix + "login", "") or "")}


def _emit_connector_event(event_type: str, fields: dict) -> None:
    """Fire a connector trigger (never raises; a no-op while connectors aren't running).

    Inside a Twitch event it goes through the event bus with that event's id.
    """
    try:
        ev = current_event()
        if ev is not None:
            from .events.sinks import connector_event

            get_bus().deliver(ev, {"connector": {
                "events": [connector_event("twitch", event_type, fields)],
                "fire_when_blocked": True,
            }})
            return
        from .connector_integration import emit_twitch_event

        emit_twitch_event(event_type, fields)
    except Exception as e:
        logger.debug("connector event %s skipped: %s", event_type, e)


def charity_amount(amount) -> tuple:
    """(value, currency) from a Twitch charity amount {value, decimal_places, currency}."""
    if amount is None:
        return 0, ""
    try:
        value = int(getattr(amount, "value", 0) or 0) / (10 ** int(getattr(amount, "decimal_places", 0) or 0))
    except (TypeError, ValueError):
        value = 0
    value = int(value) if float(value).is_integer() else round(value, 2)
    return value, str(getattr(amount, "currency", "") or "")


def _poll_trigger_fields(event, *, ended: bool = False) -> dict:
    """Connector fields for a Twitch poll begin / end event."""
    choices = list(getattr(event, "choices", None) or [])
    votes = [(str(getattr(c, "title", "") or ""), int(getattr(c, "votes", 0) or 0)) for c in choices]
    fields = {
        "poll_id": str(getattr(event, "id", "") or ""),
        "title": str(getattr(event, "title", "") or ""),
        "choices": ", ".join(title for title, _ in votes),
        "total_votes": sum(v for _, v in votes),
    }
    if ended:
        top = max(votes, key=lambda tv: tv[1]) if votes else ("", 0)
        status = getattr(event, "status", "")
        fields.update(winner=top[0] if top[1] else "", winner_votes=top[1],
                      status=str(getattr(status, "value", status) or "").lower())
    return fields


def _send_twitch_instant_alert(alert_data: dict) -> None:
    if not _twitch_alerts_enabled():
        return
    if isinstance(alert_data, dict):
        alert_data = stamp_current(dict(alert_data), platform=True)
    try:
        if (
            hasattr(web_engine, "web_engine_instance")
            and web_engine.web_engine_instance
        ):
            web_engine.web_engine_instance.instant_alert(alert_data)
    except Exception as e:
        logger.error("Error sending instant alert: %s", e, exc_info=True)


def _add_twitch_alert_to_feed(*args, **kwargs) -> None:
    if not _twitch_alerts_enabled():
        return
    from .uiwindows.activity_feed import add_alert_to_feed

    stamp_current(kwargs)
    try:
        import inspect

        params = inspect.signature(add_alert_to_feed).parameters
        if not any(p.kind is p.VAR_KEYWORD for p in params.values()):
            # Extra event fields (raider_count, game_name...) only once the feed takes them.
            kwargs = {k: v for k, v in kwargs.items() if k in params}
    except (TypeError, ValueError):
        pass
    add_alert_to_feed(*args, **kwargs)


def _add_feed_only_event(kind: str, username: str, fields: Dict[str, Any], user_message: str = "") -> None:
    """An activity feed row for an event without an on-screen alert, stored so it survives a restart."""
    if not _twitch_alerts_enabled():
        return
    from .uiwindows.activity_feed_model import feed_row_model

    now = time.time()
    fields = {**fields, "tier": fields.get("tier") or 0}
    stored = {"alert_type": kind, "alert_id": alertutils.new_alert_id(), "timestamp": now,
              "username": username, "message": user_message, **fields}
    row = feed_row_model(stored)
    amount = f" ({row['amount']})" if row.get("amount") else ""
    alertutils.alert_state_manager.store_completed_alert(
        stored["alert_id"], stamp_current(dict(stored), platform=True))
    _add_twitch_alert_to_feed(
        alert_type=kind,
        message=f"{username} {row['what']}{amount}!",
        badge_type=kind,
        timestamp=str(int(now)),
        username=username,
        user_message=user_message or None,
        alert_id=stored["alert_id"],
        **{**fields, "tier": fields["tier"] or None},
    )


def _tell_chatbot_and_connectors(chatbot_type: EventType, connector_type: str, fields: Dict[str, Any]) -> None:
    _notify_chatbot_event(chatbot_type, {**fields, "timestamp": time.time(), "source": "twitch"})
    _emit_connector_event(connector_type, fields)


# Chat notices that get a feed row, a chatbot event and a connector event, but no alert.
_FEED_ONLY_NOTICES = {
    "prime_paid_upgrade": ("sub_upgrade", EventType.SUB_UPGRADE, "twitch_sub_upgrade"),
    "gift_paid_upgrade": ("sub_upgrade", EventType.SUB_UPGRADE, "twitch_sub_upgrade"),
    "pay_it_forward": ("pay_it_forward", EventType.PAY_IT_FORWARD, "twitch_pay_it_forward"),
    "bits_badge_tier": ("bits_badge", EventType.BITS_BADGE, "twitch_bits_badge"),
}


def _emit_feed_only_notice(notice_type: str, ev: Any) -> None:
    """A sub upgrade, a gifted sub that is passed on, or a new bits badge."""
    kind, chatbot_type, connector_type = _FEED_ONLY_NOTICES[notice_type]
    meta = getattr(ev, notice_type, None)
    anonymous = bool(getattr(ev, "chatter_is_anonymous", False))
    username = str(getattr(ev, "chatter_user_name", "") or "") or ("Anonymous" if anonymous else "Someone")
    viewer = _viewer(ev, "chatter_")
    message = _chat_notification_message_text(ev) or ""
    gifter = "" if getattr(meta, "gifter_is_anonymous", False) else str(getattr(meta, "gifter_user_name", "") or "")
    if kind == "sub_upgrade":
        plan = getattr(meta, "sub_tier", None)  # a gifted sub's upgrade comes without one
        fields = {
            "upgrade_type": "prime" if notice_type == "prime_paid_upgrade" else "gift",
            "tier": _paid_tier_from_plan(plan) if plan else "",
            "gifter_name": gifter,
        }
        statistics_manager.record_safely("record_event", kind, username, 1, unit=fields["upgrade_type"], **viewer)
    elif kind == "pay_it_forward":
        fields = {"gifter_name": gifter, "recipient_name": str(getattr(meta, "recipient_user_name", "") or "")}
    else:
        fields = {"threshold": int(getattr(meta, "tier", 0) or 0)}
    try:
        _add_feed_only_event(kind, username, fields, message)
    except Exception as e:
        logger.error("Could not add a %s to the activity feed: %s", kind, e, exc_info=True)
    _tell_chatbot_and_connectors(chatbot_type, connector_type, {
        "username": username, "user_login": viewer["login"], "user_id": viewer["user_id"], **fields, "message": message})


def _twitch_source_id(data) -> str:
    """Twitch's id for one EventSub notification; a redelivery of it has the same id."""
    try:
        sid = getattr(getattr(data, "metadata", None), "message_id", None)
    except Exception:
        return ""
    return sid if isinstance(sid, str) else ""


def _twitch_subscription_type(data) -> str:
    try:
        value = getattr(getattr(data, "metadata", None), "subscription_type", None)
    except Exception:
        return ""
    return value if isinstance(value, str) else ""


def _twitch_event_user(data) -> str:
    try:
        event = getattr(data, "event", None)
        for name in ("user_name", "chatter_user_name", "from_broadcaster_user_name"):
            value = getattr(event, name, None)
            if isinstance(value, str) and value:
                return value
    except Exception:
        pass
    return ""


def _seconds_until(when: Any) -> Optional[int]:
    """Whole seconds from now until *when* (a datetime with a time zone), or None without one."""
    try:
        return max(0, round(when.timestamp() - time.time()))
    except (AttributeError, TypeError, ValueError, OverflowError):
        return None


def _bus_handler(kind: str, connector: Optional[str] = None):
    """Run an EventSub handler as one event on the event bus.

    The notification gets an ``event_id`` and is dropped when Twitch delivers it again
    (EventSub sends at least once; the same ``metadata.message_id`` means the same
    notification). While the handler runs, the helpers above stamp that id on what they
    send. Afterwards the event goes through the bus; with *connector* (a key of
    ``connector_integration.TWITCH_CONNECTOR_EVENTS``) it carries the connector event,
    sent once queued chatbot replies have gone out. This replaces the connector
    integration's handler wrapper. A handler that fails halfway still gets its connector
    event out: the notification is claimed, so it won't get a second chance. A handler
    called from inside another (``on_sub`` → ``on_resub``) is part of the outer event.
    """

    def wrap(fn):
        @functools.wraps(fn)
        async def handler(self, data, *args, **kwargs):
            if current_event() is not None:
                return await fn(self, data, *args, **kwargs)
            ev = Event(platform="twitch", kind=kind, source_id=_twitch_source_id(data),
                       username=_twitch_event_user(data),
                       raw_type=_twitch_subscription_type(data))
            bus = get_bus()
            if not bus.claim(ev):
                self._note_event_received()
                logger.info("Twitch sent the same %s notification again (%s); ignored", kind, ev.source_id)
                return None
            with event_scope(ev):
                result = failure = None
                try:
                    result = await fn(self, data, *args, **kwargs)
                except Exception as e:
                    failure = e
                if connector:
                    event_data = None
                    try:
                        from .connector_integration import build_twitch_connector_event

                        event_data = await build_twitch_connector_event(connector, data)
                    except Exception as e:
                        logger.error("Error handling Twitch %s for connector: %s", kind, e, exc_info=True)
                    if event_data is not None:
                        ev.payloads["connector"] = {"events": [event_data], "fire_when_blocked": True}
                await bus.dispatch_async(ev)
            if failure is not None:
                raise failure
            return result

        return handler

    return wrap


_WATCH_STREAK_COUNT_RE = re.compile(
    r"(\d+)\s*consecutive\s+streams", re.IGNORECASE
)
_MODIVERSARY_MONTHS_RE = re.compile(r"(\d+)\s+months?\b", re.IGNORECASE)


def _normalize_chat_notice_type(notice_raw: Any) -> str:
    """Lowercase EventSub notice_type from str or enum-like values."""
    if notice_raw is None:
        return ""
    if isinstance(notice_raw, str):
        return notice_raw.strip().lower()
    value = getattr(notice_raw, "value", None)
    if value is not None and not callable(value):
        return str(value).strip().lower()
    return str(notice_raw).strip().lower()


def _is_watch_streak_notice(notice_type_str: str) -> bool:
    t = (notice_type_str or "").strip().lower()
    return t == "watch_streak" or t.endswith("watch_streak")


def _int_from_watch_field(watch: Any, key: str) -> int:
    """Read an int from a TwitchObject, mapping, or to_dict() payload."""
    if watch is None:
        return 0
    raw = None
    if isinstance(watch, dict):
        raw = watch.get(key)
    else:
        raw = getattr(watch, key, None)
        if raw is None:
            to_dict = getattr(watch, "to_dict", None)
            if callable(to_dict):
                try:
                    raw = (to_dict() or {}).get(key)
                except Exception:
                    raw = None
    try:
        return int(raw)
    except (TypeError, ValueError):
        return 0


def _first_number(pattern: "re.Pattern[str]", texts: Any) -> int:
    """The number the first matching text holds (group 1 of *pattern*), 0 without one."""
    for text in texts:
        if not text:
            continue
        match = pattern.search(str(text))
        if not match:
            continue
        try:
            return int(match.group(1))
        except (TypeError, ValueError):
            continue
    return 0


def _streak_count_from_system_message(*texts: Any) -> int:
    """Parse watch-streak count from Twitch system / chat text."""
    return _first_number(_WATCH_STREAK_COUNT_RE, texts)


def _paid_tier_from_plan(raw: Any) -> int:
    """Map a Twitch sub plan (``1000`` / ``2000`` / ``3000``) to tier 1, 2, or 3."""
    text = str(raw or "").strip()
    if text.endswith("000") and len(text) > 3 and text[:-3].isdigit():
        return int(text[:-3]) or 1
    if text.isdigit():
        value = int(text)
        if value in (1000, 2000, 3000):
            return value // 1000
        if value in (1, 2, 3):
            return value
    return 1


def _modiversary_months_from_texts(*texts: Any) -> int:
    """Parse moderator tenure from a Twitch system message when the field is missing."""
    return _first_number(_MODIVERSARY_MONTHS_RE, texts)


def _send_chat_event_line(
    text: str,
    *,
    message_id: Optional[str] = None,
    event_kind: Optional[str] = None,
) -> None:
    """Push a system event sentence into the chat template (no username prefix)."""
    body = str(text or "").strip()
    if not body:
        return
    payload = {
        "id": str(message_id) if message_id else f"event-{time.time_ns()}",
        "username": "",
        "message": body,
        "timestamp": time.time(),
        "type": "event",
    }
    kind = str(event_kind or "").strip()
    if kind:
        payload["event_kind"] = kind
    try:
        if (
            hasattr(web_engine, "web_engine_instance")
            and web_engine.web_engine_instance
        ):
            web_engine.web_engine_instance.new_message(stamp_current(payload, platform=True))
    except Exception as e:
        logger.error("Error sending chat event line: %s", e, exc_info=True)


_ANNOUNCEMENT_NOTICE_TYPES = frozenset(
    {"announcement", "shared_chat_announcement"}
)


def is_chat_announcement_notice(notice_type: Any) -> bool:
    """True for Twitch /announce notices that should become overlay banners."""
    return _normalize_chat_notice_type(notice_type) in _ANNOUNCEMENT_NOTICE_TYPES


def announcement_banner_fields(ev: Any) -> Dict[str, Any]:
    """Message text and serializable fragments from a chat notification."""
    text = _chat_notification_message_text(ev) or ""
    if not text:
        system_message = getattr(ev, "system_message", None) or ""
        text = str(system_message) if system_message else ""
    fragments = None
    msg_obj = getattr(ev, "message", None)
    raw_frags = getattr(msg_obj, "fragments", None) if msg_obj is not None else None
    if raw_frags:
        try:
            fragments, _gif_url = serialize_chat_message_fragments(raw_frags)
        except Exception as exc:
            logger.debug("Announcement fragment serialize failed: %s", exc)
            fragments = None
    return {"message": text, "fragments": fragments}


def emit_announcement_banner_from_notice(ev: Any) -> bool:
    """Show a Twitch announcement on the chat overlay banner."""
    fields = announcement_banner_fields(ev)
    if not fields.get("message") and not fields.get("fragments"):
        logger.debug("Announcement notice had no message text")
        return False
    from .chat_banner import emit_chat_banner

    return emit_chat_banner(
        fields.get("message") or "",
        source="twitch_announcement",
        fragments=fields.get("fragments"),
    )


def _chat_notification_message_text(ev: Any) -> Optional[str]:
    msg_obj = getattr(ev, "message", None)
    if msg_obj is None:
        return None
    if isinstance(msg_obj, dict):
        text = msg_obj.get("text")
        return str(text) if text else None
    text = getattr(msg_obj, "text", None)
    return str(text) if text else None


class _SilentReply(Exception):
    """A matched command that posts nothing."""


class _ChatbotLane(OrderedLane):
    """One FIFO worker for chatbot work that would stall the EventSub loop (TH-07).

    A chat command with an API call used to block the socket loop for the whole
    Helix request. Such messages now run here instead, in arrival order. While
    anything is queued, every later chatbot step from EventSub (chat blocks,
    event replies, shoutouts) queues behind it, so replies keep today's order.
    Jobs run inside this thread's own asyncio loop, so the chatbot code takes the
    same "running loop" paths it takes on the socket loop (sends are queued, API
    calls run on a helper thread with their timeout).
    """

    def __init__(self) -> None:
        super().__init__("chatbot", thread_name="ChatbotLane")


_chatbot_lane = _ChatbotLane()


def _run_chatbot_in_order(fn) -> None:
    """Run ``fn`` now, unless earlier chatbot work is still queued on the lane."""
    if _chatbot_lane.on_lane_thread() or not _chatbot_lane.busy():
        fn()
        return
    _chatbot_lane.submit(fn)


def on_chatbot_lane() -> bool:
    return _chatbot_lane.on_lane_thread()


def run_on_chatbot_lane(fn) -> None:
    """Run ``fn`` on the lane; later chatbot work from Twitch queues behind it."""
    _chatbot_lane.submit(fn)


async def wait_for_chatbot_lane() -> None:
    """Return once chatbot work queued so far has finished (no-op when idle)."""
    if _chatbot_lane.on_lane_thread() or not _chatbot_lane.busy():
        return
    await asyncio.wrap_future(_chatbot_lane.submit(lambda: None))


def _dispatch_chatbot_event_response(result) -> None:
    """Handle process_event result (one or many (response, targets[, discord_channels]))."""
    from .chatbot import dispatch_process_event_result

    _run_chatbot_in_order(lambda: dispatch_process_event_result(result))


def _chat_message_may_call_api(msg_dict) -> bool:
    try:
        return get_chatbot_manager().message_may_call_api(msg_dict)
    except Exception:
        return False


def _points_chatbot_data(data, alert) -> Dict[str, Any]:
    """Chatbot payload for a channel point redemption."""
    ev = data.event
    return {
        "username": alert.username,
        "user_login": str(getattr(ev, "user_login", "") or ""),
        "user_id": str(getattr(ev, "user_id", "") or ""),
        "reward_title": alert.alert_name,
        "reward_name": alert.alert_name,
        "amount": int(alert.point_cost or 0),
        "message": alert.message or "",
        "timestamp": alert.timestamp,
        "source": "twitch",
    }


def _notify_chatbot_event(event_type, event_data) -> None:
    """Dispatch a chatbot event; swallow errors so EventSub handlers stay alive."""
    if isinstance(event_data, dict):
        event_data = stamp_current(dict(event_data))
    # Behind any queued chatbot lane work, so it neither overtakes those replies
    # nor waits on the loop for the chatbot lock they hold.
    _run_chatbot_in_order(lambda: _notify_chatbot_event_now(event_type, event_data))


def _notify_chatbot_event_now(event_type, event_data) -> None:
    try:
        chatbot_manager = get_chatbot_manager()
        _dispatch_chatbot_event_response(
            chatbot_manager.process_event(event_type, event_data)
        )
    except Exception as e:
        logger.error(
            "Error processing %s through chatbot: %s",
            getattr(event_type, "value", event_type),
            e,
            exc_info=True,
        )


def _overlay_alert_or_placeholder(alert, *, username, alert_type, timestamp):
    """Return (alert, emit_overlay). Avoid AttributeError when fetch_* is None."""
    if alert is not None:
        return alert, True
    placeholder = alertutils.AlertObj()
    placeholder.alert_type = alert_type
    placeholder.username = username or ""
    placeholder.timestamp = timestamp
    placeholder.alert_id = alertutils.new_alert_id()
    return placeholder, False


_ANONYMOUS_USER_SENTINELS = frozenset({"anonymous", "anonymous gifter"})


def twitch_user_lookup_allowed(username: str, *, anonymous: bool = False) -> bool:
    """Return False when a Twitch helix/users lookup should be skipped."""
    if anonymous:
        return False
    login = (username or "").strip()
    if not login:
        return False
    if " " in login:
        return False
    if login.lower() in _ANONYMOUS_USER_SENTINELS:
        return False
    return True


def parse_helix_users_login(
    url: str, params: Optional[dict] = None
) -> Optional[str]:
    """Extract login from a helix/users URL or query params."""
    if params and params.get("login") is not None:
        login = params.get("login")
        if isinstance(login, list):
            login = login[0] if login else ""
        return str(login).strip() or None
    try:
        parsed = urlparse(url)
        if "/helix/users" not in parsed.path:
            return None
        qs = parse_qs(parsed.query)
        logins = qs.get("login")
        if logins:
            return str(logins[0]).strip() or None
    except Exception:
        return None
    return None


def format_token_countdown(delta: timedelta) -> str:
    """Format a timedelta as a human-readable countdown (e.g. ``2h 14m 32s``)."""
    total = int(delta.total_seconds())
    if total <= 0:
        return "Due now"
    hours, rem = divmod(total, 3600)
    minutes, seconds = divmod(rem, 60)
    if hours > 0:
        return f"{hours}h {minutes}m {seconds}s"
    if minutes > 0:
        return f"{minutes}m {seconds}s"
    return f"{seconds}s"


def build_token_timing_fields(
    *,
    token_expiry: Optional[datetime],
    has_auth_token: bool,
) -> dict:
    """Countdown / clock fields for the Twitch settings tab token timers."""
    empty = {
        "token_refresh_countdown": "—",
        "token_refresh_at": "—",
        "token_expires_countdown": "—",
        "token_expires_at": "—",
        "token_refresh_due": False,
        "token_expired": False,
    }
    if not has_auth_token:
        return empty
    if not token_expiry:
        return {
            **empty,
            "token_refresh_countdown": "Unknown",
            "token_refresh_at": "Unknown",
            "token_expires_countdown": "Unknown",
            "token_expires_at": "Unknown",
        }
    now = datetime.now()
    refresh_at = token_expiry - TOKEN_PROACTIVE_REFRESH_BUFFER
    until_refresh = refresh_at - now
    until_expiry = token_expiry - now
    return {
        "token_refresh_countdown": format_token_countdown(until_refresh),
        "token_refresh_at": refresh_at.strftime("%Y-%m-%d %H:%M:%S"),
        "token_expires_countdown": format_token_countdown(until_expiry),
        "token_expires_at": token_expiry.strftime("%Y-%m-%d %H:%M:%S"),
        "token_refresh_due": until_refresh.total_seconds() <= 0,
        "token_expired": until_expiry.total_seconds() <= 0,
    }



_NEW_SUB_DEBOUNCE_SECONDS = 2.0

# twitchAPI retries a dropped EventSub websocket for about 255 s, then gives up while still
# saying "reconnecting". Past this, Mycelian stops trusting that flag and rebuilds the session.
EVENTSUB_LIBRARY_RECONNECT_MAX_SEC = 360.0
# Its delays between tries grow to 128 s. When the internet returns and it has been at it for
# longer than this, start a fresh session now rather than wait out the delay.
EVENTSUB_RESTART_AFTER_SEC = 10.0
# EventSubWebsocket.start() waits with no time limit for its first connect; this bounds it.
EVENTSUB_START_TIMEOUT_SEC = 300.0


def _is_network_error(exc: BaseException) -> bool:
    return isinstance(exc, (aiohttp.ClientConnectionError, asyncio.TimeoutError, TimeoutError, ConnectionError, OSError))
# Wait window for attaching a recipient name to a single gifted sub alert.
_SINGLE_GIFT_RECIPIENT_WAIT_SECONDS = _NEW_SUB_DEBOUNCE_SECONDS
_RECENT_GIFT_RECIPIENT_TTL_SECONDS = 5.0

# Pending qty==1 gifts waiting for a recipient name.
# Each entry: {alert, gifter_login, gifter_id, created_at, task, resolved}
_pending_single_gifts: list = []
_pending_single_gifts_lock = HubSafeLock()

# Recipients observed before the matching channel.subscription.gift event.
# Each entry: {recipient, gifter_login, gifter_id, ts, report, confirmed}. Twitch reports a gifted
# sub twice: in chat (with the gifter, unless anonymous) and as channel.subscribe (without).
# "report" says which one it was ("chat" / "subscribe"), "confirmed" = both seen.
_recent_gift_recipients: list = []
# Recipients already given to an alert, so that their second report isn't used for another gift.
_attached_gift_recipients: list = []
_recent_gift_recipients_lock = HubSafeLock()


def _normalize_gift_match_key(value: Optional[str]) -> str:
    return str(value or "").strip().lower()


def _prune_recent_gift_recipients(now: Optional[float] = None) -> None:
    """Drop expired recent-recipient entries. Caller must hold the lock."""
    cutoff = (now if now is not None else time.time()) - _RECENT_GIFT_RECIPIENT_TTL_SECONDS
    for entries in (_recent_gift_recipients, _attached_gift_recipients):
        while entries and entries[0]["ts"] < cutoff:
            entries.pop(0)


def _other_report_of_gift(entries: list, recipient: str, has_gifter: bool, report: str = "") -> Optional[dict]:
    """The entry for the same gifted sub from Twitch's other report.

    Without knowing which reports they are: one names the gifter, one doesn't.
    """
    for entry in entries:
        if entry.get("confirmed") or (
            _normalize_gift_match_key(entry.get("recipient")) != _normalize_gift_match_key(recipient)
        ):
            continue
        if report and entry.get("report"):
            other = entry["report"] != report
        else:
            other = bool(entry.get("gifter_login") or entry.get("gifter_id")) != has_gifter
        if other:
            return entry
    return None


def _gifter_keys_match(
    pending_login: Optional[str],
    pending_id: Optional[str],
    note_login: Optional[str],
    note_id: Optional[str],
) -> bool:
    """True when gifter identity overlaps, or when either side lacks gifter info."""
    p_login = _normalize_gift_match_key(pending_login)
    p_id = _normalize_gift_match_key(pending_id)
    n_login = _normalize_gift_match_key(note_login)
    n_id = _normalize_gift_match_key(note_id)
    if not n_login and not n_id:
        return True
    if not p_login and not p_id:
        return True
    if p_id and n_id and p_id == n_id:
        return True
    if p_login and n_login and p_login == n_login:
        return True
    return False


def _matching_gifts(entries: list, gifter_login: Optional[str], gifter_id: Optional[str]) -> list:
    """Entries of this gifter; when none names them, those whose gifter is unknown."""
    matches = [
        entry
        for entry in entries
        if _gifter_keys_match(
            gifter_login, gifter_id, entry.get("gifter_login"), entry.get("gifter_id")
        )
    ]
    if gifter_login or gifter_id:
        named = [e for e in matches if e.get("gifter_login") or e.get("gifter_id")]
        return named or matches
    return matches


def _take_matching_recent_recipient(
    gifter_login: Optional[str] = None,
    gifter_id: Optional[str] = None,
) -> str:
    """Pop and return the best matching recent recipient, or empty string."""
    with _recent_gift_recipients_lock:
        _prune_recent_gift_recipients()
        matches = _matching_gifts(_recent_gift_recipients, gifter_login, gifter_id)
        if len(matches) != 1:
            return ""
        entry = matches[0]
        _recent_gift_recipients.remove(entry)
        entry["ts"] = time.time()
        _attached_gift_recipients.append(entry)
        return str(entry.get("recipient") or "").strip()


def _attach_recipient_to_pending_gift(
    recipient: str,
    *,
    gifter_login: Optional[str] = None,
    gifter_id: Optional[str] = None,
) -> bool:
    """Attach recipient to a waiting qty==1 gift alert. Returns True if attached."""
    recipient = str(recipient or "").strip()
    if not recipient:
        return False
    with _pending_single_gifts_lock:
        waiting = [
            entry
            for entry in _pending_single_gifts
            if not entry.get("resolved") and entry.get("alert") is not None
        ]
        matches = _matching_gifts(waiting, gifter_login, gifter_id)
        if len(matches) != 1:
            if len(matches) > 1:
                logger.debug(
                    "Skipping gift recipient attach for %s: ambiguous pending gifts",
                    recipient,
                )
            return False
        entry = matches[0]
        alert = entry.get("alert")
        alert.recipient = recipient
        entry["resolved"] = True
        task = entry.get("task")
        if task is not None and not task.done():
            task.cancel()
        logger.debug(
            "Attached gift recipient %s to pending giftsub alert %s",
            recipient,
            getattr(alert, "alert_id", ""),
        )
        return True


def note_gift_recipient(
    recipient: str,
    *,
    gifter_login: Optional[str] = None,
    gifter_id: Optional[str] = None,
    report: str = "",
) -> bool:
    """
    Record a gift recipient for single-gift alert text.

    If a pending qty==1 giftsub is waiting, attach immediately and finalize.
    Otherwise buffer briefly so a later gift event can pick it up.
    Returns True if attached to a pending alert.

    Called twice per gifted sub (*report* "chat" for the chat notice and "subscribe" for
    channel.subscribe, in any order); the second report only adds the gifter's name when the
    first had none.
    """
    recipient = str(recipient or "").strip()
    if not recipient:
        return False

    has_gifter = bool(gifter_login or gifter_id)
    with _recent_gift_recipients_lock:
        _prune_recent_gift_recipients()
        used = _other_report_of_gift(_attached_gift_recipients, recipient, has_gifter, report)
        if used is not None:
            used["confirmed"] = True
            return False
        waiting = _other_report_of_gift(_recent_gift_recipients, recipient, has_gifter, report)
        if waiting is not None:
            _recent_gift_recipients.remove(waiting)  # back below, as one entry
            if not has_gifter:
                gifter_login, gifter_id = waiting.get("gifter_login"), waiting.get("gifter_id")
    entry = {
        "recipient": recipient,
        "gifter_login": gifter_login,
        "gifter_id": str(gifter_id) if gifter_id else None,
        "ts": time.time(),
        "report": report,
        "confirmed": waiting is not None,
    }

    if _attach_recipient_to_pending_gift(
        recipient, gifter_login=gifter_login, gifter_id=gifter_id
    ):
        with _recent_gift_recipients_lock:
            _attached_gift_recipients.append(entry)
        # Finalize any resolved pending gifts that cancelled their wait task.
        _finalize_resolved_pending_single_gifts()
        return True

    with _recent_gift_recipients_lock:
        _recent_gift_recipients.append(entry)
    return False


def _finalize_resolved_pending_single_gifts() -> None:
    """Queue any pending single gifts that already have a recipient attached."""
    to_finalize = []
    with _pending_single_gifts_lock:
        remaining = []
        for entry in _pending_single_gifts:
            if entry.get("resolved") and entry.get("alert") is not None:
                to_finalize.append(entry)
            else:
                remaining.append(entry)
        _pending_single_gifts[:] = remaining
    for entry in to_finalize:
        _release_single_gift(entry)


def _duration_months_of(meta: Any) -> int:
    """``duration_months`` from an EventSub event / notice metadata (object or dict); 0 if missing."""
    if meta is None:
        return 0
    value = meta.get("duration_months") if isinstance(meta, dict) else getattr(meta, "duration_months", None)
    try:
        months = int(value)
    except (TypeError, ValueError):
        return 0
    return months if months > 0 else 0


def _show_sub_duration() -> bool:
    """App Settings → Activity Feed → Show multi-month subs (plain feed text follows it)."""
    try:
        from .uiwindows.activity_feed import show_sub_duration

        return show_sub_duration()
    except Exception:
        return True


# ---- multi-month gifts
# channel.subscription.gift (the gift alert) has no duration_months. The chat
# notification sub_gift (one per gifted sub, community gift bombs included) has it.
# Notices are kept briefly and matched to the gift alert by gifter + tier (+ recipient
# for single gifts, + community_gift_id for bombs). A notice that arrives after the
# alert updates the stored alert and its Activity Feed item in place. A bomb only gets
# a duration when every gift in it reported the same one.
_GIFT_DURATION_NOTICE_TTL_SECONDS = 30.0
_GIFT_DURATION_WATCH_SECONDS = 60.0
_gift_duration_lock = HubSafeLock()
# {gifter_login, gifter_id, anonymous, tier, duration, community_gift_id, recipient, ts}
_gift_duration_notices: list = []
# Gift alerts emitted before their notices: {alert, gifter_login, gifter_id, anonymous,
# tier, qty, recipient, community_gift_id, ts}
_gift_duration_watchers: list = []
# alert_id -> gifter keys, from channel.subscription.gift until the alert is emitted.
_gift_alert_gifters: Dict[str, dict] = {}


def _note_gift_alert_gifter(
    alert_id: str, *, gifter_login: Optional[str], gifter_id: Optional[str]
) -> None:
    with _gift_duration_lock:
        _prune_gift_durations(time.time())
        _gift_alert_gifters[str(alert_id)] = {
            "gifter_login": gifter_login,
            "gifter_id": str(gifter_id) if gifter_id else None,
            "ts": time.time(),
        }


def _prune_gift_durations(now: float) -> None:
    """Drop expired notices / watchers. Caller holds _gift_duration_lock."""
    notice_cutoff = now - _GIFT_DURATION_NOTICE_TTL_SECONDS
    watch_cutoff = now - _GIFT_DURATION_WATCH_SECONDS
    _gift_duration_notices[:] = [n for n in _gift_duration_notices if n["ts"] >= notice_cutoff]
    _gift_duration_watchers[:] = [w for w in _gift_duration_watchers if w["ts"] >= watch_cutoff]
    for key in [k for k, v in _gift_alert_gifters.items() if v.get("ts", 0) < watch_cutoff]:
        _gift_alert_gifters.pop(key, None)


def _gift_duration_gifter_matches(notice: dict, target: dict) -> bool:
    """Same gifter: both anonymous, or the same user id (or login when an id is missing)."""
    if bool(notice.get("anonymous")) != bool(target.get("anonymous")):
        return False
    if target.get("anonymous"):
        return True
    n_id = _normalize_gift_match_key(notice.get("gifter_id"))
    t_id = _normalize_gift_match_key(target.get("gifter_id"))
    if n_id and t_id:
        return n_id == t_id
    n_login = _normalize_gift_match_key(notice.get("gifter_login"))
    t_login = _normalize_gift_match_key(target.get("gifter_login"))
    return bool(n_login and t_login and n_login == t_login)


def _match_gift_duration(target: dict) -> tuple:
    """("done", months, used_notices) or ("wait", 0, []). Caller holds the lock."""
    candidates = [
        n
        for n in _gift_duration_notices
        if n.get("tier") == target.get("tier") and _gift_duration_gifter_matches(n, target)
    ]
    qty = int(target.get("qty") or 1)
    if qty <= 1:
        recipient = _normalize_gift_match_key(target.get("recipient"))
        if recipient:
            exact = [n for n in candidates if _normalize_gift_match_key(n.get("recipient")) == recipient]
            if exact:
                return "done", exact[0]["duration"], [exact[0]]
            # Never take a notice that names someone else.
            candidates = [n for n in candidates if not n.get("recipient")]
        pool = [n for n in candidates if not n.get("community_gift_id")] or candidates
        if len(pool) == 1 or (pool and len({n["duration"] for n in pool}) == 1):
            return "done", pool[0]["duration"], [pool[0]]
        return "wait", 0, []
    community_id = target.get("community_gift_id")
    if not community_id:
        ids = {n["community_gift_id"] for n in candidates if n.get("community_gift_id")}
        if len(ids) != 1:
            return "wait", 0, []
        community_id = ids.pop()
        target["community_gift_id"] = community_id
    group = [n for n in candidates if n.get("community_gift_id") == community_id][:qty]
    if len(group) < qty:
        return "wait", 0, []
    durations = {n["duration"] for n in group}
    return "done", (group[0]["duration"] if len(durations) == 1 else 0), group


def _drop_gift_notices(used: list) -> None:
    """Remove matched notices so a later gift can't reuse them. Caller holds the lock."""
    used_ids = {id(n) for n in used}
    _gift_duration_notices[:] = [n for n in _gift_duration_notices if id(n) not in used_ids]


def _gift_duration_at_emit(alert: alertutils.AlertObj) -> int:
    """Months of a gift alert from the sub_gift notices seen so far (0 = none / not yet).

    When the notices haven't all arrived, the alert waits (briefly) for them and is
    updated in place by :func:`note_gift_duration`.
    """
    alert_id = str(getattr(alert, "alert_id", "") or "")
    anonymous = bool(getattr(alert, "anonymous", False))
    with _gift_duration_lock:
        now = time.time()
        _prune_gift_durations(now)
        gifter = _gift_alert_gifters.pop(alert_id, None) or {}
        target = {
            "alert": alert,
            "gifter_login": None if anonymous else gifter.get("gifter_login"),
            "gifter_id": None if anonymous else gifter.get("gifter_id"),
            "anonymous": anonymous,
            "tier": int(getattr(alert, "tier", 1) or 1),
            "qty": int(getattr(alert, "gift_qty", 1) or 1),
            "recipient": str(getattr(alert, "recipient", "") or "").strip() or None,
            "community_gift_id": None,
            "ts": now,
        }
        if not anonymous and not (target["gifter_login"] or target["gifter_id"]):
            return 0  # no gifter to match on
        status, months, used = _match_gift_duration(target)
        if status == "done":
            _drop_gift_notices(used)
            return months if months > 1 else 0
        _gift_duration_watchers.append(target)
    return 0


def note_gift_duration(
    *,
    gifter_login: Optional[str] = None,
    gifter_id: Optional[str] = None,
    anonymous: bool = False,
    tier: int = 1,
    duration_months: int = 0,
    community_gift_id: Optional[str] = None,
    recipient: Optional[str] = None,
) -> int:
    """Record one chat-notification sub_gift and finish any gift alert waiting for it.

    Returns how many emitted gift alerts got a multi-month duration from it.
    """
    months = int(duration_months or 0)
    if months < 1:
        return 0
    updates = []
    with _gift_duration_lock:
        now = time.time()
        _prune_gift_durations(now)
        _gift_duration_notices.append(
            {
                "gifter_login": None if anonymous else gifter_login,
                "gifter_id": None if anonymous else (str(gifter_id) if gifter_id else None),
                "anonymous": bool(anonymous),
                "tier": int(tier or 1),
                "duration": months,
                "community_gift_id": str(community_gift_id) if community_gift_id else None,
                "recipient": str(recipient or "").strip() or None,
                "ts": now,
            }
        )
        for watcher in list(_gift_duration_watchers):
            status, found, used = _match_gift_duration(watcher)
            if status != "done":
                continue
            _gift_duration_watchers.remove(watcher)
            _drop_gift_notices(used)
            if found > 1:
                updates.append((watcher["alert"], found))
    for alert, found in updates:
        _apply_late_gift_duration(alert, found)
    return len(updates)


def _giftsub_feed_message(alert: alertutils.AlertObj) -> str:
    from .uiwindows.activity_feed_model import giftsub_message

    return giftsub_message(
        alert.username or "Anonymous",
        getattr(alert, "tier", 1) or 1,
        int(getattr(alert, "gift_qty", 0) or 0) or 1,
        str(getattr(alert, "recipient", "") or "").strip() or None,
        getattr(alert, "duration_months", 0),
        show_duration=_show_sub_duration(),
    )


def _apply_late_gift_duration(alert: alertutils.AlertObj, months: int) -> None:
    """A gift's months arrived after its alert: update the stored alert and the feed item."""
    alert.duration_months = months
    if not _twitch_alerts_enabled():
        return
    alert_id = str(getattr(alert, "alert_id", "") or "")
    logger.debug("Gift alert %s covers %s months (late notice)", alert_id, months)
    try:
        stored = alertutils.alert_state_manager.get_stored_alert_by_id(alert_id)
        if isinstance(stored, dict):
            stored = dict(stored)
            stored["duration_months"] = months
            alertutils.alert_state_manager.store_completed_alert(alert_id, stamp_current(stored))
    except Exception as e:
        logger.debug("Could not store gift duration for %s: %s", alert_id, e)
    try:
        from .uiwindows.activity_feed import update_alert_in_feed

        update_alert_in_feed(
            alert_id, duration_months=months, message=_giftsub_feed_message(alert)
        )
    except Exception as e:
        logger.debug("Could not update gift duration in the feed for %s: %s", alert_id, e)
    try:
        engine = getattr(web_engine, "web_engine_instance", None)
        if engine is not None:
            engine.giftsub_duration_update(alert_id, months)
    except Exception as e:
        logger.debug("Could not tell overlays the gift duration for %s: %s", alert_id, e)


def _emit_giftsub_alert_and_instant(alert: alertutils.AlertObj) -> None:
    """Queue a giftsub alert, add to activity feed, and emit instant_alert."""
    months = _gift_duration_at_emit(alert)
    if months > 1:
        alert.duration_months = months
    _queue_twitch_alert(alert)
    recipient = str(getattr(alert, "recipient", "") or "").strip()
    gift_qty = int(getattr(alert, "gift_qty", 0) or 0)
    tier = getattr(alert, "tier", 1) or 1
    duration_months = int(getattr(alert, "duration_months", 0) or 0)
    _add_twitch_alert_to_feed(
        alert_type="Giftsub",
        message=_giftsub_feed_message(alert),
        badge_type="giftsub",
        timestamp=str(int(alert.timestamp)),
        tier=tier,
        alert_id=alert.alert_id,
        gift_qty=gift_qty,
        recipient=recipient or None,
        duration_months=duration_months if duration_months > 1 else None,
    )
    try:
        alert_data = {
            "type": "giftsub",
            "username": alert.username,
            "anonymous": bool(getattr(alert, "anonymous", False)),
            "tier": alert.tier,
            "gift_qty": alert.gift_qty,
            "recipient": recipient,
            "duration_months": duration_months,
            "alert_id": alert.alert_id,
            "timestamp": alert.timestamp,
        }
        _send_twitch_instant_alert(alert_data)
        logger.debug(
            "Sent instant alert for giftsub: %s (recipient=%s)",
            alert.username,
            recipient or "-",
        )
    except Exception as e:
        logger.error(
            "Error sending instant alert for giftsub: %s", str(e), exc_info=True
        )


def _tell_chatbot_about_gift(alert: alertutils.AlertObj, chatbot_data: Optional[Dict[str, Any]]) -> None:
    if not chatbot_data:
        return
    recipient = str(getattr(alert, "recipient", "") or "").strip()
    _notify_chatbot_event(EventType.GIFT_SUBSCRIPTION, {
        **chatbot_data, "recipient": recipient, "recipient_name": recipient})


def _release_single_gift(entry: dict) -> None:
    """Send a single gift's alert and chatbot reply, now that the recipient is known (or won't be).

    The recipient can arrive with another notification; the gift keeps its own event id.
    """
    event = entry.get("event")
    with event_scope(event) if event is not None else nullcontext():
        try:
            _emit_giftsub_alert_and_instant(entry["alert"])
        finally:
            _tell_chatbot_about_gift(entry["alert"], entry.get("chatbot_data"))


def _clear_pending_single_gifts_for_tests() -> None:
    """Reset single-gift correlation state (unit tests only)."""
    with _pending_single_gifts_lock:
        for entry in _pending_single_gifts:
            task = entry.get("task")
            if task is not None and not task.done():
                task.cancel()
        _pending_single_gifts.clear()
    with _recent_gift_recipients_lock:
        _recent_gift_recipients.clear()
        _attached_gift_recipients.clear()
    with _gift_duration_lock:
        _gift_duration_notices.clear()
        _gift_duration_watchers.clear()
        _gift_alert_gifters.clear()


async def _wait_and_emit_single_giftsub(entry: dict) -> None:
    """Wait briefly for a recipient, then queue the giftsub alert."""
    try:
        await asyncio.sleep(_SINGLE_GIFT_RECIPIENT_WAIT_SECONDS)
    except asyncio.CancelledError:
        # Recipient attached early; finalize outside the wait.
        pass

    alert = entry.get("alert")
    should_emit = False
    with _pending_single_gifts_lock:
        if entry in _pending_single_gifts:
            _pending_single_gifts.remove(entry)
            should_emit = alert is not None
            entry["resolved"] = True

    if should_emit and alert is not None:
        if not (getattr(alert, "recipient", "") or "").strip():
            logger.debug(
                "Single giftsub %s timed out without recipient; emitting without name",
                getattr(alert, "alert_id", ""),
            )
        _release_single_gift(entry)


def begin_single_gift_wait(
    alert: alertutils.AlertObj,
    *,
    gifter_login: Optional[str] = None,
    gifter_id: Optional[str] = None,
    chatbot_data: Optional[Dict[str, Any]] = None,
) -> bool:
    """
    Hold a qty==1 giftsub briefly to attach a recipient name.

    *chatbot_data* is the gift's chatbot event. It goes out with the alert, recipient included.

    Returns True if a recent recipient was already available (alert emitted now).
    Returns False if a wait was started (or alert emitted immediately on failure
    to schedule the wait).
    """
    entry = {
        "alert": alert,
        "gifter_login": gifter_login,
        "gifter_id": str(gifter_id) if gifter_id else None,
        "created_at": time.time(),
        "task": None,
        "resolved": False,
        "chatbot_data": chatbot_data,
        "event": current_event(),
    }
    recipient = _take_matching_recent_recipient(gifter_login, gifter_id)
    if recipient:
        alert.recipient = recipient
        _release_single_gift(entry)
        return True

    try:
        loop = asyncio.get_running_loop()
        task = loop.create_task(_wait_and_emit_single_giftsub(entry))
        entry["task"] = task
        with _pending_single_gifts_lock:
            _pending_single_gifts.append(entry)
        return False
    except RuntimeError:
        # No running loop (tests / unexpected context): emit without waiting.
        _release_single_gift(entry)
        return True


def _badge_field(badge, name: str):
    value = getattr(badge, name, None)
    if value is None and isinstance(badge, dict):
        value = badge.get(name)
    return value


def _parse_badge_months(badge) -> Optional[int]:
    """Parse months from an EventSub chat badge.

    Prefer ``info`` (Twitch: months subscribed for subscriber badges), then ``id``.
    """
    for candidate in (_badge_field(badge, "info"), _badge_field(badge, "id")):
        if candidate is None or candidate == "":
            continue
        try:
            return int(str(candidate).split(",")[0].strip())
        except (TypeError, ValueError):
            continue
    return None


def _subscriber_months_from_badges(badges) -> Optional[int]:
    """Return subscriber-badge months when > 1 (safe definitive returning sub)."""
    if not badges:
        return None
    for badge in badges:
        if _badge_field(badge, "set_id") != "subscriber":
            continue
        months = _parse_badge_months(badge)
        if months is not None and months > 1:
            return months
    return None


def _harvest_chat_badges_into_subscriber_registry(
    badges,
    *,
    user_id=None,
    user_login=None,
) -> None:
    """Record ever-subscribed users from ``channel.chat.message`` badges.

    EventSub badge shape: ``{set_id, id, info}``. For ``subscriber``, ``info`` is
    months subscribed. ``founder`` also means ever-subscribed.

    Month-1 subscriber badges are recorded only when no new-sub debounce is
    pending for that user, so a brand-new sub who chats within the debounce
    window does not get falsely suppressed.
    """
    if not badges:
        return

    from .twitch_subscriber_registry import get_subscriber_registry

    registry = get_subscriber_registry()
    founder = False
    subscriber_months: Optional[int] = None

    for badge in badges:
        set_id = _badge_field(badge, "set_id")
        if set_id == "founder":
            founder = True
        elif set_id == "subscriber":
            months = _parse_badge_months(badge)
            if months is not None:
                subscriber_months = (
                    months
                    if subscriber_months is None
                    else max(subscriber_months, months)
                )
            elif subscriber_months is None:
                # Badge present but months unparseable — still a current sub.
                subscriber_months = 1

    if founder:
        registry.cancel_pending(user_id)
        _record_known_subscriber(
            user_id=user_id,
            user_login=user_login,
            source="chat.badge.founder",
            cumulative_months=subscriber_months,
        )
        return

    if subscriber_months is None:
        return

    if subscriber_months > 1:
        registry.cancel_pending(user_id)
        _record_known_subscriber(
            user_id=user_id,
            user_login=user_login,
            source="chat.badge.subscriber",
            cumulative_months=subscriber_months,
        )
        return

    # months == 1: record only when not racing a pending channel.subscribe alert
    if not registry.has_pending(user_id):
        _record_known_subscriber(
            user_id=user_id,
            user_login=user_login,
            source="chat.badge.subscriber",
            cumulative_months=1,
        )


def _record_known_subscriber(
    user_id=None,
    user_login=None,
    *,
    source: str = "",
    cumulative_months=None,
) -> None:
    try:
        from .twitch_subscriber_registry import get_subscriber_registry

        get_subscriber_registry().record(
            user_id=user_id,
            user_login=user_login,
            source=source,
            cumulative_months=cumulative_months,
        )
    except Exception as e:
        logger.debug("Failed to record known subscriber: %s", e)


async def _emit_connector_new_sub(
    *,
    tier,
    username: str,
    message: str = "",
    user_id=None,
    is_gift: bool = False,
) -> None:
    """Emit connector event for a confirmed new sub (on_new_sub is not wrapped)."""
    try:
        from .connector_core import EventData
        from .connector_integration import publish_connector_event

        event_data = EventData.from_twitch_sub(
            tier=tier,
            username=username,
            message=message or "",
            months=1,
            user_id=user_id,
            is_gift=bool(is_gift),
        )
        publish_connector_event("twitch", event_data)
    except Exception as e:
        logger.error("Error emitting connector new-sub event: %s", e, exc_info=True)


async def _emit_connector_resub(
    *,
    tier,
    username: str,
    message: str = "",
    months: int = 1,
    streak_months: int = 0,
    user_id=None,
) -> None:
    """Emit connector event for a resub that passed on_sub's de-duplication."""
    try:
        from .connector_core import EventData
        from .connector_integration import publish_connector_event

        event_data = EventData.from_twitch_resub(
            tier=tier,
            username=username,
            message=message or "",
            months=months,
            streak_months=streak_months or 0,
            user_id=user_id,
        )
        publish_connector_event("twitch", event_data)
    except Exception as e:
        logger.error("Error emitting connector resub event: %s", e, exc_info=True)


class TwitchSessionNotReadyError(Exception):
    """Helix call cannot run yet (missing auth or Twitch library client)."""


class TwitchPermissionError(Exception):
    """Twitch returned 403 Forbidden (e.g. endpoint requires Affiliate/Partner).

    This is an expected condition for some accounts, not an auth failure, so
    callers can treat it quietly instead of logging it as an error.
    """


# Global flag to track initialization status
_initialized = False
_init_lock = HubSafeLock()
_staging_complete = threading.Event()

# Global flag to track Twitch API connection status
twitch_connected = False


_EPHEMERAL_HELIX_TIMEOUT_SEC = 15.0


@asynccontextmanager
async def _ephemeral_client_session():
    """Short-lived Helix client; enable_cleanup_closed avoids pending tasks on Py 3.13."""
    connector = aiohttp.TCPConnector(enable_cleanup_closed=True)
    # Bounded: aiohttp's default is 300s, and one stuck call holds up every
    # overlay request queued behind it on the Twitch API worker.
    timeout = aiohttp.ClientTimeout(total=_EPHEMERAL_HELIX_TIMEOUT_SEC)
    async with aiohttp.ClientSession(connector=connector, timeout=timeout) as session:
        yield session


def _helix_session_usable(session) -> bool:
    """True when an aiohttp session can be used on the current running loop."""
    if session is None:
        return False
    try:
        if getattr(session, "closed", False):
            return False
    except Exception:
        return False
    try:
        running = asyncio.get_running_loop()
    except RuntimeError:
        return False
    session_loop = getattr(session, "_loop", None)
    if session_loop is None:
        connector = getattr(session, "connector", None)
        session_loop = getattr(connector, "_loop", None) if connector is not None else None
    if session_loop is not None and (
        session_loop.is_closed() or session_loop is not running
    ):
        return False
    return True


_RAID_LOOKUP_TIMEOUT_SECONDS = 3.0
_CHEER_BITS_CACHE_TTL = 10.0
_cheer_bits_cache: dict[str, dict[str, Any]] = {}

_ALERT_USER_MESSAGE_CACHE_TTL = 30.0
_alert_user_message_cache: dict[str, float] = {}


def _alert_user_message_cache_key(user_id: str, message_text: str) -> str:
    return f"{user_id}:{(message_text or '').strip()}"


def _prune_alert_user_message_cache() -> None:
    now = time.time()
    expired = [k for k, v in _alert_user_message_cache.items() if v <= now]
    for key in expired:
        _alert_user_message_cache.pop(key, None)


def register_alert_user_message(user_id: str, message_text: str) -> None:
    """Mark a chat message body as originating from an alert user message."""
    text = (message_text or "").strip()
    if not user_id or not text:
        return
    _prune_alert_user_message_cache()
    _alert_user_message_cache[
        _alert_user_message_cache_key(user_id, text)
    ] = time.time() + _ALERT_USER_MESSAGE_CACHE_TTL


def is_alert_user_message(user_id: str, message_text: str) -> bool:
    _prune_alert_user_message_cache()
    expiry = _alert_user_message_cache.get(
        _alert_user_message_cache_key(user_id, message_text)
    )
    return expiry is not None and expiry > time.time()


def _utf16_length(text: str) -> int:
    """Length as JavaScript counts it: an emoji is two. Overlays cut messages with these numbers."""
    return len(text) + sum(1 for char in text if char > "\uffff")


def subscription_emotes_to_json(emotes, text: str = "") -> Optional[list]:
    """Convert EventSub subscription message.emotes to JSON-serializable list.

    Twitch counts the positions in UTF-8 bytes of ``text``, the last byte included; the result
    counts like JavaScript."""
    if not emotes:
        return None
    raw = (text or "").encode("utf-8", "surrogatepass")

    def js_length(end_byte: int) -> int:
        before = raw[:max(0, end_byte)].decode("utf-8", "ignore")
        return _utf16_length(before) + max(0, end_byte - len(raw))

    out = []
    for emote in emotes:
        if isinstance(emote, dict):
            begin = emote.get("begin")
            end = emote.get("end")
            emote_id = emote.get("id")
        else:
            begin = getattr(emote, "begin", None)
            end = getattr(emote, "end", None)
            emote_id = getattr(emote, "id", None)
        if begin is None or end is None or emote_id is None:
            continue
        begin, end = int(begin), int(end)
        out.append({"begin": js_length(begin), "end": js_length(end + 1) - 1, "id": str(emote_id)})
    return out if out else None


def _fragment_attr(fragment: Any, name: str, default: Any = None) -> Any:
    if isinstance(fragment, dict):
        return fragment.get(name, default)
    return getattr(fragment, name, default)


def _nested_attr(obj: Any, *names: str) -> Any:
    if obj is None:
        return None
    for name in names:
        if isinstance(obj, dict):
            value = obj.get(name)
        else:
            value = getattr(obj, name, None)
        if value not in (None, ""):
            return value
    return None


def serialize_chat_message_fragments(
    fragments,
) -> tuple[Optional[list], Optional[str]]:
    """Serialize channel.chat.message fragments for the overlay.

    Returns ``(fragments, gif_url)`` where ``gif_url`` is the first GIF asset
    URL (unmodified). Missing/empty fragments yield ``(None, None)``.
    """
    if not fragments:
        return None, None

    result: list[dict[str, Any]] = []
    gif_url: Optional[str] = None
    for fragment in fragments:
        text = _fragment_attr(fragment, "text", "") or ""
        frag_type = _fragment_attr(fragment, "type", None) or "text"
        entry: dict[str, Any] = {"text": text, "type": frag_type}

        gif_obj = _fragment_attr(fragment, "gif")
        url = _nested_attr(gif_obj, "url") or _fragment_attr(fragment, "url") or ""
        if isinstance(url, str):
            gif_asset_url = url
        elif url:
            gif_asset_url = str(url)
        else:
            gif_asset_url = ""

        if frag_type == "gif" or gif_obj or gif_asset_url:
            entry["type"] = "gif"
            if gif_asset_url:
                entry["url"] = gif_asset_url
                if gif_url is None:
                    gif_url = gif_asset_url
            gif_id = _nested_attr(gif_obj, "gif_id", "id")
            if gif_id not in (None, ""):
                entry["gif_id"] = str(gif_id)
        elif frag_type == "emote" or _fragment_attr(fragment, "emote"):
            emote = _fragment_attr(fragment, "emote")
            entry["type"] = "emote"
            entry["emote_id"] = _nested_attr(emote, "id")
            entry["emote_name"] = _nested_attr(emote, "name")
        elif frag_type == "cheermote" or _fragment_attr(fragment, "cheermote"):
            cheermote = _fragment_attr(fragment, "cheermote")
            entry["type"] = "cheermote"
            bits = _nested_attr(cheermote, "bits")
            tier = _nested_attr(cheermote, "tier")
            entry["bits"] = int(bits or 0)
            entry["tier"] = int(tier or 1)
        elif frag_type == "mention" or _fragment_attr(fragment, "mention"):
            mention = _fragment_attr(fragment, "mention")
            entry["type"] = "mention"
            entry["user_id"] = _nested_attr(mention, "user_id")
            entry["user_name"] = _nested_attr(mention, "user_name")

        result.append(entry)

    return result, gif_url


def serialize_bits_message_fragments(fragments) -> list:
    """Serialize channel.bits.use message fragments for alert overlay rendering."""
    if not fragments:
        return []
    result = []
    for fragment in fragments:
        frag_type = getattr(fragment, "type", None) or "text"
        text = getattr(fragment, "text", "") or ""
        entry: dict[str, Any] = {"type": frag_type, "text": text}

        if frag_type == "cheermote" or (
            hasattr(fragment, "cheermote") and fragment.cheermote
        ):
            entry["type"] = "cheermote"
            cm = fragment.cheermote
            entry["prefix"] = str(getattr(cm, "prefix", "") or "") if cm else ""
            entry["bits"] = int(getattr(cm, "bits", 0) or 0) if cm else 0
            entry["tier"] = int(getattr(cm, "tier", 1) or 1) if cm else 1
        elif frag_type == "emote" or (hasattr(fragment, "emote") and fragment.emote):
            entry["type"] = "emote"
            em = fragment.emote
            entry["emote_id"] = str(getattr(em, "id", "") or "") if em else ""
            if em and hasattr(em, "emote_set_id"):
                entry["emote_set_id"] = str(getattr(em, "emote_set_id", "") or "")
        result.append(entry)
    return result


def extract_emotes_positions_from_fragments(
    message_text: str, fragments
) -> Optional[list]:
    """Build subscription-style emote position list from bits message fragments.

    Positions count like JavaScript, for the overlays (see ``_utf16_length``)."""
    if not fragments or not message_text:
        return None
    emotes = []
    char_pos = 0
    for fragment in fragments:
        text = getattr(fragment, "text", "") or ""
        length = _utf16_length(text)
        frag_type = getattr(fragment, "type", None) or "text"
        if frag_type == "emote" or (hasattr(fragment, "emote") and fragment.emote):
            em = fragment.emote
            emote_id = getattr(em, "id", None) if em else None
            if emote_id is not None:
                emotes.append(
                    {
                        "begin": char_pos,
                        "end": char_pos + length - 1,
                        "id": str(emote_id),
                    }
                )
        char_pos += length
    return emotes if emotes else None


def _cheer_cache_key(user_id: str, bits: int, text: str) -> str:
    return f"{user_id}:{bits}:{(text or '').strip()}"


def _prune_cheer_bits_cache() -> None:
    now = time.time()
    expired = [k for k, v in _cheer_bits_cache.items() if v.get("expires", 0) < now]
    for key in expired:
        _cheer_bits_cache.pop(key, None)


def _store_cheer_bits_message(
    user_id: str,
    bits: int,
    text: str,
    fragments: Optional[list],
    emotes: Optional[list],
) -> None:
    _prune_cheer_bits_cache()
    _cheer_bits_cache[_cheer_cache_key(user_id, bits, text)] = {
        "text": text,
        "fragments": fragments,
        "emotes": emotes,
        "expires": time.time() + _CHEER_BITS_CACHE_TTL,
    }
    register_alert_user_message(user_id, text)


def _cheer_bits_message(user_id: str, bits: int, text: str) -> Optional[dict]:
    """The emotes of a cheer with exactly this text (channel.cheer only has the text)."""
    _prune_cheer_bits_cache()
    return _cheer_bits_cache.get(_cheer_cache_key(user_id, bits, text))


def _subscription_message_emotes(message) -> Optional[list]:
    if not message:
        return None
    return subscription_emotes_to_json(getattr(message, "emotes", None), getattr(message, "text", None) or "")


def _apply_bits_message_to_alert(alert, message_obj) -> None:
    if not message_obj:
        return
    text = getattr(message_obj, "text", None) or ""
    fragments = getattr(message_obj, "fragments", None)
    alert.message = text
    if fragments:
        alert.fragments = serialize_bits_message_fragments(fragments)
        alert.emotes = extract_emotes_positions_from_fragments(text, fragments)
    else:
        alert.fragments = None
        alert.emotes = None


def _power_up_type_token(power_up) -> str:
    """Lowercase EventSub power-up type, including enum values."""
    if power_up is None:
        return ""
    if isinstance(power_up, dict):
        raw = power_up.get("type")
    else:
        raw = getattr(power_up, "type", None)
    if raw is None:
        return ""
    value = getattr(raw, "value", None)
    if isinstance(value, str) and value.strip():
        raw = value
    token = str(raw).strip().lower()
    if "." in token:
        token = token.rsplit(".", 1)[-1]
    return token.replace("-", "_").replace(" ", "_")


def _bits_use_power_up_label(event) -> str:
    """Readable Power-up name for a channel.bits.use event; "" for a plain cheer.

    Built-in Power-ups carry power_up.type (message_effect, celebration,
    gigantify_an_emote). Custom Power-Ups come as type custom_power_up with a
    custom_power_up.title (twitchAPI drops it unless twitch_eventsub_patch ran).
    """
    token = _power_up_type_token(getattr(event, "power_up", None))
    if token:
        return token.replace("_", " ").title()
    event_type = str(getattr(event, "type", "") or "").strip().lower()
    if event_type.rsplit(".", 1)[-1] != "custom_power_up":
        return ""
    custom = getattr(event, "custom_power_up", None)
    if isinstance(custom, dict):
        title = custom.get("title")
    else:
        title = getattr(custom, "title", None)
    title = str(title or "").strip()
    return title or "Custom Power-up"


def _power_up_emote_identity(power_up) -> tuple[str, str]:
    """Return (emote id, emote name) from a bits-use power-up."""
    if power_up is None:
        return "", ""
    if isinstance(power_up, dict):
        emote = power_up.get("emote")
    else:
        emote = getattr(power_up, "emote", None)
    if isinstance(emote, dict):
        return str(emote.get("id") or ""), str(emote.get("name") or "")
    if emote is None:
        return "", ""
    return str(getattr(emote, "id", "") or ""), str(getattr(emote, "name", "") or "")


def _fragments_include_emote_id(fragments, emote_id: str) -> bool:
    if not emote_id or not isinstance(fragments, list):
        return False
    for frag in fragments:
        if isinstance(frag, dict) and str(frag.get("emote_id") or "") == emote_id:
            return True
    return False


def _apply_gigantified_emote_to_alert(alert, power_up) -> None:
    """Flag gigantify_an_emote power-ups and ensure the emote is in the message.

    Other power-ups and cheers stay ordinary bit alerts. If Twitch already
    included this emote in the message fragments, that message is kept.
    """
    alert.is_gigantified_emote = False
    alert.gigantified_emote_id = ""
    alert.gigantified_emote_name = ""
    if _power_up_type_token(power_up) != "gigantify_an_emote":
        return
    emote_id, emote_name = _power_up_emote_identity(power_up)
    alert.is_gigantified_emote = True
    alert.gigantified_emote_id = emote_id
    alert.gigantified_emote_name = emote_name
    if not emote_id:
        return
    if _fragments_include_emote_id(getattr(alert, "fragments", None), emote_id):
        return
    display_name = emote_name or emote_id
    alert.message = display_name
    alert.fragments = [
        {
            "type": "emote",
            "text": display_name,
            "emote_id": emote_id,
        }
    ]
    alert.emotes = [
        {
            "begin": 0,
            "end": max(_utf16_length(display_name) - 1, 0),
            "id": emote_id,
        }
    ]


def _hype_train_type_from_event(event) -> Optional[str]:
    """Read Hype Train variant (regular, treasure, golden_kappa) from EventSub payload."""
    train_type = getattr(event, "type", None) or getattr(event, "type_", None)
    if train_type is None and getattr(event, "is_golden_kappa_train", False):
        return "golden_kappa"
    if train_type is None:
        return None
    if hasattr(train_type, "value"):
        train_type = train_type.value
    normalized = str(train_type).strip().lower()
    return normalized or None


def _hype_train_starter(event) -> Dict[str, str]:
    """Who a new Hype Train goes to: its biggest contributor. Everything is empty when nobody is known."""
    def text(source: Any, name: str) -> str:
        return str(getattr(source, name, "") or "")

    if text(event, "conductor_user_name"):
        return {"username": text(event, "conductor_user_name"), "user_login": text(event, "conductor_user_login"),
                "user_id": text(event, "conductor_user_id")}
    people = [c for c in getattr(event, "top_contributions", None) or [] if text(c, "user_name")]
    top = max(people, key=lambda c: getattr(c, "total", 0) or 0, default=None)
    return {"username": text(top, "user_name"), "user_login": text(top, "user_login"), "user_id": text(top, "user_id")}


class Twitch_API:
    def __init__(self):
        logger.debug("Initializing Twitch API class")
        self.authscope = [
            AuthScope.BITS_READ,
            AuthScope.CHANNEL_READ_REDEMPTIONS,
            AuthScope.CHANNEL_READ_SUBSCRIPTIONS,
            AuthScope.CHANNEL_MANAGE_REDEMPTIONS,
            AuthScope.CHANNEL_READ_HYPE_TRAIN,
            AuthScope.CHANNEL_MODERATE,
            AuthScope.CHANNEL_MANAGE_BROADCAST,
            AuthScope.CHANNEL_MANAGE_POLLS,
            AuthScope.CHANNEL_MANAGE_PREDICTIONS,
            AuthScope.CHANNEL_MANAGE_RAIDS,
            AuthScope.CHANNEL_MANAGE_ADS,
            AuthScope.CHANNEL_READ_ADS,  # optional: ad-break connector trigger
            AuthScope.CHANNEL_READ_GOALS,  # optional: goal overlays
            AuthScope.CHANNEL_SUBSCRIPTIONS,
            AuthScope.CHANNEL_MANAGE_MODERATORS,  # GET /moderation/moderators
            AuthScope.CHAT_EDIT,
            AuthScope.CHAT_READ,
            AuthScope.MODERATOR_READ_FOLLOWERS,
            AuthScope.MODERATOR_MANAGE_ANNOUNCEMENTS,
            AuthScope.MODERATOR_MANAGE_CHAT_MESSAGES,
            AuthScope.MODERATOR_MANAGE_SHOUTOUTS,
            AuthScope.MODERATOR_READ_MODERATORS,
            AuthScope.MODERATOR_READ_VIPS,
            AuthScope.MODERATOR_MANAGE_BLOCKED_TERMS,
            AuthScope.MODERATOR_MANAGE_CHAT_SETTINGS,
            AuthScope.MODERATOR_MANAGE_UNBAN_REQUESTS,
            AuthScope.MODERATOR_MANAGE_BANNED_USERS,
            AuthScope.MODERATOR_MANAGE_WARNINGS,
            AuthScope.MODERATOR_MANAGE_SHIELD_MODE,
            AuthScope.MODERATOR_MANAGE_SHIELD_MODE,
            AuthScope.MODERATOR_MANAGE_AUTOMOD,
            AuthScope.MODERATOR_MANAGE_AUTOMOD_SETTINGS,
            AuthScope.USER_EDIT,
            AuthScope.USER_BOT,
            AuthScope.USER_READ_CHAT,
            AuthScope.USER_WRITE_CHAT,
            AuthScope.USER_READ_EMOTES,
            AuthScope.USER_READ_BROADCAST,
            AuthScope.CLIPS_EDIT,  # Create clip connector action
            AuthScope.CHANNEL_READ_CHARITY,  # charity connector triggers
            AuthScope.CHANNEL_READ_VIPS,  # VIP added / removed trigger
            AuthScope.MODERATION_READ,  # moderator added / removed trigger
            AuthScope.CHANNEL_MANAGE_VIPS,  # optional: add / remove VIP connector action
            AuthScope.USER_READ_FOLLOWS,  # optional: raid finder
            CHANNEL_MANAGE_CLIPS,  # optional: play own clips as video
        ]
        self.client_id = ""
        self.client_secret = ""
        self.auth_token = ""
        self.refresh_token = ""
        self.user_id = ""
        self.twitch = None
        self.authenticator = None
        self.user = None
        self.eventsub = None
        self.token_expiry = None
        self.health_check_thread = None
        self.is_connected = False
        self.last_health_check = None
        self.health_check_interval = 60  # Check connection every 60 seconds
        self.connection_timeout = (
            300  # Consider connection dead after 5 minutes without successful check
        )

        # Token refresh synchronization
        self._refresh_lock = HubSafeLock()
        self._last_refresh_attempt = None
        self._health_stop = threading.Event()
        self._connection_epoch = 0

        # EventSub liveness / revocation recovery
        self.last_event_time = None
        self._last_revocation_reconnect = None
        # Serializes reconnect() so health-check, revocation, and 401 paths
        # don't spawn overlapping init threads.
        self._reconnect_lock = HubSafeLock()
        self._reconnect_in_progress = False
        # True while the sign-in page that the user opened themselves (Connect) is open.
        self._oauth_signin_active = False
        self._eventsub_reconnecting_since: Optional[float] = None
        self._eventsub_gave_up_logged = False
        # Subscriptions made when the session was built, and how many health checks in a row
        # found fewer (twitchAPI can lose some when it re-subscribes on a shaky connection).
        self._eventsub_expected_subs = 0
        self._eventsub_missing_checks = 0
        # True when the last token refresh failed for a network reason (try again later, no sign-in).
        self._last_refresh_transient = False
        self._eventsub_subscriptions_ready = False
        self._sub_registry_retry_stop = threading.Event()
        self._sub_registry_retry_thread = None
        # A live websocket session that stops delivering events for this long is
        # treated as a "silent death" zombie and rebuilt (subscriptions revoked
        # without a revocation message reaching us). Long enough that an ordinary
        # quiet stream rarely trips it; a rebuild costs only a few seconds.
        self.event_staleness_timeout = 45 * 60

        # Twitch reports a poll's end again when it archives the poll: the ids already handled.
        self._ended_poll_ids: "OrderedDict[str, None]" = OrderedDict()
        # (title, category, language) as last reported, to skip updates that change none of them.
        self._last_channel_update: Optional[tuple] = None
        # Shared chat: the id a message has in its own channel -> the id it has in ours.
        self._shared_chat_message_ids: "OrderedDict[str, str]" = OrderedDict()

    def _apply_api_credentials_from_store(self) -> None:
        """Merge Twitch app client id/secret from api_credentials.json (Settings source of truth)."""
        try:
            from modules import api_credentials_manager

            creds = api_credentials_manager.get_twitch_credentials()
            if creds.get("client_id"):
                self.client_id = creds["client_id"]
            if creds.get("client_secret"):
                self.client_secret = creds["client_secret"]
        except Exception as e:
            logger.debug(
                "Could not load Twitch credentials from credential store: %s", e
            )

    def sync_client_credentials(self) -> None:
        """Load Twitch client id/secret from the credential store only."""
        self._apply_api_credentials_from_store()

    def sync_tokens_from_state(self) -> None:
        """Reload stored tokens from state manager (startup/reconnect — not mid-refresh)."""
        try:
            if (
                hasattr(dataobjects.state_manager, "_initialized")
                and dataobjects.state_manager._initialized
            ):
                twitch_data = dataobjects.state_manager.get_twitch_data()
                if twitch_data:
                    if twitch_data.client_id:
                        self.client_id = twitch_data.client_id
                    if twitch_data.client_secret:
                        self.client_secret = twitch_data.client_secret
                    if twitch_data.auth_token:
                        self.auth_token = twitch_data.auth_token
                    if twitch_data.refresh_token:
                        self.refresh_token = twitch_data.refresh_token
                    if twitch_data.user_id:
                        self.user_id = twitch_data.user_id
                    if twitch_data.token_expiry:
                        try:
                            self.token_expiry = datetime.fromisoformat(
                                twitch_data.token_expiry
                            )
                        except ValueError:
                            pass
        except Exception as e:
            logger.debug("Token sync from state manager: %s", e)

        self._apply_api_credentials_from_store()

    def sync_helix_credentials_from_state(self) -> None:
        """Full credential reload — use at startup/reconnect, not during refresh."""
        self.sync_tokens_from_state()

    def _wire_twitch_refresh_callback(self) -> None:
        """Persist tokens when twitchAPI auto-refreshes on Helix 401."""
        if self.twitch is None:
            return
        attach_refresh_callback(self.twitch, self._on_library_tokens_refreshed)

    async def _on_library_tokens_refreshed(
        self, auth_token: str, refresh_token: str
    ) -> None:
        self.auth_token = auth_token
        self.refresh_token = refresh_token
        self.token_expiry = await compute_token_expiry(auth_token)
        self.save_auth_data()
        self._sync_tokens_to_state_manager()
        logger.info("Persisted Twitch tokens from library auto-refresh")

    def load_auth_data(self):
        """Load authentication data from the state manager"""
        try:
            # Wait for state manager to be initialized (with timeout)
            max_wait_time = 10  # seconds
            wait_interval = 0.1  # seconds
            waited_time = 0

            while waited_time < max_wait_time:
                if (
                    hasattr(dataobjects.state_manager, "_initialized")
                    and dataobjects.state_manager._initialized
                ):
                    break
                time.sleep(wait_interval)
                waited_time += wait_interval

            if (
                not hasattr(dataobjects.state_manager, "_initialized")
                or not dataobjects.state_manager._initialized
            ):
                logger.warning(
                    "State manager not initialized after waiting - proceeding anyway"
                )
                return False

            # Get Twitch data from state manager
            twitch_data = dataobjects.state_manager.get_twitch_data()

            if twitch_data:
                self.client_id = twitch_data.client_id
                self.client_secret = twitch_data.client_secret
                self.auth_token = twitch_data.auth_token
                self.refresh_token = twitch_data.refresh_token
                self.user_id = twitch_data.user_id

                # Get token_expiry from StateManager (now part of TwitchData)
                expiry_str = twitch_data.token_expiry

                if expiry_str:
                    try:
                        self.token_expiry = datetime.fromisoformat(expiry_str)
                    except ValueError:
                        logger.warning(f"Invalid token expiry format: {expiry_str}")
                        self.token_expiry = None

                # Check if we have valid tokens
            # Client id/secret often live only in api_credentials.json, not TwitchData
            self._apply_api_credentials_from_store()

            if self.auth_token and self.refresh_token:
                logger.debug("Successfully loaded Twitch authentication data")
                return True
            logger.info(
                "Missing auth token or refresh token in state data - will need to authenticate"
            )
            return False
        except Exception as e:
            logger.error(
                f"Error loading Twitch authentication data: {str(e)}", exc_info=True
            )
            # Continue without data
            return False

    def save_auth_data(self):
        """Save authentication data to the state manager"""
        try:
            # Check if state manager is initialized
            if (
                not hasattr(dataobjects.state_manager, "_initialized")
                or not dataobjects.state_manager._initialized
            ):
                logger.warning(
                    "State manager not initialized when saving Twitch auth data"
                )
                return False

            # Update the state manager
            twitch_data = {
                "client_id": self.client_id,
                "client_secret": self.client_secret,
                "auth_token": self.auth_token,
                "refresh_token": self.refresh_token,
                "user_id": self.user_id,
                "token_expiry": self.token_expiry.isoformat()
                if self.token_expiry
                else "",
            }

            # Log token details for debugging (without exposing full tokens)
            token_preview = self.auth_token[:10] + "..." if self.auth_token else "None"
            expiry_str = self.token_expiry.isoformat() if self.token_expiry else "None"
            logger.info(
                f"Saving Twitch auth data - Token: {token_preview}, Expiry: {expiry_str}"
            )

            dataobjects.state_manager.set_twitch_data(twitch_data)

            # Force save changes to ensure data is persisted immediately
            save_changes_success = dataobjects.state_manager.save_changes()
            if not save_changes_success:
                logger.warning(
                    "Failed to save changes to database when saving Twitch auth data"
                )

            # Also update the streamer_name in app_settings if we have user info
            if hasattr(self, "user") and self.user:
                try:
                    # Update streamer_name in app_settings with the display name from Twitch
                    streamer_name = self.user.display_name
                    dataobjects.state_manager.update_app_setting(
                        "streamer_name", streamer_name
                    )
                    logger.info(f"Updated streamer name to: {streamer_name}")
                except Exception as e:
                    logger.warning(f"Could not update streamer name: {str(e)}")

            logger.info("Successfully saved Twitch authentication data to database")
            return True
        except Exception as e:
            logger.error(
                f"Error saving Twitch authentication data: {str(e)}", exc_info=True
            )
            # Continue without saving
            return False

    async def _compute_token_expiry(self, token: str) -> datetime:
        """Resolve the real expiry for a Twitch user access token."""
        return await compute_token_expiry(token)

    async def _migrate_legacy_token_expiry_if_needed(self) -> None:
        """Recompute expiry when stored value is the old 60-day placeholder."""
        if not self.auth_token:
            return
        if not legacy_expiry_needs_migration(self.token_expiry):
            return
        self.token_expiry = await compute_token_expiry(self.auth_token)
        self.save_auth_data()
        logger.debug("Migrated legacy Twitch token expiry to %s", self.token_expiry)

    def is_token_expired(self):
        """Check if the current auth token is expired."""
        return is_access_token_expired(self.auth_token, self.token_expiry)

    async def _apply_refresh_result(self, result) -> bool:
        """Apply a successful RefreshResult to instance state."""
        if not result.success:
            return False
        self.auth_token = result.auth_token
        self.refresh_token = result.refresh_token
        self.token_expiry = result.token_expiry or await compute_token_expiry(
            self.auth_token
        )
        save_success = self.save_auth_data()
        if not save_success:
            logger.warning(
                "Failed to save refreshed tokens to database, but continuing with new tokens"
            )
        self._sync_tokens_to_state_manager()
        return True

    async def refresh_auth_token(self):
        """Refresh the authentication token using the refresh token."""
        acquired = False
        attempted = False
        try:
            # Poll the lock instead of parking an executor thread on it: waiters never
            # block the socket loop, and a cancelled waiter can never end up owning
            # the lock with nobody to release it (TH-10).
            while not self._refresh_lock.acquire(blocking=False):
                await asyncio.sleep(0.05)
            acquired = True
            if not self.is_token_expired():
                logger.info(
                    "Token refresh skipped: still outside the proactive expiry buffer"
                )
                return True

            logger.info("Refreshing authentication token")
            attempted = True
            self._last_refresh_transient = False

            # Only sync client credentials — never overwrite in-memory tokens from state.
            self.sync_client_credentials()
            if not self.client_id or not self.client_secret:
                logger.warning(
                    "Cannot refresh Twitch token: client id/secret not configured"
                )
                if self.client_id and not self.client_secret:
                    _notify_twitch_client_credentials("missing")
                return False

            if not self.refresh_token:
                logger.error("No refresh token available for token refresh")
                return False

            if not self.twitch:
                self.twitch = await create_twitch_client(
                    self.client_id, self.client_secret
                )
                self._wire_twitch_refresh_callback()

            result = await refresh_user_token(
                self.twitch,
                client_id=self.client_id,
                client_secret=self.client_secret,
                auth_token=self.auth_token,
                refresh_token=self.refresh_token,
                scopes=self.authscope,
            )

            if result.success:
                await self._apply_refresh_result(result)
                logger.info(
                    "Successfully refreshed authentication token (outcome=%s)",
                    result.outcome,
                )
                return True

            logger.warning(
                "Twitch token refresh failed (outcome=%s)", result.outcome
            )
            if result.outcome in ("invalid_refresh_token", "client_id_mismatch"):
                self._clear_tokens_after_refresh_failure()
            else:
                self._last_refresh_transient = True
            return False

        except InvalidRefreshTokenException as e:
            if is_credential_config_error(e):
                logger.warning(
                    "Cannot refresh Twitch token (check client id/secret in Settings): %s",
                    e,
                )
                _notify_twitch_client_credentials("rejected", f"{type(e).__name__}: {e}")
                return False
            logger.warning("Twitch refresh token invalid: %s", e)
            self._clear_tokens_after_refresh_failure()
            return False
        except Exception as e:
            if is_credential_config_error(e):
                logger.warning(
                    "Cannot refresh Twitch token (check client secret in Settings): %s",
                    e,
                )
                _notify_twitch_client_credentials("rejected", f"{type(e).__name__}: {e}")
                return False
            if is_definitive_refresh_failure(e):
                logger.warning("Twitch refresh token invalid: %s", e)
                self._clear_tokens_after_refresh_failure()
                return False
            if isinstance(e, MissingScopeException):
                # Retrying can't add a permission the token was never granted;
                # only signing in again can, so report it as non-transient and
                # let the caller start the Twitch sign-in.
                logger.warning("Twitch token is missing a required permission: %s", e)
                return False
            self._last_refresh_transient = True
            logger.error(
                "Failed to refresh authentication token (transient): %s",
                e,
                exc_info=True,
            )
            return False
        finally:
            if attempted:
                self._last_refresh_attempt = datetime.now()
            if acquired:
                try:
                    self._refresh_lock.release()
                except Exception:
                    pass

    def _clear_tokens_after_refresh_failure(self) -> None:
        """Clear stored tokens after a failed refresh (invalid/revoked token)."""
        self.auth_token = ""
        self.refresh_token = ""
        self.token_expiry = None
        try:
            self.save_auth_data()
            self._sync_tokens_to_state_manager()
            logger.warning(
                "Cleared invalid tokens after refresh failure - OAuth re-authentication required"
            )
        except Exception as save_error:
            logger.error("Failed to save cleared token state: %s", save_error)

    async def authenticate_with_oauth(self):
        """Handle the OAuth flow to get new authentication tokens"""
        try:
            logger.debug("Starting OAuth authentication flow")

            # Local names until the sign-in is complete: while the browser page is open, a
            # reconnect with the old sign-in may replace self.twitch and the tokens.
            twitch = await create_twitch_client(self.client_id, self.client_secret)
            self.twitch = twitch
            self._wire_twitch_refresh_callback()

            # Create authenticator
            authenticator = UserAuthenticator(
                twitch, self.authscope, force_verify=False
            )
            self.authenticator = authenticator

            # Get tokens through OAuth (serialized app-wide on port 17563)
            auth_token, refresh_token = await run_user_authentication(authenticator)

            # Set user authentication with the tokens we just received
            await apply_user_authentication(
                twitch, auth_token, refresh_token, self.authscope
            )

            # Now get user info
            user = await first(twitch.get_users())
            token_expiry = await compute_token_expiry(auth_token)

            self.twitch = twitch
            self.auth_token, self.refresh_token = auth_token, refresh_token
            self.user, self.user_id = user, user.id
            self.token_expiry = token_expiry

            # Save new tokens to Firebase
            self.save_auth_data()
            forget_channel_points_access()

            logger.debug(
                f"Successfully authenticated as user: {self.user.display_name}"
            )
            return True
        except Exception as e:
            logger.error(f"Failed to authenticate with OAuth: {str(e)}", exc_info=True)
            return False

    async def _sign_in_from_staging(self, reason: str) -> bool:
        """Open Twitch's sign-in page because the stored sign-in doesn't work (*reason*: see
        ``notify_twitch_connect_failed``). Not while the user already has that page open."""
        if self._oauth_signin_active:
            logger.info("Twitch sign-in is already open in the browser; not opening it again")
            return False
        notify_twitch_connect_failed(reason)
        return await self.authenticate_with_oauth()

    async def _ensure_user_authenticated(self, *, allow_oauth: bool = False) -> bool:
        """Verify the live Twitch client has working user authentication."""
        self.sync_client_credentials()
        if not self.client_id or not self.client_secret:
            logger.warning("Cannot ensure Twitch auth: client credentials missing")
            return False

        if not self.auth_token or not self.refresh_token:
            if allow_oauth:
                return await self.authenticate_with_oauth()
            return False

        token_check = await validate_access_token(self.auth_token, self.client_id)
        if token_check.outcome == "client_id_mismatch":
            logger.warning("Twitch auth blocked: %s", token_check.message)
            if allow_oauth:
                notify_twitch_connect_failed("client_id_changed")
                return await self.authenticate_with_oauth()
            return False

        if self.twitch is None:
            self.twitch = await create_twitch_client(self.client_id, self.client_secret)
            self._wire_twitch_refresh_callback()

        if twitch_has_user_auth(self.twitch) and token_check.ok:
            return True

        if self.is_token_expired() or not token_check.ok:
            if await self.refresh_auth_token():
                token_check = await validate_access_token(
                    self.auth_token, self.client_id
                )
                if token_check.ok and twitch_has_user_auth(self.twitch):
                    return True

        try:
            await apply_user_authentication(
                self.twitch, self.auth_token, self.refresh_token, self.authscope
            )
            self.user = await first(self.twitch.get_users())
            self.user_id = self.user.id
            self.token_expiry = await compute_token_expiry(self.auth_token)
            self.save_auth_data()
            return True
        except Exception as e:
            logger.warning("Twitch user auth verification failed: %s", e)
            if await self.refresh_auth_token():
                try:
                    await apply_user_authentication(
                        self.twitch,
                        self.auth_token,
                        self.refresh_token,
                        self.authscope,
                    )
                    self.user = await first(self.twitch.get_users())
                    self.user_id = self.user.id
                    self.token_expiry = await compute_token_expiry(self.auth_token)
                    self.save_auth_data()
                    return True
                except Exception as retry_err:
                    logger.warning(
                        "Twitch auth still invalid after refresh: %s", retry_err
                    )
            if allow_oauth:
                notify_twitch_connect_failed("signin_needed")
                return await self.authenticate_with_oauth()
            return False

    async def stage_twitch_api(self):
        """Stage the Twitch API for use"""
        try:
            logger.debug("Staging Twitch API connection")

            # Load tokens from state + client id/secret from api_credentials.json
            auth_data_loaded = self.load_auth_data()
            self.sync_tokens_from_state()
            await self._migrate_legacy_token_expiry_if_needed()

            # Check if we have client credentials at minimum
            if not self.client_id or not self.client_secret:
                logger.warning(
                    "Missing Twitch client credentials - authentication will be required"
                )
                # We can't proceed without client credentials
                return False

            # Check if we have valid tokens
            if auth_data_loaded and self.auth_token and self.refresh_token:
                # Check if token is expired and refresh if needed
                if self.is_token_expired():
                    logger.info(
                        "Auth token expired during staging, attempting to refresh"
                    )
                    refresh_success = await self.refresh_auth_token()
                    if not refresh_success and getattr(self, "_last_refresh_transient", False):
                        # Offline or Twitch down: the tokens may be fine. Don't open a browser
                        # sign-in; the connection monitor retries once Twitch is reachable.
                        logger.warning("Twitch unreachable while refreshing the token; will retry")
                        return False
                    if not refresh_success:
                        logger.warning(
                            "Failed to refresh token during staging, will attempt new authentication"
                        )
                        auth_data_loaded = False
                    else:
                        logger.info("Successfully refreshed token during staging")

            # If we don't have valid auth data, trigger OAuth flow
            if not auth_data_loaded or not self.auth_token or not self.refresh_token:
                logger.info("No valid authentication data, starting OAuth flow")
                oauth_success = await self._sign_in_from_staging("signin_needed")
                if not oauth_success:
                    logger.error("Failed to authenticate with OAuth")
                    return False  # Return False instead of raising exception
            else:
                token_check = await validate_access_token(
                    self.auth_token, self.client_id
                )
                if token_check.outcome == "client_id_mismatch":
                    logger.warning("Twitch auth: %s", token_check.message)
                    oauth_success = await self._sign_in_from_staging("client_id_changed")
                    if not oauth_success:
                        logger.error(
                            "Failed to authenticate with OAuth after client id mismatch"
                        )
                        return False
                else:
                    self.twitch = await create_twitch_client(
                        self.client_id, self.client_secret
                    )
                    self._wire_twitch_refresh_callback()

                    await apply_user_authentication(
                        self.twitch,
                        self.auth_token,
                        self.refresh_token,
                        self.authscope,
                    )

                    # Verify the tokens still work
                    try:
                        self.user = await first(self.twitch.get_users())
                        self.user_id = self.user.id
                        logger.debug(
                            "Successfully authenticated with existing tokens as user: %s",
                            self.user.display_name,
                        )

                        self.token_expiry = await compute_token_expiry(self.auth_token)
                        self.save_auth_data()

                    except Exception as e:
                        logger.warning(
                            "Existing tokens failed validation: %s", e
                        )
                        if _is_network_error(e):
                            logger.warning("Twitch unreachable while checking the tokens; will retry")
                            return False
                        logger.info(
                            "Attempting token refresh before OAuth after validation failure"
                        )
                        refresh_success = await self.refresh_auth_token()
                        if refresh_success:
                            try:
                                await apply_user_authentication(
                                    self.twitch,
                                    self.auth_token,
                                    self.refresh_token,
                                    self.authscope,
                                )
                                self.user = await first(self.twitch.get_users())
                                self.user_id = self.user.id
                                self.token_expiry = await compute_token_expiry(
                                    self.auth_token
                                )
                                self.save_auth_data()
                                logger.info(
                                    "Recovered Twitch session after token refresh"
                                )
                            except Exception as retry_err:
                                logger.warning(
                                    "Tokens still invalid after refresh: %s",
                                    retry_err,
                                )
                                refresh_success = False
                        if not refresh_success and getattr(self, "_last_refresh_transient", False):
                            logger.warning("Twitch unreachable while refreshing the token; will retry")
                            return False
                        if not refresh_success:
                            oauth_success = await self._sign_in_from_staging("signin_needed")
                            if not oauth_success:
                                logger.error(
                                    "Failed to authenticate with OAuth after token validation failure"
                                )
                                return False

            if not await self._ensure_user_authenticated():
                logger.error(
                    "Twitch staging finished without verified user authentication"
                )
                return False

            return True  # Successfully staged

        except Exception as e:
            logger.error(f"Failed to stage Twitch API: {str(e)}", exc_info=True)
            return False  # Return False instead of raising exception

    @_bus_handler("chat", connector="chat")
    async def on_chat_message(self, data: ChannelChatMessageEvent):
        self._note_event_received()
        username = data.event.chatter_user_name
        raw_message = data.event.message.text
        # Everything but the overlays works with what the viewer wrote, without /me's wrapper.
        message, is_action = split_me_message(raw_message)
        shared_source = shared_chat_source(data.event)
        logger.debug(
            f"Chat message from {data.event.chatter_user_name}: {data.event.message.text}"
        )
        user_id = data.event.chatter_user_id
        bus_event = current_event()
        if bus_event is not None:
            bus_event.user_id, bus_event.message = str(user_id or ""), str(message or "")
            if shared_source:
                bus_event.fields["from_shared_chat"] = True
        twmsg_id = data.event.message_id
        raw_color = getattr(data.event, "color", None)
        if isinstance(raw_color, str):
            color = raw_color.strip()
        elif raw_color is None:
            color = ""
        else:
            color = str(raw_color).strip()
        badges = data.event.badges
        fragments = data.event.message.fragments
        message_type = getattr(data.event, "message_type", "text")

        # Extract emotes from fragments and format as traditional emote string
        emotes_string = None
        if fragments:
            emote_dict = {}
            char_pos = 0

            for fragment in fragments:
                fragment_text = fragment.text if hasattr(fragment, "text") else ""
                fragment_length = _utf16_length(fragment_text)

                # Check if this fragment contains an emote
                if (
                    hasattr(fragment, "emote")
                    and fragment.emote
                    and hasattr(fragment.emote, "id")
                ):
                    emote_id = fragment.emote.id
                    start_pos = char_pos
                    end_pos = char_pos + fragment_length - 1

                    if emote_id not in emote_dict:
                        emote_dict[emote_id] = []
                    emote_dict[emote_id].append(f"{start_pos}-{end_pos}")

                char_pos += fragment_length

            # Convert emote_dict to traditional format: "emote_id:start-end,start-end/emote_id2:start-end"
            if emote_dict:
                emote_parts = []
                for emote_id, positions in emote_dict.items():
                    emote_parts.append(f"{emote_id}:{','.join(positions)}")
                emotes_string = "/".join(emote_parts)
                logger.debug(f"Extracted emotes for {username}: {emotes_string}")

        msg_dict = {
            "id": twmsg_id,
            "username": username,
            "userid": user_id,
            "user_id": user_id,
            "user_login": getattr(data.event, "chatter_user_login", None)
            or str(username or "").lower(),
            "message": message,
            "twmsgid": twmsg_id,
            "fragments": None,  # Convert fragments to JSON-serializable format below
            "color": color,
            "badges": ",".join([f"{badge.set_id}/{badge.id}" for badge in badges])
            if badges
            else None,
            "emotes": emotes_string,  # Now properly populated with emote data
            "timestamp": time.time(),
            "type": "chat",
            "message_type": message_type,
            "is_action": is_action,
            "gif_url": None,
        }
        if shared_source:
            msg_dict.update(shared_source, from_shared_chat=True)

        # Convert fragments to JSON-serializable format
        if fragments:
            try:
                serializable_fragments, gif_url = serialize_chat_message_fragments(
                    fragments
                )
                msg_dict["fragments"] = serializable_fragments
                msg_dict["gif_url"] = gif_url
                logger.debug(
                    "Converted %s fragments to JSON-serializable format",
                    len(serializable_fragments or []),
                )
            except Exception as e:
                logger.warning(
                    f"Error converting fragments to JSON-serializable format: {str(e)}"
                )
                msg_dict["fragments"] = None  # Fall back to None if conversion fails
                msg_dict["gif_url"] = None

        reply = getattr(data.event, "reply", None)
        if reply:
            msg_dict["reply"] = {
                "parent_message_id": reply.parent_message_id,
                "parent_message_body": reply.parent_message_body,
                "parent_user_name": reply.parent_user_name,
                "parent_user_login": reply.parent_user_login,
                "thread_message_id": reply.thread_message_id,
            }

        if is_alert_user_message(user_id, message):
            msg_dict["is_alert_user_message"] = True
        stamp_current(msg_dict)

        # Chat filters (Chatbot → Moderation): a caught message stays off the overlay and out
        # of commands; Twitch is asked to delete it or time the chatter out. Connectors still
        # get it, marked ``blocked``. What came from another channel of a shared chat is only kept
        # off the overlay: that channel moderates its own viewers.
        try:
            from .chat_moderation import get_moderation

            moderation = get_moderation()
            caught = moderation.check(msg_dict, hide_only=True) if shared_source else moderation.handle(msg_dict)
            if caught is not None:
                ev = current_event()
                if ev is not None:
                    ev.blocked = True
                return
        except Exception as mod_err:
            logger.debug("Chat moderation check failed: %s", mod_err)

        # Overlay chat first (TW-03); stats/chatbot/giveaway still run below.
        try:
            if not is_allowed_slash_message(raw_message):
                logger.debug(
                    "Skipping Twitch slash command for overlay: %s",
                    safe_console_str(message),
                )
            elif (
                hasattr(web_engine, "web_engine_instance")
                and web_engine.web_engine_instance
            ):
                # Its own copy: the chatbot below adds command keys to msg_dict. Overlays know a
                # /me message by Twitch's wrapper.
                web_engine.web_engine_instance.new_message(
                    stamp_current({**msg_dict, "message": raw_message}, platform=True))
                logger.debug(
                    f"Sent chat message to WebSocket clients: {username}: {message}"
                )
            else:
                logger.warning(
                    "Web engine instance not available for sending chat messages"
                )
        except Exception as e:
            logger.error(
                f"Error sending chat message to WebSocket clients: {str(e)}",
                exc_info=True,
            )

        if shared_source:
            # Written in another channel: shown, but no command, entry, vote or statistic here.
            source_message_id = str(getattr(data.event, "source_message_id", "") or "")
            if source_message_id:
                self._shared_chat_message_ids[source_message_id] = str(twmsg_id or "")
                while len(self._shared_chat_message_ids) > 1000:
                    self._shared_chat_message_ids.popitem(last=False)
            return

        try:
            stats_manager = statistics_manager.get_statistics_manager()
            stats_manager.increment_twitch_messages(username=username, **_viewer(data.event, "chatter_"))
            stats_manager.note_chat_message(
                username, message, fragments=msg_dict["fragments"],
                reply_to=(getattr(reply, "parent_user_id", ""), reply.parent_user_name) if reply else None,
                **_viewer(data.event, "chatter_"))
            logger.debug("Tracked incoming Twitch chat message")
        except Exception as e:
            logger.error(f"Error tracking chat message statistics: {e}")

        logger.debug(f"Raw badges for {username}: {badges} (type: {type(badges)})")
        if badges:
            logger.debug(
                f"Badges details: {[f'{badge.set_id}/{badge.id}' for badge in badges]}"
            )
            try:
                _harvest_chat_badges_into_subscriber_registry(
                    badges,
                    user_id=user_id,
                    user_login=username,
                )
            except Exception as badge_err:
                logger.debug("Subscriber badge harvest failed: %s", badge_err)

        # Chatbot steps (greeting, command, giveaway, poll, chat events). A command
        # that calls an API runs on the chatbot lane so the socket loop keeps
        # reading; later chatbot work queues behind it in order (TH-07).
        def _chatbot_block() -> None:
            # Process greetings for new users
            try:
                chatbot_manager = get_chatbot_manager()

                greeting_message = chatbot_manager.process_greeting(user_id, username)

                if greeting_message:
                    # Send greeting to chat
                    try:
                        from .chatbot import send_chatbot_message

                        send_chatbot_message(greeting_message)
                        logger.debug(f"Sent greeting to {username}: {greeting_message}")
                    except Exception as send_error:
                        logger.error(
                            f"Error sending greeting to {username}: {str(send_error)}"
                        )

                    logger.info(f"Greeting sent to {username} (ID: {user_id})")
            except Exception as e:
                logger.error(
                    f"Error processing greeting for {username}: {str(e)}", exc_info=True
                )

            # Process message through chatbot system
            try:
                chatbot_manager = get_chatbot_manager()
                logger.debug(
                    "Processing chat message for commands: %s",
                    safe_console_str(message),
                )
                chatbot_response = chatbot_manager.process_chat_message(msg_dict)

                if chatbot_response:
                    discord_channels = None
                    output_mode = "chat"
                    if len(chatbot_response) >= 4:
                        (
                            response_message,
                            command_name,
                            reply_targets,
                            discord_channels,
                        ) = (
                            chatbot_response[0],
                            chatbot_response[1],
                            chatbot_response[2],
                            chatbot_response[3],
                        )
                        if len(chatbot_response) >= 5:
                            output_mode = chatbot_response[4]
                    elif len(chatbot_response) >= 3:
                        response_message, command_name, reply_targets = (
                            chatbot_response[0],
                            chatbot_response[1],
                            chatbot_response[2],
                        )
                    else:
                        response_message, command_name = chatbot_response
                        reply_targets = ["twitch"]
                    logger.debug(
                        "Command '%s' triggered, response: %s",
                        command_name,
                        safe_console_str(response_message),
                    )

                    # Send chatbot response back to chat targets
                    try:
                        from .chatbot import deliver_chatbot_output

                        if not str(response_message or "").strip():
                            # Blocked command (cooldown / permission / limit)
                            # or failed lookup: the bot stays silent.
                            raise _SilentReply()
                        deliver_chatbot_output(
                            response_message,
                            reply_targets,
                            discord_channels=discord_channels,
                            output_mode=output_mode,
                        )
                        logger.debug(
                            f"Chatbot responded to command '{command_name}': {response_message}"
                        )

                        # Log command usage
                        logger.info(
                            f"Command '{command_name}' processed by {username}: {response_message}"
                        )
                    except _SilentReply:
                        logger.debug("Command '%s' produced no reply", command_name)
                    except Exception as send_error:
                        logger.error(f"Error sending chatbot response: {str(send_error)}")
                else:
                    logger.debug(
                        "No command matched for message: %s",
                        safe_console_str(message),
                    )
                    try:
                        from .giveaway_manager import get_giveaway_manager

                        if get_giveaway_manager().try_register_entry(msg_dict):
                            logger.debug(
                                "Giveaway entry from %s",
                                msg_dict.get("username", "?"),
                            )
                    except Exception as ge:
                        logger.error(
                            "Giveaway entry handling failed: %s", ge, exc_info=True
                        )

                try:
                    from .poll_manager import get_poll_manager

                    poll_manager = get_poll_manager()
                    if poll_manager.try_moderator_start(msg_dict):
                        logger.debug(
                            "Poll started from chat by %s",
                            msg_dict.get("username", "?"),
                        )
                    if poll_manager.try_register_vote(msg_dict):
                        logger.debug(
                            "Poll vote from %s",
                            msg_dict.get("username", "?"),
                        )
                except Exception as poll_error:
                    logger.error(
                        "Poll vote handling failed: %s", poll_error, exc_info=True
                    )

                # Process chat message events (after commands)
                try:
                    from .chatbot_core import EventType

                    chatbot_response = chatbot_manager.process_event(
                        EventType.CHAT_MESSAGE, msg_dict
                    )

                    if chatbot_response:
                        logger.debug(
                            "Chat message event triggered, response: %s",
                            safe_console_str(chatbot_response),
                        )

                        # Send chatbot response back to chat
                        try:
                            _dispatch_chatbot_event_response(chatbot_response)
                            logger.debug(
                                f"Chatbot responded to chat message event: {chatbot_response}"
                            )
                        except Exception as send_error:
                            logger.error(
                                f"Error sending chatbot chat message event response: {str(send_error)}"
                            )
                except Exception as event_error:
                    logger.error(
                        f"Error processing chat message event: {str(event_error)}",
                        exc_info=True,
                    )

            except Exception as e:
                logger.error(
                    f"Error processing chat message through chatbot: {str(e)}",
                    exc_info=True,
                )

        try:
            from .chatbot import is_own_chat_message

            own_message = is_own_chat_message(user_id, message) or (
                is_action and is_own_chat_message(user_id, f"/me {message}"))
        except Exception:
            own_message = False
        if own_message:
            # The bot's own replies never run commands or chat events (no loops).
            logger.debug("Ignoring the chatbot's own chat message for commands/events")
        elif _chatbot_lane.busy() or _chat_message_may_call_api(msg_dict):
            try:
                await asyncio.wrap_future(_chatbot_lane.submit(_chatbot_block))
            except Exception as e:
                logger.error(
                    f"Error processing chat message through chatbot: {str(e)}",
                    exc_info=True,
                )
        else:
            _chatbot_block()

    @_bus_handler("chat_notification")
    async def on_chat_notification(self, data: ChannelChatNotificationEvent):
        """Handle channel chat notifications.

        New subs (``notice_type == sub``), watch streaks, modiversaries, sub upgrades, gifted subs
        that are passed on and bits badges are handled here. Resubs stay on
        ``channel.subscription.message``. What happened in another channel of a shared chat is
        left out, apart from announcements.
        """
        self._note_event_received()
        ev = data.event

        notice_raw = getattr(ev, "notice_type", None)
        notice_type_str = _normalize_chat_notice_type(notice_raw)

        if (
            notice_type_str.startswith("shared_chat_") or shared_chat_source(ev)
        ) and not is_chat_announcement_notice(notice_type_str):
            logger.debug("Ignoring a %s notice of another channel in the shared chat", notice_type_str)
            return

        # Harvest subscription-related notices into ever-subscribed registry (no alerts).
        if notice_type_str in {
            "sub",
            "resub",
            "sub_gift",
            "community_sub_gift",
            "gift_paid_upgrade",
            "prime_paid_upgrade",
            "pay_it_forward",
        }:
            try:
                chatter_id = getattr(ev, "chatter_user_id", None)
                chatter_login = getattr(ev, "chatter_user_login", None) or getattr(
                    ev, "chatter_user_name", None
                )
                months = None
                resub_meta = getattr(ev, "resub", None)
                if resub_meta is not None:
                    months = getattr(resub_meta, "cumulative_months", None)
                # Gift recipient id when present on sub_gift notices
                gift_meta = getattr(ev, "sub_gift", None)
                if gift_meta is not None:
                    recip_id = getattr(gift_meta, "recipient_user_id", None)
                    recip_login = getattr(gift_meta, "recipient_user_login", None) or getattr(
                        gift_meta, "recipient_user_name", None
                    )
                    if recip_id or recip_login:
                        _record_known_subscriber(
                            user_id=str(recip_id) if recip_id else None,
                            user_login=recip_login,
                            source=f"chat.notification.{notice_type_str}.recipient",
                        )
                    recip_display = getattr(gift_meta, "recipient_user_name", None) or recip_login
                    if notice_type_str == "sub_gift":
                        # Before the recipient note: that can emit the waiting gift alert,
                        # which then picks up this duration.
                        note_gift_duration(
                            gifter_login=chatter_login,
                            gifter_id=str(chatter_id) if chatter_id else None,
                            anonymous=bool(getattr(ev, "chatter_is_anonymous", False)),
                            tier=_paid_tier_from_plan(getattr(gift_meta, "sub_tier", None)),
                            duration_months=_duration_months_of(gift_meta),
                            community_gift_id=getattr(gift_meta, "community_gift_id", None),
                            recipient=recip_display,
                        )
                    if recip_display and notice_type_str == "sub_gift":
                        # chatter is the gifter for individual sub_gift notices
                        note_gift_recipient(
                            recip_display,
                            gifter_login=chatter_login,
                            gifter_id=str(chatter_id) if chatter_id else None,
                            report="chat",
                        )
                if chatter_id or chatter_login:
                    from .twitch_subscriber_registry import get_subscriber_registry

                    if months is not None and int(months) > 1:
                        get_subscriber_registry().cancel_pending(
                            str(chatter_id) if chatter_id else None
                        )
                    _record_known_subscriber(
                        user_id=str(chatter_id) if chatter_id else None,
                        user_login=chatter_login,
                        source=f"chat.notification.{notice_type_str}",
                        cumulative_months=int(months) if months is not None else None,
                    )
            except Exception as harvest_err:
                logger.debug(
                    "Chat notification subscriber harvest failed: %s", harvest_err
                )

        if notice_type_str == "sub":
            await self._emit_new_sub_from_chat_notice(ev)
            return

        if notice_type_str == "modiversary":
            self._emit_modiversary_notice(ev)
            return

        if notice_type_str in _FEED_ONLY_NOTICES:
            _emit_feed_only_notice(notice_type_str, ev)
            return

        if is_chat_announcement_notice(notice_type_str):
            try:
                emit_announcement_banner_from_notice(ev)
            except Exception as announce_err:
                logger.error(
                    "Failed to emit announcement banner: %s",
                    announce_err,
                    exc_info=True,
                )
            return

        if not _is_watch_streak_notice(notice_type_str):
            return

        watch = getattr(ev, "watch_streak", None)
        streak_count = _int_from_watch_field(watch, "streak_count")
        channel_points_awarded = _int_from_watch_field(
            watch, "channel_points_awarded"
        )
        username = getattr(ev, "chatter_user_name", None) or "Someone"
        user_msg = _chat_notification_message_text(ev)
        system_message = getattr(ev, "system_message", None) or ""
        if streak_count < 1:
            streak_count = _streak_count_from_system_message(
                system_message, user_msg
            )
        if streak_count < 1:
            logger.warning(
                "Watch streak notice skipped: notice_type=%r watch_present=%s "
                "watch_type=%s",
                notice_type_str,
                watch is not None,
                type(watch).__name__ if watch is not None else None,
            )
            return
        if not user_msg:
            user_msg = system_message

        logger.debug(
            f"Watch streak from {username}: count={streak_count}, "
            f"points={channel_points_awarded}"
        )

        current_timestamp = time.time()
        alert_id = alertutils.new_alert_id()

        alert = alertutils.fetch_streak_alert(streak_count)
        alert_name_for_stats = ""

        if alert:
            alert.username = username
            alert.alert_type = "streak"
            alert.streak_count = streak_count
            alert.channel_points_awarded = channel_points_awarded
            alert.message = user_msg
            alert.alert_id = alert_id
            alert.timestamp = current_timestamp

            _queue_twitch_alert(alert)
            alert_name_for_stats = getattr(alert, "alert_name", None) or ""

            try:
                if (
                    hasattr(web_engine, "web_engine_instance")
                    and web_engine.web_engine_instance
                ):
                    alert_data = {
                        "type": "streak",
                        "alert_type": "streak",
                        "username": username,
                        "streak_count": streak_count,
                        "channel_points_awarded": channel_points_awarded,
                        "message": user_msg,
                        "alert_id": alert.alert_id,
                        "timestamp": alert.timestamp,
                    }
                    _send_twitch_instant_alert(alert_data)
                    logger.debug(f"Sent instant alert for watch streak: {username}")
            except Exception as e:
                logger.error(
                    f"Error sending instant alert for watch streak: {str(e)}",
                    exc_info=True,
                )
        else:
            logger.debug(
                "No streak alert configuration matched; activity feed/stats still recorded"
            )
            streak_storage = {
                "username": username,
                "alert_type": "streak",
                "streak_count": streak_count,
                "channel_points_awarded": channel_points_awarded,
                "message": user_msg,
                "alert_id": alert_id,
                "timestamp": current_timestamp,
                "alert_name": "",
            }
            if _twitch_alerts_enabled():
                alertutils.alert_state_manager.store_completed_alert(
                alert_id, stamp_current(streak_storage)
                )

        from .uiwindows.activity_feed import format_watch_streak_message

        streak_line = format_watch_streak_message(username, streak_count)
        # The activity-feed payload is what chat renders (media or text). A second
        # event line would duplicate it. When alerts are off the feed is skipped,
        # so chat still gets the text line.
        if _twitch_alerts_enabled():
            _add_twitch_alert_to_feed(
                alert_type="Streak",
                message=streak_line,
                badge_type="streak",
                timestamp=str(int(current_timestamp)),
                user_message=user_msg or None,
                alert_id=alert_id,
                always_broadcast_html=True,
                streak_count=streak_count,
            )
        else:
            _send_chat_event_line(
                streak_line,
                message_id=getattr(ev, "message_id", None),
            )

        try:
            stats_manager = statistics_manager.get_statistics_manager()
            stats_manager.increment_watch_streak_alerts(
                streak_count=streak_count,
                username=username,
                alert_name=alert_name_for_stats,
                **_viewer(ev, "chatter_"),
            )
        except Exception as e:
            logger.debug("Watch streak statistics update failed: %s", e)

        _emit_connector_event(
            "twitch_watch_streak",
            {
                "username": username,
                "user_id": str(getattr(ev, "chatter_user_id", "") or ""),
                "streak_count": streak_count,
                "channel_points": channel_points_awarded,
                "message": user_msg or "",
            },
        )

    @_bus_handler("moderate")
    async def on_moderate(self, data: ChannelModerateEvent):
        self._note_event_received()
        logger.debug(f"Moderation event received: {data.event}")
        event = data.event
        warning = event.warn
        # A moderator of another channel in a shared chat: the messages leave our chat as well.
        timeout = event.timeout or getattr(event, "shared_chat_timeout", None)
        delete = event.delete or getattr(event, "shared_chat_delete", None)
        ban = event.ban or getattr(event, "shared_chat_ban", None)

        # Format moderation data for WebSocket transmission
        actions: Dict[str, Dict[str, Any]] = {}

        # Add specific moderation actions if they exist
        if warning:
            actions["warning"] = {
                "user_id": warning.user_id,
                "user_name": warning.user_name,
                "reason": warning.reason if hasattr(warning, "reason") else None,
            }

        if timeout:
            actions["timeout"] = {
                "user_id": timeout.user_id,
                "user_name": timeout.user_name,
                "duration": _seconds_until(getattr(timeout, "expires_at", None)),
                "reason": timeout.reason if hasattr(timeout, "reason") else None,
            }

        if delete:
            actions["delete"] = {
                "user_id": delete.user_id,
                "user_name": delete.user_name,
                "message_id": delete.message_id
                if hasattr(delete, "message_id")
                else None,
            }
            if not event.delete:
                # Twitch doesn't say whether this is the message's id in our chat or in theirs.
                message_id = str(actions["delete"]["message_id"] or "")
                actions["delete"]["message_id"] = self._shared_chat_message_ids.get(message_id) or message_id

        if ban:
            actions["ban"] = {
                "user_id": ban.user_id,
                "user_name": ban.user_name,
                "reason": ban.reason if hasattr(ban, "reason") else None,
                "permanent": not hasattr(ban, "ends_at") or ban.ends_at is None,
            }

        from .live_platforms import moderation

        moderation_data = moderation("twitch", actions, moderator_id=data.event.moderator_user_id,
                                     moderator_name=data.event.moderator_user_name)

        # Send moderation data to WebSocket clients via web engine
        try:
            if (
                hasattr(web_engine, "web_engine_instance")
                and web_engine.web_engine_instance
            ):
                web_engine.web_engine_instance.message_moderation(moderation_data)
                if str(getattr(data.event, "action", "") or "") == "clear":
                    web_engine.web_engine_instance.clear_chat("twitch")
                logger.debug(
                    f"Sent moderation event to WebSocket clients: {moderation_data['actions']}"
                )
            else:
                logger.warning(
                    "Web engine instance not available for sending moderation events"
                )
        except Exception as e:
            logger.error(
                f"Error sending moderation event to WebSocket clients: {str(e)}",
                exc_info=True,
            )

    @_bus_handler("channel_update")
    async def on_update(self, data: ChannelUpdateEvent):
        self._note_event_received()
        logger.debug(
            f"Channel update event: Category changed to {data.event.category_name}"
        )
        current_category = data.event.category_name
        try:
            previous_category = str(dataobjects.state_manager.get_twitch_data().current_category or "")
        except Exception:
            previous_category = ""

        # Twitch also sends this for content labels, which Mycelian doesn't use.
        update = (str(getattr(data.event, "title", "") or ""), str(current_category or ""),
                  str(getattr(data.event, "language", "") or ""))
        if update == self._last_channel_update and previous_category == update[1]:
            logger.debug("Channel update without a new title, category or language; ignored")
            return
        self._last_channel_update = update

        # Update the current category in the state manager. This has to be
        # flushed: overlays read the cached value on load, so leaving it pending
        # means a restart serves a stale category.
        try:
            dataobjects.state_manager.update_twitch_field(
                "current_category", current_category
            )
            dataobjects.state_manager.save_changes()
            logger.debug(f"Updated current category to: {current_category}")
        except Exception as e:
            logger.error(
                f"Error updating current category in state manager: {str(e)}",
                exc_info=True,
            )

        try:
            from .notification_engine import maybe_suggest_game_hook_for_category

            maybe_suggest_game_hook_for_category(current_category)
        except Exception as e:
            logger.debug("game hook suggestion skipped: %s", e)

        # Send instant alert
        try:
            if (
                hasattr(web_engine, "web_engine_instance")
                and web_engine.web_engine_instance
            ):
                alert_data = {
                    "type": "channel_update",
                    "category": current_category,
                    "title": data.event.title,
                    "timestamp": time.time(),
                }
                _send_twitch_instant_alert(alert_data)
                logger.debug(
                    f"Sent instant alert for category change: {current_category}"
                )
        except Exception as e:
            logger.error(
                f"Error sending instant alert for category update: {str(e)}",
                exc_info=True,
            )

        # Send updated Twitch data to WebSocket clients for real-time updates
        self._broadcast_twitch_data_update(current_category)

        _emit_connector_event("twitch_channel_update", {
            "title": str(getattr(data.event, "title", "") or ""),
            "category": str(current_category or ""),
            "previous_category": previous_category,
            "category_changed": bool(previous_category) and previous_category != str(current_category or ""),
            "language": str(getattr(data.event, "language", "") or ""),
        })

    def _broadcast_twitch_data_update(self, current_category: str = "") -> None:
        """Push the current Twitch data to every connected overlay."""
        try:
            if not getattr(web_engine, "web_engine_instance", None):
                logger.warning(
                    "Web engine instance not available for broadcasting category updates"
                )
                return

            twitch_data = dataobjects.state_manager.get_twitch_data()
            if not twitch_data:
                logger.warning(
                    "No Twitch data available for broadcasting category update"
                )
                return

            import dataclasses

            twitch_data_dict = dataclasses.asdict(twitch_data)
            for field in ("auth_token", "refresh_token", "client_secret"):
                if field in twitch_data_dict:
                    twitch_data_dict[field] = ""

            # safe_emit: EventSub callback thread, not the gevent hub
            web_engine.web_engine_instance.safe_emit(
                "twitch_data_update", twitch_data_dict
            )
            logger.debug(
                f"Broadcasted category update to WebSocket clients: {current_category}"
            )
        except Exception as e:
            logger.error(
                f"Error broadcasting category update to WebSocket clients: {str(e)}",
                exc_info=True,
            )

    async def _seed_current_category(self) -> None:
        """Read the current category once, right after EventSub comes up.

        ``channel.update`` only fires when the broadcaster actually changes
        something, so it never reports the category that is already set. Overlays
        read the cached value when they connect, so without this seed a fresh
        install (or any restart before the streamer next changes category) serves
        an empty or stale category.
        """
        try:
            if not self.user or not self.user.id:
                return

            channel_infos = await self.twitch.get_channel_information(self.user.id)
            if not channel_infos:
                return

            category = channel_infos[0].game_name or ""
            if self._last_channel_update is None:
                known = tuple(getattr(channel_infos[0], key, None) for key in ("title", "game_name", "broadcaster_language"))
                if all(isinstance(value, str) for value in known):
                    self._last_channel_update = known
            twitch_data = dataobjects.state_manager.get_twitch_data()
            if twitch_data and twitch_data.current_category == category:
                return

            before = twitch_data.current_category if twitch_data else ""
            dataobjects.state_manager.update_twitch_field("current_category", category)
            dataobjects.state_manager.save_changes()
            if before:
                # Changed while Mycelian wasn't connected; an empty one was just never read before.
                from .stream_profiles import category_changed

                category_changed(category)
            logger.info(
                "Seeded current category from Twitch: %s", category or "(none)"
            )
            self._broadcast_twitch_data_update(category)
        except Exception as e:
            logger.debug("Could not seed current category: %s", e)

    @_bus_handler("follow", connector="follow")
    async def on_follow(self, data: ChannelFollowEvent):
        self._note_event_received()
        logger.debug(f"New follower: {data.event.user_name}")
        current_timestamp = time.time()
        alert, emit_overlay = _overlay_alert_or_placeholder(
            alertutils.fetch_follow_alert(),
            username=data.event.user_name,
            alert_type="follow",
            timestamp=current_timestamp,
        )
        alert.username = data.event.user_name
        alert.alert_type = "follow"
        alert.alert_id = alertutils.new_alert_id()
        alert.timestamp = current_timestamp
        _queue_twitch_alert(alert, play=emit_overlay)
        if emit_overlay:
            # Send instant alert
            try:
                if (
                    hasattr(web_engine, "web_engine_instance")
                    and web_engine.web_engine_instance
                ):
                    alert_data = {
                        "type": "follow",
                        "username": alert.username,
                        "alert_id": alert.alert_id,
                        "timestamp": alert.timestamp,
                    }
                    _send_twitch_instant_alert(alert_data)
                    logger.debug(f"Sent instant alert for follow: {alert.username}")
            except Exception as e:
                logger.error(
                    f"Error sending instant alert for follow: {str(e)}", exc_info=True
                )

        # Track follow statistics immediately when event occurs
        try:
            stats_manager = statistics_manager.get_statistics_manager()
            stats_manager.increment_follow_alerts(
                username=alert.username, alert_name=alert.alert_name, **_viewer(data.event)
            )
            logger.debug(f"Tracked follow statistics for {alert.username}")
        except Exception as e:
            logger.error(f"Error tracking follow statistics: {e}")

        # Process through chatbot system
        try:
            chatbot_manager = get_chatbot_manager()
            follow_data = {
                "username": alert.username,
                "user_login": str(getattr(data.event, "user_login", "") or ""),
                "user_id": str(getattr(data.event, "user_id", "") or ""),
                "followed_at": getattr(data.event, "followed_at", None) or "",
                "timestamp": alert.timestamp,
                "source": "twitch",
            }
            chatbot_response = chatbot_manager.process_event(
                EventType.FOLLOW, stamp_current(follow_data)
            )

            if chatbot_response:
                try:
                    _dispatch_chatbot_event_response(chatbot_response)
                    logger.debug(
                        f"Chatbot responded to follow from {alert.username}: {chatbot_response}"
                    )
                except Exception as send_error:
                    logger.error(
                        f"Error sending chatbot follow response: {str(send_error)}"
                    )

        except Exception as e:
            logger.error(
                f"Error processing follow through chatbot: {str(e)}", exc_info=True
            )

        # Add to activity feed
        _add_twitch_alert_to_feed(
            alert_type="Follow",
            message=f"{alert.username} just followed!",
            badge_type="follow",
            timestamp=str(int(alert.timestamp)),
            alert_id=alert.alert_id,
        )

    @_bus_handler("sub")
    async def on_sub(self, data: ChannelSubscriptionMessageEvent):
        self._note_event_received()
        logger.debug(
            f"Subscription message from {data.event.user_name}, cumulative months: {data.event.cumulative_months}"
        )

        username = data.event.user_name
        tier_str = str(data.event.tier)
        tier = int(tier_str[:-3]) if tier_str else 1  # Default to 1 if tier is weird
        user_msg = data.event.message.text if data.event.message else None
        cumulative_months = data.event.cumulative_months or 1  # Default to 1 if None
        current_timestamp = time.time()
        user_id = str(getattr(data.event, "user_id", "") or "") or None
        user_login = getattr(data.event, "user_login", None) or username

        from .twitch_subscriber_registry import get_subscriber_registry

        _sub_registry = get_subscriber_registry()
        _sub_registry.cancel_pending(user_id)
        _record_known_subscriber(
            user_id=user_id,
            user_login=user_login,
            source="channel.subscription.message",
            cumulative_months=cumulative_months,
        )

        # If this is a resub (cumulative_months > 1), delegate to the resub handler
        if cumulative_months > 1:
            if _sub_registry.was_new_sub_alerted_recently(user_id):
                logger.info(
                    "Skipping resub overlay for %s: verified new-sub already emitted",
                    username,
                )
                return
            logger.debug(
                f"Delegating to resub handler for {username} with {cumulative_months} cumulative months"
            )
            await self.on_resub(data)
            return

        if _sub_registry.was_new_sub_alerted_recently(user_id):
            logger.info(
                "Skipping duplicate new-sub overlay for %s: already alerted recently",
                username,
            )
            return

        _sub_registry.mark_new_sub_alerted(user_id)

        # Handle as new subscription (cumulative_months == 1)
        logger.debug(f"Processing as new sub: {username}")
        duration_months = _duration_months_of(data.event)
        alert, emit_overlay = _overlay_alert_or_placeholder(
            alertutils.fetch_sub_alert(1),
            username=username,
            alert_type="sub",
            timestamp=current_timestamp,
        )
        alert.username = username
        alert.alert_type = "sub"
        alert.tier = tier
        alert.resub_month = alert.months_prepaid = 0
        alert.duration_months = duration_months
        alert.alert_id = alertutils.new_alert_id()
        alert.timestamp = current_timestamp
        alert.message = user_msg or ""  # Use empty string if None
        alert.emotes = _subscription_message_emotes(
            data.event.message if data.event.message else None
        )

        if user_msg:
            register_alert_user_message(str(data.event.user_id), user_msg)

        _queue_twitch_alert(alert, play=emit_overlay)

        # Track new subscription statistics
        try:
            stats_manager = statistics_manager.get_statistics_manager()
            stats_manager.increment_new_subs(username=username, tier=str(tier), **_viewer(data.event))
            logger.debug(f"Tracked new subscription statistics for {username}")
        except Exception as e:
            logger.error(f"Error tracking new subscription statistics: {e}")

        # Send instant alert
        if emit_overlay:
            try:
                if (
                    hasattr(web_engine, "web_engine_instance")
                    and web_engine.web_engine_instance
                ):
                    alert_data = {
                        "type": "sub",
                        "username": username,
                        "tier": tier,
                        "message": user_msg,
                        "emotes": alert.emotes,
                        "duration_months": duration_months,
                        "alert_id": alert.alert_id,
                        "timestamp": alert.timestamp,
                    }
                    _send_twitch_instant_alert(alert_data)
                    logger.debug(f"Sent instant alert for sub: {username}")
            except Exception as e:
                logger.error(
                    f"Error sending instant alert for sub: {str(e)}", exc_info=True
                )

        # Process through chatbot system
        try:
            chatbot_manager = get_chatbot_manager()
            sub_data = {
                "username": username,
                "user_login": str(user_login or ""),
                "user_id": str(user_id or ""),
                "tier": tier,
                "months": cumulative_months,
                "message": user_msg or "",
                "timestamp": alert.timestamp,
                "source": "twitch",
            }
            chatbot_response = chatbot_manager.process_event(
                EventType.SUBSCRIPTION, stamp_current(sub_data)
            )

            if chatbot_response:
                try:
                    _dispatch_chatbot_event_response(chatbot_response)
                    logger.debug(
                        f"Chatbot responded to subscription from {username}: {chatbot_response}"
                    )
                except Exception as send_error:
                    logger.error(
                        f"Error sending chatbot subscription response: {str(send_error)}"
                    )

        except Exception as e:
            logger.error(
                f"Error processing subscription through chatbot: {str(e)}",
                exc_info=True,
            )

        # Add to activity feed for new subscription
        from .uiwindows.activity_feed_model import sub_message

        _add_twitch_alert_to_feed(
            alert_type="Sub",
            message=sub_message(
                username, tier, duration_months, show_duration=_show_sub_duration()
            ),
            badge_type="sub",
            timestamp=str(int(alert.timestamp)),
            tier=tier,
            user_message=user_msg,
            alert_id=alert.alert_id,
            duration_months=duration_months if duration_months > 1 else None,
        )

        await _emit_connector_new_sub(
            tier=tier,
            username=username,
            message=user_msg or "",
            user_id=user_id,
            is_gift=False,
        )

    @_bus_handler("resub")
    async def on_resub(self, data: ChannelSubscriptionMessageEvent):
        """Handle resubscription events (cumulative_months > 1)"""
        self._note_event_received()
        logger.debug(
            f"Resubscription from {data.event.user_name} for {data.event.cumulative_months} months"
        )

        username = data.event.user_name
        tier_str = str(data.event.tier)
        tier = int(tier_str[:-3]) if tier_str else 1
        user_msg = data.event.message.text if data.event.message else None
        cumulative_months = data.event.cumulative_months or 1  # Default to 1 if None
        current_timestamp = time.time()
        user_id = str(getattr(data.event, "user_id", "") or "") or None
        user_login = getattr(data.event, "user_login", None) or username

        from .twitch_subscriber_registry import get_subscriber_registry

        _sub_registry = get_subscriber_registry()
        _sub_registry.cancel_pending(user_id)
        _record_known_subscriber(
            user_id=user_id,
            user_login=user_login,
            source="channel.subscription.message.resub",
            cumulative_months=cumulative_months,
        )

        # Fetch the appropriate resub alert from the database
        alert, emit_overlay = _overlay_alert_or_placeholder(
            alertutils.fetch_resub_alert(cumulative_months),
            username=username,
            alert_type="resub",
            timestamp=current_timestamp,
        )
        alert.username = username
        alert.alert_type = "resub"
        alert.tier = tier
        alert.message = user_msg or ""  # Use empty string if None
        alert.emotes = _subscription_message_emotes(
            data.event.message if data.event.message else None
        )
        duration_months = _duration_months_of(data.event)
        alert.months_prepaid = data.event.duration_months
        alert.duration_months = duration_months
        alert.resub_month = cumulative_months
        alert.alert_id = alertutils.new_alert_id()
        alert.timestamp = current_timestamp

        if user_msg:
            register_alert_user_message(str(data.event.user_id), user_msg)

        _queue_twitch_alert(alert, play=emit_overlay)

        # Track resubscription statistics
        try:
            stats_manager = statistics_manager.get_statistics_manager()
            stats_manager.increment_resubs(
                username=username, months=cumulative_months, tier=str(tier), **_viewer(data.event))
            logger.debug(f"Tracked resubscription statistics for {username}")
        except Exception as e:
            logger.error(f"Error tracking resubscription statistics: {e}")

        # Send instant alert
        if emit_overlay:
            try:
                if (
                    hasattr(web_engine, "web_engine_instance")
                    and web_engine.web_engine_instance
                ):
                    alert_data = {
                        "type": "resub",
                        "username": username,
                        "tier": tier,
                        "message": user_msg,
                        "emotes": alert.emotes,
                        "cumulative_months": cumulative_months,
                        "duration_months": duration_months,
                        "alert_id": alert.alert_id,
                        "timestamp": alert.timestamp,
                    }
                    _send_twitch_instant_alert(alert_data)
                    logger.debug(f"Sent instant alert for resub: {username}")
            except Exception as e:
                logger.error(
                    f"Error sending instant alert for resub: {str(e)}", exc_info=True
                )

        # Process through chatbot system
        try:
            chatbot_manager = get_chatbot_manager()
            resub_data = {
                "username": username,
                "user_login": str(user_login or ""),
                "user_id": str(user_id or ""),
                "tier": tier,
                "months": cumulative_months,
                "streak_months": getattr(data.event, "streak_months", None) or 0,
                "message": user_msg or "",
                "timestamp": alert.timestamp,
                "source": "twitch",
            }
            chatbot_response = chatbot_manager.process_event(
                EventType.RESUBSCRIPTION, stamp_current(resub_data)
            )

            if chatbot_response:
                try:
                    _dispatch_chatbot_event_response(chatbot_response)
                    logger.debug(
                        f"Chatbot responded to resubscription from {username}: {chatbot_response}"
                    )
                except Exception as send_error:
                    logger.error(
                        f"Error sending chatbot resubscription response: {str(send_error)}"
                    )

        except Exception as e:
            logger.error(
                f"Error processing resubscription through chatbot: {str(e)}",
                exc_info=True,
            )

        # Add to activity feed for resubscription
        from .uiwindows.activity_feed_model import resub_message

        _add_twitch_alert_to_feed(
            alert_type="Resub",
            message=resub_message(
                username,
                cumulative_months,
                tier,
                duration_months,
                show_duration=_show_sub_duration(),
            ),
            badge_type="resub",
            timestamp=str(int(alert.timestamp)),
            tier=tier,
            user_message=user_msg,
            alert_id=alert.alert_id,
            duration_months=duration_months if duration_months > 1 else None,
        )

        await _emit_connector_resub(
            tier=tier,
            username=username,
            message=user_msg or "",
            months=cumulative_months,
            streak_months=getattr(data.event, "streak_months", None) or 0,
            user_id=user_id,
        )

    @_bus_handler("new_sub")
    async def on_new_sub(self, data: ChannelSubscribeEvent):
        """Record gift recipients. New-sub alerts come from chat notice_type sub."""
        self._note_event_received()
        event = data.event
        user_id = str(getattr(event, "user_id", "") or "") or None
        user_login = getattr(event, "user_login", None) or None
        username = event.user_name
        is_gift = bool(getattr(event, "is_gift", False))

        if not is_gift:
            logger.debug(
                "Ignoring channel.subscribe for %s; new subs alert from chat notification",
                username,
            )
            return

        _record_known_subscriber(
            user_id=user_id,
            user_login=user_login or username,
            source="channel.subscribe.gift",
        )
        gifter_id = getattr(event, "gifter_user_id", None) or getattr(
            event, "gifter_id", None
        )
        note_gift_recipient(
            username or user_login or "",
            gifter_login=getattr(event, "gifter_user_login", None)
            or getattr(event, "gifter_login", None),
            gifter_id=str(gifter_id) if gifter_id else None,
            report="subscribe",
        )
        statistics_manager.record_safely("record_event", "giftsub_received", username, 1, **_viewer(event))
        logger.debug(
            "Skipping channel.subscribe alert for gift recipient %s",
            username,
        )

    async def _emit_new_sub_from_chat_notice(self, ev) -> None:
        """Alert a first-time sub from ``channel.chat.notification`` notice_type sub."""
        username = getattr(ev, "chatter_user_name", None) or "Someone"
        user_id = str(getattr(ev, "chatter_user_id", "") or "") or None
        user_login = getattr(ev, "chatter_user_login", None) or username
        sub_meta = getattr(ev, "sub", None)
        tier_raw = None
        is_prime = False
        if sub_meta is not None:
            if isinstance(sub_meta, dict):
                tier_raw = sub_meta.get("sub_tier") or sub_meta.get("tier")
                is_prime = sub_meta.get("is_prime") is True
            else:
                is_prime = getattr(sub_meta, "is_prime", None) is True
                tier_raw = getattr(sub_meta, "sub_tier", None) or getattr(
                    sub_meta, "tier", None
                )
        message = getattr(ev, "message", None)
        user_msg = _chat_notification_message_text(ev)
        await self._emit_verified_new_sub(
            username=username,
            user_id=user_id,
            user_login=user_login,
            tier=_paid_tier_from_plan(tier_raw),
            tier_raw=tier_raw,
            user_msg=user_msg,
            emotes=_subscription_message_emotes(message),
            duration_months=_duration_months_of(sub_meta),
            is_prime=is_prime,
        )

    def _emit_modiversary_notice(self, ev) -> None:
        """Show a modiversary in chat and both activity feeds (also after a restart). No overlay alert."""
        username = getattr(ev, "chatter_user_name", None) or "Someone"
        meta = getattr(ev, "modiversary", None)
        months = _int_from_watch_field(meta, "months")
        system_message = getattr(ev, "system_message", None) or ""
        if months < 1:
            months = _modiversary_months_from_texts(
                system_message, _chat_notification_message_text(ev)
            )
        if months < 1:
            logger.warning(
                "Modiversary notice skipped for %s: missing months",
                username,
            )
            return

        from .uiwindows.activity_feed import format_modiversary_message

        line = format_modiversary_message(username, months)
        logger.info("Modiversary for %s: %s months", username, months)
        # Chat draws the feed copy as a text line. Skip the event line then so
        # it is not shown twice. When alerts are off, the tagged event line is
        # the only copy and the template can hide it.
        if _twitch_alerts_enabled():
            now = time.time()
            alert_id = alertutils.new_alert_id()
            alertutils.alert_state_manager.store_completed_alert(alert_id, stamp_current({
                "alert_type": "modiversary", "alert_id": alert_id, "timestamp": now,
                "username": username, "months": months,
            }, platform=True))
            _add_twitch_alert_to_feed(
                alert_type="Modiversary",
                message=line,
                badge_type="modiversary",
                timestamp=str(int(now)),
                alert_id=alert_id,
                months=months,
                always_broadcast_html=True,
            )
        else:
            _send_chat_event_line(
                line,
                message_id=getattr(ev, "message_id", None),
                event_kind="modiversary",
            )

    async def _emit_verified_new_sub(
        self,
        *,
        username: str,
        user_id: Optional[str] = None,
        user_login: Optional[str] = None,
        tier: int = 1,
        tier_raw: Any = None,
        user_msg: Optional[str] = None,
        emotes=None,
        duration_months: int = 0,
        is_prime: bool = False,
    ) -> None:
        """Emit alert/feed/stats/chatbot/connector for a first-time sub.

        ``duration_months`` > 1: the sub was paid for several months at once.
        """
        from .twitch_subscriber_registry import get_subscriber_registry

        registry = get_subscriber_registry()
        if registry.was_new_sub_alerted_recently(user_id):
            logger.info(
                "Skipping verified new-sub emit for %s: already alerted",
                username,
            )
            return

        # Mark known + alerted before emitting to collapse races with on_sub.
        _record_known_subscriber(
            user_id=user_id,
            user_login=user_login or username,
            source="channel.chat.notification.sub",
        )
        registry.mark_new_sub_alerted(user_id)

        current_timestamp = time.time()

        logger.info("New subscription from %s (chat notification sub)", username)
        alert = alertutils.fetch_sub_alert(1)
        if alert is None:
            logger.warning("No sub alert configured, using default for %s", username)
            alert = alertutils.AlertObj()
            alert.alert_type = "sub"
        duration_months = int(duration_months or 0)
        alert.username = username
        alert.alert_type = "sub"
        alert.tier = tier
        alert.is_prime = bool(is_prime)
        alert.resub_month = alert.months_prepaid = 0
        alert.duration_months = duration_months
        alert.alert_id = alertutils.new_alert_id()
        alert.timestamp = current_timestamp
        alert.message = user_msg or ""
        alert.emotes = emotes

        _queue_twitch_alert(alert)

        try:
            stats_manager = statistics_manager.get_statistics_manager()
            stats_manager.increment_new_subs(
                username=username, tier="Prime" if is_prime else str(tier), user_id=user_id or "", login=user_login or "")
        except Exception as e:
            logger.error(f"Error tracking new subscription statistics: {e}")

        try:
            if (
                hasattr(web_engine, "web_engine_instance")
                and web_engine.web_engine_instance
            ):
                alert_data = {
                    "type": "sub",
                    "username": username,
                    "tier": tier,
                    "is_prime": bool(is_prime),
                    "message": user_msg,
                    "emotes": alert.emotes,
                    "duration_months": duration_months,
                    "alert_id": alert.alert_id,
                    "timestamp": alert.timestamp,
                }
                _send_twitch_instant_alert(alert_data)
        except Exception as e:
            logger.error(
                f"Error sending instant alert for sub: {str(e)}", exc_info=True
            )

        try:
            chatbot_manager = get_chatbot_manager()
            sub_data = {
                "username": username,
                "user_login": str(user_login or username or "").lower(),
                "user_id": str(user_id or ""),
                "tier": tier,
                "months": 1,
                "message": user_msg or "",
                "timestamp": alert.timestamp,
                "source": "twitch",
            }
            chatbot_response = chatbot_manager.process_event(
                EventType.SUBSCRIPTION, stamp_current(sub_data)
            )
            if chatbot_response:
                try:
                    _dispatch_chatbot_event_response(chatbot_response)
                except Exception as send_error:
                    logger.error(
                        f"Error sending chatbot subscription response: {str(send_error)}"
                    )
        except Exception as e:
            logger.error(
                f"Error processing subscription through chatbot: {str(e)}",
                exc_info=True,
            )

        from .uiwindows.activity_feed_model import sub_message

        _add_twitch_alert_to_feed(
            alert_type="Sub",
            message=sub_message(
                username, tier, duration_months, show_duration=_show_sub_duration()
            ),
            badge_type="sub",
            timestamp=str(int(alert.timestamp)),
            tier=tier,
            user_message=user_msg,
            alert_id=alert.alert_id,
            duration_months=duration_months if duration_months > 1 else None,
        )

        await _emit_connector_new_sub(
            tier=tier_raw if tier_raw is not None else tier,
            username=username,
            message=user_msg or "",
            user_id=user_id,
            is_gift=False,
        )


    @_bus_handler("subscription_end")
    async def on_subscription_end(self, data: ChannelSubscriptionEndEvent):
        """Keep lapsed subscribers in the ever-subscribed registry (no alert)."""
        self._note_event_received()
        event = data.event
        user_id = str(getattr(event, "user_id", "") or "") or None
        user_login = getattr(event, "user_login", None) or getattr(
            event, "user_name", None
        )
        _record_known_subscriber(
            user_id=user_id,
            user_login=user_login,
            source="channel.subscription.end",
        )
        try:
            from .twitch_subscriber_registry import get_subscriber_registry

            get_subscriber_registry().cancel_pending(user_id)
        except Exception:
            pass
        logger.debug(
            "Recorded subscription end for %s (kept in ever-subscribed registry)",
            user_login or user_id,
        )
        _emit_connector_event(
            "twitch_sub_ended",
            {
                "username": getattr(event, "user_name", None) or user_login or "",
                "user_login": user_login or "",
                "user_id": user_id or "",
                "tier": _paid_tier_from_plan(getattr(event, "tier", None)),
            },
        )

    @_bus_handler("gift_sub", connector="giftsub")
    async def on_sub_gift(self, data: ChannelSubscriptionGiftEvent):
        self._note_event_received()
        logger.debug(
            f"Gift subscription from {data.event.user_name} for {data.event.total} months"
        )
        alert = alertutils.fetch_giftsub_alert(data.event.total)
        if alert is None:
            logger.warning(
                "No giftsub alert configured for qty %s, using default",
                data.event.total,
            )
            alert = alertutils.AlertObj()
            alert.alert_type = "giftsub"
        gifter_name = (
            data.event.user_name if not data.event.is_anonymous else "Anonymous"
        )
        gifter_login = getattr(data.event, "user_login", None) or (
            None if data.event.is_anonymous else data.event.user_name
        )
        gifter_id = getattr(data.event, "user_id", None)
        alert.username = gifter_name or "Anonymous"
        alert.anonymous = bool(data.event.is_anonymous)
        alert.alert_type = "giftsub"
        alert.tier = int(str(data.event.tier)[:-3])
        alert.gift_qty = int(str(data.event.total))
        alert.recipient = ""
        alert.alert_id = alertutils.new_alert_id()
        alert.timestamp = time.time()
        # So the emitted alert can find its months in the chat sub_gift notices.
        _note_gift_alert_gifter(
            alert.alert_id,
            gifter_login=None if alert.anonymous else gifter_login,
            gifter_id=None if alert.anonymous else (str(gifter_id) if gifter_id else None),
        )

        cumulative = getattr(data.event, "cumulative_total", None)
        chatbot_data = {
            "username": gifter_name,
            "user_login": "" if alert.anonymous else str(gifter_login or ""),
            "user_id": "" if alert.anonymous else str(gifter_id or ""),
            "is_anonymous": bool(alert.anonymous),
            "tier": alert.tier,
            "amount": alert.gift_qty,
            "quantity": alert.gift_qty,
            "total_gifts": cumulative if cumulative is not None else "",
            "timestamp": alert.timestamp,
            "source": "twitch",
        }
        if alert.gift_qty != 1:
            _tell_chatbot_about_gift(alert, chatbot_data)

        # Track gift sub statistics immediately when event occurs
        try:
            stats_manager = statistics_manager.get_statistics_manager()
            stats_manager.increment_gift_subs(
                gift_quantity=alert.gift_qty,
                username=gifter_name,
                alert_name=alert.alert_name,
                **({} if alert.anonymous else _viewer(data.event)),
            )
            logger.debug(
                f"Tracked gift sub statistics for {gifter_name}: {alert.gift_qty} subs"
            )
        except Exception as e:
            logger.error(f"Error tracking gift sub statistics: {e}")

        # Queue + instant + activity feed: multi-gifts emit immediately; single gifts (and
        # their chatbot reply) wait briefly for the recipient's name from channel.subscribe /
        # chat sub_gift.
        if alert.gift_qty == 1:
            begin_single_gift_wait(
                alert,
                gifter_login=None if alert.anonymous else gifter_login,
                gifter_id=(
                    None
                    if alert.anonymous
                    else (str(gifter_id) if gifter_id else None)
                ),
                chatbot_data=chatbot_data,
            )
        else:
            _emit_giftsub_alert_and_instant(alert)

    @_bus_handler("bits_use", connector="bits")
    async def on_bits_use(self, data: ChannelBitsUseEvent):
        self._note_event_received()
        logger.debug(f"Bits cheered by {data.event.user_name}: {data.event.bits}")
        event_type = str(getattr(data.event, "type", "") or "").lower()
        bits_amount = int(str(data.event.bits))
        is_anonymous = is_anonymous_cheerer(data.event)

        if (
            event_type == "cheer"
            and hasattr(data.event, "message")
            and data.event.message
        ):
            user_id = "anonymous" if is_anonymous else str(getattr(data.event, "user_id", "") or "anonymous")
            msg = data.event.message
            text = getattr(msg, "text", "") or ""
            fragments = getattr(msg, "fragments", None)
            serialized_fragments = (
                serialize_bits_message_fragments(fragments) if fragments else None
            )
            emote_positions = extract_emotes_positions_from_fragments(text, fragments)
            _store_cheer_bits_message(
                user_id, bits_amount, text, serialized_fragments, emote_positions
            )
            logger.debug(
                f"Cached cheer bits message for {user_id} ({bits_amount} bits)"
            )
            return

        alert, emit_overlay = _overlay_alert_or_placeholder(
            alertutils.fetch_cheer_alert(data.event.bits),
            username=data.event.user_name if not bool(getattr(data.event, "is_anonymous", False)) else "Anonymous",
            alert_type="bit",
            timestamp=time.time(),
        )
        is_anonymous = bool(getattr(data.event, "is_anonymous", False))
        username_display = (
            data.event.user_name if not is_anonymous else "Anonymous"
        )
        alert.username = username_display or "Anonymous"
        alert.anonymous = is_anonymous
        alert.alert_type = "bit"
        alert.amt_cheered = bits_amount
        alert.alert_id = alertutils.new_alert_id()
        alert.timestamp = time.time()
        if hasattr(data.event, "message") and data.event.message:
            _apply_bits_message_to_alert(alert, data.event.message)
        _apply_gigantified_emote_to_alert(
            alert, getattr(data.event, "power_up", None)
        )
        # Cheers return above (channel.cheer alerts them); only Power-ups go on.
        power_up_type = _bits_use_power_up_label(data.event)
        alert.power_up_type = power_up_type
        if power_up_type:
            _queue_twitch_alert(alert, play=emit_overlay)
            activity_message = (
                f"{alert.username} used the {power_up_type} Power-up "
                f"for {alert.amt_cheered} bits!"
            )

            # Send instant alert
            if emit_overlay:
                try:
                    if (
                        hasattr(web_engine, "web_engine_instance")
                        and web_engine.web_engine_instance
                    ):
                        alert_data = {
                            "type": "bits_use",
                            "username": alert.username,
                            "anonymous": alert.anonymous,
                            "amt_cheered": alert.amt_cheered,
                            "message": alert.message,
                            "fragments": alert.fragments,
                            "emotes": alert.emotes,
                            "power_up_type": power_up_type,
                            "is_gigantified_emote": alert.is_gigantified_emote,
                            "gigantified_emote_id": alert.gigantified_emote_id,
                            "gigantified_emote_name": alert.gigantified_emote_name,
                            "alert_id": alert.alert_id,
                            "timestamp": alert.timestamp,
                        }
                        _send_twitch_instant_alert(alert_data)
                        logger.debug(f"Sent instant alert for bits_use: {alert.username}")
                except Exception as e:
                    logger.error(
                        f"Error sending instant alert for bits_use: {str(e)}", exc_info=True
                    )

            # Process through chatbot system
            try:
                chatbot_manager = get_chatbot_manager()
                power_msg = getattr(data.event, "message", None)
                bits_data = {
                    "username": alert.username,
                    "user_login": ""
                    if is_anonymous
                    else str(getattr(data.event, "user_login", "") or ""),
                    "user_id": ""
                    if is_anonymous
                    else str(getattr(data.event, "user_id", "") or ""),
                    "amount": alert.amt_cheered,
                    "message": str(getattr(power_msg, "text", "") or "")
                    if power_msg is not None and not isinstance(power_msg, str)
                    else str(power_msg or ""),
                    "power_up_type": power_up_type,
                    "timestamp": alert.timestamp,
                    "source": "twitch",
                }
                chatbot_response = chatbot_manager.process_event(
                    EventType.BITS, stamp_current(bits_data)
                )

                if chatbot_response:
                    try:
                        _dispatch_chatbot_event_response(chatbot_response)
                        logger.debug(
                            f"Chatbot responded to bits from {alert.username}: {chatbot_response}"
                        )
                    except Exception as send_error:
                        logger.error(
                            f"Error sending chatbot bits response: {str(send_error)}"
                        )

            except Exception as e:
                logger.error(
                    f"Error processing bits through chatbot: {str(e)}", exc_info=True
                )

            # Track bit statistics immediately when power-up event occurs
            try:
                stats_manager = statistics_manager.get_statistics_manager()
                stats_manager.increment_bit_alerts(
                    bit_amount=alert.amt_cheered,
                    username=alert.username,
                    alert_name=alert.alert_name,
                    **({} if is_anonymous else _viewer(data.event)),
                )
                logger.debug(
                    f"Tracked power-up bit statistics for {alert.username}: {alert.amt_cheered} bits"
                )
            except Exception as e:
                logger.error(f"Error tracking power-up bit statistics: {e}")

            # Add to activity feed
            _add_twitch_alert_to_feed(
                alert_type="Bits",
                message=activity_message,
                badge_type="bits",
                timestamp=str(int(alert.timestamp)),
                user_message="",
                alert_id=alert.alert_id,
                username=alert.username,
                amt_cheered=alert.amt_cheered,
                power_up_type=power_up_type,
            )

    @_bus_handler("cheer")
    async def on_cheer(self, data: ChannelCheerEvent):
        self._note_event_received()
        logger.debug(f"Bits cheered by {data.event.user_name}: {data.event.bits}")
        alert, emit_overlay = _overlay_alert_or_placeholder(
            alertutils.fetch_cheer_alert(data.event.bits),
            username=data.event.user_name if not bool(getattr(data.event, "is_anonymous", False)) else "Anonymous",
            alert_type="bit",
            timestamp=time.time(),
        )
        is_anonymous = bool(getattr(data.event, "is_anonymous", False))
        username_display = (
            data.event.user_name if not is_anonymous else "Anonymous"
        )
        alert.username = username_display or "Anonymous"
        alert.anonymous = is_anonymous
        alert.alert_type = "bit"
        alert.amt_cheered = int(str(data.event.bits))
        cache_user_id = (
            "anonymous"
            if is_anonymous
            else str(getattr(data.event, "user_id", "") or "anonymous")
        )
        alert.message = data.event.message or ""
        cached = _cheer_bits_message(cache_user_id, alert.amt_cheered, alert.message)
        if cached:
            alert.message = cached.get("text") or alert.message
            alert.fragments = cached.get("fragments")
            alert.emotes = cached.get("emotes")
        else:
            alert.fragments = None
            alert.emotes = None
        if alert.message:
            register_alert_user_message(cache_user_id, alert.message)
        alert.alert_id = alertutils.new_alert_id()
        alert.timestamp = time.time()
        _queue_twitch_alert(alert, play=emit_overlay)

        # Send instant alert
        if emit_overlay:
            try:
                if (
                    hasattr(web_engine, "web_engine_instance")
                    and web_engine.web_engine_instance
                ):
                    alert_data = {
                        "type": "cheer",
                        "username": username_display,
                        "anonymous": alert.anonymous,
                        "amt_cheered": alert.amt_cheered,
                        "message": alert.message,
                        "fragments": alert.fragments,
                        "emotes": alert.emotes,
                        "alert_id": alert.alert_id,
                        "timestamp": alert.timestamp,
                    }
                    _send_twitch_instant_alert(alert_data)
                    logger.debug(f"Sent instant alert for cheer: {username_display}")
            except Exception as e:
                logger.error(
                    f"Error sending instant alert for cheer: {str(e)}", exc_info=True
                )

        # Track bit statistics immediately when event occurs
        try:
            stats_manager = statistics_manager.get_statistics_manager()
            stats_manager.increment_bit_alerts(
                bit_amount=alert.amt_cheered,
                username=username_display,
                alert_name=alert.alert_name,
                **({} if is_anonymous else _viewer(data.event)),
            )
            logger.debug(
                f"Tracked bit statistics for {username_display}: {alert.amt_cheered} bits"
            )
        except Exception as e:
            logger.error(f"Error tracking bit statistics: {e}")

        activity_message = f"{username_display} cheered {alert.amt_cheered} bits!"

        # Process through chatbot system
        try:
            chatbot_manager = get_chatbot_manager()
            cheer_data = {
                "username": username_display,
                "user_login": ""
                if alert.anonymous
                else str(getattr(data.event, "user_login", "") or ""),
                "user_id": ""
                if alert.anonymous
                else str(getattr(data.event, "user_id", "") or ""),
                "amount": alert.amt_cheered,
                "message": alert.message or "",
                "power_up_type": "",
                "timestamp": alert.timestamp,
                "source": "twitch",
            }
            chatbot_response = chatbot_manager.process_event(EventType.BITS, stamp_current(cheer_data))

            if chatbot_response:
                try:
                    _dispatch_chatbot_event_response(chatbot_response)
                    logger.debug(
                        f"Chatbot responded to cheer from {username_display}: {chatbot_response}"
                    )
                except Exception as send_error:
                    logger.error(
                        f"Error sending chatbot cheer response: {str(send_error)}"
                    )

        except Exception as e:
            logger.error(
                f"Error processing cheer through chatbot: {str(e)}", exc_info=True
            )

        # Add to activity feed
        _add_twitch_alert_to_feed(
            alert_type="Bits",
            message=activity_message,
            badge_type="bits",
            timestamp=str(int(alert.timestamp)),
            user_message=alert.message,
            alert_id=alert.alert_id,
        )

    @_bus_handler("raid", connector="raid")
    async def on_raid(self, data: ChannelRaidEvent):
        self._note_event_received()
        logger.debug(
            f"Raid from {data.event.from_broadcaster_user_name} with {data.event.viewers} viewers"
        )
        alert, emit_overlay = _overlay_alert_or_placeholder(
            alertutils.fetch_raid_alert(data.event.viewers),
            username=data.event.from_broadcaster_user_name,
            alert_type="raid",
            timestamp=time.time(),
        )
        alert.username = data.event.from_broadcaster_user_name
        alert.alert_type = "raid"
        alert.raider_count = int(str(data.event.viewers))
        alert.alert_id = alertutils.new_alert_id()
        alert.timestamp = time.time()

        game_name = None
        try:
            # The category is a bonus: the alert doesn't wait long for it.
            channel_infos = await asyncio.wait_for(
                self.twitch.get_channel_information(data.event.from_broadcaster_user_id),
                _RAID_LOOKUP_TIMEOUT_SECONDS,
            )
            if channel_infos and channel_infos[0].game_name:
                game_name = channel_infos[0].game_name
                alert.game_name = game_name
        except Exception as e:
            logger.warning(
                f"Could not fetch channel info for raider {alert.username}: {str(e) or type(e).__name__}"
            )

        _queue_twitch_alert(alert, play=emit_overlay)

        # Send instant alert
        if emit_overlay:
            try:
                if (
                    hasattr(web_engine, "web_engine_instance")
                    and web_engine.web_engine_instance
                ):
                    alert_data = {
                        "type": "raid",
                        "username": alert.username,
                        "raider_count": alert.raider_count,
                        "alert_id": alert.alert_id,
                        "timestamp": alert.timestamp,
                    }
                    _send_twitch_instant_alert(alert_data)
                    logger.debug(f"Sent instant alert for raid: {alert.username}")
            except Exception as e:
                logger.error(
                    f"Error sending instant alert for raid: {str(e)}", exc_info=True
                )

        # Track raid statistics immediately when event occurs
        try:
            stats_manager = statistics_manager.get_statistics_manager()
            stats_manager.increment_raids(
                username=alert.username, alert_name=alert.alert_name, raiders=alert.raider_count,
                **_viewer(data.event, "from_broadcaster_"),
            )
            logger.debug(
                f"Tracked raid statistics for {alert.username}: {alert.raider_count} viewers"
            )
        except Exception as e:
            logger.error(f"Error tracking raid statistics: {e}")

        # Send shoutout to the raider
        try:
            shoutout_game = game_name or "Unknown"
            shoutout_message = f"HEY CHAT! Check out @{data.event.from_broadcaster_user_name} 's channel: https://twitch.tv/{data.event.from_broadcaster_user_login or data.event.from_broadcaster_user_name} . How was {shoutout_game}?"
            if self._raid_shoutout_enabled("helix"):
                await self.send_shoutout(
                    data.event.from_broadcaster_user_id,
                    raider_name=data.event.from_broadcaster_user_name,
                )
            if self._raid_shoutout_enabled("chat"):
                from .chatbot import send_chatbot_message

                _run_chatbot_in_order(lambda: send_chatbot_message(shoutout_message))
            logger.debug(f"Sent shoutout to {alert.username}")
        except Exception as e:
            logger.error(
                f"Failed to send shoutout to {alert.username}: {str(e)}", exc_info=True
            )

        # Process through chatbot system
        try:
            chatbot_manager = get_chatbot_manager()
            raider_login = str(
                getattr(data.event, "from_broadcaster_user_login", "") or ""
            )
            raider_id = str(getattr(data.event, "from_broadcaster_user_id", "") or "")
            raid_data = {
                "username": alert.username,
                "user_login": raider_login,
                "user_id": raider_id,
                "raider_name": alert.username,
                "raider_login": raider_login,
                "raider_id": raider_id,
                "viewer_count": alert.raider_count,
                "game": game_name or "",
                "timestamp": alert.timestamp,
                "source": "twitch",
            }
            chatbot_response = chatbot_manager.process_event(EventType.RAID, stamp_current(raid_data))

            if chatbot_response:
                try:
                    _dispatch_chatbot_event_response(chatbot_response)
                    logger.debug(
                        f"Chatbot responded to raid from {alert.username}: {chatbot_response}"
                    )
                except Exception as send_error:
                    logger.error(
                        f"Error sending chatbot raid response: {str(send_error)}"
                    )

        except Exception as e:
            logger.error(
                f"Error processing raid through chatbot: {str(e)}", exc_info=True
            )

        # Add to activity feed
        from .uiwindows.activity_feed import format_raid_activity_message

        _add_twitch_alert_to_feed(
            alert_type="Raid",
            message=format_raid_activity_message(
                alert.username, alert.raider_count, game_name
            ),
            badge_type="raid",
            timestamp=str(int(alert.timestamp)),
            alert_id=alert.alert_id,
            raider_count=alert.raider_count,
            game_name=game_name,
        )

    async def no_point_reward_setup(self, data):
        # Store alert in AlertStateManager
        alert = alertutils.AlertObj()
        alert.alert_type = "point"
        alert.alert_name = data.event.reward.title
        alert.twitch_reward_id = data.event.reward.id
        alert.message = data.event.user_input
        alert.username = data.event.user_name
        alert.alert_id = alertutils.new_alert_id()
        alert.timestamp = time.time()
        alert.point_cost = int(data.event.reward.cost or 0)
        if _twitch_alerts_enabled():
            alertutils.alert_state_manager.store_completed_alert(
            alert.alert_id, stamp_current(alert.__dict__)
            )

        # No Alert Settings entry: nothing queues. (A template only shows a reward's alert
        # when that alert is tied to it in Alert Settings.)
        try:
            if (
                hasattr(web_engine, "web_engine_instance")
                and web_engine.web_engine_instance
            ):
                alert_data = {
                    "type": "points",
                    "username": alert.username,
                    "alert_name": alert.alert_name,
                    "message": alert.message,
                    "twitch_reward_id": alert.twitch_reward_id,
                    "alert_id": alert.alert_id,
                    "timestamp": alert.timestamp,
                    "point_cost": int(data.event.reward.cost or 0),
                }
                _send_twitch_instant_alert(alert_data)
                logger.debug(
                    "Sent instant alert for unconfigured points redemption: %s",
                    alert.username,
                )
        except Exception as e:
            logger.error(
                f"Error sending instant alert for unconfigured points redemption: {str(e)}",
                exc_info=True,
            )

        # Add to activity feed
        _add_twitch_alert_to_feed(
            alert_type="Points",
            message=f"{data.event.user_name} redeemed '{data.event.reward.title}'!",
            badge_type="points",
            timestamp=str(int(time.time())),
            user_message=data.event.user_input,
            alert_id=alert.alert_id,
            point_cost=int(data.event.reward.cost or 0),
        )
        # Rewards without an alert count too, but not as an alert.
        statistics_manager.record_safely(
            "record_event", "point_redeem", alert.username, alert.point_cost, alert.alert_name, **_viewer(data.event))
        statistics_manager.record_safely(
            "increment_channel_points_redeemed", alert.point_cost, alert.username, **_viewer(data.event))
        _notify_chatbot_event(
            EventType.CHANNEL_POINT_REDEMPTION,
            _points_chatbot_data(data, alert),
        )

    @_bus_handler("points", connector="points")
    async def on_points(self, data: ChannelPointsCustomRewardRedemptionAddEvent):
        self._note_event_received()
        logger.debug(
            f"Channel points redemption by {data.event.user_name} for {data.event.reward.title}"
        )
        alert = alertutils.fetch_point_alert(data.event.reward.id)
        if alert is None and alert_template_ties.autofill_entry_for_reward(
            data.event.reward.id, data.event.reward.title, data.event.reward.cost or 0
        ):
            # Paired with a "Queued" template by name before: it has an alert now.
            alert = alertutils.fetch_point_alert(data.event.reward.id)
        if alert is None:
            await self.no_point_reward_setup(data)
            return
        alert.username = data.event.user_name
        alert.alert_name = data.event.reward.title
        alert.alert_type = "point"
        alert.message = data.event.user_input
        alert.twitch_reward_id = data.event.reward.id
        alert.alert_id = alertutils.new_alert_id()
        alert.timestamp = time.time()
        alert.point_cost = data.event.reward.cost
        # Kept so the redemption can be marked FULFILLED once its alert has played.
        alert.redemption_id = str(getattr(data.event, "id", "") or "")
        status = getattr(data.event, "status", "")
        alert.redemption_status = str(getattr(status, "value", status) or "").lower()
        if alert.enable_alert:
            _queue_twitch_alert(alert)
        else:
            # Alert turned off: keep the record so history and replay still work.
            _queue_twitch_alert(alert, play=False)

        # Send instant alert
        try:
            if (
                hasattr(web_engine, "web_engine_instance")
                and web_engine.web_engine_instance
            ):
                alert_data = {
                    "type": "points",
                    "username": alert.username,
                    "alert_name": alert.alert_name,
                    "message": alert.message,
                    "twitch_reward_id": alert.twitch_reward_id,
                    "alert_id": alert.alert_id,
                    "timestamp": alert.timestamp,
                    "point_cost": int(alert.point_cost or 0),
                }
                _send_twitch_instant_alert(alert_data)
                logger.debug(
                    f"Sent instant alert for points redemption: {alert.username}"
                )
        except Exception as e:
            logger.error(
                f"Error sending instant alert for points redemption: {str(e)}",
                exc_info=True,
            )

        # Track point redemption statistics immediately when event occurs
        try:
            stats_manager = statistics_manager.get_statistics_manager()
            stats_manager.increment_point_alerts(
                username=alert.username,
                alert_name=alert.alert_name,
                points_amount=int(alert.point_cost or 0),
                **_viewer(data.event),
            )
            # Track total channel points redeemed
            stats_manager.increment_channel_points_redeemed(
                points_amount=alert.point_cost, username=alert.username, **_viewer(data.event)
            )
            logger.debug(f"Tracked point redemption statistics for {alert.username}")
        except Exception as e:
            logger.error(f"Error tracking point redemption statistics: {e}")

        # Add to activity feed
        _add_twitch_alert_to_feed(
            alert_type="Points",
            message=f"{alert.username} redeemed '{alert.alert_name}'!",
            badge_type="points",
            timestamp=str(int(alert.timestamp)),
            user_message=alert.message,
            alert_id=alert.alert_id,
            point_cost=int(alert.point_cost or 0),
        )
        _notify_chatbot_event(
            EventType.CHANNEL_POINT_REDEMPTION,
            _points_chatbot_data(data, alert),
        )

    def _queue_hype_train_level_alerts(self, event, *, begin: bool = False) -> None:
        """Queue the Alerts → Hype Train alert for each level this train newly reached.

        Progress events arrive on every contribution, so the last announced level is kept per
        train (``event.id``; trains without one share a slot, Twitch runs one per channel).

        All-time high: the record is read once per train, from the first event Mycelian sees
        (``all_time_high_level`` at begin is the channel's record before this train). The first
        level above that record plays the "New all-time high" alert (when one is set up) instead
        of the level alert, once per train. Without a known record (no earlier train, which Twitch
        reports as level 1 with a total of 0, or Mycelian joined mid-train after Twitch already
        counted it) no record alert plays.
        """
        try:
            level = int(getattr(event, "level", 0) or 0)
        except (TypeError, ValueError):
            return
        if level <= 0:
            return
        trains = getattr(self, "_hype_level_state", None)
        if trains is None:
            trains = self._hype_level_state = {}
        train_id = str(getattr(event, "id", "") or "")
        state = trains.get(train_id)
        if state is None:
            try:
                record = int(getattr(event, "all_time_high_level", 0) or 0)
            except (TypeError, ValueError):
                record = 0
            if getattr(event, "all_time_high_total", None) == 0:
                record = 0
            # Joined mid-train: count the levels already passed as announced.
            state = trains[train_id] = {"announced": 0 if begin else level - 1, "record": record, "record_played": False}
        if level <= state["announced"]:
            return
        train_type = _hype_train_type_from_event(event)
        try:
            total = int(getattr(event, "total", 0) or 0)
        except (TypeError, ValueError):
            total = 0
        for reached in range(state["announced"] + 1, level + 1):
            is_record = bool(state["record"]) and reached > state["record"] and not state["record_played"]
            if is_record:
                state["record_played"] = True
            alert = alertutils.fetch_hype_train_alert(reached, record=is_record)
            if alert is None:
                continue
            alert.alert_type = "hype_train_level"
            alert.hype_train_level = reached
            alert.hype_train_record = is_record
            alert.hype_train_type = train_type or ""
            alert.hype_train_total = total
            alert.hype_train_in_progress = True
            alert.username = ""
            alert.alert_id = alertutils.new_alert_id()
            alert.timestamp = time.time()
            _queue_twitch_alert(alert)
            _add_twitch_alert_to_feed(
                alert_type="Hype Train",
                message=f"Hype Train Level {reached}!",
                badge_type="hype_train_level",
                timestamp=str(int(alert.timestamp)),
                alert_id=alert.alert_id,
                level=reached,
                hype_train_type=train_type,
            )
        state["announced"] = level

    @_bus_handler("hype_train_start", connector="hype_train_start")
    async def on_hype_train_start(
        self, data: HypeTrainEvent
    ):  # data.event is HypeTrainBeginEventData
        self._note_event_received()
        starter = _hype_train_starter(data.event)
        conductor_name = starter["username"]
        level = data.event.level
        logger.debug(f"Hype train started by {conductor_name or '(unknown)'} at level {level}")

        current_ts = time.time()

        # Stored like other events so the feed row has an id to replay.
        start_alert = alertutils.AlertObj()
        start_alert.alert_type = "hype_train_start"
        start_alert.username = conductor_name
        try:
            start_alert.hype_train_level = int(level or 0)
        except (TypeError, ValueError):
            start_alert.hype_train_level = 0
        start_alert.hype_train_in_progress = True
        start_alert.alert_id = alertutils.new_alert_id()
        start_alert.timestamp = current_ts
        if _twitch_alerts_enabled():
            alertutils.alert_state_manager.store_completed_alert(
                start_alert.alert_id, stamp_current(dict(start_alert.__dict__))
            )
        try:
            self._queue_hype_train_level_alerts(data.event, begin=True)
        except Exception as e:
            logger.error("Error queueing Hype Train level alert: %s", e, exc_info=True)

        # Send instant alert
        try:
            if (
                hasattr(web_engine, "web_engine_instance")
                and web_engine.web_engine_instance
            ):
                alert_data = {
                    "type": "hype_train_start",
                    "conductor_name": conductor_name,
                    "level": level,
                    "total": getattr(data.event, "total", None) or 0,
                    "alert_id": start_alert.alert_id,
                    "timestamp": current_ts,
                }
                _send_twitch_instant_alert(alert_data)
                logger.debug(
                    f"Sent instant alert for hype train start: {conductor_name}"
                )
        except Exception as e:
            logger.error(
                f"Error sending instant alert for hype train start: {str(e)}",
                exc_info=True,
            )

        _add_twitch_alert_to_feed(
            alert_type="Hype Train",
            message=f"Hype Train started{f' by {conductor_name}' if conductor_name else ''}! Level {level}.",
            badge_type="hype_train",
            timestamp=str(int(current_ts)),
            alert_id=start_alert.alert_id,
            level=level,
            hype_train_type=_hype_train_type_from_event(data.event),
        )

        # Emit hype train active websocket event
        if (
            hasattr(web_engine, "web_engine_instance")
            and web_engine.web_engine_instance
        ):
            hype_train_data = {
                "level": level,
                "conductor_name": conductor_name,
                "event_type": "start",
                **_hype_train_timing(data.event),
            }
            web_engine.web_engine_instance.hype_train_status_update(
                True, hype_train_data
            )

        _notify_chatbot_event(
            EventType.HYPE_TRAIN_START,
            {
                **starter,
                "username": conductor_name or "A viewer",  # replies are sentences with a name in them
                "level": level,
                "timestamp": current_ts,
                "source": "twitch",
            },
        )

    @_bus_handler("hype_train_progress")
    async def on_hype_train_progress(
        self, data: HypeTrainEvent
    ):
        self._note_event_received()
        logger.debug(
            f"Hype train progress: Level {data.event.level}, Progress: {data.event.progress}/{data.event.goal}"
        )
        # username = data.event.user_name # HypeTrainEvent does not have user_name directly
        try:
            self._queue_hype_train_level_alerts(data.event)
        except Exception as e:
            logger.error("Error queueing Hype Train level alert: %s", e, exc_info=True)

        # Send instant alert
        try:
            if (
                hasattr(web_engine, "web_engine_instance")
                and web_engine.web_engine_instance
            ):
                alert_data = {
                    "type": "hype_train_progress",
                    "level": data.event.level,
                    "progress": data.event.progress,
                    "goal": data.event.goal,
                    "total": getattr(data.event, "total", None) or 0,
                    "timestamp": time.time(),
                }
                _send_twitch_instant_alert(alert_data)
                logger.debug(
                    f"Sent instant alert for hype train progress: Level {data.event.level}"
                )
        except Exception as e:
            logger.error(
                f"Error sending instant alert for hype train progress: {str(e)}",
                exc_info=True,
            )

        # Emit hype train active websocket event with progress data
        if (
            hasattr(web_engine, "web_engine_instance")
            and web_engine.web_engine_instance
        ):
            hype_train_data = {
                "level": data.event.level,
                "progress": data.event.progress,
                "goal": data.event.goal,
                "event_type": "progress",
                **_hype_train_timing(data.event),
            }
            web_engine.web_engine_instance.hype_train_status_update(
                True, hype_train_data
            )

        _notify_chatbot_event(
            EventType.HYPE_TRAIN_PROGRESS,
            {
                "username": "",
                "level": data.event.level,
                "progress": data.event.progress,
                "goal": data.event.goal,
                "timestamp": time.time(),
                "source": "twitch",
            },
        )

        event = data.event
        train_type = getattr(event, "type", "") or ""
        _emit_connector_event("twitch_hype_train_progress", {
            "level": int(getattr(event, "level", 0) or 0),
            "progress": int(getattr(event, "progress", 0) or 0),
            "goal": int(getattr(event, "goal", 0) or 0),
            "total": int(getattr(event, "total", 0) or 0),
            "type": str(getattr(train_type, "value", train_type) or ""),
            "is_shared_train": bool(getattr(event, "is_shared_train", False)),
            "all_time_high_level": int(getattr(event, "all_time_high_level", 0) or 0),
        })

    @_bus_handler("hype_train_end", connector="hype_train_end")
    async def on_hype_train_end(
        self, data: HypeTrainEndEvent
    ):  # data.event is HypeTrainEndEventData
        self._note_event_received()
        logger.debug(f"Hype train ended at level {data.event.level}")
        event_data = data.event
        # The train is over: forget which levels it announced.
        (getattr(self, "_hype_level_state", None) or {}).pop(str(getattr(event_data, "id", "") or ""), None)
        level = event_data.level
        total_contributions = event_data.total
        current_ts = time.time()  # Use a consistent timestamp

        alert = alertutils.AlertObj()
        alert.alert_type = "hype_train_end"
        alert.hype_train_level = int(
            str(data.event.level)
        )  # data.event.level is already int
        alert.alert_id = alertutils.new_alert_id()
        alert.timestamp = current_ts  # Set the timestamp for the AlertObj
        # Optional: if Hype Train End should trigger an OBS alert:
        # alert_processor.ALERT_QUEUE.append(alert)

        top_contrib_msgs = []
        if event_data.top_contributions:
            for tc in event_data.top_contributions[:2]:  # Show top 2 contributors
                # tc.type is the contribution type string
                contrib_type = str(tc.type) if hasattr(tc, "type") else "UNKNOWN"
                top_contrib_msgs.append(f"{tc.user_name} ({tc.total} {contrib_type})")
        user_msg_details = (
            f"Top: {', '.join(top_contrib_msgs)}" if top_contrib_msgs else None
        )
        if _twitch_alerts_enabled():
            alertutils.alert_state_manager.store_completed_alert(alert.alert_id, stamp_current({
                **alert.__dict__,
                "message": user_msg_details or "",
                "level": level,
                "total_contributions": total_contributions,
                "top_contributions": top_contrib_msgs,
            }))

        # Send instant alert
        try:
            if (
                hasattr(web_engine, "web_engine_instance")
                and web_engine.web_engine_instance
            ):
                alert_data = {
                    "type": "hype_train_end",
                    "level": level,
                    "total_contributions": total_contributions,
                    "top_contributions": top_contrib_msgs,
                    "alert_id": alert.alert_id,
                    "timestamp": current_ts,
                }
                _send_twitch_instant_alert(alert_data)
                logger.debug(f"Sent instant alert for hype train end: Level {level}")
        except Exception as e:
            logger.error(
                f"Error sending instant alert for hype train end: {str(e)}",
                exc_info=True,
            )

        _add_twitch_alert_to_feed(
            alert_type="Hype Train",
            message=f"Hype Train ended at Level {level}!",
            badge_type="hype_train",
            timestamp=str(int(current_ts)),
            user_message=user_msg_details,
            alert_id=alert.alert_id,
            level=level,
            hype_train_type=_hype_train_type_from_event(event_data),
        )

        # Track hype train completion statistics immediately when event occurs
        try:
            stats_manager = statistics_manager.get_statistics_manager()
            logger.info(
                f"Tracking hype train completion - Level from Twitch: {level} (type: {type(level).__name__})"
            )
            stats_manager.increment_hype_train_completion(level)
            logger.info(f"Successfully tracked hype train completion at level {level}")
        except Exception as e:
            logger.error(
                f"Error tracking hype train completion statistics: {e}", exc_info=True
            )

        # Emit hype train inactive websocket event
        if (
            hasattr(web_engine, "web_engine_instance")
            and web_engine.web_engine_instance
        ):
            hype_train_data = {
                "level": level,
                "total_contributions": total_contributions,
                "top_contributions": top_contrib_msgs,
                "event_type": "end",
            }
            web_engine.web_engine_instance.hype_train_status_update(
                False, hype_train_data
            )

        _notify_chatbot_event(
            EventType.HYPE_TRAIN_END,
            {
                "level": level,
                "amount": total_contributions,
                "timestamp": current_ts,
                "source": "twitch",
            },
        )

    def _late(self, name: str):
        """EventSub callback that looks up ``self.<name>`` on every event.

        EventSub keeps the callback it was given. Passing ``self.on_follow``
        directly freezes that bound method, so a wrapper installed later (the
        connector integration wraps these handlers) would never run until
        Twitch reconnected. Looking the handler up per event fixes the order.
        """

        async def _call(*args, **kwargs):
            return await getattr(self, name)(*args, **kwargs)

        _call.__name__ = name
        return _call

    async def _subscribe_poll_events(self, eventsub) -> None:
        from . import twitch_polls

        granted = token_scopes(self.auth_token)
        if granted is None:
            # Not read yet (e.g. a token from a path that skipped validation): ask Twitch now.
            await validate_access_token(self.auth_token)
            granted = token_scopes(self.auth_token)
        if granted is None:
            logger.warning("Couldn't read the Twitch sign-in's scopes; skipping Twitch poll events")
            return
        if twitch_polls.POLL_SCOPE not in granted:
            logger.info("Twitch sign-in lacks %s; Twitch polls are off until the user signs in again",
                        twitch_polls.POLL_SCOPE)
            twitch_polls.notify_scope_missing()
            return
        try:
            await eventsub.listen_channel_poll_begin(self.user.id, self.on_poll_begin)
            await eventsub.listen_channel_poll_progress(self.user.id, self.on_poll_progress)
            await eventsub.listen_channel_poll_end(self.user.id, self.on_poll_end)
        except Exception as e:
            logger.error(
                "Failed to subscribe to poll events (other EventSub topics will continue): %s",
                e,
                exc_info=True,
            )

    @_bus_handler("poll_begin")
    async def on_poll_begin(self, data):
        """channel.poll.begin — line the local timer up with Twitch's end time."""
        self._note_event_received()
        from . import twitch_polls

        await asyncio.to_thread(twitch_polls.handle_begin, data.event)
        _emit_connector_event("twitch_poll_begin", _poll_trigger_fields(data.event))

    @_bus_handler("poll_progress")
    async def on_poll_progress(self, data):
        """channel.poll.progress — live vote counts for a Twitch poll."""
        self._note_event_received()
        from . import twitch_polls

        await asyncio.to_thread(twitch_polls.handle_progress, data.event)

    @_bus_handler("poll_end")
    async def on_poll_end(self, data):
        """channel.poll.end — Twitch's final counts; ends the matching chatbot poll.

        Twitch sends it again, with status "archived", soon after a poll ended.
        """
        self._note_event_received()
        poll_id = str(getattr(data.event, "id", "") or "")
        if poll_id:
            if poll_id in self._ended_poll_ids:
                logger.debug("Poll %s has ended already; ignored", poll_id)
                return
            self._ended_poll_ids[poll_id] = None
            while len(self._ended_poll_ids) > 100:
                self._ended_poll_ids.popitem(last=False)
        from . import twitch_polls

        await asyncio.to_thread(twitch_polls.handle_end, data.event)
        _emit_connector_event("twitch_poll_end", _poll_trigger_fields(data.event, ended=True))

    async def _granted_scopes(self):
        """Scopes Twitch granted the current sign-in (reads them from Twitch when not known yet)."""
        granted = token_scopes(self.auth_token)
        if granted is None:
            await validate_access_token(self.auth_token)
            granted = token_scopes(self.auth_token)
        return granted

    async def _subscribe_extra_events(self, eventsub) -> None:
        """Predictions, goals, ad breaks and received shoutouts.

        Each needs a scope an older sign-in may not have; a missing one only switches that
        feature off (predictions and goals ask the user to sign in again). One failing
        subscription never stops the others.
        """
        from . import twitch_goals, twitch_predictions

        granted = await self._granted_scopes()
        if granted is None:
            logger.warning("Couldn't read the Twitch sign-in's scopes; skipping prediction, goal, ad and shoutout events")
            return
        uid = self.user.id

        async def listen(label, scope, subscribe, on_missing=None) -> bool:
            if scope not in granted:
                logger.info("Twitch sign-in lacks %s; %s events are off until the user signs in again", scope, label)
                if on_missing is not None:
                    on_missing()
                return False
            try:
                await subscribe()
                return True
            except Exception as e:
                logger.error("Failed to subscribe to %s events (other EventSub topics will continue): %s",
                             label, e, exc_info=True)
                return False

        async def predictions():
            await eventsub.listen_channel_prediction_begin(uid, self.on_prediction_begin)
            await eventsub.listen_channel_prediction_progress(uid, self.on_prediction_progress)
            await eventsub.listen_channel_prediction_lock(uid, self.on_prediction_lock)
            await eventsub.listen_channel_prediction_end(uid, self.on_prediction_end)

        async def goals():
            await eventsub.listen_goal_begin(uid, self.on_goal_begin)
            await eventsub.listen_goal_progress(uid, self.on_goal_progress)
            await eventsub.listen_goal_end(uid, self.on_goal_end)

        has_predictions = await listen("prediction", twitch_predictions.PREDICTION_SCOPE, predictions,
                                       twitch_predictions.notify_scope_missing)
        if await listen("goal", twitch_goals.GOAL_SCOPE, goals, twitch_goals.notify_scope_missing):
            await asyncio.to_thread(twitch_goals.refresh_from_twitch)
        await listen("ad break", "channel:read:ads",
                     lambda: eventsub.listen_channel_ad_break_begin(uid, self.on_ad_break_begin))
        await listen("shoutout", "moderator:manage:shoutouts",
                     lambda: eventsub.listen_channel_shoutout_receive(uid, uid, self.on_shoutout_receive))

        async def charity():
            await eventsub.listen_channel_charity_campaign_donate(uid, self.on_charity_donation)
            await eventsub.listen_channel_charity_campaign_progress(uid, self.on_charity_progress)

        async def shield():
            await eventsub.listen_channel_shield_mode_begin(uid, uid, self.on_shield_mode_begin)
            await eventsub.listen_channel_shield_mode_end(uid, uid, self.on_shield_mode_end)

        async def bans():
            await eventsub.listen_channel_ban(uid, self.on_channel_ban)
            await eventsub.listen_channel_unban(uid, self.on_channel_unban)

        async def vips():
            await eventsub.listen_channel_vip_add(uid, self.on_vip_add)
            await eventsub.listen_channel_vip_remove(uid, self.on_vip_remove)

        async def mods():
            await eventsub.listen_channel_moderator_add(uid, self.on_moderator_add)
            await eventsub.listen_channel_moderator_remove(uid, self.on_moderator_remove)

        await listen("charity", "channel:read:charity", charity)
        await listen("shield mode", "moderator:manage:shield_mode", shield)
        await listen("ban", "channel:moderate", bans)
        await listen("VIP", "channel:read:vips", vips)
        await listen("moderator", "moderation:read", mods)
        if has_predictions:  # last: Twitch gives a new connection little time to subscribe
            await asyncio.to_thread(self._catch_up_prediction)

    @staticmethod
    def _catch_up_prediction() -> None:
        """Show a prediction that began, or close one that ended, while Mycelian wasn't connected."""
        try:
            from .prediction_manager import get_prediction_manager

            get_prediction_manager().sync_from_twitch()
        except Exception:
            logger.warning("Couldn't look up the running Twitch prediction", exc_info=True)

    async def _on_prediction(self, kind: str, data) -> None:
        self._note_event_received()
        from . import twitch_predictions

        await asyncio.to_thread(twitch_predictions.handle_event, kind, data.event)

    @_bus_handler("prediction_begin")
    async def on_prediction_begin(self, data):
        """channel.prediction.begin — a prediction opened (here or on the Twitch dashboard)."""
        await self._on_prediction("begin", data)

    @_bus_handler("prediction_progress")
    async def on_prediction_progress(self, data):
        """channel.prediction.progress — new bets."""
        await self._on_prediction("progress", data)

    @_bus_handler("prediction_lock")
    async def on_prediction_lock(self, data):
        """channel.prediction.lock — betting closed."""
        await self._on_prediction("lock", data)

    @_bus_handler("prediction_end")
    async def on_prediction_end(self, data):
        """channel.prediction.end — paid out or refunded."""
        await self._on_prediction("end", data)

    async def _on_goal(self, kind: str, data) -> None:
        self._note_event_received()
        from . import twitch_goals

        await asyncio.to_thread(twitch_goals.handle_event, kind, data.event)

    @_bus_handler("goal_begin")
    async def on_goal_begin(self, data):
        await self._on_goal("begin", data)

    @_bus_handler("goal_progress")
    async def on_goal_progress(self, data):
        await self._on_goal("progress", data)

    @_bus_handler("goal_end")
    async def on_goal_end(self, data):
        await self._on_goal("end", data)

    @_bus_handler("ad_break_begin")
    async def on_ad_break_begin(self, data):
        """channel.ad_break.begin — connector trigger (e.g. pause a scene or post a chat message)."""
        self._note_event_received()
        event = data.event
        try:
            from .ad_manager import get_ad_manager

            get_ad_manager().on_ad_break_begin(int(getattr(event, "duration_seconds", 0) or 0))
        except Exception:
            logger.debug("Ad manager break hook failed", exc_info=True)
        automatic = bool(getattr(event, "is_automatic", False))
        _emit_connector_event("twitch_ad_break_begin", {
            "duration_seconds": int(getattr(event, "duration_seconds", 0) or 0),
            "is_automatic": automatic,
            # Twitch names the broadcaster when nobody asked for it.
            "requester": "" if automatic else str(getattr(event, "requester_user_name", "") or ""),
        })

    @_bus_handler("charity_donation")
    async def on_charity_donation(self, data):
        """channel.charity_campaign.donate — a donation to the channel's charity campaign."""
        self._note_event_received()
        event = data.event
        value, currency = charity_amount(getattr(event, "amount", None))
        username = str(getattr(event, "user_name", "") or "")
        viewer = _viewer(event)
        charity = str(getattr(event, "charity_name", "") or "")
        statistics_manager.record_safely("record_event", "charity", username, value, unit=currency, **viewer)
        try:
            _add_feed_only_event("charity_donation", username or "Someone", {
                "charity_name": charity, "amount": value, "donation_amount": value, "currency": currency})
        except Exception as e:
            logger.error("Could not add a charity donation to the activity feed: %s", e, exc_info=True)
        fields = {
            "username": username,
            "user_login": viewer["login"],
            "user_id": viewer["user_id"],
            "amount": value,
            "currency": currency,
            "charity_name": charity,
        }
        from .uiwindows.activity_feed_model import format_money

        _notify_chatbot_event(EventType.CHARITY_DONATION, {
            **fields, "formatted_amount": format_money(value, currency), "timestamp": time.time(), "source": "twitch"})
        _emit_connector_event("twitch_charity_donation", fields)

    @_bus_handler("charity_progress")
    async def on_charity_progress(self, data):
        """channel.charity_campaign.progress — the campaign total changed."""
        self._note_event_received()
        event = data.event
        current, currency = charity_amount(getattr(event, "current_amount", None))
        target, _ = charity_amount(getattr(event, "target_amount", None))
        _emit_connector_event("twitch_charity_progress", {
            "current_amount": current,
            "target_amount": target,
            "currency": currency,
            "percent": round(100.0 * current / target, 1) if target else 0,
            "charity_name": str(getattr(event, "charity_name", "") or ""),
        })

    def _shield_mode(self, data, active: bool) -> None:
        self._note_event_received()
        event = data.event
        _emit_connector_event("twitch_shield_mode", {
            "active": active,
            "moderator": str(getattr(event, "moderator_user_name", "") or ""),
        })

    @_bus_handler("shield_mode_begin")
    async def on_shield_mode_begin(self, data):
        """channel.shield_mode.begin"""
        self._shield_mode(data, True)

    @_bus_handler("shield_mode_end")
    async def on_shield_mode_end(self, data):
        """channel.shield_mode.end"""
        self._shield_mode(data, False)

    @_bus_handler("ban")
    async def on_channel_ban(self, data):
        """channel.ban — a ban or a timeout."""
        self._note_event_received()
        event = data.event
        permanent = bool(getattr(event, "is_permanent", False))
        duration = 0
        banned, ends = getattr(event, "banned_at", None), getattr(event, "ends_at", None)
        if not permanent and banned is not None and ends is not None:
            try:
                duration = max(0, int((ends - banned).total_seconds()))
            except Exception:
                duration = 0
        _emit_connector_event("twitch_ban", {
            "username": str(getattr(event, "user_name", "") or ""),
            "user_login": str(getattr(event, "user_login", "") or ""),
            "user_id": str(getattr(event, "user_id", "") or ""),
            "moderator": str(getattr(event, "moderator_user_name", "") or ""),
            "reason": str(getattr(event, "reason", "") or ""),
            "is_permanent": permanent,
            "duration_seconds": duration,
        })

    @_bus_handler("unban")
    async def on_channel_unban(self, data):
        """channel.unban"""
        self._note_event_received()
        event = data.event
        _emit_connector_event("twitch_unban", {
            "username": str(getattr(event, "user_name", "") or ""),
            "user_login": str(getattr(event, "user_login", "") or ""),
            "user_id": str(getattr(event, "user_id", "") or ""),
            "moderator": str(getattr(event, "moderator_user_name", "") or ""),
        })

    def _role_change(self, event_type: str, data, added: bool) -> None:
        self._note_event_received()
        event = data.event
        _emit_connector_event(event_type, {
            "username": str(getattr(event, "user_name", "") or ""),
            "user_login": str(getattr(event, "user_login", "") or ""),
            "user_id": str(getattr(event, "user_id", "") or ""),
            "added": added,
        })

    @_bus_handler("vip_add")
    async def on_vip_add(self, data):
        """channel.vip.add"""
        self._role_change("twitch_vip_change", data, True)

    @_bus_handler("vip_remove")
    async def on_vip_remove(self, data):
        """channel.vip.remove"""
        self._role_change("twitch_vip_change", data, False)

    @_bus_handler("moderator_add")
    async def on_moderator_add(self, data):
        """channel.moderator.add"""
        self._role_change("twitch_mod_change", data, True)

    @_bus_handler("moderator_remove")
    async def on_moderator_remove(self, data):
        """channel.moderator.remove"""
        self._role_change("twitch_mod_change", data, False)

    @_bus_handler("shoutout_receive")
    async def on_shoutout_receive(self, data):
        """channel.shoutout.receive — another streamer shouted this channel out."""
        self._note_event_received()
        event = data.event
        _emit_connector_event("twitch_shoutout_received", {
            "username": str(getattr(event, "from_broadcaster_user_name", "") or ""),
            "user_login": str(getattr(event, "from_broadcaster_user_login", "") or ""),
            "viewer_count": int(getattr(event, "viewer_count", 0) or 0),
        })

    @_bus_handler("stream_online", connector="stream_online")
    async def on_stream_online(self, data: StreamOnlineEvent):
        """Twitch EventSub stream.online — Discord go-live + connector hook."""
        self._note_event_received()
        try:
            ev = data.event
            title = getattr(ev, "type", "") or ""
            logger.info(
                "Twitch stream online (id=%s type=%s)",
                getattr(ev, "id", ""),
                title,
            )
        except Exception:
            logger.info("Twitch stream online")

        try:
            from . import discord_service

            discord_service.notify_platform_live("twitch")
        except Exception as e:
            logger.debug("Discord go-live hook failed: %s", e, exc_info=True)

    @_bus_handler("stream_offline", connector="stream_offline")
    async def on_stream_offline(self, data: StreamOfflineEvent):
        """Twitch EventSub stream.offline — reset Discord go-live session state."""
        self._note_event_received()
        logger.info("Twitch stream offline")
        try:
            from . import discord_service

            discord_service.notify_platform_offline("twitch")
        except Exception as e:
            logger.debug("Discord go-live offline hook failed: %s", e, exc_info=True)

    async def send_shoutout(self, raider_id: str, raider_name: str = ""):
        """Send a shoutout to a raider using the Twitch API"""
        try:
            if not self.user_id:
                logger.warning("Cannot send shoutout - no user ID available")
                return False

            if not raider_id:
                logger.warning("Cannot send shoutout - no raider ID provided")
                return False

            wait = shoutout_cooldown_remaining(raider_id)
            if wait > 0:
                logger.info(
                    "Skipping shoutout to %s (%s): Twitch shoutout cooldown, %.0fs left",
                    raider_name or raider_id,
                    raider_id,
                    wait,
                )
                return False

            url = f"https://api.twitch.tv/helix/chat/shoutouts"
            params = {
                "from_broadcaster_id": self.user_id,
                "to_broadcaster_id": raider_id,
                "moderator_id": self.user_id,
            }

            response = await self.generic_api_call(url, "POST", params=params)
            record_shoutout(raider_id)
            logger.info(f"Successfully sent shoutout to broadcaster ID: {raider_id}")
            return True

        except Exception as e:
            if "Too Many Requests" in str(e) or "429" in str(e):
                # Cooldown we didn't know about (e.g. a shoutout sent from the
                # Twitch site): expected, not an error.
                record_shoutout(raider_id)
                logger.info(
                    "Twitch refused the shoutout to %s (cooldown): %s", raider_id, e
                )
                return False
            logger.error(
                f"Error sending shoutout to broadcaster ID {raider_id}: {str(e)}",
                exc_info=True,
            )
            try:
                from .notification_engine import nav_actions_settings, notify

                who = raider_name or "the raider"
                notify(
                    "The chat shoutout message (if turned on) is sent separately.",
                    type="warning",
                    source="twitch",
                    title=f"Couldn't send a Twitch shoutout to {who}",
                    hint="Twitch allows one shoutout every 2 minutes and one per streamer per hour, "
                         "and only while you're live. Turn automatic raid shoutouts off in Settings → Twitch.",
                    details=f"{type(e).__name__}: {e}",
                    dedupe_key="twitch:shoutout_failed",
                    dedupe_cooldown_sec=600.0,
                    actions=nav_actions_settings("Twitch"),
                )
            except Exception:
                logger.debug("Shoutout failure notice failed", exc_info=True)
            return False

    def start_health_check(self):
        """Start the health check thread"""
        if self.health_check_thread is None or not self.health_check_thread.is_alive():
            self._health_stop.clear()
            self.health_check_thread = threading.Thread(target=self._health_check_loop)
            self.health_check_thread.daemon = True
            self.health_check_thread.start()
            logger.debug("Started Twitch connection health check thread")

    def _stop_subscriber_registry_retry(self) -> None:
        self._sub_registry_retry_stop.set()

    def _start_subscriber_registry_retry(self) -> None:
        """Retry Helix subscriber snapshot with backoff until success or 403."""
        self._sub_registry_retry_stop.set()
        if (
            self._sub_registry_retry_thread is not None
            and self._sub_registry_retry_thread.is_alive()
        ):
            self._sub_registry_retry_thread.join(timeout=0.2)
        self._sub_registry_retry_stop = threading.Event()
        self._sub_registry_retry_thread = threading.Thread(
            target=self._subscriber_registry_retry_loop,
            daemon=True,
            name="TwitchSubRegistryRetry",
        )
        self._sub_registry_retry_thread.start()

    def _subscriber_registry_retry_loop(self) -> None:
        from .shutdown import is_shutdown_in_progress
        from .twitch_subscriber_registry import get_subscriber_registry

        delays = (5, 15, 30, 60, 120, 300)
        attempt = 0
        while not self._sub_registry_retry_stop.wait(delays[min(attempt, len(delays) - 1)]):
            if is_shutdown_in_progress():
                return
            registry = get_subscriber_registry()
            if registry.is_session_ready() or registry.is_helix_forbidden():
                return
            try:
                loop = asyncio.new_event_loop()
                asyncio.set_event_loop(loop)
                try:
                    ok = loop.run_until_complete(registry.sync_from_helix())
                finally:
                    loop.close()
                if ok:
                    logger.info(
                        "Subscriber registry Helix snapshot ready after retry"
                    )
                    return
                if registry.is_helix_forbidden():
                    logger.warning(
                        "Subscriber registry Helix snapshot forbidden; stopping retries"
                    )
                    return
            except Exception as e:
                logger.debug("Subscriber registry Helix retry failed: %s", e)
            attempt += 1

    def _eventsub_is_reconnecting(self) -> bool:
        """True while twitchAPI is already recovering the EventSub websocket.

        The library leaves its flag set after it gives up (about 255 s of failed retries), so a
        flag older than EVENTSUB_LIBRARY_RECONNECT_MAX_SEC counts as given up: the health
        check and the connection monitor then rebuild the session instead of waiting forever."""
        eventsub = self.eventsub
        if eventsub is None or not getattr(eventsub, "_is_reconnecting", False):
            self._eventsub_reconnecting_since = None
            self._eventsub_gave_up_logged = False
            return False
        if self._eventsub_worker_ended():
            return False
        now = time.monotonic()
        since = getattr(self, "_eventsub_reconnecting_since", None)
        if since is None:
            since = self._eventsub_reconnecting_since = now
        if now - since > EVENTSUB_LIBRARY_RECONNECT_MAX_SEC:
            if not getattr(self, "_eventsub_gave_up_logged", False):
                self._eventsub_gave_up_logged = True
                logger.warning(
                    "Twitch EventSub has been reconnecting for over %d s; rebuilding the session",
                    int(EVENTSUB_LIBRARY_RECONNECT_MAX_SEC),
                )
            return False
        return True

    def _eventsub_worker_ended(self) -> bool:
        """True when a twitchAPI task that reads or reconnects the websocket has ended.

        Neither ends while the session is in use, so no more events can arrive."""
        eventsub = self.eventsub
        tasks = getattr(eventsub, "_tasks", None)
        if getattr(eventsub, "_running", False) is not True or not isinstance(tasks, (list, tuple)):
            return False
        return any(task.done() for task in tasks)

    def _eventsub_gave_up(self) -> bool:
        """True when twitchAPI has stopped trying. It still shows its last session as active."""
        if self.eventsub is None:
            return False
        if self._eventsub_worker_ended():
            return True
        return bool(
            getattr(self.eventsub, "_is_reconnecting", False)
        ) and not self._eventsub_is_reconnecting()

    def _eventsub_lost_subscriptions(self) -> bool:
        """True when two health checks in a row found fewer subscriptions than we made."""
        active = getattr(self.eventsub, "_active_subscriptions", None)
        if not isinstance(active, dict) or len(active) >= self._eventsub_expected_subs:
            self._eventsub_missing_checks = 0
            return False
        self._eventsub_missing_checks += 1
        return self._eventsub_missing_checks >= 2

    def restart_eventsub_after_outage(self) -> None:
        """The internet is back: don't wait for twitchAPI's next, possibly distant, retry."""
        since = getattr(self, "_eventsub_reconnecting_since", None)
        slow = (
            self._eventsub_is_reconnecting()
            and since is not None
            and time.monotonic() - since > EVENTSUB_RESTART_AFTER_SEC
        )
        if slow or self._eventsub_gave_up():
            logger.info("Internet is back; starting a new Twitch EventSub session")
            self.reconnect()

    @staticmethod
    def _start_eventsub_bounded(eventsub, timeout: float = EVENTSUB_START_TIMEOUT_SEC) -> bool:
        """``eventsub.start()``, but give up (False) when its socket thread dies before the first
        connect or ``timeout`` passes, instead of spinning forever."""
        errors: list = []

        def run() -> None:
            try:
                eventsub.start()
            except BaseException as e:  # noqa: BLE001 - re-raised below
                errors.append(e)

        starter = threading.Thread(target=run, daemon=True, name="TwitchEventSubStart")
        starter.start()
        deadline = time.monotonic() + timeout
        while starter.is_alive() and time.monotonic() < deadline:
            starter.join(0.25)
            sock = getattr(eventsub, "_socket_thread", None)
            if (isinstance(sock, threading.Thread) and not sock.is_alive()
                    and getattr(eventsub, "_startup_complete", True) is False):
                break  # the library gave up connecting
        if errors:
            raise errors[0]
        if not starter.is_alive():
            return True  # start() returned: the library finished its startup
        # Release start()'s wait loop so its thread ends; the session never came up.
        try:
            eventsub._startup_complete = True
            eventsub._running = False
        except Exception:
            pass
        logger.warning("Twitch EventSub couldn't connect; the connection monitor will retry")
        return False

    def is_eventsub_live(self) -> bool:
        """True when EventSub reports an active websocket session."""
        if self._eventsub_is_reconnecting():
            return True
        if self._eventsub_gave_up():
            return False
        return (
            self.eventsub is not None
            and hasattr(self.eventsub, "active_session")
            and self.eventsub.active_session is not None
            and self.is_connected
            and self._eventsub_subscriptions_ready
        )

    def stop_health_check(self):
        """Stop the health check thread"""
        self._health_stop.set()
        if self.health_check_thread and self.health_check_thread.is_alive():
            logger.debug("Stopping Twitch connection health check thread")
            self.health_check_thread.join(timeout=2.0)
            if self.health_check_thread.is_alive():
                logger.debug("Twitch health check thread still running after stop")

    def cancel_oauth(self) -> None:
        """Stop an in-flight OAuth callback server for this integration."""
        if self.authenticator is not None:
            stop_active_oauth()
        self.authenticator = None

    def _health_check_loop(self):
        """Background thread that periodically checks connection health and token expiry"""
        from .shutdown import is_shutdown_in_progress

        global twitch_connected
        while not self._health_stop.is_set():
            try:
                if is_shutdown_in_progress():
                    break

                # Check if connection is alive
                if (
                    self.eventsub
                    and hasattr(self.eventsub, "active_session")
                    and self.eventsub.active_session is not None
                    and self._eventsub_subscriptions_ready
                    and not self._eventsub_gave_up()
                ):
                    self.last_health_check = datetime.now()
                    self.is_connected = True
                    twitch_connected = True
                    if not self._eventsub_is_reconnecting() and self._eventsub_lost_subscriptions():
                        self._eventsub_missing_checks = 0
                        logger.warning("Twitch EventSub came back without all its subscriptions")
                        self._schedule_eventsub_rebuild("missing subscriptions")
                    if self.last_event_time is not None:
                        idle_s = (datetime.now() - self.last_event_time).total_seconds()
                        logger.debug(
                            "Twitch connection health check passed (%.0fs since last event)",
                            idle_s,
                        )
                        # Silent death: the websocket session stays open (so this
                        # check keeps passing) but no events arrive because the
                        # subscriptions were revoked without a revocation message
                        # reaching us. Rebuild after a long idle stretch.
                        if (
                            idle_s > self.event_staleness_timeout
                            and self._auto_reconnect_enabled()
                            and not is_shutdown_in_progress()
                        ):
                            logger.warning(
                                "No Twitch events for %.0fs while session is open; "
                                "rebuilding EventSub (possible silent death)",
                                idle_s,
                            )
                            # Reset so a genuinely quiet channel only triggers one
                            # rebuild per staleness window instead of looping.
                            self.last_event_time = datetime.now()
                            self._schedule_eventsub_rebuild("event staleness")
                    else:
                        logger.debug(
                            "Twitch connection health check passed (no events yet)"
                        )
                elif self._eventsub_is_reconnecting():
                    logger.debug(
                        "Twitch EventSub is reconnecting; leaving connection state as-is"
                    )
                else:
                    logger.warning(
                        "Twitch EventSub session missing or inactive; "
                        "connection monitor will attempt reconnect"
                    )
                    self.is_connected = False
                    twitch_connected = False

                # Proactive token expiry check
                if self.auth_token and self.refresh_token and self.is_token_expired():
                    logger.info(
                        "Token expired during health check, attempting proactive refresh"
                    )
                    try:
                        # Create a new event loop for the async refresh
                        import asyncio

                        loop = asyncio.new_event_loop()
                        asyncio.set_event_loop(loop)
                        try:
                            token_before = self.auth_token
                            refresh_success = loop.run_until_complete(
                                self.refresh_auth_token()
                            )
                            if refresh_success:
                                logger.info(
                                    "Token successfully refreshed during health check"
                                )

                                # IMPORTANT: Sync refreshed tokens back to state manager
                                self._sync_tokens_to_state_manager()

                                # Rebuild EventSub only when the access token actually
                                # changed. A no-op skip (still inside the buffer wait)
                                # must not tear down subscriptions every minute.
                                if (
                                    self.auth_token
                                    and self.auth_token != token_before
                                    and not is_shutdown_in_progress()
                                ):
                                    logger.info(
                                        "Reconnecting EventSub to re-subscribe with refreshed token"
                                    )
                                    self.reconnect()
                                else:
                                    logger.debug(
                                        "Access token unchanged after refresh check; "
                                        "skipping EventSub reconnect"
                                    )
                            else:
                                logger.warning(
                                    "Token refresh failed during health check - authentication may be required"
                                )
                                # Twitch revokes EventSub subscriptions once the token
                                # actually expires, but the websocket stays open, so
                                # nothing else notices the events have stopped. Flag
                                # the service as down (only once the token is truly
                                # past expiry, not merely inside the proactive
                                # buffer) so connection_monitor retries instead of
                                # waiting out the staleness timeout.
                                if is_access_token_expired(
                                    self.auth_token,
                                    self.token_expiry,
                                    buffer=timedelta(0),
                                ):
                                    logger.warning(
                                        "Twitch token is past expiry; marking "
                                        "disconnected so reconnect can be attempted"
                                    )
                                    self.is_connected = False
                        finally:
                            loop.close()
                    except Exception as e:
                        logger.error(
                            f"Error refreshing token during health check: {str(e)}",
                            exc_info=True,
                        )

                # Sleep for the check interval
                if self._health_stop.wait(self.health_check_interval):
                    break
            except Exception as e:
                logger.error(
                    f"Error in Twitch health check thread: {str(e)}", exc_info=True
                )
                self.is_connected = False
                twitch_connected = False
                # Sleep a bit before retrying
                if self._health_stop.wait(10):
                    break

    def _sync_tokens_to_state_manager(self):
        """Sync current tokens back to state manager - used after token refresh"""
        try:
            logger.debug("Syncing refreshed tokens to state manager")
            twitch_data = {
                "client_id": self.client_id,
                "client_secret": self.client_secret,
                "auth_token": self.auth_token,
                "refresh_token": self.refresh_token,
                "user_id": self.user_id,
                "token_expiry": self.token_expiry.isoformat()
                if self.token_expiry
                else "",
            }

            dataobjects.state_manager.set_twitch_data(twitch_data)
            save_success = dataobjects.state_manager.save_changes()

            if save_success:
                logger.info("Successfully synced refreshed tokens to state manager")
            else:
                logger.warning("Failed to save refreshed tokens to state manager")

        except Exception as e:
            logger.error(
                f"Error syncing tokens to state manager: {str(e)}", exc_info=True
            )

    async def _on_eventsub_revocation(self, data) -> None:
        """Handle an EventSub subscription revocation.

        Twitch revokes subscriptions when the user access token they were created
        with expires or is revoked. The websocket session stays open (so the
        active_session health check keeps passing), but no events arrive — the
        silent death this app used to hit after a few hours. We refresh the token
        and rebuild every subscription, debounced so a burst of revocations
        (one per subscription) only triggers a single reconnect.
        """
        from .shutdown import is_shutdown_in_progress

        logger.warning("EventSub subscription revoked by Twitch: %s", data)

        if is_shutdown_in_progress():
            return

        now = datetime.now()
        if (
            self._last_revocation_reconnect
            and (now - self._last_revocation_reconnect).total_seconds() < 30
        ):
            logger.debug("Revocation reconnect already in progress, skipping duplicate")
            return
        self._last_revocation_reconnect = now

        # Most revocations are authorization_revoked (token expired/invalid), so
        # refresh before reconnecting; reconnect() also re-stages auth as a guard.
        try:
            if self.refresh_token:
                refreshed = await self.refresh_auth_token()
                if refreshed:
                    self._sync_tokens_to_state_manager()
        except Exception as e:
            logger.error(
                "Token refresh after EventSub revocation failed: %s", e, exc_info=True
            )

        if not is_shutdown_in_progress() and self._auto_reconnect_enabled():
            self.reconnect()

    def _auto_reconnect_enabled(self) -> bool:
        """Whether automatic EventSub reconnect/rebuild is allowed (user setting)."""
        try:
            return bool(dataobjects.state_manager.get_app_settings().auto_reconnect)
        except Exception:
            return True

    def _raid_shoutout_enabled(self, kind: str) -> bool:
        """Whether automatic raid shoutouts are enabled (Helix API vs chat message)."""
        try:
            settings = dataobjects.state_manager.get_app_settings()
            if kind == "helix":
                return bool(getattr(settings, "auto_raid_helix_shoutout", True))
            if kind == "chat":
                return bool(getattr(settings, "auto_raid_chat_shoutout", True))
        except Exception:
            pass
        return True

    def _is_on_eventsub_socket_loop(self) -> bool:
        """True when the current asyncio loop is EventSub's websocket loop."""
        eventsub = self.eventsub
        if eventsub is None:
            return False
        socket_loop = getattr(eventsub, "_socket_loop", None)
        if socket_loop is None:
            return False
        try:
            running = asyncio.get_running_loop()
        except RuntimeError:
            return False
        return running is socket_loop

    def _stop_eventsub_safely(self) -> None:
        """Stop EventSub without raising when the session is already dead.

        twitchAPI EventSubWebsocket.stop() is async and internally does
        run_coroutine_threadsafe(self._stop(), self._socket_loop).result().
        That deadlocks if stop() itself is scheduled on the socket loop, so
        stop() must run on a different thread while the socket loop stays free.
        """
        eventsub = self.eventsub
        if eventsub is None:
            return
        if self._is_on_eventsub_socket_loop():
            logger.warning(
                "Refusing EventSub stop on the websocket loop (would deadlock)"
            )
            return
        self._stop_session(eventsub)
        if self.eventsub is eventsub:
            self.eventsub = None

    @staticmethod
    def _stop_session(eventsub) -> None:
        """Stop one EventSub session. Never raises, waits at most ``_EVENTSUB_STOP_TIMEOUT``."""
        try:
            # Always bounded: stop() waits on the socket loop with no timeout,
            # and a wedged loop used to leave reconnect stuck forever (TH-09).
            _run_coro_in_thread(eventsub.stop(), timeout=_EVENTSUB_STOP_TIMEOUT)
            logger.debug("EventSub connection stopped")
        except TimeoutError:
            logger.warning(
                "EventSub stop did not finish within %ss; continuing with reconnect",
                _EVENTSUB_STOP_TIMEOUT,
            )
        except AttributeError as e:
            if "close" in str(e).lower() or "none" in str(e).lower():
                logger.debug("EventSub stop skipped (session already closed): %s", e)
            else:
                logger.debug("EventSub stop AttributeError: %s", e)
        except RuntimeError as e:
            msg = str(e).lower()
            if "not running" in msg or "event loop" in msg:
                logger.debug("EventSub stop skipped: %s", e)
            else:
                logger.debug("EventSub stop RuntimeError: %s", e)
        except Exception as e:
            logger.debug("EventSub stop error (ignored): %s", e)

    def _note_event_received(self) -> None:
        """Record that a Twitch EventSub event arrived (liveness signal)."""
        self.last_event_time = datetime.now()

    def _schedule_eventsub_rebuild(self, reason: str) -> None:
        """Rebuild EventSub subscriptions, debounced and gated by the setting.

        Shared entry point for the revocation handler, the Helix 401 refresh
        path, and the health-check staleness check so a burst of triggers only
        causes a single reconnect.
        """
        from .shutdown import is_shutdown_in_progress

        if is_shutdown_in_progress():
            return
        if not self._auto_reconnect_enabled():
            logger.debug(
                "Skipping EventSub rebuild (auto_reconnect disabled): %s", reason
            )
            return
        try:
            from .connection_monitor import (
                is_internet_available,
                is_service_reachable,
            )

            if not is_internet_available() or not is_service_reachable("twitch"):
                logger.debug(
                    "Skipping EventSub rebuild (%s) — connectivity check failed",
                    reason,
                )
                return
        except Exception:
            logger.debug("Connectivity check unavailable for EventSub rebuild", exc_info=True)
        now = datetime.now()
        if (
            self._last_revocation_reconnect
            and (now - self._last_revocation_reconnect).total_seconds() < 30
        ):
            logger.debug("EventSub rebuild already in progress, skipping (%s)", reason)
            return
        self._last_revocation_reconnect = now
        logger.info("Rebuilding EventSub subscriptions: %s", reason)
        self.reconnect()

    def reconnect(self):
        """Attempt to reconnect to Twitch"""
        from .shutdown import is_shutdown_in_progress

        if is_shutdown_in_progress():
            return

        # EventSub callbacks run on the websocket loop. Hop off before stop()
        # or that loop cannot run EventSubWebsocket._stop().
        if self._is_on_eventsub_socket_loop():
            threading.Thread(
                target=self.reconnect,
                daemon=True,
                name="TwitchEventSubReconnect",
            ).start()
            return

        try:
            from .connection_monitor import (
                is_internet_available,
                is_service_reachable,
            )

            if not is_internet_available() or not is_service_reachable("twitch"):
                logger.debug(
                    "Skipping Twitch reconnect — internet or Twitch host unreachable"
                )
                return
        except Exception:
            logger.debug("Connectivity check unavailable for Twitch reconnect", exc_info=True)

        # Serialize reconnects: if one is already running, don't spawn another
        # init thread on top of it.
        with self._reconnect_lock:
            if self._reconnect_in_progress:
                logger.debug("Reconnect already in progress, skipping duplicate")
                return
            self._reconnect_in_progress = True

        try:
            logger.debug("Attempting to reconnect to Twitch")

            # Stop the current connection if it exists
            self._eventsub_subscriptions_ready = False
            if self.eventsub:
                self._stop_eventsub_safely()

            # Reset connection state
            self.is_connected = False
            global twitch_connected
            twitch_connected = False
            self._connection_epoch += 1
            self.last_health_check = None

            if is_shutdown_in_progress():
                self._reconnect_in_progress = False
                return

            def _run_reconnect() -> None:
                try:
                    asyncio.run(self.intialize_twitch_api())
                finally:
                    self._reconnect_in_progress = False

            # Create a new thread for the async reconnection
            reconnect_thread = threading.Thread(target=_run_reconnect)
            reconnect_thread.daemon = True
            reconnect_thread.start()

            logger.debug("Twitch reconnection thread started")
        except Exception as e:
            self._reconnect_in_progress = False
            logger.error(
                f"Failed to initiate Twitch reconnection: {str(e)}", exc_info=True
            )

    async def intialize_twitch_api(self):
        from .shutdown import is_shutdown_in_progress

        global twitch_connected
        logger.debug("Initializing Twitch API websocket connection")
        if is_shutdown_in_progress():
            return False
        epoch = self._connection_epoch
        try:
            # Stage the Twitch API (authenticate)
            staging_success = await self.stage_twitch_api()
            if not staging_success:
                logger.warning("Failed to stage Twitch API - authentication required")
                self.is_connected = False
                twitch_connected = False
                # The status poller reports "Twitch needs you to sign in again".
                return False  # Return False instead of raising exception

            if is_shutdown_in_progress() or self._connection_epoch != epoch:
                return False

            if not await self._ensure_user_authenticated():
                logger.error(
                    "EventSub start blocked: Twitch user authentication not verified"
                )
                self.is_connected = False
                twitch_connected = False
                return False

            if self._connection_epoch != epoch:
                return False  # a newer connect took over; don't replace its session

            # Initialize the EventSub websocket with a revocation handler so a
            # token-expiry revocation triggers a refresh + re-subscribe instead
            # of silently leaving an open-but-empty session.
            try:
                self.eventsub = EventSubWebsocket(
                    self.twitch, revocation_handler=self._on_eventsub_revocation
                )
            except TypeError:
                # Older twitchAPI without the revocation_handler kwarg.
                self.eventsub = EventSubWebsocket(self.twitch)
                try:
                    self.eventsub.revocation_handler = self._on_eventsub_revocation
                except Exception:
                    logger.debug(
                        "EventSubWebsocket does not support revocation_handler"
                    )
            eventsub = self.eventsub

            # Start the websocket connection first. The first listen_* must
            # happen within 10s or Twitch closes the unused session (4003).
            if not self._start_eventsub_bounded(eventsub):
                if self.eventsub is eventsub:
                    self.eventsub = None
                self.is_connected = False
                twitch_connected = False
                return False
            self._eventsub_subscriptions_ready = False

            # Optional Helix seed of current subscribers; never blocks new-sub alerts.
            try:
                from .twitch_subscriber_registry import get_subscriber_registry

                get_subscriber_registry().reset_session_ready()
            except Exception as sub_reg_reset_err:
                logger.debug(
                    "Subscriber registry reset on connect failed: %s",
                    sub_reg_reset_err,
                )

            if (
                is_shutdown_in_progress()
                or self._connection_epoch != epoch
                or self.eventsub is not eventsub
            ):
                if self.eventsub is eventsub:
                    self._eventsub_subscriptions_ready = False
                    self._stop_eventsub_safely()
                    self.is_connected = False
                    twitch_connected = False
                else:  # replaced while connecting: it would keep sending every event a second time
                    self._stop_session(eventsub)
                return False

            # Register event handlers immediately (Twitch unused-connection window)
            try:
                # Subscribe to channel chat messages
                try:
                    await eventsub.listen_channel_chat_message(
                        self.user.id, self.user.id, self._late("on_chat_message")
                    )
                    logger.debug("Successfully subscribed to channel chat messages")
                except Exception as e:
                    logger.error(
                        f"Failed to subscribe to channel chat messages: {str(e)}"
                    )
                    raise

                try:
                    await eventsub.listen_channel_chat_notification(
                        self.user.id, self.user.id, self.on_chat_notification
                    )
                    logger.debug(
                        "Successfully subscribed to channel chat notification events"
                    )
                except Exception as e:
                    logger.error(
                        f"Failed to subscribe to channel chat notification events: {str(e)}"
                    )
                    raise

                # Subscribe to channel moderation events
                try:
                    await eventsub.listen_channel_moderate(
                        self.user.id, self.user.id, self.on_moderate
                    )
                    logger.debug("Successfully subscribed to channel moderation events")
                except Exception as e:
                    logger.error(
                        f"Failed to subscribe to channel moderation events: {str(e)}"
                    )
                    raise

                # Subscribe to channel update events (critical for category updates)
                try:
                    await eventsub.listen_channel_update_v2(self.user.id, self.on_update)
                    logger.info(
                        "Successfully subscribed to channel update events - category changes will be detected"
                    )
                except Exception as e:
                    logger.error(
                        f"Failed to subscribe to channel update events: {str(e)}"
                    )
                    raise

                # Subscribe to channel follow events
                try:
                    await eventsub.listen_channel_follow_v2(
                        self.user.id, self.user.id, self._late("on_follow")
                    )
                    logger.debug("Successfully subscribed to channel follow events")
                except Exception as e:
                    logger.error(
                        f"Failed to subscribe to channel follow events: {str(e)}"
                    )
                    raise

                # Subscribe to channel subscription messages
                try:
                    await eventsub.listen_channel_subscription_message(
                        self.user.id, self.on_sub
                    )
                    logger.debug(
                        "Successfully subscribed to channel subscription messages"
                    )
                except Exception as e:
                    logger.error(
                        f"Failed to subscribe to channel subscription messages: {str(e)}"
                    )
                    raise

                # Gift recipients only. New-sub alerts come from chat notice_type sub.
                try:
                    await eventsub.listen_channel_subscribe(
                        self.user.id, self.on_new_sub
                    )
                    logger.debug(
                        "Successfully subscribed to channel subscription events"
                    )
                except Exception as e:
                    logger.error(
                        f"Failed to subscribe to channel subscription events: {str(e)}"
                    )
                    raise

                # Keep ever-subscribed registry warm when subs lapse
                try:
                    await eventsub.listen_channel_subscription_end(
                        self.user.id, self.on_subscription_end
                    )
                    logger.debug(
                        "Successfully subscribed to channel subscription end events"
                    )
                except Exception as e:
                    logger.error(
                        "Failed to subscribe to channel subscription end events "
                        "(other EventSub topics will continue): %s",
                        e,
                        exc_info=True,
                    )

                await eventsub.listen_channel_subscription_gift(
                    self.user.id, self._late("on_sub_gift")
                )
                await eventsub.listen_channel_cheer(self.user.id, self.on_cheer)
                await eventsub.listen_channel_bits_use(self.user.id, self._late("on_bits_use"))
                await eventsub.listen_channel_raid(self._late("on_raid"), self.user.id, None)
                await eventsub.listen_channel_points_custom_reward_redemption_add(
                    self.user.id, self._late("on_points")
                )
                # Hype Train v1 was withdrawn by Twitch; isolate so a subscribe
                # failure cannot abort the rest of EventSub setup.
                try:
                    await eventsub.listen_hype_train_begin(
                        self.user.id, self._late("on_hype_train_start")
                    )
                    await eventsub.listen_hype_train_progress(
                        self.user.id, self.on_hype_train_progress
                    )
                    await eventsub.listen_hype_train_end(
                        self.user.id, self._late("on_hype_train_end")
                    )
                except Exception as e:
                    logger.error(
                        "Failed to subscribe to Hype Train events "
                        "(other EventSub topics will continue): %s",
                        e,
                        exc_info=True,
                    )
                # Twitch polls (chatbot polls run on Twitch) need channel:manage:polls, which an
                # older sign-in may not have. Without it everything else still connects; the user
                # is asked to sign in again and Twitch polls stay off.
                await self._subscribe_poll_events(eventsub)
                await self._subscribe_extra_events(eventsub)
                await eventsub.listen_stream_online(
                    self.user.id, self._late("on_stream_online")
                )
                await eventsub.listen_stream_offline(
                    self.user.id, self._late("on_stream_offline")
                )
            except Exception as e:
                logger.error(f"Error subscribing to events: {str(e)}", exc_info=True)
                self._eventsub_subscriptions_ready = False
                self.is_connected = False
                twitch_connected = False
                if self.eventsub is eventsub:
                    self._stop_eventsub_safely()
                    self._connection_epoch += 1
                else:
                    self._stop_session(eventsub)
                notify_twitch_connect_failed("eventsub", f"{type(e).__name__}: {e}")
                return False  # Return False instead of raising exception

            if is_shutdown_in_progress() or self._connection_epoch != epoch:
                if self.eventsub is eventsub:
                    self._eventsub_subscriptions_ready = False
                    self._stop_eventsub_safely()
                    self.is_connected = False
                    twitch_connected = False
                else:  # replaced while connecting: it would keep sending every event a second time
                    self._stop_session(eventsub)
                return False

            self._eventsub_expected_subs = len(getattr(eventsub, "_active_subscriptions", None) or {})
            self._eventsub_missing_checks = 0
            self._eventsub_subscriptions_ready = True
            self.is_connected = True
            twitch_connected = True
            self.last_health_check = datetime.now()

            # Start the health check thread
            self.start_health_check()

            logger.info("Twitch API websocket connection established successfully")
            try:
                from . import web_engine

                web_engine.broadcast_overlay_recovery("twitch", "reconnected")
            except Exception as broadcast_err:
                logger.debug(
                    "overlay recovery broadcast failed: %s", broadcast_err
                )

            # Post-subscribe work: EventSub is live, so these waits cannot
            # trip Twitch's 10s unused-connection close.
            try:
                from .twitch_moderators import get_moderator_cache

                for _ in range(20):
                    if is_twitch_api_ready():
                        await get_moderator_cache().refresh(force=True)
                        break
                    await asyncio.sleep(0.25)
                else:
                    logger.debug(
                        "Moderator cache refresh deferred: Twitch not ready"
                    )
            except Exception as mod_err:
                logger.debug("Moderator cache refresh on connect: %s", mod_err)

            try:
                from .twitch_subscriber_registry import get_subscriber_registry

                sub_registry = get_subscriber_registry()
                try:
                    sub_registry.seed_from_statistics()
                except Exception as seed_err:
                    logger.debug("Subscriber registry stats seed failed: %s", seed_err)
                ok = await sub_registry.sync_from_helix()
                if ok:
                    logger.info(
                        "Subscriber registry Helix snapshot ready for new-sub filtering"
                    )
                elif sub_registry.is_helix_forbidden():
                    logger.warning(
                        "Subscriber registry Helix snapshot unavailable "
                        "(channel is not Affiliate/Partner); using chat/alert history only"
                    )
                else:
                    logger.warning(
                        "Subscriber registry Helix snapshot failed; retrying in background"
                    )
                    self._start_subscriber_registry_retry()
            except Exception as sub_reg_err:
                logger.debug(
                    "Subscriber registry sync on connect failed: %s", sub_reg_err
                )
                self._start_subscriber_registry_retry()

            await self._seed_current_category()

            return True
        except Exception as e:
            logger.error(f"Failed to initialize Twitch API: {str(e)}", exc_info=True)
            self._eventsub_subscriptions_ready = False
            self.is_connected = False
            twitch_connected = False
            self._stop_eventsub_safely()
            # Logged above; the status poller reports the disconnected state.
            return False  # Return False instead of raising exception

    async def generic_api_call(
        self,
        url: str,
        method: str = "GET",
        params: Optional[dict] = None,
        json_data: Optional[dict] = None,
        headers: Optional[dict] = None,
    ) -> dict:
        """
        Makes a generic call to the Twitch API.

        ``headers`` are extra request headers; Client-ID / Authorization /
        Content-Type are always the app's own and cannot be overridden.

        Args:
            url (str): The full Twitch API URL to call.
            method (str, optional): HTTP method. Defaults to "GET".
            params (Optional[dict], optional): Query parameters for the request. Defaults to None.
            json_data (Optional[dict], optional): JSON body for POST/PUT requests. Defaults to None.

        Returns:
            dict: The JSON response from Twitch API.

        Raises:
            Exception: If the API call fails or returns an error.
        """
        logger.debug(
            f"Attempting generic API call: {method.upper()} {url} with params={params}, json_data={json_data}"
        )

        users_login = parse_helix_users_login(url, params)
        if users_login is not None and not twitch_user_lookup_allowed(users_login):
            logger.debug(
                "Skipping helix/users lookup for invalid or anonymous login: %r",
                users_login,
            )
            raise Exception(
                "User lookup skipped (anonymous or invalid login)"
            )

        # Helix proxy may run on another thread — sync client creds only; keep in-memory tokens.
        self.sync_client_credentials()

        if not self.auth_token or not self.client_id:
            logger.debug("Missing auth tokens, attempting to load from database")
            auth_loaded = self.load_auth_data()
            if not auth_loaded or not self.auth_token or not self.client_id:
                logger.warning(
                    "No valid authentication credentials available for API call"
                )
                raise Exception("Authentication required - no valid tokens available")

        # Proactive refresh only when we know expiry and have client secret for refresh
        if self.is_token_expired():
            if not self.client_secret:
                self._apply_api_credentials_from_store()
            if self.client_secret:
                logger.info("Token expired, attempting refresh for generic API call")
                refresh_success = await self.refresh_auth_token()
                if not refresh_success:
                    logger.warning("Token refresh failed for API call")
                    raise Exception("Authentication required - token refresh failed")
            else:
                logger.warning(
                    "Token appears expired but client secret not configured — "
                    "set Twitch API credentials in Settings"
                )

        if not self.auth_token:
            logger.warning("No auth token available for API call")
            raise Exception("Authentication token missing - authentication required")

        extra_headers = {
            str(k): str(v)
            for k, v in (headers or {}).items()
            if str(k).strip().lower()
            not in ("client-id", "authorization", "content-type")
        }
        headers = {
            **extra_headers,
            "Client-ID": self.client_id,
            "Authorization": f"Bearer {self.auth_token}",
        }
        # aiohttp sets Content-Type for json parameter automatically
        # If json_data is provided, ensure content type is application/json
        if json_data is not None:
            headers["Content-Type"] = "application/json"

        async def _perform_request(session_to_use: aiohttp.ClientSession) -> dict:
            # Make the API call
            async with session_to_use.request(
                method.upper(),
                url,
                params=params,
                json=json_data,  # aiohttp uses 'json' parameter for dict to json body
                headers=headers,
            ) as response:
                # Attempt to get JSON, but handle cases where response might not be JSON (e.g. 204 No Content)
                if response.content_type == "application/json":
                    response_data = await response.json()
                else:
                    response_data = await response.text()  # Or handle as appropriate

                if 200 <= response.status < 300:
                    logger.debug(
                        f"Generic API call successful ({response.status}): {url}"
                    )
                    # If response_data is not dict (e.g. for 204 No Content, it might be empty string), wrap it
                    return (
                        response_data
                        if isinstance(response_data, dict)
                        else {"status": response.status, "data": response_data}
                    )
                else:
                    # 403 is an expected permission boundary (e.g. channel points
                    # require Affiliate/Partner). Surface it quietly without an
                    # error-level traceback and skip the pointless token refresh.
                    if response.status == 403:
                        logger.warning(
                            f"Generic API call forbidden (403): {url} - Response: {response_data}"
                        )
                        raise TwitchPermissionError(
                            f"Twitch API Error 403: {response_data}"
                        )
                    logger.error(
                        f"Generic API call failed ({response.status}): {url} - Response: {response_data}"
                    )
                    # If we get a 401, try to refresh the token once more
                    if response.status == 401:
                        logger.warning(
                            "Received 401 Unauthorized, attempting token refresh and retry"
                        )
                        try:
                            refresh_success = await self.refresh_auth_token()
                            if refresh_success:
                                # Update headers with new token
                                headers["Authorization"] = f"Bearer {self.auth_token}"

                                # Update the existing Twitch instance with new authentication
                                if self.twitch:
                                    try:
                                        await apply_user_authentication(
                                            self.twitch,
                                            self.auth_token,
                                            self.refresh_token,
                                            self.authscope,
                                        )
                                        logger.debug(
                                            "Updated existing Twitch instance with refreshed tokens"
                                        )
                                    except Exception as auth_error:
                                        logger.warning(
                                            f"Failed to update Twitch instance auth: {str(auth_error)}"
                                        )

                                # The refreshed token invalidates the EventSub
                                # subscriptions created with the old one (Twitch
                                # revokes them once it expires), so rebuild them —
                                # otherwise events silently stop while Helix calls
                                # keep working. Debounced + setting-gated.
                                self._schedule_eventsub_rebuild(
                                    "Helix 401 token refresh"
                                )

                                # NOTE: Token sync to state manager is now handled in refresh_auth_token method

                                # Retry the request
                                async with session_to_use.request(
                                    method.upper(),
                                    url,
                                    params=params,
                                    json=json_data,
                                    headers=headers,
                                ) as retry_response:
                                    if (
                                        retry_response.content_type
                                        == "application/json"
                                    ):
                                        retry_data = await retry_response.json()
                                    else:
                                        retry_data = await retry_response.text()

                                    if 200 <= retry_response.status < 300:
                                        logger.info(
                                            f"Generic API call succeeded after token refresh ({retry_response.status}): {url}"
                                        )
                                        return (
                                            retry_data
                                            if isinstance(retry_data, dict)
                                            else {
                                                "status": retry_response.status,
                                                "data": retry_data,
                                            }
                                        )
                                    elif retry_response.status == 403:
                                        logger.warning(
                                            f"Generic API call forbidden (403) after token refresh: {url} - Response: {retry_data}"
                                        )
                                        raise TwitchPermissionError(
                                            f"Twitch API Error 403: {retry_data}"
                                        )
                                    else:
                                        logger.error(
                                            f"Generic API call still failed after token refresh ({retry_response.status}): {url} - Response: {retry_data}"
                                        )
                                        raise Exception(
                                            f"Twitch API Error {retry_response.status}: {retry_data}"
                                        )
                            else:
                                logger.error(
                                    "Token refresh failed, cannot retry API call"
                                )
                                raise Exception(
                                    f"Authentication failed - token refresh unsuccessful"
                                )
                        except TwitchPermissionError:
                            raise
                        except Exception as refresh_error:
                            logger.error(
                                f"Error during token refresh retry: {str(refresh_error)}"
                            )
                            raise Exception(
                                f"Authentication failed - {str(refresh_error)}"
                            )
                    else:
                        raise Exception(
                            f"Twitch API Error {response.status}: {response_data}"
                        )

        try:
            session = None
            if self.twitch and hasattr(self.twitch, "_Twitch__session"):
                session = self.twitch._Twitch__session
            if session is not None and _helix_session_usable(session):
                logger.debug("Using existing authenticated Twitch session for API call")
                return await _perform_request(session)
            if session is not None:
                logger.debug(
                    "Twitch HTTP session closed or bound to another loop; "
                    "using ephemeral session"
                )
            if self.auth_token and self.client_id:
                logger.debug(
                    "Twitch HTTP session not open yet; using ephemeral session for Helix call"
                )
                async with _ephemeral_client_session() as session:
                    return await _perform_request(session)
            if self.twitch:
                raise TwitchSessionNotReadyError("Twitch API session not ready")
            logger.debug(
                "Twitch library client not initialized; "
                "using ephemeral session for Helix API call"
            )
            async with _ephemeral_client_session() as session:
                return await _perform_request(session)
        except (TwitchSessionNotReadyError, TwitchPermissionError):
            raise
        except aiohttp.ClientError as e:
            try:
                from .connection_monitor import is_internet_available

                offline = not is_internet_available()
            except Exception:
                offline = False
            if offline:
                logger.warning(
                    "Network unavailable during API call to %s: %s", url, e
                )
            else:
                logger.error(
                    f"aiohttp.ClientError during generic API call to {url}: {str(e)}",
                    exc_info=True,
                )
            raise Exception(f"Network error during API call: {str(e)}") from e
        except Exception as e:
            if isinstance(e, TwitchSessionNotReadyError):
                raise
            logger.error(
                f"Error during generic API call to {url}: {str(e)}", exc_info=True
            )
            raise

    def stop_connection(self):
        """Stop the current Twitch connection cleanly"""
        try:
            logger.debug("Stopping Twitch connection")

            # Stop health check thread first
            self.stop_health_check()

            # Stop the EventSub websocket connection
            if self.eventsub:
                self._stop_eventsub_safely()

            # Close the Twitch API session if it exists
            if (
                self.twitch
                and hasattr(self.twitch, "_Twitch__session")
                and self.twitch._Twitch__session
            ):
                try:
                    # Note: This needs to be called in an async context, but we'll handle it gracefully
                    logger.debug("Twitch session cleanup noted for async closure")
                except Exception as e:
                    logger.error(
                        f"Error closing Twitch session: {str(e)}", exc_info=True
                    )

            # Reset connection state
            self.is_connected = False
            global twitch_connected
            twitch_connected = False
            self._connection_epoch += 1
            self.eventsub = None
            self.last_health_check = None

            logger.debug("Twitch connection stopped successfully")
            return True
        except Exception as e:
            logger.error(f"Error stopping Twitch connection: {str(e)}", exc_info=True)
            return False

    async def _claim_reconnect(self, timeout: float = 30.0) -> None:
        """Wait for a running reconnect to end, then count as the one in progress."""
        deadline = time.monotonic() + timeout
        while True:
            with self._reconnect_lock:
                if not self._reconnect_in_progress or time.monotonic() >= deadline:
                    self._reconnect_in_progress = True
                    return
            await asyncio.sleep(0.1)

    async def reconnect_with_oauth(self):
        """Stop current connection and reconnect using OAuth flow.

        The browser page can stay open for minutes, or be closed without an answer. Meanwhile the
        connection monitor may connect with the old sign-in, so events keep coming. That session
        is stopped here before the new one starts: with two, every event counts twice.
        """
        try:
            logger.debug("Starting reconnect with OAuth flow")

            # Stop the current connection
            self.stop_connection()

            # Reload credentials from api_credentials_manager in case user updated them via the UI
            from modules import api_credentials_manager

            creds = api_credentials_manager.get_twitch_credentials()
            if creds.get("client_id"):
                self.client_id = creds["client_id"]
            if creds.get("client_secret"):
                self.client_secret = creds["client_secret"]

            # Clear existing auth data to force OAuth
            self.auth_token = ""
            self.refresh_token = ""
            self.user_id = ""
            self.token_expiry = None

            # Force OAuth authentication
            self._oauth_signin_active = True
            try:
                oauth_success = await self.authenticate_with_oauth()
            finally:
                self._oauth_signin_active = False
            if not oauth_success:
                logger.error("OAuth authentication failed during reconnect")
                notify_twitch_connect_failed("signin_failed")
                return False

            new_sign_in = (self.auth_token, self.refresh_token, self.token_expiry)
            self._connection_epoch += 1  # a reconnect that is still connecting gives up
            await self._claim_reconnect()
            try:
                if (self.auth_token, self.refresh_token) != new_sign_in[:2]:
                    # That reconnect refreshed or cleared the old tokens in the meantime.
                    self.auth_token, self.refresh_token, self.token_expiry = new_sign_in
                    self.save_auth_data()
                if self.eventsub:
                    self._stop_eventsub_safely()

                # Initialize the connection with new credentials
                if not await self.intialize_twitch_api():
                    return False
            finally:
                self._reconnect_in_progress = False

            logger.debug("Reconnect with OAuth completed successfully")
            return True
        except Exception as e:
            logger.error(f"Error during OAuth reconnection: {str(e)}", exc_info=True)
            notify_twitch_connect_failed("signin_failed", f"{type(e).__name__}: {e}")
            return False

    def get_token_status(self):
        """Get detailed token status for debugging"""
        try:
            status = {
                "has_auth_token": bool(self.auth_token),
                "has_refresh_token": bool(self.refresh_token),
                "token_expiry": self.token_expiry.isoformat()
                if self.token_expiry
                else None,
                "is_expired": self.is_token_expired(),
                "expires_in_minutes": None,
                "last_refresh_attempt": self._last_refresh_attempt.isoformat()
                if self._last_refresh_attempt
                else None,
                "is_connected": self.is_connected,
                "user_id": self.user_id,
            }

            if self.token_expiry:
                time_until_expiry = self.token_expiry - datetime.now()
                status["expires_in_minutes"] = int(
                    time_until_expiry.total_seconds() / 60
                )

            return status
        except Exception as e:
            logger.error(f"Error getting token status: {str(e)}", exc_info=True)
            return {"error": str(e)}

    def get_connection_status(self):
        """Get current connection status for UI display"""
        if self.is_eventsub_live():
            stale = (
                self.last_event_time is not None
                and (datetime.now() - self.last_event_time).total_seconds()
                > self.event_staleness_timeout
            )
            status = {
                "status": "Degraded (no recent events)" if stale else "Connected",
                "is_valid": True,
                "degraded": stale,
                "last_update": self.last_health_check.strftime("%Y-%m-%d %H:%M:%S")
                if self.last_health_check
                else "Unknown",
                "user_name": self.user.display_name if self.user else "Unknown",
                "avatar_url": getattr(self.user, "profile_image_url", "") or "",
            }
        elif self.auth_token and self.refresh_token:
            status = {
                "status": "Authenticated but Disconnected",
                "is_valid": False,
                "last_update": "Connection Lost",
                "user_name": self.user.display_name if self.user else "Unknown",
                "avatar_url": getattr(self.user, "profile_image_url", "") or "",
            }
        elif self.client_id and self.client_secret:
            status = {
                "status": "Configured but Not Authenticated",
                "is_valid": False,
                "last_update": "Never",
                "user_name": "None",
            }
        else:
            status = {
                "status": "Not Configured",
                "is_valid": False,
                "last_update": "Never",
                "user_name": "None",
            }

        status.update(
            build_token_timing_fields(
                token_expiry=self.token_expiry,
                has_auth_token=bool(self.auth_token),
            )
        )
        return status


# Point reward API functions
_CHANNEL_POINTS_ICON_CACHE: dict[str, tuple[float, dict[str, str]]] = {}
_CHANNEL_POINTS_ICON_CACHE_TTL = 3600.0
_channel_points_unlocked: bool | None = None
_channel_points_fetch_lock = HubSafeLock()

# Twitch's website client id. gql.twitch.tv rejects third-party Helix client ids
# and user tokens. The currency icon is public, so this call sends no Authorization.
_TWITCH_GQL_CLIENT_ID = "kimne78kx3ncx6brgo4mv6wki5h1igb"

_CHANNEL_POINTS_ICON_GQL = """
query ChannelPointsChannelSettings($channelID: ID!) {
  channel(id: $channelID) {
    communityPointsSettings {
      image { url url2x url4x }
      defaultImage { url url2x url4x }
    }
  }
}
"""


def _normalize_points_image(img: Optional[dict]) -> Optional[dict[str, str]]:
    if not img or not isinstance(img, dict):
        return None
    url_1x = img.get("url") or img.get("url_1x")
    url_2x = img.get("url2x") or img.get("url_2x")
    url_4x = img.get("url4x") or img.get("url_4x")
    if not url_1x and not url_2x and not url_4x:
        return None
    primary = url_1x or url_2x or url_4x
    return {
        "url_1x": url_1x or primary,
        "url_2x": url_2x or primary,
        "url_4x": url_4x or primary,
    }


def _icon_from_channel_points_settings(
    settings: Optional[dict],
) -> Optional[dict[str, str]]:
    """Prefer the channel's custom currency icon, then Twitch's default icon."""
    if not settings or not isinstance(settings, dict):
        return None
    custom = _normalize_points_image(settings.get("image"))
    if custom:
        return custom
    return _normalize_points_image(settings.get("defaultImage"))


def _icon_from_channel_points_gql_response(data) -> Optional[dict[str, str]]:
    """Parse a ChannelPointsChannelSettings GQL payload.

    GraphQL errors are logged. An empty or missing ``data`` object is not an
    icon. A null ``image`` falls through to ``defaultImage``.
    """
    if not isinstance(data, list) or not data or not isinstance(data[0], dict):
        return None
    entry = data[0]
    errors = entry.get("errors")
    if errors:
        logger.debug("Channel points GQL errors: %s", errors)
    channel = (entry.get("data") or {}).get("channel") or {}
    if not isinstance(channel, dict):
        return None
    return _icon_from_channel_points_settings(channel.get("communityPointsSettings"))


def clear_channel_points_icon_cache(broadcaster_id: Optional[str] = None) -> None:
    """Clear cached channel points currency icon URLs."""
    if broadcaster_id is None:
        _CHANNEL_POINTS_ICON_CACHE.clear()
        return
    _CHANNEL_POINTS_ICON_CACHE.pop(str(broadcaster_id), None)


async def _helix_fallback_channel_points_icon() -> Optional[dict[str, str]]:
    """Fallback icon from Helix custom rewards default_image when GQL is unavailable."""
    if not twitch_api or not twitch_api.is_connected:
        return None
    rewards, status = await _fetch_channel_point_rewards_async()
    if status != "ok" or not rewards:
        return None
    for reward in rewards:
        normalized = _normalize_points_image(reward.get("default_image"))
        if normalized:
            return normalized
    return None


async def fetch_channel_points_currency_icon_async(
    broadcaster_id: str,
) -> Optional[dict[str, str]]:
    """Fetch per-channel community points currency icon URLs (GQL with Helix fallback)."""
    if not broadcaster_id:
        return None

    if _channel_points_unlocked is False:
        return None

    cache_key = str(broadcaster_id)
    now = time.time()
    cached = _CHANNEL_POINTS_ICON_CACHE.get(cache_key)
    if cached and cached[0] > now:
        return cached[1]

    icon_urls: Optional[dict[str, str]] = None

    payload = [
        {
            "operationName": "ChannelPointsChannelSettings",
            "variables": {"channelID": cache_key},
            "query": _CHANNEL_POINTS_ICON_GQL,
        }
    ]
    headers = {
        "Client-Id": _TWITCH_GQL_CLIENT_ID,
        "Content-Type": "application/json",
    }
    try:
        async with aiohttp.ClientSession() as session:
            async with session.post(
                "https://gql.twitch.tv/gql",
                json=payload,
                headers=headers,
                timeout=aiohttp.ClientTimeout(total=15),
            ) as response:
                if response.status == 200:
                    icon_urls = _icon_from_channel_points_gql_response(
                        await response.json()
                    )
                else:
                    logger.debug(
                        "Channel points GQL returned HTTP %s", response.status
                    )
    except Exception as e:
        logger.debug(
            "Channel points currency icon GQL failed: %s", e, exc_info=True
        )

    if not icon_urls:
        icon_urls = await _helix_fallback_channel_points_icon()

    if icon_urls:
        _CHANNEL_POINTS_ICON_CACHE[cache_key] = (
            now + _CHANNEL_POINTS_ICON_CACHE_TTL,
            icon_urls,
        )
    return icon_urls


def fetch_channel_points_currency_icon(
    broadcaster_id: str,
) -> Optional[dict[str, str]]:
    """Sync wrapper for channel points currency icon fetch."""
    try:
        return _run_twitch_coro_sync(
            fetch_channel_points_currency_icon_async(broadcaster_id)
        )
    except Exception as e:
        logger.debug("fetch_channel_points_currency_icon failed: %s", e)
        return None


def _is_channel_points_forbidden(exc: BaseException) -> bool:
    """True when Twitch denies custom rewards (e.g. broadcaster not Affiliate/Partner)."""
    if isinstance(exc, TwitchPermissionError):
        return True
    msg = str(exc).lower()
    if "partner or affiliate" in msg:
        return True
    if "403" in msg and "forbidden" in msg:
        return True
    return False


_EVENTSUB_STOP_TIMEOUT = 15


def _run_coro_in_thread(coro, timeout: float = 30):
    """Run ``coro`` on a fresh loop in a daemon thread and wait up to ``timeout``.

    On timeout the caller gets ``TimeoutError`` right away and the coroutine keeps
    running to completion in the background (TH-08). A ``with ThreadPoolExecutor``
    block would wait for it on exit, so the timeout never applied.
    """
    import concurrent.futures

    future: concurrent.futures.Future = concurrent.futures.Future()

    def _run_in_thread():
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        try:
            future.set_result(loop.run_until_complete(coro))
        except BaseException as exc:
            future.set_exception(exc)
        finally:
            loop.close()

    threading.Thread(
        target=_run_in_thread, daemon=True, name="TwitchCoroSync"
    ).start()
    return future.result(timeout=timeout)


def _run_twitch_coro_sync(coro, timeout: float = 30):
    """Run a coroutine from sync code (safe when NiceGUI already has a loop running)."""
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coro)

    return _run_coro_in_thread(coro, timeout=timeout)


async def _fetch_channel_point_rewards_async():
    """Fetch custom channel point rewards; returns (rewards_or_none, status).

    status is one of: ok, not_connected, not_unlocked, error.
    On ok, rewards is a list (possibly empty).
    """
    global _channel_points_unlocked
    if _channel_points_unlocked is False:
        return (None, "not_unlocked")

    if not twitch_api or not twitch_api.is_connected:
        # Callers get the status; overlays ask for this on every connect while
        # Twitch auth is still pending, so an ERROR here floods the log.
        logger.debug("Channel point rewards requested while Twitch API not connected")
        return (None, "not_connected")

    # Held across an await, so never block on it: a second caller on the same
    # loop would freeze the loop that has to finish the first one (TH-10).
    while not _channel_points_fetch_lock.acquire(blocking=False):
        await asyncio.sleep(0.05)
    try:
        if _channel_points_unlocked is False:
            return (None, "not_unlocked")

        url = f"https://api.twitch.tv/helix/channel_points/custom_rewards?broadcaster_id={twitch_api.user_id}"

        try:
            response = await twitch_api.generic_api_call(url, "GET")
            if response and "data" in response:
                _channel_points_unlocked = True
                return (response["data"], "ok")
            logger.error("Invalid response format from Twitch API")
            return (None, "error")
        except Exception as e:
            if _is_channel_points_forbidden(e):
                _channel_points_unlocked = False
                logger.warning(
                    "Channel point rewards unavailable: the channel must have "
                    "Affiliate or Partner status."
                )
                return (None, "not_unlocked")
            logger.error(f"Error getting point rewards: {str(e)}", exc_info=True)
            return (None, "error")
    finally:
        _channel_points_fetch_lock.release()


async def get_point_rewards_async():
    """Get all point rewards from Twitch API (async version)"""
    rewards, status = await _fetch_channel_point_rewards_async()
    if status == "ok":
        return rewards
    return None


def fetch_channel_point_rewards():
    """Sync: structured result for UI (rewards list only when status is ok)."""
    global _channel_points_unlocked
    if not twitch_api or not twitch_api.is_connected:
        return {"rewards": None, "status": "not_connected"}

    if _channel_points_unlocked is False:
        return {"rewards": None, "status": "not_unlocked"}

    try:
        rewards, status = _run_twitch_coro_sync(_fetch_channel_point_rewards_async())
    except Exception as e:
        logger.error(f"Error getting point rewards: {str(e)}", exc_info=True)
        return {"rewards": None, "status": "error"}

    if status == "not_unlocked":
        _channel_points_unlocked = False
    elif status == "ok":
        _channel_points_unlocked = True

    if status == "ok":
        return {"rewards": rewards if rewards is not None else [], "status": "ok"}
    return {"rewards": None, "status": status}


def get_point_rewards():
    """Get all point rewards from Twitch API (sync wrapper)"""
    result = fetch_channel_point_rewards()
    if result["status"] == "ok":
        return result["rewards"]
    return None


def get_point_reward_by_id(reward_id: str):
    """Get a specific point reward by ID from Twitch API"""
    try:
        if not twitch_api or not twitch_api.is_connected:
            logger.debug("Point reward %s requested while Twitch API not connected", reward_id)
            return None

        # Validate reward_id
        if not reward_id or reward_id in [
            "new",
            "loading",
            "error",
            "no_rewards",
            "not_connected",
            "no_channel_points",
        ]:
            logger.warning(f"Invalid reward ID provided: {reward_id}")
            return None

        url = f"https://api.twitch.tv/helix/channel_points/custom_rewards?broadcaster_id={twitch_api.user_id}&id={reward_id}"

        # Use a thread pool to run the async function
        async def get_reward_async():
            response = await twitch_api.generic_api_call(url, "GET")
            if response and "data" in response and len(response["data"]) > 0:
                return response["data"][0]
            else:
                logger.error(f"Point reward {reward_id} not found")
                return None

        return _run_twitch_coro_sync(get_reward_async())

    except Exception as e:
        logger.error(f"Error getting point reward {reward_id}: {str(e)}", exc_info=True)
        return None


def create_point_reward(reward_data: dict):
    """Create a new point reward on Twitch"""
    try:
        if not twitch_api or not twitch_api.is_connected:
            logger.error("Twitch API not connected")
            return None

        url = f"https://api.twitch.tv/helix/channel_points/custom_rewards?broadcaster_id={twitch_api.user_id}"

        # Convert our UI data format to Twitch API format
        api_data = _convert_ui_to_api_format(reward_data)

        # Use a thread pool to run the async function
        async def create_reward_async():
            response = await twitch_api.generic_api_call(
                url, "POST", json_data=api_data
            )
            if response and "data" in response and len(response["data"]) > 0:
                return response["data"][0]  # Return the full reward data
            else:
                logger.error("Failed to create point reward")
                return None

        return _run_twitch_coro_sync(create_reward_async())

    except Exception as e:
        logger.error(f"Error creating point reward: {str(e)}", exc_info=True)
        return None


def update_point_reward(reward_id: str, reward_data: dict):
    """Update an existing point reward on Twitch"""
    try:
        if not twitch_api or not twitch_api.is_connected:
            logger.error("Twitch API not connected")
            return False

        url = f"https://api.twitch.tv/helix/channel_points/custom_rewards?broadcaster_id={twitch_api.user_id}&id={reward_id}"

        # Convert our UI data format to Twitch API format
        api_data = _convert_ui_to_api_format(reward_data)

        # Use a thread pool to run the async function
        async def update_reward_async():
            response = await twitch_api.generic_api_call(
                url, "PATCH", json_data=api_data
            )
            return response is not None

        return _run_twitch_coro_sync(update_reward_async())

    except Exception as e:
        logger.error(
            f"Error updating point reward {reward_id}: {str(e)}", exc_info=True
        )
        return False


# Twitch shoutout limits: one every 2 minutes, and one per target streamer per hour.
_SHOUTOUT_GLOBAL_COOLDOWN_SEC = 120.0
_SHOUTOUT_TARGET_COOLDOWN_SEC = 3600.0
_shoutout_lock = HubSafeLock()
_shoutout_last_any = 0.0
_shoutout_last_by_target: Dict[str, float] = {}


def shoutout_cooldown_remaining(target_id: str) -> float:
    """Seconds until Twitch would accept a shoutout to ``target_id`` (0 = now)."""
    now = time.monotonic()
    with _shoutout_lock:
        wait_any = _shoutout_last_any + _SHOUTOUT_GLOBAL_COOLDOWN_SEC - now if _shoutout_last_any else 0.0
        last = _shoutout_last_by_target.get(str(target_id))
        wait_target = last + _SHOUTOUT_TARGET_COOLDOWN_SEC - now if last else 0.0
    return max(0.0, wait_any, wait_target)


def record_shoutout(target_id: str) -> None:
    """Remember a shoutout Twitch accepted (or refused with 429) for the cooldowns."""
    global _shoutout_last_any
    now = time.monotonic()
    with _shoutout_lock:
        _shoutout_last_any = now
        _shoutout_last_by_target[str(target_id)] = now


# Rewards Twitch refused to let this client manage (403). Twitch only lets the app
# that created a reward update its redemptions, so once a reward is refused every
# later PATCH for it would fail the same way; skip them for the rest of the session.
_unmanageable_reward_ids: set[str] = set()
# Reward ids this client may manage, fetched once per session (None = not known yet).
_manageable_reward_ids: Optional[set[str]] = None
_MANAGEABLE_REWARDS_RETRY_SEC = 600.0
_manageable_rewards_fetched_at = 0.0


def forget_channel_points_access() -> None:
    """Ask Twitch again whether Channel Points are available and which rewards Mycelian may manage.

    For a new sign-in (another account or app) and for the user's own Refresh."""
    global _channel_points_unlocked, _manageable_reward_ids, _manageable_rewards_fetched_at
    _channel_points_unlocked = None
    _manageable_reward_ids = None
    _manageable_rewards_fetched_at = 0.0
    _unmanageable_reward_ids.clear()


def _get_manageable_reward_ids() -> Optional[set[str]]:
    """Reward ids this Twitch client created (the only ones it may complete).

    Cached for the session; refetched when a reward id is not in the cache and
    the last fetch is old (a reward created since). None when the list can't
    be fetched, so the caller falls back to trying the PATCH.
    """
    global _manageable_reward_ids, _manageable_rewards_fetched_at
    url = (
        "https://api.twitch.tv/helix/channel_points/custom_rewards"
        f"?broadcaster_id={twitch_api.user_id}&only_manageable_rewards=true"
    )
    try:
        response = _run_twitch_coro_sync(twitch_api.generic_api_call(url, "GET"))
    except Exception as e:
        logger.debug("Could not list manageable channel point rewards: %s", e)
        return None
    rows = response.get("data") if isinstance(response, dict) else None
    if not isinstance(rows, list):
        return None
    _manageable_reward_ids = {
        str(row.get("id")) for row in rows if isinstance(row, dict) and row.get("id")
    }
    _manageable_rewards_fetched_at = time.monotonic()
    return _manageable_reward_ids


def _reward_is_manageable(reward_id: str) -> Optional[bool]:
    """True/False when known, None when Twitch couldn't be asked."""
    ids = _manageable_reward_ids
    stale = time.monotonic() - _manageable_rewards_fetched_at > _MANAGEABLE_REWARDS_RETRY_SEC
    if ids is None or (reward_id not in ids and stale):
        ids = _get_manageable_reward_ids()
    if ids is None:
        return None
    return reward_id in ids


def complete_point_redemption(reward_id: str, redemption_id: str) -> str:
    """Mark a channel point redemption FULFILLED (call after its alert played).

    Returns "ok", "not_connected", "not_manageable" (Twitch only lets the app that created a
    reward update its redemptions, so rewards made on the Twitch dashboard can't be completed)
    or "error". Problems are reported once per session; the alert queue is never blocked.
    """
    reward_id = str(reward_id or "").strip()
    redemption_id = str(redemption_id or "").strip()
    if not reward_id or not redemption_id:
        return "error"
    if reward_id in _unmanageable_reward_ids:
        return "not_manageable"
    if not twitch_api or not twitch_api.is_connected:
        return "not_connected"
    if _reward_is_manageable(reward_id) is False:
        _unmanageable_reward_ids.add(reward_id)
        logger.info(
            "Redemption %s can't be completed (reward %s not created by Mycelian)",
            redemption_id,
            reward_id,
        )
        _notify_reward_not_manageable(
            reward_id, f"Reward {reward_id} is not in this app's manageable rewards."
        )
        return "not_manageable"
    url = (
        "https://api.twitch.tv/helix/channel_points/custom_rewards/redemptions"
        f"?broadcaster_id={twitch_api.user_id}&reward_id={reward_id}&id={redemption_id}"
    )
    try:
        _run_twitch_coro_sync(twitch_api.generic_api_call(url, "PATCH", json_data={"status": "FULFILLED"}))
        return "ok"
    except TwitchPermissionError as e:
        _unmanageable_reward_ids.add(reward_id)
        logger.info("Redemption %s can't be completed (reward not created by Mycelian): %s", redemption_id, e)
        _notify_reward_not_manageable(reward_id, str(e))
        return "not_manageable"
    except Exception as e:
        logger.warning("Completing redemption %s failed: %s", redemption_id, e)
        _notify_redemption_problem(
            "The alert played, but the redemption is still waiting in your Twitch reward queue.",
            title="Couldn't complete a channel point redemption",
            hint="Complete it from the Twitch reward queue. Mycelian tries again for the next redemption.",
            dedupe_key="twitch:redemption_complete_failed",
            details=f"{type(e).__name__}: {e}",
        )
        return "error"


def _notify_reward_not_manageable(reward_id: str, details: str) -> None:
    _notify_redemption_problem(
        "This reward was made outside Mycelian (or with other Twitch app credentials), so Twitch only lets "
        "its creator complete redemptions. They stay in your Twitch reward queue.",
        title="Couldn't complete a channel point redemption",
        hint="Recreate the reward in Alerts → Channel Points, or turn off “Complete the redemption after its "
             "alert plays” for it.",
        dedupe_key=f"twitch:redemption_not_manageable:{reward_id}",
        details=details,
    )


def _notify_redemption_problem(message: str, *, title: str, hint: str, dedupe_key: str, details: str) -> None:
    try:
        from .notification_engine import notify

        notify(
            message,
            type="warning",
            source="twitch",
            title=title,
            hint=hint,
            details=details,
            dedupe_key=dedupe_key,
            dedupe_cooldown_sec=6 * 3600.0,
        )
    except Exception:
        logger.debug("Could not show the redemption notice", exc_info=True)


def delete_point_reward(reward_id: str):
    """Delete a point reward from Twitch"""
    try:
        if not twitch_api or not twitch_api.is_connected:
            logger.error("Twitch API not connected")
            return False

        url = f"https://api.twitch.tv/helix/channel_points/custom_rewards?broadcaster_id={twitch_api.user_id}&id={reward_id}"

        # Use a thread pool to run the async function
        async def delete_reward_async():
            response = await twitch_api.generic_api_call(url, "DELETE")
            return response is not None

        return _run_twitch_coro_sync(delete_reward_async())

    except Exception as e:
        logger.error(
            f"Error deleting point reward {reward_id}: {str(e)}", exc_info=True
        )
        return False


def _convert_ui_to_api_format(ui_data: dict) -> dict:
    """Convert UI data format to Twitch API format for point rewards.

    Twitch takes each limit as a pair of flat fields; it answers with ``*_setting`` objects.
    https://dev.twitch.tv/docs/api/reference/channel-points
    """
    api_data = {
        "title": ui_data.get("title", ""),
        "cost": int(ui_data.get("cost", 100)),
        "is_enabled": ui_data.get("is_enabled", True),
        "is_user_input_required": ui_data.get("is_user_input_required", False),
        "should_redemptions_skip_request_queue": ui_data.get(
            "should_redemptions_skip_request_queue", True
        ),
    }

    # Add prompt if user input is required
    if ui_data.get("is_user_input_required"):
        api_data["prompt"] = ui_data.get("prompt", "")

    # Handle max per stream
    max_per_stream = ui_data.get("max_per_stream")
    if max_per_stream and max_per_stream.get("is_enabled"):
        api_data["is_max_per_stream_enabled"] = True
        api_data["max_per_stream"] = max_per_stream.get("max_per_stream", 1)
    else:
        api_data["is_max_per_stream_enabled"] = False

    # Handle max per user per stream
    max_per_user = ui_data.get("max_per_user_per_stream")
    if max_per_user and max_per_user.get("is_enabled"):
        api_data["is_max_per_user_per_stream_enabled"] = True
        api_data["max_per_user_per_stream"] = max_per_user.get("max_per_user_per_stream", 1)
    else:
        api_data["is_max_per_user_per_stream_enabled"] = False

    # Handle global cooldown
    global_cooldown = ui_data.get("global_cooldown")
    if global_cooldown and global_cooldown.get("is_enabled"):
        api_data["is_global_cooldown_enabled"] = True
        api_data["global_cooldown_seconds"] = global_cooldown.get("global_cooldown_seconds", 60)
    else:
        api_data["is_global_cooldown_enabled"] = False

    return api_data


# Global instance
twitch_api = None


def initialize() -> None:
    """Initialize the Twitch API and start the websocket connection"""
    current_process = multiprocessing.current_process()
    logger = logging.getLogger(__name__)

    logger.debug(
        f"Initialize called from process: {current_process.name} (pid: {current_process.pid})"
    )

    # Only initialize in the main process
    if current_process.name != "MainProcess":
        logger.debug(
            f"Skipping Twitch initialization in {current_process.name} process"
        )
        return

    global twitch_api, _initialized

    # Use a lock to prevent multiple initializations
    with _init_lock:
        if _initialized:
            logger.debug("Twitch API already initialized, skipping")
            return

        logger.debug("Starting Twitch API initialization")

        # Create a new instance
        twitch_api = Twitch_API()

        # Alert processor initialization is now handled by the main UI initialization
        # to avoid duplicate initialization and improve startup performance
        # alert_init_thread = threading.Thread(target=alert_processor.initialize)
        # alert_init_thread.daemon = True
        # alert_init_thread.start()

        init_thread = threading.Thread(
            target=_run_twitch_init,
            name="TwitchInit",
        )
        init_thread.daemon = True
        init_thread.start()
        logger.debug("Twitch API initialization thread started")

        # Mark as initialized
        _initialized = True


def _run_twitch_init() -> None:
    """Run Twitch API init and signal staging completion for chatbot ordering.

    The first staging counts as a reconnect in progress: otherwise the
    connection monitor (or any other reconnect() caller) sees Twitch as
    disconnected while this pass is still refreshing tokens, starts a second
    intialize_twitch_api() alongside it, and the two overwrite each other's
    Twitch client and EventSub socket ("Existing tokens failed validation").
    """
    api = twitch_api
    if api is not None:
        with api._reconnect_lock:
            api._reconnect_in_progress = True
    try:
        asyncio.run(twitch_api.intialize_twitch_api())
    finally:
        if api is not None:
            with api._reconnect_lock:
                api._reconnect_in_progress = False
        _staging_complete.set()


def wait_for_staging_complete(timeout: float = 120.0) -> bool:
    """Wait until the first Twitch API init/staging pass finishes."""
    return _staging_complete.wait(timeout=timeout)


def get_twitch_api():
    """Get the global Twitch API instance"""
    return twitch_api


def is_twitch_api_ready() -> bool:
    """True when Twitch is connected and calls through the library client can run."""
    api = twitch_api
    return bool(api is not None and api.is_connected and api.twitch)


def can_proxy_helix_api_requests() -> bool:
    """True when Helix HTTP proxy calls can run (tokens required; library session optional)."""
    api = twitch_api
    if api is None:
        return False
    try:
        api.sync_client_credentials()
        if not (api.auth_token and api.client_id):
            api.load_auth_data()
        return bool(api.auth_token and api.client_id)
    except Exception:
        return False


_TWITCH_CONNECT_NOTICES = {
    # reason: (type, title, message, hint, dedupe_key, cooldown)
    "signin_needed": (
        "warning",
        "Sign in to Twitch in your browser",
        "Mycelian needs you to sign in to Twitch, so your browser opened. "
        "Events and chat start once you approve Mycelian.",
        "Didn't see a browser window? Click Reconnect in Settings → Twitch.",
        "twitch:signin_prompt",
        600.0,
    ),
    "client_id_changed": (
        "warning",
        "Sign in to Twitch again",
        "The Twitch Client ID changed, so the saved sign-in no longer works. "
        "Your browser opened to sign in with the new one.",
        "Didn't see a browser window? Click Reconnect in Settings → Twitch.",
        "twitch:signin_prompt",
        600.0,
    ),
    "signin_failed": (
        "error",
        "Twitch sign-in didn't finish",
        "Mycelian isn't connected to Twitch, so events, alerts and chat are paused.",
        "Click Reconnect in Settings → Twitch and approve Mycelian in the browser window.",
        "twitch:signin_failed",
        600.0,
    ),
    "eventsub": (
        "error",
        "Twitch refused event subscriptions",
        "Follows, subs, raids, cheers and other events won't arrive until this is fixed.",
        "Click Reconnect in Settings → Twitch to grant permissions again. If it keeps "
        "happening, Twitch may be having trouble; Mycelian retries on its own.",
        "twitch:eventsub_failed",
        3600.0,
    ),
}


def notify_twitch_connect_failed(reason: str = "signin_needed", details: Optional[str] = None) -> None:
    """Explain a Twitch sign-in/connection problem the status footer can't (see reasons above)."""
    spec = _TWITCH_CONNECT_NOTICES.get(reason) or _TWITCH_CONNECT_NOTICES["signin_needed"]
    level, title, message, hint, key, cooldown = spec
    try:
        from .notification_engine import nav_actions_settings, notify

        notify(
            message,
            type=level,
            source="twitch",
            title=title,
            hint=hint,
            details=details,
            dedupe_key=key,
            dedupe_cooldown_sec=cooldown,
            actions=nav_actions_settings("Twitch"),
        )
    except Exception as e:
        logger.warning("Could not show Twitch connect failed notification: %s", e)


def _notify_twitch_client_credentials(problem: str, details: str = "") -> None:
    """Client ID/Secret missing or rejected: sign-in can't be renewed."""
    try:
        from .notification_engine import nav_actions_settings, notify

        if problem == "missing":
            notify(
                "Without it Mycelian can't renew your Twitch sign-in, so Twitch disconnects when it expires.",
                type="warning",
                source="twitch",
                title="Twitch Client Secret is missing",
                hint="Add the Client Secret from your app at dev.twitch.tv/console in Settings → Twitch.",
                dedupe_key="twitch:no_client_secret",
                dedupe_cooldown_sec=3600.0,
                actions=nav_actions_settings("Twitch"),
            )
        else:
            notify(
                "Mycelian can't renew your Twitch sign-in, so Twitch disconnects when it expires.",
                type="error",
                source="twitch",
                title="Twitch rejected your Client ID or Secret",
                hint="Check both in Settings → Twitch match your app at dev.twitch.tv/console, then click Reconnect.",
                details=details or None,
                dedupe_key="twitch:bad_client_credentials",
                dedupe_cooldown_sec=3600.0,
                actions=nav_actions_settings("Twitch"),
            )
    except Exception:
        logger.debug("Twitch client credentials notice failed", exc_info=True)


def trigger_oauth_reconnection():
    """Trigger OAuth reconnection from the UI (sync wrapper).

    Returns True once the browser flow has started (or completed quickly).
    Does not treat a long consent wait as failure.
    """
    try:
        from .twitch_oauth import is_oauth_in_progress

        if not twitch_api:
            logger.error("Twitch API not initialized")
            return False

        result = {"ok": False}
        done = threading.Event()

        def run_async():
            try:
                loop = asyncio.new_event_loop()
                asyncio.set_event_loop(loop)
                try:
                    result["ok"] = bool(
                        loop.run_until_complete(twitch_api.reconnect_with_oauth())
                    )
                finally:
                    loop.close()
            except Exception as e:
                logger.error(f"Error in async OAuth reconnection thread: {str(e)}")
                result["ok"] = False
            finally:
                done.set()

        thread = threading.Thread(
            target=run_async, daemon=True, name="TwitchOAuthReconnect"
        )
        thread.start()

        # Wait until the local OAuth server is up, the thread finishes, or a
        # generous bound for pre-browser work (stop + client create).
        deadline = time.monotonic() + 90.0
        while time.monotonic() < deadline:
            if is_oauth_in_progress() or getattr(twitch_api, "authenticator", None):
                logger.info("Twitch OAuth flow started")
                return True
            if done.is_set():
                return bool(result["ok"])
            done.wait(timeout=0.1)
        logger.info(
            "Twitch OAuth still in progress after start wait; not treating as failure"
        )
        return True

    except Exception as e:
        logger.error(f"Error triggering OAuth reconnection: {str(e)}", exc_info=True)
        return False


def _hype_train_timing(event) -> dict:
    """Progress, goal and expiry from a hype train EventSub event, for overlays.

    ``expires_at`` lets a train meter count down; missing fields are left out.
    """
    out = {}
    for key in ("progress", "goal"):
        value = getattr(event, key, None)
        if isinstance(value, (int, float)):
            out[key] = value
    expires = getattr(event, "expires_at", None)
    if expires is not None:
        try:
            out["expires_at"] = expires.isoformat() if hasattr(expires, "isoformat") else str(expires)
        except Exception:
            pass
    return out


def get_twitch_connection_status():
    """Get current Twitch connection status (sync wrapper)"""
    try:
        if not twitch_api:
            info = {
                "status": "Not Initialized",
                "is_valid": False,
                "last_update": "Never",
                "user_name": "None",
            }
        else:
            info = twitch_api.get_connection_status()

        from .connection_status_tracker import apply_connectivity_overlay_to_info

        return apply_connectivity_overlay_to_info("twitch", info)
    except Exception as e:
        logger.error(f"Error getting Twitch connection status: {str(e)}", exc_info=True)
        return {
            "status": "Error",
            "is_valid": False,
            "last_update": "Error",
            "user_name": "Error",
        }


def twitch_has_tokens_configured() -> bool:
    """True when Twitch client credentials and user tokens are present."""
    try:
        from .api_credentials_manager import api_credentials_manager
        from .dataobjects import state_manager

        creds = api_credentials_manager.get_twitch_credentials()
        if not (
            (creds.get("client_id") or "").strip()
            and (creds.get("client_secret") or "").strip()
        ):
            return False
        twitch_data = state_manager.get_twitch_data()
        if not twitch_data:
            return False
        return bool(
            (getattr(twitch_data, "auth_token", "") or "").strip()
            and (getattr(twitch_data, "refresh_token", "") or "").strip()
        )
    except Exception:
        return False


def is_twitch_disconnected_for_monitor() -> bool:
    """True when Twitch should be auto-reconnected by the connection monitor."""
    if not twitch_has_tokens_configured():
        return False
    if twitch_api is None:
        return True
    if not twitch_api.is_eventsub_live():
        return True
    return not twitch_api.is_connected


def attempt_auto_reconnect() -> bool:
    """Monitor-driven Twitch reconnect entry point."""
    if not twitch_has_tokens_configured():
        return False
    if not _staging_complete.is_set():
        # The startup staging pass is still running; a monitor reconnect now
        # would race it (see _run_twitch_init).
        logger.debug("Skipping Twitch auto-reconnect; startup staging still running")
        return False
    api = twitch_api
    if api is None:
        return False
    if api._eventsub_is_reconnecting():
        logger.debug(
            "Skipping Twitch auto-reconnect; EventSub library is already reconnecting"
        )
        return False
    try:
        from .connection_monitor import (
            is_internet_available,
            is_service_reachable,
        )

        if not is_internet_available() or not is_service_reachable("twitch"):
            return False
    except Exception:
        return False
    api.reconnect()
    return True


def on_network_restored() -> None:
    """Called by the connection monitor when the internet comes back. Returns at once."""
    api = twitch_api
    if api is None or not _staging_complete.is_set() or not twitch_has_tokens_configured():
        return
    threading.Thread(
        target=api.restart_eventsub_after_outage, daemon=True, name="TwitchAfterOutage"
    ).start()


def get_twitch_token_status():
    """Get current Twitch token status for debugging (sync wrapper)"""
    try:
        if not twitch_api:
            return {"status": "Not Initialized", "error": "Twitch API not initialized"}

        return twitch_api.get_token_status()
    except Exception as e:
        logger.error(f"Error getting Twitch token status: {str(e)}", exc_info=True)
        return {"status": "Error", "error": str(e)}
