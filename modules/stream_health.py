# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Stream health for the OBS dock (templates/stream_health.html).

One cached snapshot built from three sources, each refreshed at its own pace on a
background thread (never on the overlay server's request handler):

* OBS (every ~2 s): CPU, FPS, render/encoder lag, dropped frames, bitrate (from the
  stream's byte counter), stream/record/replay buffer/virtual camera state.
* Twitch (every 30 s): live state, viewers, uptime, title, category, next ad.
* This session (every 5 s): follows, subs, gift subs, bits, raids, tips, chat messages.

The dock asks with ``stream_health_request`` and gets the snapshot back; a request also
starts a refresh when one is due.
"""

from __future__ import annotations

import logging
import threading
import time
from datetime import datetime
from typing import Any, Callable, Dict, Optional

from .hub_safe_lock import HubSafeLock

logger = logging.getLogger(__name__)

OBS_EVERY_S = 1.5
SESSION_EVERY_S = 5.0
TWITCH_EVERY_S = 30.0

# Session totals: (key, statistics event types, "count" or "amount")
SESSION_ROWS = (
    ("follows", ("follow",), "count"),
    ("subs", ("sub", "resub"), "count"),
    ("gift_subs", ("giftsub",), "amount"),
    ("bits", ("bit",), "amount"),
    ("raids", ("raid",), "count"),
    ("donations", ("donation",), "amount"),
    ("chat", ("chat_message",), "count"),
)


def _num(value: Any, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _timestamp(value: Any) -> Optional[float]:
    """Unix seconds from a Helix value (unix number/string or RFC3339)."""
    if value in (None, "", 0, "0"):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        pass
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


class StreamHealth:
    def __init__(self, clock: Callable[[], float] = time.monotonic, wall: Callable[[], float] = time.time) -> None:
        self.clock, self.wall = clock, wall
        self._lock = HubSafeLock()
        self._refreshing = False
        self._due = {"obs": 0.0, "session": 0.0, "twitch": 0.0}
        self._prev_bytes: Optional[tuple] = None  # (monotonic, outputBytes)
        self.obs: Dict[str, Any] = {"connected": False}
        self.twitch: Dict[str, Any] = {"connected": False}
        self.session: Dict[str, Any] = {}

    # -- snapshot -------------------------------------------------------------------

    def snapshot(self) -> Dict[str, Any]:
        with self._lock:
            twitch = dict(self.twitch)
            now = self.wall()
            started = twitch.get("started_at")
            twitch["uptime_s"] = int(now - started) if twitch.get("live") and started else 0
            next_ad = twitch.get("next_ad_at")
            twitch["next_ad_in_s"] = int(next_ad - now) if next_ad and next_ad > now else None
            return {"obs": dict(self.obs), "twitch": twitch, "session": dict(self.session), "now": now}

    def request(self) -> Dict[str, Any]:
        """The current snapshot; starts a background refresh when one is due."""
        self.refresh_in_background()
        return self.snapshot()

    def refresh_in_background(self) -> None:
        with self._lock:
            if self._refreshing or not any(self.clock() >= t for t in self._due.values()):
                return
            self._refreshing = True
        threading.Thread(target=self._refresh_guarded, name="StreamHealth", daemon=True).start()

    def _refresh_guarded(self) -> None:
        try:
            self.refresh()
        except Exception:
            logger.debug("stream health refresh failed", exc_info=True)
        finally:
            with self._lock:
                self._refreshing = False

    def refresh(self) -> None:
        now = self.clock()
        if now >= self._due["obs"]:
            self._due["obs"] = now + OBS_EVERY_S
            self._set("obs", self._read_obs())
        if now >= self._due["session"]:
            self._due["session"] = now + SESSION_EVERY_S
            self._set("session", self._read_session())
        if now >= self._due["twitch"]:
            self._due["twitch"] = now + TWITCH_EVERY_S
            self._start_twitch_read()

    def _set(self, part: str, value: Optional[Dict[str, Any]]) -> None:
        if value is None:
            return
        with self._lock:
            setattr(self, part, value)

    # -- OBS ------------------------------------------------------------------------

    def _read_obs(self) -> Dict[str, Any]:
        from .obs_service import obs_service

        if not obs_service.is_connected():
            self._prev_bytes = None
            return {"connected": False}
        try:
            res = obs_service.enqueue_obs_request("__health_stats__", {}).result(timeout=4.0)
        except Exception:
            return {"connected": True, "error": "OBS didn't answer"}
        if not (isinstance(res, tuple) and res and res[0] and isinstance(res[2], dict)):
            return {"connected": True, "error": str(res[1] if isinstance(res, tuple) and len(res) > 1 else "")}
        return self.obs_from_raw(res[2])

    def obs_from_raw(self, raw: Dict[str, Any]) -> Dict[str, Any]:
        stats = raw.get("stats") or {}
        stream = raw.get("stream") or {}
        record = raw.get("record") or {}
        streaming = bool(stream.get("outputActive"))
        kbps = None
        if streaming:
            now, total = self.clock(), _num(stream.get("outputBytes"))
            prev = self._prev_bytes
            if prev and now > prev[0] and total >= prev[1]:
                kbps = round((total - prev[1]) * 8 / 1000 / (now - prev[0]))
            self._prev_bytes = (now, total)
        else:
            self._prev_bytes = None

        def pct(skipped: Any, total: Any) -> float:
            t = _num(total)
            return round(100.0 * _num(skipped) / t, 2) if t > 0 else 0.0

        return {
            "connected": True,
            "cpu": round(_num(stats.get("cpuUsage")), 1),
            "memory_mb": round(_num(stats.get("memoryUsage"))),
            "disk_free_mb": round(_num(stats.get("availableDiskSpace"))),
            "fps": round(_num(stats.get("activeFps")), 1),
            "render_ms": round(_num(stats.get("averageFrameRenderTime")), 2),
            "render_missed_pct": pct(stats.get("renderSkippedFrames"), stats.get("renderTotalFrames")),
            "encoder_skipped_pct": pct(stats.get("outputSkippedFrames"), stats.get("outputTotalFrames")),
            "streaming": streaming,
            "reconnecting": bool(stream.get("outputReconnecting")),
            "stream_dropped": int(_num(stream.get("outputSkippedFrames"))),
            "stream_dropped_pct": pct(stream.get("outputSkippedFrames"), stream.get("outputTotalFrames")),
            "congestion": round(_num(stream.get("outputCongestion")), 2),
            "stream_timecode": str(stream.get("outputTimecode") or ""),
            "kbps": kbps,
            "recording": bool(record.get("outputActive")),
            "record_paused": bool(record.get("outputPaused")),
            "record_timecode": str(record.get("outputTimecode") or ""),
            "replay_buffer": raw.get("replay_buffer"),
            "virtual_cam": raw.get("virtual_cam"),
            "scene": str(raw.get("scene") or ""),
        }

    # -- this session -----------------------------------------------------------------

    def _read_session(self) -> Optional[Dict[str, Any]]:
        try:
            from . import spore_stats
            from .statistics_manager import get_statistics_manager

            start, end = spore_stats.period_range("session")
            summary = get_statistics_manager().get_date_range_summary(start, end) or {}
        except Exception:
            logger.debug("stream health: session totals failed", exc_info=True)
            return None
        return self.session_from_summary(summary)

    @staticmethod
    def session_from_summary(summary: Dict[str, Any]) -> Dict[str, Any]:
        out: Dict[str, Any] = {}
        for key, types, how in SESSION_ROWS:
            total = 0.0
            for t in types:
                row = summary.get(t) or {}
                total += _num(row.get("count" if how == "count" else "total_amount"))
            out[key] = int(total) if float(total).is_integer() else round(total, 2)
        out["unique_users"] = int(_num(summary.get("unique_users")))
        return out

    # -- Twitch ---------------------------------------------------------------------

    def _start_twitch_read(self) -> None:
        try:
            from . import twitch, web_engine

            api = getattr(twitch, "twitch_api", None)
            engine = web_engine.web_engine_instance
        except Exception:
            return
        if api is None or not getattr(api, "is_connected", False) or not getattr(api, "user_id", ""):
            self._set("twitch", {"connected": False})
            return
        if engine is None:
            return
        engine._submit_twitch_api_coro(self._read_twitch(api))

    async def _read_twitch(self, api: Any) -> None:
        uid = str(api.user_id)
        out: Dict[str, Any] = {"connected": True, "live": False}
        try:
            streams = await api.generic_api_call("https://api.twitch.tv/helix/streams", "GET",
                                                 params={"user_id": uid})
            self.apply_streams(out, streams)
        except Exception as exc:
            out["error"] = str(exc)[:200]
        try:
            ads = await api.generic_api_call("https://api.twitch.tv/helix/channels/ads", "GET",
                                             params={"broadcaster_id": uid})
            self.apply_ads(out, ads)
        except Exception:
            out["ads_unavailable"] = True  # needs the channel:read:ads permission (reconnect Twitch)
        self._set("twitch", out)

    @staticmethod
    def apply_streams(out: Dict[str, Any], data: Any) -> None:
        rows = data.get("data") if isinstance(data, dict) else None
        row = rows[0] if isinstance(rows, list) and rows and isinstance(rows[0], dict) else None
        if not row:
            return
        out.update(live=True, viewers=int(_num(row.get("viewer_count"))), title=str(row.get("title") or ""),
                   game=str(row.get("game_name") or ""), started_at=_timestamp(row.get("started_at")))

    @staticmethod
    def apply_ads(out: Dict[str, Any], data: Any) -> None:
        rows = data.get("data") if isinstance(data, dict) else None
        row = rows[0] if isinstance(rows, list) and rows and isinstance(rows[0], dict) else None
        if not row:
            return
        out.update(next_ad_at=_timestamp(row.get("next_ad_at")), ad_seconds=int(_num(row.get("duration"))),
                   snoozes=int(_num(row.get("snooze_count"))))


_instance: Optional[StreamHealth] = None
_instance_lock = HubSafeLock()


def get_stream_health() -> StreamHealth:
    global _instance
    with _instance_lock:
        if _instance is None:
            _instance = StreamHealth()
        return _instance
