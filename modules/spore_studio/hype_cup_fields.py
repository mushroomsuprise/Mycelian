"""
Copyright (c) 2024-2026 Mycelian
SPDX-License-Identifier: MIT

Settings of the Hype Cup block (``hype_cup``): a cup that every follow, sub, cheer, tip and raid
drops a marble into.

``HYPE_CUP_FIELDS`` is ``(prop, Source Settings kind, default[, select options])``. Every prop
becomes a ``data-spore-hc-*`` attribute that ``hype_cup.js`` reads. The defaults match that file's
``DEFAULTS``, which the editor uses too (tests compare them).

Table settings are plain text, one row per line with ``|`` between the columns, so they can also be
edited in Source Settings:

* ``*_tiers`` of bits, tips and raids: ``from amount | size | weight | image``
* ``*_tiers`` of subs, resubs and gift subs: ``tier | size x | weight x | marbles | image``
* ``hc_resub_steps``: ``months | size x | weight x | image``
* ``hc_rewards``: ``title | id | action | option | amount | cooldown s | also drop`` (channel point
  rewards that shake, smash or otherwise act on the cup; ``REWARD_ACTIONS`` in hype_cup.js) and
  ``hc_mods`` (JSON: the modifiers, if/then rules for marbles; their tables are in hype_cup_mods.js)
"""

from typing import Any, List, Tuple

Field = Tuple[Any, ...]

# Event key -> (on, size px, weight, most marbles, viewer avatar)
EVENTS = {
    "follow": (True, 48, 1, 1, True),
    "sub": (True, 52, 1, 12, False),
    "resub": (True, 52, 1, 12, False),
    "gift": (True, 52, 1, 50, False),
    "bits": (True, 44, 1, 25, False),
    "tip": (True, 50, 1.2, 25, False),
    "raid": (True, 60, 2, 25, True),
    "points": (False, 44, 0.8, 25, False),
    "streak": (True, 46, 1, 25, False),
    "train": (True, 60, 2, 25, False),
}

# Event key -> (amount for the biggest marble, amount per marble, breaks the cup at)
AMOUNTS = {
    "bits": (10000, 100, 10000),
    "tip": (100, 1, 100),
    "raid": (500, 10, 0),
    "points": (50000, 1000, 0),
    "streak": (50, 1, 0),
    "train": (10, 1, 0),
}

SUB_EVENTS = ("sub", "resub", "gift")
SUB_TIERS_DEFAULT = "prime | 1 | 1 | 1 |\n1 | 1 | 1 | 1 |\n2 | 1.25 | 2 | 1 |\n3 | 1.6 | 5 | 1 |"
TIERS_DEFAULT = {"bits": "", "tip": "0 | | | bronze\n10 | | | silver\n50 | | | gold", "raid": ""}


def _event_fields(ev: str) -> List[Field]:
    on, size, weight, cap, avatar = EVENTS[ev]
    p = f"hc_{ev}_"
    rows: List[Field] = [
        (p + "on", "checkbox", on),
        (p + "art", "select", "same", ["same", "twitch", "media", "own"]),
        (p + "image", "text", ""),
        (p + "avatar", "checkbox", avatar),
        (p + "size", "number", size),
        (p + "weight", "number", weight),
    ]
    if ev in AMOUNTS:
        max_at, per, breaks = AMOUNTS[ev]
        rows += [
            (p + "min", "number", 0),
            (p + "mode", "select", "one", ["one", "many"]),
            (p + "max_at", "number", max_at),
            (p + "per", "number", per),
        ]
    if ev in TIERS_DEFAULT:
        rows.append((p + "tiers", "textarea", TIERS_DEFAULT[ev]))
    if ev in SUB_EVENTS:
        rows += [
            (p + "tiers", "textarea", SUB_TIERS_DEFAULT),
            (p + "months", "select", "bigger", ["bigger", "more", "ignore"]),
            (p + "month_size", "number", 5.5),
            (p + "month_max", "number", 12),
        ]
    if ev == "gift":
        rows.append((p + "count", "select", "more", ["more", "bigger", "ignore"]))
    if ev == "resub":
        rows += [
            (p + "total", "select", "ignore", ["ignore", "grow", "steps"]),
            (p + "total_size", "number", 1),
            (p + "steps", "textarea", ""),
        ]
    if ev != "follow":
        rows.append((p + "cap", "number", cap))
        breaks = AMOUNTS[ev][2] if ev in AMOUNTS else (20 if ev == "gift" else 0)
        rows.append((p + "break", "number", breaks))
    # The name popup's text for this event; empty uses hc_popup_text.
    rows.append((p + "text", "text", ""))
    return rows


