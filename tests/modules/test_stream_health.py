# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Tests for modules/stream_health.py: OBS numbers, bitrate, session totals, Twitch parsing, refresh pacing."""

from __future__ import annotations

import asyncio
import concurrent.futures
import sys
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from modules import obs_service as obs_mod, stream_health as sh  # noqa: E402


class Clock:
    def __init__(self, t=100.0):
        self.t = t

    def __call__(self):
        return self.t


def raw(bytes_=0, active=True):
    return {
        "stats": {"cpuUsage": 12.345, "memoryUsage": 512.4, "availableDiskSpace": 40960, "activeFps": 59.94,
                  "averageFrameRenderTime": 1.234, "renderSkippedFrames": 3, "renderTotalFrames": 300,
                  "outputSkippedFrames": 0, "outputTotalFrames": 0},
        "stream": {"outputActive": active, "outputBytes": bytes_, "outputSkippedFrames": 20, "outputTotalFrames": 1000,
                   "outputCongestion": 0.1, "outputTimecode": "01:00:00.000"},
        "record": {"outputActive": True, "outputPaused": False, "outputTimecode": "00:10:00.000"},
        "replay_buffer": None, "virtual_cam": False, "scene": "Game",
    }


def test_obs_numbers_and_bitrate():
    clock = Clock()
    h = sh.StreamHealth(clock=clock)
    first = h.obs_from_raw(raw(1_000_000))
    assert first["kbps"] is None and first["cpu"] == 12.3 and first["fps"] == 59.9
    assert first["render_missed_pct"] == 1.0 and first["encoder_skipped_pct"] == 0.0
    assert first["stream_dropped_pct"] == 2.0 and first["stream_dropped"] == 20
    assert first["recording"] and first["replay_buffer"] is None and first["scene"] == "Game"
    clock.t += 2
    assert h.obs_from_raw(raw(1_000_000 + 1_500_000))["kbps"] == 6000  # 1.5 MB in 2 s
    assert h.obs_from_raw(raw(0, active=False))["kbps"] is None and h._prev_bytes is None


def test_session_totals():
    out = sh.StreamHealth.session_from_summary({
        "follow": {"count": 4}, "sub": {"count": 2}, "resub": {"count": 1}, "giftsub": {"count": 1, "total_amount": 5},
        "bit": {"count": 3, "total_amount": 700}, "donation": {"count": 1, "total_amount": 2.5},
        "chat_message": {"count": 120}, "unique_users": 30})
    assert out == {"follows": 4, "subs": 3, "gift_subs": 5, "bits": 700, "raids": 0, "donations": 2.5, "chat": 120,
                   "unique_users": 30}


def test_twitch_parsing_and_snapshot_countdowns():
    out = {"connected": True, "live": False}
    sh.StreamHealth.apply_streams(out, {"data": []})
    assert out["live"] is False
    sh.StreamHealth.apply_streams(out, {"data": [{"viewer_count": 42, "title": "Hi", "game_name": "Celeste",
                                                  "started_at": "2026-01-01T00:00:00Z"}]})
    sh.StreamHealth.apply_ads(out, {"data": [{"next_ad_at": "1767225900", "duration": 90, "snooze_count": 2}]})
    assert out["viewers"] == 42 and out["started_at"] == 1767225600.0 and out["next_ad_at"] == 1767225900.0
    h = sh.StreamHealth(wall=lambda: 1767225600.0 + 120)
    h.twitch = out
    snap = h.snapshot()["twitch"]
    assert snap["uptime_s"] == 120 and snap["next_ad_in_s"] == 180 and snap["snoozes"] == 2
    assert sh._timestamp("") is None and sh._timestamp("bad") is None


def test_read_twitch_marks_missing_ads_permission():
    class Api:
        user_id = "1"

        async def generic_api_call(self, url, method, params=None):
            if url.endswith("/ads"):
                raise RuntimeError("401 missing scope")
            return {"data": [{"viewer_count": 3}]}

    h = sh.StreamHealth()
    asyncio.run(h._read_twitch(Api()))
    assert h.twitch["live"] and h.twitch["viewers"] == 3 and h.twitch["ads_unavailable"] is True


def test_refresh_paces_each_source(monkeypatch):
    clock = Clock()
    h = sh.StreamHealth(clock=clock)
    calls = []
    monkeypatch.setattr(h, "_read_obs", lambda: calls.append("obs") or {"connected": True})
    monkeypatch.setattr(h, "_read_session", lambda: calls.append("session") or {"chat": 1})
    monkeypatch.setattr(h, "_start_twitch_read", lambda: calls.append("twitch"))
    h.refresh()
    clock.t += 2
    h.refresh()
    clock.t += 4
    h.refresh()
    assert calls == ["obs", "session", "twitch", "obs", "obs", "session"]
    assert h.snapshot()["session"] == {"chat": 1}


def test_request_starts_one_background_refresh(monkeypatch):
    h = sh.StreamHealth()
    started = []

    class T:
        def __init__(self, target, name, daemon):
            started.append(name)

        def start(self):
            pass

    monkeypatch.setattr(sh.threading, "Thread", T)
    h.request()
    h.request()  # still refreshing
    assert started == ["StreamHealth"]


def test_read_obs(monkeypatch):
    fut = concurrent.futures.Future()
    fut.set_result((True, None, raw(10)))
    fake = SimpleNamespace(is_connected=lambda: True, enqueue_obs_request=lambda op, args: fut)
    monkeypatch.setattr(obs_mod, "obs_service", fake)
    assert sh.StreamHealth()._read_obs()["connected"] is True
    bad = concurrent.futures.Future()
    bad.set_result((False, "boom", None))
    fake.enqueue_obs_request = lambda op, args: bad
    assert sh.StreamHealth()._read_obs() == {"connected": True, "error": "boom"}
    fake.is_connected = lambda: False
    assert sh.StreamHealth()._read_obs() == {"connected": False}
