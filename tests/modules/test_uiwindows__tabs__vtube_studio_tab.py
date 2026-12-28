# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Tests for modules/uiwindows/tabs/vtube_studio_tab.py."""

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

from modules import vtube_studio_service as vts  # noqa: E402
from modules.uiwindows.tabs import vtube_studio_tab as mod  # noqa: E402
from ui_sim import run_ui  # noqa: E402


def test_status_words():
    parts = mod.VTubeStudioTab.status_parts
    assert parts("connected", "", "Mossy") == ("ok", "Connected", "Mossy")
    assert parts("connected", "", "")[2] == "Connected · no model loaded"
    assert parts("approve", "Click Allow", "")[:2] == ("warn", "Waiting for you")
    assert parts("error", "Denied", "") == ("error", "Problem", "Denied")
    assert parts("connecting", "", "")[2] == "Connecting…"
    assert parts("disabled", "", "")[1] == "Turned off"


class Service:
    stored_unread = False

    def __init__(self):
        self.saved, self.calls, self.fail = vts.VTubeStudioSettings(), [], False
        self.status, self.status_detail, self.model = "connected", "", "Mossy"
        self.hotkeys, self.expressions, self.items = [{}, {}], [{}], [{}, {}, {}]

    def load(self):
        return self.saved

    def save_settings(self, settings):
        self.saved = settings
        return True

    def restart(self):
        self.calls.append("restart")

    def refresh(self):
        self.calls.append("refresh")

    def throw_item(self, item):
        if self.fail:
            raise vts.VTubeStudioError("No model is loaded")
        self.calls.append(item)


@pytest.fixture
def service(monkeypatch):
    found = Service()
    monkeypatch.setattr(vts, "get_vtube_studio_service", lambda: found)
    return found


def test_page_shows_only_the_buttons_that_work_now(service, monkeypatch):
    notes, tabs = [], []
    monkeypatch.setattr(mod, "notify", lambda text, **k: notes.append((k["title"], text)))

    def page():
        tabs.append(mod.VTubeStudioTab())
        tabs[0].build(ui.column())

    async def check(user):
        tab = tabs[0]

        def shown():
            return tab._again.visible, tab._refresh.visible, tab._throw.visible

        await user.should_see("Mossy")
        assert shown() == (False, True, True)
        with user.client:
            await tab.test_throw()
            await tab.refresh_lists()
            assert service.calls == [vts.ANY_ITEM, "refresh"] and not notes
            service.fail = True
            await tab.test_throw()
            assert notes == [("Nothing was thrown", "No model is loaded.")]
            service.model = ""
            tab.refresh_status()
            assert shown() == (False, True, False)
            service.status, service.status_detail = "error", "You clicked Deny"
            await tab.connect_again()
        assert service.calls[-1] == "restart" and shown() == (True, False, False)
        await user.should_see("You clicked Deny")
        with user.client:
            tab.ui_elements["port"].value = "0"
            tab.save()
            assert service.saved.port == vts.DEFAULT_PORT
            tab.ui_elements["port"].value = "8002"
            tab.save()
        assert service.saved.port == 8002

    run_ui(page, check)
