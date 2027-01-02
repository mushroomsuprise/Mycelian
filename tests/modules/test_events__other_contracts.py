# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Golden contracts for the other inbound sources: Games Tracker, Archipelago, OBS, Stream Deck,
hotkeys, webhooks and the plain ``emit_event`` helper (Spotify, song requests ...).

See ``_event_contracts``. Captured before these sources moved to the event bus; only
``event_id`` / ``platform`` may be added (and ``source`` / ``timestamp`` on Games Tracker chatbot
data, which every other platform's chatbot data already has).
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from modules import chatbot, connector_integration, connector_manager  # noqa: E402

from _event_contracts import Capture, check_contract  # noqa: E402

READY_LOOP = SimpleNamespace(is_running=lambda: True, is_closed=lambda: False)


@pytest.fixture
def capture(monkeypatch):
    from modules.events import bus as bus_mod

    monkeypatch.setattr(bus_mod, "_bus", None)
    cap = Capture().install(monkeypatch)
    # Old paths queued with run_coroutine_threadsafe(manager.add_event(...), connector loop).
    monkeypatch.setattr(asyncio, "run_coroutine_threadsafe", lambda coro, loop: asyncio.run(coro))
    monkeypatch.setattr(connector_manager, "get_connector_loop", lambda: READY_LOOP)
    monkeypatch.setattr(connector_integration, "get_integration",
                        lambda: SimpleNamespace(manager=connector_manager.get_manager()))
    monkeypatch.setattr(chatbot, "dispatch_process_event_result",
                        lambda result, **kw: cap.add("chatbot_dispatch", kw))
    return cap


def test_game_tracker_contract(capture):
    from modules.game_tracker import dispatch
    from modules.game_tracker.models import GameEvent, TrackerSettings

    event = GameEvent(kind="unlock", platform="steam", game_id="g1", game_title="Celeste", progress=40,
                      earned=4, total=10, unlock_name="Strawberry", unlock_grade="achievement", ts=1.0)
    settings = TrackerSettings()
    settings.record_stats = True
    settings.send_events = True
    dispatch.dispatch([event], settings)
    check_contract("other", "game_tracker_unlock", capture.calls,
                   extra_keys={"chatbot_event": {"source", "timestamp", "unlock_hardcore", "unlock_points"},
                               "connector": {"unlock_hardcore", "unlock_points"},
                               "socket:game_tracker_event": {"unlock_hardcore", "unlock_points"}})


def test_emit_event_contract(capture):
    connector_integration.emit_event("spotify", "spotify_song_changed", {"title": "Song", "artist": "Band"})
    check_contract("other", "spotify_song_changed", capture.calls)


def test_obs_contract(capture, monkeypatch):
    from modules import obs_service, stream_sessions, stream_state

    # Nothing an earlier test left behind: no live platform, no muted input.
    monkeypatch.setattr(stream_state, "_obs", stream_state.ObsSide())
    monkeypatch.setattr(stream_sessions, "get_stream_sessions", lambda: SimpleNamespace(snapshot=dict))
    obs = SimpleNamespace(_connector_loop=READY_LOOP)
    obs_service.ObsServiceImpl._enqueue_connector_event(obs, {
        "event_type": "obs_scene_changed", "scene_name": "Main", "timestamp": 5.0, "source": "obs"})
    check_contract("other", "obs_scene_changed", capture.calls)


def test_streamdeck_contract(capture):
    from modules import streamdeck_plugin_utils as sd

    assert sd.enqueue_streamdeck_connector_event({
        "event_type": "streamdeck_button", "button_id": "b1", "timestamp": 5.0, "source": "streamdeck"}) is True
    check_contract("other", "streamdeck_button", capture.calls)


def test_hotkey_contract(capture, monkeypatch):
    from modules import hotkey_listener as hl

    monkeypatch.setattr(hl.time, "time", lambda: 5.0)
    lis = hl.HotkeyListener()
    lis.hotkey_mappings = {"ctrl+k": ["c1"]}
    lis._on_hotkey_pressed("ctrl+k")
    check_contract("other", "hotkey", capture.calls)


def test_webhook_contract(capture, monkeypatch):
    from modules.connector_core import Connector, TriggerType
    from modules.connector_triggers import create_trigger

    trigger = create_trigger(TriggerType.WEBHOOK, "w", "W", secret_key="k")
    connector = Connector(connector_id="c1", name="Hook", enabled=True, trigger=trigger)
    manager = connector_manager.get_manager()
    manager.get_connector = lambda cid: connector if cid == "c1" else None
    monkeypatch.setattr(connector_integration.time, "time", lambda: 5.0)
    status, body = connector_integration.handle_connector_webhook("c1", "k", {"username": "Ann", "amount": 3})
    assert status == 200 and body["ok"] is True
    check_contract("other", "webhook", capture.calls)


def test_archipelago_contract(capture, monkeypatch):
    from modules import archipelago_service as ap

    monkeypatch.setattr(ap, "render_print_json", lambda packet, ctx, msg_id, now: {
        "id": msg_id, "kind": "item", "text": "Ann sent Bob a Sword", "time": now})
    svc = ap.ArchipelagoService(clock=lambda: 5.0)
    svc.handle_print_json({"cmd": "PrintJSON"})
    check_contract("other", "archipelago_message", capture.calls)


# ---------------------------------------------------------------------- bus behaviour


def test_each_source_event_gets_its_own_id(capture):
    connector_integration.emit_event("spotify", "spotify_song_changed", {"title": "A"})
    connector_integration.emit_event("spotify", "spotify_song_changed", {"title": "A"})  # no platform id: both sent
    first, second = capture.raw["connector"]
    assert len(first["event_id"]) == 26 and first["event_id"] != second["event_id"]


def test_emit_inside_an_event_joins_it(capture):
    from modules.events import Event, event_scope

    ev = Event(platform="twitch", kind="goal_progress")
    with event_scope(ev):
        connector_integration.emit_twitch_event("twitch_goal_progress", {"current": 5})
    assert capture.raw["connector"][0]["event_id"] == ev.event_id


def test_webhook_reply_names_the_event(capture, monkeypatch):
    from modules.connector_core import Connector, TriggerType
    from modules.connector_triggers import create_trigger

    trigger = create_trigger(TriggerType.WEBHOOK, "w", "W", secret_key="k")
    connector = Connector(connector_id="c1", name="Hook", enabled=True, trigger=trigger)
    connector_manager.get_manager().get_connector = lambda cid: connector
    status, body = connector_integration.handle_connector_webhook("c1", "k", {"username": "Ann"})
    assert status == 200 and body["event_id"] == capture.raw["connector"][0]["event_id"]
    status, body = connector_integration.handle_connector_webhook("c1", "k", {"event_id": "order-7"})
    assert body["event_id"] == capture.raw["connector"][1]["event_id"] == "order-7"  # the caller's id wins


def test_archipelago_overlay_message_has_an_event_id(capture, monkeypatch):
    from modules import archipelago_service as ap

    monkeypatch.setattr(ap, "render_print_json", lambda packet, ctx, msg_id, now: {"id": msg_id, "text": "hi"})
    svc = ap.ArchipelagoService(clock=lambda: 5.0)
    svc.handle_print_json({"cmd": "PrintJSON"})
    (msg,) = capture.raw["socket:archipelago_message"]
    assert len(msg["event_id"]) == 26 and svc.get_backlog() == [{"id": 1, "text": "hi"}]
