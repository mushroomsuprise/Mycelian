# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Tests for modules/uiwindows/tabs/retro_tab.py."""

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

from modules import retroapi  # noqa: E402
from modules.game_tracker import service as tracker  # noqa: E402
from modules.uiwindows.tabs import retro_tab as mod  # noqa: E402
from ui_sim import run_ui, until  # noqa: E402

READY = dict(enabled=True, username="Ada", api_key="key")


def test_status_words():
    parts = mod.RetroTab.status_parts
    assert parts(retroapi.RetroSettings(), {}, "")[1] == "Turned off"
    assert parts(retroapi.RetroSettings(enabled=True), {}, "")[1] == "Not set up"
    ready = retroapi.RetroSettings(**READY)
    assert parts(ready, {}, "")[0] == "busy"
    assert parts(ready, {}, "Wrong key.") == ("error", "Problem", "Wrong key.")
    assert parts(ready, {"user": "Ada", "doing": "Playing Tetris"}, "") == ("ok", "Connected", "Playing Tetris")


class Client:
    def __init__(self, error=None):
        self.error, self.asked = error, 0

    def profile(self):
        self.asked += 1
        if self.error:
            raise self.error
        return {"user": "Ada", "avatar": "", "points": 1234, "softcore_points": 0, "doing": "Playing Tetris"}


@pytest.fixture
def world(monkeypatch):
    w = {"settings": retroapi.RetroSettings(**READY), "client": Client(), "synced": []}
    monkeypatch.setattr(retroapi, "load_settings", lambda: w["settings"])
    monkeypatch.setattr(retroapi, "save_settings", lambda s: w.update(settings=s) or True)
    monkeypatch.setattr(retroapi, "get_client", lambda: w["client"])
    monkeypatch.setattr(tracker, "get_service", lambda: type("S", (), {"sync_now": lambda self, p: w["synced"].append(p)})())
    return w


def show(check):
    tabs = []

    def page():
        tabs.append(mod.RetroTab())
        tabs[0].build(ui.column())

    async def go(user):
        await check(user, tabs[0])

    run_ui(page, go)


def test_profile_is_read_once_and_saving_reads_it_again(world):
    async def check(user, tab):
        assert await until(lambda: bool(tab._profile))
        await user.should_see("Playing Tetris")
        await user.should_see("1,234")
        with user.client:
            tab.refresh_status()
        assert world["client"].asked == 1
        with user.client:
            tab.ui_elements["username"].value = "Grace"
            tab.save()
        assert world["settings"].username == "Grace" and world["synced"] == ["retro"]
        assert await until(lambda: world["client"].asked == 2 and bool(tab._profile))

    show(check)


def test_a_wrong_key_is_told(world):
    world["client"] = Client(retroapi.RetroAPIError("Wrong key"))

    async def check(user, tab):
        assert await until(lambda: tab._error == "Wrong key.")
        await user.should_see("Wrong key.")

    show(check)


def test_turned_off_asks_nothing(world):
    world["settings"] = retroapi.RetroSettings(enabled=False, username="Ada", api_key="key")

    async def check(user, tab):
        await user.should_see("Turned off")
        assert world["client"].asked == 0

    show(check)
