# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Tests for modules/spore_studio/data_feed_registry.py (data feeds, targets, outputs, migrations)."""

from __future__ import annotations

import copy
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pytest

from modules import path_utils
from modules.spore_studio import data_feed_registry as dfr
from modules.spore_studio import template_outputs


# ---------------------------------------------------------------- tables / helpers

def test_opt_and_target_builders():
    assert dfr._opt("k", "K") == {"key": "k", "label": "K", "type": "text", "default": "", "tooltip": ""}
    row = dfr._opt("k", "K", "select", default=1, options=("a", "b"), tooltip="t", min_=0, max_=9)
    assert row["options"] == ["a", "b"] and row["min"] == 0 and row["max"] == 9
    assert dfr._target("t", "T") == {"id": "t", "label": "T", "description": "", "accepts": "item",
                                     "options": [], "amount": None, "units": [], "describe": ""}
    row = dfr._target("t", "T", amount="number", units=["s", "min"], describe="Add {amount}")
    assert row["amount"] == "number" and row["units"] == ["s", "min"] and row["describe"] == "Add {amount}"


def test_targets_for_merges_generic_without_duplicates():
    ids = dfr.target_ids_for("list")
    assert ids[0] == "list_add"
    assert {"show", "hide", "toggle", "show_for", "flash_class", "set_style"} <= set(ids)
    assert len(ids) == len(set(ids))
    assert dfr.target_ids_for("unknown") == [t["id"] for t in dfr.GENERIC_TARGETS]
    t = dfr.targets_for("list")
    t[0]["label"] = "mutated"
    assert dfr.targets_for("list")[0]["label"] != "mutated"


def test_default_targets_are_valid_for_each_block():
    for block, target in dfr.DEFAULT_TARGET.items():
        assert target in dfr.target_ids_for(block), block


def test_out_and_p_builders():
    out = dfr._out("o", "ev", "L", "D", [dfr._p("a", "A")], match_key="", default_enabled=False,
                   only_when="counter")
    assert out == {"id": "o", "event": "ev", "label": "L", "description": "D",
                   "payload": [{"key": "a", "label": "A", "type": "string"}],
                   "match_key": "", "default_enabled": False, "only_when": "counter"}


# ---------------------------------------------------------------- outputs

def test_output_applies_only_when_counter():
    spec = {"only_when": "counter"}
    assert dfr._output_applies(spec, {"type": "counter"}) is True
    assert dfr._output_applies(spec, {"type": "text", "text_mode": "counter"}) is True
    assert dfr._output_applies(spec, {"type": "text"}) is False
    assert dfr._output_applies({}, {"type": "text"}) is True


def test_outputs_for_block_copies():
    rows = dfr.outputs_for_block("wheel")
    assert rows[0]["event"] == "wheel_result"
    rows[0]["event"] = "x"
    assert dfr.BLOCK_OUTPUTS["wheel"][0]["event"] == "wheel_result"
    assert dfr.outputs_for_block("text") == []


def test_output_settings_and_enabled():
    el = {"output_settings": {"result": {"enabled": False, "label": "Mine"}, "bad": "x"}}
    assert dfr.output_settings(el, "result") == {"enabled": False, "label": "Mine"}
    assert dfr.output_settings(el, "bad") == {}
    assert dfr.output_settings({"output_settings": "x"}, "result") == {}
    assert dfr.output_enabled(el, {"id": "result"}) is False
    assert dfr.output_enabled({}, {"id": "row_added", "default_enabled": False}) is False
    assert dfr.output_enabled({}, {"id": "x"}) is True


def test_build_widget_outputs():
    elements = [
        "junk",
        {"id": "", "type": "wheel"},
        {"id": "w1", "type": "Wheel", "output_settings": {"result": {"label": " Spin! "}}},
        {"id": "l1", "type": "list", "output_settings": {"row_added": {"enabled": True}}},
        {"id": "c1", "type": "counter"},
        {"id": "t1", "type": "text"},
    ]
    out = dfr.build_widget_outputs(elements, "tpl")
    assert set(out) == {"w1_result", "l1_row_added", "c1_changed", "c1_goal"}
    w = out["w1_result"]
    assert w["label"] == "Spin!" and w["match"] == {"elementId": "w1"} and w["generated"] is True
    assert w["element_type"] == "wheel"
    assert out["c1_changed"]["label"] == "Counter changed (C1)"
    assert dfr.build_widget_outputs(None, "t") == {}


def test_output_labels_read_as_words():
    # U10: no "<block id> <output>" labels; an older saved one reads in words too.
    assert dfr.id_words("bit_counter") == "Bit counter"
    assert dfr.id_words("--my-overlay_") == "My overlay"
    assert dfr.output_default_label("bit_counter", "counter changed") == "Counter changed (Bit counter)"
    assert dfr.output_default_label("", "result") == "Result"
    assert dfr.plain_output_label("bit_counter counter changed", "bit_counter", "counter") == \
        "Counter changed (Bit counter)"
    assert dfr.plain_output_label("poll1 result", "poll1", "Poll") == "Result (Poll1)"
    assert dfr.plain_output_label("My own name", "poll1", "poll") == "My own name"
    assert dfr.plain_output_label("poll1 result", "poll1", "text") == "poll1 result"


def test_catalog_wording_for_streamers():
    cat = dfr.get_data_catalog()
    # Check tests read like the rule window's summaries ("Worked is yes"), no typing hints.
    labels = {o["id"]: o["label"] for o in cat["operators"]}
    assert labels["eq"] == "is" and labels["ne"] == "is not"
    assert labels["regex"] == "matches the pattern"
    assert not any("(" in label or "regex" in label for label in labels.values())
    # Every option the editor shows in seconds (a number kept in ms) talks about seconds.
    for block, targets in cat["targets"].items():
        for target in targets:
            for opt in target.get("options") or []:
                if opt.get("type") == "number" and str(opt.get("key", "")).endswith("_ms"):
                    tip = str(opt.get("tooltip") or "")
                    assert "thousandth" not in tip and "1000" not in tip, (block, target["id"], tip)
                    assert "seconds" in tip, (block, target["id"], tip)


def test_build_widget_outputs_without_match_key(monkeypatch):
    monkeypatch.setitem(dfr.BLOCK_OUTPUTS, "qr", [dfr._out("x", "qr_ev", "x", "d", [], match_key="")])
    out = dfr.build_widget_outputs([{"id": "q", "type": "qr"}], "t")
    assert "match" not in out["q_x"]


def test_runtime_output_table(monkeypatch):
    monkeypatch.setitem(dfr.BLOCK_OUTPUTS, "text",
                        [dfr._out("c", "counter_changed", "c", "d", [], only_when="counter")])
    rows = dfr.runtime_output_table([
        "junk", {"id": "", "type": "wheel"},
        {"id": "w", "type": "wheel", "output_settings": {"result": {"enabled": False}}},
        {"id": "t", "type": "text"},
        {"id": "tc", "type": "text", "text_mode": "counter"},
    ])
    assert rows == [{"element_id": "w", "event": "wheel_result", "enabled": False},
                    {"element_id": "tc", "event": "counter_changed", "enabled": True}]
    assert dfr.runtime_output_table(None) == []


