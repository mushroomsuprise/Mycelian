# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Tests for modules/uiwindows/tabs/service_tab.py."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(ROOT / "tests") not in sys.path:
    sys.path.insert(0, str(ROOT / "tests"))

from dataclasses import dataclass  # noqa: E402

import pytest  # noqa: E402
from nicegui import ui  # noqa: E402

from modules.uiwindows.tabs import service_tab as mod  # noqa: E402
from ui_sim import run_ui  # noqa: E402


@dataclass
class Saved:
    enabled: bool = False
    host: str = "127.0.0.1"
    port: int = 80


class Tab(mod.ServiceTab):
    name = title = "Thing"
    key = "livesplit"
    icon = "timer"

    def __init__(self):
        super().__init__()
        self.saved, self.works, self.reloads, self.broken = Saved(), True, 0, False

    def read_settings(self):
        return self.saved

    def write_settings(self, settings):
        if self.works:
            self.saved = settings
        return self.works

    def problem(self, settings):
        return mod.port_problem(settings.port)

    def build_body(self, page):
        with page.column():
            self.switch("enabled", "On", "sub")
            self.text_field("host", "Computer")
            self.port_field("port", "Port", 80)

    def show_status(self):
        if self.broken:
            raise RuntimeError("status")

    def after_reload(self):
        self.reloads += 1


def test_edit_save_and_discard(monkeypatch):
    notes, tabs = [], []
    monkeypatch.setattr(mod, "notify", lambda text, **k: notes.append((k["type"], k["title"])))

    def page():
        tabs.append(Tab())
        tabs[0].build(ui.column())

    async def check(user):
        tab = tabs[0]
        with user.client:
            tab.ui_elements["host"].value = " 10.0.0.5 "
            assert tab.has_unsaved_changes() and tab.buffer.host == "10.0.0.5" and tab.saved.host == "127.0.0.1"
            tab.ui_elements["port"].value = "x"
            assert tab.buffer.port == 0
            tab.save()
            assert notes == [("warning", "Thing settings not saved")] and tab.has_unsaved_changes()
            tab.ui_elements["port"].value = ""
            assert tab.buffer.port == 80
            tab.works = False
            tab.save()
            assert notes[-1][0] == "error" and tab.has_unsaved_changes()
            tab.works = True
            tab.save()
            assert notes[-1][0] == "success" and not tab.has_unsaved_changes() and tab.saved.host == "10.0.0.5"
            tab.ui_elements["enabled"].value = True
            tab.ui_elements["port"].value = "9000"
            assert tab.has_unsaved_changes() and tab.saved == Saved(False, "10.0.0.5", 80)
            tab.discard()
        assert not tab.has_unsaved_changes() and tab.buffer == tab.saved and tab.reloads == 1
        assert tab.ui_elements["port"].value == "80" and tab.ui_elements["enabled"].value is False

    run_ui(page, check)


def test_a_status_that_fails_leaves_the_page_up_and_leaving_stops_it():
    tabs = []

    def page():
        tabs.append(Tab())
        tabs[0].broken = True
        tabs[0].build(ui.column())

    async def check(user):
        await user.should_see("Computer")
        tab = tabs[0]
        with user.client:
            tab.on_exit()
            assert not tab._timer.active
            tab.on_enter()
            assert tab._timer.active

    run_ui(page, check)


def test_leaving_a_page_that_was_never_built():
    Tab().on_exit()


@pytest.mark.parametrize("port, fine", [(1, True), (65535, True), (0, False), (65536, False), ("80", False)])
def test_ports(port, fine):
    assert (mod.port_problem(port) == "") is fine
