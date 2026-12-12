# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Event ids are unique, sortable and URL-safe; dedup keys and stamping never overwrite."""

from __future__ import annotations

import time

from modules.events import model
from modules.events.model import Event, new_event_id


def test_event_ids_are_26_crockford_chars_and_unique():
    ids = {new_event_id() for _ in range(2000)}
    assert len(ids) == 2000
    for value in list(ids)[:50]:
        assert len(value) == 26 and set(value) <= set(model._CROCKFORD)


def test_event_ids_sort_by_time(monkeypatch):
    now = [1_700_000_000.0]
    monkeypatch.setattr(model.time, "time", lambda: now[0])
    first = new_event_id()
    now[0] += 0.002
    second = new_event_id()
    assert first < second
    assert first[:10] != second[:10]  # the time part differs


def test_dedup_key_needs_a_source_id():
    assert Event("kick", "chat", source_id="m1").dedup_key == "kick:m1"
    assert Event("kick", "chat").dedup_key == ""
    assert Event("twitch", "follow", source_id="m1").dedup_key != Event("kick", "follow", source_id="m1").dedup_key


def test_stamp_adds_without_overwriting():
    ev = Event("kick", "chat")
    assert ev.stamp({}) == {"event_id": ev.event_id}
    assert ev.stamp({"event_id": "mine"}, platform=True) == {"event_id": "mine", "platform": "kick"}
    assert ev.stamp({"platform": "twitch"}, platform=True)["platform"] == "twitch"


def test_each_event_gets_its_own_id_and_time():
    a, b = Event("kick", "chat"), Event("kick", "chat")
    assert a.event_id != b.event_id
    assert abs(a.received_at - time.time()) < 5
    a.payloads["x"] = 1
    assert b.payloads == {}
