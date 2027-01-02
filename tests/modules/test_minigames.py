# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Tests for modules/minigames.py: trivia, marble race, bits race, chat/event hooks, overlay state."""

from __future__ import annotations

import json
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
    monkeypatch.setattr(database_manager, "get_data_checked", lambda path: (store.get(path), True))
    clock = Clock()
    g = mg.MiniGames(clock=clock)
    g.clock, g.store, g.said, g.banners, g.emits = clock, store, [], [], []
    monkeypatch.setattr(g, "_say", lambda text: g.said.append(text) if text else None)
    monkeypatch.setattr(g, "_banner", lambda text: g.banners.append(text) if text else None)
    monkeypatch.setattr(g, "_emit", lambda: g.emits.append(g.overlay_state()))
    monkeypatch.setattr(g, "_ensure_thread", lambda: None)
    g.rng = random.Random(7)
    g.load()  # the tests change settings, so nothing may load over them later
    return g


def chat(g, user, text):
    return g.on_chat({"username": user, "user_id": user.lower(), "message": text})


def advance(g, seconds):
    g.clock.t += seconds
    g.tick()


def tug(game, **settings):
    game.load()
    s = game.settings
    s.bar_race.mode = "tug"
    for key, value in settings.items():
        setattr(s.bar_race, key, value)
    assert game.start("bar_race")[0]


def test_tug_of_war_pulls_with_a_cooldown(game):
    tug(game, teams=["Red", "Blue", "Green"], win_lead=0)
    assert "!pull Red or Blue" in game.said[0] and "Green" not in game.said[0]
    chat(game, "Ann", "!pull red")
    chat(game, "Ann", "!pull")  # too soon
    chat(game, "Bob", "!pull")  # no team given: the smaller one
    game.clock.t += 3
    chat(game, "Ann", "!PULL")
    state = game.overlay_state()
    assert state["title"] == "Tug of war" and state["bar"]["mode"] == "tug" and state["bar"]["command"] == "!pull"
    assert [(b["name"], b["value"], b["members"]) for b in state["bar"]["bars"]] == [("Red", 20.0, 1), ("Blue", 10.0, 1)]
    advance(game, 200)
    assert game.overlay_state()["message"] == "Team Red wins the tug of war!"


def test_tug_of_war_ends_early_on_a_big_lead(game):
    tug(game, win_lead=30, pull_cooldown_seconds=0)
    for _ in range(2):
        chat(game, "Ann", "!pull blue")
    game.tick()
    assert game.phase == mg.RUNNING
    chat(game, "Ann", "!pull")
    game.tick()
    assert game.phase == mg.RESULTS and game.winners == ["Blue"]


def test_pull_does_nothing_in_a_normal_bits_race(game):
    game.start("bar_race")
    chat(game, "Ann", "!pull red")
    assert all(b["value"] == 0 for b in game.overlay_state()["bar"]["bars"])


def test_overlays_know_the_team_command_and_when_the_phase_began(game):
    game.settings.bar_race.mode, game.settings.bar_race.team_command = "teams", "!crew"
    game.start("bar_race")
    began = game.clock.t
    game.clock.t += 20
    state = game.overlay_state()
    assert state["bar"]["command"] == "!crew"
    assert state["phase_started_at"] == began  # after a reload the bar still knows the whole phase
    advance(game, 3600)
    assert game.phase == mg.RESULTS and game.overlay_state()["phase_started_at"] == game.clock.t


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
    assert game.overlay_state()["phase_started_at"] == game.clock.t
    assert game.overlay_state()["trivia"]["correct"] == ["Ann", "Bo"]
    advance(game, 7)
    assert game.phase == mg.QUESTION and game.q_index == 1
    assert game.overlay_state()["phase_started_at"] == game.clock.t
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
    assert game.overlay_state()["marble"]["command"] == "!join", "for the overlay's join hint"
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


@pytest.mark.parametrize("gift", ["superchat", "supersticker"])
def test_a_super_chat_counts_once_in_the_bits_race(game, gift):
    """One Super Chat sends two chatbot events; the contract fixture holds both."""
    fixture = ROOT / "tests" / "fixtures" / "event_contracts" / "youtube.json"
    events = json.loads(fixture.read_text(encoding="utf-8"))[gift]["chatbot_event"]
    assert len(events) == 2 and {"donation"} < {e["type"] for e in events}
    game.settings.bar_race.mode, game.settings.bar_race.donation_weight = "viewers", 100
    game.start("bar_race")
    for event in events:
        game.on_event(event["type"], event["data"])
    amount = next(e["data"]["amount"] for e in events if e["type"] == "donation")
    assert [b["value"] for b in game.overlay_state()["bar"]["bars"]] == [amount * 100]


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


