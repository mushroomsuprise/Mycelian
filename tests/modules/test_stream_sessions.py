# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Stream sessions: start, drops, restarts, platforms, clips and markers, and the bus sink."""

from __future__ import annotations

import copy

import pytest

from modules import chatbot_lookups as cl
from modules import stream_report
from modules import stream_sessions as ss
from modules.events.model import Event

T0 = 1_700_000_000.0


@pytest.fixture
def db(monkeypatch):
    from modules import database_manager

    store = {}
    monkeypatch.setattr(database_manager, "get_data_checked", lambda path: (copy.deepcopy(store.get(path, {})), True))
    monkeypatch.setattr(database_manager, "set_data", lambda path, data: store.__setitem__(path, copy.deepcopy(data)) or True)
    monkeypatch.setattr(ss, "_history", ss.SavedItems(ss.HISTORY_PATH, ss._clean_history, limit=ss.MAX_HISTORY))
    monkeypatch.setattr(stream_report, "totals", lambda start, end: {"chat": 5.0})
    monkeypatch.setattr(cl, "broadcaster_id", lambda: "")
    monkeypatch.setattr(ss, "fetch_twitch_items", lambda session: None)
    return store


class Clock:
    def __init__(self):
        self.now = T0

    def __call__(self):
        return self.now


@pytest.fixture
def live(db):
    clock = Clock()
    sessions = ss.StreamSessions(clock)
    sessions.finished = []
    sessions.on_finished.append(sessions.finished.append)
    sessions.tick()
    return sessions, clock


def go(sessions, clock, seconds):
    clock.now += seconds
    sessions.tick()


def test_a_stream_is_kept_and_reported_once(live, db):
    s, clock = live
    s.platform_live("twitch")
    s.note_channel("Hi", "Celeste")
    s.note_channel("Hi", "Celeste")
    go(s, clock, 3600)
    assert db[ss.CURRENT_PATH]["live"] == ["twitch"] and ss.history() == []
    s.platform_offline("twitch")
    go(s, clock, 30)
    assert s.finished == []
    go(s, clock, 40)
    go(s, clock, 60)
    assert len(s.finished) == 1
    done = ss.history()[0]
    assert (done["started"], done["ended"], done["platforms"]) == (T0, T0 + 3600, ["twitch"])
    assert [c["category"] for c in done["changes"]] == ["Celeste"] and done["totals"] == {"chat": 5.0}
    assert s.current is not None  # it can still resume
    go(s, clock, 600)
    assert s.current is None and db[ss.CURRENT_PATH] == {} and len(s.finished) == 1 and len(ss.history()) == 1


def test_a_short_drop_continues_the_same_stream(live):
    s, clock = live
    s.platform_live("twitch")
    go(s, clock, 3600)
    s.platform_offline("twitch")
    go(s, clock, 300)
    s.platform_live("twitch")
    go(s, clock, 3600)
    s.platform_offline("twitch")
    go(s, clock, 700)
    rows = ss.history()
    assert len(rows) == 1 and rows[0]["ended"] == T0 + 7500 and len(s.finished) == 2


def test_a_long_break_starts_a_new_stream(live):
    s, clock = live
    for _ in range(2):
        s.platform_live("kick")
        go(s, clock, 1000)
        s.platform_offline("kick")
        clock.now += 1200  # no tick in between: going live again files the old one
    s.platform_live("kick")
    s.tick()
    assert len(ss.history()) == 2
    newest, older = ss.history()
    assert ss.previous(newest)["id"] == older["id"] and ss.previous(older) is None


def test_it_ends_with_the_last_platform(live):
    s, clock = live
    s.platform_live("twitch")
    s.platform_live("youtube")
    go(s, clock, 1000)
    s.platform_offline("twitch")
    assert s.is_live()
    go(s, clock, 1000)
    s.platform_offline("youtube")
    assert not s.is_live()
    go(s, clock, 70)
    assert ss.history()[0]["platforms"] == ["twitch", "youtube"]


def test_tests_under_five_minutes_are_not_kept(live):
    s, clock = live
    s.platform_live("twitch")
    go(s, clock, 200)
    s.platform_offline("twitch")
    go(s, clock, 700)
    assert ss.history() == [] and s.finished == [] and s.current is None


