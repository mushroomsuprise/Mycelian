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
import subprocess
import threading
from dataclasses import dataclass, field, fields
from typing import Any, Dict, List, Optional, Sequence, Tuple, Union

from .connector_core import (
    ActionType,
    BaseAction,
    current_action_connector,
    mark_action_skipped,
    report_action_problem,
)
from .connector_placeholders import (
    build_connector_placeholder_context,
    substitute_connector_placeholders,
    substitute_connector_placeholders_mapping,
    substitute_json_placeholders,
    substitute_shell_placeholders,
)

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


def _float_or(value: Any, default: float) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _safe_console_str(value: Any) -> str:
    """Avoid UnicodeEncodeError on Windows consoles (cp1252) when logging user/chat text."""
    if value is None:
        return ""
    return str(value).encode("ascii", "replace").decode("ascii")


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

            # Prepare control data with event context
            control_data = self.control_data.copy()
            control_data.update(
                {
                    "trigger_id": trigger_data.get("trigger_id"),
                    "event_type": event_data.get("event_type"),
                    "timestamp": trigger_data.get("triggered_at"),
                }
            )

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
            alert.is_test = False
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

            alert_processor.enqueue_alert(alert)
            logger.info(f"Alert triggered: {alert.alert_type} ({alert.alert_id})")
            return True

        except Exception as e:
            logger.error(f"Error executing trigger alert action: {e}", exc_info=True)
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
            from .chatbot import dispatch_chatbot_response

            # Replace placeholders (include hooks.ff7 e.g. after Query inventory)
            ctx = build_connector_placeholder_context(event_data, trigger_data)
            message = substitute_connector_placeholders(self.message, ctx)

            success = dispatch_chatbot_response(message, self.reply_targets)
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
            return False

        except Exception as e:
            logger.error(
                f"Error executing send chat message action: {e}", exc_info=True
            )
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

            success = chatbot.send_chatbot_announcement(message, color)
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
            success = discord_service.send_to_channels(message, self.channels)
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

    def __post_init__(self):
        self.action_type = ActionType.API_CALL
        if self.headers is None:
            self.headers = {}
        if self.body is None:
            self.body = {}
        self.method = str(self.method or "GET").strip().upper() or "GET"

    async def execute(
        self, trigger_data: Dict[str, Any], event_data: Dict[str, Any]
    ) -> bool:
        """Execute API call action"""
        try:
            import aiohttp

            ctx = build_connector_placeholder_context(event_data, trigger_data)
            url = substitute_connector_placeholders(self.url, ctx)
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

            async with aiohttp.ClientSession() as session:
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
        if timeout <= 0:
            timeout = 30.0
        self.timeout_seconds = int(timeout) if float(timeout).is_integer() else timeout

    async def execute(
        self, trigger_data: Dict[str, Any], event_data: Dict[str, Any]
    ) -> bool:
        """Execute command action"""
        try:
            ctx = build_connector_placeholder_context(event_data, trigger_data)
            # Every substituted value is shell-quoted; literal text is not.
            command = substitute_shell_placeholders(self.command, ctx)
            working_dir = (
                substitute_connector_placeholders(self.working_directory, ctx)
                if self.working_directory
                else None
            )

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
            return False

    def validate_parameters(self) -> bool:
        """Validate execute command action parameters"""
        if not self.command:
            logger.error("Execute command action missing command")
            return False
        return True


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
        except Exception as e:
            logger.error(f"Error executing keyboard action: {e}", exc_info=True)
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
                return False

            if self.action_mode == "repeat":
                for i in range(self.repeat_count):
                    controller.click(button)
                    if i < self.repeat_count - 1:
                        await asyncio.sleep(self.repeat_interval)
            elif self.action_mode == "hold":
                controller.press(button)
                await asyncio.sleep(self.hold_duration)
                controller.release(button)
            elif self.action_mode == "press":
                controller.click(button)
            elif self.action_mode == "release":
                controller.release(button)

            return True
        except Exception as e:
            logger.error(f"Error executing mouse action: {e}", exc_info=True)
            return False

    async def _execute_macro(
        self, keyboard_controller, mouse_controller, event_data: Dict[str, Any]
    ) -> bool:
        """Execute macro sequence"""
        try:
            import json

            # Parse macro sequence
            macro_steps = json.loads(self.macro_sequence) if self.macro_sequence else []

            for step in macro_steps:
                step_type = step.get("type", "key")
                action = step.get("action", "press")
                target = step.get("target", "")
                delay = step.get("delay", 0.1)

                # Replace placeholders in target
                target = self._replace_placeholders(target, event_data)

                if step_type == "key":
                    await self._press_key_sequence(
                        keyboard_controller, target, action == "release"
                    )
                elif step_type == "mouse":
                    from pynput.mouse import Button

                    # Simple mouse click for macro
                    if target.lower() in ["left_click", "left"]:
                        mouse_controller.click(Button.left)
                    elif target.lower() in ["right_click", "right"]:
                        mouse_controller.click(Button.right)
                elif step_type == "delay":
                    await asyncio.sleep(float(target))

                if delay > 0:
                    await asyncio.sleep(delay)

            return True
        except Exception as e:
            logger.error(f"Error executing macro: {e}", exc_info=True)
            return False

    async def _press_key_sequence(
        self, controller, key_sequence: str, release_only: bool = False
    ):
        """Press a key sequence like 'ctrl+c' or 'alt+tab'"""
        from pynput.keyboard import Key, KeyCode  # noqa: F401

        # Parse key sequence
        keys = self._parse_key_sequence(key_sequence)

        if not release_only:
            # Press all keys
            for key in keys:
                controller.press(key)

        # Release all keys (in reverse order)
        for key in reversed(keys):
            controller.release(key)

    async def _hold_key_sequence(self, controller, key_sequence: str, duration: float):
        """Hold a key sequence for a specified duration"""
        from pynput.keyboard import Key, KeyCode  # noqa: F401

        keys = self._parse_key_sequence(key_sequence)

        # Press all keys
        for key in keys:
            controller.press(key)

        # Hold
        await asyncio.sleep(duration)

        # Release all keys
        for key in reversed(keys):
            controller.release(key)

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
            if key_name in key_map:
                keys.append(key_map[key_name])
            elif len(key_name) == 1:
                # Single character
                keys.append(KeyCode.from_char(key_name))
            else:
                # Try to handle as character anyway
                try:
                    keys.append(KeyCode.from_char(key_name))
                except (ValueError, TypeError):
                    logger.warning(f"Unknown key: {key_name}")

        return keys

    def _replace_placeholders(self, text: str, event_data: Dict[str, Any]) -> str:
        return substitute_connector_placeholders(text or "", event_data)


@dataclass
class AudioChangeEntry:
    """Entry for tracking active audio changes in the global registry"""

    original_values: Dict[str, Any]  # Baseline values before any changes
    current_values: Dict[str, Any]  # Currently applied values
    remaining_duration: float  # Time left in seconds
    restoration_task: Optional[asyncio.Task] = None
    task_id: str = ""
    last_update: float = 0.0  # Timestamp of last change

    def update_remaining_duration(self, new_duration: float):
        """Update remaining duration (add to existing if stacking)"""
        import time

        self.remaining_duration += new_duration
        self.last_update = time.time()

    def reset_duration(self, new_duration: float):
        """Reset duration (for random actions)"""
        import time

        self.remaining_duration = new_duration
        self.last_update = time.time()


