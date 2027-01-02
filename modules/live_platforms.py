# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Shared plumbing for the extra live platforms (Kick).

Each platform service turns its own events into one :class:`modules.events.Event` and
publishes it on the event bus. The builders here make the payloads the bus delivers to
the same places Twitch and YouTube events go:

* :func:`build_alert` - the alert queue (using the alert configured for that type and
  amount), the instant-alert socket and the Activity Feed, tagged with the platform.
* :func:`build_points_alert` - the same for a channel points reward, matched by its name.
* :func:`connector_payload` - connector triggers.
* :func:`stat_call` - Statistics.

The older one-step helpers (:func:`show_chat`, :func:`run_chat`, :func:`emit_alert`,
:func:`emit_connector`, :func:`emit_chatbot_event`, :func:`record_stat`) still work.

:class:`OAuthCallbackServer` is a small local HTTP listener for OAuth sign-in redirects.
"""

from __future__ import annotations

import http.server
import logging
import socketserver
import threading
import time
from typing import Any, Dict, Iterable, List, Optional, Tuple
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


def moderation(platform: str, actions: Dict[str, Dict[str, Any]], *, moderator_id: str = "",
               moderator_name: str = "") -> Dict[str, Any]:
    """The ``message_moderation`` event for overlays: what a moderator did in *platform*'s chat.

    *actions* maps ``delete``, ``timeout``, ``ban`` and ``warning`` to their details. The first one
    is also there as ``action``, ``user_id`` and ``message_id``, the fields Spore Studio rules offer.
    """
    out = {"type": "moderation", "platform": platform, "timestamp": time.time(),
           "moderator_id": moderator_id, "moderator_name": moderator_name, "actions": actions}
    for action, details in actions.items():
        out.update(action=action, user_id=details.get("user_id") or "", message_id=details.get("message_id") or "")
        break
    return out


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
    """Chatbot commands (and mini-games / the viewer queue, which read every message).

    Replies go to the command's targets plus *platform*.
    """
    from .events.sinks import run_chat_command

    run_chat_command(msg, platform)


# ---------------------------------------------------------------------- events


def connector_payload(event_type: str, fields: Dict[str, Any], platform: str) -> Dict[str, Any]:
    """The connector event dict for *fields* (the shape :func:`emit_connector` sends)."""
    from .events.sinks import connector_event

    return connector_event(platform, event_type, dict(fields, platform=platform))


def emit_connector(event_type: str, fields: Dict[str, Any], platform: str) -> None:
    try:
        from .connector_integration import emit_event

        emit_event(platform, event_type, dict(fields, platform=platform))
    except Exception:
        logger.debug("%s connector event %s skipped", platform, event_type, exc_info=True)


def emit_chatbot_event(event_type: Any, fields: Dict[str, Any], platform: str) -> None:
    """Fire chatbot events of *event_type* (an ``EventType`` or its value) on this thread."""
    try:
        from .events.sinks import run_chatbot_events

        data = dict(fields, source=platform, platform=platform, timestamp=time.time())
        run_chatbot_events([(event_type, data)], platform)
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


def build_alert(platform: str, alert_type: str, username: str, *, amount: float = 0, message: str = "",
                months: int = 1, feed_label: str, feed_message: str, badge_type: str,
                alerts_on: bool = True, **extra: Any) -> Tuple[str, Dict[str, Any]]:
    """The ``alert`` payload for the event bus: the configured alert, instant alert and feed row.

    *alert_type* is an existing alert kind (follow, sub, resub, giftsub, bits, raid, donation),
    so the streamer's own alert setup is used. Returns ``(alert_id, payload)``; with alerts off
    the payload only adds the Activity Feed row, without an alert id: nothing is stored that
    could be replayed. *extra* are the event's own details under the names an alert has for them
    (``gift_qty``, ``raider_count``, ``amt_cheered``) and others worth keeping (``gift_name``).
    """
    au = _alertutils()
    alert_id = au.new_alert_id() if alerts_on else ""
    now = time.time()
    payload: Dict[str, Any] = {"alert_id": alert_id, "obj": None, "stored": None, "instant": None}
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
        # The alert overlay, the alert rules and replays know bits as "bit".
        alert.alert_type = "bit" if alert_type == "bits" else alert_type
        alert.message = message
        alert.alert_id = alert_id
        alert.timestamp = now
        if alert_type == "resub":
            alert.resub_month = months
        # The event's own numbers replace the ones the alert was set up with: *extra* names them
        # like the alert does (gift_qty, raider_count, amt_cheered ...).
        details = {key: value for key, value in extra.items() if hasattr(alert, key)}
        for key, value in {"amount": amount, "quantity": amount, "months": months, **details}.items():
            setattr(alert, key, value)
        stored = {**extra, **alert.__dict__, "source": platform}
        payload.update(obj=alert, stored=stored, instant=dict(
            {"type": alert_type, "username": username, "message": message, "amount": amount, "months": months,
             "alert_id": alert_id, "timestamp": now, "source": platform,
             **({"cumulative_months": months} if alert_type == "resub" else {})}, **extra))
    payload["feed"] = dict(alert_type=feed_label, message=feed_message, badge_type=badge_type,
                           timestamp=str(int(now)), user_message=message or None, alert_id=alert_id or None,
                           username=username, source=platform, **extra)
    return alert_id, payload


def build_points_alert(platform: str, username: str, *, title: str, cost: int = 0, message: str = "",
                       alerts_on: bool = True) -> Dict[str, Any]:
    """The ``alert`` payload for a redeemed reward, the way Twitch's rewards are handled.

    The streamer's channel point alert with the reward's name plays. A reward without one (or with
    its alert turned off) doesn't queue, but overlays hear of it and it can be replayed.
    """
    from .connector_actions import _point_alert_by_name

    au = _alertutils()
    now = time.time()
    alert_id = au.new_alert_id() if alerts_on else ""
    payload: Dict[str, Any] = {"alert_id": alert_id, "obj": None, "stored": None, "instant": None}
    if alerts_on:
        try:
            found = _point_alert_by_name(title)
        except Exception:
            logger.debug("%s reward alert lookup failed", platform, exc_info=True)
            found = None
        alert = found or au.AlertObj()
        alert.username, alert.alert_name, alert.alert_type, alert.message = username, title, "point", message
        alert.alert_id, alert.timestamp, alert.point_cost = alert_id, now, cost
        payload.update(
            obj=alert if found is not None and alert.enable_alert else None,
            stored=dict(alert.__dict__, source=platform),
            instant={"type": "points", "username": username, "alert_name": title, "message": message,
                     "twitch_reward_id": alert.twitch_reward_id or "", "alert_id": alert_id, "timestamp": now,
                     "point_cost": cost, "source": platform})
    payload["feed"] = dict(alert_type="Points", message=f"{username} redeemed '{title}'!", badge_type="points",
                           timestamp=str(int(now)), user_message=message or None, alert_id=alert_id or None,
                           username=username, source=platform, alert_name=title,
                           **({"point_cost": cost} if cost else {}))
    return payload


def emit_alert(platform: str, alert_type: str, username: str, *, amount: float = 0, message: str = "",
               months: int = 1, feed_label: str, feed_message: str, badge_type: str,
               alerts_on: bool = True, **extra: Any) -> Optional[str]:
    """Queue the configured alert for this type and amount, and add it to the Activity Feed.

    Returns the alert id (None when alerts are off for the platform; the feed entry is
    still added).
    """
    from .events import Event, publish

    alert_id, payload = build_alert(platform, alert_type, username, amount=amount, message=message,
                                    months=months, feed_label=feed_label, feed_message=feed_message,
                                    badge_type=badge_type, alerts_on=alerts_on, **extra)
    publish(Event(platform, alert_type, username=username, message=message, amount=float(amount or 0),
                  payloads={"alert": payload}))
    return alert_id if alerts_on else None


def stat_call(event_type: str, username: str, amount: float = 0, **who: str) -> Tuple[str, list, Dict[str, Any]]:
    """The ``stats`` entry that logs one event (what :func:`record_stat` does).

    *who* says more about the viewer (``platform``, ``user_id``, ``login``) or the event (``alert_name``).
    """
    return ("record_event", [event_type], {"username": username, "amount": amount, **who})


def chat_stat_calls(username: str, message: str, *, reply_to: Optional[Tuple[str, str]] = None,
                    **who: str) -> List[Tuple[str, list, Dict[str, Any]]]:
    """The ``stats`` entries of a chat message: the message itself, and what is in it.

    *reply_to* is the (ID, name) of who it answers.
    """
    return [stat_call("chat_message", username, **who),
            ("note_chat_message", [], {"username": username, "message": message,
                                       **({"reply_to": reply_to} if reply_to else {}), **who})]


def record_stat(event_type: str, username: str, amount: float = 0, **who: str) -> None:
    """Count the event in Statistics (follow, sub, giftsub, bit, raid, donation, chat_message)."""
    try:
        from .statistics_manager import get_statistics_manager

        recorder = getattr(get_statistics_manager(), "record_event", None)
        if callable(recorder):
            recorder(event_type, username=username, amount=amount, **who)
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
