# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Tests for modules/spore_studio/template_codegen.py: helpers, CSS, fonts and block markup.

The JSON config builder, DOM tree and compile_model are in ``..._part2.py``.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import jinja2
import pytest

from modules.spore_studio import fonts_registry
from modules.spore_studio import template_codegen as tc


def _jinja(text, **variables):
    return jinja2.Environment(autoescape=True).from_string(text).render(**variables)


@pytest.fixture
def fonts(tmp_path, monkeypatch):
    """A temp default_assets/fonts folder holding Renogare.ttf and Body.otf."""
    fdir = tmp_path / "assets" / "default_assets" / "fonts"
    fdir.mkdir(parents=True)
    for name in ("Renogare.ttf", "Body.otf", "My Font.woff"):
        (fdir / name).write_bytes(b"x")
    monkeypatch.setattr(fonts_registry, "get_assets_path", lambda rel="": str(tmp_path / "assets"))
    monkeypatch.setattr(fonts_registry, "_fonts_listing_cache", None)
    return fdir


@pytest.fixture
def no_fonts(tmp_path, monkeypatch):
    monkeypatch.setattr(fonts_registry, "get_assets_path", lambda rel="": str(tmp_path / "none"))
    monkeypatch.setattr(fonts_registry, "_fonts_listing_cache", None)


# ---------------------------------------------------------------- blocks

def test_replace_block():
    src = "a\n  // B\nold\n  // E\nz"
    assert tc._replace_block(src, "// B", "// E", "new\n\n") == "a\n  // B\nnew\n// E\nz"
    assert tc._replace_block("no markers", "// B", "// E", "x") == "no markers"


def test_extract_block():
    assert tc._extract_block("x// B\n  code\n// Ey", "// B", "// E") == "  code"
    assert tc._extract_block("nothing", "// B", "// E") == ""


def test_slugify_id():
    assert tc._slugify_id("my id!") == "my_id"
    assert tc._slugify_id(None) == "el"
    assert tc._slugify_id("__") == "el"


@pytest.mark.parametrize(
    "default,literal,rendered",
    [(True, "true)|string|lower", "true"), (False, "false)|string|lower", "false"), (5, "5)", "5"),
     (2.5, "2.5)", "2.5"), ("it's \\ ok", "'it\\'s \\\\ ok')", "it&#39;s \\ ok")],
)
def test_html_jinja_default(default, literal, rendered):
    expr = tc._html_jinja_default("v", default)
    assert expr == "{{ v|default(" + literal + " }}"
    assert _jinja(expr) == rendered


def test_checkbox_config_values_render_lowercase():
    # PA1: config checkboxes are JSON booleans; Jinja would print True/False.
    assert _jinja(tc._html_jinja_default("v", True), v=False) == "false"
    assert _jinja(tc._widget_jinja("e", "show_bar", "true"), e_show_bar=False) == "false"
    assert _jinja(tc._widget_jinja("e", "show_bar", "false"), e_show_bar=True) == "true"
    assert _jinja(tc._widget_jinja("e", "show_bar", "false")) == "false"
    # Text fields keep their case.
    assert _jinja(tc._widget_jinja("e", "title", "Hi"), e_title="Mixed") == "Mixed"


def test_apply_counter_format_tokens():
    assert tc._apply_counter_format_tokens("{value}/{max} (min {min})", 3, 0, 10) == "3/10 (min 0)"
    assert tc._apply_counter_format_tokens("", 7) == "7"
    assert tc._apply_counter_format_tokens("{min}-{max}", 1) == "-"


# ---------------------------------------------------------------- fonts

def test_register_font_lookup(fonts):
    lookup = {}
    tc._register_font_lookup(lookup, "renogare", "fam")
    assert lookup == {"renogare": "fam", "Renogare.ttf": "fam", "Renogare": "fam"}
    lookup = {}
    tc._register_font_lookup(lookup, "Unknown", "fam")
    assert lookup == {"Unknown": "fam"}


def test_emit_result_font_face_variants(fonts):
    lines, seen = [], {}
    static = {"id": "w", "source_settings_expose": {"result_font_family": False}}
    tc._emit_result_font_face(lines, seen, static, {})
    tc._emit_result_font_face(lines, seen, static, {"result_font_family": "Nope"})
    assert lines == []
    tc._emit_result_font_face(lines, seen, static, {"result_font_family": "Renogare"})
    assert lines == ['@font-face { font-family: "spore-font-Renogare_ttf"; '
                     'src: url("/assets/default_assets/fonts/Renogare.ttf"); }']
    tc._emit_result_font_face(lines, seen, dict(static, id="w2"), {"result_font_family": "Renogare.ttf"})
    assert len(lines) == 1  # already emitted
    el = {"id": "w3"}  # exposed by default
    tc._emit_result_font_face(lines, seen, el, {"result_font_family": "Body"})
    face = '@font-face { font-family: "spore-el-w3-result"; src: url("/assets/default_assets/fonts/{}"); }'
    assert _jinja(lines[-1]) == face.replace("{}", "Body.otf")
    assert _jinja(lines[-1], w3_result_font_family="Renogare.ttf") == face.replace("{}", "Renogare.ttf")
    # A system font name from Source Settings loads no file.
    assert _jinja(lines[-1], w3_result_font_family="Courier New") == ""
    # Exposed but not a font file: still follows Source Settings.
    tc._emit_result_font_face(lines, seen, {"id": "w4"}, {"result_font_family": "Arial"})
    assert _jinja(lines[-1], w4_result_font_family="Body.otf") == face.replace("w3", "w4").replace("{}", "Body.otf")


def test_compile_spore_font_css(fonts):
    elements = [
        "junk",
        {"id": "a", "props": {}},
        {"id": "b", "props": {"font_family": "Renogare"}, "source_settings_expose": {"font_family": False}},
        {"id": "c", "props": {"font_family": "Renogare.ttf"}, "source_settings_expose": {"font_family": False}},
        {"id": "d", "props": {"font_family": "Body"}},  # exposed by default
        {"id": "e", "props": {"font_family": "Ghost"}},  # exposed, no file
        {"id": "f", "props": {"font_family": "Arial"}, "source_settings_expose": {"font_family": False}},
    ]
    css, lookup = tc._compile_spore_font_css(elements)
    rules = css.split("\n")
    assert rules[0] == ('@font-face { font-family: "spore-font-Renogare_ttf"; '
                        'src: url("/assets/default_assets/fonts/Renogare.ttf"); }')
    # Exposed fonts are per element, never in the file-keyed lookup (PA2).
    assert lookup == {"Renogare": "spore-font-Renogare_ttf", "Renogare.ttf": "spore-font-Renogare_ttf"}
    out = _jinja(css)
    assert '@font-face { font-family: "spore-el-d"; src: url("/assets/default_assets/fonts/Body.otf"); }' in out
    assert '#d { font-family: "spore-el-d"; }' in out
    # A non-file font (PA3) is written from its Source Settings value.
    assert "#e { font-family: Ghost; }" in out
    out = _jinja(css, d_font_family="Courier New", e_font_family="Renogare.ttf")
    assert "#d { font-family: Courier New; }" in out and "spore-el-d" not in out
    assert '@font-face { font-family: "spore-el-e"; src: url("/assets/default_assets/fonts/Renogare.ttf"); }' in out
    assert '#e { font-family: "spore-el-e"; }' in out
    # Quotes and braces can't break out of the rule.
    out = _jinja(css, e_font_family='x"; } body { color: red')
    assert "#e { font-family: x  body  color: red; }" in out
    assert tc._compile_spore_font_css(None) == ("", {})


def test_a_font_from_the_overlays_own_folder_loads_from_there(fonts):
    # PROPS-4: it was looked up in default_assets/fonts, also when a font there has the same name.
    own = "/assets/my%20bar/Renogare.ttf"
    off = {"font_family": False}
    css, lookup = tc._compile_spore_font_css([
        {"id": "a", "props": {"font_family": own}},
        {"id": "b", "props": {"font_family": own}, "source_settings_expose": off},
        {"id": "c", "props": {"font_family": "Renogare.ttf"}, "source_settings_expose": off},
    ])
    out = _jinja(css)
    assert f'@font-face {{ font-family: "spore-el-a"; src: url("{own}"); }}' in out
    assert '#a { font-family: "spore-el-a"; }' in out
    assert out.count(f'url("{own}")') == 2 and out.count('url("/assets/default_assets/fonts/Renogare.ttf")') == 1
    assert lookup[own] != lookup["Renogare.ttf"]
    # Source Settings can go from one kind to the other.
    assert 'url("/assets/default_assets/fonts/Body.otf")' in _jinja(css, a_font_family="Body.otf")
    assert 'url("/assets/x/y.woff2")' in _jinja(css, a_font_family="/assets/x/y.woff2")
    bad = _jinja(css, a_font_family='/assets/x"); } body { color: red } /*.ttf')
    assert 'url("/assets/x);  body  color: red  /*.ttf")'.replace(";", "") in bad


