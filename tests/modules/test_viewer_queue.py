# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Viewer queue (join list) engine."""

from __future__ import annotations

import random

import pytest

from modules import database_manager
from modules import viewer_queue as vq


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


@pytest.fixture
def store(monkeypatch):
    data = {}
    monkeypatch.setattr(database_manager, "set_data", lambda path, value: data.update({path: value}) or True)
    monkeypatch.setattr(database_manager, "get_data_checked", lambda path: (data.get(path), True))
    return data


@pytest.fixture
def queue(store, monkeypatch):
    q = vq.ViewerQueue(clock=Clock())
    q.said, q.emits = [], []
    q.chats = []
    monkeypatch.setattr(q, "_say", lambda text, platforms=None: (q.said.append(text), q.chats.append(platforms)) if text else None)
    monkeypatch.setattr(q, "_emit", lambda: q.emits.append(q.state()))
    q.load()
    q.settings.enabled = True
    q.rng = random.Random(1)
    return q


def chat(q, user, text, badges=None):
    q.on_chat({"username": user, "user_id": user.lower(), "message": text, "badges": badges})


# ------------------------------------------------------------------ viewer queue


def test_join_leave_position_and_closed(queue):
    chat(queue, "Ann", "!join")
    assert queue.entries == [] and queue.said == []  # closed: ignored quietly
    queue.set_open(True)
    assert queue.said[-1] == "The queue is open! Type !join to get in line."
    chat(queue, "Ann", "!join Ann#2231")
    chat(queue, "Bo", "!join")
    chat(queue, "Ann", "!join")
    assert [e["name"] for e in queue.entries] == ["Ann", "Bo"]
    assert queue.entries[0]["note"] == "Ann#2231"
    assert queue.said[-1] == "@Ann you're already #1 in the queue."
    chat(queue, "Bo", "!position")
    assert queue.said[-1] == "@Bo you're #2 of 2 in the queue."
    chat(queue, "Ann", "!leave")
    assert [e["name"] for e in queue.entries] == ["Bo"]
    st = queue.state()
    assert st["open"] and st["size"] == 1 and st["entries"][0] == {"position": 1, "name": "Bo", "note": "", "sub": False}
    assert "key" not in st["entries"][0]


def test_pick_next_random_max_size_and_rejoin(queue):
    queue.set_open(True)
    queue.settings.max_size = 3
    for name in ("A", "B", "C", "D"):
        chat(queue, name, "!join")
    assert len(queue.entries) == 3 and queue.said[-1] == "@D the queue is full, sorry!"
    picked = queue.pick()
    assert [p["name"] for p in picked] == ["A"] and queue.said[-1] == "You're up: @A!"
    assert [p["name"] for p in queue.playing] == ["A"]
    queue.settings.pick_count = 2
    assert len(queue.pick(randomly=True)) == 2 and queue.entries == []
    assert queue.pick() == []
    queue.settings.allow_rejoin = False
    playing = [p["key"] for p in queue.playing]
    chat(queue, queue.playing[0]["name"], "!join")  # still in Playing: can't join again
    assert queue.said[-1].endswith("already played this round.") and queue.position_of(playing[0]) == 0
    chat(queue, "A", "!join")  # A's turn is over (no longer in Playing)
    assert queue.position_of("a") == 1


def test_subs_first_mod_next_and_minigame_clash(queue, monkeypatch):
    queue.set_open(True)
    queue.settings.subs_first = True
    chat(queue, "Viewer", "!join")
    chat(queue, "Sub", "!join", badges="subscriber/3")
    assert [e["name"] for e in queue.entries] == ["Sub", "Viewer"]
    chat(queue, "Viewer", "!next")  # not a mod
    assert len(queue.entries) == 2
    chat(queue, "Mod", "!next", badges="moderator/1")
    assert [p["name"] for p in queue.playing] == ["Sub"]
    monkeypatch.setattr(vq, "_minigame_wants", lambda cmd: True)
    chat(queue, "Racer", "!join")
    assert queue.position_of("racer") == 0


