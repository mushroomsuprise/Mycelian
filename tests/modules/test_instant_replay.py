# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Tests for modules/instant_replay.py: file registry, play, save-and-play against a fake OBS."""

from __future__ import annotations

import concurrent.futures
import sys
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pytest  # noqa: E402

from modules import instant_replay as ir, obs_service as obs_mod, web_engine  # noqa: E402


def done(value):
    fut = concurrent.futures.Future()
    fut.set_result(value)
    return fut


@pytest.fixture
def emitted(monkeypatch):
    out = []
    monkeypatch.setattr(web_engine, "web_engine_instance", SimpleNamespace(safe_emit=lambda ev, data: out.append((ev, data))))
    monkeypatch.setattr(ir, "_files", type(ir._files)())
    return out


class FakeObs:
    def __init__(self, *, connected=True, save_ok=True, saved="", last="", event=True):
        self.connected, self.save_ok, self.saved, self.last, self.event = connected, save_ok, saved, last, event
        self.requests = []
        self.waiter = concurrent.futures.Future()

    def is_connected(self):
        return self.connected

    def expect_replay_save(self):
        return self.waiter

    def last_replay_path(self):
        return self.last

    def enqueue_obs_request(self, op, args):
        self.requests.append(op)
        if op == "save_replay_buffer":
            if self.save_ok and self.event:
                self.waiter.set_result(self.saved)
            return done((True, None, None) if self.save_ok else (False, "Output not running", None))
        if op == "__last_replay__":
            return done((True, None, self.saved))
        raise AssertionError(op)


def test_register_and_lookup(tmp_path, emitted, monkeypatch):
    clip = tmp_path / "r.mp4"
    clip.write_bytes(b"x")
    (tmp_path / "notes.txt").write_text("x")
    token = ir.register(str(clip))
    assert token and ir.lookup(token) == str(clip) and ir.mimetype_for(str(clip)) == "video/mp4"
    assert ir.register(str(tmp_path / "notes.txt")) is None and ir.register(str(tmp_path / "gone.mp4")) is None
    assert ir.lookup("nope") is None
    monkeypatch.setattr(ir, "_KEEP", 2)
    tokens = [ir.register(str(clip)) for _ in range(3)]
    assert ir.lookup(tokens[0]) is None and ir.lookup(tokens[2])
    clip.unlink()
    assert ir.lookup(tokens[2]) is None


def test_play_file_messages(tmp_path, emitted):
    clip = tmp_path / "Replay 1.mp4"
    clip.write_bytes(b"x")
    assert ir.play_file("") == (False, "No replay has been saved yet.")
    assert "MP4" in ir.play_file(str(tmp_path / "a.flv"))[1]
    assert "same computer" in ir.play_file(str(tmp_path / "missing.mp4"))[1]
    assert ir.play_file(str(clip)) == (True, "Replay 1.mp4")
    ev, data = emitted[-1]
    assert ev == "instant_replay" and data["url"] == f"/replay/{data['id']}" and data["file_name"] == "Replay 1.mp4"


def test_trigger_save_and_last(tmp_path, emitted, monkeypatch):
    clip = tmp_path / "r.mp4"
    clip.write_bytes(b"x")
    fake = FakeObs(saved=str(clip))
    monkeypatch.setattr(obs_mod, "obs_service", fake)
    assert ir.trigger("save", timeout_s=1) == (True, "r.mp4")
    fake.last = str(clip)
    assert ir.trigger("last") == (True, "r.mp4") and fake.requests == ["save_replay_buffer"]
    no_event = FakeObs(saved=str(clip), event=False)  # no event client: falls back to GetLastReplayBufferReplay
    monkeypatch.setattr(obs_mod, "obs_service", no_event)
    assert ir.trigger("save", timeout_s=0.05) == (True, "r.mp4")
    assert no_event.requests == ["save_replay_buffer", "__last_replay__"]
    monkeypatch.setattr(obs_mod, "obs_service", FakeObs(save_ok=False))
    ok, msg = ir.trigger("save", timeout_s=1)
    assert not ok and "Start the replay buffer" in msg and "Output not running" in msg
    monkeypatch.setattr(obs_mod, "obs_service", FakeObs(connected=False))
    assert ir.trigger() == (False, "OBS isn't connected (Settings → OBS).")


def test_trigger_in_background_runs_on_a_thread(monkeypatch):
    seen = []
    monkeypatch.setattr(ir, "trigger", lambda mode: seen.append(mode) or (False, "x"))
    started = []

    class T:
        def __init__(self, target, name, daemon):
            started.append((name, daemon))
            self.target = target

        def start(self):
            self.target()

    monkeypatch.setattr(ir.threading, "Thread", T)
    ir.trigger_in_background("weird")
    assert seen == ["save"] and started == [("InstantReplay", True)]


def test_connector_action_runs_instant_replay(monkeypatch):
    import asyncio

    from modules.connector_actions import ObsControlAction
    from modules.connector_core import ActionType

    calls = []
    monkeypatch.setattr(ir, "trigger", lambda mode: calls.append(mode) or (False, "nope"))
    action = ObsControlAction(action_id="a", name="n", action_type=ActionType.OBS_CONTROL, operation="instant_replay", obs_arguments={"mode": "last"})
    assert asyncio.run(action.execute({}, {})) is False
    assert calls == ["last"]
