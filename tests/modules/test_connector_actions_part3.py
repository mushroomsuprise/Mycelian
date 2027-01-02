# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""connector_actions: greeting actions, game hook, OBS control, kwarg migration and the factory."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import asyncio
import concurrent.futures
import types
from types import SimpleNamespace

import pytest

import modules
from modules import connector_actions as ca, connector_core as core
from modules.connector_core import ActionType

TRIGGER = {"trigger_id": "t1", "triggered_at": 123.0}


def run(coro):
    return asyncio.run(coro)


def fake_module(monkeypatch, name, **attrs):
    mod = types.ModuleType(f"modules.{name}")
    for k, v in attrs.items():
        setattr(mod, k, v)
    monkeypatch.setitem(sys.modules, f"modules.{name}", mod)
    monkeypatch.setattr(modules, name, mod, raising=False)
    return mod


@pytest.fixture
def slot():
    data = {"connector_id": "cid", "connector_name": "Conn"}
    token = core._action_problem.set(data)
    yield data
    core._action_problem.reset(token)


class FakeGreetings:
    def __init__(self):
        self.calls = []
        self.add_result = (True, "", "gid")
        self.update_result = True
        self.process_result = None
        self.default = "Welcome {username}!"
        self.default_enabled = True

    def add_greeting(self, **kw):
        self.calls.append(("add", kw))
        return self.add_result

    def update_greeting(self, **kw):
        self.calls.append(("update", kw))
        return self.update_result

    def process_greeting(self, **kw):
        self.calls.append(("process", kw))
        return self.process_result

    def get_default_greeting(self):
        return self.default

    @property
    def default_greeting_enabled(self):
        return self.default_enabled

    custom_greeting_enabled = True
    custom = None  # SimpleNamespace(greeting_text=..., enabled=..., greeting_id=...) or None

    def get_greeting_by_user_id(self, user_id):
        return self.custom

    def render_greeting(self, text, user_id, username, user_login=""):
        return text.replace("{username}", username)


@pytest.fixture
def greet(monkeypatch):
    mgr = FakeGreetings()
    fake_module(monkeypatch, "chatbot_manager", get_manager=lambda: mgr)
    sent = []
    state = {"ok": True}
    fake_module(monkeypatch, "chatbot",
                send_chatbot_response_now=lambda m, t: sent.append((m, t)) or state["ok"])
    return SimpleNamespace(mgr=mgr, sent=sent, state=state)


# --------------------------------------------------------------------------- add greeting


def test_add_greeting_success(greet):
    a = ca.create_action(ActionType.ADD_GREETING, "a", "n", user_id="{user_id}", username="{username}",
                         greeting_text="Hi {username}", greeting_enabled=0)
    assert a.greeting_enabled is False
    assert run(a.execute(TRIGGER, {"user_id": "42", "username": "Bob"}))
    assert greet.mgr.calls == [("add", {"user_id": "42", "username": "Bob", "greeting_text": "Hi Bob",
                                        "enabled": False})]


def test_add_greeting_already_exists_is_skipped(greet, slot):
    greet.mgr.add_result = (False, "User already has a greeting", None)
    a = ca.create_action(ActionType.ADD_GREETING, "a", "n", user_id="1", username="u", greeting_text="t")
    assert not run(a.execute(TRIGGER, {}))
    assert slot.get("skipped") is True and "reason" not in slot


def test_add_greeting_other_failure_reports(greet, slot):
    greet.mgr.add_result = (False, "Greeting text too long.", None)
    a = ca.create_action(ActionType.ADD_GREETING, "a", "n", user_id="1", username="u", greeting_text="t")
    assert not run(a.execute(TRIGGER, {}))
    assert slot["reason"] == "greeting text too long"
    greet.mgr.add_result = (False, None, None)
    assert not run(a.execute(TRIGGER, {}))
    assert slot["reason"] == "the greeting couldn't be added"


