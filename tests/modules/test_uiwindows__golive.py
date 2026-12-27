# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Tests for modules/uiwindows/golive.py: the Go Live checklist window."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(ROOT / "tests") not in sys.path:
    sys.path.insert(0, str(ROOT / "tests"))

import pytest  # noqa: E402
from nicegui import ui  # noqa: E402

from modules import golive_checks as gl  # noqa: E402
from modules.help_system import contextual_help  # noqa: E402
from modules.uiwindows import golive as mod  # noqa: E402
from ui_sim import run_ui, until  # noqa: E402


@pytest.fixture
def env(monkeypatch):
    notes = []
    monkeypatch.setattr(mod, "notify", lambda *a, **k: notes.append(k.get("title")))
    return notes


def test_checklist_fix_and_test_alert(env, monkeypatch):
    muted = [True]
    monkeypatch.setattr(gl, "run_checks", lambda: [
        gl.Check("mic", "Microphone", gl.PROBLEM if muted[0] else gl.OK, "Mic", "unmute:Mic" if muted[0] else "", "Unmute")])
    monkeypatch.setattr(gl, "apply_fix", lambda fix: muted.__setitem__(0, False) or True)

    async def alert():
        return True

    monkeypatch.setattr(gl, "send_test_alert", alert)

    async def check(user):
        with user.client:
            w = mod.open_golive()
        assert await until(lambda: len(w.checks) == 1 and not w.busy)
        await user.should_see("1 to look at")
        user.find(kind=ui.button, content="Unmute").click()
        assert await until(lambda: w.checks[0].status == gl.OK)
        await user.should_see("Ready to go live")
        user.find(kind=ui.button, content="Send test alert").click()
        assert await until(lambda: "Test alert sent" in env)

    run_ui(lambda: None, check)


def test_failed_fix_is_reported(env, monkeypatch):
    monkeypatch.setattr(gl, "run_checks", lambda: [gl.Check("mic", "Microphone", gl.PROBLEM, "Mic", "unmute:Mic", "Unmute")])
    monkeypatch.setattr(gl, "apply_fix", lambda fix: 1 / 0)

    async def check(user):
        with user.client:
            w = mod.open_golive()
        assert await until(lambda: len(w.checks) == 1 and not w.busy)
        await user.should_see("Microphone")
        user.find(kind=ui.button, content="Unmute").click()
        assert await until(lambda: "“Unmute” didn't work" in env)

    run_ui(lambda: None, check)


def test_settings_fix_closes_the_window_and_goes_there(env, monkeypatch):
    went = []
    monkeypatch.setattr(contextual_help, "navigate_to_settings_subtab", went.append)
    monkeypatch.setattr(gl, "run_checks", lambda: [
        gl.Check("title", "Title and category", gl.WARN, "No title set", "settings:Stream Profiles", "Stream presets")])

    async def check(user):
        with user.client:
            w = mod.open_golive()
        assert await until(lambda: len(w.checks) == 1 and not w.busy)
        user.find(kind=ui.button, content="Stream presets").click()
        assert await until(lambda: went == ["Stream Profiles"])
        assert w.dialog.value is False

    run_ui(lambda: None, check)
