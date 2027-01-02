# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Heart rate from Pulsoid or HypeRate, live over a WebSocket.

* Pulsoid: an access token (pulsoid.net → Account → Tokens).
  ``wss://dev.pulsoid.net/api/v1/data/real_time?access_token=…`` sends
  ``{"measured_at": …, "data": {"heart_rate": 82}}``.
* HypeRate: an API key from HypeRate's developer program plus the session ID shown in
  the HypeRate app. ``wss://app.hyperate.io/socket/websocket?token=…`` is a Phoenix
  channel: join ``hr:<session>``, send a heartbeat every 10 s, read ``hr_update``.

Each reading goes to overlays (``heart_rate_update``), to connectors (``heart_rate``
event with ``bpm`` and ``previous_bpm``) and is readable as ``{heart_rate.bpm}``.
When readings stop, overlays get one more update without a ``bpm`` so they don't keep an old number.
Settings live in the database at ``HeartRate/settings``; the secrets are encrypted.
"""

from __future__ import annotations

import json
import logging
import threading
import time
from dataclasses import asdict, dataclass, fields
from typing import Any, Callable, Dict, Optional
from urllib.parse import quote

from .broadcast import send_to_overlays
from .hub_safe_lock import HubSafeLock, HubSafeRLock
from .reconnect import Backoff, StopSignal, run_websocket
from .stored_state import StoredState

logger = logging.getLogger(__name__)

DB_PATH = "HeartRate/settings"
PROVIDERS = ("pulsoid", "hyperate")
PULSOID_URL = "wss://dev.pulsoid.net/api/v1/data/real_time?access_token={token}"
HYPERATE_URL = "wss://app.hyperate.io/socket/websocket?token={token}"
HYPERATE_HEARTBEAT_S = 10.0
STALE_AFTER_S = 15.0
# A refused token won't fix itself soon, so look again only now and then.
REFUSED_RETRY_S = 600.0
MIN_BPM, MAX_BPM = 20, 250
_SECRETS = ("pulsoid_token", "hyperate_api_key")


@dataclass
class HeartRateSettings:
    enabled: bool = False
    provider: str = "pulsoid"
    pulsoid_token: str = ""
    hyperate_api_key: str = ""
    hyperate_session: str = ""

    def credentials_ready(self) -> bool:
        if self.provider == "hyperate":
            return bool(self.hyperate_api_key.strip() and self.hyperate_session.strip())
        return bool(self.pulsoid_token.strip())


def parse_pulsoid(message: str) -> Optional[int]:
    try:
        data = json.loads(message)
        bpm = (data.get("data") or {}).get("heart_rate")
    except (ValueError, AttributeError):
        return None
    return _valid_bpm(bpm)


def parse_hyperate(message: str) -> Optional[int]:
    try:
        data = json.loads(message)
    except ValueError:
        return None
    if not isinstance(data, dict) or data.get("event") != "hr_update":
        return None
    return _valid_bpm((data.get("payload") or {}).get("hr"))


def _valid_bpm(value: Any) -> Optional[int]:
    try:
        bpm = int(round(float(value)))
    except (TypeError, ValueError, OverflowError):
        return None
    return bpm if MIN_BPM <= bpm <= MAX_BPM else None


def hyperate_join(session: str, ref: int = 0) -> str:
    return json.dumps({"topic": f"hr:{session.strip()}", "event": "phx_join", "payload": {}, "ref": ref})


def hyperate_heartbeat(ref: int = 0) -> str:
    return json.dumps({"topic": "phoenix", "event": "heartbeat", "payload": {}, "ref": ref})


class HeartRateService(StoredState):
    stored_name = "Heart rate"
    stored_paths = (DB_PATH,)

    def __init__(self, clock: Callable[[], float] = time.time) -> None:
        self.clock = clock
        self._lock = HubSafeRLock()
        self.settings = HeartRateSettings()
        self._stop = StopSignal()
        self._thread: Optional[threading.Thread] = None
        self._ws: Any = None
        self.status = "off"  # off | connecting | connected | error
        self.status_detail = ""
        self.bpm: Optional[int] = None
        self.last_at = 0.0
        self.session_min: Optional[int] = None
        self.session_max: Optional[int] = None
        self._sum = 0
        self._count = 0
        self._on_overlays = False  # overlays show a number now
        self._stale_timer: Optional[threading.Timer] = None

    # -- settings -----------------------------------------------------------------------

    def load(self) -> HeartRateSettings:
        self._read_stored()
        return self.settings

    def _apply_stored(self, data: Any) -> None:
        from .encryption_utils import ensure_decrypted

        if not isinstance(data, dict):
            return
        known = {f.name for f in fields(HeartRateSettings)}
        values = {k: v for k, v in data.items() if k in known}
        for key in _SECRETS:
            if values.get(key):
                try:
                    values[key] = ensure_decrypted(values[key])
                except Exception:
                    values[key] = ""
        self.settings = HeartRateSettings(**values)
        if self.settings.provider not in PROVIDERS:
            self.settings.provider = "pulsoid"

    def _recovered(self) -> None:
        self.start()

    def save_settings(self, settings: HeartRateSettings) -> bool:
        if not self._may_save():
            return False
        if settings.provider not in PROVIDERS:
            settings.provider = "pulsoid"
        with self._lock:
            self.settings = settings
            self._loaded = True
        data = asdict(settings)
        try:
            from . import database_manager
            from .encryption_utils import ensure_encrypted

            for key in _SECRETS:
                if data.get(key):
                    data[key] = ensure_encrypted(data[key])
            ok = bool(database_manager.set_data(DB_PATH, data))
        except Exception:
            logger.warning("Couldn't save heart rate settings", exc_info=True)
            ok = False
        self.restart()
        return ok

    # -- state --------------------------------------------------------------------------

    def snapshot(self) -> Dict[str, Any]:
        with self._lock:
            fresh = self.bpm is not None and self.clock() - self.last_at <= STALE_AFTER_S
            avg = round(self._sum / self._count) if self._count else None
            return {
                "bpm": self.bpm if fresh else None,
                "min": self.session_min,
                "max": self.session_max,
                "avg": avg,
                "provider": self.settings.provider,
                "status": self.status,
                "detail": self.status_detail,
                "connected": self.status == "connected",
                "fresh": fresh,
            }

    def variables(self) -> Dict[str, str]:
        """Text values for ``{heart_rate.bpm}`` / ``.min`` / ``.max`` / ``.avg`` (empty when unknown)."""
        snap = self.snapshot()
        return {k: "" if snap[k] is None else str(snap[k]) for k in ("bpm", "min", "max", "avg")}

    def on_reading(self, bpm: int) -> None:
        with self._lock:
            previous = self.bpm if self.clock() - self.last_at <= STALE_AFTER_S else None
            self.bpm = bpm
            self.last_at = self.clock()
            self.session_min = bpm if self.session_min is None else min(self.session_min, bpm)
            self.session_max = bpm if self.session_max is None else max(self.session_max, bpm)
            self._sum += bpm
            self._count += 1
            self._set_status("connected", "")
            self._on_overlays = True
            if self._stale_timer is None:
                self._watch_stale(STALE_AFTER_S)
        snap = self.snapshot()
        self._emit_overlay(snap)
        self._emit_connector({"event_type": "heart_rate", "source": "heart_rate", "timestamp": time.time(),
                              "bpm": bpm, "previous_bpm": previous, "min": snap["min"], "max": snap["max"],
                              "avg": snap["avg"], "username": ""})

    def _watch_stale(self, seconds: float) -> None:
        """One timer at a time, however many readings come in (call it with the lock held)."""
        self._stale_timer = threading.Timer(max(0.1, seconds) + 0.1, self._check_stale)
        self._stale_timer.daemon = True
        self._stale_timer.name = "HeartRateStale"
        self._stale_timer.start()

    def _check_stale(self) -> None:
        """No new reading for a while: clear the number on overlays, once."""
        with self._lock:
            self._stale_timer = None
            if not self._on_overlays:
                return
            left = STALE_AFTER_S - (self.clock() - self.last_at)
            if left >= 0:
                self._watch_stale(left)
                return
        self._clear_overlays()

    def _clear_overlays(self) -> None:
        with self._lock:
            if not self._on_overlays:
                return
            self._on_overlays = False
            self.bpm = None
            if self._stale_timer is not None:
                self._stale_timer.cancel()
                self._stale_timer = None
        self._emit_overlay(self.snapshot())

    def _set_status(self, status: str, detail: str) -> None:
        self.status, self.status_detail = status, detail

    @staticmethod
    def _emit_overlay(snap: Dict[str, Any]) -> None:
        send_to_overlays("heart_rate_update", snap)

    @staticmethod
    def _emit_connector(event: Dict[str, Any]) -> None:
        try:
            from .connector_manager import get_manager

            manager = get_manager()
            if manager and manager.is_running:
                manager._schedule_event_on_connector_loop(event)
        except Exception:
            logger.debug("heart rate connector event skipped", exc_info=True)

    # -- connection -----------------------------------------------------------------------

    def start(self) -> None:
        settings = self.load()
        if not settings.enabled or not settings.credentials_ready():
            self._set_status("off", "" if not settings.enabled else "Add your token first")
            return
        if self._thread is not None and self._thread.is_alive() and not self._stop.is_set():
            return
        # A new signal per worker: clearing a shared one could revive a worker still closing.
        self._stop = StopSignal()
        self._thread = threading.Thread(target=self._run, name="HeartRate", daemon=True)
        self._thread.start()

    def stop(self, join_timeout: float = 3.0) -> None:
        self._stop.set()
        ws = self._ws
        if ws is not None:
            try:
                ws.close()
            except Exception:
                pass
        thread = self._thread
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=join_timeout)
        self._thread = None
        self._set_status("off", "")
        self._clear_overlays()

    def restart(self) -> None:
        self.stop()
        self.start()

    def _url(self, settings: HeartRateSettings) -> str:
        if settings.provider == "hyperate":
            return HYPERATE_URL.format(token=quote(settings.hyperate_api_key.strip(), safe=""))
        return PULSOID_URL.format(token=quote(settings.pulsoid_token.strip(), safe=""))

    def _run(self) -> None:
        import websocket  # websocket-client

        stop = self._stop
        backoff = Backoff(2.0, 60.0)
        while not stop.is_set():
            refused = False
            settings = self.settings
            hyperate = settings.provider == "hyperate"
            parse = parse_hyperate if hyperate else parse_pulsoid
            beat_stop = threading.Event()

            def on_open(ws: Any) -> None:
                backoff.connected()
                self._set_status("connecting" if hyperate else "connected", "Waiting for the first reading")
                if hyperate:
                    ws.send(hyperate_join(settings.hyperate_session))

                    def beat() -> None:
                        ref = 1
                        while not beat_stop.wait(HYPERATE_HEARTBEAT_S):
                            try:
                                ws.send(hyperate_heartbeat(ref))
                            except Exception:
                                return
                            ref += 1

                    threading.Thread(target=beat, name="HeartRateBeat", daemon=True).start()

            def on_message(_ws: Any, message: Any) -> None:
                bpm = parse(message if isinstance(message, str) else message.decode("utf-8", "replace"))
                if bpm is not None:
                    self.on_reading(bpm)

            def on_error(_ws: Any, error: Any) -> None:
                nonlocal refused
                if stop.is_set():
                    return
                text = str(error)
                if getattr(error, "status_code", None) in (401, 403) or "status 401" in text or "status 403" in text:
                    refused = True
                    self._set_status("error", "The token was refused. Check it in Settings → Heart rate.")
                else:
                    self._set_status("error", text[:200])

            self._set_status("connecting", "")
            ws_app = websocket.WebSocketApp(self._url(settings), on_open=on_open, on_message=on_message,
                                            on_error=on_error)
            self._ws = ws_app
            try:
                run_websocket(ws_app, stop, ping_interval=30, ping_timeout=10)
            except Exception as exc:
                if not stop.is_set():
                    self._set_status("error", str(exc)[:200])
            finally:
                beat_stop.set()
                if self._ws is ws_app:
                    self._ws = None
            if stop.is_set():
                break
            if self.status != "error":
                self._set_status("connecting", "Reconnecting…")
            delay = backoff.next()
            stop.wait(REFUSED_RETRY_S if refused else delay)


_instance: Optional[HeartRateService] = None
_instance_lock = HubSafeLock()


def get_heart_rate_service() -> HeartRateService:
    global _instance
    with _instance_lock:
        if _instance is None:
            _instance = HeartRateService()
        return _instance


def start_heart_rate_service() -> None:
    get_heart_rate_service().start()


def stop_heart_rate_service(join_timeout: float = 3.0) -> None:
    if _instance is not None:
        _instance.stop(join_timeout)