def test_add_greeting_error_and_validate(monkeypatch):
    def boom():
        raise RuntimeError("x")

    fake_module(monkeypatch, "chatbot_manager", get_manager=boom)
    a = ca.create_action(ActionType.ADD_GREETING, "a", "n")
    assert not run(a.execute(TRIGGER, {}))
    assert not a.validate_parameters()
    a.user_id = "1"
    assert not a.validate_parameters()
    a.username = "u"
    assert not a.validate_parameters()
    a.greeting_text = "t"
    assert a.validate_parameters()


# --------------------------------------------------------------------------- update greeting


def test_update_greeting_paths(greet):
    a = ca.create_action(ActionType.UPDATE_GREETING, "a", "n", greeting_id="g1", greeting_enabled=1)
    assert a.greeting_enabled is True
    assert run(a.execute(TRIGGER, {}))
    assert greet.mgr.calls[-1] == ("update", {"greeting_id": "g1", "greeting_text": None, "enabled": True})
    greet.mgr.update_result = False
    assert not run(a.execute(TRIGGER, {}))


def test_update_greeting_error_and_validate(monkeypatch):
    def boom():
        raise RuntimeError("x")

    fake_module(monkeypatch, "chatbot_manager", get_manager=boom)
    a = ca.create_action(ActionType.UPDATE_GREETING, "a", "n")
    assert not run(a.execute(TRIGGER, {}))
    assert not a.validate_parameters()
    a.greeting_id = "g"
    assert not a.validate_parameters()
    a.greeting_enabled = False
    assert a.validate_parameters()
    a.greeting_enabled = None
    a.greeting_text = "t"
    assert a.validate_parameters()


# --------------------------------------------------------------------------- send greeting


def _send(**kw):
    kw.setdefault("user_id", "{user_id}")
    kw.setdefault("username", "{username}")
    return ca.create_action(ActionType.SEND_GREETING, "a", "n", **kw)


EVENT = {"user_id": "7", "username": "Bob"}


def test_send_greeting_processed_message(greet):
    greet.mgr.process_result = "Hello Bob"
    assert run(_send().execute(TRIGGER, EVENT))
    assert greet.mgr.calls[-1] == ("process", {"user_id": "7", "username": "Bob", "current_time": 123.0})
    assert greet.sent == [("Hello Bob", ["twitch"])]
    greet.state["ok"] = False
    assert not run(_send().execute(TRIGGER, EVENT))


def test_send_greeting_force_default(greet):
    assert run(_send().execute(TRIGGER, EVENT))
    assert greet.sent == [("Welcome Bob!", ["twitch"])]
    greet.state["ok"] = False
    assert not run(_send().execute(TRIGGER, EVENT))


def test_send_greeting_force_resends_custom_greeting(greet):
    greet.mgr.custom = SimpleNamespace(greeting_text="Yo {username}", enabled=True, greeting_id="g1")
    assert run(_send().execute(TRIGGER, EVENT))
    assert greet.sent == [("Yo Bob", ["twitch"])]


def test_send_greeting_replies_on_event_platform(greet):
    greet.mgr.process_result = "Hello Bob"
    assert run(_send().execute(TRIGGER, dict(EVENT, platform="kick")))
    assert greet.sent == [("Hello Bob", ["kick"])]


def test_add_greeting_exposes_greeting_id(greet):
    trigger = dict(TRIGGER, action_results={}, action_index=1)
    a = ca.create_action(ActionType.ADD_GREETING, "a", "n", user_id="{user_id}", username="{username}",
                         greeting_text="Hi")
    assert run(a.execute(trigger, {"user_id": "42", "username": "Bob"}))
    assert trigger["action_results"]["1"] == {"greeting_id": "gid"}


def test_add_greeting_without_viewer_reports(greet, slot):
    a = ca.create_action(ActionType.ADD_GREETING, "a", "n", user_id="{user_id}", username="{username}",
                         greeting_text="Hi")
    assert not run(a.execute(TRIGGER, {}))
    assert slot["reason"] == "this event has no viewer name or ID"