# ---------------------------------------------------------------- defaults / coercion

def test_default_feed_shapes():
    f = dfr.default_feed()
    assert f["id"] == "feed1" and f["v"] == 2 and f["source"]["events"] == ["instant_alert", "next_alert"]
    assert [a["target"] for a in f["actions"]] == ["show"]
    assert f["value"]["number"] == "" and "target" not in f and "mapping" not in f
    p = dfr.default_feed("poll", "x")
    assert p["id"] == "x" and p["source"]["events"] == ["poll_state", "poll_ended"]
    assert p["actions"][0]["target"] == "repaint"
    p["source"]["events"].append("mutated")
    assert dfr.DEFAULT_SOURCE_EVENTS["poll"] == ["poll_state", "poll_ended"]


@pytest.mark.parametrize("value,kw,expected", [
    ("3.5", {}, 3.5), ("x", {"default": 7}, 7), (None, {}, 0), (float("nan"), {"default": 2}, 2),
    (-5, {"minimum": 0}, 0), (5, {"minimum": 0}, 5)])
def test_num(value, kw, expected):
    assert dfr._num(value, **kw) == expected


def test_int_and_str():
    assert dfr._int("9.9") == 9
    assert dfr._int(-3) == 0
    assert dfr._int("bad", 4) == 4
    assert dfr._str(None) == "" and dfr._str(5) == "5"


def test_normalize_filter_rules():
    assert dfr.normalize_filter_rules("x") == []
    rules = dfr.normalize_filter_rules([
        {"field": " user ", "op": "", "value": 5},
        {"field": "", "op": "eq"},
        {"field": "a", "op": "bogus"},
        "junk",
        {"field": "b", "op": "empty", "value": None},
    ])
    assert rules == [{"field": "user", "op": "eq", "value": "5"},
                     {"field": "b", "op": "empty", "value": ""}]


def test_normalize_filters():
    assert dfr.normalize_filters(None) == dfr.default_feed()["filters"]
    out = dfr.normalize_filters({"alert_type": " SUB ", "tier": " 2000 ", "match": "ANY",
                                 "users_allow": " a ", "users_block": " b ", "cooldown_ms": "10",
                                 "max_per_minute": -1, "dedupe_ms": 5.5, "skip_first": "x",
                                 "rules": [{"field": "f", "op": "gt", "value": 1}]})
    assert out == {"alert_type": "sub", "alert_types": ["sub"], "tier": "2000",
                   "rules": [{"field": "f", "op": "gt", "value": "1"}],
                   "match": "any", "users_allow": "a", "users_block": "b", "cooldown_ms": 10,
                   "max_per_minute": 0, "dedupe_ms": 5, "skip_first": 0}
    assert dfr.normalize_filters({"match": "some", "alert_type": "  "})["match"] == "all"
    assert dfr.normalize_filters({"alert_type": "  "})["alert_type"] == "any"
    assert dfr.normalize_filters({"tier": "  "})["tier"] == "any"
    # several alert types: the single alert_type becomes "any" and the list holds them
    many = dfr.normalize_filters({"alert_type": "bit", "alert_types": ["SUB", " ", "any", "bit"]})
    assert many["alert_types"] == ["sub", "bit"] and many["alert_type"] == "any"
    assert dfr.normalize_filters({"alert_types": "bad"})["alert_types"] == []


# ---------------------------------------------------------------- normalize_feed

def test_normalize_feed_defaults_from_garbage():
    f = dfr.normalize_feed("garbage", "list", 2)
    assert f["id"] == "feed3" and f["enabled"] is True
    assert f["source"]["kind"] == "event" and f["source"]["events"] == ["instant_alert", "next_alert"]
    assert f["actions"][0]["target"] == "list_add"
    assert f["value"]["round"] == "" and f["value"]["number"] == ""


def test_normalize_feed_full():
    raw = {
        "id": " my ", "enabled": 0, "label": " L ",
        "source": {"kind": "TEMPLATE_OUTPUT", "events": "single",
                   "template_output": {"template": " t ", "event": " e ", "match": {1: "x"}},
                   "value": {"source": "alert.amount"}, "refresh_ms": "250",
                   "refresh_on": [" a ", "", None, "b"]},
        "filters": {"alert_type": "raid"},
        "mapping": {"text_field": " t ", "value_field": " v ", "template": " {x} ", "split_field": " s ",
                    "prefix": "$", "suffix": "!", "decimals": "2", "fallback": "-"},
        "timing": {"delay_ms": "100"},
        "target": {"id": "wheel_spin", "options": {"a": [1]}},
        "unknown": True,
    }
    f = dfr.normalize_feed(raw, "wheel")
    assert f["id"] == "my" and f["enabled"] is False and f["label"] == "L"
    src = f["source"]
    assert src["kind"] == "template_output" and src["events"] == ["single"]
    assert src["template_output"] == {"template": "t", "event": "e", "match": {"1": "x"}}
    assert src["value"] == {"source": "alert.amount", "kind": "data_source"}
    assert src["refresh_ms"] == 250 and src["refresh_on"] == ["a", "b"]
    assert f["filters"]["alert_type"] == "raid"
    # the old mapping folds into value: value_field -> formula, prefix/template/suffix -> text
    assert f["value"] == {"number": "{v}", "text": "$ {x} !", "split_field": "s", "round": 2,
                          "min": "", "max": "", "fallback": "-"}
    assert f["timing"] == {"delay_ms": 100}
    assert f["actions"] == [{"target": "wheel_spin", "options": {"a": [1]}, "amount": "result",
                             "fixed": 1, "unit": "", "when": ""}]
    assert "unknown" not in f and "mapping" not in f and "target" not in f
    raw["target"]["options"]["a"].append(2)
    assert f["actions"][0]["options"] == {"a": [1]}  # deep copied


def test_use_the_last_alert_at_load_is_kept_only_when_on():
    raw = {"id": "a", "source": {"kind": "event", "events": ["instant_alert"], "fill_last": True}}
    assert dfr.normalize_feed(raw, "text")["source"]["fill_last"] is True
    for off in (False, None, "yes", 1):
        raw["source"]["fill_last"] = off
        assert "fill_last" not in dfr.normalize_feed(raw, "text")["source"]
    raw["source"].update(fill_last=True, kind="value")
    assert "fill_last" not in dfr.normalize_feed(raw, "text")["source"]


def test_latest_recipes_survive_a_refresh():
    latest = [r for r in dfr.recipes_for("text") + dfr.recipes_for("data_display") if r["label"].startswith("Latest ")]
    assert latest and all(r["feed"]["source"].get("fill_last") is True for r in latest)
    others = [r for r in dfr.recipes_for("list") + dfr.recipes_for("counter")]
    assert others and not any("fill_last" in r["feed"]["source"] for r in others)


