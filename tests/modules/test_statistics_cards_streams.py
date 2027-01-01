# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""The Streams and Categories cards."""

from __future__ import annotations

import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import pytest  # noqa: E402

from datetime import datetime, timedelta  # noqa: E402

from _statistics_env import make_env  # noqa: E402
from _streams_env import importer, session  # noqa: E402
from modules import channel_history, statistics_services as services  # noqa: E402
from modules.statistics_card_types import Item, Query  # noqa: E402
from modules.statistics_cards_streams import CATEGORY_CARDS, NO_STREAMS, STREAM_CARDS, duration  # noqa: E402
from modules.statistics_insights import preset_range  # noqa: E402

BY_KEY = {spec.key: spec for spec in STREAM_CARDS + CATEGORY_CARDS}


@pytest.fixture
def mgr(tmp_path, monkeypatch):
    env = make_env(tmp_path, monkeypatch)
    m = env.make()
    yield m
    env.close()


@pytest.fixture
def keep(mgr, monkeypatch):
    return importer(monkeypatch, mgr)


def read(mgr, key, have=services.CHAT, rng="all", **item):
    spec = BY_KEY[key]
    return spec.query(Query(mgr, spec, Item(key, **item), preset_range(rng), True, have))


def facts(data):
    return {f[0]: (f[1], f[2]) for f in data.facts}


def monday(weeks_ago, hour=18, day=0):
    now = datetime.now()
    start = (now - timedelta(days=now.weekday() + 7 * weeks_ago)).replace(hour=hour, minute=0, second=0, microsecond=0)
    return (start + timedelta(days=day)).timestamp()


def seed(keep):
    keep(session(monday(3), 2, [(0, "twitch", "1", "Celeste")], viewers=[(0, 10), (1, 20)], totals={"chat": 100, "follows": 1, "viewers": 9, "bits": 5}),
         session(monday(2, 20, 2), 4, [(0, "twitch", "1", "Celeste"), (1, "twitch", "2", "Chatting")], viewers=[(0, 40), (2, 60)],
                 totals={"chat": 300, "follows": 4, "viewers": 30}),
         session(monday(1), 1, [(0, "kick", "8", "Chess")], ("kick",), totals={"chat": 50, "kicks": 9}))


def test_cards_without_streams_say_so(mgr):
    for key in BY_KEY:
        data = read(mgr, key)
        assert not data.has_content and data.empty, key
    assert read(mgr, "stream_numbers").empty == NO_STREAMS


def test_numbers_weigh_viewers_by_time(mgr, keep):
    seed(keep)
    found = facts(read(mgr, "stream_numbers"))
    assert found["Streams"][0] == "3" and found["Time live"][0] == "7 h 0 min" and found["Days with a stream"][0] == "3"
    assert found["Average viewers"][0] == "38" and found["Most viewers"][0] == "60" and found["Hours watched"][0] == "230"
    kick = facts(read(mgr, "stream_numbers", have=("kick",)))
    assert kick["Streams"][0] == "1" and "Average viewers" not in kick


def test_hours_and_viewers_over_time(mgr, keep):
    seed(keep)
    hours = read(mgr, "stream_hours")
    assert sum(hours.values) == 7 and hours.dated
    assert read(mgr, "stream_viewers").values == [15, 50]
    assert sum(read(mgr, "stream_hours", rng="today").values) == 0


def test_best_day_and_time(mgr, keep):
    seed(keep)
    days = read(mgr, "stream_weekdays")
    assert days.labels[2] == "Wednesday" and days.values[:3] == [15, 0, 50] and days.sub == "Best: Wednesday, from 1 stream"
    chat = read(mgr, "stream_weekdays", options=(("measure", "chat"),))
    assert chat.values[0] == 75 and chat.unit == "messages per stream"
    starts = read(mgr, "stream_starts")
    assert starts.labels == ["18:00", "19:00", "20:00"] and starts.values == [15, 0, 50]


def test_records(mgr, keep):
    seed(keep)
    rows = {r["username"]: r["text"] for r in read(mgr, "stream_records").rows}
    assert rows["Longest stream"] == "4 h 0 min" and rows["Most viewers"] == "60" and rows["Most chat messages"] == "300"
    assert rows["Most weeks in a row with a stream"] == "3" and rows["Most Kicks"] == "9" and rows["Most bits"] == "5"
    assert "Most bits" not in {r["username"] for r in read(mgr, "stream_records", have=("kick",)).rows}


def test_categories(mgr, keep):
    seed(keep)
    time_in = read(mgr, "category_time")
    assert [(r["username"], r["value"], r["text"]) for r in time_in.rows] == [
        ("Celeste", 3.0, "3 h 0 min"), ("Chatting", 3.0, "3 h 0 min"), ("Chess", 1.0, "1 h 0 min")] and time_in.total == 7
    assert [(r["username"], r["value"]) for r in read(mgr, "category_streams", rows=1).rows] == [("Celeste", 2)]
    assert [(r["username"], r["value"]) for r in read(mgr, "category_viewers").rows] == [("Chatting", 60), ("Celeste", 23)]
    assert read(mgr, "category_last").rows[0]["username"] == "Chess" and read(mgr, "category_follows").rows == []
    found = facts(read(mgr, "category_numbers"))
    assert found["Different categories"][0] == "3" and found["Streamed only once"][0] == "2" and found["Categories per stream"][0] == "1.3"
    assert [r["username"] for r in read(mgr, "category_time", have=("kick",)).rows] == ["Chess"]


def test_followers_add_services_and_carry_on_between_samples(mgr):
    now = time.time()
    for platform, days, value in (("twitch", 5, 100), ("twitch", 1, 110), ("youtube", 3, 1000)):
        channel_history.note_total(mgr, platform, "followers", value, now - days * 86400)
    data = read(mgr, "followers")
    assert data.values == [100, 100, 1100, 1100, 1110, 1110] and data.sub == "1,110 now, +10 in this range" and not data.from_zero
    week = read(mgr, "followers", rng="7d")
    assert week.values == data.values and len(read(mgr, "followers", rng="today").labels) >= 1
    assert read(mgr, "followers", have=("twitch",)).values[-1] == 110
    assert read(mgr, "sub_totals").empty.startswith("Nothing known yet")


def test_duration():
    assert (duration(59), duration(3600), duration(5400)) == ("0 min", "1 h 0 min", "1 h 30 min")
