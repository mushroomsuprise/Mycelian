# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""connector_triggers: every trigger class, timer/schedule/hotkey/streamdeck rules, weekday
normalizing, schedule parsing and the trigger factory."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from datetime import datetime
from types import SimpleNamespace

import pytest

from modules import connector_triggers as ct
from modules.connector_core import ComparisonOperator as Op, TriggerCondition, TriggerType

SIMPLE = [
    (TriggerType.TWITCH_BITS, "twitch_bits"),
    (TriggerType.TWITCH_SUB, "twitch_sub"),
    (TriggerType.TWITCH_RESUB, "twitch_resub"),
    (TriggerType.TWITCH_GIFTSUB, "twitch_giftsub"),
    (TriggerType.TWITCH_FOLLOW, "twitch_follow"),
    (TriggerType.TWITCH_RAID, "twitch_raid"),
    (TriggerType.TWITCH_POINTS, "twitch_points"),
    (TriggerType.TWITCH_CHAT_MESSAGE, "twitch_chat_message"),
    (TriggerType.TWITCH_HYPE_TRAIN_START, "twitch_hype_train_start"),
    (TriggerType.TWITCH_HYPE_TRAIN_END, "twitch_hype_train_end"),
    (TriggerType.TWITCH_STREAM_ONLINE, "twitch_stream_online"),
    (TriggerType.TWITCH_STREAM_OFFLINE, "twitch_stream_offline"),
    (TriggerType.YOUTUBE_CHAT_MESSAGE, "youtube_chat_message"),
    (TriggerType.YOUTUBE_MEMBER, "youtube_member"),
    (TriggerType.YOUTUBE_MEMBER_MILESTONE, "youtube_member_milestone"),
    (TriggerType.YOUTUBE_GIFT_MEMBERSHIP, "youtube_gift_membership"),
    (TriggerType.YOUTUBE_SUPERCHAT, "youtube_superchat"),
    (TriggerType.YOUTUBE_SUPERSTICKER, "youtube_supersticker"),
    (TriggerType.DONATION, "donation"),
    (TriggerType.WEBHOOK, "webhook"),
    (TriggerType.OBS_SCENE_CHANGED, "obs_scene_changed"),
    (TriggerType.OBS_STREAM_STATE, "obs_stream_state"),
    (TriggerType.OBS_RECORD_STATE, "obs_record_state"),
    (TriggerType.OBS_INPUT_MUTE, "obs_input_mute"),
    (TriggerType.OBS_REPLAY_SAVED, "obs_replay_saved"),
    (TriggerType.TWITCH_CHARITY_DONATION, "twitch_charity_donation"),
    (TriggerType.TWITCH_CHARITY_PROGRESS, "twitch_charity_progress"),
    (TriggerType.TWITCH_SHIELD_MODE, "twitch_shield_mode"),
    (TriggerType.TWITCH_BAN, "twitch_ban"),
    (TriggerType.TWITCH_UNBAN, "twitch_unban"),
    (TriggerType.TWITCH_VIP_CHANGE, "twitch_vip_change"),
    (TriggerType.TWITCH_MOD_CHANGE, "twitch_mod_change"),
]

AMOUNT_OVER_5 = [TriggerCondition(field="amount", operator=Op.GREATER_THAN, value=5)]


@pytest.mark.parametrize("trigger_type,event_type", SIMPLE, ids=[s[1] for s in SIMPLE])
def test_simple_triggers(trigger_type, event_type):
    t = ct.create_trigger(trigger_type, "t", "n", conditions=list(AMOUNT_OVER_5))
    assert t.trigger_type == trigger_type
    assert t.should_trigger({"event_type": event_type, "amount": 10})
    assert not t.should_trigger({"event_type": event_type, "amount": 1})
    assert not t.should_trigger({"event_type": "something_else", "amount": 10})


def test_timer_trigger():
    t = ct.create_trigger(TriggerType.TIMER, "tid", "n", interval_seconds="0.4")
    assert t.interval_seconds == 1
    assert ct.create_trigger(TriggerType.TIMER, "tid", "n", interval_seconds="x").interval_seconds == 60
    assert ct.create_trigger(TriggerType.TIMER, "tid", "n", interval_seconds=None).interval_seconds == 60
    assert t.should_trigger({"event_type": "timer", "timer_id": "tid"})
    assert t.should_trigger({"event_type": "timer", "timer_id": "test", "source": "test"})
    # "test" is only a stand-in during a test run, not for live timer events.
    assert not t.should_trigger({"event_type": "timer", "timer_id": "test"})
    assert t.should_trigger({"event_type": "timer"})
    assert not t.should_trigger({"event_type": "timer", "timer_id": "other"})
    assert not t.should_trigger({"event_type": "schedule"})
    t.trigger_id = ""
    assert t.should_trigger({"event_type": "timer", "timer_id": "other"})