@dataclass
class AudioControlAction(BaseAction):
    """Action to control system audio (volume, microphone, etc.)"""

    control_type: str = "device"  # "device", "application"
    action_mode: str = "set"  # "set", "set_random", "increase", "decrease", "mute", "unmute", "toggle_mute"
    volume_level: float = 50.0  # Volume level (0-100)
    volume_step: float = 10.0  # Step for increase/decrease operations
    target_application: str = ""  # Application name for app-specific volume control
    target_device: str = ""  # Specific audio device identifier
    device_name: str = ""  # Specific audio device name (optional)
    duration: float = 0.0  # Duration in seconds (0 = permanent change)

    # Class variable to track active restoration tasks
    _active_restoration_tasks: Dict[str, asyncio.Task] = None

    # Global registry for tracking active audio changes by source
    _audio_change_registry: Dict[str, AudioChangeEntry] = None
    _registry_lock = threading.Lock()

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
            if cls._active_restoration_tasks:
                for task_id, task in cls._active_restoration_tasks.items():
                    if not task.done():
                        task.cancel()
                        logger.info(f"Cancelled restoration task: {task_id}")
                cls._active_restoration_tasks.clear()

    @classmethod
    def cleanup_audio_change_registry(cls):
        """Clean up the audio change registry"""
        with cls._registry_lock:
            if cls._audio_change_registry:
                # Cancel any active restoration tasks in the registry
                for source_key, entry in cls._audio_change_registry.items():
                    if entry.restoration_task and not entry.restoration_task.done():
                        entry.restoration_task.cancel()
                        logger.info(f"Cancelled restoration task for {source_key}")
                cls._audio_change_registry.clear()

    def add_restoration_task(self, task_id: str, task: asyncio.Task):
        """Add a restoration task to the active tasks"""
        with AudioControlAction._registry_lock:
            if AudioControlAction._active_restoration_tasks is None:
                AudioControlAction._active_restoration_tasks = {}
            AudioControlAction._active_restoration_tasks[task_id] = task

    def remove_restoration_task(self, task_id: str):
        """Remove a restoration task from the active tasks"""
        with AudioControlAction._registry_lock:
            if AudioControlAction._active_restoration_tasks:
                AudioControlAction._active_restoration_tasks.pop(task_id, None)

    def get_audio_source_key(
        self, target_app: str, target_device: str, device_name: str
    ) -> str:
        """Generate a unique key for the audio source"""
        if self.control_type == "application":
            return f"app:{target_app}"
        else:  # device
            return f"device:{target_device or device_name or 'default'}"

    async def get_or_create_registry_entry(
        self, source_key: str, target_app: str, target_device: str, device_name: str
    ) -> AudioChangeEntry:
        """Get existing registry entry or create a new one"""
        with AudioControlAction._registry_lock:
            if source_key in AudioControlAction._audio_change_registry:
                return AudioControlAction._audio_change_registry[source_key]

        # Create new entry with baseline values (I/O outside the lock)
        original_values = {}
        success = False

        if self.control_type == "device":
            success = await self._get_current_device_values(
                target_device or device_name, original_values
            )
        elif self.control_type == "application":
            success = await self._get_current_app_values(
                target_app, original_values
            )

        if success:
            entry = AudioChangeEntry(
                original_values=original_values.copy(),
                current_values=original_values.copy(),
                remaining_duration=0.0,
            )
            with AudioControlAction._registry_lock:
                # Another task may have created the entry while we fetched baseline
                if source_key in AudioControlAction._audio_change_registry:
                    return AudioControlAction._audio_change_registry[source_key]
                AudioControlAction._audio_change_registry[source_key] = entry
                return entry
        else:
            logger.warning(f"Failed to get baseline values for {source_key}")
            return None

    def update_registry_entry(
        self,
        source_key: str,
        new_values: Dict[str, Any],
        duration: float,
        is_random: bool = False,
    ):
        """Update registry entry with new values and duration"""
        with AudioControlAction._registry_lock:
            entry = AudioControlAction._audio_change_registry.get(source_key)
            if not entry:
                return

            # Update current values
            entry.current_values.update(new_values)

            if is_random:
                # For random actions, reset the duration
                entry.reset_duration(duration)
            else:
                # For other actions, add to remaining duration
                entry.update_remaining_duration(duration)

    async def execute(
        self, trigger_data: Dict[str, Any], event_data: Dict[str, Any]
    ) -> bool:
        """Execute audio control action"""
        try:
            logger.info(
                f"Executing audio control action: {self.control_type} - {self.action_mode}"
            )

            ctx = build_connector_placeholder_context(event_data, trigger_data)
            target_app = self._replace_placeholders(self.target_application, ctx)
            target_device = self._replace_placeholders(self.target_device, ctx)
            device_name = self._replace_placeholders(self.device_name, ctx)

            # Generate source key for registry
            source_key = self.get_audio_source_key(
                target_app, target_device, device_name
            )

            # Handle random volume generation
            is_random = self.action_mode == "set_random"
            if is_random:
                import random

                self.volume_level = random.uniform(0, 100)
                logger.info(f"Random volume set to: {self.volume_level:.1f}%")

            # Handle duration-based changes with stacking
            if self.duration > 0:
                logger.info(f"Temporary audio change for {self.duration} seconds")
                return await self._execute_with_stacking(
                    target_app, target_device, device_name, source_key, is_random
                )
            else:
                # Permanent change - clear any existing duration tracking
                with AudioControlAction._registry_lock:
                    if source_key in AudioControlAction._audio_change_registry:
                        entry = AudioControlAction._audio_change_registry[source_key]
                        if entry.restoration_task and not entry.restoration_task.done():
                            entry.restoration_task.cancel()
                            logger.info(
                                f"Cancelled existing restoration task for {source_key}"
                            )
                        AudioControlAction._audio_change_registry.pop(source_key, None)

                # Apply permanent change
                if self.control_type == "device":
                    return await self._control_device(target_device or device_name)
                elif self.control_type == "application":
                    return await self._control_application_volume(target_app)
                else:
                    logger.error(f"Unknown audio control type: {self.control_type}")
                    return False

        except Exception as e:
            logger.error(f"Error executing audio control action: {e}", exc_info=True)
            return False

    async def _execute_with_stacking(
        self,
        target_app: str,
        target_device: str,
        device_name: str,
        source_key: str,
        is_random: bool,
    ) -> bool:
        """Execute audio control with duration stacking and random reset logic"""
        try:
            # Get or create registry entry
            entry = await self.get_or_create_registry_entry(
                source_key, target_app, target_device, device_name
            )
            if not entry:
                logger.error(f"Failed to create/get registry entry for {source_key}")
                return False

            # Calculate new values that would result from this action
            new_values = await self._calculate_new_values(
                target_app, target_device, device_name
            )
            if new_values is None:
                logger.error("Failed to calculate new audio values")
                return False

            # Handle random vs stacking logic
            if is_random:
                # For random actions: immediately apply new values and reset duration
                logger.info(
                    f"Random action: immediately applying new values for {source_key}"
                )

                # Cancel existing restoration task if any
                if entry.restoration_task and not entry.restoration_task.done():
                    entry.restoration_task.cancel()
                    logger.info(
                        f"Cancelled existing restoration task for random action on {source_key}"
                    )

                # Apply the new random values immediately
                success = await self._apply_calculated_values(
                    new_values, target_app, target_device, device_name
                )
                if not success:
                    logger.error("Failed to apply random audio values")
                    return False

                # Reset duration and schedule new restoration
                entry.reset_duration(self.duration)
                entry.current_values.update(new_values)

            else:
                # For non-random actions: stack duration, update values if needed
                logger.info(f"Stacking action: extending duration for {source_key}")

                # Check if we need to apply new values (if different from current)
                values_changed = self._values_differ(entry.current_values, new_values)

                if values_changed:
                    # Apply new values
                    success = await self._apply_calculated_values(
                        new_values, target_app, target_device, device_name
                    )
                    if not success:
                        logger.error("Failed to apply stacked audio values")
                        return False

                    entry.current_values.update(new_values)
                    logger.info(
                        f"Applied new values for stacked action on {source_key}"
                    )

                # Update duration (stacking logic)
                entry.update_remaining_duration(self.duration)

            # Schedule or update restoration task
            await self._schedule_restoration_task(
                entry, source_key, target_app, target_device, device_name
            )

            logger.info(
                f"Audio change applied for {source_key}, "
                f"remaining duration: {entry.remaining_duration:.1f}s"
            )
            return True

        except Exception as e:
            logger.error(f"Error executing stacking audio control: {e}", exc_info=True)
            return False

    async def _calculate_new_values(
        self, target_app: str, target_device: str, device_name: str
    ) -> Dict[str, Any]:
        """Calculate what the new values would be after applying this action"""
        try:
            # Get current values
            current_values = {}
            success = False

            if self.control_type == "device":
                success = await self._get_current_device_values(
                    target_device or device_name, current_values
                )
            elif self.control_type == "application":
                success = await self._get_current_app_values(target_app, current_values)

            if not success:
                return None

            # Calculate new values based on action mode
            new_values = current_values.copy()

            if self.action_mode == "set" or self.action_mode == "set_random":
                new_values["volume"] = self.volume_level
            elif self.action_mode == "increase":
                new_values["volume"] = min(
                    100.0, current_values.get("volume", 50) + self.volume_step
                )
            elif self.action_mode == "decrease":
                new_values["volume"] = max(
                    0.0, current_values.get("volume", 50) - self.volume_step
                )
            elif self.action_mode == "mute":
                new_values["muted"] = True
            elif self.action_mode == "unmute":
                new_values["muted"] = False
            elif self.action_mode == "toggle_mute":
                new_values["muted"] = not current_values.get("muted", False)

            return new_values

        except Exception as e:
            logger.error(f"Error calculating new values: {e}", exc_info=True)
            return None

    async def _apply_calculated_values(
        self,
        values: Dict[str, Any],
        target_app: str,
        target_device: str,
        device_name: str,
    ) -> bool:
        """Apply the calculated values to the audio system"""
        try:
            if self.control_type == "device":
                return await self._apply_device_values(
                    values, target_device or device_name
                )
            elif self.control_type == "application":
                return await self._apply_app_values(values, target_app)
            return False

        except Exception as e:
            logger.error(f"Error applying calculated values: {e}", exc_info=True)
            return False

    async def _apply_device_values(
        self, values: Dict[str, Any], device_identifier: str
    ) -> bool:
        """Apply values to a device"""
        try:
            import platform

            system = platform.system().lower()

            if system == "windows":
                return await self._apply_windows_device_values(
                    values, device_identifier
                )
            elif system == "darwin":
                return await self._apply_macos_device_values(values, device_identifier)
            elif system == "linux":
                return await self._apply_linux_device_values(values, device_identifier)
            return False

        except Exception as e:
            logger.error(f"Error applying device values: {e}", exc_info=True)
            return False

    async def _apply_app_values(self, values: Dict[str, Any], app_name: str) -> bool:
        """Apply values to an application"""
        try:
            import platform

            system = platform.system().lower()

            if system == "windows":
                return await self._apply_windows_app_values(values, app_name)
            return False

        except Exception as e:
            logger.error(f"Error applying app values: {e}", exc_info=True)
            return False

    def _values_differ(
        self, old_values: Dict[str, Any], new_values: Dict[str, Any]
    ) -> bool:
        """Check if values have changed"""
        for key in ["volume", "muted"]:
            if key in old_values and key in new_values:
                if old_values[key] != new_values[key]:
                    return True
        return False

    async def _schedule_restoration_task(
        self,
        entry: AudioChangeEntry,
        source_key: str,
        target_app: str,
        target_device: str,
        device_name: str,
    ):
        """Schedule or update the restoration task for this entry"""
        try:
            try:
                loop = asyncio.get_running_loop()
            except RuntimeError:
                logger.warning(
                    "Skipping audio restoration: no running event loop"
                )
                return
            from .connector_manager import get_connector_loop

            connector_loop = get_connector_loop()
            if connector_loop is None or loop is not connector_loop:
                logger.warning(
                    "Skipping audio restoration: not on connector loop"
                )
                return

            # Cancel existing task if any
            if entry.restoration_task and not entry.restoration_task.done():
                entry.restoration_task.cancel()

            # Create new task ID
            task_id = f"restore_{source_key}_{int(loop.time())}"
            entry.task_id = task_id

            # Schedule restoration on the connector loop
            restoration_task = loop.create_task(
                self._restore_with_stacking(
                    entry, source_key, target_app, target_device, device_name, task_id
                )
            )
            entry.restoration_task = restoration_task
            self.add_restoration_task(task_id, restoration_task)

            logger.info(
                f"Scheduled restoration task {task_id} for {source_key} in {entry.remaining_duration}s"
            )

        except Exception as e:
            logger.error(f"Error scheduling restoration task: {e}", exc_info=True)

    async def _restore_with_stacking(
        self,
        entry: AudioChangeEntry,
        source_key: str,
        target_app: str,
        target_device: str,
        device_name: str,
        task_id: str,
    ):
        """Restore audio values with proper stacking cleanup"""
        try:
            # Wait for the duration
            await asyncio.sleep(entry.remaining_duration)

            logger.info(f"Restoring original audio values for {source_key}")

            # Restore original values
            if self.control_type == "device":
                success = await self._restore_device_values(
                    entry.original_values, target_device or device_name
                )
            elif self.control_type == "application":
                success = await self._restore_app_values(
                    entry.original_values, target_app
                )

            if success:
                logger.info(f"Successfully restored audio values for {source_key}")
                # Remove from registry
                with AudioControlAction._registry_lock:
                    AudioControlAction._audio_change_registry.pop(source_key, None)
            else:
                logger.error(f"Failed to restore audio values for {source_key}")

        except asyncio.CancelledError:
            logger.info(f"Restoration task {task_id} was cancelled")
        except Exception as e:
            logger.error(
                f"Error restoring audio values for {task_id}: {e}", exc_info=True
            )
        finally:
            # Always cleanup
            self.remove_restoration_task(task_id)
            # Remove from registry if this was the last task
            with AudioControlAction._registry_lock:
                if source_key in AudioControlAction._audio_change_registry:
                    registry_entry = AudioControlAction._audio_change_registry[source_key]
                    if registry_entry.task_id == task_id:
                        AudioControlAction._audio_change_registry.pop(source_key, None)

    async def _execute_with_duration(
        self, target_app: str, target_device: str, device_name: str
    ) -> bool:
        """Execute audio control with duration and automatic restoration"""
        try:
            # Store original values before making changes
            original_values = await self._store_original_values(
                target_app, target_device, device_name
            )

            if original_values is None:
                logger.error("Failed to store original audio values")
                return False

            # Apply the change
            success = False
            if self.control_type == "device":
                success = await self._control_device(target_device or device_name)
            elif self.control_type == "application":
                success = await self._control_application_volume(target_app)

            if not success:
                logger.error("Failed to apply audio change")
                return False

            # Schedule restoration
            task_id = f"{self.action_id}_{int(asyncio.get_running_loop().time())}"
            restoration_task = asyncio.create_task(
                self._restore_audio_values_with_cleanup(
                    original_values, target_app, target_device, device_name, task_id
                )
            )
            self.add_restoration_task(task_id, restoration_task)

            logger.info(
                f"Audio change applied, will restore in {self.duration} seconds"
            )
            return True

        except Exception as e:
            logger.error(
                f"Error executing duration-based audio control: {e}", exc_info=True
            )
            return False

    async def _store_original_values(
        self, target_app: str, target_device: str, device_name: str
    ) -> Dict[str, Any]:
        """Store original audio values before making changes"""
        try:
            original_values = {}

            if self.control_type == "device":
                # Store current device volume and mute state
                if await self._get_current_device_values(
                    target_device or device_name, original_values
                ):
                    return original_values
            elif self.control_type == "application":
                # Store current application volume and mute state
                if await self._get_current_app_values(target_app, original_values):
                    return original_values

            return None

        except Exception as e:
            logger.error(f"Error storing original audio values: {e}", exc_info=True)
            return None

    async def _restore_audio_values(
        self,
        original_values: Dict[str, Any],
        target_app: str,
        target_device: str,
        device_name: str,
    ):
        """Restore audio values after duration expires"""
        try:
            await asyncio.sleep(self.duration)

            logger.info("Restoring original audio values")

            if self.control_type == "device":
                await self._restore_device_values(
                    original_values, target_device or device_name
                )
            elif self.control_type == "application":
                await self._restore_app_values(original_values, target_app)

            logger.info("Audio values restored successfully")

        except Exception as e:
            logger.error(f"Error restoring audio values: {e}", exc_info=True)

    async def _restore_audio_values_with_cleanup(
        self,
        original_values: Dict[str, Any],
        target_app: str,
        target_device: str,
        device_name: str,
        task_id: str,
    ):
        """Restore audio values with cleanup tracking"""
        try:
            await asyncio.sleep(self.duration)

            logger.info(f"Restoring original audio values for task {task_id}")

            if self.control_type == "device":
                await self._restore_device_values(
                    original_values, target_device or device_name
                )
            elif self.control_type == "application":
                await self._restore_app_values(original_values, target_app)

            logger.info(f"Audio values restored successfully for task {task_id}")

        except asyncio.CancelledError:
            logger.info(f"Restoration task {task_id} was cancelled")
        except Exception as e:
            logger.error(
                f"Error restoring audio values for task {task_id}: {e}", exc_info=True
            )
        finally:
            # Always remove the task from tracking
            self.remove_restoration_task(task_id)

    async def _get_current_device_values(
        self, device_identifier: str, values_dict: Dict[str, Any]
    ) -> bool:
        """Get current device volume and mute values"""
        try:
            import platform

            system = platform.system().lower()

            if system == "windows":
                return await self._get_windows_device_values(
                    device_identifier, values_dict
                )
            elif system == "darwin":  # macOS
                return await self._get_macos_device_values(
                    device_identifier, values_dict
                )
            elif system == "linux":
                return await self._get_linux_device_values(
                    device_identifier, values_dict
                )
            else:
                logger.warning(f"Getting device values not supported on {system}")
                return False

        except Exception as e:
            logger.error(f"Error getting current device values: {e}", exc_info=True)
            return False

    async def _get_current_app_values(
        self, app_name: str, values_dict: Dict[str, Any]
    ) -> bool:
        """Get current application volume and mute values"""
        try:
            import platform

            system = platform.system().lower()

            if system == "windows":
                return await self._get_windows_app_values(app_name, values_dict)
            else:
                logger.warning(
                    f"Application-specific audio values not supported on {system}"
                )
                return False

        except Exception as e:
            logger.error(f"Error getting current app values: {e}", exc_info=True)
            return False

    async def _restore_device_values(
        self, original_values: Dict[str, Any], device_identifier: str
    ) -> bool:
        """Restore device volume and mute values"""
        try:
            import platform

            system = platform.system().lower()

            if system == "windows":
                return await self._restore_windows_device_values(
                    original_values, device_identifier
                )
            elif system == "darwin":  # macOS
                return await self._restore_macos_device_values(
                    original_values, device_identifier
                )
            elif system == "linux":
                return await self._restore_linux_device_values(
                    original_values, device_identifier
                )
            else:
                logger.warning(f"Restoring device values not supported on {system}")
                return False

        except Exception as e:
            logger.error(f"Error restoring device values: {e}", exc_info=True)
            return False

    async def _restore_app_values(
        self, original_values: Dict[str, Any], app_name: str
    ) -> bool:
        """Restore application volume and mute values"""
        try:
            import platform

            system = platform.system().lower()

            if system == "windows":
                return await self._restore_windows_app_values(original_values, app_name)
            else:
                logger.warning(f"Restoring app values not supported on {system}")
                return False

        except Exception as e:
            logger.error(f"Error restoring app values: {e}", exc_info=True)
            return False

    async def _get_windows_device_values(
        self, device_identifier: str, values_dict: Dict[str, Any]
    ) -> bool:
        """Get current Windows device values"""
        try:
            from pycaw.pycaw import AudioUtilities, IAudioEndpointVolume
            from comtypes import CLSCTX_ALL

            devices = AudioUtilities.GetSpeakers()
            interface = devices.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None)
            volume = interface.QueryInterface(IAudioEndpointVolume)

            values_dict["volume"] = volume.GetMasterVolumeLevelScalar() * 100.0
            values_dict["muted"] = volume.GetMute()
            return True

        except Exception as e:
            logger.error(f"Error getting Windows device values: {e}")
            return False

    async def _get_macos_device_values(
        self, device_identifier: str, values_dict: Dict[str, Any]
    ) -> bool:
        """Get current macOS device values"""
        try:
            import subprocess

            # Get current volume
            get_vol_cmd = "osascript -e 'output volume of (get volume settings)'"
            result = await asyncio.to_thread(
                subprocess.run,
                get_vol_cmd, shell=True, capture_output=True, text=True
            )
            if result.returncode == 0:
                values_dict["volume"] = float(result.stdout.strip())
            else:
                values_dict["volume"] = 50.0  # fallback

            # Get current mute state
            get_mute_cmd = "osascript -e 'output muted of (get volume settings)'"
            result = await asyncio.to_thread(
                subprocess.run,
                get_mute_cmd, shell=True, capture_output=True, text=True
            )
            values_dict["muted"] = result.stdout.strip().lower() == "true"

            return True

        except Exception as e:
            logger.error(f"Error getting macOS device values: {e}")
            return False

    async def _get_linux_device_values(
        self, device_identifier: str, values_dict: Dict[str, Any]
    ) -> bool:
        """Get current Linux device values"""
        try:
            import pulsectl

            with pulsectl.Pulse("get-device-values") as pulse:
                sinks = pulse.sink_list()
                if sinks:
                    sink = sinks[0]  # Use first sink
                    values_dict["volume"] = sink.volume.value_flat * 100.0
                    values_dict["muted"] = sink.mute
                    return True

            return False

        except Exception as e:
            logger.error(f"Error getting Linux device values: {e}")
            return False

    async def _get_windows_app_values(
        self, app_name: str, values_dict: Dict[str, Any]
    ) -> bool:
        """Get current Windows application values"""
        try:
            from pycaw.pycaw import AudioUtilities, ISimpleAudioVolume

            sessions = AudioUtilities.GetAllSessions()

            for session in sessions:
                if (
                    session.Process
                    and session.Process.name().lower() == app_name.lower()
                ):
                    volume = session._ctl.QueryInterface(ISimpleAudioVolume)
                    values_dict["volume"] = volume.GetMasterVolume() * 100.0
                    values_dict["muted"] = volume.GetMute()
                    return True

            return False

        except Exception as e:
            logger.error(f"Error getting Windows app values: {e}")
            return False

    async def _restore_windows_device_values(
        self, original_values: Dict[str, Any], device_identifier: str
    ) -> bool:
        """Restore Windows device values"""
        try:
            from pycaw.pycaw import AudioUtilities, IAudioEndpointVolume
            from comtypes import CLSCTX_ALL

            devices = AudioUtilities.GetSpeakers()
            interface = devices.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None)
            volume = interface.QueryInterface(IAudioEndpointVolume)

            # Restore volume
            if "volume" in original_values:
                volume.SetMasterVolumeLevelScalar(
                    original_values["volume"] / 100.0, None
                )

            # Restore mute state
            if "muted" in original_values:
                volume.SetMute(original_values["muted"], None)

            return True

        except Exception as e:
            logger.error(f"Error restoring Windows device values: {e}")
            return False

    async def _restore_macos_device_values(
        self, original_values: Dict[str, Any], device_identifier: str
    ) -> bool:
        """Restore macOS device values"""
        try:
            import subprocess

            # Restore volume
            if "volume" in original_values:
                cmd = f"osascript -e 'set volume output volume {int(original_values['volume'])}'"
                await asyncio.to_thread(subprocess.run, cmd, shell=True, check=True)

            # Restore mute state
            if "muted" in original_values:
                mute_state = "true" if original_values["muted"] else "false"
                cmd = f"osascript -e 'set volume output muted {mute_state}'"
                await asyncio.to_thread(subprocess.run, cmd, shell=True, check=True)

            return True

        except Exception as e:
            logger.error(f"Error restoring macOS device values: {e}")
            return False

    async def _restore_linux_device_values(
        self, original_values: Dict[str, Any], device_identifier: str
    ) -> bool:
        """Restore Linux device values"""
        try:
            import pulsectl

            with pulsectl.Pulse("restore-device-values") as pulse:
                sinks = pulse.sink_list()
                if sinks:
                    sink = sinks[0]  # Use first sink

                    # Restore volume
                    if "volume" in original_values:
                        pulse.volume_set_all_chans(
                            sink, original_values["volume"] / 100.0
                        )

                    # Restore mute state
                    if "muted" in original_values:
                        pulse.mute(sink, original_values["muted"])

                    return True

            return False

        except Exception as e:
            logger.error(f"Error restoring Linux device values: {e}")
            return False

    async def _restore_windows_app_values(
        self, original_values: Dict[str, Any], app_name: str
    ) -> bool:
        """Restore Windows application values"""
        try:
            from pycaw.pycaw import AudioUtilities, ISimpleAudioVolume

            sessions = AudioUtilities.GetAllSessions()

            for session in sessions:
                if (
                    session.Process
                    and session.Process.name().lower() == app_name.lower()
                ):
                    volume = session._ctl.QueryInterface(ISimpleAudioVolume)

                    # Restore volume
                    if "volume" in original_values:
                        volume.SetMasterVolume(original_values["volume"] / 100.0, None)

                    # Restore mute state
                    if "muted" in original_values:
                        volume.SetMute(original_values["muted"], None)

                    return True

            return False

        except Exception as e:
            logger.error(f"Error restoring Windows app values: {e}")
            return False

    async def _apply_windows_device_values(
        self, values: Dict[str, Any], device_identifier: str
    ) -> bool:
        """Apply values to a Windows device"""
        try:
            from pycaw.pycaw import AudioUtilities, IAudioEndpointVolume
            from comtypes import CLSCTX_ALL

            devices = AudioUtilities.GetSpeakers()
            interface = devices.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None)
            volume = interface.QueryInterface(IAudioEndpointVolume)

            # Apply volume
            if "volume" in values:
                volume.SetMasterVolumeLevelScalar(values["volume"] / 100.0, None)

            # Apply mute state
            if "muted" in values:
                volume.SetMute(values["muted"], None)

            return True

        except Exception as e:
            logger.error(f"Error applying Windows device values: {e}")
            return False

    async def _apply_macos_device_values(
        self, values: Dict[str, Any], device_identifier: str
    ) -> bool:
        """Apply values to a macOS device"""
        try:
            import subprocess

            # Apply volume
            if "volume" in values:
                cmd = f"osascript -e 'set volume output volume {int(values['volume'])}'"
                await asyncio.to_thread(subprocess.run, cmd, shell=True, check=True)

            # Apply mute state
            if "muted" in values:
                mute_state = "true" if values["muted"] else "false"
                cmd = f"osascript -e 'set volume output muted {mute_state}'"
                await asyncio.to_thread(subprocess.run, cmd, shell=True, check=True)

            return True

        except Exception as e:
            logger.error(f"Error applying macOS device values: {e}")
            return False

    async def _apply_linux_device_values(
        self, values: Dict[str, Any], device_identifier: str
    ) -> bool:
        """Apply values to a Linux device"""
        try:
            import pulsectl

            with pulsectl.Pulse("apply-device-values") as pulse:
                sinks = pulse.sink_list()
                if sinks:
                    sink = sinks[0]  # Use first sink

                    # Apply volume
                    if "volume" in values:
                        pulse.volume_set_all_chans(sink, values["volume"] / 100.0)

                    # Apply mute state
                    if "muted" in values:
                        pulse.mute(sink, values["muted"])

                    return True

            return False

        except Exception as e:
            logger.error(f"Error applying Linux device values: {e}")
            return False

    async def _apply_windows_app_values(
        self, values: Dict[str, Any], app_name: str
    ) -> bool:
        """Apply values to a Windows application"""
        try:
            from pycaw.pycaw import AudioUtilities, ISimpleAudioVolume

            sessions = AudioUtilities.GetAllSessions()

            for session in sessions:
                if (
                    session.Process
                    and session.Process.name().lower() == app_name.lower()
                ):
                    volume = session._ctl.QueryInterface(ISimpleAudioVolume)

                    # Apply volume
                    if "volume" in values:
                        volume.SetMasterVolume(values["volume"] / 100.0, None)

                    # Apply mute state
                    if "muted" in values:
                        volume.SetMute(values["muted"], None)

                    return True

            return False

        except Exception as e:
            logger.error(f"Error applying Windows app values: {e}")
            return False

    async def _control_device(self, device_identifier: str) -> bool:
        """Control a specific audio device"""
        try:
            import platform

            system = platform.system().lower()

            if system == "windows":
                return await self._control_windows_device(device_identifier)
            elif system == "darwin":  # macOS
                return await self._control_macos_device(device_identifier)
            elif system == "linux":
                return await self._control_linux_device(device_identifier)
            else:
                logger.error(
                    f"Unsupported operating system for device control: {system}"
                )
                return False

        except Exception as e:
            logger.error(f"Error controlling device: {e}", exc_info=True)
            return False

    async def _control_windows_device(self, device_identifier: str) -> bool:
        """Control Windows audio device"""
        try:
            from pycaw.pycaw import AudioUtilities, IAudioEndpointVolume
            from comtypes import CLSCTX_ALL

            # For now, always use default device since specific device selection
            # requires more complex audio endpoint enumeration
            devices = AudioUtilities.GetSpeakers()
            interface = devices.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None)
            volume = interface.QueryInterface(IAudioEndpointVolume)

            if self.action_mode == "set":
                volume.SetMasterVolumeLevelScalar(self.volume_level / 100.0, None)
            elif self.action_mode == "set_random":
                volume.SetMasterVolumeLevelScalar(self.volume_level / 100.0, None)
            elif self.action_mode == "increase":
                current_volume = volume.GetMasterVolumeLevelScalar()
                new_volume = min(1.0, current_volume + (self.volume_step / 100.0))
                volume.SetMasterVolumeLevelScalar(new_volume, None)
            elif self.action_mode == "decrease":
                current_volume = volume.GetMasterVolumeLevelScalar()
                new_volume = max(0.0, current_volume - (self.volume_step / 100.0))
                volume.SetMasterVolumeLevelScalar(new_volume, None)
            elif self.action_mode == "mute":
                volume.SetMute(1, None)
            elif self.action_mode == "unmute":
                volume.SetMute(0, None)
            elif self.action_mode == "toggle_mute":
                current_mute = volume.GetMute()
                volume.SetMute(0 if current_mute else 1, None)

            return True

        except ImportError:
            logger.error("pycaw library not available for Windows device control")
            logger.warning(
                "Audio control may require administrator privileges on Windows"
            )
            report_action_problem(
                "audio control isn't available on this system",
                "Reinstall Mycelian; the Windows audio component (pycaw) is missing. "
                "Audio control may also need Mycelian to run as administrator.",
            )
            return False
        except Exception as e:
            error_msg = str(e).lower()
            if (
                "access" in error_msg
                or "denied" in error_msg
                or "permission" in error_msg
            ):
                logger.warning(
                    "Audio control failed - may require administrator privileges"
                )
                logger.warning(
                    "Try running the application as administrator for full audio control"
                )
                report_action_problem(
                    "Windows didn't allow the audio change",
                    "Try running Mycelian as administrator for full audio control.",
                    f"{type(e).__name__}: {e}",
                )
            else:
                logger.error(f"Error controlling Windows device: {e}", exc_info=True)
            return False

    async def _control_macos_device(self, device_identifier: str) -> bool:
        """Control macOS audio device"""
        try:
            import subprocess

            # For macOS, we'll use osascript to control audio
            # Note: macOS has limited support for device-specific control
            if self.action_mode == "set":
                cmd = (
                    f"osascript -e 'set volume output volume {int(self.volume_level)}'"
                )
                await asyncio.to_thread(subprocess.run, cmd, shell=True, check=True)
            elif self.action_mode == "set_random":
                cmd = (
                    f"osascript -e 'set volume output volume {int(self.volume_level)}'"
                )
                await asyncio.to_thread(subprocess.run, cmd, shell=True, check=True)
            elif self.action_mode == "increase":
                get_vol_cmd = "osascript -e 'output volume of (get volume settings)'"
                result = await asyncio.to_thread(
                subprocess.run,
                    get_vol_cmd, shell=True, capture_output=True, text=True
                )
                current_vol = int(result.stdout.strip())
                new_vol = min(100, current_vol + int(self.volume_step))
                cmd = f"osascript -e 'set volume output volume {new_vol}'"
                await asyncio.to_thread(subprocess.run, cmd, shell=True, check=True)
            elif self.action_mode == "decrease":
                get_vol_cmd = "osascript -e 'output volume of (get volume settings)'"
                result = await asyncio.to_thread(
                subprocess.run,
                    get_vol_cmd, shell=True, capture_output=True, text=True
                )
                current_vol = int(result.stdout.strip())
                new_vol = max(0, current_vol - int(self.volume_step))
                cmd = f"osascript -e 'set volume output volume {new_vol}'"
                await asyncio.to_thread(subprocess.run, cmd, shell=True, check=True)
            elif self.action_mode == "mute":
                cmd = "osascript -e 'set volume output muted true'"
                await asyncio.to_thread(subprocess.run, cmd, shell=True, check=True)
            elif self.action_mode == "unmute":
                cmd = "osascript -e 'set volume output muted false'"
                await asyncio.to_thread(subprocess.run, cmd, shell=True, check=True)
            elif self.action_mode == "toggle_mute":
                get_mute_cmd = "osascript -e 'output muted of (get volume settings)'"
                result = await asyncio.to_thread(
                subprocess.run,
                    get_mute_cmd, shell=True, capture_output=True, text=True
                )
                is_muted = result.stdout.strip().lower() == "true"
                cmd = f"osascript -e 'set volume output muted {not is_muted}'"
                await asyncio.to_thread(subprocess.run, cmd, shell=True, check=True)

            return True

        except Exception as e:
            error_msg = str(e).lower()
            if "permission" in error_msg or "denied" in error_msg:
                logger.warning(
                    "Audio control failed - microphone permissions may be required"
                )
                logger.warning(
                    "Check System Preferences > Security & Privacy > Microphone"
                )
                report_action_problem(
                    "macOS didn't allow the audio change",
                    "Allow Mycelian in System Settings → Privacy & Security → Microphone, then try again.",
                    f"{type(e).__name__}: {e}",
                )
            else:
                logger.error(f"Error controlling macOS device: {e}", exc_info=True)
            return False

    async def _control_linux_device(self, device_identifier: str) -> bool:
        """Control Linux audio device"""
        try:
            import pulsectl

            with pulsectl.Pulse("mycelian-device-control") as pulse:
                # Parse device identifier
                if device_identifier and device_identifier.startswith("sink:"):
                    try:
                        sink_index = int(device_identifier.split(":")[1])
                        sink = pulse.sink_list()[sink_index]
                    except (IndexError, ValueError):
                        # Default to first sink
                        sinks = pulse.sink_list()
                        sink = sinks[0] if sinks else None
                elif device_identifier and device_identifier.startswith("source:"):
                    try:
                        source_index = int(device_identifier.split(":")[1])
                        source = pulse.source_list()[source_index]
                        sink = source  # For input devices, we still control volume
                    except (IndexError, ValueError):
                        # Default to first sink
                        sinks = pulse.sink_list()
                        sink = sinks[0] if sinks else None
                else:
                    # Default to first sink
                    sinks = pulse.sink_list()
                    sink = sinks[0] if sinks else None

                if not sink:
                    logger.error("No audio device found")
                    return False

                if self.action_mode == "set":
                    pulse.volume_set_all_chans(sink, self.volume_level / 100.0)
                elif self.action_mode == "set_random":
                    pulse.volume_set_all_chans(sink, self.volume_level / 100.0)
                elif self.action_mode == "increase":
                    current_vol = sink.volume.value_flat
                    new_vol = min(1.0, current_vol + (self.volume_step / 100.0))
                    pulse.volume_set_all_chans(sink, new_vol)
                elif self.action_mode == "decrease":
                    current_vol = sink.volume.value_flat
                    new_vol = max(0.0, current_vol - (self.volume_step / 100.0))
                    pulse.volume_set_all_chans(sink, new_vol)
                elif self.action_mode == "mute":
                    pulse.mute(sink, True)
                elif self.action_mode == "unmute":
                    pulse.mute(sink, False)
                elif self.action_mode == "toggle_mute":
                    pulse.mute(sink, not sink.mute)

            return True

        except ImportError:
            logger.error("pulsectl library not available for Linux device control")
            logger.warning("Audio control may require user to be in 'audio' group")
            report_action_problem(
                "audio control isn't available on this system",
                "Install PulseAudio/PipeWire support (pulsectl) and make sure your user is in the "
                "'audio' group: sudo usermod -a -G audio $USER, then log out and back in.",
            )
            return False
        except Exception as e:
            error_msg = str(e).lower()
            if (
                "permission" in error_msg
                or "denied" in error_msg
                or "access" in error_msg
            ):
                logger.warning("Audio control failed - user may not be in audio group")
                logger.warning("Try: sudo usermod -a -G audio $USER")
                report_action_problem(
                    "Linux didn't allow the audio change",
                    "Add your user to the 'audio' group: sudo usermod -a -G audio $USER, then log out and back in.",
                    f"{type(e).__name__}: {e}",
                )
            else:
                logger.error(f"Error controlling Linux device: {e}", exc_info=True)
            return False

    async def _control_system_volume(self) -> bool:
        """Control system volume"""
        try:
            import platform

            system = platform.system().lower()

            if system == "windows":
                return await self._control_windows_volume()
            elif system == "darwin":  # macOS
                return await self._control_macos_volume()
            elif system == "linux":
                return await self._control_linux_volume()
            else:
                logger.error(
                    f"Unsupported operating system for audio control: {system}"
                )
                return False

        except Exception as e:
            logger.error(f"Error controlling system volume: {e}", exc_info=True)
            return False

    async def _control_microphone(self) -> bool:
        """Control microphone mute/unmute"""
        try:
            import platform

            system = platform.system().lower()

            if system == "windows":
                return await self._control_windows_microphone()
            elif system == "darwin":  # macOS
                return await self._control_macos_microphone()
            elif system == "linux":
                return await self._control_linux_microphone()
            else:
                logger.error(
                    f"Unsupported operating system for microphone control: {system}"
                )
                return False

        except Exception as e:
            logger.error(f"Error controlling microphone: {e}", exc_info=True)
            return False

    async def _control_application_volume(self, app_name: str) -> bool:
        """Control application-specific volume"""
        try:
            import platform

            system = platform.system().lower()

            if system == "windows":
                return await self._control_windows_app_volume(app_name)
            else:
                logger.warning(f"Application volume control not supported on {system}")
                return False

        except Exception as e:
            logger.error(f"Error controlling application volume: {e}", exc_info=True)
            return False

    async def _control_windows_volume(self) -> bool:
        """Control Windows system volume using pycaw"""
        try:
            from pycaw.pycaw import AudioUtilities, IAudioEndpointVolume
            from comtypes import CLSCTX_ALL

            # Get default audio device
            devices = AudioUtilities.GetSpeakers()
            interface = devices.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None)
            volume = interface.QueryInterface(IAudioEndpointVolume)

            if self.action_mode == "set":
                # Set volume to specific level (0.0 to 1.0)
                volume.SetMasterVolumeLevelScalar(self.volume_level / 100.0, None)
            elif self.action_mode == "set_random":
                # Set volume to random level (0.0 to 1.0)
                volume.SetMasterVolumeLevelScalar(self.volume_level / 100.0, None)
            elif self.action_mode == "increase":
                current_volume = volume.GetMasterVolumeLevelScalar()
                new_volume = min(1.0, current_volume + (self.volume_step / 100.0))
                volume.SetMasterVolumeLevelScalar(new_volume, None)
            elif self.action_mode == "decrease":
                current_volume = volume.GetMasterVolumeLevelScalar()
                new_volume = max(0.0, current_volume - (self.volume_step / 100.0))
                volume.SetMasterVolumeLevelScalar(new_volume, None)
            elif self.action_mode == "mute":
                volume.SetMute(1, None)
            elif self.action_mode == "unmute":
                volume.SetMute(0, None)
            elif self.action_mode == "toggle_mute":
                current_mute = volume.GetMute()
                volume.SetMute(0 if current_mute else 1, None)

            return True

        except ImportError:
            logger.error("pycaw library not available for Windows audio control")
            return False
        except Exception as e:
            logger.error(f"Error controlling Windows volume: {e}", exc_info=True)
            return False

    async def _control_windows_microphone(self) -> bool:
        """Control Windows microphone using pycaw"""
        try:
            from pycaw.pycaw import AudioUtilities, IAudioEndpointVolume
            from comtypes import CLSCTX_ALL

            # Get default microphone device
            devices = AudioUtilities.GetMicrophone()
            interface = devices.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None)
            volume = interface.QueryInterface(IAudioEndpointVolume)

            if self.action_mode == "mute":
                volume.SetMute(1, None)
            elif self.action_mode == "unmute":
                volume.SetMute(0, None)
            elif self.action_mode == "toggle_mute":
                current_mute = volume.GetMute()
                volume.SetMute(0 if current_mute else 1, None)
            elif self.action_mode == "set":
                volume.SetMasterVolumeLevelScalar(self.volume_level / 100.0, None)
            elif self.action_mode == "set_random":
                volume.SetMasterVolumeLevelScalar(self.volume_level / 100.0, None)

            return True

        except ImportError:
            logger.error("pycaw library not available for Windows microphone control")
            return False
        except Exception as e:
            logger.error(f"Error controlling Windows microphone: {e}", exc_info=True)
            return False

    async def _control_windows_app_volume(self, app_name: str) -> bool:
        """Control Windows application volume using pycaw"""
        try:
            from pycaw.pycaw import AudioUtilities, ISimpleAudioVolume

            # Get all audio sessions
            sessions = AudioUtilities.GetAllSessions()

            for session in sessions:
                if (
                    session.Process
                    and session.Process.name().lower() == app_name.lower()
                ):
                    volume = session._ctl.QueryInterface(ISimpleAudioVolume)

                    if self.action_mode == "set":
                        volume.SetMasterVolume(self.volume_level / 100.0, None)
                    elif self.action_mode == "set_random":
                        volume.SetMasterVolume(self.volume_level / 100.0, None)
                    elif self.action_mode == "mute":
                        volume.SetMute(1, None)
                    elif self.action_mode == "unmute":
                        volume.SetMute(0, None)
                    elif self.action_mode == "toggle_mute":
                        current_mute = volume.GetMute()
                        volume.SetMute(0 if current_mute else 1, None)

                    return True

            logger.warning(f"Application '{app_name}' not found in audio sessions")
            return False

        except ImportError:
            logger.error(
                "pycaw library not available for Windows application volume control"
            )
            return False
        except Exception as e:
            logger.error(
                f"Error controlling Windows application volume: {e}", exc_info=True
            )
            return False

    async def _control_macos_volume(self) -> bool:
        """Control macOS system volume using osascript"""
        try:
            import subprocess

            if self.action_mode == "set":
                # Set volume (0-100)
                cmd = (
                    f"osascript -e 'set volume output volume {int(self.volume_level)}'"
                )
                await asyncio.to_thread(subprocess.run, cmd, shell=True, check=True)
            elif self.action_mode == "set_random":
                # Set random volume (0-100)
                cmd = (
                    f"osascript -e 'set volume output volume {int(self.volume_level)}'"
                )
                await asyncio.to_thread(subprocess.run, cmd, shell=True, check=True)
            elif self.action_mode == "increase":
                # Get current volume and increase
                get_vol_cmd = "osascript -e 'output volume of (get volume settings)'"
                result = await asyncio.to_thread(
                subprocess.run,
                    get_vol_cmd, shell=True, capture_output=True, text=True
                )
                current_vol = int(result.stdout.strip())
                new_vol = min(100, current_vol + int(self.volume_step))
                cmd = f"osascript -e 'set volume output volume {new_vol}'"
                await asyncio.to_thread(subprocess.run, cmd, shell=True, check=True)
            elif self.action_mode == "decrease":
                # Get current volume and decrease
                get_vol_cmd = "osascript -e 'output volume of (get volume settings)'"
                result = await asyncio.to_thread(
                subprocess.run,
                    get_vol_cmd, shell=True, capture_output=True, text=True
                )
                current_vol = int(result.stdout.strip())
                new_vol = max(0, current_vol - int(self.volume_step))
                cmd = f"osascript -e 'set volume output volume {new_vol}'"
                await asyncio.to_thread(subprocess.run, cmd, shell=True, check=True)
            elif self.action_mode == "mute":
                cmd = "osascript -e 'set volume output muted true'"
                await asyncio.to_thread(subprocess.run, cmd, shell=True, check=True)
            elif self.action_mode == "unmute":
                cmd = "osascript -e 'set volume output muted false'"
                await asyncio.to_thread(subprocess.run, cmd, shell=True, check=True)
            elif self.action_mode == "toggle_mute":
                # Get current mute state and toggle
                get_mute_cmd = "osascript -e 'output muted of (get volume settings)'"
                result = await asyncio.to_thread(
                subprocess.run,
                    get_mute_cmd, shell=True, capture_output=True, text=True
                )
                is_muted = result.stdout.strip().lower() == "true"
                cmd = f"osascript -e 'set volume output muted {not is_muted}'"
                await asyncio.to_thread(subprocess.run, cmd, shell=True, check=True)

            return True

        except Exception as e:
            logger.error(f"Error controlling macOS volume: {e}", exc_info=True)
            return False

    async def _control_macos_microphone(self) -> bool:
        """Control macOS microphone using osascript"""
        try:
            import subprocess

            if self.action_mode in ["mute", "unmute", "toggle_mute"]:
                if self.action_mode == "mute":
                    cmd = "osascript -e 'set volume input volume 0'"
                elif self.action_mode == "unmute":
                    cmd = "osascript -e 'set volume input volume 50'"  # Set to 50% when unmuting
                elif self.action_mode == "toggle_mute":
                    # Get current input volume to determine if muted
                    get_vol_cmd = "osascript -e 'input volume of (get volume settings)'"
                    result = await asyncio.to_thread(
                subprocess.run,
                        get_vol_cmd, shell=True, capture_output=True, text=True
                    )
                    current_vol = int(result.stdout.strip())
                    if current_vol == 0:
                        cmd = "osascript -e 'set volume input volume 50'"  # Unmute
                    else:
                        cmd = "osascript -e 'set volume input volume 0'"  # Mute

                await asyncio.to_thread(subprocess.run, cmd, shell=True, check=True)
            elif self.action_mode == "set":
                cmd = f"osascript -e 'set volume input volume {int(self.volume_level)}'"
                await asyncio.to_thread(subprocess.run, cmd, shell=True, check=True)
            elif self.action_mode == "set_random":
                cmd = f"osascript -e 'set volume input volume {int(self.volume_level)}'"
                await asyncio.to_thread(subprocess.run, cmd, shell=True, check=True)

            return True

        except Exception as e:
            logger.error(f"Error controlling macOS microphone: {e}", exc_info=True)
            return False

    async def _control_linux_volume(self) -> bool:
        """Control Linux system volume using pulsectl"""
        try:
            import pulsectl

            with pulsectl.Pulse("mycelian-audio-control") as pulse:
                # Get default sink (speakers)
                sinks = pulse.sink_list()
                if not sinks:
                    logger.error("No audio sinks found")
                    return False

                default_sink = sinks[0]  # Use first sink as default

                if self.action_mode == "set":
                    # Set volume (0.0 to 1.0)
                    pulse.volume_set_all_chans(default_sink, self.volume_level / 100.0)
                elif self.action_mode == "set_random":
                    # Set random volume (0.0 to 1.0)
                    pulse.volume_set_all_chans(default_sink, self.volume_level / 100.0)
                elif self.action_mode == "increase":
                    current_vol = default_sink.volume.value_flat
                    new_vol = min(1.0, current_vol + (self.volume_step / 100.0))
                    pulse.volume_set_all_chans(default_sink, new_vol)
                elif self.action_mode == "decrease":
                    current_vol = default_sink.volume.value_flat
                    new_vol = max(0.0, current_vol - (self.volume_step / 100.0))
                    pulse.volume_set_all_chans(default_sink, new_vol)
                elif self.action_mode == "mute":
                    pulse.mute(default_sink, True)
                elif self.action_mode == "unmute":
                    pulse.mute(default_sink, False)
                elif self.action_mode == "toggle_mute":
                    pulse.mute(default_sink, not default_sink.mute)

            return True

        except ImportError:
            logger.error("pulsectl library not available for Linux audio control")
            return False
        except Exception as e:
            logger.error(f"Error controlling Linux volume: {e}", exc_info=True)
            return False

    async def _control_linux_microphone(self) -> bool:
        """Control Linux microphone using pulsectl"""
        try:
            import pulsectl

            with pulsectl.Pulse("mycelian-mic-control") as pulse:
                # Get default source (microphone)
                sources = pulse.source_list()
                if not sources:
                    logger.error("No audio sources found")
                    return False

                # Find the first non-monitor source (actual microphone)
                mic_source = None
                for source in sources:
                    if not source.name.endswith(".monitor"):
                        mic_source = source
                        break

                if not mic_source:
                    logger.error("No microphone source found")
                    return False

                if self.action_mode == "mute":
                    pulse.mute(mic_source, True)
                elif self.action_mode == "unmute":
                    pulse.mute(mic_source, False)
                elif self.action_mode == "toggle_mute":
                    pulse.mute(mic_source, not mic_source.mute)
                elif self.action_mode == "set":
                    pulse.volume_set_all_chans(mic_source, self.volume_level / 100.0)
                elif self.action_mode == "set_random":
                    pulse.volume_set_all_chans(mic_source, self.volume_level / 100.0)

            return True

        except ImportError:
            logger.error("pulsectl library not available for Linux microphone control")
            return False
        except Exception as e:
            logger.error(f"Error controlling Linux microphone: {e}", exc_info=True)
            return False

    def _replace_placeholders(self, text: str, event_data: Dict[str, Any]) -> str:
        return substitute_connector_placeholders(text or "", event_data)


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
            user_id = substitute_connector_placeholders(self.user_id, ctx)
            username = substitute_connector_placeholders(self.username, ctx)
            greeting_text = substitute_connector_placeholders(
                self.greeting_text, ctx
            )

            # Get chatbot manager
            manager = chatbot_manager.get_manager()

            # Add the greeting
            success, error_msg, greeting_id = manager.add_greeting(
                user_id=user_id,
                username=username,
                greeting_text=greeting_text,
                enabled=self.greeting_enabled,
            )

            if success:
                logger.info(f"Added greeting for user {username} (ID: {user_id})")
                return True
            else:
                logger.error(f"Failed to add greeting: {error_msg}")
                if "already has a greeting" in str(error_msg or ""):
                    mark_action_skipped()  # nothing to do for a viewer who has one
                else:
                    report_action_problem(
                        str(error_msg or "the greeting couldn't be added").rstrip(".").lower(),
                        "Check the user and greeting fields in this action.",
                    )
                return False

        except Exception as e:
            logger.error(f"Error executing add greeting action: {e}", exc_info=True)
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
            greeting_id = substitute_connector_placeholders(self.greeting_id, ctx)
            greeting_text = (
                substitute_connector_placeholders(self.greeting_text, ctx)
                if self.greeting_text
                else None
            )

            # Get chatbot manager
            manager = chatbot_manager.get_manager()

            # Update the greeting
            success = manager.update_greeting(
                greeting_id=greeting_id,
                greeting_text=greeting_text,
                enabled=self.greeting_enabled,
            )

            if success:
                logger.info(f"Updated greeting {greeting_id}")
                return True
            else:
                logger.error(f"Failed to update greeting {greeting_id}")
                return False

        except Exception as e:
            logger.error(f"Error executing update greeting action: {e}", exc_info=True)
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
    """Action to send a greeting to a user (even if already sent)"""

    user_id: str = ""
    username: str = ""
    force_send: bool = True  # Override normal greeting logic

    def __post_init__(self):
        self.action_type = ActionType.SEND_GREETING

    async def execute(
        self, trigger_data: Dict[str, Any], event_data: Dict[str, Any]
    ) -> bool:
        """Execute send greeting action"""
        try:
            from . import chatbot_manager

            ctx = build_connector_placeholder_context(event_data, trigger_data)
            user_id = substitute_connector_placeholders(self.user_id, ctx)
            username = substitute_connector_placeholders(self.username, ctx)

            # Get chatbot manager
            manager = chatbot_manager.get_manager()

            # Process the greeting
            greeting_message = manager.process_greeting(
                user_id=user_id,
                username=username,
                current_time=trigger_data.get("triggered_at"),
            )

            if greeting_message:
                from .chatbot import dispatch_chatbot_response

                success = dispatch_chatbot_response(greeting_message, ["twitch"])
                if success:
                    logger.info("Sent greeting to %s: %s", username, greeting_message)
                    return True
                logger.error("Failed to send greeting to %s", username)
                return False
            else:
                if self.force_send:
                    # Try to send default greeting even if user was already greeted
                    default_greeting = manager.get_default_greeting()
                    if default_greeting and manager.get_default_greeting_enabled():
                        greeting_message = default_greeting.replace(
                            "{username}", username
                        )

                        from .chatbot import dispatch_chatbot_response

                        success = dispatch_chatbot_response(
                            greeting_message, ["twitch"]
                        )
                        if success:
                            logger.info(
                                "Force-sent default greeting to %s: %s",
                                username,
                                greeting_message,
                            )
                            return True
                        logger.error(
                            "Failed to force-send greeting to %s", username
                        )
                        return False

                logger.info(f"No greeting to send for user {username}")
                return True  # Not an error, just no greeting to send

        except Exception as e:
            logger.error(f"Error executing send greeting action: {e}", exc_info=True)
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
            return False


