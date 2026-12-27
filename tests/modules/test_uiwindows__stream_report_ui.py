# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Tests for modules/uiwindows/stream_report_ui.py: the report window and Statistics > Streams."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT / "tests") not in sys.path:
    sys.path.insert(0, str(ROOT / "tests"))

import pytest  # noqa: E402
from nicegui import ui  # noqa: E402

from modules import discord_service, stream_report, stream_sessions  # noqa: E402
from modules.uiwindows import stream_report_ui as mod  # noqa: E402
from ui_sim import run_ui, until  # noqa: E402

T0 = 1_760_000_000.0


def stream(n):
    return {"id": f"s{n}", "started": T0 + n * 86400, "ended": T0 + n * 86400 + 7200, "platforms": ["twitch", "kick"],
            "changes": [{"t": T0, "title": "Ranked", "category": "Chess"}], "markers": [], "totals": {},
            "clips": [{"t": T0 + n * 86400 + 65, "title": "Big win", "url": "https://clips.twitch.tv/x", "by": "Al"}],
            "viewers": {"points": [[T0 + i * 300, 10 + i] for i in range(5)]}}


def report(session):
    return {"session": session, "last": stream(0) if session["id"] != "s0" else None, "regulars_ready": True,
            "tiles": [{"key": "chat", "label": "Chat messages", "icon": "chat", "value": 120.0, "previous": 60.0, "change": 100.0}],
            "boards": [{"title": "Top chatters", "icon": "chat", "unit": "messages", "rows": [{"username": "Ann", "value": 9.0}]}],
            "first_timers": [f"New{i}" for i in range(45)], "new_regulars": ["Bea"]}


@pytest.fixture
def env(monkeypatch):
    notes, streams = [], [stream(1), stream(0)]
    monkeypatch.setattr(mod, "notify", lambda *a, **k: notes.append(k.get("title")))
    monkeypatch.setattr(stream_sessions, "history", lambda: list(streams))
    monkeypatch.setattr(stream_sessions, "find", lambda i: next((s for s in streams if s["id"] == i), None))
    monkeypatch.setattr(stream_sessions, "delete", lambda i: streams.remove(next(s for s in streams if s["id"] == i)) is None)
    monkeypatch.setattr(stream_report, "build", report)
    monkeypatch.setattr(stream_report, "opens_by_itself", lambda: True)
    return notes, streams


def test_window_shows_the_report(env):
    async def check(user):
        with user.client:
            view = mod.open_report("s1")
        assert await until(lambda: view.report is not None)
        for text in ("Chat messages", "120", "Ann", "Bea", "and 5 more", "0:01:05", "Compared with"):
            await user.should_see(text)
        await user.should_see(kind=ui.echart)

    run_ui(lambda: None, check)


def test_raid_button_only_right_after_the_stream(env, monkeypatch):
    import time

    from modules.uiwindows import raid_finder_ui

    opened = []
    monkeypatch.setattr(raid_finder_ui, "open_raid_finder", lambda: opened.append(1))
    now = stream(1)
    now.update(started=time.time() - 4000, ended=time.time() - 60)
    env[1].append({**now, "id": "now"})

    async def check(user):
        with user.client:
            old = mod.open_report("s1")
        assert await until(lambda: old.report is not None)
        await user.should_not_see("Find a channel to raid")
        with user.client:
            fresh = mod.open_report("now")
        assert await until(lambda: fresh.report is not None)
        user.find(kind=ui.button, content="Find a channel to raid").click()
        assert await until(lambda: opened)

    run_ui(lambda: None, check)


def test_a_failed_or_missing_report_says_so(env, monkeypatch):
    monkeypatch.setattr(stream_report, "build", lambda s: 1 / 0)

    async def check(user):
        with user.client:
            bad, gone = mod.open_report("s1"), mod.open_report("nope")
        assert await until(lambda: bad.message and gone.message)
        assert "log" in bad.message and "no longer saved" in gone.message

    run_ui(lambda: None, check)


def test_post_to_discord(env, monkeypatch):
    notes, _ = env
    posted, channels, ok = [], [], [True]
    monkeypatch.setattr(discord_service, "recap_channels", lambda: channels)
    monkeypatch.setattr(discord_service, "post_recap", lambda *a: posted.append(a) or ok[0])

    async def check(user):
        with user.client:
            view = mod.open_report("s1")
        assert await until(lambda: view.report is not None)
        await view.post_recap()
        assert notes[-1] == "No Discord channel to post to" and not posted
        channels.append({"channel_id": "1"})
        await view.post_recap()
        assert posted[0][2] == "Ranked" and notes[-1] == "Recap posted to Discord"
        ok[0] = False
        await view.post_recap()
        assert notes[-1] == "Couldn't post the recap"

    run_ui(lambda: None, check)


def test_save_image(env, monkeypatch, tmp_path):
    from PIL import Image

    from modules import path_utils

    notes, _ = env
    picture = [Image.new("RGB", (4, 4))]
    monkeypatch.setattr(path_utils, "get_data_path", lambda *a: str(tmp_path / "exports"))
    monkeypatch.setattr(stream_report, "image", lambda *a: picture[0])

    async def check(user):
        with user.client:
            view = mod.open_report("s1")
        assert await until(lambda: view.report is not None)
        with user.client:
            await view.save_image()
            assert notes[-1] == "Stream image saved" and len(list((tmp_path / "exports").glob("stream_*.png"))) == 1
            picture[0] = None
            await view.save_image()
        assert notes[-1] == "Nothing to show in an image"

    run_ui(lambda: None, check)


def test_past_streams_select_and_delete(env, monkeypatch):
    _, streams = env
    viewers, saved = [], []
    monkeypatch.setattr(mod.dataobjects.state_manager, "set_app_settings", saved.append)

    async def check(user):
        with user.client:
            section = mod.StreamsSection(viewers.append)
            section.build()
        assert section.selected == "s1" and await until(lambda: section.view.report is not None)
        with user.client:
            section.select("s0")
        assert await until(lambda: section.view.report is not None)
        assert section.view.session_id == "s0"
        section.set_opens(False)
        assert saved == [{"stream_report_opens": False}]
        with user.client:
            section.delete(streams[1])
        user.find(kind=ui.button, content="Delete").click()
        assert await until(lambda: section.selected == "s1")
        streams.clear()
        with user.client:
            section.show()
        await user.should_see("No streams yet.")

    run_ui(lambda: None, check)


def test_a_slow_report_does_not_replace_the_one_picked_after_it(env, monkeypatch):
    import threading

    let_go = threading.Event()

    def build(session):
        if session["id"] == "s1":
            let_go.wait(5)
        return report(session)

    monkeypatch.setattr(stream_report, "build", build)
    holder = {}

    def page():
        holder["section"] = mod.StreamsSection(lambda _name: None)
        holder["section"].build()

    async def body(user):
        section = holder["section"]
        slow = section.view
        section.select("s0")
        await until(lambda: section.view.report is not None)
        let_go.set()
        await until(lambda: slow.report is not None)
        await user.should_see(mod.when_text(stream(0)))
        await user.should_not_see(mod.when_text(stream(1)))

    run_ui(page, body)
