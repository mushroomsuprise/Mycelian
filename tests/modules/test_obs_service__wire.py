# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""modules/obs_service.py against a stand-in OBS, through the real obsws-python clients."""

from __future__ import annotations

import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
for folder in (ROOT, Path(__file__).resolve().parent):
    if str(folder) not in sys.path:
        sys.path.insert(0, str(folder))

from types import SimpleNamespace  # noqa: E402
from typing import Any, Dict, List  # noqa: E402

import pytest  # noqa: E402

from _obs_wire import ObsServer  # noqa: E402
from _twitch_wire import wait_until  # noqa: E402
from modules import connector_integration, dataobjects, notification_engine, obs_browser_docks  # noqa: E402
from modules import obs_service as obs  # noqa: E402

CAM = {"scene_name": "Gameplay", "source_name": "Webcam"}


class Link:
    def __init__(self, server: ObsServer, monkeypatch) -> None:
        self.server = server
        self.events: List[Dict[str, Any]] = []
        self.notes: List[Dict[str, Any]] = []
        self.settings = SimpleNamespace(enabled=True, host="127.0.0.1", port=server.port, password=server.password)
        monkeypatch.setattr(obs_browser_docks, "schedule_dock_boot_migrate_if_obs_exits", lambda: None)
        monkeypatch.setattr(dataobjects, "state_manager", SimpleNamespace(get_obs_data=lambda: self.settings))
        monkeypatch.setattr(notification_engine, "notify", lambda message, **kw: self.notes.append({"message": message, **kw}))
        monkeypatch.setattr(connector_integration, "publish_connector_event", lambda source, event: self.events.append(event))
        monkeypatch.setattr(obs.ObsServiceImpl, "_obs_just_started", lambda self: False)
        self.service = obs.ObsServiceImpl()
        self.service.set_connector_loop(SimpleNamespace(is_running=lambda: True))

    def connect(self) -> "Link":
        self.service.start()
        wait_until(lambda: self.service._ev_client is not None and self.server.listening, what="the OBS connection")
        ok, why = self.service.refresh_snapshot_blocking()
        assert ok, why
        self.server.requests.clear()
        self.server.refused.clear()
        return self

    def run(self, op: str, **args: Any) -> tuple:
        """Run a connector action; returns (worked, message)."""
        return self.service.enqueue_obs_request(op, args).result(10)[:2]

    def next_event(self, count: int = 1) -> Dict[str, Any]:
        wait_until(lambda: len(self.events) >= count, what=f"event {count}")
        return self.events[count - 1]


@pytest.fixture
def link(monkeypatch):
    server = ObsServer().start()
    link = Link(server, monkeypatch)
    yield link
    link.service.stop()
    server.stop()


# --------------------------------------------------------------------------- connecting


def test_a_password_is_accepted(link):
    link.server.password = link.settings.password = "correct horse"
    link.connect()
    assert link.service.is_connected() and link.notes == []
    assert link.service.connection_details() == (True, "31.0.0", "5.5.4")


@pytest.mark.parametrize("typed,title", [("wrong", "OBS rejected the WebSocket password"),
                                         ("", "OBS needs a WebSocket password")])
def test_a_refused_password_is_explained(link, typed, title):
    link.server.password, link.settings.password = "correct horse", typed
    link.service.start()
    wait_until(lambda: link.notes, what="the notice")
    assert link.notes[0]["title"] == title
    assert "correct horse" not in str(link.notes)
    assert not link.service.is_connected() and link.service.auth_failed()


def test_it_connects_again_after_obs_drops_the_connection(link):
    link.connect()
    before = link.service.connection_session()
    link.server.drop()
    wait_until(lambda: link.service.connection_session() > before and link.server.listening, what="the new connection")
    link.server.event("StudioModeStateChanged", studioModeEnabled=True)
    assert link.next_event()["enabled"] is True


def test_the_snapshot_lists_what_obs_has(link):
    found = link.connect().service.get_connector_snapshot()
    assert found["scene_names"] == ["Gameplay", "Starting soon"]
    assert found["input_names"] == ["Alerts", "Mic/Aux", "Title", "Webcam"]
    assert found["sources_by_scene"] == {"Gameplay": {"Webcam": "Webcam", "Alerts": "Alerts"}}
    assert found["filters_by_source"] == {"Webcam": ["Color"]}
    assert found["current_program_scene_name"] == "Gameplay"
    assert found["stream_output_active"] is False


