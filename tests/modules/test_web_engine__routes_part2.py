# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Tests for modules/web_engine.py Socket.IO handlers (part 2).

Database get/set/update, alert state, Twitch API proxy, PSN, pause/mute, giveaway
and poll replay, Spotify, Twitch data, Activity Feed handlers, skip, queue state,
route info / resync and the chat banner relay. Every collaborator is faked where
web_engine looks it up; templates live under tmp_path.
"""

from __future__ import annotations

import asyncio
import sys
import threading
import types
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pytest  # noqa: E402

from modules import dataobjects, web_engine  # noqa: E402
from modules.spore_studio import assets_watcher  # noqa: E402
from modules.spore_studio import containers as containers_mod  # noqa: E402
from modules.template_config_parser import TemplateConfigParser  # noqa: E402

WE = web_engine.WebEngine


# ------------------------------------------------------------------ fixtures


@pytest.fixture
def dirs(tmp_path, monkeypatch):
    tdir = tmp_path / "templates"
    tdir.mkdir()
    adir = tmp_path / "assets"
    adir.mkdir()
    monkeypatch.setattr(web_engine, "get_template_path", lambda rel="": str(tdir / rel) if rel else str(tdir))
    monkeypatch.setattr(web_engine, "get_assets_path", lambda rel="": str(adir / rel) if rel else str(adir))
    return SimpleNamespace(templates=tdir, assets=adir, configs=tdir / "template_configs")


@pytest.fixture
def engine(dirs, monkeypatch):
    for name in ("ALERT_PLAYING", "ALERTS_PAUSED", "ALERTS_MUTED", "web_engine_instance", "web_engine_running",
                 "EXPECTED_ALERT_COMPLETE_SEQ"):
        monkeypatch.setattr(web_engine, name, getattr(web_engine, name))
    for meth in ("ensure_web_engine_heartbeat", "ensure_template_control_emit_worker", "_refresh_cached_listener"):
        monkeypatch.setattr(WE, meth, lambda self: None)
    # Side effects of pause/mute changes that reach the UI loop and alert processor.
    for fn in ("_notify_alert_processor", "_sync_pause_button_state", "_sync_mute_button_state"):
        monkeypatch.setattr(web_engine, fn, lambda: None)
    monkeypatch.setattr(web_engine, "broadcast_alert_queue_state", lambda force=False: None)
    monkeypatch.setattr(assets_watcher, "ensure_background_poller", lambda sio: None)
    monkeypatch.setattr(containers_mod, "list_enabled_routes", lambda: [])
    (dirs.templates / "alpha.html").write_text("<html><body>a</body></html>", encoding="utf-8")
    eng = WE(template_dir=str(dirs.templates), port=5995)
    eng.template_config_parser = TemplateConfigParser(config_dir=str(dirs.configs))
    eng.bg_tasks = []
    monkeypatch.setattr(eng.socketio, "start_background_task", lambda fn, *a, **k: eng.bg_tasks.append(fn))
    yield eng
    eng._close_emit_wake_pipe()


@pytest.fixture
def sio(engine):
    c = engine.socketio.test_client(engine.app, flask_test_client=engine.app.test_client())
    assert c.is_connected()
    c.get_received()
    yield c
    if c.is_connected():
        c.disconnect()


@pytest.fixture
def sio2(engine):
    c = engine.socketio.test_client(engine.app, flask_test_client=engine.app.test_client())
    c.get_received()
    yield c
    if c.is_connected():
        c.disconnect()


def _sid(engine, client):
    return engine.socketio.server.manager.sid_from_eio_sid(client.eio_sid, "/")


def received(client, name):
    return [e["args"][0] if e["args"] else None for e in client.get_received() if e["name"] == name]


def flush(engine):
    return engine._drain_safe_emit_queue()


def call(client, event, *args):
    """Emit and return the handler's acknowledgement value."""
    return client.emit(event, *args, callback=True)


@pytest.fixture
def remote(monkeypatch):
    """Make the current Socket.IO client look non-local for mutating events."""
    monkeypatch.setattr(web_engine, "_reject_non_localhost_socket", lambda: True)


def _boom(*a, **k):
    raise RuntimeError("boom")


# ------------------------------------------------------------------ set_data / update_data


@pytest.fixture
def db(engine, monkeypatch):
    calls = []
    monkeypatch.setattr(web_engine.database_manager, "set_data", lambda p, d: calls.append(("set", p, d)) or True)
    monkeypatch.setattr(web_engine.database_manager, "update_data", lambda p, d: calls.append(("update", p, d)) or True)
    monkeypatch.setattr(engine, "_broadcast_source_control_runtime_path_update",
                        lambda p, d: calls.append(("broadcast", p, d)))
    return calls


@pytest.mark.parametrize("event, kind", [("set_data", "set"), ("update_data", "update")])
def test_write_data(engine, sio, db, event, kind):
    assert call(sio, event, {"path": "a/b", "data": {"x": 1}}) is True
    assert db == [(kind, "a/b", {"x": 1}), ("broadcast", "a/b", {"x": 1})]


@pytest.mark.parametrize("event", ["set_data", "update_data"])
def test_a_save_that_failed_is_answered_as_failed(engine, sio, db, monkeypatch, event):
    monkeypatch.setattr(web_engine.database_manager, event, lambda p, d: False)
    assert call(sio, event, {"path": "a/b", "data": {"x": 1}}) is False
    assert db == []  # Source Controls isn't told about a value that wasn't saved


@pytest.mark.parametrize("event", ["set_data", "update_data"])
def test_saves_are_dropped_while_events_are_simulated(engine, sio, db, monkeypatch, event):
    from modules import event_simulator

    s = event_simulator.Simulator()
    monkeypatch.setattr(event_simulator, "ignores_save", s.ignores_save)
    monkeypatch.setattr(event_simulator, "page_gone", s.page_gone)
    s._ignoring = True
    assert call(sio, event, {"path": "a/b", "data": 1}) is True and db == []
    s._ignoring = False
    assert call(sio, event, {"path": "a/b", "data": 1}) is True and db == []  # held until it reloads
    sio.disconnect()
    assert s._held == set()


@pytest.mark.parametrize("event", ["set_data", "update_data"])
@pytest.mark.parametrize("payload", ["junk", {"path": "a"}, {"data": 1}])
def test_write_data_rejects_bad_payload(engine, sio, db, event, payload):
    assert call(sio, event, payload) is False
    assert db == []


@pytest.mark.parametrize("event", ["set_data", "update_data"])
def test_write_data_forbidden_and_errors(engine, sio, db, monkeypatch, event):
    monkeypatch.setattr(web_engine.database_manager, "set_data", _boom)
    monkeypatch.setattr(web_engine.database_manager, "update_data", _boom)
    assert call(sio, event, {"path": "a", "data": 1}) is False
    monkeypatch.setattr(web_engine, "_reject_non_localhost_socket", lambda: True)
    assert call(sio, event, {"path": "a", "data": 1}) is False


@pytest.mark.parametrize("event", ["set_data", "update_data"])
@pytest.mark.parametrize("path", ["connectors", "/Connectors/GlobalVariables", "BotData/Commands", "AppSettings", "", None])
def test_an_overlay_cannot_write_the_apps_own_data(engine, sio, db, event, path):
    assert call(sio, event, {"path": path, "data": {"x": 1}}) is False
    assert db == []


def test_old_copies_of_the_chat_overlay_are_served_repaired(engine, dirs):
    (dirs.templates / "my chat.html").write_text(
        "<html><head></head><body><script>if (part.startsWith('<img') && part.includes('emote-img')) { x(); }</script></body></html>",
        encoding="utf-8")
    page = engine.app.test_client().get("/my chat").get_data(as_text=True)
    assert "part.includes('emote-img') && !/on[a-z]+" in page


# ------------------------------------------------------------------ get_data


def test_get_data_invalid(engine, sio):
    assert call(sio, "get_data", {"request_id": 4}) is False
    assert received(sio, "get_data") == [{"error": "Invalid data format", "request_id": 4}]
    assert call(sio, "get_data", "junk") is False
    assert received(sio, "get_data") == [{"error": "Invalid data format"}]


