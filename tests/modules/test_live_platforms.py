# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Shared plumbing for Kick: chat dicts, overlay toggle, chatbot replies, alerts, OAuth listener."""

from __future__ import annotations

import socket
import threading
import urllib.request
from types import SimpleNamespace

import pytest

from modules import live_platforms as lp


def test_chat_message_shape():
    msg = lp.chat_message("kick", msg_id="m1", username="Mika", user_id="7", message="hi", badges="subscriber/1")
    assert msg["platform"] == msg["source"] == "kick"
    assert msg["user_login"] == "mika" and msg["userid"] == msg["user_id"] == "7"
    assert msg["id"] == msg["twmsgid"] == "m1" and msg["badges"] == "subscriber/1" and msg["type"] == "chat"
    assert lp.chat_message("kick", msg_id="", username="a", user_id="", message="x")["id"].startswith("kick-")


def test_show_chat_respects_the_overlay_toggle(monkeypatch):
    from modules import web_engine

    shown = []
    monkeypatch.setattr(web_engine, "web_engine_instance", SimpleNamespace(new_message=shown.append))
    monkeypatch.setattr(lp, "chat_overlay_enabled", lambda flag: flag == "EnableKickChat")
    assert lp.show_chat({"platform": "kick"}, "EnableKickChat") and shown == [{"platform": "kick"}]
    assert not lp.show_chat({"platform": "kick"}, "EnableKickChatOff") and len(shown) == 1


def test_run_chat_replies_to_the_command_targets(monkeypatch):
    from modules import chatbot, chatbot_manager

    sent = []
    results = iter([("Hello!", "hi", ["kick"], None, "chat"), ("Both", "x", [], None), ("", "blocked", ["kick"]), None])
    monkeypatch.setattr(chatbot_manager, "get_manager", lambda: SimpleNamespace(process_chat_message=lambda m: next(results)))
    monkeypatch.setattr(chatbot, "deliver_chatbot_output", lambda r, t, **kw: sent.append((r, list(t), kw["output_mode"])))
    for _ in range(4):
        lp.run_chat({"message": "!hi"}, "kick")
    assert sent == [("Hello!", ["kick"], "chat"), ("Both", ["kick"], "chat")]


def test_emit_alert_queues_the_configured_alert_and_feeds(monkeypatch):
    from modules import alert_processor, alertutils, web_engine
    from modules.uiwindows import activity_feed

    queued, stored, instant, feed = [], [], [], []
    monkeypatch.setattr(alertutils, "fetch_follow_alert", lambda: alertutils.AlertObj())
    monkeypatch.setattr(alertutils.alert_state_manager, "store_completed_alert", lambda aid, d: stored.append(d))
    monkeypatch.setattr(alert_processor, "enqueue_alert", queued.append)
    monkeypatch.setattr(web_engine, "web_engine_instance", SimpleNamespace(instant_alert=instant.append))
    monkeypatch.setattr(activity_feed, "add_alert_to_feed", lambda **kw: feed.append(kw))
    aid = lp.emit_alert("kick", "follow", "Mika", feed_label="Follow", feed_message="Mika followed on Kick!",
                        badge_type="follow")
    assert aid and queued[0].username == "Mika" and queued[0].alert_type == "follow"
    assert stored[0]["source"] == "kick" and instant[0]["source"] == "kick" and instant[0]["alert_id"] == aid
    assert feed[0]["source"] == "kick" and feed[0]["message"] == "Mika followed on Kick!"
    assert lp.emit_alert("kick", "follow", "Bo", feed_label="Follow", feed_message="x", badge_type="follow",
                         alerts_on=False) is None
    assert len(queued) == 1 and len(feed) == 2  # the feed still gets it


def test_connector_and_chatbot_events_carry_the_platform(monkeypatch):
    from modules import chatbot, chatbot_manager, connector_integration

    events, chats = [], []
    monkeypatch.setattr(connector_integration, "emit_event", lambda src, et, f: events.append((src, et, f)))
    lp.emit_connector("kick_follow", {"username": "a"}, "kick")
    assert events == [("kick", "kick_follow", {"username": "a", "platform": "kick"})]
    seen = []
    monkeypatch.setattr(chatbot_manager, "get_manager",
                        lambda: SimpleNamespace(process_event=lambda t, d: seen.append((t, d)) or ("Hi", ["twitch"])))
    monkeypatch.setattr(chatbot, "dispatch_process_event_result", lambda r, default_targets: chats.append((r, default_targets)))
    lp.emit_chatbot_event("kick_follow", {"username": "a"}, "kick")  # a string value works too
    (etype, data), = seen
    assert etype.value == "kick_follow" and data["platform"] == "kick"
    assert chats == [(("Hi", ["twitch", "kick"]), ["kick"])]


def _free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.mark.parametrize("query,expect_code", [("code=abc&state=s1", True), ("error=access_denied", False)])
def test_oauth_callback_server(query, expect_code):
    port = _free_port()
    server = lp.OAuthCallbackServer(port, "Kick")
    assert server.start()
    try:
        def hit():
            try:
                urllib.request.urlopen(f"http://127.0.0.1:{port}/callback?{query}", timeout=5).read()
            except Exception:
                pass

        threading.Thread(target=hit, daemon=True).start()
        result = server.wait(timeout=5)
    finally:
        server.stop()
    if expect_code:
        assert result == {"code": "abc", "state": "s1"}
    else:
        assert result == {"error": "access_denied"}


def test_first():
    assert lp.first(["", None, "x", "y"]) == "x" and lp.first([], "d") == "d"


def test_chat_statistics_say_who_is_answered():
    plain, reply = lp.chat_stat_calls("a", "hi", platform="kick"), lp.chat_stat_calls("a", "hi", reply_to=("7", "Bo"), platform="kick")
    assert plain[1] == ("note_chat_message", [], {"username": "a", "message": "hi", "platform": "kick"})
    assert reply[1][2]["reply_to"] == ("7", "Bo") and "reply_to" not in reply[0][2]


def test_an_alert_keeps_the_details_it_has_no_field_for(monkeypatch):
    from modules import alertutils

    monkeypatch.setattr(alertutils, "fetch_bits_alert", lambda amount: alertutils.AlertObj())
    details = dict(feed_label="Kicks", feed_message="x", badge_type="bits", amt_cheered=5, gift_name="Hype")
    alert_id, payload = lp.build_alert("kick", "bits", "Mika", amount=5, **details)
    assert payload["stored"]["gift_name"] == payload["feed"]["gift_name"] == "Hype"
    assert payload["stored"]["amt_cheered"] == 5 and payload["feed"]["alert_id"] == alert_id
