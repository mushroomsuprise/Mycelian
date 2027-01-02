# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""How connector runs go on beside each other (long key presses, a connector that turns itself off), and what a
connector keeps pointing at: imported connectors that use each other, and variables typed as "global.name"."""

from __future__ import annotations

import asyncio
import contextlib
import sys
import types
from pathlib import Path
from types import SimpleNamespace

import pytest

for _path in (str(Path(__file__).resolve().parents[2]), str(Path(__file__).resolve().parent)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

from _stored_state_env import db  # noqa: E402,F401
from modules import connector_actions as ca, connector_manager as cm, connector_share as cs, database_manager  # noqa: E402
from modules import global_variables as gv  # noqa: E402
from modules.connector_core import ActionType, Connector, TriggerType  # noqa: E402
from modules.connector_triggers import create_trigger  # noqa: E402
from modules.uiwindows import connector_action_schemas as schemas  # noqa: E402


@pytest.fixture
def m(db, monkeypatch):
    monkeypatch.setattr(database_manager, "quiet_notifications", contextlib.nullcontext)
    monkeypatch.setattr(cm, "notify", lambda *a, **k: None)
    monkeypatch.setattr(cm, "get_statistics_manager", lambda: SimpleNamespace(increment_connector_triggers=lambda *a, **k: None))
    monkeypatch.setattr(cm, "get_listener", lambda: SimpleNamespace(register_hotkey=lambda *a: True, unregister_hotkey=lambda *a: True))
    monkeypatch.setattr(gv, "_instance", gv.GlobalVariables())
    monkeypatch.setattr(gv.GlobalVariables, "_schedule_save", lambda self: None)
    manager = cm.ConnectorManager()
    manager.is_running = True
    monkeypatch.setattr(cm, "get_manager", lambda: manager)
    return manager


@pytest.fixture
def keys(monkeypatch):
    """What the fake keyboard got: ("down" / "up", key)."""
    log = []
    down = SimpleNamespace(press=lambda k: log.append(("down", k)), release=lambda k: log.append(("up", k)))
    names = ("ctrl alt shift cmd tab enter space esc backspace delete up down left right home end page_up page_down insert "
             "caps_lock").split() + [f"f{i}" for i in range(1, 25)]
    keyboard = types.ModuleType("pynput.keyboard")
    keyboard.Controller, keyboard.Key = (lambda: down), SimpleNamespace(**{n: n for n in names})
    keyboard.KeyCode = SimpleNamespace(from_char=lambda c: c)
    mouse = types.ModuleType("pynput.mouse")
    mouse.Controller, mouse.Button = (lambda: None), SimpleNamespace(left="left", right="right", middle="middle")
    package = types.ModuleType("pynput")
    package.keyboard, package.mouse = keyboard, mouse
    for name, module in (("pynput", package), ("pynput.keyboard", keyboard), ("pynput.mouse", mouse)):
        monkeypatch.setitem(sys.modules, name, module)
    return log


def connector(cid, *actions, name="", enabled=True):
    return Connector(connector_id=cid, name=name or cid, enabled=enabled,
                     trigger=create_trigger(TriggerType.STREAMDECK, f"t-{cid}", "T", connector_id=cid), actions=list(actions))


def add(m, *items):
    for c in items:
        m.connectors[c.connector_id] = c


def note(name, value="ran", **kw):
    return ca.create_action(ActionType.SET_VARIABLE, f"v-{name}", "Set", variable=name, value=value, **kw)


def turn_off(cid):
    return ca.create_action(ActionType.SET_CONNECTOR_ENABLED, "off", "Off", connector=cid, state="off")


def press(key, **kw):
    return ca.create_action(ActionType.KEY_PRESS, f"k-{key}", "Keys", key_sequence=key, **kw)


def event(cid):
    return {"event_type": "streamdeck", "target_connector_id": cid, "connector_id": cid}


async def until(check, timeout=3.0):
    for _ in range(int(timeout / 0.01)):
        if check():
            return
        await asyncio.sleep(0.01)
    raise AssertionError("it never happened")


# --------------------------------------------------------------------------- a connector that turns itself off


@pytest.mark.parametrize("actions", [
    lambda: [turn_off("once"), note("after", delay_seconds=0.05)],
    lambda: [note("before", delay_seconds=0.02), turn_off("once"), note("after")],
])
def test_a_connector_that_turns_itself_off_finishes_its_run(m, actions):
    add(m, connector("once", *actions()))

    async def go():
        m.connector_loop = asyncio.get_running_loop()
        await m._process_single_event(event("once"))
        await until(lambda: not m._detached_runs)

    asyncio.run(go())
    assert gv.get_global_variables().get("after") == "ran"
    assert m.connectors["once"].enabled is False


def test_turning_a_connector_off_from_outside_still_stops_it(m):
    add(m, connector("slow", note("after", delay_seconds=5)), connector("switch", turn_off("slow")))

    async def go():
        m.connector_loop = asyncio.get_running_loop()
        await m._process_single_event(event("slow"))
        await asyncio.sleep(0)
        await m._process_single_event(event("switch"))
        await until(lambda: not m._detached_runs)

    asyncio.run(go())
    assert gv.get_global_variables().get("after") is None


# --------------------------------------------------------------------------- long key presses


MACRO = '[{"type": "key", "target": "%s", "delay": 0}, {"type": "delay", "target": "%s"}, {"type": "key", "target": "%s", "delay": 0}]'


@pytest.mark.parametrize("config, long", [
    ({"action_mode": "hold", "hold_duration": 10}, True),
    ({"action_mode": "hold", "hold_duration": 0.5}, False),
    ({"action_mode": "repeat", "repeat_count": 50, "repeat_interval": 0.1}, True),
    ({"action_mode": "repeat", "repeat_count": 3, "repeat_interval": 0.1}, False),
    ({"action_mode": "press", "hold_duration": 10}, False),  # a left-over value of another mode
    ({"input_type": "mouse", "action_mode": "hold", "hold_duration": 10}, True),
    ({"input_type": "macro", "macro_sequence": MACRO % ("a", "5", "b")}, True),
    ({"input_type": "macro", "macro_sequence": MACRO % ("a", "{amount}", "b")}, True),
    ({"input_type": "macro", "macro_sequence": MACRO % ("a", "0.1", "b")}, False),
    ({"input_type": "macro", "macro_sequence": "broken"}, False),
])
def test_which_key_presses_run_beside_the_queue(config, long):
    assert cm._runs_long(connector("k", press("w", **config))) is long


def test_a_long_hold_does_not_hold_up_other_connectors(m, keys, monkeypatch):
    monkeypatch.setattr(cm, "LONG_KEYS_S", 0.1)
    add(m, connector("hold", press("w", action_mode="hold", hold_duration=0.3)), connector("other", note("other")))

    async def go():
        await m._process_single_event(event("hold"))
        await m._process_single_event(event("other"))
        assert gv.get_global_variables().get("other") == "ran" and ("up", "w") not in keys
        await until(lambda: not m._detached_runs)

    asyncio.run(go())
    assert keys == [("down", "w"), ("up", "w")]


def test_long_key_runs_of_one_connector_and_macros_keep_their_order(m, keys, monkeypatch):
    monkeypatch.setattr(cm, "LONG_KEYS_S", 0.01)
    add(m, connector("hold", press("w", action_mode="hold", hold_duration=0.05), press("x")),
        connector("m1", press("", input_type="macro", macro_sequence=MACRO % ("a", "0.05", "b"))),
        connector("m2", press("", input_type="macro", macro_sequence=MACRO % ("c", "0.05", "d"))))

    async def go():
        for cid in ("hold", "hold", "m1", "m2"):
            await m._process_single_event(event(cid))
        await until(lambda: not m._detached_runs)
        assert m._key_lanes == {}

    asyncio.run(go())
    downs = [k for what, k in keys if what == "down"]
    assert [k for k in downs if k in "wx"] == ["w", "x", "w", "x"]
    assert [k for k in downs if k in "abcd"] == ["a", "b", "c", "d"]


@pytest.mark.parametrize("how", ["off", "stop"])
def test_held_keys_are_let_go_when_the_connector_or_the_app_stops(m, keys, how):
    add(m, connector("hold", press("ctrl+w", action_mode="hold", hold_duration=30)))

    async def go():
        m.connector_loop = asyncio.get_running_loop()
        await m._process_single_event(event("hold"))
        await m._process_single_event(event("hold"))  # waits for the first
        await until(lambda: len(keys) == 2)
        if how == "off":
            assert await asyncio.to_thread(m.set_connector_enabled, "hold", False)
            await until(lambda: not m._detached_runs)
        else:
            await m.stop()  # the loop is stopped right after this, so the keys must be up by now

    asyncio.run(go())
    assert keys == [("down", "ctrl"), ("down", "w"), ("up", "w"), ("up", "ctrl")]


def test_a_flood_of_events_for_one_long_hold_is_limited(m, keys, monkeypatch):
    monkeypatch.setattr(cm, "MAX_QUEUED_EVENTS", 3)
    add(m, connector("hold", press("w", action_mode="hold", hold_duration=30)))

    async def go():
        for _ in range(10):
            await m._process_single_event(event("hold"))
        assert len(m._detached_runs["hold"]) == 3
        await m.stop()

    asyncio.run(go())


# --------------------------------------------------------------------------- imported connectors that use each other


def run_other(ref):
    return ca.create_action(ActionType.RUN_CONNECTOR, "r", "Run", connector=ref)


def test_imported_connectors_use_each_other_and_not_the_originals(m):
    main = connector("A", run_other("B"), turn_off("A"), run_other("helper"), run_other("gone"), name="Main")
    add(m, main, connector("B", note("b"), name="Helper"))
    payload = cs.build_export([m.connector_to_dict(c) for c in m.connectors.values()], "Folder")
    preview = cs.parse_payload(payload)
    added, failed = cs.install(preview, m)
    assert failed == [] and len(added) == 2
    new_main, new_helper = added
    assert [a.connector for a in m.connectors[new_main].actions] == [new_helper, new_main, new_helper, "gone"]
    assert main.actions[0].connector == "B"


def test_the_import_says_which_links_are_not_in_the_file(m):
    add(m, connector("B", name="Helper"))
    dicts = [m.connector_to_dict(connector("A", run_other("B"), turn_off("A"), name="Main")), m.connector_to_dict(connector("C"))]
    preview = cs.parse_payload(cs.build_export(dicts))
    assert cs.broken_links(preview, set()) == ["Main"]
    lines = cs.describe_preview(preview, set())
    assert any("“Main”" in line and "isn't in this file" in line for line in lines)
    assert cs.broken_links(preview, {"B"}) == []  # the connector it uses exists here
    assert len(cs.describe_preview(preview, {"B"})) == 1


def test_a_duplicate_of_a_connector_that_turns_itself_off_turns_off_itself(m, monkeypatch):
    from modules.uiwindows import connectors

    for name in ("load_connectors", "update_search_visibility"):
        monkeypatch.setattr(connectors, name, lambda: None)
    monkeypatch.setattr(connectors, "notify", lambda *a, **k: None)
    monkeypatch.setattr(connectors.connector_manager, "get_manager", lambda: m)
    add(m, connector("A", turn_off("A"), run_other("B")), connector("B"))
    connectors.duplicate_connector("A")
    copy = next(c for cid, c in m.connectors.items() if cid not in ("A", "B"))
    assert [a.connector for a in copy.actions] == [copy.connector_id, "B"]


# --------------------------------------------------------------------------- "global.deaths" as a name


def variable_action(kind, **config):
    assert schemas.config_problems(kind, config) == []
    return ca.create_action(ActionType(kind), "v", "V", **schemas.config_to_kwargs(kind, config))


@pytest.mark.parametrize("typed", ["deaths", "global.deaths", " Global.Deaths "])
def test_a_variable_name_may_start_with_global(m, typed):
    from modules.connector_placeholders import build_connector_placeholder_context, substitute_connector_placeholders

    values = gv.get_global_variables()
    asyncio.run(variable_action("change_counter", variable=typed.strip(), operation="add", amount="1").execute({}, {}))
    asyncio.run(variable_action("change_counter", variable=typed.strip(), operation="add", amount="1").execute({}, {}))
    assert values.all() == {"deaths": 2} and substitute_connector_placeholders(
        "{global.deaths}", build_connector_placeholder_context({}, {})) == "2"
    asyncio.run(variable_action("set_variable", variable=typed.strip(), value="7").execute({}, {}))
    assert values.all() == {"deaths": 7}
    asyncio.run(variable_action("delete_variable", variable=typed.strip()).execute({}, {}))
    assert values.all() == {}


def test_a_count_saved_under_the_old_wrong_name_goes_on(m):
    values = gv.get_global_variables()
    values.set("global_deaths", 12)
    add_one = variable_action("change_counter", variable="global.deaths", operation="add", amount="1")
    asyncio.run(add_one.execute({}, {}))
    assert values.all() == {"deaths": 13}
    values.set("global_deaths", 5)  # a variable of its own: "deaths" is already there, so it stays
    asyncio.run(add_one.execute({}, {}))
    assert values.all() == {"deaths": 14, "global_deaths": 5}


def test_the_card_shows_the_name_once():
    assert schemas.summarize("change_counter", {"variable": "global.deaths", "operation": "add", "amount": "1"}) == "global.deaths +1"
    assert schemas.summarize("set_variable", {"variable": "global.deaths", "value": "3"}).startswith("global.deaths = ")