def test_a_top_value_keeps_its_period():
    value = {"kind": "data_source", "source": "top.bits.username", "top_period": "week"}
    src = dfr.normalize_feed({"id": "a", "source": {"kind": "value", "value": value}}, "text")["source"]
    assert src["value"]["top_period"] == "week"


def test_normalize_feed_events_and_targets():
    # non-event kinds without events get an empty list
    f = dfr.normalize_feed({"source": {"kind": "value"}}, "text")
    assert f["source"]["events"] == []
    # explicit events key that is not a list -> empty for event kind
    f = dfr.normalize_feed({"source": {"kind": "event", "events": 5}}, "text")
    assert f["source"]["events"] == []
    # unknown kind -> event; invalid target for block -> default
    f = dfr.normalize_feed({"source": {"kind": "weird"}, "target": {"id": "nope"}}, "text")
    assert f["source"]["kind"] == "event" and f["actions"][0]["target"] == "set_text"
    # no block type: any target id accepted
    f = dfr.normalize_feed({"target": {"id": "anything", "options": "bad"}})
    assert f["actions"][0]["target"] == "anything" and f["actions"][0]["options"] == {}
    # refresh_on non-list
    f = dfr.normalize_feed({"source": {"refresh_on": "x"}})
    assert f["source"]["refresh_on"] == []


# ---------------------------------------------------------------- legacy feed migration

def test_migrate_legacy_feeds_non_dict_and_plain():
    assert dfr.migrate_legacy_feeds("x") == []
    assert dfr.migrate_legacy_feeds({"type": "image"}) == []


def test_migrate_legacy_list_variants():
    assert dfr.migrate_legacy_feeds({"type": "list", "props": {"source": "manual"}}) == []
    (f,) = dfr.migrate_legacy_feeds({"type": "list", "props": {"source": "giveaway"}})
    assert f["source"]["events"] == ["giveaway_entry", "giveaway_winner"]
    assert f["value"]["split_field"] == "winners" and f["value"]["text"] == "{username}"
    assert f["actions"][0]["target"] == "list_add"
    assert dfr.migrate_legacy_feeds({"type": "list", "props": {"source": "payload"}}) == []
    (f,) = dfr.migrate_legacy_feeds({"type": "list", "props": {"source": "payload", "source_event": " ev ",
                                                               "row_template": "{a}", "text_field": "t"}})
    assert f["source"]["events"] == ["ev"] and f["value"]["text"] == "{a}"
    (f,) = dfr.migrate_legacy_feeds({"type": "list", "props": {"alert_type": " RAID "}})
    assert f["filters"]["alert_type"] == "raid" and f["source"]["events"] == ["instant_alert", "next_alert"]
    (f,) = dfr.migrate_legacy_feeds({"type": "list", "props": "bad"})
    assert f["filters"]["alert_type"] == "any"


def test_migrate_legacy_wheel_stat_card_poll():
    assert dfr.migrate_legacy_feeds({"type": "wheel", "props": {"source": "static"}}) == []
    (f,) = dfr.migrate_legacy_feeds({"type": "wheel", "props": {"source": "giveaway"}})
    assert f["actions"][0]["target"] == "wheel_spin"
    assert f["actions"][0]["options"] == {"segments_field": "pool_entries", "land_field": "winners"}
    assert dfr.migrate_legacy_feeds({"type": "stat_card"}) == []
    (f,) = dfr.migrate_legacy_feeds({"type": "stat_card", "stat_source": {"kind": "session_stat", "key": "follows"}})
    assert f["source"]["kind"] == "value" and f["source"]["refresh_ms"] == 1000
    assert f["source"]["value"] == {"kind": "session_stat", "key": "follows", "source": ""}
    assert f["actions"][0]["target"] == "set_value"
    for t in ("poll", "now_playing"):
        (f,) = dfr.migrate_legacy_feeds({"type": t})
        assert f["actions"][0]["target"] == "repaint"


def test_migrate_legacy_data_display_text():
    assert dfr.migrate_legacy_feeds({"type": "text", "text_mode": "data_display"}) == []
    (f,) = dfr.migrate_legacy_feeds({"type": "marquee", "text_mode": "data_display", "data_display": {
        "source": {"kind": "data_source", "source": "x"}, "poll_interval_ms": 500,
        "refresh_on": ["a", "", None]}})
    assert f["source"]["value"] == {"kind": "data_source", "source": "x"}
    assert f["source"]["refresh_ms"] == 500 and f["source"]["refresh_on"] == ["a"]
    assert f["actions"][0]["target"] == "set_text"
    (f,) = dfr.migrate_legacy_feeds({"type": "text", "text_mode": "data_display", "data_display": {"source": "bad"}})
    assert f["source"]["value"] == {"kind": "data_source", "source": ""}


def test_legacy_wiring_gets_readable_rule_names():
    """VList-6: rules built from pre-unification wiring aren't an unnamed "Rule 3"."""
    def label(el):
        (f,) = dfr.migrate_legacy_feeds(el)
        return f["label"]

    # Doing what the block's starting rule does: the starting rule's name.
    assert label({"type": "list"}) == dfr.STARTING_RULE_LABELS["list"] == "Every alert adds a row"
    assert label({"type": "list", "props": {"source": "alerts", "alert_type": "any"}}) == "Every alert adds a row"
    assert label({"type": "stat_card", "stat_source": {"kind": "session_stat"}}) == "Show the statistic"
    for t in ("poll", "prediction", "now_playing"):
        assert label({"type": t}) == dfr.STARTING_RULE_LABELS[t]
    # Anything narrower: when it runs and what it does, like migrated old rules.
    assert label({"type": "list", "props": {"alert_type": "follow"}}) == "On follow: add row"
    assert label({"type": "list", "props": {"source": "giveaway"}}) == "On giveaway entry and more: add row"
    assert label({"type": "list", "props": {"source": "payload", "source_event": "chat_message"}}).endswith(": add row")
    assert label({"type": "wheel", "props": {"source": "giveaway"}}) == "On giveaway winner: spin wheel"
    assert label({"type": "text", "text_mode": "data_display",
                  "data_display": {"source": {"kind": "data_source", "source": "alert.username"}}}) == \
        "Live value: replace text"
    # Old counter rules and data displays that only named a source are named too.
    model = {"elements": [
        {"id": "c", "type": "counter", "counter": {"rules": [{"event": "next_alert", "filter": {"alert_type": "follow"}}]}},
        {"id": "d", "type": "data_display", "data_display": {"source": {"kind": "data_source", "source": "alert.username"}}},
    ]}
    assert dfr.migrate_counter_rules(model) is True
    assert [f["label"] for e in model["elements"] for f in e["data_feed"]] == [
        "On follow: add to counter", "Live value: show value"]


