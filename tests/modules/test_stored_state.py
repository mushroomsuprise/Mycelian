# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Tests for modules/stored_state.py and the ten features built on it: a failed read never costs the user their settings."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
for _path in (str(ROOT), str(ROOT / "tests")):
    if _path not in sys.path:
        sys.path.insert(0, _path)

import threading  # noqa: E402
from types import SimpleNamespace  # noqa: E402

import pytest  # noqa: E402
from nicegui import Client, ui  # noqa: E402

from modules import (ad_manager, chat_moderation, database_manager, heart_rate_service, kick_service,  # noqa: E402
                     livesplit_service, minigames, qa_queue, song_requests, stored_state, viewer_queue, vtube_studio_service)
from modules.hub_safe_lock import HubSafeRLock  # noqa: E402
from modules.uiwindows import (chatbot_ads, chatbot_games, chatbot_moderation, chatbot_qa, chatbot_queue,  # noqa: E402
                               chatbot_songs, unread_guard)
from modules.uiwindows.tabs import heart_rate_tab, kick_tab, livesplit_tab, vtube_studio_tab  # noqa: E402
from ui_sim import run_ui  # noqa: E402


@pytest.fixture
def db(monkeypatch):
    """A database that can be unreadable. ``writes`` lists every path that was written."""
    fake = SimpleNamespace(store={}, readable=True, writes=[], reads=0, threads=[])

    def get(path):
        fake.reads += 1
        return (fake.store.get(path), True) if fake.readable else ({}, False)

    def put(path, data):
        fake.writes.append(path)
        fake.store[path] = data
        return True

    monkeypatch.setattr(database_manager, "get_data_checked", get)
    monkeypatch.setattr(database_manager, "set_data", put)
    monkeypatch.setattr(stored_state, "_unread", type(stored_state._unread)())
    monkeypatch.setattr(stored_state, "_retry_thread", None)

    class NoThread:
        def __init__(self, **kw):
            fake.threads.append(kw["target"])

        def start(self):
            pass

    monkeypatch.setattr(stored_state, "threading", SimpleNamespace(Thread=NoThread))  # tests call retry_unread() themselves
    return fake


class Notes(stored_state.StoredState):
    stored_name, stored_paths = "Notes", ("a", "b")

    def __init__(self):
        self._lock = HubSafeRLock()
        self.got, self.back, self.rows = [], 0, []

    def _apply_stored(self, a, b):
        self.got.append((a, b))
        self.rows = self._with_unsaved(list((a or {}).get("rows", [])), self.rows, "id")

    def _recovered(self):
        self.back += 1


# --------------------------------------------------------------------------- the shared base


def test_a_good_read_happens_once(db):
    notes = Notes()
    db.store["a"] = {"rows": [{"id": 1}]}
    notes._read_stored()
    notes._read_stored()
    assert notes.got == [({"rows": [{"id": 1}]}, None)] and notes.rows == [{"id": 1}]
    assert notes._may_save() and not notes.stored_unread and db.threads == [] and notes.back == 0


def test_nothing_stored_yet_is_not_a_failed_read(db):
    notes = Notes()
    notes._read_stored()
    assert notes._may_save() and notes.got == [(None, None)]


def test_after_a_failed_read_only_the_retry_reads_again(db):
    notes = Notes()
    db.readable = False
    notes._read_stored()
    reads = db.reads
    for _ in range(5):
        notes._read_stored()  # chat, overlays and the window call this all the time
    assert db.reads == reads and len(db.threads) == 1
    assert notes.stored_unread and not notes._may_save() and notes.got == []

    stored_state.retry_unread()
    assert db.reads > reads and notes.stored_unread and notes.back == 0  # still down

    db.readable, db.store["a"] = True, {"rows": [{"id": 1, "v": "stored"}]}
    notes.rows = [{"id": 2}, {"id": 1, "v": "new"}]  # came in meanwhile
    stored_state.retry_unread()
    stored_state.retry_unread()
    assert notes.rows == [{"id": 1, "v": "stored"}, {"id": 2}]
    assert notes._may_save() and not notes.stored_unread and notes.back == 1 and len(notes.got) == 1


