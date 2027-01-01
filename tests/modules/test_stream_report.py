# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""The stream report's numbers, first-time chatters, new regulars, moments and announcement."""

from __future__ import annotations

import sqlite3
from types import SimpleNamespace

import pytest

from modules import stream_report as sr
from modules import stream_sessions as ss
from modules.statistics_insights import Insights
from modules.viewer_directory import create_tables

DAY = 86400.0
T0 = 1_760_000_000.0


class Manager:
    _stats_db_initialized = True

    def __init__(self, path):
        self.path = path

    def _get_stats_db_connection(self, flush_events=True):
        return sqlite3.connect(self.path)

    def _return_stats_db_connection(self, conn):
        conn.close()

    def get_highlights_for_export(self, start, end, exclude_users=()):
        return {"total_events": 1, "top_chat_messages": []}, "event_log"


def stream(n, **extra):
    return {"id": f"s{n}", "started": T0 + n * DAY, "ended": T0 + n * DAY + 7200, "platforms": ["twitch"], "changes": [],
            "clips": [], "markers": [], "viewers": {}, "totals": {}, **extra}


@pytest.fixture
def env(tmp_path, monkeypatch):
    path = tmp_path / "s.db"
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE user_events (id INTEGER PRIMARY KEY, username TEXT, event_type TEXT, amount REAL, "
                 "alert_name TEXT, timestamp REAL, username_lower TEXT)")
    create_tables(conn.cursor())
    conn.commit()

    def add(n, name, kind="chat_message", amount=1):
        conn.execute("INSERT INTO user_events (username, event_type, amount, timestamp, username_lower) VALUES (?,?,?,?,?)",
                     (name, kind, amount, T0 + n * DAY + 60, name.lower()))
        conn.commit()

    past = []
    monkeypatch.setattr(sr, "_insights", lambda: Insights(Manager(path)))
    monkeypatch.setattr(sr, "hidden_viewers", lambda: ["BotName"])
    monkeypatch.setattr(ss, "history", lambda: sorted(past, key=lambda s: -s["started"]))
    yield SimpleNamespace(add=add, past=past)
    conn.close()


def test_numbers_are_compared_with_the_last_stream(env):
    env.past.append(stream(0, totals={"chat": 2.0, "bits": 50.0}, viewers={"sum": 20, "n": 2, "peak": 12}))
    for _ in range(3):
        env.add(1, "Ann")
    env.add(1, "Ann", "bit", 100)
    env.add(1, "botname")
    r = sr.build(stream(1, viewers={"sum": 30, "n": 2, "peak": 18}))
    tiles = {t["key"]: t for t in r["tiles"]}
    assert (tiles["average"]["value"], tiles["average"]["change"]) == (15, 50.0) and tiles["peak"]["previous"] == 12
    assert tiles["chat"]["value"] == 4 and tiles["chat"]["change"] == 100.0 and tiles["bits"]["change"] == 100.0
    assert "raids" not in tiles and tiles["follows"]["value"] == 0
    assert [(b["title"], [x["username"] for x in b["rows"]]) for b in r["boards"]] == [("Top chatters", ["Ann"]), ("Top cheerers", ["Ann"])]


def test_the_first_stream_has_nothing_to_compare(env):
    env.add(1, "Ann")
    r = sr.build(stream(1))
    assert r["last"] is None and all(t["previous"] is None and t["change"] is None for t in r["tiles"])
    assert r["first_timers"] == [] and r["new_regulars"] == [] and not r["regulars_ready"]
    assert "average" not in {t["key"] for t in r["tiles"]}


def test_saved_totals_stand_in_for_a_cleared_event_log(env):
    r = sr.build(stream(1, totals={"chat": 9.0}))
    assert {t["key"]: t["value"] for t in r["tiles"]}["chat"] == 9


