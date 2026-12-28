# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Tests for modules/uiwindows/tabs/livesplit_tab.py."""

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

from modules import livesplit_service as ls  # noqa: E402
from modules.uiwindows.tabs import livesplit_tab as mod  # noqa: E402
from ui_sim import run_ui  # noqa: E402

RUN = {"game": "Celeste", "category": "Any%", "phase": ls.RUNNING, "splits": [{}, {}], "attempts": 41, "best_time": "31:20"}
EMPTY = {"game": "", "category": "", "phase": ls.NOT_RUNNING, "splits": [], "attempts": 0, "best_time": ""}


def test_status_words():
    parts = mod.LiveSplitTab.status_parts
    assert parts("connected", "", RUN) == ("ok", "Connected", "Celeste · Any%", "Run in progress")
    assert parts("connected", "", EMPTY)[2:] == ("No splits open", "Ready for a run")
    assert parts("connecting", "Start the TCP server", EMPTY)[3] == "Start the TCP server"
    assert parts("error", "", EMPTY)[3] == "Couldn't connect"
    assert parts("disabled", "", EMPTY)[1] == "Turned off"


class Service:
    status, status_detail, compares, stored_unread = "connected", "", False, False

    def __init__(self):
        self.saved, self.now = ls.LiveSplitSettings(), RUN

    def load(self):
        return self.saved

    def save_settings(self, settings):
        self.saved = settings
        return True

    def state(self):
        return self.now


@pytest.fixture
def service(monkeypatch):
    found = Service()
    monkeypatch.setattr(ls, "get_livesplit_service", lambda: found)
    return found


def test_page_shows_the_run_saves_and_makes_an_overlay(service, monkeypatch):
    notes, tabs, answers = [], [], [(True, "speedrun_splits"), (False, "No room")]
    monkeypatch.setattr(mod, "notify", lambda text, **k: notes.append((k["type"], text)))
    monkeypatch.setattr(ls, "create_overlay", lambda: answers.pop(0))

    def page():
        tabs.append(mod.LiveSplitTab())
        tabs[0].build(ui.column())

    async def check(user):
        tab = tabs[0]
        await user.should_see("Celeste · Any%")
        await user.should_see("31:20")
        assert "see the note below" in tab._card._meta.content and ">Off<" in tab._card._meta.content
        with user.client:
            tab.ui_elements["port"].value = "99999"
            tab.save()
            assert service.saved.port == ls.DEFAULT_PORT and tab.has_unsaved_changes()
            tab.ui_elements["port"].value = "17000"
            tab.save()
            assert service.saved.port == 17000 and not tab.has_unsaved_changes()
            await tab.create_overlay()
            await tab.create_overlay()
        assert notes[0][0] == "success" and "speedrun_splits" in notes[0][1] and notes[1] == ("warning", "No room")
        service.status, service.now = "disabled", EMPTY
        with user.client:
            tab.refresh_status()
        await user.should_not_see("31:20")

    run_ui(page, check)
