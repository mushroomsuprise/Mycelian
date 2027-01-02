# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""The overlay server over time: restarts, a changing clock, and several threads at once."""

from __future__ import annotations

import asyncio
import json
import os
import sys
import threading
import time
from types import SimpleNamespace

import pytest
import socketio

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

from modules import alert_processor, template_config_parser, web_engine  # noqa: E402

from _event_app import OverlayPage, start_server  # noqa: E402
from _twitch_wire import wait_until  # noqa: E402


@pytest.fixture
def server(tmp_path):
    (tmp_path / "template_configs").mkdir()
    eng = start_server(str(tmp_path))
    yield eng
    eng.stop()


@pytest.fixture
def engine(tmp_path, monkeypatch):
    """An overlay server that isn't running."""
    monkeypatch.setattr(web_engine, "web_engine_instance", web_engine.web_engine_instance)
    (tmp_path / "template_configs").mkdir()
    eng = web_engine.WebEngine(template_dir=str(tmp_path), port=5992)
    eng.template_config_parser = template_config_parser.TemplateConfigParser(
        config_dir=str(tmp_path / "template_configs"))
    yield eng
    eng._close_emit_wake_pipe()


# ------------------------------------------------------------------ restarts


def test_overlays_are_back_right_after_a_restart(server):
    got = []
    overlay = socketio.Client(reconnection=True, reconnection_delay=0.2, reconnection_delay_max=0.3)
    overlay.on("hello", got.append)
    overlay.connect(f"http://127.0.0.1:{server.port}", transports=["websocket"])
    eio = server.socketio.server.eio
    old = set(eio.sockets)
    try:
        server._do_restart("test", 1)
        wait_until(lambda: overlay.connected and server._get_socket_connected_count() == 1, what="the overlay")
        assert len(eio.sockets) == 1 and not old & set(eio.sockets)  # nothing is queued for the old connection
        rooms = server.socketio.server.manager.rooms["/"][None]
        assert len(rooms) == 1
        server.safe_emit("hello", 1)
        wait_until(lambda: got, what="the event")
        assert got == [1]
        assert not eio.service_task_handle.dead and eio.start_service_task is False  # pings are checked again
    finally:
        overlay.reconnection = False
        overlay.eio.ws.shutdown()


def test_alerts_wait_until_overlays_had_time_to_come_back(engine, monkeypatch):
    assert engine.ready_for_alerts() is False
    engine.is_running = True
    engine._server_started_at = time.monotonic()
    assert engine.ready_for_alerts() is False
    engine._socket_connected_count = 1
    assert engine.ready_for_alerts() is True
    engine._socket_connected_count = 0
    engine._server_started_at -= web_engine._OVERLAY_RETURN_SEC + 1
    assert engine.ready_for_alerts() is True  # nobody watches; connectors and rewards still go on


def test_a_queued_alert_is_kept_while_the_server_is_down(monkeypatch):
    ready, played, stop = [False], [], []
    fake = SimpleNamespace(ready_for_alerts=lambda: ready[0])
    alert = SimpleNamespace(skip_alert=False, stackable=False, alert_type="follow", priority=0)
    queue = type(alert_processor.ALERT_QUEUE)([alert])
    monkeypatch.setattr(alert_processor, "ALERT_QUEUE", queue)
    monkeypatch.setattr(alert_processor, "_overlay_engine", lambda: fake)
    monkeypatch.setattr(alert_processor, "is_shutdown_in_progress", lambda: bool(stop))
    monkeypatch.setattr(alert_processor, "process_alert", played.append)
    monkeypatch.setattr(web_engine, "ALERTS_PAUSED", False)
    monkeypatch.setattr(web_engine, "ALERT_PLAYING", False)
    thread = threading.Thread(target=alert_processor.alert_queue, daemon=True)
    thread.start()
    try:
        time.sleep(0.4)
        assert played == [] and len(queue) == 1
        ready[0] = True
        wait_until(lambda: played, what="the alert")
        assert played == [alert]
    finally:
        stop.append(True)
        alert_processor._ALERT_WAKE.set()
        thread.join(5)


