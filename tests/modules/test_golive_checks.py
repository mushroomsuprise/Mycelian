# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Tests for modules/golive_checks.py and OBS's answer to it."""

from __future__ import annotations

import asyncio
import sys
from concurrent.futures import Future
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pytest  # noqa: E402

from modules import alert_processor, alertutils, chatbot_lookups, connection_status_tracker as cst  # noqa: E402
from modules import golive_checks as gl, kick_service, obs_service as obs_mod, quick_actions, web_engine  # noqa: E402
from modules.obs_service import ObsServiceImpl  # noqa: E402


@pytest.fixture
def env(monkeypatch):
    e = SimpleNamespace(status={"twitch": "Connected", "obs": "Connected"}, configured={"twitch"}, kick="off",
                        title={"title": "Hi", "category": "Art"}, paused=False, muted=False, ops=[],
                        obs={"scene": "Live", "urls": ["http://localhost:5000/alerts"],
                             "mics": [{"name": "Mic", "muted": False}], "free_mb": 500 * 1024},
                        open={"alerts": {"open": 1}})
    monkeypatch.setattr(cst, "get_connection_status", lambda key: e.status.get(key, "Disconnected"))
    monkeypatch.setattr(cst, "service_configured", lambda key: key in e.configured)
    monkeypatch.setattr(kick_service, "get_kick_service",
                        lambda: SimpleNamespace(snapshot=lambda: {"status": e.kick, "detail": "Refused"}))

    e.studio, e.splits = (SimpleNamespace(status="off", status_detail="") for _ in range(2))
    monkeypatch.setattr(gl, "_local_programs", lambda: [("VTube Studio", e.studio), ("LiveSplit", e.splits)])

    def blocking(make, timeout):
        if e.title is None:
            raise chatbot_lookups.LookupFailure("not_connected", "Twitch is not connected")
        return e.title

    monkeypatch.setattr(chatbot_lookups, "run_blocking", blocking)

    def enqueue(op, args=None):
        e.ops.append((op, args))
        fut = Future()
        fut.set_result((True, None, e.obs) if op == "__go_live__" else (True, None, None))
        return fut

    refresh = Future()
    refresh.set_result((True, None, {}))
    monkeypatch.setattr(obs_mod, "obs_service", SimpleNamespace(
        is_connected=lambda: e.obs is not None, enqueue_obs_request=enqueue,
        enqueue_refresh_mycelian_browser_sources=lambda *a, **k: refresh))
    monkeypatch.setattr(web_engine, "web_engine_instance", SimpleNamespace(
        port=5000, overlay_source_routes=lambda: ["alerts", "Chat"], overlay_status=lambda: e.open))
    monkeypatch.setattr(quick_actions, "alerts_paused", lambda: e.paused)
    monkeypatch.setattr(quick_actions, "alerts_muted", lambda: e.muted)
    return e


def by_key(checks):
    return {c.key: c for c in checks}


def test_all_good(env):
    checks = gl.run_checks()
    assert {c.status for c in checks} == {gl.OK}
    assert set(by_key(checks)) == {"services", "title", "overlays", "mic", "disk", "alerts"}


def test_problems_come_first(env):
    env.status["twitch"] = "Token Expired"
    env.configured.add("discord")
    env.kick, env.paused = "error", True
    env.obs["mics"] = [{"name": "Mic", "muted": True}, {"name": "Aux", "muted": True}]
    env.obs["free_mb"] = 2048
    env.title = {"title": "Hi", "category": ""}
    env.obs["urls"].append("127.0.0.1:5000/chat")
    checks = gl.run_checks()
    found = by_key(checks)
    assert [c.status for c in checks] == sorted((c.status for c in checks), key=[gl.PROBLEM, gl.WARN, gl.OK].index)
    assert found["service:twitch"].status == gl.PROBLEM and found["service:twitch"].fix == "settings:Twitch"
    assert found["service:discord"].status == gl.WARN and found["service:kick"].text == "Refused"
    assert found["mic"].status == gl.PROBLEM and found["mic"].fix == "unmute:Mic"
    assert found["disk"].status == gl.WARN and found["alerts"].fix == "resume"
    assert "category" in found["title"].text and found["title"].fix == "settings:Stream Profiles"
    assert found["overlays"].fix == "refresh" and found["overlays"].text.endswith(": chat")


def test_obs_and_twitch_away(env):
    env.obs, env.title, env.status["obs"] = None, None, "Disconnected"
    found = by_key(gl.run_checks())
    assert "mic" not in found and "overlays" not in found
    assert found["service:obs"].status == gl.WARN and found["title"].text == "Twitch is not connected"


def test_one_broken_check_does_not_hide_the_rest(env, monkeypatch):
    monkeypatch.setattr(gl, "check_mic", lambda obs: 1 / 0)
    assert {"services", "alerts", "overlays"} <= set(by_key(gl.run_checks()))


