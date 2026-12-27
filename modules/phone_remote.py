# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Phone remote: a small control page for phones on the same network (opt-in, PIN protected).

Security model
--------------
* Off by default. While off, every ``/remote`` route answers 404.
* The overlay server already refuses public-internet peers (``LocalOnlyMiddleware``), so the
  page is reachable from this computer and the local network only.
* Signing in takes the 6-digit PIN shown in Settings → App Settings. Wrong PINs are rate
  limited: 5 failures from one address lock it out for 10 minutes, 30 failures overall within
  10 minutes lock every address out for 10 minutes, and 100 failures within a day stop sign-in
  until a new PIN is made (the streamer is notified). PINs are compared in constant time.
* A correct PIN sets an HttpOnly, SameSite=Strict cookie holding an HMAC-SHA256 token
  (issued time + nonce) signed with a random secret. Tokens last 7 days and are renewed while
  in use. "New PIN" and turning the remote on both replace the secret, which signs every
  phone out.
* Requests must name this computer in the Host header (an IP address, localhost or this
  computer's own name), which stops DNS-rebinding pages from posing as the server.
* Every API call needs the ``X-Mycelian-Remote: 1`` header and JSON, which a cross-site page
  cannot send without a CORS preflight that the server never approves, and same-origin
  requests only (Origin / Sec-Fetch-Site checked).
* The remote can only run the curated quick actions and Stream Deck connectors.

The PIN and secret are stored encrypted under ``App/PhoneRemote``.
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import secrets
import socket
import time
from typing import Any, Callable, Dict, List, Optional, Tuple

from .hub_safe_lock import HubSafeLock, HubSafeRLock

logger = logging.getLogger(__name__)

DB_PATH = "App/PhoneRemote"
COOKIE = "mycelian_remote"
HEADER = "X-Mycelian-Remote"
TOKEN_MAX_AGE_S = 7 * 24 * 3600     # renewed while the phone keeps using it
TOKEN_RENEW_AFTER_S = 24 * 3600
PIN_LENGTH = 6
IP_MAX_FAILS = 5
IP_WINDOW_S = 600
IP_LOCK_S = 600
GLOBAL_MAX_FAILS = 30
GLOBAL_WINDOW_S = 600
GLOBAL_LOCK_S = 600
DAY_MAX_FAILS = 100                  # wrong PINs in 24 h before sign-in stops until "New PIN"


def new_pin() -> str:
    return "".join(secrets.choice("0123456789") for _ in range(PIN_LENGTH))


def host_ok(host_header: Any) -> bool:
    """True when the Host header names this computer: an IP address, localhost, or its own name.

    Blocks DNS rebinding, where a web page's own domain points at this computer."""
    import ipaddress

    host = str(host_header or "").strip().lower()
    if host.startswith("["):
        host = host[1:host.find("]")] if "]" in host else ""
    elif host.count(":") == 1:
        host = host.split(":", 1)[0]
    if not host:
        return False
    try:
        ipaddress.ip_address(host)
        return True
    except ValueError:
        pass
    names = {"localhost"}
    try:
        own = socket.gethostname().strip().lower()
        if own:
            names.update({own, own.split(".")[0], own.split(".")[0] + ".local", own + ".local"})
    except OSError:
        pass
    return host in names


def lan_address() -> str:
    """This computer's address on the local network (best effort, no traffic is sent)."""
    probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        probe.connect(("10.255.255.255", 1))
        address = probe.getsockname()[0]
    except OSError:
        address = "127.0.0.1"
    finally:
        probe.close()
    return address


class PhoneRemote:
    def __init__(self, clock: Callable[[], float] = time.time) -> None:
        self.clock = clock
        self._lock = HubSafeRLock()
        self.enabled = False
        self.pin = ""
        self.secret = ""
        self._loaded = False
        self._fails: Dict[str, List[float]] = {}
        self._locked_until: Dict[str, float] = {}
        self._global_fails: List[float] = []
        self._global_locked_until = 0.0
        self._day_fails: List[float] = []
        self.hard_locked = False  # too many wrong PINs today: sign-in waits for "New PIN"

    # -- settings -------------------------------------------------------------------------

    def load(self) -> None:
        with self._lock:
            if self._loaded:
                return
            self._loaded = True
            try:
                from . import database_manager
                from .encryption_utils import ensure_decrypted

                data, found = database_manager.get_data_checked(DB_PATH)
                if found and isinstance(data, dict):
                    self.enabled = bool(data.get("enabled"))
                    self.pin = ensure_decrypted(data.get("pin") or "") if data.get("pin") else ""
                    self.secret = ensure_decrypted(data.get("secret") or "") if data.get("secret") else ""
            except Exception:
                logger.warning("Couldn't load the phone remote settings; it stays off", exc_info=True)
                self.enabled = False
            if not (self.pin.isdigit() and len(self.pin) == PIN_LENGTH) or len(self.secret) < 32:
                self.enabled = False  # no valid PIN or secret yet: stay off until turned on again
                self.pin, self.secret = new_pin(), secrets.token_hex(32)

    def _save(self) -> bool:
        try:
            from . import database_manager
            from .encryption_utils import ensure_encrypted

            return bool(database_manager.set_data(DB_PATH, {"enabled": self.enabled, "pin": ensure_encrypted(self.pin),
                                                            "secret": ensure_encrypted(self.secret)}))
        except Exception:
            logger.warning("Couldn't save the phone remote settings", exc_info=True)
            return False

    def set_enabled(self, value: bool) -> bool:
        with self._lock:
            self.load()
            if value and not self.enabled:
                self.secret = secrets.token_hex(32)  # tokens from an earlier session stay dead
            self.enabled = bool(value)
            ok = self._save()
        logger.warning("Phone remote %s", "turned ON (local network, PIN required)" if value else "turned off")
        return ok

    def regenerate(self) -> str:
        """New PIN and a new signing secret: every signed-in phone must sign in again."""
        with self._lock:
            self.load()
            self.pin, self.secret = new_pin(), secrets.token_hex(32)
            self._fails.clear()
            self._locked_until.clear()
            self._day_fails.clear()
            self._global_fails.clear()
            self._global_locked_until = 0.0
            self.hard_locked = False
            self._save()
            return self.pin

    def is_enabled(self) -> bool:
        self.load()
        return self.enabled

    def current_pin(self) -> str:
        self.load()
        return self.pin

    # -- sign-in --------------------------------------------------------------------------

    def locked_for(self, ip: str) -> float:
        """Seconds until *ip* may try a PIN again (0 when it may now)."""
        now = self.clock()
        with self._lock:
            if self.hard_locked:
                return float(24 * 3600)
            until = max(self._locked_until.get(ip, 0.0), self._global_locked_until)
        return max(0.0, until - now)

    def try_pin(self, ip: str, pin: Any) -> Tuple[bool, str]:
        """(ok, token or reason)."""
        now = self.clock()
        with self._lock:
            self.load()
            if not self.enabled:
                return False, "off"
            if self.locked_for(ip) > 0:
                return False, "locked"
            given = str(pin or "").strip()
            if hmac.compare_digest(given.encode(), self.pin.encode()):
                self._fails.pop(ip, None)
                logger.info("Phone remote: signed in from %s", ip)
                return True, self.issue_token()
            fails = [t for t in self._fails.get(ip, []) if now - t < IP_WINDOW_S] + [now]
            self._fails[ip] = fails
            self._global_fails = [t for t in self._global_fails if now - t < GLOBAL_WINDOW_S] + [now]
            self._day_fails = [t for t in self._day_fails if now - t < 24 * 3600] + [now]
            if len(self._day_fails) >= DAY_MAX_FAILS:
                self.hard_locked = True
                logger.warning("Phone remote: %d wrong PINs today; sign-in stopped until a new PIN is made",
                               DAY_MAX_FAILS)
                self._notify_lockout("Sign-in is stopped until you click New PIN in Settings → App Settings.")
            elif len(self._global_fails) >= GLOBAL_MAX_FAILS:
                self._global_locked_until = now + GLOBAL_LOCK_S
                self._global_fails = []
                logger.warning("Phone remote: too many wrong PINs overall; sign-in paused for everyone")
                self._notify_lockout("Sign-in is paused for 10 minutes. Make a new PIN if this wasn't you.")
            elif len(fails) >= IP_MAX_FAILS:
                self._locked_until[ip] = now + IP_LOCK_S
                self._fails.pop(ip, None)
                logger.warning("Phone remote: %s locked out after %d wrong PINs", ip, IP_MAX_FAILS)
                self._notify_lockout(f"A device ({ip}) is locked out for 10 minutes. Make a new PIN if this wasn't you.")
            return False, "wrong"

    @staticmethod
    def _notify_lockout(detail: str) -> None:
        try:
            from .notification_engine import notify

            notify(f"Someone on your network typed wrong phone remote PINs. {detail}", type="warning",
                   source="app", title="Phone remote: wrong PINs", dedupe_key="app:remote_lockout")
        except Exception:
            pass

    def _sign(self, payload: str) -> str:
        return hmac.new(self.secret.encode(), payload.encode(), hashlib.sha256).hexdigest()

    def issue_token(self) -> str:
        payload = f"{int(self.clock())}.{secrets.token_hex(16)}"
        return f"{payload}.{self._sign(payload)}"

    def token_age(self, token: Any) -> Optional[float]:
        """Seconds since a valid token was issued; None when it isn't valid."""
        self.load()
        if not self.enabled or not isinstance(token, str) or token.count(".") != 2 or not token.isascii():
            return None
        issued, nonce, sig = token.split(".")
        if not issued.isdigit() or len(issued) > 12 or len(nonce) != 32:
            return None
        if not hmac.compare_digest(sig.encode(), self._sign(f"{issued}.{nonce}").encode()):
            return None
        age = self.clock() - int(issued)
        return age if -60 <= age <= TOKEN_MAX_AGE_S else None

    def token_ok(self, token: Any) -> bool:
        return self.token_age(token) is not None

    # -- what the page shows / does ---------------------------------------------------------

    @staticmethod
    def connectors() -> List[Dict[str, Any]]:
        """Stream Deck connectors for the phone: switched-off ones too (shown greyed, not runnable)."""
        try:
            from .connector_core import TriggerType
            from .connector_manager import get_manager

            found = list(get_manager().get_connectors_by_trigger_type(TriggerType.STREAMDECK))
        except Exception:
            return []
        # Two connectors with the same name would look identical on the phone: add the
        # description (or a short ID) so each button can be told apart.
        counts: Dict[str, int] = {}
        for c in found:
            key = (c.name or "").strip().lower()
            counts[key] = counts.get(key, 0) + 1
        rows = []
        for c in found:
            name = (c.name or "").strip() or "Connector"
            if counts.get((c.name or "").strip().lower(), 0) > 1:
                extra = (getattr(c, "description", "") or "").strip()[:24] or f"#{str(c.connector_id)[:4]}"
                name = f"{name} ({extra})"
            rows.append({"id": c.connector_id, "name": name, "enabled": bool(c.enabled)})
        # Switched-on connectors first, then by name.
        return sorted(rows, key=lambda r: (not r["enabled"], r["name"].lower()))

    def state(self) -> Dict[str, Any]:
        from . import quick_actions

        queued = 0
        try:
            from .alert_processor import snapshot_alert_queue

            queued = len(snapshot_alert_queue())
        except Exception:
            pass
        health: Dict[str, Any] = {}
        try:
            from .stream_health import get_stream_health

            snap = get_stream_health().request()
            tw, obs = snap.get("twitch") or {}, snap.get("obs") or {}
            health = {"live": bool(tw.get("live") or obs.get("streaming")), "viewers": tw.get("viewers"),
                      "uptime_s": tw.get("uptime_s"), "kbps": obs.get("kbps"),
                      "dropped_pct": obs.get("stream_dropped_pct"), "scene": obs.get("scene") or ""}
        except Exception:
            pass
        return {
            "paused": quick_actions.alerts_paused(),
            "muted": quick_actions.alerts_muted(),
            "queued": queued,
            "health": health,
            "groups": [{"name": name, "actions": [{"id": a.id, "label": a.label, "icon": a.icon} for a in actions]}
                       for name, actions in quick_actions.grouped()],
            "connectors": self.connectors(),
        }

    @staticmethod
    def run_action(action_id: str) -> Tuple[bool, str]:
        from . import quick_actions

        if quick_actions.find(action_id) is None:
            return False, "Unknown action"
        return quick_actions.run(action_id)

    def run_connector(self, connector_id: str) -> Tuple[bool, str]:
        row = next((c for c in self.connectors() if c["id"] == connector_id), None)
        if row is None:
            return False, "That connector isn't available"
        if row.get("enabled") is False:
            return False, "That connector is switched off"
        try:
            from .streamdeck_plugin_utils import enqueue_streamdeck_connector_event

            ok = enqueue_streamdeck_connector_event({"event_type": "streamdeck", "connector_id": connector_id,
                                                     "source": "phone_remote", "timestamp": time.time()})
        except Exception:
            logger.error("Phone remote: connector %s failed", connector_id, exc_info=True)
            ok = False
        return (True, "Started") if ok else (False, "Connectors aren't running yet")


_instance: Optional[PhoneRemote] = None
_instance_lock = HubSafeLock()


def get_phone_remote() -> PhoneRemote:
    global _instance
    with _instance_lock:
        if _instance is None:
            _instance = PhoneRemote()
        return _instance