def test_wheel_result_font_from_the_overlays_own_folder(fonts):
    own = "/assets/bar/Hand.otf"
    lines = []
    tc._emit_result_font_face(lines, {}, {"id": "w"}, {"result_font_family": own})
    tc._emit_result_font_face(lines, {}, {"id": "v", "source_settings_expose": {"result_font_family": False}},
                              {"result_font_family": own})
    assert f'url("{own}")' in _jinja(lines[0]) and f'url("{own}")' in lines[1]


def test_shared_font_file_follows_each_element(fonts):
    # PA2: two elements on the same font file keep separate families and fields.
    model = {"template_name": "t", "alert_system": "instant", "elements": [
        {"id": "a", "type": "text", "props": {"text": "A", "font_family": "Renogare.ttf"}},
        {"id": "b", "type": "text", "props": {"text": "B", "font_family": "Renogare.ttf"}},
        {"id": "c", "type": "text", "props": {"text": "C", "font_family": "Renogare.ttf"},
         "source_settings_expose": {"font_family": False}},
    ]}
    html_text, cfg = tc.compile_model(model)
    out = _jinja(html_text, a_font_family="Body.otf", DesignWidth=800, DesignHeight=200)
    assert '#a { font-family: "spore-el-a"; }' in out and '#b { font-family: "spore-el-b"; }' in out
    assert 'src: url("/assets/default_assets/fonts/Body.otf")' in out
    assert 'font-family: "spore-el-b"; src: url("/assets/default_assets/fonts/Renogare.ttf")' in out
    assert "font-family: spore-font-Renogare_ttf" in out  # c is baked in
    fields = {row["id"]: row for row in cfg["elements"] if "id" in row}
    assert fields["a_font_family"]["type"] == "select"
    assert fields["a_font_family"]["options_from"] == "fonts"
    assert "c_font_family" not in fields


# ---------------------------------------------------------------- gradients / fills

@pytest.mark.parametrize("value,expected", [
    ("linear-gradient(red, blue)", True), (" Repeating-Radial-Gradient(x)", True),
    ("conic-gradient(x)", True), ("#fff", False), (None, False), ("url(a.png)", False)])
def test_is_css_gradient(value, expected):
    assert tc._is_css_gradient(value) is expected


def test_fill_declarations():
    assert tc._fill_declarations("background-color", "#fff", {}) == [("background-color", "#fff")]
    grad = "linear-gradient(red, blue)"
    assert tc._fill_declarations("background-color", grad, {}) == [("background-image", grad)]
    props = {"background": "url(a.png) no-repeat, url(b.png)"}
    assert tc._fill_declarations("background-color", grad, props) == [
        ("background-image", f"url(a.png), url(b.png), {grad}")]


# ---------------------------------------------------------------- exposed styles

def test_exposed_style_keys():
    assert tc._exposed_style_keys(None) == []
    assert tc._exposed_style_keys({"legacy": True, "id": "a", "props": {"color": "red"}}) == []
    assert tc._exposed_style_keys({"id": "1bad", "props": {"color": "red"}}) == []
    el = {"id": "a", "props": {"color": "red", "background_color": "#000", "background": "url(x)",
                               "text_decoration": "underline", "text_underline": True,
                               "opacity": "", "font_size": 12, "border_width": 2},
          "source_settings_expose": {"border_width": False}}
    assert tc._exposed_style_keys(el) == ["color", "font_size"]
    assert tc._exposed_style_keys({"id": "a", "props": "bad"}) == []


def test_style_jinja_value_renders_and_strips():
    expr = tc._style_jinja_value("v", 12)
    assert expr.startswith("(v|default(12))")
    assert _jinja("{{ " + expr + " }}") == "12"
    assert _jinja("{{ " + tc._style_jinja_value("v", "red") + " }}", v="red;}{x") == "redx"
    assert _jinja("{{ " + tc._style_jinja_value("v", True) + " }}") == "True"


def test_exposed_style_css_renders_solid_and_gradient():
    els = [
        "junk",
        {"id": "a", "props": {"color": "#fff", "font_size": 20, "background_color": "#111"}},
        {"id": "b", "props": {"color": ""}},
    ]
    css = tc._exposed_style_css(els)
    assert css.startswith("#a { color: ")
    out = _jinja(css)
    assert "#a { color: #fff; background-color: #111; font-size: 20px; }" == out
    grad = _jinja(css, a_background_color="linear-gradient(90deg, red, blue)")
    assert "background-image: linear-gradient(90deg, red, blue)" in grad
    assert tc._exposed_style_css(None) == ""


# ---------------------------------------------------------------- _css_kv

def test_css_kv_non_dict():
    assert tc._css_kv("x") == []


def test_css_kv_full(fonts):
    props = {
        "text_underline": True, "text_strikethrough": True,
        "text": "skip", "src": "skip", "speed": 3,  # non-style keys
        "empty": "", "none": None,
        "vertical_align": "center",
        "line_height_px": 30,
        "font_size": 18, "padding": 4,
        "color": "#fff", "z_index": 3,
        "custom_thing": "x",
        "font_family": "Renogare",
    }
    out = tc._css_kv(props, font_map={"Renogare": "fam-r"})
    assert out[0] == ("text-decoration", "underline line-through")
    assert ("display", "flex") in out and ("justify-content", "center") in out
    assert ("line-height", "30px") in out and ("font-size", "18px") in out and ("padding", "4px") in out
    assert ("color", "#fff") in out and ("z-index", "3") in out and ("custom-thing", "x") in out
    assert ("font-family", "fam-r") in out
    assert not any(k in ("text", "src", "speed", "empty", "none") for k, _ in out)


@pytest.mark.parametrize("va,expected", [("bottom", "flex-end"), ("top", None), ("start", "flex-start"), ("center", "center")])
def test_css_kv_vertical_align(va, expected):
    out = tc._css_kv({"vertical_align": va})
    if expected:
        assert ("justify-content", expected) in out
    else:
        assert out == []


def test_css_kv_font_family_resolution(fonts):
    fmap = {"Renogare.ttf": "by-file", "Body": "by-stem"}
    assert tc._css_kv({"font_family": "renogare"}, font_map=fmap) == [("font-family", "by-file")]
    assert tc._css_kv({"font_family": "Body.woff"}, font_map=fmap) == [("font-family", "by-stem")]
    assert tc._css_kv({"font_family": "Arial"}, font_map=fmap) == [("font-family", "Arial")]
    assert tc._css_kv({"font_family": "Arial"}) == [("font-family", "Arial")]
    assert tc._css_kv({"font_family": "  "}, font_map=fmap) == []


def test_css_kv_background_and_gradient_order():
    grad = "linear-gradient(red, blue)"
    out = tc._css_kv({"background_color": grad, "background": "url(a.png)", "opacity": 0.5})
    assert out == [("background", "url(a.png)"), ("opacity", "0.5"),
                   ("background-image", f"url(a.png), {grad}")]
    assert tc._css_kv({"background_color": "#000"}) == [("background-color", "#000")]


def test_css_kv_skips_bound_keys():
    el = {"id": "a", "props": {"color": "#fff", "font_size": 12}}
    out = tc._css_kv(el["props"], element=el)
    assert out == []
    el2 = dict(el, source_settings_expose={"color": False, "font_size": False})
    assert tc._css_kv(el2["props"], element=el2) == [("color", "#fff"), ("font-size", "12px")]


# ---------------------------------------------------------------- visibility

def test_binding_has_show_action():
    assert tc._binding_has_show_action("x") is False
    assert tc._binding_has_show_action({"action": "show_for"}) is True
    assert tc._binding_has_show_action({"action": "hide", "chain": ["x", {"action": "show"}]}) is True
    assert tc._binding_has_show_action({"action": "hide", "chain": [{"action": "hide"}]}) is False


def test_element_start_hidden():
    assert tc._element_start_hidden({"start_hidden": 1}) is True
    assert tc._element_start_hidden({"start_hidden": False, "bindings": [{"action": "show"}]}) is False
    assert tc._element_start_hidden({"bindings": ["x", {"action": "hide"}, {"action": "show"}]}) is True
    assert tc._element_start_hidden({"bindings": None}) is False


# ---------------------------------------------------------------- placement / style

@pytest.mark.parametrize("ah,av,expected", [("left", "top", (0.0, 0.0)), ("CENTER", "center", (40.0, 15.0)),
                                            ("right", "bottom", (80.0, 30.0)), (None, None, (0.0, 0.0))])
def test_placement_base(ah, av, expected):
    assert tc._placement_base(100, 50, 20, 20, ah, av) == expected