def test_one_unreadable_part_blocks_the_whole(db, monkeypatch):
    monkeypatch.setattr(database_manager, "get_data_checked", lambda path: ({}, path == "a"))
    notes = Notes()
    notes._read_stored()
    assert notes.stored_unread and notes.got == []


def test_an_exception_while_reading_is_a_failed_read(db, monkeypatch):
    monkeypatch.setattr(database_manager, "get_data_checked", lambda path: 1 / 0)
    notes = Notes()
    notes._read_stored()
    assert notes.stored_unread


def test_a_late_failure_does_not_undo_a_good_read(db):
    notes = Notes()
    notes._read_stored()
    db.readable = False
    assert notes._try_read() is True and not notes.stored_unread


def test_a_feature_that_fails_to_continue_does_not_stop_the_others(db):
    first, second = Notes(), Notes()
    first._recovered = lambda: 1 / 0
    db.readable = False
    first._read_stored(), second._read_stored()
    assert len(db.threads) == 1  # one thread for all
    db.readable = True
    stored_state.retry_unread()
    assert second.back == 1 and not first.stored_unread


def test_retry_thread_ends_when_everything_was_read(db, monkeypatch):
    waits = []
    monkeypatch.setattr(stored_state, "StopSignal", lambda: SimpleNamespace(wait=waits.append))
    notes = Notes()
    db.readable = False
    notes._read_stored()
    rounds = []

    def retry():
        rounds.append(1)
        if len(rounds) == 7:
            stored_state._unread.clear()

    monkeypatch.setattr(stored_state, "retry_unread", retry)
    stored_state._retry_loop()
    assert waits == [5.0, 10.0, 20.0, 40.0, 60.0, 60.0, 60.0] and stored_state._retry_thread is None


def test_nothing_is_retried_or_started_while_the_app_closes(db, monkeypatch):
    notes = Notes()
    db.readable = False
    notes._read_stored()
    db.readable = True
    monkeypatch.setattr(stored_state, "_shutting_down", lambda: True)
    stored_state.retry_unread()
    assert notes.back == 0
    monkeypatch.setattr(stored_state, "StopSignal", lambda: SimpleNamespace(wait=lambda s: None))
    monkeypatch.setattr(stored_state, "retry_unread", lambda: pytest.fail("retried"))
    stored_state._retry_loop()


# --------------------------------------------------------------------------- the ten features

FEATURES = {
    "queue": (viewer_queue.ViewerQueue, viewer_queue.DB_PATH, {"settings": {"enabled": True, "join_command": "play"}, "open": True,
              "entries": [{"key": "1", "name": "Ana"}]}, lambda f: f.save_settings(viewer_queue.QueueSettings())),
    "ads": (ad_manager.AdManager, ad_manager.DB_PATH, {"enabled": True, "warn_seconds": 45},
            lambda f: f.save_settings(ad_manager.AdSettings())),
    "moderation": (chat_moderation.ChatModeration, chat_moderation.DB_PATH, {"enabled": True, "warn_first": False},
                   lambda f: f.save(chat_moderation.ModerationSettings())),
    "qa": (qa_queue.QaQueue, qa_queue._SETTINGS_PATH, {"enabled": True, "command": "vraag"}, lambda f: f.save_settings(command="ask")),
    "songs": (song_requests.SongRequests, song_requests._SETTINGS_PATH, {"enabled": True, "command": "song"},
              lambda f: f.save_settings(command="sr")),
    "games": (minigames.MiniGames, minigames._SETTINGS_PATH, {"announce_chat": False}, lambda f: f.save_settings(minigames.GameSettings())),
    "kick": (kick_service.KickService, kick_service.DB_PATH, {"enabled": True, "channel_slug": "mika"},
             lambda f: f.save_settings(kick_service.KickSettings())),
    "heart rate": (heart_rate_service.HeartRateService, heart_rate_service.DB_PATH, {"enabled": True, "hyperate_session": "ABCD"},
                   lambda f: f.save_settings(heart_rate_service.HeartRateSettings())),
    "livesplit": (livesplit_service.LiveSplitService, livesplit_service.DB_PATH, {"enabled": True, "host": "10.0.0.5"},
                  lambda f: f.save_settings(livesplit_service.LiveSplitSettings())),
    "vtube": (vtube_studio_service.VTubeStudioService, vtube_studio_service.DB_PATH, {"enabled": True, "host": "10.0.0.6"},
              lambda f: f.save_settings(vtube_studio_service.VTubeStudioSettings())),
}


