# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Tests for modules/uiwindows/tabs/stream_profiles_tab.py."""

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

from modules import chatbot_lookups as cl, database_manager, stream_presets as sp, stream_profiles  # noqa: E402
from modules.saved_items import SavedItems  # noqa: E402
from modules.uiwindows.tabs import stream_profiles_tab as mod  # noqa: E402
from ui_sim import run_ui, until  # noqa: E402


@pytest.fixture
def env(monkeypatch):
    docs = {}
    monkeypatch.setattr(database_manager, "get_data_checked", lambda path: (docs.get(path), True))
    monkeypatch.setattr(database_manager, "set_data", lambda path, value: docs.__setitem__(path, value) or True)
    monkeypatch.setattr(sp, "_store", SavedItems(sp.DB_PATH, sp.clean_preset))
    monkeypatch.setattr(stream_profiles, "_store", SavedItems(stream_profiles.DB_PATH, stream_profiles.clean_profile))
    states = {"alert:raids": ("Raids", True), "connector:c1": ("Ping", True), "command:m1": ("!hi", False)}
    monkeypatch.setattr(stream_profiles, "states", lambda: dict(states))
    monkeypatch.setattr(stream_profiles, "_set_states",
                        lambda wanted: states.update({k: (states[k][0], on) for k, on in wanted.items()}))
    monkeypatch.setattr(stream_profiles, "_refresh_pages", lambda: None)
    notes = []
    monkeypatch.setattr(mod, "notify", lambda *a, **k: notes.append(k.get("title")))
    return notes


def test_add_edit_and_delete_presets(env, monkeypatch):
    async def find(name):
        if name == "nope":
            raise cl.LookupFailure("not_found", "Twitch has no category called nope")
        return "2", "Chess"

    monkeypatch.setattr(sp, "find_category", find)
    monkeypatch.setattr(sp, "run", lambda ref: (True, "Applied Chess night"))

    async def check(user):
        with user.client:
            panel = mod.StreamProfilesTab()
            panel.build(ui.column())
        await user.should_see("No presets yet.")
        user.find(kind=ui.button, content="New preset").click()
        await user.should_see("Stream title")
        user.find(kind=ui.button, content="Save preset").click()
        await user.should_see("Give it a name")
        panel.form["name"].value = "Chess night"
        user.find(kind=ui.button, content="Save preset").click()
        assert await until(lambda: "The preset is empty" in env)
        panel.form["category"].value = "nope"
        user.find(kind=ui.button, content="Save preset").click()
        await user.should_see("Twitch has no category called nope")
        panel.form["category"].value = "chess"
        user.find(kind=ui.button, content="Save preset").click()
        assert await until(lambda: len(sp.store().all()) == 1 and panel.editing is None)
        saved = sp.store().all()[0]
        assert (saved["name"], saved["category"], saved["category_id"]) == ("Chess night", "Chess", "2")
        await user.should_see("Chess night")
        await user.should_not_see("Stream title")
        user.find(kind=ui.button, content="Apply").click()
        assert await until(lambda: "Applied Chess night" in env)
        with user.client:
            panel.edit(saved)
            await user.should_see("Edit preset")
            panel.delete(saved)
        user.find(kind=ui.button, content="Delete").click()
        assert await until(lambda: sp.store().all() == [] and panel.editing is None)

    run_ui(lambda: None, check)


def test_category_is_kept_when_twitch_cannot_be_asked(env, monkeypatch):
    async def find(name):
        raise cl.LookupFailure("not_connected", "Twitch is not connected")

    monkeypatch.setattr(sp, "find_category", find)
    item = {"category": "Chess", "category_id": ""}

    async def check(user):
        with user.client:
            assert await mod.StreamProfilesTab._look_up_category(item) == ""

    run_ui(lambda: None, check)
    assert item == {"category": "Chess", "category_id": ""}


def test_copy_from_twitch_fills_the_form(env, monkeypatch):
    async def current():
        if env:
            return {"title": "Blitz", "category": "Chess", "category_id": "2", "tags": ["English"]}
        raise cl.LookupFailure("not_connected", "Twitch is not connected")

    monkeypatch.setattr(sp, "current", current)

    async def check(user):
        with user.client:
            tab = mod.StreamProfilesTab()
            tab.build(ui.column())
        user.find(kind=ui.button, content="Copy from Twitch").click()
        assert await until(lambda: env == ["Couldn't read your title and category"])
        user.find(kind=ui.button, content="Copy from Twitch").click()
        assert await until(lambda: bool(tab.form))
        assert {k: v.value for k, v in tab.form.items()} == {
            "name": "Chess", "title": "Blitz", "category": "Chess", "tags": "English"}

    run_ui(lambda: None, check)


def test_add_switch_preview_edit_and_delete_profiles(env, monkeypatch):
    async def check(user):
        with user.client:
            tab = mod.StreamProfilesTab()
            tab.build(ui.column())
        await user.should_see("Default is on")
        user.find(kind=ui.button, content="New profile").click()
        await user.should_see("Turn these off")
        user.find(kind=ui.button, content="Save profile").click()
        await user.should_see("Give it a name")
        tab.form["name"].value = "default"
        with user.client:
            await tab.save_profile()
        await user.should_see("This name is taken")
        tab.form["name"].value = "Calm"
        tab.form["off"].value = ["alert:raids", "connector:c1"]
        tab.form["on"].value = ["connector:c1"]
        with user.client:
            await tab.save_profile()
            assert env[-1] == "Something is both turned on and off"
            tab.form["on"].value = ["command:m1"]
            tab.form["categories"].value = "Chess, Go"
            await tab.save_profile()
        calm = stream_profiles.store().all()[0]
        await user.should_see("Turns off 2 · turns on 1 · when your category is Chess or Go")
        with user.client:
            await tab.preview(calm)
        await user.should_see("Turns off: Alerts: Raids, Connector: Ping")
        await user.should_see("Turns on: Command: !hi")
        with user.client:
            await tab.switch(calm["id"])
        assert env[-1] == "Stream profile “Calm” is on: 1 turned on and 2 turned off"
        await user.should_see("Calm is on")
        # Editing the profile that is on applies at once; things that can't be found are kept.
        with user.client:
            tab.edit_profile({**calm, "off": [*calm["off"], "event:gone"]})
            assert tab.form["off"].value == ["alert:raids", "connector:c1"]
            tab.form["off"].value = ["alert:raids"]
            await tab.save_profile()
        assert stream_profiles.states()["connector:c1"][1] is True
        assert stream_profiles.store().all()[0]["off"] == ["alert:raids", "event:gone"]
        with user.client:
            tab.delete_profile(calm)
        user.find(kind=ui.button, content="Delete").click()
        assert await until(lambda: stream_profiles.store().all() == [])
        assert stream_profiles.states()["alert:raids"][1] is True
        await user.should_see("Default is on")

    run_ui(lambda: None, check)


def test_settings_can_enter_and_leave_before_the_page_is_built():
    tab = mod.StreamProfilesTab()
    tab.on_enter()
    tab.on_exit()
