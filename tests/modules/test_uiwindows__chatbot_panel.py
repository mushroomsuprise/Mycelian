# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Tests for modules/uiwindows/chatbot_panel.py: the shared base of the live Chatbot tabs."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
for _path in (str(ROOT), str(ROOT / "tests")):
    if _path not in sys.path:
        sys.path.insert(0, _path)

from types import SimpleNamespace  # noqa: E402

import pytest  # noqa: E402
from nicegui import ui  # noqa: E402

from modules.help_system import contextual_help  # noqa: E402
from modules.uiwindows import (chatbot_ads, chatbot_games, chatbot_giveaways, chatbot_polls,  # noqa: E402
                               chatbot_predictions, chatbot_qa, chatbot_queue, chatbot_songs)
from modules.uiwindows.chatbot_panel import ChatbotPanel  # noqa: E402
from ui_sim import run_ui  # noqa: E402


class FakeTimer:
    def __init__(self, fails=False):
        self.cancelled = 0
        self.fails = fails

    def cancel(self):
        self.cancelled += 1
        if self.fails:
            raise RuntimeError("client gone")


class FakeHtml:
    is_deleted = False

    def __init__(self):
        self.shown = []

    def set_content(self, markup):
        self.shown.append(markup)


@pytest.mark.parametrize("module", [chatbot_ads, chatbot_games, chatbot_giveaways, chatbot_polls,
                                    chatbot_predictions, chatbot_qa, chatbot_queue, chatbot_songs])
def test_every_live_tab_uses_the_shared_base(module):
    panels = [v for v in vars(module).values() if isinstance(v, type) and issubclass(v, ChatbotPanel) and v is not ChatbotPanel]
    assert panels, module.__name__


def test_building_again_replaces_the_page():
    panel = ChatbotPanel()
    seen = {}

    def build():
        container = ui.column()
        with container:
            ui.label("Old content")
        panel._build_root(container)
        with panel.root:
            ui.label("New content")
        seen["container"] = container

    async def check(user):
        await user.should_see("New content")
        await user.should_not_see("Old content")
        assert {"gp-wrap", "w-full"} <= set(panel.root.classes)
        assert not panel._closed()
        first = panel.root
        with user:
            panel._build_root(seen["container"])
        assert first.is_deleted and not panel.root.is_deleted

    run_ui(build, check)


def test_timer_stops_once_even_when_its_page_is_gone():
    panel = ChatbotPanel()
    panel._stop_timer()  # nothing started yet
    for timer in (FakeTimer(), FakeTimer(fails=True)):
        panel._timer = timer
        panel._stop_timer()
        panel._stop_timer()
        assert timer.cancelled == 1 and panel._timer is None


def test_a_tick_stops_the_timer_only_after_the_page_closed():
    panel = ChatbotPanel()
    panel._timer = timer = FakeTimer()
    panel.root = SimpleNamespace(is_deleted=False)
    assert panel._closed() is False and timer.cancelled == 0
    panel.root.is_deleted = True
    assert panel._closed() is True and timer.cancelled == 1
    panel.root = None
    assert panel._closed() is True


def test_html_is_sent_only_when_it_changed():
    panel, first, second = ChatbotPanel(), FakeHtml(), FakeHtml()
    for markup in ("a", "a", "b", "b", "a"):
        panel._set_html(first, "list", markup)
    panel._set_html(second, "head", "a")  # each key remembers its own content
    assert first.shown == ["a", "b", "a"] and second.shown == ["a"]


def test_html_of_a_closed_page_is_left_alone():
    panel, element = ChatbotPanel(), FakeHtml()
    element.is_deleted = True
    panel._set_html(element, "list", "a")
    panel._set_html(None, "list", "a")
    assert element.shown == [] and panel._seen == {}


def test_twitch_settings_link(monkeypatch):
    opened = []
    monkeypatch.setattr(contextual_help, "navigate_to_settings_subtab", lambda sub, main_tab: opened.append((main_tab, sub)))
    ChatbotPanel()._open_twitch_settings()
    assert opened == [("Settings", "Twitch")]
    monkeypatch.delattr(contextual_help, "navigate_to_settings_subtab")
    ChatbotPanel()._open_twitch_settings()  # must not raise