@dataclass
class ObsControlAction(BaseAction):
    """Control OBS Studio via obsws-python from the OBS worker thread."""

    operation: str = ""
    obs_arguments: Dict[str, Any] = field(default_factory=dict)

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
                out[k] = substitute_connector_placeholders(v, ctx)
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


class _TwitchLookupAction(BaseAction):
    """Runs one curated chatbot lookup (Helix call) with text from this action."""

    lookup_id = ""
    what = "Twitch request"

    def _lookup_config(self, text: str) -> Dict[str, Any]:
        return {"text": text}

    def _text(self) -> str:
        return ""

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
            out = await chatbot_lookups.run_lookup(self.lookup_id, self._lookup_config(text), {}, kind="event")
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
        return {"target": {"from": "text", "text": text}}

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
        return {"target": {"from": "text", "text": text}}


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

_GAMES_HINT = "Check the Games Tracker tab: the game must be in your PlayStation or Steam library there."


def find_tracked_game(query: str, platform: str = "", games: Optional[List[Any]] = None) -> Optional[Any]:
    """A Games Tracker game by name (case-insensitive), ``psn:<NPWR ID>`` / ``steam:<app ID>``,
    or, with no name, the most recently played one. ``platform`` ("psn" / "steam") narrows the search."""
    from .game_tracker.service import find_game

    # Named games may be hidden ones (a connector can ask for anything); a blank name means the last visible game.
    return find_game(query, platform, games, include_hidden=bool(str(query or "").strip()))


