# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Golden contracts for Twitch EventSub handlers (see ``_event_contracts``).

Captured with the connector integration's handler wrapper in place, so the connector events
it used to add are part of the contract. Only ``event_id`` / ``platform`` / ``blocked`` may
be added after the move to the event bus.
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from modules import (  # noqa: E402
    alertutils,
    chat_moderation,
    chatbot,
    connector_integration,
    giveaway_manager,
    poll_manager,
    twitch as tw,
    twitch_subscriber_registry,
)

from _event_contracts import Capture, check_contract  # noqa: E402


def _alert(name):
    a = alertutils.AlertObj()
    a.alert_name = name
    return a


@pytest.fixture
def capture(monkeypatch):
    from modules.events import bus as bus_mod

    monkeypatch.setattr(bus_mod, "_bus", None)
    cap = Capture().install(monkeypatch)
    monkeypatch.setattr(tw, "_alert_user_message_cache", {})
    monkeypatch.setattr(tw, "_cheer_bits_cache", {})
    monkeypatch.setattr(tw, "_twitch_alerts_enabled", lambda: True)
    monkeypatch.setattr(tw, "_run_chatbot_in_order", lambda fn: fn())
    from modules import chatbot_manager

    monkeypatch.setattr(tw, "get_chatbot_manager", lambda: chatbot_manager.get_manager())
    monkeypatch.setattr(chatbot, "dispatch_process_event_result", lambda *a, **k: cap.add("chatbot_dispatch", a))
    monkeypatch.setattr(chatbot, "is_own_chat_message", lambda uid, msg: False)
    monkeypatch.setattr(chatbot, "send_chatbot_message", lambda *a, **k: cap.add("chatbot_send", a))
    for mod, getter in ((giveaway_manager, "get_giveaway_manager"), (poll_manager, "get_poll_manager"),
                        (twitch_subscriber_registry, "get_subscriber_registry")):
        fake = MagicMock()
        fake.try_register_entry.return_value = False
        fake.try_moderator_start.return_value = False
        fake.try_register_vote.return_value = False
        fake.has_pending.return_value = False
        monkeypatch.setattr(mod, getter, lambda fake=fake: fake)
    monkeypatch.setattr(tw.alert_template_ties, "autofill_entry_for_reward", lambda *a, **kw: False)
    for name, value in (("fetch_follow_alert", lambda: _alert("Follow")),
                        ("fetch_raid_alert", lambda n: _alert("Raid")),
                        ("fetch_cheer_alert", lambda b: _alert("Cheer")),
                        ("fetch_point_alert", lambda rid: None),
                        ("fetch_giftsub_alert", lambda *a: _alert("Gift"))):
        monkeypatch.setattr(alertutils, name, value)
    return cap


@pytest.fixture
def api(monkeypatch, capture):
    a = tw.Twitch_API()
    a.user = SimpleNamespace(id="42", display_name="Me")
    a.user_id = "42"
    a.twitch = MagicMock()
    a.twitch.get_channel_information = AsyncMock(return_value=[SimpleNamespace(game_name="Factorio")])
    monkeypatch.setattr(a, "_raid_shoutout_enabled", lambda kind: False)
    monkeypatch.setattr(tw, "twitch_api", a)
    integ = connector_integration.ConnectorIntegration()
    integ.setup_twitch_integration()
    return a


def _data(msg_id, **event):
    return SimpleNamespace(metadata=SimpleNamespace(message_id=msg_id), event=SimpleNamespace(**event))


def _chat(msg_id, text):
    return _data(msg_id, chatter_user_name="Bob", chatter_user_id="7", chatter_user_login="bob",
                 message_id="c-" + msg_id, color="#fff", badges=None, message_type="text", reply=None,
                 message=SimpleNamespace(text=text, fragments=None))


SCENARIOS = {
    "follow": ("on_follow", lambda: _data("f1", user_name="Fan", user_login="fan", user_id="5",
                                          followed_at="2026")),
    "raid": ("on_raid", lambda: _data("r1", from_broadcaster_user_name="Raider", from_broadcaster_user_id="77",
                                      from_broadcaster_user_login="raider", viewers=25,
                                      to_broadcaster_user_id="42")),
    "bits_use": ("on_bits_use", lambda: _data("b1", user_name="Bitty", user_login="bitty", user_id="3", bits=100,
                                              type="cheer", message=None, power_up=None, is_anonymous=False)),
    "cheer": ("on_cheer", lambda: _data("ch1", user_name="Cheery", user_login="cheery", user_id="4", bits=100,
                                        is_anonymous=False, message="Cheer100 nice")),
    "points": ("on_points", lambda: _data("p1", user_name="Pat", user_login="pat", user_id="6", user_input="hi",
                                          redeemed_at="2026", reward=SimpleNamespace(title="Hydrate", id="rw1",
                                                                                     cost=500))),
    "gift_bomb": ("on_sub_gift", lambda: _data("g1", user_name="Giver", user_login="giver", user_id="8", total=5,
                                               tier="1000", is_anonymous=False, cumulative_total=20)),
    "hype_start": ("on_hype_train_start", lambda: _data("h1", level=2, total=500, goal=800, started_at="s",
                                                        expires_at="x", top_contributions=[],
                                                        conductor_user_name=None)),
    "hype_end": ("on_hype_train_end", lambda: _data("h2", level=3, total=900, started_at="s", ended_at="e",
                                                    cooldown_ends_at="c", top_contributions=[])),
    "stream_online": ("on_stream_online", lambda: _data("s1", id="sid", type="live", started_at="st")),
    "stream_offline": ("on_stream_offline", lambda: _data("s2")),
    "ad_break": ("on_ad_break_begin", lambda: _data("a1", duration_seconds=90, is_automatic=True,
                                                    requester_user_name="")),
    "chat": ("on_chat_message", lambda: _chat("m1", "hello chat")),
}