def test_get_data_shapes(engine, sio, monkeypatch):
    results = {"plain": 5, "dict": {"data": {"v": 1}, "etag": "e"}, "noetag": {"v": 2}}
    seen = []

    def get_data(path, etag):
        seen.append((path, etag))
        return results[path]

    monkeypatch.setattr(web_engine.database_manager, "get_data", get_data)
    monkeypatch.setattr(web_engine.database_manager, "get_data_checked", lambda path: (get_data(path, False), True))
    assert call(sio, "get_data", {"path": "plain"}) == {"path": "plain", "data": 5}
    assert received(sio, "get_data") == [{"path": "plain", "data": 5}]
    out = call(sio, "get_data", {"path": "dict", "request_etag": True, "request_id": "r"})
    assert out == {"data": {"v": 1}, "etag": "e", "path": "dict"}
    assert received(sio, "get_data") == [{"data": {"v": 1}, "etag": "e", "path": "dict", "request_id": "r"}]
    assert call(sio, "get_data", {"path": "noetag"}) == {"v": 2, "path": "noetag"}
    assert results["noetag"] == {"v": 2}  # copied, not mutated
    assert seen == [("plain", False), ("dict", True), ("noetag", False)]


def test_get_data_error(engine, sio, monkeypatch):
    monkeypatch.setattr(web_engine.database_manager, "get_data_checked", _boom)
    assert call(sio, "get_data", {"path": "x", "request_id": 9}) is False
    assert received(sio, "get_data") == [{"error": "boom", "path": "x", "request_id": 9}]
    assert call(sio, "get_data", {"path": "x"}) is False
    assert received(sio, "get_data") == [{"error": "boom", "path": "x"}]


@pytest.mark.parametrize("etag", [False, True])
def test_a_failed_read_is_not_answered_as_an_empty_document(engine, sio, monkeypatch, etag):
    monkeypatch.setattr(web_engine.database_manager, "get_data", lambda p, e: {})
    monkeypatch.setattr(web_engine.database_manager, "get_data_checked", lambda p: ({}, False))
    call(sio, "get_data", {"path": "bitcounter/counters", "request_etag": etag})
    assert received(sio, "get_data") == [{"error": "The saved data couldn't be read.", "path": "bitcounter/counters"}]
    monkeypatch.setattr(web_engine.database_manager, "get_data_checked", lambda p: ({}, True))
    call(sio, "get_data", {"path": "bitcounter/counters", "request_etag": etag})
    assert received(sio, "get_data") == [{"path": "bitcounter/counters"}]


def test_get_data_statistics_session(engine, sio, monkeypatch):
    alerts = SimpleNamespace(total_gift_subs=3, total_bits=None, follow_alerts_played=2, new_subs_played=1,
                             resubs_played=4, raids=0, bit_alerts_played=7)
    monkeypatch.setattr(web_engine.statistics_manager, "get_statistics_manager",
                        lambda: SimpleNamespace(data=SimpleNamespace(alerts=alerts)))
    doc = {"total_gift_subs": 3, "total_bits": 0, "follows": 2, "subs": 5, "raids": 0, "cheers": 7}
    assert call(sio, "get_data", {"path": "statistics/session"}) == {"data": doc, "path": "statistics/session"}
    # Snapshot failure falls through to the database.
    monkeypatch.setattr(web_engine.statistics_manager, "get_statistics_manager", _boom)
    monkeypatch.setattr(web_engine.database_manager, "get_data_checked", lambda p: ({"db": True}, True))
    assert call(sio, "get_data", {"path": "statistics/session"}) == {"db": True, "path": "statistics/session"}


def test_get_data_statistics_leaderboard_and_credits(engine, sio, monkeypatch):
    from modules import spore_stats

    seen = []
    monkeypatch.setattr(spore_stats, "handle_path", lambda path: seen.append(path) or {"data": [path], "path": path})
    assert call(sio, "get_data", {"path": "statistics/leaderboard/bits/week/3"}) == {
        "data": ["statistics/leaderboard/bits/week/3"], "path": "statistics/leaderboard/bits/week/3"}
    assert call(sio, "get_data", {"path": "statistics/credits/session", "request_id": 4})["path"] == "statistics/credits/session"
    assert seen == ["statistics/leaderboard/bits/week/3", "statistics/credits/session"]
    # Paths it doesn't own fall through to the database.
    monkeypatch.setattr(spore_stats, "handle_path", lambda path: None)
    monkeypatch.setattr(web_engine.database_manager, "get_data_checked", lambda p: ({"db": True}, True))
    assert call(sio, "get_data", {"path": "statistics/leaderboardish"}) == {"db": True, "path": "statistics/leaderboardish"}


# ------------------------------------------------------------------ alert state manager handlers


class FakeAlertState:
    def __init__(self):
        self.calls = []
        self.update_ok = True
        self.save_ok = True

    def get_alerts_by_type(self, alert_type, include_ranges=True):
        self.calls.append(("by_type", alert_type, include_ranges))
        return {alert_type: {"x": 1}}

    def get_all_alerts(self):
        self.calls.append(("all",))
        return {"all": 1}

    def update_alert_data(self, alert_id, alert_data):
        self.calls.append(("update", alert_id, alert_data))
        return self.update_ok

    def save_alert_by_id(self, alert_id):
        self.calls.append(("save", alert_id))
        return self.save_ok

    def get_stored_alerts(self):
        return {"a1": {}}


@pytest.fixture
def alert_state(monkeypatch):
    fake = FakeAlertState()
    inits = []
    monkeypatch.setattr(web_engine.alertutils, "initialize_alert_state", lambda: inits.append(1))
    monkeypatch.setattr(web_engine.alertutils, "alert_state_manager", fake)
    fake.inits = inits
    return fake


def test_get_alert_state(engine, sio, alert_state):
    assert call(sio, "get_alert_state") == {"all": 1}
    assert received(sio, "alert_state_response") == [{"all": 1}]
    assert call(sio, "get_alert_state", {"alert_type": "bits", "include_ranges": False}) == {"bits": {"x": 1}}
    assert alert_state.calls == [("all",), ("by_type", "bits", False)]
    assert len(alert_state.inits) == 2


def test_get_alert_state_error(engine, sio, alert_state, monkeypatch):
    monkeypatch.setattr(alert_state, "get_all_alerts", _boom)
    assert call(sio, "get_alert_state") == {"error": "boom"}
    assert received(sio, "alert_state_response") == [{"error": "boom"}]


def test_update_alert_data(engine, sio, alert_state):
    assert call(sio, "update_alert_data", {"alert_id": "bits100", "alert_data": {"a": 1}}) == {"success": True}
    alert_state.update_ok = False
    assert call(sio, "update_alert_data", {"alert_id": "b", "alert_data": {}}) == {
        "success": False, "error": "Failed to update alert data"}
    assert call(sio, "update_alert_data", {"alert_id": "b"})["error"].startswith("Invalid data format")
    alert_state.update_alert_data = _boom
    assert call(sio, "update_alert_data", {"alert_id": "b", "alert_data": {}}) == {"success": False, "error": "boom"}


def test_save_alert_by_id(engine, sio, alert_state):
    assert call(sio, "save_alert_by_id", {"alert_id": "subs1"}) == {"success": True}
    alert_state.save_ok = False
    assert call(sio, "save_alert_by_id", {"alert_id": "subs1"}) == {"success": False, "error": "Failed to save alert"}
    assert call(sio, "save_alert_by_id", "junk")["error"] == "Invalid data format: alert_id required"
    alert_state.save_alert_by_id = _boom
    assert call(sio, "save_alert_by_id", {"alert_id": "x"}) == {"success": False, "error": "boom"}


def test_alert_writes_forbidden(engine, sio, alert_state, remote):
    assert call(sio, "update_alert_data", {"alert_id": "b", "alert_data": {}}) == {"success": False, "error": "Forbidden"}
    assert call(sio, "save_alert_by_id", {"alert_id": "b"}) == {"success": False, "error": "Forbidden"}
    assert alert_state.calls == []


def test_get_stored_alerts(engine, sio, alert_state):
    assert call(sio, "get_stored_alerts") == {"a1": {}}
    alert_state.get_stored_alerts = _boom
    assert call(sio, "get_stored_alerts") == {}


# ------------------------------------------------------------------ twitch_api_proxy


class FakeTwitchApi:
    def __init__(self, refresh=False, fail=False):
        self.auth_token = "old"
        self.client_id = "cid"
        self.client_secret = "sec"
        self.refresh_token = "rt"
        self.user_id = "u1"
        self.token_expiry = None
        self._refresh, self._fail = refresh, fail
        self.calls = []

    async def generic_api_call(self, url, method, params, json_data):
        self.calls.append((url, method, params, json_data))
        if self._fail:
            raise RuntimeError("api down")
        if self._refresh:
            self.auth_token = "new-token"
        return {"data": [1]}