def test_resolve_child_position():
    assert tc._resolve_child_position({"position": {"x": 3, "y": None}}, None) == (3, 0)
    assert tc._resolve_child_position({}, None) == (0, 0)
    parent = {"size": {"w": 100, "h": 50}}
    child = {"size": {"w": 20, "h": 10}, "placement": {"anchor_h": "center", "anchor_v": "bottom",
                                                       "offset_x": "5", "offset_y": -2}}
    assert tc._resolve_child_position(child, parent) == (45, 38)
    bad = {"size": {}, "placement": {"offset_x": "x", "offset_y": [1]}}
    assert tc._resolve_child_position(bad, {}) == (0, 0)
    legacy_child = {"position": {"x": 7, "y": 8}}
    assert tc._resolve_child_position(legacy_child, parent) == (7, 8)


def test_new_blocks_count_their_border_inside_w_and_h():
    # CANVAS-5: only blocks with the mark; older ones keep their look.
    box = {"type": "container", "size": {"w": 200, "h": 100}, "props": {"border_width": 10}}
    child = {"size": {"w": 50, "h": 20}, "placement": {"anchor_h": "right", "anchor_v": "center"}}
    assert "box-sizing" not in tc._element_style(box)
    assert tc._resolve_child_position(child, box) == (150, 40)
    marked = {**box, "border_inside": True}
    assert "box-sizing: border-box" in tc._element_style(marked)
    assert tc._resolve_child_position(child, marked) == (130, 30)
    for props in ({"border_width": 10, "border_style": "none"}, {"border_width": "x"}, {"border_width": -3}, {}):
        assert tc._resolve_child_position(child, {**marked, "props": props}) == (150, 40)
    # Only a real true counts, so a hand-edited value can't change an old block.
    assert "box-sizing" not in tc._element_style({**box, "border_inside": "no"})


def test_element_style():
    el = {"position": {"x": 1, "y": 2}, "size": {"w": 3}, "props": {"accent_color": "#f00",
                                                                    "accent_background": "#0f0"},
          "source_settings_expose": {"accent_color": False, "accent_background": False}}
    assert tc._element_style(el) == ("left: 1px; top: 2px; width: 3px; --spore-accent: #f00; "
                                     "--spore-accent-bg: #0f0")
    # Exposed accents come from a config-driven #eid rule instead (IW2 / PA7).
    el["source_settings_expose"] = {}
    assert tc._element_style(el) == "left: 1px; top: 2px; width: 3px"
    assert tc._element_style({"size": {"h": 4}}) == "left: 0px; top: 0px; height: 4px"


@pytest.mark.parametrize("etype, props, solid", [
    ("shape", {"border_width": 2, "border_color": "#fff"}, True),
    (None, {"border_width": 0}, True),  # no type renders as a container
    ("text", {"border_width": 1, "border_style": "dashed"}, False),
    ("shape", {"border_color": "#fff"}, False),
    ("shape", {"border_width": ""}, False),
    ("progress_bar", {"border_width": 2}, False),
    ("poll", {"border_width": 2}, True),  # PA10
    ("prediction", {"border_width": 2}, True),
    ("stat_card", {"border_width": 2}, True),  # PA11
    ("wheel", {"border_width": 2}, False),
])
def test_element_style_border_defaults_to_solid(etype, props, solid):
    el = {"props": props, "source_settings_expose": {}}
    if etype:
        el["type"] = etype
    style = tc._element_style(el)
    assert ("border-style: solid" in style) is solid
    if props.get("border_style"):
        assert "border-style: dashed" in style


def test_text_settings_that_do_nothing_are_not_offered():
    # PROPS-9: e.g. the subathon timer's lines are always bold.
    inert = tc.editor_style_rules()["inert_keys"]
    assert "font_weight" in inert["subathon_timer"] and "color" in inert["emote_combo"]
    el = {"id": "s", "type": "subathon_timer", "props": {"font_weight": "bold", "color": "#fff"}}
    assert tc._expose_field(el, "color") and not tc._expose_field(el, "font_weight")
    assert "font-weight: bold" in tc._element_style(el), "a saved value is still written"
    assert tc._expose_field({**el, "type": "text"}, "font_weight")


def test_editor_style_rules_match_the_exporter():
    rules = tc.editor_style_rules()
    assert set(rules["non_style_keys"]) == set(tc._NON_STYLE_PROP_KEYS)
    assert rules["non_style_keys"] == sorted(rules["non_style_keys"])
    assert set(rules["pixel_keys"]) == set(tc._PIXEL_PROP_KEYS)
    assert "letter_spacing" in rules["pixel_keys"] and "text" in rules["non_style_keys"]
    assert "shape" in rules["solid_border_types"] and "progress_bar" not in rules["solid_border_types"]


# ---------------------------------------------------------------- data attributes

@pytest.mark.parametrize("vol,fin,fout,expected", [
    (None, None, None, ("1", "0", "0")), ("", "", "", ("1", "0", "0")), (2, 100, "250.7", ("1.0", "100", "250")),
    (-1, -5, "x", ("0.0", "0", "0")), ("bad", "x", None, ("1", "0", "0")), (0.25, 0, 0, ("0.25", "0", "0"))])
def test_fmt_audio_data_attrs(vol, fin, fout, expected):
    out = tc._fmt_audio_data_attrs(vol, fin, fout)
    assert out == (f'data-spore-audio-volume="{expected[0]}" data-spore-audio-fade-in="{expected[1]}" '
                   f'data-spore-audio-fade-out="{expected[2]}"')


def test_fmt_anim_data_attrs():
    assert tc._fmt_anim_data_attrs({}) == (
        'data-spore-anim-in="none" data-spore-anim-out="none" data-spore-anim-in-ms="300" '
        'data-spore-anim-out-ms="300" data-spore-anim-delay-ms="0" data-spore-anim-easing="ease-out"')
    out = tc._fmt_anim_data_attrs({"animations": {"anim_in": "fade", "anim_out": "warp", "anim_in_ms": "x",
                                                  "anim_out_ms": -5, "anim_delay_ms": "bad",
                                                  "anim_easing": " "}})
    assert 'data-spore-anim-in="fade"' in out and 'data-spore-anim-out="none"' in out
    assert 'data-spore-anim-in-ms="300"' in out and 'data-spore-anim-out-ms="0"' in out
    assert 'data-spore-anim-delay-ms="0"' in out and 'data-spore-anim-easing="ease-out"' in out
    out = tc._fmt_anim_data_attrs({"animations": {"anim_in": "bogus", "anim_out": "scaleOut", "anim_out_ms": "x",
                                                  "anim_delay_ms": 50, "anim_easing": "linear"}})
    assert 'anim-in="none"' in out and 'anim-out="scaleOut"' in out and 'out-ms="300"' in out
    assert 'delay-ms="50"' in out and 'easing="linear"' in out
    assert "anim-in=\"none\"" in tc._fmt_anim_data_attrs({"animations": "bad"})


def test_fmt_anim_data_attrs_new_types_and_chain():
    out = tc._fmt_anim_data_attrs({"animations": {"anim_in": "typewriter", "anim_out": "spring", "anim_chain": [
        {"effect": "pulse", "ms": 200}, {"effect": "warp", "ms": 1}, {"effect": "glow", "ms": 10}, "junk"],
        "anim_chain_loop": True, "anim_chain_gap_ms": "x"}})
    assert 'anim-in="typewriter"' in out and 'anim-out="spring"' in out
    assert 'data-spore-anim-chain="pulse:200,glow:50"' in out
    assert 'data-spore-anim-chain-loop="true"' in out and 'data-spore-anim-chain-gap-ms="2000"' in out
    assert "anim-chain" not in tc._fmt_anim_data_attrs({"animations": {"anim_in": "zoom", "anim_chain": []}})


# ---------------------------------------------------------------- text modes

@pytest.mark.parametrize("el,mode", [({"type": "counter"}, "counter"), ({"type": "data_display"}, "data_display"),
                                     ({"type": "text", "text_mode": " COUNTER "}, "counter"),
                                     ({"type": "text", "text_mode": "weird"}, "static"), ({}, "static"),
                                     (None, "static")])
def test_effective_text_mode(el, mode):
    assert tc._effective_text_mode(el) == mode


def test_wants_scroll():
    assert tc._wants_scroll({"type": "marquee"}) is True
    assert tc._wants_scroll({"type": "counter", "props": {"scroll": 1}}) is True
    assert tc._wants_scroll({"type": "data_display"}) is False
    assert tc._wants_scroll({"type": "text", "props": {"scroll": True}}) is False
    assert tc._wants_scroll(None) is False