def test_schedule_trigger():
    t = ct.create_trigger(TriggerType.SCHEDULE, "sid", "n", specific_time="10:30", days_of_week=["mon", "6"])
    assert t.days_of_week == [0, 6]
    assert t.should_trigger({"event_type": "schedule", "trigger_id": "sid"})
    assert t.should_trigger({"event_type": "schedule"})
    assert not t.should_trigger({"event_type": "schedule", "trigger_id": "other"})
    assert not t.should_trigger({"event_type": "timer"})


@pytest.mark.parametrize(
    "days,expected",
    [(None, []), ("", []), ("tues", [1]), (3, [3]), ([True, 2.0, "Sunday", " 4 ", "x", 9, -1, 2], [2, 4, 6]),
     (5.5, []), (("fri", "FRI"), [4])],
)
def test_normalize_days_of_week(days, expected):
    assert ct.normalize_days_of_week(days) == expected


@pytest.mark.parametrize(
    "specific,pattern,expected",
    [
        ("10:30", "", (10, 30)),
        ("", "15 8 * * *", (8, 15)),
        ("", "99 8 * * *", None),
        ("", "x 8 * * *", None),
        ("7:05 pm", "", (7, 5)),
        ("25:00", "", None),
        ("ab:cd", "", None),
        ("", "", None),
        ("noon", "5 6 * * *", (6, 5)),
        ("", "1 2 3:4 * *", (2, 1)),
    ],
)
def test_parse_schedule_hhmm(specific, pattern, expected):
    trig = SimpleNamespace(specific_time=specific, schedule_pattern=pattern)
    assert ct.parse_schedule_hhmm(trig) == expected


def test_parse_schedule_hhmm_none_values():
    assert ct.parse_schedule_hhmm(SimpleNamespace(specific_time=None, schedule_pattern=None)) is None
    assert ct.parse_schedule_hhmm(object()) is None


def test_schedule_is_due():
    trig = SimpleNamespace(specific_time="10:30", schedule_pattern="", days_of_week=[])
    monday_1030 = datetime(2026, 10, 26, 10, 30)
    assert ct.schedule_is_due(trig, monday_1030)
    assert not ct.schedule_is_due(trig, datetime(2026, 10, 26, 10, 31))
    assert not ct.schedule_is_due(trig, datetime(2026, 10, 26, 11, 30))
    trig.days_of_week = ["tue"]
    assert not ct.schedule_is_due(trig, monday_1030)
    trig.days_of_week = [0]
    assert ct.schedule_is_due(trig, monday_1030)
    assert not ct.schedule_is_due(SimpleNamespace(specific_time="", schedule_pattern=""), monday_1030)


def test_hotkey_trigger_parsing_and_combo():
    t = ct.create_trigger(TriggerType.HOTKEY, "h", "n", key_combination="Ctrl + Shift + F")
    assert t.modifiers == ["ctrl", "shift"] and t.key_code == "f"
    assert t.combo() == "ctrl+shift+f"
    built = ct.create_trigger(TriggerType.HOTKEY, "h", "n", modifiers=["alt"], key_code="f5")
    assert built.combo() == "alt+f5" and built.modifiers == ["alt"]
    blank = ct.create_trigger(TriggerType.HOTKEY, "h", "n", modifiers=None)
    assert blank.modifiers == [] and blank.combo() == ""
    blank.key_combination = ""
    blank.modifiers, blank.key_code = ["x"], "y"
    blank._parse_key_combination()
    assert blank.modifiers == [] and blank.key_code == ""
    keep = ct.create_trigger(TriggerType.HOTKEY, "h", "n", key_combination="ctrl+a", key_code="b")
    assert keep.key_code == "b"


def test_hotkey_trigger_should_trigger():
    t = ct.create_trigger(TriggerType.HOTKEY, "h", "n", key_combination="ctrl+shift+f")
    assert t.should_trigger({"event_type": "hotkey", "combo": "Shift+Ctrl+F"})
    assert t.should_trigger({"event_type": "hotkey", "modifiers": ["ctrl", "shift"], "key_code": "f"})
    assert not t.should_trigger({"event_type": "hotkey", "combo": "ctrl+f"})
    assert not t.should_trigger({"event_type": "webhook", "combo": "ctrl+shift+f"})
    assert not ct.create_trigger(TriggerType.HOTKEY, "h", "n").should_trigger({"event_type": "hotkey"})
    gated = ct.create_trigger(TriggerType.HOTKEY, "h", "n", key_combination="f1",
                              conditions=[TriggerCondition(field="x", operator=Op.EQUAL, value=1)])
    assert not gated.should_trigger({"event_type": "hotkey", "combo": "f1"})
    assert gated.should_trigger({"event_type": "hotkey", "combo": "f1", "x": 1})


def test_streamdeck_trigger():
    t = ct.create_trigger(TriggerType.STREAMDECK, "s", "n", connector_id="c1")
    assert t.should_trigger({"event_type": "streamdeck", "connector_id": "c1"})
    assert not t.should_trigger({"event_type": "streamdeck", "connector_id": "c2"})
    assert not t.should_trigger({"event_type": "hotkey", "connector_id": "c1"})
    assert not ct.create_trigger(TriggerType.STREAMDECK, "s", "n").should_trigger(
        {"event_type": "streamdeck", "connector_id": ""})


