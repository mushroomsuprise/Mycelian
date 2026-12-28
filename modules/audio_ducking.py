# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Audio ducking: Spotify gets quieter while alerts play, then goes back.

:func:`alert_started` and :func:`alert_finished` are called by the alert queue and return at
once; one worker thread talks to Spotify. The music comes back when the queue is empty (or
paused), so it doesn't jump up and down between two queued alerts.

Rules that keep the volume safe:

* If the volume isn't what ducking set when it is time to restore, someone changed it: it is
  left alone.
* The original volume is saved before Spotify is turned down. After a crash,
  :func:`recover` puts it back at the next start.

Settings and the saved volume live in the database at ``Spotify/ducking``.
"""

from __future__ import annotations

import logging
import queue
import threading
import time
from dataclasses import asdict, dataclass
from typing import Any, Callable, Dict, Optional, Tuple

from .hub_safe_lock import HubSafeLock

logger = logging.getLogger(__name__)

DB_PATH = "Spotify/ducking"
MIN_LEVEL, MAX_LEVEL = 0, 90
# Spotify devices round the volume a little.
_SAME_VOLUME = 2
# Spotify can report the old volume for a few seconds after a change.
_LAG_S = 10.0
# How long to wait for the next queued alert before restoring anyway.
_NEXT_ALERT_WAIT_S = 10.0
_SETTLE_S = 0.8
_RECOVER_TRIES = 20
_RECOVER_WAIT_S = 15.0


@dataclass
class DuckingSettings:
    enabled: bool = False
    level: int = 30  # percent of the volume the music had

    @classmethod
    def from_dict(cls, raw: Any) -> "DuckingSettings":
        raw = raw if isinstance(raw, dict) else {}
        try:
            level = int(float(raw.get("level", 30)))
        except (TypeError, ValueError, OverflowError):
            level = 30
        return cls(bool(raw.get("enabled", False)), max(MIN_LEVEL, min(MAX_LEVEL, level)))


def _alerts_waiting() -> bool:
    """True when another alert will play right after this one."""
    from . import web_engine
    from .alert_processor import snapshot_alert_queue

    if web_engine.ALERTS_PAUSED:
        return False
    return any(not getattr(a, "skip_alert", False) for a in snapshot_alert_queue())


def _alerts_muted() -> bool:
    from . import web_engine

    return bool(getattr(web_engine, "ALERTS_MUTED", False))


class AudioDucker:
    def __init__(self, client: Optional[Callable[[], Any]] = None,
                 waiting: Callable[[], bool] = _alerts_waiting,
                 muted: Callable[[], bool] = _alerts_muted,
                 clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._last_restore: Optional[Tuple[float, Dict[str, int]]] = None
        self._client = client or _spotify_client
        self._waiting = waiting
        self._muted = muted
        self._lock = HubSafeLock()
        self.settings = DuckingSettings()
        self._saved: Dict[str, int] = {}  # {"original": 60, "ducked": 18} while turned down
        self._loaded = False
        self._queue: "queue.Queue[str]" = queue.Queue()
        self._thread: Optional[threading.Thread] = None
        self._closing = threading.Event()

    # -- storage --------------------------------------------------------------------------

    def load(self) -> DuckingSettings:
        with self._lock:
            if self._loaded:
                return self.settings
            try:
                from . import database_manager

                raw, ok = database_manager.get_data_checked(DB_PATH)
            except Exception:
                logger.debug("Ducking settings load failed", exc_info=True)
                return self.settings
            if ok:
                self._loaded = True
                self.settings = DuckingSettings.from_dict(raw)
                saved = raw.get("restore") if isinstance(raw, dict) else None
                if isinstance(saved, dict) and {"original", "ducked"} <= set(saved):
                    self._saved = {k: int(saved[k]) for k in ("original", "ducked")}
            return self.settings

    def _store(self) -> bool:
        try:
            from . import database_manager

            data = asdict(self.settings)
            data["restore"] = dict(self._saved)
            return bool(database_manager.set_data(DB_PATH, data))
        except Exception:
            logger.warning("Couldn't save the ducking settings", exc_info=True)
            return False

    def save_settings(self, settings: DuckingSettings) -> bool:
        self.load()
        with self._lock:
            self.settings = DuckingSettings.from_dict(asdict(settings))
            self._loaded = True
        ok = self._store()
        if not self.settings.enabled and self._saved:
            self._send("restore")
        return ok

    # -- called by the alert queue ----------------------------------------------------------

    def alert_started(self) -> None:
        if self.load().enabled and not self._muted():
            self._send("duck")

    def alert_finished(self) -> None:
        if self._thread is not None:
            self._send("finished")

    def _send(self, message: str) -> None:
        with self._lock:
            if self._closing.is_set():
                return
            self._queue.put(message)
            if self._thread is None or not self._thread.is_alive():
                self._thread = threading.Thread(target=self._run, name="AudioDucking", daemon=True)
                self._thread.start()

    # -- worker -----------------------------------------------------------------------------

    def _run(self) -> None:
        while not self._closing.is_set():
            message = self._queue.get()
            try:
                self._handle(message)
            except Exception:
                logger.warning("Audio ducking step %s failed", message, exc_info=True)

    def _handle(self, message: str) -> None:
        if message == "duck":
            self.duck()
        elif message == "restore":
            self.restore()
        elif message == "recover":
            self._recover()
        elif message == "finished" and self._saved and not self._next_alert_soon():
            if not self.restore():
                self._recover()  # Spotify didn't answer: keep trying, never leave it quiet

    def _next_alert_soon(self) -> bool:
        """Wait out the gap between two queued alerts. True when the next one started."""
        waited = 0.0
        while waited < _NEXT_ALERT_WAIT_S and not self._closing.wait(_SETTLE_S):
            waited += _SETTLE_S
            try:
                following = self._queue.queue[0]
            except IndexError:
                following = ""
            if following == "duck":
                return True
            if following or not self._waiting():
                return False
        return False

    def _volume(self) -> Optional[int]:
        """The playing device's volume; None when nothing plays or it can't be changed."""
        client = self._client()
        playback = client.get_current_playback() if client is not None else None
        if not playback or not playback.get("is_playing"):
            return None
        device = playback.get("device") or {}
        volume = device.get("volume_percent")
        if volume is None or device.get("supports_volume") is False:
            return None
        return int(volume)

    def _set_volume(self, level: int) -> bool:
        client = self._client()
        if client is None:
            return False
        ok, message, _data = client.control("volume", level)
        if not ok:
            logger.info("Audio ducking couldn't set the Spotify volume: %s", message)
        return bool(ok)

    def duck(self) -> bool:
        if self._saved:
            return True  # still turned down from the alert before
        original = self._volume()
        if not original:
            return False
        if self._last_restore is not None:
            at, before = self._last_restore
            if self._clock() - at < _LAG_S and _close(original, before["ducked"]):
                original = before["original"]  # Spotify hasn't caught up with the restore yet
        ducked = round(original * self.settings.level / 100)
        if original - ducked <= _SAME_VOLUME:
            return False
        self._saved = {"original": original, "ducked": ducked}
        self._store()
        if self._set_volume(ducked):
            return True
        self._forget()
        return False

    def restore(self) -> bool:
        """Put the volume back. True when there is nothing left to restore."""
        saved = dict(self._saved)
        if not saved:
            return True
        client = self._client()
        if client is None:
            return False
        playback = client.get_current_playback()
        device = (playback or {}).get("device") or {}
        volume = device.get("volume_percent")
        if volume is None:
            return False  # no device right now: keep the saved volume for later
        # The original counts too: after a short alert Spotify may not report the lower one yet.
        if _close(int(volume), saved["ducked"]) or _close(int(volume), saved["original"]):
            if not self._set_volume(saved["original"]):
                return False
            self._last_restore = (self._clock(), saved)
        self._forget()
        return True

    def _forget(self) -> None:
        self._saved = {}
        self._store()

    # -- start and stop -----------------------------------------------------------------------

    def recover(self) -> None:
        """Restore a volume left turned down by a crash (does nothing otherwise)."""
        self.load()
        if self._saved:
            self._send("recover")

    def _recover(self) -> None:
        for _ in range(_RECOVER_TRIES):
            if self.restore() or self._closing.wait(_RECOVER_WAIT_S):
                return
            if not self._queue.empty():
                return  # an alert is playing: the normal path restores after it

    def close(self) -> None:
        """Restore now, on the caller's thread (app shutdown)."""
        self._closing.set()
        self._queue.put("closed")
        if self._saved:
            try:
                self.restore()
            except Exception:
                logger.debug("Ducking restore at shutdown failed", exc_info=True)


def _close(a: int, b: int) -> bool:
    return abs(a - b) <= _SAME_VOLUME


def _spotify_client() -> Any:
    from .spotify import get_spotify_client

    return get_spotify_client()


_ducker: Optional[AudioDucker] = None
_ducker_lock = HubSafeLock()


def get_audio_ducker() -> AudioDucker:
    global _ducker
    with _ducker_lock:
        if _ducker is None:
            _ducker = AudioDucker()
        return _ducker


def alert_started() -> None:
    try:
        get_audio_ducker().alert_started()
    except Exception:
        logger.debug("Audio ducking start skipped", exc_info=True)


def alert_finished() -> None:
    try:
        get_audio_ducker().alert_finished()
    except Exception:
        logger.debug("Audio ducking finish skipped", exc_info=True)
