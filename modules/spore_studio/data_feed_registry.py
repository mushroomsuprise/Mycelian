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
import re
import os
import copy
from typing import Any, Dict, List, Optional, Tuple

# ---------------------------------------------------------------------------
# Filters and formatting (shared by every block)
# ---------------------------------------------------------------------------

FILTER_OPERATORS: List[Dict[str, Any]] = [
    {"id": "eq", "label": "is", "needs_value": True},
    {"id": "ne", "label": "is not", "needs_value": True},
    {"id": "contains", "label": "contains", "needs_value": True},
    {"id": "not_contains", "label": "does not contain", "needs_value": True},
    {"id": "starts_with", "label": "starts with", "needs_value": True},
    {"id": "ends_with", "label": "ends with", "needs_value": True},
    {"id": "regex", "label": "matches the pattern", "needs_value": True},
    {"id": "gt", "label": "is greater than", "needs_value": True},
    {"id": "gte", "label": "is at least", "needs_value": True},
    {"id": "lt", "label": "is less than", "needs_value": True},
    {"id": "lte", "label": "is at most", "needs_value": True},
    {"id": "between", "label": "is between", "needs_value": True},
    {"id": "in_list", "label": "is one of", "needs_value": True},
    {"id": "not_in_list", "label": "is not one of", "needs_value": True},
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
    {"id": "duration", "label": "Seconds as m:ss (h:mm:ss from an hour)", "example": "{duration|duration}"},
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
    other: str = "",
    show_when: Optional[Dict[str, List[Any]]] = None,
) -> Dict[str, Any]:
    """One setting of an action. ``other`` (select only): the label of a last choice that
    lets the user type their own value (a stored value not among the choices is that one).
    ``show_when``: ``{option key: [values]}``, the setting only shows (and only matters)
    while that other setting has one of those values."""
    row: Dict[str, Any] = {
        "key": key,
        "label": label,
        "type": type_,
        "default": default,
        "tooltip": tooltip,
    }
    if options is not None:
        row["options"] = list(options)
    if other:
        row["other"] = other
    if show_when:
        row["show_when"] = {k: list(v) for k, v in show_when.items()}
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
    blank_text: bool = False,
    text_when: Optional[Dict[str, List[Any]]] = None,
    describe_when: Optional[Dict[str, Dict[str, str]]] = None,
) -> Dict[str, Any]:
    """``accepts`` is ``item`` (uses the feed's value) or ``trigger`` (just fires).

    ``amount`` says what the action uses: ``number`` (the formula result or a fixed amount),
    ``text`` (the text output) or ``None``. ``units`` lists time units the amount can be in.
    ``describe`` is the test-panel line: ``{amount}``, ``{text}`` and ``{label}`` are filled in.
    Text actions: ``blank_text`` says whether "No text (clears it)" makes sense (only where
    an empty text clears something); ``text_when`` (``{option key: [values]}``) shows the
    action's Text only while that option has one of those values; ``describe_when``
    (``{option key: {value: line}}``) replaces ``describe`` for that option value.
    """
    row: Dict[str, Any] = {
        "id": tid,
        "label": label,
        "description": description,
        "accepts": accepts,
        "options": options or [],
        "amount": amount,
        "units": list(units or []),
        "describe": describe,
    }
    if amount == "text":
        row["blank_text"] = bool(blank_text)
    if text_when:
        row["text_when"] = {k: list(v) for k, v in text_when.items()}
    if describe_when:
        row["describe_when"] = {k: dict(v) for k, v in describe_when.items()}
    return row


_STYLE_PROPERTIES = [
    "background_color",
    "color",
    "border_color",
    "opacity",
    "font_size",
]


def _choice(cid: str, label: str) -> Dict[str, str]:
    """A select option the editor shows with its own words (``{id, label}``)."""
    return {"id": cid, "label": label}


# Show for: entrance / exit. "motion" = the block's Motion tab; "none" really plays nothing.
SHOW_FOR_MOTION = "motion"
ENTRANCE_CHOICES = [
    _choice("motion", "Same as Motion tab"), _choice("none", "None"), _choice("fade", "Fade"),
    _choice("slideIn", "Slide in"), _choice("scaleIn", "Scale in"), _choice("bounce", "Bounce"),
    _choice("typewriter", "Typewriter"), _choice("flip", "Flip"), _choice("zoom", "Zoom"),
    _choice("spring", "Spring"), _choice("blur", "Blur"),
]
# Where a slide or bounce comes from and goes to. "" is the usual way (a slide from the left and out
# to the right, a bounce from the top and out below).
SLIDE_SIDE_CHOICES = [
    _choice("", "Usual"), _choice("left", "Left"), _choice("right", "Right"), _choice("top", "Top"), _choice("bottom", "Bottom"),
]
SLIDE_DISTANCE_CHOICES = [
    _choice("", "Short"), _choice("long", "Long"), _choice("off", "From outside the canvas"),
]
EXIT_DISTANCE_CHOICES = [
    _choice("", "Short"), _choice("long", "Long"), _choice("off", "Off the canvas"),
]
EXIT_CHOICES = [
    _choice("motion", "Same as Motion tab"), _choice("none", "None"), _choice("fade", "Fade"),
    _choice("slideOut", "Slide out"), _choice("scaleOut", "Scale out"), _choice("bounce", "Bounce"),
    _choice("typewriter", "Typewriter"), _choice("flip", "Flip"), _choice("zoom", "Zoom"),
    _choice("spring", "Spring"), _choice("blur", "Blur"),
]
COUNTER_OPERATIONS = [
    _choice("increment", "Add"), _choice("decrement", "Take away"),
    _choice("set", "Set to"), _choice("reset", "Reset to its start"),
]
# "Play an animation": the animations every overlay has, then "Other" (your own CSS class).
FLASH_CLASS_CHOICES = [_choice("sporeShake", "Shake"), _choice("sporePop", "Pop")]
FLASH_CLASS_OTHER = "Other (type its name)"
LIST_ROW_FROM = [
    _choice("value", "This rule's text"),
    _choice("list", "The list's row template"),
]

# What a number action's amount can be (``action.amount``), in the editor's words.
ACTION_AMOUNT_CHOICES = [
    _choice("result", "Value from the formula"),
    _choice("fixed", "A fixed amount"),
    _choice("random_int", "A random whole number"),
    _choice("random_float", "A random number"),
    _choice("source", "A live value"),
]
# "Wiggle at random" with nothing set turns up to 8 degrees and moves up to 10 px, and
# wiggles for 0.6 s before it settles back where it was (spore_data_runtime.js
# transform_jitter uses the same numbers). Migrated old rules get 0: they jumped once and stayed.
JITTER_DEFAULT_ROTATE = 8
JITTER_DEFAULT_MOVE = 10
JITTER_DEFAULT_MS = 600
# A rule's actions run in order; each can wait (ms) after the previous one starts.
ACTION_DELAY_MAX_MS = 600000
# What a rule whose Stream Deck key was removed says (the editor's card, rule window and save toast).
STREAMDECK_KEY_REMOVED = "Its Stream Deck key was removed — pick another key."
# The editor's limit on actions per rule.
RULE_MAX_ACTIONS = 16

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
            _opt("anim_in", "Entrance", "select", default=SHOW_FOR_MOTION, options=ENTRANCE_CHOICES,
                 tooltip="How this comes in. Same as Motion tab uses the entrance set on this block's Motion tab."),
            _opt("anim_in_side", "Comes from", "select", default="", options=SLIDE_SIDE_CHOICES,
                 show_when={"anim_in": ["slideIn", "bounce"]},
                 tooltip="The side it comes in from. Usual is the left for a slide and the top for a bounce."),
            _opt("anim_in_distance", "Entrance distance", "select", default="", options=SLIDE_DISTANCE_CHOICES,
                 show_when={"anim_in": ["slideIn", "bounce"]}, tooltip="How far it moves while it comes in."),
            _opt("anim_out", "Exit", "select", default=SHOW_FOR_MOTION, options=EXIT_CHOICES,
                 tooltip="How this leaves. Same as Motion tab uses the exit set on this block's Motion tab."),
            _opt("anim_out_side", "Goes to", "select", default="", options=SLIDE_SIDE_CHOICES,
                 show_when={"anim_out": ["slideOut", "bounce"]},
                 tooltip="The side it leaves to. Usual is the right for a slide and the bottom for a bounce."),
            _opt("anim_out_distance", "Exit distance", "select", default="", options=EXIT_DISTANCE_CHOICES,
                 show_when={"anim_out": ["slideOut", "bounce"]}, tooltip="How far it moves while it leaves."),
        ],
        accepts="trigger",
        describe="Show this block for {options.seconds} s",
    ),
    _target(
        "flash_class",
        "Play an animation",
        "Plays a short animation on this block.",
        options=[
            _opt("class_name", "Animation", "select", default="sporePop", options=FLASH_CLASS_CHOICES,
                 other=FLASH_CLASS_OTHER,
                 tooltip="Which short animation plays. Shake and Pop are built in; Other plays an "
                         "animation from your Custom code (type its CSS class name)."),
            _opt("duration_ms", "How long (ms)", "number", default=420, min_=0, max_=60000,
                 tooltip="How long the animation plays, in seconds (0.5 is half a second)."),
        ],
        accepts="trigger",
        describe="Play the {options.class_name} animation",
    ),
    _target(
        "set_style",
        "Change a style property",
        "Sets one style property to this rule's value (or a fixed value).",
        options=[
            _opt("property", "Property", "select", default="background_color", options=_STYLE_PROPERTIES),
            _opt("fixed", "Fixed value", "text", default="", tooltip="Leave blank to use this rule's value."),
        ],
        describe="Set the {options.property|lower} to \u201c{options.fixed}\u201d",
        describe_when={"fixed": {"": "Set the {options.property|lower} to \u201c{text}\u201d"}},
    ),
    _target(
        "randomize_position",
        "Jump to a random spot",
        "Moves this block to a random place on the canvas.",
        options=[
            _opt("x_min", "Left edge from (px)", "number", default=0,
                 tooltip="The block's left edge lands at least this many pixels from the left of the canvas."),
            _opt("x_max", "Left edge up to (px)", "number", default=-1,
                 tooltip="The block's left edge lands at most this many pixels from the left. "
                         "-1 keeps the whole block on the canvas."),
            _opt("y_min", "Top edge from (px)", "number", default=0,
                 tooltip="The block's top edge lands at least this many pixels from the top of the canvas."),
            _opt("y_max", "Top edge up to (px)", "number", default=-1,
                 tooltip="The block's top edge lands at most this many pixels from the top. "
                         "-1 keeps the whole block on the canvas."),
        ],
        accepts="trigger",
        describe="Move this block to a random spot",
    ),
    _target(
        "set_transform",
        "Move, turn or resize",
        "Moves, turns or resizes this block. Blank fields are skipped.",
        options=[
            _opt("translate_x", "Move right (px)", "number", default="",
                 tooltip="Moves this block right by this many pixels (a minus number moves it left). Leave blank to skip."),
            _opt("translate_y", "Move down (px)", "number", default="",
                 tooltip="Moves this block down by this many pixels (a minus number moves it up). Leave blank to skip."),
            _opt("rotate_deg", "Turn (degrees)", "number", default="",
                 tooltip="Turns this block clockwise by this many degrees. Leave blank to skip."),
            _opt("scale", "Size (1 = normal)", "number", default="",
                 tooltip="Makes this block bigger or smaller: 1 is normal, 2 is double, 0.5 is half. Leave blank to skip."),
        ],
        accepts="trigger",
        describe="Move, turn or resize this block",
    ),
    _target(
        "transform_jitter",
        "Wiggle at random",
        "Moves, turns or resizes this block by a random amount each time.",
        options=[
            _opt("rotate_range", "Turn up to (degrees)", "number", default=JITTER_DEFAULT_ROTATE,
                 tooltip="Each time, turns this block a random amount, up to this many degrees either way."),
            _opt("translate_range", "Move up to (px)", "number", default=JITTER_DEFAULT_MOVE,
                 tooltip="Each time, moves this block a random amount, up to this many pixels in any direction."),
            _opt("scale_min", "Smallest size (1 = normal)", "number", default="",
                 tooltip="The smallest random size. Leave both sizes blank to keep the size."),
            _opt("scale_max", "Largest size (1 = normal)", "number", default="",
                 tooltip="The largest random size. Leave both sizes blank to keep the size."),
            _opt("duration_ms", "Wiggles for (ms)", "number", default=JITTER_DEFAULT_MS, min_=0, max_=10000,
                 tooltip="How long it wiggles, in seconds, before it settles back where it was. "
                         "0 moves it once and leaves it there."),
        ],
        accepts="trigger",
        describe="Wiggle this block at random",
    ),
    _target(
        "counter_adjust",
        "Change a counter",
        "Adds to, takes away from, sets or resets any counter in this template.",
        options=[
            _opt("counter_id", "Counter", "counter", default="",
                 tooltip="Which of this template's counters to change. Counters are made with Counter blocks."),
            _opt("operation", "Change", "select", default="increment", options=COUNTER_OPERATIONS,
                 tooltip="Add to the counter, take away from it, set it to a number, or put it back to its start."),
        ],
        amount="number",
        describe="Change the counter “{options.counter_id}” by {amount}",
    ),
]

