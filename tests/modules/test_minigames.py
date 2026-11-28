# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Tests for modules/minigames.py: trivia, marble race, bits race, chat/event hooks, overlay state."""

from __future__ import annotations

import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pytest  # noqa: E402

from modules import database_manager, minigames as mg  # noqa: E402


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


@pytest.fixture
def game(monkeypatch):
    store = {}
    monkeypatch.setattr(database_manager, "set_data", lambda path, data: store.update({path: data}) or True)
    monkeypatch.setattr(database_manager, "get_data_checked", lambda path: (store.get(path), path in store))
    clock = Clock()
    g = mg.MiniGames(clock=clock)
    g.clock, g.store, g.said, g.banners, g.emits = clock, store, [], [], []
    monkeypatch.setattr(g, "_say", lambda text: g.said.append(text) if text else None)
    monkeypatch.setattr(g, "_banner", lambda text: g.banners.append(text) if text else None)
    monkeypatch.setattr(g, "_emit", lambda: g.emits.append(g.overlay_state()))
    monkeypatch.setattr(g, "_ensure_thread", lambda: None)
    g.rng = random.Random(7)
    return g


def chat(g, user, text):
    return g.on_chat({"username": user, "user_id": user.lower(), "message": text})


def advance(g, seconds):
    g.clock.t += seconds
    g.tick()


def test_trivia_text_round_trip_and_problems():
    text = "Q: 2 + 2?\n- 3\n* 4\n- 5\n\nQ: no answer\n- a\n- b\n\nJust a question\n* only one"
    questions, problems = mg.parse_trivia_text(text)
    assert questions == [{"q": "2 + 2?", "choices": ["3", "4", "5"], "answer": 1}]
    assert problems == ["Question 2: mark the right answer with *", "Question 3: needs 2 to 4 answers (lines starting with - or *)"]
    assert mg.parse_trivia_text(mg.trivia_to_text(questions))[0] == questions


def test_trivia_scores_first_right_answer_highest(game):
    game.save_trivia_set("Mini", [{"q": "Pick B", "choices": ["x", "y"], "answer": 1},
                                  {"q": "Pick A", "choices": ["Yes", "No"], "answer": 0}])
    s = game.settings
    s.trivia.set_name, s.trivia.questions_per_game = "Mini", 2
    game.save_settings(s)
    ok, _ = game.start("trivia")
    assert ok and game.phase == mg.QUESTION
    assert game.said[-1].startswith("Q1: ")
    first = game.overlay_state()["trivia"]["question"]
    right = "b" if first == "Pick B" else "yes"
    chat(game, "Ann", right)
    chat(game, "Bo", right.upper())
    chat(game, "Bo", "a")            # only the first answer counts
    chat(game, "Cy", "nonsense")      # not an answer
    state = game.overlay_state()["trivia"]
    assert state["answered"] == 2 and state["answer"] == -1  # answer hidden until the reveal
    advance(game, 21)
    assert game.phase == mg.REVEAL and "First right: Ann, Bo" in game.said[-1]
    assert game.overlay_state()["trivia"]["correct"] == ["Ann", "Bo"]
    advance(game, 7)
    assert game.phase == mg.QUESTION and game.q_index == 1
    advance(game, 21)
    advance(game, 7)
    assert game.phase == mg.RESULTS and game.winners == ["Ann"]
    assert game.said[-1] == "Ann wins trivia!" and game.banners == ["Ann wins trivia!"]
    advance(game, 16)
    assert game.phase == mg.IDLE and game.overlay_state()["kind"] == ""


