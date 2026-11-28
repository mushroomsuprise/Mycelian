# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Tests for modules/unsaved_work.py: finding unsaved edits, the close guard and quitting."""

from __future__ import annotations

import sys
import types
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pytest  # noqa: E402

from modules import tray_controller, unsaved_work  # noqa: E402


@pytest.fixture
def mods(monkeypatch):
    """Fake loaded UI modules (only loaded modules are asked)."""
    made = {}

    def add(name, **attrs):
        mod = types.ModuleType(f"modules.{name}")
        for k, v in attrs.items():
            setattr(mod, k, v)
        monkeypatch.setitem(sys.modules, mod.__name__, mod)
        made[name] = mod
        return mod

    for name in ("uiwindows.settings", "uiwindows.alertsettings", "uiwindows.customsources",
                 "uiwindows.spore_studio.editor_view", "uiwindows.chatbot", "uiwindows.connectors"):
        monkeypatch.delitem(sys.modules, f"modules.{name}", raising=False)
    monkeypatch.setattr(unsaved_work, "_guard_pushed", None)
    monkeypatch.setattr(unsaved_work, "_prompt_open", False)
    return add


def _editor(open_=True, dirty=True):
    return SimpleNamespace(dialog=SimpleNamespace(value=open_, is_deleted=False), _dirty=lambda: dirty)


def test_nothing_loaded_means_nothing_unsaved(mods):
    assert unsaved_work.unsaved_areas() == []


def test_lists_every_dirty_area(mods):
    ui_obj = SimpleNamespace(has_unsaved_changes=lambda: True, _first_dirty_tab_name=lambda: "OBS")
    mods("uiwindows.settings", settings_ui=ui_obj)
    mods("uiwindows.alertsettings", alerts_have_unsaved_changes=lambda: True)
    mods("uiwindows.customsources", source_settings_is_dirty=lambda: False)
    mods("uiwindows.spore_studio.editor_view", spore_studio_has_unsaved_changes=lambda: True)
    mods("uiwindows.chatbot", _active_editor=_editor())
    mods("uiwindows.connectors", _active_editor=_editor(open_=False))
    assert unsaved_work.unsaved_areas() == ["Settings (OBS)", "Alerts", "Spore Studio", "Chatbot editor"]


def test_broken_checks_are_skipped(mods):
    mods("uiwindows.alertsettings", alerts_have_unsaved_changes=lambda: 1 / 0)
    mods("uiwindows.settings", settings_ui=SimpleNamespace(has_unsaved_changes=lambda: 1 / 0))
    assert unsaved_work.unsaved_areas() == []


def test_close_guard_pushes_only_changes(monkeypatch, mods):
    pushed = []
    monkeypatch.setattr(tray_controller, "push_window_method", lambda name, *a: pushed.append((name, a)) or True)
    state = {"areas": []}
    monkeypatch.setattr(unsaved_work, "unsaved_areas", lambda: state["areas"])
    assert unsaved_work.sync_close_guard() is False
    state["areas"] = ["Alerts"]
    assert unsaved_work.sync_close_guard() is True
    unsaved_work.sync_close_guard()
    assert pushed == [("mycelian_set_close_guard", (False,)), ("mycelian_set_close_guard", (True,))]
    unsaved_work.reset_close_guard()
    unsaved_work.sync_close_guard()
    assert len(pushed) == 3


def test_request_quit_without_unsaved_quits(monkeypatch, mods):
    quits = []
    unsaved_work.request_quit("menu", quit_fn=quits.append)
    assert quits == ["menu"]


def test_request_quit_with_unsaved_asks_first(monkeypatch, mods):
    quits, restored, prompts = [], [], []
    monkeypatch.setattr(unsaved_work, "unsaved_areas", lambda: ["Alerts"])
    monkeypatch.setattr(tray_controller, "is_minimized", lambda: True)
    monkeypatch.setattr(tray_controller, "restore_from_tray", lambda *, reason: restored.append(reason))
    monkeypatch.setattr(unsaved_work, "_in_main_page", lambda fn: prompts.append(fn) or True)
    unsaved_work.request_quit("window_close", quit_fn=quits.append)
    assert quits == [] and restored == ["unsaved_quit"] and len(prompts) == 1
    # No page to ask on: nothing visible can be lost, so quit.
    monkeypatch.setattr(unsaved_work, "_in_main_page", lambda fn: False)
    unsaved_work.request_quit("window_close", quit_fn=quits.append)
    assert quits == ["window_close"]


def test_quit_prompt_confirms_and_cancels(monkeypatch, mods):
    from modules import ui_dialog_layout

    shown, quits = [], []
    monkeypatch.setattr(ui_dialog_layout, "confirm_dialog", lambda *a, **kw: shown.append((a, kw)))
    unsaved_work._show_quit_prompt(["Alerts", "Spore Studio"], "menu", quits.append)
    unsaved_work._show_quit_prompt(["Alerts"], "menu", quits.append)  # one prompt at a time
    (args, kw), = shown
    assert "Alerts, Spore Studio" in args[1] and kw["danger"] is True and kw["cancel"] == "Keep editing"
    kw["on_cancel"]()
    assert unsaved_work._prompt_open is False
    unsaved_work._show_quit_prompt(["Alerts"], "menu", quits.append)
    shown[-1][1]["on_confirm"]()
    assert quits == ["menu"] and unsaved_work._prompt_open is False
