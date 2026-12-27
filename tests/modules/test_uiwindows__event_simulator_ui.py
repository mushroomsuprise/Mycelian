# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Tests for modules/uiwindows/event_simulator_ui.py: the event simulator window."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT / "tests") not in sys.path:
    sys.path.insert(0, str(ROOT / "tests"))

import pytest  # noqa: E402

from modules import database_manager, event_simulator as sim  # noqa: E402
from modules.uiwindows import event_simulator_ui as mod  # noqa: E402
from ui_sim import run_ui, until  # noqa: E402


class FakeSimulator:
    def __init__(self):
        self.running, self.script, self.step, self.phase, self.notes, self.ended = False, None, -1, "", {}, ""
        self.calls, self.answer = [], (True, "")

    def start(self, script, speed):
        self.calls.append((script["name"], speed))
        if self.answer[0]:
            self.running, self.script, self.step, self.phase = True, script, 0, "playing"
        return self.answer

    def stop(self):
        self.calls.append("stop")


@pytest.fixture
def env(monkeypatch):
    docs, notes, fake = {}, [], FakeSimulator()
    monkeypatch.setattr(database_manager, "get_data_checked", lambda path: (docs.get(path), True))
    monkeypatch.setattr(database_manager, "set_data", lambda path, value: docs.__setitem__(path, value) or True)
    monkeypatch.setattr(sim, "_store", sim.SavedItems("Alerts/SimulatorScripts", sim._clean, limit=2))
    monkeypatch.setattr(sim, "get_simulator", lambda: fake)
    monkeypatch.setattr(mod, "notify", lambda *a, **k: notes.append(k.get("title")))
    monkeypatch.setattr(mod, "confirm_dialog", lambda *a, on_confirm, **k: on_confirm())
    fake.notes_shown = notes
    return fake


def test_play_progress_and_result(env):
    async def check(user):
        with user.client:
            w = mod.open_simulator()
        await user.should_see("Raid with 50 → 20 gift subs → Hype train to level 3")
        with user.client:
            w._set_speed(type("E", (), {"value": 5.0}))
            env.answer = (False, "You're live.")
            await w.play(sim.EXAMPLES[0])
            assert env.notes_shown == ["The simulation didn't start"]
            env.answer = (True, "")
            await w.play(sim.EXAMPLES[0])
        assert env.calls[-1] == ("Big moment", 5.0)
        await user.should_see("Step 1 of 3: Raid with 50")
        env.phase = "alerts"
        assert await until(lambda: w.shown[2] == "alerts")
        await user.should_see("Waiting for the last alerts to finish")
        w.stop()
        assert env.calls[-1] == "stop"
        env.running, env.phase, env.notes = False, "", {0: "No <alert> is set up"}
        assert await until(lambda: w.shown[0] is False)
        await user.should_see("Big moment is finished")
        env.ended = "You're live."
        assert await until(lambda: w.shown[4])
        await user.should_see("Big moment was stopped")

    run_ui(lambda: None, check)


def test_make_edit_and_delete_a_script(env):
    async def check(user):
        with user.client:
            w = mod.open_simulator()
            w.edit({})
            w.save()
            assert env.notes_shown == ["Name missing"]
            w.name.value = "Mine"
            w.steps[0]["amount"] = "70"
            w.add_step()
            w.change_kind(1, "bit")
            assert w.steps[1] == {"kind": "bit", "amount": 100, "name": "", "message": "", "wait": 5.0}
            w.change_kind(1, "bit")
            w.move_step(1, -1)
            w.save()
        saved = sim.store().all()
        assert [(s["kind"], s["amount"]) for s in saved[0]["steps"]] == [("bit", 100), ("raid", 70)] and w.editing is None
        await user.should_see("100 bits → Raid with 70")
        with user.client:
            w.edit(saved[0])
            w.remove_step(0)
            w.save()
            assert len(sim.store().all()) == 1 and len(sim.store().all()[0]["steps"]) == 1
            for _ in range(2):  # the second one is over this test's limit
                w.edit({"name": "Copy", "steps": sim.EXAMPLES[0]["steps"]})
                w.save()
            assert env.notes_shown[-1] == "Couldn't save the script"
            w.steps = [dict(w.steps[0]) for _ in range(sim.MAX_STEPS)]
            w.add_step()
            assert env.notes_shown[-1] == "No more room" and len(w.steps) == sim.MAX_STEPS
            w.edit(saved[0])
            w.delete(saved[0])
        assert w.editing is None and [s["name"] for s in sim.store().all()] == ["Copy"]

    run_ui(lambda: None, check)
