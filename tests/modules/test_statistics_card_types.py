# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""What a card's query gets: date range, services, hidden viewers and shared readings."""

from __future__ import annotations

import sys
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import pytest  # noqa: E402

from _statistics_env import add_events, make_env  # noqa: E402
from modules.statistics_card_types import CardData, CardSpec, Choice, Item, Query  # noqa: E402
from modules.statistics_insights import preset_range  # noqa: E402


@pytest.fixture
def mgr(tmp_path, monkeypatch):
    env = make_env(tmp_path, monkeypatch)
    m = env.make()
    yield m
    env.close()


SPEC = CardSpec("x", "X", "star", "leaders", lambda q: CardData(), rows=10, platforms=("twitch", "kick"),
                choices=(Choice("scope", "Count", (("chat", "Chat"), ("all", "All"))),))


def query(mgr, item=Item("x"), have=("twitch", "kick"), **kw):
    return Query(mgr, SPEC, item, preset_range("30d"), kw.pop("comparing", True), have, **kw)


def test_content_is_rows_numbers_or_anything_above_zero():
    assert not CardData().has_content and not CardData(labels=["a"], values=[0, 0]).has_content
    assert CardData(values=[0, 1]).has_content and CardData(facts=[("a", "0", "")]).has_content
    assert CardData(special=[]).has_content


def test_rows_and_options_fall_back_to_the_card_s_own(mgr):
    assert query(mgr).limit == 10 and query(mgr, Item("x", rows=3)).limit == 3
    assert query(mgr).option("scope") == "chat" and query(mgr).option("unknown") == ""
    assert query(mgr, Item("x", options=(("scope", "all"),))).option("scope") == "all"
    assert query(mgr, Item("x", options=(("scope", "bogus"),))).option("scope") == "chat"


def test_a_card_can_have_its_own_date_range(mgr):
    assert query(mgr).rng.days == 30
    own = query(mgr, Item("x", range="7d"), comparing=False)
    assert own.rng.days == 7 and own.comparing
    mgr.increment_twitch_messages("Ann")
    mgr._flush_pending_events()
    everything = query(mgr, Item("x", range="all"))
    assert not everything.comparing and everything.previous_summary() is None and everything.previous_series() is None
    assert everything.rng.start.date() == datetime.now().date()


def test_only_connected_and_chosen_services_count(mgr):
    now = time.time()
    add_events(mgr, *(("Ann", "chat_message", 1, now, platform) for platform in ("twitch", "kick", "youtube")))

    def chat(**kw):
        return query(mgr, **kw).summary()["types"].get("chat_message", {}).get("count", 0)

    assert chat() == 2 and chat(have=("twitch", "kick", "youtube")) == 3
    assert chat(item=Item("x", platforms=("kick",))) == 1
    # The chosen service was disconnected: the card shows the others instead of nothing.
    assert chat(item=Item("x", platforms=("kick",)), have=("twitch",)) == 1
    assert query(mgr, Item("x", platforms=("kick",))).platforms == ("kick",)


def test_cards_with_the_same_range_and_services_share_a_reading(mgr):
    memo, reads = {}, []

    def read():
        reads.append(1)
        return len(reads)

    assert query(mgr, memo=memo).once("k", read) == 1 and query(mgr, memo=memo).once("k", read) == 1
    assert query(mgr, Item("x", range="7d"), memo=memo).once("k", read) == 2
    assert query(mgr, Item("x", platforms=("kick",)), memo=memo).once("k", read) == 3
    assert query(mgr).once("k", read) == 4


def test_hidden_viewers_are_left_out_of_rankings(mgr):
    now = time.time()
    for name in ("Ann", "Ann", "NightBot"):
        add_events(mgr, (name, "chat_message", 1, now, "twitch"), (name, "prediction_win", 5, now - 400 * 86400, "twitch"))
    q = query(mgr, hidden=["nightbot"])
    assert [r["username"] for r in q.leaders(("chat_message",), "count")] == ["Ann"]
    assert [(r["username"], r["value"]) for r in q.all_time_leaders(("prediction_win",), "sum")] == [("Ann", 10)]


def test_all_time_leaders_without_any_event(mgr):
    assert query(mgr).all_time_leaders(("prediction_win",), "sum") == []