# --------------------------------------------------------------------------- events


def test_a_scene_change_names_the_scene_before_it(link):
    link.connect()
    link.server.event("CurrentProgramSceneChanged", sceneName="Starting soon", sceneUuid="u1")
    event = link.next_event()
    assert (event["event_type"], event["scene_name"], event["previous_scene_name"]) == (
        "obs_scene_changed", "Starting soon", "Gameplay")
    link.server.event("CurrentProgramSceneChanged", sceneName="Gameplay", sceneUuid="u2")
    assert link.next_event(2)["previous_scene_name"] == "Starting soon"


@pytest.mark.parametrize("name,more,event_type", [
    ("StreamStateChanged", {}, "obs_stream_state"),
    ("RecordStateChanged", {"outputPath": None}, "obs_record_state"),
    ("VirtualcamStateChanged", {}, "obs_virtualcam_state"),
    ("ReplayBufferStateChanged", {}, "obs_replay_buffer_state"),
])
def test_an_output_that_starts_and_stops_fires_its_trigger(link, name, more, event_type):
    link.connect()
    link.server.output(name, "STARTED", **more)
    link.server.output(name, "STOPPED", **more)
    first, second = link.next_event(1), link.next_event(2)
    assert (first["event_type"], first["state"], first["output_active"]) == (event_type, "started", True)
    assert (second["event_type"], second["state"], second["output_active"]) == (event_type, "stopped", False)


@pytest.mark.parametrize("name,more,state,key", [
    ("StreamStateChanged", {}, "RECONNECTING", "stream_output_active"),
    ("RecordStateChanged", {"outputPath": None}, "PAUSED", "record_output_active"),
])
def test_a_reconnecting_stream_or_paused_recording_still_counts_as_running(link, monkeypatch, name, more, state, key):
    monkeypatch.setattr(obs, "_IDLE_HEALTH_INTERVAL_SEC", 3600.0)
    link.connect()
    link.server.output(name, "STARTED", **more)
    link.server.output(name, state, **more)
    assert link.next_event(2)["state"] == state.lower()
    assert link.service.get_connector_snapshot()[key] is True


def test_mute_and_saved_replay_reach_the_connectors(link):
    link.connect()
    link.server.event("InputMuteStateChanged", inputName="Mic/Aux", inputUuid="u", inputMuted=True)
    event = link.next_event()
    assert (event["event_type"], event["input_name"], event["input_muted"]) == ("obs_input_mute", "Mic/Aux", True)
    saved = link.service.expect_replay_save()
    link.server.event("ReplayBufferSaved", savedReplayPath="C:/Users/me/Videos/Replay 2026-01-02.mkv")
    assert saved.result(10) == "C:/Users/me/Videos/Replay 2026-01-02.mkv"
    assert link.next_event(2)["file_name"] == "Replay 2026-01-02.mkv"


# --------------------------------------------------------------------------- actions


def webcam(link) -> Dict[str, Any]:
    return link.server.item("Gameplay", "Webcam")


def test_moving_a_source_changes_only_what_was_asked(link):
    link.connect()
    before = dict(webcam(link)["sceneItemTransform"])
    assert link.run("set_source_transform", **CAM, position_x="25", crop_left="10") == (True, None)
    assert webcam(link)["sceneItemTransform"] == dict(before, positionX=25, cropLeft=10)


def test_a_source_can_be_sized_in_pixels(link):
    link.connect()
    assert link.run("set_source_transform", **CAM, width="320", height="120") == (True, None)
    now = webcam(link)["sceneItemTransform"]
    assert (now["width"], now["height"], now["scaleX"], now["scaleY"]) == (320, 120, 0.5, 0.25)


def test_a_source_in_a_bounding_box_is_sized_by_its_box(link):
    link.connect()
    webcam(link)["sceneItemTransform"].update(boundsType="OBS_BOUNDS_SCALE_INNER", boundsWidth=100.0, boundsHeight=100.0)
    assert link.run("set_source_transform", **CAM, width="320") == (True, None)
    now = webcam(link)["sceneItemTransform"]
    assert (now["boundsWidth"], now["boundsHeight"], now["scaleX"]) == (320, 100.0, 1.0)


