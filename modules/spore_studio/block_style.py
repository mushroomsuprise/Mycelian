#!/usr/bin/env python3
# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""
Style settings a Spore Studio block can have on top of its plain CSS settings.

Text effect, shadow, picture fit, rotation, long texts, number format and the direction of a slide.
Each one is an attribute the overlay's CSS or its script (``block_style.js``) reads. A block that
uses none of them gets nothing, so overlays made before these settings existed compile to the same
page.

``assets/default_assets/spore_studio/block_style.js`` is the other half: it paints the same
attributes on the editor's canvas and does the measuring and number formatting. Tests compare the
number formats and the attributes of the two.
"""

from __future__ import annotations

import math
import re
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, Callable, Dict, List, Optional, Tuple

from .bar_shapes import bar_shape

TEXT_EFFECTS = ("none", "shadow", "outline", "glow")
SHADOWS = ("none", "shadow", "glow")
FITS = ("fill", "contain", "cover")
FOCUS_POINTS = tuple(f"{h} {v}" for v in ("top", "center", "bottom") for h in ("left", "center", "right"))
TEXT_FITS = ("wrap", "shrink", "cut")
NUM_SEPARATORS = ("none", "comma", "dot", "space", "apostrophe")
SLIDE_SIDES = ("left", "right", "top", "bottom")
SLIDE_DISTANCES = ("short", "long", "off")

TEXT_EFFECT_DEFAULT_PX = 3
SHADOW_DEFAULT_PX = 12

# Blocks whose shadow follows the picture (see-through parts too) instead of the box.
PICTURE_SHADOW_TYPES = frozenset({"image", "video", "divider"})
# Blocks that can hold a number.
NUMBER_TYPES = frozenset({"counter", "data_display", "stat_card", "progress_bar"})
TEXT_FIT_TYPES = frozenset({"text", "counter", "data_display"})
_TYPED_BREAK_TYPES = frozenset({"text"})

# Widgets that draw a border only since the setting exists. Blocks with a colored side line or a
# frame of their own are left out.
BORDER_TYPES = frozenset({
    "list", "leaderboard", "credits", "subathon_timer", "train_meter", "trivia", "marble_race", "bar_race",
    "plinko", "ad_countdown", "live_chart", "now_playing", "game_panel", "archipelago_feed", "qr", "embed",
    "emote_combo", "stream_schedule", "bingo_card", "splits", "chat_box", "slideshow",
})

# None of these is CSS of its own (template_codegen leaves them out of the style attribute).
STYLE_PROPS = frozenset({
    "text_effect", "text_effect_color", "text_effect_strength",
    "shadow", "shadow_color", "shadow_strength",
    "text_fit", "line_breaks", "num_decimals", "num_separator", "bar_text",
})

# Source Settings fields: key -> (kind, words, choices). Only written when the block uses them.
CONFIG_FIELDS: Dict[str, Tuple[str, str, Optional[Tuple[str, ...]]]] = {
    "text_effect": ("select", "text effect", TEXT_EFFECTS),
    "text_effect_color": ("color", "text effect color", None),
    "text_effect_strength": ("number", "text effect strength", None),
    "shadow": ("select", "shadow", SHADOWS),
    "shadow_color": ("color", "shadow color", None),
    "shadow_strength": ("number", "shadow strength", None),
    "object_fit": ("select", "picture fit", FITS),
    "object_position": ("select", "picture focus", FOCUS_POINTS),
    "text_fit": ("select", "if the text is too long", TEXT_FITS),
    "num_decimals": ("text", "decimals", None),
    "num_separator": ("select", "thousands separator", NUM_SEPARATORS),
    "bar_text": ("text", "text on the bar", None),
}

_CHOICE_HELP = {
    "object_fit": " fill: stretch, contain: show all, cover: fill and crop.",
    "text_fit": " wrap: go on below, shrink: smaller letters, cut: end with an ellipsis.",
    "num_separator": " comma: 1,234.5, dot: 1.234,5, space: 1 234,5, apostrophe: 1'234.5.",
}

# Widgets that hide themselves with "opacity: 0" on a class; an opacity of their own must not
# bring them back.
_SELF_HIDING = ", ".join(
    f"#{{eid}}{state}"
    for state in (
        ".is-hidden", ".is-idle", '.is-empty[data-spore-sq-hide-empty="true"]',
        '.is-empty[data-spore-qa-hide-empty="true"]', '.is-closed[data-spore-vq-hide-closed="true"]',
    )
)
_SELF_HIDING_TYPES = frozenset({
    "trivia", "marble_race", "bar_race", "plinko", "song_queue", "viewer_queue", "ad_countdown",
    "qa_card", "shoutout_card", "instant_replay", "train_meter",
})

_RING = [(math.cos(math.pi * i / 8), math.sin(math.pi * i / 8)) for i in range(16)]


def _ring_css() -> str:
    """An outline drawn with shadows: a ring of copies at full distance and one halfway, so a thick
    outline has no holes. OBS's browser can't put a text stroke behind the letters."""
    parts: List[str] = []
    for share, ring in ((1.0, _RING), (0.5, _RING[::2])):
        for x, y in ring:
            dx, dy = (f"calc(var(--spore-tx) * {round(v * share, 3) + 0:g})" for v in (x, y))
            parts.append(f"{dx} {dy} 0 var(--spore-tx-color, #000000)")
    return ", ".join(parts)


TEXT_EFFECT_CSS = (
    '[data-spore-text-effect="shadow"] { text-shadow: var(--spore-tx) var(--spore-tx) calc(var(--spore-tx) * 1.5) '
    "var(--spore-tx-color, #000000); }\n"
    '[data-spore-text-effect="outline"] { text-shadow: ' + _ring_css() + "; }\n"
    '[data-spore-text-effect="glow"] { text-shadow: 0 0 calc(var(--spore-tx) * 1.5) var(--spore-tx-color, currentColor), '
    "0 0 calc(var(--spore-tx) * 3) var(--spore-tx-color, currentColor), "
    "0 0 calc(var(--spore-tx) * 5) var(--spore-tx-color, currentColor); }\n"
    '[data-spore-text-effect="shadow"] *, [data-spore-text-effect="outline"] *, [data-spore-text-effect="glow"] * '
    "{ text-shadow: inherit !important; }"
)
_BOX_SHADOW = "0 calc(var(--spore-bs) * 0.35) var(--spore-bs) var(--spore-bs-color, rgba(0, 0, 0, 0.6))"
_BOX_GLOW = (
    "0 0 var(--spore-bs) var(--spore-bs-color, #ffffff)",
    "0 0 calc(var(--spore-bs) * 0.35) var(--spore-bs-color, #ffffff)",
)
# --spore-fx is a picture's own shadow: the animations that use a filter add theirs to it.
SHADOW_CSS = (
    f'[data-spore-shadow="shadow"] {{ box-shadow: {_BOX_SHADOW}; }}\n'
    f'[data-spore-shadow="glow"] {{ box-shadow: {", ".join(_BOX_GLOW)}; }}\n'
    ".spore-element { --spore-fx: initial; }\n"
    '[data-spore-shadow][data-spore-shadow-on="picture"] { box-shadow: none; filter: var(--spore-fx, none); }\n'
    f'[data-spore-shadow="shadow"][data-spore-shadow-on="picture"] {{ --spore-fx: drop-shadow({_BOX_SHADOW}); }}\n'
    '[data-spore-shadow="glow"][data-spore-shadow-on="picture"] { --spore-fx: '
    + " ".join(f"drop-shadow({part})" for part in _BOX_GLOW) + "; }\n"
    "@keyframes sporeBlurIn { from { opacity: 0; filter: var(--spore-fx, ) blur(14px); } to { filter: var(--spore-fx, ) blur(0); } }\n"
    "@keyframes sporeBlurOut { from { filter: var(--spore-fx, ) blur(0); } to { opacity: 0; filter: var(--spore-fx, ) blur(14px); } }\n"
    "@keyframes sporeEmphGlow { 0%, 100% { filter: var(--spore-fx, ) drop-shadow(0 0 0 rgba(255, 255, 255, 0)); } "
    "50% { filter: var(--spore-fx, ) drop-shadow(0 0 14px rgba(255, 255, 255, 0.9)); } }"
)
# The room around a cut text keeps its outline or shadow whole. None below: lines that are cut off
# would show there.
TEXT_FIT_CSS = (
    ".spore-fit-text { flex: none; }\n"
    ".spore-fit-text.is-cut { overflow: hidden; overflow-wrap: anywhere; display: -webkit-box; "
    "-webkit-box-orient: vertical; -webkit-line-clamp: var(--spore-fit-lines, 1); --spore-fit-edge: calc(var(--spore-tx, 0px) * 2); "
    "padding: var(--spore-fit-edge) var(--spore-fit-edge) 0; margin: calc(var(--spore-fit-edge) * -1) calc(var(--spore-fit-edge) * -1) 0; }\n"
    ".spore-fit-text.is-one-line { display: block; white-space: nowrap; text-overflow: ellipsis; "
    "padding-bottom: var(--spore-fit-edge); margin-bottom: calc(var(--spore-fit-edge) * -1); }"
)
# A bar's own text. Its color is the text color setting.
BAR_TEXT_CSS = (
    ".spore-progress-text { position: absolute; inset: 0; display: flex; align-items: center; justify-content: center; "
    "padding: 0 0.5em; box-sizing: border-box; white-space: nowrap; overflow: hidden; pointer-events: none; line-height: 1.1; }"
)
# A new question's entrance ends on the card's own opacity and turn, not on solid and straight.
QA_ENTRANCE_CSS = (
    "@keyframes sporeQaIn { from { opacity: 0; "
    "transform: translateY(12px) scale(.98) var(--spore-tf, scale(1)); } }"
)
# The editor's canvas uses all of it.
BLOCK_STYLE_CSS = "\n".join((TEXT_EFFECT_CSS, SHADOW_CSS, TEXT_FIT_CSS, BAR_TEXT_CSS))

_COLOR_RE = re.compile(r"[\w\s#%.,()+/\-]{1,120}", re.ASCII)


def _props(element: Any) -> Dict[str, Any]:
    props = element.get("props") if isinstance(element, dict) else None
    return props if isinstance(props, dict) else {}


def _type(element: Dict[str, Any]) -> str:
    return str(element.get("type") or "container").lower()


def _choice(value: Any, choices: Tuple[str, ...]) -> str:
    """``value`` when it is one of ``choices``, else "" (not set)."""
    text = str(value if value is not None else "").strip().lower()
    return text if text in choices else ""


def _number(value: Any, default: Optional[float] = None) -> Optional[float]:
    if isinstance(value, bool) or value in (None, ""):
        return default
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    return number if math.isfinite(number) else default


def _plain(number: float) -> str:
    return f"{number:.4f}".rstrip("0").rstrip(".") or "0"


def _color(value: Any) -> str:
    """A color for a style sheet, "" when unset or when it holds more than a color."""
    text = str(value or "").strip()
    return text if _COLOR_RE.fullmatch(text) else ""


def text_effect(element: Dict[str, Any]) -> str:
    """The block's text effect when one was chosen ("none" counts), "" when it never was."""
    if _type(element) == "archipelago_feed":
        return ""  # it has a text effect of its own
    return _choice(_props(element).get("text_effect"), TEXT_EFFECTS)


