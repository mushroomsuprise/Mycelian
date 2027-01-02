# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Tests for modules/overlay_names.py: what changes in an overlay when it gets another name, and what must not."""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pytest  # noqa: E402

from modules import overlay_names as on  # noqa: E402


def shipped(name):
    page = (ROOT / "templates" / f"{name}.html").read_text(encoding="utf-8")
    return page, json.loads((ROOT / "templates" / "template_configs" / f"{name}.json").read_text(encoding="utf-8"))


def renamed(name, new, *, fresh=False):
    page, config = shipped(name)
    events = on.own_events(config, name, new)
    return page, on.rewrite_code(page, {name: new}, events, fresh=fresh), on.rewrite(config, {name: new}, events, fresh=fresh)


# ---------------------------------------------------------------- texts in models and settings

def test_assets_and_counters_follow_the_name():
    value = {"src": "/assets/bar/a.png", "css": "url('assets/bar/b.png')", "n": 3, "list": ["bar/counters", "bar/counters/wins"]}
    assert on.rewrite_strings(value, {"bar": "baz"}) == {
        "src": "/assets/baz/a.png", "css": "url('assets/baz/b.png')", "n": 3, "list": ["baz/counters", "baz/counters/wins"]}


@pytest.mark.parametrize("text", ["bitsubs/counters", "sub bar/counters", "bar/counters2", "/assets/bitsubs/a.png", "my subs", "subs"])
def test_another_overlay_whose_name_ends_the_same_is_left_alone(text):
    assert on.rewrite_strings(text, {"subs": "x", "bar": "y"}) == text


def test_names_with_spaces_in_web_addresses():
    assert on.rewrite_strings("/assets/my%20bar/a.png /assets/my bar/a.png", {"my bar": "new bar"}) == "/assets/new%20bar/a.png /assets/new bar/a.png"


def test_names_that_swap_are_changed_once():
    assert on.rewrite_strings(["/assets/a/x", "/assets/b/x", "a/counters"], {"a": "b", "b": "c"}) == ["/assets/b/x", "/assets/c/x", "b/counters"]


def test_same_name_changes_nothing():
    value = {"template": "bar", "advanced_js": "'/assets/bar/'"}
    assert on.rewrite(value, {"bar": "bar"}) is value and on.rewrite_strings(value, {"bar": "bar"}) is value
    assert on.rewrite_code("bar/counters", {"bar": "bar"}) == "bar/counters"


# ---------------------------------------------------------------- events

def test_own_events_of_controls_connectors_and_stream_deck():
    source = {
        "dynamic_controls": {"elements": [{"action": "spin", "elements": [{"action_reset": "zero"}]}]},
        "connector_actions": {"go": {"trigger": "go_now"}},
        "streamdeck_options": {"actions": {"k1": {"event": "bar_special"}, "k2": {"event": "counter_update"}}},
    }
    assert on.own_events(source, "bar", "baz") == {
        f"bar_{a}": f"baz_{a}" for a in ("spin", "zero", "go", "go_now", "k1", "k2", "special")}
    assert on.own_events({}, "bar", "baz") == {} == on.own_events({"dynamic_controls": None, "streamdeck_options": []}, "bar", "baz")


def test_events_the_app_sends_under_a_fixed_name_stay():
    assert "chat_display_banner" not in on.own_events(shipped("chat")[1], "chat", "chat 2")
    page, out, config = renamed("alerts", "my alerts")
    for event in ("alerts_play_alert", "alerts_skip_alert"):
        assert out.count(event) == page.count(event)


def test_rules_and_keys_follow_but_texts_to_show_dont():
    events = {"bar_go": "baz_go"}
    value = {
        "template_output": {"template": "bar", "event": "wheel_result"},
        "filters": [{"field": "template", "op": "equals", "value": "bar"}, {"field": "user", "value": "bar"}],
        "mapping": {"template": "bar"},
        "actions": {"a": {"name": "bar_go", "event": "bar_go"}}, "events": ["bar_go", "bar_other"],
    }
    assert on.rewrite(value, {"bar": "baz"}, events) == {
        "template_output": {"template": "baz", "event": "wheel_result"},
        "filters": [{"field": "template", "op": "equals", "value": "baz"}, {"field": "user", "value": "bar"}],
        "mapping": {"template": "bar"},
        "actions": {"a": {"name": "bar_go", "event": "baz_go"}}, "events": ["baz_go", "bar_other"],
    }