# --------------------------------------------------------------------------- plinko


def test_plinko_slot_values_fit_the_board():
    s = mg.PlinkoSettings()
    assert mg.plinko_slots(s) == [100, 40, 15, 5, 2, 1, 2, 5, 15, 40, 100]
    s.rows = 8  # 9 slots needed, the text has 11: falls back to the ladder
    slots = mg.plinko_slots(s)
    assert len(slots) == 9 and slots == slots[::-1] and slots[0] == 100 and slots[4] == 1
    s.slot_values = "9 8 7 6 5 6 7 8 9"
    assert mg.plinko_slots(s) == [9, 8, 7, 6, 5, 6, 7, 8, 9]
    s.slot_values = "nope"
    assert len(mg.plinko_slots(s)) == 9
    assert mg.settings_from_dict({"plinko": {"rows": 99}}).plinko.rows == 16
    assert mg.settings_from_dict({"plinko": {"rows": "x"}}).plinko.rows == 10


def test_plinko_drops_limits_cooldown_and_landing(game):
    ok, msg = game.start("plinko")
    assert ok and "!drop" in msg and game.phase == mg.RUNNING
    chat(game, "Ann", "!drop")
    chat(game, "Ann", "!drop")  # cooldown: ignored
    assert len(game.drops) == 1
    d = game.drops[0]
    assert len(d["path"]) == 10 and d["slot"] == sum(d["path"]) and d["points"] == game.slots[d["slot"]]
    st = game.overlay_state()["plinko"]
    assert st["rows"] == 10 and st["drops"][0]["name"] == "Ann" and "key" not in st["drops"][0]
    assert st["leaderboard"] == []  # not landed yet: no spoilers
    advance(game, 3.6)
    assert game.drops[0]["landed"]
    assert game.overlay_state()["plinko"]["leaderboard"][0] == {"name": "Ann", "score": d["points"], "color": game.players["ann"]["color"]}
    for _ in range(5):
        advance(game, 5)
        chat(game, "Ann", "!drop")
    assert len([x for x in game.drops if x["key"] == "ann"]) == 3  # 3 each


def test_plinko_bonus_balls_from_bits_and_points(game):
    game.start("plinko")
    game.on_event("bits", {"username": "Bob", "amount": 250})
    assert len(game.drops) == 2 and all(x["bonus"] for x in game.drops)
    game.on_event("channel_point_redemption", {"username": "Cy", "amount": 50000})
    assert len(game.drops) == 2 + mg.PLINKO_MAX_BONUS_AT_ONCE
    # Bonus balls don't use up the viewer's own drops.
    chat(game, "Bob", "!drop")
    assert game.players["bob"]["drops"] == 1


def test_plinko_waits_for_balls_then_names_the_winner(game):
    game.settings.plinko.duration_seconds = 10
    game.settings.plinko.slot_values = "1 2 3 4 5 6 7 8 9 10 11"
    game.start("plinko")
    advance(game, 9)
    chat(game, "Ann", "!drop")
    advance(game, 1)  # time is up but Ann's ball is still falling
    assert game.phase == mg.LANDING
    chat(game, "Bob", "!drop")  # too late
    assert len(game.drops) == 1
    advance(game, 4)
    assert game.phase == mg.RESULTS
    assert game.winners == ["Ann"]
    assert game.message.startswith("Ann wins Plinko with ")
    advance(game, mg.RESULTS_SECONDS + 1)
    assert game.phase == mg.IDLE


def test_plinko_big_hit_is_announced(game):
    game.settings.plinko.slot_values = "5 5 5 5 5 5 5 5 5 5 5"  # every slot is the top slot
    game.start("plinko")
    chat(game, "Ann", "!drop")
    advance(game, 4)
    assert "Ann hit the 5 slot!" in game.said
    game.settings.plinko.announce_big_hits = False
    advance(game, 5)
    chat(game, "Ann", "!drop")
    advance(game, 4)
    assert game.said.count("Ann hit the 5 slot!") == 1


def test_plinko_with_nobody_dropping(game):
    game.settings.plinko.duration_seconds = 10
    game.start("plinko")
    advance(game, 11)
    assert game.phase == mg.RESULTS and game.winners == []
    assert "No winner" in game.message


def test_start_and_finish_fire_connector_triggers(game, monkeypatch):
    from modules import connector_integration

    seen = []
    monkeypatch.setattr(connector_integration, "emit_event", lambda source, et, fields=None: seen.append((et, fields)))
    game.load()
    ok, _ = game.start("marble_race")
    assert ok and seen[-1] == ("minigame_started", {"game": "marble_race", "game_name": "Marble race"})
    game._finish(game.clock.t, ["Ann"])
    et, fields = seen[-1]
    assert et == "minigame_finished"
    assert fields["winner"] == "Ann" and fields["winners"] == "Ann" and "Ann" in fields["result"]


