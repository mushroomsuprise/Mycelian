# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""One adapter per platform, all with the same interface."""

import pytest

from modules.game_tracker import platforms, retro_sync
from modules.game_tracker.models import PLATFORM_LABELS, PLATFORMS, RETRO, STEAM, TrackedGame, TrackerSettings
from modules.game_tracker.store import GameTrackerStore


@pytest.fixture
def db(tmp_path):
    return GameTrackerStore(db_path=str(tmp_path / "gt.db"))


def test_every_platform_has_an_adapter():
    adapters = platforms.build_adapters(lambda: "p", lambda: "s", lambda: "r")
    assert tuple(adapters) == PLATFORMS and set(PLATFORM_LABELS) >= set(PLATFORMS)
    assert [a.client() for a in adapters.values()] == ["p", "s", "r"]
    assert all(a.key == key for key, a in adapters.items())


def test_editing_and_removing_a_game(db):
    retro = platforms.RetroAdapter(lambda: None)
    assert retro.update_game(db, "10", title="x") == (None, "That game isn't in the tracker.")
    db.upsert_games([TrackedGame(platform=RETRO, game_id="10", title="Chrono Trigger", cover_url="c")])
    game, problem = retro.update_game(db, "10", title=" CT ", hidden=True)
    assert problem == "" and game.display_title == "CT" and db.get_game(RETRO, "10").hidden
    assert retro.cover_items([game, TrackedGame(platform=RETRO, game_id="11")]) == [(RETRO, "10", "c")]
    assert retro.remove_game(db, "10") and db.get_game(RETRO, "10") is None


def test_only_retro_polls_and_not_all_the_time(db, monkeypatch):
    asked = []
    monkeypatch.setattr(retro_sync, "unlocked_lately", lambda client, store: asked.append(client) or ["10"])
    assert platforms.SteamAdapter(lambda: None).poll_wait() is None and platforms.PsnAdapter(lambda: None).poll(db) == []
    retro = platforms.RetroAdapter(lambda: "site")
    assert retro.poll_wait() == 0 and retro.poll(db) == ["10"]
    assert retro.poll(db) == [] and asked == ["site"] and 0 < retro.poll_wait() <= retro_sync.POLL_IDLE_SEC


def test_observe_names_the_game_it_read(db, monkeypatch):
    monkeypatch.setattr(retro_sync, "observe_game", lambda client, store, settings, gid: [gid])
    assert platforms.RetroAdapter(lambda: "site").observe(db, TrackerSettings(), "10") == ("site", ["10"], {"retro:10"})


def test_steam_list_uses_the_stored_unlocks(db):
    class Steam:
        def achievement_list(self, appid, earned=None):
            return [{"id": appid, "earned": earned}]

    game = TrackedGame(platform=STEAM, game_id="440", unlocked_ids=["a"], baselined=True)
    assert platforms.SteamAdapter(Steam).achievements(db, game) == [{"id": 440, "earned": ["a"]}]
    assert platforms.SteamAdapter(lambda: None).achievements(db, game) is None
