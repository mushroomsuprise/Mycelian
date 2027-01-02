#!/usr/bin/env python3
# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""
Compute minimum overlay duration from a Spore Studio editor model.

Used on save (template_codegen) and mirrored in the editor UI so Duration
can be auto-filled with a floor the user may raise manually.
"""

from __future__ import annotations

import math
from typing import Any, Dict, List, Optional

from . import media_sound

_DEFAULT_DURATION_SECONDS = 5.0
_MIN_FLOOR_SECONDS = 0.1
_MAX_DURATION_SECONDS = 600.0
# Entrance / exit animations (sporeShow / sporeHide) and the emphasis effects an
# element can play after its entrance ("Then play").
ANIM_TYPES = (
    "none", "fade", "slideIn", "slideOut", "scaleIn", "scaleOut",
    "bounce", "typewriter", "flip", "zoom", "spring", "blur",
)
EMPHASIS_TYPES = ("bounce", "pulse", "shake", "wobble", "tada", "flip", "spring", "glow")
# Effects that move to a side; a step can say which one and how far.
SIDED_EMPHASIS = ("bounce", "shake")
_ANIM_TYPES = frozenset(ANIM_TYPES)
_DEFAULT_ANIM_MS = 300
_DEFAULT_EMPHASIS_MS = 600
# "Play an animation" with no length set (behavior_blocks.FLASH_CLASS_DEFAULT_MS).
_DEFAULT_FLASH_MS = 420
# A Confetti block's Duration (s) when unset (template_codegen / spore_data_runtime default).
_DEFAULT_CONFETTI_S = 5.0
_MAX_CHAIN_STEPS = 8


def anim_chain_steps(anims: Any) -> List[Dict[str, Any]]:
    """The element's "Then play" steps, cleaned: ``[{"effect", "ms"}]`` (unknown effects dropped).

    A bounce or shake to another side, or a longer one, also has ``side`` and ``distance``.
    """
    if not isinstance(anims, dict):
        return []
    out: List[Dict[str, Any]] = []
    for row in anims.get("anim_chain") or []:
        if not isinstance(row, dict):
            continue
        effect = str(row.get("effect") or "").strip()
        if effect not in EMPHASIS_TYPES:
            continue
        ms = _coerce_int(row.get("ms"), _DEFAULT_EMPHASIS_MS)
        step: Dict[str, Any] = {"effect": effect, "ms": max(50, min(60000, ms))}
        side = str(row.get("side") or "")
        distance = "long" if row.get("distance") == "long" else "short"
        if effect in SIDED_EMPHASIS and (side in ("left", "right", "top", "bottom") or distance == "long"):
            step.update(side=side if side in ("left", "right", "top", "bottom") else "", distance=distance)
        out.append(step)
        if len(out) >= _MAX_CHAIN_STEPS:
            break
    return out


def _coerce_float(value: Any, default: float = 0.0) -> float:
    if value is None or value == "":
        return default
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _coerce_int(value: Any, default: int = 0) -> int:
    if value is None or value == "":
        return default
    try:
        return int(float(value))
    except (TypeError, ValueError, OverflowError):
        return default


def _anim_ms_for_type(anim_type: str, duration_ms: Any) -> int:
    if anim_type not in _ANIM_TYPES or anim_type == "none":
        return 0
    ms = _coerce_int(duration_ms, _DEFAULT_ANIM_MS)
    return max(0, ms)


def _element_animations_timeline_ms(element: Dict[str, Any]) -> int:
    anims = element.get("animations")
    if not isinstance(anims, dict):
        return 0
    anim_in = str(anims.get("anim_in") or "none").strip()
    anim_out = str(anims.get("anim_out") or "none").strip()
    delay = _coerce_int(anims.get("anim_delay_ms"), 0)
    in_ms = _anim_ms_for_type(anim_in, anims.get("anim_in_ms"))
    out_ms = _anim_ms_for_type(anim_out, anims.get("anim_out_ms"))
    # A looping chain runs while the element shows, so only a one-time chain adds time.
    chain_ms = 0 if anims.get("anim_chain_loop") else sum(s["ms"] for s in anim_chain_steps(anims))
    return max(0, delay) + in_ms + chain_ms + out_ms


def _binding_step_ms(action: str, args: Dict[str, Any], element: Optional[Dict[str, Any]] = None) -> int:
    """How long one action keeps the element busy, as the overlay runs it."""
    args = args or {}
    if action == "show_for":
        seconds = max(0.0, _coerce_float(args.get("seconds", 5), 5.0))
        if not math.isfinite(seconds):
            seconds = 5.0
        anims = (element or {}).get("animations")
        anims = anims if isinstance(anims, dict) else {}
        # sporeShow / sporeHide take the types from the binding ("motion" or unset = the
        # element's Motion tab) and the lengths (and entrance delay) from the element.
        anim_in = _show_for_anim(args.get("anim_in"), anims.get("anim_in"))
        anim_out = _show_for_anim(args.get("anim_out"), anims.get("anim_out"))
        delay = max(0, _coerce_int(anims.get("anim_delay_ms"), 0))
        in_ms = _anim_ms_for_type(anim_in, anims.get("anim_in_ms", _DEFAULT_ANIM_MS))
        out_ms = _anim_ms_for_type(anim_out, anims.get("anim_out_ms", _DEFAULT_ANIM_MS))
        # The hide starts after `seconds` (the entrance runs inside that window),
        # then the exit animation plays.
        return max(int(seconds * 1000), delay + in_ms) + out_ms
    if action == "flash_class":
        return max(0, _coerce_int(args.get("duration_ms"), _DEFAULT_FLASH_MS))
    if action == "confetti_burst":
        # One burst lasts the block's own Duration (spore_data_runtime clamps it to 0.2-60 s).
        props = (element or {}).get("props")
        props = props if isinstance(props, dict) else {}
        seconds = _coerce_float(props.get("duration_s"), _DEFAULT_CONFETTI_S)
        if not math.isfinite(seconds):
            seconds = _DEFAULT_CONFETTI_S
        return int(min(60.0, max(0.2, seconds)) * 1000)
    return 0


def _show_for_anim(rule_value: Any, motion_value: Any) -> str:
    """The animation a show_for plays: its own, else the element's Motion tab one."""
    text = str(rule_value or "").strip()
    if not text or text == "motion":
        text = str(motion_value or "none").strip() or "none"
    return text


