# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Numbers about the channel for overlays: asked once for everybody, only while shown, slower after errors."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from modules import chatbot_lookups, global_variables, kick_service, statistics_jobs, statistics_services, stream_sessions, youtube
from modules import overlay_numbers as on
from modules.events.model import Event


class Helper:
    """ChannelNumbers with one pretend question and no thread."""

    def __init__(self, monkeypatch, *questions):
        self.now = 1000.0
        self.sent = []
        monkeypatch.setattr(on, "send_to_overlays", lambda e, p: self.sent.append((e, p)))
        monkeypatch.setattr(on.threading, "Thread", lambda **kw: SimpleNamespace(start=lambda: None, is_alive=lambda: True))
        self.it = on.ChannelNumbers(list(questions), lambda: self.now)

    def run(self, seconds, every=1.0, show=()):
        end = self.now + seconds
        while self.now < end:
            if show:
                self.it.request(list(show))
            self.it.step()
            self.now += every


def question(answers, needs=("followers",), every=120.0, account="me"):
    asked = []

    def ask():
        asked.append(1)
        value = answers() if callable(answers) else answers
        if isinstance(value, Exception):
            raise value
        return value

    q = on.Question(needs, every, ask, account if callable(account) else lambda: account)
    q.asked = asked
    return q


def test_many_overlays_ask_twitch_once_per_two_minutes(monkeypatch):
    q = question({"twitch": {"followers": 10}})
    h = Helper(monkeypatch, q)
    assert h.it.request(["followers"]) == {"platforms": {}, "chat_messages": None}
    for _ in range(50):
        h.it.request(["followers", "viewers"])
    h.run(240, show=["followers"])
    assert len(q.asked) == 2
    assert h.sent == [("channel_numbers", {"platforms": {"twitch": {"followers": 10}}, "chat_messages": None})], "told once"
    assert h.it.request(["followers"])["platforms"] == {"twitch": {"followers": 10}}


def test_nothing_is_asked_when_no_overlay_shows_it(monkeypatch):
    q = question({"twitch": {"followers": 10}})
    h = Helper(monkeypatch, q)
    for bad in (None, "followers", ["nope", 3, None], {}):
        h.it.request(bad)
    h.it.request(["title"])
    h.run(100)
    assert q.asked == []
    h.it.request(["followers"])
    h.run(1000)
    assert len(q.asked) == 2 and h.it.step() == -1.0, "the overlay closed: the thread ends"


@pytest.mark.parametrize("answer", [None, RuntimeError("down")])
def test_errors_are_asked_less_and_less_and_the_last_number_stays(monkeypatch, answer):
    state = {"now": {"twitch": {"followers": 10}}}
    q = question(lambda: state["now"])
    h = Helper(monkeypatch, q)
    h.run(1, show=["followers"])
    state["now"] = answer
    h.run(3600, show=["followers"])
    assert 5 <= len(q.asked) <= 9
    for _ in range(100):
        h.it.hurry("followers")
    h.run(2, show=["followers"])
    assert len(q.asked) <= 9, "follows don't speed up a question that fails"
    assert h.it.message()["platforms"] == {"twitch": {"followers": 10}}
    state["now"] = {"twitch": {"followers": 11}}
    h.run(901, show=["followers"])
    assert h.sent[-1][1]["platforms"] == {"twitch": {"followers": 11}}


def test_a_follow_asks_again_soon_but_a_raid_of_follows_does_not_storm(monkeypatch):
    q = question({"twitch": {"followers": 10}})
    h = Helper(monkeypatch, q)
    monkeypatch.setattr(on, "_numbers", h.it)
    h.run(30, show=["followers"])
    sink = on.OverlayNumbersSink()
    assert sink.accepts(Event("twitch", "gift_sub")) and sink.accepts(Event("kick", "gift")) and not sink.accepts(Event("twitch", "chat"))
    for _ in range(60):
        sink.deliver(Event("twitch", "follow"), None)
        h.run(1, show=["followers"])
    assert 3 <= len(q.asked) <= 5


def test_signing_out_takes_the_numbers_away(monkeypatch):
    who = {"id": "me"}
    q = question({"twitch": {"followers": 10}}, account=lambda: who["id"])
    other = question({"twitch": {"viewers": 3}}, needs=("viewers",))
    h = Helper(monkeypatch, q, other)
    h.run(1, show=["followers", "viewers"])
    who["id"] = ""
    h.run(130, show=["followers", "viewers"])
    assert h.it.message()["platforms"] == {"twitch": {"viewers": 3}} and len(q.asked) == 1
    who["id"] = "you"
    h.run(20, show=["followers", "viewers"])
    assert len(q.asked) == 2, "a new sign-in is noticed within seconds"


def test_the_thread_runs_and_stops(monkeypatch):
    h = Helper(monkeypatch, question({"kick": {"viewers": 1}}, needs=("viewers",)))
    waits = iter([0.0, -1])
    monkeypatch.setattr(h.it, "step", lambda: next(waits))
    h.it._run()
    assert next(waits, "done") == "done"


# ----- the questions -----------------------------------------------------------------------


