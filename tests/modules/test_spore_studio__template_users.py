# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Tests for modules/spore_studio/template_users.py."""

from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace as NS

if str(Path(__file__).resolve().parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parent))

import pytest  # noqa: E402

from _kept_support import env, files, kept, save, sb, text  # noqa: E402,F401
from test_overlay_rename_and_copy import element, listens_to  # noqa: E402
from modules import alert_template_ties, connector_manager, poll_manager, prediction_manager  # noqa: E402
from modules.spore_studio import containers, template_users as tu  # noqa: E402

DECK = {"description": "", "actions": {"action_1": {"name": "Flip", "description": "", "event": "bar_action_1", "default_data": {}}}}


@pytest.fixture
def app(kept, monkeypatch):  # noqa: F811
    world = NS(connectors={}, alerts={}, poll="idle", live=None)
    monkeypatch.setattr(connector_manager, "get_manager", lambda: NS(get_all_connectors=lambda: world.connectors))
    monkeypatch.setattr(alert_template_ties, "_manager", lambda manager=None: NS(get_alerts_by_type=world.alerts.get))
    monkeypatch.setattr(poll_manager, "get_poll_manager", lambda: NS(get_overlay_state=lambda name: {"status": world.poll}))
    monkeypatch.setattr(prediction_manager, "get_prediction_manager", lambda: NS(_live=world.live))
    return world


def found(uses):
    return {u["what"]: u["names"] for u in uses}


def test_a_template_nobody_uses(app):
    save("bar", text("one"))
    assert tu.of_template("bar") == []


def test_everything_that_uses_a_template(app):
    save("bar", text("one"), streamdeck_options=DECK)
    save("other", element("t", "text", {"text": "x"}, data_feed=listens_to("bar", "wheel_result")))
    save("alone", text("bar"))  # the word alone isn't a use
    containers.save_container({**containers.create_container("Main scene", "main"), "slots": [
        {"id": "s1", "template": "bar", "x": 0, "y": 0, "w": 100, "h": 100}]}, previous_route="main")
    app.connectors = {
        "a": NS(name="Show it", trigger=NS(conditions=[]), actions=[NS(template_name="Bar")]),
        "b": NS(name="Flip it", trigger=NS(event_name="bar_action_1", conditions=[]), actions=[]),
        "c": NS(name="Only bar", trigger=NS(conditions=[NS(field="template", value="bar")]), actions=[]),
        "d": NS(name="Not this", trigger=NS(conditions=[NS(field="text", value="bar")]), actions=[NS(template="foo")])}
    app.alerts = {"raids": {"1": {"tied_template": "bar"}}, "bits": {"1": {"tied_template": "foo"}}}
    app.poll = "open"
    engine = NS(overlay_status=lambda: {"bar": {"open": 1}})
    assert found(tu.of_template("bar", engine)) == {
        "Open in OBS": ["now"], "Running now": ["a poll"], "Scenes": ["Main scene"],
        "Connectors": ["Show it", "Flip it", "Only bar"], "Alerts that it shows": ["Raids"],
        "Stream Deck keys it offers": ["Flip"], "Other templates": ["other"]}


def test_one_check_that_fails_doesnt_hide_the_others(app, monkeypatch):
    save("bar", text("one"), streamdeck_options=DECK)
    monkeypatch.setattr(connector_manager, "get_manager", lambda: 1 / 0)
    assert found(tu.of_template("bar")) == {"Stream Deck keys it offers": ["Flip"]}


def test_a_scene(app):
    app.connectors = {"a": NS(name="Hide cam", trigger=NS(), actions=[NS(scene="main")])}
    assert found(tu.of_scene("main")) == {"Connectors that show or hide its boxes": ["Hide cam"]}


def test_a_media_file_also_in_rules_code_and_unsaved_blocks(app):
    save("bar", text("one"))
    save("other", element("p", "image", {"src": "/assets/bar/my%20pic.png"}))
    app.connectors = {"a": NS(name="Ding", trigger=NS(), actions=[NS(file="/assets/bar/my pic.png")])}
    open_now = {"template_name": "bar", "elements": [
        element("p", "image", {"src": "/assets/bar/my%20pic.png"}, label="Logo"),
        element("t", "text", {"text": "x"}, data_feed=[{"actions": [{"type": "play_media", "src": "/assets/bar/my%20pic.png"}]}]),
        element("q", "image", {"src": "/assets/bar/my%20pic2.png"})],
        "advanced_js": "new Audio('/assets/bar/my pic.png')"}
    uses = tu.of_media("bar", "my pic.png", open_now)
    assert found(uses) == {"Blocks": ["Logo", "t"], "Advanced JS": ["the code of this template"],
                           "Other templates": ["other"], "Connectors": ["Ding"]}
    assert uses[0]["note"] and tu.of_media("bar", "none.png", open_now) == []
