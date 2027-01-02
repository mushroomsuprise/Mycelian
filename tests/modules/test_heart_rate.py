# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Heart rate: provider parsing, readings and session stats, settings (encrypted secrets),
the crossing trigger, variables and the settings tab status."""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pytest  # noqa: E402

from modules import database_manager, heart_rate_service as hr, reconnect  # noqa: E402
from modules.connector_core import TriggerType  # noqa: E402
from modules.connector_triggers import CONNECTOR_EVENT_TYPES, create_trigger  # noqa: E402


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


@pytest.fixture
def svc(monkeypatch):
    store = {}
    monkeypatch.setattr(database_manager, "set_data", lambda path, data: store.update({path: data}) or True)
    monkeypatch.setattr(database_manager, "get_data_checked", lambda path: (store.get(path), True))
    s = hr.HeartRateService(clock=Clock())
    s.store, s.overlay, s.events = store, [], []
    monkeypatch.setattr(s, "_emit_overlay", lambda snap: s.overlay.append(snap))
    monkeypatch.setattr(s, "_emit_connector", lambda ev: s.events.append(ev))
    monkeypatch.setattr(s, "restart", lambda: None)
    monkeypatch.setattr(hr, "_instance", s)
    return s


def test_parsers():
    assert hr.parse_pulsoid(json.dumps({"measured_at": 1, "data": {"heart_rate": 82}})) == 82
    assert hr.parse_pulsoid("nope") is None and hr.parse_pulsoid(json.dumps({"data": {"heart_rate": 900}})) is None
    assert hr.parse_hyperate(json.dumps({"event": "hr_update", "payload": {"hr": 71.6}})) == 72
    assert hr.parse_hyperate(json.dumps({"event": "phx_reply", "payload": {}})) is None
    assert json.loads(hr.hyperate_join(" ABCD "))["topic"] == "hr:ABCD"
    assert json.loads(hr.hyperate_heartbeat(3)) == {"topic": "phoenix", "event": "heartbeat", "payload": {}, "ref": 3}


def test_readings_stats_and_staleness(svc):
    svc.on_reading(80)
    svc.clock.t += 1
    svc.on_reading(100)
    snap = svc.snapshot()
    assert (snap["bpm"], snap["min"], snap["max"], snap["avg"], snap["connected"]) == (100, 80, 100, 90, True)
    assert svc.events[0]["previous_bpm"] is None and svc.events[1]["previous_bpm"] == 80
    assert svc.overlay[-1]["bpm"] == 100
    svc.clock.t += hr.STALE_AFTER_S + 1
    assert svc.snapshot()["bpm"] is None and svc.variables()["bpm"] == ""
    svc.on_reading(90)
    assert svc.events[-1]["previous_bpm"] is None  # a stale previous reading doesn't count
    assert svc.variables() == {"bpm": "90", "min": "80", "max": "100", "avg": "90"}


def test_overlays_hear_once_when_readings_stop(svc, monkeypatch):
    watches = []
    monkeypatch.setattr(svc, "_watch_stale", watches.append)
    svc.on_reading(80)
    assert watches == [hr.STALE_AFTER_S]
    svc.clock.t += 5
    svc.on_reading(90)
    svc.clock.t += hr.STALE_AFTER_S - 5
    svc._check_stale()  # the second reading is still fresh: wait the rest
    assert watches[-1] == 5 and svc.overlay[-1]["bpm"] == 90
    svc.clock.t += 6
    svc._check_stale()
    svc._check_stale()
    assert [snap["bpm"] for snap in svc.overlay] == [80, 90, None]
    assert len(svc.events) == 2  # connectors and the chatbot only hear real readings
    svc.on_reading(70)
    svc.stop()
    svc.stop()
    assert [snap["bpm"] for snap in svc.overlay] == [80, 90, None, 70, None]


def test_settings_round_trip_encrypts_secrets(svc):
    s = hr.HeartRateSettings(enabled=True, provider="weird", pulsoid_token="tok-123")
    assert svc.save_settings(s) and s.provider == "pulsoid"
    stored = svc.store[hr.DB_PATH]
    assert stored["pulsoid_token"] and stored["pulsoid_token"] != "tok-123"
    again = hr.HeartRateService()
    assert again.load().pulsoid_token == "tok-123" and again.settings.enabled
    assert hr.HeartRateSettings(provider="hyperate", hyperate_api_key="k").credentials_ready() is False
    assert hr.HeartRateSettings(provider="hyperate", hyperate_api_key="k", hyperate_session="S").credentials_ready()


def test_start_needs_settings(svc):
    svc.start()
    assert svc.status == "off" and svc._thread is None
    svc.settings = hr.HeartRateSettings(enabled=True)
    svc.start()
    assert svc.status_detail == "Add your token first"
    assert "access_token=a%2Fb" in svc._url(hr.HeartRateSettings(pulsoid_token="a/b"))
    assert svc._url(hr.HeartRateSettings(provider="hyperate", hyperate_api_key="K")).endswith("token=K")


def test_crossing_trigger():
    above = create_trigger(TriggerType.HEART_RATE, "t", "n", threshold="140", direction="up?")
    assert above.threshold == 140 and above.direction == "above"
    ev = lambda prev, bpm: {"event_type": "heart_rate", "previous_bpm": prev, "bpm": bpm}  # noqa: E731
    assert above.should_trigger(ev(139, 140)) and not above.should_trigger(ev(140, 145))
    assert not above.should_trigger(ev(None, 150)) and not above.should_trigger({"event_type": "x"})
    below = create_trigger(TriggerType.HEART_RATE, "t", "n", threshold=100, direction="below")
    assert below.should_trigger(ev(101, 100)) and not below.should_trigger(ev(99, 98))
    assert "heart_rate" not in CONNECTOR_EVENT_TYPES  # never wakes "Any event" connectors


def test_variables_in_chat_and_connectors(svc):
    svc.on_reading(88)
    from modules.chatbot_core import lookup_template_value
    from modules.connector_placeholders import build_connector_placeholder_context, substitute_connector_placeholders

    assert lookup_template_value("heart_rate.bpm", {}) == (True, "88")
    assert lookup_template_value("heart_rate", {}) == (True, "88")
    ctx = build_connector_placeholder_context({}, {})
    assert substitute_connector_placeholders("{heart_rate.max} BPM", ctx) == "88 BPM"


def test_editor_round_trip():
    from modules.connector_core import Connector
    from modules.uiwindows import connector_editor as ce

    trig = create_trigger(TriggerType.HEART_RATE, "t", "n", threshold=150, direction="below")
    state = ce.state_from_connector(Connector(connector_id="c", name="n", trigger=trig))
    assert state.trigger["threshold"] == 150 and state.trigger["direction"] == "below"


def test_tab_status_parts():
    from modules.uiwindows.tabs.heart_rate_tab import HeartRateTab

    s = hr.HeartRateSettings()
    assert HeartRateTab.status_parts({}, s)[:2] == ("off", "Turned off")
    s.enabled = True
    assert HeartRateTab.status_parts({}, s)[1] == "Not set up"
    s.pulsoid_token = "t"
    assert HeartRateTab.status_parts({"status": "connected", "bpm": 90}, s)[:2] == ("ok", "90 BPM")
    assert HeartRateTab.status_parts({"status": "connected", "bpm": None}, s)[0] == "warn"
    assert HeartRateTab.status_parts({"status": "error", "detail": "bad"}, s)[3] == "bad"


# -- reconnecting ------------------------------------------------------------------------


class FakeStop:
    def __init__(self, rounds):
        self.rounds, self.waits = rounds, []

    def is_set(self):
        return len(self.waits) >= self.rounds

    def wait(self, timeout=None):
        self.waits.append(timeout)
        return self.is_set()


class Refused(Exception):
    status_code = 403


@pytest.mark.parametrize("error, waits, detail", [
    (OSError("network is unreachable"), [2.0, 4.0, 8.0], "network is unreachable"),
    (Refused("Handshake status 403 Forbidden"), [hr.REFUSED_RETRY_S] * 3, "The token was refused"),
])
def test_reconnect_delays(svc, monkeypatch, error, waits, detail):
    monkeypatch.setattr(reconnect.random, "uniform", lambda a, b: 0.0)
    monkeypatch.setattr(hr, "run_websocket", lambda app, stop, **kw: app.on_error(app, error))
    svc._stop = FakeStop(3)
    svc._run()
    assert svc._stop.waits == waits
    assert svc.status == "error" and detail in svc.status_detail


def test_server_that_accepts_then_drops_is_not_hammered(svc, monkeypatch):
    monkeypatch.setattr(reconnect.random, "uniform", lambda a, b: 0.0)
    monkeypatch.setattr(hr, "run_websocket", lambda app, stop, **kw: app.on_open(app))
    svc._stop = FakeStop(3)
    svc._run()
    assert svc._stop.waits == [2.0, 4.0, 8.0]