def test_advanced_js_and_the_shared_database_path():
    model = {"advanced_js": "socket.on('bar_go', f); load('bar/counters');", "runtime_database_path": "Bar/state"}
    assert on.rewrite(model, {"bar": "baz"}, {"bar_go": "baz_go"}) == {
        "advanced_js": "socket.on('baz_go', f); load('baz/counters');", "runtime_database_path": "Bar/state"}
    assert on.rewrite(model, {"bar": "baz"}, fresh=True)["runtime_database_path"] == "baz/state"


# ---------------------------------------------------------------- the overlays Mycelian comes with

@pytest.mark.parametrize("name", ["chat", "counter", "title", "spotify", "bitbar", "subbar", "bitboss", "factorio"])
@pytest.mark.parametrize("fresh", [False, True])
def test_a_shipped_overlay_asks_for_its_own_settings(name, fresh):
    page, out, _config = renamed(name, "my copy", fresh=fresh)
    assert f"/api/template-config/{name}" in page
    assert f"/api/template-config/{name}" not in out and "/api/template-config/my copy" in out
    mine = r"\b(?:template|template_name|templateName)\s*[=!]==?\s*'%s'"
    assert not re.search(mine % name, out)
    assert len(re.findall(mine % "my copy", out)) == len(re.findall(mine % name, page))


@pytest.mark.parametrize("name", ["counter", "bitbar", "subbar"])
def test_a_shipped_overlay_keeps_or_gets_its_own_count(name):
    page, moved, _ = renamed(name, "my copy")
    copied = renamed(name, "my copy", fresh=True)[1]
    assert f"'{name}/counters'" in page and "'my copy/counters'" in moved and "'my copy/counters'" in copied
    assert "'counter_state'" in moved or f"'{name}_state'" in moved  # what this browser saved before is still found
    assert not re.search(r"KEY = '(?!my copy)[\w -]+_state'", copied)


@pytest.mark.parametrize("name", ["bitboss", "title"])
def test_a_copy_doesnt_share_what_the_browser_keeps(name):
    page, moved, _ = renamed(name, "my copy")
    copied = renamed(name, "my copy", fresh=True)[1]
    key = {"bitboss": "'bitboss_state'", "title": "'mycelian_title_"}[name]
    assert key in page and moved.count(key) == page.count(key) and key not in copied


def test_controls_of_a_shipped_overlay_reach_the_renamed_page():
    _page, config = shipped("counter")
    events = on.own_events(config, "counter", "deaths")
    page, out, _ = renamed("counter", "deaths")
    heard = [e for e in events if f"'{e}'" in page]
    assert heard
    for event in heard:
        assert f"'{event}'" not in out and f"'{events[event]}'" in out


def test_the_word_chat_in_other_places_stays():
    page, out, _ = renamed("chat", "talk")
    for text in ('id="chat', ".chat", "#chat", "chat-"):
        assert out.count(text) == page.count(text), text


# ---------------------------------------------------------------- saved data

def test_saved_data_paths_match_the_page_runtime():
    runtime = (ROOT / "templates" / "_boilerplates" / "spore_data_runtime.js").read_text(encoding="utf-8")
    for folder in ("spore_kit/", "spore_hype_cup/", "/subathon/", "/timers/"):
        assert folder in runtime or folder in (ROOT / "assets/default_assets/spore_studio/hype_cup.js").read_text(encoding="utf-8"), folder
    model = {"elements": [{"id": "g 1", "type": "goal_bar"}, {"id": "cup", "type": "hype_cup"}, {"id": "t", "type": "subathon_timer"},
                          {"id": "x", "type": "text"}, {"type": "hype_cup"}, "junk"]}
    paths = on.saved_data_paths(model, "my bar", "new")
    assert paths["my bar/counters"] == "new/counters" and paths["my bar/subathon/t"] == "new/subathon/t"
    assert paths["spore_hype_cup/my_bar__cup"] == "spore_hype_cup/new__cup" and not any("__x" in p for p in paths)
    timer = on.saved_data_paths({"elements": [{"id": "t", "type": "timer"}, {"id": "l", "type": "list"}]}, "a", "b")
    assert timer["a/timers/t"] == "b/timers/t" and timer["a/lists/l"] == "b/lists/l"
    assert on.saved_data_paths(None, "a", "b") == {"a/counters": "b/counters"}


def test_every_kit_block_brings_its_data():
    from modules.spore_studio.kit_blocks import KIT_FIELDS

    for kind in KIT_FIELDS:
        assert on.saved_data_paths({"elements": [{"id": "k", "type": kind}]}, "a", "b")["spore_kit/a__k"] == "spore_kit/b__k"
