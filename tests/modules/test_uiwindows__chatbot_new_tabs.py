# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Chatbot → Queue, Moderation and Ads tabs build, save settings and run their buttons."""

from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
for _p in (ROOT, ROOT / "tests"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

import pytest  # noqa: E402
from nicegui import ui  # noqa: E402
from nicegui.client import Client  # noqa: E402

from modules import ad_manager as am  # noqa: E402
from modules import chat_moderation as cm  # noqa: E402
from modules import database_manager  # noqa: E402
from modules import viewer_queue as vq  # noqa: E402
from modules.help_system import help_render  # noqa: E402
from modules.uiwindows import chatbot_ads, chatbot_moderation, chatbot_queue  # noqa: E402
from ui_sim import run_ui  # noqa: E402


class FakeSchedule:
    def __init__(self, interval, callback):
        self.interval, self.callback = interval, callback

    def cancel(self):
        pass


@pytest.fixture
def env(monkeypatch):
    e = SimpleNamespace(store={}, notes=[], shown={})
    monkeypatch.setattr(database_manager, "set_data", lambda path, data: e.store.update({path: data}) or True)
    monkeypatch.setattr(database_manager, "get_data_checked", lambda path: (e.store.get(path), path in e.store))
    e.queue, e.mod, e.ads = vq.ViewerQueue(), cm.ChatModeration(), am.AdManager()
    for obj in (e.queue, e.mod, e.ads):
        monkeypatch.setattr(obj, "_say", lambda *a: None)
    monkeypatch.setattr(e.queue, "_emit", lambda: None)
    monkeypatch.setattr(e.ads, "_emit", lambda: None)
    monkeypatch.setattr(e.ads, "start", lambda: None)
    for mod, name, obj in ((chatbot_queue, "get_viewer_queue", e.queue), (chatbot_moderation, "get_moderation", e.mod),
                           (chatbot_ads, "get_ad_manager", e.ads)):
        monkeypatch.setattr(mod, name, lambda o=obj: o)
        monkeypatch.setattr(mod, "notify", lambda msg, **kw: e.notes.append((msg, kw)))
        monkeypatch.setattr(mod, "on_chatbot_subtab_shown", lambda tab, cb: e.shown.__setitem__(tab, cb))
        monkeypatch.setattr(mod, "chatbot_subtab_hidden", lambda tab: False)
        if hasattr(mod, "layout_schedule"):
            monkeypatch.setattr(mod, "layout_schedule", lambda interval, cb: FakeSchedule(interval, cb))
    monkeypatch.setattr(Client, "shared_head_html", Client.shared_head_html)
    monkeypatch.setattr(help_render, "_shared_stylesheets", set())
    return e


def test_queue_tab(env):
    panel = chatbot_queue.QueuePanel()

    def build():
        panel.build(ui.element("div"))

    async def check(user):
        await user.should_see("Turn the queue on")
        with user.client:
            panel._save(lambda s: setattr(s, "enabled", True), rebuild=True)
        assert env.store["Chatbot/ViewerQueue"]["settings"]["enabled"] is True
        user.find(kind=ui.button, content="Open the queue").click()
        assert env.queue.is_open
        env.queue.on_chat({"username": "Ann", "user_id": "ann", "message": "!join Ann#1"})
        with user.client:
            panel._tick()
        await user.should_see("Ann#1")
        user.find(kind=ui.button, content="Pick next").click()
        assert [p["name"] for p in env.queue.playing] == ["Ann"]
        await user.should_see("Nobody is waiting.")

    run_ui(build, check)


def test_moderation_tab(env):
    panel = chatbot_moderation.ModerationPanel()

    def build():
        panel.build(ui.element("div"))

    async def check(user):
        await user.should_see("Use chat filters")
        await user.should_see("Nothing caught since Mycelian started.")
        with user.client:
            panel._save(lambda s: (setattr(s, "enabled", True), setattr(s.links, "enabled", True)), rebuild=True)
        saved = env.store["Chatbot/Moderation"]
        assert saved["enabled"] and saved["links"]["enabled"]
        await user.should_see("Allowed sites")
        env.mod.check({"message": "evil.com", "username": "Spam", "user_id": "s1", "id": "m"})
        with user.client:
            panel._force_recent()
        await user.should_see("Spam")

    run_ui(build, check)


def test_ads_tab(env):
    panel = chatbot_ads.AdsPanel()

    def build():
        panel.build(ui.element("div"))

    async def check(user):
        await user.should_see("Use the ad manager")
        await user.should_see("Off")
        with user.client:
            panel._save(lambda s: setattr(s, "enabled", True), rebuild=True)
        assert env.store["Chatbot/AdManager"]["enabled"] is True
        env.ads.update_schedule(True, env.ads._clock() + 125, 90, 2)
        with user.client:
            panel._tick()
        await user.should_see("Next ad in 2:0")
        await user.should_see("2 snoozes left")

    run_ui(build, check)
