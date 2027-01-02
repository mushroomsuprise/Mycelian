# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""RetroAchievements sync: silent first import, only changed games re-read, unlocks named."""

import pytest

from modules.game_tracker import retro_sync
from modules.game_tracker.models import RETRO, TrackerSettings
from modules.game_tracker.store import GameTrackerStore
from modules.retroapi import RetroAPIError, RetroRateLimited

SETTINGS = TrackerSettings(milestones=[50])


class FakeRetro:
    def __init__(self, games, account="mossymika"):
        self.games, self.account = games, account  # id -> (number of achievements, ids earned)
        self.read, self.fail, self.lately, self.again = [], {}, [], []

    def played_games(self):
        return [{"id": gid, "title": f"Game {gid}", "console": "SNES", "icon": "icon", "box_art": "", "total": total,
                 "earned": len(earned), "last_played": 1000.0 + int(gid)} for gid, (total, earned) in self.games.items()]

    def game_progress(self, gid):
        self.read.append(str(gid))
        if str(gid) in self.fail:
            raise self.fail[str(gid)]
        total, earned = self.games[str(gid)]
        return {"id": str(gid), "title": f"Game {gid}", "console": "SNES", "icon": "icon", "box_art": "box",
                "achievements": [{"id": str(n), "name": f"Ach {n}", "description": f"d{n}", "points": 5, "badge": f"b{n}",
                                  "earned_at": 2000.0 + earned.index(n) if n in earned else 0.0, "hardcore": n in earned,
                                  "percent": 12.5} for n in range(1, total + 1)]}

    def report_again(self, gid):
        self.again.append(str(gid))

    def new_unlock_games(self, minutes):
        if isinstance(self.lately, Exception):
            raise self.lately
        return self.lately


@pytest.fixture
def db(tmp_path):
    return GameTrackerStore(db_path=str(tmp_path / "gt.db"))


def test_first_import_is_silent(db):
    site = FakeRetro({"10": (4, [1]), "20": (0, [])})
    assert retro_sync.sync_library(site, db, SETTINGS) == []
    game = db.get_game(RETRO, "10")
    assert (game.progress, game.unlocked_ids, game.total_achievements, game.cover_url) == (25, ["1"], 4, "box")
    assert game.platform_label == "SNES" and not db.get_game(RETRO, "20").has_achievements
    assert db.baseline(RETRO)["account"] == "mossymika"


def test_only_games_that_moved_are_read_again(db):
    site = FakeRetro({"10": (4, [1]), "20": (4, [])})
    retro_sync.sync_library(site, db, SETTINGS)
    site.read.clear()
    site.games["10"] = (4, [1, 3])
    events = retro_sync.sync_library(site, db, SETTINGS)
    assert site.read == ["10"]
    assert [(e.kind, e.unlock_name or e.milestone) for e in events] == [("unlock", "Ach 3"), ("milestone", 50)]
    unlock = events[0]
    assert (unlock.unlock_points, unlock.unlock_hardcore, unlock.unlock_rarity) == (5, True, 12.5)
    assert unlock.unlock_icon.endswith("/Badge/b3.png")


def test_another_player_starts_a_new_silent_import(db):
    retro_sync.sync_library(FakeRetro({"10": (4, [1])}), db, SETTINGS)
    assert retro_sync.sync_library(FakeRetro({"30": (4, [1, 2, 3, 4])}, account="someone"), db, SETTINGS) == []
    assert set(db.games_by_id(RETRO)) == {"30"}


def test_a_break_in_the_first_import_stays_silent_later(db):
    site = FakeRetro({"10": (4, [1]), "20": (4, [1])})
    site.fail["10"] = RetroRateLimited("wait", 429)
    assert retro_sync.sync_library(site, db, SETTINGS) == []
    assert db.baseline(RETRO) is None
    site.fail.clear()
    assert retro_sync.sync_library(site, db, SETTINGS) == []
    assert set(db.games_by_id(RETRO)) == {"10", "20"}


def test_one_unreadable_game_waits_before_the_next_try(db, monkeypatch):
    site = FakeRetro({"10": (4, [1])})
    site.fail["10"] = RetroAPIError("500", 500)
    retro_sync.sync_library(site, db, SETTINGS)
    assert db.get_game(RETRO, "10").baselined is False
    site.fail.clear()
    site.read.clear()
    retro_sync.sync_library(site, db, SETTINGS)
    assert site.read == []
    later = retro_sync.time.time() + retro_sync.RETRY_READ_SEC + 1
    monkeypatch.setattr(retro_sync.time, "time", lambda: later)
    assert retro_sync.sync_library(site, db, SETTINGS) == [] and db.get_game(RETRO, "10").progress == 25


