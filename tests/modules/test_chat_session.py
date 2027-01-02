# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""modules/chat_session.py: when a chat overlay may put its old lines back."""

from __future__ import annotations

import json

import pytest

from modules import chat_session, live_platforms
from modules.chat_session import ChatSession


class Clock:
    now = 10_000.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def run(tmp_path, clock, monkeypatch):
    """Starts Mycelian: run(when OBS was started, or None when none is running here)."""
    from modules import shutdown

    monkeypatch.setattr(shutdown, "register_shutdown_flush", lambda name, func: None)

    def start(obs_since):
        session = ChatSession(lambda: obs_since, clock)
        session.start(str(tmp_path / "data" / "chat_session.json"))
        assert session._loaded.wait(5)
        return session

    return start


def ask(session, known="", alive=False, from_obs=True):
    return session.answer({"session": known, "alive": alive}, from_obs)


def test_the_same_session_while_mycelian_stays_open(run, clock):
    app = run(None)
    first = ask(app)["session"]
    clock.now += 90_000  # OBS may have been closed and opened in between
    assert first in ask(app, first)["sessions"]


def test_mycelian_restarts_while_obs_stays_open(run, clock):
    app = run(9_000.0)
    first = ask(app)["session"]
    clock.now += 7200
    app.save()
    clock.now += 60
    again = run(9_000.0)
    answer = ask(again, first)
    assert first in answer["sessions"] and answer["session"] != first


@pytest.mark.parametrize("obs_since", [None, 20_000.0])
def test_both_closed_is_a_new_session(run, clock, obs_since):
    app = run(9_000.0)
    first = ask(app)["session"]
    app.save()
    clock.now = 20_060.0
    assert first not in ask(run(obs_since), first)["sessions"]


def test_obs_started_after_mycelian_and_mycelian_ended_without_a_goodbye(run, clock):
    app = run(None)
    clock.now += 600
    first = ask(app)["session"]  # the page in the OBS that was started just now
    clock.now += 600
    assert first in ask(run(10_590.0), first)["sessions"]


def test_obs_on_another_computer_is_proven_by_a_page_that_stayed_open(run, clock):
    app = run(None)
    first = ask(app)["session"]
    app.save()
    again = run(None)
    assert first not in ask(again, first)["sessions"], "a page that just opened proves nothing"
    assert first not in ask(again, first, alive=True, from_obs=False)["sessions"], "nor does a browser tab"
    assert first not in ask(again, "other", alive=True)["sessions"]
    assert first in ask(again, first, alive=True)["sessions"]
    assert first in ask(again, first)["sessions"], "from then on for every page"


def test_a_damaged_file_is_a_new_session(run, tmp_path):
    path = tmp_path / "data" / "chat_session.json"
    path.parent.mkdir()
    for text in ("", "{", "[]", '{"sessions": 3, "alive_at": "x"}'):
        path.write_text(text)
        assert len(ask(run(1.0))["sessions"]) == 1
    assert json.loads(path.read_text())["sessions"]


def test_the_file_holds_no_messages(run, tmp_path):
    app = run(None)
    app.note("remove-messages", ["secret-id"])
    ask(app)
    assert set(json.loads((tmp_path / "data" / "chat_session.json").read_text())) == {"sessions", "alive_at"}


def test_only_removals_are_noted_with_their_age(clock):
    app = ChatSession(lambda: None, clock)
    ban = live_platforms.moderation("twitch", {"ban": {"user_id": "1", "user_name": "Ann"}})
    app.note("remove-messages", ["a"])
    app.note("message_moderation", ban)
    app.note("message_moderation", live_platforms.moderation("twitch", {"warning": {"user_id": "1"}}))
    app.note("chat_display_banner", {"action": "show", "message": "x"})
    app.note("chat_display_banner", {"action": "clear"})
    app.note("clear-chat", None)
    clock.now += 12.5
    assert [(r["event"], r["data"], r["age_s"]) for r in ask(app)["removed"]] == [
        ("remove-messages", ["a"], 12.5), ("message_moderation", ban, 12.5),
        ("chat_display_banner", {"action": "clear"}, 12.5), ("clear-chat", None, 12.5)]


@pytest.mark.parametrize("event", sorted(chat_session.EVENTS))
@pytest.mark.parametrize("data", [None, "x", 5, [], {}, {"actions": 3}, {"actions": {"ban": "x"}}])
def test_odd_data_never_fails(event, data):
    app = ChatSession(lambda: None)
    app.note(event, data)
    app.answer(data, True)
