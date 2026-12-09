# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Tests for modules/game_tracker/goals.py: cleaning goals, reading their progress from a game,
the public JSON, evaluation into goal events and manual count changes."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pytest  # noqa: E402

from modules.game_tracker import goals as g  # noqa: E402
from modules.game_tracker.goals import GameGoal  # noqa: E402
from modules.game_tracker.models import GOAL_COMPLETED, GOAL_PROGRESS, PSN, STEAM, TrackedGame  # noqa: E402


def psn_game(earned=None, defined=None, progress=0, **kw):
    return TrackedGame(platform=PSN, game_id="NPWR1_00", title="Psn Game", platform_label="PS5",
                       earned=earned or {}, defined=defined or {"bronze": 10, "platinum": 1},
                       progress=progress, **kw)


def steam_game(unlocked=(), total=10, progress=0, **kw):
    return TrackedGame(platform=STEAM, game_id="440", title="Steam Game", platform_label="Steam",
                       unlocked_ids=list(unlocked), total_achievements=total, progress=progress, **kw)


def goal(**kw):
    kw.setdefault("platform", PSN)
    kw.setdefault("game_id", "NPWR1_00")
    return g.clean_goal(GameGoal(**kw))


# --------------------------------------------------------------------------- clean_goal / from_dict


def test_clean_goal_unknown_kind_becomes_manual_and_numbers_are_clamped():
    out = goal(kind="bogus", target="7.9", current=50, name="  Endings  ", order="3.7", last_current=-4)
    assert out.kind == g.MANUAL
    assert out.target == 7 and out.current == 7  # current never passes the target
    assert out.name == "Endings"
    assert out.order == 3 and out.last_current == 0
    assert goal(kind=g.MANUAL, target=10**9).target == g.MAX_TARGET
    assert goal(kind=g.MANUAL, target=0, current=-3).target == 1
    assert goal(kind=g.MANUAL, target=0, current=-3).current == 0
    assert goal(kind=g.MANUAL, target="junk").target == 1


def test_clean_goal_targets_per_kind():
    assert goal(kind=g.COMPLETE, target=50).target == 1
    assert goal(kind=g.UNLOCK, target=50).target == 1
    assert goal(kind=g.PERCENT, target=250).target == 100
    assert goal(kind=g.PERCENT, target=0).target == 1
    assert goal(kind=g.PERCENT, target="nope").target == 100
    assert goal(kind=g.COUNT, target=25).target == 25
    # auto goals never keep a hand-typed count
    assert goal(kind=g.COUNT, target=25, current=10).current == 0


def test_clean_goal_grade_only_for_psn_count_goals():
    assert goal(kind=g.COUNT, grade="GOLD").grade == "gold"
    assert goal(kind=g.COUNT, grade="diamond").grade == ""
    assert goal(kind=g.COUNT, grade="gold", platform=STEAM).grade == ""
    assert goal(kind=g.PERCENT, grade="gold").grade == ""


def test_clean_goal_unlock_fields_kept_only_for_unlock_goals():
    kw = dict(unlock_id="TROPHY_7", unlock_name="Secret", unlock_icon="http://x/i.png", unlocked=1)
    keep = goal(kind=g.UNLOCK, **kw)
    assert (keep.unlock_id, keep.unlock_name, keep.unlock_icon, keep.unlocked) == (
        "TROPHY_7", "Secret", "http://x/i.png", True)
    drop = goal(kind=g.COUNT, **kw)
    assert (drop.unlock_id, drop.unlock_name, drop.unlock_icon, drop.unlocked) == ("", "", "", False)


def test_clean_goal_fills_blank_id_and_created_at(monkeypatch):
    monkeypatch.setattr(g.time, "time", lambda: 1234.0)
    out = goal(id="", created_at=0, completed_at=None)
    assert out.id and len(out.id) == 10
    assert out.created_at == 1234.0 and out.completed_at == 0.0


def test_from_dict_ignores_unknown_keys_and_round_trips():
    original = goal(kind=g.COUNT, target=12, grade="silver", name="Silvers", order=2)
    raw = original.to_dict()
    raw["something_new"] = "ignored"
    back = GameGoal.from_dict(raw)
    assert back == original
    blank = GameGoal.from_dict(None)
    assert blank.kind == g.MANUAL and blank.target == 1 and blank.id


