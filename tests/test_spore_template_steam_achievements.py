# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""The shipped Spore "steam_achievements" template: its advanced JS paints the progress bar, so
the bar has no counter wiring and publishes no goal output."""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from modules.spore_studio import data_feed_registry as dfr  # noqa: E402


def _sidecar():
    return json.loads((ROOT / "templates/_spore/steam_achievements.spore.json").read_text(encoding="utf-8"))


def test_feeds_are_v2_and_clean():
    sidecar = _sidecar()
    assert dfr.feed_problems(sidecar) == []
    for el in sidecar["elements"]:
        for feed in el.get("data_feed") or []:
            assert feed["v"] == 2 and isinstance(feed["actions"], list), el["id"]
            assert "mapping" not in feed and "target" not in feed, el["id"]


def test_progress_bar_has_no_counter_wiring_and_no_goal_output():
    (bar,) = [e for e in _sidecar()["elements"] if e["id"] == "progress"]
    assert bar["type"] == "progress_bar"
    assert "progress_source" not in bar
    assert bar["output_settings"]["goal"] == {"enabled": False}
    assert dfr.build_widget_outputs([bar], "steam_achievements") == {}
    config = json.loads((ROOT / "templates/template_configs/steam_achievements.json").read_text(encoding="utf-8"))
    assert "progress_goal" not in (config.get("outputs") or {})
    html = (ROOT / "templates/steam_achievements.html").read_text(encoding="utf-8")
    assert '"elementId": "progress", "counter_id"' not in html  # not registered as a counter-driven bar
    assert 'window.__sporeOutputs = [{"element_id": "progress", "event": "goal_reached", "enabled": false}];' in html


def test_advanced_js_still_paints_from_steam_data():
    advanced = _sidecar()["advanced_js"]
    assert "socket.on('steam_data_update', handle)" in advanced
    assert ".spore-progress-fill" in advanced  # falls back to the fill when no bar spec exists
