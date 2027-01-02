# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Tests for modules/spore_studio/spore_data_codegen.py (counters, displays, timers, feeds JS)."""

from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import jinja2
import pytest

from modules import path_utils
from modules.spore_studio import spore_data_codegen as sdc


def _render(js, **variables):
    """Resolve the Jinja expressions the generated JS carries (as the overlay server would)."""
    return jinja2.Environment().from_string(js).render(**variables)


def _line(js, prefix):
    rows = [ln for ln in js.splitlines() if ln.startswith(prefix)]
    assert rows, prefix
    return rows


def _json_after(line, prefix, suffix=";"):
    body = line[len(prefix):]
    if body.endswith(suffix):
        body = body[: -len(suffix)]
    return json.loads(body)


# ---------------------------------------------------------------- runtime block

def test_load_data_runtime_js_reads_boilerplate(tmp_path, monkeypatch):
    bp = tmp_path / "_boilerplates"
    bp.mkdir()
    (bp / "spore_data_runtime.js").write_text("  var x = 1;  \n", encoding="utf-8")
    monkeypatch.setattr(path_utils, "get_template_path", lambda rel="": os.path.join(str(tmp_path), rel))
    monkeypatch.setattr(sdc, "load_feed_core_js", lambda: "")
    monkeypatch.setattr(sdc, "load_time_core_js", lambda: "")
    monkeypatch.setattr(sdc, "load_block_style_js", lambda: "")
    assert sdc.load_data_runtime_js() == "var x = 1;"
    # the shared feed core goes first
    monkeypatch.setattr(sdc, "load_feed_core_js", lambda: "CORE();")
    assert sdc.load_data_runtime_js() == "CORE();\nvar x = 1;"
    monkeypatch.setattr(sdc, "load_time_core_js", lambda: "TIME();")
    monkeypatch.setattr(sdc, "load_block_style_js", lambda: "STYLE();")
    assert sdc.load_data_runtime_js() == "CORE();\nTIME();\nSTYLE();\nvar x = 1;"


def test_load_feed_core_js(tmp_path, monkeypatch):
    assert "SporeFeedCore" in sdc.load_feed_core_js()
    assert "SporeTimeCore" in sdc.load_time_core_js()
    monkeypatch.setattr(path_utils, "get_assets_path", lambda: str(tmp_path))
    assert sdc.load_feed_core_js() == ""


def test_load_data_runtime_js_missing(tmp_path, monkeypatch):
    monkeypatch.setattr(path_utils, "get_template_path", lambda rel="": os.path.join(str(tmp_path), rel))
    assert sdc.load_data_runtime_js() == ""


def test_inject_data_runtime_block_variants(monkeypatch):
    monkeypatch.setattr(sdc, "load_data_runtime_js", lambda: "RUNTIME();")
    html = "a\n// SPORE_STUDIO:data-runtime-begin\nOLD\n// SPORE_STUDIO:data-runtime-end\nb"
    assert sdc.inject_data_runtime_block(html) == (
        "a\n// SPORE_STUDIO:data-runtime-begin\nRUNTIME();\n// SPORE_STUDIO:data-runtime-end\nb")
    legacy = "x // SPORE_STUDIO:auto-begin y"
    out = sdc.inject_data_runtime_block(legacy)
    assert out.startswith("x // SPORE_STUDIO:data-runtime-begin\nRUNTIME();\n// SPORE_STUDIO:data-runtime-end")
    assert out.endswith("// SPORE_STUDIO:auto-begin y")
    assert sdc.inject_data_runtime_block("no markers") == "no markers"
    monkeypatch.setattr(sdc, "load_data_runtime_js", lambda: "")
    assert sdc.inject_data_runtime_block(html) == html


# The helpers as saved overlays carried them before the entrance-delay / 0 ms / video-radius fixes.
_OLD_HELPERS = """        .spore-element > .spore-video-visual {
            display: block;
            width: 100%;
            height: 100%;
            object-fit: cover;
        }
            var ms = Math.max(0, cfg.animInMs || 300);
            var ms = Math.max(0, cfg.animOutMs || 300);
        function sporeShow(id, override) {
            var el = document.getElementById(id);
            if (!el) { return; }
            el._sporeVisToken = (el._sporeVisToken || 0) + 1;
            el.removeAttribute('data-spore-hidden');
            var cfg = sporeReadAnimConfig(el, override);
            var run = function () { sporeAnimateIn(el, override, null); };
            if (cfg.delayMs > 0) {
                setTimeout(run, cfg.delayMs);
            } else {
                run();
            }
        }
"""


@pytest.mark.parametrize("eol", ["\n", "\r\n"])
def test_upgrade_boilerplate_helpers_fixes_old_overlays(eol):
    old = _OLD_HELPERS.replace("\n", eol)
    new = sdc.upgrade_boilerplate_helpers(old)
    assert "border-radius: inherit;" + eol + "        }" in new
    assert "cfg.animInMs || 300" not in new and "cfg.animOutMs || 300" not in new
    assert "var ms = cfg.animInMs == null ? 300 : Math.max(0, cfg.animInMs);" in new
    assert "var ms = cfg.animOutMs == null ? 300 : Math.max(0, cfg.animOutMs);" in new
    assert "el.style.visibility = cfg.delayMs > 0 ? 'hidden' : '';" in new
    assert "            var run = function () {" + eol + "                if (el._sporeVisToken !== showToken) {" in new
    assert new.count("\r\n") == (new.count("\n") if eol == "\r\n" else 0), "line endings kept"
    assert sdc.upgrade_boilerplate_helpers(new) == new, "idempotent"