def _fields() -> List[Field]:
    rows: List[Field] = [
        # Cup
        ("hc_cup", "select", "jar", ["jar", "mug", "goblet", "bowl", "custom"]),
        ("hc_tint", "color", ""),
        ("hc_glass", "number", 100),
        ("hc_outline_color", "color", ""),
        ("hc_outline_width", "number", 7),
        ("hc_custom_back", "text", ""),
        ("hc_custom_front", "text", ""),
        ("hc_custom_shape", "select", "straight", ["jar", "straight", "tapered", "round"]),
        ("hc_custom_width", "number", 80),
        ("hc_custom_rim", "number", 5),
        ("hc_custom_floor", "number", 5),
        # When full
        ("hc_full", "select", "spill", ["spill", "empty", "oldest", "stop"]),
        ("hc_max_marbles", "number", 150),
        ("hc_marble_minutes", "number", 0),
        ("hc_spill", "number", 15),
        # Durability
        ("hc_break", "checkbox", True),
        ("hc_break_by", "select", "amount", ["amount", "impact", "weight", "hp"]),
        ("hc_break_strength", "number", 22),
        ("hc_break_weight", "number", 8),
        ("hc_crack_strength", "number", 8),
        ("hc_crack_weight", "number", 3),
        ("hc_cracks_to_break", "number", 5),
        ("hc_hp", "number", 1000),
        ("hc_hp_damage", "select", "impact", ["impact", "weight", "marble", "value"]),
        ("hc_hp_bar", "select", "below", ["below", "above", "off"]),
        ("hc_hp_numbers", "checkbox", True),
        ("hc_heal", "number", 0),
        ("hc_damage_keep", "checkbox", True),
        ("hc_break_min_fill", "number", 0),
        ("hc_blast", "number", 100),
        ("hc_shards", "number", 52),
        ("hc_break_flash", "checkbox", True),
        ("hc_break_shake", "checkbox", True),
        ("hc_after", "select", "marble", ["marble", "nothing"]),
        # Channel point actions
        ("hc_rewards", "textarea", ""),
        ("hc_reward_text", "text", "{username} used {reward}"),
        ("hc_smash_stamp", "checkbox", True),
        ("hc_smash_text", "text", "SMASHED BY {username}"),
        ("hc_smash_color", "color", "#b91c1c"),
        ("hc_smash_slowmo", "checkbox", True),
        # Modifiers
        ("hc_mods", "textarea", "[]"),
        # Template edges
        ("hc_wall_bounce", "number", 0.7),
        ("hc_side_walls", "checkbox", True),
        ("hc_top_wall", "checkbox", True),
        # Sources
        ("hc_from_twitch", "checkbox", True),
        ("hc_from_youtube", "checkbox", True),
        ("hc_from_kick", "checkbox", True),
        ("hc_from_tips", "checkbox", True),
        # Marble image
        ("hc_art", "select", "twitch", ["twitch", "media", "own"]),
        ("hc_own_image", "text", ""),
        ("hc_no_media", "select", "twitch", ["twitch", "own", "none"]),
        ("hc_crop", "select", "round", ["round", "whole"]),
        ("hc_look", "select", "art", ["art", "glass"]),
        ("hc_tier_ring", "checkbox", True),
        ("hc_month_tag", "checkbox", True),
        ("hc_animate", "checkbox", False),
        # Fill goal
        ("hc_goal", "checkbox", False),
        ("hc_goal_height", "number", 80),
        ("hc_goal_label", "text", "GOAL"),
        ("hc_goal_color", "color", "#4ade80"),
        ("hc_goal_party", "checkbox", True),
        ("hc_goal_then", "select", "nothing", ["nothing", "empty"]),
    ]
    for ev in EVENTS:
        rows += _event_fields(ev)
    rows += [
        # Physics and limits
        ("hc_min_size", "number", 28),
        ("hc_max_size", "number", 150),
        ("hc_gravity", "number", 100),
        ("hc_friction", "number", 50),
        ("hc_drop_from", "select", "center", ["center", "random"]),
        ("hc_drop_gap", "number", 120),
        ("hc_fps", "select", "60", ["60", "30"]),
        # Bounciness: light marbles bounce more, heavy ones hit harder
        ("hc_bounce", "number", 0.45),
        ("hc_bounce_light", "number", 1.6),
        ("hc_bounce_heavy", "number", 0.5),
        ("hc_weight_light", "number", 0.5),
        ("hc_weight_heavy", "number", 10),
        ("hc_impact", "number", 100),
        ("hc_impact_shake", "checkbox", True),
        ("hc_impact_dust", "checkbox", True),
        # Text
        ("hc_popup", "checkbox", True),
        ("hc_popup_text", "text", "{username} {amount}"),
        ("hc_popup_message_max", "number", 60),
        ("hc_popup_seconds", "number", 2.5),
        ("hc_popup_size", "number", 42),
        ("hc_popup_color", "color", ""),
        ("hc_popup_amount_color", "color", ""),
        ("hc_popup_bg", "color", ""),
        ("hc_popup_place", "select", "above", ["above", "middle", "below"]),
        ("hc_popup_x", "number", 0),
        ("hc_popup_y", "number", 0),
        ("hc_popup_anim", "select", "pop", ["pop", "slide", "fade", "zoom", "bounce", "none"]),
        ("hc_popup_dir", "select", "up", ["up", "down", "left", "right"]),
        ("hc_popup_lines", "number", 4),
        ("hc_show_count", "checkbox", False),
        ("hc_count_text", "text", "{count} marbles"),
        ("hc_show_filled", "checkbox", False),
        ("hc_filled_text", "text", "Cups filled: {filled}"),
        ("hc_show_broken", "checkbox", False),
        ("hc_broken_text", "text", "Cups broken: {broken}"),
        # Sound
        ("hc_drop_sound", "checkbox", False),
        ("hc_drop_file", "text", ""),
        ("hc_drop_volume", "number", 40),
        ("hc_break_sound", "checkbox", True),
        ("hc_break_file", "text", ""),
        ("hc_break_volume", "number", 40),
        # Saving
        ("hc_keep", "checkbox", True),
        ("hc_reset_hours", "number", 8),
    ]
    return rows