def test_gradient_css():
    assert tc._gradient_css({}) == "linear-gradient(90deg, #a855f7 0%, #1e293b 100%)"
    props = {"color_stops": [{"color": "red", "stop": "10"}, "junk", {"stop": "x"}], "gradient_kind": "RADIAL"}
    assert tc._gradient_css(props) == "radial-gradient(circle, red 10%, #000000 0%)"
    assert tc._gradient_css({"color_stops": "bad", "angle": "x"}).startswith("linear-gradient(90deg")
    assert tc._gradient_css({"angle": "45.9"}).startswith("linear-gradient(45deg")


def test_text_element_display():
    assert tc._text_element_display({}, "t", "static", {"text": "Hi"}) == ("tText", "Hi")
    assert tc._text_element_display({"text_var": "Custom"}, "t", "static", {}) == ("Custom", "")
    el = {"counter": {"format": "{value}/{max}", "initial_value": 4, "max": 10}}
    assert tc._text_element_display(el, "c", "counter", {}) == ("c_format", "4/10")
    el = {"counter": {"progressive": True, "goals": [10, 20], "initial_value": 15}}
    assert tc._text_element_display(el, "c", "counter", {}) == ("c_format", "15")
    el = {"counter": {"progressive": True, "goals": [10, 20], "initial_value": 15, "format": "{value}/{max}"}}
    assert tc._text_element_display(el, "c", "counter", {})[1] == "15/20"
    el = {"counter": {"progressive": True, "goals": [], "format": "{value}/{max}", "max": 5}}
    assert tc._text_element_display(el, "c", "counter", {})[1] == "0/5"
    assert tc._text_element_display({"counter": "bad"}, "c", "counter", {})[1] == "0"
    assert tc._text_element_display({"data_display": {"default_text": ""}}, "d", "data_display", {}) == (
        "d_format", "")
    assert tc._text_element_display({"data_display": "bad"}, "d", "data_display", {}) == ("d_format", "—")


# ---------------------------------------------------------------- widget helpers

def test_widget_jinja_and_on_attr():
    expr = tc._widget_jinja("w", "k", "a\"b")
    assert expr == '{{ w_k|default("a\\"b") }}'
    assert _jinja(expr) == "a&#34;b"
    assert tc._on_attr({}, "x") == "true"
    assert tc._on_attr({}, "x", False) == "false"
    assert tc._on_attr({"x": " Off "}, "x") == "false"
    assert tc._on_attr({"x": "yes"}, "x") == "true"
    assert tc._on_attr({"x": 0}, "x") == "false"


def test_result_font_css_family(fonts):
    assert tc._result_font_css_family({}, {}) == "Arial"
    assert tc._result_font_css_family({}, {"result_font_family": " "}) == "Arial"
    assert tc._result_font_css_family({"id": "w"}, {"result_font_family": "Renogare"}) == "spore-el-w-result"
    el = {"id": "w", "source_settings_expose": {"result_font_family": False}}
    assert tc._result_font_css_family(el, {"result_font_family": "Renogare"}) == "spore-font-Renogare_ttf"


@pytest.mark.parametrize("value,expected", [(None, 7), ("", 7), ("3", 3), ("2.5", 2.5), ("x", 7), ([1], 7)])
def test_num_or(value, expected):
    assert tc._num_or(value, 7) == expected


def _widget(etype, props=None, **extra):
    el = {"id": "w", "type": etype, "props": props or {}}
    el.update(extra)
    return tc._render_widget_element(el, eid="w", etype=etype, style="left: 0px", classes="spore-element",
                                     hidden_attr="", anim_attrs="A")


def test_render_widget_unknown_returns_none():
    assert _widget("text") is None


def test_render_widget_list_and_confetti():
    html = _widget("list", {"max_items": 3, "row_lifetime_s": "x"})
    assert html.startswith('<div id="w" class="spore-element spore-widget spore-list" style="left: 0px" A ')
    assert 'data-spore-list-max="{{ w_max_items|default(3) }}"' in html
    assert 'data-spore-list-lifetime="{{ w_row_lifetime_s|default(0) }}"' in html
    assert html.endswith('<div class="spore-list-rows"></div></div>')
    # a setting the list got later: written only when the list has it
    assert "data-spore-list-fill" not in html
    filled = _widget("list", {"fill_last": "4"})
    assert 'data-spore-list-row-radius="{{ w_row_radius|default(0) }}" data-spore-list-fill="{{ w_fill_last|default(4) }}"><div' in filled
    playing = _widget("now_playing", {"hide_idle": True})
    assert 'data-spore-np-hide-idle="{{ w_hide_idle|default("true")|string|lower }}"><img' in playing
    assert "hide-idle" not in _widget("now_playing", {})
    board = _widget("leaderboard", {"skip_names": "bot, \"me\"", "skip_hidden": True})
    assert 'data-spore-skip-names="{{ w_skip_names|default("bot, \\"me\\"") }}" data-spore-skip-hidden="{{ w_skip_hidden|default("true")|string|lower }}"><div' in board
    roll = _widget("credits", {"no_names_text": ""})
    assert 'data-spore-credits-empty="{{ w_no_names_text|default("") }}"><div' in roll
    assert "skip-" not in _widget("credits", {}) and "credits-empty" not in _widget("credits", {})
    conf = _widget("confetti", {"origin": "top"})
    assert 'data-spore-confetti-origin="{{ w_origin|default("top") }}"' in conf
    assert '<canvas class="spore-confetti-canvas"></canvas>' in conf


def test_render_widget_subathon_timer():
    html = _widget("subathon_timer", {"initial_s": 7200, "cap_s": "x", "subathon_autostart": True})
    assert 'data-spore-type="subathon_timer"' in html
    assert 'data-spore-subathon-initial="{{ w_initial_s|default(7200) }}"' in html
    assert 'data-spore-subathon-cap="{{ w_cap_s|default(0) }}"' in html
    assert 'data-spore-subathon-autostart="{{ w_subathon_autostart|default("true")|string|lower }}"' in html
    assert '<div class="spore-subathon-time"></div><div class="spore-subathon-added"></div>' in html
    assert {f[0] for f in tc._WIDGET_CONFIG_FIELDS["subathon_timer"]} <= tc._NON_STYLE_PROP_KEYS


def test_render_widget_minigames():
    trivia = _widget("trivia", {"show_board": False})
    assert 'data-spore-type="trivia"' in trivia and 'class="is-hidden ' in trivia
    assert 'data-spore-mg-board="{{ w_show_board|default("false")|string|lower }}"' in trivia
    assert '<div class="spore-trivia-q"></div><div class="spore-trivia-choices"></div><div class="spore-mg-foot"></div></div>' in trivia
    marble = _widget("marble_race", {"join_text": "Say !hop"})
    assert 'data-spore-marble-join="{{ w_join_text|default("Say !hop") }}"' in marble
    assert '<canvas class="spore-marble-canvas"></canvas>' in marble
    bars = _widget("bar_race", {})
    assert 'data-spore-bar-format="{{ w_value_format|default("{value}") }}"' in bars and '<div class="spore-bars"></div>' in bars
    for html in (trivia, marble, bars):
        assert '<div class="spore-mg-timer"><i></i></div>' in html
        assert html.split(">", 1)[0].count("style=") == 1
    for etype in ("trivia", "marble_race", "bar_race", "plinko"):
        assert {f[0] for f in tc._WIDGET_CONFIG_FIELDS[etype]} <= tc._NON_STYLE_PROP_KEYS


def test_render_widget_plinko():
    html = _widget("plinko", {"show_names": False, "peg_color": "#ff0000"})
    assert 'data-spore-type="plinko"' in html and 'class="is-hidden ' in html
    assert 'data-spore-plinko-names="{{ w_show_names|default("false")|string|lower }}"' in html
    assert 'data-spore-plinko-pegs="{{ w_peg_color|default("#ff0000") }}"' in html
    assert 'data-spore-mg-board="{{ w_show_board|default("true")|string|lower }}"' in html
    assert '<canvas class="spore-plinko-canvas"></canvas><div class="spore-mg-foot"></div></div>' in html
    assert '<div class="spore-mg-timer"><i></i></div>' in html


def test_render_widget_qa_card():
    html = _widget("qa_card", {"hide_empty": False, "empty_text": ""})
    assert 'data-spore-type="qa_card"' in html and 'class="is-empty ' in html
    assert 'data-spore-qa-hide-empty="{{ w_hide_empty|default("false")|string|lower }}"' in html
    assert 'data-spore-qa-empty="{{ w_empty_text|default("") }}"' in html
    assert '<div class="spore-qa-name"></div><div class="spore-qa-text"></div><div class="spore-qa-count"></div>' in html
    assert {f[0] for f in tc._WIDGET_CONFIG_FIELDS["qa_card"]} <= tc._NON_STYLE_PROP_KEYS


