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
import json
import logging
import os
import random
import subprocess
from dataclasses import dataclass, field, fields
from typing import Any, Dict, List, Optional, Sequence, Tuple, Union

from .coerce import float_or as _float_or
from .connector_core import (
    ActionType,
    BaseAction,
    current_action_connector,
    mark_action_skipped,
    report_action_problem,
)
from .connector_placeholders import (
    build_connector_placeholder_context,
    has_unresolved_placeholders,
    strip_unresolved_placeholders,
    substitute_connector_placeholders,
    substitute_connector_placeholders_mapping,
    substitute_json_placeholders,
    substitute_shell_placeholders,
    substitute_url_placeholders,
)
from .hub_safe_lock import HubSafeLock
from .text_safe import safe_console_str as _safe_console_str

logger = logging.getLogger(__name__)


def resolve_json_field(
    value: Any,
    ctx: Dict[str, Any],
    label: str,
    *,
    allow_text: bool = False,
) -> Any:
    """Resolve a JSON-ish action field (dict, list, or JSON source text) with placeholders.

    * dict / list: placeholders substituted in string values.
    * text: placeholders substituted JSON-aware (``{"amount": {amount}}`` gives a
      number, ``"Hi {username}"`` is escaped), then ``json.loads``.
    * empty / None: ``{}``.
    * text that is not JSON: logged; returns the substituted plain text when
      *allow_text* (API call bodies may be plain text), else ``{}``.
    """
    if value is None:
        return {}
    if isinstance(value, dict):
        return substitute_connector_placeholders_mapping(value, ctx)
    if isinstance(value, list):
        return substitute_connector_placeholders_mapping({"v": value}, ctx)["v"]
    text = str(value)
    if not text.strip():
        return {}
    try:
        return json.loads(substitute_json_placeholders(text, ctx))
    except ValueError as e:
        if allow_text:
            return substitute_connector_placeholders(text, ctx)
        logger.error("%s is not valid JSON (%s); using {}", label, e)
        _notify_bad_json(label, f"{label}: {e}\n{text[:300]}")
        return {}


def _notify_bad_json(label: str, details: str) -> None:
    """An action field that should be JSON isn't; the action ran without it."""
    connector = current_action_connector()
    if connector is None:
        return
    try:
        from .notification_engine import nav_actions_main_tab, notify

        notify(
            f"Connector “{connector[1]}”: the {label.lower()} field isn't valid JSON, so it was ignored.",
            type="warning",
            source="connectors",
            title="A connector field isn't valid JSON",
            hint="Open the connector in the Connectors tab and fix the field (for example, keys need double quotes).",
            details=details,
            actions=nav_actions_main_tab("Connectors"),
            dedupe_key=f"connector:{connector[0]}:badjson:{label}",
            dedupe_cooldown_sec=3600,
        )
    except Exception:
        logger.debug("Could not show the invalid JSON notification", exc_info=True)


@dataclass
class TemplateControlAction(BaseAction):
    """Action to control template elements via WebSocket"""

    template_name: str = ""
    control_action: str = ""  # e.g., "counter_increment", "spin", "reset"
    control_data: Dict[str, Any] = None

    def __post_init__(self):
        self.action_type = ActionType.TEMPLATE_CONTROL
        if self.control_data is None:
            self.control_data = {}

    async def execute(
        self, trigger_data: Dict[str, Any], event_data: Dict[str, Any]
    ) -> bool:
        """Execute template control action"""
        try:
            # Import web_engine here to avoid circular imports
            from . import web_engine

            if (
                not web_engine.web_engine_instance
                or not web_engine.web_engine_instance.socketio
            ):
                logger.error("Web engine not available for template control action")
                report_action_problem("the overlay server isn't running", "Check that the overlay server is running (see the status footer at the bottom of the window).")
                return False

            # Event context first; the user's own fields win when the names clash.
            control_data = {
                "trigger_id": trigger_data.get("trigger_id"),
                "event_type": event_data.get("event_type"),
                "timestamp": trigger_data.get("triggered_at"),
            }
            control_data.update(self.control_data or {})

            ctx = build_connector_placeholder_context(event_data, trigger_data)
            control_data = substitute_connector_placeholders_mapping(
                control_data, ctx
            )

            # Emit WebSocket event (thread-safe: connectors run off the gevent hub)
            event_name = f"{self.template_name}_{self.control_action}"
            if web_engine.is_alert_skip_template_action(
                self.template_name, self.control_action, event_name
            ):
                # Skip goes through the queue: aborts once, overlays get the seq.
                result = web_engine.skip_current_alert(None, source="connector")
                logger.info("Template control skip: %s", result.get("reason"))
                return True
            web_engine.web_engine_instance.safe_emit(event_name, control_data)

            logger.info(
                f"Template control action executed: {event_name} with data: {control_data}"
            )
            return True

        except Exception as e:
            logger.error(f"Error executing template control action: {e}", exc_info=True)
            report_action_problem(f"the overlay message couldn't be sent ({type(e).__name__})")
            return False

    def validate_parameters(self) -> bool:
        """Validate template control action parameters"""
        if not self.template_name:
            logger.error("Template control action missing template_name")
            return False
        if not self.control_action:
            logger.error("Template control action missing control_action")
            return False
        return True


@dataclass
class WebSocketEmitAction(BaseAction):
    """Action to emit a custom WebSocket event"""

    event_name: str = ""
    # dict, or JSON source text with placeholders (see resolve_json_field)
    event_data: Union[Dict[str, Any], str] = None

    def __post_init__(self):
        self.action_type = ActionType.WEBSOCKET_EMIT
        if self.event_data is None:
            self.event_data = {}

    async def execute(
        self, trigger_data: Dict[str, Any], event_data: Dict[str, Any]
    ) -> bool:
        """Execute WebSocket emit action"""
        try:
            from . import web_engine

            if (
                not web_engine.web_engine_instance
                or not web_engine.web_engine_instance.socketio
            ):
                logger.error("Web engine not available for WebSocket emit action")
                report_action_problem("the overlay server isn't running", "Check that the overlay server is running (see the status footer at the bottom of the window).")
                return False

            # Prepare event data
            ctx = build_connector_placeholder_context(event_data, trigger_data)
            websocket_data = resolve_json_field(
                self.event_data, ctx, "WebSocket emit event data"
            )
            if not isinstance(websocket_data, dict):
                websocket_data = {"data": websocket_data}
            websocket_data.update(
                {
                    "trigger_id": trigger_data.get("trigger_id"),
                    "triggered_at": trigger_data.get("triggered_at"),
                }
            )

            if web_engine.is_alert_skip_template_action("", "", self.event_name):
                result = web_engine.skip_alert_from_payload(
                    websocket_data, source="connector"
                )
                logger.info("WebSocket emit skip: %s", result.get("reason"))
                return True

            # Emit event (thread-safe: connectors run off the gevent hub)
            web_engine.web_engine_instance.safe_emit(self.event_name, websocket_data)

            logger.info(
                f"WebSocket event emitted: {self.event_name} with data: {websocket_data}"
            )
            return True

        except Exception as e:
            logger.error(f"Error executing WebSocket emit action: {e}", exc_info=True)
            report_action_problem(f"the overlay event couldn't be sent ({type(e).__name__})")
            return False

    def validate_parameters(self) -> bool:
        """Validate WebSocket emit action parameters"""
        if not self.event_name:
            logger.error("WebSocket emit action missing event_name")
            return False
        return True


# Runtime alert types (alertutils / overlay) and the legacy editor values they replace.
TRIGGER_ALERT_TYPES = (
    "bit", "sub", "resub", "giftsub", "streak", "donation", "raid", "follow", "point",
)
_LEGACY_ALERT_TYPE_MAP = {
    "bits": "bit",
    "cheer": "bit",
    "cheers": "bit",
    "subscription": "sub",
    "subs": "sub",
    "new_sub": "sub",
    "resubscription": "resub",
    "resubs": "resub",
    "gift_sub": "giftsub",
    "giftsubs": "giftsub",
    "gift_subscription": "giftsub",
    "streaks": "streak",
    "watch_streak": "streak",
    "watchstreak": "streak",
    "donations": "donation",
    "tip": "donation",
    "tips": "donation",
    "raids": "raid",
    "host": "raid",  # Twitch removed hosts; a raid alert is the closest match
    "follows": "follow",
    "follower": "follow",
    "points": "point",
    "channel_points": "point",
    "reward": "point",
}


def normalize_trigger_alert_type(value: Any) -> str:
    """Map an editor / legacy alert type to a runtime type ("" when unsupported)."""
    text = str(value or "").strip().lower()
    if text in TRIGGER_ALERT_TYPES:
        return text
    return _LEGACY_ALERT_TYPE_MAP.get(text, "")


def _alert_number(value: Any, default: float) -> float:
    try:
        number = float(str(value).strip().replace(",", ""))
    except (TypeError, ValueError):
        return default
    if number != number:
        return default
    return number


def _point_alert_by_name(name: str):
    """Configured point alert whose name matches *name* (case-insensitive)."""
    from . import alertutils

    wanted = str(name or "").strip().casefold()
    if not wanted:
        return None
    manager = alertutils.alert_state_manager
    manager.initialize()
    alerts = manager.get_alerts_by_type("points", include_ranges=False) or {}
    for alert_id, data in alerts.items():
        if not isinstance(data, dict):
            continue
        for key in ("alert_name", "display_name", "title", "reward_name"):
            if str(data.get(key) or "").strip().casefold() == wanted:
                alert = alertutils._alert_obj_from_db(data)
                if not alert.twitch_reward_id:
                    alert.twitch_reward_id = data.get("twitch_reward_id") or alert_id
                return alert
    return None


# Event fields that carry the "amount" for each alert type, most specific first.
_ALERT_AMOUNT_FIELDS = {
    "bit": ("amount", "bits"),
    "sub": ("months", "cumulative_months"),
    "resub": ("months", "cumulative_months"),
    "giftsub": ("gift_count", "count", "quantity", "amount"),
    "streak": ("streak_months", "streak", "months"),
    "raid": ("viewer_count", "viewers", "amount"),
    "donation": ("amount",),
}


def _event_alert_amount(alert_type: str, event_data: Dict[str, Any]) -> Any:
    """The event's own amount for *alert_type* (raid viewers, gift count, months ...)."""
    for key in _ALERT_AMOUNT_FIELDS.get(alert_type, ()):
        value = event_data.get(key)
        if value not in (None, ""):
            return value
    return None


@dataclass
class TriggerAlertAction(BaseAction):
    """Play the user's configured alert for a runtime alert type, like a real event.

    ``alert_type``: bit, sub, resub, giftsub, streak, donation, raid, follow, point
    (legacy editor values such as "bits"/"subscription"/"host" are mapped).
    ``alert_data`` (strings, placeholders allowed): ``amount`` (bits, months,
    gift count, streak count, raid viewers or donation amount -- whatever picks
    the configured alert), ``username``, ``message``; point alerts also
    ``reward_id`` or ``reward_name``; donations may add ``currency``; subs may
    add ``tier``. Missing username/message fall back to the event's own.
    """

    alert_type: str = ""
    alert_id: str = ""
    alert_data: Dict[str, Any] = None

    # Not saved settings (no annotation): the go-live checklist and event simulator set them on
    # their own copy.
    is_test = False
    is_simulation = False
    queued_alert = None

    def __post_init__(self):
        self.action_type = ActionType.TRIGGER_ALERT
        if self.alert_data is None:
            self.alert_data = {}
        elif isinstance(self.alert_data, str):
            try:
                parsed = json.loads(self.alert_data) if self.alert_data.strip() else {}
            except ValueError:
                parsed = {}
            self.alert_data = parsed if isinstance(parsed, dict) else {}
        runtime = normalize_trigger_alert_type(self.alert_type)
        if runtime:
            self.alert_type = runtime

    def _lookup(self, alert_type: str, amount: Optional[float], data: Dict[str, Any]):
        """Return the configured AlertObj (or None) for this type + amount."""
        from . import alertutils

        count = max(1, int(round(amount))) if amount is not None else 1
        if alert_type == "bit":
            return alertutils.fetch_cheer_alert(count)
        if alert_type == "sub":
            return alertutils.fetch_sub_alert(count)
        if alert_type == "resub":
            return alertutils.fetch_resub_alert(count)
        if alert_type == "giftsub":
            return alertutils.fetch_giftsub_alert(count)
        if alert_type == "streak":
            return alertutils.fetch_streak_alert(count)
        if alert_type == "raid":
            return alertutils.fetch_raid_alert(count)
        if alert_type == "follow":
            return alertutils.fetch_follow_alert()
        if alert_type == "donation":
            from .donation_currency import donation_match_quantity

            return alertutils.fetch_donation_alert(
                donation_match_quantity(amount if amount is not None else 0)
            )
        if alert_type == "point":
            reward_id = str(data.get("reward_id") or "").strip()
            if reward_id:
                found = alertutils.fetch_point_alert(reward_id)
                if found is not None:
                    return found
            return _point_alert_by_name(data.get("reward_name") or "")
        return None

    async def execute(
        self, trigger_data: Dict[str, Any], event_data: Dict[str, Any]
    ) -> bool:
        """Look up the configured alert and queue it."""
        try:
            import time as _time

            from . import alert_processor, alertutils

            alert_type = normalize_trigger_alert_type(self.alert_type)
            if not alert_type:
                logger.error(
                    "Trigger alert action: unsupported alert type %r", self.alert_type
                )
                report_action_problem(
                    "its alert type isn't supported",
                    "Open the connector and pick an alert type again.",
                    f"alert_type={self.alert_type!r}",
                )
                return False

            ctx = build_connector_placeholder_context(event_data, trigger_data)
            data = substitute_connector_placeholders_mapping(
                dict(self.alert_data or {}), ctx
            )
            # A {token} this event doesn't have (e.g. {message} on a follow) means "no value".
            for key, value in list(data.items()):
                if isinstance(value, str):
                    data[key] = strip_unresolved_placeholders(value).strip() if has_unresolved_placeholders(value) else value
            if data.get("amount") in (None, ""):
                data["amount"] = _event_alert_amount(alert_type, event_data)
            raw_amount = data.get("amount")
            amount = (
                _alert_number(raw_amount, 0.0)
                if raw_amount not in (None, "")
                else None
            )
            username = str(data.get("username") or event_data.get("username") or "")
            message = data.get("message")
            if message is None:
                message = event_data.get("message") or ""
            message = str(message)

            alert = self._lookup(alert_type, amount, data)
            if alert is None:
                logger.warning(
                    "Trigger alert action: no %s alert is configured%s; nothing played",
                    alert_type,
                    f" for {raw_amount}" if raw_amount not in (None, "") else "",
                )
                report_action_problem(
                    "no matching alert is set up" + (f" for {raw_amount}" if raw_amount not in (None, "") else ""),
                    "Add an alert for this type and amount in the Alerts tab, or change the amount in the connector.",
                    f"alert_type={alert_type!r} amount={raw_amount!r}",
                )
                return False
            if alert_type == "point" and not getattr(alert, "enable_alert", True):
                logger.warning(
                    "Trigger alert action: the point alert %r is switched off; nothing played",
                    getattr(alert, "alert_name", ""),
                )
                report_action_problem(
                    f"the channel point alert “{getattr(alert, 'alert_name', '')}” is turned off",
                    "Turn the alert on in Alerts → Channel Points.",
                )
                return False

            now = _time.time()
            count = max(1, int(round(amount))) if amount is not None else 1
            alert.alert_type = alert_type
            alert.username = username
            alert.message = message
            alert.is_test = self.is_test
            alert.is_simulation = self.is_simulation
            alert.timestamp = now
            alert.alert_id = self.alert_id or alertutils.new_alert_id(
                f"connector_{trigger_data.get('trigger_id')}_"
            )
            if alert_type == "bit":
                alert.amt_cheered = count
            elif alert_type in ("sub", "resub"):
                alert.resub_month = count
                tier = data.get("tier")
                if tier not in (None, ""):
                    from .connector_core import normalize_sub_tier

                    alert.tier = normalize_sub_tier(tier)
            elif alert_type == "giftsub":
                alert.gift_qty = count
            elif alert_type == "streak":
                alert.streak_count = count
            elif alert_type == "raid":
                alert.raider_count = count
            elif alert_type == "donation":
                from .donation_currency import donation_amount_phrase, normalize_currency
                from .donation_settings import get_settings

                value = float(amount or 0.0)
                currency = normalize_currency(
                    data.get("currency") or get_settings().alert_currency
                )
                alert.donation_amount = value
                alert.original_amount = value
                alert.currency = currency
                alert.original_currency = currency
                alert.donation_source = "connector"
                alert.donation_text = donation_amount_phrase(
                    value, currency, value, currency, show_original=False
                )
            elif alert_type == "point":
                reward_name = str(data.get("reward_name") or "").strip()
                if reward_name:
                    alert.alert_name = reward_name
                if data.get("reward_id"):
                    alert.twitch_reward_id = str(data.get("reward_id"))

            self.queued_alert = alert
            alert_processor.enqueue_alert(alert)
            logger.info(f"Alert triggered: {alert.alert_type} ({alert.alert_id})")
            return True

        except Exception as e:
            logger.error(f"Error executing trigger alert action: {e}", exc_info=True)
            report_action_problem(f"the alert couldn't be queued ({type(e).__name__})", details=str(e))
            return False

    def validate_parameters(self) -> bool:
        """Validate trigger alert action parameters"""
        if not self.alert_type:
            logger.error("Trigger alert action missing alert_type")
            return False
        return True


@dataclass
class SendChatMessageAction(BaseAction):
    """Action to send a message to Twitch and/or YouTube chat"""

    message: str = ""
    reply_targets: List[str] = field(default_factory=lambda: ["twitch"])

    def __post_init__(self):
        self.action_type = ActionType.SEND_CHAT_MESSAGE
        try:
            from .chatbot_core import _normalize_reply_targets

            self.reply_targets = _normalize_reply_targets(
                self.reply_targets, default=["twitch"]
            )
        except Exception:
            self.reply_targets = ["twitch"]

    async def execute(
        self, trigger_data: Dict[str, Any], event_data: Dict[str, Any]
    ) -> bool:
        """Execute send chat message action"""
        try:
            from . import chatbot

            # Replace placeholders (include hooks.ff7 e.g. after Query inventory)
            ctx = build_connector_placeholder_context(event_data, trigger_data)
            message = substitute_connector_placeholders(self.message, ctx)
            if not str(message or "").strip():
                report_action_problem(
                    "the message was empty after filling in its variables",
                    "Check the message text in this action.",
                )
                return False

            # The blocking send runs on a worker thread so we learn whether it worked
            # (the queued send used on event loops always looked like a success).
            success = await asyncio.to_thread(
                chatbot.send_chatbot_response_now, message, list(self.reply_targets)
            )
            if success:
                logger.info(
                    "Sent chat message to %s: %s",
                    ",".join(self.reply_targets),
                    message,
                )
                return True
            logger.error(
                "Failed to send chat message to any of %s",
                self.reply_targets,
            )
            names = " or ".join({"twitch": "Twitch", "youtube": "YouTube", "kick": "Kick"}.get(t, t)
                                for t in self.reply_targets)
            report_action_problem(
                f"the message couldn't be sent to {names}",
                "Check that the chatbot account is connected for that platform (Settings → Twitch, YouTube or Kick).",
            )
            return False

        except Exception as e:
            logger.error(
                f"Error executing send chat message action: {e}", exc_info=True
            )
            report_action_problem(f"the message couldn't be sent ({type(e).__name__})", details=str(e))
            return False

    def validate_parameters(self) -> bool:
        """Validate send chat message action parameters"""
        if not self.message.strip():
            logger.error("Send chat message action missing message")
            return False
        if not self.reply_targets:
            logger.error("Send chat message action missing reply targets")
            return False
        return True