def test_control_ops_move_and_persistence(queue, store):
    queue.set_open(True)
    for name in ("A", "B", "C"):
        chat(queue, name, "!join")
    assert queue.move("C", -1) and [e["name"] for e in queue.entries] == ["A", "C", "B"]
    assert not queue.move("A", -1)
    assert queue.control("remove", "@c") == {"ok": True}
    assert queue.control("next")["picked"] == ["A"]
    assert queue.control("toggle") == {"ok": True} and not queue.is_open
    assert queue.control("bogus")["ok"] is False
    other = vq.ViewerQueue()
    other.load()
    assert [e["name"] for e in other.entries] == ["B"] and [p["name"] for p in other.playing] == ["A"]
    assert other.settings.enabled and not other.is_open
    queue.control("clear")
    queue.control("clear_playing")
    assert queue.entries == [] and queue.playing == []


# ------------------------------------------------------------------ connector triggers


@pytest.fixture
def connector_events(monkeypatch):
    from modules import connector_integration

    seen = []
    monkeypatch.setattr(connector_integration, "emit_event", lambda source, et, fields=None: seen.append((et, fields)))
    return seen


def test_join_and_pick_fire_connector_triggers(queue, connector_events):
    queue.set_open(True)
    chat(queue, "Ann", "!join Ann#2231")
    chat(queue, "Bo", "!join")
    assert connector_events[-1] == ("viewer_queue_joined", {"username": "Bo", "note": "", "position": 2,
                                                            "queue_size": 2, "is_sub": False})
    queue.pick(count=2)
    assert connector_events[-1] == ("viewer_queue_picked", {"username": "Ann", "picked": "Ann, Bo", "count": 2,
                                                            "random": False, "queue_size": 0})
    count = len(connector_events)
    assert queue.pick() == [] and len(connector_events) == count  # nobody waiting: nothing fires


def kick(q, text, user="Ann", uid="5", badges="", platform="kick"):
    q.on_chat({"username": user, "user_id": uid, "message": text, "badges": badges, "platform": platform})


def test_the_answer_goes_to_the_chat_the_viewer_wrote_in(queue):
    queue.settings.enabled = True
    queue.set_open(True)
    assert queue.chats == [None]  # for everyone: say_in_chat gets the live chats
    queue.chats.clear()
    kick(queue, "!join")
    kick(queue, "!position")
    kick(queue, "!join", user="Yuki", uid="UC1", platform="youtube")
    kick(queue, "!leave", user="Yuki", uid="UC1", platform="youtube")
    chat(queue, "Tim", "!join")
    assert queue.chats == [("kick",), ("kick",), ("youtube",), ("youtube",), ("twitch",)]


def test_picked_viewers_are_called_in_their_own_chats(queue):
    queue.settings.enabled = True
    queue.set_open(True)
    queue.settings.pick_count = 2
    kick(queue, "!join")
    kick(queue, "!join", user="Yuki", uid="UC1", platform="youtube")
    queue.pick()
    assert queue.said[-1] == "You're up: @Ann, @Yuki!" and queue.chats[-1] == {"kick", "youtube"}


def test_the_same_id_on_two_platforms_takes_two_places(queue):
    queue.settings.enabled = True
    queue.set_open(True)
    kick(queue, "!join", user="Ann", uid="5")
    queue.on_chat({"username": "Tim", "user_id": "5", "message": "!join"})
    assert [e["key"] for e in queue.entries] == ["kick:5", "5"]


def test_a_place_saved_before_keys_named_the_platform_is_kept(queue):
    queue.settings.enabled = True
    queue.is_open = True
    queue.entries = [{"key": "5", "name": "Ann", "note": ""}]
    kick(queue, "!position")
    assert queue.said[-1] == "@Ann you're #1 of 1 in the queue."
    kick(queue, "!join")
    assert len(queue.entries) == 1


def test_open_and_close_go_to_every_live_chat_where_viewers_can_join(monkeypatch):
    sent = []
    monkeypatch.setattr(vq, "live_chats", lambda commands=False: ["twitch", "kick"] if commands else [])
    monkeypatch.setattr(vq, "say_in_chat", lambda text, source, platforms=None: sent.append((text, platforms)))
    q = vq.ViewerQueue()
    q._say("Open!")
    q._say("@Ann hi", ("kick",))
    assert sent == [("Open!", ["twitch", "kick"]), ("@Ann hi", ("kick",))]