def test_boilerplates_carry_the_current_helpers():
    """The boilerplates match what the upgrade produces, and their show/animate helpers match
    the reference copy in spore_anim_runtime.js (apart from the skip bookkeeping line)."""
    bp = ROOT / "templates" / "_boilerplates"
    ref = (bp / "spore_anim_runtime.js").read_text(encoding="utf-8")

    def funcs(text):
        text = text.replace("\r\n", "\n")
        out = {}
        for name in ("sporeAnimateIn", "sporeAnimateOut", "sporeShow", "sporeHide"):
            start = text.index("        function " + name + "(")
            end = text.index("\n        }\n", start)
            body = text[start:end]
            out[name] = "\n".join(ln for ln in body.split("\n") if "sporeShownIds" not in ln)
        return out

    for name in ("instant_alert.html", "queue_alert.html"):
        html = (bp / name).read_text(encoding="utf-8")
        assert sdc.upgrade_boilerplate_helpers(html) == html, name
        assert funcs(html) == funcs(ref), name
        assert "border-radius: inherit;" in html


def test_inject_data_runtime_block_upgrades_helpers(monkeypatch):
    monkeypatch.setattr(sdc, "load_data_runtime_js", lambda: "RUNTIME();")
    html = _OLD_HELPERS + "// SPORE_STUDIO:data-runtime-begin\n// SPORE_STUDIO:data-runtime-end\n"
    out = sdc.inject_data_runtime_block(html)
    assert "RUNTIME();" in out and "var showToken = el._sporeVisToken;" in out


# The queue overlay's hold and header as saved overlays carried them before duration 0 meant
# "not set" (a payload with duration 0 held the alert for 0 s instead of the template Duration).
_OLD_QUEUE_HEADER = (
    "    Alert system: queue (next_alert + local timing; emit alert_complete in user JS if you "
    "use the server alert queue)\n"
)
_OLD_QUEUE_HOLD = """            var hold = sporeQueueDuration;
            if (data && data.duration != null && data.duration !== '') {
                var parsedHold = parseFloat(data.duration);
                if (!isNaN(parsedHold)) { hold = parsedHold; }
            }
            if (typeof hold !== 'number' || isNaN(hold) || hold < 0) { hold = 5; }
"""


def _queue_boilerplate():
    return (ROOT / "templates" / "_boilerplates" / "queue_alert.html").read_bytes().decode("utf-8")


def _current_queue_hold(text):
    text = text.replace("\r\n", "\n")
    start = text.index("            /* The alert's own duration wins.")
    end = text.index("{ hold = 5; }\n", start) + len("{ hold = 5; }\n")
    return text[start:end]


@pytest.mark.parametrize("eol", ["\n", "\r\n"])
def test_upgrade_boilerplate_helpers_fixes_old_queue_hold(eol):
    old = (_OLD_QUEUE_HEADER + "x();\n" + _OLD_QUEUE_HOLD + "y();\n").replace("\n", eol)
    new = sdc.upgrade_boilerplate_helpers(old)
    assert "parsedHold" not in new and "emit alert_complete in user JS" not in new
    assert "as a queue holder it sends alert_playing/alert_progress/alert_complete itself)" in new
    assert "if (!(hold > 0 && isFinite(hold))) { hold = parseFloat(sporeQueueDuration); }" in new
    # Exactly what the boilerplate now carries, so saved overlays end up like new ones.
    assert _current_queue_hold(new) == _current_queue_hold(_queue_boilerplate())
    assert new.replace("\r\n", "\n").startswith(sdc._NEW_QUEUE_HEADER.join(["    ", "\nx();\n"]))
    assert new.count("\r\n") == (new.count("\n") if eol == "\r\n" else 0), "line endings kept"
    assert sdc.upgrade_boilerplate_helpers(new) == new, "idempotent"


def test_queue_boilerplate_header_says_it_completes_itself():
    """The boilerplate sends alert_complete itself (alertQueueClient.complete), so its header must
    not tell users to emit it from Advanced JS."""
    html = _queue_boilerplate()
    assert "    " + sdc._NEW_QUEUE_HEADER + "\r\n" in html
    assert "alertQueueClient.complete(seq);" in html
    assert "alertQueueClient.complete(sporeHandshakeSeq);" in html


def test_saving_an_old_queue_overlay_upgrades_its_hold():
    """Saves start from the overlay's existing HTML (only the generated blocks are rebuilt), so
    the hold fix reaches existing queue templates through upgrade_boilerplate_helpers."""
    from modules.spore_studio import template_codegen as tc

    current = _queue_boilerplate()
    old_hold = _OLD_QUEUE_HOLD.replace("\n", "\r\n")
    new_hold = _current_queue_hold(current).replace("\n", "\r\n")
    assert new_hold in current
    old_html = current.replace(new_hold, old_hold).replace(
        "    " + sdc._NEW_QUEUE_HEADER, _OLD_QUEUE_HEADER.rstrip("\n"))
    assert "parsedHold" in old_html and "emit alert_complete in user JS" in old_html
    model = {"template_name": "qt", "alert_system": "queue", "elements": []}
    html, _config = tc.compile_model(model, existing_html=old_html)
    assert "parsedHold" not in html and "emit alert_complete in user JS" not in html
    assert new_hold in html


# ---------------------------------------------------------------- ids

