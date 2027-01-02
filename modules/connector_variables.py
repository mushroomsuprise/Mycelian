# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Single source of truth for the connector editor: variables, condition fields,
operators, triggers, alert types, date formats and sample events.

Plain data plus small helpers; no UI imports. Every list here matches what the
runtime actually puts in an event (see ``connector_integration``, ``twitch``,
``youtube``, ``obs_service``, ``donation_alerts``, ``connector_manager``).

Variable dicts: ``{"key", "label", "example", "group"}`` plus optional
``"date": True`` (accepts a ``{key:%H:%M}`` style date format) and
``"pattern": True`` (the key contains a number the user may change, e.g.
``message.word.1``). ``example`` is the text the default ``{key}`` renders for
the sample event.
"""

from __future__ import annotations

import copy
import datetime as _dt
import secrets
import time
from typing import Any, Dict, Iterable, List, Mapping, Optional, Tuple
from urllib.parse import quote

from .connector_core import TriggerCondition, TriggerType
from .connector_placeholders import clock_variables

# --------------------------------------------------------------------------
# Sample moment used for date-like examples (a fixed, readable time).
# --------------------------------------------------------------------------
_SAMPLE_UTC = _dt.datetime(2026, 3, 14, 19, 30, 0, tzinfo=_dt.timezone.utc)


def _v(key: str, label: str, example: Any, group: str = "Event", **extra: Any) -> Dict[str, Any]:
    out = {"key": key, "label": label, "example": example, "group": group}
    out.update(extra)
    return out


# --------------------------------------------------------------------------
# Variables available to every trigger
# --------------------------------------------------------------------------
ALWAYS_VARIABLES: List[Dict[str, Any]] = [
    _v("connector_name", "Connector name", "My connector", "Connector"),
    _v(
        "trigger_count",
        "Times this connector has run (this run included)",
        "12",
        "Connector",
    ),
    _v("trigger_type", "Trigger type", "twitch_bits", "Connector"),
    _v("time", "Current time (24-hour)", "19:30", "Time", date=True),
    _v("date", "Today's date", "2026-03-14", "Time", date=True),
    _v("datetime", "Current date and time", "2026-03-14 19:30", "Time", date=True),
    _v("triggered_at", "When the connector ran", "1773516600", "Time", date=True),
    _v(
        "message_after_conditions",
        "Message with the matched condition text removed",
        "hello there",
        "Message helpers",
    ),
    _v(
        "message.word.1",
        "Word N of the message (change 1 to any number)",
        "!so",
        "Message helpers",
        pattern=True,
    ),
    _v(
        "message_after_word.1",
        "Word N of the message after conditions (change 1 to any number)",
        "hello",
        "Message helpers",
        pattern=True,
    ),
    _v(
        "message_after_from_word.2",
        "The message after conditions from word N to the end (change 2 to any number)",
        "there",
        "Message helpers",
        pattern=True,
    ),    _v("games.current.title", "Most recently played game", "Elden Ring", "Games Tracker"),
    _v("games.current.progress", "Its completion (percent)", "78", "Games Tracker"),
    _v("games.games", "Games tracked", "650", "Games Tracker"),
    _v("games.trophies", "PlayStation trophies earned", "4812", "Games Tracker"),
    _v("games.platinums", "Platinum trophies", "23", "Games Tracker"),
    _v("games.achievements", "Achievements earned (Steam, RetroAchievements)", "2904", "Games Tracker"),
    _v("games.perfect", "Perfect games (Steam, RetroAchievements)", "11", "Games Tracker"),
    _v("games.avg_completion", "Average completion (percent)", "46", "Games Tracker"),
    _v("games.backlog", "Backlog: games with goals", "6", "Games Tracker"),
    _v("games.backlog_active", "Backlog: games with goals still open", "4", "Games Tracker"),
    _v("games.goals_total", "Goals set", "15", "Games Tracker"),
    _v("games.goals_done", "Goals done", "9", "Games Tracker"),
    _v("games.goals_active", "Goals still open", "6", "Games Tracker"),
    _v("heart_rate.bpm", "Heart rate now (BPM)", "92", "Heart rate"),
    _v("heart_rate.min", "Lowest heart rate this session", "64", "Heart rate"),
    _v("heart_rate.max", "Highest heart rate this session", "151", "Heart rate"),
    _v("heart_rate.avg", "Average heart rate this session", "96", "Heart rate"),
]

# --------------------------------------------------------------------------
# Per-trigger event variables
# --------------------------------------------------------------------------
_USER = _v("username", "Username", "TestUser")
_USER_ID = _v("user_id", "User ID", "123456789")
_MESSAGE = _v("message", "Message", "Hello chat!")
_SUPER = [
    _USER,
    _v("amount", "Amount", "5"),
    _v("currency", "Currency", "USD"),
    _v("display_amount", "Amount as shown by YouTube", "$5.00"),
    _MESSAGE,
]
_GAME = [
    _v("game_title", "Game", "Elden Ring"),
    _v("platform_name", "Platform (PlayStation, Steam or RetroAchievements)", "PlayStation"),
    _v("platform", "Platform key (psn, steam or retro)", "psn"),
    _v("platform_label", "System (PS5, PS4, Steam...)", "PS5"),
    _v("progress", "Completion (percent)", "78"),
    _v("earned", "Trophies / achievements earned", "33"),
    _v("total", "Trophies / achievements in the game", "42"),
    _v("game_id", "Game ID (NPWR... or Steam app ID)", "NPWR22810_00"),
]
_GAME_UNLOCK = [
    _v("unlock_name", "Trophy / achievement name", "Legendary Armaments"),
    _v("unlock_grade", "Grade (bronze, silver, gold, platinum or achievement)", "gold"),
    _v("unlock_description", "Description", "Acquire all legendary armaments"),
    _v("unlock_rarity", "Players who have it (percent)", "12.4"),
    _v("unlock_icon", "Icon URL", "https://image.api.playstation.com/trophy.png"),
    _v("unlock_points", "Points (RetroAchievements)", "10"),
    _v("unlock_hardcore", "Earned in hardcore mode (true/false, RetroAchievements)", "true"),
]
_GAME_GOAL = [
    _v("goal_name", "Goal", "Get all endings"),
    _v("goal_type", "Goal type (manual, complete, count, percent or unlock)", "manual"),
    _v("goal_current", "Goal: done so far", "3"),
    _v("goal_target", "Goal: target", "5"),
    _v("goal_progress", "Goal: percent done", "60"),
    _v("goal_completed", "Goal is done (true/false)", "false"),
    _v("goals_done", "Goals done in this game", "1"),
    _v("goals_total", "Goals in this game", "3"),
    _v("goals_remaining", "Goals still open in this game", "2"),
    _v("all_goals_done", "Every goal of this game done (true/false)", "false"),
    _v("goal_id", "Goal ID", "a1b2c3d4e5"),
]
_OBS_OUTPUT = [
    _v("state", "What happened (started, stopped, paused, resumed)", "started"),
    _v("output_active", "Is active (true/false)", "true"),
    _v("output_state", "Output state", "OBS_WEBSOCKET_OUTPUT_STARTED"),
]

EVENT_VARIABLES: Dict[str, List[Dict[str, Any]]] = {
    "twitch_bits": [
        _USER,
        _v("amount", "Bits", "100"),
        _v("message", "Cheer message", "Take my bits!"),
        _USER_ID,
        _v("is_anonymous", "Anonymous cheer (true/false)", "false"),
        _v("bits_type", "Bits type (cheer, power_up)", "cheer"),
    ],
    "twitch_sub": [
        _USER,
        _v("tier", "Tier (1, 2 or 3; Prime is 1)", "1"),
        _v("message", "Sub message", "Happy to be here!"),
        _v("months", "Months (always 1 for a new sub)", "1"),
        _USER_ID,
    ],
    "twitch_resub": [
        _USER,
        _v("tier", "Tier (1, 2 or 3; Prime is 1)", "1"),
        _v("months", "Total months subscribed", "12"),
        _v("streak_months", "Months in a row (0 if not shared)", "6"),
        _v("message", "Resub message", "A whole year!"),
        _USER_ID,
    ],
    "twitch_giftsub": [
        _v("username", "Gifter", "GenerousViewer"),
        _v("gift_count", "Number of gifts", "5"),
        _v("tier", "Tier (1, 2 or 3)", "1"),
        _v("is_anonymous", "Anonymous gift (true/false)", "false"),
        _v("cumulative_total", "Gifter's all-time gifts (0 if hidden)", "25"),
        _v("user_id", "Gifter user ID", "123456789"),
    ],
    "twitch_follow": [
        _USER,
        _USER_ID,
        _v("followed_at", "Followed at", "2026-03-14 19:30:00+00:00", date=True),
    ],
    "twitch_raid": [
        _v("username", "Raider", "FriendlyStreamer"),
        _v("viewer_count", "Viewers", "42"),
        _v("from_user_id", "Raider user ID", "987654321"),
        _v("to_user_id", "Your user ID", "123456789"),
    ],
    "twitch_points": [
        _USER,
        _v("reward_name", "Reward name", "Hydrate!"),
        _v("reward_title", "Reward title (same as name)", "Hydrate!"),
        _v("reward_id", "Reward ID", "a1b2c3d4-0000-0000-0000-000000000000"),
        _v("reward_cost", "Reward cost", "500"),
        _v("user_input", "Viewer's text", "Drink some water"),
        _USER_ID,
    ],
    "twitch_chat_message": [
        _USER,
        _v("message", "Message", "!hello there"),
        _v("is_command", "Starts with ! (true/false)", "true"),
        _v("command", "Command word (without !)", "hello"),
        _USER_ID,
        _v("is_moderator", "Is a moderator (true/false)", "false"),
        _v("badges", "Badges (comma separated)", "subscriber,vip"),
        _v("emotes", "Emotes used (comma separated)", "Kappa"),
        _v("message_id", "Message ID (for Delete a chat message)", "c1a2b3d4-0000-4000-8000-000000000000"),
    ],
    "twitch_hype_train_start": [
        _v("top_contributors", "Top contributors", "TestUser (bits 500), OtherUser (subscription 2)"),
        _v("level", "Level", "1"),
        _v("total", "Points so far", "1200"),
        _v("goal", "Points for next level", "2000"),
        _v("started_at", "Started at", "2026-03-14 19:30:00+00:00", "Stream", date=True),
        _v("expires_at", "Expires at", "2026-03-14 19:35:00+00:00", "Stream", date=True),
    ],
    "twitch_hype_train_end": [
        _v("top_contributors", "Top contributors", "TestUser (bits 500), OtherUser (subscription 2)"),
        _v("level", "Level reached", "3"),
        _v("total", "Total points", "6500"),
        _v("started_at", "Started at", "2026-03-14 19:30:00+00:00", "Stream", date=True),
        _v("ended_at", "Ended at", "2026-03-14 19:42:00+00:00", "Stream", date=True),
        _v(
            "cooldown_ends_at",
            "Next train possible at",
            "2026-03-14 20:42:00+00:00",
            "Stream",
            date=True,
        ),
    ],
    "twitch_stream_online": [
        _v("stream_id", "Stream ID", "40000000000", "Stream"),
        _v("stream_type", "Stream type", "live", "Stream"),
        _v("started_at", "Started at", "2026-03-14 19:30:00+00:00", "Stream", date=True),
    ],
    "twitch_stream_offline": [],
    "twitch_hype_train_progress": [
        _v("level", "Level", "2"),
        _v("progress", "Points toward this level", "800"),
        _v("goal", "Points needed for this level", "2000"),
        _v("total", "Total points so far", "3200"),
        _v("type", "Train type (regular, treasure, golden_kappa)", "regular"),
        _v("is_shared_train", "Shared with other channels (true/false)", "false"),
        _v("all_time_high_level", "Your record level", "5"),
    ],
    "twitch_poll_begin": [
        _v("title", "Question", "Which game next?"),
        _v("choices", "Choices (comma separated)", "Elden Ring, Celeste"),
        _v("total_votes", "Votes so far", "0"),
        _v("poll_id", "Poll ID", "ed961efd-8a3f-4cf5-a9d0-e616c590cd2a"),
    ],
    "twitch_poll_end": [
        _v("title", "Question", "Which game next?"),
        _v("winner", "Winning choice", "Celeste"),
        _v("winner_votes", "Votes for the winner", "18"),
        _v("total_votes", "Total votes", "30"),
        _v("choices", "Choices (comma separated)", "Elden Ring, Celeste"),
        _v("status", "How it ended (completed, terminated, archived)", "completed"),
        _v("poll_id", "Poll ID", "ed961efd-8a3f-4cf5-a9d0-e616c590cd2a"),
    ],
    "twitch_prediction_begin": [
        _v("title", "Question", "Will we beat the boss?"),
        _v("outcomes", "Outcomes (comma separated)", "Yes, No"),
        _v("template", "Overlay running it", "predictions"),
        _v("prediction_id", "Prediction ID", "1243456"),
    ],
    "twitch_prediction_lock": [
        _v("title", "Question", "Will we beat the boss?"),
        _v("outcomes", "Outcomes (comma separated)", "Yes, No"),
        _v("points", "Points bet", "12500"),
        _v("users", "Viewers who bet", "24"),
        _v("template", "Overlay running it", "predictions"),
        _v("prediction_id", "Prediction ID", "1243456"),
    ],
    "twitch_prediction_end": [
        _v("title", "Question", "Will we beat the boss?"),
        _v("winner", "Winning outcome (empty when canceled)", "Yes"),
        _v("status", "How it ended (resolved, canceled)", "resolved"),
        _v("points", "Points bet", "12500"),
        _v("users", "Viewers who bet", "24"),
        _v("outcomes", "Outcomes (comma separated)", "Yes, No"),
        _v("template", "Overlay running it", "predictions"),
        _v("prediction_id", "Prediction ID", "1243456"),
    ],
    "twitch_ad_break_begin": [
        _v("duration_seconds", "Ad length (seconds)", "90"),
        _v("is_automatic", "Started by Twitch's ad schedule (true/false)", "true"),
        _v("requester", "Who started it (empty when automatic)", "YourChannel"),
    ],
    "twitch_channel_update": [
        _v("title", "Stream title", "Speedrunning all day!"),
        _v("category", "Category", "Celeste"),
        _v("previous_category", "Category before the change", "Just Chatting"),
        _v("category_changed", "Category changed (true/false)", "true"),
        _v("language", "Stream language", "en"),
    ],
    "twitch_shoutout_received": [
        _v("username", "Channel that shouted you out", "FriendlyStreamer"),
        _v("user_login", "Their login name", "friendlystreamer"),
        _v("viewer_count", "Their viewers", "120"),
    ],
    "twitch_charity_donation": [
        _v("username", "Donor", "TestUser"),
        _v("user_login", "Donor's login name", "testuser"),
        _v("user_id", "Donor's user ID", "123456789"),
        _v("amount", "Amount", "10"),
        _v("currency", "Currency", "USD"),
        _v("charity_name", "Charity", "Example Charity"),
    ],
    "twitch_charity_progress": [
        _v("current_amount", "Raised so far", "250"),
        _v("target_amount", "Goal", "1000"),
        _v("currency", "Currency", "USD"),
        _v("percent", "Percent of the goal", "25"),
        _v("charity_name", "Charity", "Example Charity"),
    ],
    "twitch_shield_mode": [
        _v("active", "Turned on (true/false)", "true"),
        _v("moderator", "Moderator", "ModName"),
    ],
    "twitch_ban": [
        _v("username", "Viewer", "TestUser"),
        _v("user_login", "Viewer's login name", "testuser"),
        _v("user_id", "Viewer's user ID", "123456789"),
        _v("moderator", "Moderator", "ModName"),
        _v("reason", "Reason", "spam"),
        _v("is_permanent", "Permanent ban (true/false)", "false"),
        _v("duration_seconds", "Timeout length (seconds)", "600"),
    ],
    "twitch_unban": [
        _v("username", "Viewer", "TestUser"),
        _v("user_login", "Viewer's login name", "testuser"),
        _v("user_id", "Viewer's user ID", "123456789"),
        _v("moderator", "Moderator", "ModName"),
    ],
    "twitch_vip_change": [
        _v("username", "Viewer", "TestUser"),
        _v("user_login", "Viewer's login name", "testuser"),
        _v("user_id", "Viewer's user ID", "123456789"),
        _v("added", "Added (true/false)", "true"),
    ],
    "twitch_mod_change": [
        _v("username", "Viewer", "TestUser"),
        _v("user_login", "Viewer's login name", "testuser"),
        _v("user_id", "Viewer's user ID", "123456789"),
        _v("added", "Added (true/false)", "true"),
    ],
    "youtube_chat_message": [_USER, _MESSAGE, _v("user_id", "Channel ID", "UCabc123")],
    "youtube_member": [
        _USER,
        _v("member_level", "Membership level", "Member"),
        _v("message", "Message", "Just joined!"),
        _v("is_upgrade", "Moved up from a lower level (true/false)", "false"),
    ],
    "youtube_member_milestone": [
        _USER,
        _v("months", "Months a member", "6"),
        _v("member_level", "Membership level", "Member"),
        _v("message", "Message", "Half a year!"),
    ],
    "youtube_gift_membership": [
        _v("username", "Gifter", "GenerousViewer"),
        _v("gift_count", "Number of gifts", "5"),
        _v("quantity", "Number of gifts (same as gift count)", "5"),
        _v("member_level", "Membership level", "Member"),
    ],
    "youtube_superchat": list(_SUPER),
    "youtube_supersticker": list(_SUPER),
    "donation": [
        _v("username", "Donor", "KindViewer"),
        _v("amount", "Amount (in your alert currency)", "5"),
        _v("currency", "Currency", "USD"),
        _v("formatted_amount", "Amount as text", "$5.00"),
        _v("display_amount", "Amount as text (same as formatted)", "$5.00"),
        _v("message", "Donation message", "Keep it up!"),
        _v("source", "Where it came from", "streamlabs"),
        _v("original_amount", "Amount as sent", "5"),
        _v("original_currency", "Currency as sent", "USD"),
    ],
    "timer": [
        _v("interval_seconds", "Timer interval (seconds)", "300"),
        _v("timer_id", "Timer ID", "test"),
    ],
    "schedule": [
        _v("specific_time", "Scheduled time (HH:MM)", "19:30"),
        _v("days_of_week", "Scheduled days (0=Mon .. 6=Sun)", "[0, 2, 4]"),
    ],
    "hotkey": [
        _v("combo", "Key combination", "ctrl+shift+f"),
        _v("key_code", "Main key", "f"),
        _v("modifiers", "Modifier keys", '["ctrl", "shift"]'),
    ],
    "streamdeck": [_v("connector_id", "Connector ID", "connector-id")],
    "webhook": [
        _v("payload", "Everything the webhook sent (JSON)", '{"username": "TestUser"}'),
        _v("username", "username (if the webhook sends it)", "TestUser"),
        _v("message", "message (if the webhook sends it)", "Hello from a webhook"),
        _v("amount", "amount (if the webhook sends it)", "5"),
    ],
    "obs_scene_changed": [
        _v("scene_name", "New scene", "Gameplay"),
        _v("previous_scene_name", "Previous scene", "Starting Soon"),
    ],
    "obs_stream_state": list(_OBS_OUTPUT),
    "obs_record_state": list(_OBS_OUTPUT),
    "obs_input_mute": [
        _v("input_name", "Audio source", "Mic/Aux"),
        _v("input_muted", "Is muted (true/false)", "true"),
    ],
    "obs_replay_saved": [
        _v("file_path", "Saved replay file", "C:/Videos/Replay 2026-03-14 19-30-00.mkv"),
        _v("file_name", "File name", "Replay 2026-03-14 19-30-00.mkv"),
    ],
    "discord_message": [
        _v("username", "Username", "mossymika"),
        _v("display_name", "Display name", "Mossy Mika"),
        _v("message", "Message", "!clip that was amazing"),
        _v("message_clean", "Message with readable names", "!clip that was amazing"),
        _v("attachment_urls", "Links to attached files (comma separated)", ""),
        _v("is_command", "Starts with ! (true/false)", "true"),
        _v("command", "Command word (without !)", "clip"),
        _v("channel_name", "Channel", "stream-chat"),
        _v("channel_id", "Channel ID", "112233445566778899"),
        _v("guild_name", "Server", "Mycelian Community"),
        _v("guild_id", "Server ID", "111111111111111111"),
        _v("user_id", "User ID", "998877665544332211"),
        _v("message_id", "Message ID", "1234567890123456789"),
    ],
    "kick_chat_message": [
        _v("username", "Username", "MossyMika"),
        _v("message", "Message", "!hello there"),
        _v("is_command", "Starts with ! (true/false)", "true"),
        _v("command", "Command word (without !)", "hello"),
        _v("badges", "Badges", "subscriber/3"),
        _v("emotes", "Emotes used (comma separated)", "emojiLol"),
        _v("user_id", "User ID", "123456"),
        _v("message_id", "Message ID", "a1b2c3"),
    ],
    "kick_follow": [
        _v("username", "Username", "MossyMika"),
    ],
    "kick_subscription": [
        _v("username", "Username", "MossyMika"),
        _v("months", "Months", "3"),
    ],
    "kick_gift_subscription": [
        _v("username", "Username", "MossyMika"),
        _v("count", "Subs gifted", "5"),
        _v("recipients", "Who got them", "a, b, c"),
    ],
    "kick_host": [
        _v("username", "Username", "MossyMika"),
        _v("viewers", "Viewers", "42"),
        _v("message", "Message", "Hosting you!"),
    ],
    "kick_kicks_gifted": [
        _v("username", "Username", "MossyMika"),
        _v("amount", "Kicks", "100"),
        _v("gift_name", "Gift", "Rage Quit"),
        _v("message", "Message", "GG!"),
    ],
    "kick_stream_online": [
        _v("title", "Title", "Speedruns!"),
    ],
    "kick_stream_offline": [
    ],
    "discord_member_join": [
        _v("username", "Username", "newfriend"),
        _v("display_name", "Display name", "New Friend"),
        _v("guild_name", "Server", "Mycelian Community"),
        _v("member_count", "Members now", "1234"),
        _v("user_id", "User ID", "998877665544332211"),
        _v("guild_id", "Server ID", "111111111111111111"),
    ],
    "heart_rate": [
        _v("bpm", "Heart rate (BPM)", "142"),
        _v("previous_bpm", "Previous reading", "138"),
        _v("min", "Lowest this session", "64"),
        _v("max", "Highest this session", "151"),
        _v("avg", "Average this session", "96"),
    ],
    "game_unlock": _GAME_UNLOCK + _GAME,
    "game_completed": list(_GAME),
    "game_started": list(_GAME),
    "game_milestone": [_v("milestone", "Milestone reached (percent)", "50")] + _GAME,
    "game_goal_progress": _GAME_GOAL + _GAME,
    "game_goal_completed": _GAME_GOAL + _GAME,
    "any": [
        _v("event_type", "Event type", "twitch_chat_message"),
        _v("username", "Username (when the event has one)", "TestUser"),
        _v("message", "Message (when the event has one)", "Hello chat!"),
        _v("amount", "Amount (when the event has one)", "5"),
    ],
}

# --------------------------------------------------------------------------
# Condition fields
# --------------------------------------------------------------------------


def _f(key: str, label: str, ftype: str) -> Dict[str, str]:
    return {"key": key, "label": label, "type": ftype}


_SUPER_FIELDS = [
    _f("amount", "Amount", "number"),
    _f("currency", "Currency", "text"),
    _f("username", "Username", "text"),
    _f("message", "Message", "text"),
    _f("display_amount", "Amount as shown", "text"),
]
_GAME_FIELDS = [
    _f("game_title", "Game", "text"),
    _f("platform", "Platform (psn, steam or retro)", "text"),
    _f("platform_label", "System (PS5, PS4, Steam...)", "text"),
    _f("progress", "Completion (percent)", "number"),
    _f("earned", "Trophies / achievements earned", "number"),
    _f("total", "Trophies / achievements in the game", "number"),
]
_GAME_GOAL_FIELDS = [
    _f("goal_name", "Goal", "text"),
    _f("goal_type", "Goal type (manual, complete, count, percent or unlock)", "text"),
    _f("goal_current", "Goal: done so far", "number"),
    _f("goal_target", "Goal: target", "number"),
    _f("goal_progress", "Goal: percent done", "number"),
    _f("goal_completed", "Goal is done", "bool"),
    _f("goals_done", "Goals done in this game", "number"),
    _f("goals_remaining", "Goals still open in this game", "number"),
    _f("all_goals_done", "Every goal of this game done", "bool"),
]
_OBS_OUTPUT_FIELDS = [
    _f("state", "What happened (started, stopped, paused, resumed)", "text"),
    _f("output_active", "Is active", "bool"),
    _f("output_state", "Output state", "text"),
]

CONDITION_FIELDS: Dict[str, List[Dict[str, str]]] = {
    "twitch_bits": [
        _f("amount", "Bits", "number"),
        _f("username", "Username", "text"),
        _f("message", "Message", "text"),
        _f("is_anonymous", "Anonymous", "bool"),
        _f("bits_type", "Bits type (cheer, power_up)", "text"),
    ],
    "twitch_sub": [
        _f("tier", "Tier (1-3)", "number"),
        _f("username", "Username", "text"),
        _f("message", "Message", "text"),
    ],
    "twitch_resub": [
        _f("tier", "Tier (1-3)", "number"),
        _f("months", "Total months", "number"),
        _f("streak_months", "Months in a row", "number"),
        _f("username", "Username", "text"),
        _f("message", "Message", "text"),
    ],
    "twitch_giftsub": [
        _f("username", "Gifter", "text"),
        _f("gift_count", "Number of gifts", "number"),
        _f("tier", "Tier (1-3)", "number"),
        _f("is_anonymous", "Anonymous", "bool"),
    ],
    "twitch_follow": [_f("username", "Username", "text")],
    "twitch_raid": [
        _f("username", "Raider", "text"),
        _f("viewer_count", "Viewers", "number"),
    ],
    "twitch_points": [
        _f("reward_name", "Reward name", "text"),
        _f("reward_id", "Reward ID", "text"),
        _f("reward_cost", "Reward cost", "number"),
        _f("username", "Username", "text"),
        _f("user_input", "Viewer's text", "text"),
    ],
    "twitch_chat_message": [
        _f("username", "Username", "text"),
        _f("message", "Message", "text"),
        _f("is_moderator", "Is a moderator", "bool"),
        _f("is_command", "Is a command", "bool"),
        _f("command", "Command word", "text"),
        _f("user_id", "User ID", "text"),
        _f("badges", "Badges", "text"),
    ],
    "twitch_hype_train_start": [
        _f("level", "Level", "number"),
        _f("total", "Points so far", "number"),
        _f("goal", "Points for next level", "number"),
    ],
    "twitch_hype_train_end": [
        _f("level", "Level reached", "number"),
        _f("total", "Total points", "number"),
    ],
    "twitch_stream_online": [_f("stream_type", "Stream type", "text")],
    "twitch_stream_offline": [],
    "twitch_hype_train_progress": [
        _f("level", "Level", "number"),
        _f("progress", "Points toward this level", "number"),
        _f("goal", "Points needed for this level", "number"),
        _f("total", "Total points so far", "number"),
        _f("type", "Train type", "text"),
        _f("is_shared_train", "Shared train", "bool"),
        _f("all_time_high_level", "Record level", "number"),
    ],
    "twitch_poll_begin": [
        _f("title", "Question", "text"),
        _f("choices", "Choices", "text"),
    ],
    "twitch_poll_end": [
        _f("title", "Question", "text"),
        _f("winner", "Winning choice", "text"),
        _f("winner_votes", "Votes for the winner", "number"),
        _f("total_votes", "Total votes", "number"),
        _f("status", "How it ended", "text"),
    ],
    "twitch_prediction_begin": [
        _f("title", "Question", "text"),
        _f("outcomes", "Outcomes", "text"),
        _f("template", "Overlay", "text"),
    ],
    "twitch_prediction_lock": [
        _f("title", "Question", "text"),
        _f("points", "Points bet", "number"),
        _f("users", "Viewers who bet", "number"),
        _f("template", "Overlay", "text"),
    ],
    "twitch_prediction_end": [
        _f("title", "Question", "text"),
        _f("winner", "Winning outcome", "text"),
        _f("status", "How it ended", "text"),
        _f("points", "Points bet", "number"),
        _f("users", "Viewers who bet", "number"),
        _f("template", "Overlay", "text"),
    ],
    "twitch_ad_break_begin": [
        _f("duration_seconds", "Ad length (seconds)", "number"),
        _f("is_automatic", "Started automatically", "bool"),
    ],
    "twitch_channel_update": [
        _f("title", "Stream title", "text"),
        _f("category", "Category", "text"),
        _f("previous_category", "Previous category", "text"),
        _f("category_changed", "Category changed", "bool"),
        _f("language", "Stream language", "text"),
    ],
    "twitch_shoutout_received": [
        _f("username", "Channel that shouted you out", "text"),
        _f("viewer_count", "Their viewers", "number"),
    ],
    "twitch_charity_donation": [
        _f("username", "Donor", "text"),
        _f("user_login", "Donor's login name", "text"),
        _f("amount", "Amount", "number"),
        _f("currency", "Currency", "text"),
        _f("charity_name", "Charity", "text"),
    ],
    "twitch_charity_progress": [
        _f("current_amount", "Raised so far", "number"),
        _f("target_amount", "Goal", "number"),
        _f("percent", "Percent of the goal", "number"),
    ],
    "twitch_shield_mode": [
        _f("active", "Turned on", "bool"),
        _f("moderator", "Moderator", "text"),
    ],
    "twitch_ban": [
        _f("username", "Viewer", "text"),
        _f("user_login", "Viewer's login name", "text"),
        _f("user_id", "Viewer's user ID", "text"),
        _f("moderator", "Moderator", "text"),
        _f("reason", "Reason", "text"),
        _f("is_permanent", "Permanent ban", "bool"),
        _f("duration_seconds", "Timeout length (seconds)", "number"),
    ],
    "twitch_unban": [
        _f("username", "Viewer", "text"),
        _f("user_login", "Viewer's login name", "text"),
        _f("user_id", "Viewer's user ID", "text"),
        _f("moderator", "Moderator", "text"),
    ],
    "twitch_vip_change": [
        _f("username", "Viewer", "text"),
        _f("user_login", "Viewer's login name", "text"),
        _f("user_id", "Viewer's user ID", "text"),
        _f("added", "Added", "bool"),
    ],
    "twitch_mod_change": [
        _f("username", "Viewer", "text"),
        _f("user_login", "Viewer's login name", "text"),
        _f("user_id", "Viewer's user ID", "text"),
        _f("added", "Added", "bool"),
    ],
    "youtube_chat_message": [
        _f("username", "Username", "text"),
        _f("message", "Message", "text"),
        _f("user_id", "Channel ID", "text"),
    ],
    "youtube_member": [
        _f("username", "Username", "text"),
        _f("member_level", "Membership level", "text"),
        _f("message", "Message", "text"),
        _f("is_upgrade", "Moved up from a lower level", "bool"),
    ],
    "youtube_member_milestone": [
        _f("username", "Username", "text"),
        _f("months", "Months a member", "number"),
        _f("member_level", "Membership level", "text"),
        _f("message", "Message", "text"),
    ],
    "youtube_gift_membership": [
        _f("username", "Gifter", "text"),
        _f("gift_count", "Number of gifts", "number"),
        _f("member_level", "Membership level", "text"),
    ],
    "youtube_superchat": list(_SUPER_FIELDS),
    "youtube_supersticker": list(_SUPER_FIELDS),
    "donation": [
        _f("amount", "Amount", "number"),
        _f("currency", "Currency", "text"),
        _f("username", "Donor", "text"),
        _f("message", "Message", "text"),
        _f("source", "Source (streamlabs, streamelements, youtube)", "text"),
    ],
    "timer": [],
    "schedule": [],
    "hotkey": [],
    "streamdeck": [],
    "webhook": [
        _f("username", "username (if sent)", "text"),
        _f("message", "message (if sent)", "text"),
        _f("amount", "amount (if sent)", "number"),
    ],
    "obs_scene_changed": [
        _f("scene_name", "New scene", "text"),
        _f("previous_scene_name", "Previous scene", "text"),
    ],
    "obs_stream_state": list(_OBS_OUTPUT_FIELDS),
    "obs_record_state": list(_OBS_OUTPUT_FIELDS),
    "obs_input_mute": [
        _f("input_name", "Audio source", "text"),
        _f("input_muted", "Is muted", "bool"),
    ],
    "obs_replay_saved": [
        _f("file_name", "File name", "text"),
    ],
    "heart_rate": [
        _f("bpm", "Heart rate (BPM)", "number"),
    ],
    "discord_message": [
        _f("username", "Username", "text"),
        _f("message", "Message", "text"),
        _f("is_command", "Is a command", "bool"),
        _f("command", "Command word", "text"),
        _f("channel_name", "Channel", "text"),
        _f("channel_id", "Channel ID", "text"),
        _f("guild_name", "Server", "text"),
        _f("guild_id", "Server ID", "text"),
        _f("user_id", "User ID", "text"),
    ],
    "kick_chat_message": [
        _f("username", "Username", "text"),
        _f("message", "Message", "text"),
        _f("is_command", "Starts with ! (true/false)", "bool"),
        _f("command", "Command word (without !)", "text"),
        _f("badges", "Badges", "text"),
        _f("emotes", "Emotes used (comma separated)", "text"),
        _f("user_id", "User ID", "text"),
        _f("message_id", "Message ID", "text"),
    ],
    "kick_follow": [
        _f("username", "Username", "text"),
    ],
    "kick_subscription": [
        _f("username", "Username", "text"),
        _f("months", "Months", "number"),
    ],
    "kick_gift_subscription": [
        _f("username", "Username", "text"),
        _f("count", "Subs gifted", "number"),
        _f("recipients", "Who got them", "text"),
    ],
    "kick_host": [
        _f("username", "Username", "text"),
        _f("viewers", "Viewers", "number"),
        _f("message", "Message", "text"),
    ],
    "kick_kicks_gifted": [
        _f("username", "Username", "text"),
        _f("amount", "Kicks", "number"),
        _f("gift_name", "Gift", "text"),
        _f("message", "Message", "text"),
    ],
    "kick_stream_online": [
        _f("title", "Title", "text"),
    ],
    "kick_stream_offline": [
    ],
    "discord_member_join": [
        _f("username", "Username", "text"),
        _f("guild_name", "Server", "text"),
        _f("guild_id", "Server ID", "text"),
        _f("member_count", "Members now", "number"),
    ],
    "game_unlock": [
        _f("unlock_name", "Trophy / achievement", "text"),
        _f("unlock_grade", "Grade", "text"),
        _f("unlock_rarity", "Players who have it (percent)", "number"),
        _f("unlock_points", "Points (RetroAchievements)", "number"),
        _f("unlock_hardcore", "Hardcore mode (RetroAchievements)", "bool"),
    ] + _GAME_FIELDS,
    "game_completed": list(_GAME_FIELDS),
    "game_started": list(_GAME_FIELDS),
    "game_milestone": [_f("milestone", "Milestone (percent)", "number")] + _GAME_FIELDS,
    "game_goal_progress": _GAME_GOAL_FIELDS + _GAME_FIELDS,
    "game_goal_completed": _GAME_GOAL_FIELDS + _GAME_FIELDS,
}


# Newer single-event triggers: (key, label, example, condition type or None).
# One table gives their variables, condition fields and test samples.
_RUN_FIELDS: List[Tuple[str, str, Any, Optional[str]]] = [
    ("game", "Game", "Hollow Knight", "text"),
    ("category", "Category", "Any%", "text"),
    ("attempts", "Attempts", "128", "number"),
]
_RUN_SPLIT_FIELDS: List[Tuple[str, str, Any, Optional[str]]] = [
    ("split_name", "Split", "Mantis Lords", "text"),
    ("split_number", "Split number", "4", "number"),
    ("split_count", "Splits in the run", "12", "number"),
    ("time", "Time on the clock", "12:34.56", "text"),
    ("time_seconds", "Time in seconds", "754.56", "number"),
    ("delta", "Ahead or behind (-1.23 is ahead)", "-1.23", "text"),
    ("delta_seconds", "Ahead or behind in seconds", "-1.23", "number"),
    ("ahead", "Ahead of the personal best (true/false)", "true", "bool"),
    ("segment_time", "Time of this split alone", "2:58.10", "text"),
    ("gold", "Best time ever for this split (true/false)", "false", "bool"),
]
_RUN_END_FIELDS: List[Tuple[str, str, Any, Optional[str]]] = [
    ("time", "Final time", "35:12.40", "text"),
    ("time_seconds", "Final time in seconds", "2112.4", "number"),
    ("delta", "Ahead or behind (-1.23 is ahead)", "-8.60", "text"),
    ("delta_seconds", "Ahead or behind in seconds", "-8.6", "number"),
    ("best_time", "Personal best before this run", "35:21.00", "text"),
]

_EXTRA_FIELDS: Dict[str, List[Tuple[str, str, Any, Optional[str]]]] = {
    "speedrun_started": _RUN_FIELDS + [
        ("split_count", "Splits in the run", "12", "number"),
        ("best_time", "Personal best", "35:21.00", "text"),
    ],
    "speedrun_split": _RUN_SPLIT_FIELDS + _RUN_FIELDS,
    "speedrun_gold": [r if r[0] != "gold" else ("gold", r[1], "true", "bool") for r in _RUN_SPLIT_FIELDS] + _RUN_FIELDS,
    "speedrun_finished": _RUN_END_FIELDS + [("personal_best", "New personal best (true/false)", "true", "bool")] + _RUN_FIELDS,
    "speedrun_pb": _RUN_END_FIELDS + _RUN_FIELDS,
    "speedrun_reset": [
        ("split_name", "Split you were on", "Mantis Lords", "text"),
        ("split_number", "Split number", "4", "number"),
        ("split_count", "Splits in the run", "12", "number"),
        ("finished", "The run was finished (true/false)", "false", "bool"),
    ] + _RUN_FIELDS,
    "template_output": [
        ("template", "Template", "Giveaway Wheel", "text"),
        ("output", "Result name", "wheel_result", "text"),
        ("value", "Result (the main value)", "Free sub", "text"),
        ("payload", "Everything the template sent (JSON)", '{"result": "Free sub"}', None),
    ],
    "giveaway_started": [("keyword", "Entry keyword", "!enter", "text")],
    "giveaway_entry": [
        ("username", "Username", "MossyMika", "text"),
        ("entries", "Entries so far", "12", "number"),
    ],
    "giveaway_closed": [("entries", "Entries", "12", "number")],
    "giveaway_winner": [
        ("winner", "Winner (first one)", "MossyMika", "text"),
        ("winners", "All winners", "MossyMika, SporeFan", "text"),
        ("winner_count", "Number of winners", "2", "number"),
        ("entries", "Entries", "12", "number"),
    ],
    "viewer_queue_joined": [
        ("username", "Username", "MossyMika", "text"),
        ("note", "Note they added", "Mika#1234", "text"),
        ("position", "Place in line", "3", "number"),
        ("queue_size", "People in line", "3", "number"),
        ("is_sub", "Is a subscriber (true/false)", "false", "bool"),
    ],
    "viewer_queue_picked": [
        ("username", "Viewer picked (first one)", "MossyMika", "text"),
        ("picked", "Everyone picked", "MossyMika, SporeFan", "text"),
        ("count", "How many were picked", "2", "number"),
        ("random", "Picked at random (true/false)", "false", "bool"),
        ("queue_size", "People still in line", "4", "number"),
    ],
    "qa_question_asked": [
        ("username", "Username", "MossyMika", "text"),
        ("user_id", "User ID", "123456789", None),
        ("question", "Question", "What's your favorite mushroom?", "text"),
        ("needs_approval", "Waiting for a mod (true/false)", "false", "bool"),
        ("position", "Place in the queue", "2", "number"),
    ],
    "qa_question_shown": [
        ("username", "Asked by", "MossyMika", "text"),
        ("question", "Question", "What's your favorite mushroom?", "text"),
    ],
    "minigame_started": [
        ("game", "Game (trivia, marble_race, plinko, bar_race)", "marble_race", "text"),
        ("game_name", "Game name", "Marble Race", "text"),
    ],
    "minigame_finished": [
        ("game", "Game (trivia, marble_race, plinko, bar_race)", "marble_race", "text"),
        ("game_name", "Game name", "Marble Race", "text"),
        ("winner", "Winner (first one)", "MossyMika", "text"),
        ("winners", "All winners", "MossyMika", "text"),
        ("result", "Result message", "MossyMika wins the marble race!", "text"),
    ],
    "bingo_started": [
        ("title", "Title", "Stream bingo", "text"),
        ("squares", "Squares on the board", "16", "number"),
    ],
    "bingo_square": [
        ("square", "Square", "Dies to fall damage", "text"),
        ("number", "Square number", "7", "number"),
        ("done", "Squares ticked", "5", "number"),
        ("left", "Squares left", "11", "number"),
    ],
    "bingo_won": [
        ("winner", "Winner", "MossyMika", "text"),
        ("username", "Username", "MossyMika", "text"),
        ("place", "Place", "1", "number"),
        ("title", "Title", "Stream bingo", "text"),
    ],
    "song_request_added": [
        ("username", "Requested by", "MossyMika", "text"),
        ("title", "Song", "Spore Song", "text"),
        ("artist", "Artist", "The Mycelials", "text"),
        ("position", "Place in the queue", "2", "number"),
        ("url", "Spotify link", "https://open.spotify.com/track/abc", None),
    ],
    "song_request_skipped": [
        ("username", "Requested by", "MossyMika", "text"),
        ("title", "Song", "Spore Song", "text"),
        ("artist", "Artist", "The Mycelials", "text"),
    ],
    "chatbot_poll_started": [
        ("template", "Poll overlay", "poll", "text"),
        ("options", "Choices", "Pizza, Tacos", "text"),
        ("duration_seconds", "Length (seconds, 0 = until ended)", "120", "number"),
    ],
    "chatbot_poll_ended": [
        ("template", "Poll overlay", "poll", "text"),
        ("winner", "Winning choice", "Pizza", "text"),
        ("winner_votes", "Winner's votes", "14", "number"),
        ("total_votes", "Total votes", "23", "number"),
        ("options", "Choices", "Pizza, Tacos", "text"),
    ],
    "twitch_watch_streak": [
        ("username", "Username", "MossyMika", "text"),
        ("streak_count", "Streams in a row", "5", "number"),
        ("channel_points", "Channel points they got", "450", "number"),
        ("message", "Their message", "Never missing one!", "text"),
    ],
    "twitch_sub_upgrade": [
        ("username", "Username", "MossyMika", "text"),
        ("user_login", "Login name", "mossymika", "text"),
        ("user_id", "User ID", "123456789", None),
        ("upgrade_type", "Upgraded from (prime / gift)", "prime", "text"),
        ("tier", "New tier (1-3, when Twitch sends it)", "1", "number"),
        ("gifter_name", "Who gave the gifted sub", "GenerousGifter", "text"),
        ("message", "Their message", "Staying for good!", "text"),
    ],
    "twitch_pay_it_forward": [
        ("username", "Username", "MossyMika", "text"),
        ("user_login", "Login name", "mossymika", "text"),
        ("user_id", "User ID", "123456789", None),
        ("gifter_name", "Who gave them their sub", "GenerousGifter", "text"),
        ("recipient_name", "Who gets one now (empty: the whole chat)", "LuckyViewer", "text"),
        ("message", "Their message", "Passing it on!", "text"),
    ],
    "twitch_bits_badge": [
        ("username", "Username", "MossyMika", "text"),
        ("user_login", "Login name", "mossymika", "text"),
        ("user_id", "User ID", "123456789", None),
        ("threshold", "Bits badge (1000, 5000…)", "1000", "number"),
        ("message", "Their message", "New badge!", "text"),
    ],
    "kick_reward": [
        ("username", "Username", "MossyMika", "text"),
        ("reward_title", "Reward", "Hydrate", "text"),
        ("user_input", "What they typed", "Drink water!", "text"),
        ("cost", "Channel points", "100", "number"),
        ("status", "Status (pending, accepted, rejected)", "pending", "text"),
        ("user_id", "User ID", "123456", None),
    ],
    "youtube_gift": [
        ("username", "Username", "MossyMika", "text"),
        ("gift_name", "Gift", "Rose", "text"),
        ("amount", "Jewels", "100", "number"),
        ("combo_count", "Times in a row", "1", "number"),
        ("user_id", "Channel ID", "UCabc123", "text"),
    ],
    "twitch_goal_progress": [
        ("goal_type", "Goal type", "Followers", "text"),
        ("description", "Goal description", "Road to 1000!", "text"),
        ("current_amount", "Now", "850", "number"),
        ("target_amount", "Target", "1000", "number"),
        ("percent", "Percent done", "85", "number"),
        ("stage", "Started or progress (begin / progress)", "progress", "text"),
    ],
    "twitch_goal_end": [
        ("goal_type", "Goal type", "Followers", "text"),
        ("description", "Goal description", "Road to 1000!", "text"),
        ("current_amount", "Final amount", "1000", "number"),
        ("target_amount", "Target", "1000", "number"),
        ("percent", "Percent done", "100", "number"),
        ("is_achieved", "Goal reached (true/false)", "true", "bool"),
    ],
    "twitch_sub_ended": [
        ("username", "Username", "MossyMika", "text"),
        ("user_login", "Login name", "mossymika", "text"),
        ("user_id", "User ID", "123456789", None),
        ("tier", "Tier (1-3)", "1", "number"),
    ],
    "twitch_ad_warning": [
        ("seconds_left", "Seconds until the ad", "60", "number"),
        ("ad_seconds", "Ad length (seconds)", "90", "number"),
        ("snoozes", "Snoozes left", "2", "number"),
    ],
    "twitch_ad_break_end": [("duration_seconds", "How long the break was (seconds)", "90", "number")],
    "youtube_stream_online": [
        ("title", "Title", "Speedruns!", "text"),
        ("url", "Link to the stream", "https://www.youtube.com/watch?v=abc123", None),
    ],
    "youtube_stream_offline": [],
    "spotify_song_changed": [
        ("track_name", "Song", "Spore Song", "text"),
        ("artist_name", "Artist", "The Mycelials", "text"),
        ("album_name", "Album", "Underground", "text"),
        ("track_length", "Length", "3:42", None),
        ("album_image_url", "Album cover link", "https://i.scdn.co/image/abc", None),
        ("requested_by", "Requested by (song requests)", "MossyMika", "text"),
        ("track_id", "Spotify track ID", "4uLU6hMCjMI75M1A2tKUQC", None),
    ],
    "alert_started": [
        ("alert_type", "Alert type (bit, sub, follow, raid…)", "bit", "text"),
        ("alert_name", "Alert name", "100 bits", "text"),
        ("username", "Username", "MossyMika", "text"),
        ("amount", "Amount (bits, months, viewers…)", "100", "number"),
        ("message", "Message", "Take my bits!", "text"),
        ("is_replay", "Is a replay (true/false)", "false", "bool"),
        ("is_test", "Is a test alert (true/false)", "false", "bool"),
    ],
    "alert_finished": [
        ("alert_type", "Alert type (bit, sub, follow, raid…)", "bit", "text"),
        ("alert_name", "Alert name", "100 bits", "text"),
        ("username", "Username", "MossyMika", "text"),
        ("amount", "Amount (bits, months, viewers…)", "100", "number"),
        ("message", "Message", "Take my bits!", "text"),
        ("is_replay", "Is a replay (true/false)", "false", "bool"),
        ("is_test", "Is a test alert (true/false)", "false", "bool"),
        ("skipped", "Was skipped (true/false)", "false", "bool"),
    ],
    "variable_changed": [
        ("variable", "Variable name", "deaths", "text"),
        ("value", "New value", "7", "text"),
        ("old_value", "Old value", "6", "text"),
        ("deleted", "Was deleted (true/false)", "false", "bool"),
    ],
    "obs_virtualcam_state": [
        ("output_active", "Is on (true/false)", "true", "bool"),
        ("state", "State (started / stopped)", "started", "text"),
    ],
    "obs_studio_mode": [("enabled", "Studio mode on (true/false)", "true", "bool")],
    "obs_replay_buffer_state": [
        ("output_active", "Is on (true/false)", "true", "bool"),
        ("state", "State (started / stopped)", "started", "text"),
    ],
    "chat_speed_up": [
        ("messages_per_minute", "Messages per minute now", "96", "number"),
        ("normal_per_minute", "Normal messages per minute", "16", "number"),
        ("times_faster", "Times faster than normal", "6", "number"),
        ("top_message", "What chat is saying most", "POGGERS", "text"),
        ("platform", "Platform (twitch, youtube, kick)", "twitch", "text"),
    ],
    "chat_combo": [
        ("text", "The word, phrase or emote", "KEKW", "text"),
        ("viewers", "Viewers who sent it in the last minute", "8", "number"),
        ("username", "Viewer who completed it", "MossyMika", "text"),
        ("platform", "Platform (twitch, youtube, kick)", "twitch", "text"),
    ],
}
for _type, _rows in _EXTRA_FIELDS.items():
    EVENT_VARIABLES[_type] = [_v(key, label, example) for key, label, example, _kind in _rows]
    CONDITION_FIELDS[_type] = [_f(key, label, kind) for key, label, _example, kind in _rows if kind]
del _type, _rows


def _any_condition_fields() -> List[Dict[str, str]]:
    out = [_f("event_type", "Event type", "text")]
    seen = {"event_type"}
    for fields in CONDITION_FIELDS.values():
        for item in fields:
            if item["key"] not in seen:
                seen.add(item["key"])
                out.append(dict(item))
    return out


CONDITION_FIELDS["any"] = _any_condition_fields()

# --------------------------------------------------------------------------
# Operators
# --------------------------------------------------------------------------
OPERATORS: Dict[str, List[Tuple[str, str]]] = {
    "number": [
        ("equal", "is"),
        ("not_equal", "is not"),
        ("greater_than", "more than (>)"),
        ("greater_than_or_equal", "at least (≥)"),
        ("less_than", "less than (<)"),
        ("less_than_or_equal", "at most (≤)"),
    ],
    "text": [
        ("equal", "is"),
        ("not_equal", "is not"),
        ("contains", "contains"),
        ("not_contains", "does not contain"),
        ("begins_with", "starts with"),
        ("ends_with", "ends with"),
        ("starts_with", "first word is"),
        ("regex_match", "matches pattern"),
    ],
    "bool": [
        ("equal", "is"),
        ("not_equal", "is not"),
    ],
}

# --------------------------------------------------------------------------
# Triggers
# --------------------------------------------------------------------------
_HYPE_WARNING = (
    "Hype Train events need a Twitch sign-in with the Hype Train permission, and Twitch decides when a "
    "train starts, so this can go a long time without firing."
)
_HYPE_PROGRESS_WARNING = (
    "Fires on every contribution during a Hype Train, which can be many times a minute. Add a condition "
    "(for example on Level) or a cooldown to avoid repeats."
)


def _t(value, label, group, hint, fires=True, warning=None, badge=None) -> Dict[str, Any]:
    """*badge* is the short tag the trigger list shows next to a warning (default "May not fire")."""
    return {
        "value": value,
        "label": label,
        "group": group,
        "hint": hint,
        "fires": fires,
        "warning": warning,
        "badge": badge,
    }


TRIGGERS: List[Dict[str, Any]] = [
    _t("twitch_bits", "Bits cheered", "Twitch", "Someone cheers bits in your channel."),
    _t("twitch_sub", "New subscriber", "Twitch", "Someone subscribes for the first time."),
    _t("twitch_resub", "Resubscription", "Twitch", "A subscriber shares a resub message."),
    _t("twitch_giftsub", "Gifted subs", "Twitch", "Someone gifts one or more subs."),
    _t("twitch_follow", "New follower", "Twitch", "Someone follows your channel."),
    _t("twitch_raid", "Raid", "Twitch", "Another streamer raids your channel."),
    _t(
        "twitch_points",
        "Channel points reward",
        "Twitch",
        "A viewer redeems a channel points reward.",
    ),
    _t("twitch_chat_message", "Chat message", "Twitch", "Someone sends a chat message."),
    _t(
        "twitch_hype_train_start",
        "Hype Train started",
        "Twitch",
        "A Hype Train begins.",
        warning=_HYPE_WARNING,
    ),
    _t(
        "twitch_hype_train_end",
        "Hype Train ended",
        "Twitch",
        "A Hype Train ends.",
        warning=_HYPE_WARNING,
    ),
    _t("twitch_stream_online", "Stream went live", "Twitch", "Your Twitch stream starts."),
    _t("twitch_stream_offline", "Stream ended", "Twitch", "Your Twitch stream ends."),
    _t(
        "twitch_hype_train_progress",
        "Hype Train progress",
        "Twitch",
        "Someone adds to a running Hype Train.",
        warning=_HYPE_PROGRESS_WARNING,
        badge="Fires often",
    ),
    _t("twitch_poll_begin", "Poll started", "Twitch", "A Twitch poll starts in your channel."),
    _t("twitch_poll_end", "Poll ended", "Twitch", "A Twitch poll ends; the winner is known."),
    _t("twitch_prediction_begin", "Prediction started", "Twitch", "A prediction opens for bets."),
    _t("twitch_prediction_lock", "Prediction locked", "Twitch", "A prediction stops taking bets."),
    _t(
        "twitch_prediction_end",
        "Prediction ended",
        "Twitch",
        "A prediction pays out to the winning outcome, or is canceled and refunded.",
    ),
    _t(
        "twitch_ad_break_begin",
        "Ad break started",
        "Twitch",
        "An ad break starts, from your ad schedule or started by hand. Needs a Twitch sign-in with the ads permission.",
    ),
    _t(
        "twitch_channel_update",
        "Title or category changed",
        "Twitch",
        "Your stream title, category or language changes.",
    ),
    _t(
        "twitch_shoutout_received",
        "Shoutout received",
        "Twitch",
        "Another channel gives you a Twitch shoutout.",
    ),
    _t("youtube_chat_message", "Chat message", "YouTube", "Someone chats in your live stream."),
    _t("twitch_charity_donation", "Charity donation", "Twitch", "Someone donates to your Twitch charity campaign. Needs a Twitch sign-in made after this update: open Settings → Twitch and click Connect once."),
    _t("twitch_charity_progress", "Charity campaign progress", "Twitch", "Your Twitch charity campaign's total changes. Needs a Twitch sign-in made after this update: open Settings → Twitch and click Connect once."),
    _t("twitch_shield_mode", "Shield Mode on or off", "Twitch", "You or a moderator turns Shield Mode on or off."),
    _t("twitch_ban", "Viewer banned or timed out", "Twitch", "A viewer is banned or timed out in your chat."),
    _t("twitch_unban", "Viewer unbanned", "Twitch", "A banned viewer is unbanned."),
    _t("twitch_vip_change", "VIP added or removed", "Twitch", "Someone gets or loses VIP in your channel. Needs a Twitch sign-in made after this update: open Settings → Twitch and click Connect once."),
    _t("twitch_mod_change", "Moderator added or removed", "Twitch", "Someone is made a moderator or stops being one. Needs a Twitch sign-in made after this update: open Settings → Twitch and click Connect once."),
    _t("youtube_member", "New member", "YouTube", "Someone becomes a channel member."),
    _t(
        "youtube_member_milestone",
        "Membership milestone",
        "YouTube",
        "A member celebrates a membership milestone.",
    ),
    _t(
        "youtube_gift_membership",
        "Gifted memberships",
        "YouTube",
        "Someone gifts memberships.",
    ),
    _t("youtube_superchat", "Super Chat", "YouTube", "Someone sends a Super Chat."),
    _t("youtube_supersticker", "Super Sticker", "YouTube", "Someone sends a Super Sticker."),
    _t(
        "donation",
        "Tip / donation",
        "Tips",
        "A tip arrives through Streamlabs, StreamElements or a YouTube Super Chat.",
    ),
    _t("obs_scene_changed", "Scene changed", "OBS", "OBS switches to another scene."),
    _t("obs_stream_state", "Streaming started or stopped", "OBS", "OBS starts or stops streaming."),
    _t("obs_record_state", "Recording started or stopped", "OBS", "OBS starts or stops recording."),
    _t("obs_input_mute", "Audio source muted or unmuted", "OBS", "An OBS audio source is muted or unmuted."),
    _t(
        "obs_replay_saved",
        "Replay saved",
        "OBS",
        "OBS saves the replay buffer (the Save replay action, a hotkey in OBS or Instant replay).",
    ),
    _t(
        "game_unlock",
        "Trophy or achievement unlocked",
        "Games",
        "You earn a PlayStation trophy, or a Steam or RetroAchievements achievement (Games Tracker).",
    ),
    _t("kick_chat_message", "Chat message", "Kick", "Someone chats in your Kick channel."),
    _t("kick_follow", "New follower", "Kick", "Someone follows you on Kick (Kick doesn't always send these)."),
    _t("kick_subscription", "Subscription", "Kick", "Someone subscribes or resubscribes on Kick."),
    _t("kick_gift_subscription", "Gifted subs", "Kick", "Someone gifts subs on Kick."),
    _t("kick_host", "Host / raid", "Kick", "Another channel hosts (raids) you on Kick."),
    _t("kick_kicks_gifted", "Kicks gifted", "Kick", "Someone sends Kicks (when Kick sends them to Mycelian)."),
    _t("kick_stream_online", "Stream went live", "Kick", "Your Kick stream starts."),
    _t("kick_stream_offline", "Stream ended", "Kick", "Your Kick stream ends."),
    _t("discord_message", "Discord message", "Discord",
       "Someone posts in a Discord channel your bot can read (turn it on in Settings → Discord)."),
    _t("discord_member_join", "Discord member joined", "Discord",
       "Someone joins a Discord server your bot is in (turn it on in Settings → Discord)."),
    _t("heart_rate", "Heart rate crosses a value", "Heart rate", "Your BPM goes above, or drops below, the value you set (Pulsoid or HypeRate, Settings → Heart Rate)."),
    _t(
        "game_completed",
        "Game completed",
        "Games",
        "You earn a platinum, or every achievement in a Steam or RetroAchievements game.",
    ),
    _t("game_started", "New game started", "Games", "A game shows up in your PlayStation, Steam or RetroAchievements library."),
    _t(
        "game_milestone",
        "Completion milestone",
        "Games",
        "A game's completion passes one of the Games Tracker milestones (25, 50, 75% by default).",
    ),
    _t(
        "game_goal_progress",
        "Goal progress",
        "Games",
        "A game goal moves: a manual count changes, or a trophy, achievement or percent counts toward it.",
    ),
    _t(
        "game_goal_completed",
        "Goal completed",
        "Games",
        "A game goal is done. {all_goals_done} is true when it was the game's last open goal.",
    ),
    _t("speedrun_started", "Speedrun started", "Games", "The timer starts in LiveSplit (turn it on in Settings → LiveSplit)."),
    _t("speedrun_split", "Speedrun split", "Games", "You reach a split in LiveSplit. {delta} says how far ahead or behind you are."),
    _t("speedrun_gold", "Gold split", "Games", "A split is your fastest ever. Needs LiveSplit on this computer, with your splits saved."),
    _t("speedrun_finished", "Speedrun finished", "Games", "You finish a run in LiveSplit. {personal_best} says if it is a new record."),
    _t("speedrun_pb", "New personal best", "Games", "You finish a run in LiveSplit faster than ever before."),
    _t("speedrun_reset", "Speedrun reset", "Games",
       "The timer is reset in LiveSplit. Also after a finished run; use the condition “The run was finished” to tell them apart."),
    _t("template_output", "Template result", "Spore Studio",
       "A Spore Studio template reports a result: a wheel stops, a timer finishes, a goal is reached, a subathon "
       "ends and more. Pick the template and result, or leave them on Any."),
    _t("giveaway_started", "Giveaway started", "Chatbot", "You start taking giveaway entries."),
    _t("giveaway_entry", "Giveaway entry", "Chatbot", "Someone enters the giveaway."),
    _t("giveaway_closed", "Giveaway entries closed", "Chatbot", "The giveaway stops taking entries."),
    _t("giveaway_winner", "Giveaway winner picked", "Chatbot", "Giveaway winners are drawn."),
    _t("viewer_queue_joined", "Viewer joined the queue", "Chatbot", "Someone joins the viewer queue (!join)."),
    _t("viewer_queue_picked", "Viewers picked from the queue", "Chatbot", "You pick the next viewers from the queue."),
    _t("qa_question_asked", "Question asked", "Chatbot", "Someone asks a question with !ask (Q&A)."),
    _t("qa_question_shown", "Question shown", "Chatbot", "A Q&A question goes up on screen."),
    _t("minigame_started", "Mini-game started", "Chatbot", "Trivia, a marble race, Plinko or a bits race starts."),
    _t("minigame_finished", "Mini-game finished", "Chatbot", "A mini-game ends and the winner is known."),
    _t("bingo_started", "Bingo started", "Chatbot", "A round of stream bingo starts."),
    _t("bingo_square", "Bingo square ticked", "Chatbot", "Something on the stream bingo board happened: its square is ticked."),
    _t("bingo_won", "Bingo won", "Chatbot", "A viewer has every one of their bingo squares ticked."),
    _t("song_request_added", "Song requested", "Chatbot", "A song request is added to the Spotify queue."),
    _t("song_request_skipped", "Song request skipped", "Chatbot", "A requested song is skipped."),
    _t("chatbot_poll_started", "Chat poll started", "Chatbot", "A poll from Mycelian's poll overlay starts."),
    _t("chatbot_poll_ended", "Chat poll ended", "Chatbot", "A poll from Mycelian's poll overlay ends; the winner is known."),
    _t("chat_speed_up", "Chat speeds up", "Chatbot",
       "Chat on Twitch, YouTube or Kick suddenly gets much faster than normal. Great for automatic clips."),
    _t("chat_combo", "Chat combo", "Chatbot",
       "Several different viewers send the same word, phrase or emote within a few seconds."),
    _t("twitch_watch_streak", "Watch streak shared", "Twitch", "A viewer shares their watch streak in chat."),
    _t("twitch_goal_progress", "Creator goal progress", "Twitch", "A Twitch creator goal starts or moves (followers, subs…)."),
    _t("twitch_goal_end", "Creator goal ended", "Twitch",
       "A Twitch creator goal ends. {is_achieved} says if it was reached."),
    _t("twitch_sub_ended", "Subscription ended", "Twitch", "A viewer's subscription runs out."),
    _t("twitch_ad_warning", "Ad coming up", "Twitch",
       "A scheduled ad is about to start. Needs the ad manager turned on (Chatbot → Ads); it warns as early as "
       "the ad manager's warning time."),
    _t("twitch_ad_break_end", "Ad break ended", "Twitch",
       "An ad break finishes. Needs the ad manager turned on (Chatbot → Ads)."),
    _t("twitch_sub_upgrade", "Sub upgraded", "Twitch",
       "A viewer moves from a Prime sub or a gifted sub to one they pay for."),
    _t("twitch_pay_it_forward", "Gifted sub paid forward", "Twitch",
       "A viewer who got a gifted sub passes it on by gifting one."),
    _t("twitch_bits_badge", "Bits badge earned", "Twitch", "A viewer shares a new bits badge in chat."),
    _t("kick_reward", "Channel points reward", "Kick", "Someone redeems a channel points reward on Kick."),
    _t("youtube_gift", "Jewels gift", "YouTube", "Someone sends a gift bought with Jewels."),
    _t("youtube_stream_online", "Stream went live", "YouTube", "Your YouTube live stream starts (when Mycelian finds its chat)."),
    _t("youtube_stream_offline", "Stream ended", "YouTube", "Your YouTube live stream ends."),
    _t("spotify_song_changed", "Song changed", "Spotify", "Spotify starts playing a different song."),
    _t("alert_started", "Alert started", "Alerts", "An alert starts playing on your overlay (including replays and tests)."),
    _t("alert_finished", "Alert finished", "Alerts", "An alert finishes playing, or is skipped."),
    _t("variable_changed", "Variable changed", "Variables",
       "A global variable or counter changes (Set a variable, Change a counter). A connector never runs from its "
       "own change, and chains stop after 3 connectors."),
    _t("obs_virtualcam_state", "Virtual camera on or off", "OBS", "The OBS virtual camera starts or stops."),
    _t("obs_studio_mode", "Studio mode on or off", "OBS", "OBS studio mode is turned on or off."),
    _t("obs_replay_buffer_state", "Replay buffer on or off", "OBS", "The OBS replay buffer starts or stops."),
    _t("hotkey", "Hotkey", "Controls", "You press a key combination anywhere on this computer."),
    _t("streamdeck", "Stream Deck button", "Controls", "You press this connector's Stream Deck button."),
    _t(
        "webhook",
        "Webhook",
        "Controls",
        "Another app or script calls this connector's web address.",
    ),
    _t("timer", "Every few minutes", "Time", "Runs again and again on a fixed interval."),
    _t("schedule", "At a set time", "Time", "Runs at a time of day, on the days you choose."),
    _t("any", "Any event", "Other", "Runs for every event above; use conditions to narrow it."),
]

# Icons for the newer triggers (the editor and the connector cards share them).
# Twitch / YouTube / OBS triggers also get their service's logo from the prefix.
EXTRA_TRIGGER_ICONS: Dict[str, str] = {
    "template_output": "auto_awesome",
    "speedrun_started": "timer", "speedrun_split": "flag", "speedrun_gold": "military_tech",
    "speedrun_finished": "sports_score", "speedrun_pb": "emoji_events", "speedrun_reset": "restart_alt",
    "giveaway_started": "redeem", "giveaway_entry": "how_to_reg", "giveaway_closed": "block",
    "giveaway_winner": "emoji_events",
    "viewer_queue_joined": "group_add", "viewer_queue_picked": "how_to_reg",
    "qa_question_asked": "help", "qa_question_shown": "live_help",
    "minigame_started": "casino", "minigame_finished": "emoji_events",
    "bingo_started": "grid_on", "bingo_square": "check_box", "bingo_won": "emoji_events",
    "song_request_added": "queue_music", "song_request_skipped": "skip_next",
    "chatbot_poll_started": "poll", "chatbot_poll_ended": "how_to_vote",
    "chat_speed_up": "speed", "chat_combo": "auto_awesome_motion",
    "twitch_watch_streak": "local_fire_department", "twitch_goal_progress": "trending_up",
    "twitch_goal_end": "flag_circle", "twitch_sub_ended": "star_border",
    "twitch_sub_upgrade": "upgrade", "twitch_pay_it_forward": "volunteer_activism",
    "twitch_bits_badge": "military_tech", "kick_reward": "toll", "youtube_gift": "redeem",
    "twitch_ad_warning": "timer", "twitch_ad_break_end": "play_circle",
    "youtube_stream_online": "sensors", "youtube_stream_offline": "sensors_off",
    "spotify_song_changed": "music_note",
    "alert_started": "notifications_active", "alert_finished": "notifications_off",
    "variable_changed": "data_object",
    "obs_virtualcam_state": "videocam", "obs_studio_mode": "view_column", "obs_replay_buffer_state": "replay",
}
# Picker group icons for the groups above.
EXTRA_GROUP_ICONS: Dict[str, str] = {
    "Spore Studio": "auto_awesome", "Chatbot": "smart_toy", "Spotify": "music_note",
    "Alerts": "notifications_active", "Variables": "data_object",
}

# --------------------------------------------------------------------------
# Alert types for the "Play alert" action
# --------------------------------------------------------------------------
ALERT_TYPES: List[Tuple[str, str]] = [
    ("bit", "Bits"),
    ("sub", "Subscription"),
    ("resub", "Resubscription"),
    ("giftsub", "Gifted subs"),
    ("streak", "Watch streak"),
    ("donation", "Donation"),
    ("raid", "Raid"),
    ("follow", "Follow"),
    ("point", "Channel points reward"),
]

# --------------------------------------------------------------------------
# Date format presets for {key:FORMAT}
# --------------------------------------------------------------------------
DATE_FORMATS: List[Dict[str, str]] = [
    {"format": "%H:%M", "label": "24-hour time"},
    {"format": "%-I:%M %p", "label": "12-hour time"},
    {"format": "%H:%M:%S", "label": "Time with seconds"},
    {"format": "%Y-%m-%d", "label": "ISO date"},
    {"format": "%b %-d", "label": "Short date"},
    {"format": "%A, %B %-d, %Y", "label": "Long date"},
    {"format": "%A", "label": "Day name"},
    {"format": "%B", "label": "Month name"},
    {"format": "%Y", "label": "Year"},
    {"format": "%b %-d, %-I:%M %p", "label": "Date and time"},
]


# --------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------
def _type_value(trigger_type: Any) -> str:
    return str(getattr(trigger_type, "value", trigger_type) or "")


def global_variable_entries() -> List[Dict[str, Any]]:
    """One ``{global.name}`` entry per saved global variable (Set a variable / Change a counter)."""
    try:
        from .global_variables import get_global_variables

        values = get_global_variables().all()
    except Exception:
        return []
    return [_v(f"global.{name}", f"Global variable “{name}”", value, "Global variables") for name, value in values.items()]


def variables_for(trigger_type: Any) -> List[Dict[str, Any]]:
    """Event variables for *trigger_type*, the always-available ones, then saved global variables."""
    return [*EVENT_VARIABLES.get(_type_value(trigger_type), []), *ALWAYS_VARIABLES, *global_variable_entries()]


def condition_field(trigger_type: Any, key: str) -> Optional[Dict[str, str]]:
    """The CONDITION_FIELDS entry for *key* on *trigger_type*, or None."""
    for item in CONDITION_FIELDS.get(_type_value(trigger_type), []):
        if item["key"] == key:
            return item
    return None


def trigger_info(trigger_type: Any) -> Optional[Dict[str, Any]]:
    value = _type_value(trigger_type)
    for item in TRIGGERS:
        if item["value"] == value:
            return item
    return None


# Typed values for the sample events (examples above are display text).
_SAMPLES: Dict[str, Dict[str, Any]] = {
    "twitch_bits": {
        "username": "TestUser",
        "amount": 100,
        "message": "Take my bits!",
        "user_id": "123456789",
        "is_anonymous": False,
        "bits_type": "cheer",
    },
    "twitch_sub": {
        "username": "TestUser",
        "tier": 1,
        "message": "Happy to be here!",
        "months": 1,
        "user_id": "123456789",
    },
    "twitch_resub": {
        "username": "TestUser",
        "tier": 1,
        "months": 12,
        "streak_months": 6,
        "message": "A whole year!",
        "user_id": "123456789",
    },
    "twitch_giftsub": {
        "username": "GenerousViewer",
        "gift_count": 5,
        "tier": 1,
        "is_anonymous": False,
        "cumulative_total": 25,
        "user_id": "123456789",
    },
    "twitch_follow": {
        "username": "TestUser",
        "user_id": "123456789",
        "followed_at": _SAMPLE_UTC,
    },
    "twitch_raid": {
        "username": "FriendlyStreamer",
        "viewer_count": 42,
        "from_user_id": "987654321",
        "to_user_id": "123456789",
    },
    "twitch_points": {
        "username": "TestUser",
        "reward_name": "Hydrate!",
        "reward_title": "Hydrate!",
        "reward_id": "a1b2c3d4-0000-0000-0000-000000000000",
        "reward_cost": 500,
        "user_input": "Drink some water",
        "user_id": "123456789",
    },
    "twitch_chat_message": {
        "username": "TestUser",
        "message": "!hello there",
        "is_command": True,
        "command": "hello",
        "user_id": "123456789",
        "is_moderator": False,
        "badges": "subscriber,vip",
        "emotes": "Kappa",
        "message_id": "c1a2b3d4-0000-4000-8000-000000000000",
    },
    "twitch_hype_train_start": {
        "top_contributors": "TestUser (bits 500), OtherUser (subscription 2)",
        "level": 1,
        "total": 1200,
        "goal": 2000,
        "started_at": _SAMPLE_UTC,
        "expires_at": _SAMPLE_UTC + _dt.timedelta(minutes=5),
    },
    "twitch_hype_train_end": {
        "top_contributors": "TestUser (bits 500), OtherUser (subscription 2)",
        "level": 3,
        "total": 6500,
        "started_at": _SAMPLE_UTC,
        "ended_at": _SAMPLE_UTC + _dt.timedelta(minutes=12),
        "cooldown_ends_at": _SAMPLE_UTC + _dt.timedelta(minutes=72),
    },
    "twitch_stream_online": {
        "stream_id": "40000000000",
        "stream_type": "live",
        "started_at": _SAMPLE_UTC,
    },
    "twitch_stream_offline": {},
    "twitch_hype_train_progress": {
        "level": 2,
        "progress": 800,
        "goal": 2000,
        "total": 3200,
        "type": "regular",
        "is_shared_train": False,
        "all_time_high_level": 5,
    },
    "twitch_poll_begin": {
        "title": "Which game next?",
        "choices": "Elden Ring, Celeste",
        "total_votes": 0,
        "poll_id": "ed961efd-8a3f-4cf5-a9d0-e616c590cd2a",
    },
    "twitch_poll_end": {
        "title": "Which game next?",
        "winner": "Celeste",
        "winner_votes": 18,
        "total_votes": 30,
        "choices": "Elden Ring, Celeste",
        "status": "completed",
        "poll_id": "ed961efd-8a3f-4cf5-a9d0-e616c590cd2a",
    },
    "twitch_prediction_begin": {
        "title": "Will we beat the boss?",
        "outcomes": "Yes, No",
        "template": "predictions",
        "prediction_id": "1243456",
    },
    "twitch_prediction_lock": {
        "title": "Will we beat the boss?",
        "outcomes": "Yes, No",
        "points": 12500,
        "users": 24,
        "template": "predictions",
        "prediction_id": "1243456",
    },
    "twitch_prediction_end": {
        "title": "Will we beat the boss?",
        "winner": "Yes",
        "status": "resolved",
        "points": 12500,
        "users": 24,
        "outcomes": "Yes, No",
        "template": "predictions",
        "prediction_id": "1243456",
    },
    "twitch_ad_break_begin": {"duration_seconds": 90, "is_automatic": True, "requester": ""},
    "twitch_channel_update": {
        "title": "Speedrunning all day!",
        "category": "Celeste",
        "previous_category": "Just Chatting",
        "category_changed": True,
        "language": "en",
    },
    "twitch_shoutout_received": {
        "username": "FriendlyStreamer",
        "user_login": "friendlystreamer",
        "viewer_count": 120,
    },
    "twitch_charity_donation": {"username": "TestUser", "user_login": "testuser", "user_id": "123456789", "amount": 10, "currency": "USD", "charity_name": "Example Charity"},
    "twitch_charity_progress": {"current_amount": 250, "target_amount": 1000, "currency": "USD", "percent": 25, "charity_name": "Example Charity"},
    "twitch_shield_mode": {"active": True, "moderator": "ModName"},
    "twitch_ban": {"username": "TestUser", "user_login": "testuser", "user_id": "123456789", "moderator": "ModName", "reason": "spam", "is_permanent": False, "duration_seconds": 600},
    "twitch_unban": {"username": "TestUser", "user_login": "testuser", "user_id": "123456789", "moderator": "ModName"},
    "twitch_vip_change": {"username": "TestUser", "user_login": "testuser", "user_id": "123456789", "added": True},
    "twitch_mod_change": {"username": "TestUser", "user_login": "testuser", "user_id": "123456789", "added": True},
    "youtube_chat_message": {
        "username": "TestUser",
        "message": "Hello chat!",
        "user_id": "UCabc123",
    },
    "youtube_member": {
        "username": "TestUser",
        "member_level": "Member",
        "message": "Just joined!",
        "is_upgrade": False,
    },
    "youtube_member_milestone": {
        "username": "TestUser",
        "months": 6,
        "member_level": "Member",
        "message": "Half a year!",
    },
    "youtube_gift_membership": {
        "username": "GenerousViewer",
        "gift_count": 5,
        "quantity": 5,
        "member_level": "Member",
    },
    "youtube_superchat": {
        "username": "TestUser",
        "amount": 5.0,
        "currency": "USD",
        "display_amount": "$5.00",
        "message": "Hello chat!",
    },
    "youtube_supersticker": {
        "username": "TestUser",
        "amount": 5.0,
        "currency": "USD",
        "display_amount": "$5.00",
        "message": "",
    },
    "donation": {
        "username": "KindViewer",
        "amount": 5.0,
        "currency": "USD",
        "formatted_amount": "$5.00",
        "display_amount": "$5.00",
        "message": "Keep it up!",
        "source": "streamlabs",
        "original_amount": 5.0,
        "original_currency": "USD",
    },
    "timer": {"interval_seconds": 300, "timer_id": "test"},
    "schedule": {"specific_time": "19:30", "days_of_week": []},
    "hotkey": {"combo": "ctrl+shift+f", "key_code": "f", "modifiers": ["ctrl", "shift"]},
    "streamdeck": {"connector_id": ""},
    "webhook": {
        "username": "TestUser",
        "message": "Hello from a webhook",
        "amount": 5,
    },
    "obs_scene_changed": {"scene_name": "Gameplay", "previous_scene_name": "Starting Soon"},
    "obs_stream_state": {
        "state": "started",
        "output_active": True,
        "output_state": "OBS_WEBSOCKET_OUTPUT_STARTED",
    },
    "obs_record_state": {
        "state": "started",
        "output_active": True,
        "output_state": "OBS_WEBSOCKET_OUTPUT_STARTED",
    },
    "obs_input_mute": {"input_name": "Mic/Aux", "input_muted": True},
    "obs_replay_saved": {
        "file_path": "C:/Videos/Replay 2026-03-14 19-30-00.mkv",
        "file_name": "Replay 2026-03-14 19-30-00.mkv",
    },
    "heart_rate": {"bpm": 142, "previous_bpm": 118, "min": 64, "max": 151, "avg": 96},
    "discord_message": {"username": "mossymika", "display_name": "Mossy Mika", "message": "!clip that was amazing",
                        "is_command": True, "command": "clip", "channel_name": "stream-chat",
                        "channel_id": "112233445566778899", "guild_name": "Mycelian Community",
                        "guild_id": "111111111111111111", "user_id": "998877665544332211", "message_id": "1"},
    "kick_chat_message": {"username": 'MossyMika', "message": '!hello there', "is_command": True, "command": 'hello', "badges": 'subscriber/3', "user_id": '123456', "message_id": 'a1b2c3'},
    "kick_follow": {"username": 'MossyMika'},
    "kick_subscription": {"username": 'MossyMika', "months": 3},
    "kick_gift_subscription": {"username": 'MossyMika', "count": 5, "recipients": 'a, b, c'},
    "kick_host": {"username": 'MossyMika', "viewers": 42, "message": 'Hosting you!'},
    "kick_kicks_gifted": {"username": 'MossyMika', "amount": 100, "gift_name": 'Rage Quit', "message": 'GG!'},
    "kick_stream_online": {"title": 'Speedruns!'},
    "kick_stream_offline": {},
    "discord_member_join": {"username": "newfriend", "display_name": "New Friend", "guild_name": "Mycelian Community",
                            "guild_id": "111111111111111111", "member_count": 1234, "user_id": "998877665544332211"},
    "game_unlock": {
        "kind": "unlock",
        "platform": "psn",
        "platform_name": "PlayStation",
        "platform_label": "PS5",
        "game_id": "NPWR22810_00",
        "game_title": "Elden Ring",
        "progress": 78,
        "earned": 33,
        "total": 42,
        "unlock_name": "Legendary Armaments",
        "unlock_grade": "gold",
        "unlock_description": "Acquire all legendary armaments",
        "unlock_rarity": 12.4,
        "unlock_icon": "",
        "unlock_points": "",
        "unlock_hardcore": "",
        "milestone": "",
    },
    "game_completed": {
        "kind": "completed",
        "platform": "psn",
        "platform_name": "PlayStation",
        "platform_label": "PS5",
        "game_id": "NPWR39127_00",
        "game_title": "Astro Bot",
        "progress": 100,
        "earned": 50,
        "total": 50,
        "milestone": "",
    },
    "game_started": {
        "kind": "started",
        "platform": "steam",
        "platform_name": "Steam",
        "platform_label": "Steam",
        "game_id": "1145360",
        "game_title": "Hades",
        "progress": 0,
        "earned": 0,
        "total": 49,
        "milestone": "",
    },
    "game_milestone": {
        "kind": "milestone",
        "platform": "psn",
        "platform_name": "PlayStation",
        "platform_label": "PS5",
        "game_id": "NPWR22810_00",
        "game_title": "Elden Ring",
        "progress": 52,
        "earned": 22,
        "total": 42,
        "milestone": 50,
    },
    "game_goal_progress": {
        "kind": "goal_progress",
        "platform": "psn",
        "platform_name": "PlayStation",
        "platform_label": "PS5",
        "game_id": "NPWR22810_00",
        "game_title": "Elden Ring",
        "progress": 78,
        "earned": 33,
        "total": 42,
        "milestone": "",
        "goal_id": "a1b2c3d4e5",
        "goal_name": "Get all endings",
        "goal_type": "manual",
        "goal_current": 3,
        "goal_target": 5,
        "goal_progress": 60,
        "goal_completed": False,
        "goals_done": 1,
        "goals_total": 3,
        "goals_remaining": 2,
        "all_goals_done": False,
    },
    "game_goal_completed": {
        "kind": "goal_completed",
        "platform": "psn",
        "platform_name": "PlayStation",
        "platform_label": "PS5",
        "game_id": "NPWR22810_00",
        "game_title": "Elden Ring",
        "progress": 78,
        "earned": 33,
        "total": 42,
        "milestone": "",
        "goal_id": "a1b2c3d4e5",
        "goal_name": "Get all endings",
        "goal_type": "manual",
        "goal_current": 5,
        "goal_target": 5,
        "goal_progress": 100,
        "goal_completed": True,
        "goals_done": 2,
        "goals_total": 3,
        "goals_remaining": 1,
        "all_goals_done": False,
    },
}


def _typed_example(example: Any, kind: Optional[str]) -> Any:
    if kind == "bool":
        return str(example).lower() == "true"
    if kind == "number":
        try:
            num = float(example)
        except (TypeError, ValueError):
            return example
        return int(num) if num.is_integer() else num
    return example


for _type, _rows in _EXTRA_FIELDS.items():
    _SAMPLES.setdefault(_type, {key: _typed_example(example, kind) for key, _label, example, kind in _rows})
del _type, _rows
_SAMPLES["template_output"]["result"] = "Free sub"


def _trigger_value(trigger: Any, key: str, default: Any = None) -> Any:
    if trigger is None:
        return default
    if isinstance(trigger, Mapping):
        return trigger.get(key, default)
    return getattr(trigger, key, default)


def sample_event(trigger_type: Any, trigger: Any = None) -> Dict[str, Any]:
    """Realistic event data for *trigger_type*, including ``event_type``.

    *trigger* (a trigger object or its config dict) tailors the sample so a test
    run actually fires: hotkey -> its own combination; streamdeck -> its
    ``connector_id``; timer -> its ``trigger_id`` / ``interval_seconds``;
    schedule -> its ``trigger_id`` / ``specific_time`` / ``days_of_week``.
    Conditions are not considered.
    """
    value = _type_value(trigger_type)
    if value == "any":
        data: Dict[str, Any] = {}
        for sample in _SAMPLES.values():
            for key, item in sample.items():
                data.setdefault(key, copy.deepcopy(item))
        data["event_type"] = "twitch_chat_message"
    else:
        data = copy.deepcopy(_SAMPLES.get(value, {}))
        data["event_type"] = value
    data.setdefault("timestamp", time.time())
    data.setdefault("source", "test")

    if value == "hotkey":
        from .hotkey_listener import normalize_hotkey_combo

        combo = ""
        if trigger is not None and hasattr(trigger, "combo") and callable(trigger.combo):
            combo = trigger.combo()
        if not combo:
            combo = normalize_hotkey_combo(
                _trigger_value(trigger, "key_combination", "") or ""
            )
        if combo:
            parts = combo.split("+")
            data.update({"combo": combo, "key_code": parts[-1], "modifiers": parts[:-1]})
    elif value == "streamdeck":
        connector_id = _trigger_value(trigger, "connector_id", "") or ""
        data["connector_id"] = connector_id
    elif value == "timer":
        data["timer_id"] = _trigger_value(trigger, "trigger_id", "") or "test"
        interval = _trigger_value(trigger, "interval_seconds", None)
        if interval not in (None, ""):
            try:
                data["interval_seconds"] = int(float(interval))
            except (TypeError, ValueError, OverflowError):
                pass
    elif value == "schedule":
        trigger_id = _trigger_value(trigger, "trigger_id", "") or ""
        if trigger_id:
            data["trigger_id"] = trigger_id
        specific = _trigger_value(trigger, "specific_time", "") or ""
        if specific:
            data["specific_time"] = specific
        days = _trigger_value(trigger, "days_of_week", None)
        if days:
            data["days_of_week"] = list(days)
    elif value == "webhook":
        payload = {k: v for k, v in data.items() if k in ("username", "message", "amount")}
        data["payload"] = payload
    elif value == "heart_rate":
        # Cross the connector's own value in its direction so a test run fires.
        try:
            threshold = int(float(_trigger_value(trigger, "threshold", 120) or 120))
        except (TypeError, ValueError, OverflowError):
            threshold = 120
        if str(_trigger_value(trigger, "direction", "above") or "above") == "below":
            data.update({"previous_bpm": threshold + 6, "bpm": max(1, threshold - 6)})
        else:
            data.update({"previous_bpm": max(0, threshold - 6), "bpm": threshold + 6})
        data["max"] = max(int(data.get("max") or 0), int(data["bpm"]))
        data["min"] = min(int(data.get("min") or data["bpm"]), int(data["bpm"]))
    elif value == "chat_speed_up":
        # Cross the connector's own limits so a test run fires.
        times = max(float(data["times_faster"]), float(_trigger_value(trigger, "times_faster", 3) or 3))
        rate = max(int(data["messages_per_minute"]), int(_trigger_value(trigger, "min_per_minute", 20) or 20))
        data.update({"times_faster": times, "messages_per_minute": rate, "normal_per_minute": round(rate / times, 1),
                     "previous_per_minute": 0, "previous_times_faster": 0})
    elif value == "chat_combo":
        viewers = max(2, int(_trigger_value(trigger, "viewers", 5) or 5))
        data.update({"viewers": viewers, "recent_ages": [0.5] * (viewers - 1), "own_age": None})
        wanted = str(_trigger_value(trigger, "text", "") or "").strip()
        if wanted:
            data["text"] = wanted
    elif value == "discord_message":
        channel = str(_trigger_value(trigger, "channel", "") or "").strip().lstrip("#")
        if channel:
            if channel.isdigit():
                data["channel_id"] = channel
            else:
                data["channel_name"] = channel
        contains = str(_trigger_value(trigger, "contains", "") or "").strip()
        if contains and contains.casefold() not in str(data.get("message") or "").casefold():
            data["message"] = f"{data.get('message', '')} {contains}".strip()
    elif value == "template_output":
        for key in ("template", "output"):
            wanted = str(_trigger_value(trigger, key, "") or "").strip()
            if wanted:
                data[key] = wanted
    elif value == "variable_changed":
        wanted = str(_trigger_value(trigger, "variable", "") or "").strip().lower()
        if wanted:
            data["variable"] = wanted.removeprefix("global.")
    elif value.startswith("game_"):
        # Match the trigger's own filters so a test run fires.
        platform = str(_trigger_value(trigger, "platform", "") or "").lower()
        name, system = {"psn": ("PlayStation", "PS5"), "steam": ("Steam", "Steam"),
                        "retro": ("RetroAchievements", "SNES")}.get(platform, ("", ""))
        if name and platform != data.get("platform"):
            data.update({"platform": platform, "platform_name": name, "platform_label": system})
            if platform != "psn" and data.get("unlock_grade") not in (None, ""):
                data["unlock_grade"] = "achievement"
        grade = str(_trigger_value(trigger, "grade", "") or "").lower()
        if value == "game_unlock" and grade not in ("", "any"):
            data["unlock_grade"] = grade
        if value == "game_unlock" and data.get("platform") == "retro":
            data.update({"unlock_points": 10, "unlock_hardcore": True})
        if value in ("game_goal_progress", "game_goal_completed"):
            game = str(_trigger_value(trigger, "game", "") or "").strip()
            goal = str(_trigger_value(trigger, "goal", "") or "").strip()
            kind = str(_trigger_value(trigger, "goal_kind", "") or "").lower()
            if game:
                data["game_title"] = game
            if goal:
                data["goal_name"] = goal
            if kind not in ("", "any"):
                data["goal_type"] = "count" if kind == "auto" else kind
        milestone = _trigger_value(trigger, "milestone", 0)
        if value == "game_milestone" and milestone:
            try:
                data["milestone"] = int(float(milestone))
            except (TypeError, ValueError, OverflowError):
                pass
    return data


def example_context(
    trigger_type: Any,
    connector_name: str = "",
    trigger_count: int = 0,
    trigger: Any = None,
) -> Dict[str, Any]:
    """Placeholder context for the live preview: sample event + always variables.

    ``substitute_connector_placeholders(text, example_context(...))`` renders the
    preview. Date-like values are real datetimes / epoch numbers, so
    ``{time:%-I:%M %p}`` previews correctly.
    """
    from .connector_core import message_after_trigger_conditions

    event = sample_event(trigger_type, trigger)
    conditions = list(_trigger_value(trigger, "conditions", None) or [])
    conditions = [c for c in conditions if isinstance(c, TriggerCondition)]
    ctx: Dict[str, Any] = dict(event)
    ctx.update(
        {
            "trigger_type": _type_value(trigger_type),
            "connector_name": connector_name or "My connector",
            "trigger_count": int(trigger_count or 0) + 1,
            "triggered_at": time.time(),
            "message_after_conditions": message_after_trigger_conditions(
                str(event.get("message", "")), conditions
            ),
        }
    )
    for key, item in clock_variables().items():
        ctx.setdefault(key, item)
    ctx.setdefault("games", _sample_games())
    ctx.setdefault("heart_rate", {"bpm": "92", "min": "64", "max": "151", "avg": "96"})
    ctx.setdefault("global", {e["key"][7:]: e["example"] for e in global_variable_entries()})
    return ctx


def _sample_games() -> Dict[str, Any]:
    """Example ``{games.*}`` values for the preview (dotted keys in ALWAYS_VARIABLES)."""
    out: Dict[str, Any] = {}
    for item in ALWAYS_VARIABLES:
        key = item["key"]
        if not key.startswith("games."):
            continue
        node = out
        parts = key.split(".")[1:]
        for part in parts[:-1]:
            node = node.setdefault(part, {})
        node[parts[-1]] = item["example"]
    return out


def _condition_parts(condition: Any) -> Tuple[str, str, Any, str]:
    if isinstance(condition, Mapping):
        op = condition.get("operator", "")
        return (
            str(condition.get("field", "")),
            str(getattr(op, "value", op) or ""),
            condition.get("value"),
            str(condition.get("join", "and") or "and"),
        )
    op = getattr(condition, "operator", "")
    return (
        str(getattr(condition, "field", "")),
        str(getattr(op, "value", op) or ""),
        getattr(condition, "value", None),
        str(getattr(condition, "join", "and") or "and"),
    )


_OPERATOR_LABELS: Dict[str, str] = {}
for _ops in OPERATORS.values():
    for _value, _label in _ops:
        _OPERATOR_LABELS.setdefault(_value, _label)


def describe_conditions(
    conditions: Iterable[Any],
    field_labels: Optional[Mapping[str, str]] = None,
) -> str:
    """Plain-English summary: "Runs when A and B, or when C".

    *conditions* are TriggerCondition objects or dicts with ``field`` /
    ``operator`` / ``value`` / ``join``. *field_labels* maps field keys to
    labels (e.g. ``{f["key"]: f["label"] for f in CONDITION_FIELDS[t]}``).
    No conditions -> "Runs every time".
    """
    labels = dict(field_labels or {})
    groups: List[List[str]] = []
    for index, condition in enumerate(conditions or []):
        field_key, op, value, join = _condition_parts(condition)
        if not field_key:
            continue
        label = labels.get(field_key, field_key)
        op_label = _OPERATOR_LABELS.get(op, op.replace("_", " "))
        if isinstance(value, bool):
            shown = "true" if value else "false"
        elif value is None or value == "":
            shown = '""'
        else:
            shown = str(value)
        text = f"{label} {op_label} {shown}"
        if not groups or (index > 0 and join.strip().lower() == "or"):
            groups.append([text])
        else:
            groups[-1].append(text)
    if not groups:
        return "Runs every time"
    return "Runs when " + ", or when ".join(" and ".join(g) for g in groups)


def generate_webhook_secret() -> str:
    """A fresh random webhook key (URL-safe)."""
    return secrets.token_urlsafe(24)


def webhook_url(connector_id: str, secret: str = "") -> str:
    """Local URL that fires *connector_id*'s webhook trigger.

    ``http://127.0.0.1:<port>/api/connectors/webhook/<id>?key=<secret>`` where
    the port is the running web engine's (default 5000). Send the key as the
    ``X-Mycelian-Key`` header instead of ``?key=`` to keep it out of logs.
    """
    port = 5000
    try:
        from . import web_engine

        engine = getattr(web_engine, "web_engine_instance", None)
        if engine is not None and getattr(engine, "port", None):
            port = int(engine.port)
    except Exception:
        pass
    url = f"http://127.0.0.1:{port}/api/connectors/webhook/{quote(str(connector_id), safe='')}"
    if secret:
        url += f"?key={quote(str(secret), safe='')}"
    return url


__all__ = [
    "ALERT_TYPES",
    "ALWAYS_VARIABLES",
    "CONDITION_FIELDS",
    "DATE_FORMATS",
    "EVENT_VARIABLES",
    "OPERATORS",
    "TRIGGERS",
    "TriggerType",
    "condition_field",
    "describe_conditions",
    "example_context",
    "generate_webhook_secret",
    "sample_event",
    "trigger_info",
    "variables_for",
    "webhook_url",
]
