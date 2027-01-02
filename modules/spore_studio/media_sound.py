# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Sound settings that an Audio or Video block only has once they are used.

* Audio: ``autoplay`` (plays when the overlay loads) and ``loop``.
* Video: ``video_volume``, ``video_fade_in_ms`` and ``video_fade_out_ms`` for the sound in the
  video file itself (``audio_*`` belong to the separate sound of the same block).

A block without these keys compiles to the page it always was. The overlay part is "Sound" in
``templates/_boilerplates/spore_data_runtime.js``.
"""
from __future__ import annotations

from typing import Any, Callable, Dict, List

AUDIO_KEYS = ("autoplay", "loop")
VIDEO_KEYS = ("video_volume", "video_fade_in_ms", "video_fade_out_ms")
KEYS = frozenset(AUDIO_KEYS + VIDEO_KEYS)

MAX_FADE_MS = 120000


def _props(element: Dict[str, Any]) -> Dict[str, Any]:
    props = element.get("props")
    return props if isinstance(props, dict) else {}


def _fade(value: Any) -> int:
    try:
        return max(0, min(MAX_FADE_MS, int(float(value or 0))))
    except (TypeError, ValueError, OverflowError):
        return 0


def _volume(value: Any) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return 1.0
    return max(0.0, min(1.0, number)) if number == number else 1.0


def has_video_sound(element: Dict[str, Any]) -> bool:
    """The video's own sound has a volume or fades, so the overlay has to set them."""
    return any(_props(element).get(key) is not None for key in VIDEO_KEYS)


def fade_ms(element: Dict[str, Any]) -> int:
    """How long the fades of a video's own sound take (0 while it is muted)."""
    props = _props(element)
    if str(element.get("type") or "").lower() != "video" or bool(props.get("muted", True)):
        return 0
    return _fade(props.get("video_fade_in_ms")) + _fade(props.get("video_fade_out_ms"))


def config_fields(element: Dict[str, Any], eid: str, exposed: Callable[[str], bool]) -> List[Dict[str, Any]]:
    """Source Settings rows, for the settings this block has."""
    props = _props(element)
    label = element.get("id", eid)
    rows: List[Dict[str, Any]] = []

    def add(key: str, kind: str, words: str, value: Any, about: str, **more: Any) -> None:
        if props.get(key) is not None and exposed(key):
            rows.append({"type": kind, "id": f"{eid}_{key}", "label": f"{label} {words}", "value": value,
                         **more, "description": about})

    etype = str(element.get("type") or "").lower()
    if etype == "audio":
        add("autoplay", "checkbox", "plays when the overlay loads", bool(props.get("autoplay")),
            f"Start '{label}' by itself when the overlay loads.")
        add("loop", "checkbox", "loop", bool(props.get("loop")), f"Start '{label}' again when it ends.")
    elif etype == "video":
        add("video_volume", "number", "video volume", _volume(props.get("video_volume")),
            f"How loud the sound of the video itself is (0–1) for '{label}'.", min=0, max=1, step=0.05)
        for key, words in (("video_fade_in_ms", "video sound fade-in (ms)"), ("video_fade_out_ms", "video sound fade-out (ms)")):
            add(key, "number", words, _fade(props.get(key)), f"{words.capitalize()} for '{label}' (0 = disabled).",
                min=0, max=MAX_FADE_MS)
    return rows