def test_render_widget_song_queue():
    html = _widget("song_queue", {"sq_title": "", "sq_rows": 5, "hide_empty": True})
    assert 'data-spore-type="song_queue"' in html and 'class="is-empty ' in html
    assert 'data-spore-sq-title="{{ w_sq_title|default("") }}"' in html
    assert 'data-spore-sq-rows="{{ w_sq_rows|default(5) }}"' in html
    assert 'data-spore-sq-hide-empty="{{ w_hide_empty|default("true")|string|lower }}"' in html
    assert '<div class="spore-sq-list"></div></div>' in html
    assert {f[0] for f in tc._WIDGET_CONFIG_FIELDS["song_queue"]} <= tc._NON_STYLE_PROP_KEYS


def test_render_widget_instant_replay():
    html = _widget("instant_replay", {"replay_label": "", "playback_rate": 0.5, "video_fit": "contain"})
    assert 'data-spore-type="instant_replay"' in html and 'class="is-hidden ' in html
    assert 'data-spore-replay-label="{{ w_replay_label|default("") }}"' in html
    assert 'data-spore-replay-rate="{{ w_playback_rate|default(0.5) }}"' in html
    assert 'data-spore-replay-fit="{{ w_video_fit|default("contain") }}"' in html
    assert '<video class="spore-replay-video" playsinline preload="auto"></video>' in html
    assert {f[0] for f in tc._WIDGET_CONFIG_FIELDS["instant_replay"]} <= tc._NON_STYLE_PROP_KEYS


def test_render_widget_shoutout_card():
    html = _widget("shoutout_card", {"so_seconds": 30, "show_clip": False})
    assert 'data-spore-type="shoutout_card"' in html and 'class="is-hidden ' in html
    assert 'data-spore-so-seconds="{{ w_so_seconds|default(30) }}"' in html
    assert 'data-spore-so-clip="{{ w_show_clip|default("false")|string|lower }}"' in html
    assert '<div class="spore-so-clip"></div></div>' in html
    assert html.split(">", 1)[0].count("style=") == 1
    assert {f[0] for f in tc._WIDGET_CONFIG_FIELDS["shoutout_card"]} <= tc._NON_STYLE_PROP_KEYS


def test_render_widget_leaderboard_and_credits():
    lb = _widget("leaderboard", {"metric": "subs", "period": "week", "first_color": "#ff0000"})
    assert 'data-spore-lb-metric="{{ w_metric|default("subs") }}"' in lb
    assert 'data-spore-lb-period="{{ w_period|default("week") }}"' in lb
    assert 'data-spore-lb-first="{{ w_first_color|default("#ff0000") }}"' in lb
    assert '<div class="spore-lb-rows"></div>' in lb
    cr = _widget("credits", {"loop": True, "auto_start": False, "credits_title": ""})
    assert 'data-spore-credits-loop="{{ w_loop|default("true")|string|lower }}"' in cr
    assert 'data-spore-credits-autostart="{{ w_auto_start|default("false")|string|lower }}"' in cr
    assert 'data-spore-credits-title="{{ w_credits_title|default("") }}"' in cr
    for html in (lb, cr):
        assert html.split(">", 1)[0].count("style=") == 1  # colours ride on data attributes, not a 2nd style
    for etype in ("leaderboard", "credits", "subathon_timer"):
        assert {f[0] for f in tc._WIDGET_CONFIG_FIELDS[etype]} <= tc._NON_STYLE_PROP_KEYS


def test_render_widget_train_meter():
    html = _widget("train_meter", {"train_title": "", "hide_when_idle": "off", "per_level": 4})
    assert 'data-spore-type="train_meter"' in html
    assert 'data-spore-train-hide-idle="{{ w_hide_when_idle|default("false")|string|lower }}"' in html
    assert 'data-spore-train-per-level="{{ w_per_level|default(4) }}"' in html
    assert '<span class="spore-train-title">{{ w_train_title|default("") }}</span>' in html  # empty title kept
    for part in ("spore-train-level", "spore-train-fill", "spore-train-count", "spore-train-time", "spore-train-timer-fill"):
        assert part in html
    keys = {f[0] for f in tc._WIDGET_CONFIG_FIELDS["train_meter"]}
    assert keys <= tc._NON_STYLE_PROP_KEYS


def test_render_widget_emote_rain():
    html = _widget("emote_rain", {"motion": "bounce", "emote_size": "x", "burst_emotes": "25\n1902"})
    assert 'class="spore-element spore-widget spore-emote_rain"' in html and 'data-spore-type="emote_rain"' in html
    assert 'data-spore-emote-motion="{{ w_motion|default("bounce") }}"' in html
    assert 'data-spore-emote-size="{{ w_emote_size|default(56) }}"' in html  # invalid number -> default
    assert 'data-spore-emote-per-message="{{ w_per_message|default(8) }}"' in html
    assert html.endswith("></div>")
    # Every prop is a Source Settings field and never leaks into inline CSS.
    keys = {f[0] for f in tc._WIDGET_CONFIG_FIELDS["emote_rain"]}
    assert keys == {"motion", "emote_size", "per_message", "burst_count", "emote_duration_s", "max_on_screen", "burst_emotes",
                    "rain_kick", "rain_7tv", "rain_bttv", "rain_ffz"}
    assert keys <= tc._NON_STYLE_PROP_KEYS
    # A block from before these settings only rains Twitch emotes, as it always did.
    for service in ("kick", "7tv", "bttv", "ffz"):
        assert f'data-spore-emote-{service}="{{{{ w_rain_{service}|default("false")|string|lower }}}}"' in html
    assert 'w_rain_7tv|default("true")' in _widget("emote_rain", {"rain_7tv": True})


def test_render_widget_archipelago_feed():
    html = _widget("archipelago_feed", {"ap_newest": "top", "ap_max_lines": "x", "ap_min_class": "bogus",
                                        "ap_show_chat": "on", "ap_self_color": "#123456", "ap_row_background": None})
    assert 'data-spore-type="archipelago_feed"' in html
    assert html.endswith('><div class="spore-ap-rows"></div></div>')
    assert 'data-spore-ap-newest="{{ w_ap_newest|default("top") }}"' in html
    assert 'data-spore-ap-max-lines="{{ w_ap_max_lines|default(10) }}"' in html  # invalid number -> default
    assert 'data-spore-ap-min-class="{{ w_ap_min_class|default("all") }}"' in html  # unknown option -> default
    assert 'data-spore-ap-show-chat="{{ w_ap_show_chat|default("true")|string|lower }}"' in html
    assert 'data-spore-ap-show-joins="{{ w_ap_show_joins|default("false")|string|lower }}"' in html
    assert 'data-spore-ap-self-color="{{ w_ap_self_color|default("#123456") }}"' in html
    assert 'data-spore-ap-row-background="{{ w_ap_row_background|default("") }}"' in html
    assert html.count("data-spore-ap-") == len(tc._AP_FIELDS)
    fields = tc._WIDGET_CONFIG_FIELDS["archipelago_feed"]
    assert [f[0] for f in fields] == [f[0] for f in tc._AP_FIELDS]
    assert ("ap_newest", "select", ["bottom", "top"]) in fields and ("ap_max_lines", "number") in fields
    keys = {f[0] for f in fields} | set(tc._AP_EDITOR_ONLY)
    assert keys <= tc._NON_STYLE_PROP_KEYS  # never leaks into the inline style as raw CSS
    css = dict(tc._css_kv({"ap_preset": "cards", "ap_row_gap": 4, "color": "#fff"}))
    assert css == {"color": "#fff"}


def test_archipelago_feed_source_settings_fields():
    out = []
    element = {"id": "feed", "type": "archipelago_feed",
               "props": {"ap_newest": "top", "ap_max_lines": 6, "ap_show_chat": True, "ap_min_class": "useful"},
               "source_settings_expose": {"ap_self_color": False}}
    tc._append_widget_config_fields(out, element, "feed")
    by_id = {row["id"]: row for row in out}
    assert by_id["feed_ap_newest"]["type"] == "select" and by_id["feed_ap_newest"]["options"] == ["bottom", "top"]
    assert by_id["feed_ap_newest"]["value"] == "top"
    assert by_id["feed_ap_max_lines"]["value"] == 6.0 and by_id["feed_ap_show_chat"]["value"] is True
    assert "feed_ap_self_color" not in by_id
    assert by_id["feed_ap_newest"]["label"] == "feed: Newest message at"
    assert by_id["feed_ap_show_chat"]["description"] == "Show chat (feed)."


