# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Main-process logic of the separate help window (modules/help_system/help_window.py)."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from modules import side_window, tray_controller
from modules.help_system import help_window


@pytest.fixture
def pushed(monkeypatch):
    calls = []
    monkeypatch.setattr(tray_controller, "push_window_method", lambda name, *a: calls.append((name, a)) or True)
    monkeypatch.setattr(tray_controller, "get_window_url", lambda: "http://127.0.0.1:8080/")
    monkeypatch.setattr(help_window.HELP, "live", {})
    monkeypatch.setattr(help_window.HELP, "options", lambda: {"title": help_window.HELP.title})
    return calls


def test_open_returns_false_without_native(pushed, monkeypatch):
    monkeypatch.setattr(side_window, "native_available", lambda: False)
    assert help_window.open_help_window("twitch_setup") is False
    assert pushed == []


def test_open_pushes_window_request(pushed, monkeypatch):
    monkeypatch.setattr(side_window, "native_available", lambda: True)
    assert help_window.open_help_window("twitch_setup") is True
    name, (url, options) = pushed[0]
    assert name == "mycelian_open_help_window"
    assert url == "http://127.0.0.1:8080/help?topic=twitch_setup"
    assert options["title"] == help_window.HELP.title


def test_open_category_url(pushed, monkeypatch):
    monkeypatch.setattr(side_window, "native_available", lambda: True)
    help_window.open_help_window(category="connection_guides")
    assert pushed[0][1][0].endswith("/help?category=connection_guides")


def test_open_reuses_live_window(pushed, monkeypatch):
    navigated = []

    class FakeClient:
        has_socket_connection = True

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    browser = SimpleNamespace(navigate_to=navigated.append, _navigate_to_category=navigated.append)
    help_window.HELP.live["c1"] = (FakeClient(), browser)
    monkeypatch.setattr(side_window, "native_available", lambda: True)

    assert help_window.open_help_window("guide_psn") is True
    assert navigated == ["guide_psn"]
    assert pushed == [("mycelian_focus_help_window", ())]


def test_disconnected_live_window_is_skipped(pushed, monkeypatch):
    help_window.HELP.live["gone"] = (SimpleNamespace(has_socket_connection=False), SimpleNamespace())
    monkeypatch.setattr(side_window, "native_available", lambda: True)
    help_window.open_help_window("guide_psn")
    assert pushed[0][0] == "mycelian_open_help_window"
