# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Who may use the overlay server, and what its controls do.

Websites can't connect, a second PC in the home network can use the controls, a preview keeps to
itself, and one press counts once. ``client()`` is a page as the server sees it; the tests of the
browser rule connect to a running server.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
import requests

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from modules import chat_banner, dataobjects, obs_service, twitch, viewer_queue, web_engine  # noqa: E402

from _event_app import start_server  # noqa: E402

OTHER_PC = "192.168.1.50"


@pytest.fixture
def engine(tmp_path, monkeypatch):
    for name in ("ALERTS_PAUSED", "web_engine_instance"):
        monkeypatch.setattr(web_engine, name, getattr(web_engine, name))
    for method in ("ensure_web_engine_heartbeat", "ensure_template_control_emit_worker", "_refresh_cached_listener"):
        monkeypatch.setattr(web_engine.WebEngine, method, lambda self: None)
    (tmp_path / "templates" / "template_configs").mkdir(parents=True)
    eng = web_engine.WebEngine(template_dir=str(tmp_path / "templates"), port=5994)
    monkeypatch.setattr(web_engine, "web_engine_instance", eng)
    monkeypatch.setattr(web_engine, "ALERTS_PAUSED", False)
    eng.clients = []
    yield eng
    for c in eng.clients:
        if c.is_connected():
            c.disconnect()
    eng._close_emit_wake_pipe()


def client(engine, addr="127.0.0.1", preview=False):
    page = engine.app.test_client()
    page.environ_base["REMOTE_ADDR"] = addr
    c = engine.socketio.test_client(engine.app, flask_test_client=page)
    engine.clients.append(c)
    if preview:
        sid = engine.socketio.server.manager.sid_from_eio_sid(c.eio_sid, "/")
        engine._register_preview_iframe_sid("tok", sid)
    c.get_received()
    return c


def got(engine, c, name):
    engine._drain_safe_emit_queue()
    return [e["args"][0] if e["args"] else None for e in c.get_received() if e["name"] == name]


# ------------------------------------------------------------------ websites


@pytest.mark.parametrize("origin, allowed", [
    (None, True), ("", True),  # Stream Deck, helper programs
    ("http://127.0.0.1:5000", True), ("http://localhost:8080", True), ("http://[::1]:5000", True),
    ("http://192.168.1.20:5000", True), ("http://streampc:5000", True), ("http://streampc.local:5000", True),
    ("http://streampc.fritz.box:5000", True), ("http://absolute", True), ("file://", True),
    ("https://evil.example", False), ("null", False), ("http://203.0.113.7", False), ("http://[2001:db8::1]", False),
    ("https://local.evil.example", False), ("http://[broken", False),
])
def test_only_pages_from_here_or_the_home_network_may_connect(origin, allowed):
    assert web_engine.socket_origin_allowed(origin, {}) is allowed


def test_a_website_cannot_connect_to_the_running_server(tmp_path, monkeypatch):
    server = start_server(str(tmp_path))
    try:
        url = f"http://127.0.0.1:{server.port}/socket.io/?EIO=4&transport=polling"
        assert requests.get(url, headers={"Origin": "https://evil.example"}, timeout=5).status_code == 400
        assert requests.get(url, headers={"Origin": "null"}, timeout=5).status_code == 400
        for origin in ({}, {"Origin": f"http://localhost:{server.port}"}, {"Origin": "http://absolute"}):
            assert requests.get(url, headers=origin, timeout=5).status_code == 200
    finally:
        server.stop()


# ------------------------------------------------------------------ another computer


@pytest.mark.parametrize("addr", ["127.0.0.1", OTHER_PC])
@pytest.mark.parametrize("event", ["pause_alerts", "toggle_alerts", "streamdeck_toggle_alerts"])
def test_alerts_can_be_paused_from_both_pcs(engine, event, addr):
    client(engine, addr).emit(event, {})  # with a payload, as overlays send it
    assert web_engine.ALERTS_PAUSED is True


def test_resume_works_with_a_payload(engine):
    me = client(engine)
    me.emit("pause_alerts", {})
    me.emit("resume_alerts", {})
    assert web_engine.ALERTS_PAUSED is False


@pytest.mark.parametrize("event, url, reply", [
    ("twitch-api-request", "endpoint", "twitch-api-response"),
    ("twitch_api_proxy", "url", "twitch_api_proxy_response")])
def test_an_overlay_on_the_second_pc_can_read_from_twitch_and_act_there(engine, monkeypatch, event, url, reply):
    asked = []
    keys = dict(auth_token="t", client_id="c", client_secret="s", refresh_token="r", token_expiry=None)
    monkeypatch.setattr(twitch, "twitch_api", SimpleNamespace(**keys))
    monkeypatch.setattr(dataobjects.state_manager, "get_twitch_data", lambda: SimpleNamespace(**keys))
    monkeypatch.setattr(engine, "_submit_twitch_api_coro", lambda coro: asked.append(coro) or coro.close())
    ask = {url: "https://api.twitch.tv/helix/moderation/bans", "requestId": "1"}
    other = client(engine, OTHER_PC)
    other.emit(event, {**ask, "method": "post"})
    other.emit(event, ask)
    assert len(asked) == 2 and got(engine, other, reply) == []  # both on their way, none refused


@pytest.mark.parametrize("event, call", [
    ("spotify_oauth_start", "trigger_oauth_flow"), ("spotify_oauth_complete", "complete_oauth_with_code"),
    ("update_spotify_settings", "update_spotify_settings")])
def test_spotify_can_be_set_up_from_the_second_pc(engine, monkeypatch, event, call):
    from modules import spotify

    reached = []
    monkeypatch.setattr(spotify, call, lambda *a, **k: reached.append(call) or "")
    client(engine, OTHER_PC).emit(event, {"code": "x"})
    assert reached == [call]