def shadow(element: Dict[str, Any]) -> str:
    return _choice(_props(element).get("shadow"), SHADOWS)


def rotation(element: Any) -> float:
    """The block's rotation in degrees, above -180 and up to 180. 0 when it isn't turned."""
    degrees = _number(element.get("rotation") if isinstance(element, dict) else None, 0.0) or 0.0
    degrees = round(math.fmod(degrees, 360.0), 2)
    if degrees > 180:
        degrees -= 360
    elif degrees <= -180:
        degrees += 360
    return round(degrees, 2)


def draws_new_border(element: Dict[str, Any]) -> bool:
    """A widget's border width draws a line. ``border_inside`` marks the blocks made or given a
    border since then: a width left in an older overlay never showed and still doesn't."""
    return (
        _type(element) in BORDER_TYPES
        and element.get("border_inside") is True
        and (_number(_props(element).get("border_width"), 0.0) or 0.0) > 0
        and not _props(element).get("border_style")
    )


def text_fit(element: Dict[str, Any]) -> str:
    """"shrink" or "cut", or "" when a long text wraps (also when the text scrolls)."""
    if _type(element) not in TEXT_FIT_TYPES or _props(element).get("scroll"):
        return ""
    fit = _choice(_props(element).get("text_fit"), TEXT_FITS)
    return fit if fit != "wrap" else ""


