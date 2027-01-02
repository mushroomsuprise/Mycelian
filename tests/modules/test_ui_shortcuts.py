# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Tests for modules/ui_shortcuts.py: the Ctrl/Cmd+S save shortcut."""

from __future__ import annotations

import re
import sys
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pytest  # noqa: E402

from modules import layout_events, ui_shortcuts  # noqa: E402
from modules.uiwindows import alertsettings, chatbot, connectors, customsources  # noqa: E402
from modules.uiwindows import settings as settings_mod  # noqa: E402


@pytest.fixture
def env(monkeypatch):
    state = SimpleNamespace(tab="Activity Feed", calls=[])
    monkeypatch.setattr(ui_shortcuts, "_current_main_tab", lambda: state.tab)
    monkeypatch.setattr(chatbot, "_active_editor", None)
    monkeypatch.setattr(connectors, "_active_editor", None)
    return state


def _editor(calls, *, open_=True, fail=False):
    def save():
        if fail:
            raise RuntimeError("boom")
        calls.append("editor saved")

    return SimpleNamespace(dialog=SimpleNamespace(value=open_, is_deleted=False), save=save)


def test_open_editor_wins_over_the_tab(env, monkeypatch):
    env.tab = "Alerts"
    monkeypatch.setattr(connectors, "_active_editor", _editor(env.calls))
    assert ui_shortcuts.handle_save_shortcut() == "editor" and env.calls == ["editor saved"]
    # A closed editor is ignored; a failing one is logged, not raised.
    monkeypatch.setattr(connectors, "_active_editor", _editor(env.calls, open_=False))
    monkeypatch.setattr(chatbot, "_active_editor", _editor(env.calls, fail=True))
    assert ui_shortcuts.handle_save_shortcut() == ""


def test_saves_the_dirty_tab_in_front(env, monkeypatch):
    saved = []
    monkeypatch.setattr(alertsettings, "alerts_have_unsaved_changes", lambda: True)
    monkeypatch.setattr(alertsettings, "save_active_alert", lambda done: saved.append("alerts"))
    monkeypatch.setattr(customsources, "source_settings_is_dirty", lambda: True)
    monkeypatch.setattr(customsources, "save_open_source_settings", lambda: saved.append("source") or True)
    ui = SimpleNamespace(_active_tab_name="OBS", _tab_is_dirty=lambda n: n == "OBS",
                         save_tab=lambda n: saved.append(f"settings:{n}"))
    monkeypatch.setattr(settings_mod, "settings_ui", ui)
    for tab, expected in (("Alerts", "alerts"), ("Source Settings", "source"), ("Settings", "settings:OBS")):
        env.tab = tab
        assert ui_shortcuts.handle_save_shortcut() == tab
        assert saved[-1] == expected
    env.tab = "Connectors"  # nothing to save here
    assert ui_shortcuts.handle_save_shortcut() == ""


def test_clean_tabs_and_errors_save_nothing(env, monkeypatch):
    monkeypatch.setattr(alertsettings, "alerts_have_unsaved_changes", lambda: False)
    env.tab = "Alerts"
    assert ui_shortcuts.handle_save_shortcut() == ""
    monkeypatch.setattr(customsources, "source_settings_is_dirty", lambda: (_ for _ in ()).throw(RuntimeError()))
    env.tab = "Source Settings"
    assert ui_shortcuts.handle_save_shortcut() == ""


def test_install_routes_the_page_event(monkeypatch):
    seen = {}
    monkeypatch.setattr(layout_events, "set_default", lambda event, handler: seen.update({event: handler}))
    ui_shortcuts.install()
    assert seen == {layout_events.EVENT_SAVE_SHORTCUT: ui_shortcuts.handle_save_shortcut,
                    layout_events.EVENT_SPORE_DIRTY: ui_shortcuts._on_spore_dirty,
                    layout_events.EVENT_SPORE_HOST: ui_shortcuts._on_spore_host,
                    layout_events.EVENT_PALETTE: ui_shortcuts._on_palette,
                    layout_events.EVENT_HELP: ui_shortcuts._on_help}
    assert layout_events.EVENT_SPORE_DIRTY in layout_events.EVENTS
    assert "'mycelian-spore-dirty'" in ui_shortcuts.SHORTCUTS_HEAD_HTML
    assert "contentWindow === e.source" in ui_shortcuts.SHORTCUTS_HEAD_HTML  # only our own frames
    # Reload / Open in browser / ready from the editor's top bar: known actions only.
    assert layout_events.EVENT_SPORE_HOST in layout_events.EVENTS
    assert "'mycelian-spore-host'" in ui_shortcuts.SHORTCUTS_HEAD_HTML
    assert "action !== 'open-external'" in ui_shortcuts.SHORTCUTS_HEAD_HTML
    assert "action !== 'export-to'" in ui_shortcuts.SHORTCUTS_HEAD_HTML
    assert layout_events.EVENT_SAVE_SHORTCUT in layout_events.EVENTS
    js = ui_shortcuts.SHORTCUTS_HEAD_HTML
    # Ctrl on Windows/Linux, Cmd on macOS; leaves keys someone else handled alone.
    assert "e.metaKey || e.ctrlKey" in js and "defaultPrevented" in js and "'mycelian-save'" in js