def test_marble_race_join_boost_and_finish(game):
    ok, msg = game.start("marble_race")
    assert ok and "!join" in msg and game.phase == mg.JOINING
    assert game.start("bar_race")[0] is False  # one game at a time
    chat(game, "Ann", "!join")
    chat(game, "Ann", "!join")
    chat(game, "Bo", "!JOIN please")
    game.on_event("bits", {"username": "Cy", "user_id": "cy", "amount": 250})   # joins with 2 boosts
    game.on_event("channel_point_redemption", {"username": "Ann", "user_id": "ann", "amount": 5000})
    players = {p["name"]: p for p in game.overlay_state()["marble"]["players"]}
    assert set(players) == {"Ann", "Bo", "Cy"}
    assert players["Cy"]["boosts"] == 2 and players["Ann"]["boosts"] == 5  # capped at max_boosts
    advance(game, 61)
    state = game.overlay_state()
    assert state["phase"] == mg.RACING and state["marble"]["race_started_at"] == game.clock.t
    race = state["marble"]["race"]
    assert [r["place"] for r in race] == [1, 2, 3]
    assert all(len(r["times"]) == mg.CHECKPOINTS and r["times"] == sorted(r["times"]) for r in race)
    assert race[0]["finish"] <= race[-1]["finish"] <= 20
    advance(game, race[-1]["finish"] + 1.1)
    assert game.phase == mg.RESULTS and game.said[-1] == f"{race[0]['name']} wins the marble race!"


def test_marble_race_with_nobody(game):
    game.start("marble_race")
    advance(game, 61)
    assert game.phase == mg.IDLE and game.said[-1] == "Nobody joined the marble race. Maybe next time!"


def test_bits_race_teams_and_viewers(game):
    game.start("bar_race")
    chat(game, "Ann", "!team blue")
    chat(game, "Bo", "!team green")     # not a team
    game.on_event("bits", {"username": "Ann", "user_id": "ann", "amount": 100})
    game.on_event("bits", {"username": "Bo", "user_id": "bo", "amount": 50})        # auto-joins the smaller team (Red)
    game.on_event("gift_subscription", {"username": "Cy", "user_id": "cy", "quantity": 2})
    bars = {b["name"]: b for b in game.overlay_state()["bar"]["bars"]}
    assert bars["Blue"]["value"] == 100 and bars["Blue"]["members"] == 1
    assert bars["Red"]["value"] == 50 + 1000 and bars["Red"]["members"] == 2  # Bo and Cy joined the smaller team
    game.skip()
    assert game.phase == mg.RESULTS and game.said[-1].startswith("Team ")
    game.stop()
    s = game.settings
    s.bar_race.mode, s.bar_race.top_n = "viewers", 2
    game.save_settings(s)
    game.start("bar_race")
    for name, amount in (("Ann", 10), ("Bo", 300), ("Cy", 20)):
        game.on_event("bits", {"username": name, "user_id": name.lower(), "amount": amount})
    game.on_event("follow", {"username": "Dee"})
    assert [b["name"] for b in game.overlay_state()["bar"]["bars"]] == ["Bo", "Cy"]
    advance(game, 181)
    assert game.winners == ["Bo"] and game.said[-1] == "Bo wins bits race!"


def test_controls_and_settings_persist(game):
    assert game.control("bogus") == {"ok": False, "message": "unknown operation"}
    assert game.control("marble_race")["ok"] is True
    assert game.control("stop") == {"ok": True} and game.phase == mg.IDLE
    s = game.settings
    s.marble_race.join_seconds, s.bar_race.teams = 30, ["Cats", "", "Dogs", "Owls"]
    s.bar_race.mode = "weird"
    game.save_settings(s)
    again = mg.MiniGames()
    again.load()
    assert again.settings.marble_race.join_seconds == 30
    assert again.settings.bar_race.teams == ["Cats", "Dogs", "Owls"] and again.settings.bar_race.mode == "teams"
    assert game.delete_trivia_set("General") is False  # never delete the last set


def test_chatbot_manager_feeds_the_games(monkeypatch):
    from modules import chatbot_manager
    from modules.chatbot_core import EventType

    seen = []

    class Fake:
        def on_chat(self, data):
            seen.append(("chat", data["message"]))

        def on_event(self, kind, data):
            seen.append(("event", kind))

    monkeypatch.setattr(mg, "get_minigames", lambda: Fake())
    manager = chatbot_manager.ChatbotManager.__new__(chatbot_manager.ChatbotManager)
    manager.quotes_enabled, manager.commands, manager.events = False, {}, {}
    import threading

    manager._lock = threading.RLock()
    assert manager.process_chat_message({"message": "B", "username": "Ann"}) is None
    manager.process_event(EventType.BITS, {"username": "Ann", "amount": 5})
    assert seen == [("chat", "B"), ("event", "bits")]
