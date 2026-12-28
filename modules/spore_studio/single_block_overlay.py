# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""A ready-made overlay with one block that needs no rules (Stream bingo, Splits).

The "Create overlay" button of a feature saves one of these; the user can change it in
Spore Studio afterwards.
"""

from __future__ import annotations

import logging
from typing import Any, Callable, Dict, Tuple

logger = logging.getLogger(__name__)

_MARGIN = 10  # space around the block


def single_block_model(name: str, *, block_id: str, block_type: str, category: str, width: int, height: int,
                       border_radius: int) -> Dict[str, Any]:
    """The Spore Studio model: a *width* x *height* page with the block filling it."""
    from .kit_blocks import KIT_FIELDS

    props = {row[0]: row[2] for row in KIT_FIELDS[block_type]}
    look = {"color": "#ffffff", "font_family": "Arial", "font_size": 22, "background_color": "rgba(15,15,25,0.86)",
            "border_radius": border_radius}
    return {
        "template_name": name, "alert_system": "instant", "design": {"width": width, "height": height}, "duration_seconds": 5.0,
        "queued": False, "advanced_js": "", "streamdeck_options": {"description": "", "actions": {}}, "dynamic_controls": {"elements": []},
        "elements": [{
            "id": block_id, "type": block_type, "category": category, "position": {"x": _MARGIN, "y": _MARGIN},
            "size": {"w": width - 2 * _MARGIN, "h": height - 2 * _MARGIN},
            "props": {**look, **props}, "source_settings_expose": {key: True for key in (*look, *props)}, "bindings": [], "data_feed": [],
            "animations": {"anim_delay_ms": 0, "anim_easing": "ease-out", "anim_in": "none", "anim_in_ms": 300, "anim_out": "none", "anim_out_ms": 300},
        }],
    }


def create_overlay(base_name: str, model: Callable[[str], Dict[str, Any]], label: str) -> Tuple[bool, str]:
    """Save ``model(name)`` under a free name. (True, its name) or (False, a readable error)."""
    try:
        from ..twitch_goals import free_template_name
        from .save_pipeline import save_template

        name = free_template_name(base_name)
        save_template(model(name))
    except Exception as exc:
        logger.warning("Creating the %s overlay failed: %s", label, exc)
        return False, str(exc) or type(exc).__name__
    return True, name