_PLAY_MEDIA_OPTIONS = [
    _opt("volume", "Volume (0 to 1)", "number", default="", min_=0, max_=1,
         tooltip="How loud: 0 is silent, 1 is full volume. Leave blank to use this block's own volume."),
    _opt("fade_in_ms", "Fade in (ms)", "number", default="", min_=0, max_=120000,
         tooltip="How long the sound takes to fade in, in seconds. Leave blank to use this block's own fade-in."),
]

BLOCK_TARGETS: Dict[str, List[Dict[str, Any]]] = {
    "list": [
        _target(
            "list_add",
            "Add a row",
            "Adds one row for every matching item. Placement, row limit, lifetime and animations are set in the List section.",
            options=[
                _opt("row_from", "Row text", "select", default="value", options=LIST_ROW_FROM,
                     tooltip="This rule's text: the text from the Value step, or this action's own text. "
                             "The list's row template: the List section's row template, filled in from the event."),
                _opt("fallback", "If the event has no name", "text", default="", show_when={"row_from": ["list"]},
                     tooltip="The row's name when the event has no name or message."),
            ],
            amount="text", describe="Add the row \u201c{text}\u201d",
            text_when={"row_from": ["value"]},
            describe_when={"row_from": {"list": "Add a row from the list's row template"}}),
        _target("list_clear", "Clear the list", accepts="trigger"),
        _target(
            "list_replace",
            "Replace all rows",
            "Rebuilds the list from a list in the event (first entry is the newest), for example the giveaway pool on Giveaway state.",
            options=[
                _opt(
                    "items_field", "List field", "text", default="pool_entries",
                    tooltip="The event's field that holds the rows, newest first (for example Pool entries, typed as pool_entries).",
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
                    "segments_field", "Slice names come from", "text", default="",
                    tooltip="The event's field that holds a list of names (for example Pool entries, typed as pool_entries). Blank keeps the current slices.",
                ),
                _opt(
                    "land_field", "Winning slice comes from", "text", default="",
                    tooltip="The event's field that names the winning slice (a list uses its first entry). Blank spins to a random slice.",
                ),
            ],
        ),
        _target(
            "wheel_add_segment",
            "Add a slice",
            "Adds a slice labeled with this rule's text.",
            options=[_opt("color", "Slice color", "color", default="")], amount="text", describe="Add a slice \u201c{text}\u201d"),
    ],
    "stat_card": [
        _target("set_value", "Set the card value", "Shows this rule's value using the card's Value format.", amount="number", describe="Show {amount} on the card"),
    ],
    "progress_bar": [
        _target("set_value", "Set the current value", "Sets the bar's current value to this rule's number.", amount="number", describe="Set the bar to {amount}"),
        _target("set_max", "Set the goal (max)", "Sets the bar's goal to this rule's number.", amount="number", describe="Set the goal to {amount}"),
    ],
    "text": [
        _target("set_text", "Replace this text", "Writes this rule's text into this block.", amount="text",
                describe="Write \u201c{text}\u201d", blank_text=True),
    ],
    "marquee": [
        _target("set_text", "Replace this scrolling text", "Writes this rule's text into this block.", amount="text",
                describe="Scroll \u201c{text}\u201d", blank_text=True),
    ],
    "counter": [
        _target("counter_increment", "Add to this counter", "Adds the amount (1 when there is none).", amount="number", describe="Add {amount} to the counter"),
        _target("counter_decrement", "Subtract from this counter", "Subtracts the amount (1 when there is none).", amount="number", describe="Subtract {amount} from the counter"),
        _target("counter_set", "Set this counter", "Sets the counter to the amount.", amount="number", describe="Set the counter to {amount}"),
        _target("counter_reset", "Reset this counter", "Returns the counter to its initial value.", accepts="trigger"),
    ],
    "data_display": [
        _target("set_text", "Show this value", "Writes this rule's text into this display.", amount="text",
                describe="Write \u201c{text}\u201d", blank_text=True),
    ],
    "timer": [
        _target("timer_start", "Start the timer", accepts="trigger"),
        _target("timer_pause", "Pause the timer", accepts="trigger"),
        _target("timer_reset", "Reset the timer", accepts="trigger"),
        _target(
            "timer_set",
            "Set the timer",
            "Sets the shown time from this rule's number (seconds).", amount="number", units=["s", "min", "h"], describe="Set the timer to {amount|duration}"),
    ],
    "image": [
        _target("set_src", "Set the image", "Uses this rule's text as the picture's address or file.", amount="text",
                describe="Change the picture to {text|default:(no picture set, so nothing changes)}"),
    ],
    "video": [
        _target("set_src", "Set the video / GIF", "Uses this rule's text as the video's address or file.", amount="text",
                describe="Play {text|default:(no video set, so nothing changes)}"),
        _target(
            "play_media",
            "Play the video",
            "Plays the sound added to this video block.",
            accepts="trigger",
            options=_PLAY_MEDIA_OPTIONS,
            describe="Play the video",
        ),
        _target("stop_media", "Stop the video", "Stops the video and its sound, with this block's fade-out.",
                accepts="trigger", describe="Stop the video"),
    ],
    "audio": [
        _target("set_src", "Set the audio file", "Uses this rule's text as the sound's address or file.", amount="text",
                describe="Load {text|default:(no file set, so nothing changes)}"),
        _target(
            "play_media",
            "Play the audio",
            "Plays this block's sound.",
            accepts="trigger",
            options=_PLAY_MEDIA_OPTIONS,
            describe="Play the sound",
        ),
        _target("stop_media", "Stop the sound", "Stops this block's sound, with its fade-out.",
                accepts="trigger", describe="Stop the sound"),
    ],
    "qr": [
        _target("set_qr_text", "Set the QR text", "Encodes this rule's text.", amount="text", describe="Encode \u201c{text}\u201d"),
    ],
    "embed": [
        _target("set_embed_url", "Set the page URL", "Loads this rule's text as the page address.", amount="text", describe="Load {text}"),
    ],
    "poll": [
        _target("repaint", "Show the poll", "Draws the poll from poll updates."),
    ],
    "prediction": [
        _target("repaint", "Show the prediction", "Draws the prediction from prediction updates."),
    ],
    "confetti": [
        _target("confetti_burst", "Burst confetti", "Fires a burst using this block's count, duration, spread and colors.", accepts="trigger"),
    ],
    "subathon_timer": [
        _target("subathon_add", "Add time",
                "Adds the amount to the countdown. Build it in Value, for example Gift sub quantity × 60 for a minute per gifted sub.",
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
    "archipelago_feed": [
        _target("ap_add", "Add a line",
                "Adds the Archipelago message as a line, if the block's message settings let it through. "
                "Use with Archipelago message."),
        _target("ap_clear", "Clear the console", "Removes every line.", accepts="trigger"),
    ],
    "hype_cup": [
        _target("cup_drop", "Drop the alert's marbles",
                "Drops marbles for the alert, following the block's settings for that kind of event. Use with Instant alert "
                "(or Alert, to drop when the alert plays)."),
        _target("cup_empty", "Empty the cup", "The marbles fall out through the bottom.", accepts="trigger"),
        _target("cup_shake", "Shake the cup", "Tosses the marbles around.", accepts="trigger"),
        _target("cup_fill", "Drop small marbles", "Drops a handful of small mixed marbles.", accepts="trigger",
                options=[_opt("count", "Marbles", "number", default=30, tooltip="How many to drop, 1 to 200")]),
        _target("cup_break", "Break the cup", "Breaks the cup, whatever its durability says (not an unbreakable one): a heavy coin, "
                "or a smash (the same shows as channel point actions).", accepts="trigger",
                options=[_opt("style", "How", "select", default="coin", options=[
                    _choice("coin", "A heavy coin"), _choice("random", "Smash: surprise me"), _choice("wreck", "Smash: wrecking ball"),
                    _choice("hammer", "Smash: giant hammer"), _choice("lightning", "Smash: lightning strike")])]),
        _target("cup_quake", "Earthquake", "The cup rumbles and tosses its marbles for a while.", accepts="trigger",
                options=[_opt("seconds", "Seconds", "number", default=3, min_=0.5, max_=60)]),
        _target("cup_launch", "Launch the marbles", "Every marble jumps up, light ones highest.", accepts="trigger",
                options=[_opt("power", "Power (%)", "number", default=100, min_=10, max_=500)]),
        _target("cup_float", "Low gravity", "The marbles float for a while.", accepts="trigger",
                options=[_opt("seconds", "Seconds", "number", default=5, min_=0.5, max_=120)]),
        _target("cup_slowmo", "Slow motion", "Everything in the cup moves slowly for a while.", accepts="trigger",
                options=[_opt("seconds", "Seconds", "number", default=3, min_=0.5, max_=60)]),
        _target("cup_damage", "Damage the cup", "Takes a share of the cup's durability (its hit points, or toward its cracks "
                "breaking it). Used up, the cup breaks.", accepts="trigger",
                options=[_opt("percent", "Damage (% of the cup)", "number", default=10, min_=1, max_=100),
                         _opt("style", "When it breaks", "select", default="random", options=[
                             _choice("coin", "A heavy coin"), _choice("random", "Smash: surprise me"), _choice("wreck", "Smash: wrecking ball"),
                             _choice("hammer", "Smash: giant hammer"), _choice("lightning", "Smash: lightning strike")])]),
        _target("cup_repair", "Repair the cup", "Gives back durability: cracks close and hit points come back.", accepts="trigger",
                options=[_opt("percent", "Repair (% of the cup)", "number", default=100, min_=1, max_=100)]),
    ],
    "emote_combo": [
        _target("combo_show", "Show the combo", "Counts the combo and shows it once enough viewers joined in. Use with Chat combo."),
        _target("combo_clear", "Clear the combos", "Takes every combo off screen.", accepts="trigger"),
    ],
    "stream_schedule": [
        _target("schedule_refresh", "Read the schedule again", "Asks Twitch for your schedule now. The block does this by itself every "
                "ten minutes.", accepts="trigger"),
    ],
    "clip_player": [
        _target("clips_play", "Play the clips", "Starts from the first clip.", accepts="trigger"),
        _target("clips_next", "Next clip", "Skips to the next clip.", accepts="trigger"),
        _target("clips_stop", "Stop the clips", "Stops and hides the block.", accepts="trigger"),
        _target("clips_play_one", "Play one clip", "Plays the clip whose link is this rule's text, then goes back to the usual clips.",
                amount="text", describe="Play the clip {text}"),
    ],
    "splits": [_target("splits_show", "Show the run", "Paints the splits and the timer from a LiveSplit update.")],
    "bingo_card": [_target("bingo_show", "Show the bingo board", "Paints the board from a bingo update.")],
    "chat_avatars": [
        _target("avatars_jump", "Everyone jumps", "Every avatar jumps once.", accepts="trigger"),
        _target("avatars_dance", "Everyone dances", "Every avatar dances for a while.", accepts="trigger",
                options=[_opt("seconds", "Seconds", "number", default=6, min_=1, max_=120)]),
        _target("avatars_raid", "A crowd runs in", "A crowd runs across the screen, like for a raid.", accepts="trigger",
                options=[_opt("count", "How many", "number", default=20, min_=1, max_=100)]),
        _target("avatars_clear", "Send everyone away", "Removes every avatar. Viewers come back when they chat.", accepts="trigger"),
    ],
    "slideshow": [
        _target("slide_next", "Next slide", "Goes to the next slide. A slideshow that is waiting for its turn shows right away.", accepts="trigger"),
        _target("slide_show", "Show a slide", "Goes to one slide, then on from there.", accepts="trigger",
                options=[_opt("slide", "Slide number", "number", default=1, min_=1, max_=100, tooltip="As numbered in the block's list")]),
    ],
    "chat_box": [
        _target("chat_line", "Add a line", "Writes this rule's text in the chat as a line of its own.", amount="text",
                describe="Write \u201c{text}\u201d in the chat"),
        _target("chat_clear", "Clear the chat", "Takes every message off the block. Your real chat stays as it is.", accepts="trigger"),
    ],
    "live_chart": [
        _target("chart_add", "Add a point", "Plots this rule's number at the current time.", amount="number", describe="Plot {amount}"),
        _target("chart_clear", "Clear the chart", "Removes every point.", accepts="trigger"),
    ],
    "cam_frame": [
        _target(
            "frame_pulse", "Pulse the frame", "Flashes the frame once, for example when an alert plays.",
            accepts="trigger",
            options=[
                _opt("color", "Flash color", "color", default="", tooltip="Empty uses the block's React color"),
                _opt("duration_ms", "Length (ms)", "number", default="", min_=100, max_=10000,
                     tooltip="How long the flash lasts, in seconds. Empty uses the block's Pulse length."),
            ],
        ),
        _target("frame_glow_on", "Start glowing", "Keeps the frame glowing until Stop glowing, e.g. while a hype train runs.",
                accepts="trigger"),
        _target("frame_glow_off", "Stop glowing", "Ends the glow.", accepts="trigger"),
        _target("frame_heartbeat", "Beat with a heart rate", "Beats at this rule's number (beats per minute). 0 or no number stops the beat.", amount="number", describe="Beat at {amount} BPM"),
        _target("frame_color", "Change the frame color", "Sets the frame color to this rule's text, such as #22c55e.", amount="text", describe="Color the frame {text}"),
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
                "Shows the block and plays the replay from an Instant replay event."),
        _target("replay_stop", "Stop the replay", "Stops playing and hides the block.", accepts="trigger"),
    ],
    "shoutout_card": [
        _target("shoutout_show", "Show the shoutout",
                "Looks the user up on Twitch (avatar, last game, a random clip) and shows the card. "
                "Uses the event's username.",
                options=[
                    _opt("show_for", "Show for", "select", default="raids", options=["raids", "any"],
                         tooltip="Raids only: alert rules only show the card for raids. Every event: every event this rule gets."),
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
                "Use a fixed 1, or a field such as Gift sub quantity.",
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
        _target("repaint", "Show the song playing", "Draws the song that's playing from Spotify updates."),
    ],
    "game_panel": [
        _target("repaint", "Show the game",
                "Updates the panel from a Games Tracker game or a list of games."),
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
    "archipelago_feed": "ap_add",
    "hype_cup": "cup_drop",
    "emote_combo": "combo_show",
    "stream_schedule": "schedule_refresh",
    "clip_player": "clips_play",
    "bingo_card": "bingo_show",
    "splits": "splits_show",
    "chat_avatars": "avatars_jump",
    "chat_box": "chat_line",
    "slideshow": "slide_next",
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
    "archipelago_feed": ["archipelago_message"],
    "hype_cup": ["instant_alert"],
    "emote_combo": ["chat_combo"],
    "bingo_card": ["bingo_update"],
    "splits": ["livesplit_update"],
    "viewer_queue": ["viewer_queue_update"],
    "ad_countdown": ["ad_schedule_update"],
    "now_playing": ["spotify_data_update"],
    "game_panel": ["game_tracker_game"],
}

BLOCK_TYPES = (
    "ad_countdown", "archipelago_feed", "audio", "bar_race", "bingo_card", "cam_frame", "chat_avatars", "chat_box", "clip_player", "clock", "confetti", "container", "counter", "credits", "data_display", "divider", "embed",
    "emote_combo", "emote_rain", "game_panel", "gradient", "hype_cup", "image", "instant_replay", "leaderboard", "list", "live_chart", "marble_race", "marquee", "now_playing",
    "plinko", "poll", "prediction", "progress_bar", "qa_card", "qr", "shape", "shoutout_card", "slideshow", "song_queue", "splits", "stat_card", "stream_schedule", "subathon_timer",
    "text", "timer", "train_meter", "trivia", "video", "viewer_queue", "wheel",
)


def targets_for(block_type: str) -> List[Dict[str, Any]]:
    """Block targets followed by the generic ones every block has."""
    own = [copy.deepcopy(t) for t in BLOCK_TARGETS.get(block_type, [])]
    ids = {t["id"] for t in own}
    return own + [copy.deepcopy(t) for t in GENERIC_TARGETS if t["id"] not in ids]


def target_ids_for(block_type: str) -> List[str]:
    return [t["id"] for t in targets_for(block_type)]


# Every target id any block knows. A rule keeps a target its block doesn't list (an older
# rule may set the text of a shape); the editor flags it, the overlay still runs it.
ALL_TARGET_IDS = frozenset(
    [t["id"] for t in GENERIC_TARGETS] + [t["id"] for rows in BLOCK_TARGETS.values() for t in rows]
)


def find_target(target_id: str) -> Optional[Dict[str, Any]]:
    """The catalog entry for a target id from any block (generic first)."""
    for t in GENERIC_TARGETS:
        if t["id"] == target_id:
            return copy.deepcopy(t)
    for rows in BLOCK_TARGETS.values():
        for t in rows:
            if t["id"] == target_id:
                return copy.deepcopy(t)
    return None


def option_choice_ids(opt: Dict[str, Any]) -> List[Any]:
    """The values a select option accepts (its choices may be plain values or ``{id, label}``)."""
    return [c.get("id") if isinstance(c, dict) else c for c in opt.get("options") or []]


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
_ELEMENT_FIELD = _p("elementId", "Block")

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
    "hype_cup": [
        _out("full", "cup_full", "full", "The marbles reached the rim (with how often that has happened).",
             [_TEMPLATE_FIELD, _ELEMENT_FIELD, _p("count", "Cups filled so far", "number")]),
        _out("broken", "cup_broken", "broken", "A big drop broke the cup.",
             [_TEMPLATE_FIELD, _ELEMENT_FIELD, _p("count", "Cups broken so far", "number")]),
        _out("goal_reached", "cup_goal_reached", "goal reached", "Marbles stayed above the goal line.",
             [_TEMPLATE_FIELD, _ELEMENT_FIELD, _p("label", "Goal label"), _p("percent", "Goal height (%)", "number")]),
        _out("emptied", "cup_emptied", "emptied", "The cup was emptied.",
             [_TEMPLATE_FIELD, _ELEMENT_FIELD, _p("count", "Cups filled so far", "number")]),
        _out("reward_used", "cup_reward_used", "reward used", "A channel point reward in Channel point actions was redeemed.",
             [_TEMPLATE_FIELD, _ELEMENT_FIELD, _p("reward", "Reward"), _p("action", "Action"), _p("username", "Username")]),
        _out("smashed", "cup_smashed", "smashed", "A wrecking ball, hammer or lightning smashed the cup.",
             [_TEMPLATE_FIELD, _ELEMENT_FIELD, _p("style", "Style"), _p("username", "Username")]),
        _out("damaged", "cup_damaged", "damaged", "The cup took damage or was repaired (what is left of its durability).",
             [_TEMPLATE_FIELD, _ELEMENT_FIELD, _p("hp", "Hit points left", "number"), _p("max", "Hit points in all", "number"),
              _p("percent", "Durability left (%)", "number"), _p("repaired", "A repair", "boolean")]),
    ],
    "clip_player": [
        _out("started", "clip_started", "clip started", "A clip started playing.",
             [_TEMPLATE_FIELD, _ELEMENT_FIELD, _p("title", "Clip title"), _p("creator", "Clipped by"), _p("url", "Clip link")]),
        _out("finished", "clips_finished", "finished", "The last clip ended (each round, when the clips start over).",
             [_TEMPLATE_FIELD, _ELEMENT_FIELD, _p("count", "Clips in this round", "number")]),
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
                # The same number as "goal", under the name a progress bar's goal uses.
                _p("max", "Goal", "number"),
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


def id_words(name: str) -> str:
    """An id or file name read as words: "bit_counter" -> "Bit counter"."""
    text = re.sub(r"[_\-\s]+", " ", str(name or "")).strip()
    return text[:1].upper() + text[1:]


def output_default_label(element_id: str, output_label: str) -> str:
    """The name a block's output gets when nobody typed one: "Counter changed (Bit counter)"."""
    what = str(output_label or "").strip()
    what = what[:1].upper() + what[1:]
    block = id_words(element_id)
    return f"{what} ({block})" if block and what else (what or block)


def plain_output_label(label: str, element_id: str, element_type: str) -> str:
    """A generated output label saved in the older "<block id> <output>" form, in words.

    Templates saved before keep "bit_counter counter changed" in their config until the next
    save; a label someone typed is returned unchanged.
    """
    for spec in BLOCK_OUTPUTS.get(str(element_type or "").lower(), []):
        if label == f"{element_id} {spec['label']}":
            return output_default_label(element_id, spec["label"])
    return label


def plain_output_payload(payload: List[Dict[str, Any]], element_type: str, event: str) -> List[Dict[str, Any]]:
    """A generated output's fields with today's names ("Block", not the older "Block id"):
    a template saved before keeps the old names in its config until the next save."""
    names: Dict[str, str] = {}
    for spec in BLOCK_OUTPUTS.get(str(element_type or "").lower(), []):
        if spec["event"] == event:
            names = {p["key"]: p["label"] for p in spec["payload"]}
            break
    if not names:
        names = {_TEMPLATE_FIELD["key"]: _TEMPLATE_FIELD["label"], _ELEMENT_FIELD["key"]: _ELEMENT_FIELD["label"]}
    return [dict(p, label=names.get(p.get("key"), p.get("label"))) for p in payload]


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
            label = str(cfg.get("label") or "").strip() or output_default_label(eid, spec["label"])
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
ACTION_AMOUNTS = ("result", "fixed", "random_int", "random_float", "source")
ACTION_UNITS = ("", "s", "min", "h")
SOURCE_KINDS = ("event", "template_output", "value", "streamdeck", "twitch_api")
TWITCH_METHODS = ("GET", "POST", "PUT", "PATCH", "DELETE")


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
    "list": {
        "label": "Every alert adds a row",
        "value": {"text": "{username} {what_happened}"},
    },
    "subathon_timer": {
        "label": "Subs add time",
        "filters": {"alert_types": ["sub", "resub", "giftsub"]},
        "value": {"number": _ANY_SUB_QTY},
        "action": {"unit": "min"},
    },
}

# The name of the rule a block starts with (the editor adds it with the block), so its card
# says what it does instead of "Rule 1". Blocks that start without a rule have none.
STARTING_RULE_LABELS: Dict[str, str] = {
    "list": "Every alert adds a row",
    "poll": "Show the poll",
    "prediction": "Show the prediction",
    "now_playing": "Show the song playing",
    "confetti": "Confetti for winners",
    "emote_rain": "Rain emotes from chat",
    "train_meter": "Follow the hype train",
    "leaderboard": "Refresh on every alert",
    "shoutout_card": "Shout out raiders",
    "qa_card": "Show the Q&A question",
    "trivia": "Show the trivia game",
    "marble_race": "Show the marble race",
    "bar_race": "Show the bits race",
    "plinko": "Show the Plinko board",
    "instant_replay": "Play instant replays",
    "song_queue": "Show the song requests",
    "cam_frame": "Pulse on every alert",
    "viewer_queue": "Show the viewer queue",
    "ad_countdown": "Count down to ads",
    "live_chart": "Plot my heart rate",
    "archipelago_feed": "Show room messages",
    "hype_cup": "Alerts drop marbles",
    "emote_combo": "Show chat combos",
    "bingo_card": "Show the bingo board",
    "splits": "Show the run",
    "stat_card": "Show the statistic",
    "data_display": "Latest alert's name",
    "game_panel": "Show the game",
}


def default_feed(block_type: str = "", feed_id: str = "feed1") -> Dict[str, Any]:
    """A new feed in the current (v2) shape."""
    feed = _plain_default_feed(block_type, feed_id)
    feed["label"] = STARTING_RULE_LABELS.get(block_type, "")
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
    """One action, validated. Optional keys (``delay_ms``, ``text``, the random / live-value
    amount settings) are kept only when the action has them, so older feeds stay unchanged."""
    if not isinstance(raw, dict):
        return None
    valid = target_ids_for(block_type) if block_type else []
    tid = _str(raw.get("target")).strip()
    if not tid or (valid and tid not in valid and tid not in ALL_TARGET_IDS):
        tid = DEFAULT_TARGET.get(block_type, "show")
    amount = _str(raw.get("amount")).strip().lower()
    unit = _str(raw.get("unit")).strip().lower()
    out: Dict[str, Any] = {
        "target": tid,
        "options": copy.deepcopy(raw.get("options")) if isinstance(raw.get("options"), dict) else {},
        "amount": amount if amount in ACTION_AMOUNTS else "result",
        "fixed": _num(raw.get("fixed"), 1),
        "unit": unit if unit in ACTION_UNITS else "",
        "when": _str(raw.get("when")).strip(),
    }
    if "delay_ms" in raw:
        out["delay_ms"] = min(ACTION_DELAY_MAX_MS, _int(raw.get("delay_ms")))
    if "text" in raw and raw.get("text") is not None:
        out["text"] = _str(raw.get("text"))
    if out["amount"] in ("random_int", "random_float"):
        out["min"] = _num(raw.get("min"), 1)
        out["max"] = _num(raw.get("max"), 5)
        if out["amount"] == "random_float" or "decimals" in raw:
            out["decimals"] = max(0, min(10, _int(raw.get("decimals"), 0)))
    elif out["amount"] == "source":
        out["source"] = _str(raw.get("source")).strip()
        out["source_id"] = _str(raw.get("source_id")).strip()
        out["fallback"] = _num(raw.get("fallback"), 1)
        # Which value of that kind (a Database path and key, a Twitch API rule and path, an
        # alert type or tier), like the Source step's live value; kept only when set.
        for key in _ACTION_LIVE_DETAIL_KEYS:
            value = _str(raw.get(key)).strip()
            if value and not (key in ("alert_type_filter", "tier_filter") and value.lower() == "any"):
                out[key] = value
    return out


_ACTION_LIVE_DETAIL_KEYS = ("runtime_path", "runtime_key", "twitch_binding", "twitch_path",
                            "alert_type_filter", "tier_filter", "top_period")


# "Every few minutes" (``source.timer``): the overlay's own clock makes the event.
TIMER_EVENT = "timer_tick"
TIMER_MINUTES = 15
TIMER_MAX_MINUTES = 1440


def normalize_timer(raw: Any) -> Dict[str, Any]:
    """``minutes`` between two runs (0.1 to a day), up to ``spread`` minutes earlier or later, ``only_live``."""
    src = raw if isinstance(raw, dict) else {}
    minutes = min(TIMER_MAX_MINUTES, _num(src.get("minutes"), TIMER_MINUTES))
    minutes = TIMER_MINUTES if minutes <= 0 else max(0.1, minutes)
    return {"minutes": minutes, "spread": min(minutes / 2, _num(src.get("spread"), 0, minimum=0)),
            "only_live": bool(src.get("only_live"))}


def _normalize_twitch_api(raw: Any) -> Dict[str, str]:
    src = raw if isinstance(raw, dict) else {}
    method = _str(src.get("method") or "GET").strip().upper()
    return {
        "endpoint": _str(src.get("endpoint")).strip(),
        "method": method if method in TWITCH_METHODS else "GET",
        "params_json": _str(src.get("params_json")),
        "body_json": _str(src.get("body_json")),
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
    if kind not in SOURCE_KINDS:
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

    source_out: Dict[str, Any] = {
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
    }
    # "Use the last one when the overlay loads"; only kept when it is on, so older rules stay the same.
    if kind == "event" and source_in.get("fill_last") is True:
        source_out["fill_last"] = True
    # Stream Deck key / Twitch API sources (kept whenever present, so switching tabs in the
    # editor doesn't lose them).
    if "streamdeck_action" in source_in or kind == "streamdeck":
        source_out["streamdeck_action"] = _str(source_in.get("streamdeck_action")).strip()
    if "twitch_api" in source_in or kind == "twitch_api":
        source_out["twitch_api"] = _normalize_twitch_api(source_in.get("twitch_api"))
    if "timer" in source_in or (kind == "event" and TIMER_EVENT in events):
        source_out["timer"] = normalize_timer(source_in.get("timer"))

    return {
        "id": feed_id,
        "v": FEED_VERSION,
        "enabled": bool(src.get("enabled", True)),
        "label": _str(src.get("label")).strip(),
        "source": source_out,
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


def _named_legacy_feed(feed: Dict[str, Any], block_type: str, starting: bool = False) -> Dict[str, Any]:
    """Give a rule built from pre-unification wiring a readable name: the block's starting-rule
    name when it does what that rule does ("Every alert adds a row"), else one from when it runs
    and what it does ("On follow: add a row"), like migrated old rules get."""
    label = STARTING_RULE_LABELS.get(block_type, "") if starting else ""
    feed["label"] = label or rule_auto_label(feed, block_type)
    return feed


def migrate_legacy_feeds(element: Dict[str, Any]) -> List[Dict[str, Any]]:
    """
    Build ``data_feed`` rows from the pre-unification per-widget wiring.

    Each row gets a readable name (see :func:`_named_legacy_feed`). Returns an empty list
    when the element has nothing legacy to convert.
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
        every_alert = source not in ("giveaway", "payload") and feed["filters"]["alert_type"] == "any"
        return [_named_legacy_feed(normalize_feed(feed, "list"), "list", starting=every_alert)]

    if etype == "wheel":
        if _str(props.get("source") or "static") != "giveaway":
            return []
        feed = _legacy_feed("wheel")
        feed["source"]["events"] = ["giveaway_winner"]
        feed["target"] = {
            "id": "wheel_spin",
            "options": {"segments_field": "pool_entries", "land_field": "winners"},
        }
        return [_named_legacy_feed(normalize_feed(feed, "wheel"), "wheel")]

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
        return [_named_legacy_feed(normalize_feed(feed, "stat_card"), "stat_card", starting=True)]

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
        return [_named_legacy_feed(normalize_feed(feed, etype), etype)]

    if etype in ("poll", "prediction", "now_playing"):
        return [_named_legacy_feed(normalize_feed(_legacy_feed(etype), etype), etype, starting=True)]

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
    return _named_legacy_feed(normalize_feed(feed, "counter", index), "counter")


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
        feeds.append(_named_legacy_feed(normalize_feed(feed, block, len(feeds)), block))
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
# One rules system: the Behavior tab's old rules (``bindings``) become feeds
# ---------------------------------------------------------------------------

# Saved models carry this once their rules are feeds ("rules_version": 2). A model without it
# predates the merge: there, only old rules (bindings) made an element start hidden.
RULES_VERSION_KEY = "rules_version"
RULES_VERSION = 2

_ALERT_EVENT_FOR_SYSTEM = {"queue": "next_alert", "instant": "instant_alert"}
_SHOW_TARGETS = frozenset({"show", "show_for"})
# Text that renders to nothing: an old "Set the text" rule with no text and no event field.
BLANK_TEXT = "{nothing}"


def _token(value: Any) -> str:
    raw = str(value) if value is not None else "el"
    return re.sub(r"[^a-zA-Z0-9_]", "_", raw) or "el"


def twitch_request_id(element_id: Any, feed_id: Any) -> str:
    """The ``requestId`` a Twitch API rule sends and listens for (stable: the rule's id)."""
    return f"spore_tw_{_token(element_id)}_{_token(feed_id)}"


def _legacy_twitch_request_id(element_id: Any, index: int) -> str:
    """The id an old Twitch API rule used: its place in the list."""
    return f"spore_tw_{_token(element_id)}_{int(index)}"


def feed_shows_element(feed: Any) -> bool:
    """True for an enabled feed with a Show or Show for action (it reveals its block)."""
    if not isinstance(feed, dict) or feed.get("enabled") is False:
        return False
    return any(t in _SHOW_TARGETS for t in feed_target_ids(feed))


def binding_shows_element(binding: Any) -> bool:
    """True for an enabled old rule whose first step or a later step shows its element."""
    if not isinstance(binding, dict) or binding.get("enabled") is False:
        return False
    if binding.get("action") in _SHOW_TARGETS:
        return True
    return any(isinstance(row, dict) and row.get("action") in _SHOW_TARGETS for row in binding.get("chain") or [])


def element_auto_hidden(element: Dict[str, Any], *, feeds: bool = True) -> bool:
    """What "Auto" visibility means for this element: hidden until a rule shows it."""
    if not isinstance(element, dict):
        return False
    if any(binding_shows_element(b) for b in element.get("bindings") or []):
        return True
    return feeds and any(feed_shows_element(f) for f in element.get("data_feed") or [])


def _filter_text(value: Any) -> str:
    """A rule's typed filter value as the text a check compares (numbers and true/false too)."""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return _fmt_num(value)
    if isinstance(value, (dict, list)):
        return json.dumps(value)
    return str(value)


def _coerce_twitch_cell(raw: Any) -> Any:
    """A Twitch response filter cell as the old rules read it: JSON when it parses."""
    if raw is None:
        return None
    if not isinstance(raw, str):
        return raw
    text = raw.strip()
    if text == "":
        return None
    try:
        return json.loads(text)
    except (ValueError, TypeError):
        return text


def _binding_filters(binding: Dict[str, Any], event: str, kind: str) -> Dict[str, Any]:
    """An old rule's "Only if…" filters (exact matches) as a feed's checks."""
    filters = _default_filters()
    if kind == "streamdeck":
        return filters  # Stream Deck rules never used filters
    if kind == "twitch_api":
        for row in binding.get("twitch_filters") or []:
            if not isinstance(row, dict):
                continue
            key = _str(row.get("key")).strip()
            value = _coerce_twitch_cell(row.get("value"))
            # A blank value matched anything (it was dropped when compiling): keep it dropped.
            if not key or key == "requestId" or value is None:
                continue
            filters["rules"].append({"field": key, "op": "eq", "value": _filter_text(value)})
        return filters
    raw = binding.get("filter") if isinstance(binding.get("filter"), dict) else {}
    kinds = {k["id"] for k in ALERT_KINDS}
    for key, value in raw.items():
        if value in ("", None):
            continue  # blank filters were dropped when compiling
        key = str(key)
        if event in _ALERT_EVENT_FOR_SYSTEM.values():
            if key == "alert_type" and str(value).strip().lower() in kinds:
                filters["alert_types"] = [str(value).strip().lower()]
                filters["alert_type"] = filters["alert_types"][0]
                continue
            if key == "tier" and not isinstance(value, (dict, list, bool)):
                filters["tier"] = _filter_text(value)
                continue
        filters["rules"].append({"field": key, "op": "eq", "value": _filter_text(value)})
    return filters


def _num_arg(args: Dict[str, Any], key: str, default: float) -> float:
    """``float(args.get(key, default))`` the way the old rule compiler read it."""
    try:
        return float(args.get(key, default))
    except (TypeError, ValueError):
        return default


def _rule_step_to_action(action: str, args: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """One old rule step as a feed action (no delay), or None when it never did anything."""
    args = args if isinstance(args, dict) else {}
    out: Dict[str, Any] = {"target": action, "options": {}, "amount": "result", "fixed": 1, "unit": "", "when": ""}
    if action in ("show", "hide", "toggle", "timer_start", "timer_pause", "timer_reset", "list_clear",
                  "confetti_burst"):
        return out
    if action == "show_for":
        seconds = _num_arg(args, "seconds", 5.0)
        if seconds != seconds or seconds in (float("inf"), float("-inf")):
            seconds = 5.0
        out["options"]["seconds"] = max(0.0, seconds)
        for key in ("anim_in", "anim_out"):
            value = _str(args.get(key)).strip()
            if value:
                out["options"][key] = value
        return out
    if action in ("set_text", "set_image", "set_visual_src"):
        field = _str(args.get("from_payload")).strip()
        literal = _str(args.get("literal"))
        out["target"] = "set_text" if action == "set_text" else "set_src"
        out["text"] = ("{" + field + "}") if field else (literal if literal != "" else BLANK_TEXT)
        return out
    if action == "play_audio":
        out["target"] = "play_media"
        for key in ("volume", "fade_in_ms"):
            if args.get(key) not in (None, ""):
                out["options"][key] = args.get(key)
        return out
    if action in ("randomize_position", "set_transform", "transform_jitter"):
        keys = {
            "randomize_position": ("x_min", "x_max", "y_min", "y_max"),
            "set_transform": ("translate_x", "translate_y", "rotate_deg", "scale"),
            "transform_jitter": ("rotate_range", "translate_range", "scale_min", "scale_max"),
        }[action]
        for key in keys:
            if args.get(key) not in (None, ""):
                out["options"][key] = args.get(key)
        if action == "transform_jitter":
            # Old rules treated an unset range as 0 and jumped once, staying there; feeds default
            # to a visible wiggle that settles back.
            for key in ("rotate_range", "translate_range", "duration_ms"):
                out["options"].setdefault(key, 0)
        return out
    if action == "flash_class":
        # The old default was a shake; feeds default to a pop, so write it down.
        from .behavior_blocks import FLASH_CLASS_DEFAULT, FLASH_CLASS_DEFAULT_MS

        out["options"]["class_name"] = _str(args.get("class_name")).strip() or FLASH_CLASS_DEFAULT
        ms = args.get("duration_ms")
        out["options"]["duration_ms"] = max(0, min(60000, int(_num(ms, FLASH_CLASS_DEFAULT_MS)))) \
            if ms not in (None, "") else FLASH_CLASS_DEFAULT_MS
        return out
    if action == "counter_adjust":
        out["options"]["counter_id"] = _str(args.get("counter_id")).strip()
        out["options"]["operation"] = _str(args.get("operation") or "increment")
        kind = _str(args.get("delta_kind") or "fixed")
        if kind in ("random_int", "random_float"):
            out["amount"] = kind
            out["min"] = _num_arg(args, "delta_min", 1.0)
            out["max"] = _num_arg(args, "delta_max", 5.0)
            if kind == "random_float":
                try:
                    out["decimals"] = int(args.get("delta_decimals", 0))
                except (TypeError, ValueError):
                    out["decimals"] = 0
        elif kind == "data_source":
            source = _str(args.get("delta_source")).strip()
            out["amount"] = "source"
            out["source"] = source
            detail = _str(args.get("delta_source_id")).strip()
            out["source_id"] = detail if source in ("counter", "stats") else ""
            out["fallback"] = _num_arg(args, "delta_value", 1.0)
        else:
            out["amount"] = "fixed"
            out["fixed"] = _num_arg(args, "delta_value", 1.0) if kind == "fixed" else 1.0
        return out
    if action == "list_add":
        out["options"] = {"row_from": "list", "fallback": _str(args.get("text"))}
        return out
    if action == "wheel_spin":
        # The old rule landed on the event's own "label" when it had one.
        out["options"] = {"segments_field": "", "land_field": "label"}
        return out
    return None  # an unknown step compiled to a comment


def _binding_actions(binding: Dict[str, Any]) -> List[Dict[str, Any]]:
    """The rule's first step and its later steps, each waiting ``delay_ms`` after the previous
    one starts. A step that never did anything is dropped and its wait carried to the next."""
    steps: List[Tuple[str, Dict[str, Any], float]] = []
    primary = binding.get("action")
    if isinstance(primary, str) and primary:
        steps.append((primary, binding.get("args") if isinstance(binding.get("args"), dict) else {}, 0.0))
    else:
        return []
    for row in binding.get("chain") or []:
        if not isinstance(row, dict):
            continue
        act = row.get("action")
        if not act or not isinstance(act, str):
            continue
        delay = _num(row.get("delay_ms"), 0.0)
        steps.append((act, row.get("args") if isinstance(row.get("args"), dict) else {}, max(0.0, delay)))
    actions: List[Dict[str, Any]] = []
    carry = 0.0
    for index, (act, args, delay) in enumerate(steps):
        action = _rule_step_to_action(act, args)
        wait = carry + (delay if index else 0.0)
        if action is None:
            carry = wait
            continue
        carry = 0.0
        if index:
            action["delay_ms"] = min(ACTION_DELAY_MAX_MS, int(round(wait)))
        elif wait:
            action["delay_ms"] = min(ACTION_DELAY_MAX_MS, int(round(wait)))
        actions.append(action)
    return actions


def _streamdeck_actions(model: Dict[str, Any]) -> Dict[str, Any]:
    sdo = model.get("streamdeck_options") if isinstance(model.get("streamdeck_options"), dict) else {}
    acts = sdo.get("actions")
    return acts if isinstance(acts, dict) else {}


def streamdeck_key_event(model: Dict[str, Any], action_id: Any) -> str:
    """The socket event a template's Stream Deck key sends (its own ``event``, else
    ``<template>_<key id>``), or "" when there is no such key."""
    from .template_codegen import _slugify_id

    aid = _str(action_id).strip()
    if not aid:
        return ""
    acts = _streamdeck_actions(model)
    spec = acts.get(aid)
    if not isinstance(spec, dict):
        spec = next((s for k, s in acts.items() if _slugify_id(str(k)) == _slugify_id(aid)), None)
    if not isinstance(spec, dict):
        return ""
    template = _str(model.get("template_name")).strip()
    return _str(spec.get("event")).strip() or (f"{template}_{_slugify_id(aid)}" if template else "")


def _binding_source(binding: Dict[str, Any], model: Dict[str, Any]) -> Dict[str, Any]:
    event = _str(binding.get("event")).strip()
    sd_id = _str(binding.get("streamdeck_action")).strip()
    has_key = bool(sd_id) and sd_id in _streamdeck_actions(model)
    if binding.get("trigger") == "streamdeck" or has_key:
        if has_key or not event:
            return {"kind": "streamdeck", "events": [], "streamdeck_action": sd_id}
        # The key is gone, but the rule kept listening to the event it copied.
        return {"kind": "event", "events": [event]}
    if event == "twitch-api-response":
        api = _normalize_twitch_api(binding.get("twitch_api"))
        return {"kind": "twitch_api", "events": [], "twitch_api": api}
    return {"kind": "event", "events": [event] if event else []}


def binding_to_feed(binding: Dict[str, Any], feed_id: str, model: Dict[str, Any],
                    element: Dict[str, Any]) -> Dict[str, Any]:
    """One old rule (binding) as a v2 feed that does the same thing on stream."""
    etype = str(element.get("type") or "").lower()
    source = _binding_source(binding, model)
    event = (source.get("events") or [""])[0] if source["kind"] == "event" else ""
    enabled = binding.get("enabled") is not False
    system = "instant" if str(model.get("alert_system") or "queue") == "instant" else "queue"
    other = _ALERT_EVENT_FOR_SYSTEM["queue" if system == "instant" else "instant"]
    if source["kind"] == "event" and event == other:
        # The overlay never handed this alert to its rules, so the rule never ran: keep it off.
        enabled = False
    feed = _plain_default_feed(etype, feed_id)
    feed["source"].update(source)
    feed["filters"] = _binding_filters(binding, event, source["kind"])
    feed["actions"] = _binding_actions(binding)
    feed["enabled"] = enabled
    feed = normalize_feed(feed, etype)
    feed["label"] = rule_auto_label(feed, etype)
    return feed


def _event_words(event: str) -> str:
    from . import event_registry

    for row in event_registry.get_event_registry().get("events", []):
        if row.get("event") == event:
            return str(row.get("label") or event)
    return event.replace("_", " ").replace("-", " ")


def _lower_first(text: str) -> str:
    """"Show this block" -> "show this block"; "QR text" stays."""
    return text[:1].lower() + text[1:] if text[1:2] and not text[1:2].isupper() else text


_RULE_NAME_ARTICLES = re.compile(r"\b(?:this|the|an?)\s+(?!few\b)", re.IGNORECASE)


def _short_action_words(label: str) -> str:
    """An action's name, shortened for a rule name: "Replace this text" -> "replace text"
    ("a few" stays: "show for a few seconds")."""
    return _lower_first(_RULE_NAME_ARTICLES.sub("", label).strip() or label)


def rule_auto_label(feed: Dict[str, Any], block_type: str = "") -> str:
    """A short name for a rule nobody named, from when it runs and what it does: "On follow:
    show for a few seconds, play animation", "Stream Deck key: toggle visibility".
    Migrated old rules get one; the editor's ruleAutoLabel gives the same."""
    feed = feed if isinstance(feed, dict) else {}
    actions = [a for a in feed.get("actions") or [] if isinstance(a, dict)]
    own = {t["id"]: t for t in targets_for(block_type)} if block_type else {}
    words: List[str] = []
    for action in actions:
        tid = str(action.get("target") or "")
        target = own.get(tid) or find_target(tid)
        words.append(_short_action_words(str(target["label"]) if target else tid.replace("_", " ")))
    if not words:
        return ""
    what = ", ".join(words) if len(words) <= 2 else f"{words[0]} + {len(words) - 1} more"
    src = feed.get("source") if isinstance(feed.get("source"), dict) else {}
    kind = src.get("kind") or "event"
    if kind == "streamdeck":
        when = "Stream Deck key"
    elif kind == "twitch_api":
        when = "Twitch API"
    elif kind == "value":
        when = "Live value"
    elif kind == "template_output":
        when = "Another template"
    else:
        events = [str(e) for e in src.get("events") or [] if e]
        filters = feed.get("filters") if isinstance(feed.get("filters"), dict) else {}
        if events and all(e in _ALERT_DEFAULT_EVENTS for e in events):
            names = {k["id"]: k["label"].lower() for k in ALERT_KINDS}
            kinds = [str(k).lower() for k in filters.get("alert_types") or [] if k]
            if not kinds and str(filters.get("alert_type") or "any").lower() != "any":
                kinds = [str(filters["alert_type"]).lower()]
            when = ("On " + " or ".join(names.get(k, k) for k in kinds)) if kinds else "On every alert"
        elif events:
            when = "On " + _lower_first(_event_words(events[0])) + (" and more" if len(events) > 1 else "")
        else:
            return what[:1].upper() + what[1:]
    return f"{when}: {what}"


def _rewrite_twitch_refs(node: Any, mapping: Dict[str, str]) -> bool:
    """Point Data display "twitch" sources at the rules' new request ids."""
    changed = False
    if isinstance(node, dict):
        for key, value in list(node.items()):
            if key == "twitch_binding" and isinstance(value, str) and value in mapping:
                node[key] = mapping[value]
                changed = True
            elif isinstance(value, str) and value.startswith("twitch."):
                for old, new in mapping.items():
                    if value.startswith("twitch." + old + "."):
                        node[key] = "twitch." + new + value[len("twitch." + old):]
                        changed = True
                        break
            elif isinstance(value, (dict, list)):
                changed = _rewrite_twitch_refs(value, mapping) or changed
    elif isinstance(node, list):
        for item in node:
            changed = _rewrite_twitch_refs(item, mapping) or changed
    return changed


def migrate_bindings_to_feeds(model: Dict[str, Any]) -> bool:
    """
    Turn every element's old rules (``bindings``) into feeds and clear the list.

    Each rule keeps what it did on stream: its trigger (event, Stream Deck key or Twitch API
    request), filters, steps and their waits. Migrated rules come first in ``data_feed``, so
    they still run before the element's feeds. Data display "twitch" sources follow the new
    request ids.

    Visibility: "Auto" used to mean "hidden when an old rule shows it"; it now means "hidden
    when a rule (feed) shows it". A model without ``rules_version`` predates that, so feeds it
    already had never hid their element: where the answer changes for an element whose
    visibility is Auto, the old answer is written down. Returns True when anything changed.
    """
    if not isinstance(model, dict) or model.get("legacy"):
        return False
    old_world = model.get(RULES_VERSION_KEY) != RULES_VERSION
    changed = False
    twitch_ids: Dict[str, str] = {}
    for el in model.get("elements") or []:
        if not isinstance(el, dict):
            continue
        bindings = el.get("bindings")
        has_rules = isinstance(bindings, list) and any(isinstance(b, dict) for b in bindings)
        before = element_auto_hidden(el, feeds=not old_world)
        if has_rules:
            feeds = [f for f in (el.get("data_feed") or []) if isinstance(f, dict)]
            used = {str(f.get("id") or "") for f in feeds}
            migrated: List[Dict[str, Any]] = []
            for index, binding in enumerate(bindings):
                if not isinstance(binding, dict):
                    continue
                base = f"rule{index + 1}"
                fid, n = base, 1
                while fid in used:
                    n += 1
                    fid = f"{base}_{n}"
                used.add(fid)
                feed = binding_to_feed(binding, fid, model, el)
                if feed["source"]["kind"] == "twitch_api":
                    twitch_ids[_legacy_twitch_request_id(el.get("id"), index)] = twitch_request_id(el.get("id"), fid)
                migrated.append(feed)
            el["data_feed"] = migrated + feeds
            changed = True
        if isinstance(bindings, list) and bindings:
            el["bindings"] = []
            changed = True
        if el.get("start_hidden") is None and (has_rules or old_world):
            after = element_auto_hidden(el)
            if after != before:
                el["start_hidden"] = before
                changed = True
    if twitch_ids and _rewrite_twitch_refs(model.get("elements") or [], twitch_ids):
        changed = True
    if model.get(RULES_VERSION_KEY) != RULES_VERSION:
        model[RULES_VERSION_KEY] = RULES_VERSION
        changed = True
    return changed


def migrate_alert_feeds(model: Dict[str, Any], alert_system: str) -> int:
    """
    "When an alert is already playing" changed: point rules at the alert this overlay now gets.

    A feed that listens only to the other alert event (``next_alert`` / ``instant_alert``)
    moves to this one, keeping its filters. Feeds that list both stay as they are. Returns the
    number of feeds moved.
    """
    if not isinstance(model, dict) or model.get("legacy"):
        return 0
    system = "instant" if str(alert_system or "") == "instant" else "queue"
    want = _ALERT_EVENT_FOR_SYSTEM[system]
    other = _ALERT_EVENT_FOR_SYSTEM["queue" if system == "instant" else "instant"]
    moved = 0
    for el in model.get("elements") or []:
        if not isinstance(el, dict):
            continue
        for feed in el.get("data_feed") or []:
            src = feed.get("source") if isinstance(feed, dict) else None
            if not isinstance(src, dict) or (src.get("kind") or "event") != "event":
                continue
            events = src.get("events")
            if not isinstance(events, list) or other not in events or want in events:
                continue
            src["events"] = [want if e == other else e for e in events]
            moved += 1
        for binding in el.get("bindings") or []:
            if isinstance(binding, dict) and binding.get("event") == other and binding.get("trigger") != "streamdeck":
                binding["event"] = want
                moved += 1
    return moved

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
    {"id": "stream_obs", "label": "Your stream, OBS & timer", "color": "#f59e0b",
     "events": ["stream_started", "stream_ended", "stream_platform_change", "timer_tick", "obs_scene_changed",
                "obs_recording_started", "obs_recording_stopped", "obs_mute_changed"]},
    {"id": "chat", "label": "Chat", "color": "#22c55e",
     "events": ["new-message", "chat_combo", "chat_add_message", "message_moderation", "chat_display_banner"]},
    {"id": "music", "label": "Spotify & songs", "color": "#1db954", "events": ["spotify_data_update", "song_requests_update"]},
    {"id": "heart", "label": "Heart rate", "color": "#f43f5e", "events": ["heart_rate_update"]},
    {"id": "archipelago", "label": "Archipelago", "color": "#c084fc", "events": ["archipelago_message"]},
    {"id": "community", "label": "Chatbot games & Q&A", "color": "#eab308",
     "events": ["minigame_update", "bingo_update", "qa_update", "viewer_queue_update", "giveaway_start", "giveaway_entry",
                "giveaway_stop", "giveaway_clear", "giveaway_sync", "giveaway_winner"]},
    {"id": "games", "label": "Games tracker & Steam", "color": "#f97316",
     "events": ["game_tracker_event", "game_tracker_game", "game_tracker_games", "game_tracker_update",
                "steam_data_update", "steam_achievement_unlocked", "livesplit_update", "livesplit_event"]},
    {"id": "stream", "label": "Stream & alerts system", "color": "#94a3b8",
     "events": ["instant_replay", "alerts_paused", "alerts_resumed", "pause_status_update", "refresh-alerts"]},
]
# Plumbing events that are never a useful feed source.
HIDDEN_SOURCE_EVENTS = frozenset({"twitch-api-response", "dock_notify"})


def _recipe(rid: str, label: str, events: List[str], *, alert_types: Optional[List[str]] = None,
            number: str = "", text: str = "", target: str = "", amount: str = "result", fixed: float = 1,
            unit: str = "", rules: Optional[List[Dict[str, Any]]] = None, description: str = "",
            options: Optional[Dict[str, Any]] = None, fill_last: bool = False) -> Dict[str, Any]:
    """A ready-made rule. ``description``: the line under its name in the editor. ``fill_last``: it
    also runs for the last stored alert when the overlay loads."""
    action: Dict[str, Any] = {"target": target, "amount": amount, "fixed": fixed, "unit": unit}
    if options:
        action["options"] = dict(options)
    return {
        "id": rid,
        "label": label,
        "description": description,
        "feed": {
            "label": label,
            "source": {"kind": "event", "events": list(events), **({"fill_last": True} if fill_last else {})},
            "filters": {"alert_types": list(alert_types or []), "rules": list(rules or [])},
            "value": {"number": number, "text": text},
            "actions": [action],
        },
    }


_ALERTS = list(_ALERT_DEFAULT_EVENTS)

# Bits in a cheer: Twitch sends amt_cheered, other platforms the amount.
_BITS = "max({amt_cheered}, {amount})"


def _live_recipe(rid: str, label: str, source: str, actions: List[Dict[str, Any]], *, text: str = "",
                 description: str = "") -> Dict[str, Any]:
    """A ready-made rule that follows a live value which updates itself."""
    return {
        "id": rid, "label": label, "description": description,
        "feed": {
            "label": label,
            "source": {"kind": "value", "events": [], "value": {"kind": "data_source", "source": source},
                       "refresh_ms": 0, "refresh_on": []},
            "filters": {"alert_types": [], "rules": []}, "value": {"number": "", "text": text}, "actions": actions,
        },
    }


def _follower_goal(target: str, text: str = "", description: str = "") -> Dict[str, Any]:
    return _live_recipe("goal_followers", "Follower goal from the real total", "channel.followers", [{"target": target}],
                        text=text, description=description or "Shows your real follower total, also after a reload.")


_WHILE = [{"target": "show", "when": "{value}"}, {"target": "hide", "when": "not {value}"}]


def _moment_recipes() -> List[Dict[str, Any]]:
    """Showing a block at the right moment: for every block that can be seen."""
    timer = _recipe("show_timer", "Show every 15 minutes", [TIMER_EVENT], target="show_for", options={"seconds": 10},
                    description="Shows this for 10 seconds, every 15 minutes while you are live.")
    timer["feed"]["source"]["timer"] = {"minutes": TIMER_MINUTES, "spread": 0, "only_live": True}
    return [
        _live_recipe("show_while_live", "Show only while live", "channel.is_live", copy.deepcopy(_WHILE),
                     description="Shows this while you stream and hides it while you are offline."),
        _live_recipe("show_in_scene", "Show in one OBS scene", "obs.in_scene", copy.deepcopy(_WHILE),
                     description="Shows this while the OBS scene you pick is on screen."),
        timer,
    ]


def _latest_recipes(target: str) -> List[Dict[str, Any]]:
    """"Latest follower / sub / cheer / raid" for blocks that show one line of text."""
    return [
        _recipe("last_follower", "Latest follower", _ALERTS, alert_types=["follow"], text="{username}", target=target,
                fill_last=True, description="Shows the name of your latest follower."),
        _recipe("last_sub", "Latest sub", _ALERTS, alert_types=["sub", "resub", "giftsub"], text="{username}",
                target=target, fill_last=True, description="Shows the name of your latest subscriber (or who gifted subs)."),
        _recipe("last_cheer", "Latest cheer", _ALERTS, alert_types=["bit"], number=_BITS,
                text="{username} cheered {value|number}", target=target,
                fill_last=True, description="Shows who cheered last and how many bits."),
        _recipe("last_raid", "Latest raid", _ALERTS, alert_types=["raid"], text="{username}", target=target,
                fill_last=True, description="Shows the name of the last channel that raided you."),
    ]


FEED_RECIPES: Dict[str, List[Dict[str, Any]]] = {
    "subathon_timer": [
        _recipe("gift_time", "Gift subs add time", _ALERTS, alert_types=["giftsub"], number="{gift_qty} * 60",
                target="subathon_add", unit="s", description="Adds a minute for each gifted sub."),
        _recipe("bits_time", "Bits add time", _ALERTS, alert_types=["bit"], number="floor(" + _BITS + " / 100) * 30",
                target="subathon_add", unit="s", description="Adds 30 seconds for every 100 bits."),
        _recipe("any_sub_time", "Any sub adds a minute (gifts count each)", _ALERTS,
                alert_types=["sub", "resub", "giftsub"], number=_ANY_SUB_QTY, target="subathon_add", unit="min",
                description="Adds a minute for every sub, resub or gifted sub."),
        _recipe("sub_time", "New subs add time", _ALERTS, alert_types=["sub", "resub"],
                number="pick({tier}, 1:300, 2:600, 3:1500, else:300)", target="subathon_add", unit="s",
                description="Adds 5, 10 or 25 minutes for a new sub, by tier."),
        _recipe("tip_time", "Tips add time", _ALERTS, alert_types=["donation"], number="{amount} * 60",
                target="subathon_add", unit="s",
                description="Adds a minute for each whole amount tipped (1 dollar, 1 euro and so on)."),
        _recipe("subathon_stream", "Start when the stream starts", ["stream_started"], target="subathon_start",
                description="Starts the countdown when you go live."),
    ],
    "counter": [
        _recipe("count_follows", "Count follows", _ALERTS, alert_types=["follow"], target="counter_increment",
                amount="fixed", fixed=1, description="Adds 1 to this counter when someone follows."),
        _recipe("count_subs", "Count subs (gifts count each)", _ALERTS, alert_types=["sub", "resub", "giftsub"],
                number="if({alert_type} = \"giftsub\", {gift_qty}, 1)", target="counter_increment",
                description="Adds 1 for every sub, resub or gifted sub."),
        _recipe("count_bits", "Add up bits", _ALERTS, alert_types=["bit"], number=_BITS,
                target="counter_increment", description="Adds up the bits people cheer."),
        _recipe("count_tips", "Add up tips", _ALERTS, alert_types=["donation"], number="{amount}",
                target="counter_increment", description="Adds up the amounts people tip."),
        _recipe("count_new_stream", "Start over each stream", ["stream_started"], target="counter_reset",
                description="Puts this counter back to its start when you go live."),
    ],
    "progress_bar": [
        _recipe("goal_twitch", "Follow a Twitch goal", ["twitch_goal_progress", "twitch_goal_sync"],
                number="{current_amount}", target="set_value", description="Follows your Twitch goal's progress."),
        _follower_goal("set_value", description="Fills the bar with your real follower total. Set the goal as the bar's maximum."),
    ],
    "stat_card": [_follower_goal("set_value")],
    "timer": [
        _recipe("timer_stream", "Start when the stream starts", ["stream_started"], target="timer_start",
                description="Starts this timer when you go live."),
    ],
    "list": [
        _recipe("recent_followers", "Recent followers", _ALERTS, alert_types=["follow"], text="{username}",
                target="list_add", description="Adds a row with the name of everyone who follows."),
        _recipe("recent_cheers", "Recent cheers", _ALERTS, alert_types=["bit"], text="{username} • {value|number}",
                target="list_add", description="Adds a row with who cheered and how many bits."),
        _recipe("recent_chat", "Recent chat", ["new-message"], text="{username}: {message|truncate:60}", target="list_add",
                description="Adds a row for each chat message."),
    ],
    "slideshow": [
        _recipe("slide_raid", "First slide on a raid", _ALERTS, alert_types=["raid"], target="slide_show", options={"slide": 1},
                description="Shows slide 1 when a channel raids you, for example with what new viewers should know."),
        _recipe("slide_follow", "Next slide on a follow", _ALERTS, alert_types=["follow"], target="slide_next",
                description="Goes to the next slide when someone follows."),
    ],
    "chat_box": [
        _recipe("chat_follows", "Follows in the chat", _ALERTS, alert_types=["follow"], text="{username} followed",
                target="chat_line", description="Writes a line when someone follows."),
        _recipe("chat_subs", "Subs in the chat", _ALERTS, alert_types=["sub", "resub"], text="{username} subscribed",
                target="chat_line", description="Writes a line for every sub and resub."),
        _recipe("chat_gifts", "Gifted subs in the chat", _ALERTS, alert_types=["giftsub"],
                text="{username} gifted {gift_qty|plural:sub,subs}", target="chat_line",
                description="Writes a line when someone gifts subs."),
        _recipe("chat_cheers", "Cheers in the chat", _ALERTS, alert_types=["bit"], number=_BITS,
                text="{username} cheered {value|number} bits", target="chat_line", description="Writes a line when someone cheers."),
        _recipe("chat_raids", "Raids in the chat", _ALERTS, alert_types=["raid"],
                text="{username} is raiding with {raider_count|plural:viewer,viewers}", target="chat_line",
                description="Writes a line when a channel raids you."),
    ],
    "text": _latest_recipes("set_text") + [
        _recipe("giveaway_name", "Giveaway winner's name", ["giveaway_winner"], text="{winners}", target="set_text",
                description="Shows who won when a giveaway winner is drawn."),
    ],
    "wheel": [
        _recipe("giveaway_spin", "Spin for the giveaway winner", ["giveaway_winner"], target="wheel_spin",
                options={"segments_field": "pool_entries", "land_field": "winners"},
                description="Fills the wheel with everyone who entered and lands on the winner."),
    ],
    "data_display": _latest_recipes("set_text") + [
        _follower_goal("set_text", "{value|number} / 1,000 followers",
                       "Shows your real follower total next to a goal. Change the goal on the Value step."),
    ],
    "train_meter": [
        _recipe("sub_train", "Sub train", _ALERTS, alert_types=["sub", "resub", "giftsub"],
                number="if({alert_type} = \"giftsub\", {gift_qty}, 1)", target="train_add",
                description="Every sub (gifts count each) adds to the train."),
        _recipe("follow_train", "Follow train", _ALERTS, alert_types=["follow"], target="train_add", amount="fixed",
                fixed=1, description="Every follow adds to the train."),
    ],
    "confetti": [
        _recipe("raid_confetti", "Confetti on raids", _ALERTS, alert_types=["raid"], target="confetti_burst",
                description="Bursts confetti when someone raids."),
        _recipe("winner_confetti", "Confetti for giveaway winners", ["giveaway_winner"], target="confetti_burst",
                description="Bursts confetti when a giveaway winner is drawn."),
    ],
    "live_chart": [
        _recipe("heart_chart", "Plot my heart rate", ["heart_rate_update"], number="{bpm}", target="chart_add",
                description="Plots your heart rate as it comes in."),
    ],
}


FEED_RECIPES["image"] = [
    _recipe("viewer_picture", "Picture of whoever triggered the alert", _ALERTS, text="{images.avatar}", target="set_src",
            description="Shows the viewer's profile picture. Without one, this block's own picture shows."),
    _recipe("cheermote_picture", "Cheermote of a cheer", _ALERTS, alert_types=["bit"], text="{images.cheermote_moving}",
            target="set_src", description="Shows the moving cheermote for the number of bits."),
]
for _type in BLOCK_TYPES:
    if _type not in ("audio", "confetti"):  # nothing that stays on screen
        FEED_RECIPES.setdefault(_type, []).extend(_moment_recipes())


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
        out.append({"id": recipe["id"], "label": recipe["label"], "description": recipe.get("description", ""),
                    "feed": normalize_feed(feed, block_type)})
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


# Block types whose name doesn't read well from the id ("bar_race" is the Bits race).
_BLOCK_WORDS = {"bar_race": "bits race", "bingo_card": "stream bingo", "qa_card": "Q&A", "qr": "QR code", "song_queue": "song requests",
                "stat_card": "stat card", "subathon_timer": "subathon timer"}


def block_words(block_type: str) -> str:
    """A block type in words for messages ("data_display" -> "data display")."""
    t = str(block_type or "")
    return _BLOCK_WORDS.get(t) or t.replace("_", " ") or "this"


def _output_block_gone(spec: Dict[str, Any], outputs: List[Dict[str, Any]], model: Dict[str, Any]) -> bool:
    """A rule waits for one block's result (a wheel), and that block is no longer there."""
    block = str((spec.get("match") or {}).get("elementId") or "")
    if not block or not outputs or not spec["template"]:
        return False
    if spec["template"] == model.get("template_name"):
        # The saved file may be older than the model that is being checked.
        return not any(isinstance(el, dict) and str(el.get("id") or "") == block for el in model.get("elements") or [])
    return not any(
        o.get("template") == spec["template"] and o.get("event") == spec["event"]
        and str((o.get("match") or {}).get("elementId") or block) == block
        for o in outputs
    )


def feed_problems(model: Dict[str, Any]) -> List[Dict[str, str]]:
    """Problems in a template's rules (feeds): ``[{element, feed, severity, message}]``.

    ``severity`` is ``error`` (the rule can't work as set up) or ``warning`` (it works, but
    probably not as intended). Messages say "rule": that is the word the editor uses.
    """
    from . import data_source_registry, event_registry, feed_formula, spore_data_codegen, template_outputs

    problems: List[Dict[str, str]] = []
    if not isinstance(model, dict) or model.get("legacy"):
        return problems
    registry = {e["event"]: e for e in event_registry.get_event_registry().get("events", [])}
    try:
        outputs = template_outputs.list_template_outputs()
    except Exception:
        outputs = []
    # Another template's output also arrives under its own event name (the server relays it).
    output_events = {str(o.get("event") or "") for o in outputs if isinstance(o, dict)}
    known_sources = {s.get("id") for s in data_source_registry.get_data_source_registry().get("sources", [])}

    counter_ids = set(spore_data_codegen._counter_ids_unique(model.get("elements") or []))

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
            for tid in dict.fromkeys(feed_target_ids(raw)):
                if not tid or tid in targets:
                    continue
                known = find_target(tid)
                if known is not None:
                    add(eid, fid, "warning", f"“{known['label']}” may do nothing on this {block_words(etype)} block.")
                else:
                    add(eid, fid, "error", f"“{tid}” isn't something this {block_words(etype)} block can do.")
            src = feed["source"]
            fields: Optional[set] = None
            if src["kind"] == "event":
                if not src["events"]:
                    add(eid, fid, "error", "No event is chosen, so this rule never runs.")
                fields = set()
                for ev in src["events"]:
                    entry = registry.get(ev)
                    if entry is None:
                        if ev not in _KNOWN_EXTRA_EVENTS and ev not in output_events:
                            add(eid, fid, "warning", f"Unknown event “{ev}”.")
                        fields = None
                    elif fields is not None:
                        fields |= {str(f.get("key")).split(".")[0] for f in entry.get("payload") or []}
            elif src["kind"] == "value":
                sid = str(src["value"].get("source") or "")
                vkind = str(src["value"].get("kind") or "data_source")
                if vkind == "data_source" and (not sid or (sid not in known_sources and "." not in sid)):
                    add(eid, fid, "error", "No live value is chosen." if not sid else f"Unknown live value “{sid}”.")
                elif sid in data_source_registry.NEED_DETAIL and not str(src["value"].get("source_id") or "").strip():
                    add(eid, fid, "error", data_source_registry.NEED_DETAIL[sid])
                elif sid == "counter" and str(src["value"].get("source_id") or "") not in counter_ids:
                    add(eid, fid, "warning", "The counter this rule reads isn't in this template anymore.")
                fields = {"value"}
            elif src["kind"] == "template_output":
                spec = src["template_output"]
                if not spec["event"]:
                    add(eid, fid, "error", "No template output is chosen.")
                elif outputs and not any(o.get("event") == spec["event"] and (not spec["template"] or o.get("template") == spec["template"])
                                         for o in outputs):
                    where = f" from “{spec['template']}”" if spec["template"] else ""
                    add(eid, fid, "warning", f"The template output “{spec['event']}”{where} wasn't found.")
                elif _output_block_gone(spec, outputs, model):
                    add(eid, fid, "warning", "The block whose result this rule waits for was deleted or renamed.")
            elif src["kind"] == "streamdeck":
                key = str(src.get("streamdeck_action") or "")
                if not key:
                    add(eid, fid, "error", "No Stream Deck key is chosen, so this rule never runs.")
                elif not streamdeck_key_event(model, key):
                    add(eid, fid, "error", STREAMDECK_KEY_REMOVED)
            elif src["kind"] == "twitch_api":
                api = src.get("twitch_api") or {}
                if not str(api.get("endpoint") or "").strip():
                    add(eid, fid, "error", "No Twitch API address is set, so this rule never runs.")
                for what, key, like in (("parameters", "params_json", '{"login": "name"}'),
                                        ("body", "body_json", '{"title": "My stream"}')):
                    text = str(api.get(key) or "").strip()
                    if not text:
                        continue
                    try:
                        parsed = json.loads(text)
                    except ValueError:
                        parsed = None
                    if not isinstance(parsed, dict):
                        add(eid, fid, "error", f"The Twitch API {what} must be written like {like}.")

            def check_fields(where: str, names: List[str]) -> None:
                if fields is None or not fields:
                    return
                for name in names:
                    root = name.split(".")[0]
                    if root not in fields and root not in ("value", "username", "text", "item", "nothing"):
                        add(eid, fid, "warning", f"{where} uses {{{name}}}, which these events don't send.")

            for rule in feed["filters"]["rules"]:
                check_fields("A check", [rule["field"]])
            if feed["value"]["split_field"]:
                fields = None  # each entry of the list brings its own fields
            formula = feed["value"]["number"]
            ok, msg, pos = feed_formula.check(formula)
            if not ok:
                add(eid, fid, "error", f"The formula has a problem at character {pos + 1}: {msg}")
            else:
                check_fields("The formula", feed_formula.fields(formula))
            if not feed["actions"]:
                add(eid, fid, "error", "This rule has no action, so nothing happens.")
            for action in feed["actions"]:
                target = targets.get(action["target"]) or find_target(action["target"])
                if target is None:
                    continue
                if action["when"]:
                    ok, msg, pos = feed_formula.check(action["when"])
                    if not ok:
                        add(eid, fid, "error", f"The “only if” check has a problem: {msg}")
                if action.get("text"):
                    check_fields("An action's text", _template_fields(action["text"]))
                for opt in target.get("options") or []:
                    value = action["options"].get(opt["key"])
                    if opt.get("type") == "select" and not opt.get("other") and value not in (None, "") \
                            and value not in option_choice_ids(opt):
                        add(eid, fid, "warning", f"{opt['label']} “{value}” isn't one of the choices.")
                if target.get("amount") == "number" and action["amount"] == "result" and not formula \
                        and src["kind"] == "event" and "delta" not in action["options"]:
                    if fields is not None and not (fields & {"value", "amount", "amt_cheered", "gift_qty", "quantity", "total", "count"}):
                        add(eid, fid, "warning", "The action uses the value, but these events have no number; set a formula or a fixed amount.")
    return problems


_TEMPLATE_FIELD_RE = re.compile(r"\{([^{}|]+)(?:\|[^{}]*)?\}")


def _template_fields(template: str) -> List[str]:
    """Field names a ``{field|mod}`` text template reads."""
    return [m.group(1).strip() for m in _TEMPLATE_FIELD_RE.finditer(str(template or "")) if m.group(1).strip()]


# ---------------------------------------------------------------------------
# Catalog
# ---------------------------------------------------------------------------


def get_data_catalog() -> Dict[str, Any]:
    """Everything the editor's Data feed section needs, merged in one payload."""
    from . import data_source_registry, event_registry, preview_mocks, template_outputs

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
        "action_amounts": [dict(a) for a in ACTION_AMOUNT_CHOICES],
        "action_delay_max_ms": ACTION_DELAY_MAX_MS,
        "rule_max_actions": RULE_MAX_ACTIONS,
        "twitch_methods": list(TWITCH_METHODS),
        "test_alerts": preview_mocks.custom_alert_kinds(),
        "longest_name": preview_mocks.LONGEST_NAME,
        "timer_defaults": {**normalize_timer({}), "max_minutes": TIMER_MAX_MINUTES},
        "rules_version": RULES_VERSION,
        "blank_text": BLANK_TEXT,
        "plumbing_fields": sorted(event_registry.PLUMBING_FIELDS),
        "starting_rule_labels": dict(STARTING_RULE_LABELS),
    }