def test_a_server_that_works_again_is_not_called_crashed(engine):
    engine.is_running = True
    engine.server_thread = SimpleNamespace(is_alive=lambda: True)
    engine._last_gevent_heartbeat = time.monotonic()
    engine._restart_attempts = engine._MAX_RESTART_ATTEMPTS
    engine._restart_giveup_notified = True
    assert engine.get_health()["state"] == web_engine.WEBENGINE_STATE_RUNNING
    engine._last_restart_ts = time.monotonic()
    engine._forgive_old_restarts()
    assert engine._restart_attempts == engine._MAX_RESTART_ATTEMPTS  # too early to tell
    engine._last_restart_ts -= engine._RESTART_FLAP_WINDOW_SEC + 1
    engine._forgive_old_restarts()
    assert engine._restart_attempts == 0 and engine._restart_giveup_notified is False


# ------------------------------------------------------------------ the clock


class Clock:
    """Like ``time``, with a wall clock that was changed."""

    def __init__(self, shift):
        self.shift = shift

    def time(self):
        return time.time() + self.shift

    def __getattr__(self, name):
        return getattr(time, name)


@pytest.mark.parametrize("shift", [3600, -3600])
def test_changing_the_clock_neither_stalls_nor_blocks_restarts(engine, monkeypatch, shift):
    engine.is_running = True
    engine._last_gevent_heartbeat = time.monotonic()
    restarts = []
    monkeypatch.setattr(engine, "_do_restart", lambda reason, attempt: restarts.append(reason))
    engine.request_restart("first")
    engine._last_restart_ts -= engine._RESTART_COOLDOWN_SEC + 1
    monkeypatch.setattr(web_engine, "time", Clock(shift))
    assert engine._is_heartbeat_stale() is False
    engine.request_restart("second")
    wait_until(lambda: len(restarts) == 2, what="the second restart")


def test_waking_the_computer_up_does_not_restart_a_healthy_server(engine, monkeypatch):
    now, restarts, rounds = [1000.0], [], []

    def sleep(seconds):
        rounds.append(seconds)
        now[0] += seconds
        if len(rounds) == 2:
            now[0] += 8 * 3600  # the lid was closed; the heartbeat is this old too
        if len(rounds) == 3:
            engine._last_gevent_heartbeat = now[0]
        if len(rounds) > 5:
            raise SystemExit

    monkeypatch.setattr(web_engine, "time", SimpleNamespace(monotonic=lambda: now[0], time=time.time, sleep=sleep))
    engine.is_running, engine._last_gevent_heartbeat = True, 1000.0
    engine.server_thread = SimpleNamespace(is_alive=lambda: True)
    monkeypatch.setattr(engine, "_probe_health_endpoint", lambda: True)
    monkeypatch.setattr(engine, "request_restart", restarts.append)
    with pytest.raises(SystemExit):
        engine._supervisor_loop()
    assert restarts == []


# ------------------------------------------------------------------ order and lost updates


def test_an_event_of_the_server_does_not_overtake_earlier_ones(server):
    server.socketio.on("clear-now")(lambda data=None: server.safe_emit("clear-chat", {}))
    page = OverlayPage(server)
    try:
        for number in range(25):
            server.safe_emit("new-message", {"n": number})
            page.client.emit("clear-now", {})
            wait_until(lambda n=number: len([e for e in page.events if e[0] == "clear-chat"]) > n, what="the clear")
        names = [name for name, _ in page.events if name in ("new-message", "clear-chat")]
        assert names == ["new-message", "clear-chat"] * 25
    finally:
        page.close()


def test_two_buttons_with_one_action_both_count():
    merge = web_engine._template_control_should_coalesce
    assert merge("deck_award", {"control_id": "team_a", "value": 5}) is False
    assert merge("deck_size", {"value": 5}) is True  # a slider: only its last value matters


def test_a_full_control_queue_keeps_the_newest_value(engine):
    size = engine._QUEUE_MAX_SIZE
    for value in range(size + 5):
        engine.emit_template_control_event("deck", "size", {"value": value})
    waiting = [engine._template_control_queue.get_nowait()[2]["value"] for _ in range(size)]
    assert waiting[-1] == size + 4 and waiting == sorted(waiting)
    assert len(engine._tc_enqueue_times) == size


def _controls(engine, name, ids):
    path = engine.template_config_parser.get_config_path(name)
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"elements": [{"id": i, "value": 0} for i in ids] + [{"id": f"x{n}", "value": "y" * 40} for n in range(40)],
                   "dynamic_controls": {"elements": [
                       {"type": "number_input", "id": f"c{i}", "action": f"set_{i}",
                        "persist": {"target_element_id": i, "value_type": "int"}} for i in ids]}}, f)
    return path