def test_id_helpers():
    assert sdc._slugify_id("a b/c") == "a_b_c"
    assert sdc._slugify_id(None) == "el"
    assert sdc.counter_format_config_id("my id") == "my_id_format"
    assert sdc.counter_image_default_src_id("x") == "x_counter_default_src"
    assert sdc.counter_image_range_min_id("x", 2) == "x_range_2_min"
    assert sdc.counter_image_range_max_id("x", 2) == "x_range_2_max"
    assert sdc.counter_image_range_src_id("x", 2) == "x_range_2_src"
    assert sdc.progress_bar_max_config_id("p") == "p_max"
    assert sdc.progress_bar_max_kind_config_id("p") == "p_max_kind"
    assert sdc.timer_config_ids("t") == {"mode": "t_mode", "start_seconds": "t_start_seconds",
                                         "limit_seconds": "t_limit_seconds", "auto_start": "t_auto_start", "end_scene": "t_end_scene",
                                         "format": "t_format", "until_time": "t_until_time", "until_date": "t_until_date",
                                         "stay_hours": "t_stay_hours", "at_zero": "t_at_zero", "zero_text": "t_zero_text",
                                         "remember": "t_remember"}


@pytest.mark.parametrize("op,expected", [("PAUSE", "t_pause"), ("reset", "t_reset"), ("", "t_start"),
                                         ("bogus", "t_start"), (None, "t_start")])
def test_timer_control_event(op, expected):
    assert sdc.timer_control_event("t", op) == expected


# ---------------------------------------------------------------- timer props

def test_nonneg_int():
    assert sdc._nonneg_int("5.9", 1) == 5
    assert sdc._nonneg_int(-3, 1) == 0
    assert sdc._nonneg_int("x", 7) == 7


def test_timer_props():
    assert sdc.timer_mode(None) == "count_down"
    assert sdc.timer_mode({"mode": "COUNT_UP"}) == "count_up"
    assert sdc.timer_mode({"mode": "sideways"}) == "count_down"
    assert sdc.timer_start_seconds(None) == 300
    assert sdc.timer_start_seconds({"start_seconds": 10, "duration_seconds": 99}) == 10
    assert sdc.timer_start_seconds({"duration_seconds": "42"}) == 42
    assert sdc.timer_start_seconds({"start_seconds": "bad"}) == 300
    assert sdc.timer_limit_seconds(None) == 0
    assert sdc.timer_limit_seconds({"limit_seconds": "60"}) == 60
    assert sdc.timer_limit_seconds({"limit_seconds": "x"}) == 0
    assert sdc.timer_format(None) == "{mm}:{ss}"
    assert sdc.timer_format({"format": "   "}) == "{mm}:{ss}"
    assert sdc.timer_format({"format": " {hh}h "}) == "{hh}h"


def test_build_timer_connector_actions():
    acts = sdc.build_timer_connector_actions([{"type": "timer", "id": "t1"}, {"type": "text", "id": "x"},
                                              {"type": "TIMER"}])
    assert list(acts) == ["t1_start", "t1_pause", "t1_reset", "timer_start", "timer_pause", "timer_reset"]
    assert acts["t1_pause"] == {"action_name": "Pause t1", "trigger": "t1_pause", "elements": []}
    assert acts["timer_reset"]["action_name"] == "Reset timer"


def test_jinja_tojson_default_renders():
    expr = sdc._jinja_tojson_default("v", "a\"b")
    assert expr == '{{ v|default("a\\"b")|tojson }}'
    assert json.loads(_render(expr)) == 'a"b'
    assert json.loads(_render(expr, v="override")) == "override"


# ---------------------------------------------------------------- element kinds

def test_is_counter_and_display_element():
    assert sdc._is_counter_element({"type": "counter", "counter": {}}) is True
    assert sdc._is_counter_element({"type": "counter"}) is False
    assert sdc._is_counter_element({"type": "text", "text_mode": "counter", "counter": {}}) is True
    assert sdc._is_counter_element({"type": "text", "counter": {}}) is False
    assert sdc._is_counter_element({"type": "image"}) is False
    assert sdc._is_display_element({"type": "data_display"}) is True
    assert sdc._is_display_element({"type": "marquee", "text_mode": "data_display", "data_display": {}}) is True
    assert sdc._is_display_element({"type": "text", "text_mode": "data_display"}) is False
    assert sdc._is_display_element({"type": "image"}) is False


# ---------------------------------------------------------------- progressive goals

def test_normalize_progressive_goals():
    assert sdc.normalize_progressive_goals(None) == []
    assert sdc.normalize_progressive_goals([10, "20", True, "x", 15, 20, 30.5, None, 40.0]) == [10, 20, 30.5, 40]


def test_progressive_goal_state():
    assert sdc.progressive_goal_state(5, []) is None
    s = sdc.progressive_goal_state(15, [10, 20, 30])
    assert s == {"value": 15, "goals": [10, 20, 30], "floor": 10, "ceiling": 30,
                 "active_goal": 20, "active_index": 1}
    s = sdc.progressive_goal_state(5, [10, 20], min_bound="2")
    assert s["floor"] == 2 and s["active_goal"] == 10 and s["active_index"] == 0
    s = sdc.progressive_goal_state(-5, [10], min_bound=0)
    assert s["value"] == 0
    s = sdc.progressive_goal_state(99, [10, 20])
    assert s["value"] == 20 and s["active_index"] == 1 and s["active_goal"] == 20
    s = sdc.progressive_goal_state("junk", [10], min_bound="bad")
    assert s["value"] == 0 and s["floor"] is None
    s = sdc.progressive_goal_state(True, [10, 20.5])
    assert s["value"] == 0 and s["ceiling"] == 20.5
    s = sdc.progressive_goal_state(12.5, [10, 20])
    assert s["value"] == 12.5


