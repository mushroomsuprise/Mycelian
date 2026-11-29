# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Shared plumbing for the extra live platforms (Kick).

Each platform service turns its own events into calls here, and this module sends them to
the same places Twitch and YouTube events go:

* :func:`show_chat` - the chat overlay (only when the chat template's toggle for that
  platform is on, e.g. ``EnableKickChat``; off by default).
* :func:`run_chat` - chatbot commands, mini-games, the viewer queue and chat-match events.
* :func:`emit_alert` - the alert queue (using the alert configured for that type and
  amount), the instant-alert socket and the Activity Feed, tagged with the platform.
* :func:`emit_connector` - connector triggers.
* :func:`emit_chatbot_event` - chatbot events.

:class:`OAuthCallbackServer` is a small local HTTP listener for OAuth sign-in redirects.
"""

from __future__ import annotations

import http.server
import logging
import socketserver
import threading
import time
from typing import Any, Dict, Iterable, Optional
from urllib.parse import parse_qs, urlparse

logger = logging.getLogger(__name__)

PLATFORM_LABELS = {"kick": "Kick"}


# ---------------------------------------------------------------------- chat


def chat_overlay_enabled(flag: str) -> bool:
    """A boolean from the chat template's config (``EnableKickChat``...); False when missing."""
    try:
        from .template_config_parser import TemplateConfigParser, _config_element_value

        cfg = TemplateConfigParser().load_config("chat", include_dynamic_controls=False)
        return bool(_config_element_value(cfg, flag))
    except Exception as e:
        logger.debug("Could not read %s: %s", flag, e)
        return False


def chat_message(platform: str, *, msg_id: str, username: str, user_id: str, message: str,
                 color: str = "", badges: str = "", **extra: Any) -> Dict[str, Any]:
    """A chat message dict in the shape the overlay, chatbot and filters use."""
    msg = {
        "id": msg_id or f"{platform}-{int(time.time() * 1000)}",
        "username": username, "userid": user_id, "user_id": user_id,
        "user_login": str(username or "").lower(), "message": message,
        "twmsgid": msg_id or "", "fragments": None, "color": color, "badges": badges or "",
        "emotes": "", "timestamp": time.time(), "type": "chat", "message_type": "text",
        "platform": platform, "source": platform,
    }
    msg.update(extra)
    return msg


def show_chat(msg: Dict[str, Any], flag: str) -> bool:
    if not chat_overlay_enabled(flag):
        return False
    try:
        from . import web_engine

        engine = web_engine.web_engine_instance
        if engine is not None:
            engine.new_message(msg)
            return True
    except Exception as e:
        logger.error("Error showing %s chat on the overlay: %s", msg.get("platform"), e, exc_info=True)
    return False


def run_chat(msg: Dict[str, Any], platform: str) -> None:
    """Chatbot commands (and mini-games / the viewer queue, which read every message)."""
    try:
        from .chatbot_manager import get_manager

        result = get_manager().process_chat_message(msg)
    except Exception as e:
        logger.error("%s chat command failed: %s", platform, e, exc_info=True)
        return
    if not result:
        return
    try:
        from .chatbot import deliver_chatbot_output

        response = result[0]
        if not str(response or "").strip():
            return
        targets = list(result[2]) if len(result) >= 3 and result[2] else [platform]
        discord_channels = result[3] if len(result) >= 4 else None
        output_mode = result[4] if len(result) >= 5 else "chat"
        deliver_chatbot_output(response, targets, discord_channels=discord_channels, output_mode=output_mode)
    except Exception as e:
        logger.error("%s chatbot reply failed: %s", platform, e, exc_info=True)


# ---------------------------------------------------------------------- events


def emit_connector(event_type: str, fields: Dict[str, Any], platform: str) -> None:
    try:
        from .connector_integration import emit_event

        emit_event(platform, event_type, dict(fields, platform=platform))
    except Exception:
        logger.debug("%s connector event %s skipped", platform, event_type, exc_info=True)


def emit_chatbot_event(event_type: Any, fields: Dict[str, Any], platform: str) -> None:
    try:
        from .chatbot import dispatch_process_event_result
        from .chatbot_manager import get_manager

        data = dict(fields, source=platform, platform=platform, timestamp=time.time())
        dispatch_process_event_result(get_manager().process_event(event_type, data), default_targets=[platform])
    except Exception:
        logger.debug("%s chatbot event skipped", platform, exc_info=True)


_ALERT_FETCHERS = {
    "follow": lambda amount: _alertutils().fetch_follow_alert(),
    "sub": lambda amount: _alertutils().fetch_sub_alert(max(1, int(amount or 1))),
    "resub": lambda amount: _alertutils().fetch_resub_alert(max(1, int(amount or 1))),
    "giftsub": lambda amount: _alertutils().fetch_giftsub_alert(max(1, int(amount or 1))),
    "bits": lambda amount: _alertutils().fetch_bits_alert(max(1, int(amount or 1))),
    "raid": lambda amount: _alertutils().fetch_raid_alert(max(1, int(amount or 1))),
    "donation": lambda amount: _alertutils().fetch_donation_alert(max(1, int(amount or 1))),
}


def _alertutils():
    from . import alertutils

    return alertutils