def test_key_and_is_auto():
    assert goal().key == "psn:NPWR1_00"
    assert not goal(kind=g.MANUAL).is_auto
    assert all(goal(kind=k).is_auto for k in g.AUTO_KINDS)


# --------------------------------------------------------------------------- names


@pytest.mark.parametrize("kw, psn_name, steam_name", [
    (dict(kind=g.COMPLETE), "Platinum", "All achievements"),
    (dict(kind=g.COUNT, target=1), "1 trophy", "1 achievement"),
    (dict(kind=g.COUNT, target=1500), "1,500 trophies", "1,500 achievements"),
    (dict(kind=g.PERCENT, target=75), "Reach 75%", "Reach 75%"),
    (dict(kind=g.UNLOCK), "Unlock a trophy", "Unlock an achievement"),
    (dict(kind=g.MANUAL), "Goal", "Goal"),
])
def test_default_name(kw, psn_name, steam_name):
    assert g.default_name(goal(platform=PSN, **kw)) == psn_name
    assert g.default_name(goal(platform=STEAM, **kw)) == steam_name


def test_default_name_grade_and_unlock_name_and_display_name():
    assert g.default_name(goal(kind=g.COUNT, target=3, grade="gold")) == "3 Gold trophies"
    assert g.default_name(goal(kind=g.UNLOCK, unlock_name="Secret Ending")) == "Secret Ending"
    assert g.display_name(goal(kind=g.COMPLETE, name="Plat it")) == "Plat it"
    assert g.display_name(goal(kind=g.COMPLETE)) == "Platinum"


# --------------------------------------------------------------------------- goal_state


def test_manual_state_percent_caps_at_99_until_done():
    s = g.goal_state(goal(kind=g.MANUAL, target=3, current=2), None)
    assert (s.current, s.target, s.pct, s.done) == (2, 3, 66, False)
    s = g.goal_state(goal(kind=g.MANUAL, target=1000, current=999), None)
    assert s.pct == 99 and not s.done
    s = g.goal_state(goal(kind=g.MANUAL, target=5, current=5), psn_game())
    assert (s.pct, s.done) == (100, True)


def test_auto_state_without_the_game_uses_bookkeeping():
    s = g.goal_state(goal(kind=g.COUNT, target=10, last_current=4), None)
    assert (s.current, s.target, s.pct, s.done) == (4, 10, 40, False)
    s = g.goal_state(goal(kind=g.COUNT, target=10, last_current=4, completed_at=55.0), None)
    assert (s.pct, s.done) == (100, True)


def test_complete_state():
    s = g.goal_state(goal(kind=g.COMPLETE), psn_game(progress=100))  # 100% but no platinum yet
    assert (s.current, s.target, s.pct, s.done) == (99, 100, 99, False)
    s = g.goal_state(goal(kind=g.COMPLETE), psn_game(earned={"platinum": 1}, progress=100))
    assert (s.current, s.pct, s.done) == (100, 100, True)
    s = g.goal_state(goal(kind=g.COMPLETE, platform=STEAM), steam_game(unlocked=["a", "b"], total=2))
    assert s.done and s.pct == 100
    s = g.goal_state(goal(kind=g.COMPLETE, platform=STEAM), steam_game(unlocked=["a"], total=4, progress=25))
    assert (s.current, s.done) == (25, False)


def test_count_state_by_grade_on_psn_and_total_on_steam():
    game = psn_game(earned={"bronze": 7, "gold": 2})
    s = g.goal_state(goal(kind=g.COUNT, target=3, grade="gold"), game)
    assert (s.current, s.target, s.pct, s.done) == (2, 3, 66, False)
    s = g.goal_state(goal(kind=g.COUNT, target=9), game)
    assert (s.current, s.done, s.pct) == (9, True, 100)
    s = g.goal_state(goal(kind=g.COUNT, target=4, platform=STEAM), steam_game(unlocked=["a", "b"]))
    assert (s.current, s.pct, s.done) == (2, 50, False)


def test_percent_state():
    s = g.goal_state(goal(kind=g.PERCENT, target=50), psn_game(progress=49))
    assert (s.current, s.target, s.pct, s.done) == (49, 50, 98, False)
    s = g.goal_state(goal(kind=g.PERCENT, target=50), psn_game(progress=60))
    assert s.done and s.pct == 100


