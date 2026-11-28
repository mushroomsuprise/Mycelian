# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Connector logic actions (If, Pick at random, Wait until, Set a variable, Change a counter),
global variables, the executor's skip/stop flow and the editor's block marks."""

from __future__ import annotations

import asyncio
import random
import sys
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
    monkeypatch.setattr(database_manager, "get_data_checked", lambda path: (data.get(path), path in data))
    fresh = gv.GlobalVariables()
    monkeypatch.setattr(gv, "_instance", fresh)
    monkeypatch.setattr(gv, "SAVE_DELAY_S", 0.0)
    return data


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
    monkeypatch.setattr(ca.LogicRandomAction, "pick", lambda self, rng=None: 1)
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