@pytest.mark.parametrize("default,enabled,force", [("", True, True), ("Hi", False, True), ("Hi", True, False)])
def test_send_greeting_nothing_to_send(greet, default, enabled, force):
    greet.mgr.default, greet.mgr.default_enabled = default, enabled
    assert run(_send(force_send=force).execute(TRIGGER, EVENT))
    assert greet.sent == []


def test_send_greeting_error_and_validate(monkeypatch):
    def boom():
        raise RuntimeError("x")

    fake_module(monkeypatch, "chatbot_manager", get_manager=boom)
    a = ca.create_action(ActionType.SEND_GREETING, "a", "n")
    assert not run(a.execute(TRIGGER, {}))
    assert not a.validate_parameters()
    a.user_id = "1"
    assert not a.validate_parameters()
    a.username = "u"
    assert a.validate_parameters()


# --------------------------------------------------------------------------- game hook


def _done(value):
    f = concurrent.futures.Future()
    f.set_result(value)
    return f


class FakeHooks:
    def __init__(self, ready=True, result=(True, "", {"x": 1})):
        self.ready = ready
        self.result = result
        self.calls = []

    def is_game_hook_ready(self, game_id):
        return self.ready

    def enqueue_game_hook_write(self, game_id, op, args):
        self.calls.append((game_id, op, args))
        if isinstance(self.result, Exception):
            raise self.result
        return _done(self.result)


def _hook(monkeypatch, **kw):
    svc = FakeHooks(**kw)
    fake_module(monkeypatch, "game_hooks_service", game_hooks_service=svc)
    return svc


def test_game_hook_not_ready_is_skipped(monkeypatch, slot):
    svc = _hook(monkeypatch, ready=False)
    a = ca.create_action(ActionType.GAME_HOOK, "g", "n", operation="add_gil")
    assert a.game_id == "ff7"
    assert not run(a.execute(TRIGGER, {}))
    assert slot["skipped"] is True and svc.calls == []


def test_game_hook_success_records_outputs(monkeypatch):
    svc = _hook(monkeypatch, result=(True, "", {"gil": 100}))
    a = ca.create_action(ActionType.GAME_HOOK, "g", "n", operation="add_gil",
                         hook_arguments={"amount": "{amount}", "n": 5})
    trig = dict(TRIGGER, action_results={}, action_index=2)
    assert run(a.execute(trig, {"amount": 50}))
    assert svc.calls == [("ff7", "add_gil", {"amount": "50", "n": 5})]
    assert trig["action_results"] == {"2": {"gil": 100}}


def test_game_hook_two_tuple_and_no_results(monkeypatch):
    _hook(monkeypatch, result=(True, ""))
    trig = dict(TRIGGER, action_results={}, action_index=0)
    assert run(ca.create_action(ActionType.GAME_HOOK, "g", "n", operation="o").execute(trig, {}))
    assert trig["action_results"] == {}


def test_game_hook_failure_reports(monkeypatch, slot):
    _hook(monkeypatch, result=(False, "not attached ✓", None))
    a = ca.create_action(ActionType.GAME_HOOK, "g", "n", operation="op")
    assert not run(a.execute(TRIGGER, {}))
    assert slot["reason"] == "the game didn't accept the change" and "not attached" in slot["details"]


def test_game_hook_invalid_result(monkeypatch, slot):
    _hook(monkeypatch, result="garbage")
    assert not run(ca.create_action(ActionType.GAME_HOOK, "g", "n", operation="op").execute(TRIGGER, {}))
    assert "invalid game hook result" in slot["details"]


def test_game_hook_timeout(monkeypatch, slot):
    _hook(monkeypatch)

    async def timeout(aw, timeout):
        aw.cancel() if hasattr(aw, "cancel") else None
        raise asyncio.TimeoutError

    monkeypatch.setattr(ca.asyncio, "wait_for", timeout)
    assert not run(ca.create_action(ActionType.GAME_HOOK, "g", "n", operation="op").execute(TRIGGER, {}))
    assert slot["reason"] == "the game didn't respond in time"