class FakeState:
    def __init__(self, twitch=None, save_ok=True):
        self.twitch = twitch
        self.saved = []
        self.save_ok = save_ok
        self.psn = None
        self.spotify = None

    def get_twitch_data(self):
        return self.twitch

    def set_twitch_data(self, data):
        self.saved.append(data)

    def save_changes(self):
        return self.save_ok

    def get_live_psn_data(self):
        return self.psn

    def get_spotify_data(self):
        return self.spotify


@pytest.fixture
def proxy(engine, monkeypatch):
    coros = []
    monkeypatch.setattr(engine, "_submit_twitch_api_coro", coros.append)
    state = FakeState()
    monkeypatch.setattr(dataobjects, "state_manager", state)
    api = FakeTwitchApi()
    monkeypatch.setattr(web_engine, "twitch", SimpleNamespace(twitch_api=api))

    def run():
        for coro in coros:
            asyncio.run(coro)
        coros.clear()
        flush(engine)

    return SimpleNamespace(coros=coros, state=state, api=api, run=run)


HELIX = "https://api.twitch.tv/helix/users"


def _proxy_responses(sio):
    return received(sio, "twitch_api_proxy_response")


def test_twitch_proxy_rejects_bad_input(engine, sio, proxy):
    sio.emit("twitch_api_proxy", {"method": "GET"})
    sio.emit("twitch_api_proxy", {"url": "https://evil.example/x"})
    flush(engine)
    assert _proxy_responses(sio) == [
        {"error": "Invalid data format: 'url' is required.", "success": False},
        {"error": "url must be https://api.twitch.tv/…", "success": False},
    ]
    assert proxy.coros == []


def test_twitch_proxy_not_initialised(engine, sio, proxy, monkeypatch):
    monkeypatch.setattr(web_engine, "twitch", SimpleNamespace(twitch_api=None))
    sio.emit("twitch_api_proxy", {"url": HELIX})
    proxy.run()
    assert _proxy_responses(sio) == [{"error": "Twitch API not initialized.", "success": False}]


@pytest.mark.parametrize("twitch_data", [None, dataobjects.TwitchData(auth_token="", client_id="c"),
                                         dataobjects.TwitchData(auth_token="t", client_id="")])
def test_twitch_proxy_needs_auth(engine, sio, proxy, twitch_data):
    proxy.state.twitch = twitch_data
    sio.emit("twitch_api_proxy", {"url": HELIX})
    proxy.run()
    assert _proxy_responses(sio) == [{"error": "Twitch authentication required.", "success": False}]


def test_twitch_proxy_syncs_tokens_and_calls(engine, sio, proxy):
    proxy.state.twitch = dataobjects.TwitchData(auth_token="tok", client_id="cid2", client_secret="s2",
                                                refresh_token="r2", token_expiry="2030-01-01T00:00:00")
    sio.emit("twitch_api_proxy", {"url": HELIX, "method": "post", "params": {"a": 1}, "json_data": {"b": 2}})
    proxy.run()
    assert proxy.api.calls == [(HELIX, "POST", {"a": 1}, {"b": 2})]
    assert (proxy.api.auth_token, proxy.api.client_id, proxy.api.client_secret, proxy.api.refresh_token) == (
        "tok", "cid2", "s2", "r2")
    assert proxy.api.token_expiry.year == 2030
    assert _proxy_responses(sio) == [{"success": True, "data": {"data": [1]}}]
    assert proxy.state.saved == []


def test_twitch_proxy_bad_expiry(engine, sio, proxy):
    proxy.state.twitch = dataobjects.TwitchData(auth_token="tok", client_id="cid", token_expiry="not-a-date")
    sio.emit("twitch_api_proxy", {"url": HELIX})
    proxy.run()
    assert proxy.api.token_expiry is None
    assert _proxy_responses(sio)[0]["success"] is True


@pytest.mark.parametrize("save_ok", [True, False])
def test_twitch_proxy_persists_refreshed_tokens(engine, sio, proxy, save_ok):
    import datetime as dt

    proxy.state.twitch = dataobjects.TwitchData(auth_token="old", client_id="cid", client_secret="sec",
                                                refresh_token="rt", current_category="Games")
    proxy.state.save_ok = save_ok
    proxy.api._refresh = True
    proxy.api.token_expiry = dt.datetime(2031, 1, 1)
    sio.emit("twitch_api_proxy", {"url": HELIX})
    proxy.run()
    (saved,) = proxy.state.saved
    assert saved["auth_token"] == "new-token" and saved["current_category"] == "Games"
    assert saved["token_expiry"] == "2031-01-01T00:00:00"
    assert _proxy_responses(sio) == [{"success": True, "data": {"data": [1]}}]


def test_twitch_proxy_refresh_sync_failure(engine, sio, proxy):
    proxy.state.twitch = dataobjects.TwitchData(auth_token="old", client_id="cid", client_secret="sec",
                                                refresh_token="rt")
    proxy.api._refresh = True
    proxy.state.set_twitch_data = _boom
    sio.emit("twitch_api_proxy", {"url": HELIX})
    proxy.run()
    assert _proxy_responses(sio) == [{"success": True, "data": {"data": [1]}}]


def test_twitch_proxy_call_failure(engine, sio, proxy):
    proxy.state.twitch = dataobjects.TwitchData(auth_token="old", client_id="cid", client_secret="sec",
                                                refresh_token="rt")
    proxy.api._fail = True
    sio.emit("twitch_api_proxy", {"url": HELIX})
    proxy.run()
    assert _proxy_responses(sio) == [{"error": "api down", "success": False}]


def test_twitch_proxy_submit_failure(engine, sio, proxy, monkeypatch):
    def submit(coro):
        coro.close()
        raise RuntimeError("queue gone")

    monkeypatch.setattr(engine, "_submit_twitch_api_coro", submit)
    sio.emit("twitch_api_proxy", {"url": HELIX})
    flush(engine)
    assert _proxy_responses(sio) == [{"error": "queue gone", "success": False}]


# ------------------------------------------------------------------ PSN


def test_get_psn_data(engine, sio, monkeypatch):
    from modules import psn_service

    state = FakeState()
    monkeypatch.setattr(web_engine, "state_manager", state)
    monkeypatch.setattr(psn_service, "_public_psn_payload", lambda d: {"game": getattr(d, "current_game_name", None)})
    assert call(sio, "get_psn_data") is True
    assert received(sio, "psn_data_update") == [{"game": None}]  # default PSNData
    state.psn = SimpleNamespace(current_game_name="Astro Bot")
    assert call(sio, "get_psn_data", {"x": 1}) is True
    assert received(sio, "psn_data_update") == [{"game": "Astro Bot"}]


def test_get_psn_data_debug_logging_and_error(engine, sio, monkeypatch):
    from modules import psn_service

    state = FakeState()
    state.psn = SimpleNamespace(current_game_name="G")
    monkeypatch.setattr(web_engine, "state_manager", state)
    monkeypatch.setattr(psn_service, "_public_psn_payload", lambda d: {"current_game_name": "G"})
    monkeypatch.setattr(web_engine.logger, "isEnabledFor", lambda level: True)
    assert call(sio, "get_psn_data") is True
    state.psn = None
    assert call(sio, "get_psn_data") is True
    sio.get_received()
    state.get_live_psn_data = _boom
    assert call(sio, "get_psn_data") is False
    assert received(sio, "psn_data_error") == [{"error": "boom"}]


# ------------------------------------------------------------------ pause / mute status


def test_pause_loaded_and_get_pause_status(engine, sio, monkeypatch):
    monkeypatch.setattr(web_engine, "ALERTS_PAUSED", True)
    sio.emit("pause-loaded")
    assert received(sio, "pause_status_update") == [{"paused": True}]
    assert call(sio, "get_pause_status") == {"paused": True}
    assert received(sio, "pause_status_update") == [{"paused": True}]


@pytest.mark.parametrize("paused, event", [(True, "alerts_paused"), (False, "alerts_resumed")])
def test_set_pause_status_broadcasts(engine, sio, sio2, paused, event):
    assert call(sio, "set_pause_status", {"paused": int(paused)}) == {"success": True, "paused": paused}
    assert web_engine.ALERTS_PAUSED is paused
    names = [e["name"] for e in sio2.get_received()]
    assert names == [event, "pause_status_update"]


