# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Tests for modules/side_window.py: the main process's side of the Help and Clips windows."""

from __future__ import annotations

import sys
from dataclasses import fields
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT / "tests") not in sys.path:
    sys.path.insert(0, str(ROOT / "tests"))

import pytest  # noqa: E402
from nicegui import app, ui  # noqa: E402

from modules import dataobjects, layout_events, mainuiwindow, native_window_bridge, notification_engine, side_window, tray_controller, updater  # noqa: E402
from modules.help_system import contextual_help, help_browser, help_window  # noqa: E402
from modules.uiwindows import activity_feed, clips_window  # noqa: E402
from ui_sim import run_ui  # noqa: E402


class State:
    def __init__(self):
        self.settings = dataobjects.AppSettings()

    def get_app_settings(self):
        return self.settings

    def update_app_setting(self, field, value):
        assert hasattr(self.settings, field)
        setattr(self.settings, field, value)
        return True


@pytest.fixture
def state(monkeypatch):
    fake = State()
    fake.saved = []
    monkeypatch.setattr(dataobjects, "state_manager", fake)
    monkeypatch.setattr(mainuiwindow, "save_ui_prefs_in_background", lambda: fake.saved.append(1))
    return fake


@pytest.fixture
def pushed(monkeypatch):
    calls = []
    monkeypatch.setattr(tray_controller, "push_window_method", lambda name, *a: calls.append((name, *a)) or True)
    monkeypatch.setattr(tray_controller, "get_window_url", lambda: "http://127.0.0.1:8080/")
    return calls


@pytest.fixture
def window(monkeypatch):
    monkeypatch.setattr(side_window, "_windows", [])
    return side_window.SideWindow("clips", "Mycelian Clips", "/clips", (560, 480))


def event(**args):
    return SimpleNamespace(args=args)


def test_both_processes_know_the_same_windows():
    native = {(w.name, w.title, w.min_size) for w in native_window_bridge.SIDE_WINDOWS}
    ours = {(w.name, w.title, w.min_size) for w in (help_window.HELP, clips_window.CLIPS)}
    assert native == ours
    names = {f.name for f in fields(dataobjects.AppSettings)}
    for name, _title, _size in ours:
        assert {f"{name}_window_{key}" for key in ("width", "height", "x", "y", "has_position")} <= names


def test_rgb_to_hex():
    assert side_window.rgb_to_hex("rgb(25, 25, 35)") == "#191923"
    assert side_window.rgb_to_hex("rgba(255, 0, 10, 0.5)") == "#ff000a"
    assert side_window.rgb_to_hex("#AbCdEf") == "#AbCdEf"
    assert side_window.rgb_to_hex("not a color") is None


# ----- size and position ------------------------------------------------------------------------


def test_size_and_position_come_back(window, state):
    assert not {"x", "width"} & set(window.options())
    window.save_geometry(event(width=1000, height=700, x=-1200, y=40))
    options = window.options()
    assert {k: options[k] for k in ("title", "width", "height", "x", "y")} == {
        "title": "Mycelian Clips", "width": 1000, "height": 700, "x": -1200, "y": 40}
    assert state.saved == [1] and state.settings.help_window_width == 0
    window.save_geometry(event(width=1000, height=700, x=-1200, y=40))
    assert state.saved == [1]  # nothing new


def test_tiny_sizes_are_ignored(window, state):
    window.save_geometry(event(width=100, height=80))
    window.save_geometry(event(width="odd"))
    window.save_geometry(None)
    assert state.saved == [] and "width" not in window.options()


# ----- opening ------------------------------------------------------------------------------------


def test_open_needs_a_native_window(window, state, pushed, monkeypatch):
    monkeypatch.setattr(app.native, "main_window", None)
    assert window.open() is False and pushed == []
    monkeypatch.setattr(app.native, "main_window", object())
    assert window.open(topic="a b", category=None) is True
    name, url, options = pushed[0]
    assert (name, url, options["title"]) == ("mycelian_open_clips_window", "http://127.0.0.1:8080/clips?topic=a+b", "Mycelian Clips")
    window.open()
    assert pushed[1][1] == "http://127.0.0.1:8080/clips"
    window.call("fullscreen", True)
    assert pushed[2] == ("mycelian_fullscreen_clips_window", True)


def test_main_window_comes_to_the_front(pushed, monkeypatch):
    restored = []
    monkeypatch.setattr(tray_controller, "restore_from_tray", lambda **k: restored.append(k))
    side_window.show_main_window()
    assert pushed == [("mycelian_bring_to_front",)] and restored == []
    monkeypatch.setattr(tray_controller, "is_minimized", lambda: True)
    side_window.show_main_window()
    assert len(pushed) == 1 and len(restored) == 1


# ----- the page -----------------------------------------------------------------------------------


def test_the_page_only_gets_what_belongs_there(window, monkeypatch):
    """Dialogs of the app stay out, its shortcuts do nothing, F1 opens the help of this window."""
    helped, view = [], object()
    monkeypatch.setattr(help_browser, "show_help_browser", lambda **k: helped.append(k["topic_id"]))

    def build():
        window.prepare_page(help_topic="twitch_clips")
        window.add_page(view)
        ui.label("Clips here")

    async def check(user):
        client = user.client
        assert window.live[client.id] == (client, view) and window.live_page() == (client, view)
        assert side_window.is_side_client(client) and not side_window.is_side_client(SimpleNamespace(id="other"))
        assert updater._connected_client() is None
        monkeypatch.setattr(activity_feed, "_tab_alive", lambda: False)
        assert activity_feed._get_feed_client() is None
        for name in (layout_events.EVENT_PALETTE, layout_events.EVENT_SAVE_SHORTCUT, layout_events.EVENT_HELP):
            layout_events.handler_for(client, name)(None)
        assert helped == ["twitch_clips"]
        client.delete()
        assert window.live == {} and window.live_page() is None

    run_ui(build, check)


def test_a_link_to_the_app_shows_the_app(window, pushed, monkeypatch):
    went = []
    monkeypatch.setattr(contextual_help, "navigate_to_settings_subtab", lambda sub, **k: went.append(sub))
    action = notification_engine.nav_actions_settings("Twitch")[0]
    notification_engine.run_action(action, message="")

    async def check(user):
        with user.client:
            notification_engine.run_action(action, message="")
            assert pushed == []  # the main window's own page
            window.add_page()
            notification_engine.run_action(action, message="")

    run_ui(lambda: None, check)
    assert went == ["Twitch"] * 3 and pushed == [("mycelian_bring_to_front",)]


def test_a_theme_switch_reaches_open_windows(window, monkeypatch):
    sent = []
    monkeypatch.setattr(side_window, "_theme_css", lambda theme: ":root{--a:1}")
    monkeypatch.setattr(side_window, "_current_theme", lambda: (object(), "light"))
    side_window.push_theme()

    def broken(_js):
        raise RuntimeError("closed")

    window.live = {"a": (SimpleNamespace(run_javascript=broken), None), "b": (SimpleNamespace(run_javascript=sent.append), None)}
    side_window.push_theme()
    assert len(sent) == 1 and ":root{--a:1}" in sent[0] and "Dark.set(false)" in sent[0]
