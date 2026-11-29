# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""The Starting soon / Be right back / Ending scene templates and the countdown's
"Switch OBS scene at zero" setting."""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pytest  # noqa: E402

from modules.spore_studio import data_feed_registry as dfr  # noqa: E402
from modules.spore_studio import template_codegen as tc  # noqa: E402
from modules.spore_studio.spore_data_codegen import inject_data_runtime_block, timer_config_ids  # noqa: E402

KIT = ("starting_soon", "be_right_back", "stream_ending")


@pytest.mark.parametrize("name", KIT)
def test_kit_templates_are_spore_and_current(name):
    sidecar = json.loads((ROOT / f"templates/_spore/{name}.spore.json").read_text(encoding="utf-8"))
    assert sidecar["template_name"] == name and sidecar["design"] == {"width": 1920, "height": 1080}
    html = (ROOT / f"templates/{name}.html").read_text(encoding="utf-8")
    assert "SPORE_STUDIO:dom-begin" in html
    assert inject_data_runtime_block(html) == html  # carries the current data runtime
    config = json.loads((ROOT / f"templates/template_configs/{name}.json").read_text(encoding="utf-8"))
    assert config.get("spore_studio") is True


@pytest.mark.parametrize("name", KIT)
def test_kit_feeds_are_v2_and_clean(name):
    sidecar = json.loads((ROOT / f"templates/_spore/{name}.spore.json").read_text(encoding="utf-8"))
    assert dfr.feed_problems(sidecar) == []
    for el in sidecar["elements"]:
        for feed in el.get("data_feed") or []:
            assert feed["v"] == 2 and isinstance(feed["actions"], list) and feed["actions"], (name, el["id"])
            assert "mapping" not in feed and "target" not in feed, (name, el["id"])


def test_starting_soon_now_playing_follows_spotify():
    sidecar = json.loads((ROOT / "templates/_spore/starting_soon.spore.json").read_text(encoding="utf-8"))
    (song,) = [e for e in sidecar["elements"] if e["type"] == "now_playing"]
    (feed,) = song["data_feed"]
    assert feed["source"]["events"] == ["spotify_data_update"]
    assert [a["target"] for a in feed["actions"]] == ["repaint"]


def test_stream_ending_credits_loop_and_publish_no_finished_output():
    """The ending scene loops its credits, so credits_finished can never fire: it is not published
    and no shipped template listens for it."""
    sidecar = json.loads((ROOT / "templates/_spore/stream_ending.spore.json").read_text(encoding="utf-8"))
    (credits,) = [e for e in sidecar["elements"] if e["type"] == "credits"]
    assert credits["props"]["loop"] is True
    assert dfr.build_widget_outputs(sidecar["elements"], "stream_ending") == {}
    config = json.loads((ROOT / "templates/template_configs/stream_ending.json").read_text(encoding="utf-8"))
    assert not any(o.get("event") == "credits_finished" for o in (config.get("outputs") or {}).values())
    html = (ROOT / "templates/stream_ending.html").read_text(encoding="utf-8")
    assert "window.__sporeOutputs = [];" in html
    for path in (ROOT / "templates/_spore").glob("*.spore.json"):
        model = json.loads(path.read_text(encoding="utf-8"))
        for el in model.get("elements") or []:
            for feed in el.get("data_feed") or []:
                src = feed.get("source") or {}
                listens = list(src.get("events") or []) + [(src.get("template_output") or {}).get("event")]
                assert "credits_finished" not in listens, (path.name, el.get("id"))


@pytest.mark.parametrize("name", ("starting_soon", "be_right_back"))
def test_countdowns_can_switch_scene_from_source_settings(name):
    sidecar = json.loads((ROOT / f"templates/_spore/{name}.spore.json").read_text(encoding="utf-8"))
    (timer,) = [e for e in sidecar["elements"] if e["type"] == "timer"]
    assert timer["props"]["mode"] == "count_down" and timer["props"]["auto_start"] is True
    config = json.loads((ROOT / f"templates/template_configs/{name}.json").read_text(encoding="utf-8"))
    ids = {e.get("id") for e in config["elements"]}
    assert {"countdown_end_scene", "countdown_start_seconds"} <= ids
    html = (ROOT / f"templates/{name}.html").read_text(encoding="utf-8")
    assert "data-spore-timer-end-scene=\"{{ countdown_end_scene|default('') }}\"" in html


def test_installer_payload_ships_the_kit():
    spec = importlib.util.spec_from_file_location("mycelian_payload_kit", ROOT / "packaging" / "payload.py")
    payload = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(payload)
    paths = {str(rel).replace("\\", "/") for rel, _action in payload.iter_payload_files(ROOT)}
    for name in KIT:
        assert name in payload.TEMPLATE_STEMS and name in payload.SPORE_SIDECARS
        assert {f"templates/{name}.html", f"templates/_spore/{name}.spore.json"} <= paths


def test_timer_end_scene_attribute_and_config_id():
    assert timer_config_ids("count down")["end_scene"] == "count_down_end_scene"
    el = {"id": "t1", "type": "timer", "position": {"x": 0, "y": 0}, "size": {"w": 100, "h": 40},
          "props": {"mode": "count_down", "start_seconds": 60, "end_scene": " Main "}}
    html = tc._render_element(el, font_map={})
    assert "data-spore-timer-end-scene=\"{{ t1_end_scene|default('Main') }}\"" in html