@dataclass
class DisplayBannerAction(BaseAction):
    """Show a message on the chat overlay banner."""

    message: str = ""
    duration: float = 10.0
    permanent: bool = False

    def __post_init__(self):
        self.action_type = ActionType.DISPLAY_BANNER
        try:
            self.duration = float(self.duration)
        except (TypeError, ValueError):
            self.duration = 10.0
        self.permanent = bool(self.permanent)

    async def execute(
        self, trigger_data: Dict[str, Any], event_data: Dict[str, Any]
    ) -> bool:
        """Substitute connector variables and emit a chat banner."""
        try:
            from .chat_banner import emit_chat_banner

            ctx = build_connector_placeholder_context(event_data, trigger_data)
            message = substitute_connector_placeholders(self.message, ctx)
            if not str(message or "").strip():
                report_action_problem(
                    "the banner text was empty after filling in its variables",
                    "Check the banner text in this action.",
                )
                return False
            success = emit_chat_banner(
                message,
                duration=self.duration,
                permanent=self.permanent,
                source="connector",
            )
            if success:
                logger.info("Displayed chat banner: %s", message)
                return True
            logger.error("Failed to display chat banner")
            report_action_problem("the banner couldn't be shown on the overlay", "Check that the overlay server is running (see the status footer at the bottom of the window).")
            return False
        except Exception as e:
            logger.error(f"Error executing display banner action: {e}", exc_info=True)
            report_action_problem(f"the banner couldn't be shown ({type(e).__name__})", details=str(e))
            return False

    def validate_parameters(self) -> bool:
        if not str(self.message or "").strip():
            logger.error("Display banner action missing message")
            return False
        return True


@dataclass
class SendAnnouncementAction(BaseAction):
    """Action to send a Twitch chat announcement"""

    message: str = ""
    color: str = "primary"

    _VALID_COLORS = frozenset({"primary", "blue", "green", "orange", "purple"})

    def __post_init__(self):
        self.action_type = ActionType.SEND_ANNOUNCEMENT

    async def execute(
        self, trigger_data: Dict[str, Any], event_data: Dict[str, Any]
    ) -> bool:
        """Execute send announcement action"""
        try:
            from . import chatbot
            from .connector_placeholders import (
                build_connector_placeholder_context,
                substitute_connector_placeholders,
            )

            ctx = build_connector_placeholder_context(event_data, trigger_data)
            message = substitute_connector_placeholders(self.message, ctx)
            color = str(self.color or "primary").strip().lower()
            if color not in self._VALID_COLORS:
                color = "primary"

            if not str(message or "").strip():
                report_action_problem("the announcement was empty after filling in its variables")
                return False
            # Waits up to 10 s for Twitch: keep it off the connector loop.
            success = await asyncio.to_thread(chatbot.send_chatbot_announcement, message, color)
            if success:
                logger.info("Sent chat announcement via chatbot (color=%s)", color)
                return True
            logger.error("Failed to send chat announcement via chatbot")
            report_action_problem(
                "Twitch didn't accept the announcement",
                "Check that the chatbot account is signed in (Settings → Twitch) and is a moderator in your channel.",
            )
            return False
        except Exception as e:
            logger.error(
                f"Error executing send announcement action: {e}", exc_info=True
            )
            report_action_problem(f"the announcement couldn't be sent ({type(e).__name__})", details=str(e))
            return False

    def validate_parameters(self) -> bool:
        if not self.message.strip():
            logger.error("Send announcement action missing message")
            return False
        color = str(self.color or "primary").strip().lower()
        if color not in self._VALID_COLORS:
            logger.error("Send announcement action has invalid color: %s", color)
            return False
        return True


@dataclass
class SendDiscordMessageAction(BaseAction):
    """Action to send a message to one or more Discord channels."""

    message: str = ""
    # [{guild_id, channel_id, guild_name?, channel_name?}, ...]
    channels: List[Dict[str, Any]] = field(default_factory=list)

    def __post_init__(self):
        self.action_type = ActionType.SEND_DISCORD_MESSAGE
        if self.channels is None:
            self.channels = []
        elif not isinstance(self.channels, list):
            self.channels = []

    async def execute(
        self, trigger_data: Dict[str, Any], event_data: Dict[str, Any]
    ) -> bool:
        try:
            from . import discord_service
            from .connector_placeholders import (
                build_connector_placeholder_context,
                substitute_connector_placeholders,
            )

            ctx = build_connector_placeholder_context(event_data, trigger_data)
            message = substitute_connector_placeholders(self.message, ctx)
            if not str(message or "").strip():
                report_action_problem("the message was empty after filling in its variables")
                return False
            # Waits up to 30 s for Discord: keep it off the connector loop.
            success = await asyncio.to_thread(discord_service.send_to_channels, message, self.channels)
            if success:
                logger.info(
                    "Sent Discord message to %d channel(s)",
                    len(self.channels or []),
                )
                return True
            logger.error("Failed to send Discord message to any configured channel")
            report_action_problem(
                "Discord didn't accept the message",
                "Open Settings → Discord and check that the bot is connected and can post in the chosen channels.",
            )
            return False
        except Exception as e:
            logger.error(
                "Error executing send Discord message action: %s", e, exc_info=True
            )
            report_action_problem(f"the Discord message couldn't be sent ({type(e).__name__})", details=str(e))
            return False

    def validate_parameters(self) -> bool:
        if not (self.message or "").strip():
            logger.error("Send Discord message action missing message")
            return False
        if not self.channels:
            logger.error("Send Discord message action missing channels")
            return False
        return True


@dataclass
class ApiCallAction(BaseAction):
    """Action to make an HTTP API call"""

    url: str = ""
    method: str = "GET"
    # dict, or JSON source text with placeholders (see resolve_json_field)
    headers: Union[Dict[str, str], str] = None
    # dict / list (sent as JSON), JSON text, or any other text (sent as-is)
    body: Union[Dict[str, Any], List[Any], str] = None
    timeout_seconds: float = 15.0  # give up on a slow server (aiohttp's own default is 5 minutes)

    def __post_init__(self):
        self.action_type = ActionType.API_CALL
        if self.headers is None:
            self.headers = {}
        if self.body is None:
            self.body = {}
        self.method = str(self.method or "GET").strip().upper() or "GET"
        timeout = _float_or(self.timeout_seconds, 15.0)
        self.timeout_seconds = timeout if 0 < timeout <= 600 else 15.0

    async def execute(
        self, trigger_data: Dict[str, Any], event_data: Dict[str, Any]
    ) -> bool:
        """Execute API call action"""
        try:
            import aiohttp

            ctx = build_connector_placeholder_context(event_data, trigger_data)
            # Values are percent-encoded so viewer text can't add parameters or cut the URL.
            url = substitute_url_placeholders(self.url, ctx).strip()
            if not url.lower().startswith(("http://", "https://")):
                report_action_problem(
                    "the URL doesn't start with http:// or https://",
                    "Check the URL in this action.",
                    url[:300],
                )
                return False
            headers = resolve_json_field(self.headers, ctx, "API call headers")
            if not isinstance(headers, dict):
                logger.error("API call headers must be a JSON object; ignoring them")
                headers = {}
            headers = {str(k): "" if v is None else str(v) for k, v in headers.items()}
            body = resolve_json_field(self.body, ctx, "API call body", allow_text=True)
            request_kwargs: Dict[str, Any] = {}
            if isinstance(body, str):
                if body:
                    request_kwargs["data"] = body.encode("utf-8")
            elif body:
                request_kwargs["json"] = body

            timeout = aiohttp.ClientTimeout(total=float(self.timeout_seconds))
            async with aiohttp.ClientSession(timeout=timeout) as session:
                async with session.request(
                    method=self.method,
                    url=url,
                    headers=headers,
                    **request_kwargs,
                ) as response:
                    if response.status < 400:
                        logger.info(
                            f"API call successful: {self.method} {url} -> {response.status}"
                        )
                        return True
                    else:
                        logger.error(
                            f"API call failed: {self.method} {url} -> {response.status}"
                        )
                        report_action_problem(
                            f"the server answered with error {response.status}",
                            "Check the URL, method, headers and body in this action.",
                            f"{self.method} {url} -> HTTP {response.status}",
                        )
                        return False

        except asyncio.TimeoutError:
            logger.error("API call timed out after %ss: %s %s", self.timeout_seconds, self.method, self.url)
            report_action_problem(
                f"the server didn't answer within {self.timeout_seconds:g} seconds",
                "Check that the server is up, or raise “Give up after” in this action.",
            )
            return False
        except Exception as e:
            logger.error(f"Error executing API call action: {e}", exc_info=True)
            report_action_problem(
                "the request couldn't be sent",
                "Check the URL in this action and your internet connection.",
                f"{type(e).__name__}: {e}",
            )
            return False

    def validate_parameters(self) -> bool:
        """Validate API call action parameters"""
        if not self.url:
            logger.error("API call action missing URL")
            return False
        if self.method not in ["GET", "POST", "PUT", "DELETE", "PATCH"]:
            logger.error(f"API call action invalid method: {self.method}")
            return False
        return True


def resolve_write_file_path(path: str) -> str:
    """Absolute path for a Write file action.

    ``~`` is expanded; a relative path is resolved against the app data folder
    (``path_utils.get_data_path``: the folder next to the app / project root).
    """
    from .path_utils import get_data_path

    path = os.path.expanduser(str(path or "").strip())
    if not os.path.isabs(path):
        path = get_data_path(path)
    return os.path.normpath(path)


@dataclass
class WriteFileAction(BaseAction):
    """Action to write data to a file (relative paths: see resolve_write_file_path)."""

    file_path: str = ""
    content: str = ""
    append: bool = False

    def __post_init__(self):
        self.action_type = ActionType.WRITE_FILE

    async def execute(
        self, trigger_data: Dict[str, Any], event_data: Dict[str, Any]
    ) -> bool:
        """Execute write file action"""
        try:
            ctx = build_connector_placeholder_context(event_data, trigger_data)
            file_path = resolve_write_file_path(
                substitute_connector_placeholders(self.file_path, ctx)
            )
            content = substitute_connector_placeholders(self.content, ctx)

            # Ensure directory exists
            directory = os.path.dirname(file_path)
            if directory:
                os.makedirs(directory, exist_ok=True)

            # Write file
            mode = "a" if self.append else "w"
            with open(file_path, mode, encoding="utf-8") as f:
                f.write(content)

            logger.info(f"File written: {file_path}")
            return True

        except Exception as e:
            logger.error(f"Error executing write file action: {e}", exc_info=True)
            report_action_problem(
                "the file couldn't be written",
                "Check that the folder exists and Mycelian is allowed to write there.",
                f"{type(e).__name__}: {e}",
            )
            return False

    def validate_parameters(self) -> bool:
        """Validate write file action parameters"""
        if not self.file_path:
            logger.error("Write file action missing file_path")
            return False
        return True


@dataclass
class ExecuteCommandAction(BaseAction):
    """Action to execute a system command"""

    command: str = ""
    working_directory: str = ""
    timeout_seconds: float = 30

    def __post_init__(self):
        self.action_type = ActionType.EXECUTE_COMMAND
        timeout = _float_or(self.timeout_seconds, 30.0)
        if not timeout > 0:
            timeout = 30.0
        timeout = min(timeout, 3600.0)
        self.timeout_seconds = int(timeout) if float(timeout).is_integer() else timeout

    async def execute(
        self, trigger_data: Dict[str, Any], event_data: Dict[str, Any]
    ) -> bool:
        """Execute command action"""
        try:
            ctx = build_connector_placeholder_context(event_data, trigger_data)
            # Every substituted value is shell-quoted; literal text is not.
            command = substitute_shell_placeholders(self.command, ctx)
            working_dir = None
            if str(self.working_directory or "").strip():
                # Relative folders are inside the Mycelian folder, like Write to a file.
                working_dir = resolve_write_file_path(
                    substitute_connector_placeholders(self.working_directory, ctx)
                )
                if not os.path.isdir(working_dir):
                    report_action_problem(
                        "the “Run in folder” folder doesn't exist",
                        "Check the folder in this action.",
                        working_dir,
                    )
                    return False

            # Execute command off the connector asyncio loop
            result = await asyncio.to_thread(
                subprocess.run,
                command,
                shell=True,
                cwd=working_dir,
                timeout=self.timeout_seconds,
                capture_output=True,
                text=True,
            )

            if result.returncode == 0:
                logger.info(f"Command executed successfully: {command}")
                return True
            else:
                logger.error(f"Command failed: {command} -> {result.returncode}")
                logger.error(f"stderr: {result.stderr}")
                report_action_problem(
                    f"the command ended with exit code {result.returncode}",
                    "Run the command in a terminal to check it, and check the working folder in this action.",
                    f"{command}\nexit code {result.returncode}\n{(result.stderr or '')[:1000]}",
                )
                return False

        except subprocess.TimeoutExpired:
            logger.error(f"Command timed out: {self.command}")
            report_action_problem(
                f"the command didn't finish within {self.timeout_seconds} seconds",
                "Raise the timeout in this action, or check why the command hangs.",
            )
            return False
        except Exception as e:
            logger.error(f"Error executing command action: {e}", exc_info=True)
            report_action_problem(f"the command couldn't be started ({type(e).__name__})", details=str(e))
            return False

    def validate_parameters(self) -> bool:
        """Validate execute command action parameters"""
        if not self.command:
            logger.error("Execute command action missing command")
            return False
        return True


class UnknownKeyError(ValueError):
    """A key name in a key press action isn't a key pynput knows."""

    def __init__(self, name: str):
        super().__init__(f"Unknown key: {name}")
        self.name = name


def _release_quietly(controller, key) -> None:
    try:
        controller.release(key)
    except Exception:
        logger.debug("Could not release %r", key, exc_info=True)


def _macro_seconds(value: Any) -> Optional[float]:
    """Seconds from a macro step value ("0.5", "1,5", 2); None when it isn't a number."""
    try:
        number = float(str(value).strip().replace(",", "."))
    except (TypeError, ValueError):
        return None
    if number != number or number < 0 or number == float("inf"):
        return None
    return min(number, 3600.0)


