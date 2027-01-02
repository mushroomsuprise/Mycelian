# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Boxes of a scene that a connector showed or hid while the stream runs.

Kept in memory only: the saved scene stays as it was designed, and a restart of Mycelian goes back
to it. Changing a box's Visible setting in Spore Studio also ends what a connector did to that box.
Open pages get the whole list of boxes each time (``spore_scene_boxes``), so none can miss a step.
"""

from __future__ import annotations

import logging
from typing import Any, Callable, Dict, Optional

from ..hub_safe_lock import HubSafeLock

logger = logging.getLogger(__name__)

EVENT = "spore_scene_boxes"
SHOW, HIDE, TOGGLE = "show", "hide", "toggle"

_lock = HubSafeLock()
_overrides: Dict[str, Dict[str, bool]] = {}  # scene address -> {box id: shown}


class SceneBoxError(Exception):
    """User-facing: the scene or the box isn't there."""


def overrides(route: str) -> Dict[str, bool]:
    with _lock:
        return dict(_overrides.get(route) or {})


def shown_boxes(model: Dict[str, Any]) -> Dict[str, bool]:
    """``{box id: shown}`` for every box of the scene, as viewers see it now."""
    live = overrides(model["route"])
    return {slot["id"]: live.get(slot["id"], slot["visible"]) for slot in model["slots"]}


def payload(model: Dict[str, Any]) -> Dict[str, Any]:
    return {"scene": model["route"], "boxes": shown_boxes(model)}


def set_box(route: str, box_id: str, mode: str, emit: Optional[Callable[[str, Any], Any]] = None) -> bool:
    """Show, hide or switch a box on every open page of the scene. Returns whether it is shown now."""
    from .containers import load_container

    model = load_container(route)
    if model is None:
        raise SceneBoxError(f"The scene \u201c{route}\u201d wasn't found.")
    slot = next((item for item in model["slots"] if item["id"] == box_id), None)
    if slot is None:
        raise SceneBoxError(f"The scene \u201c{model['name']}\u201d doesn't have this box any more.")
    with _lock:
        live = _overrides.setdefault(model["route"], {})
        before = live.get(box_id, slot["visible"])
        shown = not before if mode == TOGGLE else mode != HIDE
        live[box_id] = shown
    if emit is not None:
        emit(EVENT, payload(model))
    return shown


def scene_saved(old: Optional[Dict[str, Any]], new: Dict[str, Any]) -> None:
    """The scene was saved: keep what connectors did, except to boxes whose Visible setting changed."""
    if old is None:
        return
    before = {slot["id"]: slot["visible"] for slot in old["slots"]}
    after = {slot["id"]: slot["visible"] for slot in new["slots"]}
    with _lock:
        live = _overrides.pop(old["route"], None) or {}
        keep = {box: shown for box, shown in live.items() if box in after and before.get(box) == after[box]}
        if keep:
            _overrides[new["route"]] = keep


def scene_deleted(route: str) -> None:
    with _lock:
        _overrides.pop(route, None)