def test_editor_host_requests_reach_the_editor_view(monkeypatch):
    from types import SimpleNamespace
    from modules.uiwindows.spore_studio import editor_view

    seen = []
    monkeypatch.setattr(editor_view, "on_editor_host", lambda event: seen.append(event.args))
    ui_shortcuts._on_spore_host(SimpleNamespace(args={"action": "ready"}))
    assert seen == [{"action": "ready"}]


def test_help_requests_from_our_frames_open_the_help_window(monkeypatch):
    from types import SimpleNamespace
    from modules.help_system import help_browser

    opened = []
    monkeypatch.setattr(help_browser, "show_help_browser", lambda topic_id=None, category=None: opened.append(topic_id))
    ui_shortcuts._on_help(SimpleNamespace(args={"topic": "spore_studio_overview"}))
    ui_shortcuts._on_help(SimpleNamespace(args={"topic": "../../etc"}))  # not a topic id: help home
    ui_shortcuts._on_help(SimpleNamespace(args=None))
    assert opened == ["spore_studio_overview", None, None]
    monkeypatch.setattr(help_browser, "show_help_browser", lambda **_k: (_ for _ in ()).throw(RuntimeError()))
    ui_shortcuts._on_help(SimpleNamespace(args={"topic": "x"}))  # logged, not raised
    js = ui_shortcuts.SHORTCUTS_HEAD_HTML
    assert "'mycelian-open-help'" in js and "'mycelian-help'" in js
    assert layout_events.EVENT_HELP in layout_events.EVENTS


def test_f1_opens_help_for_the_tab_in_front(monkeypatch):
    from types import SimpleNamespace
    from modules.help_system import contextual_help, help_browser

    js = ui_shortcuts.SHORTCUTS_HEAD_HTML
    assert "e.key !== 'F1'" in js and "context: true" in js  # the page reports F1 as a help request
    opened = []
    monkeypatch.setattr(help_browser, "show_help_browser", lambda topic_id=None, category=None: opened.append(("browser", topic_id)))
    monkeypatch.setattr(contextual_help, "_open_help_target", lambda target: opened.append(("target", target)))
    monkeypatch.setattr(contextual_help, "get_current_tab_context", lambda: ("Alerts", None))
    ui_shortcuts._on_help(SimpleNamespace(args={"topic": "", "context": True}))
    assert opened == [("target", contextual_help.get_help_target_for_tab("Alerts", None))]
    # A tab with no help of its own: the help home.
    monkeypatch.setattr(contextual_help, "get_current_tab_context", lambda: ("unknown", None))
    ui_shortcuts._on_help(SimpleNamespace(args={"topic": "", "context": True}))
    assert opened[-1] == ("browser", None)
    # A topic from an embedded editor still wins over the tab in front.
    ui_shortcuts._on_help(SimpleNamespace(args={"topic": "spore_studio_overview", "context": True}))
    assert opened[-1] == ("browser", "spore_studio_overview")


def test_everything_the_editor_asks_the_app_for_gets_through():
    studio = ROOT / "assets" / "default_assets" / "spore_studio"
    asked = set()
    for script in studio.glob("*.js"):
        text = script.read_text(encoding="utf-8")
        asked |= set(re.findall(r"postToHost\(\"([\w-]+)\"", text))
        asked |= set(re.findall(r'"mycelian-spore-host", action: "([\w-]+)"', text))
    assert {"ready", "reload", "packs", "export-to"} <= asked
    accepted = set(re.findall(r"action !== '([\w-]+)'", ui_shortcuts.SHORTCUTS_HEAD_HTML))
    assert asked <= accepted