def number_format(element: Dict[str, Any]) -> Tuple[Optional[int], str]:
    """``(decimals, separator)`` of a block that shows a number; ``(None, "")`` is "as it is"."""
    if _type(element) not in NUMBER_TYPES:
        return None, ""
    props = _props(element)
    decimals = _number(props.get("num_decimals"))
    separator = _choice(props.get("num_separator"), NUM_SEPARATORS)
    return (None if decimals is None else max(0, min(6, int(decimals)))), ("" if separator == "none" else separator)


_MARKS = {"": ("", "."), "comma": (",", "."), "dot": (".", ","), "space": ("\u00a0", ","), "apostrophe": ("'", ".")}
_PLAIN_NUMBER_RE = re.compile(r"-?(?:0|[1-9]\d*)(?:\.\d+)?", re.ASCII)


def format_number(value: Any, decimals: Optional[int], separator: str) -> str:
    """A number the way the block shows it. Anything but a plain number comes back as it is.

    Same as ``formatNumber`` in ``block_style.js``.
    """
    if value is None:
        return ""
    if isinstance(value, float) and math.isfinite(value) and abs(value) < 1e21:
        text = format(Decimal(repr(value)), "f")
        if "." in text:
            text = text.rstrip("0").rstrip(".")
    else:
        text = str(value)
    if (decimals is None and not separator) or isinstance(value, bool) or not _PLAIN_NUMBER_RE.fullmatch(text.strip()):
        return text
    number = text.strip()
    if decimals is not None:
        number = format(Decimal(number).quantize(Decimal(1).scaleb(-decimals), rounding=ROUND_HALF_UP), "f")
    sign = "-" if number.startswith("-") and number.strip("-0.") else ""
    whole, _, part = number.lstrip("-").partition(".")
    group, point = _MARKS.get(separator, _MARKS[""])
    if group:
        whole = re.sub(r"(?<=\d)(?=(?:\d{3})+$)", lambda _m: group, whole)
    return sign + whole + (point + part if part else "")