def test_a_restart_picks_the_stream_up_again(live, db):
    s, clock = live
    s.platform_live("youtube")
    go(s, clock, 1000)
    s.save_now()
    clock.now += 120
    again = ss.StreamSessions(clock)
    again.tick()
    assert not again.is_live() and ss.history() == []
    again.platform_live("youtube")
    assert again.is_live() and again.current["started"] == T0


def test_a_stream_that_ended_while_closed_is_filed(live, db):
    s, clock = live
    s.platform_live("youtube")
    go(s, clock, 1000)
    s.save_now()
    clock.now += 86400
    again = ss.StreamSessions(clock)
    again.tick()
    assert ss.history() == []  # a platform may still say it is live
    go(again, clock, 200)
    assert ss.history()[0]["ended"] == T0 + 1000


def stored_stream(s, clock):
    """An hour on Twitch and Kick with something of everything, saved as Mycelian closes."""
    s.platform_live("twitch")
    s.platform_live("kick")
    s.note_channel("Hi", "Celeste", "77")
    s.note_category("kick", "5", "Celeste")
    s.note_clip("abc")
    s.note_marker(61, "Boss")
    for _ in range(12):
        s.note_viewers(10)
        s.note_viewers(20, "kick")
        go(s, clock, 300)
    s.save_now()


def test_a_platform_that_reports_before_the_stored_stream_is_read_continues_it(live, db):
    s, clock = live
    stored_stream(s, clock)
    clock.now += 120
    again = ss.StreamSessions(clock)
    again.platform_live("kick", T0 + 3)  # Kick's thread is faster than the one that reads what was stored
    again.note_category("kick", "5", "Celeste")
    again.note_viewers(40, "kick")
    again.tick()
    now = again.snapshot()
    assert (now["id"], now["started"], now["ended"], now["live"]) == (f"s{int(T0)}", T0, 0.0, ["kick"])
    assert now["platforms"] == ["twitch", "kick"] and [c["id"] for c in now["clips"]] == ["abc"] and len(now["markers"]) == 1
    assert len(now["categories"]) == 2 and len(now["changes"]) == 1 and now["viewers"]["n"] == 12
    kick = now["other_viewers"]["kick"]
    assert (kick["peak"], kick["sum"], kick["n"], len(kick["points"])) == (40, 280, 13, 13)
    assert db[ss.CURRENT_PATH]["clips"] and ss.history() == []
    again.platform_live("twitch", T0 - 2)
    again.note_channel("Hi", "Celeste", "77")
    assert len(again.current["changes"]) == 1 and again.current["started"] == T0 - 2


def test_an_unfinished_older_stream_is_filed_when_a_new_one_was_first(live, db):
    s, clock = live
    stored_stream(s, clock)
    clock.now += 86400
    again = ss.StreamSessions(clock)
    again.platform_live("youtube")
    again.tick()
    assert [(h["started"], h["ended"]) for h in ss.history()] == [(T0, T0 + 3600)] and ss.history()[0]["clips"]
    assert again.is_live() and again.current["started"] == clock.now and again.current["clips"] == []


def test_the_stored_stream_is_kept_when_it_could_not_be_read_at_first(live, monkeypatch):
    from modules import database_manager

    s, clock = live
    stored_stream(s, clock)
    read = database_manager.get_data_checked
    monkeypatch.setattr(database_manager, "get_data_checked", lambda path: ({}, False))
    again = ss.StreamSessions(clock)
    again.tick()
    again.platform_live("twitch", T0)
    go(again, clock, 1200)
    monkeypatch.setattr(database_manager, "get_data_checked", read)
    go(again, clock, 60)
    assert again.is_live() and [c["id"] for c in again.current["clips"]] == ["abc"]


