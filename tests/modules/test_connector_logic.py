# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Connector logic actions (If, Pick at random, Wait until, Set a variable, Change a counter),
global variables, the executor's skip/stop flow and the editor's block marks."""

from __future__ import annotations

import asyncio
import random
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pytest  # noqa: E402

from modules import connector_actions as ca, database_manager, global_variables as gv  # noqa: E402
from modules.connector_core import ActionType, Connector, TriggerType  # noqa: E402
from modules.connector_triggers import create_trigger  # noqa: E402
from modules.uiwindows import connector_action_schemas as schemas  # noqa: E402


@pytest.fixture(autouse=True)
def store(monkeypatch):
    data = {}
    monkeypatch.setattr(database_manager, "set_data", lambda path, value: data.update({path: value}) or True)
    # Like the real database: a path that was never written reads fine as empty.
    monkeypatch.setattr(database_manager, "get_data_checked", lambda path: (data.get(path, {}), True))
    fresh = gv.GlobalVariables()
    monkeypatch.setattr(gv, "_instance", fresh)
    monkeypatch.setattr(gv, "SAVE_DELAY_S", 0.0)
    yield data
    # A save timer left running would write into the next test's patched database.
    timer = getattr(fresh, "_timer", None)
    if timer is not None:
        timer.cancel()
        timer.join(timeout=1.0)


class Record(ca.BaseAction):
    def __init__(self, label, log, ok=True):
        super().__init__(action_id=label, action_type=ActionType.WRITE_FILE, name=label)
        self.label, self.log, self.ok = label, log, ok

    async def execute(self, trigger_data, event_data):
        self.log.append(self.label)
        return self.ok


def action(kind, **kw):
    return ca.create_action(ActionType(kind), kind, kind, **kw)


def run(actions, event=None):
    c = Connector(connector_id="c", name="c", trigger=create_trigger(TriggerType.WEBHOOK, "t", "t"), actions=actions)
    asyncio.run(c.process_event({"event_type": "webhook", **(event or {})}, report_failures=False))
    return c


def test_if_runs_then_or_else_block():
    for amount, expected in ((500, ["a", "b", "after"]), (5, ["c", "after"])):
        log = []
        run([action("logic_if", left="{amount}", operator="greater_than", right="100", then_count=2, else_count=1),
             Record("a", log), Record("b", log), Record("c", log), Record("after", log)], {"amount": amount})
        assert log == expected


def test_nested_if_and_text_compare():
    log = []
    run([action("logic_if", left="{username}", operator="equal", right="ann", then_count=3),
         action("logic_if", left="{amount}", operator="less_than", right="10", then_count=1, else_count=1),
         Record("small", log), Record("big", log), Record("end", log)], {"username": "ANN", "amount": 50})
    assert log == ["big", "end"]


def test_pick_at_random_runs_exactly_one(monkeypatch):
    monkeypatch.setattr(ca.LogicRandomAction, "pick", lambda self, rng=None, allowed=None: 1)
    log = []
    run([action("logic_random", count=3), Record("x", log), Record("y", log), Record("z", log), Record("w", log)])
    assert log == ["y", "w"]
    monkeypatch.undo()
    picker = ca.LogicRandomAction(action_id="r", name="r", action_type=ActionType.LOGIC_RANDOM, count=3,
                                  weights="0, 0, 5")
    assert {picker.pick(random.Random(i)) for i in range(20)} == {2}
    picker.weights = "0, 0, 0"
    assert {picker.pick(random.Random(i)) for i in range(40)} == {0, 1, 2}


def test_wait_until_passes_times_out_and_stops(monkeypatch):
    g = gv.get_global_variables()
    g.set("ready", 0)
    log = []

    async def flip():
        await asyncio.sleep(0.05)
        g.set("ready", 1)

    async def go():
        c = Connector(connector_id="c", name="c", trigger=create_trigger(TriggerType.WEBHOOK, "t", "t"), actions=[
            action("wait_until", left="{global.ready}", operator="equal", right="1", timeout_seconds=2, check_every_s=0.01),
            Record("after", log)])
        await asyncio.gather(flip(), c.process_event({"event_type": "webhook"}, report_failures=False))

    asyncio.run(go())
    assert log == ["after"]
    log.clear()
    c = run([action("wait_until", left="a", operator="equal", right="b", timeout_seconds=0, on_timeout="stop"),
             Record("never", log)])
    assert log == [] and c.last_action_failures == []
    run([action("wait_until", left="a", operator="equal", right="b", timeout_seconds=0), Record("anyway", log)])
    assert log == ["anyway"]


def test_variables_and_counters(store):
    log = []
    run([action("set_variable", variable="Last Raider!", value="{username}"),
         action("change_counter", variable="deaths", operation="add", amount="{amount}"),
         action("change_counter", variable="deaths", operation="subtract", amount="0.5"),
         action("logic_if", left="{global.deaths}", operator="equal", right="2.5", then_count=1), Record("yes", log)],
        {"username": "Ann", "amount": 3})
    g = gv.get_global_variables()
    assert g.get("last_raider") == "Ann" and g.get("deaths") == 2.5 and log == ["yes"]
    assert g.change("deaths", "reset") == 0 and g.change("x", "add", "nope") == 1
    g.save_now()
    assert store[gv.DB_PATH]["last_raider"] == "Ann"
    again = gv.GlobalVariables()
    assert again.get("deaths") == 0 and again.delete("deaths") and not again.delete("deaths")
    c = run([action("set_variable", variable="!!!", value="x")])
    assert "no name" in c.last_action_failures[0]["reason"]


def test_global_variables_in_text_and_chatbot():
    gv.get_global_variables().set("deaths", 7)
    from modules.chatbot_core import lookup_template_value
    from modules.connector_placeholders import build_connector_placeholder_context, substitute_connector_placeholders

    ctx = build_connector_placeholder_context({}, {"flow": {"skip": set()}})
    assert substitute_connector_placeholders("Deaths: {global.deaths}", ctx) == "Deaths: 7" and "flow" not in ctx
    assert lookup_template_value("global.deaths", {}) == (True, 7)
    assert lookup_template_value("global.unknown", {}) == (True, "")
    from modules import connector_variables

    assert any(v["key"] == "global.deaths" for v in connector_variables.variables_for("webhook"))


def test_variable_limits(monkeypatch):
    monkeypatch.setattr(gv, "MAX_VARIABLES", 1)
    g = gv.get_global_variables()
    assert g.set("a", "x" * 5000) == "x" * gv.MAX_VALUE
    assert g.set("b", 1) is None and g.set("", 1) is None
    assert gv.clean_name("  Hello World ") == "hello_world"


def test_editor_marks_and_summaries():
    acts = [
        {"type": "logic_if", "config": {"then_count": 2, "else_count": 1}},
        {"type": "logic_random", "config": {"count": 1}},
        {"type": "send_chat_message", "config": {}},
        {"type": "send_chat_message", "config": {}},
        {"type": "send_chat_message", "config": {}},
        {"type": "logic_if", "enabled": False, "config": {"then_count": 5}},
    ]
    assert schemas.logic_marks(acts) == [(0, ""), (1, "then"), (2, "pick"), (1, "else"), (0, ""), (0, "")]
    cfg = schemas.apply_defaults(schemas.spec_for("logic_if"), {"left": "{amount}", "operator": "greater_than", "right": "5"})
    assert schemas.summarize("logic_if", cfg) == "If {amount} > 5 → next 1"
    kwargs = schemas.config_to_kwargs("logic_if", dict(cfg, then_count="3"))
    assert kwargs["then_count"] == 3 and kwargs["else_count"] == 0
    assert schemas.summarize("change_counter", {"variable": "deaths", "operation": "reset"}) == "global.deaths reset to 0"
    assert schemas.summarize("logic_random", {"count": 3, "weights": "2,1,1"}) == "One of the next 3 · chances 2,1,1"
    assert schemas.config_problems("set_variable", {"variable": ""}) == ["Name is empty."]


def test_manager_runs_waiting_connectors_beside_the_queue(monkeypatch):
    from modules import connector_manager as cm

    waiting = Connector(connector_id="w", name="w", trigger=create_trigger(TriggerType.WEBHOOK, "t", "t"),
                        actions=[action("wait_until", left="1", operator="equal", right="1")])
    plain = Connector(connector_id="p", name="p", trigger=create_trigger(TriggerType.WEBHOOK, "t", "t"),
                      actions=[action("set_variable", variable="v", value="1")])
    assert cm._waits(waiting) and not cm._waits(plain)
    waiting.actions[0].enabled = False
    assert not cm._waits(waiting)


def test_global_variables_survive_a_failed_read(monkeypatch):
    writes, updates, deletes = [], [], []
    state = {"ok": False}
    stored = {"deaths": 7, "keep": "me"}
    monkeypatch.setattr(database_manager, "get_data_checked",
                        lambda path: (dict(stored), True) if state["ok"] else ({}, False))
    monkeypatch.setattr(database_manager, "set_data", lambda path, value: writes.append(value) or True)
    monkeypatch.setattr(database_manager, "update_data", lambda path, value: updates.append(value) or True)
    monkeypatch.setattr(database_manager, "delete_data", lambda path: deletes.append(path) or True)
    # Only the explicit save_now() calls below may write.
    monkeypatch.setattr(gv, "SAVE_DELAY_S", 3600.0)
    g = gv.GlobalVariables()
    g.set("new", "x")
    g.delete("gone")  # unknown: nothing to delete yet
    g.save_now()
    # Unreadable: only the change is written, never the whole set.
    assert writes == [] and updates == [{"new": "x"}]
    state["ok"] = True
    g._retry_at = 0.0
    assert g.get("keep") == "me" and g.get("new") == "x" and g.get("deaths") == 7
    g.save_now()
    assert writes[-1] == {"deaths": 7, "keep": "me", "new": "x"}
    if g._timer is not None:
        g._timer.cancel()


def test_a_variable_that_keeps_changing_is_still_saved(monkeypatch, store):
    """A counter that changes more often than the save delay used to be written only once it was quiet."""
    monkeypatch.setattr(gv, "SAVE_DELAY_S", 0.08)
    monkeypatch.setattr(gv, "MAX_SAVE_WAIT_S", 0.3)
    g = gv.GlobalVariables()
    end = time.monotonic() + 1.0
    while time.monotonic() < end:
        g.change("hits", "add", 1)
        time.sleep(0.01)
        if gv.DB_PATH in store:
            break
    g._timer and g._timer.cancel()
    assert store.get(gv.DB_PATH, {}).get("hits", 0) > 1


def test_a_counter_changed_while_the_stored_value_is_unknown_keeps_counting_from_it(monkeypatch):
    state = {"ok": False}
    stored = {"deaths": 7, "wins": 3}
    monkeypatch.setattr(database_manager, "get_data_checked",
                        lambda path: (dict(stored), True) if state["ok"] else ({}, False))
    monkeypatch.setattr(database_manager, "set_data", lambda path, value: (stored.clear(), stored.update(value)) and True)
    monkeypatch.setattr(database_manager, "update_data", lambda path, value: stored.update(value) or True)
    monkeypatch.setattr(gv, "SAVE_DELAY_S", 3600.0)
    g = gv.GlobalVariables()
    g.change("deaths", "add", 2)
    g.change("deaths", "subtract", 1)
    g.change("wins", "reset")
    g.save_now()
    assert stored["deaths"] == 7
    state["ok"] = True
    g._retry_at = 0.0
    assert g.get("deaths") == 8 and g.get("wins") == 0
    g.save_now()
    assert stored == {"deaths": 8, "wins": 0}
    g._timer and g._timer.cancel()


@pytest.mark.parametrize("raw,expected", [
    ("12", 12), ("-3.5", -3.5), ("1e3", 1000), (" 42 ", 42), ("0", 0),
    ("007", None), ("1_000", None), ("nan", None), ("Infinity", None), ("998877665544332160", None), ("abc", None),
])
def test_global_number_only_when_nothing_changes(raw, expected):
    assert gv._number(raw) == expected


# ------------------------------------------------------------------ "Variable changed" trigger


def test_variable_changes_fire_with_chain_info_and_stop_deep_chains(monkeypatch):
    from modules import connector_core as core, connector_integration

    sent = []
    monkeypatch.setattr(connector_integration, "emit_event", lambda source, et, fields=None: sent.append(fields))
    monkeypatch.setattr(database_manager, "get_data_checked", lambda path: ({}, True))
    monkeypatch.setattr(database_manager, "set_data", lambda path, value: True)
    monkeypatch.setattr(gv, "SAVE_DELAY_S", 3600.0)
    g = gv.GlobalVariables()
    g.set("deaths", 1)
    assert sent[-1] == {"variable": "deaths", "value": 1, "old_value": "", "deleted": False}
    g.set("deaths", 1)  # same value: no event
    assert len(sent) == 1
    token = core._action_problem.set({"connector_id": "c1", "chain_depth": 0})
    try:
        g.change("deaths", "add", 2)
    finally:
        core._action_problem.reset(token)
    assert sent[-1] == {"variable": "deaths", "value": 3, "old_value": 1, "deleted": False,
                        "chain_depth": 1, "from_connector_id": "c1"}
    token = core._action_problem.set({"connector_id": "c3", "chain_depth": core.MAX_CHAIN_DEPTH - 1})
    try:
        g.set("deaths", 10)  # third connector in a chain: dropped
    finally:
        core._action_problem.reset(token)
    assert len(sent) == 2
    g.delete("deaths")
    assert sent[-1]["deleted"] is True and sent[-1]["old_value"] == 10


def test_connector_never_runs_from_its_own_change():
    trig = create_trigger(TriggerType.VARIABLE_CHANGED, "t", "n")
    conn = Connector(connector_id="c1", name="Loop", trigger=trig, actions=[])
    info = {}
    event = {"event_type": "variable_changed", "variable": "x", "from_connector_id": "c1", "chain_depth": 1}
    assert asyncio.run(conn.process_event(event, run_info=info)) is False
    assert info["reason"] == "loop"
