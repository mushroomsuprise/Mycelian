# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""The stock Hype Cup template: one cup on a see-through 1080p canvas, its rules and Stream Deck
keys, its Source Settings and the installer payload; and the same defaults in Python and the browser."""

from __future__ import annotations

import html as html_lib
import importlib.util
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from jinja2 import Environment  # noqa: E402

from modules.spore_studio import data_feed_registry as dfr  # noqa: E402
from modules.spore_studio import preview_mocks  # noqa: E402
from modules.spore_studio.hype_cup_fields import HYPE_CUP_FIELDS  # noqa: E402
from modules.spore_studio.spore_data_codegen import inject_data_runtime_block  # noqa: E402

NAME = "hype_cup"
STUDIO = ROOT / "assets/default_assets/spore_studio"


def _sidecar():
    return json.loads((ROOT / f"templates/_spore/{NAME}.spore.json").read_text(encoding="utf-8"))


def _config():
    return json.loads((ROOT / f"templates/template_configs/{NAME}.json").read_text(encoding="utf-8"))


def _html():
    return (ROOT / f"templates/{NAME}.html").read_text(encoding="utf-8")


def _js_defaults():
    src = (STUDIO / "hype_cup.js").read_text(encoding="utf-8")
    return json.loads(re.search(r"HC-DEFAULTS-BEGIN \*/\s*var DEFAULTS = (\{.*?\});", src, re.S).group(1))


def test_defaults_are_the_same_in_python_and_the_browser():
    assert {f[0]: f[2] for f in HYPE_CUP_FIELDS} == _js_defaults()


def test_template_is_spore_current_and_transparent():
    sidecar, html = _sidecar(), _html()
    assert sidecar["template_name"] == NAME and sidecar["alert_system"] == "instant"
    assert sidecar["design"] == {"width": 1920, "height": 1080}
    assert "SPORE_STUDIO:dom-begin" in html and "sporeBindHypeCups" in html
    assert inject_data_runtime_block(html) == html  # carries the current data runtime
    assert re.search(r"\bbody \{[^}]*background: transparent", html)
    assert "background" not in re.search(r'<div id="cup"[^>]*? style="([^"]*)"', html).group(1)
    assert "background_color" not in sidecar["elements"][0]["props"]


def test_one_cup_with_the_default_settings_but_its_own_look():
    (el,) = _sidecar()["elements"]
    assert el["type"] == NAME and el["id"] == "cup"
    showcase = {"hc_rewards", "hc_mods"}  # the stock cup shows these off; a new block starts without them
    look = {"hc_cup": "goblet", "hc_animate": True}  # a small trophy with moving cheermotes
    for key, value in _js_defaults().items():
        if key not in showcase:
            assert el["props"][key] == look.get(key, value), key
    assert [r.split("|")[2].strip() for r in el["props"]["hc_rewards"].splitlines()] == ["smash", "quake", "float"]
    assert [m["name"] for m in json.loads(el["props"]["hc_mods"])] == ["Tier 3 royal smash", "Gift bomb", "Meteor raid"]
    x, y, w, h = el["position"]["x"], el["position"]["y"], el["size"]["w"], el["size"]["h"]
    assert 0 < w < 480 and 0 < h < 630  # smaller than a new block
    assert x >= 0 and y >= 0 and x + w <= 1920 and y + h <= 1080


def test_rules_drop_marbles_and_answer_the_stream_deck_keys():
    sidecar = _sidecar()
    assert dfr.feed_problems(sidecar) == []
    feeds = sidecar["elements"][0]["data_feed"]
    assert [f["actions"][0]["target"] for f in feeds] == ["cup_drop", "cup_empty", "cup_shake", "cup_break"]
    assert feeds[0]["source"]["events"] == ["instant_alert"]
    keys = sidecar["streamdeck_options"]["actions"]
    assert [f["source"]["streamdeck_action"] for f in feeds[1:]] == ["empty_cup", "shake_cup", "break_cup"]
    assert set(keys) == {"empty_cup", "shake_cup", "break_cup"}
    assert _config()["streamdeck_options"]["actions"].keys() == keys.keys()


def test_overlay_renders_with_its_source_settings():
    html, config = _html(), _config()
    values = {e["id"]: e.get("value") for e in config["elements"] if isinstance(e, dict) and e.get("id")}
    assert {"cup_" + f[0] for f in HYPE_CUP_FIELDS} <= values.keys()
    tag = re.search(r'<div id="cup"[^>]*>', Environment().from_string(html).render(**values)).group(0)
    assert 'data-spore-hc-cup="goblet"' in tag and 'data-spore-hc-tip-break="100.0"' in tag
    # Flask escapes the overlay (a .html template): the modifiers' JSON survives the attribute.
    escaped = re.search(r'<div id="cup"[^>]*>', Environment(autoescape=True).from_string(html).render(**values)).group(0)
    mods = html_lib.unescape(re.search(r'data-spore-hc-mods="([^"]*)"', escaped).group(1))
    assert [m["name"] for m in json.loads(mods)] == ["Tier 3 royal smash", "Gift bomb", "Meteor raid"]
    values.update(cup_hc_cup="mug", cup_hc_tip_break=25)
    tag = re.search(r'<div id="cup"[^>]*>', Environment().from_string(html).render(**values)).group(0)
    assert 'data-spore-hc-cup="mug"' in tag and 'data-spore-hc-tip-break="25"' in tag


def test_preview_buttons_follow_the_block():
    sidecar = _sidecar()
    mocks = [m for m in preview_mocks.derive_preview_mocks(sidecar) if m.get("group")]
    assert [g for g in dict.fromkeys(m["group"] for m in mocks)] == ["Amounts", "Subs", "Break", "Durability", "Cup", "Rewards", "Smash", "Modifiers"]
    by_label = {m["label"]: m for m in mocks}
    assert [(m["label"], m["data"]) for m in mocks if m["group"] == "Modifiers"] == [
        ("Tier 3 royal smash", {"action": "mod_test", "index": 0}), ("Gift bomb", {"action": "mod_test", "index": 1}),
        ("Meteor raid", {"action": "mod_test", "index": 2})]
    smash = by_label["Smash the cup"]["data"]
    assert smash["type"] == "points" and smash["alert_name"] == "Smash the cup" and smash["username"]
    assert by_label["Giant hammer"] == {"event": "hype_cup_preview", "label": "Giant hammer", "group": "Smash",
                                        "data": {"action": "smash", "style": "hammer", "reward": "Smash the cup"}}
    assert by_label["Damage 25%"]["data"] == {"action": "damage", "percent": 25, "style": "coin"}
    assert by_label["Tip $100.00 (breaks)"]["data"]["donation_amount"] == 100
    assert by_label["Tip $99.99 (doesn't)"]["data"]["donation_amount"] == 99.99
    assert by_label["10,000 bits"]["event"] == "instant_alert"
    assert all(m["data"].get("alert_media") for m in mocks if m["event"] == "instant_alert")

    el = sidecar["elements"][0]
    el["props"].update(hc_tip_break=0, hc_follow_art="media")
    el["data_feed"][0]["source"]["events"] = ["next_alert"]
    mocks = [m for m in preview_mocks.derive_preview_mocks(sidecar) if m.get("group")]
    labels = {m["label"] for m in mocks}
    assert not any(label.startswith("Tip $") for label in labels) and "Without an image" in labels
    assert {m["event"] for m in mocks} == {"next_alert", "hype_cup_preview"}
    el["props"]["hc_break"] = False
    assert "Break" not in {m.get("group") for m in preview_mocks.derive_preview_mocks(sidecar)}
    sidecar["elements"] = []
    assert not [m for m in preview_mocks.derive_preview_mocks(sidecar) if m.get("group")]


def test_installer_payload_ships_it():
    spec = importlib.util.spec_from_file_location("mycelian_payload_hc", ROOT / "packaging" / "payload.py")
    payload = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(payload)
    assert NAME in payload.TEMPLATE_STEMS and NAME in payload.SPORE_SIDECARS
    paths = {str(rel).replace("\\", "/") for rel, _action in payload.iter_payload_files(ROOT)}
    icons = {f"assets/default_assets/spore_studio/hype_cup/{p.name}" for p in (STUDIO / "hype_cup").glob("*.svg")}
    assert len(icons) == 11
    assert {f"templates/{NAME}.html", f"templates/_spore/{NAME}.spore.json", f"templates/template_configs/{NAME}.json",
            "assets/default_assets/spore_studio/hype_cup.js",
            "assets/default_assets/spore_studio/hype_cup_editor.js", "assets/default_assets/spore_studio/hype_cup_mods.js"} | icons <= paths
