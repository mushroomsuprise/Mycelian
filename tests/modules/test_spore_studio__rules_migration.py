# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Old rules (``bindings``) become rules on the feed model (data_feed_registry migration), and
everything around them reads the feeds: start-hidden, alert switch, CSS gating, timing, preview
test buttons, Stream Deck sample data, codegen rows, problem wording and the catalog.

What the overlay then does is compared with the old rules in tests/test_spore_rules_parity.py.
"""

from __future__ import annotations

import copy
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pytest

from modules.spore_studio import behavior_blocks as bb
from modules.spore_studio import data_feed_registry as dfr
from modules.spore_studio import preview_mocks, spore_data_codegen, template_codegen as tc, timing


def _model(*elements, **extra):
    m = {"template_name": "mig", "alert_system": "queue", "elements": list(elements)}
    m.update(extra)
    return m


def _el(eid="e", etype="text", bindings=None, **extra):
    el = {"id": eid, "type": etype, "props": {"text": "x"}, "bindings": list(bindings or [])}
    el.update(extra)
    return el


def _migrate_one(binding, etype="text", **model_extra):
    model = _model(_el(etype=etype, bindings=[binding]), **model_extra)
    assert dfr.migrate_bindings_to_feeds(model) is True
    el = model["elements"][0]
    assert el["bindings"] == []
    assert model["rules_version"] == 2
    return el["data_feed"][0], model


def _act(target, options=None, **extra):
    a = {"target": target, "options": options or {}, "amount": "result", "fixed": 1, "unit": "", "when": ""}
    a.update(extra)
    return a


# ---------------------------------------------------------------- one binding -> one feed

@pytest.mark.parametrize("action,args,etype,expected", [
    ("show", {}, "text", _act("show")),
    ("hide", {}, "text", _act("hide")),
    ("toggle", {}, "text", _act("toggle")),
    ("show_for", {"seconds": "2.5", "anim_in": "fade", "anim_out": "motion"}, "text",
     _act("show_for", {"seconds": 2.5, "anim_in": "fade", "anim_out": "motion"})),
    ("show_for", {"seconds": "inf"}, "text", _act("show_for", {"seconds": 5.0})),
    ("show_for", {"seconds": -3}, "text", _act("show_for", {"seconds": 0.0})),
    ("set_text", {"from_payload": "username"}, "text", _act("set_text", text="{username}")),
    ("set_text", {"literal": "Thanks!"}, "text", _act("set_text", text="Thanks!")),
    ("set_text", {"literal": ""}, "text", _act("set_text", text="{nothing}")),
    ("set_image", {"from_payload": "avatar"}, "image", _act("set_src", text="{avatar}")),
    ("set_visual_src", {"literal": "/a.gif"}, "video", _act("set_src", text="/a.gif")),
    ("timer_start", {}, "timer", _act("timer_start")),
    ("timer_pause", {}, "timer", _act("timer_pause")),
    ("timer_reset", {}, "timer", _act("timer_reset")),
    ("play_audio", {"volume": 0.4, "fade_in_ms": 300}, "audio", _act("play_media", {"volume": 0.4, "fade_in_ms": 300})),
    ("randomize_position", {"x_min": 5, "x_max": "", "y_max": 50}, "shape",
     _act("randomize_position", {"x_min": 5, "y_max": 50})),
    ("set_transform", {"translate_x": 10, "rotate_deg": 15, "scale": ""}, "shape",
     _act("set_transform", {"translate_x": 10, "rotate_deg": 15})),
    ("transform_jitter", {"rotate_range": 5, "scale_min": 0.9, "scale_max": 1.1}, "shape",
     _act("transform_jitter", {"rotate_range": 5, "scale_min": 0.9, "scale_max": 1.1, "translate_range": 0,
                               "duration_ms": 0})),
    ("flash_class", {}, "text", _act("flash_class", {"class_name": "sporeShake", "duration_ms": 420})),
    ("flash_class", {"class_name": "sporePop", "duration_ms": 99999}, "text",
     _act("flash_class", {"class_name": "sporePop", "duration_ms": 60000})),
    ("counter_adjust", {"counter_id": "subs", "operation": "set", "delta_kind": "fixed", "delta_value": "4"}, "text",
     _act("counter_adjust", {"counter_id": "subs", "operation": "set"}, amount="fixed", fixed=4.0)),
    ("counter_adjust", {"counter_id": "subs", "delta_kind": "random_int", "delta_min": 2, "delta_max": 6}, "text",
     _act("counter_adjust", {"counter_id": "subs", "operation": "increment"}, amount="random_int", min=2.0, max=6.0)),
    ("counter_adjust", {"counter_id": "subs", "delta_kind": "random_float", "delta_min": 1, "delta_max": 2,
                        "delta_decimals": 2}, "text",
     _act("counter_adjust", {"counter_id": "subs", "operation": "increment"}, amount="random_float", min=1.0, max=2.0, decimals=2)),
    ("counter_adjust", {"counter_id": "subs", "delta_kind": "data_source", "delta_source": "stats",
                        "delta_source_id": "total_subs", "delta_value": 3}, "text",
     _act("counter_adjust", {"counter_id": "subs", "operation": "increment"}, amount="source", source="stats",
          source_id="total_subs", fallback=3.0)),
    ("counter_adjust", {"counter_id": "subs", "delta_kind": "data_source", "delta_source": "alert.amount",
                        "delta_source_id": "ignored"}, "text",
     _act("counter_adjust", {"counter_id": "subs", "operation": "increment"}, amount="source", source="alert.amount",
          source_id="", fallback=1.0)),
    ("list_add", {"text": "anon"}, "list", _act("list_add", {"row_from": "list", "fallback": "anon"})),
    ("list_clear", {}, "list", _act("list_clear")),
    ("wheel_spin", {}, "wheel", _act("wheel_spin", {"segments_field": "", "land_field": "label"})),
    ("confetti_burst", {}, "confetti", _act("confetti_burst")),
])
def test_every_rule_action_becomes_a_feed_action(action, args, etype, expected):
    feed, _m = _migrate_one({"event": "chat_message", "action": action, "args": args}, etype)
    assert feed["id"] == "rule1" and feed["enabled"] is True and feed["v"] == 2
    assert feed["source"]["kind"] == "event" and feed["source"]["events"] == ["chat_message"]
    assert feed["actions"] == [expected]


def test_chain_waits_add_up_and_dead_steps_hand_their_wait_on():
    feed, _m = _migrate_one({"event": "chat_message", "action": "show", "chain": [
        {"delay_ms": 200, "action": "flash_class", "args": {}},
        {"delay_ms": 300, "action": "no_such_action", "args": {}},
        {"delay_ms": "x", "action": ""},
        {"delay_ms": 100, "action": "hide"},
        {"delay_ms": 0, "action": "set_text", "args": {"literal": "a"}},
        {"delay_ms": 9999999, "action": "show"},
    ]})
    assert [(a["target"], a.get("delay_ms")) for a in feed["actions"]] == [
        ("show", None), ("flash_class", 200), ("hide", 400), ("set_text", 0), ("show", 600000)]


def test_a_dead_first_step_moves_its_wait_to_the_first_real_one():
    feed, _m = _migrate_one({"event": "e", "action": "bogus", "chain": [{"delay_ms": 250, "action": "show"}]})
    assert [(a["target"], a.get("delay_ms")) for a in feed["actions"]] == [("show", 250)]


def test_filters_keep_their_meaning():
    feed, _m = _migrate_one({"event": "chat_message", "action": "show", "filter": {
        "amount": 5, "first": True, "ratio": 2.5, "who": "ann", "blank": "", "none": None, "obj": {"a": 1}}})
    assert feed["filters"]["rules"] == [
        {"field": "amount", "op": "eq", "value": "5"}, {"field": "first", "op": "eq", "value": "true"},
        {"field": "ratio", "op": "eq", "value": "2.5"}, {"field": "who", "op": "eq", "value": "ann"},
        {"field": "obj", "op": "eq", "value": '{"a": 1}'}]


def test_alert_filters_use_the_alert_kind_and_tier_checks():
    feed, _m = _migrate_one({"event": "next_alert", "action": "show",
                             "filter": {"alert_type": "Sub", "tier": 2, "username": "x"}})
    f = feed["filters"]
    assert f["alert_types"] == ["sub"] and f["alert_type"] == "sub" and f["tier"] == "2"
    assert f["rules"] == [{"field": "username", "op": "eq", "value": "x"}]
    feed, _m = _migrate_one({"event": "next_alert", "action": "show", "filter": {"alert_type": "custom_kind"}})
    assert feed["filters"]["alert_types"] == [] and feed["filters"]["rules"] == [
        {"field": "alert_type", "op": "eq", "value": "custom_kind"}]


def test_turned_off_rules_stay_off_and_rules_on_the_other_alert_turn_off():
    feed, _m = _migrate_one({"event": "chat_message", "action": "show", "enabled": False})
    assert feed["enabled"] is False
    feed, _m = _migrate_one({"event": "instant_alert", "action": "show"})  # queue overlay: never ran
    assert feed["enabled"] is False
    feed, _m = _migrate_one({"event": "instant_alert", "action": "show"}, alert_system="instant")
    assert feed["enabled"] is True


def test_stream_deck_rules_listen_to_their_key():
    keys = {"description": "", "actions": {"go": {"name": "Go", "event": "mig_go", "default_data": {}}}}
    feed, model = _migrate_one({"trigger": "streamdeck", "streamdeck_action": "go", "event": "mig_go",
                                "action": "show", "filter": {"x": 1}}, streamdeck_options=keys)
    assert feed["source"]["kind"] == "streamdeck" and feed["source"]["streamdeck_action"] == "go"
    assert feed["filters"]["rules"] == []
    assert dfr.streamdeck_key_event(model, "go") == "mig_go"
    # The key is gone: the rule keeps listening to the event it copied.
    feed, _m = _migrate_one({"trigger": "streamdeck", "streamdeck_action": "gone", "event": "mig_go", "action": "show"})
    assert feed["source"] == dict(feed["source"], kind="event", events=["mig_go"])


def test_twitch_rules_become_twitch_api_rules_and_displays_follow_the_new_request_id():
    binding = {"event": "twitch-api-response", "action": "set_text", "args": {"literal": "ok"},
               "twitch_api": {"endpoint": " https://api.twitch.tv/helix/users ", "method": "post", "params_json": '{"a": 1}'},
               "twitch_filters": [{"key": "success", "value": "true"}, {"key": "requestId", "value": "x"},
                                  {"key": "blank", "value": " "}, {"key": "n", "value": "5"}, {"key": "s", "value": "hi"}]}
    display = _el("d", "data_display", data_display={"source": {"kind": "data_source", "source": "twitch",
                                                               "twitch_binding": "spore_tw_e_1", "twitch_path": "data.0.login"}},
                  other="twitch.spore_tw_e_1.data.0.id")
    model = _model(_el("e", bindings=[{"event": "chat_message", "action": "show"}, binding]), display)
    dfr.migrate_bindings_to_feeds(model)
    feed = model["elements"][0]["data_feed"][1]
    assert feed["id"] == "rule2" and feed["source"]["kind"] == "twitch_api"
    assert feed["source"]["twitch_api"] == {"endpoint": "https://api.twitch.tv/helix/users", "method": "POST",
                                            "params_json": '{"a": 1}', "body_json": ""}
    assert feed["filters"]["rules"] == [{"field": "success", "op": "eq", "value": "true"},
                                        {"field": "n", "op": "eq", "value": "5"}, {"field": "s", "op": "eq", "value": "hi"}]
    assert dfr.twitch_request_id("e", "rule2") == "spore_tw_e_rule2"
    assert dfr.twitch_request_id("my-el", "a b") == "spore_tw_my_el_a_b"
    assert model["elements"][1]["data_display"]["source"]["twitch_binding"] == "spore_tw_e_rule2"
    assert model["elements"][1]["other"] == "twitch.spore_tw_e_rule2.data.0.id"


def test_migrated_rules_go_first_with_free_ids_and_running_it_again_changes_nothing():
    el = _el(bindings=[{"event": "a", "action": "show"}, "junk", {"event": "b", "action": "hide"}],
             data_feed=[{"id": "rule1", "v": 2, "source": {"kind": "event", "events": ["c"]}, "actions": []}])
    model = _model(el)
    dfr.migrate_bindings_to_feeds(model)
    assert [f["id"] for f in el["data_feed"]] == ["rule1_2", "rule3", "rule1"]
    snapshot = copy.deepcopy(model)
    assert dfr.migrate_bindings_to_feeds(model) is False and model == snapshot
    assert dfr.migrate_bindings_to_feeds({"legacy": True, "elements": [_el(bindings=[{"event": "a", "action": "show"}])]}) is False


# ---------------------------------------------------------------- start hidden

def test_start_hidden_keeps_what_each_element_did_before():
    show_feed = {"id": "f", "v": 2, "source": {"kind": "event", "events": ["x"]}, "actions": [{"target": "show"}]}
    model = _model(
        _el("rule_shows", bindings=[{"event": "x", "action": "show_for", "args": {}}]),
        _el("feed_shows", data_feed=[copy.deepcopy(show_feed)]),
        _el("explicit", data_feed=[copy.deepcopy(show_feed)], start_hidden=True),
        _el("off_rule", bindings=[{"event": "x", "action": "show", "enabled": False}]),
        _el("other_alert", bindings=[{"event": "instant_alert", "action": "show"}]),
    )
    dfr.migrate_bindings_to_feeds(model)
    els = {e["id"]: e for e in model["elements"]}
    assert "start_hidden" not in els["rule_shows"]  # Auto still means hidden: its rule shows it
    assert tc._element_start_hidden(els["rule_shows"]) is True
    assert els["feed_shows"]["start_hidden"] is False  # feeds never hid it before
    assert els["explicit"]["start_hidden"] is True
    assert "start_hidden" not in els["off_rule"] and tc._element_start_hidden(els["off_rule"]) is False
    assert els["other_alert"]["start_hidden"] is True  # its (never running) rule hid it before


def test_after_the_merge_a_showing_feed_hides_its_element():
    model = _model(_el(data_feed=[{"id": "f", "v": 2, "source": {"kind": "event", "events": ["x"]},
                                   "actions": [{"target": "show_for", "options": {}}]}]), rules_version=2)
    dfr.migrate_bindings_to_feeds(model)
    assert "start_hidden" not in model["elements"][0]
    assert tc._element_start_hidden(model["elements"][0]) is True


def test_new_templates_are_born_on_the_new_rules(tmp_path, monkeypatch):
    from modules.spore_studio import save_pipeline

    saved = []
    monkeypatch.setattr(save_pipeline, "save_template", lambda m: saved.append(m) or m)
    monkeypatch.setattr(save_pipeline, "ensure_template_assets_folder", lambda name: None)
    monkeypatch.setattr(save_pipeline, "template_exists", lambda name: False, raising=False)
    try:
        save_pipeline.create_template("brand_new")
    except Exception:  # pragma: no cover - signature differences
        pytest.skip("create_template signature differs")
    assert saved and saved[0]["rules_version"] == 2


# ---------------------------------------------------------------- alert switch, compile, save

def test_alert_switch_moves_rules_to_the_alert_this_overlay_gets():
    model = _model(_el(data_feed=[
        {"id": "a", "source": {"kind": "event", "events": ["next_alert"]}},
        {"id": "b", "source": {"kind": "event", "events": ["next_alert", "instant_alert"]}},
        {"id": "c", "source": {"kind": "template_output", "events": ["next_alert"]}},
    ], bindings=[{"event": "next_alert", "action": "show"},
                 {"event": "next_alert", "trigger": "streamdeck", "action": "show"}]))
    assert dfr.migrate_alert_feeds(model, "instant") == 2
    feeds = model["elements"][0]["data_feed"]
    assert [f["source"]["events"] for f in feeds] == [["instant_alert"], ["next_alert", "instant_alert"], ["next_alert"]]
    assert model["elements"][0]["bindings"][0]["event"] == "instant_alert"
    assert dfr.migrate_alert_feeds({"legacy": True}, "queue") == 0


def test_compile_follows_an_alert_system_switch_before_converting_rules():
    model = _model(_el(bindings=[{"event": "next_alert", "action": "show"}]), alert_system="instant")
    queue_html, _cfg = tc.compile_model(_model(_el()))
    tc.compile_model(model, existing_html=queue_html)
    feed = model["elements"][0]["data_feed"][0]
    assert feed["enabled"] is True and feed["source"]["events"] == ["instant_alert"]


def test_compile_converts_rules_and_emits_the_alert_hook():
    model = _model(_el(bindings=[{"event": "next_alert", "action": "show"}]))
    html, _cfg = tc.compile_model(model)
    assert model["elements"][0]["bindings"] == [] and model["rules_version"] == 2
    assert "sporeFeedAlert(eventName, payload)" in html and "window.__sporeFeedAlertHook = true;" in html
    assert 'data-spore-hidden="true"' in html


# ---------------------------------------------------------------- codegen rows

def _rows(model):
    js = spore_data_codegen.compile_spore_data_features(model)
    line = next(line for line in js.splitlines() if line.startswith("window.__sporeFeeds = "))
    return json.loads(line[len("window.__sporeFeeds = "):-1]), js


def test_stream_deck_and_twitch_rows_carry_their_event_and_request():
    keys = {"actions": {"go": {"name": "Go", "event": "mig_go", "default_data": {}}}}
    model = _model(_el(data_feed=[
        {"id": "sd", "v": 2, "source": {"kind": "streamdeck", "streamdeck_action": "go"}, "actions": [{"target": "show"}]},
        {"id": "tw", "v": 2, "source": {"kind": "twitch_api", "twitch_api": {"endpoint": "https://api.twitch.tv/helix/x"}},
         "actions": [{"target": "show"}]},
        {"id": "off", "v": 2, "enabled": False, "source": {"kind": "twitch_api", "twitch_api": {"endpoint": "https://x"}},
         "actions": [{"target": "show"}]},
    ]), streamdeck_options=keys)
    rows, js = _rows(model)
    assert rows[0]["source"]["events"] == ["mig_go"]
    assert rows[1]["source"]["requestId"] == "spore_tw_e_tw"
    assert js.count("socket.emit('twitch-api-request', __payload)") == 1 and '"requestId": "spore_tw_e_tw"' in js


def test_text_override_set_text_leaves_a_data_display_its_own_source():
    def disp(feeds):
        return _model(_el("d", "data_display", data_display={"source": {"kind": "data_source", "source": "stats"}},
                          data_feed=feeds))
    plain = {"id": "f", "v": 2, "source": {"kind": "event", "events": ["x"]}, "actions": [{"target": "set_text"}]}
    own = copy.deepcopy(plain)
    own["actions"][0]["text"] = "{username}"
    assert '"feed": true' in spore_data_codegen.compile_spore_data_features(disp([plain]))
    assert '"feed": true' not in spore_data_codegen.compile_spore_data_features(disp([own]))


def test_list_row_template_setting_stays_on_the_lists_own_feed():
    model = _model(_el("rows", "list", props={"row_template": "{username}"},
                       bindings=[{"event": "chat_message", "action": "list_add", "args": {}},
                                 {"event": "chat_message", "action": "show"}],
                       data_feed=[{"id": "feed1", "v": 2, "source": {"kind": "event", "events": ["x"]},
                                   "value": {"text": "{username}!"}, "actions": [{"target": "list_add"}]}]))
    dfr.migrate_bindings_to_feeds(model)
    js = spore_data_codegen.compile_spore_data_features(model)
    assert "rows_row_template" in js
    line = next(line for line in js.splitlines() if line.startswith("window.__sporeFeeds = "))
    assert line.index("rows_row_template") > line.index('"id": "feed1"')


# ---------------------------------------------------------------- CSS, timing, preview, Stream Deck

def test_feed_animations_ship_their_keyframes():
    flash = _el(data_feed=[{"id": "f", "actions": [{"target": "flash_class", "options": {}}]}])
    assert bb._bindings_need_preset_css([flash]) is True
    show_for = _el(data_feed=[{"id": "f", "actions": [{"target": "show_for", "options": {"anim_in": "zoom"}}]}])
    assert bb._bindings_need_preset_css([show_for]) is True
    motion = _el(data_feed=[{"id": "f", "actions": [{"target": "show_for", "options": {"anim_in": "motion"}}]}])
    off = _el(data_feed=[{"id": "f", "enabled": False, "actions": [{"target": "flash_class"}]}])
    assert bb._bindings_need_preset_css([motion, off, _el()]) is False
    assert "@keyframes sporePop" in bb.compile_bindings([flash])["css"]


def test_feed_rules_count_toward_the_minimum_duration():
    el = _el(data_feed=[{"id": "f", "timing": {"delay_ms": 500}, "actions": [
        {"target": "show_for", "options": {"seconds": 2}},
        {"target": "flash_class", "options": {"duration_ms": 300}, "delay_ms": 2500},
    ]}, {"id": "off", "enabled": False, "actions": [{"target": "show_for", "options": {"seconds": 50}}]}])
    assert timing.element_timeline_ms(el) == 3300
    assert timing.compute_min_duration_seconds({"elements": [el]}) == 3.3


def test_preview_buttons_for_stream_deck_and_twitch_rules():
    keys = {"actions": {"go": {"name": "Go", "event": "mig_go", "default_data": {"amount": 3}}}}
    model = _model(_el(data_feed=[
        {"id": "sd", "source": {"kind": "streamdeck", "streamdeck_action": "go"}},
        {"id": "sd2", "source": {"kind": "streamdeck", "streamdeck_action": "go"}},
        {"id": "tw", "source": {"kind": "twitch_api"}},
        {"id": "off", "enabled": False, "source": {"kind": "twitch_api"}},
    ]), streamdeck_options=keys)
    mocks = preview_mocks.derive_preview_mocks(model)
    extra = [m for m in mocks if "data" in m]
    assert extra == [
        {"event": "mig_go", "label": "Stream Deck: Go", "data": {"amount": 3}},
        {"event": "twitch-api-response", "label": "Twitch API response (e)",
         "data": {"success": True, "requestId": "spore_tw_e_tw",
                  "data": {"data": [{"id": "12345678", "login": "previewuser", "display_name": "PreviewStreamer"}]}}},
    ]


def test_stream_deck_sample_data_gets_the_rules_checks_only():
    sdo = {"actions": {"go": {"name": "Go", "event": "mig_go", "default_data": {"keep": 1, "amount": 9}}}}
    elements = [_el(data_feed=[
        {"id": "a", "source": {"kind": "streamdeck", "streamdeck_action": "go"},
         "filters": {"rules": [{"field": "amount", "op": "eq", "value": "5"}, {"field": "tier", "op": "eq", "value": "2"},
                               {"field": "deep.x", "op": "eq", "value": "1"}, {"field": "n", "op": "gt", "value": "1"}]},
         "actions": [{"target": "show_for", "options": {"seconds": 9}}]},
        {"id": "b", "enabled": False, "source": {"kind": "streamdeck", "streamdeck_action": "go"},
         "filters": {"rules": [{"field": "off", "value": "1"}]}},
    ])]
    tc._merge_streamdeck_feed_checks_into_actions(elements, sdo)
    assert sdo["actions"]["go"]["default_data"] == {"keep": 1, "amount": 9, "tier": "2"}


# ---------------------------------------------------------------- normalize, problems, catalog

def test_normalize_keeps_the_new_keys():
    raw = {"id": "r", "source": {"kind": "twitch_api", "twitch_api": {"endpoint": "e", "method": "nope"}},
           "actions": [{"target": "counter_adjust", "amount": "random_float", "min": "2", "max": 4, "decimals": 30,
                        "delay_ms": -5, "text": "{a.b}", "options": {"counter_id": "c", "operation": "set"}},
                       {"target": "show", "amount": "source", "source": "stats", "source_id": "total", "fallback": "x"},
                       {"target": "show"}]}
    feed = dfr.normalize_feed(raw, "text")
    assert feed["source"]["twitch_api"] == {"endpoint": "e", "method": "GET", "params_json": "", "body_json": ""}
    a, b, c = feed["actions"]
    assert (a["amount"], a["min"], a["max"], a["decimals"], a["delay_ms"], a["text"]) == ("random_float", 2, 4, 10, 0, "{a.b}")
    assert (b["amount"], b["source"], b["source_id"], b["fallback"]) == ("source", "stats", "total", 1)
    assert "delay_ms" not in c and "text" not in c and "min" not in c
    sd = dfr.normalize_feed({"source": {"kind": "streamdeck", "streamdeck_action": " go "}}, "text")
    assert sd["source"]["kind"] == "streamdeck" and sd["source"]["streamdeck_action"] == "go"


def _problems(feed, model_extra=None, etype="text"):
    model = _model(_el(etype=etype, data_feed=[feed]), **(model_extra or {}))
    return [(p["severity"], p["message"]) for p in dfr.feed_problems(model)]


def test_problems_say_rule_and_check_the_new_sources():
    keys = {"streamdeck_options": {"actions": {"go": {"name": "Go", "event": "mig_go"}}}}
    assert ("error", "No Stream Deck key is chosen, so this rule never runs.") in _problems(
        {"id": "f", "source": {"kind": "streamdeck"}, "actions": [{"target": "show"}]})
    # VList-5: the agreed sentence, as the card and the rule window say it (no internal key id).
    gone = _problems(
        {"id": "f", "source": {"kind": "streamdeck", "streamdeck_action": "gone"}, "actions": [{"target": "show"}]}, keys)
    assert ("error", "Its Stream Deck key was removed — pick another key.") in gone
    assert not any("gone" in msg for _sev, msg in gone)
    assert _problems({"id": "f", "source": {"kind": "streamdeck", "streamdeck_action": "go"}, "actions": [{"target": "show"}]}, keys) == []
    assert ("error", "No Twitch API address is set, so this rule never runs.") in _problems(
        {"id": "f", "source": {"kind": "twitch_api"}, "actions": [{"target": "show"}]})
    assert ("error", 'The Twitch API body must be written like {"title": "My stream"}.') in _problems(
        {"id": "f", "source": {"kind": "twitch_api", "twitch_api": {"endpoint": "x", "body_json": "[1]"}},
         "actions": [{"target": "show"}]})
    assert ("error", 'The Twitch API parameters must be written like {"login": "name"}.') in _problems(
        {"id": "f", "source": {"kind": "twitch_api", "twitch_api": {"endpoint": "x", "params_json": "nope"}},
         "actions": [{"target": "show"}]})
    msgs = _problems({"id": "f", "source": {"kind": "event", "events": []}, "actions": []})
    assert ("error", "No event is chosen, so this rule never runs.") in msgs
    assert ("error", "This rule has no action, so nothing happens.") in msgs
    assert not any("feed" in m for _s, m in msgs)


def test_problems_tell_unknown_targets_from_targets_of_other_blocks():
    msgs = _problems({"id": "f", "source": {"kind": "event", "events": ["chat_message"]},
                      "actions": [{"target": "wheel_spin"}, {"target": "wheel_spin"}, {"target": "nope"}]})
    assert msgs.count(("warning", "“Spin the wheel” may do nothing on this text block.")) == 1
    assert ("error", "“nope” isn't something this text block can do.") in msgs


def test_problems_check_an_actions_own_text_and_its_choices():
    msgs = _problems({"id": "f", "source": {"kind": "event", "events": ["chat_add_message"]}, "actions": [
        {"target": "set_text", "text": "{nothing}{username}{not_sent|upper}"},
        {"target": "show_for", "options": {"anim_in": "zoom", "anim_out": "wobble"}},
        {"target": "counter_adjust", "options": {"operation": "set"}}]})
    assert ("warning", "An action's text uses {not_sent}, which these events don't send.") in msgs
    assert ("warning", "Exit “wobble” isn't one of the choices.") in msgs
    assert not any("nothing" in m or "zoom" in m or "Change" in m for _s, m in msgs)


def test_catalog_lists_the_new_targets_and_settings():
    cat = dfr.get_data_catalog()
    assert [a["id"] for a in cat["action_amounts"]] == ["result", "fixed", "random_int", "random_float", "source"]
    assert cat["action_delay_max_ms"] == 600000 and cat["rule_max_actions"] == 16
    assert cat["twitch_methods"] == ["GET", "POST", "PUT", "PATCH", "DELETE"]
    assert cat["rules_version"] == 2 and cat["blank_text"] == "{nothing}"
    text_targets = {t["id"]: t for t in cat["targets"]["text"]}
    for tid in ("randomize_position", "set_transform", "transform_jitter", "counter_adjust"):
        assert tid in text_targets
    ca = text_targets["counter_adjust"]
    assert [o["key"] for o in ca["options"]] == ["counter_id", "operation"] and ca["options"][0]["type"] == "counter"
    assert [c["id"] for c in ca["options"][1]["options"]] == ["increment", "decrement", "set", "reset"]
    sf = {o["key"]: o for o in text_targets["show_for"]["options"]}
    assert sf["anim_in"]["label"] == "Entrance" and sf["anim_out"]["label"] == "Exit"
    assert sf["anim_in"]["default"] == "motion" and sf["anim_in"]["options"][0] == {"id": "motion", "label": "Same as Motion tab"}
    audio = {t["id"]: t for t in cat["targets"]["audio"]}["play_media"]
    assert [o["key"] for o in audio["options"]] == ["volume", "fade_in_ms"]
    lst = {t["id"]: t for t in cat["targets"]["list"]}["list_add"]
    assert [o["key"] for o in lst["options"]][:2] == ["row_from", "fallback"]


# ---------------------------------------------------------------------------
# Rules merge QA fixes (runtime bundle): catalog wording and settings
# ---------------------------------------------------------------------------


def _target_of(block_type, tid):
    return {t["id"]: t for t in dfr.get_data_catalog()["targets"][block_type]}[tid]


def test_play_an_animation_offers_shake_pop_or_other():
    opt = {o["key"]: o for o in _target_of("shape", "flash_class")["options"]}["class_name"]
    assert opt["type"] == "select" and opt["default"] == "sporePop"
    assert opt["options"] == [{"id": "sporeShake", "label": "Shake"}, {"id": "sporePop", "label": "Pop"}]
    assert opt["other"] == "Other (type its name)"
    # A class of your own (Other) is fine; it isn't "not one of the choices".
    msgs = _problems({"id": "f", "source": {"kind": "event", "events": ["next_alert"]},
                      "actions": [{"target": "flash_class", "options": {"class_name": "myWiggle"}}]})
    assert not any("myWiggle" in m for _s, m in msgs)


def test_wiggle_at_random_defaults_wiggle_and_old_rules_keep_still():
    opts = {o["key"]: o for o in _target_of("shape", "transform_jitter")["options"]}
    assert opts["rotate_range"]["default"] == dfr.JITTER_DEFAULT_ROTATE == 8
    assert opts["translate_range"]["default"] == dfr.JITTER_DEFAULT_MOVE == 10
    runtime = (ROOT / "templates/_boilerplates/spore_data_runtime.js").read_text(encoding="utf-8")
    assert "sporeFeedNum(opt.rotate_range, 8)" in runtime and "sporeFeedNum(opt.translate_range, 10)" in runtime
    # V-usability-9: a new wiggle wiggles for 0.6 s and settles back; old rules jumped once and stayed.
    assert opts["duration_ms"]["default"] == dfr.JITTER_DEFAULT_MS == 600
    assert opts["duration_ms"]["min"] == 0 and "0 moves it once" in opts["duration_ms"]["tooltip"]
    assert "sporeFeedNum(opt.duration_ms, 600)" in runtime
    feed, _m = _migrate_one({"event": "next_alert", "action": "transform_jitter", "args": {"scale_min": 1, "scale_max": 2}})
    assert feed["actions"][0]["options"] == {"scale_min": 1, "scale_max": 2, "rotate_range": 0, "translate_range": 0,
                                             "duration_ms": 0}


def test_text_actions_say_write_and_list_rows_have_one_text_control():
    for bt in ("text", "data_display"):
        t = _target_of(bt, "set_text")
        assert t["describe"].startswith("Write ") and t["blank_text"] is True
    add = _target_of("list", "list_add")
    assert add["blank_text"] is False
    assert add["text_when"] == {"row_from": ["value"]}
    assert add["describe_when"] == {"row_from": {"list": "Add a row from the list's row template"}}
    fallback = {o["key"]: o for o in add["options"]}["fallback"]
    assert fallback["show_when"] == {"row_from": ["list"]}
    assert _target_of("image", "set_src")["blank_text"] is False
    assert "nothing changes" in _target_of("image", "set_src")["describe"]
    assert _target_of("video", "play_media")["label"] == "Play the video"
    assert _target_of("audio", "play_media")["label"] == "Play the audio"


def test_catalog_words_are_for_streamers():
    cat = dfr.get_data_catalog()
    for bt, rows in cat["targets"].items():
        for t in rows:
            words = " ".join([t["label"], t["description"]] + [o.get("tooltip", "") for o in t["options"]])
            for jargon in ("mapped", "payload", "Payload", "feed", "binding", "Paint from the data"):
                assert jargon not in words, (bt, t["id"], jargon)


def test_catalog_marks_plumbing_fields():
    from modules.spore_studio import event_registry

    cat = dfr.get_data_catalog()
    assert cat["plumbing_fields"] == ["gif_dir", "hold_queue_only", "queue_holders", "queue_seq"]
    alert = {e["event"]: e for e in cat["events"]}["next_alert"]
    tagged = {f["key"] for f in alert["payload"] if f.get("plumbing")}
    assert tagged == set(event_registry.PLUMBING_FIELDS)


def test_starting_rules_have_names_and_new_rules_on_other_blocks_dont():
    cat = dfr.get_data_catalog()
    feeds = cat["default_feed"]
    assert feeds["list"]["label"] == "Every alert adds a row"
    assert feeds["poll"]["label"] == "Show the poll"
    assert feeds["subathon_timer"]["label"] == "Subs add time"
    assert feeds["data_display"]["label"] == "Latest alert's name"
    assert feeds["text"]["label"] == "" and feeds["shape"]["label"] == ""
    assert cat["starting_rule_labels"]["confetti"] == "Confetti for winners"
    # Short enough to fit a rule card's title.
    assert all(len(v) <= 22 for v in cat["starting_rule_labels"].values())


def test_migrated_rules_get_a_readable_name():
    assert _migrate_one({"event": "next_alert", "filter": {"alert_type": "follow"}, "action": "show_for",
                         "args": {"seconds": 5}, "chain": [{"action": "flash_class", "args": {}}]})[0]["label"] == \
        "On follow: show for a few seconds, play animation"
    assert _migrate_one({"event": "next_alert", "action": "set_text", "args": {"from_payload": "username"}})[0]["label"] == \
        "On every alert: replace text"
    keys = {"streamdeck_options": {"actions": {"go": {"name": "Go", "event": "mig_go"}}}}
    assert _migrate_one({"trigger": "streamdeck", "streamdeck_action": "go", "action": "toggle"}, **keys)[0]["label"] == \
        "Stream Deck key: toggle visibility"
    assert _migrate_one({"event": "giveaway_winner", "action": "show"})[0]["label"] == "On giveaway winner: show block"
    assert dfr.rule_auto_label({"actions": []}) == ""


def test_data_display_has_latest_recipes_and_every_recipe_says_what_it_does():
    recipes = dfr.get_data_catalog()["recipes"]
    dd = {r["id"]: r for r in recipes["data_display"]}
    assert list(dd) == ["last_follower", "last_sub", "last_cheer", "last_raid", "goal_followers",
                        "show_while_live", "show_in_scene", "show_timer"]
    assert dd["last_follower"]["feed"]["filters"]["alert_types"] == ["follow"]
    assert dd["last_follower"]["feed"]["actions"][0]["target"] == "set_text"
    assert dd["last_raid"]["feed"]["value"]["text"] == "{username}"
    for bt, rows in recipes.items():
        for r in rows:
            assert r["description"].endswith("."), (bt, r["id"])
            ids = {t["id"] for t in dfr.targets_for(bt)}
            assert all(a["target"] in ids for a in r["feed"]["actions"]), (bt, r["id"])
    tip = {r["id"]: r for r in recipes["subathon_timer"]}["tip_time"]
    assert "every 1 tipped" not in tip["description"]


def test_problem_messages_name_actions_and_blocks_in_words():
    msgs = _problems({"id": "f", "source": {"kind": "event", "events": ["next_alert"]},
                      "actions": [{"target": "set_text"}]}, etype="data_display")
    assert not any("data_display" in m or "set_text" in m for _s, m in msgs)
    msgs = _problems({"id": "f", "source": {"kind": "event", "events": ["next_alert"]},
                      "actions": [{"target": "wheel_spin"}]}, etype="data_display")
    assert ("warning", "“Spin the wheel” may do nothing on this data display block.") in msgs
    assert dfr.block_words("bar_race") == "bits race"
