# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""The Clips cards."""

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
from modules import clip_stats  # noqa: E402
from modules.statistics_card_types import Item, Query  # noqa: E402
from modules.statistics_cards_clips import CLIP_CARDS, NOBODY, READING  # noqa: E402
from modules.statistics_insights import preset_range  # noqa: E402

BY_KEY = {spec.key: spec for spec in CLIP_CARDS}


@pytest.fixture
def mgr(tmp_path, monkeypatch):
    env = make_env(tmp_path, monkeypatch)
    m = env.make()
    yield m
    env.close()


def read(mgr, key, hidden=(), rng="all", **item):
    spec = BY_KEY[key]
    return spec.query(Query(mgr, spec, Item(key, **item), preset_range(rng), True, ("twitch",), hidden=hidden))


def test_cards_without_clips_say_they_are_being_read(mgr):
    for key in BY_KEY:
        data = read(mgr, key)
        assert not data.has_content and data.empty == NOBODY and data.note == READING, key


def test_what_the_cards_show(mgr, monkeypatch):
    twitch, now = ClipTwitch(monkeypatch, mgr), time.time()
    mgr.viewers.resolve("Ann", user_id="7", login="ann", platform="twitch")
    for views, title in ((5, "one"), (7, "")):
        twitch.add(now, "7", "Ann", views=views, title=title)
    twitch.add(now, "9", "Bo", views=100, title="wow", game="34")
    clip_stats.run(twitch.context)

    def rows(key, *fields, **more):
        return [tuple(r[f] for f in ("username", "value", *fields)) for r in read(mgr, key, **more).rows]

    assert rows("clip_top", "viewer") == [("wow", 100, False), ("Untitled clip", 7, False), ("one", 5, False)]
    top = read(mgr, "clip_top").rows[0]
    assert top["url"].startswith("https://clips.twitch.tv/") and top["detail"].startswith("Bo · ")
    assert rows("clip_best", "detail", "viewer") == [("Bo", 100, "wow", False), ("Ann", 7, "", True)]
    assert rows("clip_makers") == [("Ann", 2), ("Bo", 1)] and read(mgr, "clip_makers").total == 3
    assert rows("clip_makers", hidden=("Ann",)) == [("Bo", 1)] and rows("clip_views", rows=1) == [("Bo", 100)]
    assert rows("clip_categories") == [("Game 33", 2), ("Game 34", 1)] and sum(read(mgr, "clip_time").values) == 3
    facts = {f[0]: f[1] for f in read(mgr, "clip_numbers").facts}
    assert facts["Views"] == "112" and facts["People who clipped"] == "2" and facts["Most views on one clip"] == "100"
    assert read(mgr, "clip_top").note == ""