def test_render_widget_wheel(fonts):
    html = _widget("wheel", {"spin_ms": "bad", "variance": "no", "result_font_family": "Renogare"},
                   wheel_segments=[{"label": "A"}, "junk", {"label": 5, "color": "#123456"}, {"chance": "3"}, {"chance": -1}])
    assert 'data-spore-wheel-ms="{{ w_spin_ms|default(4000) }}"' in html
    assert 'data-spore-wheel-variance="{{ w_variance|default("false")|string|lower }}"' in html
    assert 'data-spore-wheel-result-font="spore-el-w-result"' in _jinja(html)
    # A system font from Source Settings is used by name (PA3).
    assert 'data-spore-wheel-result-font="Courier New"' in _jinja(html, w_result_font_family="Courier New")
    segs = json.loads(_jinja(html.split('data-spore-wheel-segments="')[1].split('">')[0]).replace("&#34;", '"')
                      .replace("&quot;", '"'))
    assert segs == [{"label": "A", "color": "#a855f7"}, {"label": "5", "color": "#123456"},
                    {"label": "", "color": "#a855f7", "chance": 3}, {"label": "", "color": "#a855f7", "chance": 0.1}]
    default = _widget("wheel", {})
    assert "One" in default and "Two" in default


def test_render_widget_now_playing_qr_embed_stat():
    np = _widget("now_playing", {"show_art": False})
    assert 'data-spore-np-art="{{ w_show_art|default("false")|string|lower }}"' in np
    assert 'data-spore-np-title="{{ w_show_title|default("true")|string|lower }}"' in np
    qr = _widget("qr", {"text": "https://x"})
    assert 'data-spore-qr-text="{{ w_text|default("https://x") }}"' in qr
    emb = _widget("embed", {"scale": "x", "refresh_seconds": "y", "url": "https://e"})
    assert 'data-spore-embed-scale="{{ w_scale|default(1.0) }}"' in emb
    assert 'data-spore-embed-refresh="{{ w_refresh_seconds|default(0) }}"' in emb
    assert 'sandbox="allow-scripts allow-same-origin allow-popups"' in emb
    emb2 = _widget("embed", {"scale": "2", "refresh_seconds": "30"})
    assert "default(2.0)" in emb2 and "default(30)" in emb2
    stat = _widget("stat_card", {"label": "Subs"})
    assert 'data-spore-stat-label="{{ w_label|default("Subs") }}"' in stat


def test_render_widget_poll():
    html = _widget("poll", {"rotator_enabled": "off", "show_rank": True, "max_items": "4"})
    assert 'data-spore-poll-rotator="{{ w_rotator_enabled|default("false")|string|lower }}"' in html
    assert 'data-spore-poll-rank="{{ w_show_rank|default("true")|string|lower }}"' in html
    assert 'data-spore-poll-max="{{ w_max_items|default(4) }}"' in html
    assert 'data-spore-poll-dim="{{ w_dim_losers|default("true")|string|lower }}"' in html
    assert html.endswith("</div>")
    rendered = _jinja(html)
    assert 'data-spore-poll-layout="vertical"' in rendered


# ---------------------------------------------------------------- _render_element per type

def _el(etype, props=None, **extra):
    el = {"id": "e1", "type": etype, "position": {"x": 1, "y": 2}, "size": {"w": 30, "h": 40},
          "props": props or {}}
    el.update(extra)
    return el


def test_render_text_counter_data_display():
    html = tc._render_element(_el("text", {"text": "Hello"}))
    assert html.endswith('data-spore-type="text" data-spore-text-mode="static">'
                         '{{ e1Text|default("Hello")|spore_text if "spore_text" is filter '
                         'else e1Text|default("Hello")|safe }}</div>')
    c = tc._render_element(_el("counter", counter={"format": "{value} pts", "initial_value": 2}))
    assert 'data-spore-text-mode="counter"' in c
    assert _jinja(c).endswith(">2 pts</div>")
    d = tc._render_element(_el("data_display", data_display={"default_text": "?"}))
    assert _jinja(d, e1_format="{value} bits").endswith(">?</div>")
    hidden = tc._render_element(_el("text", start_hidden=True))
    assert ' data-spore-hidden="true" ' in hidden


def test_counter_first_paint_never_shows_raw_tokens():
    # The page prints the counter's format from Source Settings with its start value filled
    # in: a saved counter waits for the database before the script repaints it.
    c = tc._render_element(_el("counter", counter={"format": "{value}/{max}", "initial_value": 3,
                                                   "max": 75.0, "min": 0, "persist": True}))
    assert _jinja(c).endswith(">3/75</div>")
    assert _jinja(c, e1_format="{value} of {max} (from {min})").endswith(">3 of 75 (from 0)</div>")
    goals = tc._render_element(_el("counter", counter={"format": "{value}/{max}", "progressive": True,
                                                       "goals": [10, 20], "initial_value": 15}))
    assert _jinja(goals, e1_format="{value}/{max}").endswith(">15/20</div>")
    sc = _jinja(tc._render_element(_el("counter", {"scroll": True}, counter={"format": "{value}/{max}", "max": 5})),
                e1_format="{value}/{max}")
    assert "{value}" not in sc and "0/5" in sc


def test_render_text_hidden_flag():
    hidden = tc._render_element(_el("text", start_hidden=True))
    assert ' data-spore-hidden="true" ' in hidden


def test_render_image_static_and_counter():
    html = tc._render_element(_el("image", {"src": "/a.png"}))
    assert '<img id="e1"' in html and 'src="{{ e1Src|default("/a.png") }}"' in html
    html = tc._render_element(_el("image", {"src": "/p.png"}, src_var="Custom"))
    assert "{{ Custom|default" in html
    html = tc._render_element(_el("image", {"src": "/fallback.png"}, src_mode="from_counter",
                                  counter_src={"counter_id": "c 1"}))
    assert 'data-spore-src-mode="counter" data-spore-counter-id="c_1"' in html
    assert 'src="{{ e1_counter_default_src|default("/fallback.png") }}"' in html
    html = tc._render_element(_el("image", {}, src_mode="from_counter", counter_src="bad"))
    assert 'data-spore-counter-id="el"' in html


def test_image_without_a_file_draws_nothing():
    # CV15: an Image block with no file rendered src="" and the browser drew a broken-image
    # frame in the overlay, where the canvas shows nothing. A stylesheet rule hides it while
    # its src is empty (also when the counter-image runtime clears it), never once set.
    model = {"template_name": "t", "alert_system": "instant", "elements": [
        {"id": "pic", "type": "image", "props": {"src": ""}},
    ]}
    html_text, _cfg = tc.compile_model(model)
    out = _jinja(html_text, DesignWidth=800, DesignHeight=200)
    assert 'id="pic"' in out and 'src=""' in out
    # The generated block (the boilerplate's own base styles come first, with the same id).
    styles = out.rsplit('<style id="spore-studio-styles">', 1)[1].split("</style>", 1)[0]
    assert 'img.spore-element[data-spore-type="image"][src=""]' in styles
    assert 'img.spore-element[data-spore-type="image"]:not([src]) { visibility: hidden; }' in styles
    # A file set in Source Settings shows as usual (the rule only matches an empty src).
    assert 'src="/x.png"' in _jinja(html_text, picSrc="/x.png", DesignWidth=800, DesignHeight=200)
    # Templates without an Image block don't get the rule.
    plain, _ = tc.compile_model({"template_name": "t", "alert_system": "instant", "elements": [
        {"id": "t1", "type": "text", "props": {"text": "Hi"}}]})
    assert tc.EMPTY_IMAGE_CSS not in plain


def test_render_video_variants():
    html = tc._render_element(_el("video", {"src": "/v.mp4", "autoplay": True, "loop": True,
                                            "audio_src": "/a.mp3", "audio_volume": 0.5}))
    out = _jinja(html)
    assert '<video class="spore-video-visual" data-spore-type="video" autoplay loop muted playsinline>' in out
    assert '<source src="{{ e1Src|default("/v.mp4") }}">' in html
    assert '<audio id="e1_sporeAudio"' in out and 'data-spore-audio-volume="0.5"' in out
    assert '{{ e1AudioSrc|default("/a.mp3") }}' in html
    # PA6: every exported video field drives the markup.
    out = _jinja(html, e1_muted=False, e1_loop=False, e1_audio_volume=0.2, e1_audio_fade_in_ms=300)
    assert 'data-spore-type="video" autoplay playsinline>' in out
    assert 'data-spore-audio-volume="0.2" data-spore-audio-fade-in="300"' in out
    out = _jinja(html, e1_visual_kind="image")
    assert '<img class="spore-video-visual" src="/v.mp4"' in out and "<video" not in out
    assert 'data-spore-visual-kind="image"' in out
    gif = tc._render_element(_el("video", {"visual_kind": "IMAGE", "muted": False, "src": "/g.gif"}))
    assert '<img class="spore-video-visual" src="{{ e1Src|default("/g.gif") }}"' in gif
    assert 'data-spore-visual-kind="image"' in _jinja(gif)
    assert "<video" in _jinja(gif, e1_visual_kind="video")
    odd = _jinja(tc._render_element(_el("video", {"visual_kind": "hologram", "muted": False})))
    assert 'data-spore-visual-kind="video"' in odd and " muted " not in odd
    # Not exposed: baked in, no template syntax.
    off = tc._render_element(_el("video", {"autoplay": False, "muted": True},
                                 source_settings_expose={"autoplay": False, "muted": False, "loop": False,
                                                         "visual_kind": False, "audio_volume": False}))
    assert 'data-spore-type="video" muted playsinline>' in off and 'data-spore-visual-kind="video"' in off
    assert 'data-spore-audio-volume="1.0"' in off


