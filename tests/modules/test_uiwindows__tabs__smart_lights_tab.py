# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Tests for modules/uiwindows/tabs/smart_lights_tab.py."""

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

from modules import smart_lights as sl  # noqa: E402
from modules.smart_light_drivers import LightError, LinkButtonError  # noqa: E402
from modules.uiwindows.tabs import smart_lights_tab as mod  # noqa: E402
from ui_sim import run_ui  # noqa: E402

DESK = {"id": "wled:1", "name": "Desk", "kind": "wled", "host": "h"}


class Service:
    stored_unread = False

    def __init__(self):
        self.saved, self.problems, self.ran, self.presses, self.asked = [], {}, [], 0, 0

    def lights(self):
        return [dict(x) for x in self.saved]

    def rename(self, light_id, name):
        self.saved = [{**x, "name": name.strip()} if x["id"] == light_id else x for x in self.saved]

    def remove(self, light_id):
        self.saved = [x for x in self.saved if x["id"] != light_id]

    def run(self, effect, ids):
        self.ran.append(ids)

    def add_wled(self, host):
        if host != "h":
            raise LightError(f"WLED at {host} doesn't answer")
        new = not self.saved
        self.saved = [DESK]
        return int(new)

    def connect_hue(self, host):
        self.asked += 1
        if self.asked <= self.presses:
            raise LinkButtonError("press")
        return 2, "Hue Bridge"


@pytest.fixture
def world(monkeypatch):
    service, notes = Service(), []
    monkeypatch.setattr(sl, "get_smart_lights", lambda: service)
    monkeypatch.setattr(mod, "notify", lambda text, **k: notes.append((k["title"], text)))
    monkeypatch.setattr(mod, "PAIR_GAP_S", 0.01)
    return service, notes


def show(check):
    tabs = []

    def page():
        tabs.append(mod.SmartLightsTab())
        tabs[0].build(ui.column())

    async def go(user):
        with user.client:
            await check(user, tabs[0])

    run_ui(page, go)


def test_add_name_try_and_remove_a_light(world):
    service, notes = world

    async def check(user, tab):
        await user.should_see("No lights yet. Add them on the right.")
        box = tab.ui_elements["wled_host"]
        box.value = "nope"
        await tab.add_wled()
        assert notes[-1] == ("Light not added", "WLED at nope doesn't answer.") and box.value == "nope"
        box.value = "h"
        await tab.add_wled()
        assert notes[-1] == ("Lights added", "1 new light.") and box.value == ""
        await user.should_see("Desk")
        await user.should_see("1 light")
        box.value = "h"
        await tab.add_wled()
        assert notes[-1][0] == "Nothing new"
        tab._start_rename("wled:1")
        await tab._rename("wled:1", "  ")
        await user.should_see("Desk")
        await tab._rename("wled:1", "Shelf")
        await user.should_see("Shelf")
        await tab.test("wled:1")
        assert service.ran == [["wled:1"]]
        service.problems = {"wled:1": "WLED at h doesn't answer"}
        tab.refresh()
        await user.should_see("WLED at h doesn't answer")
        await tab.remove("wled:1")
        await user.should_see("No lights yet. Add them on the right.")
        assert not tab.has_unsaved_changes()

    show(check)


def test_hue_waits_for_the_button(world):
    service, notes = world
    service.presses = 3

    async def check(user, tab):
        await tab.connect_hue()
        assert service.asked == 4 and notes == [("Hue Bridge connected", "2 new lights.")]
        assert not tab._pairing and not tab._pair_note.default_slot.children

    show(check)


def test_hue_gives_up_and_leaving_the_page_stops_asking(world, monkeypatch):
    service, notes = world
    service.presses = 999
    monkeypatch.setattr(mod, "PAIR_TRIES", 3)

    async def check(user, tab):
        await tab.connect_hue()
        assert service.asked == 3 and "wasn't pressed" in notes[-1][1]
        asked = service.connect_hue

        def leave(host):
            tab.on_exit()
            return asked(host)

        monkeypatch.setattr(service, "connect_hue", leave)
        await tab.connect_hue()
        assert service.asked == 4 and len(notes) == 1

    show(check)


def test_find_a_bridge(world, monkeypatch):
    _service, notes = world
    found = [["10.0.0.9"], []]
    monkeypatch.setattr(mod, "find_hue_bridges", lambda: found.pop(0))

    async def check(user, tab):
        await tab.find_bridge()
        assert tab.ui_elements["hue_host"].value == "10.0.0.9" and not notes
        await tab.find_bridge()
        assert notes[0][0] == "No Hue bridge found"

    show(check)
