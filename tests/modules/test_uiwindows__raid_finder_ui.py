# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Tests for modules/uiwindows/raid_finder_ui.py: the raid finder window."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT / "tests") not in sys.path:
    sys.path.insert(0, str(ROOT / "tests"))

import pytest  # noqa: E402
from nicegui import ui  # noqa: E402

from modules import raid_finder as rf, twitch_avatars  # noqa: E402
from modules.help_system import contextual_help  # noqa: E402
from modules.uiwindows import raid_finder_ui as mod  # noqa: E402
from ui_sim import run_ui, until  # noqa: E402


@pytest.fixture
def env(monkeypatch):
    notes = []
    monkeypatch.setattr(mod, "notify", lambda *a, **k: notes.append(k.get("title")))
    monkeypatch.setattr(rf, "scope_status", lambda: "ok")
    monkeypatch.setattr(rf, "find", lambda: rf.Found(
        [rf.Channel("2", "bee", "Bee", "Hi", "Chess", 1, "", True)] +
        [rf.Channel(str(i), f"c{i}", f"C{i}", "", "Art", 100 + i, "") for i in range(70)], "Chess", 40))
    monkeypatch.setattr(twitch_avatars, "cached_avatars", lambda names: {"bee": "https://x/y.png"})
    monkeypatch.setattr(twitch_avatars, "request_avatars", lambda names, on_update=None: True)
    return notes


def test_list_search_raid_and_cancel(env, monkeypatch):
    asked, answers = [], [(False, "Refused"), (True, "")]
    monkeypatch.setattr(rf, "raid", lambda i: asked.append(i) or answers.pop(0))
    stops = [(False, "Too late"), (True, "")]
    monkeypatch.setattr(rf, "cancel", lambda: stops.pop(0))

    async def check(user):
        with user.client:
            w = mod.open_raid_finder()
        assert await until(lambda: w.found is not None and not w.busy)
        await user.should_see("71 live")
        await user.should_see("1 viewer · Chess (same as you) · Hi")
        await user.should_see("11 more. Search to find them.")
        with user.client:
            w._filter(text="bee")
            bee = w.found.channels[0]
            await w.raid(bee)
            assert env[-1] == "Couldn't raid Bee" and w.raiding is None
            await w.raid(bee)
            await w.raid(bee)  # one at a time
        assert asked == ["2", "2"] and env[-1] == "Raid started"
        await user.should_see("Raiding Bee")
        with user.client:
            await w.cancel()
            assert env[-1] == "Couldn't cancel the raid" and w.raiding is bee
            await w.cancel()
        assert w.raiding is None
        with user.client:
            w.raiding, w.raid_ends = bee, 0.0
            w._show_banner()
            w._tick()
        assert w.raiding is None
        with user.client:
            w._filter(text="nobody")
        await user.should_see("No live channel matches.")

    run_ui(lambda: None, check)


def test_missing_permission_leads_to_settings(env, monkeypatch):
    went = []
    monkeypatch.setattr(rf, "scope_status", lambda: "missing")
    monkeypatch.setattr(contextual_help, "navigate_to_settings_subtab", went.append)

    async def check(user):
        with user.client:
            w = mod.open_raid_finder()
        await user.should_see("one more Twitch permission", retries=20)
        user.find(kind=ui.button, content="Open Twitch settings").click()
        assert await until(lambda: went == ["Twitch"]) and w.found is None

    run_ui(lambda: None, check)


@pytest.mark.parametrize("status,text", [("offline", "Connect Twitch in Settings"), ("ok", "Twitch said no")])
def test_problems_are_shown(env, monkeypatch, status, text):
    def fail():
        raise RuntimeError("Twitch said no")

    monkeypatch.setattr(rf, "scope_status", lambda: status)
    monkeypatch.setattr(rf, "find", fail)

    async def check(user):
        with user.client:
            mod.open_raid_finder()
        await user.should_see(text, retries=20)

    run_ui(lambda: None, check)
