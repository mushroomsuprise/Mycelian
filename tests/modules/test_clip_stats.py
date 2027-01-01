# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Reading every clip from Twitch, and the questions about them."""

from __future__ import annotations

import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import pytest  # noqa: E402

from _clips_env import ClipTwitch  # noqa: E402
from _statistics_env import make_env  # noqa: E402
from modules import clip_stats as cs, statistics_store as store  # noqa: E402
from modules.statistics_insights import preset_range  # noqa: E402

DAY = 86400.0


@pytest.fixture
def mgr(tmp_path, monkeypatch):
    env = make_env(tmp_path, monkeypatch)
    m = env.make()
    yield m
    env.close()


@pytest.fixture
def twitch(mgr, monkeypatch):
    return ClipTwitch(monkeypatch, mgr)


def count(mgr):
    return store.read(mgr, "SELECT COUNT(*) FROM clips")[0][0]


def test_every_clip_is_read_past_twitchs_limit(mgr, twitch):
    now = time.time()
    for i in range(1500):
        twitch.add(now - 400 * DAY - i * 3600, views=i)
    for i in range(30):
        twitch.add(now - i * DAY)
    assert cs.run(twitch.context) is None
    assert count(mgr) == 1530 and cs.ClipReader(mgr, preset_range("all")).complete
    # The next time only the recent ones are asked for.
    twitch.calls.clear()
    cs.run(twitch.context)
    assert [path for path, _q in twitch.calls] == ["/clips"]


def test_an_interrupted_reading_goes_on_where_it_stopped(mgr, twitch):
    now = time.time()
    for i in range(10):
        twitch.add(now - i * 200 * DAY)
    twitch.fail_after = 5
    assert cs.run(twitch.context) == cs.RETRY_S
    left = store.state(mgr, cs.STATE)["left"]
    assert left < now - 300 * DAY and 0 < count(mgr) < 10 and not cs.ClipReader(mgr, preset_range("all")).complete
    twitch.fail_after = None
    twitch.calls.clear()
    assert cs.run(twitch.context) is None
    assert count(mgr) == 10
    asked = [dict(q) for path, q in twitch.calls if path == "/clips"]
    assert all(q["ended_at"] <= cs._iso(left) for q in asked[1:])


def test_views_grow_and_deleted_clips_go_away(mgr, twitch, monkeypatch):
    now = time.time()
    for i in range(4):
        twitch.add(now - 300 * DAY, title=f"clip {i}", views=5)
    cs.run(twitch.context)
    twitch.clips.pop()
    twitch.clips[0]["view_count"] = 50
    monkeypatch.setattr(cs, "FULL_EVERY_S", 0)
    cs.run(twitch.context)
    top = cs.ClipReader(mgr, preset_range("all")).top(9)
    assert len(top) == 3 and (top[0]["title"], top[0]["views"]) == ("clip 0", 50)
    # Nearly all gone at once looks like a fault: keep them.
    twitch.clips.clear()
    cs.run(twitch.context)
    assert count(mgr) == 3


def test_without_twitch_it_waits_and_keeps_what_it_has(mgr, twitch):
    twitch.add(time.time())
    cs.run(twitch.context)
    twitch.down = True
    assert cs.run(twitch.context) == cs.RETRY_S and count(mgr) == 1
    twitch.channel = ""
    assert cs.run(twitch.context) == cs.WAIT_FOR_TWITCH_S
    twitch.channel, twitch.down = "42", False
    twitch.stop.set()
    assert cs.run(twitch.context) is None


def test_another_account_has_its_own_clips(mgr, twitch):
    twitch.add(time.time())
    cs.run(twitch.context)
    twitch.channel = "43"
    twitch.clips.clear()
    cs.run(twitch.context)
    assert cs.ClipReader(mgr, preset_range("all")).totals()["clips"] == 0
    twitch.channel = "42"
    twitch.add(time.time())
    cs.run(twitch.context)
    assert cs.ClipReader(mgr, preset_range("all")).totals()["clips"] == 1


def test_makers_follow_the_viewer_not_the_name(mgr, twitch):
    now = time.time()
    mgr.viewers.resolve("AnnNew", user_id="7", login="annnew", platform="twitch")
    alt = mgr.viewers.resolve("AnnAlt", user_id="8", login="annalt", platform="twitch")
    twitch.add(now, "7", "AnnOld", views=10, title="small")
    twitch.add(now, "7", "AnnNew", views=90, title="big")
    twitch.add(now, "8", "AnnAlt", views=5)
    twitch.add(now, "9", "Stranger", views=40, title="odd")
    cs.run(twitch.context)
    reader = cs.ClipReader(mgr, preset_range("30d"))
    found = {p["username"]: (p["clips"], p["views"], p["best"], p["title"], p["known"]) for p in reader.makers()}
    assert found == {"AnnNew": (2, 100, 90, "big", True), "AnnAlt": (1, 5, 5, "A clip", True), "Stranger": (1, 40, 40, "odd", False)}
    assert [c["by"] for c in reader.top(2)] == ["AnnNew", "Stranger"] and len(reader.top(9, creators=["7"])) == 2
    assert {p["username"] for p in reader.makers(hidden=["stranger", "annalt"])} == {"AnnNew"}
    mgr.viewers.combine(mgr.viewers.by_id("twitch", "7"), alt)
    assert sorted(cs.twitch_ids(mgr, "annnew")) == ["7", "8"] and cs.twitch_ids(mgr, "nobody") == []
    assert {p["username"]: p["clips"] for p in reader.makers()} == {"AnnNew": 3, "Stranger": 1}


def test_ranges_categories_and_time(mgr, twitch):
    now = time.time()
    twitch.add(now, game="33", views=3)
    twitch.add(now, game="33")
    twitch.add(now - 500 * DAY, game="404", duration=10.0)
    cs.run(twitch.context)
    everything = cs.ClipReader(mgr, preset_range("all"))  # there are no events at all: clips still reach back
    assert everything.totals() == {"clips": 3, "views": 5, "seconds": 70.0, "best": 3}
    assert everything.categories(5) == [("Game 33", "https://static-cdn.jtvnw.net/ttv-boxart/33-104x144.jpg", 2), ("No category", "", 1)]
    assert sum(everything.over_time()[1]) == 3 and len(everything.over_time()[0]) > 70
    assert cs.ClipReader(mgr, preset_range("30d")).totals()["clips"] == 2