def test_set_pause_status_invalid_forbidden_error(engine, sio, monkeypatch):
    assert call(sio, "set_pause_status", {"x": 1})["error"] == "Invalid data format: paused boolean required"
    monkeypatch.setattr(web_engine, "set_alerts_paused", _boom)
    assert call(sio, "set_pause_status", {"paused": True}) == {"success": False, "error": "boom"}
    monkeypatch.setattr(web_engine, "_reject_non_localhost_socket", lambda: True)
    assert call(sio, "set_pause_status", {"paused": True}) == {"success": False, "error": "forbidden"}


def test_mute_status(engine, sio, sio2, monkeypatch):
    synced, broadcasts = [], []
    monkeypatch.setattr(web_engine, "_sync_mute_button_state", lambda: synced.append(1))
    monkeypatch.setattr(web_engine, "broadcast_alert_queue_state", lambda force=False: broadcasts.append(1))
    monkeypatch.setattr(web_engine, "ALERTS_MUTED", False)
    assert call(sio, "get_mute_status") == {"muted": False}
    assert received(sio, "mute_status_update") == [{"muted": False}]
    assert call(sio, "set_mute_status", {"muted": 1}) == {"success": True, "muted": True}
    assert web_engine.ALERTS_MUTED is True
    assert received(sio2, "mute_status_update") == [{"muted": True}]
    assert synced == [1] and broadcasts == [1]
    assert call(sio, "set_mute_status", {})["error"] == "Invalid data format: muted boolean required"
    monkeypatch.setattr(web_engine, "_sync_mute_button_state", _boom)
    assert call(sio, "set_mute_status", {"muted": False}) == {"success": False, "error": "boom"}
    monkeypatch.setattr(web_engine, "_reject_non_localhost_socket", lambda: True)
    assert call(sio, "set_mute_status", {"muted": False}) == {"success": False, "error": "forbidden"}


# ------------------------------------------------------------------ giveaway / poll replay


def test_giveaway_and_poll_state(engine, sio, monkeypatch):
    from modules import giveaway_manager, poll_manager

    templates = []
    monkeypatch.setattr(giveaway_manager, "get_giveaway_manager",
                        lambda: SimpleNamespace(get_overlay_state=lambda: {"open": True}))
    monkeypatch.setattr(poll_manager, "get_poll_manager",
                        lambda: SimpleNamespace(get_overlay_state=lambda t: templates.append(t) or {"poll": t}))
    assert call(sio, "giveaway_request_state") == {"open": True}
    assert call(sio, "poll_request_state", {"template": " vote "}) == {"poll": "vote"}
    assert call(sio, "poll_request_state", "junk") == {"poll": ""}
    flush(engine)
    events = sio.get_received()
    assert [(e["name"], e["args"][0]) for e in events] == [
        ("giveaway_sync", {"open": True}), ("poll_sync", {"poll": "vote"}), ("poll_sync", {"poll": ""})]
    monkeypatch.setattr(giveaway_manager, "get_giveaway_manager", _boom)
    monkeypatch.setattr(poll_manager, "get_poll_manager", _boom)
    assert call(sio, "giveaway_request_state") == {}
    assert call(sio, "poll_request_state", {}) == {}


def test_hype_train_state(engine, sio, monkeypatch):
    assert call(sio, "hype_train_request_state") == {"active": False, "ended": False}
    engine.hype_train_status_update(True, {"level": 2, "event_type": "start"})
    assert call(sio, "hype_train_request_state")["level"] == 2
    flush(engine)
    events = {e["name"]: e["args"][0] for e in sio.get_received()}
    assert events["hype_train_active"]["window_seconds"] == 300
    assert events["hype_train_sync"]["active"] is True and events["hype_train_sync"]["seconds_left"] > 290
    monkeypatch.setattr(engine, "_hype_train", None)
    assert call(sio, "hype_train_request_state") == {}


def test_archipelago_backlog_replay(engine, sio, monkeypatch):
    from modules import archipelago_service

    svc = SimpleNamespace(get_backlog=lambda: [{"id": 1, "text": "Mossling sent X to Brightcap"}],
                          snapshot=lambda: {"status": "connected"})
    monkeypatch.setattr(archipelago_service, "get_archipelago_service", lambda: svc)
    payload = {"messages": [{"id": 1, "text": "Mossling sent X to Brightcap"}], "status": {"status": "connected"}}
    assert call(sio, "archipelago_request_backlog") == payload
    flush(engine)
    assert [(e["name"], e["args"][0]) for e in sio.get_received()] == [("archipelago_backlog", payload)]
    monkeypatch.setattr(archipelago_service, "get_archipelago_service", _boom)
    assert call(sio, "archipelago_request_backlog") == {}


def test_prediction_state(engine, sio, monkeypatch):
    import sys
    import types

    templates = []
    fake = types.ModuleType("modules.prediction_manager")
    fake.get_prediction_manager = lambda: SimpleNamespace(
        get_overlay_state=lambda t: templates.append(t) or {"prediction": t})
    monkeypatch.setitem(sys.modules, "modules.prediction_manager", fake)
    assert call(sio, "prediction_request_state", {"template": " predictions "}) == {"prediction": "predictions"}
    assert call(sio, "prediction_request_state", "junk") == {"prediction": ""}
    flush(engine)
    assert [(e["name"], e["args"][0]) for e in sio.get_received()] == [
        ("prediction_sync", {"prediction": "predictions"}), ("prediction_sync", {"prediction": ""})]
    fake.get_prediction_manager = _boom
    assert call(sio, "prediction_request_state", {}) == {}


# ------------------------------------------------------------------ Spotify


@pytest.fixture
def spotify(monkeypatch):
    from modules import spotify as sp

    state = FakeState()
    monkeypatch.setattr(dataobjects, "state_manager", state)
    monkeypatch.setattr(sp, "public_spotify_payload", lambda d: {"track": getattr(d, "track_name", None)})
    return SimpleNamespace(mod=sp, state=state)


def test_get_spotify_data(engine, sio, spotify):
    assert call(sio, "get_spotify_data") is True
    assert received(sio, "spotify_data_update") == [{"track": None}]
    spotify.state.spotify = SimpleNamespace(track_name="Song")
    assert call(sio, "get_spotify_data") is True
    assert received(sio, "spotify_data_update") == [{"track": "Song"}]
    spotify.state.get_spotify_data = _boom
    assert call(sio, "get_spotify_data") is False
    assert received(sio, "spotify_data_error") == [{"error": "boom"}]


def test_spotify_oauth_start(engine, sio, spotify, monkeypatch):
    monkeypatch.setattr(spotify.mod, "trigger_oauth_flow", lambda: "https://accounts.spotify.com/x")
    assert call(sio, "spotify_oauth_start") == {"success": True, "url": "https://accounts.spotify.com/x"}
    assert received(sio, "spotify_oauth_url") == [{"url": "https://accounts.spotify.com/x"}]
    monkeypatch.setattr(spotify.mod, "trigger_oauth_flow", lambda: "")
    assert call(sio, "spotify_oauth_start") == {"success": False, "error": "Failed to generate OAuth URL"}
    assert received(sio, "spotify_oauth_error") == [{"error": "Failed to generate OAuth URL"}]
    monkeypatch.setattr(spotify.mod, "trigger_oauth_flow", _boom)
    assert call(sio, "spotify_oauth_start") == {"success": False, "error": "boom"}
    assert received(sio, "spotify_oauth_error") == [{"error": "boom"}]


def test_spotify_oauth_complete(engine, sio, spotify, monkeypatch):
    codes = []
    monkeypatch.setattr(spotify.mod, "complete_oauth_with_code", lambda c: codes.append(c) or True)
    assert call(sio, "spotify_oauth_complete", {"code": "abc"}) == {"success": True}
    assert received(sio, "spotify_oauth_success") == [{"message": "Successfully connected to Spotify"}]
    assert codes == ["abc"]
    assert call(sio, "spotify_oauth_complete", {}) == {"success": False, "error": "Invalid data format: code required"}
    assert received(sio, "spotify_oauth_error") == [{"error": "Invalid data format: code required"}]
    monkeypatch.setattr(spotify.mod, "complete_oauth_with_code", lambda c: False)
    assert call(sio, "spotify_oauth_complete", {"code": "x"}) == {"success": False,
                                                                 "error": "Failed to complete OAuth flow"}
    monkeypatch.setattr(spotify.mod, "complete_oauth_with_code", _boom)
    assert call(sio, "spotify_oauth_complete", {"code": "x"}) == {"success": False, "error": "boom"}
    assert received(sio, "spotify_oauth_error")[-1] == {"error": "boom"}