@dataclass
class KeyPressAction(BaseAction):
    """Action to simulate keyboard and mouse input"""

    input_type: str = "key"  # "key", "mouse", "macro"
    action_mode: str = "press"  # "press", "hold", "release", "repeat"
    key_sequence: str = ""  # Key or sequence to press (e.g., "ctrl+c", "left_click")
    repeat_count: int = 1  # Number of times to repeat
    repeat_interval: float = 0.1  # Seconds between repeats
    hold_duration: float = 0.5  # Duration for hold actions
    macro_sequence: str = ""  # JSON string of macro steps

    def __post_init__(self):
        self.action_type = ActionType.KEY_PRESS

    def seconds(self) -> float:
        """About how long this takes. Endless when a macro waits for a variable."""
        if self.input_type == "macro":
            return self._macro_length()
        if self.action_mode == "hold":
            return _float_or(self.hold_duration, 0.0)
        if self.action_mode == "repeat":
            return (_float_or(self.repeat_count, 1.0) - 1) * _float_or(self.repeat_interval, 0.0)
        return 0.0

    def _macro_length(self) -> float:
        try:
            steps = json.loads(self.macro_sequence or "[]")
        except ValueError:
            return 0.0
        total = 0.0
        for step in steps if isinstance(steps, list) else []:
            if not isinstance(step, dict):
                continue
            if step.get("type", "key") == "delay":
                wait = _macro_seconds(step.get("target"))
                if wait is None:
                    return float("inf") if "{" in str(step.get("target")) else total  # no number: it stops here
                total += wait
            else:
                total += _macro_seconds(step.get("delay", 0.1)) or 0.0
        return total

    async def execute(
        self, trigger_data: Dict[str, Any], event_data: Dict[str, Any]
    ) -> bool:
        """Execute key press action"""
        try:
            # Import pynput here to avoid circular imports and handle missing dependency
            try:
                from pynput import keyboard, mouse  # noqa: F401
                from pynput.keyboard import Key, KeyCode  # noqa: F401
                from pynput.mouse import Button  # noqa: F401
            except ImportError as e:
                logger.error(f"pynput library not available for key press action: {e}")
                report_action_problem(
                    "key presses aren't available on this system",
                    "Reinstall Mycelian; the keyboard control component is missing.",
                    f"{type(e).__name__}: {e}",
                )
                return False

            logger.info(
                f"Executing key press action: {self.input_type} - {self.action_mode} - {self.key_sequence}"
            )

            # Initialize controllers
            keyboard_controller = keyboard.Controller()
            mouse_controller = mouse.Controller()

            ctx = build_connector_placeholder_context(event_data, trigger_data)
            if self.input_type == "macro":
                return await self._execute_macro(
                    keyboard_controller, mouse_controller, ctx
                )
            elif self.input_type == "mouse":
                return await self._execute_mouse_action(mouse_controller)
            else:  # keyboard
                return await self._execute_keyboard_action(
                    keyboard_controller, ctx
                )

        except Exception as e:
            logger.error(f"Error executing key press action: {e}", exc_info=True)
            report_action_problem(f"the key press failed ({e})", details=f"{type(e).__name__}: {e}")
            return False

    async def _execute_keyboard_action(
        self, controller, event_data: Dict[str, Any]
    ) -> bool:
        """Execute keyboard action"""
        try:
            # Replace placeholders in key sequence
            key_sequence = self._replace_placeholders(self.key_sequence, event_data)

            if self.action_mode == "repeat":
                for i in range(self.repeat_count):
                    await self._press_key_sequence(controller, key_sequence)
                    if i < self.repeat_count - 1:  # Don't wait after the last repeat
                        await asyncio.sleep(self.repeat_interval)
            elif self.action_mode == "hold":
                await self._hold_key_sequence(
                    controller, key_sequence, self.hold_duration
                )
            else:  # press or release
                await self._press_key_sequence(
                    controller, key_sequence, self.action_mode == "release"
                )

            return True
        except UnknownKeyError as e:
            report_action_problem(
                f"“{e.name}” isn't a key Mycelian knows",
                "Use names like ctrl, shift, alt, f1–f24, page_up, home, up, space or a single letter.",
            )
            return False
        except Exception as e:
            logger.error(f"Error executing keyboard action: {e}", exc_info=True)
            report_action_problem(f"the key press failed ({e})", details=f"{type(e).__name__}: {e}")
            return False

    async def _execute_mouse_action(self, controller) -> bool:
        """Execute mouse action"""
        try:
            from pynput.mouse import Button

            # Parse mouse action
            if self.key_sequence.lower() in ["left_click", "left"]:
                button = Button.left
            elif self.key_sequence.lower() in ["right_click", "right"]:
                button = Button.right
            elif self.key_sequence.lower() in ["middle_click", "middle"]:
                button = Button.middle
            else:
                logger.warning(f"Unknown mouse button: {self.key_sequence}")
                report_action_problem(f"“{self.key_sequence}” isn't a mouse button", "Pick a button again in the connector.")
                return False

            if self.action_mode == "repeat":
                for i in range(self.repeat_count):
                    controller.click(button)
                    if i < self.repeat_count - 1:
                        await asyncio.sleep(self.repeat_interval)
            elif self.action_mode == "hold":
                controller.press(button)
                try:
                    await asyncio.sleep(self.hold_duration)
                finally:
                    controller.release(button)
            elif self.action_mode == "press":
                controller.click(button)
            elif self.action_mode == "release":
                controller.release(button)

            return True
        except Exception as e:
            logger.error(f"Error executing mouse action: {e}", exc_info=True)
            report_action_problem(f"the mouse click failed ({e})", details=f"{type(e).__name__}: {e}")
            return False

    async def _execute_macro(
        self, keyboard_controller, mouse_controller, event_data: Dict[str, Any]
    ) -> bool:
        """Execute macro sequence"""
        try:
            import json

            # Parse macro sequence
            macro_steps = json.loads(self.macro_sequence) if self.macro_sequence else []

            for number, step in enumerate(macro_steps, start=1):
                if not isinstance(step, dict):
                    continue
                step_type = step.get("type", "key")
                action = step.get("action", "press")
                target = self._replace_placeholders(str(step.get("target", "") or ""), event_data)

                if step_type == "key":
                    await self._press_key_sequence(
                        keyboard_controller, target, action == "release"
                    )
                elif step_type == "mouse":
                    from pynput.mouse import Button

                    button = {
                        "left_click": Button.left, "left": Button.left,
                        "right_click": Button.right, "right": Button.right,
                        "middle_click": Button.middle, "middle": Button.middle,
                    }.get(target.lower())
                    if button is not None:
                        mouse_controller.click(button)
                elif step_type == "delay":
                    # A wait step waits for its own time only (no extra step delay).
                    wait = _macro_seconds(target)
                    if wait is None:
                        report_action_problem(
                            f"step {number} waits for “{target}”, which isn't a number of seconds",
                            "Use a number such as 0.5 or 2.",
                        )
                        return False
                    await asyncio.sleep(wait)
                    continue

                delay = _macro_seconds(step.get("delay", 0.1))
                if delay:
                    await asyncio.sleep(delay)

            return True
        except UnknownKeyError as e:
            report_action_problem(
                f"“{e.name}” isn't a key Mycelian knows",
                "Use names like ctrl, shift, alt, f1–f24, page_up, home, up, space or a single letter.",
            )
            return False
        except Exception as e:
            logger.error(f"Error executing macro: {e}", exc_info=True)
            report_action_problem(f"the macro stopped part-way ({e})", details=f"{type(e).__name__}: {e}")
            return False

    async def _press_key_sequence(
        self, controller, key_sequence: str, release_only: bool = False
    ):
        """Press a key sequence like 'ctrl+c' or 'alt+tab'"""
        from pynput.keyboard import Key, KeyCode  # noqa: F401

        # Parse first: an unknown name raises before anything is pressed.
        keys = self._parse_key_sequence(key_sequence)

        if release_only:
            for key in reversed(keys):
                _release_quietly(controller, key)
            return
        await self._hold_keys(controller, keys, 0.0)

    async def _hold_key_sequence(self, controller, key_sequence: str, duration: float):
        """Hold a key sequence for a specified duration"""
        await self._hold_keys(controller, self._parse_key_sequence(key_sequence), duration)

    async def _hold_keys(self, controller, keys: list, duration: float) -> None:
        """Press *keys* in order, wait, then release them; always releases what was pressed
        (even when a press fails or the connector is stopped), so Ctrl/Alt/Shift never stick."""
        pressed = []
        try:
            for key in keys:
                controller.press(key)
                pressed.append(key)
            if duration > 0:
                await asyncio.sleep(duration)
        finally:
            for key in reversed(pressed):
                _release_quietly(controller, key)

    def _parse_key_sequence(self, key_sequence: str) -> list:
        """Parse key sequence string into pynput Key objects"""
        from pynput.keyboard import Key, KeyCode  # noqa: F401

        # Common key mappings
        key_map = {
            "ctrl": Key.ctrl,
            "control": Key.ctrl,
            "alt": Key.alt,
            "shift": Key.shift,
            "cmd": Key.cmd,
            "super": Key.cmd,
            "win": Key.cmd,
            "tab": Key.tab,
            "enter": Key.enter,
            "return": Key.enter,
            "space": Key.space,
            "esc": Key.esc,
            "escape": Key.esc,
            "backspace": Key.backspace,
            "delete": Key.delete,
            "up": Key.up,
            "down": Key.down,
            "left": Key.left,
            "right": Key.right,
            "arrow_up": Key.up,
            "arrowup": Key.up,
            "arrow-up": Key.up,
            "arrow_down": Key.down,
            "arrowdown": Key.down,
            "arrow-down": Key.down,
            "arrow_left": Key.left,
            "arrowleft": Key.left,
            "arrow-left": Key.left,
            "arrow_right": Key.right,
            "arrowright": Key.right,
            "arrow-right": Key.right,
            "home": Key.home,
            "end": Key.end,
            "page_up": Key.page_up,
            "page_down": Key.page_down,
            "pageup": Key.page_up,
            "pagedown": Key.page_down,
            "pgup": Key.page_up,
            "pgdn": Key.page_down,
            "del": Key.delete,
            "option": Key.alt,
            "opt": Key.alt,
            "command": Key.cmd,
            "meta": Key.cmd,
            "capslock": getattr(Key, "caps_lock", None),
            "caps_lock": getattr(Key, "caps_lock", None),
            "f1": Key.f1,
            "f2": Key.f2,
            "f3": Key.f3,
            "f4": Key.f4,
            "f5": Key.f5,
            "f6": Key.f6,
            "f7": Key.f7,
            "f8": Key.f8,
            "f9": Key.f9,
            "f10": Key.f10,
            "f11": Key.f11,
            "f12": Key.f12,
        }

        keys = []
        for key_name in key_sequence.lower().split("+"):
            key_name = key_name.strip()
            if key_map.get(key_name) is not None:
                keys.append(key_map[key_name])
            elif len(key_name) == 1:
                # Single character
                keys.append(KeyCode.from_char(key_name))
            elif key_name:
                # Any other pynput key name (insert, f13, media_play_pause, num_lock ...).
                attr = key_name.replace("-", "_")
                members = getattr(Key, "__members__", None)
                named = members.get(attr) if members is not None else getattr(Key, attr, None)
                if named is None or attr.startswith("_"):
                    logger.warning(f"Unknown key: {key_name}")
                    raise UnknownKeyError(key_name)
                keys.append(named)

        return keys

    def _replace_placeholders(self, text: str, event_data: Dict[str, Any]) -> str:
        return substitute_connector_placeholders(text or "", event_data)


@dataclass
class AudioChangeEntry:
    """A temporary volume change waiting to be undone (one per device or app)."""

    original_values: Dict[str, Any]  # values before the first temporary change
    current_values: Dict[str, Any]  # values applied now
    restore_at: float = 0.0  # time.monotonic() when the original values come back
    restoration_task: Optional[asyncio.Task] = None
    last_update: float = 0.0

    def extend(self, duration: float, now: float) -> None:
        """Stacking: another change adds its time to what is left (30 s, then 30 s more at t=20 → t=60)."""
        self.restore_at = max(self.restore_at, now) + max(0.0, duration)
        self.last_update = now

    def reset(self, duration: float, now: float) -> None:
        """A random volume restarts the timer instead of adding to it."""
        self.restore_at = now + max(0.0, duration)
        self.last_update = now


def compute_audio_values(mode: str, current: Dict[str, Any], level: float, step: float) -> Dict[str, Any]:
    """New {"volume", "muted"} after *mode*; only the keys that change are included."""
    volume = float(current.get("volume", 50.0))
    if mode in ("set", "set_random"):
        return {"volume": max(0.0, min(100.0, float(level)))}
    if mode == "increase":
        return {"volume": min(100.0, volume + float(step))}
    if mode == "decrease":
        return {"volume": max(0.0, volume - float(step))}
    if mode == "mute":
        return {"muted": True}
    if mode == "unmute":
        return {"muted": False}
    if mode == "toggle_mute":
        return {"muted": not bool(current.get("muted", False))}
    return {}


@dataclass
class AudioControlAction(BaseAction):
    """Set, change or mute a device's or (Windows) an app's volume, optionally undone later.

    ``target_device`` is a key from ``audio_targets.get_available_audio_devices``
    ("" = the default output); ``device_name`` is an older fallback. The platform
    work lives in ``audio_targets`` and runs on its own thread.
    """

    control_type: str = "device"  # "device", "application"
    action_mode: str = "set"  # "set", "set_random", "increase", "decrease", "mute", "unmute", "toggle_mute"
    volume_level: float = 50.0  # Volume level (0-100)
    volume_step: float = 10.0  # Step for increase/decrease operations
    target_application: str = ""  # Application name for app-specific volume control
    target_device: str = ""  # Specific audio device identifier
    device_name: str = ""  # Specific audio device name (optional)
    duration: float = 0.0  # Duration in seconds (0 = permanent change)

    # Pending restores (also stopped by the connector manager on shutdown).
    _active_restoration_tasks: Dict[str, asyncio.Task] = None
    _audio_change_registry: Dict[str, AudioChangeEntry] = None
    _registry_lock = HubSafeLock()

    def __post_init__(self):
        self.action_type = ActionType.AUDIO_CONTROL
        if AudioControlAction._active_restoration_tasks is None:
            AudioControlAction._active_restoration_tasks = {}
        if AudioControlAction._audio_change_registry is None:
            AudioControlAction._audio_change_registry = {}

    @classmethod
    def cancel_all_restoration_tasks(cls):
        """Cancel all active restoration tasks"""
        with cls._registry_lock:
            for task_id, task in (cls._active_restoration_tasks or {}).items():
                if not task.done():
                    task.cancel()
                    logger.info(f"Cancelled restoration task: {task_id}")
            if cls._active_restoration_tasks:
                cls._active_restoration_tasks.clear()

    @classmethod
    def cleanup_audio_change_registry(cls):
        """Clean up the audio change registry"""
        with cls._registry_lock:
            for source_key, entry in (cls._audio_change_registry or {}).items():
                if entry.restoration_task and not entry.restoration_task.done():
                    entry.restoration_task.cancel()
                    logger.info(f"Cancelled restoration task for {source_key}")
            if cls._audio_change_registry:
                cls._audio_change_registry.clear()

    def get_audio_source_key(self, target_app: str, target_device: str, device_name: str) -> str:
        """Generate a unique key for the audio source"""
        if self.control_type == "application":
            return f"app:{str(target_app).casefold()}"
        return f"device:{target_device or device_name or 'default'}"

    # -- platform calls (blocking work runs on the audio thread) ----------------

    async def _read(self, target: str) -> Dict[str, Any]:
        from . import audio_targets as at

        fn = at.read_app if self.control_type == "application" else at.read_device
        return await at.run_audio_call(fn, target)

    async def _write(self, target: str, values: Dict[str, Any]) -> None:
        from . import audio_targets as at

        fn = at.write_app if self.control_type == "application" else at.write_device
        await at.run_audio_call(fn, target, values.get("volume"), values.get("muted"))

    async def execute(
        self, trigger_data: Dict[str, Any], event_data: Dict[str, Any]
    ) -> bool:
        """Execute audio control action"""
        from .audio_targets import AudioTargetError

        try:
            ctx = build_connector_placeholder_context(event_data, trigger_data)
            target_app = self._replace_placeholders(self.target_application, ctx).strip()
            target_device = self._replace_placeholders(self.target_device, ctx).strip()
            device_name = self._replace_placeholders(self.device_name, ctx).strip()
            if self.control_type not in ("device", "application"):
                report_action_problem("its audio type isn't supported", "Open the connector and choose a device again.")
                return False
            if self.control_type == "application" and not target_app:
                report_action_problem("no app is chosen", "Pick an app in the connector.")
                return False
            target = target_app if self.control_type == "application" else (target_device or device_name)
            source_key = self.get_audio_source_key(target_app, target_device, device_name)

            is_random = self.action_mode == "set_random"
            level = random.uniform(0, 100) if is_random else float(self.volume_level or 0)

            current = await self._read(target)
            new_values = compute_audio_values(self.action_mode, current, level, float(self.volume_step or 0))
            if not new_values:
                report_action_problem(f"“{self.action_mode}” isn't a volume change it knows")
                return False

            duration = float(self.duration or 0)
            if duration <= 0:
                self._forget(source_key)  # a permanent change replaces any pending undo
                await self._write(target, new_values)
                return True

            await self._write(target, new_values)
            self._remember(source_key, target, current, new_values, duration, is_random)
            return True

        except AudioTargetError as e:
            logger.warning("Audio control failed: %s (%s)", e.reason, e.details)
            report_action_problem(e.reason, e.hint, e.details)
            return False
        except Exception as e:
            logger.error(f"Error executing audio control action: {e}", exc_info=True)
            report_action_problem(f"the volume couldn't be changed ({type(e).__name__})", details=str(e))
            return False

    # -- temporary changes -------------------------------------------------------

    def _forget(self, source_key: str) -> None:
        with AudioControlAction._registry_lock:
            entry = AudioControlAction._audio_change_registry.pop(source_key, None)
            task = AudioControlAction._active_restoration_tasks.pop(source_key, None)
        for pending in (entry.restoration_task if entry else None, task):
            if pending is not None and not pending.done():
                pending.cancel()

    def _remember(
        self,
        source_key: str,
        target: str,
        before: Dict[str, Any],
        applied: Dict[str, Any],
        duration: float,
        is_random: bool,
    ) -> None:
        """Track a change that was applied; the first one keeps the baseline to restore."""
        import time as _time

        now = _time.monotonic()
        with AudioControlAction._registry_lock:
            entry = AudioControlAction._audio_change_registry.get(source_key)
            if entry is None:
                entry = AudioChangeEntry(original_values=dict(before), current_values=dict(before))
                AudioControlAction._audio_change_registry[source_key] = entry
            entry.current_values.update(applied)
            if is_random:
                entry.reset(duration, now)
            else:
                entry.extend(duration, now)
            if entry.restoration_task is None or entry.restoration_task.done():
                task = asyncio.get_running_loop().create_task(self._restore_when_due(source_key, target))
                entry.restoration_task = task
                AudioControlAction._active_restoration_tasks[source_key] = task

    async def _restore_when_due(self, source_key: str, target: str) -> None:
        """Wait until the entry's restore time (it can move later), then put the original back."""
        import time as _time

        from .audio_targets import AudioTargetError

        try:
            while True:
                with AudioControlAction._registry_lock:
                    entry = AudioControlAction._audio_change_registry.get(source_key)
                    wait = (entry.restore_at - _time.monotonic()) if entry else None
                if entry is None:
                    return
                if wait <= 0:
                    break
                await asyncio.sleep(min(wait, 60.0))
            with AudioControlAction._registry_lock:
                entry = AudioControlAction._audio_change_registry.pop(source_key, None)
                AudioControlAction._active_restoration_tasks.pop(source_key, None)
            if entry is None:
                return
            restore = {k: v for k, v in entry.original_values.items() if k in ("volume", "muted")}
            await self._write(target, restore)
            logger.info("Restored audio for %s", source_key)
        except asyncio.CancelledError:
            raise
        except AudioTargetError as e:
            logger.warning("Couldn't restore audio for %s: %s (%s)", source_key, e.reason, e.details)
        except Exception:
            logger.error("Couldn't restore audio for %s", source_key, exc_info=True)

    def _replace_placeholders(self, text: str, event_data: Dict[str, Any]) -> str:
        return substitute_connector_placeholders(text or "", event_data)


def _event_platform(event_data: Dict[str, Any]) -> str:
    """"twitch", "youtube" or "kick" for the event that started the connector ("" when none)."""
    for key in ("platform", "source"):
        value = str(event_data.get(key) or "").strip().lower()
        if value in ("twitch", "youtube", "kick"):
            return value
    event_type = str(event_data.get("event_type") or "")
    for platform in ("twitch", "youtube", "kick"):
        if event_type.startswith(platform + "_"):
            return platform
    return ""


@dataclass
class AddGreetingAction(BaseAction):
    """Action to add a new greeting for a user"""

    user_id: str = ""
    username: str = ""
    greeting_text: str = ""
    # Whether the saved greeting is switched on (not the action's own `enabled`)
    greeting_enabled: bool = True

    def __post_init__(self):
        self.action_type = ActionType.ADD_GREETING
        self.greeting_enabled = bool(self.greeting_enabled)

    async def execute(
        self, trigger_data: Dict[str, Any], event_data: Dict[str, Any]
    ) -> bool:
        """Execute add greeting action"""
        try:
            from . import chatbot_manager

            ctx = build_connector_placeholder_context(event_data, trigger_data)
            user_id = substitute_connector_placeholders(self.user_id, ctx).strip()
            username = substitute_connector_placeholders(self.username, ctx).strip()
            greeting_text = substitute_connector_placeholders(
                self.greeting_text, ctx
            )
            if not user_id or not username or has_unresolved_placeholders(user_id + username):
                report_action_problem(
                    "this event has no viewer name or ID",
                    "Use a trigger with a viewer (such as Chat message), or type the name and ID.",
                )
                return False

            manager = chatbot_manager.get_manager()
            # The manager saves to disk: keep that off the connector loop.
            success, error_msg, greeting_id = await asyncio.to_thread(
                manager.add_greeting,
                user_id=user_id,
                username=username,
                greeting_text=greeting_text,
                enabled=self.greeting_enabled,
            )

            if success:
                logger.info(f"Added greeting for user {username} (ID: {user_id})")
                _store_outputs(trigger_data, {"greeting_id": greeting_id or ""})
                return True
            logger.error(f"Failed to add greeting: {error_msg}")
            if "already has a greeting" in str(error_msg or ""):
                existing = manager.get_greeting_by_user_id(user_id)
                _store_outputs(trigger_data, {"greeting_id": getattr(existing, "greeting_id", "") or ""})
                mark_action_skipped()  # nothing to do for a viewer who has one
            else:
                report_action_problem(
                    str(error_msg or "the greeting couldn't be added").rstrip(".").lower(),
                    "Check the user and greeting fields in this action.",
                )
            return False

        except Exception as e:
            logger.error(f"Error executing add greeting action: {e}", exc_info=True)
            report_action_problem(f"the greeting couldn't be added ({type(e).__name__})", details=str(e))
            return False

    def validate_parameters(self) -> bool:
        """Validate add greeting action parameters"""
        if not self.user_id:
            logger.error("Add greeting action missing user_id")
            return False
        if not self.username:
            logger.error("Add greeting action missing username")
            return False
        if not self.greeting_text:
            logger.error("Add greeting action missing greeting_text")
            return False
        return True


