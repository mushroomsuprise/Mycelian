# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""What can be picked for the highlights image, and the numbers that go into it."""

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
from _streams_env import importer, session  # noqa: E402
from modules import channel_history, chat_stats, clip_stats, emote_stats, statistics_image_parts as parts  # noqa: E402
from modules.emote_catalog import EmoteCatalog  # noqa: E402
from modules.statistics_cards import CARDS  # noqa: E402
from modules.statistics_insights import METRICS, preset_range  # noqa: E402

ALL = ("twitch", "kick", "youtube", "streamlabs")
WEEK = preset_range("7d")


@pytest.fixture
def mgr(tmp_path, monkeypatch):
    env = make_env(tmp_path, monkeypatch)
    m = env.make()
    monkeypatch.setattr(emote_stats, "get_catalog", lambda: EmoteCatalog(tmp_path / "lists.json"))
    chat_stats.take()
    yield m
    env.close()


def keys(found):
    return [p.key for p in found]


# ----- what can be picked


def test_every_list_and_chart_of_the_tab_can_be_picked():
    cards = {s.key for s in CARDS if s.section != "lifetime" and not s.special}
    offered = set(keys(parts.lists(ALL))) | set(keys(parts.charts(ALL))) | {t.card for t in parts.TILES.values()}
    assert cards <= offered
    assert {m.key for m in METRICS} <= set(keys(parts.tiles(ALL)))
    assert len(keys(parts.charts(ALL))) == len(set(keys(parts.charts(ALL)))) and len(keys(parts.tiles(ALL))) == len(set(keys(parts.tiles(ALL))))
    assert set(parts.DEFAULT_LISTS) <= set(keys(parts.lists(ALL))) and set(parts.DEFAULT_TILES) <= set(keys(parts.tiles(ALL)))
    assert set(parts.SHORT) <= cards and {p.group for p in parts.lists(ALL)} == {"Categories", "Community", "Leaderboards", "Emotes", "Clips", "Streams"}


def test_services_that_are_not_connected_offer_nothing():
    assert not {"top_cheerers", "clip_top", "sub_upgrades"} & set(keys(parts.lists(("kick",)))) and "top_kicks" in keys(parts.lists(("kick",)))
    assert "clips" not in keys(parts.tiles(("kick",))) and "followers" not in keys(parts.charts(("kick",)))
    assert keys(parts.lists(())) == keys(parts.lists(ALL))  # nothing connected: everything


def test_choices_from_before_are_taken_over():
    old = {"export_hidden_boards": ["chatters", "points"], "export_hidden_kpis": ["bits"]}
    assert parts.chosen_lists(old, ALL) == ["top_cheerers", "top_gifters", "emote_top", "category_time"]
    assert parts.chosen_tiles(old, ALL) == ["viewers", "chat", "subs", "gifts"]
    assert parts.chosen_lists({}, ALL) == list(parts.DEFAULT_LISTS) and parts.chosen_lists({}, ("youtube",)) == ["top_chatters", "top_gifters", "emote_top"]


def test_picks_keep_their_order_and_everything_can_be_off():
    saved = parts.toggled([], ["top_chatters", "emote_top"], "regulars")
    assert saved == ["top_chatters", "emote_top", "regulars"]
    assert parts.toggled(saved, saved, "emote_top") == ["top_chatters", "regulars"]
    assert parts.toggled(["regulars"], ["regulars"], "regulars") == [parts.NONE]
    assert parts.chosen_lists({"export_lists": [parts.NONE], "export_hidden_boards": []}, ALL) == []
    assert parts.toggled([parts.NONE], [], "regulars") == ["regulars"]
    # A pick of a service that is gone for now is kept, and not shown.
    assert parts.toggled(["clip_top", "regulars"], ["regulars"], "top_words") == ["regulars", "top_words", "clip_top"]
    assert parts.chosen_lists({"export_lists": ["clip_top", "regulars", "gone"]}, ("kick",)) == ["regulars"]


def test_the_chart_falls_back_to_all_activity():
    assert parts.chosen_chart({}, ALL) == parts.ACTIVITY and parts.chosen_chart({"export_chart": ["followers"]}, ALL) == "followers"
    assert parts.chosen_chart({"export_chart": ["followers"]}, ("kick",)) == parts.ACTIVITY


# ----- the numbers


def seed(mgr, monkeypatch):
    now = time.time()
    mgr.record_event("kicks", "Kim", 50)
    mgr.note_chat_message("Kim", "[emote:1:Cat] [emote:1:Cat]", platform="kick", user_id="k")
    chat_stats.count(mgr)
    importer(monkeypatch, mgr)(session(now - 13 * 3600, 12.6, [(0, "twitch", "1", "Celeste")]))
    for days, total in ((2, 100), (0, 130)):
        channel_history.note_total(mgr, "twitch", "followers", total, now - days * 86400)
    twitch = ClipTwitch(monkeypatch, mgr)
    twitch.add(now - 60, "7", "Ann", views=50, title="wow")
    clip_stats.run(twitch.context)


def test_numbers_for_the_image(mgr, monkeypatch):
    seed(mgr, monkeypatch)
    monkeypatch.setattr(parts.statistics_highlights, "picture", lambda url: f"picture of {url}")
    reader = parts.Reader(mgr, WEEK, ALL)
    extra = parts.read(reader, ["kicks", "streams", "time_live", "followers", "clips", "hype_level"],
                       ["category_time", "emote_top", "clip_makers", "stream_records", "top_tippers"], "followers", {"kicks": 12.0})
    assert extra["tiles"] == [("Kicks", 50.0, 12.0, ""), ("Streams", "1", None, ""), ("Time live", "12 h", None, ""),
                              ("Followers", 130, None, "+30"), ("New clips", "1", None, "")]
    lists = {title: rows for title, rows, _key in extra["lists"]}
    assert lists["Time per category"][0]["short"] == "13 h" and lists["Who clips the most"][0]["username"] == "Ann"
    assert lists["Top emotes"][0]["image"].startswith("picture of https://") and "Records" in lists
    assert extra["empty"] == ["Best hype train level", "Top tippers"]
    assert extra["chart"]["line"] and extra["chart"]["values"][-1] == 130 and extra["chart"]["title"] == "Followers"


def test_charts(mgr, monkeypatch):
    seed(mgr, monkeypatch)
    reader = parts.Reader(mgr, WEEK, ALL)
    assert reader.chart(parts.ACTIVITY) is None
    chart = reader.chart("kicks")
    assert (chart["title"], chart["sub"], sum(chart["values"]), len(chart["labels"])) == ("Kicks", "per day", 50, 7)
    assert not reader.chart("stream_hours")["line"] and sum(reader.chart("stream_hours")["values"]) == 12.6


def test_one_card_that_fails_does_not_take_the_image_with_it(mgr, monkeypatch):
    monkeypatch.setattr(parts.Reader, "query", lambda self, key: 1 / 0)
    reader = parts.Reader(mgr, WEEK, ALL)
    extra = parts.read(reader, ["streams"], ["regulars"], "stream_hours", {})
    assert extra["tiles"] == [] and extra["lists"] == [] and extra["empty"] == ["Streams", "Your regulars"] and extra["chart"]["values"] == []


def test_hidden_viewers_stay_out(mgr):
    mgr.record_event("kicks", "Kim", 50)
    assert parts.Reader(mgr, WEEK, ALL, hidden=["kim"]).list("top_kicks") == ("Most Kicks given", [])
