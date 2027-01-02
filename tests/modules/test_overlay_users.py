# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""modules/overlay_users.py with the real managers: what follows an overlay that gets another name."""

from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

for _path in (str(Path(__file__).resolve().parents[2]), str(Path(__file__).resolve().parent)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

from _stored_state_env import db  # noqa: E402,F401
from test_connector_runs import m  # noqa: E402,F401  (a connector manager on the test database)
from modules import alert_template_ties as ties, alertutils, connector_actions as ca, overlay_users as ou  # noqa: E402
from modules import poll_manager as polls, prediction_manager as predictions  # noqa: E402
from modules.connector_core import ActionType, ComparisonOperator, Connector, TriggerCondition, TriggerType  # noqa: E402
from modules.connector_triggers import create_trigger  # noqa: E402

# ruff: noqa: F811


class Alerts:
    def __init__(self):
        self.saved = {"points": {"r1": {"title": "Wheel", "tied_template": "wheel"}, "r2": {"tied_template": "other"}},
                      "bits": {"bits100": {"tied_template": "wheel", "volume": 7}}}
        self.ok = True

    def get_alerts_by_type(self, alert_type, include_ranges=True):
        return self.saved.get(alert_type, {})

    def save_alert(self, alert_type, alert_id, data, **_kw):
        if self.ok:
            self.saved[alert_type][alert_id] = data
        return self.ok


@pytest.fixture
def alerts(monkeypatch):
    fake = Alerts()
    monkeypatch.setattr(alertutils, "alert_state_manager", fake)
    return fake


@pytest.fixture
def app(db, m, alerts, monkeypatch):
    poll, prediction = polls.PollManager(persist=False), predictions.PredictionManager(persist=False)
    monkeypatch.setattr(polls, "get_poll_manager", lambda: poll)
    monkeypatch.setattr(predictions, "get_prediction_manager", lambda: prediction)
    return SimpleNamespace(connectors=m, alerts=alerts, polls=poll, predictions=prediction)


def connector(cid, *actions, template="wheel", conditions=()):
    trigger = create_trigger(TriggerType.TEMPLATE_OUTPUT, trigger_id=f"t_{cid}", name="t", template=template,
                             conditions=list(conditions))
    return Connector(connector_id=cid, name=cid, trigger=trigger, actions=list(actions))


def action(kind, **fields):
    return ca.create_action(kind, action_id=f"a_{kind.value}", name="a", **fields)


def test_connectors_follow(app):
    spin = action(ActionType.TEMPLATE_CONTROL, template_name="wheel", control_action="spin")
    raw = action(ActionType.WEBSOCKET_EMIT, event_name="wheel_spin")
    other = action(ActionType.TEMPLATE_CONTROL, template_name="wheel two", control_action="spin")
    mine = TriggerCondition("template", ComparisonOperator.EQUAL, "Wheel")
    text = TriggerCondition("message", ComparisonOperator.EQUAL, "wheel")
    app.connectors.add_connector(connector("c", spin, raw, other, conditions=[mine, text]))
    assert ou.rename("wheel", "prizes", {"wheel_spin": "prizes_spin"}) == []
    fresh = type(app.connectors)()  # as after a restart
    fresh.load_connectors()
    got = fresh.get_connector("c")
    assert got.trigger.template == "prizes"
    assert [c.value for c in got.trigger.conditions] == ["prizes", "wheel"]
    assert got.actions[0].template_name == "prizes" and got.actions[1].event_name == "prizes_spin"
    assert got.actions[2].template_name == "wheel two"


def test_connectors_without_the_overlay_arent_saved_again(app, monkeypatch):
    app.connectors.add_connector(connector("c", action(ActionType.WEBSOCKET_EMIT, event_name="x"), template="other"))
    monkeypatch.setattr(app.connectors, "save_connectors", lambda: pytest.fail("saved"))
    assert ou.rename("wheel", "prizes", {}) == []


def test_tied_alerts_follow(app):
    assert ou.rename("wheel", "prizes", {}) == []
    assert app.alerts.saved["points"]["r1"] == {"title": "Wheel", "tied_template": "prizes"}
    assert app.alerts.saved["bits"]["bits100"] == {"tied_template": "prizes", "volume": 7}
    assert app.alerts.saved["points"]["r2"]["tied_template"] == "other"
    assert set(app.alerts.saved) <= set(ties._TIED_TYPES)


def test_a_running_poll_goes_on(app):
    poll = app.polls
    poll.add_category("wheel", "Yes")
    poll.add_category("wheel", "No")
    poll.update_config("wheel", {"duration_seconds": 60})
    assert poll.start_poll("wheel")[0]
    assert ou.rename("wheel", "prizes", {}) == []
    assert poll.get_overlay_state("wheel")["status"] == "idle"
    state = poll.get_overlay_state("prizes")
    assert state["status"] == "open" and 50 < state["remaining_seconds"] <= 60
    assert list(poll._timers) == ["prizes"]
    poll._timer_fired("prizes", poll._generations["prizes"])
    assert poll.get_overlay_state("prizes")["status"] != "open"
    poll.shutdown()


def test_a_prediction_keeps_its_setup_and_runs_on(app):
    manager = app.predictions
    manager.update_config("wheel", title="Win?")
    manager._last_template = "wheel"
    manager._live = {"id": "p", "status": "active", "template": "wheel", "outcomes": [], "title": "Win?"}
    assert ou.rename("wheel", "prizes", {}) == []
    assert manager.get_config("prizes")["title"] == "Win?" and "wheel" not in manager._configs
    assert manager.live_template() == "prizes" and manager._last_template == "prizes"


def test_what_couldnt_follow_is_reported(app, monkeypatch):
    app.alerts.ok = False
    app.connectors._load_failed = True
    monkeypatch.setattr(app.connectors, "_recover_after_failed_load", lambda: False)
    monkeypatch.setattr(app.polls, "rename_template", lambda old, new: 1 / 0)
    assert ou.rename("wheel", "prizes", {}) == ["Connectors", "Alerts", "Polls"]


@pytest.mark.parametrize("name, fixed", [("alerts", True), ("Chat", True), ("ff7", True), ("wheel", False), ("", False)])
def test_overlays_the_app_looks_up_by_name(name, fixed):
    assert ou.has_fixed_name(name) is fixed
