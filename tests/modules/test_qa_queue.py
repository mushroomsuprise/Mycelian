# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Tests for modules/qa_queue.py: !ask, approval, the on-screen question, overlay state."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pytest  # noqa: E402

from modules import database_manager, qa_queue  # noqa: E402


@pytest.fixture
def qa(monkeypatch):
    store = {}
    monkeypatch.setattr(database_manager, "set_data", lambda path, data: store.update({path: data}) or True)
    monkeypatch.setattr(database_manager, "get_data_checked", lambda path: (store.get(path), True))
    emitted = []
    q = qa_queue.QaQueue()
    monkeypatch.setattr(q, "_emit", lambda: emitted.append(q.overlay_state()))
    q.store, q.emitted = store, emitted
    q.save_settings(enabled=True)
    return q


def test_ask_waits_for_approval_then_shows_in_order(qa):
    ok, reply = qa.submit("Ann", "1", "  what   game is next? ", now=100)
    assert ok and reply == "@Ann thanks! Your question is waiting for a mod."
    qa.submit("Bo", "2", "favourite snack?", now=101)
    snap = qa.snapshot()
    assert [p["text"] for p in snap["pending"]] == ["what game is next?", "favourite snack?"]
    assert snap["queued"] == [] and qa.overlay_state()["showing"] is False
    for item in snap["pending"]:
        qa.approve(item["id"])
    assert qa.next()["username"] == "Ann"
    state = qa.overlay_state()
    assert state["showing"] and state["question"] == "what game is next?"
    # The question on screen isn't waiting any more.
    assert state["queued"] == 1 and state["upcoming"] == [{"username": "Bo", "question": "favourite snack?"}]
    assert qa.emitted[-1] == state  # overlays heard about it
    qa.next()
    assert qa.overlay_state()["username"] == "Bo"
    assert qa.next() is None and qa.overlay_state()["showing"] is False
    assert {h["status"] for h in qa.snapshot()["history"]} == {"answered"}


def test_limits_cooldown_length_and_no_approval(qa):
    qa.save_settings(require_approval=False, max_length=10, per_user_limit=1, cooldown_seconds=30)
    ok, reply = qa.submit("Ann", "1", "a question that is long", now=0)
    assert ok and reply == "@Ann got it! You're #1 in line."
    assert qa.snapshot()["queued"][0]["text"] == "a question…"
    assert qa.submit("Ann", "1", "again", now=10) == (False, "")    # cooldown
    assert qa.submit("Ann", "1", "again", now=100) == (False, "")   # one waiting already
    assert qa.submit("Bo", "2", "   ", now=100) == (False, "")      # empty
    qa.next()
    qa.next()
    assert qa.submit("Ann", "1", "now ok", now=200)[0]               # answered, so allowed again


def test_show_reject_remove_hide_clear_and_controls(qa):
    ids = [qa.submit(n, n, f"q {n}", now=i)[1] and qa.snapshot()["pending"][-1]["id"] for i, n in enumerate("abc")]
    qa.reject(ids[0])
    qa.show(ids[2])
    assert qa.overlay_state()["question"] == "q c"
    qa.remove(ids[2])
    assert qa.overlay_state()["showing"] is False
    qa.approve(ids[1])
    assert qa.control("next")["question"] == "q b"
    assert qa.control("hide")["showing"] is False
    qa.submit("d", "d", "q d", now=50)
    assert qa.control("approve_next")["queued"] == 1
    qa.submit("e", "e", "q e", now=60)
    assert qa.control("clear_queue")["queued"] == 0 and qa.snapshot()["pending"] == []
    assert qa.control("bogus") == {"ok": False, "reason": "unknown operation"}


def test_persists_and_reloads(qa):
    qa.save_settings(command="!Question please", require_approval=False)
    qa.submit("Ann", "1", "hello", now=1)
    qa.next()
    again = qa_queue.QaQueue()
    again.load()
    assert again.settings.command == "question" and again.settings.enabled
    assert again.overlay_state()["question"] == "hello"


def test_chat_handler_respects_switch_and_permission(qa, monkeypatch):
    assert qa.handles("ask") and not qa.handles("quote")
    reply, name = qa.handle_chat(["is", "this", "on?"], {"username": "Ann", "user_id": "1"})
    assert name == "ask" and "waiting for a mod" in reply
    qa.save_settings(permission="moderator")
    assert qa.handle_chat(["hi"], {"username": "Bo", "user_id": "2"}) == ("", "ask")
    qa.save_settings(enabled=False)
    assert not qa.handles("ask")


def test_history_is_trimmed(qa, monkeypatch):
    monkeypatch.setattr(qa_queue, "_HISTORY_KEEP", 3)
    qa.save_settings(require_approval=False, cooldown_seconds=0, per_user_limit=0)
    for i in range(6):
        qa.submit("Ann", "1", f"q{i}", now=i)
        qa.next()
    qa.hide()
    assert len(qa.items) == 3


def test_chatbot_manager_routes_ask_to_the_queue(monkeypatch):
    from modules import chatbot_manager

    calls = []

    class Fake:
        def handles(self, name):
            return name == "ask"

        def handle_chat(self, args, data):
            calls.append((args, data["username"]))
            return "queued!", "ask"

    monkeypatch.setattr(qa_queue, "get_qa_queue", lambda: Fake())
    manager = chatbot_manager.ChatbotManager.__new__(chatbot_manager.ChatbotManager)
    manager.quotes_enabled = False
    manager.commands = {}
    import threading

    manager._lock = threading.RLock()
    assert manager.process_chat_message({"message": "!ask why?", "username": "Ann"}) == ("queued!", "ask")
    assert calls == [(["why?"], "Ann")]
    assert manager.process_chat_message({"message": "!other", "username": "Ann"}) is None


def test_asked_and_shown_fire_connector_triggers(qa, monkeypatch):
    from modules import connector_integration

    seen = []
    monkeypatch.setattr(connector_integration, "emit_event", lambda source, et, fields=None: seen.append((et, fields)))
    qa.submit("Ann", "1", "what game is next?", now=100)
    assert seen[-1] == ("qa_question_asked", {"username": "Ann", "user_id": "1", "question": "what game is next?",
                                              "needs_approval": True, "position": 0})
    qa.approve(qa.snapshot()["pending"][0]["id"])
    qa.next()
    assert seen[-1] == ("qa_question_shown", {"username": "Ann", "question": "what game is next?"})
    count = len(seen)
    qa.next()  # nothing left: nothing shown
    assert len(seen) == count


def test_overlays_know_the_command(qa):
    qa.settings.command = "vraag"
    assert qa.overlay_state()["command"] == "!vraag"