def test_update_spotify_settings(engine, sio, spotify, monkeypatch):
    seen = []
    monkeypatch.setattr(spotify.mod, "update_spotify_settings", lambda **kw: seen.append(kw))
    assert call(sio, "update_spotify_settings", {"client_id": "i", "client_secret": "s"}) == {"success": True}
    assert call(sio, "update_spotify_settings", {}) == {"success": True}
    assert seen == [{"client_id": "i", "client_secret": "s"}, {"client_id": "", "client_secret": ""}]
    assert call(sio, "update_spotify_settings", "junk")["error"] == "Invalid data format: dictionary required"
    monkeypatch.setattr(spotify.mod, "update_spotify_settings", _boom)
    assert call(sio, "update_spotify_settings", {}) == {"success": False, "error": "boom"}


def test_get_spotify_status(engine, sio, spotify, monkeypatch):
    monkeypatch.setattr(spotify.mod, "get_spotify_status", lambda: {"status": "connected"})
    assert call(sio, "get_spotify_status") == {"status": "connected"}
    assert received(sio, "spotify_status_update") == [{"status": "connected"}]
    monkeypatch.setattr(spotify.mod, "get_spotify_status", _boom)
    assert call(sio, "get_spotify_status") == {"success": False, "error": "boom"}
    assert received(sio, "spotify_status_error") == [{"error": "boom"}]


# ------------------------------------------------------------------ Twitch data


def test_get_twitch_data_strips_secrets(engine, sio, monkeypatch):
    state = FakeState(twitch=dataobjects.TwitchData(client_id="cid", auth_token="t", refresh_token="r",
                                                    client_secret="s", current_category="Art"))
    monkeypatch.setattr(dataobjects, "state_manager", state)
    assert call(sio, "get_twitch_data") is True
    (payload,) = received(sio, "twitch_data_update")
    assert payload["client_id"] == "cid" and payload["current_category"] == "Art"
    assert payload["auth_token"] == payload["refresh_token"] == payload["client_secret"] == ""
    state.twitch = None
    assert call(sio, "get_twitch_data") is True
    assert received(sio, "twitch_data_update")[0]["client_id"] == ""
    state.get_twitch_data = _boom
    assert call(sio, "get_twitch_data") is False
    assert received(sio, "twitch_data_error") == [{"error": "boom"}]


# ------------------------------------------------------------------ Activity Feed handlers


@pytest.fixture
def feed(monkeypatch):
    mod = types.ModuleType("modules.uiwindows.activity_feed")
    mod.calls = []
    mod._json_ready = lambda value: dict(value, json_ready=True)
    mod.person_rows_payload = lambda user: (mod.calls.append(("rows", user)) or
                                            {"success": True, "user": user, "rows": [{"kind": "follow"}]})
    mod.parse_condensed_historical_hours = lambda raw: int(raw)
    mod.normalize_filter_state = lambda f: dict(f, normalized=True)
    mod.view_manager = SimpleNamespace(load=lambda: {"filters": {"saved": True}},
                                       update=lambda d: dict(d, updated=True))
    mod.build_condensed_overlay_payload = lambda hours, filter_state, search: {
        "hours": hours if hours is not None else 6, "filters": filter_state, "search": search, "groups": []}
    mod.publish_activity_feed_view = lambda to=None: {"view": "list", "to": bool(to)}
    mod.broadcast_feed_settings = lambda to=None: {"font": 14}
    mod.open_feed_settings = lambda: mod.calls.append(("open",))
    monkeypatch.setitem(sys.modules, "modules.uiwindows.activity_feed", mod)
    return mod


def test_activity_feed_person_events(engine, sio, feed):
    assert call(sio, "activity_feed_person_events", {"user": "Ann"}) == {
        "success": True, "user": "Ann", "rows": [{"kind": "follow"}], "json_ready": True}
    call(sio, "activity_feed_person_events", "junk")
    call(sio, "activity_feed_person_events", {})
    assert feed.calls == [("rows", "Ann"), ("rows", ""), ("rows", "")]
    feed.person_rows_payload = _boom
    assert call(sio, "activity_feed_person_events", {"user": "x"}) == {
        "success": False, "user": "", "rows": [], "error": "boom"}


def test_condensed_view_alerts(engine, sio, feed):
    out = call(sio, "get_condensed_view_alerts", {"hours": "4", "filters": {"bits": True}, "search": 12})
    assert out == {"hours": 4, "filters": {"bits": True, "normalized": True}, "search": "12", "groups": []}
    assert received(sio, "condensed_view_alerts") == [out]
    out = call(sio, "get_condensed_view_alerts", {"hours": ""})
    assert out["hours"] == 6 and out["filters"] == {"saved": True} and out["search"] is None
    bad = call(sio, "get_condensed_view_alerts", "junk")
    assert bad == {"success": False, "error": "Invalid data format: dictionary required", "groups": [],
                   "historical_count": 0, "hours": 12}


def test_condensed_view_alerts_error(engine, sio, feed):
    feed.build_condensed_overlay_payload = _boom
    out = call(sio, "get_condensed_view_alerts", {"hours": "3"})
    assert out == {"success": False, "error": "boom", "groups": [], "historical_count": 0, "hours": 3}
    assert received(sio, "condensed_view_alerts") == [out]


def test_activity_feed_view_and_settings(engine, sio, feed):
    assert call(sio, "get_activity_feed_view") == {"success": True, "view": {"view": "list", "to": True}}
    assert call(sio, "set_activity_feed_view", {"mode": "compact"}) == {
        "success": True, "view": {"mode": "compact", "updated": True}}
    assert call(sio, "set_activity_feed_view", "junk")["error"] == "Invalid data format: dictionary required"
    assert call(sio, "get_activity_feed_settings") == {"success": True, "settings": {"font": 14}}
    assert call(sio, "activity_feed_open_settings") == {"success": True}
    assert feed.calls == [("open",)]


def test_activity_feed_handlers_run_off_the_hub(engine, sio, feed):
    """Loading stored alerts / the person scan blocks: never on the gevent hub."""
    offloaded = []

    def run_off_hub(fn, *args):
        offloaded.append(fn)
        return fn(*args)

    engine._run_off_hub = run_off_hub
    assert call(sio, "get_activity_feed_view")["success"] is True
    assert len(offloaded) == 1 and set(offloaded[0].keywords) == {"to"}  # sid captured before leaving the hub
    call(sio, "get_condensed_view_alerts", {"hours": "4", "filters": {"bits": True}})
    assert len(offloaded) == 2  # the person scan too


def test_activity_feed_handler_errors(engine, sio, feed):
    feed.publish_activity_feed_view = _boom
    feed.view_manager = SimpleNamespace(update=_boom)
    feed.broadcast_feed_settings = _boom
    feed.open_feed_settings = _boom
    assert call(sio, "get_activity_feed_view") == {"success": False, "error": "boom"}
    assert received(sio, "activity_feed_view") == [{"success": False, "error": "boom"}]
    assert call(sio, "set_activity_feed_view", {}) == {"success": False, "error": "boom"}
    assert call(sio, "get_activity_feed_settings") == {"success": False, "error": "boom"}
    assert call(sio, "activity_feed_open_settings") == {"success": False, "error": "boom"}


def test_activity_feed_writes_forbidden(engine, sio, feed, remote):
    assert call(sio, "set_activity_feed_view", {}) == {"success": False, "error": "forbidden"}
    assert call(sio, "activity_feed_open_settings") == {"success": False, "error": "forbidden"}
    assert call(sio, "activity_feed_replay_alert", {"alert_id": "a"})["reason"] == "forbidden"
    assert call(sio, "skip_alert") == {"ok": False, "success": False, "reason": "forbidden"}
    assert call(sio, "activity_feed_skip_alert") == {"ok": False, "success": False, "reason": "forbidden"}
    assert call(sio, "force_route_resync") == {"success": False, "error": "Forbidden"}
    assert feed.calls == []