def emit_alert(platform: str, alert_type: str, username: str, *, amount: float = 0, message: str = "",
               months: int = 1, feed_label: str, feed_message: str, badge_type: str,
               alerts_on: bool = True, **extra: Any) -> Optional[str]:
    """Queue the configured alert for this type and amount, and add it to the Activity Feed.

    *alert_type* is an existing alert kind (follow, sub, resub, giftsub, bits, raid, donation),
    so the streamer's own alert setup is used. Returns the alert id (None when alerts are off
    for the platform; the feed entry is still added).
    """
    au = _alertutils()
    alert_id = au.new_alert_id()
    now = time.time()
    if alerts_on:
        fetch = _ALERT_FETCHERS.get(alert_type)
        alert = None
        try:
            alert = fetch(months if alert_type in ("sub", "resub") else amount) if fetch else None
        except Exception:
            logger.debug("%s alert lookup failed", platform, exc_info=True)
        if alert is None:
            alert = au.AlertObj()
        alert.username = username
        alert.alert_type = alert_type
        alert.message = message
        alert.alert_id = alert_id
        alert.timestamp = now
        for key, value in (("amount", amount), ("quantity", amount), ("months", months)):
            try:
                setattr(alert, key, value)
            except Exception:
                pass
        try:
            from . import alert_processor

            stored = dict(alert.__dict__)
            stored["source"] = platform
            au.alert_state_manager.store_completed_alert(alert_id, stored)
            alert_processor.enqueue_alert(alert)
        except Exception:
            logger.error("Could not queue the %s %s alert", platform, alert_type, exc_info=True)
        try:
            from . import web_engine

            engine = web_engine.web_engine_instance
            if engine is not None:
                engine.instant_alert(dict({"type": alert_type, "username": username, "message": message,
                                           "amount": amount, "months": months, "alert_id": alert_id,
                                           "timestamp": now, "source": platform}, **extra))
        except Exception:
            logger.debug("%s instant alert failed", platform, exc_info=True)
    try:
        from .uiwindows.activity_feed import add_alert_to_feed

        add_alert_to_feed(alert_type=feed_label, message=feed_message, badge_type=badge_type,
                          timestamp=str(int(now)), user_message=message or None, alert_id=alert_id,
                          username=username, source=platform, **extra)
    except Exception:
        logger.debug("%s activity feed entry failed", platform, exc_info=True)
    return alert_id if alerts_on else None


def record_stat(event_type: str, username: str, amount: float = 0) -> None:
    """Count the event in Statistics (follow, sub, giftsub, bit, raid, donation, chat_message)."""
    try:
        from .statistics_manager import get_statistics_manager

        recorder = getattr(get_statistics_manager(), "record_event", None)
        if callable(recorder):
            recorder(event_type, username=username, amount=amount)
    except Exception:
        logger.debug("stat %s skipped", event_type, exc_info=True)


# ---------------------------------------------------------------------- OAuth


class _CallbackTCPServer(socketserver.TCPServer):
    allow_reuse_address = True

    def __init__(self, address, handler, title: str):
        super().__init__(address, handler)
        self.result: Optional[Dict[str, str]] = None
        self.title = title


class _CallbackHandler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):  # noqa: N802 (http.server API)
        query = parse_qs(urlparse(self.path).query)
        server: _CallbackTCPServer = self.server  # type: ignore[assignment]
        if "code" in query or "error" in query:
            server.result = {k: v[0] for k, v in query.items() if v}
        ok = "code" in query
        body = (f"<!DOCTYPE html><html><head><meta charset='utf-8'><title>{server.title}</title></head>"
                "<body style='font-family:sans-serif;text-align:center;margin-top:60px'>"
                f"<h2>{'Signed in' if ok else 'Sign-in failed'}</h2>"
                f"<p>{'You can close this window and go back to Mycelian.' if ok else 'Go back to Mycelian and try again.'}</p>"
                "<script>setTimeout(function(){window.close()},3000)</script></body></html>")
        self.send_response(200 if ok else 400)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.end_headers()
        self.wfile.write(body.encode("utf-8"))

    def log_message(self, format, *args):  # noqa: A002
        pass


class OAuthCallbackServer:
    """Listens on 127.0.0.1:<port> for one OAuth redirect (``?code=`` / ``?error=``)."""

    def __init__(self, port: int, title: str = "Mycelian") -> None:
        self.port = port
        self.title = title
        self._server: Optional[_CallbackTCPServer] = None
        self._thread: Optional[threading.Thread] = None

    def start(self) -> bool:
        try:
            self._server = _CallbackTCPServer(("127.0.0.1", self.port), _CallbackHandler, self.title)
        except OSError as e:
            logger.error("OAuth callback server couldn't listen on %s: %s", self.port, e)
            return False
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True, name=f"oauth-{self.port}")
        self._thread.start()
        return True

    def wait(self, timeout: float = 300.0) -> Dict[str, str]:
        end = time.time() + timeout
        while time.time() < end:
            if self._server is not None and self._server.result is not None:
                return dict(self._server.result)
            time.sleep(0.25)
        return {"error": "timeout"}

    def stop(self) -> None:
        if self._server is not None:
            try:
                self._server.shutdown()
                self._server.server_close()
            except Exception:
                pass
        self._server = None


def first(values: Iterable[Any], default: Any = "") -> Any:
    for value in values:
        if value not in (None, ""):
            return value
    return default