def test_unlock_state_reads_the_flag_on_psn_and_the_ids_on_steam():
    assert not g.goal_state(goal(kind=g.UNLOCK, unlock_id="7"), psn_game()).done
    s = g.goal_state(goal(kind=g.UNLOCK, unlock_id="7", unlocked=True), psn_game())
    assert (s.current, s.target, s.pct, s.done) == (1, 1, 100, True)
    steam_goal = goal(kind=g.UNLOCK, platform=STEAM, unlock_id="ACH_WIN")
    assert g.goal_state(steam_goal, steam_game(unlocked=["ACH_WIN"])).done
    assert not g.goal_state(steam_goal, steam_game(unlocked=["OTHER"])).done
    # no achievement picked: never done, even when the game has an empty-named unlock
    assert not g.goal_state(goal(kind=g.UNLOCK, platform=STEAM), steam_game(unlocked=[""])).done


# --------------------------------------------------------------------------- public JSON / summaries


def test_sorted_goals_by_order_then_created_at():
    a = goal(order=1, created_at=5.0, name="a")
    b = goal(order=0, created_at=9.0, name="b")
    c = goal(order=1, created_at=2.0, name="c")
    assert [x.name for x in g.sorted_goals([a, b, c])] == ["b", "c", "a"]


def test_goal_public_fields():
    row = g.goal_public(goal(kind=g.COUNT, target=4, grade="gold", order=2), psn_game(earned={"gold": 1}))
    assert row["kind"] == g.COUNT and row["kind_label"] == "Trophies / achievements"
    assert row["auto"] is True and row["name"] == "4 Gold trophies"
    assert (row["current"], row["target"], row["progress"], row["completed"]) == (1, 4, 25, False)
    assert row["grade"] == "gold" and row["order"] == 2
    assert {"id", "unlock_id", "unlock_name", "unlock_icon", "created_at", "completed_at"} <= set(row)


def test_goals_summary_counts_and_next_goal():
    game = psn_game(earned={"bronze": 3}, progress=30)
    goals = [
        goal(kind=g.MANUAL, name="Done", target=2, current=2, order=0),
        goal(kind=g.COUNT, target=10, order=1),  # 30%
        goal(kind=g.PERCENT, target=60, order=2),  # 50%
    ]
    out = g.goals_summary(goals, game)
    assert [r["name"] for r in out["goals"]] == ["Done", "10 trophies", "Reach 60%"]
    assert out["goals_total"] == 3 and out["goals_done"] == 1
    assert out["goals_progress"] == round((100 + 30 + 50) / 3)
    assert out["goals_complete"] is False
    assert out["next_goal"]["name"] == "Reach 60%"


def test_goals_summary_empty_and_all_done():
    empty = g.goals_summary([], None)
    assert empty == {"goals": [], "goals_total": 0, "goals_done": 0, "goals_progress": 0,
                     "goals_complete": False, "next_goal": None}
    done = g.goals_summary([goal(kind=g.MANUAL, current=1)], None)
    assert done["goals_complete"] is True and done["next_goal"] is None and done["goals_progress"] == 100


def test_game_payload_adds_key_cover_goals_and_speedruns():
    game = psn_game(earned={"bronze": 1})
    runs = ({"id": "r1", "pb": "1:00.00"},)
    out = g.game_payload(game, [goal(kind=g.COUNT, target=2)], runs)
    assert out["key"] == "psn:NPWR1_00"
    assert out["cover"] == "/api/game-tracker/cover/psn/NPWR1_00.jpg"
    assert out["title"] == "Psn Game" and out["goals_total"] == 1
    assert out["speedruns"] == [{"id": "r1", "pb": "1:00.00"}]
    assert g.game_payload(game)["goals"] == [] and g.game_payload(game)["speedruns"] == []


def test_goals_text_for_chat():
    rows = [
        {"kind": g.MANUAL, "name": "Endings", "current": 2, "target": 5, "progress": 40},
        {"kind": g.COUNT, "name": "Kills", "current": 1500, "target": 2000, "progress": 75},
        {"kind": g.COMPLETE, "name": "Platinum", "current": 100, "target": 100, "progress": 100},
    ]
    assert g.goals_text(rows) == "Endings 2/5 (40%), Kills 1,500/2,000 (75%), Platinum (100%)"
    assert g.goals_text([]) == ""