def _game_outputs(game: Any, goals: Sequence[Any] = ()) -> Dict[str, Any]:
    import datetime as _dt

    from .chatbot_lookups import game_goal_variables

    last = float(getattr(game, "last_played", 0) or 0)
    out = {
        "title": game.display_title,
        "platform": "PlayStation" if game.platform == "psn" else "Steam",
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
    platform: str = ""  # "", "psn" or "steam"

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
    platform: str = ""  # "", "psn" or "steam"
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
            except ValueError:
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
            except ValueError:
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
        name = _render_text(self.user, trigger_data, event_data)
        if not name.strip():
            report_action_problem(f"no viewer to {verb}", "Type a name, or a variable such as {username}.")
            return False
        try:
            user_id, shown = await _resolve_twitch_user(name)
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
                    except ValueError:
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
    except (TypeError, ValueError):
        return default


def logic_compare(left: Any, operator: str, right: Any) -> bool:
    """Compare two rendered texts the way trigger conditions do (numbers as numbers, text ignoring case)."""
    from .connector_core import ComparisonOperator, TriggerCondition

    try:
        op = ComparisonOperator(operator)
    except ValueError:
        op = ComparisonOperator.EQUAL
    return TriggerCondition(field="value", operator=op, value=right, case_sensitive=False).evaluate({"value": left})


def _skip_slots(trigger_data: Dict[str, Any], first: int, count: int) -> None:
    flow = trigger_data.get("flow")
    if isinstance(flow, dict) and count > 0:
        flow.setdefault("skip", set()).update(range(first, first + count))


def _slot(trigger_data: Dict[str, Any]) -> int:
    try:
        return int(trigger_data.get("action_index") or 0)
    except (TypeError, ValueError):
        return 0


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
        left = _render_text(self.left, trigger_data, event_data)
        right = _render_text(self.right, trigger_data, event_data)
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

    def pick(self, rng: Any = None) -> int:
        import random as _random

        n = _int_in(self.count, 1, MAX_BLOCK, 2)
        raw = [p.strip() for p in str(self.weights or "").replace(";", ",").split(",") if p.strip()]
        weights: List[float] = []
        for i in range(n):
            try:
                weights.append(max(0.0, float(raw[i])) if i < len(raw) else 1.0)
            except ValueError:
                weights.append(1.0)
        if sum(weights) <= 0:
            weights = [1.0] * n
        return (rng or _random).choices(range(n), weights=weights, k=1)[0]

    async def execute(self, trigger_data: Dict[str, Any], event_data: Dict[str, Any]) -> bool:
        n = _int_in(self.count, 1, MAX_BLOCK, 2)
        chosen = self.pick()
        here = _slot(trigger_data)
        flow = trigger_data.get("flow")
        if isinstance(flow, dict):
            flow.setdefault("skip", set()).update(here + 1 + i for i in range(n) if i != chosen)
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
            left = _render_text(self.left, trigger_data, event_data)
            right = _render_text(self.right, trigger_data, event_data)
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


@dataclass
class SetVariableAction(BaseAction):
    """Store a global variable ({global.name})."""

    variable: str = ""
    value: str = ""

    def __post_init__(self):
        self.action_type = ActionType.SET_VARIABLE

    async def execute(self, trigger_data: Dict[str, Any], event_data: Dict[str, Any]) -> bool:
        from .global_variables import clean_name, get_global_variables

        name = clean_name(_render_text(self.variable, trigger_data, event_data))
        if not name:
            report_action_problem("the variable has no name", "Type a name such as deaths (letters, digits and _).")
            return False
        stored = get_global_variables().set(name, _render_text(self.value, trigger_data, event_data))
        if stored is None:
            report_action_problem("the variable couldn't be saved", "There are too many global variables; delete some.")
            return False
        _store_outputs(trigger_data, {"name": name, "value": stored})
        return True


COUNTER_OPERATIONS = ("add", "subtract", "reset")


@dataclass
class ChangeCounterAction(BaseAction):
    """Count a global variable up or down, or reset it to 0."""

    variable: str = ""
    operation: str = "add"
    amount: str = "1"

    def __post_init__(self):
        self.action_type = ActionType.CHANGE_COUNTER

    async def execute(self, trigger_data: Dict[str, Any], event_data: Dict[str, Any]) -> bool:
        from .global_variables import clean_name, get_global_variables

        name = clean_name(_render_text(self.variable, trigger_data, event_data))
        if not name:
            report_action_problem("the counter has no name", "Type a name such as deaths (letters, digits and _).")
            return False
        op = self.operation if self.operation in COUNTER_OPERATIONS else "add"
        value = get_global_variables().change(name, op, _render_text(self.amount, trigger_data, event_data))
        if value is None:
            report_action_problem("the counter couldn't be saved", "There are too many global variables; delete some.")
            return False
        _store_outputs(trigger_data, {"name": name, "value": value})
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
