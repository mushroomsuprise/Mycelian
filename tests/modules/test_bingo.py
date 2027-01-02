# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Stream bingo (modules/bingo.py): settings, the board, viewers' squares, winning, ticking by itself."""

from __future__ import annotations

import random
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from modules import bingo as bg, connector_variables, database_manager  # noqa: E402
from modules.events.model import Event  # noqa: E402


@pytest.fixture
def make(monkeypatch):
    store = {}
    monkeypatch.setattr(database_manager, "set_data", lambda path, data: store.update({path: data}) or True)
    monkeypatch.setattr(database_manager, "get_data_checked", lambda path: (store.get(path), True))
    sent = []
    monkeypatch.setattr(bg, "_emit_connector", lambda event, fields: sent.append((event, fields)))

    def build(**settings):
        now = [100.0]
        game = bg.Bingo(clock=lambda: now[0])
        game.now, game.store, game.sent, game.said = now, store, sent, []
        monkeypatch.setattr(game, "_say", lambda text, platform="": game.said.append((text, platform)) if text else None)
        game.rng = random.Random(3)
        if settings:
            assert game.save_settings({**game.settings(), **settings})
        return game

    return build


def nine(**changes):
    rows = [{"text": f"Square {i}"} for i in range(1, 10)]
    for i, extra in changes.items():
        rows[int(i[1:]) - 1].update(extra)
    return rows


def number(game, text):
    return game.find_square(text)["n"]


def test_settings_are_cleaned():
    s = bg.clean_settings({"size": 9, "card": 99, "winners": "x", "command": "!BINGO now", "title": "  My   round ",
                           "squares": [{"text": " a  b "}, {"text": ""}, "junk", {"text": "c", "when": "nope", "amount": 5},
                                       {"text": "d", "when": "raid", "amount": "20"}, {"text": "e", "when": "chat", "words": "gg, wp"}]})
    assert (s["size"], s["card"], s["winners"], s["command"], s["title"]) == (5, 12, 1, "bingo", "My round")
    assert [(q["text"], q["when"], q["amount"], q["words"]) for q in s["squares"]] == [
        ("a b", "", 0.0, ""), ("c", "", 0.0, ""), ("d", "raid", 20.0, ""), ("e", "chat", 0.0, "gg, wp")]
    assert bg.clean_settings({"squares": []})["squares"] == [], "an emptied list stays empty"


def test_the_example_squares_fill_the_biggest_board():
    s = bg.clean_settings(None)
    assert len(s["squares"]) >= 25 and len({q["id"] for q in s["squares"]}) == len(s["squares"])


def test_every_event_that_ticks_a_square_exists():
    for when in bg.WHENS.values():
        for event, field in when.events.items():
            known = {v["key"] for v in connector_variables.EVENT_VARIABLES[event]}
            assert not field or field in known, f"{event} has no {field}"


def test_a_round_starts_with_a_full_board_and_too_few_squares_are_refused(make):
    game = make(size=3, squares=nine()[:8])
    ok, why = game.start()
    assert not ok and "needs 9 squares. You have 8" in why
    game = make(size=3, card=3, squares=nine())
    assert game.start() == (True, "")
    state = game.state()
    assert state["state"] == "open" and state["size"] == 3 and [s["n"] for s in state["squares"]] == list(range(1, 10))
    assert game.start()[0] is False, "one round at a time"
    assert "Type !bingo to get your 3 squares" in game.said[0][0]
    assert game.sent[0] == ("bingo_started", {"title": "Stream bingo", "squares": 9})