def test_a_source_without_a_size_yet_is_not_scaled(link):
    link.connect()
    webcam(link)["sceneItemTransform"].update(sourceWidth=0.0)
    worked, why = link.run("set_source_transform", **CAM, width="320")
    assert not worked and "no size yet" in why


def test_sources_are_hidden_and_shown(link):
    link.connect()
    assert link.run("toggle_source", **CAM) == (True, None)
    assert webcam(link)["sceneItemEnabled"] is False
    assert link.run("set_source_enabled", **CAM, enabled="1", search_offset="") == (True, None)
    assert webcam(link)["sceneItemEnabled"] is True


def test_filters_are_switched_and_changed(link):
    link.connect()
    color = link.server.data["filters"]["Webcam"][0]
    assert link.run("toggle_filter", source_name="Webcam", filter_name="Color") == (True, None)
    assert color["filterEnabled"] is False
    assert link.run("set_filter_settings", source_name="Webcam", filter_name="Color", settings='{"opacity": 0.5}') == (True, None)
    assert color["filterSettings"] == {"opacity": 0.5}


@pytest.mark.parametrize("op,args,request_name", [
    ("set_program_scene", {"scene_name": "Starting soon"}, "SetCurrentProgramScene"),
    ("set_preview_scene", {"scene_name": "Starting soon"}, "SetCurrentPreviewScene"),
    ("set_input_mute", {"input_name": "Mic/Aux", "muted": "1"}, "SetInputMute"),
    ("toggle_input_mute", {"input_name": "Mic/Aux"}, "ToggleInputMute"),
    ("media_action", {"input_name": "Webcam", "media_action": "restart"}, "TriggerMediaInputAction"),
    ("set_studio_mode", {"enabled": "0"}, "SetStudioModeEnabled"),
    ("set_text", {"input_name": "Title", "text": "Now live"}, "SetInputSettings"),
    ("save_screenshot", {"source_name": "Gameplay", "width": "640", "file_path": "shot.png"}, "SaveSourceScreenshot"),
    ("studio_transition", {}, "TriggerStudioModeTransition"),
    *[(op, {}, "".join(word.title() for word in op.split("_"))) for op in (
        "start_stream", "stop_stream", "toggle_stream", "start_record", "stop_record", "toggle_record",
        "start_replay_buffer", "stop_replay_buffer", "toggle_replay_buffer", "save_replay_buffer",
        "start_virtual_cam", "stop_virtual_cam", "toggle_virtual_cam")],
])
def test_obs_accepts_every_action(link, monkeypatch, tmp_path, op, args, request_name):
    monkeypatch.setattr(obs, "_screenshot_path", lambda *a, **k: str(tmp_path / "shot.png"))
    link.connect()
    assert link.run(op, **args) == (True, None)
    assert request_name in [name for name, _ in link.server.requests]
    assert link.server.refused == []


def test_these_tests_cover_every_action():
    tested = {"set_source_transform", "toggle_source", "set_source_enabled", "toggle_filter", "set_filter_settings"}
    tested |= {mark.args[1][i][0] for mark in test_obs_accepts_every_action.pytestmark for i in range(len(mark.args[1]))}
    assert obs._CONNECTOR_OPS - tested == {"set_filter_enabled"}  # the second half of toggle_filter


def test_what_obs_refuses_is_reported(link):
    link.connect()
    worked, why = link.run("set_program_scene", scene_name="Gone")
    assert not worked and "Gone" in why
    assert link.service.is_connected()


# --------------------------------------------------------------------------- the app's own questions


def test_a_browser_source_is_added_under_a_free_name(link):
    link.connect()
    made = link.service.enqueue_obs_request("__create_browser_source__", {
        "scene_name": "Gameplay", "input_name": "Alerts", "url": "http://127.0.0.1:5000/alerts", "width": 1920, "height": 1080,
    }).result(10)
    assert made == (True, None, {"input_name": "Alerts 2", "scene_name": "Gameplay"})
    name, data = link.server.requests[-1]
    assert name == "CreateInput" and data["inputKind"] == "browser_source"


def test_a_browser_source_is_refreshed(link, monkeypatch):
    link.connect()
    ok, _, found = link.service.enqueue_refresh_mycelian_browser_sources(5000, ["alerts"]).result(10)
    assert ok and found["refreshed"] == ["Alerts"]
    assert link.server.requests[-1] == ("PressInputPropertiesButton", {"inputName": "Alerts", "propertyName": "refreshnocache"})


