# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""The running hype train that a train meter asks for after it (re)loads."""

from __future__ import annotations

import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from modules.hype_train_state import DEFAULT_WINDOW_S, HypeTrainState  # noqa: E402


class Clock:
    def __init__(self):
        self.t = 1_800_000_000.0

    def __call__(self):
        return self.t

    def iso(self, seconds):
        return datetime.fromtimestamp(self.t + seconds, timezone.utc).isoformat()


def test_nothing_known_then_a_train_then_its_end():
    clock = Clock()
    state = HypeTrainState(clock)
    assert state.current() == {"active": False, "ended": False}
    sent = state.note({"active": True, "event_type": "start", "level": 1, "expires_at": clock.iso(300)})
    assert sent["window_seconds"] == 300 and sent["level"] == 1
    clock.t += 60
    now = state.current()
    assert now["active"] is True and now["level"] == 1
    assert now["seconds_left"] == 240 and now["window_seconds"] == 300
    assert state.note({"active": False, "event_type": "end"}) == {"active": False, "event_type": "end"}
    assert state.current() == {"active": False, "ended": True}


def test_window_changes_only_when_the_end_time_moves():
    clock = Clock()
    state = HypeTrainState(clock)
    end = clock.iso(300)
    state.note({"active": True, "event_type": "start", "expires_at": end})
    clock.t += 200
    assert state.note({"active": True, "event_type": "progress", "goal": 5, "expires_at": end})["window_seconds"] == 300
    later = state.note({"active": True, "event_type": "progress", "level": 2, "expires_at": clock.iso(280)})
    assert later["window_seconds"] == 280
    assert state.current()["goal"] == 5  # said earlier, still true


def test_a_train_whose_end_was_missed_is_over_and_does_not_leak_into_the_next():
    clock = Clock()
    state = HypeTrainState(clock)
    state.note({"active": True, "event_type": "start", "level": 4, "expires_at": clock.iso(100)})
    clock.t += 101
    assert state.current() == {"active": False, "ended": True}
    state.note({"active": True, "event_type": "progress", "expires_at": clock.iso(100)})
    assert "level" not in state.current()


def test_end_time_missing_or_unreadable():
    clock = Clock()
    for value in (None, "", "soon"):
        state = HypeTrainState(clock)
        assert state.note({"active": True, "expires_at": value})["window_seconds"] == DEFAULT_WINDOW_S
        assert state.current()["seconds_left"] == DEFAULT_WINDOW_S
    state = HypeTrainState(clock)  # a time without a zone is UTC
    plain = datetime.fromtimestamp(clock.t + 90, timezone.utc).strftime("%Y-%m-%dT%H:%M:%S")
    state.note({"active": True, "expires_at": plain + "Z"})
    assert state.current()["seconds_left"] == 90
    state.note({"active": True, "expires_at": plain})
    assert state.current()["seconds_left"] == 90