def test_counter_cfg_by_id(monkeypatch):
    els = [{"type": "counter", "id": "a", "counter": {"counter_id": "Main"}},
           {"type": "counter", "id": "b", "counter": {}}]
    assert sdc._counter_cfg_by_id(els, "Main") == {"counter_id": "Main"}
    assert sdc._counter_cfg_by_id(els, "b") == {}
    assert sdc._counter_cfg_by_id(els, "zzz") is None
    monkeypatch.setattr(sdc, "_slugify_id", lambda v: "")
    assert sdc._counter_cfg_by_id(els, "x") is None


# ---------------------------------------------------------------- transforms

def test_normalize_transform_rule():
    assert sdc._normalize_transform_rule("x") is None
    assert sdc._normalize_transform_rule({"property": "opacity"}) is None
    r = sdc._normalize_transform_rule({})
    assert r == {"id": "", "enabled": True, "property": "scale", "source": {}, "in_min": 0, "in_max": 100,
                 "out_min": 0, "out_max": 1, "origin": "center"}
    r = sdc._normalize_transform_rule({"id": 3, "enabled": False, "property": "rotate",
                                       "source": {"kind": "counter"}, "in_min": "1.5", "in_max": "",
                                       "out_min": "bad", "out_max": 2.0, "origin": "  "})
    assert r == {"id": "3", "enabled": False, "property": "rotate", "source": {"kind": "counter"},
                 "in_min": 1.5, "in_max": 100, "out_min": 0, "out_max": 2, "origin": "center"}


def test_compile_transform_table():
    assert sdc._compile_transform_table({}, []) == ""
    js = sdc._compile_transform_table(
        {"canvas_transforms": [{"property": "scale"}, {"property": "bad"}]},
        ["junk", {"id": ""}, {"id": "a", "transforms": [{"property": "translate_x"}, "bad"]},
         {"id": "b", "transforms": []}])
    first, second = js.split("\n")
    table = _json_after(first, "window.__sporeTransforms = ")
    assert [r["property"] for r in table["canvas"]] == ["scale"]
    assert list(table["elements"]) == ["a"]
    assert second.startswith("if (typeof sporeInitTransforms")
    only_el = sdc._compile_transform_table({}, [{"id": "a", "transforms": [{}]}])
    assert '"canvas": []' in only_el


# ---------------------------------------------------------------- collectors / meta

def test_collectors():
    els = [
        "junk",
        {"type": "counter", "id": "c", "counter": {}},
        {"type": "image", "id": "i", "src_mode": "from_counter", "counter_src": {}},
        {"type": "image", "id": "i2", "src_mode": "from_counter", "counter_src": "bad"},
        {"type": "image", "id": "i3"},
        {"type": "progress_bar", "id": "p", "progress_source": {"counter_id": "c"}},
        {"type": "progress_bar", "id": "p0", "progress_source": {}},  # no counter: filled by rules
        {"type": "progress_bar", "id": "pm", "progress_source": {"max_kind": "counter"}},
        {"type": "progress_bar", "id": "p2"},
        {"type": "clock", "id": "k"},
        {"type": "timer", "id": "t"},
        {"type": "data_display", "id": "d", "data_display": "bad"},
    ]
    assert [e["id"] for e, _ in sdc._collect_counters(els)] == ["c"]
    assert [e["id"] for e, _ in sdc._collect_counter_images(els)] == ["i"]
    assert [e["id"] for e in sdc._collect_progress_bars(els)] == ["p", "p0", "pm", "p2"]
    assert [e["id"] for e in sdc._collect_clocks(els)] == ["k"]
    assert [e["id"] for e in sdc._collect_timers(els)] == ["t"]
    displays = sdc._collect_displays(els)
    assert [e["id"] for e, _ in displays] == ["d"]
    assert els[-1]["data_display"] == {}  # normalised in place


def test_collect_counters_fills_missing_cfg(monkeypatch):
    el = {"type": "counter", "counter": "bad"}
    monkeypatch.setattr(sdc, "_is_counter_element", lambda e: True)
    ((got, cfg),) = sdc._collect_counters([el])
    assert cfg == {} and el["counter"] == {}


def test_counter_image_transition_meta():
    assert sdc._counter_image_transition_meta({}) is None
    assert sdc._counter_image_transition_meta({"counter_image_transition": {"enabled": False}}) is None
    m = sdc._counter_image_transition_meta({"counter_image_transition": {"enabled": True, "type": "ROLL",
                                                                         "duration_ms": "250"}})
    assert m == {"enabled": True, "type": "roll", "duration_ms": 250, "easing": "ease-out"}
    m = sdc._counter_image_transition_meta({"counter_image_transition": {"enabled": True, "type": "zap",
                                                                         "duration_ms": "x", "easing": "linear"}})
    assert m == {"enabled": True, "type": "fade", "duration_ms": 400, "easing": "linear"}


def test_value_animation_meta():
    assert sdc._value_animation_meta({"value_animation": "x"}) is None
    m = sdc._value_animation_meta({"value_animation": {"enabled": True, "type": "tick_up", "duration_ms": -5,
                                                       "pulse": 1}})
    assert m == {"enabled": True, "type": "tick_up", "duration_ms": 0, "easing": "ease-out", "pulse": True}
    m = sdc._value_animation_meta({"value_animation": {"enabled": True, "type": "warp", "duration_ms": "x"}})
    assert m["type"] == "fade-in" and m["duration_ms"] == 500 and m["pulse"] is False


def test_counter_ids_unique():
    els = [{"type": "counter", "id": "a b", "counter": {}},
           {"type": "counter", "id": "x", "counter": {"counter_id": "shared"}},
           {"type": "counter", "counter": {}}]
    assert sdc._counter_ids_unique(els) == {"a_b": "a b", "shared": "x", "counter": ""}