@dataclass
class UpdateGreetingAction(BaseAction):
    """Action to update an existing greeting"""

    greeting_id: str = ""
    greeting_text: str = ""
    # True / False switches the greeting on / off; None leaves it unchanged
    greeting_enabled: Optional[bool] = None

    def __post_init__(self):
        self.action_type = ActionType.UPDATE_GREETING
        if self.greeting_enabled is not None:
            self.greeting_enabled = bool(self.greeting_enabled)

    async def execute(
        self, trigger_data: Dict[str, Any], event_data: Dict[str, Any]
    ) -> bool:
        """Execute update greeting action"""
        try:
            from . import chatbot_manager

            ctx = build_connector_placeholder_context(event_data, trigger_data)
            greeting_id = substitute_connector_placeholders(self.greeting_id, ctx).strip()
            greeting_text = (
                substitute_connector_placeholders(self.greeting_text, ctx)
                if self.greeting_text
                else None
            )
            if not greeting_id or has_unresolved_placeholders(greeting_id):
                report_action_problem(
                    "no greeting ID was given",
                    "Use {actionN.greeting_id} from an earlier Add greeting action.",
                )
                return False

            manager = chatbot_manager.get_manager()
            success = await asyncio.to_thread(
                manager.update_greeting,
                greeting_id=greeting_id,
                greeting_text=greeting_text,
                enabled=self.greeting_enabled,
            )

            if success:
                logger.info(f"Updated greeting {greeting_id}")
                return True
            logger.error(f"Failed to update greeting {greeting_id}")
            report_action_problem(
                f"there's no saved greeting with ID “{greeting_id}”",
                "Check the greeting ID (Chatbot → Greetings), or use {actionN.greeting_id} from Add greeting.",
            )
            return False

        except Exception as e:
            logger.error(f"Error executing update greeting action: {e}", exc_info=True)
            report_action_problem(f"the greeting couldn't be updated ({type(e).__name__})", details=str(e))
            return False

    def validate_parameters(self) -> bool:
        """Validate update greeting action parameters"""
        if not self.greeting_id:
            logger.error("Update greeting action missing greeting_id")
            return False
        # At least one field to update should be provided
        if not self.greeting_text and self.greeting_enabled is None:
            logger.error(
                "Update greeting action needs greeting_text or greeting_enabled"
            )
            return False
        return True


@dataclass
class SendGreetingAction(BaseAction):
    """Post a viewer's greeting in the chat the event came from.

    Normally the usual rules apply (once per reset interval). With ``force_send`` a
    viewer who was already greeted gets their own greeting again (or the greeting
    for everyone else when they have none).
    """

    user_id: str = ""
    username: str = ""
    force_send: bool = True  # Override normal greeting logic

    def __post_init__(self):
        self.action_type = ActionType.SEND_GREETING

    @staticmethod
    def _forced_text(manager: Any, user_id: str, username: str) -> str:
        greeting = manager.get_greeting_by_user_id(user_id)
        if greeting is not None and getattr(manager, "custom_greeting_enabled", True) and getattr(greeting, "enabled", True):
            return manager.render_greeting(greeting.greeting_text, user_id, username)
        default = manager.get_default_greeting()
        if default and getattr(manager, "default_greeting_enabled", False):
            return manager.render_greeting(default, user_id, username)
        return ""

    async def execute(
        self, trigger_data: Dict[str, Any], event_data: Dict[str, Any]
    ) -> bool:
        """Execute send greeting action"""
        try:
            from . import chatbot, chatbot_manager

            ctx = build_connector_placeholder_context(event_data, trigger_data)
            user_id = substitute_connector_placeholders(self.user_id, ctx).strip()
            username = substitute_connector_placeholders(self.username, ctx).strip()
            if not user_id or not username or has_unresolved_placeholders(user_id + username):
                report_action_problem(
                    "this event has no viewer name or ID",
                    "Use a trigger with a viewer (such as Chat message), or type the name and ID.",
                )
                return False

            manager = chatbot_manager.get_manager()
            greeting_message = await asyncio.to_thread(
                manager.process_greeting,
                user_id=user_id,
                username=username,
                current_time=trigger_data.get("triggered_at"),
            )
            forced = False
            if not greeting_message and self.force_send:
                greeting_message = self._forced_text(manager, user_id, username)
                forced = True
            if not greeting_message:
                logger.info(f"No greeting to send for user {username}")
                return True  # Not an error, just no greeting to send

            targets = [_event_platform(event_data) or "twitch"]
            success = await asyncio.to_thread(
                chatbot.send_chatbot_response_now, greeting_message, targets
            )
            if success:
                logger.info("%s greeting to %s: %s", "Force-sent" if forced else "Sent", username, greeting_message)
                return True
            logger.error("Failed to send greeting to %s", username)
            report_action_problem(
                f"the greeting couldn't be sent to {targets[0].title() if targets[0] != 'youtube' else 'YouTube'} chat",
                "Check that the chatbot account is connected for that platform.",
            )
            return False

        except Exception as e:
            logger.error(f"Error executing send greeting action: {e}", exc_info=True)
            report_action_problem(f"the greeting couldn't be sent ({type(e).__name__})", details=str(e))
            return False

    def validate_parameters(self) -> bool:
        """Validate send greeting action parameters"""
        if not self.user_id:
            logger.error("Send greeting action missing user_id")
            return False
        if not self.username:
            logger.error("Send greeting action missing username")
            return False
        return True


@dataclass
class GameHookAction(BaseAction):
    """Write to a supported game's memory (crowd control), via the game hooks service thread."""

    game_id: str = "ff7"
    operation: str = ""
    hook_arguments: Dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.action_type = ActionType.GAME_HOOK

    @classmethod
    def _substitute_hook_arguments(
        cls,
        hook_arguments: Dict[str, Any],
        trigger_data: Dict[str, Any],
        event_data: Dict[str, Any],
    ) -> Dict[str, Any]:
        ctx = build_connector_placeholder_context(event_data, trigger_data)

        out: Dict[str, Any] = {}
        for k, v in hook_arguments.items():
            if isinstance(v, str):
                out[k] = substitute_connector_placeholders(v, ctx)
            else:
                out[k] = v
        return out

    async def execute(
        self, trigger_data: Dict[str, Any], event_data: Dict[str, Any]
    ) -> bool:
        try:
            from .game_hooks_service import game_hooks_service

            if not game_hooks_service.is_game_hook_ready(self.game_id):
                logger.debug(
                    "Game hook action skipped (hook not ready): game_id=%s op=%s",
                    self.game_id,
                    self.operation,
                )
                mark_action_skipped()  # same rule as the connector-level hook check
                return False

            resolved = self._substitute_hook_arguments(
                dict(self.hook_arguments), trigger_data, event_data
            )
            cfut = game_hooks_service.enqueue_game_hook_write(
                self.game_id, self.operation, resolved
            )
            raw = await asyncio.wait_for(asyncio.wrap_future(cfut), timeout=10.0)
            if isinstance(raw, tuple) and len(raw) >= 3:
                ok, err_msg, hook_outputs = raw[0], raw[1], raw[2]
            elif isinstance(raw, tuple) and len(raw) == 2:
                ok, err_msg = raw[0], raw[1]
                hook_outputs = None
            else:
                ok, err_msg, hook_outputs = False, "invalid game hook result", None
            ar = trigger_data.get("action_results")
            ai = trigger_data.get("action_index")
            if (
                isinstance(ar, dict)
                and ai is not None
                and hook_outputs is not None
            ):
                ar[str(int(ai))] = dict(hook_outputs)
            if not ok:
                logger.warning(
                    "Game hook write failed game_id=%s op=%s err=%s",
                    self.game_id,
                    self.operation,
                    _safe_console_str(err_msg),
                )
                report_action_problem(
                    "the game didn't accept the change",
                    "Check that the game is running and the hook is attached in Settings → Game Hooks.",
                    f"{self.game_id} {self.operation}: {err_msg}",
                )
            return bool(ok)
        except asyncio.TimeoutError:
            logger.error("Game hook write timed out: %s", self.operation)
            report_action_problem(
                "the game didn't respond in time",
                "Check that the game is running and the hook is attached in Settings → Game Hooks.",
            )
            return False
        except Exception as e:
            logger.error("Game hook action error: %s", e, exc_info=True)
            report_action_problem(f"the game hook couldn't run ({type(e).__name__})", details=str(e))
            return False


@dataclass
class ObsControlAction(BaseAction):
    """Control OBS Studio via obsws-python from the OBS worker thread."""

    operation: str = ""
    obs_arguments: Dict[str, Any] = field(default_factory=dict)

    _JSON_ARGS = frozenset({"settings"})

    def __post_init__(self) -> None:
        self.action_type = ActionType.OBS_CONTROL

    @classmethod
    def _substitute_obs_arguments(
        cls,
        obs_arguments: Dict[str, Any],
        trigger_data: Dict[str, Any],
        event_data: Dict[str, Any],
    ) -> Dict[str, Any]:
        ctx = build_connector_placeholder_context(event_data, trigger_data)

        out: Dict[str, Any] = {}
        for k, v in obs_arguments.items():
            if isinstance(v, str):
                # JSON arguments (filter settings) get JSON-aware substitution, so a
                # value with quotes or line breaks keeps the JSON valid.
                sub = substitute_json_placeholders if k in cls._JSON_ARGS else substitute_connector_placeholders
                out[k] = sub(v, ctx)
            else:
                out[k] = v
        return out

    def validate_parameters(self) -> bool:
        if not str(self.operation or "").strip():
            return False
        return True

    async def execute(
        self, trigger_data: Dict[str, Any], event_data: Dict[str, Any]
    ) -> bool:
        try:
            from .obs_service import obs_service

            resolved = self._substitute_obs_arguments(
                dict(self.obs_arguments), trigger_data, event_data
            )
            if self.operation == "instant_replay":
                from . import instant_replay

                ok, msg = await asyncio.to_thread(instant_replay.trigger, str(resolved.get("mode") or "save"))
                if not ok:
                    report_action_problem("instant replay didn't play", msg)
                return ok
            cfut = obs_service.enqueue_obs_request(self.operation, resolved)
            raw = await asyncio.wait_for(asyncio.wrap_future(cfut), timeout=15.0)
            if isinstance(raw, tuple) and len(raw) >= 1:
                ok = bool(raw[0])
            else:
                ok = False
            if not ok:
                err = raw[1] if isinstance(raw, tuple) and len(raw) > 1 else ""
                logger.warning(
                    "OBS action failed op=%s err=%s",
                    self.operation,
                    err or "unknown error",
                )
                report_action_problem(
                    "OBS didn't accept the request",
                    "Check that OBS is connected (Settings → OBS) and the scene or source in this action still exists.",
                    f"{self.operation}: {err or 'unknown error'}",
                )
            return ok
        except asyncio.TimeoutError:
            logger.error("OBS action timed out: %s", self.operation)
            report_action_problem(
                "OBS didn't respond in time",
                "Check that OBS is running and connected in Settings → OBS.",
            )
            return False
        except Exception as e:
            logger.error("OBS action error: %s", e, exc_info=True)
            report_action_problem(f"the OBS request couldn't be sent ({type(e).__name__})", details=str(e))
            return False


def migrate_action_kwargs(action_type: ActionType, kwargs: Dict[str, Any]) -> Dict[str, Any]:
    """Map old stored / editor keys to the current action fields (returns a new dict).

    * add_greeting / update_greeting: the greeting's on/off switch used to be
      stored as ``enabled`` (shadowing the action's own ``enabled``). When
      ``greeting_enabled`` is absent, ``enabled`` is moved to it and the action
      itself is enabled (the old data cannot tell the two apart, and the old
      field was the greeting switch). update_greeting ``enabled: None`` becomes
      "leave unchanged".
    * execute_command: legacy ``timeout`` -> ``timeout_seconds``.
    * trigger_alert: legacy alert types are mapped (see normalize_trigger_alert_type);
      top-level ``amount`` / ``username`` / ``message`` / ``reward_id`` /
      ``reward_name`` / ``currency`` move into ``alert_data`` when it lacks them.
    """
    out = dict(kwargs)
    if action_type in (ActionType.ADD_GREETING, ActionType.UPDATE_GREETING):
        if "greeting_enabled" not in out and "enabled" in out:
            legacy = out.pop("enabled")
            if action_type == ActionType.ADD_GREETING:
                out["greeting_enabled"] = True if legacy is None else bool(legacy)
            else:
                out["greeting_enabled"] = None if legacy is None else bool(legacy)
            out["enabled"] = True
    elif action_type == ActionType.EXECUTE_COMMAND:
        if "timeout_seconds" not in out and "timeout" in out:
            out["timeout_seconds"] = out.pop("timeout")
    elif action_type == ActionType.TRIGGER_ALERT:
        if "alert_type" in out:
            out["alert_type"] = normalize_trigger_alert_type(out["alert_type"]) or out[
                "alert_type"
            ]
        alert_data = out.get("alert_data")
        if isinstance(alert_data, str):
            try:
                alert_data = json.loads(alert_data) if alert_data.strip() else {}
            except ValueError:
                alert_data = {}
        alert_data = dict(alert_data) if isinstance(alert_data, dict) else {}
        for key in ("amount", "username", "message", "reward_id", "reward_name", "currency"):
            if key in out:
                value = out.pop(key)
                alert_data.setdefault(key, value)
        out["alert_data"] = alert_data
    return out


# ---------------------------------------------------------------------------
#  Twitch channel tools (shoutout, raid, marker, title/game, ads, polls, predictions)
# ---------------------------------------------------------------------------

_TWITCH_SIGN_IN_HINT = "Check that Twitch is connected in Settings → Twitch. If it is, sign in again to grant the newest permissions."


def _render_text(text: str, trigger_data: Dict[str, Any], event_data: Dict[str, Any]) -> str:
    from .connector_placeholders import (
        build_connector_placeholder_context,
        substitute_connector_placeholders,
    )

    ctx = build_connector_placeholder_context(event_data, trigger_data)
    return str(substitute_connector_placeholders(str(text or ""), ctx) or "").strip()


def _store_outputs(trigger_data: Dict[str, Any], outputs: Dict[str, Any]) -> None:
    """Expose results as {actionN.field} to later actions of the same run."""
    results = trigger_data.get("action_results")
    index = trigger_data.get("action_index")
    if isinstance(results, dict) and index is not None:
        try:
            results[str(int(index))] = {k: v for k, v in outputs.items() if not str(k).startswith("lookup_")}
        except (TypeError, ValueError):
            pass


_LOOKUP_REASONS = {
    "not_connected": ("Twitch isn't connected", _TWITCH_SIGN_IN_HINT),
    "missing_scope": ("your Twitch sign-in doesn't allow this", "Open Settings → Twitch and click Connect to sign in again."),
    "no_target": ("no channel was named", "Fill in the channel, for example {username}."),
    "not_found": ("Twitch has no channel or category by that name", "Check the spelling, or use a variable such as {username}."),
    "no_text": ("the text came out empty", "Fill in the text, or check the variables it uses."),
}


# Fields that name the event's viewer, and where that viewer's Twitch ID is.
_VIEWER_TOKENS = {"{username}", "{user_name}", "{display_name}", "{user_login}", "@{username}"}


def _event_twitch_user_id(template: str, event_data: Dict[str, Any]) -> str:
    """The event viewer's Twitch ID when *template* just names that viewer (``{username}``).

    Display names can differ from logins (e.g. CJK names), so the ID is the reliable way
    to find the account. Empty for other text or non-Twitch events.
    """
    if str(template or "").strip() not in _VIEWER_TOKENS:
        return ""
    if _event_platform(event_data) not in ("twitch", ""):
        return ""
    for key in ("user_id", "from_user_id", "from_broadcaster_user_id"):
        value = str(event_data.get(key) or "").strip()
        if value.isdigit():
            return value
    return ""


class _TwitchLookupAction(BaseAction):
    """Runs one curated chatbot lookup (Helix call) with text from this action."""

    lookup_id = ""
    what = "Twitch request"

    def _lookup_config(self, text: str) -> Dict[str, Any]:
        # text_rendered: placeholders are already filled in here; the lookup must not
        # render it again (that would expand {global.*} typed by a viewer).
        return {"text": text, "text_rendered": True}

    def _text(self) -> str:
        return ""

    def _target_config(self, text: str) -> Dict[str, Any]:
        return {"target": {"from": "text", "text": text, "rendered": True}}

    def _check(self, out: Dict[str, Any]) -> Optional[str]:
        """Extra failure check on a lookup that reported ok (returns a reason)."""
        return None

    async def execute(self, trigger_data: Dict[str, Any], event_data: Dict[str, Any]) -> bool:
        try:
            from . import chatbot_lookups

            text = _render_text(self._text(), trigger_data, event_data)
            if self._needs_text and not text:
                report_action_problem(f"the {self.what} needs text and it came out empty",
                                      "Fill in the field, or check the variables it uses.")
                return False
            config = self._lookup_config(text)
            user_id = _event_twitch_user_id(self._text(), event_data)
            if user_id and isinstance(config.get("target"), dict):
                config["target"]["user_id"] = user_id
            out = await chatbot_lookups.run_lookup(self.lookup_id, config, {}, kind="event")
            out = dict(out or {})
            _store_outputs(trigger_data, out)
            if not out.get("lookup_ok"):
                reason, hint = _LOOKUP_REASONS.get(out.get("lookup_reason"), ("Twitch refused it", _TWITCH_SIGN_IN_HINT))
                report_action_problem(f"The {self.what} failed: {reason}", hint, str(out.get("lookup_error") or ""))
                return False
            extra = self._check(out)
            if extra:
                report_action_problem(f"The {self.what} failed: {extra}", _TWITCH_SIGN_IN_HINT)
                return False
            return True
        except Exception as e:
            logger.error("Error executing %s action: %s", self.lookup_id, e, exc_info=True)
            report_action_problem(f"The {self.what} failed", _TWITCH_SIGN_IN_HINT, f"{type(e).__name__}: {e}")
            return False

    _needs_text = True


@dataclass
class TwitchShoutoutAction(_TwitchLookupAction):
    """Send a Twitch shoutout to a channel."""

    target: str = "{username}"
    lookup_id = "shoutout"
    what = "shoutout"

    def __post_init__(self):
        self.action_type = ActionType.TWITCH_SHOUTOUT

    def _text(self) -> str:
        return self.target

    def _lookup_config(self, text: str) -> Dict[str, Any]:
        return self._target_config(text)

    def _check(self, out: Dict[str, Any]) -> Optional[str]:
        if str(out.get("shoutout_sent") or "").lower() == "no":
            return ("Twitch didn't send it (you must be live, and Twitch allows one shoutout every 2 minutes "
                    "and one per channel every hour)")
        return None