def test_render_audio():
    html = tc._render_element(_el("audio", {"src": "/s.mp3", "volume": 0.3, "fade_in_ms": 100}))
    assert html.startswith('<audio id="e1" class="spore-element" data-spore-anim-in')
    assert 'data-spore-audio-volume="0.3" data-spore-audio-fade-in="100"' in _jinja(html)
    assert "style=" not in html
    out = _jinja(html, e1_volume=0.7, e1_fade_in_ms=0, e1_fade_out_ms=250)
    assert ('data-spore-audio-volume="0.7" data-spore-audio-fade-in="0" '
            'data-spore-audio-fade-out="250"') in out


def test_render_progress_bar():
    html = tc._render_element(_el("progress_bar", {"border_radius": "x", "border_width": "y",
                                                   "fill_animation_duration_ms": "z"},
                                  progress_source={"counter_id": "c", "max_kind": "bogus"}))
    out = _jinja(html)
    assert ('data-spore-counter-id="c" data-spore-max-kind="fixed" data-spore-near-goal-threshold="90" '
            'data-spore-near-goal-effect="none">') in out
    assert "border-radius:8px" in out and "border:0px solid" in out
    assert "{{ e1_fill_animation_duration_ms|default(500) }}ms" in html
    html = tc._render_element(_el("progress_bar", {"border_width": 2, "border_color": "#f00"},
                                  progress_source={"max_kind": "counter", "max_counter_id": "goal"}))
    assert 'data-spore-max-counter-id="goal"' in html
    assert "border:2px solid #f00;" in _jinja(html)
    # PA6: radius, border width and the near-goal / max kind values follow Source Settings.
    out = _jinja(html, e1_border_width=5, e1_border_radius=3, e1_near_goal_threshold=75,
                 e1_near_goal_effect="pulse", e1_max_kind="fixed")
    assert "border:5px solid #f00;" in out and out.count("border-radius:3px") == 2
    assert 'data-spore-max-kind="fixed"' in out and 'data-spore-near-goal-threshold="75"' in out
    assert 'data-spore-near-goal-effect="pulse"' in out
    baked = tc._render_element(_el("progress_bar", {"border_width": 0, "border_radius": 4},
                                   source_settings_expose={"border_width": False, "border_radius": False}))
    assert "border:" not in baked and "border-radius:4px" in baked
    html = tc._render_element(_el("progress_bar", {}, progress_source={"max_kind": "counter"}))
    assert 'data-spore-max-counter-id="el"' in html
    rendered = _jinja(tc._render_element(_el("progress_bar", {"track_color": "#111", "fill_color": "#222"})))
    assert "background:#111;" in rendered and "background:#222;" in rendered


def test_render_shape():
    assert "border-radius:50%;" in _jinja(tc._render_element(_el("shape", {"shape_kind": "ELLIPSE"})))
    rect = tc._render_element(_el("shape", {"border_radius": "6.4"}))
    assert "border-radius:6px;" in _jinja(rect)
    # PA6: the Source Settings radius wins over the designed one; kind follows Source Settings.
    assert "border-radius:20px;" in _jinja(rect, e1_border_radius=20)
    out = _jinja(rect, e1_shape_kind="ellipse")
    assert "border-radius:50%;" in out and 'data-spore-shape-kind="ellipse"' in out
    plain = _jinja(tc._render_element(_el("shape", {"shape_kind": "star", "border_radius": "x"})))
    assert 'data-spore-shape-kind="rectangle"' in plain and "border-radius:" not in plain.split("style=")[1].split('"')[1]
    # Only the radius exposed: the inline radius is dropped so the #eid rule applies.
    only_radius = tc._render_element(_el("shape", {"border_radius": 9}, source_settings_expose={"shape_kind": False}))
    assert "border-radius" not in only_radius
    baked = tc._render_element(_el("shape", {"border_radius": 9},
                                   source_settings_expose={"shape_kind": False, "border_radius": False}))
    assert "border-radius: 9px" in baked and "{%" not in baked


def test_render_divider():
    h = _jinja(tc._render_element(_el("divider", {"thickness": 0})))
    assert 'data-spore-orientation="horizontal"' in h and "height:1px;width:100%;" in h
    v = tc._render_element(_el("divider", {"orientation": "Vertical", "thickness": "x", "color": "#abc"}))
    assert "background:#abc;width:2px;height:100%;" in _jinja(v)
    # PA6 / PA7: colour, thickness and orientation follow Source Settings.
    out = _jinja(v, e1_color="#123456", e1_thickness=6, e1_orientation="horizontal")
    assert "background:#123456;height:6px;width:100%;" in out and 'data-spore-orientation="horizontal"' in out
    bad = _jinja(tc._render_element(_el("divider", {"orientation": "diagonal"})))
    assert 'data-spore-orientation="horizontal"' in bad
    baked = tc._render_element(_el("divider", {"color": "#abc"}, source_settings_expose={
        "color": False, "thickness": False, "orientation": False}))
    assert "background:#abc;height:2px;width:100%;" in baked and "{{" not in baked


def test_render_gradient():
    html = tc._render_element(_el("gradient", {"gradient_kind": "radial"}))
    assert "background:radial-gradient(circle," in _jinja(html) and 'data-spore-type="gradient"' in html
    out = _jinja(html, e1_gradient_kind="linear", e1_angle=45)
    assert "background:linear-gradient(45deg, #a855f7 0%, #1e293b 100%);" in out
    baked = tc._render_element(_el("gradient", {"angle": 10}, source_settings_expose={
        "gradient_kind": False, "angle": False}))
    assert "background:linear-gradient(10deg, #a855f7 0%, #1e293b 100%);" in baked


def test_text_shows_tags_it_does_not_know_as_typed():
    from modules.spore_studio.text_format import format_text

    env = jinja2.Environment(autoescape=True)
    env.filters["spore_text"] = format_text

    def body(element, **values):
        return re.search(r">(.*)</div>$", env.from_string(tc._render_element(element)).render(**values)).group(1)

    assert body(_el("text", {"text": "I <3 you"})) == "I &lt;3 you"
    assert body(_el("text", {"text": "<b>Hi</b> <!-- x"})) == "<b>Hi</b> &lt;!-- x"
    # A text typed in Source Settings follows the same rules.
    assert body(_el("text", {"text": "x"}), e1Text="<i>a</i></div>") == "<i>a</i>&lt;/div&gt;"
    # Counters and data displays only ever show plain text, like after their first update.
    assert body(_el("counter", counter={"format": "<b>{value}</b>", "initial_value": 2})) == "&lt;b&gt;2&lt;/b&gt;"
    assert body(_el("data_display", data_display={"default_text": "<none>"})) == "&lt;none&gt;"


def test_cleared_texts_stay_cleared():
    def attr(etype, key, name):
        rendered = _jinja(tc._render_element(_el(etype, {key: ""})))
        return re.search(name + '="([^"]*)"', rendered).group(1)

    assert attr("live_chart", "value_format", "data-spore-chart-format") == ""
    assert attr("qa_card", "qa_name_format", "data-spore-qa-name-format") == ""
    assert attr("shoutout_card", "so_sub", "data-spore-so-sub") == ""
    assert attr("poll", "background_color", "data-spore-poll-bg") == ""
    assert 'data-spore-so-sub="Last seen playing {game}"' in _jinja(tc._render_element(_el("shoutout_card")))


def test_render_marquee_and_scrolling_counter():
    html = tc._render_element(_el("marquee", {"text": "News", "speed": 0, "direction": "RIGHT", "gap": -5}))
    out = _jinja(html)
    assert 'data-spore-type="marquee"' in out and 'data-spore-marquee-speed="1"' in out
    assert 'data-spore-marquee-direction="right"' in out and 'data-spore-marquee-gap="0"' in out
    assert html.count('{{ e1Text|default("News")|spore_text if "spore_text" is filter ') == 2
    # PA7: speed, direction and gap follow Source Settings.
    out = _jinja(html, e1_speed=20, e1_direction="left", e1_gap=12)
    assert "--spore-marquee-duration:20s" in out and 'data-spore-marquee-direction="left"' in out
    assert "--spore-marquee-gap:12px" in out
    bad = _jinja(tc._render_element(_el("marquee", {"speed": "x", "direction": "up", "gap": "y"})))
    assert 'speed="8"' in bad and 'direction="left"' in bad and 'gap="48"' in bad
    sc = tc._render_element(_el("counter", {"scroll": True}, counter={"initial_value": 9}))
    assert 'data-spore-type="counter"' in sc and "spore-marquee" in sc and "e1_format" in sc


