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


@pytest.fixture
def chats(monkeypatch):
    """Which chats the stream is live in, which ones the bot can post in and where commands run."""
    from types import SimpleNamespace

    from modules import kick_service, stream_sessions, twitch, youtube

    state = SimpleNamespace(live=[], kick=True, youtube=True, commands=True)
    monkeypatch.setattr(stream_sessions, "get_stream_sessions",
                        lambda: SimpleNamespace(snapshot=lambda: {"live": list(state.live)} if state.live else None))
    monkeypatch.setattr(twitch, "twitch_api", SimpleNamespace(is_connected=True))
    monkeypatch.setattr(kick_service, "get_kick_service", lambda: SimpleNamespace(
        load=lambda: SimpleNamespace(enabled=True, signed_in=lambda: state.kick, chat_commands_enabled=state.commands)))

    class YouTubeData:
        chat_commands_enabled = property(lambda self: state.commands)

    monkeypatch.setattr(youtube, "youtube_client", SimpleNamespace(
        has_oauth_tokens=lambda: state.youtube, youtube_data=YouTubeData()))
    state.twitch_api = twitch
    return state


def test_everyone_is_told_in_the_chats_the_stream_is_live_in(chats):
    assert broadcast.live_chats() == ["twitch"]  # nothing live: as it always was
    chats.live = ["kick", "twitch", "youtube"]
    assert broadcast.live_chats(commands=True) == ["twitch", "youtube", "kick"]
    chats.commands = False
    assert broadcast.live_chats() == ["twitch", "youtube", "kick"]
    assert broadcast.live_chats(commands=True) == ["twitch"]  # nobody could join a game there
    chats.youtube = False
    assert broadcast.live_chats() == ["twitch", "kick"]
    chats.live = ["kick"]
    assert broadcast.live_chats() == ["kick"]


def test_without_twitch_the_connected_chats_are_used(chats, monkeypatch):
    monkeypatch.setattr(chats.twitch_api, "twitch_api", None)
    chats.youtube = False
    assert broadcast.live_chats() == ["kick"]
    chats.kick = False
    assert broadcast.live_chats() == ["twitch"]


def test_a_message_for_chosen_chats_is_queued_and_never_sent_by_the_caller(monkeypatch):
    queued = []
    monkeypatch.setattr(chatbot, "send_chatbot_message", boom)
    monkeypatch.setattr(chatbot, "enqueue_chatbot_dispatch", lambda text, reply_targets: queued.append((text, reply_targets)))
    broadcast.say_in_chat("Hi", "Queue", ["kick"])
    broadcast.say_in_chat("All", "Queue", {"youtube", "twitch", "discord"})
    broadcast.say_in_chat("Nobody", "Queue", [])
    assert queued == [("Hi", ["kick"]), ("All", ["twitch", "youtube"])]


def test_the_same_id_on_two_platforms_is_two_viewers():
    assert broadcast.viewer_key({"user_id": "5", "username": "Ann"}) == "5"
    assert broadcast.viewer_key({"user_id": "5", "platform": "kick"}) == "kick:5"
    assert broadcast.viewer_key({"userid": "UCaB", "source": "youtube"}) == "youtube:UCaB"
    assert broadcast.viewer_key({"username": "Ann", "source": "streamlabs"}) == "ann"
    assert broadcast.viewer_key({"platform": "kick"}) == ""
    assert broadcast.chat_of(None) == "twitch"