def test_activity_feed_replay_alert(engine, sio, monkeypatch):
    seen = []
    monkeypatch.setattr(web_engine.alertutils, "replay_alert",
                        lambda aid: seen.append(aid) or {"ok": True, "reason": "replayed", "new_alert_id": "n"})
    assert call(sio, "activity_feed_replay_alert", {"alert_id": "a1"}) == {
        "ok": True, "reason": "replayed", "new_alert_id": "n", "success": True}
    monkeypatch.setattr(web_engine.alertutils, "replay_alert", lambda aid: {"ok": False, "reason": "missing"})
    assert call(sio, "activity_feed_replay_alert", "junk") == {"ok": False, "reason": "missing", "success": False,
                                                               "error": "missing"}
    monkeypatch.setattr(web_engine.alertutils, "replay_alert", lambda aid: {"ok": False, "reason": ""})
    assert call(sio, "activity_feed_replay_alert", {})["error"] == "error"
    monkeypatch.setattr(web_engine.alertutils, "replay_alert", _boom)
    assert call(sio, "activity_feed_replay_alert", {"alert_id": "a"}) == {
        "ok": False, "reason": "error", "new_alert_id": None, "success": False, "error": "error"}
    assert seen == ["a1"]


@pytest.mark.parametrize("event, source", [("skip_alert", "skip_alert"), ("activity_feed_skip_alert", "activity_feed")])
def test_skip_handlers(engine, sio, monkeypatch, event, source):
    seen = []
    monkeypatch.setattr(web_engine, "skip_alert_from_payload",
                        lambda data, source="": seen.append((data, source)) or {"ok": True})
    assert call(sio, event, {"alert_id": "x"}) == {"ok": True}
    assert seen == [({"alert_id": "x"}, source)]
    monkeypatch.setattr(web_engine, "skip_alert_from_payload", _boom)
    assert call(sio, event) == {"ok": False, "success": False, "reason": "error"}


# ------------------------------------------------------------------ alert queue / started


def test_get_alert_queue_state(engine, sio, monkeypatch):
    monkeypatch.setattr(web_engine, "get_alert_queue_state", lambda: {"queue": [], "revision": 3})
    assert call(sio, "get_alert_queue_state") == {"queue": [], "revision": 3}
    assert received(sio, web_engine.ALERT_QUEUE_STATE_EVENT) == [{"queue": [], "revision": 3}]
    real = engine.socketio.emit
    monkeypatch.setattr(engine.socketio, "emit",
                        lambda ev, *a, **k: _boom() if ev == web_engine.ALERT_QUEUE_STATE_EVENT else real(ev, *a, **k))
    assert call(sio, "get_alert_queue_state") == {"queue": [], "revision": 3}


def test_alert_started(engine, sio, monkeypatch):
    from modules import alert_processor

    seen = []
    monkeypatch.setattr(alert_processor, "note_current_alert_duration", lambda seq, ms: seen.append((seq, ms)))
    for payload in ("junk", {"queue_seq": "x"}, {"queue_seq": -1}, {}):
        sio.emit("alert_started", payload)
    sio.emit("alert_started", {"queue_seq": "4", "duration_ms": 1500})
    assert seen == [(4, 1500)]
    engine._register_preview_iframe_sid("tok", _sid(engine, sio))
    sio.emit("alert_started", {"queue_seq": 5, "duration_ms": 1})
    assert seen == [(4, 1500)]


# ------------------------------------------------------------------ route info / resync


def test_get_route_info(engine, sio, monkeypatch):
    info = call(sio, "get_route_info")
    assert info["template_routes"] == ["alpha"] and info["total_routes"] == 1
    assert received(sio, "route_info_update") == [info]
    monkeypatch.setattr(engine, "get_registered_template_routes", _boom)
    assert call(sio, "get_route_info") == {"success": False, "error": "boom"}
    assert received(sio, "route_info_error") == [{"success": False, "error": "boom"}]


def test_force_route_resync(engine, sio, sio2, monkeypatch):
    monkeypatch.setattr(engine, "force_route_resync", lambda: True)
    out = call(sio, "force_route_resync")
    assert out["success"] is True and out["message"] == "Route resynchronization completed"
    (done,) = received(sio2, "route_resync_completed")
    assert done["manual_resync"] is True and done["route_info"]["template_routes"] == ["alpha"]
    monkeypatch.setattr(engine, "force_route_resync", lambda: False)
    assert call(sio, "force_route_resync") == {"success": False, "error": "Route resynchronization failed"}
    monkeypatch.setattr(engine, "force_route_resync", _boom)
    assert call(sio, "force_route_resync") == {"success": False, "error": "boom"}


# ------------------------------------------------------------------ chat banner relay


def test_chat_banner_request(engine, sio, monkeypatch):
    from modules import chat_banner

    seen = []
    monkeypatch.setattr(chat_banner, "emit_chat_banner", lambda payload=None: seen.append(payload))
    sio.emit("chat_banner_request", {"text": "hi"})
    sio.emit("chat_banner_request", {"text": "x", "source": "bot"})
    sio.emit("chat_banner_request", "junk")
    assert seen == [{"text": "hi", "source": "template"}, {"text": "x", "source": "bot"}, {"source": "template"}]


# ------------------------------------------------------------------ Advanced JS pop-out relay


def test_spore_js_relay_reaches_the_other_side_only(engine, sio, sio2):
    channel = "abcdef123456"
    sio.emit("spore_js_join", {"channel": channel})
    sio2.emit("spore_js_join", {"channel": channel})
    sio.emit("spore_js_relay", {"channel": channel, "msg": {"type": "hello"}})
    assert received(sio2, "spore_js_relay") == [{"channel": channel, "msg": {"type": "hello"}}]
    assert received(sio, "spore_js_relay") == [], "the sender does not get its own message"


@pytest.mark.parametrize(
    "join, relay",
    [
        ({"channel": "bad!"}, {"channel": "bad!", "msg": {"type": "x"}}),
        ("not a dict", "not a dict"),
        ({"channel": "abcdef123456"}, {"channel": "abcdef123456", "msg": "not a dict"}),
        ({"channel": "abcdef123456"}, {"channel": "zzzzzzzzzzzz", "msg": {"type": "x"}}),
    ],
)
def test_spore_js_relay_ignores_bad_input(engine, sio, sio2, join, relay):
    sio2.emit("spore_js_join", {"channel": "abcdef123456"})
    sio.emit("spore_js_join", join)
    sio.emit("spore_js_relay", relay)
    assert received(sio2, "spore_js_relay") == []


def test_spore_js_relay_drops_oversized_and_unserializable(engine, sio, sio2, monkeypatch):
    from unittest import mock

    sio2.emit("spore_js_join", {"channel": "abcdef123456"})
    sio.emit("spore_js_relay", {"channel": "abcdef123456", "msg": {"text": "x" * (4 * 1024 * 1024 + 1)}})
    assert received(sio2, "spore_js_relay") == []
    monkeypatch.setattr(web_engine.json, "dumps", mock.Mock(side_effect=TypeError))
    sio.emit("spore_js_relay", {"channel": "abcdef123456", "msg": {"type": "x"}})
    assert received(sio2, "spore_js_relay") == []


def test_spore_js_relay_rejects_remote_clients(engine, sio, sio2, monkeypatch):
    sio2.emit("spore_js_join", {"channel": "abcdef123456"})
    monkeypatch.setattr(web_engine, "_reject_non_localhost_socket", lambda: True)
    sio.emit("spore_js_join", {"channel": "abcdef123456"})
    sio.emit("spore_js_relay", {"channel": "abcdef123456", "msg": {"type": "x"}})
    assert received(sio2, "spore_js_relay") == []


def test_qa_request_state_and_controls(engine, sio, monkeypatch):
    from modules import qa_queue

    ops = []
    fake = SimpleNamespace(overlay_state=lambda: {"showing": False},
                           control=lambda op: ops.append(op) or {"ok": True, "op": op})
    monkeypatch.setattr(qa_queue, "get_qa_queue", lambda: fake)
    assert call(sio, "qa_request_state") == {"showing": False}
    flush(engine)
    assert [(e["name"], e["args"][0]) for e in sio.get_received()] == [("qa_update", {"showing": False})]
    assert call(sio, "qa_control", {"op": "next"}) == {"ok": True, "op": "next"}
    assert call(sio, "qa_control", "hide") == {"ok": True, "op": "hide"}
    assert ops == ["next", "hide"]
    monkeypatch.setattr(qa_queue, "get_qa_queue", _boom)
    assert call(sio, "qa_request_state") == {}
    assert call(sio, "qa_control", {"op": "next"}) == {"ok": False, "reason": "error"}


