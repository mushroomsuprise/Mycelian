# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Stream profiles: switching and putting back, title presets, and switching by category."""

from __future__ import annotations

import asyncio
import copy
import threading
from types import SimpleNamespace

import pytest

from modules import alert_rules, chatbot_manager, connector_manager, notification_engine, stream_presets
from modules import stream_profiles as sp


def thing(name, enabled=True):
    return SimpleNamespace(name=name, command_name=name, enabled=enabled)


@pytest.fixture
def env(monkeypatch):
    from modules import database_manager

    e = SimpleNamespace(db={}, readable=True, writable=True, presets=[], preset_ok=True, notes=[],
                        connectors={"c1": thing("Ping"), "c2": thing("Lights", False)},
                        commands={"m1": thing("discord")}, events={"e1": thing("Timer", False)})

    def set_connectors(ids, on):
        for i in ids:
            e.connectors[i].enabled = on

    def toggle(item, on):
        (e.commands.get(item) or e.events[item]).enabled = on

    monkeypatch.setattr(database_manager, "get_data_checked", lambda p: (copy.deepcopy(e.db.get(p, {})), e.readable))
    monkeypatch.setattr(database_manager, "set_data",
                        lambda p, d: e.writable and (e.db.__setitem__(p, copy.deepcopy(d)) or True))
    monkeypatch.setattr(connector_manager, "get_manager",
                        lambda: SimpleNamespace(connectors=e.connectors, set_connectors_enabled=set_connectors))
    monkeypatch.setattr(chatbot_manager, "get_manager",
                        lambda: SimpleNamespace(commands=e.commands, events=e.events, toggle_item=toggle))
    monkeypatch.setattr(sp, "_store", sp.SavedItems(sp.DB_PATH, sp.clean_profile))
    monkeypatch.setattr(stream_presets, "_store", stream_presets.SavedItems(stream_presets.DB_PATH, stream_presets.clean_preset))
    monkeypatch.setattr(stream_presets, "run_preset", lambda p: e.presets.append(p) or (e.preset_ok, "Twitch said no"))
    monkeypatch.setattr(notification_engine, "notify", lambda *a, **k: e.notes.append(k["title"]))
    monkeypatch.setattr(sp, "_refresh_pages", lambda: None)
    monkeypatch.setattr(sp, "_expected_category", "")
    alert_rules.clear_cache()
    yield e
    alert_rules.clear_cache()


def on(e):
    return {k for k, (_n, state) in sp.states().items() if state and not k.startswith("alert:")}


def test_switch_and_put_back(env):
    quiet = sp.store().save({"name": "Quiet", "off": ["connector:c1", "command:m1", "alert:subs", "connector:gone"], "on": ["event:e1"]})
    ok, message = sp.switch(quiet["id"])
    assert ok and message == "Stream profile “Quiet” is on: 1 turned on and 3 turned off"
    assert on(env) == {"event:e1"} and sp.active_id() == quiet["id"]
    rules = alert_rules.get_rules()
    assert not rules.for_type("sub").enabled and not rules.for_type("resub").enabled and rules.for_type("bit").enabled
    env.connectors["c2"].enabled = True  # changed meanwhile, not part of the profile: stays
    env.connectors["c1"].enabled = True  # part of it: goes back to normal
    assert sp.switch("Default")[0]
    assert on(env) == {"connector:c1", "connector:c2", "command:m1"} and sp.active_id() == sp.DEFAULT
    assert alert_rules.get_rules().for_type("resub").enabled and env.db[sp.ACTIVE_PATH]["base"] == []


def test_from_one_profile_to_another(env):
    a = sp.store().save({"name": "A", "off": ["connector:c1"]})
    b = sp.store().save({"name": "B", "off": ["command:m1"], "on": ["connector:c2"]})
    sp.switch(a["id"])
    assert sp.preview(b) == [("Connector: Ping", True), ("Command: !discord", False), ("Connector: Lights", True)]
    sp.switch("b")
    assert on(env) == {"connector:c1", "connector:c2"}
    sp.switch(b["id"])  # again: what is normal must not be overwritten
    sp.switch(sp.DEFAULT)
    assert on(env) == {"connector:c1", "command:m1"}


def test_nothing_changes_when_it_cannot_be_saved(env):
    p = sp.store().save({"name": "A", "off": ["connector:c1"]})
    env.writable = False
    assert not sp.switch(p["id"])[0] and env.connectors["c1"].enabled
    env.readable = False
    assert not sp.switch(p["id"])[0] and sp.preview(p) == [] and sp.active_id() == sp.DEFAULT
    env.readable = True
    assert sp.switch("nope") == (False, "That stream profile no longer exists")


def test_a_failure_halfway_can_still_be_put_back(env, monkeypatch):
    p = sp.store().save({"name": "A", "off": ["connector:c1", "command:m1"]})
    real = chatbot_manager.get_manager
    monkeypatch.setattr(chatbot_manager, "get_manager", lambda: SimpleNamespace(
        commands=env.commands, events=env.events, toggle_item=lambda *a: 1 / 0))
    ok, message = sp.switch(p["id"])
    assert not ok and "Not everything" in message and not env.connectors["c1"].enabled
    monkeypatch.setattr(chatbot_manager, "get_manager", real)
    assert sp.switch(sp.DEFAULT)[0] and env.connectors["c1"].enabled


