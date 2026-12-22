# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Games Tracker goals outside the tracker: chatbot goal events and lookup variables, connector goal
triggers, outputs and the Update game goal action, ``{games.*}`` backlog totals and the Game panel block."""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from modules import chatbot_core as cc  # noqa: E402
from modules import chatbot_lookups as cl
from modules import chatbot_variables as chv
from modules import connector_actions as ca  # noqa: E402
from modules import connector_core as core
from modules import connector_variables as cv
from modules.chatbot_core import ChatEvent, EventType  # noqa: E402
from modules.connector_core import ActionType, TriggerType  # noqa: E402
from modules.connector_triggers import (  # noqa: E402
    CONNECTOR_EVENT_TYPES,
    create_trigger,
)
from modules.game_tracker import covers  # noqa: E402
from modules.game_tracker import service as gt_service
from modules.game_tracker.models import GameEvent, TrackedGame  # noqa: E402
from modules.game_tracker.store import GameTrackerStore  # noqa: E402
from modules.spore_studio import data_feed_registry as dfr  # noqa: E402
from modules.spore_studio import event_registry, template_codegen
from modules.uiwindows import connector_action_schemas as schemas  # noqa: E402
from modules.uiwindows.connector_editor import ACTION_OUTPUTS  # noqa: E402

GOAL_TYPES = ("game_goal_progress", "game_goal_completed")


def goal_data(**over):
    e = GameEvent(kind="goal_progress", platform="psn", game_id="NPWR1", game_title="Elden Ring", goal_id="g1",
                  goal_name="Get all endings", goal_kind="manual", goal_current=2, goal_target=3, goal_progress=66,
                  goals_done=0, goals_total=2)
    return dict(e.fields_for_events(), **over)


@pytest.fixture
def tracker(tmp_path, monkeypatch):
    monkeypatch.setattr(covers, "request_covers", lambda items: 0)
    monkeypatch.setattr(gt_service, "dispatch", lambda events, settings, store=None: list(events))
    store = GameTrackerStore(db_path=str(tmp_path / "gt.db"))
    store.upsert_games([
        TrackedGame.from_dict(dict(platform="psn", game_id="NPWR22810_00", title="ELDEN RING", platform_label="PS5", progress=78,
                                   earned={"bronze": 30, "gold": 3}, defined={"bronze": 34, "gold": 3, "platinum": 1},
                                   last_played=300.0)),
        TrackedGame.from_dict(dict(platform="steam", game_id="1145360", title="Hades", progress=100, unlocked_ids=["a", "b"],
                                   total_achievements=2, last_played=200.0)),
    ])
    service = gt_service.GameTrackerService(store, psn_client_fn=lambda: None, steam_client_fn=lambda: None, start_delay=0)
    old = gt_service._service
    gt_service.set_service(service)
    yield service
    gt_service.set_service(old)


def run_action(action, event=None, index=1):
    slot: dict = {}
    results: dict = {}
    trigger_data = {"trigger_type": "game_goal_progress", "connector_name": "Test", "action_index": index,
                    "action_results": results}
    token = core._action_problem.set(slot)
    try:
        ok = asyncio.run(action.execute(trigger_data, dict(event or cv.sample_event("game_goal_progress"))))
    finally:
        core._action_problem.reset(token)
    return ok, slot, results


# --------------------------------------------------------------------------- chatbot


def test_chat_goal_events_and_filters():
    for value in GOAL_TYPES:
        ev = ChatEvent(event_type=value)
        assert ev.event_type == EventType(value) and ev.should_trigger(goal_data())
        assert chv.EVENT_INDEX[value]["group"] == "Games"
        keys = {v["key"] for v in chv.event_variables(value)}
        assert {"goal_name", "goal_progress", "goals_remaining", "all_goals_done", "game_title"} <= keys
    ev = ChatEvent(event_type="game_goal_completed", game_goal_game="elden", game_goal_name="endings", game_goal_kind="manual")
    assert ev.should_trigger(goal_data())
    assert not ev.should_trigger(goal_data(game_title="Hades"))
    assert not ev.should_trigger(goal_data(goal_name="Platinum"))
    assert not ev.should_trigger(goal_data(goal_type="count"))
    auto = ChatEvent(event_type="game_goal_progress", game_goal_kind="auto")
    assert auto.should_trigger(goal_data(goal_type="percent")) and not auto.should_trigger(goal_data())
    saved = ChatEvent.from_dict(ev.to_dict())
    assert (saved.game_goal_game, saved.game_goal_name, saved.game_goal_kind) == ("elden", "endings", "manual")
    assert ChatEvent(event_type="game_goal_progress", game_goal_kind="weird").game_goal_kind == "any"


@pytest.mark.parametrize("value", GOAL_TYPES)
def test_chat_goal_samples_pass_their_own_filters(value):
    ev = ChatEvent(event_type=value, game_goal_game="Hades", game_goal_kind="auto", game_platform="steam")
    data = chv.sample_data("event", EventType(value), ev)
    assert ev.should_trigger(data)
    assert data["goal_completed"] is (value == "game_goal_completed")


def test_games_backlog_values(tracker):
    tracker.add_goal("psn", "NPWR22810_00", kind="manual", name="Get all endings", target=3)
    tracker.add_goal("steam", "1145360", kind="complete")
    assert cc.get_games_value("backlog.count") == "2"
    assert cc.get_games_value("backlog.active") == "1"
    assert (cc.get_games_value("goals.total"), cc.get_games_value("goals.done"), cc.get_games_value("goals.active")) == ("2", "1", "1")
    catalog = {v["key"] for v in chv.GAMES_VARIABLES}
    assert {"games.backlog.count", "games.goals.done"} <= catalog


def test_chat_lookup_goal_variables(tracker):
    tracker.add_goal("psn", "NPWR22810_00", kind="manual", name="Get all endings", target=5, current=2)
    tracker.add_goal("psn", "NPWR22810_00", kind="complete")
    out = asyncio.run(cl._game_progress({"platform": "any"}, {"command_message": "elden"}, "command",
                                        cl.get_lookup("game_progress")))
    assert out["game_goals"] == "Get all endings 2/5 (40%), Platinum (78%)"
    assert (out["game_goals_done"], out["game_goals_total"], out["game_goals_progress"]) == ("0", "2", "59")
    assert (out["game_goal_next"], out["game_goal_next_progress"]) == ("Platinum", "78")
    assert (out["game_goal_1_name"], out["game_goal_1_current"], out["game_goal_1_target"], out["game_goal_1_done"]) == (
        "Get all endings", "2", "5", "no")
    assert out["game_goal_3_name"] == "" and "game_goal_10_done" in out
    empty = cl.game_lookup_variables(None, "nope")
    assert empty["game_goals"] == "no goals" and empty["game_goals_total"] == "0"


# --------------------------------------------------------------------------- connectors


@pytest.mark.parametrize("value", GOAL_TYPES)
def test_goal_triggers(value):
    trigger = create_trigger(TriggerType(value), "t", "T")
    assert trigger.should_trigger(cv.sample_event(value))
    other = next(v for v in GOAL_TYPES if v != value)
    assert not trigger.should_trigger(cv.sample_event(other))
    assert value in CONNECTOR_EVENT_TYPES and cv.trigger_info(value)["group"] == "Games"
    assert cv.CONDITION_FIELDS[value] and cv.variables_for(value)
    filtered = create_trigger(TriggerType(value), "t", "T", game="hades", goal="all", goal_kind="auto", platform="steam")
    event = dict(cv.sample_event(value), event_type=value)
    assert not filtered.should_trigger(event)
    assert filtered.should_trigger(cv.sample_event(value, filtered))  # the sample follows the filters


def test_goal_trigger_round_trips_through_the_manager():
    from modules.connector_manager import ConnectorManager

    trigger = create_trigger(TriggerType.GAME_GOAL_COMPLETED, "t", "T", game="Elden", goal="endings", goal_kind="manual")
    data = ConnectorManager._serialize_trigger(None, trigger)
    assert (data["game"], data["goal"], data["goal_kind"]) == ("Elden", "endings", "manual")
    assert "_EVENT" not in data


def test_game_lookup_outputs_goals(tracker):
    tracker.add_goal("psn", "NPWR22810_00", kind="manual", name="Get all endings", target=5, current=2)
    action = ca.create_action(ActionType.GAME_LOOKUP, "a", "Lookup", game="elden")
    ok, _slot, results = run_action(action)
    out = results["1"]
    assert ok and out["goals"] == "Get all endings 2/5 (40%)" and out["goals_total"] == "1"
    assert out["goal_1_name"] == "Get all endings" and out["goal_next"] == "Get all endings"


def test_goal_update_action(tracker):
    tracker.add_goal("psn", "NPWR22810_00", kind="manual", name="Get all endings", target=3)
    action = ca.create_action(ActionType.GAME_GOAL_UPDATE, "a", "Bump", game="{game_title}", goal="endings",
                              operation="add", amount="{amount}")
    ok, slot, results = run_action(action, dict(cv.sample_event("game_goal_progress"), game_title="Elden Ring", amount=2), index=2)
    assert ok and slot == {}
    out = results["2"]
    assert (out["goal_name"], out["goal_current"], out["goal_target"], out["goal_completed"]) == ("Get all endings", 2, 3, "no")
    ok, _slot, results = run_action(ca.create_action(ActionType.GAME_GOAL_UPDATE, "a", "Done", game="elden", operation="complete"))
    assert ok and results["1"]["goal_completed"] == "yes" and results["1"]["goals_done"] == 1


def test_goal_update_action_problems(tracker):
    tracker.add_goal("steam", "1145360", kind="percent", target=50)
    ok, slot, _ = run_action(ca.create_action(ActionType.GAME_GOAL_UPDATE, "a", "x", game="hades", goal="reach"))
    assert not ok and "can't be changed" in slot["reason"]
    ok, slot, _ = run_action(ca.create_action(ActionType.GAME_GOAL_UPDATE, "a", "x", game="nothing like it"))
    assert not ok and "No game" in slot["reason"]
    ok, slot, _ = run_action(ca.create_action(ActionType.GAME_GOAL_UPDATE, "a", "x", game="elden"))
    assert not ok and "no open manual goal" in slot["reason"]
    ok, slot, _ = run_action(ca.create_action(ActionType.GAME_GOAL_UPDATE, "a", "x", game="elden", amount="lots"))
    assert not ok and "isn't a number" in slot["reason"]
    assert ca.create_action(ActionType.GAME_GOAL_UPDATE, "a", "x", operation="explode").operation == "add"


def test_goal_update_action_spec():
    spec = schemas.spec_for("game_goal_update")
    assert spec is not None and spec.group == "Games"
    assert {f.key for f in spec.fields} == {"game", "platform", "goal", "operation", "amount"}
    amount = next(f for f in spec.fields if f.key == "amount")
    assert amount.visible({"operation": "set"}) and not amount.visible({"operation": "complete"})
    assert schemas.summarize("game_goal_update", {"goal": "Endings", "game": "Elden", "operation": "add", "amount": "2"}) == "Endings (Elden) +2"
    assert schemas.summarize("game_goal_update", {"operation": "complete"}) == "next manual goal (latest game) done"
    assert {k for k, _ in ACTION_OUTPUTS["game_goal_update"]} >= {"goal_name", "goal_current", "goal_completed"}


# --------------------------------------------------------------------------- Spore Studio


def test_game_panel_registered():
    assert "game_panel" in dfr.BLOCK_TYPES
    assert dfr.DEFAULT_TARGET["game_panel"] == "repaint"
    assert "repaint" in dfr.target_ids_for("game_panel")
    for name in ("game_tracker_game", "game_tracker_games"):
        assert event_registry.get_event(name)
    kinds = next(f for f in event_registry.get_event("game_tracker_event")["payload"] if f["key"] == "kind")["examples"]
    assert "goal_completed" in kinds


def test_game_panel_codegen():
    element = {"id": "gp1", "type": "game_panel", "props": {"game_source": "selected",
                                                              "game_keys": ["psn:NPWR22810_00", "steam:440"],
                                                              "rotate_seconds": 7, "show_goals": False}}
    html = template_codegen._render_widget_element(element, eid="gp1", etype="game_panel", style="", classes="spore-el",
                                                    hidden_attr="", anim_attrs="")
    assert 'data-spore-type="game_panel"' in html and 'class="spore-gp-host"' in html
    assert "psn:NPWR22810_00,steam:440" in html
    assert 'gp1_rotate_seconds|default(7)' in html
    assert 'gp1_show_goals|default("false")' in html
    assert 'data-spore-game-auto="{{ gp1_auto_size|default("true")|string|lower }}"' in html
    assert 'data-spore-game-speedrun="{{ gp1_show_speedrun|default("true")|string|lower }}"' in html
    from modules.spore_studio.behavior_blocks import WIDGET_CSS

    assert "spore-gp-" not in WIDGET_CSS  # the card's styles come from game_panel.js, shared with the editor
    fields = [f[0] for f in template_codegen._WIDGET_CONFIG_FIELDS["game_panel"]]
    assert {"game_source", "game_keys", "rotate_seconds", "show_goals"} <= set(fields)
