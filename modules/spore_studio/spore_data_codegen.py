#!/usr/bin/env python3
# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""
Compile Spore Studio counters, data displays, and dynamic control listeners.
"""

from __future__ import annotations

import json
import os
import re
from typing import Any, Dict, List, Optional, Set, Tuple

from .data_source_registry import ALERT_PAYLOAD_KEYS, CHAT_PAYLOAD_KEYS
from .behavior_blocks import _compile_twitch_emit_iife, _js_string, _js_value
from .block_style import SLIDE_DISTANCES, SLIDE_SIDES
from .data_feed_registry import (
    effective_feeds,
    runtime_output_table,
    streamdeck_key_event,
    twitch_request_id,
)


_DATA_RUNTIME_BEGIN = "// SPORE_STUDIO:data-runtime-begin"
_DATA_RUNTIME_END = "// SPORE_STUDIO:data-runtime-end"


def load_feed_core_js() -> str:
    """The shared feed core (formulas, filters, text) the editor also loads."""
    return _load_shared_js("spore_feed_core.js")


def load_time_core_js() -> str:
    """The shared time core (clock and timer text, countdown targets) the editor also loads."""
    return _load_shared_js("spore_time_core.js")


def _load_shared_js(name: str) -> str:
    from ..path_utils import get_assets_path

    path = os.path.join(get_assets_path(), "default_assets", "spore_studio", name)
    try:
        with open(path, "r", encoding="utf-8") as fh:
            return fh.read().strip()
    except OSError:
        return ""


def load_block_style_js() -> str:
    """Style settings of blocks (long texts, number formats, slides) the editor also loads."""
    from ..path_utils import get_assets_path

    path = os.path.join(get_assets_path(), "default_assets", "spore_studio", "block_style.js")
    try:
        with open(path, "r", encoding="utf-8") as fh:
            return fh.read().strip()
    except OSError:
        return ""


def load_data_runtime_js() -> str:
    """The overlay runtime: the scripts shared with the editor, then the boilerplate data runtime."""
    from ..path_utils import get_template_path

    path = os.path.join(get_template_path("_boilerplates"), "spore_data_runtime.js")
    try:
        with open(path, "r", encoding="utf-8") as fh:
            runtime = fh.read().strip()
    except OSError:
        return ""
    parts = (load_feed_core_js(), load_time_core_js(), load_block_style_js(), runtime)
    return "\n".join(part for part in parts if part)


# Saved overlays keep their own copy of the boilerplate helpers (outside the
# generated blocks), so fixes to those helpers are carried over on each compile.
_OLD_SHOW_DELAY_RE = re.compile(
    r"(?P<i>[ \t]*)el\.removeAttribute\('data-spore-hidden'\);(?P<nl>\r?\n)"
    r"[ \t]*var cfg = sporeReadAnimConfig\(el, override\);\r?\n"
    r"[ \t]*var run = function \(\) \{ sporeAnimateIn\(el, override, null\); \};\r?\n"
    r"[ \t]*if \(cfg\.delayMs > 0\) \{\r?\n"
    r"[ \t]*setTimeout\(run, cfg\.delayMs\);\r?\n"
    r"[ \t]*\} else \{\r?\n"
    r"[ \t]*run\(\);\r?\n"
    r"[ \t]*\}"
)
_NEW_SHOW_DELAY = (
    "var cfg = sporeReadAnimConfig(el, override);",
    "var showToken = el._sporeVisToken;",
    "/* Laid out at once but invisible until the entrance delay ends. */",
    "el.style.visibility = cfg.delayMs > 0 ? 'hidden' : '';",
    "el.removeAttribute('data-spore-hidden');",
    "var run = function () {",
    "    if (el._sporeVisToken !== showToken) {",
    "        /* A hide or a newer show took over. */",
    "        if (el.getAttribute('data-spore-hidden') === 'true') { el.style.visibility = ''; }",
    "        return;",
    "    }",
    "    el.style.visibility = '';",
    "    sporeAnimateIn(el, override, null);",
    "};",
    "if (cfg.delayMs > 0) {",
    "    setTimeout(run, cfg.delayMs);",
    "} else {",
    "    run();",
    "}",
)
_OLD_VIDEO_VISUAL_RE = re.compile(
    r"(\.spore-element > \.spore-video-visual \{[^}]*?object-fit: cover;)(\r?\n)([ \t]*)\}"
)
# Queue overlays held an alert for 0 s when its payload said duration 0 (an alert with no
# Alerts-tab settings); 0 means "not set", so the template's Duration applies.
_OLD_QUEUE_HOLD_RE = re.compile(
    r"(?P<i>[ \t]*)var hold = sporeQueueDuration;(?P<nl>\r?\n)"
    r"[ \t]*if \(data && data\.duration != null && data\.duration !== ''\) \{\r?\n"
    r"[ \t]*var parsedHold = parseFloat\(data\.duration\);\r?\n"
    r"[ \t]*if \(!isNaN\(parsedHold\)\) \{ hold = parsedHold; \}\r?\n"
    r"[ \t]*\}\r?\n"
    r"[ \t]*if \(typeof hold !== 'number' \|\| isNaN\(hold\) \|\| hold < 0\) \{ hold = 5; \}"
)
_NEW_QUEUE_HOLD = (
    "/* The alert's own duration wins. 0, blank or missing means \"not set\" (as the",
    "   server and the main alerts overlay read it), so this template's Duration",
    "   applies, then 5 seconds. */",
    "var hold = parseFloat(data && data.duration);",
    "if (!(hold > 0 && isFinite(hold))) { hold = parseFloat(sporeQueueDuration); }",
    "if (!(hold > 0 && isFinite(hold))) { hold = 5; }",
)
_OLD_QUEUE_HEADER = (
    "Alert system: queue (next_alert + local timing; emit alert_complete in user JS if you "
    "use the server alert queue)"
)
_NEW_QUEUE_HEADER = (
    "Alert system: queue (plays next_alert one at a time, each for the alert's duration or this "
    "template's Duration; as a queue holder it sends alert_playing/alert_progress/alert_complete itself)"
)


def _new_queue_hold(match: "re.Match[str]") -> str:
    indent, nl = match.group("i"), match.group("nl")
    return nl.join(indent + line for line in _NEW_QUEUE_HOLD)


def _new_show_delay(match: "re.Match[str]") -> str:
    indent, nl = match.group("i"), match.group("nl")
    return nl.join(indent + line for line in _NEW_SHOW_DELAY)


def _new_video_visual(match: "re.Match[str]") -> str:
    head, nl, indent = match.group(1), match.group(2), match.group(3)
    if "border-radius" in head:
        return match.group(0)
    return head + nl + indent + "    border-radius: inherit;" + nl + indent + "}"


def upgrade_boilerplate_helpers(html: str) -> str:
    """Bring an overlay's copied show/animation helpers up to the current boilerplate.

    - An entrance delay keeps the element invisible until the delay ends (it used to
      show at once, then blink when the entrance animation started).
    - An animation length of 0 ms means no animation instead of the 300 ms default.
    - A video's picture follows the block's rounded corners.
    - A queue overlay treats an alert duration of 0 (or blank) as "not set" and holds for
      its own Duration, and its header no longer says to send alert_complete yourself.
    """
    html = html.replace(_OLD_QUEUE_HEADER, _NEW_QUEUE_HEADER)
    html = _OLD_QUEUE_HOLD_RE.sub(_new_queue_hold, html)
    html = html.replace(
        "var ms = Math.max(0, cfg.animInMs || 300);",
        "var ms = cfg.animInMs == null ? 300 : Math.max(0, cfg.animInMs);",
    ).replace(
        "var ms = Math.max(0, cfg.animOutMs || 300);",
        "var ms = cfg.animOutMs == null ? 300 : Math.max(0, cfg.animOutMs);",
    )
    html = _OLD_SHOW_DELAY_RE.sub(_new_show_delay, html)
    return _OLD_VIDEO_VISUAL_RE.sub(_new_video_visual, html)


def inject_data_runtime_block(html: str) -> str:
    """Ensure boilerplate contains the shared data-runtime script block.

    Also brings the rest of the overlay's copy of the boilerplate up to date: the whole shell
    (upgrade_shell), then single helpers in a shell that was changed too much for that.
    """
    from .shell_upgrade import upgrade_shell
    from .template_codegen import html_alert_system

    html = upgrade_boilerplate_helpers(upgrade_shell(html, html_alert_system(html)))
    runtime = load_data_runtime_js()
    if not runtime:
        return html
    pattern = re.compile(
        re.escape(_DATA_RUNTIME_BEGIN) + r"[\s\S]*?" + re.escape(_DATA_RUNTIME_END),
        re.MULTILINE,
    )
    replacement = _DATA_RUNTIME_BEGIN + "\n" + runtime + "\n" + _DATA_RUNTIME_END
    match = pattern.search(html)
    if match:
        return html[: match.start()] + replacement + html[match.end() :]
    # Insert before auto-begin if markers missing (legacy boilerplate).
    auto = "// SPORE_STUDIO:auto-begin"
    if auto in html:
        return html.replace(auto, replacement + "\n\n        " + auto, 1)
    return html


def _slugify_id(value: str) -> str:
    value = re.sub(r"[^A-Za-z0-9_-]+", "_", str(value or ""))
    return value.strip("_") or "el"


DESIGN_CANVAS_MIN_PX = 50


def counter_format_config_id(element_id: str) -> str:
    """Public JSON / Jinja id for a counter or data-display format string."""
    return f"{_slugify_id(element_id)}_format"


def counter_image_default_src_id(element_id: str) -> str:
    return f"{_slugify_id(element_id)}_counter_default_src"


def counter_image_range_min_id(element_id: str, index: int) -> str:
    return f"{_slugify_id(element_id)}_range_{index}_min"


def counter_image_range_max_id(element_id: str, index: int) -> str:
    return f"{_slugify_id(element_id)}_range_{index}_max"


def counter_image_range_src_id(element_id: str, index: int) -> str:
    return f"{_slugify_id(element_id)}_range_{index}_src"


def progress_bar_max_config_id(element_id: str) -> str:
    return f"{_slugify_id(element_id)}_max"


def progress_bar_max_kind_config_id(element_id: str) -> str:
    return f"{_slugify_id(element_id)}_max_kind"


# Settings a Timer got later. They are written only for a timer that has them, so an overlay
# saved before compiles to the page it always was.
TIMER_EXTRA_KEYS = ("until_time", "until_date", "stay_hours", "at_zero", "zero_text", "remember")
TIMER_MODES = ("count_down", "count_up", "to_time", "to_date")


def timer_extra_default(props: Dict[str, Any], key: str) -> Any:
    """A later Timer setting as the overlay reads it."""
    value = props.get(key)
    if key == "remember":
        return bool(value)
    if key == "stay_hours":
        return min(23, _nonneg_int(value, 4))
    text = str(value if value is not None else "")
    if key == "at_zero":
        return text if text in ("text", "hide") else "stay"
    return text if key == "zero_text" else text.strip()


def timer_config_ids(element_id: str) -> Dict[str, str]:
    """Public JSON / Jinja ids and socket suffixes for one timer element."""
    slug = _slugify_id(element_id)
    return {
        "mode": f"{slug}_mode",
        "start_seconds": f"{slug}_start_seconds",
        "limit_seconds": f"{slug}_limit_seconds",
        "auto_start": f"{slug}_auto_start",
        "end_scene": f"{slug}_end_scene",
        **{key: f"{slug}_{key}" for key in TIMER_EXTRA_KEYS},
        "format": counter_format_config_id(slug),
    }


def timer_control_event(element_id: str, operation: str) -> str:
    """Socket suffix for a timer start, pause, or reset event."""
    op = str(operation or "start").strip().lower()
    if op not in ("start", "pause", "reset"):
        op = "start"
    return f"{_slugify_id(element_id)}_{op}"


# Control handlers the overlay runtime has nothing to run for: the socket event itself is
# the output (Advanced JS listens for it). A listener would only re-emit the same event,
# which the server broadcasts back to every overlay, forever.
_CONTROL_NO_OVERLAY_HANDLER = {"template_socket", "set_config_value"}

# A setting the runtime needs before it can act; without it the control is skipped.
_CONTROL_REQUIRED_PARAM = {
    "element_show": "element_id",
    "element_hide": "element_id",
    "element_toggle": "element_id",
    "twitch_api_request": "endpoint",
    "websocket_emit": "event_name",
}


def control_base_payload(ctrl: Dict[str, Any], handler_action: str) -> Optional[Dict[str, Any]]:
    """Payload a dynamic control's overlay listener starts from, or None when the overlay
    has nothing to run for it.

    Built from the control's ``data`` plus the settings its action declares in the control
    action registry (stored on the control itself, e.g. ``element_id``)."""
    from .control_action_registry import get_control_action

    spec = get_control_action(handler_action)
    if not spec or spec.get("handler") in _CONTROL_NO_OVERLAY_HANDLER:
        return None
    ctype = str(ctrl.get("type") or "")
    if handler_action == "counter_adjust":
        if ctype == "counter_control":
            return {"target_counter_id": ctrl.get("target_counter_id") or ""}
        delta = ctrl.get("delta")
        return {
            "target_counter_id": ctrl.get("target_counter_id") or "",
            "operation": ctrl.get("operation") or "increment",
            "delta": delta if isinstance(delta, dict) else {"kind": "fixed", "value": 1},
        }
    if ctype in ("text_input", "number_input", "slider"):
        payload: Dict[str, Any] = {"value": "{{value}}"}
    else:
        payload = dict(ctrl["data"]) if isinstance(ctrl.get("data"), dict) else {}
    for param in spec.get("params") or []:
        key = str(param.get("key") or "")
        value = ctrl.get(key) if key else None
        if value is None or value == "":
            if not key or key in payload or "default" not in param:
                continue
            value = param["default"]
        payload[key] = value
    if handler_action == "websocket_emit" and "payload" not in payload:
        raw = ctrl.get("payload_json")  # older controls kept the payload as JSON text
        if isinstance(raw, str) and raw.strip():
            try:
                parsed = json.loads(raw)
            except ValueError:
                parsed = None
            if isinstance(parsed, dict):
                payload["payload"] = parsed
    required = _CONTROL_REQUIRED_PARAM.get(handler_action)
    if required and payload.get(required) in (None, ""):
        return None
    return payload


def _nonneg_int(value: Any, default: int) -> int:
    try:
        return max(0, int(float(value)))
    except (TypeError, ValueError, OverflowError):
        return default


def clock_timezone(props: Dict[str, Any] | None) -> str:
    """Whose time a clock shows: this computer's, UTC (with an offset) or a named zone's."""
    zone = str((props or {}).get("timezone") or "local").strip().lower()
    return zone if zone in ("local", "utc", "offset", "named") else "local"


def timer_mode(props: Dict[str, Any] | None) -> str:
    mode = str((props or {}).get("mode") or "count_down").strip().lower()
    if mode not in TIMER_MODES:
        return "count_down"
    return mode


def timer_start_seconds(props: Dict[str, Any] | None) -> int:
    """Countdown start. Older models store this as ``duration_seconds``."""
    props = props or {}
    if props.get("start_seconds") is not None:
        return _nonneg_int(props.get("start_seconds"), 300)
    return _nonneg_int(props.get("duration_seconds", 300), 300)


def timer_limit_seconds(props: Dict[str, Any] | None) -> int:
    """Count-up stop point. ``0`` means the timer does not stop."""
    props = props or {}
    if props.get("limit_seconds") is None:
        return 0
    return _nonneg_int(props.get("limit_seconds"), 0)


def timer_format(props: Dict[str, Any] | None) -> str:
    fmt = str((props or {}).get("format") or "{mm}:{ss}").strip()
    return fmt or "{mm}:{ss}"


def build_timer_connector_actions(
    elements: List[Dict[str, Any]],
) -> Dict[str, Any]:
    """Connector Template Control entries for each timer: start, pause, reset."""
    actions: Dict[str, Any] = {}
    for el in _collect_timers(elements):
        raw = str(el.get("id") or "timer")
        label = raw or "timer"
        for op, title in (("start", "Start"), ("pause", "Pause"), ("reset", "Reset")):
            aid = timer_control_event(raw, op)
            actions[aid] = {
                "action_name": f"{title} {label}",
                "trigger": aid,
                "elements": [],
            }
    return actions


def _jinja_tojson_default(var_name: str, default: Any) -> str:
    """Jinja expression embedded in generated JS (resolved at HTML render)."""
    return f"{{{{ {var_name}|default({json.dumps(default)})|tojson }}}}"


def _is_counter_element(el: Dict[str, Any]) -> bool:
    etype = str(el.get("type") or "").lower()
    if etype == "counter":
        return isinstance(el.get("counter"), dict)
    if etype in ("text", "marquee") and (el.get("text_mode") or "static") == "counter":
        return isinstance(el.get("counter"), dict)
    return False


def _is_display_element(el: Dict[str, Any]) -> bool:
    etype = str(el.get("type") or "").lower()
    if etype == "data_display":
        return isinstance(el.get("data_display"), dict) or True
    if etype in ("text", "marquee") and (el.get("text_mode") or "static") == "data_display":
        return isinstance(el.get("data_display"), dict)
    return False


def normalize_progressive_goals(goals: Any) -> List[float]:
    """Keep goal order, raise any goal that sits below the one before it, drop duplicates."""
    cleaned: List[float] = []
    for raw in goals or []:
        if isinstance(raw, bool):
            continue
        try:
            number = float(raw)
        except (TypeError, ValueError):
            continue
        if cleaned and number < cleaned[-1]:
            number = cleaned[-1]
        if cleaned and number == cleaned[-1]:
            continue
        cleaned.append(int(number) if number == int(number) else number)
    return cleaned


def progressive_goal_state(
    value: Any,
    goals: Any,
    min_bound: Any = None,
) -> Optional[Dict[str, Any]]:
    """
    Active goal and clamps for a progressive counter.

    The active goal is the first goal strictly above ``value``, or the last
    goal once that value has been reached. The floor is the previous goal
    (or ``min_bound`` before the first goal). The ceiling is the last goal.
    """
    cleaned = normalize_progressive_goals(goals)
    if not cleaned:
        return None
    try:
        current = float(value)
    except (TypeError, ValueError):
        current = 0.0
    if isinstance(value, bool):
        current = 0.0
    floor: Optional[float] = None
    if min_bound not in (None, ""):
        try:
            floor = float(min_bound)
        except (TypeError, ValueError):
            floor = None
    if floor is not None and current < floor:
        current = floor
    ceiling = cleaned[-1]
    if current > ceiling:
        current = ceiling
    active_index = len(cleaned) - 1
    for index, goal in enumerate(cleaned):
        if goal > current:
            active_index = index
            break
    if active_index > 0:
        floor = cleaned[active_index - 1]
    active = cleaned[active_index]

    def _num(number: Optional[float]) -> Optional[float]:
        if number is None:
            return None
        return int(number) if number == int(number) else number

    return {
        "value": _num(current),
        "goals": cleaned,
        "floor": _num(floor),
        "ceiling": _num(ceiling),
        "active_goal": _num(active),
        "active_index": active_index,
    }


def _counter_cfg_by_id(
    elements: List[Dict[str, Any]], counter_id: str
) -> Optional[Dict[str, Any]]:
    want = _slugify_id(counter_id)
    if not want:
        return None
    for el, cfg in _collect_counters(elements):
        cid = _slugify_id(str(cfg.get("counter_id") or el.get("id") or ""))
        if cid == want:
            return cfg
    return None


_TRANSFORM_PROPERTIES = frozenset(
    {"scale", "translate_x", "translate_y", "rotate", "skew_x", "skew_y"}
)


def _normalize_transform_rule(raw: Any) -> Optional[Dict[str, Any]]:
    """One continuous map from a data-panel value onto a CSS transform property."""
    if not isinstance(raw, dict):
        return None
    prop = str(raw.get("property") or "scale").strip()
    if prop not in _TRANSFORM_PROPERTIES:
        return None
    source = raw.get("source") if isinstance(raw.get("source"), dict) else {}

    def _num(key: str, default: float) -> float:
        try:
            if raw.get(key) in (None, ""):
                return default
            number = float(raw.get(key))
        except (TypeError, ValueError):
            return default
        return int(number) if number == int(number) else number

    origin = str(raw.get("origin") or "center").strip() or "center"
    return {
        "id": str(raw.get("id") or ""),
        "enabled": raw.get("enabled") is not False,
        "property": prop,
        "source": source,
        "in_min": _num("in_min", 0),
        "in_max": _num("in_max", 100),
        "out_min": _num("out_min", 0),
        "out_max": _num("out_max", 1),
        "origin": origin,
    }


def _compile_transform_table(model: Dict[str, Any], elements: List[Dict[str, Any]]) -> str:
    canvas: List[Dict[str, Any]] = []
    for raw in model.get("canvas_transforms") or []:
        rule = _normalize_transform_rule(raw)
        if rule:
            canvas.append(rule)
    by_element: Dict[str, List[Dict[str, Any]]] = {}
    for el in elements or []:
        if not isinstance(el, dict) or not el.get("id"):
            continue
        rules: List[Dict[str, Any]] = []
        for raw in el.get("transforms") or []:
            rule = _normalize_transform_rule(raw)
            if rule:
                rules.append(rule)
        if rules:
            by_element[str(el.get("id"))] = rules
    if not canvas and not by_element:
        return ""
    table = {"canvas": canvas, "elements": by_element}
    return (
        "window.__sporeTransforms = " + _js_value(table) + ";\n"
        "if (typeof sporeInitTransforms === 'function') { sporeInitTransforms(); }"
    )


def _collect_counters(elements: List[Dict[str, Any]]) -> List[Tuple[Dict[str, Any], Dict[str, Any]]]:
    out: List[Tuple[Dict[str, Any], Dict[str, Any]]] = []
    for el in elements or []:
        if not isinstance(el, dict) or not _is_counter_element(el):
            continue
        cfg = el.get("counter")
        if not isinstance(cfg, dict):
            cfg = {}
            el["counter"] = cfg
        out.append((el, cfg))
    return out


def _collect_counter_images(
    elements: List[Dict[str, Any]],
) -> List[Tuple[Dict[str, Any], Dict[str, Any]]]:
    out: List[Tuple[Dict[str, Any], Dict[str, Any]]] = []
    for el in elements or []:
        if not isinstance(el, dict) or (el.get("type") or "").lower() != "image":
            continue
        if str(el.get("src_mode") or "static").strip().lower() != "from_counter":
            continue
        cs = el.get("counter_src")
        if not isinstance(cs, dict):
            continue
        out.append((el, cs))
    return out


def _collect_progress_bars(
    elements: List[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    for el in elements or []:
        if not isinstance(el, dict) or (el.get("type") or "").lower() != "progress_bar":
            continue
        # A bar with no counter is filled by rules, which need its own max and near-goal effect.
        out.append(el)
    return out


def _collect_clocks(elements: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    for el in elements or []:
        if not isinstance(el, dict) or (el.get("type") or "").lower() != "clock":
            continue
        out.append(el)
    return out


def _collect_timers(elements: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    for el in elements or []:
        if not isinstance(el, dict) or (el.get("type") or "").lower() != "timer":
            continue
        out.append(el)
    return out


def _collect_displays(elements: List[Dict[str, Any]]) -> List[Tuple[Dict[str, Any], Dict[str, Any]]]:
    out: List[Tuple[Dict[str, Any], Dict[str, Any]]] = []
    for el in elements or []:
        if not isinstance(el, dict) or not _is_display_element(el):
            continue
        cfg = el.get("data_display")
        if not isinstance(cfg, dict):
            cfg = {}
            el["data_display"] = cfg
        out.append((el, cfg))
    return out


def _counter_image_transition_meta(el: Dict[str, Any]) -> Dict[str, Any] | None:
    """Normalize counter range image transition settings for runtime JS."""
    tr = el.get("counter_image_transition")
    if not isinstance(tr, dict) or not tr.get("enabled"):
        return None
    atype = str(tr.get("type") or "fade").strip().lower()
    allowed = ("slide", "fade", "crossfade", "bounce", "roll")
    if atype not in allowed:
        atype = "fade"
    try:
        dur = max(0, int(float(tr.get("duration_ms", 400))))
    except (TypeError, ValueError, OverflowError):
        dur = 400
    return {
        "enabled": True,
        "type": atype,
        "duration_ms": dur,
        "easing": str(tr.get("easing") or "ease-out"),
    }


def _value_animation_meta(el: Dict[str, Any]) -> Dict[str, Any] | None:
    """Normalize value-change animation settings for runtime JS."""
    va = el.get("value_animation")
    if not isinstance(va, dict) or not va.get("enabled"):
        return None
    try:
        dur = max(0, int(float(va.get("duration_ms", 500))))
    except (TypeError, ValueError, OverflowError):
        dur = 500
    atype = str(va.get("type") or "fade-in").strip()
    if atype not in ("tick_up", "fade-in", "slide-in", "bounce"):
        atype = "fade-in"
    meta: Dict[str, Any] = {
        "enabled": True,
        "type": atype,
        "duration_ms": dur,
        "easing": str(va.get("easing") or "ease-out"),
        "pulse": bool(va.get("pulse")),
    }
    side, distance = str(va.get("side") or ""), str(va.get("distance") or "")
    if atype == "slide-in" and (side in SLIDE_SIDES or distance in ("long", "off")):
        meta["side"] = side if side in SLIDE_SIDES else ""
        meta["distance"] = distance if distance in SLIDE_DISTANCES else "short"
    return meta


def _counter_ids_unique(elements: List[Dict[str, Any]]) -> Dict[str, str]:
    """Map counter_id -> element id."""
    mapping: Dict[str, str] = {}
    for el, cfg in _collect_counters(elements):
        cid = _slugify_id(str(cfg.get("counter_id") or el.get("id") or "counter"))
        mapping[cid] = str(el.get("id") or "")
    return mapping


_MIGRATED_RULE_ID = re.compile(r"^rule\d+(?:_\d+)?$")


def _row_template_feed_index(feeds: List[Dict[str, Any]]) -> int:
    """Which of a list's feeds has the row template Source Settings can edit.

    The list's own first feed, after the old rules converted in front of it (they add rows
    with the list's row template, not their own text).
    """
    index = 0
    while index < len(feeds) and _MIGRATED_RULE_ID.match(str(feeds[index].get("id") or "")) and not any(
        a.get("target") == "list_add" and (a.get("options") or {}).get("row_from", "value") != "list"
        for a in feeds[index].get("actions") or []
    ):
        index += 1
    return index


def compile_spore_data_features(model: Dict[str, Any]) -> str:
    """
    Return JS appended inside the auto block: counter init, rules, displays,
    dynamic control listeners, payload key maps.
    """
    template_name = str(model.get("template_name") or "untitled")
    elements = model.get("elements") or []
    lines: List[str] = []

    lines.append("window.__sporeAlertPayloadKeys = " + _js_value(ALERT_PAYLOAD_KEYS) + ";")
    lines.append("window.__sporeChatPayloadKeys = " + _js_value(CHAT_PAYLOAD_KEYS) + ";")
    lines.append("window.__sporeTemplateName = " + _js_string(template_name) + ";")
    # Feeds listening to both alert events use the one this overlay's alert system gets.
    alert_system = "instant" if str(model.get("alert_system") or "queue") == "instant" else "queue"
    lines.append("window.__sporeAlertSystem = " + _js_string(alert_system) + ";")
    # Before anything renders text (counters hydrate below), so scrolling copies and
    # [[highlights]] survive the first paint.
    lines.append("if (typeof sporePatchSetText === 'function') { sporePatchSetText(); }")

    counter_images = _collect_counter_images(elements)
    if counter_images:
        lines.append("window.__sporeCounterImages = window.__sporeCounterImages || [];")
        for el, cs in counter_images:
            eid_slug = _slugify_id(str(el.get("id") or ""))
            eid = str(el.get("id") or "")
            cid = _slugify_id(str(cs.get("counter_id") or ""))
            default_default = str(
                cs.get("default_src")
                or (el.get("props") or {}).get("src")
                or ""
            )
            default_var = counter_image_default_src_id(eid_slug)
            range_parts: List[str] = []
            # The Source Settings fields (template_codegen) are numbered by row, empty rows included.
            for range_index, row in enumerate(cs.get("ranges") or []):
                if not isinstance(row, dict):
                    continue
                try:
                    lo = int(float(row.get("min", 0)))
                except (TypeError, ValueError, OverflowError):
                    lo = 0
                try:
                    hi = int(float(row.get("max", lo)))
                except (TypeError, ValueError, OverflowError):
                    hi = lo
                src = str(row.get("src") or "").strip()
                min_js = _jinja_tojson_default(counter_image_range_min_id(eid_slug, range_index), lo)
                max_js = _jinja_tojson_default(counter_image_range_max_id(eid_slug, range_index), hi)
                src_js = _jinja_tojson_default(counter_image_range_src_id(eid_slug, range_index), src)
                # A range without an image is skipped by the overlay until Source Settings gives it one.
                range_parts.append(f'{{"min": {min_js}, "max": {max_js}, "src": {src_js}}}')
            ranges_js = ", ".join(range_parts)
            tr_meta = _counter_image_transition_meta(el)
            tr_js = (
                f', "range_transition": {_js_value(tr_meta)}'
                if tr_meta
                else ""
            )
            lines.append(
                "window.__sporeCounterImages.push({"
                f'"elementId": {_js_string(eid)}, '
                f'"counter_id": {_js_string(cid)}, '
                f'"default_src": {_jinja_tojson_default(default_var, default_default)}, '
                f'"ranges": [{ranges_js}]'
                f"{tr_js}"
                "});"
            )

    progress_bars = _collect_progress_bars(elements)
    if progress_bars:
        lines.append("window.__sporeProgressBars = window.__sporeProgressBars || [];")
        for el in progress_bars:
            eid_slug = _slugify_id(str(el.get("id") or ""))
            eid = str(el.get("id") or "")
            ps = el.get("progress_source") if isinstance(el.get("progress_source"), dict) else {}
            props = el.get("props") if isinstance(el.get("props"), dict) else {}
            cid = _slugify_id(str(ps["counter_id"])) if str(ps.get("counter_id") or "").strip() else ""
            max_kind = str(ps.get("max_kind") or "fixed").strip().lower()
            if max_kind not in ("fixed", "counter"):
                max_kind = "fixed"
            max_counter_id = _slugify_id(str(ps.get("max_counter_id") or ""))
            # Source Settings can switch the max kind; "counter" needs a max counter to read.
            max_kind_js = (
                _jinja_tojson_default(progress_bar_max_kind_config_id(eid_slug), max_kind)
                if str(ps.get("max_counter_id") or "").strip()
                else _js_string(max_kind)
            )
            try:
                max_default = int(float(ps.get("max", 100)))
            except (TypeError, ValueError, OverflowError):
                max_default = 100
            max_var = progress_bar_max_config_id(eid_slug)
            try:
                threshold = int(float(props.get("near_goal_threshold", 90)))
            except (TypeError, ValueError, OverflowError):
                threshold = 90
            threshold = max(0, min(100, threshold))
            threshold_var = f"{eid_slug}_near_goal_threshold"
            effect = str(props.get("near_goal_effect") or "none").strip().lower()
            if effect not in ("none", "pulse", "shimmer", "scroll"):
                effect = "pulse" if props.get("near_goal_pulse") else "none"
            effect_var = f"{eid_slug}_near_goal_effect"
            follow_goals = False
            if max_kind != "counter":
                bound = _counter_cfg_by_id(elements, cid)
                if (
                    isinstance(bound, dict)
                    and bound.get("progressive")
                    and normalize_progressive_goals(bound.get("goals"))
                ):
                    follow_goals = True
            lines.append(
                "window.__sporeProgressBars.push({"
                f'"elementId": {_js_string(eid)}, '
                f'"counter_id": {_js_string(cid)}, '
                f'"max_kind": {max_kind_js}, '
                f'"max": {_jinja_tojson_default(max_var, max_default)}, '
                f'"max_counter_id": {_js_string(max_counter_id)}, '
                f'"follow_counter_goals": {str(follow_goals).lower()}, '
                f'"near_goal_threshold": {_jinja_tojson_default(threshold_var, threshold)}, '
                f'"near_goal_effect": {_jinja_tojson_default(effect_var, effect)}'
                "});"
            )
        if not _collect_counters(elements):
            lines.append(
                "if (typeof sporeUpdateAllProgressBars === 'function') { "
                "sporeUpdateAllProgressBars(); }"
            )

    # Counter metadata registration
    for el, cfg in _collect_counters(elements):
        eid = str(el.get("id") or "")
        cid = _slugify_id(str(cfg.get("counter_id") or eid or "counter"))
        db_path = str(cfg.get("database_path") or f"{template_name}/counters").strip()
        db_key = str(cfg.get("database_key") or cid).strip()
        fmt_default = str(cfg.get("format") or "{value}")
        fmt_var = counter_format_config_id(_slugify_id(eid))
        goals = normalize_progressive_goals(cfg.get("goals"))
        progressive = bool(cfg.get("progressive")) and bool(goals)
        meta: Dict[str, Any] = {
            "elementId": eid,
            "counter_id": cid,
            "initial_value": cfg.get("initial_value", 0),
            "min": cfg.get("min"),
            "max": None if progressive else cfg.get("max"),
            "persist": bool(cfg.get("persist")),
            "database_path": db_path,
            "database_key": db_key,
        }
        if progressive:
            meta["progressive"] = True
            meta["goals"] = goals
        va_meta = _value_animation_meta(el)
        if va_meta:
            meta["value_animation"] = va_meta
        lines.append(
            f"window.__sporeCounterMeta[{_js_string(cid)}] = Object.assign("
            f"{_js_value(meta)}, "
            f'{{"format": {_jinja_tojson_default(fmt_var, fmt_default)}}});'
        )

    if _collect_counters(elements):
        cid_list = [
            _slugify_id(str(cfg.get("counter_id") or el.get("id") or "counter"))
            for el, cfg in _collect_counters(elements)
        ]
        lines.append("(function () {")
        lines.append("    var __ids = " + _js_value(cid_list) + ";")
        lines.append("    var __i = 0;")
        lines.append("    function __next() {")
        lines.append("        if (__i >= __ids.length) {")
        lines.append(
            "            if (typeof sporeUpdateAllProgressBars === 'function') { "
            "sporeUpdateAllProgressBars(); }"
        )
        lines.append("            return;")
        lines.append("        }")
        lines.append("        var __c = __ids[__i++];")
        lines.append("        sporeCounterHydrate(__c, __next);")
        lines.append("    }")
        lines.append("    __next();")
        lines.append("})();")

    # Old counter rules are turned into data feeds before compiling (migrate_counter_rules).

    # Unified data feeds (every block). Computed first so data displays know
    # whether a feed now drives them.
    feeds_by_element: Dict[str, List[Dict[str, Any]]] = {}
    for fel in elements:
        if isinstance(fel, dict) and fel.get("id"):
            feeds_by_element[str(fel["id"])] = effective_feeds(fel)

    def _display_has_feed(element_id: str) -> bool:
        # A "Set the text" with its own text writes it straight in (like old rules did); only
        # one that uses the Value step's text takes the display over.
        return any(
            f.get("enabled") and any(
                a.get("target") == "set_text" and not a.get("text") for a in f.get("actions") or []
            )
            for f in feeds_by_element.get(element_id, [])
        )

    # Data displays
    display_events: Set[str] = set()
    for idx, (el, cfg) in enumerate(_collect_displays(elements)):
        eid = str(el.get("id") or "")
        src = cfg.get("source") if isinstance(cfg.get("source"), dict) else {}
        driven_by_feed = _display_has_feed(eid)
        spec = {
            "elementId": eid,
            "source": src,
            "default_text": str(cfg.get("default_text") if cfg.get("default_text") is not None else "—"),
            "refresh_on": [str(ev) for ev in cfg.get("refresh_on") or [] if ev],
        }
        if driven_by_feed:
            spec["feed"] = True
        va_disp = _value_animation_meta(el)
        if va_disp:
            spec["value_animation"] = va_disp
        fmt_default = str(cfg.get("format") or "{value}")
        fmt_var = counter_format_config_id(_slugify_id(eid))
        lines.append(
            f"window.__sporeDataDisplays.push(Object.assign("
            f"{_js_value(spec)}, "
            f'{{"format": {_jinja_tojson_default(fmt_var, fmt_default)}}}));'
        )
        if driven_by_feed:
            continue
        display_events.update(spec["refresh_on"])

    if display_events:
        for ev in sorted(display_events):
            lines.append(
                f"(function () {{\n"
                f"    var __ev = {_js_string(ev)};\n"
                f"    if (typeof socket !== 'undefined' && socket && socket.on) {{\n"
                f"        socket.on(__ev, function (data) {{\n"
                f"            sporeDataDisplayEvent(__ev, data);\n"
                f"        }});\n"
                f"    }}\n"
                f"}})();"
            )

    poll_ms = 0
    for _el, cfg in _collect_displays(elements):
        if _display_has_feed(str(_el.get("id") or "")):
            continue
        try:
            poll_ms = max(poll_ms, int(cfg.get("poll_interval_ms") or 0))
        except (TypeError, ValueError):
            pass
    if poll_ms > 0:
        lines.append(
            f"setInterval(function () {{ sporeLoadStatsCache(); sporeRefreshAllDataDisplays(); }}, {poll_ms});"
        )

    lines.append("if (typeof socket !== 'undefined' && socket && socket.on) {")
    lines.append("    socket.on('connect', function () {")
    lines.append("        sporeLoadStatsCache();")
    lines.append("        sporeRefreshAllDataDisplays();")
    lines.append("    });")
    lines.append("    socket.on('twitch-api-response', function (data) {")
    lines.append("        if (data && data.requestId && !sporeTwitchNotReady(data)) {")
    lines.append("            window.__sporeTwitchCache[data.requestId] = data; }")
    lines.append("        sporeRefreshAllDataDisplays();")
    lines.append("    });")
    lines.append("}")

    # Dynamic controls: one listener per <template>_<action> event. Each control's own
    # settings form its base payload; a Source Controls click names its control
    # (data.control_id), so two controls on one action keep their own settings.
    dc = model.get("dynamic_controls")
    control_groups: Dict[str, Dict[str, Any]] = {}
    if isinstance(dc, dict):
        for ctrl in dc.get("elements") or []:
            if not isinstance(ctrl, dict):
                continue
            action = str(ctrl.get("action") or "").strip()
            if not action:
                continue
            if str(ctrl.get("type") or "") == "timer_control":
                continue
            handler_action = action
            if ctrl.get("type") == "counter_control":
                handler_action = "counter_adjust"
            payload = control_base_payload(ctrl, handler_action)
            if payload is None:
                continue
            ev_name = f"{template_name}_{action}"
            group = control_groups.setdefault(ev_name, {"first": None, "by_id": {}})
            entry = [handler_action, payload]
            if group["first"] is None:
                group["first"] = entry
            cid = str(ctrl.get("id") or "").strip()
            if cid and cid not in group["by_id"]:
                group["by_id"][cid] = entry
    for ev_name, group in control_groups.items():
        lines.append(
            f"(function () {{\n"
            f"    var __tn = {_js_string(template_name)};\n"
            f"    var __first = {_js_value(group['first'])};\n"
            f"    var __byId = {_js_value(group['by_id'])};\n"
            f"    if (typeof socket !== 'undefined' && socket && socket.on) {{\n"
            f"        socket.on({_js_string(ev_name)}, function (data) {{\n"
            f"            var __cid = (data && typeof data === 'object') ? data.control_id : null;\n"
            f"            var __c = __first;\n"
            f"            if (__cid != null && __cid !== '') {{\n"
            f"                __c = __byId.hasOwnProperty(String(__cid)) ? __byId[String(__cid)] : null;\n"
            f"            }}\n"
            f"            if (!__c) {{ return; }}\n"
            f"            var __base = __c[1], __d = {{}};\n"
            f"            for (var k in __base) {{ if (__base.hasOwnProperty(k)) __d[k] = __base[k]; }}\n"
            f"            if (data && typeof data === 'object') {{\n"
            f"                for (var k2 in data) {{ if (data.hasOwnProperty(k2) && k2 !== 'control_id') __d[k2] = data[k2]; }}\n"
            f"            }}\n"
            f"            sporeDispatchControlAction(__c[0], __d, __tn);\n"
            f"        }});\n"
            f"    }}\n"
            f"}})();"
        )

    clocks = _collect_clocks(elements)
    if clocks:
        lines.append("window.__sporeClocks = window.__sporeClocks || [];")
        for el in clocks:
            eid_slug = _slugify_id(str(el.get("id") or ""))
            eid = str(el.get("id") or "")
            props = el.get("props") if isinstance(el.get("props"), dict) else {}
            fmt_default = str(props.get("format") or "HH:mm:ss")
            fmt_var = counter_format_config_id(eid_slug)
            tz = clock_timezone(props)
            try:
                off = int(float(props.get("timezone_offset_minutes", 0)))
            except (TypeError, ValueError, OverflowError):
                off = 0
            lines.append(
                "window.__sporeClocks.push({"
                f'"elementId": {_js_string(eid)}, '
                f'"format": {_jinja_tojson_default(fmt_var, fmt_default)}, '
                f'"timezone": {_js_string(tz)}, '
                f'"timezone_offset_minutes": {off}'
                + "".join(
                    f', "{key}": {_jinja_tojson_default(f"{eid_slug}_{key}", str(props[key]).strip())}'
                    for key in ("timezone_name", "language")
                    if props.get(key)
                )
                + "});"
            )

    timers = _collect_timers(elements)
    if timers:
        lines.append("window.__sporeTimers = window.__sporeTimers || {};")
        for el in timers:
            eid = str(el.get("id") or "")
            props = el.get("props") if isinstance(el.get("props"), dict) else {}
            mode = timer_mode(props)
            start = timer_start_seconds(props)
            limit = timer_limit_seconds(props)
            fmt_default = timer_format(props)
            ids = timer_config_ids(eid)
            auto = bool(props.get("auto_start", True))
            lines.append(
                f"window.__sporeTimers[{_js_string(eid)}] = {{"
                f'"elementId": {_js_string(eid)}, '
                f'"mode": {_jinja_tojson_default(ids["mode"], mode)}, '
                f'"start_seconds": {_jinja_tojson_default(ids["start_seconds"], start)}, '
                f'"limit_seconds": {_jinja_tojson_default(ids["limit_seconds"], limit)}, '
                f'"duration_seconds": {_jinja_tojson_default(ids["start_seconds"], start)}, '
                f'"auto_start": {_jinja_tojson_default(ids["auto_start"], auto)}, '
                f'"format": {_jinja_tojson_default(ids["format"], fmt_default)}, '
                + "".join(
                    f'"{key}": {_jinja_tojson_default(ids[key], timer_extra_default(props, key))}, '
                    for key in TIMER_EXTRA_KEYS
                    if key in props
                )
                + '"running": false, "elapsed": 0, "started_at": null'
                "};"
            )
            slug_start = f"{template_name}_{timer_control_event(eid, 'start')}"
            slug_pause = f"{template_name}_{timer_control_event(eid, 'pause')}"
            slug_reset = f"{template_name}_{timer_control_event(eid, 'reset')}"
            lines.append(
                "(function () {\n"
                f"    var __id = {_js_string(eid)};\n"
                "    function __bind(ev, fn) {\n"
                "        if (typeof socket !== 'undefined' && socket && socket.on) {\n"
                "            socket.on(ev, fn);\n"
                "        }\n"
                "    }\n"
                f"    __bind({_js_string(slug_start)}, function () {{\n"
                "        if (typeof sporeTimerStart === 'function') { sporeTimerStart(__id); }\n"
                "    });\n"
                f"    __bind({_js_string(slug_pause)}, function () {{\n"
                "        if (typeof sporeTimerPause === 'function') { sporeTimerPause(__id); }\n"
                "    });\n"
                f"    __bind({_js_string(slug_reset)}, function () {{\n"
                "        if (typeof sporeTimerReset === 'function') { sporeTimerReset(__id); }\n"
                "    });\n"
                "})();"
            )

    if clocks:
        lines.append("if (typeof sporeInitClocks === 'function') { sporeInitClocks(); }")
    if timers:
        lines.append("if (typeof sporeInitTimers === 'function') { sporeInitTimers(); }")

    feed_rows: List[Dict[str, Any]] = []
    twitch_emits: List[str] = []
    for el in elements:
        if not isinstance(el, dict) or not el.get("id"):
            continue
        eid = str(el["id"])
        etype = str(el.get("type") or "").lower()
        template_index = _row_template_feed_index(feeds_by_element.get(eid, []))
        for fidx, feed in enumerate(feeds_by_element.get(eid, [])):
            if not feed.get("enabled"):
                continue
            source = feed["source"]
            if source.get("kind") == "streamdeck":
                # The key sends its own socket event; the rule listens to it.
                key_event = streamdeck_key_event(model, source.get("streamdeck_action"))
                source = dict(source, events=[key_event] if key_event else [])
            elif source.get("kind") == "twitch_api":
                request_id = twitch_request_id(eid, feed["id"])
                source = dict(source, requestId=request_id)
                emit_js = _compile_twitch_emit_iife({"twitch_api": source.get("twitch_api")}, request_id)
                if emit_js:
                    twitch_emits.append(emit_js)
            row = {
                "elementId": eid,
                "elementType": etype,
                "id": feed["id"],
                "v": feed.get("v", 2),
                "enabled": True,
                "source": source,
                "filters": feed["filters"],
                "value": dict(feed["value"]),
                "actions": feed["actions"],
                "timing": feed["timing"],
            }
            # A list's row template stays editable from Source Settings.
            if (
                etype == "list"
                and fidx == template_index
                and any(a.get("target") == "list_add" for a in feed["actions"])
                and row["value"].get("text")
            ):
                row["value"]["text"] = "__SPORE_ROW_TEMPLATE__"
            feed_rows.append(row)
    feeds_js = _js_value(feed_rows)
    for row in feed_rows:
        if row["value"].get("text") == "__SPORE_ROW_TEMPLATE__":
            original = next(
                f["value"]["text"]
                for f in feeds_by_element[row["elementId"]]
                if f["id"] == row["id"]
            )
            var = f"{_slugify_id(row['elementId'])}_row_template"
            feeds_js = feeds_js.replace(
                '"__SPORE_ROW_TEMPLATE__"',
                _jinja_tojson_default(var, original),
                1,
            )
    lines.append("window.__sporeFeedsCompiled = true;")
    lines.append("window.__sporeFeeds = " + feeds_js + ";")
    lines.append(
        "window.__sporeOutputs = "
        + _js_value(runtime_output_table(elements))
        + ";"
    )

    lines.append("if (typeof sporeInitWidgets === 'function') { sporeInitWidgets(); }")
    # One-shot Twitch API requests for Twitch API rules (their listeners are bound above).
    lines.extend(twitch_emits)
    transform_js = _compile_transform_table(model, elements)
    if transform_js:
        lines.append(transform_js)

    return "\n".join(lines)


def compile_spore_data_css() -> str:
    return ""
