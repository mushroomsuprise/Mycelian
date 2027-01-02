# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""The Community cards and the cards about support."""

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
from _streams_env import importer, session  # noqa: E402
from modules import channel_history, chat_words, statistics_services as services, statistics_store as store  # noqa: E402
from modules.statistics_card_types import Item, Query  # noqa: E402
from modules.statistics_cards_community import COMMUNITY_CARDS, SUPPORT_CARDS  # noqa: E402
from modules.statistics_insights import preset_range  # noqa: E402

BY_KEY = {spec.key: spec for spec in COMMUNITY_CARDS + SUPPORT_CARDS}
DAY = 86400.0
T0 = time.time() - 12 * DAY


@pytest.fixture(autouse=True)
def words_on(monkeypatch):
    monkeypatch.setattr(chat_words, "counting_words", lambda: True)


@pytest.fixture
def mgr(tmp_path, monkeypatch):
    env = make_env(tmp_path, monkeypatch)
    m = env.make()
    yield m
    env.close()


def read(mgr, key, have=tuple(services.NAMES), rng="30d", hidden=(), **item):
    spec = BY_KEY[key]
    return spec.query(Query(mgr, spec, Item(key, **item), preset_range(rng), True, have, hidden=hidden))


def rows(data, *fields):
    return [tuple(r.get(f) for f in ("username", *fields)) for r in data.rows]


def test_cards_without_data_say_so(mgr):
    for key in BY_KEY:
        data = read(mgr, key)
        assert not data.has_content and data.empty, key
    assert "No finished streams" in read(mgr, "regulars").empty


def test_loyalty_cards(mgr, monkeypatch):
    add_events(mgr, *[("Ann", "chat_message", 1, T0 + n * DAY + 60, "twitch") for n in range(9)],
               *[("Bo", "chat_message", 1, T0 + n * DAY + 60, "twitch") for n in range(3)])
    importer(monkeypatch, mgr)(*[session(T0 + n * DAY, 1) for n in range(9)])
    assert rows(read(mgr, "regulars"), "value", "text") == [("Ann", 9, "9 of 9"), ("Bo", 3, "3 of 9")]
    assert rows(read(mgr, "attendance_runs"), "value", "detail") == [("Ann", 9, "Still going"), ("Bo", 3, "")]
    assert rows(read(mgr, "lapsed"), "value") == [("Bo", 3)] and read(mgr, "lapsed", hidden=("Bo",)).empty.startswith("None of your regulars")
    assert read(mgr, "regulars", have=("kick",)).rows == []


def test_new_viewers(mgr):
    now = time.time()
    mgr.viewers.resolve("Old", platform="twitch", when=now - 300 * DAY)
    for name in ("N1", "N2"):
        mgr.viewers.resolve(name, platform="twitch", when=now - DAY)
    add_events(mgr, *[(n, "chat_message", 1, now, "twitch") for n in ("Old", "N1", "N2")])
    split = read(mgr, "new_returning")
    assert rows(split, "value") == [("Returning", 1), ("New", 2)] and split.total == 3
    newest = read(mgr, "newest", rows=1)
    assert len(newest.rows) == 1 and newest.note == "And 1 more."
    assert sum(read(mgr, "new_over_time").values) == 2


def test_chat_cards(mgr, monkeypatch):
    add_events(mgr, ("Ann", "chat_message", 1, time.time(), "twitch"))
    today = preset_range("today").start.date().isoformat()
    store.write(mgr, lambda c: c.execute("INSERT INTO chat_words VALUES (?, 'twitch', 'speedrun', 4)", (today,)))
    assert read(mgr, "busy_minutes").rows[0]["value"] == 1
    assert rows(read(mgr, "top_words"), "value", "viewer") == [("speedrun", 4, False)]
    monkeypatch.setattr(chat_words, "counting_words", lambda: False)
    assert read(mgr, "top_words").note == "Counting words is switched off."


def test_support_cards(mgr):
    def event(kind, name, amount=0, unit="", label="", platform="twitch"):
        mgr.record_event(kind, username=name, amount=amount, unit=unit, alert_name=label, platform=platform)

    event("donation", "Ann", 5, "EUR", platform="streamlabs")
    event("donation", "Ann", 9, "USD", platform="streamlabs")
    event("donation", "Bo", 20, "USD", platform="streamlabs")
    event("raid", "Cy", 40)
    event("raid", "Cy", 15)
    event("kicks", "Kim", 100, platform="kick")
    event("giftsub_received", "Di", 1)
    event("sub", "Di", 0, "1")
    event("resub", "Ed", 30, "3")
    event("sub", "Fay", 0, "Prime")
    event("point_redeem", "Ed", 50, label="Hydrate")
    mgr._flush_pending_events()
    tippers = read(mgr, "top_tippers")
    assert rows(tippers, "text") == [("Bo", "$20.00"), ("Ann", "$9.00 + \u20ac5.00")] and "USD" in tippers.sub
    assert rows(read(mgr, "tips_currency"), "text", "detail") == [("USD", "$29.00", "2 tips"), ("EUR", "\u20ac5.00", "1 tip")]
    assert rows(read(mgr, "biggest_raids"), "value") == [("Cy", 40)] and rows(read(mgr, "top_kicks"), "value") == [("Kim", 100)]
    assert rows(read(mgr, "gifts_received"), "value") == [("Di", 1)] and rows(read(mgr, "sub_months"), "value") == [("Ed", 30)]
    assert dict(rows(read(mgr, "sub_tiers"), "value")) == {"Tier 1": 1, "Tier 3": 1, "Prime": 1} and read(mgr, "sub_tiers").total == 3
    assert rows(read(mgr, "rewards"), "value", "detail") == [("Hydrate", 1, "50 points")]


def test_upgrades_charity_and_jewels(mgr):
    def event(kind, name, amount, unit="", platform="twitch"):
        mgr.record_event(kind, username=name, amount=amount, unit=unit, platform=platform)

    event("sub_upgrade", "Ann", 1, "prime")
    event("sub_upgrade", "Bo", 1, "gift")
    event("sub_upgrade", "Cy", 1, "prime")
    event("charity", "Ann", 10, "USD")
    event("charity", "Bo", 5, "USD")
    event("jewels", "Kim", 100, platform="youtube")
    mgr._flush_pending_events()
    upgrades = read(mgr, "sub_upgrades")
    assert rows(upgrades, "value") == [("From Prime", 2), ("From a gifted sub", 1)] and upgrades.total == 3
    assert rows(read(mgr, "charity"), "text", "detail") == [("USD", "$15.00", "2 donations")]
    assert rows(read(mgr, "top_jewels"), "value") == [("Kim", 100)]
    assert read(mgr, "sub_tiers").total == 0  # an upgrade isn't counted as a new sub


def test_hype_record(mgr):
    store.save_state(mgr, channel_history.HYPE_STATE, {"level": 6, "total": 12850, "when": T0})
    assert [f[:2] for f in read(mgr, "hype_record").facts] == [("Highest level", "6"), ("Points in that train", "12,850")]