@dataclass
class TwitchRaidAction(_TwitchLookupAction):
    """Start a raid to a channel."""

    target: str = ""
    lookup_id = "raid"
    what = "raid"

    def __post_init__(self):
        self.action_type = ActionType.TWITCH_RAID

    def _text(self) -> str:
        return self.target

    def _lookup_config(self, text: str) -> Dict[str, Any]:
        return self._target_config(text)


@dataclass
class TwitchStreamMarkerAction(_TwitchLookupAction):
    """Add a stream marker (for highlights) at this moment."""

    description: str = ""
    lookup_id = "stream_marker"
    what = "stream marker"
    _needs_text = False

    def __post_init__(self):
        self.action_type = ActionType.TWITCH_STREAM_MARKER

    def _text(self) -> str:
        return self.description


@dataclass
class TwitchSetTitleAction(_TwitchLookupAction):
    """Change the stream title."""

    title: str = ""
    lookup_id = "set_title"
    what = "title change"

    def __post_init__(self):
        self.action_type = ActionType.TWITCH_SET_TITLE

    def _text(self) -> str:
        return self.title


@dataclass
class TwitchSetGameAction(_TwitchLookupAction):
    """Change the stream category."""

    game: str = ""
    lookup_id = "set_game"
    what = "category change"

    def __post_init__(self):
        self.action_type = ActionType.TWITCH_SET_GAME

    def _text(self) -> str:
        return self.game


@dataclass
class PlaySoundAction(BaseAction):
    """Play a soundboard pad, or stop every soundboard sound (modules/soundboard.py)."""

    operation: str = "play"  # play | stop
    pad: str = ""  # id, or name

    def __post_init__(self):
        self.action_type = ActionType.PLAY_SOUND

    async def execute(self, trigger_data: Dict[str, Any], event_data: Dict[str, Any]) -> bool:
        from . import soundboard

        ok, message = soundboard.stop_all() if self.operation == "stop" else soundboard.play(self.pad)
        if not ok:
            report_action_problem("the sound didn't play", "Check the pad in the Soundboard window.", message)
        return ok


@dataclass
class TwitchStreamPresetAction(BaseAction):
    """Apply a saved title, category and tags (modules/stream_presets.py)."""

    preset: str = ""  # id, or name

    def __post_init__(self):
        self.action_type = ActionType.TWITCH_STREAM_PRESET

    async def execute(self, trigger_data: Dict[str, Any], event_data: Dict[str, Any]) -> bool:
        from . import chatbot_lookups as cl, stream_presets

        preset = stream_presets.store().find(self.preset)
        if preset is None:
            report_action_problem("that stream preset no longer exists", "Open the action and choose another preset.")
            return False
        try:
            out = await stream_presets.apply(preset, _render_text(preset["title"], trigger_data, event_data))
        except cl.LookupFailure as exc:
            reason, hint = _LOOKUP_REASONS.get(exc.reason, ("Twitch refused it", _TWITCH_SIGN_IN_HINT))
            report_action_problem(f"The stream preset failed: {reason}", hint, exc.message)
            return False
        _store_outputs(trigger_data, out)
        return True


@dataclass
class StreamProfileAction(BaseAction):
    """Switch to a stream profile, or back to Default (modules/stream_profiles.py)."""

    profile: str = ""  # id or name; "default" for the normal setup

    def __post_init__(self):
        self.action_type = ActionType.STREAM_PROFILE

    async def execute(self, trigger_data: Dict[str, Any], event_data: Dict[str, Any]) -> bool:
        from . import stream_profiles

        ok, message = await asyncio.to_thread(stream_profiles.switch, self.profile)
        if not ok:
            report_action_problem(message, "Check the profile in Settings > Stream Profiles.")
            return False
        _store_outputs(trigger_data, {"profile": stream_profiles.options().get(stream_profiles.active_id(), "")})
        return True


@dataclass
class TwitchSnoozeAdAction(_TwitchLookupAction):
    """Push the next scheduled ad back by 5 minutes."""

    lookup_id = "snooze_ad"
    what = "ad snooze"
    _needs_text = False

    def __post_init__(self):
        self.action_type = ActionType.TWITCH_SNOOZE_AD


def _manager_failed(what: str, message: str, hint: str) -> bool:
    report_action_problem(f"{what}: {message}" if message else what, hint)
    return False


@dataclass
class TwitchStartPollAction(BaseAction):
    """Start the chatbot poll of an overlay (Chatbot → Polls)."""

    template: str = ""

    def __post_init__(self):
        self.action_type = ActionType.TWITCH_START_POLL

    async def execute(self, trigger_data: Dict[str, Any], event_data: Dict[str, Any]) -> bool:
        try:
            from .poll_manager import get_poll_manager

            ok, message = await asyncio.to_thread(get_poll_manager().start_poll, self.template)
            if ok:
                return True
            return _manager_failed("The poll didn't start", message, "Check the poll in Chatbot → Polls.")
        except Exception as e:
            logger.error("Error starting poll from connector: %s", e, exc_info=True)
            return _manager_failed("The poll didn't start", str(e), "Check the poll in Chatbot → Polls.")


@dataclass
class TwitchEndPollAction(BaseAction):
    """End the running chatbot poll of an overlay."""

    template: str = ""

    def __post_init__(self):
        self.action_type = ActionType.TWITCH_END_POLL

    async def execute(self, trigger_data: Dict[str, Any], event_data: Dict[str, Any]) -> bool:
        try:
            from .poll_manager import get_poll_manager

            result = await asyncio.to_thread(get_poll_manager().stop_poll, self.template)
            ok, message = result if isinstance(result, tuple) else (bool(result), "")
            if ok:
                return True
            if "not" in str(message).lower() and "run" in str(message).lower():
                mark_action_skipped()  # nothing was running: nothing to do
                return False
            return _manager_failed("The poll didn't end", message, "Check the poll in Chatbot → Polls.")
        except Exception as e:
            logger.error("Error ending poll from connector: %s", e, exc_info=True)
            return _manager_failed("The poll didn't end", str(e), "Check the poll in Chatbot → Polls.")


_PREDICTION_HINT = "Check the prediction in Chatbot → Predictions."


@dataclass
class TwitchStartPredictionAction(BaseAction):
    """Start the prediction set up for an overlay (Chatbot → Predictions)."""

    template: str = ""

    def __post_init__(self):
        self.action_type = ActionType.TWITCH_START_PREDICTION

    async def execute(self, trigger_data: Dict[str, Any], event_data: Dict[str, Any]) -> bool:
        try:
            from .prediction_manager import get_prediction_manager

            ok, message = await asyncio.to_thread(get_prediction_manager().start_prediction, self.template)
            return True if ok else _manager_failed("The prediction didn't start", message, _PREDICTION_HINT)
        except Exception as e:
            logger.error("Error starting prediction from connector: %s", e, exc_info=True)
            return _manager_failed("The prediction didn't start", str(e), _PREDICTION_HINT)


@dataclass
class TwitchLockPredictionAction(BaseAction):
    """Stop taking bets on the running prediction."""

    def __post_init__(self):
        self.action_type = ActionType.TWITCH_LOCK_PREDICTION

    async def execute(self, trigger_data: Dict[str, Any], event_data: Dict[str, Any]) -> bool:
        try:
            from .prediction_manager import get_prediction_manager

            ok, message = await asyncio.to_thread(get_prediction_manager().lock_prediction)
            return True if ok else _manager_failed("Bets weren't locked", message, _PREDICTION_HINT)
        except Exception as e:
            logger.error("Error locking prediction from connector: %s", e, exc_info=True)
            return _manager_failed("Bets weren't locked", str(e), _PREDICTION_HINT)


@dataclass
class TwitchResolvePredictionAction(BaseAction):
    """Pay out the running prediction to an outcome (name or number)."""

    outcome: str = "1"

    def __post_init__(self):
        self.action_type = ActionType.TWITCH_RESOLVE_PREDICTION

    async def execute(self, trigger_data: Dict[str, Any], event_data: Dict[str, Any]) -> bool:
        try:
            from .prediction_manager import get_prediction_manager

            outcome = _render_text(self.outcome, trigger_data, event_data)
            if not outcome:
                return _manager_failed("The prediction wasn't paid out", "no outcome was named",
                                       "Fill in the winning outcome's name or number (1 is the first).")
            ok, message = await asyncio.to_thread(get_prediction_manager().resolve_prediction, outcome)
            return True if ok else _manager_failed("The prediction wasn't paid out", message, _PREDICTION_HINT)
        except Exception as e:
            logger.error("Error resolving prediction from connector: %s", e, exc_info=True)
            return _manager_failed("The prediction wasn't paid out", str(e), _PREDICTION_HINT)


@dataclass
class TwitchCancelPredictionAction(BaseAction):
    """Cancel the running prediction and refund every bet."""

    def __post_init__(self):
        self.action_type = ActionType.TWITCH_CANCEL_PREDICTION

    async def execute(self, trigger_data: Dict[str, Any], event_data: Dict[str, Any]) -> bool:
        try:
            from .prediction_manager import get_prediction_manager

            ok, message = await asyncio.to_thread(get_prediction_manager().cancel_prediction)
            return True if ok else _manager_failed("The prediction wasn't canceled", message, _PREDICTION_HINT)
        except Exception as e:
            logger.error("Error canceling prediction from connector: %s", e, exc_info=True)
            return _manager_failed("The prediction wasn't canceled", str(e), _PREDICTION_HINT)


# ---------------------------------------------------------------------------
#  Games Tracker
# ---------------------------------------------------------------------------

_GAMES_HINT = "Check the Games Tracker tab: the game must be in your PlayStation, Steam or RetroAchievements library there."


def find_tracked_game(query: str, platform: str = "", games: Optional[List[Any]] = None) -> Optional[Any]:
    """A Games Tracker game by name (case-insensitive), ``psn:<NPWR ID>`` / ``steam:<app ID>`` /
    ``retro:<game ID>``, or, with no name, the most recently played one. ``platform`` ("psn" / "steam" / "retro") narrows the search."""
    from .game_tracker.service import find_game

    # Named games may be hidden ones (a connector can ask for anything); a blank name means the last visible game.
    return find_game(query, platform, games, include_hidden=bool(str(query or "").strip()))


def _game_outputs(game: Any, goals: Sequence[Any] = ()) -> Dict[str, Any]:
    import datetime as _dt

    from .chatbot_lookups import game_goal_variables
    from .game_tracker.models import PLATFORM_LABELS

    last = float(getattr(game, "last_played", 0) or 0)
    out = {
        "title": game.display_title,
        "platform": PLATFORM_LABELS.get(game.platform, game.platform),
        "progress": int(game.progress or 0),
        "earned": int(game.earned_total),
        "total": int(game.defined_total),
        "completed": "yes" if game.is_complete else "no",
        "last_played": _dt.datetime.fromtimestamp(last).strftime("%Y-%m-%d %H:%M") if last > 0 else "",
    }
    # goals, goals_done, goal_next, goal_1_name ... (the chat lookup's game_* names without the prefix)
    out.update({k[len("game_"):]: v for k, v in game_goal_variables(game, goals).items()})
    return out


def _tracked_game_with_goals(query: str, platform: str) -> Tuple[Optional[Any], List[Any]]:
    from .game_tracker.service import goals_of

    game = find_tracked_game(query, platform)
    return game, goals_of(game)


@dataclass
class GameLookupAction(BaseAction):
    """Look up a Games Tracker game's progress and share it with later actions as {actionN.field}."""

    game: str = ""  # name, psn:<NPWR ID>, steam:<app ID>; empty = most recently played
    platform: str = ""  # "", "psn", "steam" or "retro"

    def __post_init__(self):
        self.action_type = ActionType.GAME_LOOKUP

    async def execute(self, trigger_data: Dict[str, Any], event_data: Dict[str, Any]) -> bool:
        try:
            query = _render_text(self.game, trigger_data, event_data)
            game, goals = await asyncio.to_thread(_tracked_game_with_goals, query, self.platform)
            if game is None:
                what = f"“{query}”" if query else "a recently played game"
                report_action_problem(f"The game lookup found no match for {what}", _GAMES_HINT)
                return False
            _store_outputs(trigger_data, _game_outputs(game, goals))
            return True
        except Exception as e:
            logger.error("Error executing game lookup action: %s", e, exc_info=True)
            report_action_problem("The game lookup failed", _GAMES_HINT, f"{type(e).__name__}: {e}")
            return False


GOAL_OPERATIONS = ("add", "subtract", "set", "complete", "reset")


@dataclass
class GameGoalUpdateAction(BaseAction):
    """Change a manual Games Tracker goal (count up / down / set / done / reset) and share the result as {actionN.field}."""

    game: str = ""  # name, psn:<NPWR ID>, steam:<app ID>; empty = most recently played
    platform: str = ""  # "", "psn", "steam" or "retro"
    goal: str = ""  # goal name or ID; empty = the game's first open manual goal
    operation: str = "add"
    amount: str = "1"  # may hold placeholders

    def __post_init__(self):
        self.action_type = ActionType.GAME_GOAL_UPDATE
        if self.operation not in GOAL_OPERATIONS:
            self.operation = "add"

    async def execute(self, trigger_data: Dict[str, Any], event_data: Dict[str, Any]) -> bool:
        from .game_tracker.goals import goal_public, goals_summary
        from .game_tracker.service import get_service

        try:
            query = _render_text(self.game, trigger_data, event_data)
            goal_ref = _render_text(self.goal, trigger_data, event_data)
            raw_amount = _render_text(str(self.amount if self.amount not in (None, "") else "1"), trigger_data, event_data)
            try:
                amount = int(float(str(raw_amount).strip() or 1))
            except (ValueError, OverflowError):
                report_action_problem(f"“{raw_amount}” isn't a number for the goal update", _GAMES_HINT)
                return False
            svc = get_service()
            goal, game, error = await asyncio.to_thread(svc.adjust_goal, query, self.platform, goal_ref, self.operation, amount)
            if goal is None or game is None:
                report_action_problem(error or "The goal update found nothing to change", _GAMES_HINT)
                return False
            goals = await asyncio.to_thread(svc.goals_for, game.platform, game.game_id)
            row = goal_public(goal, game)
            summary = goals_summary(goals, game)
            _store_outputs(trigger_data, {
                "game_title": game.display_title,
                "goal_name": row["name"],
                "goal_current": row["current"],
                "goal_target": row["target"],
                "goal_progress": row["progress"],
                "goal_completed": "yes" if row["completed"] else "no",
                "goals_done": summary["goals_done"],
                "goals_total": summary["goals_total"],
            })
            return True
        except Exception as e:
            logger.error("Error executing game goal update action: %s", e, exc_info=True)
            report_action_problem("The goal update failed", _GAMES_HINT, f"{type(e).__name__}: {e}")
            return False


# ---------------------------------------------------------------------------
#  Twitch: create a clip, change a channel point reward
# ---------------------------------------------------------------------------

_HELIX = "https://api.twitch.tv/helix"


def _helix_problem(what: str, exc: Exception) -> None:
    status = getattr(exc, "status", 0)
    if status in (401, 403):
        report_action_problem(f"{what}: your Twitch sign-in doesn't allow this",
                              "Open Settings → Twitch and click Connect to sign in again.", str(exc))
    else:
        report_action_problem(f"{what}: Twitch said no", _TWITCH_SIGN_IN_HINT, str(exc))


@dataclass
class TwitchCreateClipAction(BaseAction):
    """Clip the last moments of the live stream; later actions get {actionN.clip_url}."""

    has_delay: bool = False

    def __post_init__(self):
        self.action_type = ActionType.TWITCH_CREATE_CLIP

    async def execute(self, trigger_data: Dict[str, Any], event_data: Dict[str, Any]) -> bool:
        from . import chatbot_lookups as cl

        try:
            _status, data = await cl.helix_request(
                "POST", f"{_HELIX}/clips",
                {"broadcaster_id": cl.broadcaster_id(), "has_delay": "true" if self.has_delay else "false"})
        except cl.LookupFailure:
            report_action_problem("Twitch isn't connected", _TWITCH_SIGN_IN_HINT)
            return False
        except cl.HelixError as exc:
            if getattr(exc, "status", 0) == 404:
                report_action_problem("the clip failed: you must be live", "Clips can only be made while you stream.")
                return False
            _helix_problem("The clip failed", exc)
            return False
        rows = cl._rows(data)
        clip_id = str(rows[0].get("id") or "") if rows else ""
        if not clip_id:
            report_action_problem("the clip failed: Twitch sent no clip", "Try again in a few seconds.")
            return False
        from .stream_sessions import get_stream_sessions

        get_stream_sessions().note_clip(clip_id)
        _store_outputs(trigger_data, {"clip_id": clip_id, "clip_url": f"https://clips.twitch.tv/{clip_id}",
                                      "edit_url": str(rows[0].get("edit_url") or "")})
        return True


REWARD_CHANGES = ("pause", "unpause", "toggle_pause", "enable", "disable", "toggle_enable", "cost", "title", "prompt")


@dataclass
class TwitchUpdateRewardAction(BaseAction):
    """Pause, turn on/off or edit a channel point reward (Twitch only allows rewards made through Mycelian)."""

    reward: str = ""  # title or ID
    change: str = "pause"
    value: str = ""  # new cost / title / prompt

    def __post_init__(self):
        self.action_type = ActionType.TWITCH_UPDATE_REWARD

    @staticmethod
    def find(rewards: Sequence[Dict[str, Any]], wanted: str) -> Optional[Dict[str, Any]]:
        key = wanted.strip().casefold()
        for r in rewards:
            if str(r.get("id") or "") == wanted.strip():
                return r
        for r in rewards:
            if str(r.get("title") or "").strip().casefold() == key:
                return r
        return None

    def body_for(self, reward: Dict[str, Any], value: str) -> Tuple[Optional[Dict[str, Any]], str]:
        """(PATCH body, problem)."""
        change = self.change if self.change in REWARD_CHANGES else "pause"
        if change in ("pause", "unpause"):
            return {"is_paused": change == "pause"}, ""
        if change == "toggle_pause":
            return {"is_paused": not bool(reward.get("is_paused"))}, ""
        if change in ("enable", "disable"):
            return {"is_enabled": change == "enable"}, ""
        if change == "toggle_enable":
            return {"is_enabled": not bool(reward.get("is_enabled"))}, ""
        if change == "cost":
            try:
                cost = int(float(value))
            except (ValueError, OverflowError):
                return None, f"the new cost “{value}” isn't a number"
            if cost < 1:
                return None, "the cost must be at least 1"
            return {"cost": cost}, ""
        if change == "title":
            if not value:
                return None, "the new title came out empty"
            return {"title": value[:45]}, ""
        return {"prompt": value[:200], "is_user_input_required": bool(reward.get("is_user_input_required"))}, ""

    async def execute(self, trigger_data: Dict[str, Any], event_data: Dict[str, Any]) -> bool:
        from . import chatbot_lookups as cl

        wanted = _render_text(self.reward, trigger_data, event_data)
        if not wanted:
            report_action_problem("no reward was named", "Type the reward's title, or a variable such as {reward_title}.")
            return False
        try:
            _s, data = await cl.helix_request("GET", f"{_HELIX}/channel_points/custom_rewards",
                                              {"broadcaster_id": cl.broadcaster_id(), "only_manageable_rewards": "true"})
            reward = self.find(cl._rows(data), wanted)
            if reward is None:
                report_action_problem(
                    f"Mycelian can't change the reward “{wanted}”",
                    "Twitch only lets an app change rewards that app created. Create the reward in Mycelian "
                    "(Alerts → Channel Points), or check the title.")
                return False
            body, problem = self.body_for(reward, _render_text(self.value, trigger_data, event_data))
            if body is None:
                report_action_problem(problem, "Check the value field and the variables it uses.")
                return False
            _s, data = await cl.helix_request("PATCH", f"{_HELIX}/channel_points/custom_rewards",
                                              {"broadcaster_id": cl.broadcaster_id(), "id": reward["id"]}, json_data=body)
        except cl.LookupFailure:
            report_action_problem("Twitch isn't connected", _TWITCH_SIGN_IN_HINT)
            return False
        except cl.HelixError as exc:
            _helix_problem("The reward change failed", exc)
            return False
        rows = cl._rows(data)
        new = rows[0] if rows else {**reward, **body}
        _store_outputs(trigger_data, {"reward_title": str(new.get("title") or ""), "reward_cost": str(new.get("cost") or ""),
                                      "reward_paused": "yes" if new.get("is_paused") else "no",
                                      "reward_enabled": "yes" if new.get("is_enabled") else "no"})
        return True