@pytest.fixture
def helix(monkeypatch):
    answers, asked = {}, []
    monkeypatch.setattr(chatbot_lookups, "broadcaster_id", lambda: "77")
    monkeypatch.setattr(statistics_jobs, "twitch_ready", lambda: True)
    monkeypatch.setattr(statistics_jobs, "helix", lambda path, params: asked.append((path, dict(params))) or answers.get(path))
    return SimpleNamespace(answers=answers, asked=asked)


def test_twitch_answers(helix):
    helix.answers.update({
        "/channels/followers": {"total": 1234, "data": [], "pagination": {}},
        "/subscriptions": {"data": [], "pagination": {}, "total": 20, "points": 31},
        "/channels": {"data": [{"broadcaster_id": "77", "title": "Hi there", "game_name": "Celeste"}]}})
    assert on._twitch_followers() == {"twitch": {"followers": 1234}}
    assert on._twitch_subs() == {"twitch": {"subs": 20, "sub_points": 31}}
    assert on._twitch_channel() == {"twitch": {"title": "Hi there", "category": "Celeste"}}
    assert helix.asked == [("/channels/followers", {"broadcaster_id": "77", "first": "1"}),
                           ("/subscriptions", {"broadcaster_id": "77", "first": "1"}), ("/channels", {"broadcaster_id": "77"})]
    helix.answers.clear()
    assert on._twitch_followers() is on._twitch_subs() is on._twitch_channel() is None


def test_kick_has_no_followers_and_its_title(monkeypatch):
    state = {"live": True, "viewers": 5, "category_id": "1", "category": "Chess", "title": "Hey", "subs": 3}
    service = SimpleNamespace(channel_state=lambda: state, settings=SimpleNamespace(enabled=True, channel_slug="mika", signed_in=lambda: True))
    monkeypatch.setattr(kick_service, "get_kick_service", lambda: service)
    assert on._kick_account() == "mika"
    assert on._kick_channel() == {"kick": {"title": "Hey", "category": "Chess", "viewers": 5, "subs": 3}}
    state.update(live=False, subs=None)
    assert on._kick_channel() == {"kick": {"title": "Hey", "category": "Chess", "viewers": 0}}
    service.settings.enabled = False
    assert on._kick_account() == ""


def test_youtube_says_an_overlay_shows_it_and_reads_nothing_itself(monkeypatch):
    client = SimpleNamespace(subscribers_now=None, overlay_wants_until=0.0)
    monkeypatch.setattr(youtube, "get_youtube_client", lambda: client)
    assert on._youtube() == {"youtube": {}} and client.overlay_wants_until > 0
    client.subscribers_now = 900
    assert on._youtube() == {"youtube": {"followers": 900}}


def test_viewers_come_from_what_the_app_already_reads(monkeypatch):
    sessions = stream_sessions.StreamSessions(lambda: 1000.0)
    monkeypatch.setattr(stream_sessions, "get_stream_sessions", lambda: sessions)
    monkeypatch.setattr(statistics_services, "connected", lambda: {"twitch", "youtube"})
    assert on._viewers() == {"twitch": {"viewers": 0}, "youtube": {"viewers": 0}}
    sessions.platform_live("twitch")
    sessions.platform_live("youtube")
    sessions.note_viewers(42)
    assert on._viewers() == {"twitch": {"viewers": 42}}, "no number yet for YouTube, not 0"
    sessions.platform_offline("twitch")
    sessions.platform_live("twitch")
    assert "twitch" not in on._viewers(), "the count from before the break is not today's"


def test_every_number_has_a_question(monkeypatch):
    needed = set().union(*(q.needs for q in on._questions()))
    assert needed == set(on.OFFERS)


# ----- variables ---------------------------------------------------------------------------


def test_only_variables_an_overlay_shows_are_sent(monkeypatch):
    sent = []
    monkeypatch.setattr(on, "_shown", set())
    monkeypatch.setattr(on, "send_to_overlays", lambda e, p: sent.append((e, p)))
    monkeypatch.setattr(global_variables, "get_global_variables", lambda: SimpleNamespace(all=lambda: {"deaths": 4, "other": "x"}))
    assert on.variables({"names": ["deaths", "gone", 7, ""]})["values"] == {"deaths": 4, "gone": None, "7": None}
    global_variables._emit_changed("deaths", 5, 4)
    global_variables._emit_changed("other", "y", "x")
    global_variables._emit_changed("deaths", None, 5, deleted=True)
    assert sent == [("overlay_variable", {"name": "deaths", "value": 5}), ("overlay_variable", {"name": "deaths", "value": None})]
    for bad in (None, [], {"names": "deaths"}):
        assert on.variables(bad) == {"values": {}}


def test_about_survives_everything_missing(monkeypatch):
    def boom(*a):
        raise RuntimeError

    monkeypatch.setattr(statistics_services, "connected", boom)
    monkeypatch.setattr(global_variables, "get_global_variables", boom)
    out = on.about()
    assert out["accounts"] == [] and out["variables"] == [] and out["offers"]["followers"] == ["twitch", "youtube"]
    monkeypatch.setattr(statistics_services, "connected", lambda: {"kick", "twitch"})
    monkeypatch.setattr(global_variables, "get_global_variables", lambda: SimpleNamespace(all=lambda: {"deaths": 4}))
    out = on.about()
    assert sorted(out["accounts"]) == ["kick", "twitch"] and out["variables"] == [{"name": "deaths", "value": 4}]