def test_first_timers_and_new_regulars(env):
    env.past.extend(stream(n) for n in range(4))
    for n in (1, 2, 4):
        env.add(n, "Regular")  # third of the last five: becomes one now
    for n in (0, 1, 2, 4):
        env.add(n, "Already")  # was one before this stream
    env.add(3, "Second")
    env.add(4, "second")
    env.add(4, "NewFace")
    r = sr.build(stream(4))
    assert r["first_timers"] == ["NewFace"] and r["new_regulars"] == ["Regular"]


def test_viewer_counts_say_twitch_when_streaming_elsewhere_too(env):
    r = sr.build(stream(1, platforms=["twitch", "kick"], viewers={"sum": 5, "n": 1, "peak": 5}))
    assert [t["label"] for t in r["tiles"][:2]] == ["Average Twitch viewers", "Peak Twitch viewers"]


def test_moments_are_one_list_by_time():
    s = stream(0, changes=[{"t": T0 - 5, "title": "Hi", "category": "Chess"}], markers=[{"t": T0 + 90, "text": ""}],
               clips=[{"t": T0 + 30, "title": "", "url": "https://c", "by": "Al"}])
    assert [(m["kind"], m["at"], m["text"], m["detail"]) for m in sr.moments(s)] == [
        ("change", 0, "Hi", "Chess"), ("clip", 30, "Clip", "by Al"), ("marker", 90, "Marker", "")]


def test_the_image_covers_exactly_the_stream(env, monkeypatch):
    from modules import statistics_export

    env.add(1, "Ann")
    seen = {}
    monkeypatch.setattr(statistics_export, "render_highlights_image",
                        lambda h, start, end, **k: seen.update(k, start=start.timestamp(), end=end.timestamp()) or "picture")
    s = stream(1)
    assert sr.image(s, sr.build(s), "Me", None) == "picture"
    assert (seen["start"], seen["end"]) == (s["started"], s["ended"]) and sum(seen["extra"]["activity_values"]) == 1
    monkeypatch.setattr(Manager, "get_highlights_for_export", lambda *a, **k: ({}, "lifetime"))
    assert sr.image(s, sr.build(s), "Me", None) is None


@pytest.mark.parametrize("opens,ended_ago,shown", [(True, 60, 1), (False, 60, 0), (True, 90000, 0)])
def test_announce_opens_the_window_only_right_after_the_stream(monkeypatch, opens, ended_ago, shown):
    import time

    from modules import notification_engine
    from modules.uiwindows import stream_report_ui

    notes, windows = [], []
    monkeypatch.setattr(notification_engine, "notify", lambda *a, **k: notes.append((a, k)))
    monkeypatch.setattr(stream_report_ui, "show_report", windows.append)
    monkeypatch.setattr(sr, "opens_by_itself", lambda: opens)
    ended = time.time() - ended_ago
    sr.announce({"id": "s1", "started": ended - 3660, "ended": ended})
    assert len(windows) == shown and "1 h 1 min" in notes[0][0][0]
    notes[0][1]["actions"][0]["fn"]()
    assert windows[-1] == "s1"


def test_emotes_and_time_per_category(env, monkeypatch):
    from modules import statistics_highlights

    monkeypatch.setattr(statistics_highlights, "top_emotes", lambda mgr, span, have: [{"username": "Kappa", "count": 4, "picture": ""}])
    session = stream(5, categories=[{"t": T0 + 5 * DAY, "platform": "twitch", "id": "1", "name": "Celeste"},
                                    {"t": T0 + 5 * DAY + 1800, "platform": "twitch", "id": "2", "name": "Chatting"},
                                    {"t": T0 + 5 * DAY, "platform": "kick", "id": "9", "name": "chatting"}])
    report = sr.build(session)
    assert report["emotes"][0]["username"] == "Kappa"
    assert [(c["username"], c["minutes"], c["text"]) for c in report["categories"]] == [("Chatting", 120, "2 h 0 min"), ("Celeste", 30, "30 min")]
    monkeypatch.setattr(statistics_highlights, "top_emotes", lambda *a: 1 / 0)
    assert sr.build(stream(6))["emotes"] == [] and sr.build(stream(6))["categories"] == []