@pytest.fixture(autouse=True)
def _quiet_side_hooks(monkeypatch):
    from modules import discord_service

    monkeypatch.setattr(discord_service, "notify_platform_live", lambda *a: None)
    monkeypatch.setattr(discord_service, "notify_platform_offline", lambda *a: None)


@pytest.mark.parametrize("scenario", sorted(SCENARIOS))
def test_twitch_contract(api, capture, scenario):
    handler, build = SCENARIOS[scenario]
    asyncio.run(getattr(api, handler)(build()))
    check_contract("twitch", scenario, capture.calls)


def test_twitch_contract_moderated_chat(api, capture, monkeypatch):
    monkeypatch.setattr(chat_moderation, "get_moderation",
                        lambda: SimpleNamespace(check=lambda m: "spam", handle=lambda m: "spam"))
    asyncio.run(api.on_chat_message(_chat("m2", "buy followers")))
    check_contract("twitch", "chat_moderated", capture.calls)


# ---------------------------------------------------------------------- bus behaviour


def _ids(capture, *sinks):
    out = set()
    for sink in sinks:
        for payload in capture.raw.get(sink, []):
            out.add(payload.get("event_id") if isinstance(payload, dict) else None)
    return out


def test_one_event_id_reaches_every_destination(api, capture):
    asyncio.run(api.on_follow(SCENARIOS["follow"][1]()))
    ids = _ids(capture, "stored_alert", "next_alert", "instant_alert", "feed", "connector")
    chatbot_ids = {p["data"].get("event_id") for p in capture.raw["chatbot_event"]}
    assert len(ids) == 1 and None not in ids and chatbot_ids == ids
    assert len(next(iter(ids))) == 26


def test_redelivered_notification_is_ignored(api, capture):
    asyncio.run(api.on_follow(SCENARIOS["follow"][1]()))
    asyncio.run(api.on_follow(SCENARIOS["follow"][1]()))  # same metadata.message_id
    assert len(capture.calls["next_alert"]) == 1 and len(capture.calls["connector"]) == 1
    other = _data("f2", user_name="Fan2", user_login="fan2", user_id="9", followed_at="2026")
    asyncio.run(api.on_follow(other))
    assert len(capture.calls["next_alert"]) == 2 and len(capture.calls["connector"]) == 2


def test_notification_without_metadata_is_never_deduped(api, capture):
    data = SimpleNamespace(event=SCENARIOS["follow"][1]().event)
    asyncio.run(api.on_follow(data))
    asyncio.run(api.on_follow(data))
    assert len(capture.calls["next_alert"]) == 2


def test_a_failing_step_still_starts_connectors(api, capture, monkeypatch):
    def broken(*a, **k):
        raise RuntimeError("storage broke")

    monkeypatch.setattr(tw, "_queue_twitch_alert", broken)
    with pytest.raises(RuntimeError, match="storage broke"):
        asyncio.run(api.on_follow(SCENARIOS["follow"][1]()))
    (connector,) = capture.raw["connector"]
    assert connector["event_type"] == "twitch_follow"


def test_moderated_chat_reaches_connectors_marked_blocked(api, capture, monkeypatch):
    monkeypatch.setattr(chat_moderation, "get_moderation",
                        lambda: SimpleNamespace(check=lambda m: "spam", handle=lambda m: "spam"))
    asyncio.run(api.on_chat_message(_chat("m3", "buy followers")))
    (connector,) = capture.raw["connector"]
    assert connector["blocked"] is True and connector["event_type"] == "twitch_chat_message"
    assert "new-message" not in capture.raw and "chat_command" not in capture.raw


def test_chat_overlay_gets_its_own_copy_with_platform(api, capture):
    asyncio.run(api.on_chat_message(_chat("m4", "!hello")))
    (overlay,) = capture.raw["new-message"]
    (command,) = capture.raw["chat_command"]
    assert overlay is not command
    assert overlay["platform"] == "twitch" and "platform" not in command
    assert overlay["event_id"] == command["event_id"] == capture.raw["connector"][0]["event_id"]


def test_direct_connector_emit_carries_the_event_id(api, capture):
    asyncio.run(api.on_ad_break_begin(SCENARIOS["ad_break"][1]()))
    (connector,) = capture.raw["connector"]
    assert connector["event_type"] == "twitch_ad_break_begin" and len(connector["event_id"]) == 26


def test_nested_handler_is_part_of_the_outer_event():
    calls = []

    class Api:
        def _note_event_received(self):
            calls.append("noted")

        @tw._bus_handler("sub")
        async def on_sub(self, data):
            calls.append(("sub", tw.current_event().event_id))
            await self.on_resub(data)

        @tw._bus_handler("resub")
        async def on_resub(self, data):
            calls.append(("resub", tw.current_event().event_id))

    asyncio.run(Api().on_sub(_data("s9")))
    (_, outer), (_, inner) = calls
    assert outer == inner
    asyncio.run(Api().on_sub(_data("s9")))  # redelivery of the outer notification
    assert calls[-1] == "noted" and len(calls) == 3
