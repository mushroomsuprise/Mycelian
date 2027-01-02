# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Streams, categories, attendance and totals that stay in the statistics."""

from __future__ import annotations

import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import pytest  # noqa: E402

from types import SimpleNamespace  # noqa: E402

from _statistics_env import add_events, make_env  # noqa: E402
from _streams_env import HOUR, importer, session  # noqa: E402
from modules import channel_history as ch, chatbot_lookups, kick_service, statistics_jobs, statistics_store as store, stream_sessions, viewer_conversion  # noqa: E402
from modules import statistics_services as services  # noqa: E402
from modules.statistics_insights import preset_range  # noqa: E402

ALL = preset_range("all")
T0 = time.time() - 5 * 86400
BOTH = ("twitch", "kick")


@pytest.fixture
def mgr(tmp_path, monkeypatch):
    env = make_env(tmp_path, monkeypatch)
    m = env.make()
    yield m
    env.close()


@pytest.fixture
def keep(mgr, monkeypatch):
    return importer(monkeypatch, mgr)


def test_streams_are_copied_once_and_again_after_they_went_on(mgr, keep):
    first = session(T0, 1, viewers=[(0, 10), (0.5, 20)], totals={"chat": 5})
    keep(first)
    found = ch.streams(mgr, ALL, BOTH)
    assert [(s.seconds, s.peak, s.average, s.totals, s.platforms) for s in found] == [(HOUR, 20, 15.0, {"chat": 5}, ["twitch"])]
    keep(session(T0, 2), session(T0 + 86400, 1))
    assert [s.seconds for s in ch.streams(mgr, ALL, BOTH)] == [2 * HOUR, HOUR] and ch.first_stream(mgr) == pytest.approx(T0)
    keep()  # gone from the app's own list: the statistics keep it
    assert len(ch.streams(mgr, ALL, BOTH)) == 2 and ch.streams(mgr, ALL, ("kick",)) == []
    assert len(ch.streams(mgr, preset_range("today"), BOTH)) == 0


def test_viewers_of_several_platforms_are_added_up():
    s = session(T0 - T0 % 300, 1, viewers=[(0, 10), (0.5, 20)], other={"kick": [(0.01, 5), (0.51, 40)]})
    assert ch.viewers(s) == (60, pytest.approx((15 + 60) / 2))
    assert ch.viewers(session(T0)) == (None, None)


def test_a_platform_stops_counting_when_its_stream_ends():
    start = T0 - T0 % 300
    hour = [i / 12 for i in range(12)]
    other = session(start, 4, viewers=[(h + n, 50) for n in range(4) for h in hour], other={"kick": [(h, 200) for h in hour]})
    assert ch.viewers(other) == (250, pytest.approx(100))
    switched = session(start, 2, viewers=[(h, 50) for h in hour], other={"kick": [(h + 1, 200) for h in hour]})
    assert ch.viewers(switched) == (200, pytest.approx(125))
    missed = session(start, 1, viewers=[(h, 50) for h in hour], other={"kick": [(h, 200) for h in hour if h != hour[5]]})
    assert ch.viewers(missed) == (250, pytest.approx(250))  # one question without an answer isn't the end


def test_two_categories_over_the_same_time_both_get_their_viewers(mgr, keep):
    keep(session(T0, 2, [(0, "twitch", "1", "Counter-Strike"), (0.05, "kick", "2", "Counter-Strike 2")], BOTH,
                 viewers=[(0.5, 10)], other={"kick": [(0.5, 30)]}))
    found = ch.categories(mgr, ch.streams(mgr, ALL, BOTH), BOTH)
    ch.add_viewers(mgr, found, BOTH)
    assert {c.name: c.average for c in found} == {"Counter-Strike": 40, "Counter-Strike 2": 40}


def test_category_spans_join_title_changes_and_keep_platforms_apart():
    s = session(T0, 3, [(0.1, "twitch", "", "Celeste"), (1, "twitch", "9", "Chatting"), (0.2, "kick", "5", "Celeste")], BOTH)
    spans = sorted((p, i, n, round((a - T0) / HOUR, 1), round((b - T0) / HOUR, 1)) for p, i, n, a, b in ch.category_spans(s))
    assert spans == [("kick", "5", "Celeste", 0, 3), ("twitch", "", "Celeste", 0, 1), ("twitch", "9", "Chatting", 1, 3)]
    old = session(T0, 2, changes=[{"t": T0 + 5, "title": "a", "category": "Celeste"}, {"t": T0 + HOUR, "title": "b", "category": "Celeste"}])
    assert ch.category_spans(old) == [("twitch", "", "Celeste", T0, T0 + 2 * HOUR)]


def test_categories_over_streams(mgr, keep):
    add_events(mgr, ("Ann", "follow", 1, T0 + 0.5 * HOUR, "twitch"), ("Bo", "follow", 1, T0 + 1.5 * HOUR, "twitch"), ("Cy", "follow", 1, T0 - 50, "twitch"))
    keep(session(T0, 3, [(0, "twitch", "1", "Celeste"), (1, "twitch", "2", "Chatting"), (0, "kick", "7", "celeste")], BOTH,
                 viewers=[(0.1, 10), (0.9, 30), (2, 50)], other={"kick": [(0.5, 4)]}),
         session(T0 + 86400, 2, [(0, "twitch", "1", "Celeste")]))
    found = {c.name: c for c in ch.categories(mgr, ch.streams(mgr, ALL, BOTH), BOTH)}
    celeste, chatting = found["Celeste"], found["Chatting"]
    # On Kick it was Celeste all three hours: both platforms together count once.
    assert (celeste.seconds, celeste.streams, celeste.longest) == (5 * HOUR, 2, 3 * HOUR) and chatting.seconds == 2 * HOUR
    twitch = {c.name: c for c in ch.categories(mgr, ch.streams(mgr, ALL, BOTH), ("twitch",))}
    assert twitch["Celeste"].seconds == 3 * HOUR
    cats = list(twitch.values())
    ch.add_viewers(mgr, cats, ("twitch",))
    ch.add_follows(mgr, cats, ())
    assert (twitch["Celeste"].average, twitch["Chatting"].average) == (20, 50)
    assert (twitch["Celeste"].follows, twitch["Chatting"].follows) == (1, 1)
    ch.add_viewers(mgr, [], BOTH)
    ch.add_follows(mgr, [], ())


