# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Each change is one bus event; settings switch destinations off; one failing destination doesn't stop the rest."""

import pytest

from modules.game_tracker import dispatch as dispatch_mod
from modules.game_tracker.models import PSN, GameEvent, TrackerSettings
from modules.game_tracker.store import GameTrackerStore


@pytest.fixture
def published(monkeypatch):
    from modules import events

    out = []
    monkeypatch.setattr(events, "publish", out.append)
    return out


@pytest.fixture
def targets(monkeypatch):
    """The real event bus, with every destination faked at its end."""
    from types import SimpleNamespace

    from modules import chatbot, chatbot_manager, connector_manager, statistics_manager, web_engine

    seen = {"statistics": [], "chatbot": [], "replies": [], "connectors": [], "overlays": []}
    monkeypatch.setattr(statistics_manager, "get_statistics_manager",
                        lambda: SimpleNamespace(record_game_event=lambda e: seen["statistics"].append(e.kind)))
    monkeypatch.setattr(chatbot_manager, "get_manager", lambda: SimpleNamespace(
        process_event=lambda et, data: seen["chatbot"].append((et.value, data)) or "reply"))
    monkeypatch.setattr(chatbot, "dispatch_process_event_result",
                        lambda result, default_targets=None: seen["replies"].append(default_targets))
    monkeypatch.setattr(connector_manager, "get_manager", lambda: SimpleNamespace(
        is_running=True, _schedule_event_on_connector_loop=lambda d: seen["connectors"].append(d) or True))
    monkeypatch.setattr(web_engine, "web_engine_instance", SimpleNamespace(
        safe_emit=lambda name, data: seen["overlays"].append((name, data))), raising=False)
    return seen


def ev(kind="unlock"):
    return GameEvent(kind=kind, platform=PSN, game_id="NPWR00001_00", game_title="Game", unlock_grade="gold")


def test_every_change_is_one_event_and_history_is_saved(published, tmp_path):
    db = GameTrackerStore(db_path=str(tmp_path / "gt.db"))
    sent = dispatch_mod.dispatch([ev(), ev("completed"), ev("bogus")], TrackerSettings(), db)
    assert [e.kind for e in sent] == ["unlock", "completed"]
    assert [(e.platform, e.kind) for e in published] == [("game_tracker", "unlock"), ("game_tracker", "completed")]
    assert all(set(e.payloads) == {"socket", "stats", "chatbot_events", "connector"} for e in published)
    assert [e.kind for e in db.recent_events(5, kinds=("unlock", "completed"))] == ["completed", "unlock"]


def test_settings_turn_destinations_off(published):
    dispatch_mod.dispatch([ev()], TrackerSettings(record_stats=False, send_events=False))
    assert set(published[0].payloads) == {"socket"}


def test_nothing_to_send():
    assert dispatch_mod.dispatch([], TrackerSettings()) == []


def test_every_destination_gets_the_change_with_one_event_id(targets):
    dispatch_mod.dispatch([ev("milestone")], TrackerSettings())
    assert targets["statistics"] == ["milestone"]
    ((etype, data),) = targets["chatbot"]
    assert etype == "game_milestone" and data["platform"] == PSN and data["source"] == "game_tracker"
    assert targets["replies"] == [["twitch"]]
    (connector,) = targets["connectors"]
    assert (connector["source"], connector["event_type"], connector["game_title"]) == (
        "game_tracker", "game_milestone", "Game")
    ((name, overlay),) = targets["overlays"]
    assert name == "game_tracker_event" and overlay["kind"] == "milestone" and overlay["platform"] == PSN
    assert overlay["event_id"] == connector["event_id"] == data["event_id"]


def test_failing_destination_does_not_stop_others(targets, monkeypatch):
    from types import SimpleNamespace

    from modules import chatbot_manager

    def boom(et, data):
        raise RuntimeError("chatbot down")

    monkeypatch.setattr(chatbot_manager, "get_manager", lambda: SimpleNamespace(process_event=boom))
    dispatch_mod.dispatch([ev(), ev("started")], TrackerSettings())
    assert targets["statistics"] == ["unlock", "started"] and len(targets["connectors"]) == 2


def test_event_type_names():
    assert dispatch_mod.EVENT_TYPES == {
        "unlock": "game_unlock", "completed": "game_completed", "started": "game_started", "milestone": "game_milestone",
        "goal_progress": "game_goal_progress", "goal_completed": "game_goal_completed",
    }
