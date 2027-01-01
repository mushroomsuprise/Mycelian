# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""The list of statistics cards and today's Overview and Leaderboards queries."""

from __future__ import annotations

import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import pytest  # noqa: E402

from _statistics_env import add_events, make_env  # noqa: E402
from modules import statistics_cards as cards  # noqa: E402
from modules import statistics_services as services  # noqa: E402
from modules.statistics_card_types import SECTIONS, VIEWS, WIDTHS, Item, Query  # noqa: E402
from modules.statistics_insights import EVENT_TYPES, METRICS, preset_range  # noqa: E402

BY_KEY = cards.by_key()


@pytest.fixture
def mgr(tmp_path, monkeypatch):
    env = make_env(tmp_path, monkeypatch)
    m = env.make()
    yield m
    env.close()


def read(mgr, key, have=services.CHAT, comparing=True, extra=None, **item):
    spec = BY_KEY[key]
    return spec.query(Query(mgr, spec, Item(key, **item), preset_range("30d"), comparing, have, extra=extra))


def seed(mgr):
    now = time.time()
    add_events(
        mgr, ("Ann", "chat_message", 1, now, "twitch"), ("Ann", "chat_message", 1, now, "twitch"), ("Kim", "chat_message", 1, now, "kick"),
        ("Bo", "bit", 500, now, "twitch"), ("Cy", "bit", 100, now, "twitch"), ("Cy", "watch_streak", 9, now, "twitch"))


def test_every_card_is_complete():
    keys = [s.key for s in cards.CARDS]
    assert len(keys) == len(set(keys))
    sections = {key for key, *_rest in SECTIONS}
    for s in cards.CARDS:
        assert s.section in sections and s.width in WIDTHS and s.title and s.icon, s.key
        assert set(s.views) <= set(VIEWS) and (s.views or s.special), s.key
        assert set(s.needs) <= set(services.NAMES) and set(s.platforms) <= set(services.CHAT), s.key
        for choice in s.choices:
            assert len(choice.options) > 1 and len(dict(choice.options)) == len(choice.options), s.key
    for _key, _kicker, _icon, types, agg, unit in cards.SPOTLIGHT_PICKS:
        assert set(types or ()) <= set(EVENT_TYPES) and agg in ("count", "sum", "max") and unit
    assert "giveaway_draw_complete" not in cards.MOST_ACTIVE_TYPES


def test_every_card_can_be_read_without_any_data(mgr):
    for spec in cards.CARDS:
        assert read(mgr, spec.key, have=set(services.NAMES), view=spec.views[0] if spec.views else "") is not None


def test_cards_need_one_of_their_services():
    assert cards.usable(BY_KEY["top_cheerers"], {"twitch"}) and not cards.usable(BY_KEY["top_cheerers"], {"kick"})
    assert cards.usable(BY_KEY["raiders"], {"kick"}) and not cards.usable(BY_KEY["raiders"], set())
    assert cards.usable(BY_KEY["giveaway_entries"], set())


def test_headline_numbers_follow_the_connected_services():
    assert cards.metrics_for(()) == list(METRICS)
    kick = [m.key for m in cards.metrics_for({"kick"})]
    assert "kicks" in kick and "viewers" in kick and "bits" not in kick and "donations" not in kick
    assert "kicks" not in [m.key for m in cards.metrics_for({"twitch"})]
    assert "donations" in [m.key for m in cards.metrics_for({"twitch", "streamlabs"})]
    assert set(cards.METRIC_NEEDS) <= {m.key for m in METRICS}


def test_leaderboards_rank_the_chosen_number_of_viewers(mgr):
    seed(mgr)
    data = read(mgr, "top_cheerers")
    assert [(r["username"], r["value"]) for r in data.rows] == [("Bo", 500), ("Cy", 100)] and data.unit == "bits"
    assert len(read(mgr, "top_cheerers", rows=1).rows) == 1


def test_a_donut_knows_the_whole(mgr):
    seed(mgr)
    assert read(mgr, "top_cheerers", rows=1, view="donut").total == 600
    assert read(mgr, "top_chatters", rows=1, view="donut").total == 3
    assert read(mgr, "top_cheerers", rows=1).total == 0
    # A longest streak is not part of anything.
    assert "donut" not in BY_KEY["watch_streaks"].views and "donut" in BY_KEY["top_chatters"].views


def test_spotlight_picks_and_filters(mgr):
    seed(mgr)
    picks = {kicker: rows for kicker, _icon, rows, _unit in read(mgr, "spotlight").special}
    assert picks["Most active viewer"][0]["value"] == 2 and picks["Biggest supporter (bits)"][0]["username"] == "Bo"
    assert picks["Top gifter"] == []
    narrowed = read(mgr, "spotlight", extra={"spotlight_hidden": ["chat"], "spotlight_active_types": ("watch_streak",)}).special
    assert "Top chatter" not in [p[0] for p in narrowed] and narrowed[0][2][0]["username"] == "Cy"


def test_tiles_say_which_dates_have_something_only_when_the_range_is_empty(mgr):
    assert read(mgr, "tiles").special["log"]["total_rows"] == 0
    seed(mgr)
    tiles = read(mgr, "tiles", comparing=False).special
    assert tiles["log"] is None and tiles["prev"] is None and tiles["summary"]["total_events"] == 6
    assert read(mgr, "trend").special["prev_series"] is not None


def test_the_heatmap_counts_chat_or_everything(mgr):
    seed(mgr)
    assert sum(map(sum, read(mgr, "heatmap").special)) == 3
    assert sum(map(sum, read(mgr, "heatmap", options=(("scope", "all"),)).special)) == 6
