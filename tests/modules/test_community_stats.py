# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Who comes back, who is new, who supports."""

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
from modules import channel_history, community_stats as cs, statistics_store as store  # noqa: E402
from modules.statistics_insights import preset_range  # noqa: E402
from modules.viewer_directory import viewer_clause  # noqa: E402

ALL = preset_range("all")
DAY = 86400.0
T0 = time.time() - 12 * DAY


@pytest.fixture
def mgr(tmp_path, monkeypatch):
    env = make_env(tmp_path, monkeypatch)
    m = env.make()
    yield m
    env.close()


@pytest.fixture
def ten(mgr, monkeypatch):
    """Ten streams. Ann: all, Bo: 0-3, Cy: 2, 3 and 9, Kim (Kick): 9."""
    def at(name, *numbers, platform="twitch"):
        return [(name, "chat_message", 1, T0 + n * DAY + 60, platform) for n in numbers]

    add_events(mgr, *at("Ann", *range(10)), *at("Bo", 0, 1, 2, 3), *at("Cy", 2, 3, 9), *at("Kim", 9, platform="kick"))
    importer(monkeypatch, mgr)(*[session(T0 + n * DAY, 1, platforms=("twitch", "kick")) for n in range(10)])
    return channel_history.streams(mgr, ALL, ("twitch",))


def test_attendance_runs_and_lapsed_regulars(mgr, ten):
    people = {p.name: p for p in cs.attendance(mgr, ten, ("twitch",))}
    assert {n: p.at for n, p in people.items()} == {"Ann": list(range(10)), "Bo": [0, 1, 2, 3], "Cy": [2, 3, 9]}
    assert people["Ann"].longest_run() == (10, 9) and people["Cy"].longest_run() == (2, 3)
    assert [p.name for p in cs.lapsed(list(people.values()), 10)] == ["Bo"]
    assert cs.lapsed(list(people.values()), 8) == []  # four missed streams aren't enough
    both = {p.name for p in cs.attendance(mgr, ten, ("twitch", "kick"), hidden=["ann"])}
    assert both == {"Bo", "Cy", "Kim"}


def test_combined_viewers_share_their_attendance(mgr, ten):
    name = mgr.combine_viewers("Bo", "Cy")
    people = {p.name: p.at for p in cs.attendance(mgr, ten, ("twitch",))}
    assert people[name] == [0, 1, 2, 3, 9] and len(people) == 2
    keys = [v.key for v in mgr.viewers.group(mgr.viewers.find(name))]
    assert cs.streams_attended(mgr, keys) == (5, 10) and cs.streams_attended(mgr, []) == (0, 0)


def test_new_viewers_are_the_ones_first_seen_in_the_range(mgr):
    now = time.time()
    for name, first in (("Old", now - 90 * DAY), ("New", now - DAY)):
        mgr.viewers.resolve(name, platform="twitch", when=first)
    add_events(mgr, ("Old", "chat_message", 1, now, "twitch"), ("New", "chat_message", 1, now, "twitch"))
    assert {(n, new) for n, _since, new in cs.active(mgr, preset_range("7d"))} == {("Old", False), ("New", True)}
    assert cs.active(mgr, preset_range("7d"), without=("twitch",)) == [] and len(cs.active(mgr, preset_range("7d"), hidden=["old"])) == 1


def test_busiest_minutes(mgr):
    minute = (time.time() // 60) * 60 - 600
    add_events(mgr, *[("Ann", "chat_message", 1, minute + i, "twitch") for i in range(3)], ("Bo", "chat_message", 1, minute + 120, "twitch"))
    assert cs.busiest_minutes(mgr, preset_range("7d"), 5) == [(minute, 3), (minute + 120, 1)]


def test_tips_keep_their_currency(mgr):
    for name, amount, unit in (("Ann", 5, "EUR"), ("Ann", 7.5, "usd"), ("Bo", 20, "USD"), ("Cy", 3, "")):
        mgr.record_event("donation", username=name, amount=amount, unit=unit, platform="streamlabs")
    mgr._flush_pending_events()
    week = preset_range("7d")
    found = {name: dict(money) for name, money in cs.tippers(mgr, week)}
    assert found == {"Ann": {"EUR": 5.0, "USD": 7.5}, "Bo": {"USD": 20.0}}
    assert [n for n, _m in cs.tippers(mgr, week, hidden=["ANN"])] == ["Bo"] and cs.tippers(mgr, week, without=("streamlabs",)) == []


def test_by_label_and_active_hour(mgr):
    for reward in ("Hydrate", "Hydrate", "Pet"):
        mgr.record_event("point_redeem", username="Ann", amount=100, alert_name=reward, platform="twitch")
    mgr._flush_pending_events()
    assert cs.by_label(mgr, preset_range("7d"), ("point_redeem",), "alert_name") == [("Hydrate", 2, 200.0), ("Pet", 1, 100.0)]
    noon = time.mktime((2026, 1, 5, 12, 30, 0, 0, 0, -1))
    add_events(mgr, ("Ann", "chat_message", 1, noon, "twitch"))
    assert cs.active_hour(mgr, *viewer_clause(mgr.viewers, "Ann")) == 12 and cs.active_hour(mgr, *viewer_clause(mgr.viewers, "Zed")) is None
    assert store.since(mgr, "amounts")