def test_observe_announces_an_unlock_once(db):
    site = FakeRetro({"10": (4, [1])})
    assert retro_sync.observe_game(site, db, SETTINGS, "10") == [], "nothing before the first import"
    retro_sync.sync_library(site, db, SETTINGS)
    site.games["10"] = (4, [1, 2, 3, 4])
    kinds = [e.kind for e in retro_sync.observe_game(site, db, SETTINGS, "10")]
    assert kinds == ["unlock"] * 3 + ["milestone", "completed"]
    assert retro_sync.observe_game(site, db, SETTINGS, "10") == []
    assert retro_sync.sync_library(site, db, SETTINGS) == [], "the sweep has nothing left to tell"
    site.fail["10"] = RetroAPIError("down")
    assert retro_sync.observe_game(site, db, SETTINGS, "10") == []


def test_unavailable_site(db):
    class Down(FakeRetro):
        def played_games(self):
            raise RetroAPIError("down")

    assert retro_sync.sync_library(None, db, SETTINGS) is None and retro_sync.sync_library(Down({}), db, SETTINGS) is None


def test_polling_looks_more_often_while_you_play(db):
    site = FakeRetro({"10": (4, [1])})
    site.lately = ["10"]
    assert retro_sync.unlocked_lately(site, db) == []
    retro_sync.sync_library(site, db, SETTINGS)
    assert retro_sync.unlocked_lately(site, db) == ["10"]
    site.lately = RetroAPIError("down")
    assert retro_sync.unlocked_lately(site, db) == []
    played = db.get_game(RETRO, "10").last_played
    assert retro_sync.poll_gap(db, played + 60) == retro_sync.POLL_ACTIVE_SEC
    assert retro_sync.poll_gap(db, played + 7200) == retro_sync.POLL_IDLE_SEC


def test_achievement_list(db):
    site = FakeRetro({"10": (2, [2])})
    retro_sync.sync_library(site, db, SETTINGS)
    game = db.get_game(RETRO, "10")
    assert [(a["name"], a["earned"]) for a in retro_sync.achievement_list(site, game)] == [("Ach 1", False), ("Ach 2", True)]
    site.fail["10"] = RetroAPIError("down")
    assert retro_sync.achievement_list(site, game) is None and retro_sync.achievement_list(None, game) is None


def test_an_unlock_that_could_not_be_read_comes_back(db):
    site = FakeRetro({"10": (4, [1])})
    retro_sync.sync_library(site, db, SETTINGS)
    site.games["10"], site.fail["10"] = (4, [1, 2]), RetroAPIError("timeout")
    assert retro_sync.observe_game(site, db, SETTINGS, "10") == [] and site.again == ["10"]


def test_a_removed_game_comes_back_silently(db):
    site = FakeRetro({"10": (4, [1, 2, 3, 4])})
    for come_back in (lambda: retro_sync.sync_library(site, db, SETTINGS),
                      lambda: retro_sync.observe_game(site, db, SETTINGS, "10")):
        retro_sync.sync_library(site, db, SETTINGS)
        db.delete_game(RETRO, "10")
        assert come_back() == [] and db.get_game(RETRO, "10").progress == 100


def test_a_new_game_whose_first_read_failed_still_counts(db, monkeypatch):
    site = FakeRetro({"10": (4, [1])})
    retro_sync.sync_library(site, db, SETTINGS)
    site.games["20"] = (4, [1])
    site.fail["20"] = RetroAPIError("500", 500)
    assert retro_sync.sync_library(site, db, SETTINGS) == []
    site.fail.clear()
    later = retro_sync.time.time() + retro_sync.RETRY_READ_SEC + 1
    monkeypatch.setattr(retro_sync.time, "time", lambda: later)
    assert [e.kind for e in retro_sync.sync_library(site, db, SETTINGS)] == ["started", "unlock"]
    assert retro_sync.sync_library(site, db, SETTINGS) == []


def test_an_answer_without_the_list_keeps_the_last_reading(db):
    site = FakeRetro({"10": (4, [1, 2])})
    retro_sync.sync_library(site, db, SETTINGS)
    site.games["10"] = (0, [])
    assert retro_sync.sync_library(site, db, SETTINGS) == [] and db.get_game(RETRO, "10").progress == 50


def test_edits_during_a_sweep_stay(db):
    site = FakeRetro({"10": (4, [1]), "20": (200, list(range(1, 199)))})
    retro_sync.sync_library(site, db, SETTINGS)
    site.games.update({"10": (4, [1, 2]), "20": (200, list(range(1, 200)))})
    read = site.game_progress

    def edit_meanwhile(gid):
        game = db.get_game(RETRO, "20")
        game.title_override, game.hidden = "My title", True
        db.upsert_games([game])
        return read(gid)

    site.game_progress = edit_meanwhile
    retro_sync.sync_library(site, db, SETTINGS)
    game = db.get_game(RETRO, "20")
    assert (game.title_override, game.hidden, game.progress) == ("My title", True, 99)
