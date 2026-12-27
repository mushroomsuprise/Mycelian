# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Raid finder: reading followed channels, their order, and starting or cancelling a raid."""

from __future__ import annotations

import asyncio

import pytest

from modules import chatbot_lookups as cl
from modules import raid_finder as rf
from modules import stream_presets


@pytest.fixture
def twitch(monkeypatch):
    calls = []
    pages = [
        {"data": [{"user_id": "2", "user_login": "bee", "user_name": "Bee", "game_id": "7", "game_name": "Chess", "viewer_count": 900},
                  {"user_id": "1", "user_login": "me", "user_name": "Me", "game_id": "7", "viewer_count": 40}],
         "pagination": {"cursor": "next"}},
        {"data": [{"user_id": "3", "user_login": "cat", "user_name": "Cat", "game_id": "8", "game_name": "Art", "viewer_count": 41}]},
    ]

    async def get(path, params):
        calls.append((path, dict(params)))
        return {"data": [{"viewer_count": 40}]} if path == "/streams" else pages[1 if params.get("after") else 0]

    async def current():
        return {"category": "Chess", "category_id": "7"}

    async def request(method, url, params=None, json_data=None, headers=None):
        calls.append((method, params))
        return 204, None

    monkeypatch.setattr(cl, "_get", get)
    monkeypatch.setattr(cl, "helix_request", request)
    monkeypatch.setattr(cl, "broadcaster_id", lambda: "1")
    monkeypatch.setattr(cl, "run_blocking", lambda make, timeout: asyncio.run(make()))
    monkeypatch.setattr(stream_presets, "current", current)
    return calls


def test_find_reads_every_page_and_leaves_you_out(twitch):
    found = rf.find()
    assert [(c.name, c.same_category) for c in found.channels] == [("Bee", True), ("Cat", False)]
    assert (found.viewers, found.category) == (40, "Chess") and twitch[-1][1]["after"] == "next"


def channel(name, viewers, same=False, category=""):
    return rf.Channel(name.lower(), name.lower(), name, "", category, viewers, "", same)


def test_order_and_search():
    found = rf.Found([channel("Big", 5000), channel("Near", 120), channel("Tiny", 2), channel("Same", 9000, True, "Chess")], "Chess", 100)
    names = lambda *a: [c.name for c in rf.arrange(found, *a)]  # noqa: E731
    assert names("size") == ["Same", "Near", "Big", "Tiny"] or names("size") == ["Same", "Near", "Tiny", "Big"]
    assert names("most") == ["Same", "Big", "Near", "Tiny"] and names("fewest") == ["Same", "Tiny", "Near", "Big"]
    assert names("most", "chess same") == ["Same"] and names("most", "zzz") == []
    found.viewers = 0  # offline: nothing to be close to
    assert names("size") == ["Same", "Tiny", "Near", "Big"]


def test_raid_and_cancel(twitch):
    assert rf.raid("2") == (True, "") and rf.cancel() == (True, "")
    assert twitch == [("POST", {"from_broadcaster_id": "1", "to_broadcaster_id": "2"}), ("DELETE", {"broadcaster_id": "1"})]


@pytest.mark.parametrize("status,text,says", [
    (409, "", "already raiding"), (400, "The targeted channel doesn't accept raids from this broadcaster.", "doesn't accept raids"),
    (400, "The raiding broadcaster is blocked from the targeted channel.", "blocked you"),
    (400, "There are too many viewers in the raiding party.", "too many viewers"),
    (429, "slow down", "10 raids"), (400, "Odd", "Twitch said: Odd")])
def test_refusals_are_explained(monkeypatch, status, text, says):
    def refuse(make, timeout):
        raise cl.HelixError(status, text)

    monkeypatch.setattr(cl, "run_blocking", refuse)
    ok, why = rf.raid("2")
    assert not ok and says in why
    assert not rf.cancel()[0]


def test_cancel_too_late(monkeypatch):
    def refuse(make, timeout):
        raise cl.HelixError(404, "no pending raid")

    monkeypatch.setattr(cl, "run_blocking", refuse)
    assert rf.cancel() == (False, "The raid has already gone through.")


def test_scope_status_asks_for_the_follows_scope(monkeypatch):
    from modules import twitch_goals

    monkeypatch.setattr(twitch_goals, "scope_status", lambda scope: scope)
    assert rf.scope_status() == "user:read:follows"
