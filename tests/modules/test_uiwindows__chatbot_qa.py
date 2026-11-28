# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Tests for modules/uiwindows/chatbot_qa.py: the Chatbot Q&A tab (on screen, pending, queue, setup)."""

from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(ROOT / "tests") not in sys.path:
    sys.path.insert(0, str(ROOT / "tests"))

import pytest  # noqa: E402
from nicegui import ui  # noqa: E402
from nicegui.client import Client  # noqa: E402

from modules import database_manager, qa_queue  # noqa: E402
from modules.help_system import help_render  # noqa: E402
from modules.uiwindows import chatbot_qa as cq  # noqa: E402
from ui_sim import run_ui  # noqa: E402


class FakeSchedule:
    def __init__(self, interval, callback):
        self.interval, self.callback = interval, callback

    def cancel(self):
        pass


@pytest.fixture
def env(monkeypatch):
    e = SimpleNamespace(schedules=[], shown={}, hidden=False, store={})
    monkeypatch.setattr(database_manager, "set_data", lambda path, data: e.store.update({path: data}) or True)
    monkeypatch.setattr(database_manager, "get_data_checked", lambda path: (e.store.get(path), path in e.store))
    q = qa_queue.QaQueue()
    monkeypatch.setattr(q, "_emit", lambda: None)
    e.qa = q
    monkeypatch.setattr(cq, "get_qa_queue", lambda: q)

    def schedule(interval, callback):
        e.schedules.append(FakeSchedule(interval, callback))
        return e.schedules[-1]

    monkeypatch.setattr(cq, "layout_schedule", schedule)
    monkeypatch.setattr(cq, "on_chatbot_subtab_shown", lambda tab, cb: e.shown.__setitem__(tab, cb))
    monkeypatch.setattr(cq, "chatbot_subtab_hidden", lambda tab: e.hidden)
    monkeypatch.setattr(Client, "shared_head_html", Client.shared_head_html)
    monkeypatch.setattr(help_render, "_shared_stylesheets", set())
    return e


def test_qa_tab_moderates_and_shows_questions(env):
    panel = cq.QaPanel()

    def build():
        panel.build(ui.element("div"))

    async def check(user):
        await user.should_see("Let viewers ask with !ask")
        await user.should_see("No question is showing.")
        assert env.shown["Q&A"] == panel._tick and env.schedules[-1].interval == 1.0
        env.qa.save_settings(enabled=True)
        env.qa.submit("Ann", "1", "What game is next?", now=1)
        env.qa.submit("Bo", "2", "Favourite snack?", now=2)
        with user.client:
            panel._tick()
        await user.should_see("What game is next?")
        await user.should_see("Approve all")
        with user.client:
            user.find(kind=ui.button, content="Approve all").click()
            panel._tick()
        assert len(env.qa.snapshot()["queued"]) == 2
        with user.client:
            user.find(kind=ui.button, content="Next question").click()
        await user.should_see("Showing")
        assert env.qa.overlay_state()["question"] == "What game is next?"
        with user.client:
            user.find(kind=ui.button, content="Hide").click()
        assert env.qa.overlay_state()["showing"] is False
        env.hidden = True
        env.qa.submit("Cy", "3", "Hidden tab?", now=60)
        version = panel._version
        with user.client:
            panel._tick()
        assert panel._version == version  # skipped while the tab is hidden

    run_ui(build, check)


def test_qa_setup_saves(env):
    panel = cq.QaPanel()

    def build():
        panel.build(ui.element("div"))

    async def check(user):
        await user.should_see("Approve questions first")
        with user.client:
            panel._save(cooldown_seconds=5, enabled=True)
        assert env.qa.settings.cooldown_seconds == 5 and env.qa.settings.enabled
        assert env.store["Chatbot/QA/settings"]["cooldown_seconds"] == 5
        await user.should_see("On")

    run_ui(build, check)
