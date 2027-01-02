# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""The stock Archipelago console template: a current Spore template with one console block that
looks like the Text Client, its rule, its Source Settings and the installer payload."""

from __future__ import annotations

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
from modules.spore_studio.spore_data_codegen import inject_data_runtime_block  # noqa: E402

NAME = "archipelago"


def _sidecar():
    return json.loads((ROOT / f"templates/_spore/{NAME}.spore.json").read_text(encoding="utf-8"))


def _config():
    return json.loads((ROOT / f"templates/template_configs/{NAME}.json").read_text(encoding="utf-8"))


def _js_defaults():
    src = (ROOT / "assets/default_assets/spore_studio/archipelago_feed.js").read_text(encoding="utf-8")
    return json.loads(re.search(r"AP-DEFAULTS-BEGIN \*/\s*var DEFAULTS = (\{.*?\});", src, re.S).group(1))


def test_template_is_spore_and_current():
    sidecar = _sidecar()
    assert sidecar["template_name"] == NAME and sidecar["alert_system"] == "instant"
    html = (ROOT / f"templates/{NAME}.html").read_text(encoding="utf-8")
    assert "SPORE_STUDIO:dom-begin" in html and "sporeBindArchipelago" in html
    assert inject_data_runtime_block(html) == html  # carries the current data runtime
    assert _config().get("spore_studio") is True


def test_one_console_block_with_text_client_defaults_but_its_own_look():
    sidecar = _sidecar()
    (el,) = sidecar["elements"]
    assert el["type"] == "archipelago_feed" and el["id"] == "console"
    assert el["size"] == {"w": sidecar["design"]["width"], "h": sidecar["design"]["height"]}
    look = {"ap_player_color": "#9b9300"}  # a darker yellow for other players' names
    for key, value in _js_defaults().items():
        assert el["props"][key] == look.get(key, value), key
    assert el["props"]["ap_newest"] == "bottom" and el["props"]["ap_preset"] == "text_client"


def test_rule_shows_the_rooms_messages():
    sidecar = _sidecar()
    assert dfr.feed_problems(sidecar) == []
    (feed,) = sidecar["elements"][0]["data_feed"]
    assert feed["v"] == 2 and feed["source"]["events"] == ["archipelago_message"]
    assert [a["target"] for a in feed["actions"]] == ["ap_add"]


def test_overlay_renders_with_its_source_settings():
    html = (ROOT / f"templates/{NAME}.html").read_text(encoding="utf-8")
    config = _config()
    values = {e["id"]: e.get("value") for e in config["elements"] if isinstance(e, dict) and "id" in e}
    labels = {e["id"]: e.get("label") for e in config["elements"] if isinstance(e, dict) and "id" in e}
    assert labels["console_ap_newest"] == "console: Newest message at"
    out = Environment().from_string(html).render(**values)
    tag = re.search(r'<div id="console"[^>]*>', out).group(0)
    assert 'data-spore-ap-newest="bottom"' in tag and 'data-spore-ap-show-chat="false"' in tag
    values["console_ap_newest"] = "top"
    assert 'data-spore-ap-newest="top"' in Environment().from_string(html).render(**values)


def test_installer_payload_ships_it():
    spec = importlib.util.spec_from_file_location("mycelian_payload_ap", ROOT / "packaging" / "payload.py")
    payload = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(payload)
    assert NAME in payload.TEMPLATE_STEMS and NAME in payload.SPORE_SIDECARS
    paths = {str(rel).replace("\\", "/") for rel, _action in payload.iter_payload_files(ROOT)}
    assert {f"templates/{NAME}.html", f"templates/_spore/{NAME}.spore.json",
            f"templates/template_configs/{NAME}.json",
            "assets/default_assets/spore_studio/archipelago_feed.js"} <= paths