def test_things_that_are_not_loaded_right_now_can_still_be_put_back(env):
    calm = sp.store().save({"name": "Calm", "off": ["connector:c1", "command:m1"]})
    chatty = sp.store().save({"name": "Chatty"})
    sp.switch(calm["id"])
    loaded, env.connectors = env.connectors, {}  # the connectors couldn't be read
    assert sp.switch(chatty["id"])[0] and env.commands["m1"].enabled
    env.connectors = loaded
    assert sp.switch(sp.DEFAULT)[0]
    assert env.connectors["c1"].enabled and env.db[sp.ACTIVE_PATH]["base"] == []


def test_title_preset(env):
    preset = stream_presets.store().save({"name": "Chess", "title": "Hi", "category": "Chess"})
    p = sp.store().save({"name": "A", "preset": preset["id"]})
    assert sp.switch(p["id"]) == (True, "Stream profile “A” is on") and env.presets[-1]["category"] == "Chess"
    sp.switch(p["id"], with_preset=False)
    assert len(env.presets) == 1
    env.preset_ok = False
    ok, message = sp.switch(p["id"])
    assert not ok and message.endswith("but the title preset failed: Twitch said no") and sp.active_id() == p["id"]


def test_switching_by_category(env):
    preset = stream_presets.store().save({"name": "Chess", "title": "Hi", "category": "Art"})
    chess = sp.store().save({"name": "Chess", "categories": "Chess, Go", "off": ["connector:c1"], "preset": preset["id"]})
    art = sp.store().save({"name": "Art", "categories": ["Art"]})
    sp.on_category("chess")
    assert sp.active_id() == chess["id"] and not env.connectors["c1"].enabled
    assert env.presets[-1]["category"] == "" and env.presets[-1]["title"] == "Hi"  # never fights the new category
    sp.on_category("Go")
    assert len(env.notes) == 1
    sp.on_category("Just Chatting")
    assert sp.active_id() == sp.DEFAULT and env.connectors["c1"].enabled
    sp.switch(chess["id"])  # by hand: its own preset sets the category Art, which belongs to another profile
    sp.on_category("Art")
    assert sp.active_id() == chess["id"]
    sp.on_category("Just Chatting")
    assert sp.active_id() == chess["id"]  # picked by hand, so it stays
    sp.on_category("Art")
    assert sp.active_id() == art["id"]


def test_no_categories_means_no_work(env, monkeypatch):
    sp.store().save({"name": "A"})
    monkeypatch.setattr(sp, "_read_active", lambda: 1 / 0)
    sp.on_category("Chess")


def test_category_changes_run_on_their_own_thread(monkeypatch):
    done = threading.Event()
    seen = []
    monkeypatch.setattr(sp, "on_category", lambda c: (seen.append((c, threading.current_thread().name)), done.set()))
    sp.category_changed("Chess")
    assert done.wait(3) and seen == [("Chess", "StreamProfile")]


def test_deleting_the_active_profile_restores_the_normal_setup(env):
    p = sp.store().save({"name": "A", "off": ["connector:c1"]})
    sp.switch(p["id"])
    assert sp.delete(p["id"]) and env.connectors["c1"].enabled and sp.store().all() == []


def test_profiles_are_cleaned():
    assert sp.clean_profile({"name": " "}) is None and sp.clean_profile({"name": "default"}) is None
    p = sp.clean_profile({"name": "A", "off": ["x:1", "bad"], "on": ["x:1", "x:2"], "categories": "A, ,B,A"})
    assert (p["off"], p["on"], p["categories"]) == (["x:1"], ["x:2"], ["A", "B"])


def test_quick_actions_and_connector_action(env, monkeypatch):
    from modules import connector_actions as ca
    from modules import quick_actions as qa
    from modules.uiwindows import connector_action_schemas as schemas

    assert qa._profile_actions() == []
    p = sp.store().save({"name": "A", "off": ["connector:c1"]})
    assert [a.id for a in qa._profile_actions()] == ["profile:default", f"profile:{p['id']}"]
    assert qa.run(f"profile:{p['id']}")[0] and not env.connectors["c1"].enabled
    problems = []
    monkeypatch.setattr(ca, "report_action_problem", lambda *a: problems.append(a))
    data = {}
    assert asyncio.run(ca.create_action(ca.ActionType.STREAM_PROFILE, "a", "n", profile="default").execute(data, {}))
    assert env.connectors["c1"].enabled
    assert not asyncio.run(ca.create_action(ca.ActionType.STREAM_PROFILE, "a", "n", profile="zz").execute({}, {}))
    assert "no longer exists" in problems[0][0]
    assert schemas.summarize("stream_profile", {"profile": p["id"]}) == "A"
    assert schemas.summarize("stream_profile", {}) == "Choose a profile"
