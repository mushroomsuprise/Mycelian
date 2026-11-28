# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Tests for modules/spore_stats.py: leaderboards and credits for overlays."""

from __future__ import annotations

import sys
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pytest  # noqa: E402

from modules import spore_stats as ss  # noqa: E402
from modules import statistics_manager  # noqa: E402

ROWS = {
    "bit": [{"username": "Ann", "event_count": 2, "total_amount": 500}, {"username": "bo", "event_count": 1, "total_amount": 100}],
    "sub": [{"username": "Bo", "event_count": 1, "total_amount": 1}],
    "resub": [{"username": "bo", "event_count": 2, "total_amount": 12}, {"username": "Cy", "event_count": 1, "total_amount": 3}],
    "follow": [{"username": "Dee", "event_count": 1, "total_amount": 0}],
}


@pytest.fixture
def stats(monkeypatch):
    calls = []

    def top(start, end, event_type=None, limit=10):
        calls.append((event_type, start, end, limit))
        return [dict(r) for r in ROWS.get(event_type, [])][:limit]

    monkeypatch.setattr(statistics_manager, "get_statistics_manager", lambda: SimpleNamespace(get_top_users_in_range=top))
    return calls


def test_periods():
    now = datetime(2026, 11, 28, 15, 30).timestamp()  # a Saturday
    assert ss.period_range("today", now)[0] == datetime(2026, 11, 28).timestamp()
    assert ss.period_range("week", now)[0] == datetime(2026, 11, 23).timestamp()  # Monday
    assert ss.period_range("month", now)[0] == datetime(2026, 11, 1).timestamp()
    assert ss.period_range("all", now) == (0.0, now)
    assert ss.period_range("session", now)[0] == ss.session_started()


def test_leaderboard_sums_and_merges_names(stats):
    assert ss.leaderboard("bits", "all", 5) == [{"rank": 1, "username": "Ann", "value": 500},
                                               {"rank": 2, "username": "bo", "value": 100}]
    # subs counts sub + resub events, merging names case-insensitively
    assert ss.leaderboard("subs", "all", 5) == [{"rank": 1, "username": "Bo", "value": 3},
                                               {"rank": 2, "username": "Cy", "value": 1}]
    assert ss.leaderboard("bits", "all", 1) == [{"rank": 1, "username": "Ann", "value": 500}]
    assert ss.leaderboard("chat", "all") == []
    assert ss.leaderboard("nonsense", "all")[0]["username"] == "Ann"  # unknown metric -> bits


def test_credits_sections(stats):
    out = ss.credits("all")
    keys = [sec["key"] for sec in out["sections"]]
    assert keys == ["followers", "subscribers", "cheerers"]
    cheers = out["sections"][2]
    assert cheers["names"] == ["Ann", "bo"] and cheers["amounts"] == [500, 100]
    assert out["sections"][0]["amounts"] == []  # followers show no amounts


def test_handle_path(stats):
    assert ss.handle_path("counters/x") is None and ss.handle_path("statistics/session") is None
    lb = ss.handle_path("statistics/leaderboard/bits/today/1")
    assert lb["path"] == "statistics/leaderboard/bits/today/1" and len(lb["data"]) == 1
    assert ss.handle_path("statistics/leaderboard/bits/bogus")["data"][0]["username"] == "Ann"  # bad period -> session
    assert ss.handle_path("statistics/credits/week")["data"]["period"] == "week"


def test_handle_path_failure_returns_empty(monkeypatch):
    def broken():
        raise RuntimeError("db gone")

    monkeypatch.setattr(statistics_manager, "get_statistics_manager", broken)
    assert ss.handle_path("statistics/leaderboard/bits/all")["data"] == []
    assert ss.handle_path("statistics/credits/all")["data"]["sections"] == []
