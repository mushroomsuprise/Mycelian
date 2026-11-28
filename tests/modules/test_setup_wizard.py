# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Tests for modules/setup_wizard.py: first-run wizard steps, checks and chip."""

from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(ROOT / "tests") not in sys.path:
    sys.path.insert(0, str(ROOT / "tests"))

import pytest  # noqa: E402
from nicegui import ui  # noqa: E402

from modules import setup_wizard as sw  # noqa: E402
from ui_sim import run_ui, until  # noqa: E402


@pytest.fixture
def env(monkeypatch):
    state = SimpleNamespace(complete=False, configured=False, twitch=False, obs=False, saved=[], nav=[])
    monkeypatch.setattr(sw, "_state", {"overlay_found": None, "test_sent": False, "chip": None, "dialog": None})
    monkeypatch.setattr(sw, "setup_complete", lambda: state.complete)
    monkeypatch.setattr(sw, "setup_already_done_elsewhere", lambda: state.configured)
    monkeypatch.setattr(sw, "twitch_connected", lambda: state.twitch)
    monkeypatch.setattr(sw, "obs_connected", lambda: state.obs)
    monkeypatch.setattr(sw, "obs_has_mycelian_overlay", lambda: True)
    from modules import mainuiwindow
    from modules.help_system import contextual_help

    def remember(field, value):
        state.saved.append((field, value))
        state.complete = bool(value)

    monkeypatch.setattr(mainuiwindow, "remember_ui_pref", remember)
    monkeypatch.setattr(contextual_help, "navigate_to_settings_subtab",
                        lambda sub, main_tab=None: state.nav.append(sub))
    return state


def test_first_launch_rules(env, monkeypatch):
    opened = []
    monkeypatch.setattr(sw, "open_setup_wizard", lambda: opened.append(1))
    env.configured = True  # existing install: marked done silently
    assert sw.maybe_show_on_first_launch() is False
    assert env.saved == [("setup_complete", True)] and opened == []
    env.complete, env.configured = False, False
    sw._state.pop("prompted", None)
    assert sw.maybe_show_on_first_launch() is True and opened == [1]
    assert sw.maybe_show_on_first_launch() is False  # once per app run (tray restores rebuild the page)


def test_wizard_steps_progress_chip_and_finish(env):
    def build():
        sw.create_continue_chip()

    async def check(user):
        with user.client:
            sw.open_setup_wizard()
        await user.should_see("Set up Mycelian")
        # OBS isn't connected, so the overlay check settles to "not found".
        assert await until(lambda: sw._state["overlay_found"] is False)
        await user.should_see("0 of 4 done")
        env.twitch = True
        sw._refresh_dialog()
        await user.should_see("1 of 4 done")
        user.find(kind=ui.button, content="Open OBS settings").click()
        assert env.nav == ["OBS"] and sw._state["chip"].visible  # left for a step: chip shows
        env.obs = True
        with user.client:
            sw.open_setup_wizard()
        assert await until(lambda: sw._state["overlay_found"] is True)
        await user.should_see("3 of 4 done")
        user.find(kind=ui.button, content="Finish").click()
        assert env.saved == [("setup_complete", True)] and not sw._state["chip"].visible

    run_ui(build, check)


def test_test_alert_step_uses_the_follow_alert(env, monkeypatch):
    from modules import connector_actions

    played = []

    class FakeAction:
        def __init__(self, alert_type, alert_data):
            played.append((alert_type, alert_data))

        async def execute(self, trigger, event):
            return True

    monkeypatch.setattr(connector_actions, "TriggerAlertAction", FakeAction)

    def build():
        ui.label("host")

    async def check(user):
        with user.client:
            sw.send_test_alert()
        assert await until(lambda: sw._state["test_sent"])
        assert played == [("follow", {"username": "Mycelian test"})]

    run_ui(build, check)


def test_skip_hides_chip_without_completing(env):
    def build():
        sw.create_continue_chip()

    async def check(user):
        with user.client:
            sw.open_setup_wizard()
        sw._sync_chip(show=True)
        user.find(kind=ui.button, content="Skip for now").click()
        assert env.saved == [] and not sw._state["chip"].visible

    run_ui(build, check)