HYPE_CUP_FIELDS: Tuple[Field, ...] = tuple(_fields())

# ----- Source Settings: section titles and labels -----

EVENT_TITLES = {
    "follow": "Follows", "sub": "New subs", "resub": "Resubs", "gift": "Gift subs", "bits": "Bits", "tip": "Tips",
    "raid": "Raids", "points": "Channel points", "streak": "Watch streaks", "train": "Hype trains",
}

# Last part of an event's prop -> what Source Settings calls it.
_EVENT_WORDS = {
    "on": "Drop marbles for this", "art": "Marble picture", "image": "Own picture",
    "avatar": "Show the viewer's profile picture", "size": "Size (px)", "weight": "Weight",
    "min": "Smallest amount that drops a marble", "mode": "Amount becomes (one marble or many)",
    "max_at": "Amount for the biggest marble", "per": "One marble per (many marbles)",
    "cap": "Most marbles per event", "break": "Breaks the cup at (0 is never)",
    "months": "Months paid upfront", "month_size": "Bigger per extra month (%)", "month_max": "Most months counted",
    "count": "Gift count", "total": "Total months subscribed", "total_size": "Bigger per month subscribed (%)",
    "steps": "Steps: months | size x | weight x | picture",
    "text": "Popup text (empty uses the main popup text)",
}

