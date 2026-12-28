# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Tests for modules/broadcast.py: features reach overlays, connectors and chat, and never fail because of them."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
for _path in (str(ROOT), str(ROOT / "tests")):
    if _path not in sys.path:
        sys.path.insert(0, _path)

import pytest  # noqa: E402

from modules import broadcast, chatbot, connector_integration, web_engine  # noqa: E402


def boom(*_args, **_kwargs):
    raise RuntimeError("down")


class FakeEngine:
    def __init__(self):
        self.sent = []

    def safe_emit(self, event, payload):
        self.sent.append((event, payload))


@pytest.fixture
def engine(monkeypatch):
    fake = FakeEngine()
    monkeypatch.setattr(web_engine, "web_engine_instance", fake)
    return fake


def test_overlays_get_the_payload(engine):
    assert broadcast.send_to_overlays("queue_state", {"open": True}) is True
    assert broadcast.send_to_overlays("queue_state", lambda: {"open": False}) is True
    assert engine.sent == [("queue_state", {"open": True}), ("queue_state", {"open": False})]


def test_payload_is_not_built_without_an_overlay_server(monkeypatch):
    monkeypatch.setattr(web_engine, "web_engine_instance", None)
    built = []
    assert broadcast.send_to_overlays("queue_state", lambda: built.append(1)) is False
    assert built == []


def test_a_failing_server_or_payload_is_reported_as_not_sent(engine, monkeypatch):
    assert broadcast.send_to_overlays("queue_state", boom) is False
    assert engine.sent == []
    monkeypatch.setattr(engine, "safe_emit", boom)
    assert broadcast.send_to_overlays("queue_state", {}) is False


def test_connector_gets_source_type_and_fields(monkeypatch):
    fired = []
    monkeypatch.setattr(connector_integration, "emit_event", lambda *args: fired.append(args))
    broadcast.fire_connector("queue", "queue_joined", {"user": "Ana"})
    assert fired == [("queue", "queue_joined", {"user": "Ana"})]


def test_chat_gets_the_text_but_never_an_empty_line(monkeypatch):
    said = []
    monkeypatch.setattr(chatbot, "send_chatbot_message", said.append)
    broadcast.say_in_chat("Hello", "Queue")
    broadcast.say_in_chat("", "Queue")
    assert said == ["Hello"]


def test_failing_connectors_and_chat_do_not_reach_the_feature(monkeypatch, caplog):
    monkeypatch.setattr(connector_integration, "emit_event", boom)
    monkeypatch.setattr(chatbot, "send_chatbot_message", boom)
    with caplog.at_level("DEBUG", logger=broadcast.__name__):
        broadcast.fire_connector("queue", "queue_joined", {})
        broadcast.say_in_chat("Hello", "Queue")
    assert len([r for r in caplog.records if r.name == broadcast.__name__]) == 2  # logged, not raised