# ---------------------------------------------------------------- compile_spore_data_features

def test_compile_minimal_model():
    js = sdc.compile_spore_data_features({})
    assert 'window.__sporeTemplateName = "untitled";' in js
    assert "window.__sporeFeeds = [];" in js and "window.__sporeOutputs = [];" in js
    assert "sporeInitWidgets" in js and "__sporeTransforms" not in js
    assert "__sporeCounterImages" not in js and "__sporeTimers" not in js


def test_compile_counter_images():
    model = {"template_name": "t", "elements": [
        {"type": "image", "id": "img", "src_mode": "from_counter", "props": {"src": "/a.png"},
         "counter_image_transition": {"enabled": True, "type": "slide"},
         "counter_src": {"counter_id": "c 1", "ranges": [
             {"min": 0, "max": 5, "src": "/low.png"}, {"min": "x", "max": "y", "src": "/mid.png"},
             {"min": 6, "src": "  "}, "junk"]}},
        {"type": "image", "id": "img2", "src_mode": "from_counter", "counter_src": {"default_src": "/d.png"}},
    ]}
    js = sdc.compile_spore_data_features(model)
    rows = _line(js, "window.__sporeCounterImages.push(")
    first = json.loads(_render(rows[0])[len("window.__sporeCounterImages.push("):-2])
    assert first == {"elementId": "img", "counter_id": "c_1", "default_src": "/a.png",
                     "ranges": [{"min": 0, "max": 5, "src": "/low.png"}, {"min": 0, "max": 0, "src": "/mid.png"},
                                {"min": 6, "max": 6, "src": ""}],
                     "range_transition": {"enabled": True, "type": "slide", "duration_ms": 400,
                                          "easing": "ease-out"}}
    assert "img_range_1_src" in rows[0]
    second = json.loads(_render(rows[1], img2_counter_default_src="/x.png")[len("window.__sporeCounterImages.push("):-2])
    assert second["default_src"] == "/x.png" and "range_transition" not in second


def test_compile_progress_bars_without_counters():
    model = {"elements": [
        {"type": "progress_bar", "id": "bar", "progress_source": {"counter_id": "c", "max_kind": "weird",
                                                                 "max": "bad"},
         "props": {"near_goal_threshold": "150", "near_goal_effect": "zap", "near_goal_pulse": True}},
        {"type": "progress_bar", "id": "bar2", "progress_source": {"max_kind": "counter", "max_counter_id": "m"},
         "props": {"near_goal_threshold": "x", "near_goal_effect": "SHIMMER"}},
    ]}
    js = sdc.compile_spore_data_features(model)
    rows = [json.loads(_render(r)[len("window.__sporeProgressBars.push("):-2])
            for r in _line(js, "window.__sporeProgressBars.push(")]
    assert rows[0] == {"elementId": "bar", "counter_id": "c", "max_kind": "fixed", "max": 100,
                       "max_counter_id": "el", "follow_counter_goals": False, "near_goal_threshold": 100,
                       "near_goal_effect": "pulse"}
    assert rows[1]["max_kind"] == "counter" and rows[1]["near_goal_threshold"] == 90
    assert rows[1]["near_goal_effect"] == "shimmer" and rows[1]["max_counter_id"] == "m"
    assert "if (typeof sporeUpdateAllProgressBars === 'function') { sporeUpdateAllProgressBars(); }" in js
    # Source Settings values (config ids <id>_near_goal_threshold / <id>_max_kind) win at render time;
    # the max kind only when a max counter is set to switch to.
    pushes = _line(js, "window.__sporeProgressBars.push(")
    cut = len("window.__sporeProgressBars.push(")
    live = json.loads(_render(pushes[0], bar_near_goal_threshold=60, bar_max_kind="counter")[cut:-2])
    assert live["near_goal_threshold"] == 60 and live["max_kind"] == "fixed"
    live2 = json.loads(_render(pushes[1], bar2_max_kind="fixed", bar2_near_goal_threshold=75)[cut:-2])
    assert live2["max_kind"] == "fixed" and live2["near_goal_threshold"] == 75
    assert sdc.progress_bar_max_kind_config_id("bar2") == "bar2_max_kind"


def test_set_text_is_patched_before_counters_hydrate():
    """Counters render while hydrating; the scroll/[[accent]]-aware setter must already be in place."""
    model = {"template_name": "t", "elements": [
        {"type": "counter", "id": "c", "props": {"scroll": True}, "counter": {"counter_id": "c"}}]}
    js = sdc.compile_spore_data_features(model)
    patch = "if (typeof sporePatchSetText === 'function') { sporePatchSetText(); }"
    assert js.count(patch) == 1
    assert js.index(patch) < js.index("sporeCounterHydrate(") < js.index("sporeInitWidgets")


def test_compile_progress_bar_follows_progressive_counter():
    model = {"template_name": "t", "elements": [
        {"type": "counter", "id": "c", "counter": {"progressive": True, "goals": [10, 20], "max": 50,
                                                   "persist": 1, "initial_value": 3,
                                                   "rules": [{"event": "next_alert"}]},
         "value_animation": {"enabled": True}},
        {"type": "progress_bar", "id": "bar", "progress_source": {"counter_id": "c"},
         "props": {"near_goal_effect": "none"}},
    ]}
    js = sdc.compile_spore_data_features(model)
    bar = _line(js, "window.__sporeProgressBars.push(")[0]
    assert '"follow_counter_goals": true' in bar
    meta_line = _line(js, 'window.__sporeCounterMeta["c"]')[0]
    meta = json.loads(meta_line.split("Object.assign(", 1)[1].split(', {"format"')[0])
    assert meta == {"elementId": "c", "counter_id": "c", "initial_value": 3, "min": None, "max": None,
                    "persist": True, "database_path": "t/counters", "database_key": "c",
                    "progressive": True, "goals": [10, 20],
                    "value_animation": {"enabled": True, "type": "fade-in", "duration_ms": 500,
                                        "easing": "ease-out", "pulse": False}}
    assert 'var __ids = ["c"];' in js and "sporeCounterHydrate(__c, __next);" in js
    # progress bar refresh comes from the hydrate chain, not the standalone call
    assert "\nif (typeof sporeUpdateAllProgressBars" not in js