# --------------------------------------------------------------------------- what people really type


def _question(game, choices, answer=0):
    game.settings.trivia.set_name = "Mine"
    game.trivia_sets = [{"name": "Mine", "questions": [{"q": "?", "choices": choices, "answer": answer}]}]
    assert game.start("trivia")[0]


@pytest.mark.parametrize("text,right", [
    ("St. Louis Inc.", True), ("st. louis inc", True), ("St.  Louis Inc.!", True), ("a", True), ("A)", True), ("a!", True),
    ("Who?", False), ("b.", False),
])
def test_answers_that_end_in_a_sign_count(game, text, right):
    _question(game, ["St. Louis Inc.", "Who?"])
    chat(game, "Ann", text)
    assert game.answered and bool(game.correct_names) is right


def test_teams_with_spaces_can_be_joined(game):
    tug(game, teams=["Dark Side", "Light  Side"], win_lead=0)
    chat(game, "Ann", "!pull dark side")
    chat(game, "Bob", "!pull Light Side please")
    assert game.players["ann"]["team"] == "dark side" and game.players["bob"]["team"] == "light side"
    game.stop()
    game.settings.bar_race.mode = "teams"
    game.start("bar_race")
    chat(game, "Ann", "!team Dark  Side")
    chat(game, "Cy", "!team dark")  # no such team
    assert game.players["ann"]["team"] == "dark side" and "cy" not in game.players


def test_the_same_team_twice_is_one_team():
    settings = mg.settings_from_dict({"bar_race": {"teams": ["Red", "red ", "Blue", ""]}})
    assert settings.bar_race.teams == ["Red", "Blue"]
    assert mg.settings_from_dict({"bar_race": {"teams": ["Red", "RED"]}}).bar_race.teams == ["Red", "Blue"]


def test_a_game_that_starts_while_the_last_one_ends_still_runs(monkeypatch):
    """The clock thread of the last game must not look alive to a new game and then stop."""
    g = mg.MiniGames(clock=Clock())
    monkeypatch.setattr(g, "_emit", lambda: None)
    waits = []

    def wait(_seconds):
        waits.append(1)
        return False

    monkeypatch.setattr(g._stop, "wait", wait)
    g._thread = mg.threading.current_thread()
    g._run()  # no game is on, so the thread says goodbye
    assert waits == [1] and g._thread is None


def test_kick_subs_gifts_kicks_and_rewards_count_like_twitchs(game):
    tug(game, bits_weight=1, sub_weight=500, points_weight=0.01, win_lead=0)
    for event, fields in (("kick_subscription", {"months": 9}), ("kick_gift_subscription", {"count": 3}),
                          ("kick_kicks_gifted", {"amount": 250}), ("kick_reward", {"cost": 1000, "status": "pending"}),
                          ("kick_reward", {"cost": 9000, "status": "rejected"})):
        game.on_event(event, {"username": "Ann", "user_id": "5", **fields})
    assert game.players["kick:5"]["value"] == 500 + 1500 + 250 + 10


def test_a_kick_gift_without_an_id_goes_to_the_player_of_that_name(game):
    tug(game, teams=["Red", "Blue"], win_lead=0)
    game.on_chat({"username": "Ann", "user_id": "5", "message": "!pull blue", "platform": "kick"})
    game.on_chat({"username": "Ann", "user_id": "5", "message": "!pull red"})  # another Ann, on Twitch
    game.on_event("kick_kicks_gifted", {"username": "ann", "user_id": "", "amount": 100})
    assert set(game.players) == {"kick:5", "5"}
    assert game.players["kick:5"]["value"] == 110 and game.players["5"]["value"] == 10  # a pull is 10


def test_the_kick_events_exist_and_carry_their_amount():
    from modules import connector_variables

    for event, (counts_as, field) in mg.KICK_EVENTS.items():
        known = {v["key"] for v in connector_variables.variables_for(event)}
        assert known, event
        assert not field or field in known
        assert counts_as in ("bits", "subscription", "gift_subscription", "channel_point_redemption")


def test_games_speak_in_every_live_chat_where_viewers_can_play(monkeypatch):
    sent = []
    monkeypatch.setattr(mg, "live_chats", lambda commands=False: ["twitch", "kick"] if commands else [])
    monkeypatch.setattr(mg, "say_in_chat", lambda text, source, platforms=None: sent.append((text, platforms)))
    mg.MiniGames()._say("Go!")
    assert sent == [("Go!", ["twitch", "kick"])]