def test_an_overlay_control_works_from_the_second_pc(parsed):
    saved = _overlay(parsed, "corner")
    parsed.socketio.on("corner_toggle_show")(parsed._create_dynamic_handler("corner", "toggle_show", "toggle", {}))
    client(parsed, OTHER_PC).emit("corner_toggle_show", {"enabled": False})
    assert saved() is False


# ------------------------------------------------------------------ previews


def test_a_preview_keeps_to_itself(engine, monkeypatch):
    from modules import connector_integration
    from modules.spore_studio import template_outputs

    saved, scenes, results = [], [], []
    monkeypatch.setattr(web_engine.database_manager, "set_data", lambda p, d: saved.append(p) or True)
    monkeypatch.setattr(web_engine.database_manager, "update_data", lambda p, d: saved.append(p) or True)
    monkeypatch.setattr(obs_service, "obs_service", SimpleNamespace(
        is_connected=lambda: True, enqueue_obs_request=lambda op, args: scenes.append(args)))
    monkeypatch.setattr(template_outputs, "known_output_events", lambda: {"wheel_result": ["wheel"]})
    monkeypatch.setattr(connector_integration, "emit_template_output", lambda *a: results.append(a))

    def use(page):
        page.emit("set_data", {"path": "a", "data": {}}, callback=True)
        page.emit("update_data", {"path": "a", "data": {}}, callback=True)
        page.emit("obs_switch_scene", {"scene": "Main"}, callback=True)
        page.emit("wheel_result", {"label": "Ban"})

    use(client(engine, preview=True))
    assert (saved, scenes, results) == ([], [], [])
    use(client(engine))
    assert (len(saved), len(scenes), len(results)) == (2, 1, 1)


# ------------------------------------------------------------------ one press


def test_one_press_picks_one_viewer_with_two_copies_open(engine, monkeypatch):
    picked = []
    monkeypatch.setattr(viewer_queue, "get_viewer_queue",
                        lambda: SimpleNamespace(control=lambda op, name: picked.append(op) or {"ok": True}))
    one, two = client(engine), client(engine)
    one.emit("viewer_queue_control", {"op": "next"})
    two.emit("viewer_queue_control", {"op": "next"})  # the second copy sends the same press
    assert picked == ["next"]
    one.emit("viewer_queue_control", {"op": "next"})  # pressed again
    two.emit("viewer_queue_control", {"op": "clear"})  # another button
    assert picked == ["next", "next", "clear"]
    monkeypatch.setattr(web_engine, "SKIP_DOUBLE_PRESS_GUARD_SEC", 0.0)
    two.emit("viewer_queue_control", {"op": "next"})
    assert len(picked) == 4


def test_toggle_with_two_copies_open_toggles_once(engine):
    one, two = client(engine), client(engine)
    one.emit("toggle_alerts", {})
    two.emit("toggle_alerts", {})
    assert web_engine.ALERTS_PAUSED is True


def test_refresh_alerts_reaches_the_alerts_overlay(engine):
    overlay = client(engine)
    client(engine, OTHER_PC).emit("refresh-alerts", {})
    assert got(engine, overlay, "refresh-alerts") == [{}]


def test_an_overlay_can_clear_a_chat_banner(engine, monkeypatch):
    monkeypatch.setattr(chat_banner, "chat_banner_default_duration", lambda: 5)
    page = client(engine)
    page.emit("chat_banner_request", {"message": "hi", "permanent": True})
    page.emit("chat_banner_request", {"action": "clear"})
    assert [b["action"] for b in got(engine, page, chat_banner.CHAT_BANNER_EVENT)] == ["show", "clear"]


# ------------------------------------------------------------------ the Source Controls dock


def _overlay(engine, name, value=True):
    config = {"elements": [{"id": "Show", "type": "checkbox", "value": value}], "dynamic_controls": {"elements": [
        {"type": "toggle", "id": "show", "action": "toggle_show", "value": value,
         "persist": {"target_element_id": "Show", "value_key": "enabled", "value_type": "bool"}}]}}
    path = Path(engine.template_config_parser.config_dir) / f"{name}.json"
    path.write_text(json.dumps(config), encoding="utf-8")
    return lambda: json.loads(path.read_text(encoding="utf-8"))["elements"][0]["value"]


def _press(page, name):
    return page.emit("source_controls_relay", {"event_name": f"{name}_toggle_show", "target_template": name,
                                               "event_data": {"enabled": False}}, callback=True)


@pytest.fixture
def parsed(engine, tmp_path):
    from modules.template_config_parser import TemplateConfigParser

    engine.template_config_parser = TemplateConfigParser(config_dir=str(tmp_path / "templates" / "template_configs"))
    engine._registered_dynamic_handlers = {"some_other"}
    return engine


def test_a_change_in_the_dock_is_saved_and_reaches_a_brand_new_overlay(parsed):
    saved = _overlay(parsed, "be_right_back")
    page = client(parsed)
    assert _press(page, "be_right_back")["success"] is True
    assert got(parsed, page, "be_right_back_toggle_show") == [{"enabled": False}]
    assert saved() is False


def test_the_dock_still_refuses_events_no_overlay_has(parsed):
    assert _press(client(parsed), "nothing")["error"] == "Unknown event_name"
    assert _press(client(parsed), "../nothing")["success"] is False


def test_the_scan_limit_does_not_leave_dead_buttons(parsed):
    page = client(parsed)
    for number in range(55):
        _overlay(parsed, f"o{number:02}")
    parsed.register_additional_control_handlers()
    assert all(_press(page, f"o{number:02}")["success"] for number in range(55))
