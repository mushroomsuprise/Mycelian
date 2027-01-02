# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Tests for modules/spore_studio/bar_shapes.py (shapes of the Progress bar block)."""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pytest

from modules.spore_studio import bar_shapes as b
from modules.spore_studio.template_codegen import compile_model


def _compile(**props):
    bar = {"id": "goal", "type": "progress_bar", "border_inside": True, "position": {"x": 0, "y": 0},
           "size": {"w": 200, "h": 30}, "props": props}
    return compile_model({"template_name": "zz_bar", "alert_system": "queue",
                          "design": {"width": 800, "height": 400}, "elements": [bar]})


def _ids(config):
    return [f.get("id", "") for f in config["elements"]]


@pytest.mark.parametrize("value,expected", [(None, ""), ("", ""), ("  ", ""), ("UP", "up"), ("ring", "ring"),
                                            ("star", "right"), (4, "right")])
def test_bar_shape(value, expected):
    assert b.bar_shape({"bar_shape": value}) == expected
    assert b.bar_shape({}) == "" and b.bar_shape(None) == ""


@pytest.mark.parametrize("value,expected", [(None, 16), ("x", 16), (0, 16), (-3, 16), ("7.5", 7.5), (9.0, 9),
                                            (float("nan"), 16), (float("inf"), 16), (99999, 4096)])
def test_ring_thickness(value, expected):
    assert b.ring_thickness({"thickness": value}) == expected


def test_a_bar_made_before_shapes_existed_compiles_as_before():
    html, config = _compile(border_width=3, near_goal_effect="shimmer")
    assert "data-spore-bar-shape" not in html and "--spore-bar-" not in html and "sporeProgressTurn" not in html
    assert not [i for i in _ids(config) if i.endswith(("_thickness", "_bar_shape"))]
    assert _compile(border_width=3, near_goal_effect="shimmer", bar_shape="", thickness=9) == (html, config)
    assert not b.uses_bar_shapes([{"type": "progress_bar", "props": {}}, {"type": "text", "props": {"bar_shape": "up"}}, None])


@pytest.mark.parametrize("shape", b.BAR_SHAPES)
def test_every_shape_is_written_to_the_page(shape):
    html, config = _compile(bar_shape=shape, thickness=22)
    assert f'data-spore-bar-shape="{shape}"' in html
    assert b.BAR_SHAPE_CSS in html
    # Another shape needs another box, so that is changed in Spore Studio only.
    assert "goal_bar_shape" not in _ids(config)
    assert ("goal_thickness" in _ids(config)) is (shape == "ring")


def test_the_ring_follows_source_settings_for_thickness_and_border():
    html, config = _compile(bar_shape="ring", thickness=22, border_width=3, border_color="#ffffff")
    track = html.split('class="spore-progress-track"')[1].split('class="spore-progress-fill"')[0]
    assert re.search(r"--spore-bar-thickness:\{\{ goal_thickness\|default\(22\)", track)
    assert re.search(r"--spore-bar-border:\{\{ \(goal_border_width\|default\(3\)\)", track)
    assert "--spore-bar-line:{{ goal_border_color|default(" in track
    field = next(f for f in config["elements"] if f.get("id") == "goal_thickness")
    assert field["value"] == 22 and field["min"] == 1


def test_css_is_safe_for_old_browsers():
    """OBS's Chromium 103 only knows masks with the prefix."""
    assert b.BAR_SHAPE_CSS.count("-webkit-mask-image:") == len(re.findall(r"(?<!-)\bmask-image:", b.BAR_SHAPE_CSS)) == 2
    for newer in (":has(", "@container", "color-mix", "&"):
        assert newer not in b.BAR_SHAPE_CSS