def test_viewers_get_squares_in_chat_and_the_first_full_card_wins(make):
    game = make(size=3, card=2, squares=nine())
    game.on_chat("twitch", "1", "Ann", "!bingo")
    assert game.said == [], "no round, no answer"
    game.start()
    game.said.clear()
    game.on_chat("twitch", "1", "Ann", "!BINGO please")
    game.on_chat("kick", "1", "Bob", "!bingo")
    assert [p for _t, p in game.said] == ["twitch", "kick"], "answered where they asked"
    game.on_chat("twitch", "1", "Ann", "!bingo")
    assert len(game.said) == 2, "asking again right away gets no second answer"
    cards = {p["name"]: p["squares"] for p in game._round["players"].values()}
    assert len(cards["Ann"]) == 2 and game.state()["players"] == 2 and "squares" not in str(game.state()["winners"])
    game.said.clear()
    first, second = cards["Ann"]
    assert game.tick(first) and not game.tick(first)
    game.now[0] += 60
    game.on_chat("twitch", "1", "Ann", "!bingo")
    assert game.said[-1][0] == f"@Ann still to go: {second}. Ticked: {first}."
    game.tick(second)
    state = game.state()
    assert state["state"] == "over" and state["winners"][0] == {"name": "Ann", "place": 1}
    assert any(e == "bingo_won" and f["winner"] == "Ann" for e, f in game.sent)
    assert "BINGO! Ann" in game.said[-1][0]
    assert not game.tick(next(s["n"] for s in state["squares"] if not s["done"])), "a finished round takes no more ticks"


def test_a_wrong_tick_can_be_taken_back_even_when_it_won(make):
    game = make(size=3, card=2, squares=nine())
    game.start()
    game.join("a", "Ann")
    a, b = game._round["players"]["a"]["squares"]
    game.tick(a)
    game.tick(b)
    assert game.state()["state"] == "over"
    assert game.tick(b, on=False)
    assert game.state()["state"] == "open" and game.state()["winners"] == []


def test_ties_share_a_place_and_more_winners_keep_the_round_open(make):
    game = make(size=3, card=2, winners=3, squares=nine())
    game.start()
    game._round["players"] = {"a": {"name": "Ann", "squares": [1, 2]}, "b": {"name": "Bob", "squares": [2, 3]},
                              "c": {"name": "Cy", "squares": [1, 3]}, "d": {"name": "Di", "squares": [4, 5]}}
    game._tick([1, 2])
    assert game.state()["state"] == "open"
    game.tick(3)
    assert [(w["name"], w["place"]) for w in game.state()["winners"]] == [("Ann", 1), ("Bob", 2), ("Cy", 2)]
    assert game.state()["state"] == "over"


def test_late_viewers_only_get_squares_that_did_not_happen_yet(make):
    game = make(size=3, card=4, squares=nine())
    game.start()
    for n in range(1, 6):
        game.tick(n)
    assert set(game.join("a", "Ann").split("squares: ")[1].split(". Good")[0].split(", ")) == {"6", "7", "8", "9"}
    game.tick(6)
    assert "almost over" in game.join("b", "Bob")


def test_stream_events_tick_the_biggest_square_that_fits(make):
    game = make(size=3, squares=nine(s1={"when": "raid"}, s2={"when": "raid", "amount": 50}, s3={"when": "tip", "amount": 5},
                                      s4={"when": "chat", "words": "one more"}))
    game.start()

    def done():
        return sorted(s["text"] for s in game.state()["squares"] if s["done"])

    game.on_event("twitch_raid", {"viewer_count": 80})
    assert done() == ["Square 2"]
    game.on_event("twitch_raid", {"viewer_count": 10})
    assert done() == ["Square 1", "Square 2"]
    game.on_event("donation", {"amount": "4.99"})
    game.on_event("donation", {"amount": None})
    game.on_event("twitch_follow", {})
    game.on_chat("twitch", "1", "Ann", "phone more")
    assert done() == ["Square 1", "Square 2"]
    game.on_event("donation", {"amount": "5"})
    game.on_chat("twitch", "1", "Ann", "ok ONE MORE!")
    assert done() == ["Square 1", "Square 2", "Square 3", "Square 4"]
    assert [f["square"] for e, f in game.sent if e == "bingo_square"][-1] == "Square 4"