# --------------------------------------------------------------------------- evaluate


def test_evaluate_emits_progress_then_completion():
    game = psn_game(earned={"bronze": 2})
    count = goal(kind=g.COUNT, target=4, name="Four")
    idle = goal(kind=g.PERCENT, target=50)  # 0% and last_current 0: nothing moved
    changed, events = g.evaluate(game, [count, idle], emit=True, now=100.0)
    assert changed == [count] and count.last_current == 2 and count.completed_at == 0.0
    assert len(events) == 1
    ev = events[0]
    assert ev.kind == GOAL_PROGRESS and ev.goal_id == count.id and ev.goal_name == "Four"
    assert (ev.goal_current, ev.goal_target, ev.goal_progress) == (2, 4, 50)
    assert (ev.goals_done, ev.goals_total, ev.ts) == (0, 2, 100.0)
    assert (ev.platform, ev.game_id, ev.game_title, ev.earned) == (PSN, "NPWR1_00", "Psn Game", 2)

    assert g.evaluate(game, [count, idle], emit=True, now=101.0) == ([], [])  # nothing new

    game.earned = {"bronze": 4}
    changed, events = g.evaluate(game, [count, idle], emit=True, now=200.0)
    assert changed == [count] and count.completed_at == 200.0
    assert [e.kind for e in events] == [GOAL_COMPLETED]
    assert events[0].goals_done == 1 and events[0].goal_progress == 100


def test_evaluate_done_goal_climbing_stays_quiet_and_reopen_clears_completion():
    game = psn_game(earned={"bronze": 15})
    count = goal(kind=g.COUNT, target=10, last_current=12, completed_at=50.0)
    changed, events = g.evaluate(game, [count], emit=True, now=60.0)
    assert changed == [count] and count.last_current == 15 and count.completed_at == 50.0
    assert events == []

    game.earned = {"bronze": 3}  # e.g. a progress reset
    changed, events = g.evaluate(game, [count], emit=True, now=70.0)
    assert changed == [count] and count.completed_at == 0.0 and count.last_current == 3
    assert [e.kind for e in events] == [GOAL_PROGRESS]


def test_evaluate_without_emit_or_without_a_game_only_updates_bookkeeping():
    game = psn_game(earned={"bronze": 5})
    count = goal(kind=g.COUNT, target=5)
    changed, events = g.evaluate(game, [count], emit=False, now=10.0)
    assert changed == [count] and count.completed_at == 10.0 and events == []

    manual = goal(kind=g.MANUAL, target=2, current=2)
    changed, events = g.evaluate(None, [manual], emit=True, now=20.0)
    assert changed == [manual] and manual.completed_at == 20.0 and events == []


def test_evaluate_uses_the_clock_when_no_time_given(monkeypatch):
    monkeypatch.setattr(g.time, "time", lambda: 999.0)
    manual = goal(kind=g.MANUAL, current=1)
    g.evaluate(None, [manual], emit=False)
    assert manual.completed_at == 999.0


# --------------------------------------------------------------------------- adjust


@pytest.mark.parametrize("op, amount, start, expected", [
    ("add", 2, 1, 3),
    ("ADD", 1, 1, 2),
    ("add", 50, 1, 5),  # capped at the target
    ("subtract", 1, 3, 2),
    ("subtract", 10, 3, 0),  # never below zero
    ("set", 4, 0, 4),
    ("set", "2.5", 0, 2),
    ("complete", 1, 0, 5),
    ("reset", 1, 4, 0),
    ("add", "junk", 1, 2),  # an unreadable amount counts as 1
])
def test_adjust_manual(op, amount, start, expected):
    m = goal(kind=g.MANUAL, target=5, current=start)
    assert g.adjust(m, op, amount) is True
    assert m.current == expected


def test_adjust_refuses_auto_goals_and_unknown_ops():
    auto = goal(kind=g.COUNT, target=5)
    assert g.adjust(auto, "add", 1) is False and auto.current == 0
    m = goal(kind=g.MANUAL, target=5, current=2)
    assert g.adjust(m, "multiply", 2) is False and m.current == 2
    assert g.adjust(m, None) is False and m.current == 2
