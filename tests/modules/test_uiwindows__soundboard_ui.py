# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Tests for modules/uiwindows/soundboard_ui.py."""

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

from modules import database_manager, soundboard as sb  # noqa: E402
from modules.saved_items import SavedItems  # noqa: E402
from modules.uiwindows import file_picker, soundboard_ui as mod  # noqa: E402
from ui_sim import run_ui, until  # noqa: E402


@pytest.fixture
def env(monkeypatch, tmp_path):
    docs, notes, played = {}, [], []
    monkeypatch.setattr(database_manager, "get_data_checked", lambda path: (docs.get(path), True))
    monkeypatch.setattr(database_manager, "set_data", lambda path, value: docs.__setitem__(path, value) or True)
    monkeypatch.setattr(sb, "_store", SavedItems(sb.DB_PATH, sb.clean_pad))
    monkeypatch.setattr(sb, "_volume", None)
    monkeypatch.setattr(sb, "play", lambda ref: played.append(ref) or (len(played) == 1, "Not open"))
    monkeypatch.setattr(sb, "stop_all", lambda: played.append("stop") or (True, ""))
    monkeypatch.setattr(mod, "notify", lambda *a, **k: notes.append(k.get("title")))
    monkeypatch.setattr(file_picker, "assets_root", lambda: tmp_path)
    return SimpleNamespace(notes=notes, played=played, folder=tmp_path / "soundboard")


def test_add_play_edit_and_delete(env, monkeypatch):
    picks = []

    def picker(**kwargs):
        picks.append(kwargs["start"])
        kwargs["on_pick"](SimpleNamespace(web_path="/assets/soundboard/air_horn.mp3"))

    monkeypatch.setattr(file_picker, "open_file_picker", picker)

    async def check(user):
        with user.client:
            window = mod.open_soundboard()
        await user.should_see("No sounds yet.")
        user.find(kind=ui.button, content="Add sound").click()
        await user.should_see("Sound file")
        user.find(kind=ui.button, content="Save sound").click()
        assert env.notes == ["No sound chosen"]
        user.find(kind=ui.button, content="Browse").click()
        assert picks == ["/assets/soundboard/"] and env.folder.is_dir()
        user.find(kind=ui.button, content="Save sound").click()
        assert await until(lambda: len(sb.store().all()) == 1)
        pad = sb.store().all()[0]
        assert (pad["name"], pad["sound"], pad["volume"]) == ("air horn", "/assets/soundboard/air_horn.mp3", 100)
        with user.client:
            window.play(pad["id"])
            assert env.notes == ["No sound chosen"]
            window.play(pad["id"])
        assert env.notes[-1] == "The sound didn't play"
        user.find(kind=ui.button, content="Stop all").click()
        assert env.played[-1] == "stop"
        with user.client:
            window.toggle_arrange()
            window.edit(pad)
            window.choose_color(mod.COLORS[2])
            window.save()
            assert sb.store().all()[0]["color"] == mod.COLORS[2] and window.editing is None
            window.delete(pad)
        await user.should_see("The sound file stays in your assets folder.")
        user.find(kind=ui.button, content="Delete").click()
        assert await until(lambda: sb.store().all() == [])

    run_ui(lambda: None, check)


def test_volume_is_saved(env):
    async def check(user):
        with user.client:
            window = mod.open_soundboard()
            await window.set_volume([35])
        assert sb.volume() == 35

    run_ui(lambda: None, check)


def test_header_button_opens_and_closes_it(env):
    async def check(user):
        with user.client:
            mod.toggle_soundboard()
            first = mod._window
            assert mod.open_soundboard() is first  # one window, however it is opened
            mod.toggle_soundboard()
            assert first.dialog.value is False
            mod.toggle_soundboard()
            assert mod._window is not first and mod._window.dialog.value is True

    run_ui(lambda: None, check)