def test_the_sink_reads_chat_and_events_but_not_the_bots_own_messages(make, monkeypatch):
    game = make(size=3, card=2, squares=nine(s1={"when": "follow"}))
    game.start()
    game.said.clear()
    monkeypatch.setattr(bg, "get_bingo", lambda: game)
    sink = bg.BingoSink()
    chat = Event("twitch", "chat", username="Ann", user_id="7", message="!bingo",
                 payloads={"connector": {"events": [{"event_type": "twitch_chat_message"}]}})
    assert sink.accepts(chat) and not sink.accepts(Event("twitch", "chat", message="!bingo"))
    sink.deliver(chat, None)
    assert game.state()["players"] == 1
    # A trigger sent while a chat message is handled must not count the message twice.
    sink.deliver(Event("twitch", "chat", username="Zed", user_id="8", message="!bingo",
                       payloads={"connector": {"events": [{"event_type": "bingo_square"}]}}), None)
    assert game.state()["players"] == 1
    sink.deliver(Event("twitch", "follow", payloads={"connector": {"events": [{"event_type": "twitch_follow"}]}}), None)
    assert game.find_square("square 1")["done"]


def test_a_restart_keeps_the_round_and_an_unreadable_database_is_left_alone(make, monkeypatch):
    game = make(size=3, card=2, squares=nine())
    game.start()
    game.join("a", "Ann")
    game.tick(4)
    again = make()
    assert again.state()["squares"][3]["done"] and again.state()["players"] == 1
    assert again.end() and not again.end() and make().state()["state"] == "idle"
    monkeypatch.setattr(database_manager, "get_data_checked", lambda path: (None, False))
    broken = make()
    before = dict(broken.store)
    assert broken.start() == (False, "The database can't be read right now.")
    assert not broken.save_settings({"size": 3}) and broken.store == before


def test_replies_can_be_off_and_go_to_the_live_chats(monkeypatch):
    from modules import chatbot, stream_sessions

    sent = []
    monkeypatch.setattr(chatbot, "dispatch_chatbot_response", lambda text, targets: sent.append((text, targets)))
    monkeypatch.setattr(stream_sessions, "get_stream_sessions", lambda: type("S", (), {"snapshot": lambda self: {"live": ["youtube"]}})())
    game = bg.Bingo()
    game._loaded = True
    game._say("hi", "kick")
    game._say("all")
    game._settings["reply"] = False
    game._say("quiet")
    assert sent == [("hi", ["kick"]), ("all", ["youtube"])]


def test_the_ready_made_overlay_holds_one_board_that_needs_no_rule(monkeypatch):
    from modules import twitch_goals
    from modules.spore_studio import save_pipeline, template_codegen

    saved = []
    monkeypatch.setattr(save_pipeline, "save_template", saved.append)
    monkeypatch.setattr(twitch_goals, "free_template_name", lambda base: base + "_2")
    assert bg.create_overlay() == (True, "stream_bingo_2")
    html, config = template_codegen.compile_model(saved[0])
    assert html.count('data-spore-kit="bingo_card"') == 1 and config

    def fail(model):
        raise OSError("Disk full")

    monkeypatch.setattr(save_pipeline, "save_template", fail)
    assert bg.create_overlay() == (False, "Disk full")


def test_the_last_board_is_kept_for_overlays_that_load_later(make):
    """KITCUP-16: an ended round leaves its board behind, over a restart too, until the next one."""
    game = make(size=3, card=2, squares=nine())
    game.start()
    game.tick(2)
    before = game.state()
    assert "last_board" not in before
    game.end()
    after = game.state()
    assert (after["state"], after["squares"], after["title"]) == (bg.IDLE, [], "")
    assert after["last_board"] == {key: before[key] for key in ("title", "size", "squares", "winners")}
    again = bg.Bingo()
    assert again.state()["last_board"] == after["last_board"]
    game.start()
    assert "last_board" not in game.state()


def test_new_events_tick_the_squares_they_belong_to(make):
    game = make(size=3, squares=nine(s1={"when": "sub"}, s2={"when": "bits", "amount": 100}))
    game.start()
    game.on_event("youtube_gift", {"amount": 50})
    assert not game.find_square("Square 2")["done"]
    game.on_event("youtube_gift", {"amount": 100})
    game.on_event("twitch_sub_upgrade", {"upgrade_type": "prime"})
    assert game.find_square("Square 2")["done"] and game.find_square("Square 1")["done"]
