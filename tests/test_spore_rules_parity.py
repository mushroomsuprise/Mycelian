# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Old rules (bindings) do the same thing on stream after they became rules on the feed model.

Each case compiles one template twice with the real codegen: once the old way (the bindings
compiled by ``compile_bindings``, migration switched off) and once the new way (``compile_model``
turns the bindings into feeds). Both pages run in tests/js/helpers/overlay_runner.mjs (fake
browser, socket and clock, seeded Math.random), play the same events and must show the same
thing at every snapshot: visibility, text, classes, position/transform, image, list rows,
counters, and what the page sends (requestIds aside: they are named differently on purpose).
"""

from __future__ import annotations

import copy
import json
import shutil
import subprocess
import sys
from pathlib import Path
from unittest import mock

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from modules.spore_studio import template_codegen as tc  # noqa: E402

NODE = shutil.which("node")
RUNNER = ROOT / "tests" / "js" / "helpers" / "overlay_runner.mjs"
pytestmark = pytest.mark.skipif(NODE is None, reason="needs node")


def _el(eid, etype="text", bindings=None, props=None, **extra):
    el = {"id": eid, "type": etype, "position": {"x": 10, "y": 10}, "size": {"w": 120, "h": 40},
          "props": props if props is not None else {"text": eid}, "bindings": bindings or []}
    el.update(extra)
    return el


def _b(event, action, args=None, chain=None, **extra):
    b = {"event": event, "action": action, "args": args or {}}
    if chain:
        b["chain"] = chain
    b.update(extra)
    return b


def _step(delay, action, args=None):
    return {"delay_ms": delay, "action": action, "args": args or {}}


def _model(elements, system="queue", **extra):
    m = {"template_name": "par", "alert_system": system, "design": {"width": 800, "height": 400},
         "duration_seconds": 1, "elements": elements}
    m.update(extra)
    return m


def _alert(kind="follow", **kw):
    data = {"alert_type": kind, "username": "Ann", "duration": 1}
    data.update(kw)
    return data


SNAP = ["snap"]


def _tick(ms):
    return ["tick", ms]


def _recv(ev, data=None):
    return ["recv", ev, data or {}]


def _counter(eid, initial=0):
    return _el(eid, "text", props={"text": "0"}, text_mode="counter",
               counter={"counter_id": eid, "initial_value": initial, "format": "{value}", "persist": False, "rules": []})


CASES = {
    "show_hide_toggle_on_chat_with_filters": (
        _model([
            _el("t1", bindings=[_b("chat_message", "show", filter={"username": "ann"}),
                                _b("chat_message", "hide", filter={"message": "bye"})]),
            _el("t2", bindings=[_b("custom_ev", "toggle")]),
        ]),
        [SNAP, _recv("chat_message", {"username": "bob", "message": "x"}), SNAP,
         _recv("chat_message", {"username": "ann", "message": "x"}), SNAP,
         _recv("chat_message", {"username": "ann", "message": "bye"}), SNAP,
         _recv("custom_ev"), SNAP, _recv("custom_ev"), SNAP],
    ),
    "show_for_motion_and_overrides_with_chain_at_queue_dequeue": (
        _model([
            _el("a", animations={"anim_in": "fade", "anim_out": "fade", "anim_in_ms": 200, "anim_out_ms": 200},
                bindings=[_b("next_alert", "show_for", {"seconds": 1.5, "anim_in": "motion"},
                             chain=[_step(200, "flash_class"), _step(300, "flash_class", {"class_name": "sporePop", "duration_ms": 900})])]),
            _el("b", animations={"anim_in": "fade", "anim_out": "fade"},
                bindings=[_b("next_alert", "show_for", {"seconds": 0.5, "anim_in": "none", "anim_out": "zoom"})]),
        ], duration_seconds=2),
        [SNAP, _recv("next_alert", _alert(duration=2)), SNAP, _tick(100),
         _recv("next_alert", _alert("sub", duration=2)), SNAP, _tick(150), SNAP, _tick(400), SNAP,
         _tick(400), SNAP, _tick(900), SNAP, _tick(700), SNAP, _tick(500), SNAP, _tick(1500), SNAP,
         _tick(3000), SNAP],
    ),
    "set_text_from_event_literal_blank_marquee_and_container": (
        _model([
            _el("name", bindings=[_b("instant_alert", "set_text", {"from_payload": "username"})]),
            _el("thanks", bindings=[_b("instant_alert", "set_text", {"literal": "Thanks!"})]),
            _el("blank", bindings=[_b("instant_alert", "set_text", {"literal": ""})]),
            _el("missing", bindings=[_b("instant_alert", "set_text", {"from_payload": "nope"})]),
            _el("ticker", "marquee", props={"text": "scroll", "speed": 50},
                bindings=[_b("instant_alert", "set_text", {"from_payload": "message"})]),
            _el("box", "container", props={}, bindings=[_b("instant_alert", "set_text", {"literal": "wipe"})]),
            _el("inner", parent_id="box"),
        ], system="instant"),
        [SNAP, _recv("instant_alert", _alert("sub", message="hello there")), SNAP,
         _recv("instant_alert", _alert("sub", username="Bo", message="again")), SNAP],
    ),
    "set_image_and_visual_src": (
        _model([
            _el("pic", "image", props={"src": "/a.png"}, bindings=[_b("chat_message", "set_image", {"from_payload": "avatar"})]),
            _el("pic2", "image", props={"src": "/a.png"}, bindings=[_b("img_ev", "set_image", {"literal": "/b.png"})]),
            _el("vid", "video", props={"src": "/a.mp4"}, bindings=[_b("img_ev", "set_visual_src", {"from_payload": "url"})]),
        ]),
        [SNAP, _recv("chat_message", {"username": "x"}), SNAP, _recv("chat_message", {"avatar": "/c.png"}), SNAP,
         _recv("img_ev", {"url": "/d.png"}), SNAP],
    ),
    "timer_start_pause_reset": (
        _model([
            _el("clock", "timer", props={"mode": "count_up", "start_seconds": 0, "auto_start": False, "format": "{mm}:{ss}"},
                bindings=[_b("go", "timer_start"), _b("stop", "timer_pause"), _b("again", "timer_reset")]),
        ]),
        [SNAP, _recv("go"), _tick(3000), SNAP, _recv("stop"), _tick(2000), SNAP, _recv("again"), SNAP,
         _recv("go"), _tick(1000), SNAP],
    ),
    "position_transform_jitter_and_flash_chain": (
        _model([
            _el("s", "shape", props={"background_color": "#f00"},
                bindings=[_b("move", "randomize_position", {"x_min": 5, "x_max": 300, "y_min": 0, "y_max": ""},
                             chain=[_step(100, "set_transform", {"translate_x": 10, "translate_y": 20, "rotate_deg": 15, "scale": 1.5}),
                                    _step(0, "flash_class", {"class_name": "sporeShake", "duration_ms": 250}),
                                    _step(400, "transform_jitter", {"rotate_range": 5, "translate_range": 3, "scale_min": 0.9, "scale_max": 1.1}),
                                    _step(50, "set_transform", {"translate_y": "-4"}),
                                    _step(50, "transform_jitter", {})])]),
        ]),
        [SNAP, _recv("move"), SNAP, _tick(100), SNAP, _tick(300), SNAP, _tick(100), SNAP, _tick(50), SNAP,
         _tick(50), SNAP, _recv("move"), _tick(1000), SNAP],
    ),
    "counter_adjust_every_delta_kind": (
        _model([
            _counter("subs"), _counter("other", 7),
            _el("btn", bindings=[
                _b("a", "counter_adjust", {"counter_id": "subs", "operation": "increment", "delta_kind": "fixed", "delta_value": 2}),
                _b("b", "counter_adjust", {"counter_id": "subs", "operation": "increment", "delta_kind": "random_int", "delta_min": 1, "delta_max": 5}),
                _b("c", "counter_adjust", {"counter_id": "subs", "operation": "decrement", "delta_kind": "random_float",
                                           "delta_min": 1, "delta_max": 2, "delta_decimals": 1}),
                _b("d", "counter_adjust", {"counter_id": "subs", "operation": "increment", "delta_kind": "data_source",
                                           "delta_source": "counter", "delta_source_id": "other", "delta_value": 3}),
                _b("e", "counter_adjust", {"counter_id": "subs", "operation": "set", "delta_kind": "fixed", "delta_value": 40}),
                _b("f", "counter_adjust", {"counter_id": "other", "operation": "reset"}),
                _b("g", "counter_adjust", {"counter_id": "subs", "operation": "increment", "delta_kind": "data_source",
                                           "delta_source": "stats", "delta_source_id": "total_subs", "delta_value": 1}),
                _b("h", "counter_adjust", {"counter_id": "subs"}),
                _b("i", "counter_adjust", {"counter_id": "", "delta_value": 9}),
            ]),
        ]),
        [SNAP] + [x for ev in "abcdefghi" for x in (_recv(ev, {"amount": 4}), SNAP)] + [_tick(100), SNAP],
    ),
    "list_add_and_clear": (
        _model([
            _el("rows", "list", props={"max_items": 5, "row_template": "{username} {value}", "source": "alerts"},
                bindings=[_b("chat_message", "list_add", {"text": "anon"}), _b("clear_ev", "list_clear")]),
        ]),
        [SNAP, _recv("chat_message", {"username": "ann", "amount": 3}), SNAP, _recv("chat_message", {"message": "m"}), SNAP,
         _recv("chat_message", {}), _tick(400), SNAP, _recv("clear_ev"), SNAP],
    ),
    "wheel_spin_confetti_and_audio": (
        _model([
            _el("spin", "wheel", props={"spin_ms": 1000, "source": "static", "pointer": "top"},
                wheel_segments=[{"label": "A", "color": "#a855f7"}, {"label": "B", "color": "#22c55e"}, {"label": "C", "color": "#000"}],
                bindings=[_b("spin_ev", "wheel_spin")]),
            _el("boom", "confetti", props={"particle_count": 20}, bindings=[_b("spin_ev", "confetti_burst")]),
            _el("snd", "audio", props={"src": "/a.mp3"}, bindings=[_b("spin_ev", "play_audio", {"volume": 0.5, "fade_in_ms": 200})]),
        ]),
        [SNAP, _recv("spin_ev", {"label": "B"}), SNAP, _tick(1500), SNAP, _recv("spin_ev", {}), _tick(1500), SNAP],
    ),
    "typed_filters_alert_type_and_tier": (
        _model([
            _el("n", bindings=[_b("chat_message", "set_text", {"literal": "five"}, filter={"amount": 5})]),
            _el("f", bindings=[_b("chat_message", "set_text", {"literal": "first"}, filter={"first": True})]),
            _el("s", bindings=[_b("next_alert", "show", filter={"alert_type": "sub", "tier": "2"})]),
            _el("o", bindings=[_b("next_alert", "set_text", {"literal": "other"}, filter={"alert_type": "custom_kind"})]),
        ]),
        [SNAP, _recv("chat_message", {"amount": 4, "first": False}), SNAP, _recv("chat_message", {"amount": 5, "first": True}), SNAP,
         _recv("next_alert", _alert("sub", tier="1")), _tick(1500), SNAP, _recv("next_alert", _alert("sub", tier="2")), _tick(1500), SNAP,
         _recv("next_alert", _alert("custom_kind")), _tick(1500), SNAP],
    ),
    "turned_off_rules_and_the_other_alert_never_run": (
        _model([
            _el("x", bindings=[_b("chat_message", "hide", enabled=False), _b("instant_alert", "hide")]),
        ]),
        [SNAP, _recv("chat_message", {"username": "a"}), _recv("instant_alert", _alert()), _recv("next_alert", _alert()),
         _tick(1500), SNAP],
    ),
    "stream_deck_key": (
        _model([
            _el("k", bindings=[{"trigger": "streamdeck", "streamdeck_action": "go", "event": "par_go",
                                "action": "show_for", "args": {"seconds": 1}}]),
        ], streamdeck_options={"description": "", "actions": {"go": {"name": "Go", "event": "par_go", "default_data": {}}}}),
        [SNAP, _recv("par_go", {}), SNAP, _tick(1200), SNAP],
    ),
    "twitch_api_request_and_response_checks": (
        _model([
            _el("tw", bindings=[{"event": "twitch-api-response", "action": "set_text", "args": {"literal": "ok"},
                                 "twitch_api": {"endpoint": "https://api.twitch.tv/helix/users", "method": "get",
                                                "params_json": '{"login": "x"}', "body_json": ""},
                                 "twitch_filters": [{"key": "success", "value": "true"}, {"key": "data", "value": ""}]}]),
        ]),
        [SNAP, ["twitch_reply", {"success": False}], SNAP, ["twitch_reply", {"success": True}, "other"], SNAP,
         ["twitch_reply", {"success": True, "data": {"data": []}}], SNAP],
    ),
    "instant_alert_and_replay_play_the_visuals": (
        _model([
            _el("card", bindings=[_b("instant_alert", "show_for", {"seconds": 1},
                                     chain=[_step(0, "set_text", {"from_payload": "username"})])]),
        ], system="instant"),
        [SNAP, _recv("instant_alert", _alert()), SNAP, _tick(1200), SNAP,
         _recv("instant_alert_replay", _alert(username="Re", is_replay=True)), _tick(10), SNAP, _tick(1200), SNAP],
    ),
    "queue_skip_hides_what_the_alert_showed": (
        _model([
            _el("card", bindings=[_b("next_alert", "show")]),
        ]),
        [SNAP, _recv("next_alert", _alert(queue_seq=3, duration=5)), SNAP,
         _recv("alerts_skip_alert", {"queue_seq": 3}), _tick(50), SNAP],
    ),
}


def _compile_pair(model):
    with mock.patch.object(tc, "migrate_rules", lambda m, h=None: None):
        old_html, _ = tc.compile_model(copy.deepcopy(model))
    migrated = copy.deepcopy(model)
    new_html, _ = tc.compile_model(migrated)
    return old_html, new_html, migrated


def _play(tmp_path, pages, scenario):
    files = {}
    for name, html in pages.items():
        path = tmp_path / f"{name}.html"
        path.write_text(html, encoding="utf-8")
        files[name] = str(path)
    job = tmp_path / "job.json"
    job.write_text(json.dumps({"pages": files, "scenario": scenario}), encoding="utf-8")
    out = subprocess.run([NODE, str(RUNNER), str(job)], capture_output=True, text=True, cwd=str(ROOT), timeout=120)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


def _diff(old, new):
    out = {}
    for key in sorted(set(old) | set(new)):
        if key == "elements":
            for eid in sorted(set(old[key]) | set(new[key])):
                a, b = old[key].get(eid) or {}, new[key].get(eid) or {}
                for prop in sorted(set(a) | set(b)):
                    if a.get(prop) != b.get(prop):
                        out[f"{eid}.{prop}"] = (a.get(prop), b.get(prop))
        elif old.get(key) != new.get(key):
            out[key] = (old.get(key), new.get(key))
    return json.dumps(out)


@pytest.mark.parametrize("name", sorted(CASES))
def test_migrated_rules_behave_like_the_old_rules(name, tmp_path):
    model, scenario = CASES[name]
    old_html, new_html, migrated = _compile_pair(model)
    # The new page really runs feeds: no element keeps an old rule.
    assert all(el.get("bindings") == [] for el in migrated["elements"])
    assert any(el.get("data_feed") for el in migrated["elements"])
    assert "sporeApplyBindings" in new_html and "__sporeFeedAlertHook" in new_html
    snaps = _play(tmp_path, {"old": old_html, "new": new_html}, scenario)
    assert len(snaps["old"]) == len(snaps["new"]) == sum(1 for s in scenario if s[0] == "snap")
    for i, (old, new) in enumerate(zip(snaps["old"], snaps["new"])):
        assert new == old, f"{name}: snapshot {i} at t={old['t']}: {_diff(old, new)}"
    # The scenario is not a no-op: something changed on screen (or was sent) along the way.
    assert any(s != snaps["old"][0] for s in snaps["old"][1:]), name


def test_replays_play_visuals_but_never_count_twice(tmp_path):
    """A deliberate change: an Activity Feed replay no longer adds a list row a second time
    (old rules re-added it; counters already ignored replays)."""
    model = _model([
        _el("rows", "list", props={"max_items": 5, "row_template": "{username}", "source": "alerts"},
            bindings=[_b("instant_alert", "list_add")], data_feed=[]),
        _counter("subs"),
        _el("btn", bindings=[_b("instant_alert", "counter_adjust", {"counter_id": "subs", "delta_value": 1})]),
    ], system="instant")
    _old, new_html, _m = _compile_pair(model)
    scenario = [_recv("instant_alert", _alert()), _tick(400), SNAP,
                _recv("instant_alert_replay", _alert(is_replay=True)), _tick(400), SNAP]
    snaps = _play(tmp_path, {"new": new_html}, scenario)["new"]
    assert snaps[0]["elements"]["rows"]["rows"] == ["Ann"] and snaps[0]["counters"]["subs"] == 1
    assert snaps[1]["elements"]["rows"]["rows"] == ["Ann"] and snaps[1]["counters"]["subs"] == 1


def test_queue_rules_run_at_dequeue_not_on_arrival(tmp_path):
    """Feeds on next_alert used to run when the alert arrived; rules (and now every rule) run when
    the overlay's queue plays it."""
    model = _model([_el("n", bindings=[], data_feed=[{
        "v": 2, "id": "feed1", "enabled": True, "source": {"kind": "event", "events": ["next_alert"]},
        "actions": [{"target": "set_text", "options": {}, "text": "{username}"}]}])], rules_version=2)
    _old, new_html, _m = _compile_pair(model)
    scenario = [_recv("next_alert", _alert(username="First", duration=2)), SNAP,
                _recv("next_alert", _alert(username="Second", duration=2)), SNAP, _tick(2600), SNAP]
    snaps = _play(tmp_path, {"new": new_html}, scenario)["new"]
    assert [s["elements"]["n"]["text"] for s in snaps] == ["First", "First", "Second"]