def test_a_stream_that_was_filed_too_early_goes_on_as_the_same_one(live, db, monkeypatch):
    s, clock = live
    stored_stream(s, clock)
    clock.now += 900
    again = ss.StreamSessions(clock)
    again.tick()
    go(again, clock, 200)  # Twitch can't be reached: nobody says it is still live
    assert len(ss.history()) == 1 and again.current is None
    clock.now += 600
    again.platform_live("twitch", T0 - 5)
    again.tick()
    assert again.current["id"] == ss.history()[0]["id"] and [c["id"] for c in again.current["clips"]] == ["abc"]
    go(again, clock, 1000)
    again.platform_offline("twitch")
    go(again, clock, 700)
    assert [(h["started"], h["ended"]) for h in ss.history()] == [(T0 - 5, clock.now - 700)]


def test_twitch_keeps_the_same_stream_after_hours_closed(live, monkeypatch):
    s, clock = live
    s.platform_live("twitch")
    go(s, clock, 1000)
    s.save_now()
    clock.now += 7200
    again = ss.StreamSessions(clock)
    again.load()
    again.platform_live("twitch", T0 - 5)
    assert again.is_live() and again.current["started"] == T0 - 5 and ss.history() == []


def test_twitch_is_asked_and_must_miss_several_times(live, monkeypatch):
    s, clock = live
    answer = {"data": [{"started_at": "2023-11-14T22:00:00Z", "title": "T", "game_name": "G", "viewer_count": 40}]}
    monkeypatch.setattr(cl, "broadcaster_id", lambda: "1")
    monkeypatch.setattr(cl, "run_blocking", lambda make, timeout: answer)
    go(s, clock, 400)
    assert s.is_live() and s.current["changes"][0]["title"] == "T" and s.current["started"] < T0
    answer = {"data": [{**answer["data"][0], "viewer_count": 60}]}
    go(s, clock, 60)
    v = s.current["viewers"]
    assert (v["peak"], v["sum"], v["n"], len(v["points"])) == (60, 100, 2, 1)
    answer = {"data": []}
    for _ in range(3):
        go(s, clock, 60)
    assert s.is_live()
    go(s, clock, 60)
    assert not s.is_live()


def test_clips_and_markers_only_count_during_a_stream(live):
    s, clock = live
    s.note_clip("early")
    s.platform_live("twitch")
    s.note_clip("abc")
    s.note_marker(61, "Boss")
    assert [c["id"] for c in s.current["clips"]] == ["abc"] and s.current["clips"][0]["url"].endswith("/abc")
    assert s.current["markers"][0]["text"] == "Boss"


def test_a_failing_listener_does_not_lose_the_stream(live):
    s, clock = live
    s.on_finished.insert(0, lambda session: 1 / 0)
    s.platform_live("kick")
    go(s, clock, 1000)
    s.platform_offline("kick")
    go(s, clock, 70)
    assert len(ss.history()) == 1 and len(s.finished) == 1


def test_the_history_drops_the_oldest(db, monkeypatch):
    monkeypatch.setattr(ss, "MAX_HISTORY", 2)
    monkeypatch.setattr(ss, "_history", ss.SavedItems(ss.HISTORY_PATH, ss._clean_history, limit=2))
    for n in range(3):
        assert ss._store_history({"id": f"s{n}", "started": T0 + n * 10000, "ended": T0 + n * 10000 + 1000})
    assert [r["id"] for r in ss.history()] == ["s2", "s1"]
    assert ss.delete("s1") and ss.find("s1") is None and ss.find("s2")


def test_twitchs_own_lists_complete_the_noted_ones(monkeypatch):
    clips = {"data": [
        {"id": "a", "url": "u/a", "title": "Noted", "creator_name": "Al", "view_count": 3, "created_at": "2023-11-14T22:20:00Z"},
        {"id": "b", "url": "u/b", "title": "By a viewer", "creator_name": "Bo", "view_count": 9, "created_at": "2023-11-14T22:15:00Z"}]}
    markers = {"data": [{"videos": [{"markers": [
        {"created_at": "2023-11-14T22:30:00Z", "position_seconds": 90, "description": "Boss"},
        {"created_at": "2023-11-10T22:30:00Z", "position_seconds": 5, "description": "Another stream"}]}]}]}
    monkeypatch.setattr(cl, "broadcaster_id", lambda: "1")

    async def get(path, params):
        return clips if path == "/clips" else markers

    monkeypatch.setattr(cl, "_get", get)
    monkeypatch.setattr(cl, "run_blocking", lambda make, timeout: __import__("asyncio").run(make()))
    session = {"started": T0, "ended": T0 + 7200, "markers": [],
               "clips": [{"id": "a", "url": "x", "title": "", "t": T0}, {"id": "gone", "url": "y", "title": "", "t": T0 + 9000}]}
    ss.fetch_twitch_items(session)
    assert [(c["id"], c["title"]) for c in session["clips"]] == [("b", "By a viewer"), ("a", "Noted"), ("gone", "")]
    assert [m["text"] for m in session["markers"]] == ["Boss"]