def test_game_hook_exception(monkeypatch):
    _hook(monkeypatch, result=RuntimeError("x"))
    assert not run(ca.create_action(ActionType.GAME_HOOK, "g", "n", operation="op").execute(TRIGGER, {}))


# --------------------------------------------------------------------------- OBS control


class FakeObs:
    def __init__(self, result=(True, "")):
        self.result = result
        self.calls = []

    def enqueue_obs_request(self, op, args):
        self.calls.append((op, args))
        if isinstance(self.result, Exception):
            raise self.result
        return _done(self.result)


def _obs(monkeypatch, **kw):
    svc = FakeObs(**kw)
    fake_module(monkeypatch, "obs_service", obs_service=svc)
    return svc


def test_obs_control_validate():
    a = ca.create_action(ActionType.OBS_CONTROL, "o", "n")
    assert not a.validate_parameters()
    a.operation = "  "
    assert not a.validate_parameters()
    a.operation = "set_scene"
    assert a.validate_parameters()


def test_obs_control_success(monkeypatch):
    svc = _obs(monkeypatch)
    a = ca.create_action(ActionType.OBS_CONTROL, "o", "n", operation="set_scene",
                         obs_arguments={"scene": "{scene}", "flag": True})
    assert run(a.execute(TRIGGER, {"scene": "Main"}))
    assert svc.calls == [("set_scene", {"scene": "Main", "flag": True})]


@pytest.mark.parametrize("result,detail", [((False, "no scene"), "no scene"), ((False,), "unknown error"),
                                            ("bad", "unknown error"), ((), "unknown error")])
def test_obs_control_failure_reports(monkeypatch, slot, result, detail):
    _obs(monkeypatch, result=result)
    assert not run(ca.create_action(ActionType.OBS_CONTROL, "o", "n", operation="op").execute(TRIGGER, {}))
    assert slot["reason"] == "OBS didn't accept the request" and detail in slot["details"]


def test_obs_control_timeout_and_error(monkeypatch, slot):
    _obs(monkeypatch)

    async def timeout(aw, timeout):
        raise asyncio.TimeoutError

    monkeypatch.setattr(ca.asyncio, "wait_for", timeout)
    assert not run(ca.create_action(ActionType.OBS_CONTROL, "o", "n", operation="op").execute(TRIGGER, {}))
    assert slot["reason"] == "OBS didn't respond in time"
    monkeypatch.undo()
    _obs(monkeypatch, result=RuntimeError("x"))
    assert not run(ca.create_action(ActionType.OBS_CONTROL, "o", "n", operation="op").execute(TRIGGER, {}))


# --------------------------------------------------------------------------- migrate_action_kwargs / create_action


def test_migrate_greeting_enabled():
    m = ca.migrate_action_kwargs
    assert m(ActionType.ADD_GREETING, {"enabled": None}) == {"greeting_enabled": True, "enabled": True}
    assert m(ActionType.ADD_GREETING, {"enabled": 0}) == {"greeting_enabled": False, "enabled": True}
    assert m(ActionType.UPDATE_GREETING, {"enabled": None}) == {"greeting_enabled": None, "enabled": True}
    assert m(ActionType.UPDATE_GREETING, {"enabled": 1}) == {"greeting_enabled": True, "enabled": True}
    both = {"enabled": False, "greeting_enabled": True}
    assert m(ActionType.ADD_GREETING, both) == both
    assert m(ActionType.ADD_GREETING, {}) == {}


def test_migrate_execute_command_timeout():
    m = ca.migrate_action_kwargs
    assert m(ActionType.EXECUTE_COMMAND, {"timeout": 5}) == {"timeout_seconds": 5}
    assert m(ActionType.EXECUTE_COMMAND, {"timeout": 5, "timeout_seconds": 9}) == {"timeout": 5, "timeout_seconds": 9}