def test_compile_counter_meta_non_progressive_and_format():
    model = {"template_name": "t", "elements": [
        {"type": "counter", "id": "c", "counter": {"counter_id": "Main", "max": 9, "format": "{value}/{max}",
                                                   "database_path": " p ", "database_key": " k ",
                                                   "progressive": True, "goals": []}}]}
    js = sdc.compile_spore_data_features(model)
    line = _line(js, 'window.__sporeCounterMeta["Main"]')[0]
    assert '"max": 9' in line and '"database_path": "p"' in line and '"database_key": "k"' in line
    assert "progressive" not in line
    rendered = _render(line)
    assert '"format": "{value}/{max}"' in rendered.replace("\\u007b", "{")


def test_counter_rules_are_not_compiled_directly():
    """compile_model turns counter rules into data feeds first; the compiler ignores leftovers."""
    model = {"elements": [{"type": "counter", "id": "c", "counter": {"rules": [{"event": "e", "delta": 5}]}}]}
    js = sdc.compile_spore_data_features(model)
    assert "var __ev" not in js and "sporeMatchesFilter" not in js


def test_compile_displays_events_and_polling():
    model = {"elements": [
        {"type": "data_display", "id": "d1", "data_display": {
            "source": {"kind": "data_source", "source": "x"}, "default_text": None, "format": "{value}!",
            "refresh_on": ["b_ev", "a_ev", ""], "poll_interval_ms": 2000}, "value_animation": {"enabled": True},
         "data_feed": []},
        {"type": "data_display", "id": "d2", "data_display": {"default_text": "", "poll_interval_ms": "bad",
                                                              "refresh_on": ["c_ev"]},
         "data_feed": [{"enabled": True, "target": {"id": "set_text"}}]},
        {"type": "data_display", "id": "d3", "data_display": {"poll_interval_ms": "x"}, "data_feed": []},
    ]}
    js = sdc.compile_spore_data_features(model)
    pushes = _line(js, "window.__sporeDataDisplays.push(")
    d1 = json.loads(pushes[0].split("Object.assign(", 1)[1].split(', {"format"')[0])
    assert d1["default_text"] == "—" and "feed" not in d1 and d1["value_animation"]["enabled"] is True
    d2 = json.loads(pushes[1].split("Object.assign(", 1)[1].split(', {"format"')[0])
    assert d2["default_text"] == "" and d2["feed"] is True
    evs = re.findall(r'var __ev = "([a-z_]+)";\n    if', js)
    assert evs == ["a_ev", "b_ev"]  # sorted, d2 (feed driven) skipped
    assert "sporeRefreshAllDataDisplays(); }, 2000);" in js
    # Each display knows what it is read again on (which of the two alert events it shows).
    assert "sporeDataDisplayEvent(__ev, data);" in js and d1["refresh_on"] == ["b_ev", "a_ev"]


def test_compile_dynamic_controls():
    model = {"template_name": "tpl", "dynamic_controls": {"elements": [
        "junk",
        {"action": ""},
        {"type": "timer_control", "action": "t_start"},
        {"type": "counter_control", "id": "cc", "action": "bump", "target_counter_id": "c"},
        {"type": "button", "id": "set4", "action": "counter_adjust", "operation": "set", "delta": {"kind": "fixed", "value": 4}},
        {"type": "button", "id": "dup", "action": "counter_adjust", "target_counter_id": "dup"},
        {"type": "slider", "id": "lvl", "action": "pause_alerts"},
        {"type": "button", "action": "skip_alert", "data": {"k": 1}},
        {"type": "button", "action": "go", "data": {"k": 1}},
        {"type": "button", "action": "custom_template_action", "data": {"k": 1}},
        {"type": "button", "action": "set_config_value", "field_id": "f"},
        {"type": "button", "action": "element_show"},
    ]}}
    js = sdc.compile_spore_data_features(model)
    blocks = js.split("var __tn = ")[1:]
    assert len(blocks) == 4
    assert 'socket.on("tpl_bump"' in blocks[0]
    assert 'var __first = ["counter_adjust", {"target_counter_id": "c"}];' in blocks[0]
    assert 'var __byId = {"cc": ["counter_adjust", {"target_counter_id": "c"}]};' in blocks[0]
    # two Adjust counter buttons share one listener but keep their own settings
    assert 'socket.on("tpl_counter_adjust"' in blocks[1]
    assert '"set4": ["counter_adjust", {"target_counter_id": "", "operation": "set", "delta": {"kind": "fixed", "value": 4}}]' in blocks[1]
    assert '"dup": ["counter_adjust", {"target_counter_id": "dup", "operation": "increment", "delta": {"kind": "fixed", "value": 1}}]' in blocks[1]
    assert '["pause_alerts", {"value": "\\u007b\\u007bvalue}}"}]' in blocks[2]
    assert 'var __first = ["skip_alert", {"k": 1}];' in blocks[3] and "var __byId = {};" in blocks[3]
    # no overlay handler (or a required setting missing): no listener that would echo the event
    for gone in ("tpl_t_start", "tpl_go", "tpl_custom_template_action", "tpl_set_config_value", "tpl_element_show"):
        assert gone not in js


