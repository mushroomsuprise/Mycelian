# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Tests for modules/uiwindows/chatbot_games.py: the Chatbot Games tab (status, start/skip/stop,
settings, trivia sets dialog)."""

from __future__ import annotations

import random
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

from modules import database_manager, minigames as mg  # noqa: E402
from modules.help_system import help_render  # noqa: E402
from modules.uiwindows import chatbot_games as cgm  # noqa: E402
from ui_sim import run_ui  # noqa: E402


class FakeSchedule:
    def __init__(self, interval, callback):
        self.interval, self.callback = interval, callback

    def cancel(self):
        pass


@pytest.fixture
def env(monkeypatch):
    e = SimpleNamespace(schedules=[], shown={}, hidden=False, store={}, notes=[])
    monkeypatch.setattr(database_manager, "set_data", lambda path, data: e.store.update({path: data}) or True)
    monkeypatch.setattr(database_manager, "get_data_checked", lambda path: (e.store.get(path), path in e.store))
    g = mg.MiniGames()
    g.rng = random.Random(3)
    for name in ("_say", "_banner", "_ensure_thread"):
        monkeypatch.setattr(g, name, lambda *a: None)
    monkeypatch.setattr(g, "_emit", lambda: None)
    e.games = g
    monkeypatch.setattr(cgm, "get_minigames", lambda: g)
    monkeypatch.setattr(cgm, "notify", lambda msg, **kw: e.notes.append((msg, kw)))

    def schedule(interval, callback):
        e.schedules.append(FakeSchedule(interval, callback))
        return e.schedules[-1]

    monkeypatch.setattr(cgm, "layout_schedule", schedule)
    monkeypatch.setattr(cgm, "on_chatbot_subtab_shown", lambda tab, cb: e.shown.__setitem__(tab, cb))
    monkeypatch.setattr(cgm, "chatbot_subtab_hidden", lambda tab: e.hidden)
    monkeypatch.setattr(Client, "shared_head_html", Client.shared_head_html)
    monkeypatch.setattr(help_render, "_shared_stylesheets", set())
    return e


def test_games_tab_starts_skips_and_stops(env):
    panel = cgm.GamesPanel()

    def build():
        panel.build(ui.element("div"))

    async def check(user):
        await user.should_see("No game is running.")
        assert env.shown["Games"] == panel._tick and env.schedules[-1].interval == 0.5
        user.find(kind=ui.button, content="Start marble race").click()
        assert env.games.phase == mg.JOINING
        await user.should_see("Start the race now")
        env.games.on_chat({"username": "Ann", "user_id": "ann", "message": "!join"})
        with user.client:
            panel._tick()
        await user.should_see("1 marbles")
        user.find(kind=ui.button, content="Start the race now").click()
        assert env.games.phase == mg.RACING
        user.find(kind=ui.button, content="Stop").click()
        assert env.games.phase == mg.IDLE
        await user.should_see("Start trivia")

    run_ui(build, check)


def test_settings_and_trivia_sets_dialog(env):
    panel = cgm.GamesPanel()

    def build():
        panel.build(ui.element("div"))

    async def check(user):
        await user.should_see("Edit questions")
        with user.client:
            panel._save(lambda s: setattr(s.marble_race, "join_seconds", 15))
        assert env.store["Chatbot/MiniGames/settings"]["marble_race"]["join_seconds"] == 15
        user.find(kind=ui.button, content="Edit questions").click()
        await user.should_see("Trivia questions")
        area = user.find(kind=ui.textarea).elements.pop()
        area.value = "Q: broken\n- a\n- b"
        user.find(kind=ui.button, content="Save").click()
        await user.should_see("mark the right answer")
        area.value = "Q: Two plus two?\n- 3\n* 4"
        name = next(i for i in user.find(kind=ui.input).elements if getattr(i, "label", None) == "Set name"
                    or i.props.get("label") == "Set name")
        name.value = "Maths"
        user.find(kind=ui.button, content="Save").click()
        sets = env.store["Chatbot/MiniGames/trivia"]["sets"]
        assert [s["name"] for s in sets] == ["Maths"]  # renamed from General
        assert sets[0]["questions"] == [{"q": "Two plus two?", "choices": ["3", "4"], "answer": 1}]

    run_ui(build, check)


def test_plinko_card_and_status(env):
    panel = cgm.GamesPanel()

    def build():
        panel.build(ui.element("div"))

    async def check(user):
        await user.should_see("Plinko")
        await user.should_see("In use: 100, 40, 15, 5, 2, 1, 2, 5, 15, 40, 100")
        with user.client:
            panel._save(lambda s: setattr(s.plinko, "rows", 8), rebuild=True)
        assert env.store["Chatbot/MiniGames/settings"]["plinko"]["rows"] == 8
        await user.should_see("In use: 100, 25, 10, 5, 1, 5, 10, 25, 100")
        user.find(kind=ui.button, content="Start plinko").click()
        assert env.games.kind == "plinko" and env.games.phase == mg.RUNNING
        env.games.on_chat({"username": "Ann", "user_id": "ann", "message": "!drop"})
        with user.client:
            panel._tick()
        await user.should_see("1 players · 1 balls")
        await user.should_see("Stop dropping now")

    run_ui(build, check)