def test_speedrun_state_for_a_new_overlay(engine, sio, monkeypatch):
    from modules import livesplit_service

    monkeypatch.setattr(livesplit_service, "get_livesplit_service", lambda: types.SimpleNamespace(state=lambda: {"phase": "Running"}))
    call(sio, "livesplit_request_state", {})
    flush(engine)
    assert received(sio, "livesplit_state") == [{"phase": "Running"}]


def test_bingo_state_for_a_new_overlay(engine, sio, monkeypatch):
    from modules import bingo

    monkeypatch.setattr(bingo, "get_bingo", lambda: SimpleNamespace(state=lambda: {"state": "open"}))
    call(sio, "bingo_request_state", {})
    flush(engine)
    assert received(sio, "bingo_state") == [{"state": "open"}]


def test_twitch_schedule_and_clips_go_to_the_overlay_that_asked(engine, sio, sio2, monkeypatch):
    from modules import alert_images, twitch_overlay_data as tod

    monkeypatch.setattr(alert_images, "viewer_pictures", lambda platform, names: {names[0]: f"https://{platform}"})
    monkeypatch.setattr(alert_images, "chat_badges", lambda: {"vip": {"1": "https://b"}})
    monkeypatch.setattr(tod, "schedule", lambda fresh=False: {"ok": True, "segments": [fresh]})
    monkeypatch.setattr(tod, "clips", lambda options: {"ok": True, "clips": [options["order"]]})
    monkeypatch.setattr(tod, "video_url", lambda clip: f"https://v/{clip}")
    for event, data, answer, wanted in (
        ("stream_schedule_request", None, "stream_schedule_update", {"ok": True, "segments": [False], "request_id": ""}),
        ("stream_schedule_request", {"fresh": True}, "stream_schedule_update", {"ok": True, "segments": [True], "request_id": ""}),
        ("clip_list_request", {"order": "new", "request_id": "r1"}, "clip_list", {"ok": True, "clips": ["new"], "request_id": "r1"}),
        ("clip_video_request", {"clip_id": "C", "request_id": "r2"}, "clip_video", {"url": "https://v/C", "request_id": "r2"}),
        ("viewer_pictures_request", {"platform": "Kick", "names": ["ann"]}, "viewer_pictures",
         {"platform": "kick", "pictures": {"ann": "https://kick"}, "request_id": ""}),
        ("chat_badges_request", None, "chat_badges", {"badges": {"vip": {"1": "https://b"}}, "request_id": ""}),
    ):
        call(sio, event, data)
        for thread in [t for t in threading.enumerate() if t.name == "OverlayTwitchData"]:
            thread.join(5)
        flush(engine)
        assert received(sio, answer) == [wanted]
    assert sio2.get_received() == []


def test_chat_session_answers_the_overlay_that_asked(engine, sio, sio2, monkeypatch):
    from modules import chat_session

    monkeypatch.setattr(chat_session, "_session", chat_session.ChatSession(lambda: None))
    engine.new_message({"id": "m0", "username": "Ann", "message": "hi"})
    engine.remove_messages(["m0"])
    engine.clear_chat("twitch")
    flush(engine)
    sio.get_received(), sio2.get_received()
    call(sio, "chat_session_request", {"session": "", "alive": False})
    for thread in [t for t in threading.enumerate() if t.name == "ChatSessionAnswer"]:
        thread.join(5)
    flush(engine)
    (answer,) = received(sio, "chat_session")
    assert answer["session"] and answer["sessions"] == [answer["session"]]
    assert [(r["event"], r["data"]) for r in answer["removed"]] == [("remove-messages", ["m0"]), ("clear-chat", {"platform": "twitch"})]
    assert sio2.get_received() == []


def test_live_values_go_to_the_overlay_that_asked(engine, sio, sio2, monkeypatch):
    from modules import overlay_numbers, stream_state

    monkeypatch.setattr(stream_state, "answer", lambda data: {"live": True, "asked": data})
    monkeypatch.setattr(overlay_numbers, "get_channel_numbers", lambda: SimpleNamespace(request=lambda names: {"names": names}))
    monkeypatch.setattr(overlay_numbers, "variables", lambda data: {"values": {"deaths": 3}})
    monkeypatch.setattr(overlay_numbers, "about", lambda: {"accounts": ["twitch"]})
    for event, data, answer, wanted in (
        ("stream_state_request", {"inputs": ["Mic"]}, "stream_state", {"live": True, "asked": {"inputs": ["Mic"]}}),
        ("channel_numbers_request", {"names": ["followers"]}, "channel_numbers", {"names": ["followers"]}),
        ("channel_numbers_request", "junk", "channel_numbers", {"names": None}),
        ("overlay_variables_request", {"names": ["deaths"]}, "overlay_variables", {"values": {"deaths": 3}}),
    ):
        call(sio, event, data)
        flush(engine)
        assert received(sio, answer) == [wanted]
    assert sio2.get_received() == []
    assert engine.app.test_client().get("/api/spore-studio/live-info").get_json() == {"accounts": ["twitch"]}


def test_test_alerts_with_your_own_details(engine, monkeypatch):
    http = engine.app.test_client()
    for event, queued in (("instant_alert", False), ("next_alert", True)):
        body = {"event": event, "alert": {"kind": "raid", "name": "Ann", "amount": 40}}
        made = http.post("/api/spore-studio/test-alert", json=body).get_json()["payload"]
        assert (made["username"], made["raider_count"], "queue_seq" in made) == ("Ann", 40, queued)
    assert http.post("/api/spore-studio/test-alert").get_json()["payload"]["username"]
    sent = []
    monkeypatch.setattr(engine, "_preview_iframe_sid_list", lambda token: ["sid"])
    monkeypatch.setattr(engine, "safe_emit", lambda event, body, to=None: sent.append((event, body, to)))
    body = {"token": "t", "event": "next_alert", "alert": {"kind": "sub", "name": "Ann", "tier": "2"}}
    assert http.post("/api/spore-studio/preview/emit", json=body).get_json() == {"ok": True, "event": "next_alert"}
    event, alert, to = sent[0]
    assert (event, to, alert["username"], alert["tier"]) == ("next_alert", "sid", "Ann", 2)


def test_now_playing_art(engine, monkeypatch):
    from modules import system_media

    monkeypatch.setattr(system_media, "get_system_media", lambda: SimpleNamespace(art=lambda key: b"jpg" if key == "k1" else b""))
    client = engine.app.test_client()
    found = client.get("/now-playing-art/k1")
    assert (found.status_code, found.data, found.headers["Content-Type"]) == (200, b"jpg", "image/jpeg")
    assert client.get("/now-playing-art/old").status_code == 404


def test_minigame_request_state_and_controls(engine, sio, monkeypatch):
    from modules import minigames

    ops = []
    fake = SimpleNamespace(overlay_state=lambda: {"kind": "", "phase": "idle"},
                           control=lambda op: ops.append(op) or {"ok": True})
    monkeypatch.setattr(minigames, "get_minigames", lambda: fake)
    assert call(sio, "minigame_request_state") == {"kind": "", "phase": "idle"}
    flush(engine)
    assert [e["name"] for e in sio.get_received()] == ["minigame_update"]
    assert call(sio, "minigame_control", {"op": "trivia"}) == {"ok": True}
    assert call(sio, "minigame_control", "stop") == {"ok": True}
    assert ops == ["trivia", "stop"]
    monkeypatch.setattr(minigames, "get_minigames", _boom)
    assert call(sio, "minigame_request_state") == {}
    assert call(sio, "minigame_control", {"op": "skip"}) == {"ok": False, "reason": "error"}


def test_obs_switch_scene_from_a_countdown(engine, sio, monkeypatch):
    from modules import obs_service as obs_mod

    calls = []
    fake = SimpleNamespace(is_connected=lambda: True,
                           enqueue_obs_request=lambda op, args: calls.append((op, args)))
    monkeypatch.setattr(obs_mod, "obs_service", fake)
    assert call(sio, "obs_switch_scene", {"scene": " Main "}) == {"ok": True}
    assert calls == [("set_program_scene", {"scene_name": "Main"})]
    assert call(sio, "obs_switch_scene", {"scene": ""}) == {"ok": False, "reason": "no scene"}
    assert call(sio, "obs_switch_scene", "Main") == {"ok": False, "reason": "no scene"}
    fake.is_connected = lambda: False
    assert call(sio, "obs_switch_scene", {"scene": "Main"}) == {"ok": False, "reason": "obs not connected"}
    assert len(calls) == 1