def test_a_browser_source_size_is_found(link):
    found = link.connect().service.lookup_browser_source_size("alerts", 5000)
    assert (found["source_name"], found["width"], found["height"]) == ("Alerts", 1920, 1080)


def test_the_go_live_check_reads_scene_mics_and_disk(link):
    link.connect()
    ok, _, found = link.service.enqueue_obs_request("__go_live__", {}).result(10)
    assert ok and found == {"scene": "Gameplay", "urls": ["http://127.0.0.1:5000/alerts"],
                            "mics": [{"name": "Mic/Aux", "muted": False}], "streaming": False, "free_mb": 812345.75}


def test_stream_health_works_without_a_replay_buffer(link):
    link.connect()
    ok, _, found = link.service.enqueue_obs_request("__health_stats__", {}).result(10)
    assert ok and found["replay_buffer"] is None and found["virtual_cam"] is False
    assert found["stats"]["activeFps"] == 60.0 and found["scene"] == "Gameplay"


def test_a_late_answer_is_not_taken_for_the_next_request(link, monkeypatch):
    """OBS busy for longer than the timeout once: everything asked afterwards still gets its own answer."""
    link.connect()
    before = link.service.get_connector_snapshot()
    session = link.service.connection_session()
    link.service._apply_ws_timeout(link.service._req_client, 0.3)
    monkeypatch.setattr(obs, "_RPC_TIMEOUT_SEC", 0.3)
    monkeypatch.setattr(obs, "_HEALTH_TIMEOUT_SEC", 0.3)
    late = ["Gameplay"]
    answer = ObsServer._run

    def run(self, name, data):
        if name == "GetSceneItemList" and data["sceneName"] in late:
            late.remove(data["sceneName"])
            time.sleep(0.5)
        return answer(self, name, data)

    monkeypatch.setattr(ObsServer, "_run", run)
    link.service.refresh_snapshot_blocking()
    now = link.service.get_connector_snapshot()
    assert late == [] and now["filters_by_source"] == before["filters_by_source"]
    assert now["current_program_scene_name"] == "Gameplay"
    # What was asked in the late request is read again with a fresh connection.
    wait_until(lambda: link.service.connection_session() > session
               and link.service.get_connector_snapshot()["sources_by_scene"] == before["sources_by_scene"],
               what="the sources of the slow scene")


# --------------------------------------------------------------------------- what overlays hear


def test_overlays_hear_scenes_recordings_and_mutes(link, monkeypatch):
    from modules import stream_state

    sent = []
    monkeypatch.setattr(stream_state, "_obs", stream_state.ObsSide())
    monkeypatch.setattr(stream_state, "send_to_overlays", lambda e, p: sent.append((e, p() if callable(p) else p)))
    monkeypatch.setattr(obs, "obs_service", link.service)
    stream_state.answer({"inputs": ["Mic/Aux", "Not there"]})
    link.connect()
    state = stream_state.snapshot()["obs"]
    assert state == {"connected": True, "scene": "Gameplay", "recording": False, "muted": {"Mic/Aux": False}}
    assert {e for e, _ in sent} == {"stream_state"}, "connecting is not a scene change"
    link.server.event("CurrentProgramSceneChanged", sceneName="Starting soon", sceneUuid="u")
    link.next_event(1)
    link.server.output("RecordStateChanged", "STARTED", outputPath=None)
    link.next_event(2)
    link.server.event("InputMuteStateChanged", inputName="Mic/Aux", inputUuid="u", inputMuted=True)
    link.next_event(3)
    assert [(e, p) for e, p in sent if e != "stream_state"] == [
        ("obs_scene_changed", {"scene": "Starting soon", "previous_scene": "Gameplay"}),
        ("obs_recording_started", {"recording": True}), ("obs_mute_changed", {"input": "Mic/Aux", "muted": True})]
    stream_state.answer({"inputs": ["Alerts"]})
    wait_until(lambda: "Alerts" in stream_state.snapshot()["obs"]["muted"], what="the other mute")
    link.server.drop()
    wait_until(lambda: not stream_state.snapshot()["obs"]["connected"], what="OBS gone")