def _slide(anims: Any, key: str, side_default: str) -> Tuple[str, str]:
    """``(side, distance)`` of an entrance or exit, ``("", "")`` for the usual short slide."""
    if not isinstance(anims, dict) or anims.get(f"anim_{key}") not in ("slideIn", "slideOut", "bounce"):
        return "", ""
    side = _choice(anims.get(f"anim_{key}_side"), SLIDE_SIDES)
    distance = _choice(anims.get(f"anim_{key}_distance"), SLIDE_DISTANCES)
    if not side and distance in ("", "short"):
        return "", ""
    return side or side_default, distance or "short"


def slide_attrs(element: Dict[str, Any]) -> str:
    """Where an entrance comes from and an exit goes to (block_style.js moves the block)."""
    anims = element.get("animations")
    bounce_in = isinstance(anims, dict) and anims.get("anim_in") == "bounce"
    bounce_out = isinstance(anims, dict) and anims.get("anim_out") == "bounce"
    out = ""
    for key, side_default in (("in", "top" if bounce_in else "left"), ("out", "bottom" if bounce_out else "right")):
        side, distance = _slide(anims, key, side_default)
        if side:
            out += f' data-spore-slide-{key}="{side} {distance}"'
    return out


def block_attrs(element: Dict[str, Any], bound: Callable[[str, Any], str]) -> str:
    """Attributes for the block's element, each with a space in front; "" when it uses none.

    ``bound(key, value)`` gives the markup of a value that Source Settings may override.
    """
    if element.get("legacy"):
        return ""
    etype = _type(element)
    props = _props(element)
    out = ""
    effect = text_effect(element)
    if effect:
        out += f' data-spore-text-effect="{bound("text_effect", effect)}"'
    drawn = shadow(element)
    if drawn:
        out += f' data-spore-shadow="{bound("shadow", drawn)}"'
        # A ring is cut out of its box, like a see-through picture.
        if etype in PICTURE_SHADOW_TYPES or (etype == "progress_bar" and bar_shape(props) == "ring"):
            out += ' data-spore-shadow-on="picture"'
    turned = rotation(element)
    if turned:
        out += f' data-spore-rotate="{_plain(turned)}"'
    if etype in TEXT_FIT_TYPES and not props.get("scroll") and _choice(props.get("text_fit"), TEXT_FITS):
        out += f' data-spore-text-fit="{bound("text_fit", text_fit(element) or "wrap")}"'
    if etype in NUMBER_TYPES:
        decimals, separator = number_format(element)
        if decimals is not None:
            out += f' data-spore-num-decimals="{bound("num_decimals", str(decimals))}"'
        if separator or _choice(props.get("num_separator"), NUM_SEPARATORS):
            out += f' data-spore-num-separator="{bound("num_separator", separator or "none")}"'
    return out + slide_attrs(element)


def inline_declarations(element: Dict[str, Any]) -> List[Tuple[str, str]]:
    """Inline CSS: the block's rotation. Animations put ``--spore-tf`` after their own movement."""
    turned = rotation(element)
    if not turned:
        return []
    css = f"rotate({_plain(turned)}deg)"
    return [("transform", css), ("--spore-tf", css)]