def test_instant_replay_route_and_request(engine, sio, monkeypatch, tmp_path):
    from modules import instant_replay

    clip = tmp_path / "r.mp4"
    clip.write_bytes(b"0123456789")
    token = instant_replay.register(str(clip))
    client = engine.app.test_client()
    resp = client.get(f"/replay/{token}")
    assert resp.status_code == 200 and resp.mimetype == "video/mp4" and resp.data == b"0123456789"
    resp.close()
    ranged = client.get(f"/replay/{token}", headers={"Range": "bytes=2-4"})
    assert ranged.status_code == 206 and ranged.data == b"234"
    ranged.close()
    assert client.get("/replay/unknown").status_code == 404
    modes = []
    monkeypatch.setattr(instant_replay, "trigger_in_background", lambda mode: modes.append(mode))
    assert call(sio, "instant_replay_request", {"mode": "last"}) == {"ok": True}
    assert call(sio, "instant_replay_request") == {"ok": True}
    assert modes == ["last", "save"]


def test_stream_health_request_and_dock_page(engine, sio, monkeypatch):
    from modules import stream_health

    monkeypatch.setattr(stream_health, "get_stream_health", lambda: SimpleNamespace(request=lambda: {"obs": {"cpu": 1}}))
    assert call(sio, "stream_health_request") == {"obs": {"cpu": 1}}
    monkeypatch.setattr(stream_health, "get_stream_health", lambda: (_ for _ in ()).throw(RuntimeError("x")))
    assert call(sio, "stream_health_request") == {}


def test_spotify_control_and_song_state(engine, sio, monkeypatch):
    from modules import song_requests, spotify

    ran = []
    monkeypatch.setattr(spotify, "spotify_control", lambda op, value="": ran.append(op) or (True, "", {}))
    fake = SimpleNamespace(control=lambda op: ran.append(op) or {"ok": True},
                           overlay_state=lambda: {"playing": False, "upcoming": []})
    monkeypatch.setattr(song_requests, "get_song_requests", lambda: fake)

    class T:
        def __init__(self, target, name, daemon):
            self.target = target

        def start(self):
            self.target()

    import modules.web_engine as we

    monkeypatch.setattr(we.threading, "Thread", T)
    assert call(sio, "spotify_control", {"op": "next"}) == {"ok": True}
    assert call(sio, "spotify_control", {"op": "sr_skip"}) == {"ok": True}
    assert call(sio, "spotify_control", {"op": "sr_clear"}) == {"ok": True}
    assert ran == ["next", "skip", "clear_queue"]
    assert call(sio, "song_requests_request_state") == {"playing": False, "upcoming": []}


def test_phone_remote_routes(engine, dirs, monkeypatch):
    from modules import phone_remote as pr

    (dirs.assets / "default_assets").mkdir(exist_ok=True)
    (dirs.assets / "default_assets" / "phone_remote.html").write_text("<html>remote</html>", encoding="utf-8")
    remote = pr.PhoneRemote()
    remote._loaded, remote.enabled, remote.pin, remote.secret = True, False, "123456", "s" * 64
    monkeypatch.setattr(remote, "_save", lambda: True)
    monkeypatch.setattr(remote, "state", lambda: {"paused": False, "groups": []})
    monkeypatch.setattr(remote, "run_action", lambda a: (a == "skip_alert", "done"))
    monkeypatch.setattr(pr, "get_phone_remote", lambda: remote)
    client = engine.app.test_client()
    H = {pr.HEADER: "1"}
    assert client.get("/remote").status_code == 404  # off
    assert client.post("/remote/api/login", json={"pin": "123456"}, headers=H).status_code == 404
    remote.enabled = True
    page = client.get("/remote")
    assert page.status_code == 200 and b"remote" in page.data
    assert page.headers["X-Frame-Options"] == "DENY" and "Access-Control-Allow-Origin" not in page.headers
    assert page.headers["X-Content-Type-Options"] == "nosniff"
    assert "default-src 'none'" in page.headers["Content-Security-Policy"]
    assert client.get("/remote/api/state", headers=H).status_code == 401  # not signed in
    assert client.post("/remote/api/login", json={"pin": "123456"}).status_code == 403  # header missing
    assert client.post("/remote/api/login", json={"pin": "123456"},
                       headers={**H, "Origin": "http://evil.example"}).status_code == 403
    rebind = {**H, "Host": "evil.example:5995", "Origin": "http://evil.example:5995"}
    assert client.post("/remote/api/login", json={"pin": "123456"}, headers=rebind).status_code == 403
    assert client.get("/remote", headers={"Host": "evil.example"}).status_code == 403
    assert client.post("/remote/api/login", json=[1, 2], headers=H).status_code == 401  # not a dict: no crash
    bad = client.post("/remote/api/login", json={"pin": "000000"}, headers=H)
    assert bad.status_code == 401 and bad.get_json()["reason"] == "wrong"
    good = client.post("/remote/api/login", json={"pin": "123456"}, headers=H)
    cookie = good.headers["Set-Cookie"]
    assert good.status_code == 200 and "HttpOnly" in cookie and "SameSite=Strict" in cookie
    assert client.get("/remote/api/state", headers=H).get_json() == {"ok": True, "paused": False, "groups": []}
    assert client.post("/remote/api/action", json={"action": "skip_alert"}, headers=H).get_json() == {
        "ok": True, "message": "done"}
    client.post("/remote/api/logout", headers=H)
    assert client.get("/remote/api/state", headers=H).status_code == 401
    for _ in range(pr.IP_MAX_FAILS):
        client.post("/remote/api/login", json={"pin": "000000"}, headers=H)
    locked = client.post("/remote/api/login", json={"pin": "123456"}, headers=H)
    assert locked.status_code == 429 and locked.get_json()["retry_after"] > 0


@pytest.mark.parametrize("event, payload", [
    ("spotify_control", {"op": "next"}), ("spotify_control", {"op": "sr_skip"}), ("instant_replay_request", {"mode": "save"})])
def test_one_press_runs_once_with_two_open_copies(engine, sio, sio2, monkeypatch, event, payload):
    from modules import instant_replay, song_requests, spotify

    ran = []
    monkeypatch.setattr(spotify, "spotify_control", lambda op, value="": ran.append(op) or (True, "", {}))
    monkeypatch.setattr(song_requests, "get_song_requests",
                        lambda: SimpleNamespace(control=lambda op: ran.append(op) or {"ok": True}))
    monkeypatch.setattr(instant_replay, "trigger_in_background", ran.append)
    assert call(sio, event, payload) == {"ok": True}
    assert call(sio2, event, payload) == {"ok": False, "reason": "double_press"}
    for t in threading.enumerate():
        if t.name == "SpotifyControl":
            t.join(5)
    assert len(ran) == 1


def test_a_stream_deck_key_switches_a_toggle_and_saves_it(engine, dirs, monkeypatch):
    import json

    from modules import streamdeck_pairing

    monkeypatch.setattr(streamdeck_pairing, "request_refusal", lambda *a: None)  # as a paired plugin
    monkeypatch.setattr(engine, "_emit_source_controls_state_update", lambda **k: None)
    (dirs.templates / "deck.html").write_text("<html></html>", encoding="utf-8")
    dirs.configs.mkdir(exist_ok=True)
    config = dirs.configs / "deck.json"
    config.write_text(json.dumps({
        "elements": [{"type": "checkbox", "id": "Show", "label": "Show", "value": True}],
        "dynamic_controls": {"elements": [
            {"type": "toggle", "id": "saved", "action": "show", "value": True,
             "persist": {"target_element_id": "Show", "value_key": "enabled", "value_type": "bool"}},
            {"type": "toggle", "id": "live", "action": "bonus", "value": False}]}}), encoding="utf-8")
    sent = []
    monkeypatch.setattr(engine, "safe_emit", lambda ev, data=None, to=None: sent.append((ev, data)) or True)
    web = engine.app.test_client()

    def press(action):
        sent.clear()
        reply = web.post("/api/streamdeck/template_action",
                         json={"templateName": "deck", "actionName": f"deck_{action}", "actionData": {"control_id": "x"}})
        assert reply.status_code == 200
        return next(d["enabled"] for ev, d in sent if ev == f"deck_{action}")

    on_disk = lambda: json.loads(config.read_text(encoding="utf-8"))["elements"][0]["value"]  # noqa: E731
    assert (press("show"), on_disk()) == (False, False)
    assert (press("show"), on_disk()) == (True, True)
    assert [press("bonus"), press("bonus")] == [True, False]
