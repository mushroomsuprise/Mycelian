#!/usr/bin/env python3
# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""
Unified Spore Studio "Data feed" registry.

Every block in Spore Studio can receive data through the same feed model:

    source  ->  filters  ->  value (formula + text)  ->  actions (one or more)

Feeds are stored in the "v2" shape (``"v": 2``). Older feeds (``mapping`` + one
``target``) are converted by :func:`normalize_feed`, so every load, save and compile
upgrades them. The formula language is shared with the editor and overlays
(``spore_feed_core.js``; Python mirror in :mod:`.feed_formula`).

This module is the single place that describes the pieces of that pipeline so
the editor, codegen, and tests share one definition:

* filter operators and text formatters offered to every block
* the *targets* a feed can send its result to (the only per-block difference)
* the *outputs* each block can publish for other blocks and templates
* normalisation of ``data_feed`` models
* migration of the legacy per-widget wiring (list ``source``, wheel
  ``source``, stat card ``stat_source``, text ``data_display``)
* the merged catalog served to the editor
"""

from __future__ import annotations

import json
import os
import copy
from typing import Any, Dict, List, Optional

# ---------------------------------------------------------------------------
# Filters and formatting (shared by every block)
# ---------------------------------------------------------------------------

FILTER_OPERATORS: List[Dict[str, Any]] = [
    {"id": "eq", "label": "equals", "needs_value": True},
    {"id": "ne", "label": "does not equal", "needs_value": True},
    {"id": "contains", "label": "contains", "needs_value": True},
    {"id": "not_contains", "label": "does not contain", "needs_value": True},
    {"id": "starts_with", "label": "starts with", "needs_value": True},
    {"id": "ends_with", "label": "ends with", "needs_value": True},
    {"id": "regex", "label": "matches regex", "needs_value": True},
    {"id": "gt", "label": "is greater than", "needs_value": True},
    {"id": "gte", "label": "is at least", "needs_value": True},
    {"id": "lt", "label": "is less than", "needs_value": True},
    {"id": "lte", "label": "is at most", "needs_value": True},
    {"id": "between", "label": "is between (min,max)", "needs_value": True},
    {"id": "in_list", "label": "is one of (comma list)", "needs_value": True},
    {"id": "not_in_list", "label": "is not one of (comma list)", "needs_value": True},
    {"id": "empty", "label": "is empty", "needs_value": False},
    {"id": "not_empty", "label": "is not empty", "needs_value": False},
]

FILTER_OPERATOR_IDS = frozenset(row["id"] for row in FILTER_OPERATORS)

# Functions the formula palette offers (see spore_feed_core.js / feed_formula.py).
FORMULA_FUNCTIONS: List[Dict[str, str]] = [
    {"id": "round", "label": "round", "insert": "round(x, 0)", "help": "Round to a number of decimals"},
    {"id": "floor", "label": "floor", "insert": "floor(x)", "help": "Round down"},
    {"id": "ceil", "label": "ceil", "insert": "ceil(x)", "help": "Round up"},
    {"id": "min", "label": "min / max", "insert": "min(x, y)", "help": "The smaller (min) or larger (max) value"},
    {"id": "clamp", "label": "limit between", "insert": "clamp(x, 0, 100)", "help": "Keep x between a low and high value"},
    {"id": "pick", "label": "pick by value", "insert": "pick(x, 1:10, 2:20, else:0)", "help": "Choose by a field, e.g. tier"},
    {"id": "if", "label": "if … then … else", "insert": "if(x > 100, 1, 0)", "help": "One value or another"},
    {"id": "random", "label": "random between", "insert": "random(1, 10)", "help": "A whole number between two values"},
    {"id": "abs", "label": "abs", "insert": "abs(x)", "help": "Without the minus sign"},
    {"id": "number", "label": "number", "insert": "number(x, 0)", "help": "Read a number, or use a fallback"},
    {"id": "len", "label": "len", "insert": "len(x)", "help": "How many items or letters"},
]

# ``{field|modifier|modifier:arg}`` modifiers understood by the runtime.
FORMATTERS: List[Dict[str, Any]] = [
    {"id": "number", "label": "Number with separators", "example": "{amount|number}"},
    {"id": "compact", "label": "Compact number (1.2K)", "example": "{total|compact}"},
    {"id": "int", "label": "Whole number", "example": "{amount|int}"},
    {"id": "decimals", "label": "Fixed decimals", "arg": "digits", "example": "{amount|decimals:2}"},
    {"id": "percent", "label": "Percent", "example": "{ratio|percent}"},
    {"id": "duration", "label": "Seconds as m:ss", "example": "{duration|duration}"},
    {"id": "ordinal", "label": "Ordinal (1st, 2nd)", "example": "{index|ordinal}"},
    {"id": "upper", "label": "UPPERCASE", "example": "{username|upper}"},
    {"id": "lower", "label": "lowercase", "example": "{username|lower}"},
    {"id": "title", "label": "Title Case", "example": "{username|title}"},
    {"id": "trim", "label": "Trim spaces", "example": "{message|trim}"},
    {"id": "truncate", "label": "Truncate", "arg": "length", "example": "{message|truncate:40}"},
    {"id": "default", "label": "Fallback text", "arg": "text", "example": "{username|default:Anonymous}"},
    {"id": "plural", "label": "Count with a word (1 entry, 5 entries)", "arg": "one,many", "example": "{pool_size|plural:entry,entries}"},
    {"id": "join", "label": "Join a list", "arg": "separator", "example": "{winners|join: & }"},
    {"id": "count", "label": "How many in a list", "example": "{pool_entries|count}"},
]

SAMPLE_PAYLOAD_FALLBACKS: Dict[str, Any] = {
    "string": "sample",
    "number": 42,
    "boolean": True,
    "array": ["one", "two"],
}

# ---------------------------------------------------------------------------
# Targets: the only thing that differs from block to block
# ---------------------------------------------------------------------------


def _opt(
    key: str,
    label: str,
    type_: str = "text",
    *,
    default: Any = "",
    options: Optional[List[Any]] = None,
    tooltip: str = "",
    min_: Optional[float] = None,
    max_: Optional[float] = None,
) -> Dict[str, Any]:
    row: Dict[str, Any] = {
        "key": key,
        "label": label,
        "type": type_,
        "default": default,
        "tooltip": tooltip,
    }
    if options is not None:
        row["options"] = list(options)
    if min_ is not None:
        row["min"] = min_
    if max_ is not None:
        row["max"] = max_
    return row


def _target(
    tid: str,
    label: str,
    description: str = "",
    *,
    options: Optional[List[Dict[str, Any]]] = None,
    accepts: str = "item",
    amount: Optional[str] = None,
    units: Optional[List[str]] = None,
    describe: str = "",
) -> Dict[str, Any]:
    """``accepts`` is ``item`` (uses the feed's value) or ``trigger`` (just fires).

    ``amount`` says what the action uses: ``number`` (the formula result or a fixed amount),
    ``text`` (the text output) or ``None``. ``units`` lists time units the amount can be in.
    ``describe`` is the test-panel line: ``{amount}``, ``{text}`` and ``{label}`` are filled in.
    """
    return {
        "id": tid,
        "label": label,
        "description": description,
        "accepts": accepts,
        "options": options or [],
        "amount": amount,
        "units": list(units or []),
        "describe": describe,
    }


_STYLE_PROPERTIES = [
    "background_color",
    "color",
    "border_color",
    "opacity",
    "font_size",
]

# Targets every block offers in addition to its own.
GENERIC_TARGETS: List[Dict[str, Any]] = [
    _target("show", "Show this block", accepts="trigger"),
    _target("hide", "Hide this block", accepts="trigger"),
    _target("toggle", "Toggle visibility", accepts="trigger"),
    _target(
        "show_for",
        "Show for a few seconds",
        "Shows the block, then hides it again.",
        options=[
            _opt("seconds", "Seconds", "number", default=5, min_=0.1, max_=600),
        ],
        accepts="trigger",
    ),
    _target(
        "flash_class",
        "Play a CSS animation class",
        "Adds a class briefly. Try sporeShake or sporePop.",
        options=[
            _opt("class_name", "Class name", "text", default="sporePop"),
            _opt("duration_ms", "Hold (ms)", "number", default=420, min_=0, max_=60000),
        ],
        accepts="trigger",
    ),
    _target(
        "set_style",
        "Change a style property",
        "Applies the mapped value (or a fixed value) to one style property.",
        options=[
            _opt("property", "Property", "select", default="background_color", options=_STYLE_PROPERTIES),
            _opt("fixed", "Fixed value", "text", default="", tooltip="Leave blank to use the mapped value."),
        ],
    ),
]

BLOCK_TARGETS: Dict[str, List[Dict[str, Any]]] = {
    "list": [
        _target(
            "list_add",
            "Add a row",
            "Adds one row for every matching item. Placement, row limit, lifetime and animations are set in the List section.", amount="text", describe="Add the row \u201c{text}\u201d"),
        _target("list_clear", "Clear the list", accepts="trigger"),
        _target(
            "list_replace",
            "Replace all rows",
            "Rebuilds the list from a list in the data (first entry is the newest), for example the giveaway pool on giveaway_sync.",
            options=[
                _opt(
                    "items_field", "List field", "text", default="pool_entries",
                    tooltip="Payload field holding the list of rows, newest first (for example pool_entries).",
                ),
            ],
            accepts="trigger",
        ),
    ],
    "wheel": [
        _target(
            "wheel_spin",
            "Spin the wheel",
            "Spins when an item arrives. Optionally fill the slices from a list in the data and land on a chosen label.",
            options=[
                _opt(
                    "segments_field", "Fill slices from field", "text", default="",
                    tooltip="Payload field holding a list of names (for example pool_entries). Blank keeps the current slices.",
                ),
                _opt(
                    "land_field", "Land on field", "text", default="",
                    tooltip="Payload field naming the winning label (a list uses its first entry). Blank spins to a random slice.",
                ),
            ],
        ),
        _target(
            "wheel_add_segment",
            "Add a slice",
            "Adds a slice labeled with the mapped text.",
            options=[_opt("color", "Slice color", "color", default="")], amount="text", describe="Add a slice \u201c{text}\u201d"),
    ],
    "stat_card": [
        _target("set_value", "Set the card value", "Shows the mapped value using the card's Value format.", amount="number", describe="Show {amount} on the card"),
    ],
    "progress_bar": [
        _target("set_value", "Set the current value", "Overrides the bar's current value with the mapped number.", amount="number", describe="Set the bar to {amount}"),
        _target("set_max", "Set the goal (max)", "Overrides the bar's goal with the mapped number.", amount="number", describe="Set the goal to {amount}"),
    ],
    "text": [
        _target("set_text", "Replace this text", "Writes the mapped text into this block.", amount="text", describe="Show \u201c{text}\u201d"),
    ],
    "marquee": [
        _target("set_text", "Replace this scrolling text", "Writes the mapped text into this block.", amount="text", describe="Scroll \u201c{text}\u201d"),
    ],
    "counter": [
        _target("counter_increment", "Add to this counter", "Adds the amount (1 when there is none).", amount="number", describe="Add {amount} to the counter"),
        _target("counter_decrement", "Subtract from this counter", "Subtracts the amount (1 when there is none).", amount="number", describe="Subtract {amount} from the counter"),
        _target("counter_set", "Set this counter", "Sets the counter to the amount.", amount="number", describe="Set the counter to {amount}"),
        _target("counter_reset", "Reset this counter", "Returns the counter to its initial value.", accepts="trigger"),
    ],
    "data_display": [
        _target("set_text", "Show this value", "Writes the mapped text into this display.", amount="text", describe="Show \u201c{text}\u201d"),
    ],
    "timer": [
        _target("timer_start", "Start the timer", accepts="trigger"),
        _target("timer_pause", "Pause the timer", accepts="trigger"),
        _target("timer_reset", "Reset the timer", accepts="trigger"),
        _target(
            "timer_set",
            "Set the timer",
            "Sets the shown time from the mapped number (seconds).", amount="number", units=["s", "min", "h"], describe="Set the timer to {amount|duration}"),
    ],
    "image": [
        _target("set_src", "Set the image", "Uses the mapped text as the image URL or asset file.", amount="text", describe="Show the image {text}"),
    ],
    "video": [
        _target("set_src", "Set the video / GIF", "Uses the mapped text as the media URL or asset file.", amount="text", describe="Play {text}"),
        _target(
            "play_media",
            "Play the audio",
            accepts="trigger",
            options=[_opt("volume", "Volume override (0-1)", "number", default="", min_=0, max_=1)],
        ),
    ],
    "audio": [
        _target("set_src", "Set the audio file", "Uses the mapped text as the audio URL or asset file.", amount="text", describe="Load {text}"),
        _target(
            "play_media",
            "Play the audio",
            accepts="trigger",
            options=[_opt("volume", "Volume override (0-1)", "number", default="", min_=0, max_=1)],
        ),
    ],
    "qr": [
        _target("set_qr_text", "Set the QR text", "Encodes the mapped text.", amount="text", describe="Encode \u201c{text}\u201d"),
    ],
    "embed": [
        _target("set_embed_url", "Set the page URL", "Loads the mapped text as the page URL.", amount="text", describe="Load {text}"),
    ],
    "poll": [
        _target("repaint", "Paint from the data", "Repaints the poll from a poll-shaped payload."),
    ],
    "prediction": [
        _target("repaint", "Paint from the data", "Repaints the prediction from a prediction-shaped payload."),
    ],
    "confetti": [
        _target("confetti_burst", "Burst confetti", "Fires a burst using this block's count, duration, spread and colors.", accepts="trigger"),
    ],
    "subathon_timer": [
        _target("subathon_add", "Add time",
                "Adds the amount to the countdown. Build it in Value, e.g. {gift_qty} * 60 for a minute per gifted sub.",
                amount="number", units=["s", "min", "h"], describe="Add {amount|duration} to the timer"),
        _target("subathon_start", "Start the timer", "Starts (or resumes) counting down.", accepts="trigger"),
        _target("subathon_pause", "Pause the timer", "Stops counting; added time still adds.", accepts="trigger"),
    ],
    "trivia": [_target("trivia_show", "Show the trivia game", "Paints the trivia game from a mini-game update.")],
    "marble_race": [_target("marble_show", "Show the marble race", "Paints the marble race from a mini-game update.")],
    "bar_race": [_target("bar_race_show", "Show the bits race", "Paints the bits race from a mini-game update.")],
    "viewer_queue": [_target("viewer_queue_show", "Show the viewer queue", "Paints the queue from a viewer queue update.")],
    "ad_countdown": [_target("ad_countdown_show", "Show the ad countdown",
                             "Counts down to the next ad, then through the break, from an ad schedule update.")],
    "live_chart": [
        _target("chart_add", "Add a point", "Plots the mapped number at the current time.", amount="number", describe="Plot {amount}"),
        _target("chart_clear", "Clear the chart", "Removes every point.", accepts="trigger"),
    ],
    "cam_frame": [
        _target(
            "frame_pulse", "Pulse the frame", "Flashes the frame once, for example when an alert plays.",
            accepts="trigger",
            options=[
                _opt("color", "Flash color", "color", default="", tooltip="Empty uses the block's React color"),
                _opt("duration_ms", "Length (ms)", "number", default="", min_=100, max_=10000,
                     tooltip="Empty uses the block's Pulse length"),
            ],
        ),
        _target("frame_glow_on", "Start glowing", "Keeps the frame glowing until Stop glowing, e.g. while a hype train runs.",
                accepts="trigger"),
        _target("frame_glow_off", "Stop glowing", "Ends the glow.", accepts="trigger"),
        _target("frame_heartbeat", "Beat with a heart rate", "Beats at the mapped BPM. 0 or no number stops the beat.", amount="number", describe="Beat at {amount} BPM"),
        _target("frame_color", "Change the frame color", "Sets the frame color to the mapped text, such as #22c55e.", amount="text", describe="Color the frame {text}"),
    ],
    "plinko": [_target("plinko_show", "Show the Plinko board", "Paints the Plinko board and drops balls from a mini-game update.")],
    "song_queue": [
        _target("song_queue_show", "Show the song requests",
                "Paints the requested song playing and the next requests from a song request update."),
    ],
    "qa_card": [
        _target("qa_show", "Show the Q&A question",
                "Paints the question on screen from a Q&A update (or the empty state when none is showing)."),
    ],
    "instant_replay": [
        _target("replay_play", "Play the replay",
                "Shows the block and plays the replay from an instant_replay event (url in the payload)."),
        _target("replay_stop", "Stop the replay", "Stops playing and hides the block.", accepts="trigger"),
    ],
    "shoutout_card": [
        _target("shoutout_show", "Show the shoutout",
                "Looks the user up on Twitch (avatar, last game, a random clip) and shows the card. "
                "Uses the payload's username.",
                options=[
                    _opt("show_for", "Show for", "select", default="raids", options=["raids", "any"],
                         tooltip="raids: alert feeds only show the card for raids. any: every event this feed gets."),
                ]),
        _target("shoutout_hide", "Hide the shoutout", "Hides the card and stops the clip.", accepts="trigger"),
    ],
    "leaderboard": [
        _target("leaderboard_refresh", "Refresh the leaderboard",
                "Reads the latest totals now (it also refreshes on its own timer).", accepts="trigger"),
    ],
    "credits": [
        _target("credits_roll", "Roll the credits", "Builds the credits from the session's statistics and rolls them.",
                accepts="trigger"),
    ],
    "train_meter": [
        _target("train_hype", "Follow the Twitch hype train",
                "Shows the level, progress and time left from Hype train update events, and celebrates when it ends."),
        _target("train_add", "Add to the train",
                "Each event adds the amount to a combo train (a follow train, sub train…) and restarts its countdown. "
                "Use a fixed 1, or a field such as {gift_qty}.",
                amount="number", describe="Add {amount} to the train"),
        _target("train_end", "End the train", "Ends the train now (celebration, then hides).", accepts="trigger"),
    ],
    "emote_rain": [
        _target("emote_rain_chat", "Rain the message's emotes",
                "Drops each emote (and GIF) in a chat message, up to Emotes per message. Use with Chat message."),
        _target("emote_rain_burst", "Burst of emotes",
                "Drops Burst size emotes from this block's emote list, e.g. when a cheer or raid arrives.", accepts="trigger"),
    ],
    "now_playing": [
        _target("repaint", "Paint from the data", "Repaints from a now-playing-shaped payload."),
    ],
    "game_panel": [
        _target("repaint", "Paint from the data",
                "Updates the panel from a Games Tracker game (game_tracker_game) or a list of games (game_tracker_games)."),
    ],
}

# Which target each block uses when a feed does not name one.
DEFAULT_TARGET: Dict[str, str] = {
    "list": "list_add",
    "wheel": "wheel_spin",
    "stat_card": "set_value",
    "progress_bar": "set_value",
    "text": "set_text",
    "marquee": "set_text",
    "counter": "counter_increment",
    "data_display": "set_text",
    "timer": "timer_start",
    "image": "set_src",
    "video": "set_src",
    "audio": "play_media",
    "qr": "set_qr_text",
    "embed": "set_embed_url",
    "poll": "repaint",
    "prediction": "repaint",
    "now_playing": "repaint",
    "game_panel": "repaint",
    "confetti": "confetti_burst",
    "emote_rain": "emote_rain_chat",
    "train_meter": "train_hype",
    "leaderboard": "leaderboard_refresh",
    "subathon_timer": "subathon_add",
    "shoutout_card": "shoutout_show",
    "instant_replay": "replay_play",
    "qa_card": "qa_show",
    "song_queue": "song_queue_show",
    "trivia": "trivia_show",
    "marble_race": "marble_show",
    "bar_race": "bar_race_show",
    "plinko": "plinko_show",
    "live_chart": "chart_add",
    "viewer_queue": "viewer_queue_show",
    "ad_countdown": "ad_countdown_show",
    "cam_frame": "frame_pulse",
    "credits": "credits_roll",
}

# Sources a block starts with when a feed is added from scratch.
DEFAULT_SOURCE_EVENTS: Dict[str, List[str]] = {
    "poll": ["poll_state", "poll_ended"],
    "prediction": ["prediction_state", "prediction_ended"],
    "confetti": ["giveaway_winner"],
    "emote_rain": ["new-message"],
    "train_meter": ["hype_train_active"],
    "leaderboard": ["next_alert", "instant_alert"],
    "subathon_timer": ["next_alert", "instant_alert"],
    "shoutout_card": ["next_alert", "instant_alert"],
    "instant_replay": ["instant_replay"],
    "qa_card": ["qa_update"],
    "song_queue": ["song_requests_update"],
    "trivia": ["minigame_update"],
    "marble_race": ["minigame_update"],
    "bar_race": ["minigame_update"],
    "plinko": ["minigame_update"],
    "live_chart": ["heart_rate_update"],
    "viewer_queue": ["viewer_queue_update"],
    "ad_countdown": ["ad_schedule_update"],
    "now_playing": ["spotify_data_update"],
    "game_panel": ["game_tracker_game"],
}

BLOCK_TYPES = (
    "ad_countdown", "audio", "bar_race", "cam_frame", "clock", "confetti", "container", "counter", "credits", "data_display", "divider", "embed",
    "emote_rain", "game_panel", "gradient", "image", "instant_replay", "leaderboard", "list", "live_chart", "marble_race", "marquee", "now_playing",
    "plinko", "poll", "prediction", "progress_bar", "qa_card", "qr", "shape", "shoutout_card", "song_queue", "stat_card", "subathon_timer",
    "text", "timer", "train_meter", "trivia", "video", "viewer_queue", "wheel",
)


def targets_for(block_type: str) -> List[Dict[str, Any]]:
    """Block targets followed by the generic ones every block has."""
    own = [copy.deepcopy(t) for t in BLOCK_TARGETS.get(block_type, [])]
    ids = {t["id"] for t in own}
    return own + [copy.deepcopy(t) for t in GENERIC_TARGETS if t["id"] not in ids]


def target_ids_for(block_type: str) -> List[str]:
    return [t["id"] for t in targets_for(block_type)]


# ---------------------------------------------------------------------------
# Outputs each block publishes
# ---------------------------------------------------------------------------


def _out(
    oid: str,
    event: str,
    label: str,
    description: str,
    payload: List[Dict[str, str]],
    *,
    match_key: str = "elementId",
    default_enabled: bool = True,
    only_when: str = "",
) -> Dict[str, Any]:
    return {
        "id": oid,
        "event": event,
        "label": label,
        "description": description,
        "payload": payload,
        "match_key": match_key,
        "default_enabled": default_enabled,
        "only_when": only_when,
    }


def _p(key: str, label: str, type_: str = "string") -> Dict[str, str]:
    return {"key": key, "label": label, "type": type_}


_TEMPLATE_FIELD = _p("template", "Template name")
_ELEMENT_FIELD = _p("elementId", "Block id")

BLOCK_OUTPUTS: Dict[str, List[Dict[str, Any]]] = {
    "trivia": [
        _out("finished", "minigame_finished", "finished", "The game ended (winners and the result message).",
             [_TEMPLATE_FIELD, _ELEMENT_FIELD, _p("game", "Game"), _p("winners", "Winners"), _p("message", "Result message")]),
    ],
    "marble_race": [
        _out("finished", "minigame_finished", "finished", "The race ended (winners and the result message).",
             [_TEMPLATE_FIELD, _ELEMENT_FIELD, _p("game", "Game"), _p("winners", "Winners"), _p("message", "Result message")]),
    ],
    "bar_race": [
        _out("finished", "minigame_finished", "finished", "The race ended (winners and the result message).",
             [_TEMPLATE_FIELD, _ELEMENT_FIELD, _p("game", "Game"), _p("winners", "Winners"), _p("message", "Result message")]),
    ],
    "plinko": [
        _out("finished", "minigame_finished", "finished", "The game ended (winners and the result message).",
             [_TEMPLATE_FIELD, _ELEMENT_FIELD, _p("game", "Game"), _p("winners", "Winners"), _p("message", "Result message")]),
    ],
    "qa_card": [
        _out("question_shown", "qa_question_shown", "question shown", "A new question appeared on screen.",
             [_TEMPLATE_FIELD, _ELEMENT_FIELD, _p("username", "Asked by"), _p("question", "Question")]),
    ],
    "instant_replay": [
        _out("started", "replay_started", "started", "A replay started playing.",
             [_TEMPLATE_FIELD, _ELEMENT_FIELD, _p("file_name", "File name")]),
        _out("finished", "replay_finished", "finished", "The replay ended (or was stopped) and the block hid.",
             [_TEMPLATE_FIELD, _ELEMENT_FIELD, _p("file_name", "File name")]),
    ],
    "shoutout_card": [
        _out("shown", "shoutout_shown", "shown", "The shoutout card appeared.",
             [_TEMPLATE_FIELD, _ELEMENT_FIELD, _p("username", "Username")]),
    ],
    "subathon_timer": [
        _out("time_added", "subathon_time_added", "time added", "Time was added (seconds added and time left).",
             [_TEMPLATE_FIELD, _ELEMENT_FIELD, _p("seconds", "Seconds added", "number"),
              _p("remaining_s", "Seconds left", "number")]),
        _out("ended", "subathon_ended", "ended", "The subathon ran out of time.", [_TEMPLATE_FIELD, _ELEMENT_FIELD]),
    ],
    "credits": [
        _out("finished", "credits_finished", "finished", "The credits finished rolling (not used when they loop).",
             [_TEMPLATE_FIELD, _ELEMENT_FIELD], only_when="no_loop"),
    ],
    "train_meter": [
        _out("started", "train_started", "started", "A train starts (hype train or the first event of a combo).",
             [_TEMPLATE_FIELD, _ELEMENT_FIELD, _p("level", "Level", "number")]),
        _out("level_up", "train_level_up", "level up", "A combo train reaches a new level.",
             [_TEMPLATE_FIELD, _ELEMENT_FIELD, _p("level", "Level", "number"), _p("count", "Events so far", "number")]),
        _out("ended", "train_ended", "ended", "The train ends (runs out of time, or the hype train finishes).",
             [_TEMPLATE_FIELD, _ELEMENT_FIELD, _p("level", "Level reached", "number")]),
    ],
    "wheel": [
        _out(
            "result", "wheel_result", "result",
            "Winning slice when the wheel stops.",
            [_TEMPLATE_FIELD, _ELEMENT_FIELD, _p("index", "Slice index", "number"), _p("label", "Winning label")],
        ),
    ],
    "poll": [
        _out(
            "result", "poll_result", "result",
            "Winners when the poll ends.",
            [
                _TEMPLATE_FIELD, _ELEMENT_FIELD,
                _p("winners", "Winners", "array"),
                _p("total_votes", "Total votes", "number"),
                _p("options", "Options", "array"),
            ],
        ),
    ],
    "prediction": [
        _out(
            "result", "prediction_result", "result",
            "The winning outcome when the prediction is resolved (no winner when it is refunded).",
            [
                _TEMPLATE_FIELD, _ELEMENT_FIELD,
                _p("winner", "Winning outcome"),
                _p("status", "Status (resolved or canceled)"),
                _p("total_points", "Total points", "number"),
                _p("outcomes", "Outcomes", "array"),
            ],
        ),
    ],
    "timer": [
        _out(
            "finished", "timer_finished", "finished",
            "The timer reached its limit or countdown (not fired on pause).",
            [_TEMPLATE_FIELD, _ELEMENT_FIELD, _p("mode", "Mode"), _p("elapsed", "Elapsed seconds", "number")],
        ),
    ],
    "counter": [
        _out(
            "changed", "counter_changed", "counter changed",
            "The counter value changed.",
            [
                _TEMPLATE_FIELD, _ELEMENT_FIELD,
                _p("counterId", "Counter id"),
                _p("value", "Value", "number"),
                _p("delta", "Change", "number"),
            ],
        ),
        _out(
            "goal", "goal_reached", "goal reached",
            "The count reached one of its progressive goals.",
            [
                _TEMPLATE_FIELD, _ELEMENT_FIELD,
                _p("counterId", "Counter id"),
                _p("value", "Value", "number"),
                _p("goal", "Goal reached", "number"),
                _p("nextGoal", "Next goal", "number"),
                _p("index", "Goal index", "number"),
                _p("max", "Goal reached", "number"),
            ],
        ),
    ],
    "progress_bar": [
        _out(
            "goal", "goal_reached", "goal reached",
            "The bar's value reached its goal.",
            [
                _TEMPLATE_FIELD, _ELEMENT_FIELD,
                _p("counterId", "Counter id"),
                _p("value", "Value", "number"),
                _p("max", "Goal", "number"),
            ],
        ),
    ],
    "list": [
        _out(
            "row_added", "list_row_added", "row added",
            "A row was added to the list.",
            [_TEMPLATE_FIELD, _ELEMENT_FIELD, _p("text", "Row text")],
            default_enabled=False,
        ),
        _out(
            "cleared", "list_cleared", "cleared",
            "The list was cleared.",
            [_TEMPLATE_FIELD, _ELEMENT_FIELD],
            default_enabled=False,
        ),
    ],
}


def _output_applies(spec: Dict[str, Any], element: Dict[str, Any]) -> bool:
    only = spec.get("only_when")
    if only == "counter":
        etype = str(element.get("type") or "").lower()
        return etype == "counter" or (element.get("text_mode") or "static") == "counter"
    if only == "no_loop":
        # Looping credits never finish, so the output would never fire.
        props = element.get("props") if isinstance(element.get("props"), dict) else {}
        return not props.get("loop")
    return True


def outputs_for_block(block_type: str) -> List[Dict[str, Any]]:
    return [copy.deepcopy(o) for o in BLOCK_OUTPUTS.get(block_type, [])]


def output_settings(element: Dict[str, Any], output_id: str) -> Dict[str, Any]:
    """Per-element ``{enabled, label}`` override for one output (may be empty)."""
    raw = element.get("output_settings")
    if isinstance(raw, dict) and isinstance(raw.get(output_id), dict):
        return raw[output_id]
    return {}


def output_enabled(element: Dict[str, Any], spec: Dict[str, Any]) -> bool:
    cfg = output_settings(element, str(spec.get("id") or ""))
    if "enabled" in cfg:
        return bool(cfg.get("enabled"))
    return bool(spec.get("default_enabled", True))


def build_widget_outputs(elements: List[Dict[str, Any]], template_name: str) -> Dict[str, Any]:
    """
    Public-JSON ``outputs`` entries generated from the widgets in a model.

    One entry per widget instance per enabled output, keyed
    ``<elementId>_<outputId>``. Every entry carries ``generated: true`` so a
    save can replace stale generated entries without touching hand-written ones.
    """
    out: Dict[str, Any] = {}
    for element in elements or []:
        if not isinstance(element, dict):
            continue
        eid = str(element.get("id") or "")
        etype = str(element.get("type") or "").lower()
        if not eid:
            continue
        for spec in BLOCK_OUTPUTS.get(etype, []):
            if not _output_applies(spec, element) or not output_enabled(element, spec):
                continue
            cfg = output_settings(element, spec["id"])
            label = str(cfg.get("label") or "").strip() or f"{eid} {spec['label']}"
            entry: Dict[str, Any] = {
                "event": spec["event"],
                "label": label,
                "description": spec["description"],
                "element_id": eid,
                "element_type": etype,
                "payload": [dict(p) for p in spec["payload"]],
                "generated": True,
            }
            match_key = spec.get("match_key")
            if match_key:
                entry["match"] = {match_key: eid}
            out[f"{eid}_{spec['id']}"] = entry
    return out


def runtime_output_table(elements: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Compact table the runtime uses to decide which outputs to emit."""
    rows: List[Dict[str, Any]] = []
    for element in elements or []:
        if not isinstance(element, dict):
            continue
        eid = str(element.get("id") or "")
        etype = str(element.get("type") or "").lower()
        if not eid:
            continue
        for spec in BLOCK_OUTPUTS.get(etype, []):
            if not _output_applies(spec, element):
                continue
            rows.append(
                {
                    "element_id": eid,
                    "event": spec["event"],
                    "enabled": output_enabled(element, spec),
                }
            )
    return rows


# ---------------------------------------------------------------------------
# Feed model: defaults, normalisation, migration
# ---------------------------------------------------------------------------

_ALERT_DEFAULT_EVENTS = ["instant_alert", "next_alert"]


FEED_VERSION = 2
ACTION_AMOUNTS = ("result", "fixed")
ACTION_UNITS = ("", "s", "min", "h")


def _default_filters() -> Dict[str, Any]:
    return {
        "alert_type": "any",
        "alert_types": [],
        "tier": "any",
        "rules": [],
        "match": "all",
        "users_allow": "",
        "users_block": "",
        "cooldown_ms": 0,
        "max_per_minute": 0,
        "dedupe_ms": 0,
        "skip_first": 0,
    }


def default_action(block_type: str = "", target: str = "") -> Dict[str, Any]:
    return {
        "target": target or DEFAULT_TARGET.get(block_type, "show"),
        "options": {},
        "amount": "result",
        "fixed": 1,
        "unit": "",
        "when": "",
    }


# What a new feed on these blocks starts with, beyond the default events and action.
# Subathon: any sub adds time by quantity (a gift of 5 adds 5), one minute each.
_ANY_SUB_QTY = "if({gift_qty} > 0, {gift_qty}, 1)"
DEFAULT_FEED_PARTS: Dict[str, Dict[str, Any]] = {
    "subathon_timer": {
        "label": "Subs add time",
        "filters": {"alert_types": ["sub", "resub", "giftsub"]},
        "value": {"number": _ANY_SUB_QTY},
        "action": {"unit": "min"},
    },
}


def default_feed(block_type: str = "", feed_id: str = "feed1") -> Dict[str, Any]:
    """A new feed in the current (v2) shape."""
    feed = _plain_default_feed(block_type, feed_id)
    parts = DEFAULT_FEED_PARTS.get(block_type)
    if parts:
        feed["label"] = parts.get("label", "")
        feed["filters"].update(copy.deepcopy(parts.get("filters", {})))
        feed["value"].update(copy.deepcopy(parts.get("value", {})))
        feed["actions"][0].update(copy.deepcopy(parts.get("action", {})))
    return feed


def _plain_default_feed(block_type: str, feed_id: str) -> Dict[str, Any]:
    events = DEFAULT_SOURCE_EVENTS.get(block_type) or list(_ALERT_DEFAULT_EVENTS)
    return {
        "id": feed_id,
        "v": FEED_VERSION,
        "enabled": True,
        "label": "",
        "source": {
            "kind": "event",
            "events": list(events),
            "template_output": {"template": "", "event": "", "match": {}},
            "value": {"kind": "data_source", "source": ""},
            "refresh_ms": 0,
            "refresh_on": [],
        },
        "filters": _default_filters(),
        "value": {"number": "", "text": "", "split_field": "", "round": "", "min": "", "max": "", "fallback": ""},
        "actions": [default_action(block_type)],
        "timing": {"delay_ms": 0},
    }


def _legacy_feed(block_type: str = "", feed_id: str = "feed1") -> Dict[str, Any]:
    """The pre-v2 shape (``mapping`` + one ``target``); legacy migrations build these and
    :func:`normalize_feed` converts them."""
    events = DEFAULT_SOURCE_EVENTS.get(block_type) or list(_ALERT_DEFAULT_EVENTS)
    return {
        "id": feed_id,
        "enabled": True,
        "label": "",
        "source": {
            "kind": "event",
            "events": list(events),
            "template_output": {"template": "", "event": "", "match": {}},
            "value": {"kind": "data_source", "source": ""},
            "refresh_ms": 0,
            "refresh_on": [],
        },
        "filters": {
            "alert_type": "any",
            "tier": "any",
            "rules": [],
            "match": "all",
            "users_allow": "",
            "users_block": "",
            "cooldown_ms": 0,
            "max_per_minute": 0,
            "dedupe_ms": 0,
            "skip_first": 0,
        },
        "mapping": {
            "text_field": "",
            "value_field": "",
            "template": "",
            "split_field": "",
            "prefix": "",
            "suffix": "",
            "decimals": "",
            "fallback": "",
        },
        "timing": {"delay_ms": 0},
        "target": {"id": DEFAULT_TARGET.get(block_type, "show"), "options": {}},
    }


def _num(value: Any, default: float = 0, *, minimum: Optional[float] = None) -> float:
    try:
        n = float(value)
    except (TypeError, ValueError):
        return default
    if n != n:  # NaN
        return default
    if minimum is not None and n < minimum:
        return minimum
    return n


def _int(value: Any, default: int = 0, *, minimum: int = 0) -> int:
    return int(_num(value, default, minimum=minimum))


def _str(value: Any) -> str:
    return "" if value is None else str(value)


def normalize_filter_rules(rules: Any) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    if not isinstance(rules, list):
        return out
    for row in rules:
        if not isinstance(row, dict):
            continue
        field = _str(row.get("field")).strip()
        op = _str(row.get("op")).strip() or "eq"
        if not field or op not in FILTER_OPERATOR_IDS:
            continue
        out.append({"field": field, "op": op, "value": _str(row.get("value"))})
    return out


def normalize_filters(raw: Any) -> Dict[str, Any]:
    base = _default_filters()
    src = raw if isinstance(raw, dict) else {}
    match = _str(src.get("match")).lower()
    alert_type = _str(src.get("alert_type") or base["alert_type"]).strip().lower() or "any"
    types = src.get("alert_types")
    types = [t for t in (_str(x).strip().lower() for x in (types if isinstance(types, list) else [])) if t and t != "any"]
    if alert_type != "any" and alert_type not in types:
        types.insert(0, alert_type)
    return {
        "alert_type": types[0] if len(types) == 1 else "any",
        "alert_types": types,
        "tier": _str(src.get("tier") or base["tier"]).strip() or "any",
        "rules": normalize_filter_rules(src.get("rules")),
        "match": match if match in ("all", "any") else "all",
        "users_allow": _str(src.get("users_allow")).strip(),
        "users_block": _str(src.get("users_block")).strip(),
        "cooldown_ms": _int(src.get("cooldown_ms")),
        "max_per_minute": _int(src.get("max_per_minute")),
        "dedupe_ms": _int(src.get("dedupe_ms")),
        "skip_first": _int(src.get("skip_first")),
    }


def is_v2_feed(raw: Any) -> bool:
    return isinstance(raw, dict) and str(raw.get("v")) == str(FEED_VERSION)


def feed_target_ids(raw: Any) -> List[str]:
    """Target ids a feed sends to, for either shape."""
    if not isinstance(raw, dict):
        return []
    if isinstance(raw.get("actions"), list):
        return [str((a or {}).get("target") or "") for a in raw["actions"] if isinstance(a, dict)]
    target = raw.get("target") if isinstance(raw.get("target"), dict) else {}
    return [str(target.get("id") or "")] if target.get("id") else []


def _fmt_num(n: Any) -> str:
    try:
        f = float(n)
    except (TypeError, ValueError):
        return "0"
    return str(int(f)) if f == int(f) else repr(round(f, 6))


_ALERT_SOURCE_FIELDS = {"amount": "amount", "amt_cheered": "amt_cheered", "gift_qty": "gift_qty",
                        "quantity": "quantity", "raider_count": "raider_count", "cumulative_months": "cumulative_months",
                        "streak_count": "streak_count", "level": "level", "total": "total", "tier": "tier"}
_SUB_SOURCES = {"sub.gift_sub": ("giftsub", "{gift_qty}"), "sub.new_sub": ("sub", "1"), "sub.resub": ("resub", "1")}


def _delta_formula(delta: Dict[str, Any], filters: Dict[str, Any]) -> Optional[str]:
    """An old counter ``delta`` as a formula, or None when it can only be kept as is."""
    kind = _str(delta.get("kind") or "fixed").strip().lower()
    if kind == "fixed":
        return _fmt_num(delta.get("value", 1))
    if kind == "random_int":
        return f"random({_fmt_num(delta.get('min', 0))}, {_fmt_num(delta.get('max', 1))})"
    if kind == "random_float":
        dec = _int(delta.get("decimals"), 2)
        return f"round(randomf({_fmt_num(delta.get('min', 0))}, {_fmt_num(delta.get('max', 1))}), {dec})"
    if kind == "data_source":
        source = _str(delta.get("source") or delta.get("source_id")).strip()
        fallback = delta.get("fallback")
        if source in _SUB_SOURCES:
            alert, formula = _SUB_SOURCES[source]
            if filters.get("alert_type") in ("", "any") and not filters.get("alert_types"):
                filters["alert_type"] = alert
                filters["alert_types"] = [alert]
            return formula
        if source.startswith("alert."):
            field = source[len("alert."):]
            if not field:
                return None
            if fallback not in (None, "", 0, "0"):
                return f"number({{{field}}}, {_fmt_num(fallback)})"
            return f"{{{field}}}"
    return None


def _feed_v1_to_v2(src: Dict[str, Any], block_type: str) -> Dict[str, Any]:
    """Convert an old feed (``mapping`` + ``target``) to the v2 shape, keeping behaviour."""
    out = copy.deepcopy(src)
    mapping = src.get("mapping") if isinstance(src.get("mapping"), dict) else {}
    target = src.get("target") if isinstance(src.get("target"), dict) else {}
    tid = _str(target.get("id")).strip()
    options = copy.deepcopy(target.get("options")) if isinstance(target.get("options"), dict) else {}
    filters = normalize_filters(src.get("filters"))

    text_field = _str(mapping.get("text_field")).strip()
    value_field = _str(mapping.get("value_field")).strip()
    template = _str(mapping.get("template"))
    if text_field and text_field != "username" and template:
        template = template.replace("{username", "{" + text_field)
    if not template and text_field and text_field != "username":
        template = "{" + text_field + "}"
    prefix, suffix = _str(mapping.get("prefix")), _str(mapping.get("suffix"))
    if (prefix or suffix) and not template:
        template = "{username}" if not value_field else "{value}"
    if template and (prefix or suffix):
        template = prefix + template + suffix
    number = "{" + value_field + "}" if value_field and value_field != "value" else ""
    decimals = mapping.get("decimals")
    action: Dict[str, Any] = default_action(block_type, tid)

    if tid in ("counter_increment", "counter_decrement", "counter_set"):
        delta = options.pop("delta", None)
        if isinstance(delta, dict):
            formula = _delta_formula(delta, filters)
            if formula is None:
                options["delta"] = delta  # kept for the runtime; the editor shows it as a fixed setup
            elif formula and not number:
                number = formula
            elif formula:
                action["amount"] = "fixed" if _num(formula, None) is not None else "result"
                if action["amount"] == "fixed":
                    action["fixed"] = _num(formula, 1)
        elif not number:
            action["amount"] = "result"
    elif tid == "subathon_add":
        seconds = _num(options.pop("seconds", 60), 60)
        field = _str(options.pop("amount_field", "")).strip()
        per = _num(options.pop("per_amount", 0), 0)
        parts = []
        if seconds:
            parts.append(_fmt_num(seconds))
        if field and per:
            parts.append(f"{{{field}}} * {_fmt_num(per)}")
        number = " + ".join(parts) or "0"
        action["unit"] = "s"
    elif tid == "train_add":
        field = _str(options.pop("amount_field", "")).strip()
        if field:
            number = "{" + field + "}"
        else:
            action["amount"], action["fixed"] = "fixed", 1
    action["options"] = options

    out["v"] = FEED_VERSION
    out["filters"] = filters
    out["value"] = {
        "number": number,
        "text": template,
        "split_field": _str(mapping.get("split_field")).strip(),
        "round": "" if decimals in (None, "") else _int(decimals, 0),
        "min": "",
        "max": "",
        "fallback": _str(mapping.get("fallback")),
    }
    out["actions"] = [action]
    out.pop("mapping", None)
    out.pop("target", None)
    return out


def _normalize_action(raw: Any, block_type: str) -> Optional[Dict[str, Any]]:
    if not isinstance(raw, dict):
        return None
    valid = target_ids_for(block_type) if block_type else []
    tid = _str(raw.get("target")).strip()
    if not tid or (valid and tid not in valid):
        tid = DEFAULT_TARGET.get(block_type, "show")
    amount = _str(raw.get("amount")).strip().lower()
    unit = _str(raw.get("unit")).strip().lower()
    return {
        "target": tid,
        "options": copy.deepcopy(raw.get("options")) if isinstance(raw.get("options"), dict) else {},
        "amount": amount if amount in ACTION_AMOUNTS else "result",
        "fixed": _num(raw.get("fixed"), 1),
        "unit": unit if unit in ACTION_UNITS else "",
        "when": _str(raw.get("when")).strip(),
    }


def _opt_num(value: Any) -> Any:
    if value in (None, ""):
        return ""
    n = _num(value, None)
    return "" if n is None else (int(n) if n == int(n) else n)


def normalize_feed(raw: Any, block_type: str = "", index: int = 0) -> Dict[str, Any]:
    """Return a complete, validated v2 feed (unknown keys dropped; old feeds converted)."""
    base = default_feed(block_type, f"feed{index + 1}")
    src = raw if isinstance(raw, dict) else {}
    if src and not is_v2_feed(src) and ("target" in src or "mapping" in src):
        src = _feed_v1_to_v2(src, block_type)

    feed_id = _str(src.get("id")).strip() or base["id"]
    source_in = src.get("source") if isinstance(src.get("source"), dict) else {}
    kind = _str(source_in.get("kind")).strip().lower()
    if kind not in ("event", "template_output", "value"):
        kind = "event"

    events = source_in.get("events")
    if isinstance(events, str):
        events = [events]
    if not isinstance(events, list):
        events = base["source"]["events"] if kind == "event" and "events" not in source_in else []
    events = [e for e in (_str(e).strip() for e in events) if e]

    tout_in = source_in.get("template_output") if isinstance(source_in.get("template_output"), dict) else {}
    match_in = tout_in.get("match") if isinstance(tout_in.get("match"), dict) else {}
    value_in = source_in.get("value") if isinstance(source_in.get("value"), dict) else {}
    value_spec = copy.deepcopy(value_in) if value_in else copy.deepcopy(base["source"]["value"])
    value_spec.setdefault("kind", "data_source")
    value_spec.setdefault("source", "")

    refresh_on = source_in.get("refresh_on")
    if not isinstance(refresh_on, list):
        refresh_on = []
    refresh_on = [e for e in (_str(e).strip() for e in refresh_on) if e]

    val_in = src.get("value") if isinstance(src.get("value"), dict) else {}
    rnd = val_in.get("round")
    actions_in = src.get("actions") if isinstance(src.get("actions"), list) else []
    actions = [a for a in (_normalize_action(x, block_type) for x in actions_in) if a]
    if not actions and "actions" not in src:
        actions = [default_action(block_type)]
    timing_in = src.get("timing") if isinstance(src.get("timing"), dict) else {}

    return {
        "id": feed_id,
        "v": FEED_VERSION,
        "enabled": bool(src.get("enabled", True)),
        "label": _str(src.get("label")).strip(),
        "source": {
            "kind": kind,
            "events": events,
            "template_output": {
                "template": _str(tout_in.get("template")).strip(),
                "event": _str(tout_in.get("event")).strip(),
                "match": {str(k): v for k, v in match_in.items()},
            },
            "value": value_spec,
            "refresh_ms": _int(source_in.get("refresh_ms")),
            "refresh_on": refresh_on,
        },
        "filters": normalize_filters(src.get("filters")),
        "value": {
            "number": _str(val_in.get("number")).strip(),
            "text": _str(val_in.get("text")),
            "split_field": _str(val_in.get("split_field")).strip(),
            "round": "" if rnd in (None, "") else max(0, min(6, _int(rnd, 0))),
            "min": _opt_num(val_in.get("min")),
            "max": _opt_num(val_in.get("max")),
            "fallback": _str(val_in.get("fallback")),
        },
        "actions": actions,
        "timing": {"delay_ms": _int(timing_in.get("delay_ms"))},
    }


def migrate_legacy_feeds(element: Dict[str, Any]) -> List[Dict[str, Any]]:
    """
    Build ``data_feed`` rows from the pre-unification per-widget wiring.

    Returns an empty list when the element has nothing legacy to convert.
    """
    if not isinstance(element, dict):
        return []
    etype = str(element.get("type") or "").lower()
    props = element.get("props") if isinstance(element.get("props"), dict) else {}

    if etype == "list":
        source = _str(props.get("source") or "alerts")
        if source == "manual":
            return []
        feed = _legacy_feed("list")
        mapping = feed["mapping"]
        mapping["text_field"] = _str(props.get("text_field"))
        mapping["value_field"] = _str(props.get("value_field"))
        mapping["template"] = _str(props.get("row_template") or "{username}")
        if source == "giveaway":
            feed["source"]["events"] = ["giveaway_entry", "giveaway_winner"]
            mapping["split_field"] = "winners"
        elif source == "payload":
            ev = _str(props.get("source_event")).strip()
            if not ev:
                return []
            feed["source"]["events"] = [ev]
        else:
            feed["source"]["events"] = list(_ALERT_DEFAULT_EVENTS)
            at = _str(props.get("alert_type") or "any").strip().lower()
            feed["filters"]["alert_type"] = at or "any"
        feed["target"] = {"id": "list_add", "options": {}}
        return [normalize_feed(feed, "list")]

    if etype == "wheel":
        if _str(props.get("source") or "static") != "giveaway":
            return []
        feed = _legacy_feed("wheel")
        feed["source"]["events"] = ["giveaway_winner"]
        feed["target"] = {
            "id": "wheel_spin",
            "options": {"segments_field": "pool_entries", "land_field": "winners"},
        }
        return [normalize_feed(feed, "wheel")]

    if etype == "stat_card":
        spec = element.get("stat_source") if isinstance(element.get("stat_source"), dict) else None
        if not spec:
            return []
        feed = _legacy_feed("stat_card")
        feed["source"] = {
            "kind": "value",
            "events": [],
            "value": copy.deepcopy(spec),
            "refresh_ms": 1000,
            "refresh_on": list(_ALERT_DEFAULT_EVENTS),
        }
        feed["target"] = {"id": "set_value", "options": {}}
        return [normalize_feed(feed, "stat_card")]

    if etype in ("text", "marquee") and (element.get("text_mode") or "static") == "data_display":
        cfg = element.get("data_display") if isinstance(element.get("data_display"), dict) else None
        if not cfg:
            return []
        spec = cfg.get("source") if isinstance(cfg.get("source"), dict) else {}
        feed = _legacy_feed(etype)
        feed["source"] = {
            "kind": "value",
            "events": [],
            "value": copy.deepcopy(spec) or {"kind": "data_source", "source": ""},
            "refresh_ms": _int(cfg.get("poll_interval_ms")),
            "refresh_on": [e for e in (cfg.get("refresh_on") or []) if e],
        }
        feed["target"] = {"id": "set_text", "options": {}}
        return [normalize_feed(feed, etype)]

    if etype in ("poll", "prediction", "now_playing"):
        return [normalize_feed(_legacy_feed(etype), etype)]

    return []


_COUNTER_OP_TARGET = {
    "increment": "counter_increment",
    "decrement": "counter_decrement",
    "set": "counter_set",
    "reset": "counter_reset",
}


def _rule_to_feed(rule: Dict[str, Any], index: int) -> Optional[Dict[str, Any]]:
    """One old counter rule, expressed as a Data feed. None when it cannot fire."""
    trigger = str(rule.get("trigger") or "event").strip().lower()
    op = str(rule.get("operation") or "increment").strip().lower()
    filters = normalize_filters(rule.get("filters") if isinstance(rule.get("filters"), dict) else {})
    legacy = rule.get("filter") if isinstance(rule.get("filter"), dict) else {}
    if legacy.get("alert_type"):
        filters["alert_type"] = str(legacy["alert_type"]).strip().lower() or "any"
    if legacy.get("tier") not in (None, ""):
        filters["tier"] = str(legacy["tier"])
    for key, value in legacy.items():
        if key in ("alert_type", "tier") or value in ("", None):
            continue
        filters["rules"].append({"field": str(key), "op": "eq", "value": str(value)})

    delta = rule.get("delta") if isinstance(rule.get("delta"), dict) else {"kind": "fixed", "value": 1}
    alert_filter = str(delta.get("alert_type_filter") or "").strip().lower()
    if alert_filter and alert_filter != "any":
        filters["alert_type"] = alert_filter
    tier_filter = str(delta.get("tier_filter") or "").strip()
    if tier_filter and tier_filter != "any":
        filters["tier"] = tier_filter

    events: List[str] = []
    if trigger == "streamdeck":
        action = str(rule.get("streamdeck_action") or "").strip()
        if not action:
            return None
        events = ["streamdeck_template_action"]
        filters["rules"].append({"field": "actionName", "op": "eq", "value": action})
    else:
        event = str(rule.get("event") or "").strip()
        if not event:
            return None
        events = [event]

    feed = _legacy_feed("counter", f"rule{index + 1}")
    feed["enabled"] = True
    feed["source"]["kind"] = "event"
    feed["source"]["events"] = events
    feed["filters"] = filters
    feed["target"] = {
        "id": _COUNTER_OP_TARGET.get(op, "counter_increment"),
        "options": {"delta": copy.deepcopy(delta)},
    }
    return normalize_feed(feed, "counter", index)


def migrate_counter_rules(model: Dict[str, Any]) -> bool:
    """
    Turn ``counter.rules`` into Data feeds and clear the rule list.

    Saving after this keeps the same events, filters, and deltas without a
    separate rules editor.
    """
    if not isinstance(model, dict) or model.get("legacy"):
        return False
    changed = False
    for el in model.get("elements") or []:
        if not isinstance(el, dict):
            continue
        counter = el.get("counter")
        if not isinstance(counter, dict):
            continue
        rules = counter.get("rules")
        if not isinstance(rules, list) or not rules:
            continue
        etype = str(el.get("type") or "").lower()
        mode = str(el.get("text_mode") or "static").strip().lower()
        if etype != "counter" and not (
            etype in ("text", "marquee") and mode == "counter"
        ):
            continue
        feeds = [f for f in (el.get("data_feed") or []) if isinstance(f, dict)]
        used = {str(f.get("id") or "") for f in feeds}
        for rule in rules:
            if not isinstance(rule, dict):
                continue
            feed = _rule_to_feed(rule, len(feeds))
            if feed is None:
                continue
            n = 1
            base = str(feed["id"])
            while feed["id"] in used:
                n += 1
                feed["id"] = f"{base}_{n}"
            used.add(feed["id"])
            feeds.append(feed)
        el["data_feed"] = feeds
        counter["rules"] = []
        changed = True
    if _migrate_display_sources(model):
        changed = True
    return changed


def _migrate_display_sources(model: Dict[str, Any]) -> bool:
    """A data display that still names a source, but has no feed, gets one."""
    changed = False
    for el in model.get("elements") or []:
        if not isinstance(el, dict):
            continue
        etype = str(el.get("type") or "").lower()
        mode = str(el.get("text_mode") or "static").strip().lower()
        if etype != "data_display" and not (
            etype in ("text", "marquee") and mode == "data_display"
        ):
            continue
        cfg = el.get("data_display") if isinstance(el.get("data_display"), dict) else None
        spec = cfg.get("source") if isinstance(cfg, dict) and isinstance(cfg.get("source"), dict) else None
        if not spec or not str(spec.get("source") or "").strip():
            continue
        feeds = [f for f in (el.get("data_feed") or []) if isinstance(f, dict)]
        if any("set_text" in feed_target_ids(f) for f in feeds):
            continue
        block = "data_display" if etype == "data_display" else etype
        feed = _legacy_feed(block, "display1")
        feed["source"] = {
            "kind": "value",
            "events": [],
            "template_output": {"template": "", "event": "", "match": {}},
            "value": copy.deepcopy(spec),
            "refresh_ms": _int(cfg.get("poll_interval_ms")) if isinstance(cfg, dict) else 0,
            "refresh_on": [e for e in ((cfg or {}).get("refresh_on") or []) if e] or list(_ALERT_DEFAULT_EVENTS),
        }
        feed["target"] = {"id": "set_text", "options": {}}
        feeds.append(normalize_feed(feed, block, len(feeds)))
        el["data_feed"] = feeds
        changed = True
    return changed


def effective_feeds(element: Dict[str, Any]) -> List[Dict[str, Any]]:
    """
    The normalised feeds for ``element``.

    An explicit ``data_feed`` list always wins (even when empty). Elements that
    predate the unified model fall back to a migration of their legacy props.
    """
    if not isinstance(element, dict):
        return []
    etype = str(element.get("type") or "").lower()
    if "data_feed" in element and isinstance(element.get("data_feed"), list):
        return [normalize_feed(f, etype, i) for i, f in enumerate(element["data_feed"])]
    return migrate_legacy_feeds(element)


def templates_needing_widget_resave() -> List[Dict[str, str]]:
    """
    Sidecars that still store a counter or data display as a text mode.

    These have not been saved since Counter and Data Display became their own
    widgets, so the generated overlay is still the old shape.
    """
    import glob

    from ..path_utils import get_template_path

    folder = os.path.join(get_template_path(), "_spore")
    found: List[Dict[str, str]] = []
    try:
        paths = sorted(glob.glob(os.path.join(folder, "*.spore.json")))
    except OSError:
        return found
    for path in paths:
        try:
            with open(path, "r", encoding="utf-8") as fh:
                model = json.load(fh)
        except (OSError, ValueError):
            continue
        if not isinstance(model, dict):
            continue
        name = str(model.get("template_name") or os.path.basename(path).replace(".spore.json", ""))
        for el in model.get("elements") or []:
            if not isinstance(el, dict):
                continue
            mode = str(el.get("text_mode") or "").strip().lower()
            etype = str(el.get("type") or "").lower()
            counter = el.get("counter") if isinstance(el.get("counter"), dict) else {}
            has_rules = bool(counter.get("rules"))
            if etype in ("text", "marquee") and mode in ("counter", "data_display"):
                found.append({"template": name, "mode": mode})
                break
            if has_rules and (etype == "counter" or mode == "counter"):
                found.append({"template": name, "mode": "counter"})
                break
    return found


def migrate_legacy_element_types(model: Dict[str, Any]) -> bool:
    """
    Turn Text/Marquee counter and data-display modes into their own widgets.

    A scrolling marquee keeps scrolling via ``props.scroll``. ``text_mode`` is
    removed so a later save no longer looks like the old widget.
    """
    if not isinstance(model, dict) or model.get("legacy"):
        return False
    changed = False
    for el in model.get("elements") or []:
        if not isinstance(el, dict):
            continue
        etype = str(el.get("type") or "").lower()
        mode = str(el.get("text_mode") or "static").strip().lower()
        if etype not in ("text", "marquee") or mode not in ("counter", "data_display"):
            continue
        props = el.get("props") if isinstance(el.get("props"), dict) else {}
        el["props"] = props
        if etype == "marquee":
            props["scroll"] = True
            props.setdefault("speed", 8)
            props.setdefault("direction", "left")
            props.setdefault("gap", 48)
        el["type"] = "counter" if mode == "counter" else "data_display"
        el.pop("text_mode", None)
        changed = True
    return changed


def migrate_model_feeds(model: Dict[str, Any]) -> bool:
    """
    Give every non-legacy element an explicit ``data_feed`` list.

    Returns True when anything changed so callers can mark the model dirty.
    """
    if not isinstance(model, dict) or model.get("legacy"):
        return False
    changed = False
    for el in model.get("elements") or []:
        if not isinstance(el, dict):
            continue
        if "data_feed" not in el:
            el["data_feed"] = migrate_legacy_feeds(el)
            changed = True
            continue
        feeds = el.get("data_feed")
        if isinstance(feeds, list) and any(isinstance(f, dict) and not is_v2_feed(f) for f in feeds):
            etype = str(el.get("type") or "").lower()
            mode = str(el.get("text_mode") or "")
            # Old text elements in counter / data display mode become those blocks later in the
            # same load; check targets against the block they are about to become.
            if etype == "text" and mode == "counter":
                etype = "counter"
            elif etype in ("text", "marquee") and mode == "data_display":
                etype = "data_display"
            el["data_feed"] = [normalize_feed(f, etype, i) for i, f in enumerate(feeds) if isinstance(f, dict)]
            changed = True
    return changed

# ---------------------------------------------------------------------------
# Source picker: categories, alert kinds and recipes (editor dialog)
# ---------------------------------------------------------------------------

# Alert kinds offered as cards under "Alerts" (they filter next_alert / instant_alert).
ALERT_KINDS: List[Dict[str, str]] = [
    {"id": "follow", "label": "Follow", "hint": "Someone follows"},
    {"id": "sub", "label": "Sub", "hint": "New subscriber"},
    {"id": "resub", "label": "Resub", "hint": "Resubscription"},
    {"id": "giftsub", "label": "Gift sub", "hint": "Someone gifts subs"},
    {"id": "bit", "label": "Bits", "hint": "Someone cheers"},
    {"id": "raid", "label": "Raid", "hint": "Another channel raids"},
    {"id": "donation", "label": "Donation", "hint": "A tip (Streamlabs, StreamElements)"},
    {"id": "point", "label": "Channel points", "hint": "A reward is redeemed"},
    {"id": "hype_train", "label": "Hype train", "hint": "A hype train starts or levels up"},
    {"id": "streak", "label": "Watch streak", "hint": "A viewer shares a watch streak"},
]

# (id, label, colour, event names). Events not listed land in "Other events"; template
# outputs and live values have their own categories in the editor.
SOURCE_CATEGORIES: List[Dict[str, Any]] = [
    {"id": "alerts", "label": "Alerts", "color": "#38bdf8", "events": ["next_alert", "instant_alert"]},
    {"id": "twitch", "label": "Twitch", "color": "#a855f7",
     "events": ["hype_train_active", "twitch_goal_begin", "twitch_goal_progress", "twitch_goal_end", "twitch_goal_sync",
                "poll_state", "poll_ended", "prediction_state", "prediction_ended", "ad_schedule_update"]},
    {"id": "chat", "label": "Chat", "color": "#22c55e",
     "events": ["new-message", "chat_add_message", "message_moderation", "chat_display_banner"]},
    {"id": "music", "label": "Spotify & songs", "color": "#1db954", "events": ["spotify_data_update", "song_requests_update"]},
    {"id": "heart", "label": "Heart rate", "color": "#f43f5e", "events": ["heart_rate_update"]},
    {"id": "community", "label": "Chatbot games & Q&A", "color": "#eab308",
     "events": ["minigame_update", "qa_update", "viewer_queue_update", "giveaway_start", "giveaway_entry",
                "giveaway_stop", "giveaway_clear", "giveaway_sync", "giveaway_winner"]},
    {"id": "games", "label": "Games tracker & Steam", "color": "#f97316",
     "events": ["game_tracker_event", "game_tracker_game", "game_tracker_games", "game_tracker_update",
                "steam_data_update", "steam_achievement_unlocked"]},
    {"id": "stream", "label": "Stream & alerts system", "color": "#94a3b8",
     "events": ["instant_replay", "alerts_paused", "alerts_resumed", "pause_status_update", "refresh-alerts"]},
]
# Plumbing events that are never a useful feed source.
HIDDEN_SOURCE_EVENTS = frozenset({"twitch-api-response", "dock_notify"})


def _recipe(rid: str, label: str, events: List[str], *, alert_types: Optional[List[str]] = None,
            number: str = "", text: str = "", target: str = "", amount: str = "result", fixed: float = 1,
            unit: str = "", rules: Optional[List[Dict[str, Any]]] = None) -> Dict[str, Any]:
    return {
        "id": rid,
        "label": label,
        "feed": {
            "label": label,
            "source": {"kind": "event", "events": list(events)},
            "filters": {"alert_types": list(alert_types or []), "rules": list(rules or [])},
            "value": {"number": number, "text": text},
            "actions": [{"target": target, "amount": amount, "fixed": fixed, "unit": unit}],
        },
    }


_ALERTS = list(_ALERT_DEFAULT_EVENTS)

FEED_RECIPES: Dict[str, List[Dict[str, Any]]] = {
    "subathon_timer": [
        _recipe("gift_time", "Gift subs add time", _ALERTS, alert_types=["giftsub"], number="{gift_qty} * 60",
                target="subathon_add", unit="s"),
        _recipe("bits_time", "Bits add time", _ALERTS, alert_types=["bit"], number="floor(max({amt_cheered}, {amount}) / 100) * 30",
                target="subathon_add", unit="s"),
        _recipe("any_sub_time", "Any sub adds a minute (gifts count each)", _ALERTS,
                alert_types=["sub", "resub", "giftsub"], number=_ANY_SUB_QTY, target="subathon_add", unit="min"),
        _recipe("sub_time", "New subs add time", _ALERTS, alert_types=["sub", "resub"],
                number="pick({tier}, 1:300, 2:600, 3:1500, else:300)", target="subathon_add", unit="s"),
        _recipe("tip_time", "Tips add time", _ALERTS, alert_types=["donation"], number="{amount} * 60",
                target="subathon_add", unit="s"),
    ],
    "counter": [
        _recipe("count_follows", "Count follows", _ALERTS, alert_types=["follow"], target="counter_increment",
                amount="fixed", fixed=1),
        _recipe("count_subs", "Count subs (gifts count each)", _ALERTS, alert_types=["sub", "resub", "giftsub"],
                number="if({alert_type} = \"giftsub\", {gift_qty}, 1)", target="counter_increment"),
        _recipe("count_bits", "Add up bits", _ALERTS, alert_types=["bit"], number="max({amt_cheered}, {amount})",
                target="counter_increment"),
    ],
    "progress_bar": [
        _recipe("goal_twitch", "Follow a Twitch goal", ["twitch_goal_progress", "twitch_goal_sync"],
                number="{current_amount}", target="set_value"),
    ],
    "list": [
        _recipe("recent_followers", "Recent followers", _ALERTS, alert_types=["follow"], text="{username}",
                target="list_add"),
        _recipe("recent_cheers", "Recent cheers", _ALERTS, alert_types=["bit"], text="{username} • {value|number}",
                target="list_add"),
        _recipe("recent_chat", "Recent chat", ["new-message"], text="{username}: {message|truncate:60}", target="list_add"),
    ],
    "text": [
        _recipe("last_follower", "Latest follower", _ALERTS, alert_types=["follow"], text="{username}", target="set_text"),
        _recipe("last_cheer", "Latest cheer", _ALERTS, alert_types=["bit"], text="{username} cheered {value|number}",
                target="set_text"),
    ],
    "train_meter": [
        _recipe("sub_train", "Sub train", _ALERTS, alert_types=["sub", "resub", "giftsub"],
                number="if({alert_type} = \"giftsub\", {gift_qty}, 1)", target="train_add"),
        _recipe("follow_train", "Follow train", _ALERTS, alert_types=["follow"], target="train_add", amount="fixed",
                fixed=1),
    ],
    "confetti": [
        _recipe("raid_confetti", "Confetti on raids", _ALERTS, alert_types=["raid"], target="confetti_burst"),
        _recipe("winner_confetti", "Confetti for giveaway winners", ["giveaway_winner"], target="confetti_burst"),
    ],
    "live_chart": [
        _recipe("heart_chart", "Plot my heart rate", ["heart_rate_update"], number="{bpm}", target="chart_add"),
    ],
}


def recipes_for(block_type: str) -> List[Dict[str, Any]]:
    """Ready-made feeds for this block (full v2 feeds, ids left for the editor to assign)."""
    out = []
    for recipe in FEED_RECIPES.get(block_type, []):
        feed = default_feed(block_type, recipe["id"])
        part = recipe["feed"]
        feed["label"] = part["label"]
        feed["source"].update(part["source"])
        feed["filters"].update(part["filters"])
        feed["value"].update(part["value"])
        feed["actions"] = [dict(default_action(block_type), **{k: v for k, v in a.items() if v != ""})
                           for a in part["actions"]]
        out.append({"id": recipe["id"], "label": recipe["label"], "feed": normalize_feed(feed, block_type)})
    return out


def categorize_event(name: str) -> str:
    for cat in SOURCE_CATEGORIES:
        if name in cat["events"]:
            return cat["id"]
    return "other"


# ---------------------------------------------------------------------------
# Problems: what is wrong with a model's feeds (save warnings, upgrade report, tests)
# ---------------------------------------------------------------------------

# Events templates may listen to that are not in the event registry (control plumbing).
_KNOWN_EXTRA_EVENTS = frozenset({"streamdeck_template_action", "template_output"})


def feed_problems(model: Dict[str, Any]) -> List[Dict[str, str]]:
    """Problems in a template's feeds: ``[{element, feed, severity, message}]``.

    ``severity`` is ``error`` (the feed can't work as set up) or ``warning`` (it works, but
    probably not as intended).
    """
    from . import data_source_registry, event_registry, feed_formula, template_outputs

    problems: List[Dict[str, str]] = []
    if not isinstance(model, dict) or model.get("legacy"):
        return problems
    registry = {e["event"]: e for e in event_registry.get_event_registry().get("events", [])}
    try:
        outputs = template_outputs.list_template_outputs()
    except Exception:
        outputs = []
    known_sources = {s.get("id") for s in data_source_registry.get_data_source_registry().get("sources", [])}

    def add(el_id: str, feed_id: str, severity: str, message: str) -> None:
        problems.append({"element": el_id, "feed": feed_id, "severity": severity, "message": message})

    for el in model.get("elements") or []:
        if not isinstance(el, dict) or not isinstance(el.get("data_feed"), list):
            continue
        etype = str(el.get("type") or "").lower()
        eid = str(el.get("id") or "")
        targets = {t["id"]: t for t in targets_for(etype)}
        for index, raw in enumerate(el["data_feed"]):
            if not isinstance(raw, dict):
                continue
            feed = normalize_feed(raw, etype, index)
            fid = feed["id"]
            if not feed["enabled"]:
                continue
            for tid in feed_target_ids(raw):
                if tid and tid not in targets:
                    add(eid, fid, "error", f"\u201c{tid}\u201d isn't something this {etype} block can do.")
            src = feed["source"]
            fields: Optional[set] = None
            if src["kind"] == "event":
                if not src["events"]:
                    add(eid, fid, "error", "No event is chosen, so this feed never runs.")
                fields = set()
                for ev in src["events"]:
                    entry = registry.get(ev)
                    if entry is None and ev not in _KNOWN_EXTRA_EVENTS:
                        add(eid, fid, "warning", f"Unknown event “{ev}”.")
                        fields = None
                    elif entry is not None and fields is not None:
                        fields |= {str(f.get("key")) for f in entry.get("payload") or []}
            elif src["kind"] == "value":
                sid = str(src["value"].get("source") or "")
                vkind = str(src["value"].get("kind") or "data_source")
                if vkind == "data_source" and (not sid or (sid not in known_sources and "." not in sid)):
                    add(eid, fid, "error", "No live value is chosen." if not sid else f"Unknown live value “{sid}”.")
                fields = {"value"}
            elif src["kind"] == "template_output":
                spec = src["template_output"]
                if not spec["event"]:
                    add(eid, fid, "error", "No template output is chosen.")
                elif outputs and not any(o.get("event") == spec["event"] and (not spec["template"] or o.get("template") == spec["template"])
                                         for o in outputs):
                    add(eid, fid, "warning", f"Template output “{spec['template']}: {spec['event']}” wasn't found.")

            def check_fields(where: str, names: List[str]) -> None:
                if fields is None or not fields:
                    return
                for name in names:
                    root = name.split(".")[0]
                    if root not in fields and root not in ("value", "username", "text", "item"):
                        add(eid, fid, "warning", f"{where} uses {{{name}}}, which these events don't send.")

            for rule in feed["filters"]["rules"]:
                check_fields("A filter", [rule["field"]])
            formula = feed["value"]["number"]
            ok, msg, pos = feed_formula.check(formula)
            if not ok:
                add(eid, fid, "error", f"The formula has a problem at character {pos + 1}: {msg}")
            else:
                check_fields("The formula", feed_formula.fields(formula))
            if not feed["actions"]:
                add(eid, fid, "error", "This feed has no action, so nothing happens.")
            for action in feed["actions"]:
                target = targets.get(action["target"])
                if target is None:
                    add(eid, fid, "error", f"“{action['target']}” isn't something this {etype} block can do.")
                    continue
                if action["when"]:
                    ok, msg, pos = feed_formula.check(action["when"])
                    if not ok:
                        add(eid, fid, "error", f"The “only if” check has a problem: {msg}")
                for opt in target.get("options") or []:
                    value = action["options"].get(opt["key"])
                    if opt.get("type") == "select" and value not in (None, "") and value not in (opt.get("options") or []):
                        add(eid, fid, "warning", f"{opt['label']} “{value}” isn't one of the choices.")
                if target.get("amount") == "number" and action["amount"] == "result" and not formula \
                        and src["kind"] == "event" and "delta" not in action["options"]:
                    if fields is not None and not (fields & {"value", "amount", "amt_cheered", "gift_qty", "quantity", "total", "count"}):
                        add(eid, fid, "warning", "The action uses the value, but these events have no number; set a formula or a fixed amount.")
    return problems


# ---------------------------------------------------------------------------
# Catalog
# ---------------------------------------------------------------------------


def get_data_catalog() -> Dict[str, Any]:
    """Everything the editor's Data feed section needs, merged in one payload."""
    from . import data_source_registry, event_registry, template_outputs

    sources = data_source_registry.get_data_source_registry()
    events = event_registry.get_event_registry()
    outputs = template_outputs.list_template_outputs()
    return {
        "sources": sources.get("sources", []),
        "source_categories": sources.get("categories", []),
        "alert_types": sources.get("alert_types", []),
        "alert_field_types": dict(data_source_registry.ALERT_FIELD_TYPES),
        "session_stat_keys": sources.get("session_stat_keys", []),
        "events": events.get("events", []),
        "actions": events.get("actions", []),
        "template_outputs": outputs,
        "operators": [dict(o) for o in FILTER_OPERATORS],
        "formatters": [dict(f) for f in FORMATTERS],
        "targets": {bt: targets_for(bt) for bt in BLOCK_TYPES},
        "default_targets": dict(DEFAULT_TARGET),
        "default_source_events": {k: list(v) for k, v in DEFAULT_SOURCE_EVENTS.items()},
        "block_outputs": {bt: outputs_for_block(bt) for bt in BLOCK_OUTPUTS},
        "default_feed": {bt: default_feed(bt) for bt in BLOCK_TYPES},
        "alert_kinds": [dict(k) for k in ALERT_KINDS],
        "source_categories_v2": [dict(c, events=list(c["events"])) for c in SOURCE_CATEGORIES],
        "hidden_source_events": sorted(HIDDEN_SOURCE_EVENTS),
        "recipes": {bt: recipes_for(bt) for bt in FEED_RECIPES},
        "formula_functions": list(FORMULA_FUNCTIONS),
        "action_units": [{"id": "s", "label": "seconds"}, {"id": "min", "label": "minutes"}, {"id": "h", "label": "hours"}],
    }