def style_rules(
    elements: Any,
    slug: Callable[[Any], str],
    value: Callable[[Dict[str, Any], str, Any], str],
    scale: Callable[[Dict[str, Any]], float],
) -> str:
    """Everything the page's style block needs for these settings; "" when no block uses them.

    ``value(element, key, default)`` gives a CSS value that Source Settings may override.
    """
    shared: Dict[str, str] = {}
    rules: List[str] = []
    for element in elements or []:
        if not isinstance(element, dict) or element.get("legacy"):
            continue
        eid = slug(element.get("id"))
        props = _props(element)
        decls: List[str] = []
        if text_effect(element):
            shared["text"] = TEXT_EFFECT_CSS
            size = _number(props.get("text_effect_strength"))
            size = TEXT_EFFECT_DEFAULT_PX * scale(element) if size is None else max(0.0, size)
            decls.append(f"--spore-tx: {value(element, 'text_effect_strength', _plain(size))}px")
            color = _color(props.get("text_effect_color"))
            decls.append(f"--spore-tx-color: {value(element, 'text_effect_color', color) if color else 'initial'}")
        if shadow(element):
            shared["shadow"] = SHADOW_CSS
            size = _number(props.get("shadow_strength"))
            size = SHADOW_DEFAULT_PX * scale(element) if size is None else max(0.0, size)
            decls.append(f"--spore-bs: {value(element, 'shadow_strength', _plain(size))}px")
            color = _color(props.get("shadow_color"))
            decls.append(f"--spore-bs-color: {value(element, 'shadow_color', color) if color else 'initial'}")
        if _type(element) in TEXT_FIT_TYPES and _choice(props.get("text_fit"), TEXT_FITS):
            shared["fit"] = TEXT_FIT_CSS
        if _type(element) in _TYPED_BREAK_TYPES and props.get("line_breaks") is True:
            decls.append("white-space: pre-line")
        if decls:
            rules.append(f"#{eid} {{ " + "; ".join(decls) + "; }")
        if _type(element) == "video" and (props.get("object_fit") or props.get("object_position")):
            fit = "object-fit: inherit; " if props.get("object_fit") else ""
            rules.append(f"#{eid} > .spore-video-visual {{ {fit}object-position: inherit; }}")
        if _type(element) in _SELF_HIDING_TYPES and props.get("opacity") not in (None, ""):
            rules.append(_SELF_HIDING.replace("{eid}", eid) + " { opacity: 0 !important; }")
        if _type(element) == "qa_card" and (rotation(element) or props.get("opacity") not in (None, "")):
            shared["qa"] = QA_ENTRANCE_CSS
        if _type(element) == "progress_bar" and props.get("bar_text"):
            shared["bar"] = BAR_TEXT_CSS
    return "\n".join(list(shared.values()) + rules)


def config_fields(element: Dict[str, Any], eid: str, exposed: Callable[[str], bool]) -> List[Dict[str, Any]]:
    """Source Settings fields of the settings this block uses."""
    props = _props(element)
    label = str(element.get("id") or eid)
    etype = _type(element)
    out: List[Dict[str, Any]] = []
    for key, (kind, words, choices) in CONFIG_FIELDS.items():
        raw = props.get(key)
        if raw in (None, "") or not exposed(key):
            continue
        if key.startswith("text_effect") and not text_effect(element):
            continue
        if key.startswith("shadow") and not shadow(element):
            continue
        if key.startswith("num_") and etype not in NUMBER_TYPES:
            continue
        if key.startswith("object_") and etype not in ("image", "video"):
            continue
        if key == "text_fit" and (etype not in TEXT_FIT_TYPES or props.get("scroll")):
            continue
        if key == "bar_text" and etype != "progress_bar":
            continue
        value: Any = str(raw)
        row: Dict[str, Any] = {
            "type": kind, "id": f"{eid}_{key}", "label": f"{label} {words}", "value": value,
            "description": f"{words[:1].upper()}{words[1:]} of '{label}'.",
        }
        if choices:
            row["value"] = _choice(raw, choices) or choices[0]
            row["options"] = list(choices)
            row["description"] += _CHOICE_HELP.get(key, "")
        elif kind == "number":
            number = _number(raw)
            if number is None:
                continue
            row.update(value=int(number) if number.is_integer() else number, min=0, max=200)
            row["description"] = f"{words[:1].upper()}{words[1:]} of '{label}' (pixels)."
        elif key == "num_decimals":
            row["description"] = f"Numbers after the point in '{label}', 0 to 6. Empty: as they are."
        elif key == "bar_text":
            row["description"] = f"Text on '{label}'. {{value}}, {{max}}, {{left}} and {{percent}} are replaced."
        out.append(row)
    return out