def test_legacy_wiring_names_survive_the_load_migrations_and_a_round_trip():
    """The whole load chain (template_parser_back) on an old List with old rules, then saved
    (JSON) and loaded again: every rule has a name and nothing changes the second time."""
    model = {"template_name": "old", "alert_system": "instant", "elements": [
        {"id": "lst", "type": "list", "props": {"source": "alerts"},
         "bindings": [{"event": "instant_alert", "action": "list_add", "args": {"literal": "someone"},
                       "filter": {"alert_type": "follow"}}]},
        {"id": "dd", "type": "text", "text_mode": "data_display",
         "data_display": {"source": {"kind": "data_source", "source": "alert.username"}, "refresh_on": ["instant_alert"]}},
    ]}

    def load(m):
        dfr.migrate_model_feeds(m)
        dfr.migrate_legacy_element_types(m)
        dfr.migrate_counter_rules(m)
        dfr.migrate_bindings_to_feeds(m)
        return m

    first = load(model)
    labels = {e["id"]: [f["label"] for f in e["data_feed"]] for e in first["elements"]}
    assert labels["lst"] == ["On follow: add row", "Every alert adds a row"]
    assert labels["dd"] == ["Live value: replace text"]
    assert all(lbl for lbls in labels.values() for lbl in lbls)
    again = load(json.loads(json.dumps(first)))
    assert again == first
    # Feeds stay named through normalisation (what codegen and the editor read).
    for el in again["elements"]:
        assert [f["label"] for f in dfr.effective_feeds(el)] == labels[el["id"]]


# ---------------------------------------------------------------- counter rules

def test_rule_to_feed_event_with_filters():
    rule = {"event": " next_alert ", "operation": "DECREMENT",
            "filters": {"rules": [{"field": "x", "op": "eq", "value": 1}]},
            "filter": {"alert_type": "SUB", "tier": 2000, "username": "bob", "empty": ""},
            "delta": {"kind": "payload", "field": "amount", "alert_type_filter": "bit",
                      "tier_filter": "3000"}}
    f = dfr._rule_to_feed(rule, 0)
    assert f["id"] == "rule1" and f["source"]["events"] == ["next_alert"]
    assert f["filters"]["alert_type"] == "bit" and f["filters"]["tier"] == "3000"
    assert {"field": "username", "op": "eq", "value": "bob"} in f["filters"]["rules"]
    assert {"field": "x", "op": "eq", "value": "1"} in f["filters"]["rules"]
    assert f["actions"][0]["target"] == "counter_decrement"
    # a delta kind with no formula form is kept for the runtime
    assert f["actions"][0]["options"]["delta"]["field"] == "amount" and f["value"]["number"] == ""


def test_rule_to_feed_streamdeck_and_failures():
    f = dfr._rule_to_feed({"trigger": "streamdeck", "streamdeck_action": "add", "operation": "bogus"}, 1)
    assert f["source"]["events"] == ["streamdeck_template_action"]
    assert f["filters"]["rules"] == [{"field": "actionName", "op": "eq", "value": "add"}]
    assert f["actions"][0]["target"] == "counter_increment"
    assert f["value"]["number"] == "1" and "delta" not in f["actions"][0]["options"]
    assert dfr._rule_to_feed({"trigger": "streamdeck"}, 0) is None
    assert dfr._rule_to_feed({"event": "  "}, 0) is None
    f = dfr._rule_to_feed({"event": "e", "filter": {"alert_type": "  "}, "delta": {"alert_type_filter": "any"}}, 0)
    assert f["filters"]["alert_type"] == "any"


def test_migrate_counter_rules():
    assert dfr.migrate_counter_rules("x") is False
    assert dfr.migrate_counter_rules({"legacy": True, "elements": []}) is False
    model = {"elements": [
        "junk",
        {"id": "plain", "type": "text"},
        {"id": "norules", "type": "counter", "counter": {"rules": []}},
        {"id": "img", "type": "image", "counter": {"rules": [{"event": "e"}]}},
        {"id": "c", "type": "counter", "data_feed": [{"id": "rule1"}, "junk"],
         "counter": {"rules": [{"event": "a"}, "junk", {"event": ""}, {"event": "b", "operation": "reset"}]}},
        {"id": "tc", "type": "text", "text_mode": "counter", "counter": {"rules": [{"event": "x"}]}},
    ]}
    assert dfr.migrate_counter_rules(model) is True
    c = model["elements"][4]
    assert [f["id"] for f in c["data_feed"]] == ["rule1", "rule2", "rule3"]
    assert c["data_feed"][2]["actions"][0]["target"] == "counter_reset"
    assert c["counter"]["rules"] == []
    assert model["elements"][3]["counter"]["rules"] == [{"event": "e"}]
    assert model["elements"][5]["data_feed"][0]["source"]["events"] == ["x"]
    assert dfr.migrate_counter_rules(model) is False


def test_migrate_counter_rules_id_collision():
    model = {"elements": [{"id": "c", "type": "counter", "data_feed": [{"id": "rule2"}],
                           "counter": {"rules": [{"event": "a"}]}}]}
    dfr.migrate_counter_rules(model)
    assert [f["id"] for f in model["elements"][0]["data_feed"]] == ["rule2", "rule2_2"]


def test_migrate_display_sources():
    model = {"elements": [
        "junk",
        {"type": "image"},
        {"type": "data_display", "data_display": {"source": {"source": " "}}},
        {"type": "data_display"},
        {"type": "data_display", "data_display": {"source": {"source": "x"}},
         "data_feed": [{"target": {"id": "set_text"}}]},
        {"type": "data_display", "data_display": {"source": {"kind": "data_source", "source": "alert.amount"},
                                                  "poll_interval_ms": 250}},
        {"type": "marquee", "text_mode": "data_display",
         "data_display": {"source": {"source": "y"}, "refresh_on": ["evt"]}},
    ]}
    assert dfr._migrate_display_sources(model) is True
    dd = model["elements"][5]["data_feed"][0]
    assert dd["id"] == "display1" and dd["source"]["refresh_ms"] == 250
    assert dd["source"]["refresh_on"] == ["instant_alert", "next_alert"]
    assert dd["actions"][0]["target"] == "set_text"
    mq = model["elements"][6]["data_feed"][0]
    assert mq["source"]["refresh_on"] == ["evt"]
    assert len(model["elements"][4]["data_feed"]) == 1
    assert dfr._migrate_display_sources(model) is False


def test_migrate_counter_rules_reports_display_migration():
    model = {"elements": [{"type": "data_display", "data_display": {"source": {"source": "x"}}}]}
    assert dfr.migrate_counter_rules(model) is True


# ---------------------------------------------------------------- effective feeds / types / model

def test_effective_feeds():
    assert dfr.effective_feeds("x") == []
    el = {"type": "text", "data_feed": [{"target": {"id": "set_text"}}, "junk"]}
    feeds = dfr.effective_feeds(el)
    assert [f["id"] for f in feeds] == ["feed1", "feed2"]
    assert dfr.effective_feeds({"type": "poll"})[0]["actions"][0]["target"] == "repaint"
    assert dfr.effective_feeds({"type": "poll", "data_feed": []}) == []