def make(name, monkeypatch):
    cls = FEATURES[name][0]
    feature = cls()
    feature.starts = 0
    if hasattr(cls, "start") and name != "games":
        monkeypatch.setattr(feature, "start", lambda: setattr(feature, "starts", feature.starts + 1))
    if hasattr(cls, "restart"):
        monkeypatch.setattr(feature, "restart", lambda: None)
    return feature


def shown(feature, stored):
    """The stored settings the feature uses now."""
    wanted = stored.get("settings", stored)
    return {key: getattr(feature.settings, key) for key in wanted} == wanted


@pytest.mark.parametrize("name", FEATURES)
def test_failed_read_never_overwrites_the_saved_settings(name, db, monkeypatch):
    _cls, path, stored, save = FEATURES[name]
    db.store[path] = dict(stored)
    db.readable = False
    feature = make(name, monkeypatch)
    feature.load()
    assert feature.stored_unread and not shown(feature, stored)
    assert save(feature) is False
    assert db.writes == [] and db.store[path] == stored

    db.readable = True
    stored_state.retry_unread()
    assert shown(feature, stored) and not feature.stored_unread
    assert feature.starts == (1 if name in ("ads", "kick", "heart rate", "livesplit", "vtube") else 0)
    assert save(feature) is True and path in db.writes  # saving works again


@pytest.mark.parametrize("name", FEATURES)
def test_first_run_with_nothing_stored_can_save(name, db, monkeypatch):
    feature = make(name, monkeypatch)
    feature.load()
    assert FEATURES[name][3](feature) is True and FEATURES[name][1] in db.writes


def test_viewers_who_joined_in_the_meantime_stay_in_the_queue(db):
    queue = viewer_queue.ViewerQueue()
    db.store[viewer_queue.DB_PATH] = {"settings": {"enabled": True}, "entries": [{"key": "1", "name": "Ana"}]}
    db.readable = False
    queue.load()
    queue.set_open(True)
    queue.settings.enabled = True
    assert queue.join("2", "Ben")[0] and queue.join("1", "Ana")[0]
    assert db.writes == []
    db.readable = True
    stored_state.retry_unread()
    assert [e["name"] for e in queue.entries] == ["Ana", "Ben"] and queue.is_open
    assert [e["name"] for e in db.store[viewer_queue.DB_PATH]["entries"]] == ["Ana", "Ben"]


def test_questions_and_songs_from_the_meantime_are_kept(db):
    qa, songs = qa_queue.QaQueue(), song_requests.SongRequests()
    db.store[qa_queue._QUEUE_PATH] = {"items": [{"id": "old", "status": "queued"}], "current_id": "old"}
    db.store[song_requests._QUEUE_PATH] = {"items": [{"id": "old", "status": "queued"}]}
    db.readable = False
    assert qa.submit("Ana", "1", "Why?")[0]
    songs.load()
    songs.items.append({"id": "new", "status": "queued"})
    songs._save_queue()
    assert db.writes == []
    db.readable = True
    stored_state.retry_unread()
    assert [i.get("text") for i in db.store[qa_queue._QUEUE_PATH]["items"]] == [None, "Why?"] and qa.current_id == "old"
    assert [i["id"] for i in db.store[song_requests._QUEUE_PATH]["items"]] == ["old", "new"]


def test_trivia_sets_are_kept(db):
    games = minigames.MiniGames()
    mine = {"name": "Mine", "questions": [{"q": "?"}]}
    db.store[minigames._TRIVIA_PATH] = {"sets": [mine]}
    db.readable = False
    games.load()
    assert games.save_trivia_set("New", [{"q": "?"}]) is False and games.delete_trivia_set("Mine") is False
    db.readable = True
    stored_state.retry_unread()
    assert games.trivia_sets == [mine] and db.writes == []
    assert games.save_trivia_set("New", [{"q": "?"}]) and [s["name"] for s in games.trivia_sets] == ["Mine", "New"]


