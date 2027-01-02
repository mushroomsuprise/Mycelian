# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""modules/spore_studio/block_style.py: text effect, shadow, fit, rotation, long texts, number
format and slides, and that a block without them compiles to the page it always was."""

import copy
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest
from jinja2.sandbox import SandboxedEnvironment

from modules.spore_studio import block_style as bs
from modules.spore_studio.spore_data_codegen import compile_spore_data_features, load_data_runtime_js
from modules.spore_studio.template_codegen import compile_model, source_settings_field_targets
from modules.spore_studio.text_format import format_text

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "assets/default_assets/spore_studio/block_style.js"

NUMBERS = [
    0, 7, 1234, 1234567, -1234567, 1234.5, 0.1 + 0.2, 1.005, 2.5, 999.995, -0.004, 1e20, 1e21, 1e-7, 75.0, "1234", "1234.50",
    "007", "1,234", "Ann", "", " 42 ", "-5", "12345678901234567890", True,
]


def block(etype="text", **kw):
    props = kw.pop("props", {})
    return {"id": kw.pop("id", "b"), "type": etype, "position": {"x": 0, "y": 0}, "size": {"w": 200, "h": 50}, "props": props, **kw}


def page(*elements, **values):
    """The compiled page, rendered with Source Settings ``values``, and the block tags by id."""
    model = {"template_name": "zz", "alert_system": "queue", "design": {"width": 800, "height": 400}, "elements": list(elements)}
    html, config = compile_model(copy.deepcopy(model))
    env = SandboxedEnvironment(autoescape=True)
    env.filters["spore_text"] = format_text
    out = env.from_string(html).render(**values)
    return out, config


def tag(html, eid="b"):
    return re.search(rf'<[a-z]+ id="{eid}"[^>]*>', html).group(0)


def rules(html, eid="b"):
    return " ".join(re.findall(rf"#{eid}[^{{}}]*\{{[^}}]*\}}", html))


# ------------------------------------------------------------------ old overlays


def _neutral(monkeypatch):
    monkeypatch.setattr(bs, "block_attrs", lambda element, bound: "")
    monkeypatch.setattr(bs, "inline_declarations", lambda element: [])
    monkeypatch.setattr(bs, "style_rules", lambda *a: "")
    monkeypatch.setattr(bs, "config_fields", lambda *a: [])
    monkeypatch.setattr(bs, "draws_new_border", lambda element: False)


SHIPPED = ("archipelago", "be_right_back", "bitcounter", "giveaway", "hype_cup", "poll", "predictions", "splits", "starting_soon",
           "steam_achievements", "stream_ending", "subcounter")


@pytest.mark.parametrize("name", SHIPPED)
def test_shipped_overlays_compile_as_before(name, monkeypatch):
    """None of them has these settings, so nothing of block_style reaches their page or fields."""
    model = json.loads((ROOT / f"templates/_spore/{name}.spore.json").read_text(encoding="utf-8"))
    now = compile_model(copy.deepcopy(model))
    _neutral(monkeypatch)
    assert compile_model(copy.deepcopy(model)) == now


def test_old_blocks_of_every_type_compile_as_before(monkeypatch):
    """Blocks made before these settings, with plain styles and a border that never showed."""
    fixture = json.loads((ROOT / "tests/js/fixtures/studio_api.json").read_text(encoding="utf-8"))
    types = sorted(set(fixture["style_rules"]["exportable_keys"]) - {"*"} | {"container", "stat_card", "counter"})
    props = {"color": "#fff", "background_color": "#000", "font_size": 20, "border_width": 4, "opacity": 0.5, "text": "a\nb"}
    elements = [block(t, id=f"{t}_1", props=dict(props)) for t in types if t not in bs._SELF_HIDING_TYPES]
    model = {"template_name": "zz", "alert_system": "queue", "design": {"width": 800, "height": 400}, "elements": elements}
    now = compile_model(copy.deepcopy(model))
    _neutral(monkeypatch)
    assert compile_model(copy.deepcopy(model)) == now


# ------------------------------------------------------------------ text effect and shadow


def test_text_effect_attribute_and_values():
    html, config = page(block(props={"text": "x", "text_effect": "outline", "text_effect_color": "#123456", "text_effect_strength": 2}))
    assert 'data-spore-text-effect="outline"' in tag(html)
    assert "--spore-tx: 2px" in rules(html) and "--spore-tx-color: #123456" in rules(html)
    assert '[data-spore-text-effect="outline"] { text-shadow:' in html
    ids = {row.get("id"): row for row in config["elements"]}
    assert ids["b_text_effect"]["options"] == ["none", "shadow", "outline", "glow"]
    assert ids["b_text_effect_strength"]["value"] == 2


def test_source_settings_change_the_effect():
    element = block(props={"text": "x", "text_effect": "outline", "text_effect_color": "#123456", "text_effect_strength": 2})
    html, _ = page(element, b_text_effect="glow", b_text_effect_color="red", b_text_effect_strength=9)
    assert 'data-spore-text-effect="glow"' in tag(html)
    assert "--spore-tx: 9px" in rules(html) and "--spore-tx-color: red" in rules(html)


def test_effect_without_a_strength_follows_the_blocks_scale():
    html, _ = page(block(props={"text": "x", "text_effect": "shadow", "shadow": "glow"}, ui_scale=2))
    assert "--spore-tx: 6px" in rules(html) and "--spore-bs: 24px" in rules(html)
    assert "--spore-tx-color: initial" in rules(html), "a color of a block around it isn't taken over"


def test_bad_values_never_reach_the_style_sheet():
    evil = "red; } body { display: none } </style><script>alert(1)</script>{{ 7*7 }}"
    html, _ = page(block(props={"text": "x", "text_effect": "glow", "text_effect_color": evil, "shadow": "x{{1}}", "shadow_color": evil,
                                "text_effect_strength": "{{ 7*7 }}", "text_fit": "<b>", "num_separator": "{{1}}"}, rotation="{{ 7*7 }}"))
    assert "<script>alert" not in html and "</style><script" not in html and "display: none }" not in rules(html)
    assert "--spore-tx-color: initial" in rules(html) and "--spore-tx: 3px" in rules(html)
    assert "data-spore-shadow=" not in tag(html) and "rotate" not in tag(html) and "data-spore-text-fit" not in tag(html)


def test_archipelago_keeps_its_own_text_effect():
    html, _ = page(block("archipelago_feed", props={"text_effect": "glow"}))
    assert "data-spore-text-effect" not in tag(html)


def test_a_picture_shadow_follows_the_picture():
    html, _ = page(block("image", props={"src": "a.png", "shadow": "shadow"}), block("container", id="c", props={"shadow": "shadow"}))
    assert 'data-spore-shadow-on="picture"' in tag(html)
    assert "data-spore-shadow-on" not in tag(html, "c")
    assert "@keyframes sporeBlurIn { from { opacity: 0; filter: var(--spore-fx, ) blur(14px)" in html


# ------------------------------------------------------------------ box


def test_an_own_opacity_doesnt_bring_back_a_block_that_hid_itself():
    html, _ = page(block("train_meter", props={"opacity": 0.5}), block("qa_card", id="q", props={"opacity": 0.5}))
    assert "#b.is-idle" in html and "opacity: 0 !important" in rules(html)
    assert html.rindex("@keyframes sporeQaIn") > html.index("@keyframes sporeQaIn"), "the later one counts"


def test_a_widget_border_shows_only_on_blocks_marked_for_it():
    props = {"border_width": 3}
    assert "border-style: solid" in tag(page(block("list", props=props, border_inside=True))[0])
    assert "border-style" not in tag(page(block("list", props=props))[0]), "a width left in an old overlay"
    assert "border-style" not in tag(page(block("song_queue", props=props, border_inside=True))[0]), "it has a side line of its own"


# ------------------------------------------------------------------ fit


def test_picture_and_video_fit():
    html, config = page(
        block("image", props={"src": "a.png", "object_fit": "contain"}),
        block("video", id="v", props={"src": "a.mp4", "object_fit": "fill", "object_position": "left top"}),
        block("video", id="w", props={"src": "a.mp4", "object_position": "left top"}),
    )
    assert "object-fit: contain" in rules(html)
    assert "#v > .spore-video-visual { object-fit: inherit; object-position: inherit; }" in html
    assert "#w > .spore-video-visual { object-position: inherit; }" in html, "without a fit a video still covers its block"
    assert {"b_object_fit", "v_object_fit", "v_object_position"} <= {row.get("id") for row in config["elements"]}


# ------------------------------------------------------------------ rotation


@pytest.mark.parametrize("given,want", [
    (None, 0), (0, 0), ("", 0), ("x", 0), (True, 0), (15, 15), ("15", 15), (375, 15), (-15, -15), (270, -90), (180, 180), (-180, 180),
    (360, 0), (12.345, 12.35), (float("nan"), 0), (float("inf"), 0),
])
def test_rotation(given, want):
    assert bs.rotation({"rotation": given}) == pytest.approx(want)


def test_rotation_is_written_for_the_animations_too():
    html, _ = page(block(rotation=-12.5))
    assert "transform: rotate(-12.5deg); --spore-tf: rotate(-12.5deg)" in tag(html)
    assert 'data-spore-rotate="-12.5"' in tag(html)


# ------------------------------------------------------------------ long texts and line breaks


def test_long_texts():
    assert 'data-spore-text-fit="shrink"' in tag(page(block(props={"text": "x", "text_fit": "shrink"}))[0])
    assert 'data-spore-text-fit="wrap"' in tag(page(block(props={"text": "x", "text_fit": "shrink"}), b_text_fit="wrap")[0])
    scrolling = block("counter", props={"text_fit": "shrink", "scroll": True}, counter={})
    assert "data-spore-text-fit" not in tag(page(scrolling)[0]), "a scrolling text is never too long"
    assert "data-spore-text-fit" not in tag(page(block("clock", props={"text_fit": "cut"}))[0])


def test_line_breaks():
    html, config = page(block(props={"text": "a\nb", "line_breaks": True}))
    assert "white-space: pre-line" in rules(html)
    field = next(row for row in config["elements"] if row.get("id") == "bText")
    assert field["type"] == "textarea"
    html, config = page(block(props={"text": "a\nb"}))
    assert "pre-line" not in rules(html)
    assert next(row for row in config["elements"] if row.get("id") == "bText")["type"] == "text"


# ------------------------------------------------------------------ numbers


@pytest.mark.parametrize("value,decimals,separator,want", [
    (1234567.5, None, "", "1234567.5"), (1234567.5, 2, "comma", "1,234,567.50"), (1234567.5, 0, "dot", "1.234.568"),
    (1234.5, 1, "dot", "1.234,5"), (1234.5, None, "space", "1\u00a0234,5"), (1234, None, "apostrophe", "1'234"),
    (1.005, 2, "", "1.01"), (999.995, 2, "", "1000.00"), (-0.004, 2, "", "0.00"), (999, None, "comma", "999"),
    ("Ann", 2, "comma", "Ann"), ("1,234", 2, "comma", "1,234"), ("007", 0, "comma", "007"), (None, 2, "comma", ""),
])
def test_format_number(value, decimals, separator, want):
    assert bs.format_number(value, decimals, separator) == want


def test_a_counter_starts_with_its_number_format():
    element = block("counter", props={"num_decimals": 1, "num_separator": "comma"},
                    counter={"format": "{value} of {max}", "initial_value": 1234, "max": 50000})
    html, _ = page(element)
    assert re.search(r'id="b"[^>]*>1,234\.0 of 50,000\.0</div>', html)
    assert 'data-spore-num-decimals="1"' in tag(html) and 'data-spore-num-separator="comma"' in tag(html)
    assert 'data-spore-num-decimals=""' in tag(page(element, b_num_decimals="")[0])


def test_text_on_a_progress_bar():
    element = block("progress_bar", props={"bar_text": '{value} "of" {max}', "num_separator": "comma"})
    html, config = page(element)
    assert 'data-spore-bar-text="{value} &#34;of&#34; {max}"' in tag(html)
    assert '<div class="spore-progress-text"></div></div>' in html
    assert "b_bar_text" in {row.get("id") for row in config["elements"]}
    assert "spore-progress-text" not in page(block("progress_bar"))[0].split("data-runtime-end")[1]


# ------------------------------------------------------------------ slides


def test_slide_sides():
    html, _ = page(block(animations={"anim_in": "slideIn", "anim_in_side": "top", "anim_out": "bounce", "anim_out_distance": "off"}))
    assert 'data-spore-slide-in="top short" data-spore-slide-out="bottom off"' in tag(html)
    for anims in ({"anim_in": "slideIn"}, {"anim_in": "fade", "anim_in_side": "top"}, {"anim_in": "slideIn", "anim_in_distance": "short"}):
        assert "data-spore-slide" not in tag(page(block(animations=anims))[0])


def test_effect_and_new_value_slides():
    chain = [{"effect": "bounce", "ms": 600, "side": "left"}, {"effect": "shake", "distance": "long"}, {"effect": "pulse", "side": "left"}]
    html, _ = page(block(animations={"anim_chain": chain}))
    assert 'data-spore-anim-chain="bounce:600:left:short,shake:600::long,pulse:600"' in tag(html)
    element = block("counter", counter={"counter_id": "c"}, value_animation={"enabled": True, "type": "slide-in", "side": "top"})
    js = compile_spore_data_features({"template_name": "zz", "elements": [element]})
    assert re.search(r'"side":\s*"top"', js)


# ------------------------------------------------------------------ Source Settings


def test_source_settings_edits_come_back_to_the_block():
    element = block(props={"text": "x", "text_effect": "glow", "shadow": "shadow", "shadow_strength": 4, "text_fit": "cut"})
    targets = source_settings_field_targets({"template_name": "zz", "elements": [element]})
    for key in ("text_effect", "shadow", "shadow_strength", "text_fit"):
        assert targets[f"b_{key}"] == (0, ("props", key))


def test_fields_only_for_settings_that_do_something():
    unused = block(props={"text": "x", "num_decimals": 2, "object_fit": "cover", "bar_text": "x", "shadow_color": "red"})
    ids = {row.get("id") for row in page(unused)[1]["elements"]}
    assert not ids & {"b_num_decimals", "b_object_fit", "b_bar_text", "b_shadow_color"}


def test_a_setting_kept_in_the_editor_has_no_field():
    html, config = page(block(props={"text": "x", "text_effect": "glow"}, source_settings_expose={"text_effect": False}), b_text_effect="none")
    assert 'data-spore-text-effect="glow"' in tag(html)
    assert "b_text_effect" not in {row.get("id") for row in config["elements"]}


# ------------------------------------------------------------------ the script next to it


def test_overlays_carry_the_script():
    assert SCRIPT.read_text(encoding="utf-8").strip() in load_data_runtime_js()


@pytest.mark.skipif(shutil.which("node") is None, reason="needs Node.js")
def test_the_script_writes_the_same_numbers_and_attributes():
    elements = [
        block(props={"text_effect": "glow", "shadow": "shadow", "text_fit": "cut"}, rotation=370),
        block("counter", props={"text_fit": "cut", "scroll": True, "num_decimals": 9, "num_separator": "dot"}),
        block("image", props={"shadow": "glow", "text_fit": "cut"}, rotation=-190.5),
        block("archipelago_feed", props={"text_effect": "glow", "shadow": "none"}),
        block("progress_bar", props={"num_decimals": "2", "num_separator": "none"}),
        block("progress_bar", props={"bar_shape": "ring", "shadow": "glow"}),
        block(props={"text_effect": "bad"}, animations={"anim_in": "bounce", "anim_in_distance": "long", "anim_out": "slideOut", "anim_out_side": "top"}),
        block(animations={"anim_in": "slideIn", "anim_in_side": "left", "anim_out": "fade", "anim_out_side": "top"}),
    ]
    cases = [[value, decimals, separator] for value in NUMBERS for decimals in (None, 0, 2) for separator in ("", "comma", "space")]
    code = (
        f"const S = require({json.dumps(str(SCRIPT))}); const d = JSON.parse(require('fs').readFileSync(0, 'utf8'));"
        "console.log(JSON.stringify({ n: d.cases.map((c) => S.formatNumber(...c)), a: d.elements.map(S.attributes),"
        " b: [S.BORDER_TYPES, S.PICTURE_SHADOW, S.NUMBER_TYPES, S.TEXT_FIT_TYPES].map((o) => Object.keys(o).sort()),"
        " c: [S.CHOICES.text_effect, S.CHOICES.shadow, S.CHOICES.text_fit, S.CHOICES.num_separator, S.SIDES, S.DISTANCES, S.TEXT_EFFECT_PX, S.SHADOW_PX] }));"
    )
    run = subprocess.run(["node", "-e", code], input=json.dumps({"cases": cases, "elements": elements}), capture_output=True,
                         text=True, encoding="utf-8", check=True)
    js = json.loads(run.stdout)
    for case, got in zip(cases, js["n"]):
        want = ("true" if case[0] is True else bs.format_number(*case))
        if case[0] == 1e21:
            continue  # both leave it as it is, each in its own spelling
        assert got == want, case
    for element, got in zip(elements, js["a"]):
        text = bs.block_attrs(element, lambda key, value: value)
        assert dict(re.findall(r'([\w-]+)="([^"]*)"', text)) == got
    assert js["b"] == [sorted(x) for x in (bs.BORDER_TYPES, bs.PICTURE_SHADOW_TYPES, bs.NUMBER_TYPES, bs.TEXT_FIT_TYPES)]
    assert js["c"] == [list(x) for x in (bs.TEXT_EFFECTS, bs.SHADOWS, bs.TEXT_FITS, bs.NUM_SEPARATORS, bs.SLIDE_SIDES, bs.SLIDE_DISTANCES)] + [
        bs.TEXT_EFFECT_DEFAULT_PX, bs.SHADOW_DEFAULT_PX]


def test_a_ring_gets_a_shadow_in_its_own_shape():
    bar = {"id": "b", "type": "progress_bar", "props": {"shadow": "shadow"}}
    assert "data-spore-shadow-on" not in bs.block_attrs(bar, lambda key, value: value)
    bar["props"]["bar_shape"] = "ring"
    assert 'data-spore-shadow-on="picture"' in bs.block_attrs(bar, lambda key, value: value)