def test_any_trigger():
    t = ct.create_trigger(TriggerType.ANY, "a", "n")
    for event_type in ct.CONNECTOR_EVENT_TYPES:
        assert t.should_trigger({"event_type": event_type})
    assert not t.should_trigger({"event_type": "internal"})
    assert not t.should_trigger({"event_type": "timer", "internal_tick": True})


def test_create_trigger_every_type_and_unknown():
    for tt in TriggerType:
        t = ct.create_trigger(tt, "id", "nm", foreign_key=1)
        assert t.trigger_type == tt and t.trigger_id == "id" and not hasattr(t, "foreign_key")
    with pytest.raises(ValueError):
        ct.create_trigger("nope", "id", "n")


@pytest.mark.parametrize("tt,event", [(TriggerType.OBS_STREAM_STATE, "obs_stream_state"),
                                      (TriggerType.OBS_RECORD_STATE, "obs_record_state")])
def test_obs_output_triggers_skip_in_between_steps(tt, event):
    t = ct.create_trigger(tt, "o", "n")
    step = lambda s: {"event_type": event, "output_state": f"OBS_WEBSOCKET_OUTPUT_{s}"}  # noqa: E731
    assert [s for s in ("STARTING", "STARTED", "STOPPING", "STOPPED", "RECONNECTING", "RECONNECTED", "PAUSED")
            if t.should_trigger(step(s))] == ["STARTED", "STOPPED", "PAUSED"]
    every = ct.create_trigger(tt, "o", "n", include_transitions=True)
    assert every.should_trigger(step("STARTING")) and every.should_trigger({"event_type": event})


def test_any_trigger_skips_per_connector_events():
    t = ct.create_trigger(TriggerType.ANY, "a", "n")
    for event_type in ("timer", "schedule", "webhook", "hotkey", "streamdeck"):
        assert not t.should_trigger({"event_type": event_type})


# ------------------------------------------------------------------ newer triggers


@pytest.mark.parametrize("event_type", [t for t in ct.SIMPLE_TRIGGER_TYPES if not t.startswith("kick_")])
def test_simple_triggers_fire_only_for_their_event(event_type):
    trig = ct.create_trigger(TriggerType(event_type), "t", "n")
    assert type(trig).__name__.endswith("Trigger") and trig.trigger_type == TriggerType(event_type)
    assert trig.should_trigger({"event_type": event_type})
    assert not trig.should_trigger({"event_type": "twitch_bits"})
    trig.conditions = [TriggerCondition(field="username", operator=Op.EQUAL, value="Ann")]
    assert trig.should_trigger({"event_type": event_type, "username": "Ann"})
    assert not trig.should_trigger({"event_type": event_type, "username": "Bo"})


def test_platform_names_still_point_at_the_generated_triggers():
    assert ct.PLATFORM_TRIGGERS is ct.SIMPLE_TRIGGERS
    assert "kick_follow" in ct.PLATFORM_TRIGGER_TYPES and hasattr(ct, "GiveawayWinnerTrigger")


def test_template_output_trigger_filters_by_template_and_result():
    trig = ct.create_trigger(TriggerType.TEMPLATE_OUTPUT, "t", "n")
    event = {"event_type": "template_output", "template": "Giveaway Wheel", "output": "wheel_result", "value": "Sub"}
    assert trig.should_trigger(event)
    trig.template = "giveaway wheel"
    assert trig.should_trigger(event)
    trig.output = "timer_finished"
    assert not trig.should_trigger(event)
    trig.output = "wheel_result"
    trig.template = "Other"
    assert not trig.should_trigger(event)
    assert not trig.should_trigger({**event, "event_type": "variable_changed"})


def test_variable_changed_trigger_filters_by_name():
    trig = ct.create_trigger(TriggerType.VARIABLE_CHANGED, "t", "n", variable="global.Deaths")
    assert trig.should_trigger({"event_type": "variable_changed", "variable": "deaths", "value": 3})
    assert not trig.should_trigger({"event_type": "variable_changed", "variable": "wins"})
    trig.variable = ""
    assert trig.should_trigger({"event_type": "variable_changed", "variable": "wins"})


def test_any_event_skips_noisy_or_self_caused_events():
    for event_type in ("template_output", "alert_started", "alert_finished", "variable_changed"):
        assert event_type not in ct.CONNECTOR_EVENT_TYPES
    for event_type in ("giveaway_winner", "twitch_watch_streak", "spotify_song_changed", "obs_studio_mode"):
        assert event_type in ct.CONNECTOR_EVENT_TYPES


def test_trigger_class_events_cover_new_triggers():
    table = ct.trigger_class_events()
    assert table["TemplateOutputTrigger"] == "template_output"
    assert table["VariableChangedTrigger"] == "variable_changed"
    assert table["TwitchWatchStreakTrigger"] == "twitch_watch_streak"
    from modules import connector_manager as cm

    assert cm._TRIGGER_EVENT_BY_CLASS["ObsReplayBufferStateTrigger"] == "obs_replay_buffer_state"