def test_migrate_legacy_element_types():
    assert dfr.migrate_legacy_element_types([]) is False
    assert dfr.migrate_legacy_element_types({"legacy": True}) is False
    model = {"elements": [
        "junk",
        {"type": "text", "text_mode": "counter", "props": "bad"},
        {"type": "marquee", "text_mode": "data_display", "props": {"speed": 3}},
        {"type": "text", "text_mode": "static"},
        {"type": "image", "text_mode": "counter"},
    ]}
    assert dfr.migrate_legacy_element_types(model) is True
    a, b = model["elements"][1], model["elements"][2]
    assert a == {"type": "counter", "props": {}}
    assert b["type"] == "data_display" and "text_mode" not in b
    assert b["props"] == {"speed": 3, "scroll": True, "direction": "left", "gap": 48}
    assert model["elements"][3]["type"] == "text"
    assert dfr.migrate_legacy_element_types(model) is False


def test_migrate_model_feeds():
    assert dfr.migrate_model_feeds(None) is False
    assert dfr.migrate_model_feeds({"legacy": True, "elements": [{}]}) is False
    model = {"elements": ["junk", {"type": "poll"}, {"type": "text", "data_feed": ["keep"]}]}
    assert dfr.migrate_model_feeds(model) is True
    assert model["elements"][1]["data_feed"][0]["actions"][0]["target"] == "repaint"
    assert model["elements"][2]["data_feed"] == ["keep"]
    assert dfr.migrate_model_feeds(model) is False


# ---------------------------------------------------------------- resave scan

def _sidecar(folder, name, model):
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{name}.spore.json").write_text(
        model if isinstance(model, str) else json.dumps(model), encoding="utf-8")


def test_templates_needing_widget_resave(tmp_path, monkeypatch):
    monkeypatch.setattr(path_utils, "get_template_path", lambda rel="": str(tmp_path))
    spore = tmp_path / "_spore"
    _sidecar(spore, "a_text_counter", {"template_name": "A", "elements": [
        "junk", {"type": "text", "text_mode": "Counter"}, {"type": "text", "text_mode": "data_display"}]})
    _sidecar(spore, "b_counter_rules", {"elements": [{"type": "counter", "counter": {"rules": [{}]}}]})
    _sidecar(spore, "c_clean", {"elements": [{"type": "counter", "counter": "bad"}]})
    _sidecar(spore, "d_bad", "{broken")
    _sidecar(spore, "e_list", "[1]")
    _sidecar(spore, "f_display", {"elements": [{"type": "marquee", "text_mode": "data_display"}]})
    assert dfr.templates_needing_widget_resave() == [
        {"template": "A", "mode": "counter"},
        {"template": "b_counter_rules", "mode": "counter"},
        {"template": "f_display", "mode": "data_display"},
    ]


def test_templates_needing_widget_resave_glob_error(tmp_path, monkeypatch):
    import glob

    monkeypatch.setattr(path_utils, "get_template_path", lambda rel="": str(tmp_path))
    monkeypatch.setattr(glob, "glob", lambda p: (_ for _ in ()).throw(OSError("x")))
    assert dfr.templates_needing_widget_resave() == []


# ---------------------------------------------------------------- catalog

def test_get_data_catalog(monkeypatch):
    monkeypatch.setattr(template_outputs, "list_template_outputs", lambda refresh=False: [{"event": "x"}])
    monkeypatch.setattr(template_outputs, "merge_into_events", lambda events: events)
    cat = dfr.get_data_catalog()
    json.dumps(cat)
    assert cat["template_outputs"] == [{"event": "x"}]
    assert set(cat["targets"]) == set(dfr.BLOCK_TYPES)
    assert set(cat["default_feed"]) == set(dfr.BLOCK_TYPES)
    assert set(cat["block_outputs"]) == set(dfr.BLOCK_OUTPUTS)
    assert cat["operators"][0]["id"] == "eq" and cat["formatters"][0]["id"] == "number"
    assert cat["alert_field_types"]["tier"] == ["sub", "resub", "giftsub"]
    assert cat["events"] and cat["actions"] and cat["sources"]


# ---------------------------------------------------------------- v1 -> v2 conversion

def _v1(target, options=None, mapping=None, filters=None):
    return {"id": "f", "source": {"kind": "event", "events": ["next_alert"]}, "filters": filters or {},
            "mapping": mapping or {}, "target": {"id": target, "options": options or {}}}


def test_v1_counter_deltas_become_formulas():
    def conv(delta, filters=None):
        return dfr.normalize_feed(_v1("counter_increment", {"delta": delta}, filters=filters), "counter")

    assert conv({"kind": "fixed", "value": 5})["value"]["number"] == "5"
    assert conv({"kind": "random_int", "min": 1, "max": 6})["value"]["number"] == "random(1, 6)"
    assert conv({"kind": "random_float", "min": 0.5, "max": 2, "decimals": 1})["value"]["number"] \
        == "round(randomf(0.5, 2), 1)"
    assert conv({"kind": "data_source", "source": "alert.amt_cheered"})["value"]["number"] == "{amt_cheered}"
    assert conv({"kind": "data_source", "source": "alert.amount", "fallback": 3})["value"]["number"] \
        == "number({amount}, 3)"
    gift = conv({"kind": "data_source", "source": "sub.gift_sub"})
    assert gift["value"]["number"] == "{gift_qty}" and gift["filters"]["alert_types"] == ["giftsub"]
    # an existing alert filter wins over the one implied by the source
    kept = conv({"kind": "data_source", "source": "sub.new_sub"}, {"alert_type": "resub"})
    assert kept["value"]["number"] == "1" and kept["filters"]["alert_types"] == ["resub"]
    for f in (gift, kept):
        assert "delta" not in f["actions"][0]["options"]
    # a value field plus a fixed delta: the field is the formula, the delta a fixed amount
    both = dfr.normalize_feed(_v1("counter_increment", {"delta": {"kind": "fixed", "value": 2}},
                                  mapping={"value_field": "pts"}), "counter")
    assert both["value"]["number"] == "{pts}"
    assert both["actions"][0]["amount"] == "fixed" and both["actions"][0]["fixed"] == 2


def test_v1_subathon_and_train_math_becomes_a_formula():
    f = dfr.normalize_feed(_v1("subathon_add", {"seconds": 30, "amount_field": "gift_qty", "per_amount": 60}),
                           "subathon_timer")
    assert f["value"]["number"] == "30 + {gift_qty} * 60"
    assert f["actions"][0]["unit"] == "s" and f["actions"][0]["options"] == {}
    assert dfr.normalize_feed(_v1("subathon_add", {"seconds": 0}), "subathon_timer")["value"]["number"] == "0"
    assert dfr.normalize_feed(_v1("subathon_add"), "subathon_timer")["value"]["number"] == "60"
    t = dfr.normalize_feed(_v1("train_add", {"amount_field": "gift_qty"}), "train_meter")
    assert t["value"]["number"] == "{gift_qty}" and t["actions"][0]["options"] == {}
    one = dfr.normalize_feed(_v1("train_add"), "train_meter")["actions"][0]
    assert one["amount"] == "fixed" and one["fixed"] == 1


