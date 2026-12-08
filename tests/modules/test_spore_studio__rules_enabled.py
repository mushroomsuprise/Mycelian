# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Rules turned off on the Spore Studio Behavior tab (``enabled: false`` on a binding).

An off rule stays in the template model but never runs: no JS is generated for it, it
doesn't hide its element at load, it doesn't feed Stream Deck sample data, the minimum
duration ignores it and the preview's mock buttons don't list its event. A missing key
means on, so older templates are unchanged.
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from modules.spore_studio import behavior_blocks as bb
from modules.spore_studio import preview_mocks as pm
from modules.spore_studio import template_codegen as tc
from modules.spore_studio.timing import compute_min_duration_seconds


def _rule(**extra):
    rule = {"event": "zz_custom_event", "filter": {}, "action": "show_for",
            "args": {"seconds": 9, "anim_in": "none", "anim_out": "none"}, "chain": []}
    rule.update(extra)
    return rule


def test_binding_enabled():
    assert bb.binding_enabled({}) is True
    assert bb.binding_enabled({"enabled": True}) is True
    assert bb.binding_enabled({"enabled": None}) is True
    assert bb.binding_enabled({"enabled": False}) is False
    assert bb.binding_enabled(None) is False
    assert bb.binding_enabled("x") is False


def test_off_rules_compile_to_nothing():
    on = bb.compile_bindings([{"id": "box", "bindings": [_rule()]}])
    assert "zz_custom_event" in on["js"]
    off = bb.compile_bindings([{"id": "box", "bindings": [_rule(enabled=False)]}])
    assert "zz_custom_event" not in off["js"]
    assert "sporeShow" not in off["js"]
    # A toggle step in an off rule doesn't pull in the toggle helper either.
    toggle = bb.compile_bindings([{"id": "box", "bindings": [_rule(action="toggle", enabled=False)]}])
    assert "function sporeToggle" not in toggle["js"]


def test_off_twitch_rule_sends_no_request():
    twitch = {"event": "twitch-api-response", "action": "set_text", "args": {"literal": "hi"},
              "twitch_api": {"endpoint": "https://api.twitch.tv/helix/users", "method": "GET"},
              "twitch_filters": [], "chain": []}
    on = bb.compile_bindings([{"id": "box", "bindings": [dict(twitch)]}])
    assert "api.twitch.tv/helix/users" in on["js"]
    off = bb.compile_bindings([{"id": "box", "bindings": [dict(twitch, enabled=False)]}])
    assert "api.twitch.tv/helix/users" not in off["js"]


def test_off_show_rule_does_not_hide_the_element():
    assert tc._element_start_hidden({"bindings": [_rule()]}) is True
    assert tc._element_start_hidden({"bindings": [_rule(enabled=False)]}) is False
    assert tc._element_start_hidden({"bindings": [_rule(enabled=False), {"action": "show"}]}) is True


def test_off_streamdeck_rule_keeps_sample_data():
    opts = {"actions": {"reset": {"event": "zz_reset", "default_data": {"a": 1}}}}
    elements = [{"id": "box", "bindings": [
        {"trigger": "streamdeck", "streamdeck_action": "reset", "action": "set_text",
         "args": {"literal": "x"}, "enabled": False}]}]
    tc._merge_streamdeck_binding_args_into_actions(elements, opts)
    assert opts["actions"]["reset"]["default_data"] == {"a": 1}
    elements[0]["bindings"][0].pop("enabled")
    tc._merge_streamdeck_binding_args_into_actions(elements, opts)
    assert opts["actions"]["reset"]["default_data"] == {"a": 1, "literal": "x"}


def test_off_rule_ignored_by_minimum_duration():
    model = {"elements": [{"id": "box", "type": "text", "bindings": [_rule(enabled=False)]}]}
    assert compute_min_duration_seconds(model) == 0.1
    model["elements"][0]["bindings"][0]["enabled"] = True
    assert compute_min_duration_seconds(model) == 9.0


def test_off_rule_event_not_offered_as_a_mock_button():
    model = {"elements": [{"id": "box", "bindings": [_rule(enabled=False), _rule(event="zz_other")]}]}
    assert pm._collect_bound_events(model) == ["zz_other"]