def test_control_base_payload_from_registry_params():
    bp = sdc.control_base_payload
    assert bp({"type": "button", "element_id": "logo", "data": {"element_id": "x", "extra": 1}}, "element_toggle") == {
        "element_id": "logo", "extra": 1}
    assert bp({"type": "button", "data": {"element_id": "x"}}, "element_hide") == {"element_id": "x"}
    assert bp({"type": "button"}, "element_hide") is None
    assert bp({"type": "button", "endpoint": "https://api.twitch.tv/helix/users"}, "twitch_api_request") == {
        "endpoint": "https://api.twitch.tv/helix/users"}
    assert bp({"type": "button", "endpoint": "e", "method": "POST"}, "twitch_api_request") == {"endpoint": "e", "method": "POST"}
    assert bp({"type": "button", "event_name": "ev", "payload": {"a": 1}}, "websocket_emit") == {
        "event_name": "ev", "payload": {"a": 1}}
    # older controls kept the payload as JSON text
    assert bp({"type": "button", "event_name": "ev", "payload_json": '{"b": 2}'}, "websocket_emit") == {
        "event_name": "ev", "payload": {"b": 2}}
    assert bp({"type": "button", "event_name": "ev", "payload_json": "[1]"}, "websocket_emit") == {"event_name": "ev"}
    assert bp({"type": "button", "event_name": "ev", "payload_json": "{bad"}, "websocket_emit") == {"event_name": "ev"}
    assert bp({"type": "button", "action_name": "go"}, "streamdeck_forward") == {"action_name": "go"}
    assert bp({"type": "button"}, "custom_template_action") is None
    assert bp({"type": "button"}, "nope") is None


def test_dynamic_control_listeners_pick_the_control_that_was_clicked():
    """Two Show element buttons in one template each show their own element (runs the JS)."""
    import shutil
    import subprocess

    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    model = {"template_name": "tpl", "dynamic_controls": {"elements": [
        {"type": "button", "id": "a", "action": "element_show", "element_id": "logo"},
        {"type": "button", "id": "b", "action": "element_show", "element_id": "title"},
        {"type": "button", "id": "c", "action": "element_show"},
    ]}}
    js = sdc.compile_spore_data_features(model)
    start = js.index("(function () {\n    var __tn")
    block = js[start:js.index("})();", start) + len("})();")]
    harness = (
        "var calls = [], handlers = {};\n"
        "var socket = { on: function (ev, fn) { handlers[ev] = fn; } };\n"
        "function sporeDispatchControlAction(a, d, t) { calls.push([a, d, t]); }\n"
        + block + "\n"
        "var h = handlers['tpl_element_show'];\n"
        "h({ control_id: 'b' }); h({ control_id: 'a' }); h({}); h(null);\n"
        "h({ control_id: 'c' }); h({ control_id: 'missing' }); h({ control_id: 'b', element_id: 'over' });\n"
        "console.log(JSON.stringify(calls));\n"
    )
    out = subprocess.run([node, "-e", harness], capture_output=True, text=True, check=True).stdout
    calls = json.loads(out)
    assert [c[1].get("element_id") for c in calls] == ["title", "logo", "logo", "logo", "over"]
    assert all(c[0] == "element_show" and c[2] == "tpl" and "control_id" not in c[1] for c in calls)


def test_compile_dynamic_controls_non_dict():
    js = sdc.compile_spore_data_features({"dynamic_controls": ["x"]})
    assert "sporeDispatchControlAction" not in js


def test_compile_clocks_and_timers():
    model = {"template_name": "tpl", "elements": [
        {"type": "clock", "id": "k1", "props": {"timezone": "UTC", "timezone_offset_minutes": "bad"}},
        {"type": "clock", "id": "k2", "props": {"timezone": "mars", "timezone_offset_minutes": "90",
                                                "format": "HH:mm"}},
        {"type": "timer", "id": "t1", "props": {"mode": "count_up", "limit_seconds": 60, "auto_start": False}},
    ]}
    js = sdc.compile_spore_data_features(model)
    clocks = [json.loads(_render(r)[len("window.__sporeClocks.push("):-2]) for r in _line(js, "window.__sporeClocks.push(")]
    assert clocks[0] == {"elementId": "k1", "format": "HH:mm:ss", "timezone": "utc", "timezone_offset_minutes": 0}
    assert clocks[1] == {"elementId": "k2", "format": "HH:mm", "timezone": "local", "timezone_offset_minutes": 90}
    timer_line = _line(js, 'window.__sporeTimers["t1"]')[0]
    timer = json.loads(_render(timer_line).split(" = ", 1)[1].rstrip(";"))
    assert timer == {"elementId": "t1", "mode": "count_up", "start_seconds": 300, "limit_seconds": 60,
                     "duration_seconds": 300, "auto_start": False, "format": "{mm}:{ss}",
                     "running": False, "elapsed": 0, "started_at": None}
    for ev in ("tpl_t1_start", "tpl_t1_pause", "tpl_t1_reset"):
        assert f'__bind("{ev}"' in js
    assert "sporeInitClocks();" in js and "sporeInitTimers();" in js


def _table(js, start):
    return [json.loads(_render(r)[r.index("{"):].rstrip(";").rstrip(")")) for r in _line(js, start)]