def test_v1_text_field_renames_username_in_the_template():
    f = dfr.normalize_feed(_v1("set_text", mapping={"text_field": "user.name", "template": "Hi {username|upper}"}),
                           "text")
    assert f["value"]["text"] == "Hi {user.name|upper}"
    f = dfr.normalize_feed(_v1("set_text", mapping={"text_field": "who"}), "text")
    assert f["value"]["text"] == "{who}"
    f = dfr.normalize_feed(_v1("set_text", mapping={"prefix": "$", "value_field": "amount"}), "text")
    assert f["value"]["text"] == "${value}" and f["value"]["number"] == "{amount}"


def test_v2_feed_is_kept_and_cleaned():
    raw = {"id": "a", "v": 2, "source": {"kind": "event", "events": ["next_alert"]},
           "value": {"number": " {amount} * 2 ", "round": 9, "min": "1", "max": "x"},
           "actions": [{"target": "subathon_add", "amount": "FIXED", "fixed": "5", "unit": "MIN", "when": " {x} > 1 "},
                       {"target": "nope"}, "junk"]}
    f = dfr.normalize_feed(raw, "subathon_timer")
    assert f["value"]["number"] == "{amount} * 2" and f["value"]["round"] == 6
    assert f["value"]["min"] == 1 and f["value"]["max"] == ""
    assert f["actions"][0] == {"target": "subathon_add", "options": {}, "amount": "fixed", "fixed": 5,
                               "unit": "min", "when": "{x} > 1"}
    assert f["actions"][1]["target"] == dfr.DEFAULT_TARGET["subathon_timer"] and len(f["actions"]) == 2
    # an explicit empty action list stays empty (the problem checker reports it)
    assert dfr.normalize_feed({"v": 2, "actions": []}, "text")["actions"] == []
    assert dfr.normalize_feed(f, "subathon_timer") == f


def test_feed_target_ids_and_is_v2():
    assert dfr.feed_target_ids("x") == [] and dfr.feed_target_ids({}) == []
    assert dfr.feed_target_ids({"target": {"id": "show"}}) == ["show"]
    assert dfr.feed_target_ids({"actions": [{"target": "a"}, "junk", {}]}) == ["a", ""]
    assert dfr.is_v2_feed({"v": 2}) and dfr.is_v2_feed({"v": "2"}) and not dfr.is_v2_feed({"v": 1})


def test_migrate_model_feeds_converts_v1_rows():
    model = {"elements": [{"id": "c", "type": "counter",
                           "data_feed": [_v1("counter_increment", {"delta": {"kind": "fixed", "value": 3}}), "junk"]}]}
    assert dfr.migrate_model_feeds(model) is True
    (f,) = model["elements"][0]["data_feed"]
    assert f["v"] == 2 and f["value"]["number"] == "3" and f["actions"][0]["target"] == "counter_increment"
    assert dfr.migrate_model_feeds(model) is False


# ---------------------------------------------------------------- recipes / catalog / problems

def test_recipes_are_valid_v2_feeds_without_problems():
    for block, recipes in dfr.FEED_RECIPES.items():
        built = dfr.recipes_for(block)
        assert [r["id"] for r in built] == [r["id"] for r in recipes]
        for r in built:
            feed = r["feed"]
            assert feed["v"] == 2 and feed["actions"][0]["target"] in dfr.target_ids_for(block), (block, r["id"])
            model = {"elements": [{"id": "e", "type": block, "data_feed": [feed]}]}
            # "Show in one OBS scene" waits for the user to pick the scene.
            want = ["No OBS scene is picked for the live value."] if r["id"] == "show_in_scene" else []
            assert [p["message"] for p in dfr.feed_problems(model)] == want, (block, r["id"])
    assert dfr.recipes_for("nope") == []


def test_self_updating_live_values_and_the_timer():
    feed = dfr.normalize_feed({"v": 2, "source": {"kind": "event", "events": ["timer_tick"]}}, "text")
    assert feed["source"]["timer"] == {"minutes": 15, "spread": 0, "only_live": False}
    for raw, want in (({"minutes": "5", "spread": 9, "only_live": 1}, {"minutes": 5, "spread": 2.5, "only_live": True}),
                      ({"minutes": 0}, {"minutes": 15, "spread": 0, "only_live": False}),
                      ({"minutes": -3, "spread": -1}, {"minutes": 15, "spread": 0, "only_live": False}),
                      ({"minutes": 1e9, "spread": "x"}, {"minutes": 1440, "spread": 0, "only_live": False}),
                      ({"minutes": 0.01}, {"minutes": 0.1, "spread": 0, "only_live": False}), ("junk", dfr.normalize_timer({}))):
        assert dfr.normalize_timer(raw) == want
    plain = dfr.normalize_feed({"v": 2, "source": {"kind": "event", "events": ["next_alert"]}}, "text")
    assert "timer" not in plain["source"], "other rules stay as they were"
    for source, message in (("variable", "No variable"), ("obs.muted", "No audio source")):
        for which, count in (("", 1), ("x", 0)):
            value = {"kind": "data_source", "source": source, "source_id": which}
            rule = {"v": 2, "id": "r", "source": {"kind": "value", "value": value}, "actions": [{"target": "set_text"}]}
            found = [p["message"] for p in dfr.feed_problems({"elements": [{"id": "e", "type": "text", "data_feed": [rule]}]})]
            assert len(found) == count and all(f.startswith(message) for f in found)


def test_moment_recipes_hide_the_block_until_its_moment():
    for block in ("image", "subathon_timer", "poll"):
        built = {r["id"]: r["feed"] for r in dfr.recipes_for(block)}
        for rid in ("show_while_live", "show_in_scene", "show_timer"):
            assert dfr.feed_shows_element(built[rid]), (block, rid)
            assert built[rid]["filters"]["alert_types"] == [] and built[rid]["value"]["number"] == ""
        assert built["show_timer"]["source"]["timer"]["only_live"] is True
    assert "show_while_live" not in [r["id"] for r in dfr.recipes_for("audio")]


def test_alert_pictures_are_known_fields():
    rule = {"v": 2, "id": "r", "source": {"kind": "event", "events": ["next_alert"]}, "value": {"text": ""},
            "actions": [{"target": "set_src", "text": "{images.avatar}"}]}
    assert dfr.feed_problems({"elements": [{"id": "e", "type": "image", "data_feed": [rule]}]}) == []


def test_categorize_event():
    assert dfr.categorize_event("obs_scene_changed") == dfr.categorize_event("timer_tick") == "stream_obs"
    assert dfr.categorize_event("next_alert") == "alerts"
    assert dfr.categorize_event("heart_rate_update") == "heart"
    assert dfr.categorize_event("archipelago_message") == "archipelago"
    assert dfr.categorize_event("whatever") == "other"


