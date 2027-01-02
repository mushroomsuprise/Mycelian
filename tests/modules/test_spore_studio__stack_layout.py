# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Tests for modules/spore_studio/stack_layout.py (containers that arrange their blocks)."""

from __future__ import annotations

import copy
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pytest

from modules.spore_studio import stack_layout as s
from modules.spore_studio.template_codegen import compile_model

CASES = json.loads((ROOT / "tests/js/fixtures/stack_cases.json").read_text(encoding="utf-8"))["cases"]


def _el(eid, etype, parent=None, w=100, h=30, **props):
    element = {
        "id": eid,
        "type": etype,
        "border_inside": True,
        "position": {"x": 10, "y": 20},
        "size": {"w": w, "h": h},
        "props": props,
    }
    if parent:
        element["parent_id"] = parent
        element["placement"] = {"anchor_h": "left", "anchor_v": "top", "offset_x": 10, "offset_y": 20}
    return element


def _model(*elements):
    return {"template_name": "zz_stack", "alert_system": "queue", "design": {"width": 800, "height": 400},
            "elements": list(elements)}


def _alert(**box):
    return _model(
        _el("box", "container", w=400, h=60, background_color="#123", **box),
        _el("msg", "text", "box", text="subscribed"),
        _el("who", "text", "box", text="Alex"),
        _el("icon", "image", "box", src="/assets/a.png"),
    )


def _style(html, eid):
    return re.search(rf'id="{eid}"[^>]*? style="([^"]*)"', html).group(1)


def _fields(config):
    return {f["id"]: f for f in config["elements"] if "id" in f}


@pytest.mark.parametrize("case", CASES, ids=[c["name"] for c in CASES])
def test_css_is_the_same_as_on_the_canvas(case):
    slot = tuple(case["slot"]) if case["slot"] else None
    assert [list(d) for d in s.stack_css(case["element"], case["parent"], slot)] == case["css"]


def test_a_container_that_arranges_nothing_compiles_as_before():
    """Free is the default: no property, attribute, script or setting of it may show up."""
    plain = compile_model(_alert())
    for box in ({"stack": ""}, {"stack": None}, {"stack": "zigzag"}):
        assert compile_model(_alert(**box)) == plain
    # Settings left from a container that was arranged before it went back to Free.
    model = _alert(stack_gap=4, stack_padding=9, stack_fit=True, stack_max_width=300, stack_overflow="shrink",
                   stack_align="end", stack_justify="center", stack_anchor_h="right", stack_anchor_v="bottom")
    for element in model["elements"][1:]:
        element["props"].update(stack_place="own", stack_text_fit=False)
        element["stack_free"] = {"x": 1, "y": 2}
    assert compile_model(model) == plain
    html, config = plain
    for mark in ("data-spore-stack", "stack_layout", "stack_gap", "--spore-gap", "--spore-pad"):
        assert mark not in html
    assert "isolation" not in _style(html, "box")
    assert not [i for i in _fields(config) if "stack" in i]


def test_row_order_is_the_layer_order():
    html, _ = compile_model(_alert(stack="row"))
    assert "position:relative" in _style(html, "who").replace(": ", ":")
    order = {eid: re.search(r"(?<![-\w])order:\s*(\d+)", _style(html, eid)).group(1) for eid in ("icon", "who", "msg")}
    assert order == {"icon": "0", "who": "1", "msg": "2"}, "the front block (first in Layers) comes first"


def test_slots_skip_blocks_that_are_not_in_the_row():
    box = _el("box", "container", stack="row")
    kids = [_el("bg", "shape", "box", stack_place="fill"), _el("b", "text", "box"), _el("s", "audio", "box"),
            _el("badge", "image", "box", stack_place="own"), _el("a", "text", "box")]
    assert s.child_slots(box, kids) == [(0, 0), (1, 1), (0, 2), (0, 3), (0, 4)]
    assert s.child_slots(_el("box", "container"), kids) == [None] * 5


def test_source_settings_change_gap_and_padding():
    html, config = compile_model(_alert(stack="row", stack_gap=6, stack_padding=12.5))
    fields = _fields(config)
    assert fields["box_stack_gap"]["value"] == 6 and fields["box_stack_padding"]["value"] == 12.5
    assert "var(--spore-gap-box, 6px)" in _style(html, "box")
    assert re.search(r"#box \{ --spore-gap-box: \{\{ \(box_stack_gap\|default\(6\)\)", html)
    hidden = _alert(stack="row", stack_gap=6)
    hidden["elements"][0]["source_settings_expose"] = {"stack_gap": False, "stack_padding": False}
    html, config = compile_model(hidden)
    assert "box_stack_gap" not in _fields(config) and "--spore-gap-box" not in html
    assert re.search(r"gap:\s*6px", _style(html, "box"))


def test_the_script_is_only_loaded_when_blocks_get_smaller():
    for box, wanted in (
        ({"stack": "row"}, False),
        ({"stack": "row", "stack_overflow": "shrink"}, True),
        ({"stack": "row", "stack_overflow": "shrink", "stack_fit": True}, False),
        ({"stack": "row", "stack_overflow": "shrink", "stack_fit": True, "stack_max_width": 300}, True),
        ({"stack_overflow": "shrink"}, False),
    ):
        html, _ = compile_model(_alert(**box))
        assert (s.STACK_SCRIPT in html) is wanted, box
        assert ("data-spore-stack-shrink" in html) is wanted, box
        assert s.uses_shrinking(_alert(**box)["elements"]) is wanted
    assert (ROOT / "assets/default_assets/spore_studio/stack_layout.js").is_file()


def test_text_that_says_nothing_takes_no_room():
    html, _ = compile_model(_alert(stack="row"))
    assert html.count('data-spore-stack-text="true"') == 2
    assert "[data-spore-stack-text]:empty { display: none; }" in html


def test_nested_containers_and_old_browsers():
    model = _model(
        _el("out", "container", stack="column", stack_fit=True, stack_padding=5),
        _el("box", "container", "out", stack="row", stack_fit=True),
        _el("who", "text", "box", text="Alex"),
    )
    html, _ = compile_model(model)
    assert "max-width:100%" in _style(html, "box").replace(": ", ":")
    css = json.dumps(CASES) + s.STACK_CSS
    for newer in (":has(", "@container", "cqw", " safe ", "fit-content("):
        assert newer not in css, f"{newer} is newer than OBS's Chromium 103"


def test_broken_values_never_stop_the_export():
    for bad in ("x", None, [], {}, float("nan"), float("inf"), -4, True):
        model = _alert(stack="row", stack_fit=True, stack_gap=bad, stack_padding=bad, stack_max_width=bad,
                       stack_align=str(bad), stack_justify=str(bad), stack_anchor_h=bad, stack_anchor_v=bad)
        model["elements"][0].pop("size")
        model["elements"][0].pop("position")
        before = copy.deepcopy(model["elements"][0]["props"]["stack_align"])
        html, _ = compile_model(model)
        assert "nan" not in _style(html, "box") and "inf" not in _style(html, "box"), bad
        assert before == model["elements"][0]["props"]["stack_align"]