def test_bus_events_reach_the_tracker(monkeypatch):
    calls = []

    class Spy:
        def __getattr__(self, name):
            return lambda *a: calls.append((name, *a))

    monkeypatch.setattr(ss, "_sessions", Spy())
    sink = ss.StreamSessionSink()
    for platform, name, extra in (("twitch", "twitch_stream_online", {}), ("kick", "kick_stream_offline", {}),
                                  ("twitch", "twitch_channel_update", {"title": "A", "category": "B"})):
        ev = Event(platform, "x", payloads={"connector": {"events": [{"event_type": name, **extra}]}})
        assert sink.accepts(ev)
        sink.deliver(ev, None)
    assert calls == [("platform_live", "twitch"), ("platform_offline", "kick"), ("note_channel", "A", "B")]
    assert not sink.accepts(Event("twitch", "chat", payloads={"connector": {"events": [{"event_type": "twitch_chat"}]}}))
    assert not sink.accepts(Event("twitch", "chat", payloads={"connector": None}))


def test_a_new_category_also_reaches_the_stream_profiles(monkeypatch):
    from modules import stream_profiles

    seen = []
    monkeypatch.setattr(ss, "_sessions", ss.StreamSessions(Clock()))
    monkeypatch.setattr(stream_profiles, "category_changed", seen.append)
    for changed in (False, True):
        ss.StreamSessionSink().deliver(Event("twitch", "x", payloads={"connector": {"events": [
            {"event_type": "twitch_channel_update", "title": "A", "category": "B", "category_changed": changed}]}}), None)
    assert seen == ["B"]


def test_service_starts_and_stops(db, monkeypatch):
    monkeypatch.setattr(ss, "_sessions", ss.StreamSessions())
    ss.start_stream_sessions()
    assert ss._thread.is_alive() and stream_report.announce in ss.get_stream_sessions().on_finished
    ss.stop_stream_sessions()
    assert not ss._thread.is_alive()


def test_going_live_never_waits_for_the_last_streams_report(live, monkeypatch):
    s, clock = live
    s.platform_live("twitch")
    go(s, clock, 1000)
    s.platform_offline("twitch")
    clock.now += 1200
    asked = []
    monkeypatch.setattr(stream_report, "totals", lambda start, end: asked.append(1) or {})
    s.platform_live("twitch")
    assert s.is_live() and not asked, "the caller is the Twitch event thread"
    s.tick()
    assert asked and len(ss.history()) == 1 and len(s.finished) == 1


def test_categories_are_kept_per_platform_with_their_id(live, db):
    s, clock = live
    s.note_category("twitch", "1", "Celeste")  # no stream: nothing to add it to
    s.platform_live("twitch")
    s.note_channel("Hi", "Celeste")
    s.note_channel("Hi", "Celeste", "77")  # Twitch's event has the name, its stream list the ID
    s.note_category("kick", "5", "Celeste")
    clock.now += 100
    s.note_channel("New title", "Celeste", "77")
    s.note_category("kick", "6", "Chess")
    s.note_category("kick", "", "")
    assert [(c["platform"], c["id"], c["name"]) for c in s.snapshot()["categories"]] == [
        ("twitch", "77", "Celeste"), ("kick", "5", "Celeste"), ("kick", "6", "Chess")]


def test_viewers_of_other_platforms_stay_out_of_the_report(live, db):
    s, clock = live
    s.platform_live("twitch")
    s.note_viewers(10)
    s.note_viewers(500, "kick")
    now = s.snapshot()
    assert now["viewers"]["peak"] == 10 and now["other_viewers"]["kick"]["points"] == [[int(clock.now), 500]]
