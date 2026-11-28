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