def test_migrate_trigger_alert():
    m = ca.migrate_action_kwargs
    out = m(ActionType.TRIGGER_ALERT, {"alert_type": "tips", "alert_data": '{"amount": "1"}',
                                       "amount": "9", "username": "u", "currency": "EUR"})
    assert out == {"alert_type": "donation", "alert_data": {"amount": "1", "username": "u", "currency": "EUR"}}
    assert m(ActionType.TRIGGER_ALERT, {"alert_type": "custom"})["alert_type"] == "custom"
    assert m(ActionType.TRIGGER_ALERT, {"alert_data": ""}) == {"alert_data": {}}
    assert m(ActionType.TRIGGER_ALERT, {"alert_data": "{bad"}) == {"alert_data": {}}
    assert m(ActionType.TRIGGER_ALERT, {"alert_data": [1]}) == {"alert_data": {}}
    src = {"alert_data": {"a": 1}, "reward_id": "r"}
    out = m(ActionType.TRIGGER_ALERT, src)
    assert out["alert_data"] == {"a": 1, "reward_id": "r"} and src["alert_data"] == {"a": 1}


def test_migrate_other_type_copies():
    src = {"x": 1}
    out = ca.migrate_action_kwargs(ActionType.API_CALL, src)
    assert out == src and out is not src


def test_create_action_every_type():
    for at in ActionType:
        try:
            action = ca.create_action(at, "id", "name", junk=1)
        except ValueError:
            continue
        assert action.action_type == at and action.action_id == "id" and action.name == "name"
        assert not hasattr(action, "junk")


def test_create_action_unknown_type():
    with pytest.raises(ValueError):
        ca.create_action("nope", "a", "n")


# --------------------------------------------------------------------------- new actions (Phase 5)


def make(kind, **kw):
    return ca.create_action(ActionType(kind), kind, kind, **kw)


def exec_action(action, event=None, trigger=None):
    results = {}
    data = {"action_index": 1, "action_results": results, "connector_id": "here", "connector_name": "Here",
            **(trigger or {})}
    ok = run(action.execute(data, dict(event or {"username": "Ann", "user_id": "77"})))
    return ok, results.get("1", {})


def test_delete_variable(monkeypatch, slot):
    from modules import global_variables as gv

    store = {"deaths": 3}

    class Store:
        def delete(self, name):
            return store.pop(name, None) is not None

    monkeypatch.setattr(gv, "get_global_variables", lambda: Store())
    ok, out = exec_action(make("delete_variable", variable="global.deaths"))
    assert ok and out == {"name": "deaths", "deleted": "yes"} and store == {}
    ok, out = exec_action(make("delete_variable", variable="deaths"))
    assert ok and out["deleted"] == "no"
    assert exec_action(make("delete_variable", variable="  "))[0] is False
    assert slot["reason"] == "the variable has no name"


class FakeManager:
    def __init__(self, connectors):
        self.connectors = connectors
        self.runs = []
        self.enabled_calls = []
        self.enable_result = True

    def get_all_connectors(self):
        return dict(self.connectors)

    def _run_detached(self, connector, event):
        self.runs.append((connector.connector_id, event, core.current_chained_run()))

    def set_connector_enabled(self, cid, enabled):
        self.enabled_calls.append((cid, enabled))
        return self.enable_result


@pytest.fixture
def manager(monkeypatch):
    from modules import connector_manager as cm

    mgr = FakeManager({
        "here": SimpleNamespace(connector_id="here", name="Here", enabled=True),
        "b": SimpleNamespace(connector_id="b", name="Shout out", enabled=True),
        "off": SimpleNamespace(connector_id="off", name="Sleepy", enabled=False),
    })
    monkeypatch.setattr(cm, "get_manager", lambda: mgr)
    return mgr