def test_kick_sign_in_data_is_not_written_over_unread_settings(db):
    kick = kick_service.KickService()
    db.readable = False
    kick.load()
    kick._store_tokens({"access_token": "a"}, bot=False)
    kick.disconnect_account()
    assert db.writes == []


# --------------------------------------------------------------------------- their pages

PAGES = {
    "queue": (chatbot_queue.QueuePanel, chatbot_queue, "get_viewer_queue", lambda p: p._save(lambda s: setattr(s, "max_size", 9))),
    "ads": (chatbot_ads.AdsPanel, chatbot_ads, "get_ad_manager", lambda p: p._save(lambda s: setattr(s, "banner", True))),
    "moderation": (chatbot_moderation.ModerationPanel, chatbot_moderation, "get_moderation",
                   lambda p: p._save(lambda s: setattr(s, "exempt_subs", True))),
    "qa": (chatbot_qa.QaPanel, chatbot_qa, "get_qa_queue", lambda p: p._save(cooldown_seconds=77)),
    "songs": (chatbot_songs.SongsPanel, chatbot_songs, "get_song_requests", lambda p: p._save(cooldown_seconds=77)),
    "games": (chatbot_games.GamesPanel, chatbot_games, "get_minigames", lambda p: p._save(lambda s: setattr(s, "announce_banner", True))),
    "kick": (kick_tab.KickTab, kick_tab, "get_kick_service", lambda p: p.save()),
    "heart rate": (heart_rate_tab.HeartRateTab, heart_rate_tab, "get_heart_rate_service", lambda p: p.save()),
    "livesplit": (livesplit_tab.LiveSplitTab, livesplit_service, "get_livesplit_service", lambda p: p.save()),
    "vtube": (vtube_studio_tab.VTubeStudioTab, vtube_studio_service, "get_vtube_studio_service", lambda p: p.save()),
}


@pytest.mark.parametrize("name", PAGES)
def test_page_opened_with_defaults_reloads_instead_of_saving_them(name, db, monkeypatch):
    cls, module, getter, save = PAGES[name]
    _cls, path, stored, _save = FEATURES[name]
    db.store[path] = dict(stored)
    db.readable = False
    feature = make(name, monkeypatch)
    monkeypatch.setattr(module, getter, lambda: feature)
    monkeypatch.setattr(Client, "shared_head_html", Client.shared_head_html)
    titles = []
    monkeypatch.setattr(unread_guard, "notify", lambda message, **kw: titles.append(kw["title"]))
    if hasattr(module, "notify"):
        monkeypatch.setattr(module, "notify", lambda *a, **kw: None)
    page = cls()

    async def check(user):
        with user:
            save(page)
            assert titles == ["Settings not saved"] and db.writes == []
            db.readable = True
            stored_state.retry_unread()
            before = list(db.writes)
            save(page)  # the page still shows the defaults
            assert titles[1:] == ["Your saved settings are back"] and db.writes == before
            assert shown(feature, stored)
            save(page)  # now it shows the real ones
            assert len(titles) == 2 and path in db.writes and shown(feature, stored)

    run_ui(lambda: page.build(ui.column()), check)


def test_retry_really_runs_in_the_background(monkeypatch):
    """The one test with the real thread."""
    monkeypatch.setattr(stored_state, "_unread", type(stored_state._unread)())
    monkeypatch.setattr(stored_state, "_retry_thread", None)
    monkeypatch.setattr(stored_state, "RETRY_DELAYS_S", (0.01,))
    answers = [({}, False), ({}, False)]
    monkeypatch.setattr(database_manager, "get_data_checked", lambda path: answers.pop() if answers else ({}, True))
    done = threading.Event()
    notes = Notes()
    notes._recovered = done.set
    notes._read_stored()
    assert notes.stored_unread
    assert done.wait(5) and notes._may_save()