def test_compile_clock_of_a_named_place():
    js = sdc.compile_spore_data_features({"template_name": "tpl", "elements": [
        {"type": "clock", "id": "k", "props": {"timezone": "named", "timezone_name": " Europe/London ", "language": "nl", "format": "{weekday}"}},
        {"type": "clock", "id": "plain", "props": {"timezone_name": "", "language": ""}},
    ]})
    named, plain = _table(js, "window.__sporeClocks.push(")
    assert (named["timezone"], named["timezone_name"], named["language"]) == ("named", "Europe/London", "nl")
    assert "timezone_name" not in plain and "language" not in plain


def test_compile_timer_to_a_clock_time_and_at_zero():
    props = {"mode": "to_time", "until_time": " 19:00", "stay_hours": "99", "at_zero": "boom", "zero_text": " hi </script>",
             "remember": 1, "until_date": None}
    js = sdc.compile_spore_data_features({"template_name": "tpl", "elements": [{"type": "timer", "id": "t", "props": props}]})
    timer = _table(js, 'window.__sporeTimers["t"]')[0]
    assert {k: timer[k] for k in sdc.TIMER_EXTRA_KEYS} == {
        "until_time": "19:00", "until_date": "", "stay_hours": 23, "at_zero": "stay", "zero_text": " hi </script>", "remember": True}
    assert timer["mode"] == "to_time"
    line = _render(_line(js, 'window.__sporeTimers["t"]')[0])
    assert "</script>" not in line, "a text can't end the script"


def test_compile_feeds_and_list_row_template():
    model = {"template_name": "t", "elements": [
        "junk",
        {"type": "list", "id": "L", "data_feed": [
            {"id": "f1", "target": {"id": "list_add"}, "mapping": {"template": "{username} joined"}},
            {"id": "f2", "enabled": False},
            {"id": "f3", "target": {"id": "list_add"}, "mapping": {"template": "{x}"}},
        ]},
        {"type": "list", "id": "L2", "data_feed": [{"id": "g", "target": {"id": "list_add"}}]},
        {"type": "wheel", "id": "W"},
    ]}
    js = sdc.compile_spore_data_features(model)
    feeds_line = _line(js, "window.__sporeFeeds = ")[0]
    assert "L_row_template" in feeds_line
    feeds = json.loads(_render(feeds_line)[len("window.__sporeFeeds = "):-1])
    by_id = {(f["elementId"], f["id"]): f for f in feeds}
    assert ("L", "f2") not in by_id
    # old feeds are emitted in the v2 shape: text template in value.text, target in actions
    assert by_id[("L", "f1")]["v"] == 2 and by_id[("L", "f1")]["actions"][0]["target"] == "list_add"
    assert "mapping" not in by_id[("L", "f1")] and "target" not in by_id[("L", "f1")]
    assert by_id[("L", "f1")]["value"]["text"] == "{username} joined"
    assert by_id[("L", "f3")]["value"]["text"] == "{x}"
    assert by_id[("L2", "g")]["value"]["text"] == ""
    custom = json.loads(_render(feeds_line, L_row_template="{a}!")[len("window.__sporeFeeds = "):-1])
    assert custom[0]["value"]["text"] == "{a}!"
    outputs = _json_after(_line(js, "window.__sporeOutputs = ")[0], "window.__sporeOutputs = ")
    assert {"element_id": "W", "event": "wheel_result", "enabled": True} in outputs
    assert {"element_id": "L", "event": "list_row_added", "enabled": False} in outputs
    assert "window.__sporeFeedsCompiled = true;" in js


def test_compile_includes_transforms():
    js = sdc.compile_spore_data_features({"elements": [{"id": "a", "transforms": [{"property": "rotate"}]}]})
    assert js.endswith("if (typeof sporeInitTransforms === 'function') { sporeInitTransforms(); }")


def test_compile_spore_data_css():
    assert sdc.compile_spore_data_css() == ""


def test_counter_image_ranges_follow_their_source_settings_fields():
    from modules.spore_studio import template_codegen as tc

    model = {"template_name": "t", "elements": [
        {"type": "image", "id": "pic", "src_mode": "from_counter", "counter_src": {"counter_id": "c", "ranges": [
            {"min": 0, "max": 9, "src": ""}, {"min": 10, "max": 99, "src": "/hi.png"}]}}]}
    _html, config = tc.compile_model(model)
    fields = {e["id"]: e.get("value") for e in config["elements"] if "id" in e}
    js = sdc.compile_spore_data_features(model)
    push = _line(js, "window.__sporeCounterImages.push(")[0]
    cut = len("window.__sporeCounterImages.push(")
    assert json.loads(_render(push, **fields)[cut:-2])["ranges"] == [
        {"min": 0, "max": 9, "src": ""}, {"min": 10, "max": 99, "src": "/hi.png"}]
    fields.update(pic_range_0_src="/lo.png", pic_range_1_min=50, pic_range_1_max=60)
    assert json.loads(_render(push, **fields)[cut:-2])["ranges"] == [
        {"min": 0, "max": 9, "src": "/lo.png"}, {"min": 50, "max": 60, "src": "/hi.png"}]


def test_a_bar_without_a_counter_keeps_its_max_and_near_goal_effect():
    model = {"elements": [
        {"type": "progress_bar", "id": "bar", "progress_source": {"counter_id": "", "max_kind": "fixed", "max": 500},
         "props": {"near_goal_threshold": 80, "near_goal_effect": "shimmer"}}]}
    push = _line(sdc.compile_spore_data_features(model), "window.__sporeProgressBars.push(")[0]
    cut = len("window.__sporeProgressBars.push(")
    bar = json.loads(_render(push)[cut:-2])
    assert (bar["counter_id"], bar["max"], bar["near_goal_threshold"], bar["near_goal_effect"]) == ("", 500, 80, "shimmer")
    assert json.loads(_render(push, bar_max=200)[cut:-2])["max"] == 200