async def _resolve_twitch_user(name: str) -> Tuple[str, str]:
    """(user_id, display name) for a login, @login or numeric ID. Raises LookupFailure / HelixError."""
    from . import chatbot_lookups as cl

    raw = str(name or "").strip().lstrip("@")
    if not raw:
        return "", ""
    params = {"id": raw} if raw.isdigit() else {"login": raw.lower()}
    _s, data = await cl.helix_request("GET", f"{_HELIX}/users", params)
    rows = cl._rows(data)
    if not rows and raw.isdigit():  # a login made only of digits
        _s, data = await cl.helix_request("GET", f"{_HELIX}/users", {"login": raw})
        rows = cl._rows(data)
    if not rows:
        return "", raw
    return str(rows[0].get("id") or ""), str(rows[0].get("display_name") or rows[0].get("login") or raw)


def _not_a_twitch_viewer(template: str, event_data: Dict[str, Any], what: str) -> bool:
    """True (and explains why) when *template* takes the viewer from a Kick or YouTube event.

    Those names and message IDs belong to another platform; using them on Twitch would
    act on a different person (or nothing). A typed name is still allowed.
    """
    platform = _event_platform(event_data)
    if platform in ("kick", "youtube") and "{" in str(template or ""):
        name = "Kick" if platform == "kick" else "YouTube"
        report_action_problem(
            f"this event came from {name}, and this action can only {what} on Twitch",
            "Use it with Twitch triggers, or type a Twitch name instead of a variable.",
        )
        return True
    return False


@dataclass
class TwitchModerateUserAction(BaseAction):
    """Time out, ban or unban a viewer (as the broadcaster)."""

    user: str = "{username}"   # login, @login or ID; may hold placeholders
    seconds: str = "600"       # timeout only (1 s to 14 days)
    reason: str = ""

    _VERBS = {ActionType.TWITCH_TIMEOUT_USER: "time out", ActionType.TWITCH_BAN_USER: "ban",
              ActionType.TWITCH_UNBAN_USER: "unban"}

    def __post_init__(self):
        if self.action_type not in self._VERBS:
            self.action_type = ActionType.TWITCH_TIMEOUT_USER

    async def execute(self, trigger_data: Dict[str, Any], event_data: Dict[str, Any]) -> bool:
        from . import chatbot_lookups as cl

        verb = self._VERBS[self.action_type]
        if _not_a_twitch_viewer(self.user, event_data, f"{verb} them"):
            return False
        name = _render_text(self.user, trigger_data, event_data)
        if not name.strip():
            report_action_problem(f"no viewer to {verb}", "Type a name, or a variable such as {username}.")
            return False
        try:
            # {username} is often a display name; the event's user ID finds the right account.
            event_id = _event_twitch_user_id(self.user, event_data)
            user_id, shown = await _resolve_twitch_user(event_id or name)
            if not user_id:
                report_action_problem(f"couldn't find “{shown}” on Twitch to {verb}", "Check the name.")
                return False
            if user_id == cl.broadcaster_id():
                report_action_problem(f"you can't {verb} yourself", "Check the name or variable.")
                return False
            bid = cl.broadcaster_id()
            if self.action_type == ActionType.TWITCH_UNBAN_USER:
                await cl.helix_request("DELETE", f"{_HELIX}/moderation/bans",
                                       {"broadcaster_id": bid, "moderator_id": bid, "user_id": user_id})
            else:
                body: Dict[str, Any] = {"user_id": user_id}
                reason = _render_text(self.reason, trigger_data, event_data).strip()
                if reason:
                    body["reason"] = reason[:500]
                if self.action_type == ActionType.TWITCH_TIMEOUT_USER:
                    raw = _render_text(str(self.seconds or "600"), trigger_data, event_data)
                    try:
                        secs = int(float(raw))
                    except (ValueError, OverflowError):
                        report_action_problem(f"“{raw}” isn't a number of seconds", "Use 1 to 1209600 (14 days).")
                        return False
                    body["duration"] = max(1, min(1209600, secs))
                await cl.helix_request("POST", f"{_HELIX}/moderation/bans",
                                       {"broadcaster_id": bid, "moderator_id": bid}, json_data={"data": body})
        except cl.LookupFailure:
            report_action_problem("Twitch isn't connected", _TWITCH_SIGN_IN_HINT)
            return False
        except cl.HelixError as exc:
            if getattr(exc, "status", 0) == 400 and self.action_type == ActionType.TWITCH_UNBAN_USER:
                report_action_problem(f"{name} isn't banned", "Nothing to undo.")
                return False
            _helix_problem(f"The {verb} failed", exc)
            return False
        _store_outputs(trigger_data, {"target_user": shown, "target_user_id": user_id})
        return True


@dataclass
class TwitchDeleteMessageAction(BaseAction):
    """Delete one chat message (by its ID, e.g. {message_id} from a chat message trigger)."""

    message_id: str = "{message_id}"

    def __post_init__(self):
        self.action_type = ActionType.TWITCH_DELETE_MESSAGE

    async def execute(self, trigger_data: Dict[str, Any], event_data: Dict[str, Any]) -> bool:
        from . import chatbot_lookups as cl

        if _not_a_twitch_viewer(self.message_id, event_data, "delete their message"):
            return False
        msg_id = _render_text(self.message_id, trigger_data, event_data).strip()
        if not msg_id or "{" in msg_id:
            report_action_problem("no chat message to delete",
                                  "Use a Chat message trigger and {message_id}, or paste a message ID.")
            return False
        bid = cl.broadcaster_id()
        try:
            await cl.helix_request("DELETE", f"{_HELIX}/moderation/chat",
                                   {"broadcaster_id": bid, "moderator_id": bid, "message_id": msg_id})
        except cl.LookupFailure:
            report_action_problem("Twitch isn't connected", _TWITCH_SIGN_IN_HINT)
            return False
        except cl.HelixError as exc:
            if getattr(exc, "status", 0) == 404:
                report_action_problem("that message is already gone", "Twitch only deletes messages from the last 6 hours.")
                return False
            _helix_problem("Deleting the message failed", exc)
            return False
        return True


@dataclass
class SpotifyControlAction(BaseAction):
    """Play, pause, skip, change the volume of, or queue a song on Spotify (Premium)."""

    operation: str = "toggle"  # play | pause | toggle | next | previous | volume | queue
    value: str = ""  # volume percent, or a song name / Spotify link to queue

    def __post_init__(self):
        self.action_type = ActionType.SPOTIFY_CONTROL

    async def execute(self, trigger_data: Dict[str, Any], event_data: Dict[str, Any]) -> bool:
        from .spotify import spotify_control

        value = _render_text(self.value, trigger_data, event_data)
        ok, message, info = await asyncio.to_thread(spotify_control, self.operation, value)
        if not ok:
            report_action_problem(f"Spotify: {message}", "Spotify control needs Premium, Spotify open on a device, "
                                  "and a sign-in that allows control (Settings → Spotify → Connect).")
            return False
        _store_outputs(trigger_data, {k: info.get(k, "") for k in ("title", "artist", "url")} if info else {})
        return True


# ---------------------------------------------------------------------------
#  Logic: If / Pick at random / Wait until, and global variables
# ---------------------------------------------------------------------------
# Flow actions govern the actions right after them (by position in the connector's
# list): "If" runs the next N when true and the M after those when false; "Pick at
# random" runs one of the next N. Skipped slots go into trigger_data["flow"]["skip"].

LOGIC_OPERATORS = ("equal", "not_equal", "greater_than", "greater_than_or_equal", "less_than",
                   "less_than_or_equal", "contains", "not_contains", "begins_with", "ends_with", "regex_match")
MAX_BLOCK = 50
MAX_WAIT_S = 600


def _int_in(value: Any, low: int, high: int, default: int) -> int:
    try:
        return max(low, min(high, int(float(value))))
    except (TypeError, ValueError, OverflowError):
        return default


def logic_compare(left: Any, operator: str, right: Any) -> bool:
    """Compare two rendered texts the way trigger conditions do (numbers as numbers, text ignoring case)."""
    from .connector_core import ComparisonOperator, TriggerCondition

    try:
        op = ComparisonOperator(operator)
    except ValueError:
        op = ComparisonOperator.EQUAL
    return TriggerCondition(field="value", operator=op, value=right, case_sensitive=False).evaluate({"value": left})


def _flow_actions(trigger_data: Dict[str, Any]) -> Optional[Sequence[Any]]:
    """The connector's action list (1-based slots), when the runner provides it."""
    flow = trigger_data.get("flow")
    actions = flow.get("actions") if isinstance(flow, dict) else None
    return actions if isinstance(actions, (list, tuple)) else None


def _block_spans(action: Any) -> int:
    """How many slots after *action* an If / Pick at random block covers (0 for others)."""
    kind = getattr(getattr(action, "action_type", None), "value", "")
    if kind == "logic_if":
        return _int_in(getattr(action, "then_count", 1), 0, MAX_BLOCK, 1) + _int_in(
            getattr(action, "else_count", 0), 0, MAX_BLOCK, 0
        )
    if kind == "logic_random":
        return _int_in(getattr(action, "count", 2), 1, MAX_BLOCK, 2)
    return 0


def _skip_slots(trigger_data: Dict[str, Any], first: int, count: int) -> None:
    """Skip *count* slots from *first*. A skipped If / Pick at random never runs, so the
    actions in its own blocks are skipped with it (otherwise they would always run)."""
    flow = trigger_data.get("flow")
    if not isinstance(flow, dict) or count <= 0:
        return
    skip = flow.setdefault("skip", set())
    actions = _flow_actions(trigger_data)
    slot, end = first, first + count
    while slot < end:
        skip.add(slot)
        if actions is not None and 1 <= slot <= len(actions):
            action = actions[slot - 1]
            if getattr(action, "enabled", True):
                end = max(end, slot + 1 + _block_spans(action))
        slot += 1


def _slot(trigger_data: Dict[str, Any]) -> int:
    try:
        return int(trigger_data.get("action_index") or 0)
    except (TypeError, ValueError):
        return 0


def _render_check(
    left: str, operator: str, right: str, trigger_data: Dict[str, Any], event_data: Dict[str, Any]
) -> Tuple[str, str]:
    """Both sides of an If / Wait until check, rendered with one context.

    A variable this event doesn't have counts as empty (not its literal ``{name}``), and
    values placed into a "matches pattern" check are matched as plain text.
    """
    from .connector_placeholders import substitute_regex_placeholders

    ctx = build_connector_placeholder_context(event_data, trigger_data)
    left_text = substitute_connector_placeholders(str(left or ""), ctx)
    if operator == "regex_match":
        right_text = substitute_regex_placeholders(str(right or ""), ctx)
    else:
        right_text = substitute_connector_placeholders(str(right or ""), ctx)
    out = []
    for index, text in enumerate((left_text, right_text)):
        # A pattern keeps its braces ({2,3} and {2} are repeat counts).
        if not (index == 1 and operator == "regex_match") and has_unresolved_placeholders(text):
            logger.debug("Check value %r has a variable this event doesn't have; treating it as empty", text)
            text = strip_unresolved_placeholders(text)
        out.append(str(text or "").strip())
    return out[0], out[1]


@dataclass
class LogicIfAction(BaseAction):
    """If a comparison holds, run the next ``then_count`` actions; otherwise the ``else_count`` after them."""

    left: str = ""
    operator: str = "equal"
    right: str = ""
    then_count: int = 1
    else_count: int = 0

    def __post_init__(self):
        self.action_type = ActionType.LOGIC_IF

    async def execute(self, trigger_data: Dict[str, Any], event_data: Dict[str, Any]) -> bool:
        left, right = _render_check(self.left, self.operator, self.right, trigger_data, event_data)
        result = logic_compare(left, self.operator, right)
        then_n = _int_in(self.then_count, 0, MAX_BLOCK, 1)
        else_n = _int_in(self.else_count, 0, MAX_BLOCK, 0)
        here = _slot(trigger_data)
        if result:
            _skip_slots(trigger_data, here + 1 + then_n, else_n)
        else:
            _skip_slots(trigger_data, here + 1, then_n)
        _store_outputs(trigger_data, {"result": "true" if result else "false", "left": left, "right": right})
        return True


@dataclass
class LogicRandomAction(BaseAction):
    """Run one of the next ``count`` actions, picked at random (optionally weighted)."""

    count: int = 2
    weights: str = ""  # "3, 1, 1": the first is three times as likely

    def __post_init__(self):
        self.action_type = ActionType.LOGIC_RANDOM

    def pick(self, rng: Any = None, allowed: Optional[Sequence[int]] = None) -> int:
        """Index (0-based) of the action to run; *allowed* limits it to those indexes."""
        n = _int_in(self.count, 1, MAX_BLOCK, 2)
        raw = [p.strip() for p in str(self.weights or "").replace(";", ",").split(",") if p.strip()]
        weights: List[float] = []
        for i in range(n):
            try:
                value = float(raw[i]) if i < len(raw) else 1.0
                weights.append(value if value == value and 0 <= value < float("inf") else 1.0)
            except ValueError:
                weights.append(1.0)
        candidates = [i for i in range(n) if allowed is None or i in allowed]
        if not candidates:
            candidates = list(range(n))
        chosen_weights = [weights[i] for i in candidates]
        if sum(chosen_weights) <= 0:
            chosen_weights = [1.0] * len(candidates)
        return (rng or random).choices(candidates, weights=chosen_weights, k=1)[0]

    async def execute(self, trigger_data: Dict[str, Any], event_data: Dict[str, Any]) -> bool:
        n = _int_in(self.count, 1, MAX_BLOCK, 2)
        here = _slot(trigger_data)
        actions = _flow_actions(trigger_data)
        allowed = None
        if actions is not None:
            # A switched-off action can't win the draw (it would run nothing).
            allowed = [i for i in range(n) if 0 <= here + i < len(actions) and getattr(actions[here + i], "enabled", True)]
        chosen = self.pick(allowed=allowed)
        for i in range(n):
            if i != chosen:
                _skip_slots(trigger_data, here + 1 + i, 1)
        _store_outputs(trigger_data, {"picked": str(chosen + 1)})
        return True


@dataclass
class WaitUntilAction(BaseAction):
    """Pause the connector until a comparison holds (checked every half second), up to a timeout."""

    left: str = ""
    operator: str = "equal"
    right: str = ""
    timeout_seconds: float = 30
    on_timeout: str = "continue"  # continue | stop
    check_every_s: float = 0.5

    def __post_init__(self):
        self.action_type = ActionType.WAIT_UNTIL

    async def execute(self, trigger_data: Dict[str, Any], event_data: Dict[str, Any]) -> bool:
        import time as _time

        timeout = max(0.0, min(float(MAX_WAIT_S), _float_or(self.timeout_seconds, 30)))
        step = max(0.05, _float_or(self.check_every_s, 0.5))
        deadline = _time.monotonic() + timeout
        while True:
            left, right = _render_check(self.left, self.operator, self.right, trigger_data, event_data)
            if logic_compare(left, self.operator, right):
                _store_outputs(trigger_data, {"timed_out": "false", "value": left})
                return True
            if _time.monotonic() >= deadline:
                break
            await asyncio.sleep(min(step, max(0.0, deadline - _time.monotonic())) or step)
        _store_outputs(trigger_data, {"timed_out": "true", "value": left})
        if self.on_timeout == "stop":
            flow = trigger_data.get("flow")
            if isinstance(flow, dict):
                flow["stop"] = True
            mark_action_skipped()
            return False
        return True


def _variable_name(typed: Any) -> str:
    """The name of a global variable; "global.deaths" means deaths, like everywhere else."""
    from .global_variables import clean_name

    return clean_name(str(typed or "").strip().lower().removeprefix("global."))


def _keep_old_count(typed: Any, name: str) -> None:
    """Versions up to 1.14.8 stored "global.deaths" as global_deaths, where nothing could read it as
    {global.deaths}. Move that value to *name* once, so a count goes on where it was."""
    from .global_variables import get_global_variables

    if not str(typed or "").strip().lower().startswith("global."):
        return
    values = get_global_variables()
    old = values.get(f"global_{name}")
    if old is not None and values.get(name) is None and values.set(name, old) is not None:
        values.delete(f"global_{name}")


@dataclass
class SetVariableAction(BaseAction):
    """Store a global variable ({global.name})."""

    variable: str = ""
    value: str = ""

    def __post_init__(self):
        self.action_type = ActionType.SET_VARIABLE

    async def execute(self, trigger_data: Dict[str, Any], event_data: Dict[str, Any]) -> bool:
        from .global_variables import get_global_variables

        typed = _render_text(self.variable, trigger_data, event_data)
        name = _variable_name(typed)
        if not name:
            report_action_problem("the variable has no name", "Type a name such as deaths (letters, digits and _).")
            return False
        _keep_old_count(typed, name)
        stored = get_global_variables().set(name, _render_text(self.value, trigger_data, event_data))
        if stored is None:
            report_action_problem("the variable couldn't be saved", _VARIABLES_FULL_HINT)
            return False
        _store_outputs(trigger_data, {"name": name, "value": stored})
        return True


COUNTER_OPERATIONS = ("add", "subtract", "reset")
_VARIABLES_FULL_HINT = "You've reached the limit on global variables. Reuse an existing name, or remove ones you no longer need."


