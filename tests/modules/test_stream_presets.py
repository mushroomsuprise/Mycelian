# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Tests for modules/stream_presets.py: saved title, category and tags, and applying them."""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pytest  # noqa: E402

from modules import chatbot_lookups as cl, connector_actions as ca, database_manager  # noqa: E402
from modules import phone_remote, quick_actions, quick_hotkeys, stream_presets as sp  # noqa: E402
from modules.saved_items import SavedItems  # noqa: E402


@pytest.fixture
def twitch(monkeypatch):
    docs, sent = {}, []
    monkeypatch.setattr(database_manager, "get_data_checked", lambda path: (docs.get(path), True))
    monkeypatch.setattr(database_manager, "set_data", lambda path, value: docs.__setitem__(path, value) or True)
    monkeypatch.setattr(sp, "_store", SavedItems(sp.DB_PATH, sp.clean_preset))

    async def helix(method, url, params=None, json_data=None):
        sent.append((method, url.rsplit("/", 1)[-1], json_data))
        if url.endswith("/search/categories"):
            if params["query"] == "nothing":
                return 200, {"data": []}
            return 200, {"data": [{"id": "1", "name": "Chess Titans"}, {"id": "2", "name": "Chess"}]}
        if method == "GET":
            return 200, {"data": [{"title": "Now", "game_name": "Art", "game_id": "9", "tags": ["English"]}]}
        return 204, {}

    monkeypatch.setattr(cl, "helix_request", helix)
    monkeypatch.setattr(cl, "broadcaster_id", lambda: "42")
    return sent


def patches(sent):
    return [body for method, _, body in sent if method == "PATCH"]


def test_cleaning():
    assert sp.clean_tags("Speed Run, speedrun, , No-Hit!, " + "x" * 40) == ["SpeedRun", "NoHit", "x" * 25]
    assert len(sp.clean_tags([f"tag{n}" for n in range(20)])) == 10 and sp.clean_tags("Español") == ["Español"]
    assert sp.clean_preset({"name": "  "}) is None
    assert sp.clean_preset({"name": "A", "category_id": "5"})["category_id"] == ""  # an id needs its category


def test_apply_sends_only_what_is_filled_in(twitch):
    sp.store().save({"name": "Chess night", "title": "Blitz", "category": "chess", "tags": "Chess"})
    ok, message = sp.run("chess night")
    assert ok and "Chess night" in message
    assert patches(twitch) == [{"title": "Blitz", "game_id": "2", "tags": ["Chess"]}]  # the exact name wins
    twitch.clear()
    sp.store().save({"name": "Title only", "title": "x" * 200})
    assert sp.run("Title only")[0] and patches(twitch) == [{"title": "x" * 140}]


def test_known_category_is_not_searched_again(twitch):
    sp.store().save({"name": "A", "category": "Chess", "category_id": "2"})
    assert sp.run("A")[0] and [m for m, _, _ in twitch] == ["PATCH"]


def test_problems_are_reported(twitch, monkeypatch):
    assert sp.run("gone") == (False, "That stream preset no longer exists")
    sp.store().save({"name": "Empty"})
    assert sp.run("Empty") == (False, "This preset is empty") and not twitch
    sp.store().save({"name": "Bad", "category": "nothing"})
    ok, message = sp.run("Bad")
    assert not ok and "nothing" in message and patches(twitch) == []

    async def slow(preset, title=None):
        await asyncio.sleep(5)

    monkeypatch.setattr(sp, "apply", slow)
    monkeypatch.setattr(sp, "TIMEOUT_S", 0.01)
    assert sp.run("Empty") == (False, "Twitch did not answer in time")


def test_run_also_works_on_a_thread_with_a_running_loop(twitch):
    sp.store().save({"name": "A", "title": "T"})

    async def go():
        return sp.run("A")

    assert asyncio.run(go())[0] and patches(twitch) == [{"title": "T"}]


def test_current(twitch):
    assert asyncio.run(sp.current()) == {"title": "Now", "category": "Art", "category_id": "9", "tags": ["English"]}


def test_presets_are_quick_actions(twitch, monkeypatch):
    preset = sp.store().save({"name": "Chess night", "title": "Blitz"})
    ref = sp.QUICK_PREFIX + preset["id"]
    assert quick_actions.options()[ref] == "Stream presets: Chess night"
    assert dict(quick_actions.grouped())["Stream presets"][0].id == ref
    assert quick_hotkeys.clean([{"action": ref, "combo": "ctrl+shift+p"}, {"action": "preset:x", "combo": "ctrl+p"}]
                               ) == [{"action": ref, "combo": quick_hotkeys.clean([{"action": ref, "combo": "ctrl+shift+p"}])[0]["combo"]}]
    assert phone_remote.PhoneRemote.run_action(ref)[0] and patches(twitch) == [{"title": "Blitz"}]
    sp.store().delete(preset["id"])
    assert quick_actions.find(ref) is None and quick_actions.run(ref)[0] is False
    monkeypatch.setattr(sp, "store", lambda: 1 / 0)
    assert quick_actions.find("pause_alerts") is not None and quick_actions.user_actions() == []


def test_connector_action(twitch, monkeypatch):
    problems = []
    monkeypatch.setattr(ca, "report_action_problem", lambda *a, **k: problems.append(a[0]))
    preset = sp.store().save({"name": "A", "title": "Raid by {username}", "tags": "Fun"})
    data = {"action_results": {}, "action_index": 1}

    def action_for(ref):
        return ca.create_action(ca.ActionType.TWITCH_STREAM_PRESET, "a", "n", preset=ref)

    action = action_for(preset["id"])
    assert asyncio.run(action.execute(data, {"username": "Zoe"}))
    assert patches(twitch) == [{"title": "Raid by Zoe", "tags": ["Fun"]}] and "Raid by Zoe" in str(data)
    assert not asyncio.run(action_for("gone").execute({}, {}))
    sp.store().save({"name": "Bad", "category": "nothing"})
    assert not asyncio.run(action_for("Bad").execute({}, {}))
    assert len(problems) == 2