def _binding_chain_timeline_ms(binding: Dict[str, Any], element: Optional[Dict[str, Any]] = None) -> int:
    """When the last step of a binding finishes.

    Each chain row starts ``delay_ms`` after the previous step starts (the runtime
    does not wait for a ``show_for`` to finish), so steps can overlap.
    """
    # A rule turned off on the Behavior tab never runs (``enabled: false``).
    if not isinstance(binding, dict) or binding.get("enabled") is False:
        return 0
    end = 0
    start = 0
    action = binding.get("action")
    if action and isinstance(action, str):
        args = binding.get("args")
        args_d: Dict[str, Any] = dict(args) if isinstance(args, dict) else {}
        end = _binding_step_ms(action, args_d, element)
    for row in binding.get("chain") or []:
        if not isinstance(row, dict):
            continue
        delay = _coerce_float(row.get("delay_ms"), 0.0)
        if not math.isfinite(delay):
            delay = 0.0
        start += max(0, int(delay))
        act = row.get("action")
        if not act or not isinstance(act, str):
            continue
        ra = row.get("args")
        args_k: Dict[str, Any] = dict(ra) if isinstance(ra, dict) else {}
        end = max(end, start + _binding_step_ms(act, args_k, element))
    return end


def _feed_timeline_ms(feed: Dict[str, Any], element: Optional[Dict[str, Any]] = None) -> int:
    """When the last action of a rule (feed) finishes.

    The rule waits ``timing.delay_ms``; each action then starts its own ``delay_ms`` after
    the previous action started (like a rule's chain), so actions can overlap.
    """
    if not isinstance(feed, dict) or feed.get("enabled") is False:
        return 0
    timing = feed.get("timing") if isinstance(feed.get("timing"), dict) else {}
    start = max(0, _coerce_int(timing.get("delay_ms"), 0))
    end = 0
    for action in feed.get("actions") or []:
        if not isinstance(action, dict):
            continue
        delay = _coerce_float(action.get("delay_ms"), 0.0)
        if not math.isfinite(delay):
            delay = 0.0
        start += max(0, int(delay))
        target = action.get("target")
        if not target or not isinstance(target, str):
            continue
        opts = action.get("options") if isinstance(action.get("options"), dict) else {}
        end = max(end, start + _binding_step_ms(target, opts, element))
    return end


