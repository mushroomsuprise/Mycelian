# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Tests for modules/uiwindows/bingo_ui.py."""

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

from modules import bingo as bg, database_manager  # noqa: E402
from modules.uiwindows import bingo_ui as mod  # noqa: E402
from ui_sim import run_ui, until  # noqa: E402


@pytest.fixture
def env(monkeypatch):
    docs, notes = {}, []
    monkeypatch.setattr(database_manager, "get_data_checked", lambda path: (docs.get(path), True))
    monkeypatch.setattr(database_manager, "set_data", lambda path, value: docs.__setitem__(path, value) or True)
    game = bg.Bingo()
    monkeypatch.setattr(game, "_say", lambda *a: None)
    monkeypatch.setattr(bg, "_emit_connector", lambda *a: None)
    monkeypatch.setattr(bg, "_bingo", game)
    monkeypatch.setattr(mod, "notify", lambda *a, **k: notes.append((k.get("title"), a[0])))
    return SimpleNamespace(game=game, notes=notes)


def test_a_round_from_start_to_end(env):
    async def check(user):
        with user.client:
            window = mod.open_bingo()
        await user.should_see("Start a round to put")
        user.find(kind=ui.button, content="Start round").click()
        assert await until(lambda: env.game.is_open)
        await user.should_see("Click a square when it happens")
        with user.client:
            await window.tick(3, True)
        assert env.game.state()["done"] == 1
        await user.should_see("0 players · 1 of 16 squares ticked")
        env.game.join("a", "Ann")
        with user.client:
            window._tick()
        await user.should_see("1 player · 1 of 16 squares ticked")
        for n in env.game._round["players"]["a"]["squares"]:
            env.game.tick(n)
        with user.client:
            window._tick()
        await user.should_see("1. Ann")
        await user.should_see("New round")
        user.find(kind=ui.button, content="End round").click()
        assert await until(lambda: env.game.state()["state"] == bg.IDLE)

    run_ui(lambda: None, check)


def test_ending_a_running_round_asks_first(env):
    async def check(user):
        env.game.start()
        with user.client:
            window = mod.open_bingo()
            window.end()
        await user.should_see("End this round?")
        assert env.game.is_open

    run_ui(lambda: None, check)


def test_add_edit_and_delete_squares(env):
    async def check(user):
        env.game.save_settings({"squares": [{"id": "a", "text": "Raid!", "when": "raid"}], "size": 3})
        with user.client:
            window = mod.open_bingo()
            await window.start()
            assert env.notes[-1][0] == "The round didn't start"
            assert window.squares_fold.title == "Squares (1)"
            window.edit({})
            window.save()
            assert window.form["text"].error == "Say what happens"
            window.form["text"].value = "Big tip"
            window.form["when"].value = "chat"
            window.save()
            assert window.form["words"].error and window.form["words"].parent_slot.parent.visible
            window.form["when"].value = "tip"
            assert not window.form["words"].parent_slot.parent.visible
            window.form["amount"].value = "20"
            window.save()
            assert window.editing is None
            tip = env.game.settings()["squares"][1]
            assert (tip["text"], tip["when"], tip["amount"], tip["words"]) == ("Big tip", "tip", 20.0, "")
            window.edit(tip)
            window.form["text"].value = "Huge tip"
            window.save()
            assert [s["text"] for s in env.game.settings()["squares"]] == ["Raid!", "Huge tip"]
            window.delete(env.game.settings()["squares"][0])
        await user.should_see("A round that is on keeps its board.")
        user.find(kind=ui.button, content="Delete").click()
        assert await until(lambda: [s["text"] for s in env.game.settings()["squares"]] == ["Huge tip"])

    run_ui(lambda: None, check)


def test_square_texts():
    def text(**raw):
        return mod.when_text(bg.clean_square({"text": "x", **raw}))

    assert text() == "You tick it"
    assert text(when="raid", amount=50) == "A raid arrives, at least 50"
    assert text(when="follow") == "Someone follows"
    assert text(when="chat", words="gg") == "Someone says “gg”"


def test_the_overlay_button(env, monkeypatch):
    answers = [(True, "stream_bingo"), (False, "Disk full")]
    monkeypatch.setattr(bg, "create_overlay", lambda: answers.pop(0))

    async def check(user):
        with user.client:
            window = mod.open_bingo()
            await window.create_overlay()
            await window.create_overlay()
            assert [n[0] for n in env.notes] == ["Bingo overlay created", "Couldn't create the overlay"]
            mod.toggle_bingo()
            assert not mod._is_open()

    run_ui(lambda: None, check)
