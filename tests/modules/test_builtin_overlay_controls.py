# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Controls of the overlays that ship with Mycelian, pressed through the real overlay server.

What the pages do with them is tested in tests/js/builtin_overlays.test.mjs.
"""

import json
import shutil
from pathlib import Path

import pytest

from modules import streamdeck_pairing
from tests.modules.test_web_engine__routes_part2 import dirs, engine, received, sio  # noqa: F401

SHIPPED = Path(__file__).resolve().parents[2] / "templates" / "template_configs"


@pytest.fixture
def title(engine, dirs, monkeypatch):  # noqa: F811
    """A copy of the title overlay's settings; returns its saved Show Category."""
    dirs.configs.mkdir(exist_ok=True)
    (dirs.templates / "title.html").write_text("<html></html>", encoding="utf-8")
    config = dirs.configs / "title.json"
    shutil.copy(SHIPPED / "title.json", config)
    monkeypatch.setattr(engine, "_emit_source_controls_state_update", lambda **k: None)
    monkeypatch.setattr(streamdeck_pairing, "request_refusal", lambda *a: None)  # as a paired plugin
    return lambda: next(e["value"] for e in json.loads(config.read_text(encoding="utf-8"))["elements"]
                        if e.get("id") == "ShowCategory")


def _button(action):
    controls = json.loads((SHIPPED / "title.json").read_text(encoding="utf-8"))["dynamic_controls"]["elements"]
    return next(e for e in controls if e.get("action") == action)


def _press(client, action, data):
    return client.emit("source_controls_relay",
                       {"event_name": f"title_{action}", "target_template": "title", "event_data": data}, callback=True)


def test_clear_custom_title_saves_that_show_category_is_on_again(sio, title):  # noqa: F811
    from modules.uiwindows.sourcecontrols import _button_payload

    _press(sio, "toggle_show_category", {"enabled": False})
    assert title() is False
    _press(sio, "clear_manual_title", _button_payload(_button("clear_manual_title")))
    assert title() is True


def test_clear_custom_title_from_a_stream_deck_key_saves_it_too(engine, sio, title):  # noqa: F811
    _press(sio, "toggle_show_category", {"enabled": False})
    reply = engine.app.test_client().post("/api/streamdeck/template_action", json={
        "templateName": "title", "actionName": "title_clear_manual_title", "actionData": {}})
    assert reply.status_code == 200
    assert title() is True


@pytest.mark.parametrize("name, setting, value", [
    ("title", "ShowCategory", False), ("subbar", "ContainerBG", "#123456"), ("spotify", "FontFamily", "Arial")])
def test_an_update_keeps_what_the_user_chose_and_drops_settings_without_effect(name, setting, value):
    from merge_template_configs import merge_config

    new = json.loads((SHIPPED / f"{name}.json").read_text(encoding="utf-8"))
    old = json.loads(json.dumps(new))
    old["elements"].append({"type": "number", "id": "UpdateInterval2", "value": 5})
    old.pop("connector_actions", None)
    next(e for e in old["elements"] if e.get("id") == setting)["value"] = value
    merged = merge_config(new, old)
    assert next(e for e in merged["elements"] if e.get("id") == setting)["value"] == value
    assert [e.get("id") for e in merged["elements"]] == [e.get("id") for e in new["elements"]]
    assert merged.get("connector_actions") == new.get("connector_actions")