def test_a_renamed_category_stays_one(mgr, keep):
    keep(session(T0, 1, [(0, "twitch", "1", "Old name")]), session(T0 + 86400, 1, [(0, "twitch", "1", "New name")]))
    store.write(mgr, lambda c: c.execute("UPDATE categories SET name = 'New name', picture = 'https://x/p.jpg'"))
    found = ch.categories(mgr, ch.streams(mgr, ALL, BOTH), BOTH)
    assert [(c.name, c.streams, c.picture) for c in found] == [("New name", 2, "https://x/p.jpg")]


def test_attendance_counts_who_was_there(mgr, keep, monkeypatch):
    add_events(mgr, ("Ann", "chat_message", 1, T0 + 10, "twitch"), ("Ann", "chat_message", 1, T0 + 50, "twitch"), ("Bo", "bit", 5, T0 + 20, "twitch"),
               ("Cy", "giftsub_received", 1, T0 + 20, "twitch"), ("Di", "chat_message", 1, T0 - 99, "twitch"))
    monkeypatch.setattr(viewer_conversion, "is_done", lambda m: False)
    assert keep(session(T0)) == 60.0 and store.read(mgr, "SELECT * FROM attendance") == []
    monkeypatch.setattr(viewer_conversion, "is_done", lambda m: True)
    assert keep(session(T0)) is None
    rows = store.read(mgr, "SELECT v.name, a.messages, a.last - a.first FROM attendance a JOIN viewers v ON v.id = a.viewer ORDER BY 1")
    assert rows == [("Ann", 2, 40.0), ("Bo", 0, 0.0)]


def test_totals_are_kept_when_they_change_and_once_a_day(mgr):
    for when, value in ((1000, 5), (2000, 5), (3000, 6), (3000 + 90000, 6), (99000, None), (99500, "x")):
        ch.note_total(mgr, "twitch", "followers", value, when)
    assert ch.totals(mgr, "followers", ALL, "twitch") == [(1000, 5), (3000, 6), (93000, 6)]
    now = time.time()
    ch.note_total(mgr, "twitch", "followers", 9, now)
    week = preset_range("7d")
    assert ch.totals(mgr, "followers", week, "twitch") == [(week.start_ts, 6), (now, 9)]
    assert ch.totals(mgr, "followers", week, "kick") == []


@pytest.fixture
def world(mgr, monkeypatch):
    w = SimpleNamespace(ready=True, live=False, noted=[], answers={
        "/channels/followers": {"total": 120, "data": []}, "/subscriptions": {"total": 8, "points": 9, "data": []},
        "/hypetrain/status": {"data": [{"current": None, "all_time_high": {"level": 6, "total": 2850, "achieved_at": "2026-01-02T03:04:05Z"},
                                        "shared_all_time_high": None}]}}, kick=None)
    monkeypatch.setattr(ch, "_totals_read", float("-inf"))
    monkeypatch.setattr(statistics_jobs, "twitch_ready", lambda: w.ready)
    monkeypatch.setattr(statistics_jobs, "helix", lambda path, params: w.answers[path])
    monkeypatch.setattr(chatbot_lookups, "broadcaster_id", lambda: "42")
    monkeypatch.setattr(services, "connected", lambda: frozenset({"twitch"}))
    sessions = SimpleNamespace(is_live=lambda: w.live, note_viewers=lambda *a: w.noted.append(a), note_category=lambda *a: w.noted.append(a))
    monkeypatch.setattr(stream_sessions, "get_stream_sessions", lambda: sessions)
    service = SimpleNamespace(settings=SimpleNamespace(enabled=True, signed_in=lambda: w.kick is not None), channel_state=lambda: w.kick or None)
    monkeypatch.setattr(kick_service, "get_kick_service", lambda: service)
    w.context = SimpleNamespace(manager=mgr)
    w.samples = lambda: store.read(mgr, "SELECT platform, kind, value FROM channel_samples ORDER BY 1, 2")
    return w


def test_samples_of_twitch_and_kick(world):
    world.kick = {"live": True, "viewers": 7, "category_id": "3", "category": "Chess", "subs": 4}
    world.live = True
    assert ch.sample(world.context) == ch.LIVE_S
    assert world.samples() == [("kick", "subs", 4), ("twitch", "followers", 120), ("twitch", "sub_points", 9), ("twitch", "subs", 8)]
    assert world.noted == [(7, "kick"), ("kick", "3", "Chess")]
    assert store.state(world.context.manager, ch.HYPE_STATE)["level"] == 6
    world.kick, world.answers, world.live = {}, {}, True
    assert ch.sample(world.context) == ch.LIVE_S  # totals aren't asked again so soon


def test_samples_wait_for_twitch_and_survive_a_refusal(world):
    world.ready = False
    assert ch.sample(world.context) == ch.LIVE_S and world.samples() == []
    world.ready = True
    world.answers["/subscriptions"] = world.answers["/hypetrain/status"] = None  # not an affiliate
    assert ch.sample(world.context) == ch.IDLE_S and world.samples() == [("twitch", "followers", 120)]
