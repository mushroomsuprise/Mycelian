# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Tests for modules/uiwindows/tabs/now_playing_tab.py."""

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

from modules import database_manager, system_media as media  # noqa: E402
from modules.uiwindows.tabs import now_playing_tab as mod  # noqa: E402
from ui_sim import run_ui  # noqa: E402


@pytest.fixture
def service(monkeypatch):
    docs = {}
    monkeypatch.setattr(database_manager, "get_data_checked", lambda path: (docs.get(path), True))
    monkeypatch.setattr(database_manager, "set_data", lambda path, value: docs.__setitem__(path, value) or True)
    found = media.SystemMedia()
    monkeypatch.setattr(found, "apply", lambda: None)
    monkeypatch.setattr(media, "_media", found)
    return found


def test_choose_a_source_and_see_the_song(service):
    tabs = []

    def page():
        tabs.append(mod.NowPlayingTab())
        tabs[0].build(ui.column())

    async def check(user):
        tab = tabs[0]
        assert "is-on" in tab.cards[media.SPOTIFY]._classes and not tab.browsers.visible
        with user.client:
            await tab.choose(media.COMPUTER)
            await tab.set_skip(True)
        assert service.settings() == {"source": "computer", "skip_browsers": True}
        assert "is-on" in tab.cards[media.COMPUTER]._classes and "is-on" not in tab.cards[media.SPOTIFY]._classes
        assert tab.browsers.visible and media.NOTHING in tab.song.content
        service._track = media.Track("Resonance", "HOME", app="tidal")
        service.problem = "No <bus>"
        with user.client:
            tab.refresh()
        assert "Resonance" in tab.song.content and "HOME · paused" in tab.song.content
        assert tab.problem.visible and "No &lt;bus&gt;" in tab.problem.content
        tab.on_exit()
        assert not tab._timer.active and not tab.has_unsaved_changes()

    run_ui(page, check)


def test_a_save_that_fails_is_told(service, monkeypatch):
    notes = []
    monkeypatch.setattr(database_manager, "set_data", lambda path, value: False)
    monkeypatch.setattr(mod, "notify", lambda *a, **k: notes.append(k["title"]))
    tabs = []

    def page():
        tabs.append(mod.NowPlayingTab())
        tabs[0].build(ui.column())

    async def check(user):
        with user.client:
            await tabs[0].choose(media.AUTO)
        assert notes == ["Couldn't save the now playing settings"] and service.source == media.SPOTIFY

    run_ui(page, check)


def test_every_system_says_what_it_can_do():
    assert "Music" in mod.choices("darwin")[media.COMPUTER][2] and "Any player" in mod.choices("linux")[media.COMPUTER][2]
    assert "Browsers and other players don't work" in mod.system_note("darwin")
    assert "Windows media controls" in mod.system_note("win32") and "MPRIS" in mod.system_note("linux")