@dataclass
class ChangeCounterAction(BaseAction):
    """Count a global variable up or down, or reset it to 0."""

    variable: str = ""
    operation: str = "add"
    amount: str = "1"

    def __post_init__(self):
        self.action_type = ActionType.CHANGE_COUNTER

    async def execute(self, trigger_data: Dict[str, Any], event_data: Dict[str, Any]) -> bool:
        from .global_variables import get_global_variables

        typed = _render_text(self.variable, trigger_data, event_data)
        name = _variable_name(typed)
        if not name:
            report_action_problem("the counter has no name", "Type a name such as deaths (letters, digits and _).")
            return False
        op = self.operation if self.operation in COUNTER_OPERATIONS else "add"
        amount = _render_text(self.amount, trigger_data, event_data) if op != "reset" else "0"
        if op != "reset":
            amount = amount.strip() or "1"
            try:
                number = float(amount.replace(",", ""))
                if number != number or number in (float("inf"), float("-inf")):
                    raise ValueError(amount)
            except ValueError:
                report_action_problem(f"“{amount}” isn't a number to count by", "Use a number such as 1, or a variable that holds one.")
                return False
            amount = amount.replace(",", "")
        _keep_old_count(typed, name)
        value = get_global_variables().change(name, op, amount)
        if value is None:
            report_action_problem("the counter couldn't be saved", _VARIABLES_FULL_HINT)
            return False
        _store_outputs(trigger_data, {"name": name, "value": value})
        return True


@dataclass
class DeleteVariableAction(BaseAction):
    """Remove a global variable ({global.name})."""

    variable: str = ""

    def __post_init__(self):
        self.action_type = ActionType.DELETE_VARIABLE

    async def execute(self, trigger_data: Dict[str, Any], event_data: Dict[str, Any]) -> bool:
        from .global_variables import get_global_variables

        name = _variable_name(_render_text(self.variable, trigger_data, event_data))
        if not name:
            report_action_problem("the variable has no name", "Type the name of the variable to delete, such as deaths.")
            return False
        existed = get_global_variables().delete(name)
        # Deleting one that doesn't exist leaves things as wanted, so it isn't a failure.
        _store_outputs(trigger_data, {"name": name, "deleted": "yes" if existed else "no"})
        return True


# --- Connectors running or switching other connectors ------------------------------


def connector_options() -> Dict[str, str]:
    """Saved connectors (ID → name) for the editor's connector pickers."""
    try:
        from .connector_manager import get_manager

        items = get_manager().get_all_connectors()
    except Exception:
        return {}
    names: Dict[str, int] = {}
    for c in items.values():
        names[c.name] = names.get(c.name, 0) + 1
    out: Dict[str, str] = {}
    for cid, c in sorted(items.items(), key=lambda kv: str(kv[1].name).lower()):
        label = str(c.name or cid)
        if names.get(c.name, 0) > 1:
            label = f"{label} ({cid[:6]})"
        if not c.enabled:
            label += " (off)"
        out[cid] = label
    return out


def _find_connector(connector_ref: str) -> Tuple[str, Any]:
    """(connector ID, connector) for an ID or an exact name (any case); ("", None) when missing."""
    from .connector_manager import get_manager

    ref = str(connector_ref or "").strip()
    if not ref:
        return "", None
    items = get_manager().get_all_connectors()
    if ref in items:
        return ref, items[ref]
    wanted = ref.casefold()
    for cid, c in items.items():
        if str(c.name or "").casefold() == wanted:
            return cid, c
    return "", None


@dataclass
class RunConnectorAction(BaseAction):
    """Run another connector's actions with this event (its own trigger is skipped)."""

    connector: str = ""          # connector ID (or its exact name)
    check_conditions: bool = False  # only run when that connector's own conditions pass
    even_if_off: bool = False

    def __post_init__(self):
        self.action_type = ActionType.RUN_CONNECTOR

    async def execute(self, trigger_data: Dict[str, Any], event_data: Dict[str, Any]) -> bool:
        from .connector_core import (
            MAX_CHAIN_DEPTH,
            ChainedRun,
            current_chained_run,
            reset_chained_run,
            set_chained_run,
        )
        from .connector_manager import get_manager

        if not str(self.connector or "").strip():
            report_action_problem("no connector was chosen to run", "Pick the connector to run.")
            return False
        cid, target = _find_connector(self.connector)
        if target is None:
            report_action_problem("the connector to run doesn't exist any more", "Pick another connector.")
            return False
        here = str(trigger_data.get("connector_id") or "")
        if cid == here:
            report_action_problem("a connector can't run itself", "Pick a different connector.")
            return False
        parent = current_chained_run()
        depth = (parent.depth if parent else 0) + 1
        if depth > MAX_CHAIN_DEPTH:
            report_action_problem(
                f"connectors ran each other more than {MAX_CHAIN_DEPTH} times in a row",
                "Check for connectors that run each other in a loop.",
            )
            return False
        if not target.enabled and not self.even_if_off:
            report_action_problem(f"“{target.name}” is switched off",
                                  "Turn it on, or tick “Run it even when it's off”.")
            return False
        event = dict(event_data)
        event["chained_from"] = str(trigger_data.get("connector_name") or "")
        token = set_chained_run(ChainedRun(depth=depth, check_conditions=bool(self.check_conditions),
                                           from_connector_id=here))
        try:
            # Beside the queue (like a delay), so a long connector doesn't hold this one or others up.
            get_manager()._run_detached(target, event)
        except RuntimeError:
            report_action_problem("connectors aren't running", "Restart Mycelian if this keeps happening.")
            return False
        finally:
            reset_chained_run(token)
        _store_outputs(trigger_data, {"connector_name": target.name})
        return True


CONNECTOR_SWITCH_STATES = ("on", "off", "toggle")


@dataclass
class SetConnectorEnabledAction(BaseAction):
    """Turn a connector on or off (or flip it)."""

    connector: str = ""
    state: str = "off"  # on | off | toggle

    def __post_init__(self):
        self.action_type = ActionType.SET_CONNECTOR_ENABLED

    async def execute(self, trigger_data: Dict[str, Any], event_data: Dict[str, Any]) -> bool:
        from .connector_manager import get_manager

        if not str(self.connector or "").strip():
            report_action_problem("no connector was chosen", "Pick the connector to turn on or off.")
            return False
        cid, target = _find_connector(self.connector)
        if target is None:
            report_action_problem("that connector doesn't exist any more", "Pick another connector.")
            return False
        state = self.state if self.state in CONNECTOR_SWITCH_STATES else "off"
        enabled = (not target.enabled) if state == "toggle" else state == "on"
        # Saving writes the database: keep it off the connector loop.
        ok = await asyncio.to_thread(get_manager().set_connector_enabled, cid, enabled)
        if not ok:
            report_action_problem(f"couldn't turn “{target.name}” {'on' if enabled else 'off'}",
                                  "Try again from the Connectors tab.")
            return False
        _store_outputs(trigger_data, {"connector_name": target.name, "enabled": "yes" if enabled else "no"})
        return True


# --- Alerts and the chat banner ----------------------------------------------------

ALERT_CONTROL_OPS = ("pause", "resume", "toggle_pause", "skip", "clear_queue", "mute", "unmute", "toggle_mute",
                     "refresh_overlays")


@dataclass
class AlertControlAction(BaseAction):
    """Pause, resume, skip, clear or mute alerts (same as the tray menu and app hotkeys)."""

    operation: str = "pause"

    def __post_init__(self):
        self.action_type = ActionType.ALERT_CONTROL

    async def execute(self, trigger_data: Dict[str, Any], event_data: Dict[str, Any]) -> bool:
        from . import quick_actions as qa

        op = self.operation if self.operation in ALERT_CONTROL_OPS else ""
        if not op:
            report_action_problem(f"“{self.operation}” isn't an alert control", "Pick what to do with alerts.")
            return False

        def run() -> Tuple[bool, str]:
            if op in ("mute", "unmute", "toggle_mute"):
                value = (not qa.alerts_muted()) if op == "toggle_mute" else op == "mute"
                return qa._set_muted(value)
            ids = {"pause": "pause_alerts", "resume": "resume_alerts", "toggle_pause": "toggle_pause",
                   "skip": "skip_alert", "clear_queue": "clear_queue", "refresh_overlays": "refresh_overlays"}
            return qa.run(ids[op])

        try:
            ok, message = await asyncio.to_thread(run)
        except Exception as exc:
            report_action_problem("the alert control failed", "Check that Mycelian's overlay server is running.", str(exc))
            return False
        if not ok:
            if op == "skip":
                # Nothing playing: nothing to skip, which isn't worth a warning.
                mark_action_skipped()
            else:
                report_action_problem(str(message or "the alert control didn't work").rstrip(".").lower(),
                                      "Check that Mycelian's overlay server is running.")
            return False
        _store_outputs(trigger_data, {"result": message, "paused": "yes" if qa.alerts_paused() else "no",
                                      "muted": "yes" if qa.alerts_muted() else "no"})
        return True


@dataclass
class ClearBannerAction(BaseAction):
    """Take the chat overlay's banner down."""

    def __post_init__(self):
        self.action_type = ActionType.CLEAR_BANNER

    async def execute(self, trigger_data: Dict[str, Any], event_data: Dict[str, Any]) -> bool:
        from .chat_banner import emit_chat_banner

        if not await asyncio.to_thread(emit_chat_banner, action="clear", source="connector"):
            report_action_problem("the banner couldn't be cleared", "Check that Mycelian's overlay server is running.")
            return False
        return True


@dataclass
class SceneBoxAction(BaseAction):
    """Show, hide or switch one box of a Spore Studio scene, on stream right away."""

    scene: str = ""  # the scene's address
    box: str = ""    # the box's id
    operation: str = "toggle"  # show, hide or toggle

    def __post_init__(self):
        self.action_type = ActionType.SCENE_BOX

    async def execute(self, trigger_data: Dict[str, Any], event_data: Dict[str, Any]) -> bool:
        from . import web_engine
        from .spore_studio import scene_live

        engine = web_engine.web_engine_instance
        if not engine:
            report_action_problem("the box couldn't be changed", "Check that Mycelian's overlay server is running.")
            return False
        try:
            await asyncio.to_thread(scene_live.set_box, self.scene, self.box, self.operation, engine.safe_emit)
        except scene_live.SceneBoxError as exc:
            report_action_problem(str(exc), "Open this connector and choose the scene and the box again.")
            return False
        return True


# --- Chatbot features ----------------------------------------------------------------


def _viewer_key(user: str, event_data: Dict[str, Any], template: str) -> str:
    """The viewer's queue key: their user ID when the field just names the event's viewer."""
    if str(template or "").strip() in _VIEWER_TOKENS:
        uid = str(event_data.get("user_id") or "").strip()
        if uid:
            return uid.lower()
    return user.strip().lstrip("@").lower()


GIVEAWAY_OPS = ("start", "stop_entries", "draw", "announce", "clear")


@dataclass
class GiveawayControlAction(BaseAction):
    """Start a giveaway, close entries, draw winners, announce again or clear it."""

    operation: str = "draw"
    keyword: str = ""  # start only: a new entry keyword (empty keeps the saved one)

    def __post_init__(self):
        self.action_type = ActionType.GIVEAWAY_CONTROL

    async def execute(self, trigger_data: Dict[str, Any], event_data: Dict[str, Any]) -> bool:
        from .giveaway_manager import get_giveaway_manager

        gm = get_giveaway_manager()
        op = self.operation if self.operation in GIVEAWAY_OPS else ""
        if op == "start":
            keyword = _render_text(self.keyword, trigger_data, event_data).strip()
            if keyword:
                await asyncio.to_thread(gm.set_config_field, "keyword", keyword.split()[0][:50])
            ok, message = await asyncio.to_thread(gm.start_giveaway)
            if not ok:
                report_action_problem("the giveaway couldn't start", message or "Set an entry keyword in Chatbot → Giveaways.")
                return False
            _store_outputs(trigger_data, {"keyword": gm.get_status().get("keyword", "")})
            return True
        if op == "stop_entries":
            await asyncio.to_thread(gm.stop_accepting)
            _store_outputs(trigger_data, {"entries": str(gm.get_pool_size())})
            return True
        if op == "draw":
            ok, message, winners = await asyncio.to_thread(gm.draw_winners)
            if not ok:
                report_action_problem(f"no winner was drawn ({str(message or 'no entries').rstrip('.').lower()})",
                                      "Viewers enter by typing the keyword in chat while the giveaway is open.")
                return False
            _store_outputs(trigger_data, {"winner": winners[0] if winners else "", "winners": ", ".join(winners),
                                          "entries": str(gm.get_pool_size())})
            return True
        if op == "announce":
            ok, message = await asyncio.to_thread(gm.announce_last_draw)
            if not ok:
                report_action_problem(str(message or "nothing to announce").rstrip(".").lower(),
                                      "Draw winners first, and check the chatbot is connected.")
                return False
            return True
        if op == "clear":
            await asyncio.to_thread(gm.clear_giveaway)
            return True
        report_action_problem(f"“{self.operation}” isn't a giveaway action", "Pick what to do with the giveaway.")
        return False


VIEWER_QUEUE_OPS = ("next", "random", "open", "close", "toggle", "clear", "clear_playing", "add", "remove")


@dataclass
class ViewerQueueControlAction(BaseAction):
    """Pick the next viewer(s), open/close or clear the queue, or add/remove a viewer."""

    operation: str = "next"
    user: str = "{username}"  # add / remove
    note: str = ""            # add: shown next to their name

    def __post_init__(self):
        self.action_type = ActionType.VIEWER_QUEUE_CONTROL

    async def execute(self, trigger_data: Dict[str, Any], event_data: Dict[str, Any]) -> bool:
        from .viewer_queue import get_viewer_queue

        vq = get_viewer_queue()
        op = self.operation if self.operation in VIEWER_QUEUE_OPS else ""
        if not op:
            report_action_problem(f"“{self.operation}” isn't a queue action", "Pick what to do with the viewer queue.")
            return False
        if op in ("add", "remove"):
            name = _render_text(self.user, trigger_data, event_data).strip().lstrip("@")
            if not name:
                report_action_problem(f"no viewer to {op}", "Fill in the viewer, for example {username}.")
                return False
            if op == "remove":
                if not await asyncio.to_thread(vq.remove_name, name):
                    report_action_problem(f"{name} isn't in the queue", "Nothing to remove.")
                    return False
                _store_outputs(trigger_data, {"viewer": name})
                return True
            key = _viewer_key(name, event_data, self.user)
            note = _render_text(self.note, trigger_data, event_data)
            ok, why = await asyncio.to_thread(vq.join, key, name, note)
            if not ok:
                reasons = {"closed": ("the queue is closed or turned off", "Open it first (Chatbot → Queue)."),
                           "already": (f"{name} is already in the queue", "Nothing to add."),
                           "full": ("the queue is full", "Raise the size limit in Chatbot → Queue."),
                           "played": (f"{name} already played this round", "Allow rejoining in Chatbot → Queue.")}
                reason, hint = reasons.get(why, (f"{name} couldn't be added", ""))
                report_action_problem(reason, hint)
                return False
            _store_outputs(trigger_data, {"viewer": name, "position": str(vq.position_of(key))})
            return True
        result = await asyncio.to_thread(vq.control, op)
        if op in ("next", "random"):
            picked = list(result.get("picked") or [])
            if not picked:
                report_action_problem("the viewer queue is empty", "Nobody to pick yet.")
                return False
            _store_outputs(trigger_data, {"picked": ", ".join(picked), "viewer": picked[0]})
            return True
        if not result.get("ok"):
            report_action_problem("the viewer queue didn't change", str(result.get("message") or ""))
            return False
        return True


QA_OPS = ("next", "hide", "approve_next", "clear_queue", "ask")


@dataclass
class QaControlAction(BaseAction):
    """Show the next question, hide it, approve the next one, clear the queue, or add a question."""

    operation: str = "next"
    question: str = "{message_after_conditions}"  # ask only
    user: str = "{username}"                       # ask only

    def __post_init__(self):
        self.action_type = ActionType.QA_CONTROL

    async def execute(self, trigger_data: Dict[str, Any], event_data: Dict[str, Any]) -> bool:
        from .qa_queue import get_qa_queue

        q = get_qa_queue()
        op = self.operation if self.operation in QA_OPS else ""
        if op == "ask":
            text = _render_text(self.question, trigger_data, event_data)
            name = _render_text(self.user, trigger_data, event_data).lstrip("@") or "someone"
            if not text:
                report_action_problem("the question came out empty", "Fill in the question, for example {message_after_conditions}.")
                return False
            uid = str(event_data.get("user_id") or "") if str(self.user or "").strip() in _VIEWER_TOKENS else ""
            ok, _reply = await asyncio.to_thread(q.submit, name, uid, text)
            if not ok:
                report_action_problem("the question wasn't added",
                                      "The viewer may be on cooldown or have too many questions waiting (Chatbot → Q&A).")
                return False
            _store_outputs(trigger_data, {"question": text, "asker": name})
            return True
        if op == "next":
            shown = await asyncio.to_thread(q.next)
            if not shown:
                report_action_problem("there are no questions waiting", "Approve questions in Chatbot → Q&A first.")
                return False
            _store_outputs(trigger_data, {"question": str(shown.get("text") or ""), "asker": str(shown.get("username") or "")})
            return True
        if op == "approve_next":
            if not await asyncio.to_thread(q.approve_next):
                report_action_problem("there are no questions waiting for approval", "Nothing to approve.")
                return False
            return True
        if op in ("hide", "clear_queue"):
            await asyncio.to_thread(q.control, op)
            return True
        report_action_problem(f"“{self.operation}” isn't a Q&A action", "Pick what to do with Q&A.")
        return False


MINIGAME_OPS = ("start", "stop", "skip")


@dataclass
class MinigameControlAction(BaseAction):
    """Start a mini-game (trivia, marble race, bits race, Plinko), skip ahead or stop it."""

    operation: str = "start"
    game: str = "trivia"

    def __post_init__(self):
        self.action_type = ActionType.MINIGAME_CONTROL

    async def execute(self, trigger_data: Dict[str, Any], event_data: Dict[str, Any]) -> bool:
        from .minigames import GAMES, get_minigames

        mg = get_minigames()
        op = self.operation if self.operation in MINIGAME_OPS else ""
        if op == "start":
            game = str(self.game or "")
            if game not in GAMES:
                report_action_problem(f"“{game}” isn't a mini-game", "Pick a game.")
                return False
            ok, message = await asyncio.to_thread(mg.start, game)
            if not ok:
                report_action_problem("the mini-game didn't start", str(message or ""))
                return False
            _store_outputs(trigger_data, {"game": game})
            return True
        if op in ("stop", "skip"):
            if not mg.active:
                mark_action_skipped()
                return False
            await asyncio.to_thread(mg.control, op)
            return True
        report_action_problem(f"“{self.operation}” isn't a mini-game action", "Pick start, skip or stop.")
        return False


def _whole_number(text: Any, default: int) -> int:
    try:
        return int(float(str(text).replace(",", "")))
    except (TypeError, ValueError, OverflowError):
        return default