def test_controls_changed_at_the_same_moment_are_all_saved(engine, monkeypatch):
    failed = []
    monkeypatch.setattr(web_engine.WebEngine, "_notify_control_persist_failed", staticmethod(lambda *a: failed.append(a)))
    path = _controls(engine, "deck", "abcd")
    for value in range(1, 16):
        together = threading.Barrier(4)

        def change(control, value=value, together=together):
            together.wait()
            engine.persist_template_control_change("deck", f"set_{control}", {"value": value})

        threads = [threading.Thread(target=change, args=(c,)) for c in "abcd"]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        with open(path, encoding="utf-8") as f:
            assert [e["value"] for e in json.load(f)["elements"][:4]] == [value] * 4
    assert failed == []
    assert [n for n in os.listdir(os.path.dirname(path)) if n.endswith(".tmp")] == []


def test_settings_saved_while_timing_is_read_are_not_hidden_by_the_cache(engine, monkeypatch):
    value = ["old"]

    def build():
        result = {"v": value[0]}
        if value[0] == "old":
            value[0] = "new"
            engine.invalidate_all_template_configs_cache()  # saved while this runs
        return result

    monkeypatch.setattr(template_config_parser, "build_template_queue_metadata", build)
    engine._get_template_queue_metadata_cached()
    assert json.loads(engine._get_template_queue_metadata_cached()[0]) == {"v": "new"}


def test_the_last_queue_state_sent_is_the_true_one(engine, monkeypatch):
    sent = []
    monkeypatch.setattr(web_engine, "web_engine_instance", SimpleNamespace(
        safe_emit=lambda event, body: sent.append((body["revision"], body["paused"]))))
    paused = [False]
    read, go_on = threading.Event(), threading.Event()

    def body():
        state = {"paused": paused[0], "muted": False, "playing": None, "queue": []}
        if threading.current_thread().name == "slow":
            read.set()
            assert go_on.wait(5)
        return state

    monkeypatch.setattr(web_engine, "_alert_queue_state_body", body)
    monkeypatch.setattr(web_engine, "_queue_state_last_sig", None)
    slow = threading.Thread(target=web_engine.broadcast_alert_queue_state, name="slow")
    slow.start()
    assert read.wait(5)
    paused[0] = True
    web_engine.broadcast_alert_queue_state()
    go_on.set()
    slow.join(5)
    assert max(sent)[1] is True and sent[-1][1] is True
    assert web_engine.broadcast_alert_queue_state(force=True)["paused"] is True


def test_overlays_with_an_underscore_are_listed_with_their_controls(engine):
    _controls(engine, "sub_goal", "a")
    engine._registered_template_routes = {"sub_goal"}
    entry = next(e for e in engine.get_available_source_urls() if e["name"] == "sub_goal")
    assert entry["type"] == "template_with_controls" and entry["control_count"] == 1


def test_twitch_requests_made_while_the_worker_stops_are_answered(engine):
    ran, started = [], threading.Event()

    async def job(number):
        started.set()
        if number == 0:
            await asyncio.sleep(0.3)
        ran.append(number)

    engine._submit_twitch_api_coro(job(0))
    assert started.wait(5)
    engine._stop_twitch_api_worker()
    for number in range(1, 13):  # more than one batch
        engine._submit_twitch_api_coro(job(number))
    wait_until(lambda: len(ran) == 13, what="all requests")
    engine._stop_twitch_api_worker()


def test_saving_a_control_keeps_the_stream_deck_keys(engine):
    path = _controls(engine, "deck", "ab")
    with open(path, encoding="utf-8") as f:
        config = json.load(f)
    config["streamdeck_options"] = {"description": "", "actions": {"go": {"name": "Go", "event": "deck_go"}}}
    config["connector_actions"] = {"go": {"label": "Go"}}
    with open(path, "w", encoding="utf-8") as f:
        json.dump(config, f)
    engine.persist_template_control_change("deck", "set_a", {"value": 5})
    with open(path, encoding="utf-8") as f:
        saved = json.load(f)
    assert saved["elements"][0]["value"] == 5
    assert set(saved) == set(config)
    assert all(saved[k] == config[k] for k in ("streamdeck_options", "connector_actions"))