def test_source_settings_of_the_newer_clock_and_timer_settings():
    def rows(etype, props, **extra):
        out = []
        tc._append_layout_config_fields(out, {"id": "b", "type": etype, "props": props, **extra}, "b", etype)
        return {r["id"]: r for r in out}

    assert rows("clock", {"timezone": "named", "timezone_name": "Asia/Tokyo"})["b_timezone_name"]["value"] == "Asia/Tokyo"
    assert "b_timezone_name" not in rows("clock", {"timezone": "utc", "timezone_name": "Asia/Tokyo"})
    timer = {"mode": "to_time", "until_time": "19:00", "at_zero": "text", "zero_text": "Live", "remember": True}
    model = {"template_name": "x", "elements": [_el("timer", timer)]}
    fields = {r["id"]: r for r in tc._derived_json_config(model)["elements"] if r.get("id")}
    assert fields["e1_mode"]["type"] == "select" and fields["e1_mode"]["options"] == ["count_down", "count_up", "to_time", "to_date"]
    assert (fields["e1_until_time"]["value"], fields["e1_at_zero"]["value"], fields["e1_remember"]["value"]) == ("19:00", "text", True)
    assert "e1_until_date" not in fields, "only what the timer has"
    model["elements"][0]["source_settings_expose"] = {"until_time": False}
    assert "e1_until_time" not in {r.get("id") for r in tc._derived_json_config(model)["elements"]}


def test_render_clock_and_timer():
    clock = tc._render_element(_el("clock", {"timezone": "OFFSET", "timezone_offset_minutes": "60"}))
    assert 'data-spore-clock-tz="offset" data-spore-clock-offset="60"' in clock
    assert '{{ e1_format|default("HH:mm:ss") }}' in clock
    clock = tc._render_element(_el("clock", {"timezone": "moon", "timezone_offset_minutes": "x"}))
    assert 'data-spore-clock-tz="local" data-spore-clock-offset="0"' in clock
    timer = tc._render_element(_el("timer", {"mode": "count_up", "limit_seconds": 90, "auto_start": False,
                                             "format": "{m}m"}))
    rendered = _jinja(timer)
    assert 'data-spore-timer-mode="count_up"' in rendered
    assert 'data-spore-timer-limit="90"' in rendered and 'data-spore-timer-start="300"' in rendered
    assert 'data-spore-timer-autostart="false"' in rendered and 'data-spore-timer-format="{m}m"' in rendered
    assert 'data-spore-timer-autostart="true"' in _jinja(timer, e1_auto_start=True)  # PA1


def test_render_container_and_widget_dispatch():
    html = tc._render_element({"id": "box"}, children_inner_markup="<p>kid</p>")
    assert html.endswith('data-spore-type="container"><p>kid</p></div>')
    assert "spore-widget spore-qr" in tc._render_element(_el("qr"))


def test_render_element_accessible_after_jinja(fonts):
    """Every block type renders through Jinja without leaving template syntax behind."""
    for etype in ("text", "counter", "data_display", "marquee", "image", "video", "audio", "progress_bar",
                  "shape", "divider", "gradient", "clock", "timer", "list", "confetti", "wheel",
                  "now_playing", "qr", "embed", "stat_card", "poll", "container", "emote_rain", "train_meter", "leaderboard", "credits"):
        out = _jinja(tc._render_element(_el(etype, {"text": "x"})))
        assert "{{" not in out and "{%" not in out, etype
        assert 'id="e1"' in out, etype


def test_expose_field():
    assert tc._expose_field({}, "x") is True
    assert tc._expose_field({"source_settings_expose": "bad"}, "x") is True
    assert tc._expose_field({"source_settings_expose": {"y": False}}, "x") is True
    assert tc._expose_field({"source_settings_expose": {"x": 0}}, "x") is False


def test_render_widget_live_chart():
    html = _widget("live_chart", {"chart_style": "bars", "window_s": 60, "value_format": "{value} bpm", "y_min": 40})
    assert 'data-spore-type="live_chart"' in html
    assert 'data-spore-chart-style="{{ w_chart_style|default("bars") }}"' in html
    assert 'data-spore-chart-window="{{ w_window_s|default(60) }}"' in html
    assert 'data-spore-chart-format="{{ w_value_format|default("{value} bpm") }}"' in html
    assert 'data-spore-chart-ymin="{{ w_y_min|default("40") }}"' in html
    assert 'data-spore-chart-ymax="{{ w_y_max|default("") }}"' in html
    assert '<path class="spore-chart-area" d=""></path><path class="spore-chart-line" d=""></path></svg>' in html
    assert 'data-spore-chart-style="{{ w_chart_style|default("area") }}"' in _widget("live_chart", {"chart_style": "pie"})
    assert {f[0] for f in tc._WIDGET_CONFIG_FIELDS["live_chart"]} <= tc._NON_STYLE_PROP_KEYS


def test_render_widget_cam_frame():
    html = _widget("cam_frame", {"frame_style": "gradient", "frame_width": 12, "frame_label": "Steve"})
    assert 'data-spore-type="cam_frame"' in html
    assert 'data-spore-frame-style="{{ w_frame_style|default("gradient") }}"' in html
    assert '--frame-w:{{ w_frame_width|default(12) }}px;' in html
    assert '--frame-react:{{ w_react_color|default("#facc15") }};' in html
    assert '<div class="spore-frame-label">{{ w_frame_label|default("Steve") }}</div>' in html
    assert 'data-spore-frame-style="{{ w_frame_style|default("neon") }}"' in _widget("cam_frame", {"frame_style": "x"})
    assert {f[0] for f in tc._WIDGET_CONFIG_FIELDS["cam_frame"]} <= tc._NON_STYLE_PROP_KEYS


def test_render_widget_viewer_queue_and_ad_countdown():
    vq = _widget("viewer_queue", {"vq_rows": 5, "show_notes": False})
    assert 'data-spore-type="viewer_queue"' in vq and 'class="is-closed ' in vq
    assert 'data-spore-vq-rows="{{ w_vq_rows|default(5) }}"' in vq
    assert 'data-spore-vq-notes="{{ w_show_notes|default("false")|string|lower }}"' in vq
    assert 'data-spore-vq-empty="{{ w_empty_text|default("Type {command} to get in line") }}"' in vq
    assert '<div class="spore-vq-playing"></div><div class="spore-vq-list"></div><div class="spore-vq-foot"></div></div>' in vq
    ad = _widget("ad_countdown", {"show_bar": False})
    assert 'data-spore-type="ad_countdown"' in ad and 'class="is-idle ' in ad
    assert 'data-spore-ad-warn="{{ w_warn_format|default("Ad break in {time}") }}"' in ad
    assert 'data-spore-ad-bar="{{ w_show_bar|default("false")|string|lower }}"' in ad
    for etype in ("viewer_queue", "ad_countdown"):
        assert {f[0] for f in tc._WIDGET_CONFIG_FIELDS[etype]} <= tc._NON_STYLE_PROP_KEYS


# ---------------------------------------------------------------------------
# Scaled blocks (ui_scale)
# ---------------------------------------------------------------------------


def _scaled_html(*elements):
    model = {
        "template_name": "scaled", "alert_system": "queue", "design": {"width": 800, "height": 400},
        "elements": [
            {"id": f"el{i}", "type": kind, "position": {"x": 0, "y": 0}, "size": {"w": 100, "h": 50},
             "props": {"font_size": 20}, **extra}
            for i, (kind, extra) in enumerate(elements)
        ],
        "advanced_js": "",
    }
    return tc.compile_model(model)[0]


def test_unscaled_overlays_compile_as_before():
    plain = _scaled_html(("now_playing", {}), ("text", {}))
    assert "--spore-k" not in plain
    assert _scaled_html(("now_playing", {"ui_scale": 1}), ("text", {"ui_scale": 2})) == plain


def test_a_scaled_widget_scales_its_fixed_pixels_only_for_itself():
    out = _scaled_html(("now_playing", {"ui_scale": 1.5}), ("stat_card", {}))
    assert out.count("--spore-k: 1.5") == 1
    assert "width: calc(56px * var(--spore-k, 1)); height: calc(56px * var(--spore-k, 1))" in out


@pytest.mark.parametrize("bad", ["2", "1;}</style><script>", None, True, 0, -1, 1e9, float("nan"), float("inf"), [2]])
def test_an_unusable_scale_from_an_imported_overlay_is_ignored(bad):
    assert "--spore-k" not in _scaled_html(("now_playing", {"ui_scale": bad}))
