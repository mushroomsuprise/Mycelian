# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Ad manager engine: warnings, breaks, snooze and run."""

from __future__ import annotations

import asyncio

import pytest

from modules import ad_manager as am
from modules import chatbot_lookups as cl
from modules import database_manager


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


@pytest.fixture
def store(monkeypatch):
    data = {}
    monkeypatch.setattr(database_manager, "set_data", lambda path, value: data.update({path: value}) or True)
    monkeypatch.setattr(database_manager, "get_data_checked", lambda path: (data.get(path), True))
    return data


# ------------------------------------------------------------------ ad manager


@pytest.fixture
def ads(store, monkeypatch):
    m = am.AdManager(clock=Clock())
    m.said, m.banners, m.emits = [], [], []
    monkeypatch.setattr(m, "_say", lambda text: m.said.append(text) if text else None)
    monkeypatch.setattr(m, "_banner", lambda text: m.banners.append(text))
    monkeypatch.setattr(m, "_emit", lambda: m.emits.append(m.snapshot()))
    m.load()
    m.settings.enabled = True
    return m


def test_warning_once_per_ad_then_break_and_end(ads):
    t = ads._clock
    ads.update_schedule(True, t.t + 300, 90, 3)
    ads.tick()
    assert ads.state == am.IDLE and ads.said == []
    t.t += 250  # 50 s to go: inside the 60 s warning window
    ads.tick()
    assert ads.state == am.WARNING and ads.said == ["Ad break in 50 seconds! Grab a drink, we'll be right back."]
    t.t += 5
    ads.tick()
    assert len(ads.said) == 1  # warned once for this ad
    ads.settings.start_message = "Ads for {seconds} s"
    ads.on_ad_break_begin(90)
    assert ads.state == am.BREAK and ads.said[-1] == "Ads for 90 s"
    snap = ads.snapshot()
    assert snap["break_left"] == 90 and snap["state"] == "break"
    t.t += 30  # an overlay that loads now still knows how long the break is
    assert (ads.snapshot()["break_left"], ads.snapshot()["break_seconds"]) == (60, 90)
    t.t -= 30
    t.t += 91
    ads.tick()
    assert ads.state == am.IDLE and ads.said[-1] == "Ads are over, welcome back!"


def test_a_schedule_read_before_the_snooze_doesnt_warn_again(ads, monkeypatch):
    t = ads._clock
    t.t = 1_798_500_000.0
    old, new = t.t + 40, t.t + 340

    async def helix(method, url, params=None, **kw):
        from datetime import datetime, timezone

        return 200, {"data": [{"snooze_count": 1, "snooze_refresh_at": "2026-12-29T08:32:18Z",
                               "next_ad_at": datetime.fromtimestamp(new, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}]}

    monkeypatch.setattr(cl, "helix_request", helix)
    monkeypatch.setattr(cl, "broadcaster_id", lambda: "1")
    ads.update_schedule(True, old, 90, 2)
    ads.tick()
    assert ads.state == am.WARNING and len(ads.said) == 1
    asyncio.run(ads._snooze())
    ads.update_schedule(True, old, 90, 2)  # stream health still has the answer from before
    ads.tick()
    assert ads.state == am.IDLE and len(ads.said) == 1
    assert (ads.next_ad_at, ads.snoozes) == (new, 1)
    t.t += 290
    ads.update_schedule(True, new, 90, 1)
    ads.tick()
    assert ads.state == am.WARNING and len(ads.said) == 2  # the snoozed ad gets its own warning
    ads.update_schedule(True, new - 5, 90, 1)  # long after the snooze an earlier ad is real
    assert ads.next_ad_at == new - 5


def test_no_warning_offline_banner_and_disabled(ads):
    t = ads._clock
    ads.update_schedule(False, t.t + 30, 60, 1)
    ads.tick()
    assert ads.state == am.IDLE and ads.said == []
    ads.settings.banner = True
    ads.settings.warn_message = "Ads in {minutes} min"
    ads.update_schedule(True, t.t + 30, 60, 1)
    ads.tick()
    assert ads.said == ["Ads in 1 min"] and ads.banners == ["Ads in 1 min"]
    ads.settings.enabled = False
    ads.on_ad_break_begin(30)
    assert ads.state != am.BREAK


def test_settings_round_trip_and_fill():
    assert am._fill("{seconds}s / {minutes}m", 150) == "150s / 2m"
    s = am.settings_from_dict({"warn_seconds": 30, "nope": 1})
    assert s.warn_seconds == 30 and not s.enabled


def test_snooze_and_run_send_to_twitch(ads, monkeypatch):
    calls = []

    async def fake(method, url, params=None, json_data=None, headers=None):
        calls.append((method, url.rsplit("/helix", 1)[1], params, json_data))
        return 200, {"data": [{"next_ad_at": "2026-11-28T20:00:00Z", "snooze_count": 2}]}

    monkeypatch.setattr(cl, "helix_request", fake)
    monkeypatch.setattr(cl, "broadcaster_id", lambda: "b1")
    asyncio.run(ads._snooze())
    assert calls[-1][:3] == ("POST", "/channels/ads/schedule/snooze", {"broadcaster_id": "b1"})
    assert ads.snoozes == 2 and ads.next_ad_at and "Snoozed" in ads.message
    asyncio.run(ads._run_ad(90))
    assert calls[-1][1] == "/channels/commercial" and calls[-1][3] == {"broadcaster_id": "b1", "length": 90}


def test_control_without_server_and_length_rounding(ads, monkeypatch):
    from modules import web_engine

    monkeypatch.setattr(web_engine, "web_engine_instance", None)
    assert ads.control("snooze")["ok"] is False
    submitted = []

    class Engine:
        def _submit_twitch_api_coro(self, coro):
            submitted.append(coro)
            coro.close()

    monkeypatch.setattr(web_engine, "web_engine_instance", Engine())
    assert ads.control("run", 100) == {"ok": True, "length": 90}
    assert ads.control("snooze") == {"ok": True}
    assert ads.control("nope")["ok"] is False
    assert len(submitted) == 2


def test_ad_warning_and_break_end_fire_connector_triggers(ads, monkeypatch):
    from modules import connector_integration

    seen = []
    monkeypatch.setattr(connector_integration, "emit_twitch_event", lambda et, fields=None: seen.append((et, fields)))
    t = ads._clock
    ads.update_schedule(True, t.t + 50, 90, 2)
    ads.tick()
    ads.tick()
    assert seen == [("twitch_ad_warning", {"seconds_left": 50, "ad_seconds": 90, "snoozes": 2})]
    ads.on_ad_break_begin(90)
    t.t += 91
    ads.tick()
    assert seen[-1] == ("twitch_ad_break_end", {"duration_seconds": 90})
