# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Tests for modules/uiwindows/chatbot_songs.py: the Chatbot Songs tab."""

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

from modules import database_manager, song_requests as sr, spotify  # noqa: E402
from modules.dataobjects import SpotifyData  # noqa: E402
from modules.help_system import help_render  # noqa: E402
from modules.uiwindows import chatbot_songs as cs  # noqa: E402
from ui_sim import run_ui  # noqa: E402


class FakeSchedule:
    def __init__(self, interval, callback):
        self.interval, self.callback = interval, callback

    def cancel(self):
        pass


@pytest.fixture
def env(monkeypatch):
    e = SimpleNamespace(store={}, shown={}, schedules=[])
    monkeypatch.setattr(database_manager, "set_data", lambda path, data: e.store.update({path: data}) or True)
    monkeypatch.setattr(database_manager, "get_data_checked", lambda path: (e.store.get(path), path in e.store))
    songs = sr.SongRequests(spotify=lambda: None)
    monkeypatch.setattr(songs, "_emit", lambda: None)
    songs.items = [{"id": "a", "track_id": "t", "title": "Dreams", "artist": "Fleetwood Mac", "username": "Ann",
                    "ts": 0, "status": sr.QUEUED}]
    songs._loaded = True
    e.songs = songs
    monkeypatch.setattr(cs, "get_song_requests", lambda: songs)
    monkeypatch.setattr(cs, "layout_schedule", lambda i, cb: e.schedules.append(FakeSchedule(i, cb)) or e.schedules[-1])
    monkeypatch.setattr(cs, "on_chatbot_subtab_shown", lambda tab, cb: e.shown.__setitem__(tab, cb))
    monkeypatch.setattr(cs, "chatbot_subtab_hidden", lambda tab: False)
    monkeypatch.setattr(Client, "shared_head_html", Client.shared_head_html)
    monkeypatch.setattr(help_render, "_shared_stylesheets", set())
    monkeypatch.setattr(spotify, "spotify_client", SimpleNamespace(
        spotify_data=SpotifyData(refresh_token="r", granted_scopes="user-read-playback-state"),
        can_control=lambda: False))
    return e


def test_songs_tab_lists_requests_and_warns(env):
    panel = cs.SongsPanel()

    def build():
        panel.build(ui.element("div"))

    async def check(user):
        await user.should_see("Dreams · Fleetwood Mac")
        await user.should_see("Reconnect Spotify")
        assert env.shown["Songs"] == panel._tick
        env.songs.remove("a")
        with user.client:
            panel._tick()
        await user.should_see("line up here")

    run_ui(build, check)


def test_spotify_ready(monkeypatch):
    monkeypatch.setattr(spotify, "spotify_client", None)
    assert cs.spotify_ready() == (False, "Connect Spotify in Settings → Spotify first.")
    monkeypatch.setattr(spotify, "spotify_client", SimpleNamespace(spotify_data=SpotifyData(refresh_token="r"),
                                                                   can_control=lambda: True))
    assert cs.spotify_ready() == (True, "")