def _element_bindings_timeline_ms(element: Dict[str, Any]) -> int:
    best = 0
    for binding in element.get("bindings") or []:
        if not isinstance(binding, dict):
            continue
        best = max(best, _binding_chain_timeline_ms(binding, element))
    for feed in element.get("data_feed") or []:
        if isinstance(feed, dict):
            best = max(best, _feed_timeline_ms(feed, element))
    return best


def _element_media_fade_ms(element: Dict[str, Any]) -> int:
    etype = (element.get("type") or "").lower()
    props = element.get("props") or {}
    if etype == "audio":
        # Music that plays by itself isn't part of an alert.
        if props.get("autoplay"):
            return 0
        return (
            _coerce_int(props.get("fade_in_ms"), 0)
            + _coerce_int(props.get("fade_out_ms"), 0)
        )
    if etype == "video":
        return max(
            _coerce_int(props.get("audio_fade_in_ms"), 0)
            + _coerce_int(props.get("audio_fade_out_ms"), 0),
            media_sound.fade_ms(element),
        )
    return 0


def element_timeline_ms(element: Dict[str, Any]) -> int:
    """Longest single-path timeline for one element, in milliseconds."""
    if not isinstance(element, dict):
        return 0
    return max(
        _element_animations_timeline_ms(element),
        _element_bindings_timeline_ms(element),
        _element_media_fade_ms(element),
    )


def compute_min_duration_seconds(model: Dict[str, Any]) -> float:
    """
    Minimum template duration in seconds (ceil to 0.1s, at most 600s).

    Uses the longest element timeline. When nothing in the layout is timed
    there is no minimum, so this returns the 0.1s floor: the 5s default is
    only what an unset duration means (see ``effective_duration_seconds``),
    not a floor. Mirrors ``computeMinDurationSeconds`` in editor.js.
    """
    if not isinstance(model, dict):
        return _MIN_FLOOR_SECONDS
    elements = model.get("elements") or []
    max_ms = 0
    for element in elements:
        if isinstance(element, dict):
            max_ms = max(max_ms, element_timeline_ms(element))
    if max_ms <= 0:
        return _MIN_FLOOR_SECONDS
    seconds = max_ms / 1000.0
    rounded = math.ceil(seconds * 10.0) / 10.0
    return min(_MAX_DURATION_SECONDS, max(_MIN_FLOOR_SECONDS, rounded))


def effective_duration_seconds(model: Dict[str, Any]) -> float:
    """User duration (5s when unset) raised to the computed minimum, within 0.1..600s."""
    if not isinstance(model, dict):
        return _DEFAULT_DURATION_SECONDS
    raw = model.get("duration_seconds")
    try:
        user = float(raw) if raw is not None and raw != "" else _DEFAULT_DURATION_SECONDS
    except (TypeError, ValueError):
        user = _DEFAULT_DURATION_SECONDS
    if not math.isfinite(user):
        user = _DEFAULT_DURATION_SECONDS
    minimum = compute_min_duration_seconds(model)
    return min(_MAX_DURATION_SECONDS, max(minimum, user))
