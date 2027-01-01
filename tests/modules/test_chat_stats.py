# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Chat messages wait in memory and are counted in the background."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import pytest  # noqa: E402

from _statistics_env import make_env  # noqa: E402
from modules import chat_stats  # noqa: E402
from modules import statistics_store as store  # noqa: E402


@pytest.fixture
def mgr(tmp_path, monkeypatch):
    env = make_env(tmp_path, monkeypatch)
    m = env.make()
    yield m
    env.close()


@pytest.fixture(autouse=True)
def nothing_waiting():
    chat_stats.take()
    yield
    chat_stats.take()


def test_a_message_is_queued_with_its_viewer(mgr):
    mgr.note_chat_message("Ann", "hi", fragments=[{"type": "text", "text": "hi"}, "junk"], reply_to=("9", "Bo"),
                          platform="twitch", user_id="1", login="ann")
    mgr.note_chat_message("Ann B", "again", platform="twitch", user_id="1", login="annb")
    first, second = chat_stats.take()
    assert first.viewer == second.viewer == mgr.viewers.find("annb").key
    assert (first.platform, first.text, first.reply_to, first.fragments) == ("twitch", "hi", ("9", "Bo"), ({"type": "text", "text": "hi"},))
    assert second.reply_to == ("", "") and chat_stats.take() == []


def test_one_failing_counter_does_not_stop_the_others(mgr, monkeypatch):
    seen = []

    def broken(manager, messages):
        raise ValueError("no")

    monkeypatch.setattr(chat_stats, "COUNTERS", (broken, lambda m, messages: seen.append(len(messages))))
    mgr.note_chat_message("Ann", "hi", platform="kick", user_id="1")
    chat_stats.count(mgr)
    chat_stats.count(mgr)  # nothing waiting: nobody is asked
    assert seen == [1]


def test_messages_themselves_are_never_stored(mgr):
    mgr.note_chat_message("Ann", "a very secret sentence \U0001F600", platform="twitch", user_id="1")
    chat_stats.run(type("Ctx", (), {"manager": mgr}))
    with store.connection(mgr) as conn:
        dump = "\n".join(conn.iterdump())
    assert "emote_uses" in dump and "very secret" not in dump and "secret sentence" not in dump
    # The viewer the use points at is stored too.
    assert store.read(mgr, "SELECT v.name FROM emote_uses u JOIN viewers v ON v.id = u.viewer") == [("Ann",)]


def test_the_queue_has_a_limit():
    for i in range(chat_stats.MAX_WAITING + 5):
        chat_stats.add(i)
    left = chat_stats.take()
    assert len(left) == chat_stats.MAX_WAITING and left[0] == 5