def test_run_connector_passes_event_and_chain(manager, slot):
    ok, out = exec_action(make("run_connector", connector="b", check_conditions=True))
    assert ok and out == {"connector_name": "Shout out"}
    cid, event, chain = manager.runs[0]
    assert cid == "b" and event["username"] == "Ann" and event["chained_from"] == "Here"
    assert chain == core.ChainedRun(depth=1, check_conditions=True, from_connector_id="here")
    assert core.current_chained_run() is None  # only the started run carries it
    # By exact name (any case) too.
    assert exec_action(make("run_connector", connector="shout OUT"))[0]


def test_run_connector_refusals(manager, slot):
    assert exec_action(make("run_connector", connector="here"))[0] is False
    assert slot["reason"] == "a connector can't run itself"
    assert exec_action(make("run_connector", connector="gone"))[0] is False
    assert "doesn't exist" in slot["reason"]
    assert exec_action(make("run_connector", connector=""))[0] is False
    assert exec_action(make("run_connector", connector="off"))[0] is False
    assert slot["reason"] == "“Sleepy” is switched off"
    assert exec_action(make("run_connector", connector="off", even_if_off=True))[0] is True
    token = core.set_chained_run(core.ChainedRun(depth=core.MAX_CHAIN_DEPTH))
    try:
        assert exec_action(make("run_connector", connector="b"))[0] is False
        assert "in a row" in slot["reason"]
    finally:
        core.reset_chained_run(token)
    assert len(manager.runs) == 1


def test_connector_options_marks_off_and_duplicates(manager):
    manager.connectors["dup"] = SimpleNamespace(connector_id="dupe12345", name="Here", enabled=True)
    opts = ca.connector_options()
    assert opts["off"] == "Sleepy (off)" and opts["dup"].startswith("Here (") and opts["b"] == "Shout out"


def test_set_connector_enabled(manager, slot):
    ok, out = exec_action(make("set_connector_enabled", connector="off", state="on"))
    assert ok and manager.enabled_calls[-1] == ("off", True) and out["enabled"] == "yes"
    assert exec_action(make("set_connector_enabled", connector="b", state="toggle"))[0]
    assert manager.enabled_calls[-1] == ("b", False)
    manager.enable_result = False
    assert exec_action(make("set_connector_enabled", connector="b", state="off"))[0] is False
    assert slot["reason"] == "couldn't turn “Shout out” off"
    assert exec_action(make("set_connector_enabled", connector="nope"))[0] is False


def test_alert_control(monkeypatch, slot):
    from modules import quick_actions as qa

    calls = []
    monkeypatch.setattr(qa, "run", lambda aid: (calls.append(aid), (aid != "skip_alert", "No alert is playing"))[1])
    monkeypatch.setattr(qa, "_set_muted", lambda v: (calls.append(("mute", v)), (True, "ok"))[1])
    monkeypatch.setattr(qa, "alerts_paused", lambda: True)
    monkeypatch.setattr(qa, "alerts_muted", lambda: False)
    ok, out = exec_action(make("alert_control", operation="pause"))
    assert ok and calls[-1] == "pause_alerts" and out["paused"] == "yes"
    assert exec_action(make("alert_control", operation="toggle_mute"))[0] and calls[-1] == ("mute", True)
    assert exec_action(make("alert_control", operation="unmute"))[0] and calls[-1] == ("mute", False)
    # Nothing playing to skip: skipped quietly, not reported.
    assert exec_action(make("alert_control", operation="skip"))[0] is False and slot.get("skipped") is True
    assert exec_action(make("alert_control", operation="explode"))[0] is False


def test_clear_banner(monkeypatch, slot):
    from modules import chat_banner

    sent = []
    monkeypatch.setattr(chat_banner, "emit_chat_banner", lambda **kw: (sent.append(kw), True)[1])
    assert exec_action(make("clear_banner"))[0] and sent[0]["action"] == "clear"
    monkeypatch.setattr(chat_banner, "emit_chat_banner", lambda **kw: False)
    assert exec_action(make("clear_banner"))[0] is False and "couldn't be cleared" in slot["reason"]


