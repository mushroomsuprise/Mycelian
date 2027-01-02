#!/usr/bin/env python3
# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""
Compile Spore Studio editor bindings into the JavaScript snippet that
lives between the ``SPORE_STUDIO:auto-begin`` and ``SPORE_STUDIO:auto-end``
markers of a generated template.

Helix calls from user script (outside generated bindings) can use the same
Socket.IO pattern as ``templates/title.html``:

- ``socket.emit('twitch-api-request', { endpoint, method, requestId, params?, json_data? })``
- ``socket.on('twitch-api-response', …)`` — match on ``requestId``

``endpoint`` must be ``https://api.twitch.tv/...``. Optional ``params`` is a
query object; optional ``json_data`` (or ``json``) is the JSON body for
POST/PATCH/PUT.

A binding looks like::

    {
        "event": "next_alert",
        "filter": {"alert_type": "follow"},
        "action": "show_for",
        "args": {"seconds": 5, "anim_in": "fade", "anim_out": "fade"}
    }

``show_for`` entrance/exit: ``"motion"`` (or unset / blank) uses the element's own
Motion tab animation, ``"none"`` plays none, anything else overrides it for this rule.

Optional ``chain`` runs further actions after the primary ``action``. Each
chain row has ``delay_ms`` (wait after the previous step's synchronous JS,
then run this row's ``action`` / ``args``). Chained ``show_for`` timers are
independent: delays do not wait for the inner hide animation to finish.

``twitch-api-response`` bindings add ``twitch_api`` (``endpoint``, ``method``,
``params_json``, ``body_json``) and ``twitch_filters`` (list of ``{"key", "value"}``
rows). Values are coerced with :func:`json.loads` when valid JSON so filters can
match booleans and numbers. The compiler injects ``requestId`` into each row's
effective filter and emits a matching ``twitch-api-request`` after the socket
connects.

We do NOT use ``json.dumps`` to inject the values directly into JS because
the helper script runs inside a Jinja-rendered HTML page; we want the
emitted code to be readable for the "advanced user" who later opens the
file by hand. The output is therefore intentionally indented and grouped
by element id.
"""

from __future__ import annotations

import json
import math
import re
from typing import Any, Dict, List, Optional, Tuple

from .bar_shapes import BAR_SHAPE_CSS, uses_bar_shapes
from .kit_blocks import KIT_FIELDS
from .timing import anim_chain_steps


# Animation CSS injected into the head when at least one binding asks for
# an animation that needs keyframes. Kept tiny and standalone so it does
# not clash with template-author CSS.
# A block can have a turn, size or opacity of its own. Animations run on top of it: every movement
# is followed by --spore-tf (the block's own transform, set together with style.transform or the
# CSS that turns it) and --spore-op is its own opacity (sporeMarkOwnOpacity). Start and end frames
# without an opacity use the block's own one. Custom properties are inherited, so each block starts
# without them: a block in a turned container isn't turned twice.
ANIMATION_CSS = """
.spore-element, .spore-counter-image-host { --spore-tf: initial; --spore-op: initial; }
@keyframes sporeFadeIn { from { opacity: 0; } }
@keyframes sporeFadeOut { to { opacity: 0; } }
@keyframes sporeSlideIn { from { transform: translateX(-30px) var(--spore-tf, scale(1)); opacity: 0; } to { transform: translateX(0) var(--spore-tf, scale(1)); } }
@keyframes sporeSlideOut { from { transform: translateX(0) var(--spore-tf, scale(1)); } to { transform: translateX(30px) var(--spore-tf, scale(1)); opacity: 0; } }
@keyframes sporeScaleIn { from { transform: scale(0.6) var(--spore-tf, scale(1)); opacity: 0; } to { transform: scale(1) var(--spore-tf, scale(1)); } }
@keyframes sporeScaleOut { from { transform: scale(1) var(--spore-tf, scale(1)); } to { transform: scale(0.6) var(--spore-tf, scale(1)); opacity: 0; } }
@keyframes sporeShake {
  0%, 100% { transform: translateX(0) var(--spore-tf, scale(1)); }
  20% { transform: translateX(-6px) var(--spore-tf, scale(1)); }
  40% { transform: translateX(6px) var(--spore-tf, scale(1)); }
  60% { transform: translateX(-4px) var(--spore-tf, scale(1)); }
  80% { transform: translateX(4px) var(--spore-tf, scale(1)); }
}
@keyframes sporePop {
  0% { transform: scale(0.92) var(--spore-tf, scale(1)); opacity: calc(var(--spore-op, 1) * 0.85); }
  55% { transform: scale(1.04) var(--spore-tf, scale(1)); opacity: var(--spore-op, 1); }
  100% { transform: scale(1) var(--spore-tf, scale(1)); }
}
@keyframes sporeBounceIn { 0% { opacity: 0; transform: translateY(-60px) var(--spore-tf, scale(1)); } 50% { opacity: var(--spore-op, 1); transform: translateY(12px) var(--spore-tf, scale(1)); } 70% { transform: translateY(-6px) var(--spore-tf, scale(1)); } 85% { transform: translateY(3px) var(--spore-tf, scale(1)); } 100% { transform: translateY(0) var(--spore-tf, scale(1)); } }
@keyframes sporeBounceOut { 0% { transform: translateY(0) var(--spore-tf, scale(1)); } 25% { opacity: var(--spore-op, 1); transform: translateY(-10px) var(--spore-tf, scale(1)); } 100% { opacity: 0; transform: translateY(60px) var(--spore-tf, scale(1)); } }
@keyframes sporeTypeIn { from { clip-path: inset(0 100% 0 0); } to { clip-path: inset(0 0 0 0); } }
@keyframes sporeTypeOut { from { clip-path: inset(0 0 0 0); } to { clip-path: inset(0 100% 0 0); } }
@keyframes sporeFlipIn { from { opacity: 0; transform: perspective(600px) rotateY(90deg) var(--spore-tf, scale(1)); } to { transform: perspective(600px) rotateY(0) var(--spore-tf, scale(1)); } }
@keyframes sporeFlipOut { from { transform: perspective(600px) rotateY(0) var(--spore-tf, scale(1)); } to { opacity: 0; transform: perspective(600px) rotateY(-90deg) var(--spore-tf, scale(1)); } }
@keyframes sporeZoomIn { from { opacity: 0; transform: scale(0.05) var(--spore-tf, scale(1)); } to { transform: scale(1) var(--spore-tf, scale(1)); } }
@keyframes sporeZoomOut { from { transform: scale(1) var(--spore-tf, scale(1)); } to { opacity: 0; transform: scale(1.8) var(--spore-tf, scale(1)); } }
@keyframes sporeSpringIn { 0% { opacity: 0; transform: scale(0.3) var(--spore-tf, scale(1)); } 45% { opacity: var(--spore-op, 1); transform: scale(1.12) var(--spore-tf, scale(1)); } 65% { transform: scale(0.94) var(--spore-tf, scale(1)); } 82% { transform: scale(1.03) var(--spore-tf, scale(1)); } 100% { transform: scale(1) var(--spore-tf, scale(1)); } }
@keyframes sporeSpringOut { 0% { transform: scale(1) var(--spore-tf, scale(1)); } 30% { opacity: var(--spore-op, 1); transform: scale(1.1) var(--spore-tf, scale(1)); } 100% { opacity: 0; transform: scale(0.3) var(--spore-tf, scale(1)); } }
@keyframes sporeBlurIn { from { opacity: 0; filter: blur(14px); } to { filter: blur(0); } }
@keyframes sporeBlurOut { from { filter: blur(0); } to { opacity: 0; filter: blur(14px); } }
@keyframes sporeEmphBounce { 0%, 20%, 53%, 80%, 100% { transform: translateY(0) var(--spore-tf, scale(1)); } 40%, 43% { transform: translateY(-18px) var(--spore-tf, scale(1)); } 70% { transform: translateY(-9px) var(--spore-tf, scale(1)); } 90% { transform: translateY(-3px) var(--spore-tf, scale(1)); } }
@keyframes sporeEmphPulse { 0%, 100% { transform: scale(1) var(--spore-tf, scale(1)); } 50% { transform: scale(1.08) var(--spore-tf, scale(1)); } }
@keyframes sporeEmphWobble { 0%, 100% { transform: translateX(0) rotate(0) var(--spore-tf, scale(1)); } 15% { transform: translateX(-8%) rotate(-5deg) var(--spore-tf, scale(1)); } 30% { transform: translateX(6%) rotate(3deg) var(--spore-tf, scale(1)); } 45% { transform: translateX(-4%) rotate(-3deg) var(--spore-tf, scale(1)); } 60% { transform: translateX(3%) rotate(2deg) var(--spore-tf, scale(1)); } 75% { transform: translateX(-1%) rotate(-1deg) var(--spore-tf, scale(1)); } }
@keyframes sporeEmphTada { 0%, 100% { transform: scale(1) rotate(0) var(--spore-tf, scale(1)); } 10%, 20% { transform: scale(0.92) rotate(-3deg) var(--spore-tf, scale(1)); } 30%, 50%, 70%, 90% { transform: scale(1.1) rotate(3deg) var(--spore-tf, scale(1)); } 40%, 60%, 80% { transform: scale(1.1) rotate(-3deg) var(--spore-tf, scale(1)); } }
@keyframes sporeEmphFlip { from { transform: perspective(600px) rotateY(0) var(--spore-tf, scale(1)); } to { transform: perspective(600px) rotateY(360deg) var(--spore-tf, scale(1)); } }
@keyframes sporeEmphSpring { 0%, 100% { transform: scale(1) var(--spore-tf, scale(1)); } 30% { transform: scale(1.15) var(--spore-tf, scale(1)); } 50% { transform: scale(0.92) var(--spore-tf, scale(1)); } 70% { transform: scale(1.05) var(--spore-tf, scale(1)); } 85% { transform: scale(0.98) var(--spore-tf, scale(1)); } }
@keyframes sporeEmphGlow { 0%, 100% { filter: drop-shadow(0 0 0 rgba(255, 255, 255, 0)); } 50% { filter: drop-shadow(0 0 14px rgba(255, 255, 255, 0.9)); } }

.spore-anim-fade-in { animation: sporeFadeIn 0.3s ease-out both; }
.spore-anim-fade-out { animation: sporeFadeOut 0.3s ease-in both; }
.spore-anim-slidein { animation: sporeSlideIn 0.3s ease-out both; }
.spore-anim-slideout { animation: sporeSlideOut 0.3s ease-in both; }
.spore-anim-scalein { animation: sporeScaleIn 0.3s ease-out both; }
.spore-anim-scaleout { animation: sporeScaleOut 0.3s ease-in both; }
.sporeShake { animation: sporeShake 0.42s ease-in-out both; }
.sporePop { animation: sporePop 0.35s ease-out both; }
.spore-anim-bounce-in { animation: sporeBounceIn 0.3s ease-out both; }
.spore-anim-bounce-out { animation: sporeBounceOut 0.3s ease-in both; }
.spore-anim-type-in { animation: sporeTypeIn 0.3s steps(24, end) both; }
.spore-anim-type-out { animation: sporeTypeOut 0.3s steps(24, end) both; }
.spore-anim-flip-in { animation: sporeFlipIn 0.3s ease-out both; }
.spore-anim-flip-out { animation: sporeFlipOut 0.3s ease-in both; }
.spore-anim-zoom-in { animation: sporeZoomIn 0.3s ease-out both; }
.spore-anim-zoom-out { animation: sporeZoomOut 0.3s ease-in both; }
.spore-anim-spring-in { animation: sporeSpringIn 0.3s ease-out both; }
.spore-anim-spring-out { animation: sporeSpringOut 0.3s ease-in both; }
.spore-anim-blur-in { animation: sporeBlurIn 0.3s ease-out both; }
.spore-anim-blur-out { animation: sporeBlurOut 0.3s ease-in both; }
.spore-emph-bounce { animation: sporeEmphBounce 0.6s ease both; }
.spore-emph-pulse { animation: sporeEmphPulse 0.6s ease-in-out both; }
.spore-emph-shake { animation: sporeShake 0.6s ease-in-out both; }
.spore-emph-wobble { animation: sporeEmphWobble 0.6s ease-in-out both; }
.spore-emph-tada { animation: sporeEmphTada 0.6s ease both; }
.spore-emph-flip { animation: sporeEmphFlip 0.6s ease-in-out both; }
.spore-emph-spring { animation: sporeEmphSpring 0.6s ease-out both; }
.spore-emph-glow { animation: sporeEmphGlow 0.6s ease-in-out both; }
""".strip()

VALUE_CHANGE_ANIMATION_CSS = """
@keyframes sporeValueFadeIn { from { opacity: 0; } }
@keyframes sporeValueFadeOut { to { opacity: 0; } }
@keyframes sporeValueSlideIn {
  from { transform: translateX(-30px) var(--spore-tf, scale(1)); opacity: 0; }
  to { transform: translateX(0) var(--spore-tf, scale(1)); }
}
@keyframes sporeValueBounce {
  0%, 20%, 53%, 80%, 100% { transform: translate3d(0, 0, 0) var(--spore-tf, scale(1)); }
  40%, 43% { transform: translate3d(0, -12px, 0) var(--spore-tf, scale(1)); }
  70% { transform: translate3d(0, -6px, 0) var(--spore-tf, scale(1)); }
  90% { transform: translate3d(0, -2px, 0) var(--spore-tf, scale(1)); }
}
@keyframes sporeValuePulse {
  0% { transform: scale(1) var(--spore-tf, scale(1)); }
  50% { transform: scale(1.06) var(--spore-tf, scale(1)); }
  100% { transform: scale(1) var(--spore-tf, scale(1)); }
}
/* First: the animation for a new value plays over the continuous pulse. */
.spore-value-pulse {
  animation: sporeValuePulse var(--spore-va-dur, 0.5s) var(--spore-va-ease, ease-out) infinite;
}
.spore-value-fade-in {
  animation: sporeValueFadeIn var(--spore-va-dur, 0.5s) var(--spore-va-ease, ease-out) both;
}
.spore-value-fade-out {
  animation: sporeValueFadeOut var(--spore-va-dur, 0.5s) var(--spore-va-ease, ease-out) both;
}
.spore-value-slide-in {
  animation: sporeValueSlideIn var(--spore-va-dur, 0.5s) var(--spore-va-ease, ease-out) both;
}
.spore-value-bounce {
  animation: sporeValueBounce var(--spore-va-dur, 0.5s) var(--spore-va-ease, ease-out) both;
}
""".strip()

COUNTER_IMAGE_TRANSITION_CSS = """
.spore-counter-image-host {
  position: absolute;
  overflow: hidden;
  box-sizing: border-box;
}
.spore-counter-image-host > img.spore-element,
.spore-counter-image-host > img.spore-counter-image-alt {
  position: absolute;
  left: 0;
  top: 0;
  width: 100%;
  height: 100%;
  box-sizing: border-box;
}
.spore-counter-image-alt {
  pointer-events: none;
  z-index: 2;
}
@keyframes sporeCiFadeOut { to { opacity: 0; } }
@keyframes sporeCiFadeIn { from { opacity: 0; } }
@keyframes sporeCiSlideOut {
  from { transform: translateX(0) var(--spore-tf, scale(1)); }
  to { transform: translateX(-100%) var(--spore-tf, scale(1)); opacity: 0; }
}
@keyframes sporeCiSlideIn {
  from { transform: translateX(100%) var(--spore-tf, scale(1)); opacity: 0; }
  to { transform: translateX(0) var(--spore-tf, scale(1)); }
}
@keyframes sporeCiBounceOut {
  0% { transform: scale(1) var(--spore-tf, scale(1)); }
  35% { transform: scale(1.08) var(--spore-tf, scale(1)); opacity: calc(var(--spore-op, 1) * 0.9); }
  100% { transform: scale(0.4) var(--spore-tf, scale(1)); opacity: 0; }
}
@keyframes sporeCiBounceIn {
  0% { transform: scale(0.4) var(--spore-tf, scale(1)); opacity: 0; }
  55% { transform: scale(1.08) var(--spore-tf, scale(1)); opacity: var(--spore-op, 1); }
  100% { transform: scale(1) var(--spore-tf, scale(1)); }
}
@keyframes sporeCiRollOut {
  from { transform: perspective(400px) rotateY(0deg) var(--spore-tf, scale(1)); }
  to { transform: perspective(400px) rotateY(90deg) var(--spore-tf, scale(1)); opacity: 0; }
}
@keyframes sporeCiRollIn {
  from { transform: perspective(400px) rotateY(-90deg) var(--spore-tf, scale(1)); opacity: 0; }
  to { transform: perspective(400px) rotateY(0deg) var(--spore-tf, scale(1)); }
}
.spore-ci-fade-out {
  animation: sporeCiFadeOut var(--spore-ci-dur, 0.25s) var(--spore-ci-ease, ease-in) both;
}
.spore-ci-fade-in {
  animation: sporeCiFadeIn var(--spore-ci-dur, 0.25s) var(--spore-ci-ease, ease-out) both;
}
.spore-ci-slide-out {
  animation: sporeCiSlideOut var(--spore-ci-dur, 0.25s) var(--spore-ci-ease, ease-in) both;
}
.spore-ci-slide-in {
  animation: sporeCiSlideIn var(--spore-ci-dur, 0.25s) var(--spore-ci-ease, ease-out) both;
}
.spore-ci-bounce-out {
  animation: sporeCiBounceOut var(--spore-ci-dur, 0.25s) var(--spore-ci-ease, ease-in) both;
}
.spore-ci-bounce-in {
  animation: sporeCiBounceIn var(--spore-ci-dur, 0.25s) var(--spore-ci-ease, ease-out) both;
}
.spore-ci-roll-out {
  animation: sporeCiRollOut var(--spore-ci-dur, 0.25s) var(--spore-ci-ease, ease-in) both;
  transform-origin: center center;
}
.spore-ci-roll-in {
  animation: sporeCiRollIn var(--spore-ci-dur, 0.25s) var(--spore-ci-ease, ease-out) both;
  transform-origin: center center;
}
""".strip()

PROGRESS_BAR_CSS = """
.spore-progress-bar {
  overflow: hidden;
  box-sizing: border-box;
}
.spore-progress-track {
  position: relative;
  width: 100%;
  height: 100%;
  box-sizing: border-box;
}
.spore-progress-fill {
  position: absolute;
  left: 0;
  top: 0;
  height: 100%;
  min-width: 0;
  box-sizing: border-box;
  overflow: hidden;
}
@keyframes sporeProgressPulse {
  0%, 100% { filter: brightness(1); }
  50% { filter: brightness(1.25); }
}
.spore-progress-fill.spore-progress-near-pulse {
  animation: sporeProgressPulse 1.5s ease-in-out infinite;
}
@keyframes sporeProgressShimmer {
  0% { transform: translateX(-100%); }
  100% { transform: translateX(100%); }
}
.spore-progress-fill.spore-progress-near-shimmer::after {
  content: "";
  position: absolute;
  inset: 0;
  background: linear-gradient(
    90deg,
    transparent 0%,
    rgba(255, 255, 255, 0.45) 50%,
    transparent 100%
  );
  animation: sporeProgressShimmer 1.4s ease-in-out infinite;
  pointer-events: none;
}
@keyframes sporeProgressScroll {
  from { background-position: 0 0; }
  to { background-position: 16px 0; }
}
.spore-progress-fill.spore-progress-near-scroll::after {
  content: "";
  position: absolute;
  inset: 0;
  background: repeating-linear-gradient(
    -45deg,
    transparent,
    transparent 5px,
    rgba(255, 255, 255, 0.22) 5px,
    rgba(255, 255, 255, 0.22) 10px
  );
  background-size: 14px 14px;
  animation: sporeProgressScroll 0.65s linear infinite;
  pointer-events: none;
}
""".strip()


MARQUEE_CSS = """
.spore-marquee {
  overflow: hidden;
  white-space: nowrap;
}
.spore-marquee .spore-marquee-inner {
  display: inline-flex;
  gap: var(--spore-marquee-gap, 48px);
  animation: sporeMarqueeScroll var(--spore-marquee-duration, 8s) linear infinite;
}
.spore-marquee[data-spore-marquee-direction="right"] .spore-marquee-inner {
  animation-direction: reverse;
}
@keyframes sporeMarqueeScroll {
  from { transform: translateX(0); }
  to { transform: translateX(-50%); }
}
""".strip()


# Centres the line in its box; needed whether or not the template scrolls anything.
DIVIDER_CSS = """
.spore-divider {
  display: flex;
  align-items: center;
  justify-content: center;
}
.spore-divider-line {
  display: block;
}
""".strip()


_ANIM_CLASS = {
    "fade": ("spore-anim-fade-in", "spore-anim-fade-out"),
    "slideIn": ("spore-anim-slidein", "spore-anim-slideout"),
    "slideOut": ("spore-anim-slidein", "spore-anim-slideout"),
    "scaleIn": ("spore-anim-scalein", "spore-anim-scaleout"),
    "scaleOut": ("spore-anim-scalein", "spore-anim-scaleout"),
    "bounce": ("spore-anim-bounce-in", "spore-anim-bounce-out"),
    "typewriter": ("spore-anim-type-in", "spore-anim-type-out"),
    "flip": ("spore-anim-flip-in", "spore-anim-flip-out"),
    "zoom": ("spore-anim-zoom-in", "spore-anim-zoom-out"),
    "spring": ("spore-anim-spring-in", "spore-anim-spring-out"),
    "blur": ("spore-anim-blur-in", "spore-anim-blur-out"),
    "none": ("", ""),
}


def _coerce_float_opt(value: Any) -> Optional[float]:
    if value is None or value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


_JSON_STRING_RE = re.compile(r'"(?:[^"\\]|\\.)*"')


def _inert_strings(js: str) -> str:
    """Escape ``{`` and ``<`` inside string literals.

    The overlay HTML is a Jinja template, so ``{{ ... }}`` or ``{#`` in user text would be
    read as template code, and ``</script>`` would end the script. ``\\u007b`` / ``\\u003c``
    are the same characters to JavaScript.
    """
    return _JSON_STRING_RE.sub(
        lambda m: m.group(0).replace("{", "\\u007b").replace("<", "\\u003c"), js
    )


def _js_string(value: Any) -> str:
    """Safely encode a Python value as a JavaScript string literal."""
    return _inert_strings(json.dumps("" if value is None else str(value)))


def _js_value(value: Any) -> str:
    """Safely encode any JSON-serializable value as JavaScript."""
    try:
        return _inert_strings(json.dumps(value))
    except (TypeError, ValueError):
        return _js_string(value)


def _compile_filter(filter_obj: Dict[str, Any]) -> str:
    """
    Render a filter dict as a ``sporeMatchesFilter(payload, {...})`` call.

    The helper is defined in the boilerplate templates and does a simple
    deep-equality check on each key — sufficient for the alert payload
    shapes we expose in the event registry.
    """
    filter_obj = {k: v for k, v in (filter_obj or {}).items() if v not in ("", None)}
    if not filter_obj:
        return "true"
    return "sporeMatchesFilter(payload, " + _js_value(filter_obj) + ")"


def _safe_element_token(element_id: Any) -> str:
    raw = str(element_id) if element_id is not None else "el"
    return re.sub(r"[^a-zA-Z0-9_]", "_", raw) or "el"


def _twitch_request_id(element_id: Any, binding_index: int) -> str:
    return f"spore_tw_{_safe_element_token(element_id)}_{int(binding_index)}"


def _coerce_twitch_filter_cell(raw: Any) -> Any:
    """Turn a user-typed filter value into a JSON-friendly Python value."""
    if raw is None:
        return None
    if not isinstance(raw, str):
        return raw
    s = raw.strip()
    if s == "":
        return None
    try:
        return json.loads(s)
    except (json.JSONDecodeError, TypeError, ValueError):
        return s


def _twitch_response_filter_dict(binding: Dict[str, Any], request_id: str) -> Dict[str, Any]:
    out: Dict[str, Any] = {"requestId": request_id}
    for row in binding.get("twitch_filters") or []:
        if not isinstance(row, dict):
            continue
        key = str(row.get("key") or "").strip()
        if not key or key == "requestId":
            continue
        coerced = _coerce_twitch_filter_cell(row.get("value"))
        if coerced is None:
            continue
        out[key] = coerced
    return out


def _compile_twitch_emit_iife(binding: Dict[str, Any], request_id: str) -> str:
    """
    Produce an IIFE that emits ``twitch-api-request`` after the socket connects.
    Warns in the console when the endpoint is blank or JSON fields are invalid.
    """
    ta = binding.get("twitch_api")
    if not isinstance(ta, dict):
        ta = {}
    endpoint = str(ta.get("endpoint") or "").strip()
    if not endpoint:
        return (
            "(function () {\n"
            "    try {\n"
            "        console.warn('[spore-studio] Twitch API binding skipped: "
            "set an HTTPS api.twitch.tv endpoint in Spore Studio.');\n"
            "    } catch (e) {}\n"
            "})();"
        )

    method = str(ta.get("method") or "GET").strip().upper() or "GET"
    emit_obj: Dict[str, Any] = {
        "endpoint": endpoint,
        "method": method,
        "requestId": request_id,
    }

    params_err: Optional[str] = None
    params_raw = ta.get("params_json")
    if isinstance(params_raw, str) and params_raw.strip():
        try:
            parsed_p = json.loads(params_raw)
        except json.JSONDecodeError as e:
            params_err = f"params JSON: {e}"
            parsed_p = None
        if params_err is None:
            if not isinstance(parsed_p, dict):
                params_err = "params JSON must be an object `{...}`"
            else:
                emit_obj["params"] = parsed_p

    body_err: Optional[str] = None
    body_raw = ta.get("body_json")
    if isinstance(body_raw, str) and body_raw.strip():
        try:
            parsed_b = json.loads(body_raw)
        except json.JSONDecodeError as e:
            body_err = f"body JSON: {e}"
            parsed_b = None
        if body_err is None:
            if not isinstance(parsed_b, dict):
                body_err = "body JSON must be an object `{...}`"
            else:
                emit_obj["json_data"] = parsed_b

    err_parts: List[str] = []
    if params_err:
        err_parts.append(params_err)
    if body_err:
        err_parts.append(body_err)

    if err_parts:
        msg = "; ".join(err_parts)
        return (
            "(function () {\n"
            f"    try {{ console.warn('[spore-studio] Twitch API emit: ' + "
            f"{_js_string(msg)}); }}\n"
            "    catch (e) {}\n"
            "})();"
        )

    emit_literal = _js_value(emit_obj)
    return (
        "(function () {\n"
        "    var __payload = "
        + emit_literal
        + ";\n"
        "    var __go = function () {\n"
        "        try {\n"
        "            socket.emit('twitch-api-request', __payload);\n"
        "        } catch (e) {\n"
        "            console.error('[spore-studio] twitch-api-request emit', e);\n"
        "        }\n"
        "    };\n"
        # Mycelian may still be signing in to Twitch: ask again, less and less often.
        "    var __wait = 5000;\n"
        "    if (socket && socket.on && typeof sporeTwitchNotReady === 'function') {\n"
        "        socket.on('twitch-api-response', function (data) {\n"
        "            if (!data || data.requestId !== __payload.requestId || !sporeTwitchNotReady(data)) { return; }\n"
        "            setTimeout(__go, __wait);\n"
        "            __wait = Math.min(300000, __wait * 2);\n"
        "        });\n"
        "    }\n"
        "    if (socket && socket.connected) { __go(); }\n"
        "    else if (socket) { socket.once('connect', __go); }\n"
        "})();"
    )


# A show_for entrance/exit that follows the element's Motion tab (also: unset or blank).
SHOW_FOR_MOTION = "motion"
# What a "Play an animation" step plays when its settings were never filled in.
FLASH_CLASS_DEFAULT = "sporeShake"
FLASH_CLASS_DEFAULT_MS = 420
# Blocks that hold other blocks: writing text into them would wipe their children.
_SET_TEXT_SKIP_TYPES = frozenset({"container"})


def _show_for_anim_override(value: Any) -> Optional[str]:
    """The override a show_for passes to sporeShow/sporeHide, or None for the Motion tab."""
    text = str(value or "").strip()
    if not text or text == SHOW_FOR_MOTION:
        return None
    return text


def _compile_action(
    element_id: str, action: str, args: Dict[str, Any], element_type: str = ""
) -> List[str]:
    """
    Compile a single action into one or more JS statements.

    Returns a list of indented statement strings (without trailing semicolons
    on the consumer side — the caller joins them with ``\\n``). ``element_type``
    (the block's type, when known) guards actions that would break the block.
    """
    eid = _js_string(element_id)
    args = args or {}
    etype = str(element_type or "").strip().lower()

    if action == "show":
        return [f"sporeShow({eid}, null);"]
    if action == "hide":
        return [f"sporeHide({eid}, null);"]

    if action == "toggle":
        return [f"sporeToggle({eid});"]

    if action == "show_for":
        seconds = args.get("seconds", 5)
        try:
            seconds = float(seconds)
        except (TypeError, ValueError):
            seconds = 5.0
        # Same rule as timing._binding_step_ms: never write inf into the JS.
        seconds = max(0.0, seconds)
        if not math.isfinite(seconds):
            seconds = 5.0
        # Unset = the element's Motion tab (its data-spore-anim-* attributes); "none" is
        # passed on so the rule really plays no animation even when the Motion tab has one.
        ov: Dict[str, Any] = {}
        anim_in = _show_for_anim_override(args.get("anim_in"))
        anim_out = _show_for_anim_override(args.get("anim_out"))
        if anim_in:
            ov["animIn"] = anim_in
        if anim_out:
            ov["animOut"] = anim_out
        ov_js = _js_value(ov if ov else None)
        return [
            "(function () {",
            f"    sporeShow({eid}, {ov_js});",
            f"    setTimeout(function () {{ sporeHide({eid}, {ov_js}); }}, "
            f"{seconds * 1000});",
            "})();",
        ]

    if action == "set_text":
        if etype in _SET_TEXT_SKIP_TYPES:
            return [f"// set_text skipped: a {etype} block holds other blocks"]
        from_payload = args.get("from_payload") or ""
        literal = args.get("literal", "")
        if from_payload:
            value_js = f"payload && payload[{_js_string(from_payload)}]"
        else:
            value_js = _js_string(literal)
        if etype == "marquee":
            # The scrolling copies hold the text; replacing the block's text would remove them.
            return [
                "(function () {",
                f"    var __el = document.getElementById({eid});",
                "    if (!__el) { return; }",
                f"    var __v = {value_js};",
                "    var __t = __v == null ? '' : String(__v);",
                "    var __n = __el.querySelectorAll('.spore-marquee-text');",
                f"    if (!__n.length) {{ sporeSetText({eid}, __t); return; }}",
                "    for (var __i = 0; __i < __n.length; __i++) { __n[__i].textContent = __t; }",
                "})();",
            ]
        return [f"sporeSetText({eid}, {value_js});"]

    if action == "timer_start":
        return [
            f"if (typeof sporeTimerStart === 'function') {{ sporeTimerStart({eid}); }}"
        ]

    if action == "timer_pause":
        return [
            f"if (typeof sporeTimerPause === 'function') {{ sporeTimerPause({eid}); }}"
        ]

    if action == "timer_reset":
        return [
            f"if (typeof sporeTimerReset === 'function') {{ sporeTimerReset({eid}); }}"
        ]

    if action == "set_image":
        from_payload = args.get("from_payload") or ""
        literal = args.get("literal", "")
        lines = [
            "(function () {",
            f"    var __el = document.getElementById({eid});",
            "    if (!__el) { return; }",
        ]
        if from_payload:
            lines.append(
                f"    var __src = payload && payload[{_js_string(from_payload)}];"
            )
        else:
            lines.append(f"    var __src = {_js_string(literal)};")
        lines.extend(
            [
                "    if (__src) {",
                "        var __srcS = String(__src);",
                "        if (__el.tagName === 'IMG') { __el.setAttribute('src', __srcS); }",
                "        else {",
                "            var __img = __el.querySelector('img');",
                "            if (__img) { __img.setAttribute('src', __srcS); }",
                "        }",
                "    }",
                "})();",
            ]
        )
        return lines

    if action == "set_visual_src":
        from_payload = args.get("from_payload") or ""
        literal = args.get("literal", "")
        lines = [
            "(function () {",
            f"    var __el = document.getElementById({eid});",
            "    if (!__el) { return; }",
        ]
        if from_payload:
            lines.append(
                f"    var __src = payload && payload[{_js_string(from_payload)}];"
            )
        else:
            lines.append(f"    var __src = {_js_string(literal)};")
        lines.extend(
            [
                "    if (__src) {",
                "        var __u = String(__src);",
                "        var __im = __el.querySelector('img');",
                "        if (__im) { __im.setAttribute('src', __u); }",
                "        var __vd = __el.querySelector('video');",
                "        if (__vd) {",
                "            var __sr = __vd.querySelector('source');",
                "            if (__sr) { __sr.setAttribute('src', __u); }",
                "            try { __vd.load(); } catch (__l) {}",
                "        }",
                "    }",
                "})();",
            ]
        )
        return lines

    if action == "play_audio":
        over: Dict[str, Any] = {}
        vol_a = args.get("volume")
        if vol_a not in (None, ""):
            over["volume"] = vol_a
        fin_a = args.get("fade_in_ms")
        if fin_a not in (None, ""):
            over["fade_in_ms"] = fin_a
        return [f"sporePlayMediaAudio({eid}, {_js_value(over)});"]

    if action == "randomize_position":
        x_cv = _coerce_float_opt(args.get("x_min"))
        xmn = 0.0 if x_cv is None else float(x_cv)
        x_raw = args.get("x_max")
        xmx_opt = _coerce_float_opt(x_raw) if x_raw not in (None, "") else None
        y_cv = _coerce_float_opt(args.get("y_min"))
        ymn = 0.0 if y_cv is None else float(y_cv)
        y_raw = args.get("y_max")
        ymx_opt = _coerce_float_opt(y_raw) if y_raw not in (None, "") else None
        xmx_sent = float(xmx_opt) if xmx_opt is not None else -1.0
        ymx_sent = float(ymx_opt) if ymx_opt is not None else -1.0
        return [
            "(function () {",
            f"    var __el = document.getElementById({eid});",
            "    if (!__el) { return; }",
            "    var __root = document.getElementById('sporeRoot');",
            "    var __rw = __root ? __root.offsetWidth : 1920;",
            "    var __rh = __root ? __root.offsetHeight : 1080;",
            "    var __ew = __el.offsetWidth || 1;",
            "    var __eh = __el.offsetHeight || 1;",
            f"    var __xMn = {_js_value(xmn)};",
            f"    var __xMxCfg = {_js_value(xmx_sent)};",
            f"    var __yMn = {_js_value(ymn)};",
            f"    var __yMxCfg = {_js_value(ymx_sent)};",
            "    var __xCap = Math.max(0, __rw - __ew);",
            "    var __yCap = Math.max(0, __rh - __eh);",
            "    var __xMx = (__xMxCfg < 0) ? __xCap : Math.min(__xMxCfg, __xCap);",
            "    var __yMx = (__yMxCfg < 0) ? __yCap : Math.min(__yMxCfg, __yCap);",
            "    if (__xMx < __xMn) { __xMx = __xMn; }",
            "    if (__yMx < __yMn) { __yMx = __yMn; }",
            "    var __nx = __xMn + Math.random() * ((__xMx - __xMn) || 1);",
            "    var __ny = __yMn + Math.random() * ((__yMx - __yMn) || 1);",
            "    __el.style.left = Math.round(__nx) + 'px';",
            "    __el.style.top = Math.round(__ny) + 'px';",
            "})();",
        ]

    if action == "set_transform":
        parts_tf: List[str] = []
        r_tf = args.get("rotate_deg")
        if r_tf not in (None, ""):
            try:
                parts_tf.append(f"rotate({float(r_tf)}deg)")
            except (TypeError, ValueError):
                pass
        sc_tf = args.get("scale")
        if sc_tf not in (None, ""):
            try:
                sf = float(sc_tf)
                parts_tf.append(f"scale({sf})")
            except (TypeError, ValueError):
                pass
        tx_tf = args.get("translate_x")
        ty_tf = args.get("translate_y")
        try:
            if tx_tf not in (None, "") and ty_tf not in (None, ""):
                parts_tf.insert(0, f"translate({float(tx_tf)}px, {float(ty_tf)}px)")
            elif tx_tf not in (None, ""):
                parts_tf.insert(0, f"translateX({float(tx_tf)}px)")
            elif ty_tf not in (None, ""):
                parts_tf.insert(0, f"translateY({float(ty_tf)}px)")
        except (TypeError, ValueError):
            pass
        joined = " ".join(parts_tf)
        return [
            "(function () {",
            f"    var __el = document.getElementById({eid});",
            "    if (!__el) { return; }",
            f"    var __tf = {_js_string(joined)};",
            "    if (__tf) { __el.style.transform = __tf; }",
            "})();",
        ]

    if action == "transform_jitter":
        rot_r_s = args.get("rotate_range")
        tr_r_s = args.get("translate_range")
        try:
            rot_r = abs(float(rot_r_s)) if rot_r_s not in (None, "") else 0.0
        except (TypeError, ValueError):
            rot_r = 0.0
        try:
            tr_r = abs(float(tr_r_s)) if tr_r_s not in (None, "") else 0.0
        except (TypeError, ValueError):
            tr_r = 0.0
        smin_raw = args.get("scale_min")
        smax_raw = args.get("scale_max")
        smin_opt = _coerce_float_opt(smin_raw)
        smax_opt = _coerce_float_opt(smax_raw)
        has_scale = smin_opt is not None and smax_opt is not None
        if rot_r <= 0 and tr_r <= 0 and not has_scale:
            return ["// transform_jitter: set rotate_range, translate_range, and/or scale_min/max"]
        if has_scale and smax_opt is not None and smin_opt is not None:
            lo = min(float(smin_opt), float(smax_opt))
            hi = max(float(smin_opt), float(smax_opt))
        else:
            lo, hi = 1.0, 1.0
        lines = [
            "(function () {",
            f"    var __el = document.getElementById({eid});",
            "    if (!__el) { return; }",
            f"    var __rr = {_js_value(rot_r)};",
            f"    var __tr = {_js_value(tr_r)};",
            "    var tf = [];",
            "    var __r1 = function (mx) { return mx > 0 ? (Math.random() * 2 - 1) * mx : 0; };",
            "    if (__tr > 0) {",
            "        tf.push('translate(' + __r1(__tr).toFixed(2) + 'px, ' + __r1(__tr).toFixed(2) + 'px)');",
            "    }",
            "    if (__rr > 0) {",
            "        tf.push('rotate(' + __r1(__rr).toFixed(2) + 'deg)');",
            "    }",
        ]
        if has_scale:
            lines.extend(
                [
                    f"    var __sl = {_js_value(lo)};",
                    f"    var __sh = {_js_value(hi)};",
                    (
                        "    tf.push('scale(' + "
                        "(__sl + Math.random() * (__sh - __sl)).toFixed(4) + ')');"
                    ),
                ]
            )
        lines.extend(
            [
                "    if (tf.length) { __el.style.transform = tf.join(' '); }",
                "})();",
            ]
        )
        return lines

    if action == "flash_class":
        # Unset settings play what the editor shows by default (a 0.42 s shake).
        cls = str(args.get("class_name") or "").strip() or FLASH_CLASS_DEFAULT
        dur_ms_raw = args.get("duration_ms")
        if dur_ms_raw in (None, ""):
            dur_ms_raw = FLASH_CLASS_DEFAULT_MS
        try:
            dur_ms = int(float(dur_ms_raw))
        except (TypeError, ValueError, OverflowError):
            dur_ms = FLASH_CLASS_DEFAULT_MS
        dur_ms = max(0, min(60000, dur_ms))
        lines = [
            "(function () {",
            f"    var __el = document.getElementById({eid});",
            "    if (!__el) { return; }",
            f"    var __c = {_js_string(cls)};",
            "    if (!__c) { return; }",
            "    __el.classList.remove(__c);",
            "    void __el.offsetWidth;",
            "    __el.classList.add(__c);",
            f"    setTimeout(function () {{",
            "        try { __el.classList.remove(__c); } catch (__e1) {}",
            f"    }}, {dur_ms});",
            "})();",
        ]
        return lines

    if action == "counter_adjust":
        cid = str(args.get("counter_id") or "").strip()
        op = str(args.get("operation") or "increment")
        dk = str(args.get("delta_kind") or "fixed")
        delta: Dict[str, Any] = {"kind": dk}
        if dk == "fixed":
            try:
                delta["value"] = float(args.get("delta_value", 1))
            except (TypeError, ValueError):
                delta["value"] = 1
        elif dk in ("random_int", "random_float"):
            try:
                delta["min"] = float(args.get("delta_min", 1))
            except (TypeError, ValueError):
                delta["min"] = 1
            try:
                delta["max"] = float(args.get("delta_max", 5))
            except (TypeError, ValueError):
                delta["max"] = 5
            if dk == "random_float":
                try:
                    delta["decimals"] = int(args.get("delta_decimals", 0))
                except (TypeError, ValueError):
                    delta["decimals"] = 0
        elif dk == "data_source":
            src = str(args.get("delta_source") or "").strip()
            delta["source"] = src
            # "Another counter" and "Session statistic" name which one in a second field.
            detail = str(args.get("delta_source_id") or "").strip()
            if detail and src in ("counter", "stats"):
                delta["source_id"] = detail
            try:
                delta["fallback"] = float(args.get("delta_value", 1))
            except (TypeError, ValueError):
                delta["fallback"] = 1
        call = (
            f"sporeCounterAdjust({_js_string(cid)}, {_js_string(op)}, "
            f"{_js_value(delta)}, payload);"
        )
        if dk == "data_source" and (delta.get("source") == "stats"
                                    or str(delta.get("source")).startswith("stats.")):
            # Session statistics are only loaded when the overlay connects: read them
            # again so the rule uses today's numbers, then change the counter.
            return [
                "window.__sporeLastPayload.event = payload || {};",
                "if (typeof sporeDbGet === 'function') {",
                "    sporeDbGet('statistics/session', function (__stats) {",
                "        if (__stats && typeof __stats === 'object') { window.__sporeStatsCache = __stats; }",
                f"        {call}",
                "    });",
                "} else {",
                f"    {call}",
                "}",
            ]
        return [
            "window.__sporeLastPayload.event = payload || {};",
            call,
        ]

    if action == "list_add":
        literal = str(args.get("text") or "")
        return [
            "window.__sporeLastPayload.event = payload || {};",
            f"if (typeof sporeListAdd === 'function') {{ sporeListAdd({eid}, payload, {_js_string(literal)}); }}",
        ]
    if action == "list_clear":
        return [
            f"if (typeof sporeListClear === 'function') {{ sporeListClear({eid}); }}",
        ]
    if action == "wheel_spin":
        return [
            "window.__sporeLastPayload.event = payload || {};",
            f"if (typeof sporeWheelSpin === 'function') {{ sporeWheelSpin({eid}, payload); }}",
        ]
    if action == "confetti_burst":
        return [
            f"if (typeof sporeConfetti === 'function') {{ sporeConfetti({eid}); }}",
        ]

    return [f"// Unknown action: {action}"]


def _coerce_delay_ms(raw: Any) -> float:
    try:
        v = float(raw)
    except (TypeError, ValueError):
        return 0.0
    return max(0.0, v)


def binding_enabled(binding: Any) -> bool:
    """False for a rule the user turned off in the Behavior tab (``enabled: false``).

    A missing key means on, so templates saved before the switch existed run as before.
    """
    return isinstance(binding, dict) and binding.get("enabled") is not False


def _binding_action_steps(binding: Dict[str, Any]) -> List[Tuple[str, Dict[str, Any], float]]:
    """
    Primary ``action``/``args`` is step 0 (delay unused). Each ``chain`` row
    is a subsequent step; its ``delay_ms`` is the pause after the previous
    step's synchronous JS before this step runs. A rule that is turned off
    has no steps.
    """
    out: List[Tuple[str, Dict[str, Any], float]] = []
    if not binding_enabled(binding):
        return out
    primary = binding.get("action")
    if not primary or not isinstance(primary, str):
        return out
    a0 = binding.get("args")
    args0: Dict[str, Any] = dict(a0) if isinstance(a0, dict) else {}
    out.append((primary, args0, 0.0))
    for row in binding.get("chain") or []:
        if not isinstance(row, dict):
            continue
        act = row.get("action")
        if not act or not isinstance(act, str):
            continue
        ra = row.get("args")
        args_k: Dict[str, Any] = dict(ra) if isinstance(ra, dict) else {}
        out.append((act, args_k, _coerce_delay_ms(row.get("delay_ms", 0))))
    return out


def _step_uses_animation(action: str, args: Dict[str, Any]) -> bool:
    if action == "show_for":
        # Following the Motion tab needs the CSS only when the element has animations
        # (checked separately by _element_uses_animations).
        a = args or {}
        anim_in_eff = _show_for_anim_override(a.get("anim_in")) or "none"
        anim_out_eff = _show_for_anim_override(a.get("anim_out")) or "none"
        return anim_in_eff != "none" or anim_out_eff != "none"
    anim_in = (args or {}).get("anim_in")
    anim_out = (args or {}).get("anim_out")
    return bool(
        (anim_in and str(anim_in) != "none")
        or (anim_out and str(anim_out) != "none")
    )


def _compile_action_sequence(
    element_id: str, steps: List[Tuple[str, Dict[str, Any], float]], element_type: str = ""
) -> List[str]:
    if not steps:
        return []
    if len(steps) == 1:
        return _compile_action(element_id, steps[0][0], steps[0][1], element_type)
    tail: List[str] = list(_compile_action(element_id, steps[-1][0], steps[-1][1], element_type))
    for i in range(len(steps) - 2, -1, -1):
        delay_ms = int(round(max(0.0, steps[i + 1][2])))
        prev = _compile_action(element_id, steps[i][0], steps[i][1], element_type)
        block: List[str] = []
        block.extend(prev)
        block.append("setTimeout(function () {")
        for line in tail:
            block.append("    " + line)
        block.append(f"}}, {delay_ms});")
        tail = block
    return tail


def _bindings_need_toggle(elements: List[Dict[str, Any]]) -> bool:
    for element in elements or []:
        if not isinstance(element, dict):
            continue
        for binding in element.get("bindings") or []:
            if not isinstance(binding, dict):
                continue
            for act, _args, _d in _binding_action_steps(binding):
                if act == "toggle":
                    return True
    return False


def _element_uses_animations(element: Dict[str, Any]) -> bool:
    anims = element.get("animations")
    if not isinstance(anims, dict):
        return False
    for key in ("anim_in", "anim_out"):
        val = str(anims.get(key) or "none").strip()
        if val and val != "none":
            return True
    return bool(anim_chain_steps(anims))


def _elements_need_counter_image_transition_css(elements: List[Dict[str, Any]]) -> bool:
    """True when any counter-sourced image enables range transition animations."""
    for element in elements or []:
        if not isinstance(element, dict):
            continue
        if str(element.get("type") or "").lower() != "image":
            continue
        if str(element.get("src_mode") or "static").strip().lower() != "from_counter":
            continue
        tr = element.get("counter_image_transition")
        if isinstance(tr, dict) and tr.get("enabled"):
            atype = str(tr.get("type") or "none").strip().lower()
            if atype and atype != "none":
                return True
    return False


def _elements_need_value_change_css(elements: List[Dict[str, Any]]) -> bool:
    """True when any text-like element enables counter/data value-change animations."""
    for element in elements or []:
        if not isinstance(element, dict):
            continue
        etype = str(element.get("type") or "").lower()
        mode = str(element.get("text_mode") or "static").strip().lower()
        if etype not in ("counter", "data_display") and not (
            etype in ("text", "marquee") and mode in ("counter", "data_display")
        ):
            continue
        va = element.get("value_animation")
        if isinstance(va, dict) and va.get("enabled"):
            return True
    return False


WIDGET_CSS = """
.spore-list { overflow: hidden; display: flex; flex-direction: column; }
.spore-list-rows { display: flex; flex-direction: column; width: 100%; }
.spore-list-row { white-space: nowrap; overflow: hidden; text-overflow: ellipsis; flex-shrink: 0; }
.spore-list[data-spore-list-newest="bottom"] .spore-list-rows { min-height: 0; overflow: hidden; justify-content: flex-end; }
.spore-list-row.spore-list-in-fade { animation: sporeListIn 0.35s ease-out; }
.spore-list-row.spore-list-in-slide { animation: sporeListSlide 0.35s ease-out; }
.spore-list-row.spore-list-out-fade { animation: sporeListOut 0.3s ease-in forwards; }
.spore-list-row.spore-list-in-side { animation: sporeListSide 0.35s ease-out; }
.spore-list-row.spore-list-in-bounce { animation: sporeListBounce 0.55s cubic-bezier(.2,1.4,.4,1); }
@keyframes sporeListSide { from { opacity: 0; transform: translateX(-24px); } to { opacity: 1; transform: none; } }
@keyframes sporeListBounce { 0% { opacity: 0; transform: scale(0.6); } 70% { opacity: 1; transform: scale(1.06); } 100% { transform: scale(1); } }
@keyframes sporeListOut { from { opacity: 1; } to { opacity: 0; } }
@keyframes sporeListIn { from { opacity: 0; } to { opacity: 1; } }
@keyframes sporeListSlide { from { opacity: 0; transform: translateY(-8px); } to { opacity: 1; transform: none; } }
.spore-confetti { pointer-events: none; overflow: hidden; }
.spore-emote_rain { pointer-events: none; overflow: hidden; }
.spore-subathon_timer { display: flex; flex-direction: column; justify-content: center; text-align: center; }
.spore-subathon-label { font-size: .45em; font-weight: 700; opacity: .85; text-transform: uppercase; letter-spacing: .08em; }
.spore-subathon-label:empty { display: none; }
.spore-subathon-time { font-weight: 800; font-variant-numeric: tabular-nums; line-height: 1.05; }
.spore-subathon_timer:not(.is-running):not(.is-ended) .spore-subathon-time { opacity: .75; }
.spore-subathon-added { position: absolute; right: 6%; top: 8%; font-size: .45em; font-weight: 800; color: #4ade80; opacity: 0; pointer-events: none; }
.spore-subathon-added.is-on { animation: sporeSubAdded 1.6s ease-out; }
@keyframes sporeSubAdded { 0% { opacity: 0; transform: translateY(8px); } 15% { opacity: 1; transform: none; } 70% { opacity: 1; } 100% { opacity: 0; transform: translateY(-14px); } }
.spore-trivia, .spore-marble_race, .spore-bar_race { display: flex; flex-direction: column; gap: 10px; padding: 16px 18px; box-sizing: border-box; border-radius: 16px; background: rgba(15, 15, 25, .86); transition: opacity .35s ease, transform .35s ease; }
.spore-trivia.is-hidden, .spore-marble_race.is-hidden, .spore-bar_race.is-hidden { opacity: 0; transform: translateY(12px); pointer-events: none; }
.spore-mg-head { display: flex; align-items: baseline; gap: 10px; }
.spore-mg-title { font-weight: 800; font-size: 1.05em; }
.spore-mg-sub { opacity: .75; font-size: .75em; flex: 1; }
.spore-mg-left { font-weight: 700; font-size: .8em; font-variant-numeric: tabular-nums; }
.spore-mg-timer { flex: none; height: 5px; border-radius: 3px; background: rgba(255, 255, 255, .15); overflow: hidden; }
.spore-mg-timer i { display: block; height: 100%; width: 100%; background: var(--spore-accent, #a855f7); transition: width .25s linear; }
.spore-mg-foot { font-size: .75em; opacity: .85; min-height: 1em; flex: none; }
.spore-trivia, .spore-bar_race { overflow: hidden; }
.spore-trivia-q { font-weight: 700; font-size: calc(1.1em * var(--spore-mg-fit, 1)); line-height: 1.3; flex: none; }
.spore-trivia-choices { display: grid; grid-template-columns: 1fr 1fr; gap: calc(8px * var(--spore-mg-fit, 1)); font-size: calc(1em * var(--spore-mg-fit, 1)); flex: none; }
.spore-trivia-choice { display: flex; align-items: center; gap: 10px; padding: calc(8px * var(--spore-mg-fit, 1)) 12px; border-radius: 10px; background: rgba(255, 255, 255, .08); transition: background .3s, opacity .3s; }
.spore-trivia-choice b { display: inline-flex; align-items: center; justify-content: center; width: 1.6em; height: 1.6em; border-radius: 50%; background: var(--spore-accent, #a855f7); font-size: .8em; flex: none; }
.spore-trivia-choice.is-right { background: rgba(34, 197, 94, .35); }
.spore-trivia-choice.is-wrong { opacity: .45; }
.spore-marble-canvas { flex: 1; min-height: 0; width: 100%; display: block; }
.spore-bars { display: flex; flex-direction: column; gap: calc(8px * var(--spore-mg-fit, 1)); font-size: calc(1em * var(--spore-mg-fit, 1)); flex: 1 0 auto; justify-content: center; }
.spore-bar-row { display: grid; grid-template-columns: minmax(60px, 22%) 1fr auto; align-items: center; gap: 10px; }
.spore-bar-name { font-weight: 700; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.spore-bar-track { height: 1.1em; border-radius: 6px; background: rgba(255, 255, 255, .1); overflow: hidden; }
.spore-bar-track i { display: block; height: 100%; width: 0; background: var(--spore-accent, #a855f7); transition: width .6s cubic-bezier(.2, .8, .2, 1); }
.spore-bar-value { font-variant-numeric: tabular-nums; font-weight: 700; font-size: .85em; }
.spore-bar-row.is-winner .spore-bar-name { color: #facc15; }
.spore-tug { display: grid; grid-template-columns: 1fr 1fr; gap: 10px 16px; }
.spore-tug-side { display: flex; align-items: baseline; gap: 10px; min-width: 0; }
.spore-tug-side + .spore-tug-side { flex-direction: row-reverse; }
.spore-tug-side b { font-size: 1.1em; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.spore-tug-side span { font-variant-numeric: tabular-nums; font-weight: 700; font-size: .85em; opacity: .85; }
.spore-tug-side.is-winner b { color: #facc15; }
.spore-tug-rope { grid-column: 1 / -1; position: relative; display: flex; height: 1.5em; align-items: center; }
.spore-tug-half { display: block; height: .55em; transition: width .5s cubic-bezier(.2, .8, .2, 1); }
.spore-tug-half:first-child { border-radius: .3em 0 0 .3em; }
.spore-tug-half:nth-child(2) { border-radius: 0 .3em .3em 0; }
.spore-tug-rope u { position: absolute; left: 50%; top: 0; bottom: 0; width: 3px; margin-left: -1.5px; border-radius: 2px; background: rgba(255, 255, 255, .45); }
.spore-tug-rope em { position: absolute; top: 50%; width: 1.3em; height: 1.3em; margin: -.65em 0 0 -.65em; border-radius: 50%; background: #fff; box-shadow: 0 2px 8px rgba(0, 0, 0, .45); transition: left .5s cubic-bezier(.2, .8, .2, 1); }
.spore-bar-row.is-winner .spore-bar-name::before { content: '\\1F3C6  '; }
.spore-plinko { display: flex; flex-direction: column; gap: 10px; padding: 16px 18px; box-sizing: border-box; border-radius: 16px; background: rgba(15, 15, 25, .86); transition: opacity .35s ease, transform .35s ease; }
.spore-plinko.is-hidden { opacity: 0; transform: translateY(12px); pointer-events: none; }
.spore-plinko-canvas { flex: 1; min-height: 0; width: 100%; display: block; }
.spore-live_chart { display: flex; flex-direction: column; gap: 6px; padding: 12px 14px; box-sizing: border-box; border-radius: 14px; background: rgba(15, 15, 25, .78); }
.spore-chart-head { display: flex; align-items: baseline; justify-content: space-between; gap: 10px; }
.spore-chart-title { font-weight: 700; opacity: .85; font-size: .8em; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.spore-chart-value { font-weight: 800; font-variant-numeric: tabular-nums; white-space: nowrap; }
.spore-chart-svg { flex: 1; min-height: 0; width: 100%; display: block; overflow: visible; }
.spore-chart-line { fill: none; stroke: var(--spore-accent, #a855f7); stroke-width: 2.5; vector-effect: non-scaling-stroke; stroke-linejoin: round; stroke-linecap: round; }
.spore-chart-area { fill: var(--spore-accent, #a855f7); opacity: .22; stroke: none; }
.spore-live_chart[data-spore-chart-style="line"] .spore-chart-area { display: none; }
.spore-live_chart[data-spore-chart-style="bars"] .spore-chart-area { opacity: .85; }
.spore-live_chart[data-spore-chart-style="bars"] .spore-chart-line { display: none; }
.spore-chart-foot { display: flex; justify-content: space-between; font-size: .6em; opacity: .7; font-variant-numeric: tabular-nums; }
.spore-live_chart[data-spore-chart-minmax="false"] .spore-chart-foot { display: none; }
@property --spore-frame-angle { syntax: '<angle>'; inherits: false; initial-value: 0deg; }
.spore-cam_frame { box-sizing: border-box; pointer-events: none; }
.spore-frame-ring { position: absolute; inset: 0; box-sizing: border-box; border-radius: var(--frame-radius, 18px); border: var(--frame-w, 8px) solid var(--frame-color, #a855f7); transition: border-color .4s ease, box-shadow .4s ease; }
.spore-cam_frame[data-spore-frame-style="neon"] .spore-frame-ring { box-shadow: 0 0 14px var(--frame-color, #a855f7), inset 0 0 12px var(--frame-color, #a855f7); }
.spore-cam_frame[data-spore-frame-style="gradient"] .spore-frame-ring { border-color: transparent; background: conic-gradient(from var(--spore-frame-angle), var(--frame-color, #a855f7), var(--frame-react, #facc15), var(--frame-color, #a855f7)) border-box; -webkit-mask: linear-gradient(#000 0 0) padding-box, linear-gradient(#000 0 0); -webkit-mask-composite: xor; mask-composite: exclude; animation: sporeFrameSpin 6s linear infinite; }
@keyframes sporeFrameSpin { to { --spore-frame-angle: 360deg; } }
.spore-cam_frame.is-glow .spore-frame-ring { border-color: var(--frame-react, #facc15); box-shadow: 0 0 24px 4px var(--frame-react, #facc15), inset 0 0 16px var(--frame-react, #facc15); animation: sporeFrameGlow 1.6s ease-in-out infinite alternate; }
@keyframes sporeFrameGlow { from { box-shadow: 0 0 10px 1px var(--frame-react, #facc15), inset 0 0 8px var(--frame-react, #facc15); } to { box-shadow: 0 0 30px 6px var(--frame-react, #facc15), inset 0 0 20px var(--frame-react, #facc15); } }
.spore-cam_frame.is-beat .spore-frame-ring { animation: sporeFrameBeat var(--frame-beat-ms, 1000ms) ease-in-out infinite; }
@keyframes sporeFrameBeat { 0%, 40%, 100% { transform: scale(1); } 12% { transform: scale(1.012); box-shadow: 0 0 18px var(--frame-react, #facc15); } 26% { transform: scale(1.006); } }
.spore-cam_frame.is-pulse .spore-frame-ring { animation: sporeFramePulse var(--frame-pulse-ms, 1200ms) ease-out; }
@keyframes sporeFramePulse { 0% { border-color: var(--frame-flash, #facc15); box-shadow: 0 0 0 0 var(--frame-flash, #facc15); } 25% { border-color: var(--frame-flash, #facc15); box-shadow: 0 0 34px 8px var(--frame-flash, #facc15), inset 0 0 20px var(--frame-flash, #facc15); } 100% { box-shadow: 0 0 0 0 transparent; } }
.spore-frame-label { position: absolute; left: 50%; bottom: 0; transform: translate(-50%, 50%); padding: .2em .9em; border-radius: 999px; background: var(--frame-color, #a855f7); font-weight: 700; white-space: nowrap; transition: background .4s ease; }
.spore-frame-label:empty { display: none; }
.spore-song_queue { display: flex; flex-direction: column; gap: 6px; padding: 14px 18px; box-sizing: border-box; border-radius: 14px; background: rgba(15, 15, 25, .85); border-left: 6px solid var(--spore-accent, #1db954); overflow: hidden; transition: opacity .35s ease, transform .35s ease; }
.spore-song_queue.is-empty[data-spore-sq-hide-empty="true"] { opacity: 0; transform: translateY(10px); }
.spore-sq-title { font-size: .65em; font-weight: 800; text-transform: uppercase; letter-spacing: .06em; color: var(--spore-accent, #1db954); }
.spore-sq-title:empty, .spore-sq-by:empty, .spore-sq-list:empty { display: none; }
.spore-sq-now { font-weight: 700; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; flex: none; }
.spore-song_queue:not(.is-empty) .spore-sq-now::before { content: '\\266A  '; color: var(--spore-accent, #1db954); }
.spore-song_queue.is-empty .spore-sq-now { font-weight: 500; opacity: .75; white-space: normal; }
.spore-sq-by { font-size: .7em; opacity: .75; }
.spore-sq-list { display: flex; flex-direction: column; gap: 2px; margin-top: 4px; min-height: 0; overflow: hidden; }
.spore-viewer_queue { display: flex; flex-direction: column; gap: 6px; padding: 14px 18px; box-sizing: border-box; border-radius: 14px; background: rgba(15, 15, 25, .85); border-left: 6px solid var(--spore-accent, #38bdf8); overflow: hidden; transition: opacity .35s ease, transform .35s ease; }
.spore-viewer_queue.is-closed[data-spore-vq-hide-closed="true"] { opacity: 0; transform: translateY(10px); }
.spore-vq-head { display: flex; align-items: baseline; gap: 8px; }
.spore-vq-title { flex: 1; font-size: .65em; font-weight: 800; text-transform: uppercase; letter-spacing: .06em; color: var(--spore-accent, #38bdf8); }
.spore-vq-count { font-size: .65em; font-weight: 700; opacity: .8; font-variant-numeric: tabular-nums; }
.spore-vq-title:empty, .spore-vq-playing:empty, .spore-vq-foot:empty { display: none; }
.spore-vq-playing { font-weight: 700; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; flex: none; }
.spore-vq-playing::before { content: '\\25B6  '; color: var(--spore-accent, #38bdf8); }
.spore-vq-list { display: flex; flex-direction: column; gap: 2px; min-height: 0; overflow: hidden; }
.spore-vq-row { flex: none; font-size: .75em; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.spore-vq-row b { display: inline-block; min-width: 1.8em; opacity: .7; font-variant-numeric: tabular-nums; }
.spore-vq-note { opacity: .65; }
.spore-vq-foot { font-size: .7em; opacity: .75; }
.spore-ad_countdown { display: flex; flex-direction: column; justify-content: center; gap: 8px; padding: 12px 18px; box-sizing: border-box; border-radius: 14px; background: rgba(15, 15, 25, .85); transition: opacity .35s ease, transform .35s ease; }
.spore-ad_countdown.is-idle { opacity: 0; transform: translateY(10px); pointer-events: none; }
.spore-ad-text { flex: none; font-weight: 800; font-variant-numeric: tabular-nums; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.spore-ad-bar { flex: none; height: 6px; border-radius: 3px; background: rgba(255, 255, 255, .15); overflow: hidden; }
.spore-ad-bar i { display: block; height: 100%; width: 100%; background: var(--spore-accent, #f59e0b); transition: width .25s linear; }
.spore-ad_countdown[data-spore-ad-bar="false"] .spore-ad-bar { display: none; }
.spore-ad_countdown[data-state="break"] .spore-ad-bar i { background: #22c55e; }
.spore-sq-row { flex: none; font-size: .7em; opacity: .85; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.spore-sq-row-by { opacity: .7; }
.spore-qa_card { display: flex; flex-direction: column; justify-content: center; gap: 6px; padding: 16px 20px; box-sizing: border-box; border-radius: 14px; background: rgba(15, 15, 25, .85); border-left: 6px solid var(--spore-accent, #22c55e); transition: opacity .35s ease, transform .35s ease; }
.spore-qa_card.is-empty[data-spore-qa-hide-empty="true"] { opacity: 0; transform: translateY(10px); }
.spore-qa_card.is-new { animation: sporeQaIn .45s ease-out both; }
@keyframes sporeQaIn { from { opacity: 0; transform: translateY(12px) scale(.98); } to { opacity: 1; transform: none; } }
.spore-qa-name { font-size: .7em; font-weight: 700; opacity: .8; text-transform: uppercase; letter-spacing: .05em; }
.spore-qa-name:empty { display: none; }
.spore-qa-text { font-weight: 700; line-height: 1.3; overflow-wrap: anywhere; }
.spore-qa_card.is-empty .spore-qa-text { font-weight: 500; opacity: .75; }
.spore-qa-count { font-size: .65em; opacity: .7; }
.spore-qa-count:empty { display: none; }
.spore-shoutout_card { display: flex; flex-direction: column; gap: 12px; padding: 16px; box-sizing: border-box; border-radius: 16px; background: rgba(15, 15, 25, .88); border-left: 6px solid var(--spore-accent, #9146ff); transition: opacity .35s ease, transform .35s ease; }
.spore-shoutout_card.is-hidden { opacity: 0; transform: translateY(16px); pointer-events: none; }
.spore-instant_replay { overflow: hidden; box-sizing: border-box; border-radius: 12px; border: 4px solid var(--spore-accent, #ef4444); background: #000; transition: opacity .3s ease, transform .3s ease; }
.spore-instant_replay.is-hidden { opacity: 0; transform: scale(.96); pointer-events: none; }
.spore-replay-video { position: absolute; inset: 0; width: 100%; height: 100%; object-fit: cover; background: #000; }
.spore-instant_replay[data-spore-replay-fit="contain"] .spore-replay-video { object-fit: contain; }
.spore-replay-label { position: absolute; top: 12px; left: 12px; padding: 4px 12px; border-radius: 999px; font-weight: 800; font-size: .8em; background: var(--spore-accent, #ef4444); text-transform: uppercase; letter-spacing: .05em; }
.spore-replay-label:empty { display: none; }
.spore-replay-sample { position: absolute; inset: 0; display: flex; align-items: center; justify-content: center; padding: 1em; box-sizing: border-box; text-align: center; font-weight: 700; color: rgba(255, 255, 255, .8); background: repeating-linear-gradient(45deg, #1f2937 0 24px, #111827 24px 48px); }
.spore-so-head { display: flex; align-items: center; gap: 14px; min-width: 0; }
.spore-so-avatar { width: 72px; height: 72px; border-radius: 50%; flex: none; object-fit: cover; border: 3px solid var(--spore-accent, #9146ff); background: rgba(255, 255, 255, .1); }
.spore-so-text { display: flex; flex-direction: column; min-width: 0; }
.spore-so-title { font-weight: 800; font-size: 1.15em; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.spore-so-sub { opacity: .8; font-size: .8em; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.spore-so-sub:empty { display: none; }
.spore-so-clip { flex: 1; min-height: 0; border-radius: 10px; overflow: hidden; }
.spore-so-clip:empty { display: none; }
.spore-so-clip iframe { width: 100%; height: 100%; border: 0; display: block; }
.spore-leaderboard { display: flex; flex-direction: column; gap: 6px; }
.spore-lb-title { font-weight: 800; font-size: 1.1em; }
.spore-lb-title:empty { display: none; }
.spore-lb-rows { display: flex; flex-direction: column; gap: 4px; }
.spore-lb-row { display: flex; justify-content: space-between; gap: 12px; }
.spore-lb-row.is-first { color: var(--spore-lb-first, #facc15); font-weight: 700; }
.spore-lb-name { min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.spore-lb-value { flex: 0 0 auto; font-variant-numeric: tabular-nums; }
.spore-lb-empty { opacity: .7; }
.spore-credits { overflow: hidden; text-align: center; }
.spore-credits-reel { position: absolute; left: 0; right: 0; top: 0; display: flex; flex-direction: column; gap: 4px; will-change: transform; }
.spore-credits-title { font-size: 1.6em; font-weight: 800; margin-bottom: 28px; }
.spore-credits-heading { color: var(--spore-credits-heading, #c4b5fd); font-size: var(--spore-credits-heading-size, 30px); font-weight: 800; margin: 26px 0 8px; }
.spore-credits-end { font-size: 1.3em; font-weight: 700; margin-top: 40px; }
.spore-train_meter { display: flex; flex-direction: column; justify-content: center; gap: 6px; transition: opacity .4s ease, transform .4s ease; }
.spore-train_meter.is-idle { opacity: 0; transform: translateY(8px); }
.spore-train-head { display: flex; align-items: baseline; justify-content: space-between; gap: 10px; font-weight: 800; }
.spore-train-level { opacity: .9; }
.spore-train-bar { position: relative; flex: none; height: 18px; border-radius: 999px; overflow: hidden; }
.spore-train-fill { height: 100%; width: 0; border-radius: inherit; transition: width .5s cubic-bezier(.2,.8,.2,1); }
.spore-train_meter.is-done .spore-train-fill { animation: sporeTrainPulse .9s ease-in-out infinite alternate; }
@keyframes sporeTrainPulse { from { filter: brightness(1); } to { filter: brightness(1.5); } }
.spore-train-foot { display: flex; justify-content: space-between; font-size: .8em; opacity: .85; }
.spore-train-timer { flex: none; height: 4px; border-radius: 999px; overflow: hidden; background: rgba(255,255,255,0.12); }
.spore-train-timer-fill { height: 100%; width: 0; transition: width .25s linear; }
.spore-emote_rain .spore-emote { position: absolute; left: 0; top: 0; object-fit: contain; will-change: transform, opacity; }
.spore-confetti-canvas { position: absolute; left: 0; top: 0; width: 100%; height: 100%; display: block; }
.spore-wheel { overflow: visible; }
.spore-wheel-rotor {
  position: relative; z-index: 1; width: 100%; height: 100%;
  border-radius: 50%; overflow: hidden;
}
.spore-wheel-pointer {
  position: absolute; z-index: 3; width: 22px; height: 26px;
  pointer-events: none;
  filter: drop-shadow(0 1px 1px rgba(0,0,0,.45));
}
.spore-wheel-pointer svg { display: block; width: 100%; height: 100%; }
.spore-wheel-label {
  position: absolute; z-index: 4; left: 0; right: 0; text-align: center;
  line-height: 1.2; pointer-events: none;
  text-shadow: 0 1px 2px rgba(0,0,0,.65);
}
.spore-now_playing, .spore-now-playing {
  display: flex; align-items: center; gap: 10px; overflow: hidden; box-sizing: border-box;
}
.spore-np-art { width: 56px; height: 56px; object-fit: cover; border-radius: 4px; flex: 0 0 auto; }
.spore-np-meta { flex: 1; min-width: 0; }
.spore-np-title, .spore-np-artist { white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.spore-np-artist { font-size: 0.8em; }
.spore-np-bar { height: 4px; background: rgba(255,255,255,.2); border-radius: 2px; margin-top: 6px; }
.spore-np-fill { height: 100%; width: 0; background: #1db954; border-radius: 2px; }
.spore-qr, .spore-embed { overflow: hidden; }
.spore-qr-host, .spore-qr-host svg { width: 100%; height: 100%; display: block; }
.spore-embed-frame { border: 0; width: 100%; height: 100%; background: transparent; }
.spore-stat_card, .spore-stat-card {
  display: flex; align-items: center; gap: 10px; box-sizing: border-box; overflow: hidden;
}
.spore-stat-icon { font-size: 0.9em; line-height: 1; }
.spore-stat-copy { min-width: 0; }
.spore-stat-label { font-size: 0.5em; line-height: 1.2; }
.spore-stat-value { line-height: 1.1; }
.spore-stat-label, .spore-stat-value { white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.spore-poll {
  --sp-bar: #a855f7; --sp-bar2: #a855f7; --sp-track: rgba(255,255,255,0.15); --sp-win: #facc15;
  --sp-barh: 12px; --sp-radius: 12px;
  display: flex; flex-direction: column; box-sizing: border-box; overflow: hidden;
  padding: 14px 16px; gap: 10px;
}
.spore-poll.has-shadow { box-shadow: 0 10px 40px rgba(0,0,0,0.35), inset 0 1px 0 rgba(255,255,255,0.08); }
.spore-poll-head { display: flex; align-items: center; gap: 0.5em; min-width: 0; }
.spore-poll-head[hidden], .spore-poll-chip[hidden], .spore-poll-foot[hidden],
.spore-poll-kw[hidden], .spore-poll-meta[hidden] { display: none !important; }
.spore-poll-title { flex: 1 1 auto; min-width: 0; font-weight: 800; font-size: 1.05em; line-height: 1.15; overflow-wrap: anywhere; }
.spore-poll-title:empty { display: none; }
.spore-poll-chip { margin-left: auto; flex: none; display: inline-flex; align-items: center; gap: 0.4em; padding: 0.2em 0.65em; border-radius: 999px;
  font-size: 0.62em; font-weight: 700; white-space: nowrap; background: rgba(255,255,255,0.1); font-variant-numeric: tabular-nums; }
.spore-poll-chip.is-live::before { content: ''; width: 0.6em; height: 0.6em; border-radius: 50%; background: #22c55e; box-shadow: 0 0 0 0.2em rgba(34,197,94,0.3); }
.spore-poll-timer { display: flex; flex-direction: column; margin-top: -4px; }
.spore-poll-timer[hidden] { display: none !important; }
.spore-poll-timer-text { display: none; }
.spore-poll-timer-track { height: 4px; border-radius: 2px; background: var(--sp-track); overflow: hidden; }
.spore-poll-timer-fill { height: 100%; width: 0; border-radius: 2px; background: linear-gradient(90deg, var(--sp-bar), var(--sp-bar2)); }
.spore-poll-options { position: relative; overflow: hidden; min-height: 0; }
.spore-poll-page { display: flex; flex-direction: column; width: 100%; }
.spore-poll-page.is-horizontal { flex-direction: row; align-items: stretch; height: 100%; }
.spore-poll-page.is-exiting {
  position: absolute; left: 0; right: 0; top: 0; pointer-events: none;
}
.spore-poll-page.is-slide_horizontal { animation: sporePollSlideXIn ease both; }
.spore-poll-page.is-slide_vertical { animation: sporePollSlideYIn ease both; }
.spore-poll-page.is-fade { animation: sporePollFadeIn ease both; }
.spore-poll-page.is-exit-slide_horizontal { animation: sporePollSlideXOut ease both; }
.spore-poll-page.is-exit-slide_vertical { animation: sporePollSlideYOut ease both; }
.spore-poll-page.is-exit-fade { animation: sporePollFadeOut ease both; }
@keyframes sporePollSlideXIn { from { transform: translateX(100%); } to { transform: translateX(0); } }
@keyframes sporePollSlideXOut { from { transform: translateX(0); } to { transform: translateX(-100%); } }
@keyframes sporePollSlideYIn { from { transform: translateY(100%); } to { transform: translateY(0); } }
@keyframes sporePollSlideYOut { from { transform: translateY(0); } to { transform: translateY(-100%); } }
@keyframes sporePollFadeIn { from { opacity: 0; } to { opacity: 1; } }
@keyframes sporePollFadeOut { from { opacity: 1; } to { opacity: 0; } }
@keyframes sporePollPulse { 0%, 100% { filter: brightness(1); } 50% { filter: brightness(1.35); } }
.spore-poll-option { position: relative; min-width: 0; flex: 0 0 auto; transition: opacity 0.4s ease; }
.spore-poll-page.is-horizontal .spore-poll-option { flex: 1 1 0; }
.spore-poll-row { display: flex; align-items: baseline; gap: 0.4em; min-width: 0; }
.spore-poll-name { flex: 0 1 auto; font-weight: 650; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; min-width: 0; }
.spore-poll-kw { flex: 0 12 auto; min-width: 0; overflow: hidden; text-overflow: ellipsis; font-family: ui-monospace, Menlo, Consolas, monospace; font-size: 0.62em; font-weight: 700; padding: 0.15em 0.5em;
  border-radius: 0.4em; background: rgba(255,255,255,0.1); opacity: 0.9; white-space: nowrap; }
.spore-poll-meta { margin-left: auto; flex: none; padding-left: 0.4em; font-size: 0.82em; opacity: 0.9; white-space: nowrap; font-variant-numeric: tabular-nums; }
.spore-poll-rank { flex: none; align-self: center; width: 1.4em; height: 1.4em; border-radius: 50%; display: inline-flex; align-items: center; justify-content: center;
  font-size: 0.62em; font-weight: 800; background: rgba(255,255,255,0.12); }
.spore-poll-bar { height: var(--sp-barh); margin-top: 0.3em; border-radius: var(--sp-radius); background: var(--sp-track); overflow: hidden; }
.spore-poll-bar-fill { height: 100%; width: var(--sp-fill, 0%); border-radius: inherit; background: linear-gradient(90deg, var(--sp-bar), var(--sp-bar2)); }
.spore-poll.is-animated .spore-poll-bar-fill { transition: width 0.6s cubic-bezier(.2,.8,.2,1), height 0.6s cubic-bezier(.2,.8,.2,1); }
.spore-poll-foot { display: flex; justify-content: space-between; gap: 1em; font-size: 0.62em; font-weight: 600; opacity: 0.75; }
.spore-poll-total { margin-left: auto; white-space: nowrap; }
/* Leader while voting, winner after. */
.spore-poll.is-leader-on:not(.is-ended) .spore-poll-option.is-leader .spore-poll-bar-fill { box-shadow: 0 0 14px var(--sp-bar2); }
.spore-poll.is-leader-on:not(.is-ended) .spore-poll-option.is-leader .spore-poll-rank { background: var(--sp-bar); }
.spore-poll-option.is-winner .spore-poll-name { color: var(--sp-win); font-weight: 800; }
.spore-poll-option.is-winner .spore-poll-name::before { content: '\\1F3C6  '; }
.spore-poll-option.is-winner .spore-poll-bar-fill { background: var(--sp-win); }
.spore-poll.fx-glow .spore-poll-option.is-winner .spore-poll-bar-fill { box-shadow: 0 0 22px var(--sp-win); }
.spore-poll.fx-pulse .spore-poll-option.is-winner .spore-poll-bar-fill { animation: sporePollPulse 1.4s ease-in-out infinite; }
.spore-poll.is-ended.is-dim-losers .spore-poll-option:not(.is-winner) { opacity: 0.45; }
/* Inside: thick bars with the labels on top. */
.spore-poll.is-style-inside .spore-poll-bar { height: 2.1em; margin: 0; }
.spore-poll.is-style-inside .spore-poll-row { position: absolute; left: 0; right: 0; top: 0; height: 2.1em; align-items: center; padding: 0 0.7em;
  z-index: 1; text-shadow: 0 1px 2px rgba(0,0,0,0.5); box-sizing: border-box; }
.spore-poll.is-style-inside .spore-poll-option.is-winner .spore-poll-name,
.spore-poll.is-style-cards .spore-poll-option.is-winner .spore-poll-name { color: inherit; }
/* Cards: side-by-side tiles, the fill rises from the bottom. */
.spore-poll.is-style-cards .spore-poll-option { border-radius: var(--sp-radius); background: var(--sp-track); overflow: hidden; display: flex; flex-direction: column;
  justify-content: flex-end; min-height: 4.5em; padding: 0.5em; box-sizing: border-box; }
.spore-poll.is-style-cards .spore-poll-row { position: relative; z-index: 1; flex-direction: column; align-items: flex-start; gap: 0.15em; }
.spore-poll.is-style-cards .spore-poll-meta { order: -1; margin: 0; padding: 0; font-size: 1.15em; font-weight: 900; opacity: 1; }
.spore-poll.is-style-cards .spore-poll-name { font-size: 0.78em; max-width: 100%; }
.spore-poll.is-style-cards .spore-poll-kw { max-width: 100%; overflow: hidden; text-overflow: ellipsis; box-sizing: border-box; }
.spore-poll.is-style-cards .spore-poll-bar { position: absolute; inset: 0; height: auto; margin: 0; border-radius: inherit; background: transparent; }
.spore-poll.is-style-cards .spore-poll-bar-fill { position: absolute; left: 0; right: 0; bottom: 0; width: 100%; height: var(--sp-fill, 0%);
  border-radius: 0; background: linear-gradient(0deg, var(--sp-bar), var(--sp-bar2)); opacity: 0.85; }
.spore-poll.is-style-cards .spore-poll-option.is-winner .spore-poll-bar-fill { background: var(--sp-win); }
.spore-prediction {
  --sp-track: rgba(255,255,255,0.15); --sp-win: #facc15; --sp-barh: 12px; --sp-radius: 12px;
  display: flex; flex-direction: column; box-sizing: border-box; overflow: hidden; padding: 14px 16px; gap: 10px;
}
.spore-prediction.has-shadow { box-shadow: 0 10px 40px rgba(0,0,0,0.35), inset 0 1px 0 rgba(255,255,255,0.08); }
.spore-pred-head { display: flex; align-items: center; gap: 0.5em; min-width: 0; }
.spore-pred-head[hidden], .spore-pred-chip[hidden], .spore-pred-foot[hidden], .spore-pred-timer[hidden],
.spore-pred-pct[hidden], .spore-pred-stats[hidden], .spore-pred-top[hidden] { display: none !important; }
.spore-pred-title { flex: 1 1 auto; min-width: 0; font-weight: 800; font-size: 1.05em; line-height: 1.15; overflow-wrap: anywhere; }
.spore-pred-title:empty { display: none; }
.spore-pred-chip { margin-left: auto; flex: none; display: inline-flex; align-items: center; gap: 0.4em; padding: 0.2em 0.65em; border-radius: 999px;
  font-size: 0.62em; font-weight: 700; white-space: nowrap; background: rgba(255,255,255,0.1); font-variant-numeric: tabular-nums; }
.spore-pred-chip.is-live::before { content: ''; width: 0.6em; height: 0.6em; border-radius: 50%; background: #22c55e; box-shadow: 0 0 0 0.2em rgba(34,197,94,0.3); }
.spore-prediction.is-resolved .spore-pred-chip { background: var(--sp-win); color: #111827; }
.spore-pred-timer { display: flex; flex-direction: column; margin-top: -4px; }
.spore-pred-timer-track { height: 4px; border-radius: 2px; background: var(--sp-track); overflow: hidden; }
.spore-pred-timer-fill { height: 100%; width: 0; border-radius: 2px; background: #22c55e; }
.spore-pred-outcomes { display: flex; flex-direction: column; min-height: 0; }
.spore-pred-outcome[hidden] { display: none; }
.spore-pred-outcome.is-turned { animation: sporePredTurn .4s ease both; }
@keyframes sporePredTurn { from { opacity: 0; transform: translateX(16px); } to { opacity: 1; transform: none; } }
.spore-pred-outcome { --sp-pc: #387aff; position: relative; min-width: 0; transition: opacity 0.4s ease; }
.spore-pred-row { display: flex; align-items: baseline; gap: 0.4em; min-width: 0; }
.spore-pred-name { flex: 0 1 auto; min-width: 0; font-weight: 700; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; color: var(--sp-pc); }
.spore-pred-pct { margin-left: auto; flex: none; font-weight: 800; font-variant-numeric: tabular-nums; }
.spore-pred-bar { height: var(--sp-barh); margin-top: 0.3em; border-radius: var(--sp-radius); background: var(--sp-track); overflow: hidden; }
.spore-pred-bar-fill { height: 100%; width: 0; border-radius: inherit; background: var(--sp-pc); }
.spore-prediction.is-animated .spore-pred-bar-fill { transition: width 0.6s cubic-bezier(.2,.8,.2,1); }
.spore-pred-stats { display: flex; flex-wrap: wrap; gap: 0.9em; margin-top: 0.25em; font-size: 0.66em; font-weight: 650; opacity: 0.85; font-variant-numeric: tabular-nums; }
.spore-pred-stat.is-points::after { content: ' pts'; opacity: 0.75; }
.spore-pred-stat.is-users::after { content: ' users'; opacity: 0.75; }
.spore-pred-top { margin-top: 0.15em; font-size: 0.62em; opacity: 0.75; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.spore-pred-foot { display: flex; justify-content: space-between; gap: 1em; font-size: 0.62em; font-weight: 600; opacity: 0.75; }
.spore-pred-total { margin-left: auto; white-space: nowrap; }
.spore-pred-outcome.is-winner .spore-pred-name { color: var(--sp-win); font-weight: 800; }
.spore-pred-outcome.is-winner .spore-pred-name::before { content: '\\1F3C6  '; }
.spore-pred-outcome.is-winner .spore-pred-bar-fill { background: var(--sp-win); }
.spore-prediction.fx-glow .spore-pred-outcome.is-winner .spore-pred-bar-fill { box-shadow: 0 0 22px var(--sp-win); }
.spore-prediction.fx-pulse .spore-pred-outcome.is-winner .spore-pred-bar-fill { animation: sporePollPulse 1.4s ease-in-out infinite; }
.spore-prediction.is-resolved.is-dim-losers .spore-pred-outcome:not(.is-winner) { opacity: 0.45; }
.spore-prediction.is-canceled .spore-pred-outcome { opacity: 0.55; }
.spore-pred-stat.is-users.is-one::after { content: ' user'; }
""".strip()


# Text wrapped in [[double brackets]] (sporeAccentHtml in the data runtime).
ACCENT_CSS = """
.spore-accent {
  color: var(--spore-accent, inherit); background: var(--spore-accent-bg, transparent);
  padding: 0 0.25em; border-radius: 0.3em; box-decoration-break: clone; -webkit-box-decoration-break: clone;
}
""".strip()


_WIDGET_TYPES = frozenset({"list", "wheel", "now_playing", "qr", "embed", "stat_card", "poll", "prediction", "confetti",
                           "game_panel", "emote_rain", "train_meter", "leaderboard", "credits",
                           "subathon_timer", "shoutout_card", "qa_card", "trivia", "marble_race", "bar_race",
                           "plinko", "instant_replay", "song_queue",
                           "live_chart", "cam_frame", "viewer_queue", "ad_countdown", "archipelago_feed", "hype_cup",
                           *KIT_FIELDS})


_CSS_PX_RE = re.compile(r"(?<![\w.#-])(-?(?:\d+\.?\d*|\.\d+))px\b")


def element_scale(element: Dict[str, Any]) -> float:
    """How much a block was scaled in the editor (``ui_scale``); 1.0 when it wasn't or it isn't a usable number."""
    raw = element.get("ui_scale") if isinstance(element, dict) else None
    if isinstance(raw, bool) or not isinstance(raw, (int, float)):
        return 1.0
    return float(raw) if 0.001 <= raw <= 1000 else 1.0


def widget_scale(element: Dict[str, Any]) -> float:
    """``element_scale`` of a widget (the blocks ``WIDGET_CSS`` styles); 1.0 for every other block."""
    if str(element.get("type") or "").lower() not in _WIDGET_TYPES:
        return 1.0
    return element_scale(element)


def scalable_css(css: str) -> str:
    """The same rules with every pixel length multiplied by ``--spore-k`` (1 when it isn't set)."""
    return _CSS_PX_RE.sub(r"calc(\1px * var(--spore-k, 1))", css)


def _widget_css(elements: List[Dict[str, Any]]) -> str:
    """``WIDGET_CSS``; once a widget is scaled, its fixed pixels follow that widget's ``--spore-k``."""
    if all(widget_scale(e) == 1.0 for e in elements or [] if isinstance(e, dict)):
        return WIDGET_CSS
    return scalable_css(WIDGET_CSS)


def _elements_need_widget_css(elements: List[Dict[str, Any]]) -> bool:
    for element in elements or []:
        if not isinstance(element, dict):
            continue
        if str(element.get("type") or "").lower() in _WIDGET_TYPES:
            return True
    return False


def _elements_need_progress_bar_css(elements: List[Dict[str, Any]]) -> bool:
    """True when the template includes at least one progress bar element."""
    for element in elements or []:
        if not isinstance(element, dict):
            continue
        if str(element.get("type") or "").lower() == "progress_bar":
            return True
    return False


def _elements_need_marquee_css(elements: List[Dict[str, Any]]) -> bool:
    """True when any element scrolls: a marquee, or a counter / data display with Scroll on."""
    from .template_codegen import _wants_scroll

    return any(isinstance(element, dict) and _wants_scroll(element) for element in elements or [])


def _elements_need_divider_css(elements: List[Dict[str, Any]]) -> bool:
    return any(
        isinstance(element, dict) and str(element.get("type") or "").lower() == "divider"
        for element in elements or []
    )


# Blocks whose text turns [[double brackets]] into highlights (sporeSetTextContent).
_ACCENT_TYPES = frozenset({"text", "marquee", "counter", "data_display"})


def _elements_need_accent_css(elements: List[Dict[str, Any]]) -> bool:
    return any(
        isinstance(element, dict) and str(element.get("type") or "").lower() in _ACCENT_TYPES
        for element in elements or []
    )


def _bindings_need_preset_css(elements: List[Dict[str, Any]]) -> bool:
    """Keyframe utility classes (.sporeShake, .sporePop) used by flash_class."""
    for element in elements or []:
        if not isinstance(element, dict):
            continue
        if _element_uses_animations(element):
            return True
        for binding in element.get("bindings") or []:
            if not isinstance(binding, dict):
                continue
            for act, _args, _d in _binding_action_steps(binding):
                if act == "flash_class":
                    return True
        if _feeds_need_preset_css(element):
            return True
    return False


def _feeds_need_preset_css(element: Dict[str, Any]) -> bool:
    """A rule (feed) that plays an animation class or a show_for entrance/exit of its own."""
    for feed in element.get("data_feed") or []:
        if not isinstance(feed, dict) or feed.get("enabled") is False:
            continue
        for action in feed.get("actions") or []:
            if not isinstance(action, dict):
                continue
            target = action.get("target")
            if target == "flash_class":
                return True
            opts = action.get("options") if isinstance(action.get("options"), dict) else {}
            if target == "show_for" and _step_uses_animation("show_for", opts):
                return True
    return False


_TOGGLE_JS = """
function sporeToggle(id) {
    var el = document.getElementById(id);
    if (!el) { return; }
    if (el.hasAttribute('data-spore-hidden')) {
        sporeShow(id, null);
    } else {
        sporeHide(id, null);
    }
}
""".strip()


# Events the boilerplate templates wire up themselves — those have
# bespoke handling (queue/instant alert lifecycle), so the auto-block
# must NOT add a duplicate ``socket.on`` for them. Every other event the
# user binds to (chat messages, pause toggles, refresh-alerts, …) needs a
# generic listener emitted alongside ``sporeApplyBindings`` because the
# boilerplate doesn't know about them in advance.
_BOILERPLATE_HANDLED_EVENTS = frozenset({"next_alert", "instant_alert"})


def compile_bindings(elements: List[Dict[str, Any]]) -> Dict[str, str]:
    """
    Compile every binding across every element into a JS block.

    Args:
        elements: The editor model's ``elements`` array. Each element may
            optionally have a ``bindings`` list.

    Returns:
        A dict with:

        - ``js``: ready-to-drop body for the ``SPORE_STUDIO:auto-*`` block.
          Contains ``sporeApplyBindings(eventName, payload)`` plus a
          ``socket.on`` registration for every non-built-in event used by
          a binding (chat, pause toggles, etc.).
        - ``css``: keyframe / animation class CSS for any animations the
          bindings reference. Empty string when no animation is used.
    """
    by_event: Dict[str, List[str]] = {}
    use_animation = False

    for element in elements or []:
        if not isinstance(element, dict):
            continue
        eid = element.get("id")
        bindings = element.get("bindings") or []
        if not eid or not isinstance(bindings, list):
            continue
        for bidx, binding in enumerate(bindings):
            if not isinstance(binding, dict):
                continue
            event = binding.get("event")
            action = binding.get("action")
            if not event or not action:
                continue
            if event == "twitch-api-response":
                filter_obj = _twitch_response_filter_dict(
                    binding, _twitch_request_id(eid, bidx)
                )
            else:
                filter_obj = binding.get("filter") or {}

            steps = _binding_action_steps(binding)
            if not steps:
                continue

            block: List[str] = []
            block.append(f"if ({_compile_filter(filter_obj)}) {{")
            for stmt in _compile_action_sequence(eid, steps, str(element.get("type") or "")):
                block.append("    " + stmt)
            block.append("}")
            by_event.setdefault(event, []).extend(block)

            if _element_uses_animations(element):
                use_animation = True
            for act, step_args, _delay in steps:
                if _step_uses_animation(act, step_args):
                    use_animation = True

    lines: List[str] = [
        "function sporeApplyBindings(eventName, payload) {",
        "    try {",
        "        console.log('[spore-studio] sporeApplyBindings', eventName, payload);",
        "    } catch (__sporeLog) {}",
    ]
    for event, statements in by_event.items():
        lines.append(f"    if (eventName === {_js_string(event)}) {{")
        for stmt in statements:
            lines.append("        " + stmt)
        lines.append("    }")
    # Rules on the alert this overlay plays run here too: at the queue's dequeue (queued
    # overlays) or on arrival and Activity Feed replays (instant overlays).
    lines.append("    if (typeof sporeFeedAlert === 'function') { sporeFeedAlert(eventName, payload); }")
    lines.append("}")
    lines.append("window.__sporeFeedAlertHook = true;")

    extra_events = sorted(
        ev for ev in by_event.keys()
        if ev not in _BOILERPLATE_HANDLED_EVENTS
    )
    if extra_events:
        lines.append("")
        lines.append(
            "// Auto-registered listeners for events the boilerplate does"
        )
        lines.append(
            "// not handle natively (chat messages, pause toggles, etc.)."
        )
        lines.append(
            "// Guarded with __sporeBoundEvents so a hot-reloaded auto-block"
        )
        lines.append("// never double-binds the same event on the same socket.")
        lines.append(
            "if (typeof socket !== 'undefined' && socket && socket.on) {"
        )
        lines.append("    window.__sporeBoundEvents = window.__sporeBoundEvents || {};")
        for event in extra_events:
            ev_str = _js_string(event)
            lines.append(f"    if (!window.__sporeBoundEvents[{ev_str}]) {{")
            lines.append(f"        window.__sporeBoundEvents[{ev_str}] = true;")
            lines.append(f"        socket.on({ev_str}, function (data) {{")
            lines.append("            try {")
            lines.append(
                f"                console.log('[spore-studio] socket.on', {ev_str}, data);"
            )
            lines.append(
                f"                sporeApplyBindings({ev_str}, data || {{}});"
            )
            lines.append("            } catch (err) {")
            lines.append(
                f"                console.error('[spore-studio] binding error on '"
                f" + {ev_str}, err);"
            )
            lines.append("            }")
            lines.append("        });")
            lines.append("    }")
        lines.append("}")

    js = "\n".join(lines)
    if _bindings_need_toggle(elements):
        js = _TOGGLE_JS + "\n\n" + js

    # One-shot Helix requests for twitch-api-response bindings (after listeners).
    twitch_emits: List[str] = []
    for element in elements or []:
        if not isinstance(element, dict):
            continue
        eid = element.get("id")
        bindings = element.get("bindings") or []
        if not eid or not isinstance(bindings, list):
            continue
        for bidx, binding in enumerate(bindings):
            if not isinstance(binding, dict):
                continue
            if binding.get("event") != "twitch-api-response":
                continue
            if not binding.get("action") or not binding_enabled(binding):
                continue
            rid = _twitch_request_id(eid, bidx)
            emit_js = _compile_twitch_emit_iife(binding, rid)
            if emit_js:
                twitch_emits.append(emit_js)

    if twitch_emits:
        js = js + "\n\n" + "\n\n".join(twitch_emits)

    # Hidden must beat inline display (centred text blocks are inline display:flex).
    css_parts: List[str] = ['.spore-element[data-spore-hidden="true"] { display: none !important; }']
    if use_animation or _bindings_need_preset_css(elements):
        css_parts.append(ANIMATION_CSS)
    if _elements_need_value_change_css(elements):
        css_parts.append(VALUE_CHANGE_ANIMATION_CSS)
    if _elements_need_counter_image_transition_css(elements):
        css_parts.append(COUNTER_IMAGE_TRANSITION_CSS)
    if _elements_need_progress_bar_css(elements):
        css_parts.append(PROGRESS_BAR_CSS)
        if uses_bar_shapes(elements):
            css_parts.append(BAR_SHAPE_CSS)
    if _elements_need_widget_css(elements):
        css_parts.append(_widget_css(elements))
    if _elements_need_marquee_css(elements):
        css_parts.append(MARQUEE_CSS)
    if _elements_need_divider_css(elements):
        css_parts.append(DIVIDER_CSS)
    if _elements_need_accent_css(elements):
        css_parts.append(ACCENT_CSS)
    css = "\n\n".join(css_parts)
    return {"js": js, "css": css}