def test_only_our_own_overlays_count(env):
    env.obs["urls"] = ["https://streamelements.com/overlay/x", "http://localhost:3000/alerts",
                       "http://localhost:5000/something-else", "http://localhost:bad/alerts", ""]
    assert gl.scene_routes(env.obs["urls"]) == []
    assert gl.check_overlays(env.obs)[0].status == gl.WARN
    assert gl.check_mic({"mics": []})[0].status == gl.WARN and gl.check_disk({"free_mb": None}) == []


def test_fixes(env, monkeypatch):
    ran = []
    monkeypatch.setattr(quick_actions, "run", lambda action: ran.append(action) or (True, ""))
    assert gl.apply_fix("unmute:Mic: left")  # a colon in the name stays
    assert env.ops[-1] == ("set_input_mute", {"input_name": "Mic: left", "muted": False})
    assert gl.apply_fix("refresh") and gl.apply_fix("resume")
    assert gl.apply_fix("unmute_alerts") and ran == ["resume_alerts"]  # already on: not toggled
    env.muted = True
    assert gl.apply_fix("unmute_alerts") and ran[-1] == "toggle_mute" and not gl.apply_fix("nope")


def test_test_alert_is_marked_as_a_test(monkeypatch):
    queued = []
    monkeypatch.setattr(alertutils, "fetch_follow_alert", lambda: alertutils.AlertObj(alert_type="follow"))
    monkeypatch.setattr(alert_processor, "enqueue_alert", queued.append)
    assert asyncio.run(gl.send_test_alert())
    assert queued[0].is_test is True and queued[0].username == "Mycelian test"


# ----- OBS --------------------------------------------------------------------------------


def test_obs_probe_walks_groups_and_nested_scenes():
    def item(name, kind="", **extra):
        return {"sourceName": name, "inputKind": kind, "sceneItemEnabled": True, **extra}

    scenes = {
        "Live": [item("Alerts", "browser_source"), item("Hidden", "browser_source", sceneItemEnabled=False),
                 item("Box", isGroup=True), item("Nested", sourceType="OBS_SOURCE_TYPE_SCENE"),
                 item("Game", "game_capture")],
        "Box": [item("Chat", "browser_source")],
        "Nested": [item("Live", sourceType="OBS_SOURCE_TYPE_SCENE"), item("Alerts", "browser_source"),
                   item("Goal", "browser_source_v2")],
    }

    def send(request, args=None, raw=False):
        if request in ("GetSceneItemList", "GetGroupSceneItemList"):
            assert (request == "GetGroupSceneItemList") == (args["sceneName"] == "Box")
            return {"sceneItems": scenes[args["sceneName"]]}
        if request == "GetInputSettings":
            return {"inputSettings": {"url": f"http://localhost:5000/{args['inputName']}"}}
        if request == "GetInputList":
            return {"inputs": [{"inputName": "Mic", "unversionedInputKind": "coreaudio_input_capture"},
                               {"inputName": "Aux", "inputKind": "pulse_input_capture"},
                               {"inputName": "Broken", "inputKind": "wasapi_input_capture"},
                               {"inputName": "Alerts", "inputKind": "browser_source"}]}
        if request == "GetInputMute":
            if args["inputName"] == "Broken":
                raise RuntimeError("no such input")
            return {"inputMuted": args["inputName"] == "Mic"}
        return {"GetStreamStatus": {"outputActive": True}, "GetStats": {"availableDiskSpace": 1024.0}}[request]

    svc = ObsServiceImpl()
    svc._req_client = SimpleNamespace(send=send)
    svc._current_program_scene_name_locked = lambda: "Live"
    out = svc._go_live_locked()
    assert [u.rsplit("/", 1)[1] for u in out["urls"]] == ["Alerts", "Chat", "Goal"]
    assert out["mics"] == [{"name": "Mic", "muted": True}, {"name": "Aux", "muted": False}]
    assert out["streaming"] is True and out["free_mb"] == 1024.0


def test_obs_probe_through_the_worker_loop():
    svc = ObsServiceImpl()
    svc._req_client = object()
    svc._go_live_locked = lambda: {"scene": "Live"}
    good = svc.enqueue_obs_request("__go_live__")
    svc._req_queue.put_nowait((None, "__shutdown__", {}))
    svc._disconnect_clients = lambda: None
    svc._run_loop_iteration()
    assert good.result(0) == (True, None, {"scene": "Live"})


def test_programs_on_this_computer(env):
    assert not any("VTube" in c.text + c.title or "LiveSplit" in c.text + c.title for c in gl.check_services())
    env.studio.status, env.splits.status, env.splits.status_detail = "connected", "connecting", "Start the TCP server in LiveSplit"
    found = {c.key: c for c in gl.check_services()}
    assert "VTube Studio" in found["services"].text
    splits = found["service:LiveSplit"]
    assert (splits.status, splits.text, splits.fix) == (gl.WARN, "Start the TCP server in LiveSplit", "settings:LiveSplit")