@dataclass
class SetLightsAction(BaseAction):
    """Color, flash or switch smart lights, then put them back (modules/smart_lights.py)."""

    lights: List[str] = field(default_factory=list)  # ids; empty = every light
    operation: str = "color"  # color | flash | on | off
    color: str = "#8b5cf6"  # hex, a name or "random"
    brightness: int = 100
    flashes: int = 3
    seconds: float = 10  # 0 = stays

    def __post_init__(self):
        self.action_type = ActionType.SET_LIGHTS

    async def execute(self, trigger_data: Dict[str, Any], event_data: Dict[str, Any]) -> bool:
        from . import smart_lights

        color = None
        if self.operation in ("color", "flash"):
            wanted = _render_text(self.color, trigger_data, event_data)
            color = smart_lights.parse_color(wanted)
            if color is None:
                report_action_problem(f"“{wanted[:40]}” isn't a color", "Use a name such as red, a code such as #8b5cf6, or random.")
                return False
        effect = smart_lights.Effect(self.operation, color, max(1, min(100, int(self.brightness))), int(self.flashes), float(self.seconds or 0))
        if not await asyncio.to_thread(smart_lights.get_smart_lights().run, effect, self.lights):
            report_action_problem("there is no light to set", "Add your lights in Settings > Smart Lights, then pick them in this action.")
            return False
        _store_outputs(trigger_data, {"color": "" if color is None else "#%02x%02x%02x" % color})
        return True


@dataclass
class VTubeStudioAction(BaseAction):
    """Press a hotkey, switch an expression or throw items in VTube Studio (modules/vtube_studio_service.py)."""

    operation: str = "hotkey"  # hotkey | expression | throw
    hotkey: str = ""  # id, or name
    expression: str = ""  # file, or name
    mode: str = "on"  # on | off | toggle
    seconds: float = 0  # expression: off again after this (0 = stays)
    item: str = "*"  # file name; "*" = any item
    count: str = "1"
    size: float = 25  # percent
    side: str = "random"  # random | left | right
    height: float = 25  # percent of half the screen, from the model's middle

    def __post_init__(self):
        self.action_type = ActionType.VTUBE_STUDIO

    async def execute(self, trigger_data: Dict[str, Any], event_data: Dict[str, Any]) -> bool:
        from .vtube_studio_service import VTubeStudioError, get_vtube_studio_service

        service = get_vtube_studio_service()
        try:
            if self.operation == "expression":
                on = await asyncio.to_thread(service.set_expression, self.expression, self.mode, float(self.seconds or 0))
                _store_outputs(trigger_data, {"on": "yes" if on else "no"})
            elif self.operation == "throw":
                count = _whole_number(_render_text(self.count, trigger_data, event_data), 1)
                if count < 1:
                    mark_action_skipped()
                    return False
                thrown = await asyncio.to_thread(service.throw_item, self.item or "*", count=count, size=float(self.size) / 100,
                                                 side=self.side, height=float(self.height) / 100)
                _store_outputs(trigger_data, {"thrown": thrown})
            else:
                name = await asyncio.to_thread(service.trigger_hotkey, self.hotkey)
                _store_outputs(trigger_data, {"hotkey": name})
        except VTubeStudioError as e:
            report_action_problem(str(e), "Check the connection in Settings > VTube Studio, and that the right model is loaded.")
            return False
        return True


BINGO_OPS = ("start", "tick", "untick", "end")


@dataclass
class BingoControlAction(BaseAction):
    """Start a round of stream bingo, tick or untick a square, or end the round."""

    operation: str = "tick"
    square: str = ""  # its number or its text

    def __post_init__(self):
        self.action_type = ActionType.BINGO_CONTROL

    async def execute(self, trigger_data: Dict[str, Any], event_data: Dict[str, Any]) -> bool:
        from .bingo import get_bingo

        game = get_bingo()
        if self.operation == "start":
            ok, message = await asyncio.to_thread(game.start)
            if not ok:
                report_action_problem("the bingo round didn't start", message)
            return ok
        if self.operation == "end":
            if not await asyncio.to_thread(game.end):
                mark_action_skipped()
                return False
            return True
        if self.operation in ("tick", "untick"):
            if not game.is_open and self.operation == "tick":
                mark_action_skipped()
                return False
            square = game.find_square(_render_text(self.square, trigger_data, event_data))
            if square is None:
                # A round only uses some of the squares, so a missing one is normal.
                mark_action_skipped()
                return False
            _store_outputs(trigger_data, {"square": square["text"], "number": square["n"]})
            if not await asyncio.to_thread(game.tick, square["n"], self.operation == "tick"):
                mark_action_skipped()
                return False
            return True
        report_action_problem(f"“{self.operation}” isn't a bingo action", "Pick start, tick, untick or end.")
        return False


SONG_REQUEST_OPS = ("add", "skip", "clear_queue")


@dataclass
class SongRequestControlAction(BaseAction):
    """Request a song for a viewer, skip the playing request, or clear the waiting ones."""

    operation: str = "add"
    song: str = "{message_after_conditions}"  # add only
    user: str = "{username}"                   # add only

    def __post_init__(self):
        self.action_type = ActionType.SONG_REQUEST_CONTROL

    async def execute(self, trigger_data: Dict[str, Any], event_data: Dict[str, Any]) -> bool:
        from .song_requests import get_song_requests

        sr = get_song_requests()
        op = self.operation if self.operation in SONG_REQUEST_OPS else ""
        if op == "add":
            query = _render_text(self.song, trigger_data, event_data)
            name = _render_text(self.user, trigger_data, event_data).lstrip("@") or "someone"
            if not query:
                report_action_problem("the song came out empty", "Fill in a song name or Spotify link, e.g. {message_after_conditions}.")
                return False
            uid = str(event_data.get("user_id") or "") if str(self.user or "").strip() in _VIEWER_TOKENS else ""
            # Searching Spotify is a web request: off the connector loop.
            ok, reply = await asyncio.to_thread(sr.request, name, uid, query)
            if not ok:
                report_action_problem("the song wasn't added", str(reply or "The viewer may be on cooldown (Chatbot → Song requests)."))
                return False
            latest = next((i for i in reversed(list(getattr(sr, "items", None) or []))
                           if isinstance(i, dict) and i.get("username") == name), {})
            _store_outputs(trigger_data, {"title": str(latest.get("title") or ""), "artist": str(latest.get("artist") or ""),
                                          "url": str(latest.get("url") or ""), "reply": str(reply or "")})
            return True
        if op == "skip":
            ok, message = await asyncio.to_thread(sr.skip)
            if not ok:
                report_action_problem("the song couldn't be skipped", str(message or "Check Spotify in Settings → Spotify."))
                return False
            return True
        if op == "clear_queue":
            removed = await asyncio.to_thread(sr.clear)
            _store_outputs(trigger_data, {"removed": str(removed)})
            return True
        report_action_problem(f"“{self.operation}” isn't a song request action", "Pick add, skip or clear.")
        return False


# --- More Twitch -------------------------------------------------------------------

AD_LENGTHS = (30, 60, 90, 120, 150, 180)


@dataclass
class TwitchRunAdAction(BaseAction):
    """Start an ad break now (you must be live)."""

    length: int = 60

    def __post_init__(self):
        self.action_type = ActionType.TWITCH_RUN_AD

    async def execute(self, trigger_data: Dict[str, Any], event_data: Dict[str, Any]) -> bool:
        from . import chatbot_lookups as cl

        secs = min(AD_LENGTHS, key=lambda v: abs(v - _int_in(self.length, 1, 600, 60)))
        try:
            _s, data = await cl.helix_request("POST", f"{_HELIX}/channels/commercial", None,
                                              json_data={"broadcaster_id": cl.broadcaster_id(), "length": secs})
        except cl.LookupFailure:
            report_action_problem("Twitch isn't connected", _TWITCH_SIGN_IN_HINT)
            return False
        except cl.HelixError as exc:
            if getattr(exc, "status", 0) in (400, 429):
                report_action_problem("Twitch didn't start the ad",
                                      "You must be live, and ads can't run again right after one.", str(exc))
                return False
            _helix_problem("Starting the ad failed", exc)
            return False
        rows = cl._rows(data)
        row = rows[0] if rows else {}
        _store_outputs(trigger_data, {"length": str(row.get("length") or secs),
                                      "retry_after": str(row.get("retry_after") or "")})
        return True


# Twitch chat settings: mode → (on/off field, optional number field, allowed range, unit)
CHAT_MODES: Dict[str, Tuple[str, str, int, int]] = {
    "slow": ("slow_mode", "slow_mode_wait_time", 3, 120),
    "followers": ("follower_mode", "follower_mode_duration", 0, 129600),
    "emote": ("emote_mode", "", 0, 0),
    "subscribers": ("subscriber_mode", "", 0, 0),
    "unique": ("unique_chat_mode", "", 0, 0),
}


@dataclass
class TwitchChatModeAction(BaseAction):
    """Turn slow, followers-only, emote-only, sub-only or unique-chat mode on or off."""

    mode: str = "slow"
    state: str = "on"     # on | off
    value: str = "30"     # slow: seconds between messages; followers: minutes followed

    def __post_init__(self):
        self.action_type = ActionType.TWITCH_CHAT_MODE

    async def execute(self, trigger_data: Dict[str, Any], event_data: Dict[str, Any]) -> bool:
        from . import chatbot_lookups as cl

        if self.mode not in CHAT_MODES:
            report_action_problem(f"“{self.mode}” isn't a chat mode", "Pick a chat mode.")
            return False
        flag, number_key, low, high = CHAT_MODES[self.mode]
        on = str(self.state or "on") != "off"
        body: Dict[str, Any] = {flag: on}
        if on and number_key:
            raw = _render_text(str(self.value or ""), trigger_data, event_data)
            if raw:
                try:
                    number = int(float(raw))
                except (ValueError, OverflowError):
                    unit = "seconds" if self.mode == "slow" else "minutes"
                    report_action_problem(f"“{raw}” isn't a number of {unit}", f"Use {low} to {high}.")
                    return False
                body[number_key] = max(low, min(high, number))
        bid = cl.broadcaster_id()
        try:
            await cl.helix_request("PATCH", f"{_HELIX}/chat/settings",
                                   {"broadcaster_id": bid, "moderator_id": bid}, json_data=body)
        except cl.LookupFailure:
            report_action_problem("Twitch isn't connected", _TWITCH_SIGN_IN_HINT)
            return False
        except cl.HelixError as exc:
            _helix_problem("Changing the chat mode failed", exc)
            return False
        _store_outputs(trigger_data, {"mode": self.mode, "state": "on" if on else "off"})
        return True


TWITCH_ROLES = {"vip": ("/channels/vips", "VIP"), "moderator": ("/moderation/moderators", "moderator")}


@dataclass
class TwitchSetRoleAction(BaseAction):
    """Make a viewer a VIP or moderator, or take it away."""

    role: str = "vip"       # vip | moderator
    change: str = "add"     # add | remove
    user: str = "{username}"

    def __post_init__(self):
        self.action_type = ActionType.TWITCH_SET_ROLE

    async def execute(self, trigger_data: Dict[str, Any], event_data: Dict[str, Any]) -> bool:
        from . import chatbot_lookups as cl

        if self.role not in TWITCH_ROLES:
            report_action_problem(f"“{self.role}” isn't a role", "Pick VIP or moderator.")
            return False
        path, label = TWITCH_ROLES[self.role]
        adding = self.change != "remove"
        verb = f"make them {label}" if adding else f"remove their {label}"
        if _not_a_twitch_viewer(self.user, event_data, verb):
            return False
        name = _render_text(self.user, trigger_data, event_data)
        if not name.strip():
            report_action_problem("no viewer was named", "Type a name, or a variable such as {username}.")
            return False
        try:
            event_id = _event_twitch_user_id(self.user, event_data)
            user_id, shown = await _resolve_twitch_user(event_id or name)
            if not user_id:
                report_action_problem(f"couldn't find “{shown}” on Twitch", "Check the name.")
                return False
            bid = cl.broadcaster_id()
            if user_id == bid:
                report_action_problem("that's your own channel", "Check the name or variable.")
                return False
            await cl.helix_request("POST" if adding else "DELETE", f"{_HELIX}{path}",
                                   {"broadcaster_id": bid, "user_id": user_id})
        except cl.LookupFailure:
            report_action_problem("Twitch isn't connected", _TWITCH_SIGN_IN_HINT)
            return False
        except cl.HelixError as exc:
            status = getattr(exc, "status", 0)
            if status in (401, 403):
                report_action_problem(f"your Twitch sign-in doesn't allow changing {label}s yet",
                                      "Reconnect Twitch once in Settings → Twitch to allow it.", str(exc))
                return False
            if status in (400, 422, 409):
                if adding:
                    reason = f"{shown} couldn't be made {label} (already {label}, a moderator, banned, or no free VIP slots)"
                else:
                    reason = f"{shown} isn't a {label}"
                report_action_problem(reason, "Check the viewer on Twitch.", str(exc))
                return False
            _helix_problem(f"Changing {label} failed", exc)
            return False
        _store_outputs(trigger_data, {"target_user": shown, "target_user_id": user_id})
        return True


# Factory function for creating actions
def create_action(
    action_type: ActionType, action_id: str, name: str, **kwargs
) -> BaseAction:
    """Factory function to create action instances"""
    action_classes = {
        ActionType.TEMPLATE_CONTROL: TemplateControlAction,
        ActionType.WEBSOCKET_EMIT: WebSocketEmitAction,
        ActionType.TRIGGER_ALERT: TriggerAlertAction,
        ActionType.SEND_CHAT_MESSAGE: SendChatMessageAction,
        ActionType.SEND_ANNOUNCEMENT: SendAnnouncementAction,
        ActionType.DISPLAY_BANNER: DisplayBannerAction,
        ActionType.SEND_DISCORD_MESSAGE: SendDiscordMessageAction,
        ActionType.ADD_GREETING: AddGreetingAction,
        ActionType.UPDATE_GREETING: UpdateGreetingAction,
        ActionType.SEND_GREETING: SendGreetingAction,
        ActionType.API_CALL: ApiCallAction,
        ActionType.WRITE_FILE: WriteFileAction,
        ActionType.EXECUTE_COMMAND: ExecuteCommandAction,
        ActionType.KEY_PRESS: KeyPressAction,
        ActionType.AUDIO_CONTROL: AudioControlAction,
        ActionType.GAME_HOOK: GameHookAction,
        ActionType.OBS_CONTROL: ObsControlAction,
        ActionType.TWITCH_SHOUTOUT: TwitchShoutoutAction,
        ActionType.TWITCH_RAID: TwitchRaidAction,
        ActionType.TWITCH_STREAM_MARKER: TwitchStreamMarkerAction,
        ActionType.TWITCH_SET_TITLE: TwitchSetTitleAction,
        ActionType.TWITCH_STREAM_PRESET: TwitchStreamPresetAction,
        ActionType.STREAM_PROFILE: StreamProfileAction,
        ActionType.PLAY_SOUND: PlaySoundAction,
        ActionType.TWITCH_SET_GAME: TwitchSetGameAction,
        ActionType.TWITCH_SNOOZE_AD: TwitchSnoozeAdAction,
        ActionType.TWITCH_START_POLL: TwitchStartPollAction,
        ActionType.TWITCH_END_POLL: TwitchEndPollAction,
        ActionType.TWITCH_START_PREDICTION: TwitchStartPredictionAction,
        ActionType.TWITCH_LOCK_PREDICTION: TwitchLockPredictionAction,
        ActionType.TWITCH_RESOLVE_PREDICTION: TwitchResolvePredictionAction,
        ActionType.TWITCH_CANCEL_PREDICTION: TwitchCancelPredictionAction,
        ActionType.GAME_LOOKUP: GameLookupAction,
        ActionType.GAME_GOAL_UPDATE: GameGoalUpdateAction,
        ActionType.TWITCH_CREATE_CLIP: TwitchCreateClipAction,
        ActionType.TWITCH_UPDATE_REWARD: TwitchUpdateRewardAction,
        ActionType.TWITCH_TIMEOUT_USER: TwitchModerateUserAction,
        ActionType.TWITCH_BAN_USER: TwitchModerateUserAction,
        ActionType.TWITCH_UNBAN_USER: TwitchModerateUserAction,
        ActionType.TWITCH_DELETE_MESSAGE: TwitchDeleteMessageAction,
        ActionType.SPOTIFY_CONTROL: SpotifyControlAction,
        ActionType.LOGIC_IF: LogicIfAction,
        ActionType.LOGIC_RANDOM: LogicRandomAction,
        ActionType.WAIT_UNTIL: WaitUntilAction,
        ActionType.SET_VARIABLE: SetVariableAction,
        ActionType.CHANGE_COUNTER: ChangeCounterAction,
        ActionType.DELETE_VARIABLE: DeleteVariableAction,
        ActionType.RUN_CONNECTOR: RunConnectorAction,
        ActionType.SET_CONNECTOR_ENABLED: SetConnectorEnabledAction,
        ActionType.ALERT_CONTROL: AlertControlAction,
        ActionType.CLEAR_BANNER: ClearBannerAction,
        ActionType.SCENE_BOX: SceneBoxAction,
        ActionType.GIVEAWAY_CONTROL: GiveawayControlAction,
        ActionType.VIEWER_QUEUE_CONTROL: ViewerQueueControlAction,
        ActionType.QA_CONTROL: QaControlAction,
        ActionType.MINIGAME_CONTROL: MinigameControlAction,
        ActionType.BINGO_CONTROL: BingoControlAction,
        ActionType.SET_LIGHTS: SetLightsAction,
        ActionType.VTUBE_STUDIO: VTubeStudioAction,
        ActionType.SONG_REQUEST_CONTROL: SongRequestControlAction,
        ActionType.TWITCH_RUN_AD: TwitchRunAdAction,
        ActionType.TWITCH_CHAT_MODE: TwitchChatModeAction,
        ActionType.TWITCH_SET_ROLE: TwitchSetRoleAction,
    }

    action_class = action_classes.get(action_type)
    if not action_class:
        raise ValueError(f"Unknown action type: {action_type}")

    # Remove action_type from kwargs to avoid duplicate parameter
    filtered_kwargs = {k: v for k, v in kwargs.items() if k != "action_type"}
    filtered_kwargs = migrate_action_kwargs(action_type, filtered_kwargs)

    # Only pass parameters that are defined on the action dataclass to avoid __init__ errors
    allowed_field_names = {f.name for f in fields(action_class)}
    safe_kwargs = {k: v for k, v in filtered_kwargs.items() if k in allowed_field_names}

    # Log and ignore unexpected keys to aid debugging
    unexpected_keys = set(filtered_kwargs.keys()) - allowed_field_names
    if unexpected_keys:
        logger.debug(
            f"Ignoring unexpected parameters for {action_type.value}: {sorted(unexpected_keys)}"
        )

    return action_class(
        action_id=action_id, name=name, action_type=action_type, **safe_kwargs
    )