def test_catalog_has_v2_keys():
    cat = dfr.get_data_catalog()
    for key in ("alert_kinds", "source_categories_v2", "hidden_source_events", "recipes", "formula_functions",
                "action_units"):
        assert key in cat, key
    assert "subathon_timer" in cat["recipes"]


def _problems(feed, etype="counter"):
    return dfr.feed_problems({"elements": [{"id": "e", "type": etype, "data_feed": [feed]}]})


def _msgs(feed, etype="counter"):
    return [(p["severity"], p["message"]) for p in _problems(feed, etype)]


def test_feed_problems():
    assert dfr.feed_problems(None) == [] and dfr.feed_problems({"legacy": True, "elements": []}) == []
    good = dfr.default_feed("counter", "ok")
    good["value"]["number"] = "{amount}"
    assert _problems(good) == []
    off = dict(good, enabled=False, actions=[])
    assert _problems(off) == []

    bad = copy.deepcopy(good)
    bad["source"]["events"] = []
    assert ("error", "No event is chosen, so this rule never runs.") in _msgs(bad)

    bad = copy.deepcopy(good)
    bad["source"]["events"] = ["no_such_event"]
    assert any(s == "warning" and "Unknown event" in m for s, m in _msgs(bad))

    bad = copy.deepcopy(good)
    bad["value"]["number"] = "{amount} *"
    assert any(s == "error" and "formula has a problem" in m for s, m in _msgs(bad))

    bad = copy.deepcopy(good)
    bad["value"]["number"] = "{not_a_field} + 1"
    assert any("{not_a_field}" in m for _, m in _msgs(bad))

    bad = copy.deepcopy(good)
    bad["actions"] = []
    assert ("error", "This rule has no action, so nothing happens.") in _msgs(bad)

    bad = copy.deepcopy(good)
    bad["actions"][0]["when"] = "(("
    assert any("only if" in m for _, m in _msgs(bad))

    v1 = _v1("bogus_target")
    assert any("bogus_target" in m for _, m in _msgs(v1))

    value = dfr.default_feed("text", "v")
    value["source"] = {"kind": "value", "value": {"kind": "data_source", "source": ""}}
    assert any("No live value" in m for _, m in _msgs(value, "text"))

    tout = dfr.default_feed("text", "t")
    tout["source"] = {"kind": "template_output", "template_output": {"template": "", "event": ""}}
    assert any("No template output" in m for _, m in _msgs(tout, "text"))


def test_problems_for_things_a_rule_reads_that_are_gone(monkeypatch):
    def warnings(source, **model):
        feed = dfr.default_feed("text", "f")
        feed["source"] = source
        block = {"id": "e", "type": "text", "data_feed": [feed]}
        counter = {"id": "c1", "type": "counter", "counter": {"counter_id": "subs"}}
        found = dfr.feed_problems({"template_name": "mine", "elements": [block, counter], **model})
        return [p["message"] for p in found if p["severity"] == "warning"]

    def counter_source(cid):
        return {"kind": "value", "value": {"source": "counter", "source_id": cid}}

    assert warnings(counter_source("subs")) == []
    assert any("counter this rule reads" in m for m in warnings(counter_source("gone")))

    rows = [{"template": t, "event": "wheel_result", "match": {"elementId": "w1"}} for t in ("mine", "other")]
    monkeypatch.setattr(template_outputs, "list_template_outputs", lambda *a, **k: rows)

    def output(template, block):
        return {"kind": "template_output",
                "template_output": {"template": template, "event": "wheel_result", "match": {"elementId": block}}}

    assert not any("deleted or renamed" in m for m in warnings(output("other", "w1")))
    assert any("deleted or renamed" in m for m in warnings(output("other", "w2")))
    # This template's own blocks are read from the model: the saved file may be older.
    assert not any("deleted or renamed" in m for m in warnings(output("mine", "c1")))
    assert any("deleted or renamed" in m for m in warnings(output("mine", "w1")))


def test_fields_of_split_rows_are_no_problem():
    feed = dfr.default_feed("list", "f")
    feed["source"]["events"] = ["poll_state"]
    feed["value"].update(number="{votes}", split_field="options")
    assert not any("{votes}" in m for _, m in _msgs(feed, "list"))
    feed["value"]["split_field"] = ""
    assert any("{votes}" in m for _, m in _msgs(feed, "list"))


def test_shipped_templates_have_no_feed_errors():
    """Every shipped Spore sidecar's feeds can run (warnings are allowed until Phase B tidies them)."""
    folder = ROOT / "templates" / "_spore"
    for path in sorted(folder.glob("*.spore.json")):
        if " 2." in path.name:
            continue
        model = json.loads(path.read_text(encoding="utf-8"))
        model = copy.deepcopy(model)
        dfr.migrate_legacy_element_types(model)
        dfr.migrate_counter_rules(model)
        dfr.migrate_model_feeds(model)
        errors = [p for p in dfr.feed_problems(model) if p["severity"] == "error"]
        assert errors == [], (path.name, errors)


def test_migrate_model_feeds_checks_targets_against_the_coming_block_type():
    model = {"elements": [
        {"id": "c", "type": "text", "text_mode": "counter", "data_feed": [_v1("counter_increment")]},
        {"id": "d", "type": "marquee", "text_mode": "data_display", "data_feed": [_v1("set_text")]},
    ]}
    dfr.migrate_model_feeds(model)
    assert model["elements"][0]["data_feed"][0]["actions"][0]["target"] == "counter_increment"
    assert model["elements"][1]["data_feed"][0]["actions"][0]["target"] == "set_text"


def test_credits_finished_output_only_when_not_looping():
    (spec,) = dfr.BLOCK_OUTPUTS["credits"]
    assert dfr._output_applies(spec, {"type": "credits", "props": {"loop": False}})
    assert dfr._output_applies(spec, {"type": "credits"})
    assert not dfr._output_applies(spec, {"type": "credits", "props": {"loop": True}})
    rows = dfr.runtime_output_table([{"id": "c", "type": "credits", "props": {"loop": True}}])
    assert rows == []


def test_subathon_default_feed_adds_a_minute_per_sub_by_quantity():
    f = dfr.default_feed("subathon_timer")
    assert f["label"] == "Subs add time"
    assert f["filters"]["alert_types"] == ["sub", "resub", "giftsub"] and f["filters"]["alert_type"] == "any"
    assert f["value"]["number"] == "if({gift_qty} > 0, {gift_qty}, 1)"
    assert f["actions"][0]["target"] == "subathon_add" and f["actions"][0]["unit"] == "min"
    assert dfr.normalize_feed(f, "subathon_timer") == f
    assert dfr.feed_problems({"elements": [{"id": "s", "type": "subathon_timer", "data_feed": [f]}]}) == []
    # the defaults are copies, and other blocks keep the plain default
    f["filters"]["alert_types"].append("x")
    assert dfr.default_feed("subathon_timer")["filters"]["alert_types"] == ["sub", "resub", "giftsub"]
    assert dfr.default_feed("counter")["label"] == "" and dfr.default_feed("counter")["value"]["number"] == ""
    assert "any_sub_time" in [r["id"] for r in dfr.recipes_for("subathon_timer")]


