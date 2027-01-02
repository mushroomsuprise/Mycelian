#!/usr/bin/env python3
# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""
Overlays as they were saved before blocks got newer settings, and what they compile to.

``tests/fixtures/old_overlay_blocks.json`` was written with the compiler of that time (run this file with the
root of such a checkout as its argument). ``test_old_overlays_unchanged.py`` checks that today's
compiler still writes the same blocks: a new setting may only show in overlays that have it.
"""

from __future__ import annotations

import json
import os
import sys
from typing import Any, Dict

DATA = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "fixtures", "old_overlay_blocks.json")

_TEXT = {"font_size": 32, "color": "#ffffff", "font_family": "Arial", "text_align": "center", "vertical_align": "center"}
_ALERTS = {"kind": "event", "events": ["instant_alert", "next_alert"]}


def _block(eid: str, etype: str, props: Dict[str, Any], **extra: Any) -> Dict[str, Any]:
    return {"id": eid, "type": etype, "position": {"x": 1, "y": 2}, "size": {"w": 200, "h": 60}, "props": props, **extra}


def _feed(target: str, **value: Any) -> Dict[str, Any]:
    return {"id": "feed1", "v": 2, "enabled": True, "label": "Rule", "source": dict(_ALERTS), "filters": {"alert_types": ["follow"]},
            "value": value, "actions": [{"target": target, "options": {}, "amount": "result", "fixed": 1, "unit": "", "when": ""}]}


def model() -> Dict[str, Any]:
    """One of each block that got settings later, with everything it could have before."""
    return {
        "template_name": "old", "alert_system": "instant", "canvas": {"width": 800, "height": 400}, "advanced_js": "",
        "elements": [
            _block("clock1", "clock", {"format": "HH:mm:ss", "timezone": "local", "timezone_offset_minutes": 0, **_TEXT}),
            _block("clock2", "clock", {"format": "Local {HH:mm}", "timezone": "offset", "timezone_offset_minutes": 60, **_TEXT}),
            _block("timer1", "timer", {"mode": "count_down", "start_seconds": 300, "limit_seconds": 0, "duration_seconds": 300,
                                       "auto_start": True, "format": "{mm}:{ss}", "end_scene": "Main", **_TEXT}),
            _block("timer2", "timer", {"mode": "count_up", "limit_seconds": 60, "auto_start": False, "format": "{total}", **_TEXT}),
            _block("list1", "list", {"max_items": 8, "newest": "top", "row_template": "{username}", "row_gap": 4,
                                     "row_lifetime_s": 0, **_TEXT}, data_feed=[_feed("list_add", text="{username}")]),
            _block("text1", "text", {"text": "Latest follower", **_TEXT}, data_feed=[_feed("set_text", text="{username}")]),
            _block("song1", "now_playing", {"layout": "horizontal", "show_art": True, "show_title": True, "show_artist": True,
                                            "show_progress": True, "font_size": 18}),
            _block("counter1", "counter", {"scroll": False, **_TEXT},
                   counter={"counter_id": "counter1", "initial_value": 0, "max": 50, "format": "{value}/{max}", "persist": True,
                            "database_path": "old/counters", "database_key": "counter1", "progressive": False, "goals": [], "rules": []}),
            _block("bar1", "progress_bar", {"track_color": "#1e293b", "fill_color": "#22c55e"},
                   progress_source={"kind": "counter", "counter_id": "counter1", "max_kind": "counter", "max": 100}),
            _block("board1", "leaderboard", {"lb_title": "Top cheerers", "lb_metric": "bits", "lb_period": "session", "lb_limit": 5}),
            _block("credits1", "credits", {"credits_title": "Thanks for watching!", "credits_period": "session"}),
            _block("sub1", "subathon_timer", {"subathon_label": "Subathon", "initial_s": 3600, "cap_s": 0,
                                              "time_format": "{h}:{mm}:{ss}", "ended_text": "Subathon over!", "subathon_autostart": False}),
            _block("wheel1", "wheel", {"spin_ms": 4000, "easing": "ease-out"},
                   wheel_segments=[{"label": "One", "color": "#a855f7"}, {"label": "Two", "color": "#22c55e"}]),
        ],
    }


def compiled() -> Dict[str, Any]:
    """The markup and the script lines of each block, and the ids and values in Source Settings."""
    from modules.spore_studio import template_codegen as tc
    from modules.spore_studio.spore_data_codegen import compile_spore_data_features

    html, config = tc.compile_model(model())
    wanted = ("window.__sporeClocks.push(", "window.__sporeTimers[", "window.__sporeFeeds = ", "window.__sporeCounters")
    script = compile_spore_data_features(model())
    return {
        "blocks": {el["id"]: tc._render_element(el) for el in model()["elements"]},
        "script": [line for line in script.splitlines() if line.startswith(wanted)],
        "in_page": all(line in html for line in script.splitlines() if line.startswith(wanted)),
        "settings": {row["id"]: row.get("value") for row in config["elements"] if row.get("id")},
    }


if __name__ == "__main__":
    sys.path.insert(0, os.path.abspath(sys.argv[1]))
    with open(DATA, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(compiled(), fh, indent=1, ensure_ascii=False, sort_keys=True)
        fh.write("\n")