def test_scene_box(monkeypatch, slot):
    from modules import web_engine
    from modules.spore_studio import scene_live

    calls = []
    engine = types.SimpleNamespace(safe_emit=lambda *a, **k: True)
    monkeypatch.setattr(web_engine, "web_engine_instance", engine)
    monkeypatch.setattr(scene_live, "set_box", lambda *a: calls.append(a) or True)
    action = make("scene_box", scene="main", box="cam", operation="hide")
    assert exec_action(action)[0] and calls == [("main", "cam", "hide", engine.safe_emit)]

    def gone(*_a):
        raise scene_live.SceneBoxError("The scene “main” wasn't found.")

    monkeypatch.setattr(scene_live, "set_box", gone)
    assert exec_action(action)[0] is False and "wasn't found" in slot["reason"]
    monkeypatch.setattr(web_engine, "web_engine_instance", None)
    assert exec_action(action)[0] is False and "couldn't be changed" in slot["reason"]


class FakeGiveaway:
    def __init__(self):
        self.calls = []
        self.keyword = ""

    def set_config_field(self, key, value):
        self.calls.append(("set", key, value))
        self.keyword = value

    def start_giveaway(self):
        self.calls.append("start")
        return (True, "") if self.keyword else (False, "Set an entry keyword before starting.")

    def get_status(self):
        return {"keyword": self.keyword}

    def stop_accepting(self):
        self.calls.append("stop")

    def draw_winners(self):
        return (True, "", ["Ann", "Bo"]) if self.keyword else (False, "Pool is empty.", [])

    def announce_last_draw(self):
        return False, "No winners to announce yet."

    def clear_giveaway(self):
        self.calls.append("clear")

    def get_pool_size(self):
        return 4


def test_giveaway_control(monkeypatch, slot):
    gm = FakeGiveaway()
    fake_module(monkeypatch, "giveaway_manager", get_giveaway_manager=lambda: gm)
    assert exec_action(make("giveaway_control", operation="start"))[0] is False
    assert "keyword" in slot["hint"]
    ok, out = exec_action(make("giveaway_control", operation="start", keyword="!{username} extra"))
    assert ok and gm.calls[-2] == ("set", "keyword", "!Ann") and out["keyword"] == "!Ann"
    ok, out = exec_action(make("giveaway_control", operation="draw"))
    assert ok and out["winner"] == "Ann" and out["winners"] == "Ann, Bo"
    assert exec_action(make("giveaway_control", operation="announce"))[0] is False
    assert exec_action(make("giveaway_control", operation="stop_entries"))[0] and "stop" in gm.calls
    assert exec_action(make("giveaway_control", operation="clear"))[0] and gm.calls[-1] == "clear"
    gm.keyword = ""
    assert exec_action(make("giveaway_control", operation="draw"))[0] is False
    assert slot["reason"].startswith("no winner was drawn")


class FakeQueue:
    def __init__(self):
        self.calls = []
        self.picked = ["Ann"]
        self.join_result = (True, "joined")

    def control(self, op, value=None):
        self.calls.append(op)
        if op in ("next", "random"):
            return {"ok": bool(self.picked), "picked": self.picked}
        return {"ok": True}

    def join(self, key, name, note=""):
        self.calls.append(("join", key, name, note))
        return self.join_result

    def position_of(self, key):
        return 3

    def remove_name(self, name):
        return name == "Ann"


