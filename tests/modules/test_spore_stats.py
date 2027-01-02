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


# ---------------------------------------------------------------- leaving names out

def test_names_are_left_out_before_the_limit(monkeypatch):
    from modules import stream_report

    asked = []

    def top(start, end, event_type=None, limit=10, without=()):
        asked.append(list(without))
        return [dict(r) for r in ROWS.get(event_type, []) if r["username"].lower() not in {w.lower() for w in without}][:limit]

    monkeypatch.setattr(statistics_manager, "get_statistics_manager", lambda: SimpleNamespace(get_top_users_in_range=top))
    monkeypatch.setattr(stream_report, "hidden_viewers", lambda: ["Cy"])
    rows = ss.handle_path("statistics/leaderboard/bits/all/1?without=%40Ann%2C%20nobody")["data"]
    assert rows == [{"rank": 1, "username": "bo", "value": 100}]
    assert asked == [["Ann", "nobody"]]
    assert [r["username"] for r in ss.handle_path("statistics/leaderboard/subs/all?hidden=1")["data"]] == ["Bo"]
    sections = ss.handle_path("statistics/credits/all?without=dee&hidden=1")["data"]["sections"]
    assert [s["key"] for s in sections] == ["subscribers", "cheerers"] and sections[0]["names"] == ["Bo"]


# ---------------------------------------------------------------- latest, top and recent

@pytest.fixture
def stored(monkeypatch):
    """The newest stored alerts, as the alert system keeps them."""
    from modules import alertutils

    alerts = [
        {"alert_id": "a5", "alert_type": "bit", "username": "Ann", "amt_cheered": 250, "message": "hi", "timestamp": 50.0},
        {"alert_id": "a4", "alert_type": "follow", "username": "Test", "timestamp": 40.0, "is_test": True},
        {"alert_id": "a3", "alert_type": "giftsub", "username": "Anonymous", "anonymous": True, "gift_qty": 5, "tier": 1000, "timestamp": 30.0},
        {"alert_id": "a2", "alert_type": "follow", "username": "Dee", "timestamp": 20.0},
        {"alert_id": "a1", "alert_type": "donation", "username": "Gus", "donation_amount": 12.5, "currency": "EUR", "timestamp": 10.0},
    ]
    monkeypatch.setattr(alertutils.alert_state_manager, "get_stored_alerts_since", lambda cutoff, limit=None: [dict(a) for a in alerts][:limit])
    return alerts


def test_recent_alerts_look_like_live_ones(stored):
    rows = ss.handle_path("statistics/recent/any/10")["data"]
    assert [r["alert_id"] for r in rows] == ["a5", "a3", "a2", "a1"], "newest first, without the test"
    cheer = rows[0]
    assert (cheer["username"], cheer["amt_cheered"], cheer["message"], cheer["timestamp"]) == ("Ann", 250, "hi", 50.0)
    assert "is_replay" not in cheer and "original_alert_id" not in cheer
    assert rows[3]["amount"] == 12.5
    assert [r["alert_id"] for r in ss.recent_alerts(["follow", "bit"], 1)] == ["a5"]
    assert [r["alert_id"] for r in ss.handle_path("statistics/recent/follow,donation/5")["data"]] == ["a2", "a1"]


def _latest_from(monkeypatch, row):
    asked = []
    monkeypatch.setattr(statistics_manager, "get_statistics_manager",
                        lambda: SimpleNamespace(get_latest_event=lambda types: asked.append(types) or row))
    return asked


def test_latest_reads_the_statistics(monkeypatch, stored):
    asked = _latest_from(monkeypatch, {"username": "Mia", "amount": 3.0, "unit": "", "timestamp": 99.0})
    assert ss.handle_path("statistics/latest/sub")["data"] == {"username": "Mia", "amount": 3, "currency": "", "timestamp": 99.0}
    assert asked == [("sub", "resub")]
    _latest_from(monkeypatch, {"username": "", "amount": None, "unit": "EUR", "timestamp": 9.0})
    assert ss.latest("donation") == {"username": "Anonymous", "amount": 0, "currency": "EUR", "timestamp": 9.0}


def test_latest_falls_back_to_the_stored_alerts(monkeypatch, stored):
    _latest_from(monkeypatch, None)
    assert ss.latest("bit")["amount"] == 250 and ss.latest("giftsub")["username"] == "Anonymous" and ss.latest("giftsub")["amount"] == 5
    assert ss.latest("donation") == {"username": "Gus", "amount": 12.5, "currency": "EUR", "timestamp": 10.0}
    assert ss.handle_path("statistics/latest/raid") == {"data": None, "path": "statistics/latest/raid"}
    assert ss.handle_path("statistics/latest/nonsense")["data"] is None and ss.handle_path("statistics/latest")["data"] is None


def test_top_leaves_out_anonymous_and_hidden_viewers(monkeypatch):
    from modules import stream_report

    people = [{"username": n, "event_count": 1, "total_amount": a} for n, a in (("Anonymous", 900), ("Hidden", 800), ("Ann", 700))]

    def top(start, end, event_type=None, limit=10, without=()):
        gone = {w.lower() for w in without}
        return [p for p in people if p["username"].lower() not in gone][:limit]

    monkeypatch.setattr(statistics_manager, "get_statistics_manager", lambda: SimpleNamespace(get_top_users_in_range=top))
    monkeypatch.setattr(stream_report, "hidden_viewers", lambda: ["Hidden"])
    assert ss.handle_path("statistics/top/bits/month")["data"] == {"username": "Ann", "amount": 700}
    people.clear()
    assert ss.handle_path("statistics/top/gift_subs/bogus")["data"] is None


def test_a_failed_read_is_an_error_not_an_empty_answer(monkeypatch):
    def broken():
        raise RuntimeError("db gone")

    monkeypatch.setattr(statistics_manager, "get_statistics_manager", broken)
    answer = ss.handle_path("statistics/latest/follow")
    assert "data" not in answer and answer["error"] and answer["path"] == "statistics/latest/follow"