_WORDS = {
    "hc_cup": "Cup", "hc_tint": "Glass tint", "hc_glass": "Glass strength (%)", "hc_outline_color": "Outline color",
    "hc_outline_width": "Outline width", "hc_custom_back": "Own cup: picture behind the marbles",
    "hc_custom_front": "Own cup: picture in front of the marbles", "hc_custom_shape": "Own cup: inside shape",
    "hc_custom_width": "Own cup: inside width (%)", "hc_custom_rim": "Own cup: rim, from the top (%)",
    "hc_custom_floor": "Own cup: floor, from the bottom (%)",
    "hc_full": "A full cup", "hc_max_marbles": "Most marbles at once", "hc_marble_minutes": "Remove marbles after (minutes)",
    "hc_spill": "Knocked out of the cup (%)",
    "hc_break": "The cup can break", "hc_break_by": "What breaks it (amount, impact, weight or hp)",
    "hc_break_strength": "Weight x speed that breaks it", "hc_break_weight": "Weight that breaks it",
    "hc_crack_strength": "Weight x speed that cracks it (0: no cracks)", "hc_crack_weight": "Weight that cracks it (0: no cracks)",
    "hc_cracks_to_break": "Cracks that break it (0: cracks only show)", "hc_hp": "Hit points",
    "hc_hp_damage": "Damage by (impact, weight, marble or value)", "hc_hp_bar": "HP bar (below, above or off)",
    "hc_hp_numbers": "Damage numbers", "hc_heal": "Repairs (% per minute)", "hc_damage_keep": "Damage stays after a refresh",
    "hc_break_min_fill": "Only when at least this full (%)", "hc_blast": "Blast force (%)", "hc_shards": "Glass shards",
    "hc_break_flash": "Flash", "hc_break_shake": "Shake", "hc_after": "What stays in the new cup",
    "hc_rewards": "Rewards: title | id | action | option | amount | cooldown (s) | also drop (yes/no)",
    "hc_reward_text": "Popup when a reward is used", "hc_smash_stamp": "Smash stamp on the cup",
    "hc_smash_text": "Smash stamp text", "hc_smash_color": "Smash stamp color", "hc_smash_slowmo": "Smash in slow motion",
    "hc_mods": "Modifiers (JSON: if/then rules for marbles)",
    "hc_wall_bounce": "Bounce off the template's edges", "hc_side_walls": "Solid sides", "hc_top_wall": "Solid top",
    "hc_from_twitch": "Twitch", "hc_from_youtube": "YouTube", "hc_from_kick": "Kick", "hc_from_tips": "Tip services",
    "hc_art": "Marble picture for all events", "hc_own_image": "Own picture", "hc_no_media": "When an alert has no media",
    "hc_crop": "Alert media and own pictures", "hc_look": "Marble look", "hc_tier_ring": "Ring in the sub tier's color",
    "hc_month_tag": "Months tag", "hc_animate": "Animate cheermotes and GIFs",
    "hc_goal": "Show the goal line", "hc_goal_height": "Height (%)", "hc_goal_label": "Label", "hc_goal_color": "Color",
    "hc_goal_party": "Celebrate", "hc_goal_then": "Then",
    "hc_min_size": "Smallest marble (px)", "hc_max_size": "Largest marble (px)", "hc_gravity": "Gravity (%)",
    "hc_bounce": "Bounce (at weight 1)", "hc_bounce_light": "Light marbles bounce (x)",
    "hc_bounce_heavy": "Heavy marbles bounce (x)", "hc_weight_light": "Lightest at weight",
    "hc_weight_heavy": "Heaviest at weight", "hc_impact": "Impact of heavy marbles (%)",
    "hc_impact_shake": "Heavy landings shake the cup", "hc_impact_dust": "Dust where heavy marbles land",
    "hc_friction": "Friction (%)",
    "hc_drop_from": "Drop from", "hc_drop_gap": "Time between drops (ms)", "hc_fps": "Frames per second",
    "hc_popup": "Name popup", "hc_popup_text": "Popup text", "hc_popup_seconds": "Popup time (seconds)",
    "hc_popup_message_max": "Longest viewer message (characters)", "hc_popup_size": "Popup size (px)",
    "hc_popup_color": "Popup color", "hc_popup_amount_color": "Popup amount color", "hc_popup_bg": "Popup background",
    "hc_popup_place": "Popup place (above, middle or below the cup)", "hc_popup_x": "Popup: move right (px)",
    "hc_popup_y": "Popup: move down (px)", "hc_popup_anim": "Popup animation", "hc_popup_dir": "Popup direction",
    "hc_popup_lines": "Popups at once",
    "hc_show_count": "Show the marble counter", "hc_count_text": "Counter text", "hc_show_filled": "Show cups filled",
    "hc_filled_text": "Cups filled text", "hc_show_broken": "Show cups broken", "hc_broken_text": "Cups broken text",
    "hc_drop_sound": "Landing sound", "hc_drop_file": "Landing sound file", "hc_drop_volume": "Landing volume (%)",
    "hc_break_sound": "Breaking sound", "hc_break_file": "Breaking sound file", "hc_break_volume": "Breaking volume (%)",
    "hc_keep": "Keep marbles after a refresh", "hc_reset_hours": "Start empty after (hours without activity, 0 is never)",
}

_GROUP_STARTS = {
    "hc_cup": "Cup", "hc_full": "When full", "hc_break": "Durability", "hc_rewards": "Channel point actions", "hc_mods": "Modifiers",
    "hc_wall_bounce": "Template edges",
    "hc_from_twitch": "Platforms", "hc_art": "Marble pictures", "hc_goal": "Fill goal",
    "hc_min_size": "Physics and limits", "hc_bounce": "Bounciness", "hc_popup": "Text", "hc_drop_sound": "Sound", "hc_keep": "Saving",
}


def field_label(key: str) -> str:
    """What Source Settings calls a prop ("Breaks the cup at")."""
    if key in _WORDS:
        return _WORDS[key]
    ev, _, last = key[len("hc_"):].partition("_")
    if last == "tiers":
        return ("Tiers: tier | size x | weight x | marbles | picture" if ev in SUB_EVENTS
                else "Amount tiers: from | size | weight | picture")
    return _EVENT_WORDS.get(last) or last.replace("_", " ").capitalize()


def group_start(key: str) -> str:
    """The section that starts at this prop, or ""."""
    if key in _GROUP_STARTS:
        return _GROUP_STARTS[key]
    ev, _, last = key[len("hc_"):].partition("_")
    return EVENT_TITLES[ev] if last == "on" and ev in EVENT_TITLES else ""
