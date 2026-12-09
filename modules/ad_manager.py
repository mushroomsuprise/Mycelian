# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Ad manager: warn chat before Twitch ads, show a countdown on stream, snooze or run ads.

Off until turned on in Chatbot → Ads. While on and live, Mycelian reads the next scheduled ad
from Twitch (through the stream-health snapshot, every 30 seconds) and:

* posts a warning in chat *warn seconds* before it (``{seconds}`` and ``{minutes}``),
* posts a message when the break starts and when it ends (from Twitch's ad-break event),
* sends ``ad_schedule_update`` to overlays (the Ad countdown block) and the OBS dock
  (``/ad_manager``), which also has Snooze and Run-an-ad buttons.

Settings are saved under ``Chatbot/AdManager``.
"""

from __future__ import annotations

import logging
import threading
import time
from dataclasses import asdict, dataclass, fields
from typing import Any, Callable, Dict, Optional

from .hub_safe_lock import HubSafeLock, HubSafeRLock

logger = logging.getLogger(__name__)


def _emit_connector(event_type: str, fields: Dict[str, Any]) -> None:
    """Fire a connector trigger (never raises; nothing happens while connectors aren't running)."""
    try:
        from .connector_integration import emit_twitch_event

        emit_twitch_event(event_type, fields)
    except Exception:
        logger.debug("ad manager connector event %s skipped", event_type, exc_info=True)

DB_PATH = "Chatbot/AdManager"
IDLE, WARNING, BREAK = "idle", "warning", "break"
RUN_LENGTHS = (30, 60, 90, 120, 150, 180)


@dataclass
class AdSettings:
    enabled: bool = False
    warn_seconds: int = 60
    warn_message: str = "Ad break in {seconds} seconds! Grab a drink, we'll be right back."
    start_message: str = ""
    end_message: str = "Ads are over, welcome back!"
    banner: bool = False          # also show the warning on the chat banner


def settings_from_dict(raw: Any) -> AdSettings:
    if not isinstance(raw, dict):
        return AdSettings()
    known = {f.name for f in fields(AdSettings)}
    try:
        return AdSettings(**{k: v for k, v in raw.items() if k in known})
    except TypeError:
        return AdSettings()


def _fill(template: str, seconds: int) -> str:
    minutes = max(1, round(seconds / 60))
    return (str(template or "").replace("{seconds}", str(int(seconds)))
            .replace("{minutes}", str(minutes)))


class AdManager:
    def __init__(self, clock: Callable[[], float] = time.time) -> None:
        self._lock = HubSafeRLock()
        self._clock = clock
        self.settings = AdSettings()
        self._loaded = False
        self.state = IDLE
        self.next_ad_at: Optional[float] = None
        self.ad_seconds = 0
        self.snoozes: Optional[int] = None
        self.live = False
        self.break_ends_at = 0.0
        self._break_started_at = 0.0
        self._warned_for: Optional[float] = None
        self._thread: Optional[threading.Thread] = None
        self._stop = threading.Event()
        self._last_emit = 0.0
        self.message = ""

    # -- storage ---------------------------------------------------------------------

    def load(self) -> None:
        if self._loaded:
            return
        self._loaded = True
        try:
            from . import database_manager

            raw, ok = database_manager.get_data_checked(DB_PATH)
            if ok:
                self.settings = settings_from_dict(raw)
        except Exception:
            logger.debug("Ad manager settings load failed", exc_info=True)

    def save_settings(self, settings: AdSettings) -> bool:
        with self._lock:
            self.settings = settings_from_dict(asdict(settings))
        try:
            from . import database_manager

            ok = bool(database_manager.set_data(DB_PATH, asdict(self.settings)))
        except Exception:
            logger.error("Could not save the ad manager settings", exc_info=True)
            ok = False
        if self.settings.enabled:
            self.start()
        self._emit()
        return ok

    # -- running ----------------------------------------------------------------------

    def start(self) -> None:
        """Start the 1-second watcher (no-op when it runs or the manager is off)."""
        self.load()
        if not self.settings.enabled or (self._thread is not None and self._thread.is_alive()):
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="AdManager", daemon=True)
        self._thread.start()

    def _run(self) -> None:
        while not self._stop.wait(1.0):
            if not self.settings.enabled:
                self.state = IDLE
                self._emit()
                return
            try:
                self.poll()
            except Exception:
                logger.debug("Ad manager tick failed", exc_info=True)

    def poll(self) -> None:
        """Read the schedule from the stream-health snapshot, then tick."""
        try:
            from .stream_health import get_stream_health

            health = get_stream_health()
            health.refresh_in_background()
            tw = health.snapshot().get("twitch") or {}
        except Exception:
            tw = {}
        self.update_schedule(bool(tw.get("live")), tw.get("next_ad_at"), int(tw.get("ad_seconds") or 0),
                             tw.get("snoozes"))
        self.tick()

    def update_schedule(self, live: bool, next_ad_at: Any, ad_seconds: int, snoozes: Any) -> None:
        with self._lock:
            self.live = live
            self.next_ad_at = float(next_ad_at) if next_ad_at else None
            self.ad_seconds = int(ad_seconds or 0)
            self.snoozes = int(snoozes) if snoozes is not None else None

    def tick(self, now: Optional[float] = None) -> None:
        now = self._clock() if now is None else now
        say = ""
        banner = ""
        changed = False
        events: list = []
        with self._lock:
            s = self.settings
            if self.state == BREAK and now >= self.break_ends_at:
                self.state, changed = IDLE, True
                say = s.end_message
                events.append(("twitch_ad_break_end",
                               {"duration_seconds": int(round(self.break_ends_at - self._break_started_at))
                                if self._break_started_at else 0}))
            if self.state != BREAK:
                left = (self.next_ad_at - now) if self.next_ad_at else None
                warn = max(5, int(s.warn_seconds or 60))
                wanted = WARNING if (self.live and left is not None and 0 < left <= warn) else IDLE
                if wanted != self.state:
                    self.state, changed = wanted, True
                if wanted == WARNING and self._warned_for != self.next_ad_at:
                    self._warned_for = self.next_ad_at
                    say = _fill(s.warn_message, int(round(left)))
                    banner = say if s.banner else ""
                    events.append(("twitch_ad_warning", {"seconds_left": int(round(left)),
                                                         "ad_seconds": int(self.ad_seconds or 0),
                                                         "snoozes": self.snoozes if self.snoozes is not None else 0}))
        for event_type, payload in events:
            _emit_connector(event_type, payload)
        if say:
            self._say(say)
        if banner:
            self._banner(banner)
        if changed or now - self._last_emit >= 5:
            self._emit()

    def on_ad_break_begin(self, duration_seconds: int) -> None:
        """Twitch's channel.ad_break.begin: the break is on now."""
        self.load()
        if not self.settings.enabled:
            return
        now = self._clock()
        with self._lock:
            self.state = BREAK
            self._break_started_at = now
            self.break_ends_at = now + max(5, int(duration_seconds or self.ad_seconds or 30))
            self._warned_for = self.next_ad_at
            start = _fill(self.settings.start_message, int(self.break_ends_at - now))
        if start:
            self._say(start)
        self._emit()

    # -- output -------------------------------------------------------------------------

    def snapshot(self) -> Dict[str, Any]:
        with self._lock:
            now = self._clock()
            return {
                "enabled": self.settings.enabled, "state": self.state, "live": self.live,
                "server_now": now, "next_ad_at": self.next_ad_at,
                "seconds_left": max(0, int(round(self.next_ad_at - now))) if self.next_ad_at else None,
                "ad_seconds": self.ad_seconds, "snoozes": self.snoozes,
                "break_ends_at": self.break_ends_at if self.state == BREAK else 0,
                "break_left": max(0, int(round(self.break_ends_at - now))) if self.state == BREAK else 0,
                "warn_seconds": max(5, int(self.settings.warn_seconds or 60)),
                "message": self.message,
            }

    def _emit(self) -> None:
        self._last_emit = self._clock()
        try:
            from . import web_engine

            engine = web_engine.web_engine_instance
            if engine is not None:
                engine.safe_emit("ad_schedule_update", self.snapshot())
        except Exception:
            logger.debug("ad_schedule_update emit failed", exc_info=True)

    def _say(self, text: str) -> None:
        if not text:
            return
        try:
            from .chatbot import send_chatbot_message

            send_chatbot_message(text)
        except Exception:
            logger.debug("Ad manager chat message failed", exc_info=True)

    def _banner(self, text: str) -> None:
        try:
            from .chat_banner import emit_chat_banner

            emit_chat_banner(text, source="ads")
        except Exception:
            logger.debug("Ad manager banner failed", exc_info=True)

    # -- snooze / run ---------------------------------------------------------------------

    def control(self, op: str, length: Any = None) -> Dict[str, Any]:
        """``snooze`` or ``run`` (with a length in seconds), sent to Twitch in the background."""
        op = str(op or "").strip().lower()
        try:
            from . import web_engine

            engine = web_engine.web_engine_instance
        except Exception:
            engine = None
        if engine is None:
            return {"ok": False, "message": "Mycelian's server isn't running"}
        if op == "snooze":
            engine._submit_twitch_api_coro(self._snooze())
            return {"ok": True}
        if op == "run":
            try:
                secs = int(float(length or 60))
            except (TypeError, ValueError):
                secs = 60
            secs = min(RUN_LENGTHS, key=lambda v: abs(v - secs))
            engine._submit_twitch_api_coro(self._run_ad(secs))
            return {"ok": True, "length": secs}
        return {"ok": False, "message": "unknown operation"}

    async def _snooze(self) -> None:
        from . import chatbot_lookups as cl

        try:
            _s, data = await cl.helix_request("POST", f"{cl.HELIX}/channels/ads/schedule/snooze",
                                              {"broadcaster_id": cl.broadcaster_id()})
            rows = cl._rows(data)
            if rows:
                from .stream_health import _timestamp

                with self._lock:
                    self.next_ad_at = _timestamp(rows[0].get("next_ad_at")) or self.next_ad_at
                    self.snoozes = int(rows[0].get("snooze_count") or 0)
                    self._warned_for = None
                    self.state = IDLE
                    self.message = "Snoozed the next ad by 5 minutes."
        except Exception as exc:
            self.message = f"Snooze failed: {exc}"[:200]
            self._notify("Couldn't snooze the ad", "No snoozes left, no ad scheduled, or Twitch needs reconnecting.")
        self._emit()

    async def _run_ad(self, seconds: int) -> None:
        from . import chatbot_lookups as cl

        try:
            await cl.helix_request("POST", f"{cl.HELIX}/channels/commercial", None,
                                   json_data={"broadcaster_id": cl.broadcaster_id(), "length": int(seconds)})
            self.message = f"Started a {seconds}-second ad."
        except Exception as exc:
            self.message = f"Couldn't start the ad: {exc}"[:200]
            self._notify("Couldn't start an ad", "You must be live, and ads can't run again right after one.")
        self._emit()

    def _notify(self, title: str, hint: str) -> None:
        try:
            from .notification_engine import notify

            notify("", type="warning", source="chatbot", title=title, hint=hint)
        except Exception:
            logger.debug("Ad manager notify failed", exc_info=True)


_instance: Optional[AdManager] = None
_instance_lock = HubSafeLock()


def get_ad_manager() -> AdManager:
    global _instance
    with _instance_lock:
        if _instance is None:
            _instance = AdManager()
        return _instance