def test_live_value_amount_keeps_which_value_through_normalize_and_a_save():
    """C1: "Change a counter" with a live value keeps the details the Source step's live value
    has (Database path and key, Twitch API rule and path, alert type, tier); blanks and "any"
    aren't written, and an older action keeps its exact shape."""
    action = {"target": "counter_adjust", "options": {"counter_id": "c", "operation": "increment"},
              "amount": "source", "source": "runtime", "runtime_path": " scores ", "runtime_key": "top", "fallback": 0,
              "twitch_binding": "", "alert_type_filter": "any", "tier_filter": "any"}
    feed = dfr.normalize_feed({"source": {"kind": "event", "events": ["go"]}, "actions": [action]}, "counter")
    a = feed["actions"][0]
    assert (a["source"], a["runtime_path"], a["runtime_key"], a["fallback"]) == ("runtime", "scores", "top", 0)
    for gone in ("twitch_binding", "twitch_path", "alert_type_filter", "tier_filter"):
        assert gone not in a
    tw = dfr.normalize_feed({"actions": [dict(action, source="twitch", twitch_binding="req1", twitch_path="data.0.n",
                                              alert_type_filter="bit", tier_filter="3000")]}, "counter")["actions"][0]
    assert (tw["twitch_binding"], tw["twitch_path"], tw["alert_type_filter"], tw["tier_filter"]) == ("req1", "data.0.n", "bit", "3000")
    # a saved template round-trips unchanged
    again = json.loads(json.dumps(feed))
    assert dfr.normalize_feed(again, "counter") == feed
    # other amounts never carry them
    fixed = dfr.normalize_feed({"actions": [dict(action, amount="fixed", fixed=3)]}, "counter")["actions"][0]
    assert "runtime_path" not in fixed and "source" not in fixed


def test_counter_goal_output_fields_have_distinct_names():
    """B3: the counter's goal output lists each field once by name ("Goal reached", "Goal")."""
    for etype, outs in dfr.BLOCK_OUTPUTS.items():
        for out in outs:
            labels = [p["label"] for p in out["payload"]]
            assert len(labels) == len(set(labels)), (etype, out["id"], labels)
    goal = [o for o in dfr.BLOCK_OUTPUTS["counter"] if o["event"] == "goal_reached"][0]
    names = {p["key"]: p["label"] for p in goal["payload"]}
    assert (names["goal"], names["max"], names["elementId"]) == ("Goal reached", "Goal", "Block")


def test_rule_auto_labels_are_short():
    """D3: names for rules nobody named drop "With a", "From the", "this" and "the"."""
    L = dfr.rule_auto_label
    assert L({"actions": [{"target": "set_text"}], "source": {"kind": "streamdeck"}}, "text") == "Stream Deck key: replace text"
    assert L({"actions": [{"target": "set_text"}], "source": {"kind": "twitch_api"}}, "text") == "Twitch API: replace text"
    assert L({"actions": [{"target": "hide"}], "source": {"kind": "template_output"}}, "text") == "Another template: hide block"
    assert L({"actions": [{"target": "show_for"}, {"target": "flash_class"}], "source": {"kind": "value"}}, "text") == \
        "Live value: show for a few seconds, play animation"


def test_style_action_says_which_property_and_value_and_labels_are_plain():
    rows = [t for t in dfr.get_data_catalog()["targets"]["text"] if t["id"] == "set_style"]
    assert rows and "{options.property|lower}" in rows[0]["describe"]
    assert "{options.fixed}" in rows[0]["describe"]
    # a blank fixed value uses the rule's text, and the line says so
    assert "{text}" in rows[0]["describe_when"]["fixed"][""]
    labels = [o["label"] for rows in dfr.get_data_catalog()["targets"].values() for t in rows for o in t.get("options", [])]
    for bad in ("Volume override (0-1)", "Fill slices from field", "Land on field"):
        assert bad not in labels


def test_hype_cup_block_registration():
    assert "hype_cup" in dfr.BLOCK_TYPES
    assert [t["id"] for t in dfr.BLOCK_TARGETS["hype_cup"]] == [
        "cup_drop", "cup_empty", "cup_shake", "cup_fill", "cup_break", "cup_quake", "cup_launch", "cup_float", "cup_slowmo",
        "cup_damage", "cup_repair"]
    styles = [c["id"] for c in next(t for t in dfr.BLOCK_TARGETS["hype_cup"] if t["id"] == "cup_break")["options"][0]["options"]]
    assert styles == ["coin", "random", "wreck", "hammer", "lightning"]
    feed = dfr.default_feed("hype_cup")
    assert feed["source"]["events"] == ["instant_alert"] and feed["actions"][0]["target"] == "cup_drop"
    assert dfr.feed_problems({"elements": [{"id": "e", "type": "hype_cup", "data_feed": [feed]}]}) == []
    assert [o["event"] for o in dfr.BLOCK_OUTPUTS["hype_cup"]] == [
        "cup_full", "cup_broken", "cup_goal_reached", "cup_emptied", "cup_reward_used", "cup_smashed", "cup_damaged"]


def test_archipelago_feed_block_registration():
    from modules.spore_studio import event_registry

    assert "archipelago_feed" in dfr.BLOCK_TYPES
    assert [t["id"] for t in dfr.BLOCK_TARGETS["archipelago_feed"]] == ["ap_add", "ap_clear"]
    assert dfr.DEFAULT_TARGET["archipelago_feed"] == "ap_add"
    assert dfr.DEFAULT_SOURCE_EVENTS["archipelago_feed"] == ["archipelago_message"]
    feed = dfr.default_feed("archipelago_feed")
    assert feed["label"] == "Show room messages"
    model = {"elements": [{"id": "e", "type": "archipelago_feed", "data_feed": [dict(feed, source={
        "kind": "event", "events": ["archipelago_message"]})]}]}
    assert dfr.feed_problems(model) == []
    events = {e["event"]: e for e in event_registry.get_event_registry()["events"]}
    keys = {p["key"] for p in events["archipelago_message"]["payload"]}
    assert {"text", "category", "sender", "receiver", "item", "item_class", "location", "involves_self"} <= keys


def test_rules_of_the_shipped_overlays_get_nothing_new():
    """New settings are only written into rules that use them, so an old overlay compiles the same."""
    import json
    from pathlib import Path

    seen = 0
    for path in Path("templates/_spore").glob("*.spore.json"):
        for el in json.loads(path.read_text(encoding="utf-8")).get("elements") or []:
            for feed in el.get("data_feed") or []:
                source = dfr.normalize_feed(feed, el.get("type"))["source"]
                assert "timer" not in source, path.name
                seen += 1
    assert seen