def test_viewer_queue_control(monkeypatch, slot):
    vq = FakeQueue()
    fake_module(monkeypatch, "viewer_queue", get_viewer_queue=lambda: vq)
    ok, out = exec_action(make("viewer_queue_control", operation="next"))
    assert ok and out["viewer"] == "Ann"
    vq.picked = []
    assert exec_action(make("viewer_queue_control", operation="random"))[0] is False
    assert slot["reason"] == "the viewer queue is empty"
    ok, out = exec_action(make("viewer_queue_control", operation="add", note="gt"))
    assert ok and vq.calls[-1] == ("join", "77", "Ann", "gt") and out["position"] == "3"
    vq.join_result = (False, "full")
    assert exec_action(make("viewer_queue_control", operation="add"))[0] is False
    assert slot["reason"] == "the queue is full"
    assert exec_action(make("viewer_queue_control", operation="remove"))[0]
    assert exec_action(make("viewer_queue_control", operation="remove", user="Zed"))[0] is False
    assert exec_action(make("viewer_queue_control", operation="open"))[0] and vq.calls[-1] == "open"


class FakeQa:
    def __init__(self):
        self.calls = []
        self.waiting = {"text": "Why?", "username": "Bo"}

    def submit(self, name, uid, text):
        self.calls.append(("submit", name, uid, text))
        return text != "spam", "queued"

    def next(self):
        return self.waiting

    def approve_next(self):
        return False

    def control(self, op):
        self.calls.append(op)
        return {"ok": True}


def test_qa_control(monkeypatch, slot):
    q = FakeQa()
    fake_module(monkeypatch, "qa_queue", get_qa_queue=lambda: q)
    ok, out = exec_action(make("qa_control", operation="ask", question="{message}"),
                          {"username": "Ann", "user_id": "77", "message": "How old?"})
    assert ok and q.calls[-1] == ("submit", "Ann", "77", "How old?") and out["asker"] == "Ann"
    assert exec_action(make("qa_control", operation="ask", question="spam"))[0] is False
    ok, out = exec_action(make("qa_control", operation="next"))
    assert ok and out == {"question": "Why?", "asker": "Bo"}
    q.waiting = None
    assert exec_action(make("qa_control", operation="next"))[0] is False
    assert exec_action(make("qa_control", operation="approve_next"))[0] is False
    assert exec_action(make("qa_control", operation="hide"))[0] and q.calls[-1] == "hide"


class FakeGames:
    def __init__(self):
        self.active = False
        self.calls = []

    def start(self, game):
        self.calls.append(game)
        return (game != "plinko", "busy")

    def control(self, op):
        self.calls.append(op)
        return {"ok": True}


def test_minigame_control(monkeypatch, slot):
    games = FakeGames()
    fake_module(monkeypatch, "minigames", GAMES=("trivia", "marble_race", "bar_race", "plinko"),
                get_minigames=lambda: games)
    ok, out = exec_action(make("minigame_control", operation="start", game="trivia"))
    assert ok and out["game"] == "trivia"
    assert exec_action(make("minigame_control", operation="start", game="plinko"))[0] is False
    assert exec_action(make("minigame_control", operation="start", game="chess"))[0] is False
    # Nothing running: stop/skip have nothing to do (skipped, not a failure).
    assert exec_action(make("minigame_control", operation="stop"))[0] is False and slot.get("skipped")
    games.active = True
    assert exec_action(make("minigame_control", operation="skip"))[0] and games.calls[-1] == "skip"


class FakeSongs:
    def __init__(self):
        self.items = []

    def request(self, name, uid, query):
        if query == "bad":
            return False, "that song can't be requested."
        self.items.append({"username": name, "title": "Song", "artist": "Band", "url": "u"})
        return True, "added"

    def skip(self):
        return False, "Spotify isn't set up."

    def clear(self):
        return 2


def test_song_request_control(monkeypatch, slot):
    songs = FakeSongs()
    fake_module(monkeypatch, "song_requests", get_song_requests=lambda: songs)
    ok, out = exec_action(make("song_request_control", operation="add", song="band - song"))
    assert ok and out["title"] == "Song" and out["artist"] == "Band"
    assert exec_action(make("song_request_control", operation="add", song="bad"))[0] is False
    assert slot["hint"] == "that song can't be requested."
    assert exec_action(make("song_request_control", operation="skip"))[0] is False
    ok, out = exec_action(make("song_request_control", operation="clear_queue"))
    assert ok and out["removed"] == "2"
