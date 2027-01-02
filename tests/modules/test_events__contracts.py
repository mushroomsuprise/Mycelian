# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Golden contracts: what each platform sends to overlays, alerts, connectors, chatbot and stats.

The golden files were captured before each platform moved to the event bus. Only the
additive keys (``event_id``, ``platform``, ``blocked``) may differ.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from modules import database_manager  # noqa: E402

from _event_contracts import Capture, check_contract  # noqa: E402


@pytest.fixture
def capture(monkeypatch):
    from modules.events import bus as bus_mod

    monkeypatch.setattr(bus_mod, "_bus", None)  # a fresh bus: no ids remembered between tests
    return Capture().install(monkeypatch)


# ---------------------------------------------------------------------- Kick


@pytest.fixture
def kick(monkeypatch, capture):
    from modules import kick_service as ks

    store = {}
    monkeypatch.setattr(database_manager, "set_data", lambda path, data: store.update({path: data}) or True)
    monkeypatch.setattr(database_manager, "get_data_checked", lambda path: (store.get(path), True))
    svc = ks.KickService()
    svc.load()
    yield svc
    settle_kick()


def settle_kick():
    """Wait for the chatbot's work: it has a thread of its own."""
    from modules.events.lanes import get_lane

    get_lane("kick").submit(lambda: None).result(10)


KICK_SCENARIOS = {
    "chat_viewer": ("chat", {"id": "m1", "username": "Mika", "user_id": "7", "message": " !hello World ",
                             "color": "#ff0000", "badges": "subscriber/6,moderator/1"}),
    "chat_plain": ("chat", {"id": "m2", "username": "Bo", "user_id": "8", "message": "hi chat"}),
    "sub": ("sub", {"username": "a", "months": 1}),
    "resub": ("sub", {"username": "b", "months": 4}),
    "gift": ("gift", {"username": "g", "count": 3, "gifted": ["x", "y", "z"]}),
    "host": ("host", {"username": "h", "viewers": 20, "message": "hi"}),
    "follow": ("follow", {"username": "f"}),
    "kicks": ("kicks", {"username": "k", "amount": 50, "gift_name": "Hype", "message": "gg"}),
    "chat_emotes_and_reply": ("chat", {
        "id": "m3", "username": "Bo", "user_id": "8", "message": "hi KEKW", "raw": "hi [emote:1:KEKW]",
        "emote_parts": [{"text": "hi "}, {"text": "KEKW", "url": "https://kick.example/1", "service": "kick"}],
        "reply": {"user_id": "7", "username": "Mika", "message_id": "m1", "message": "hello"}}),
    "gift_part": ("gift_part", {"gifted": ["p", "q"]}),
    "reward": ("reward", {"id": "r1", "username": "r", "user_id": "9", "title": "Hydrate", "user_input": "now",
                          "cost": 100, "status": "pending"}),
    "online": ("online", {"title": "T"}),
    "offline": ("offline", {}),
}


@pytest.mark.parametrize("scenario", sorted(KICK_SCENARIOS))
def test_kick_contract(kick, capture, scenario):
    kind, info = KICK_SCENARIOS[scenario]
    kick.settings.chatbot_events_enabled = scenario == "reward"
    kick.handle(kind, dict(info))
    settle_kick()
    check_contract("kick", scenario, capture.calls)


def test_kick_contract_alerts_off(kick, capture):
    kick.settings.alerts_enabled = False
    kick.handle("follow", {"username": "f"})
    check_contract("kick", "follow_alerts_off", capture.calls)


def test_kick_contract_own_echo(kick, capture):
    kick.is_own_echo = lambda text: True
    kick.handle("chat", {"id": "e1", "username": "Me", "user_id": "77", "message": "Thanks!"})
    settle_kick()
    check_contract("kick", "chat_own_echo", capture.calls)


# ---------------------------------------------------------------------- donations


@pytest.fixture
def donations(monkeypatch, capture):
    from types import SimpleNamespace

    from modules import donation_alerts as da

    monkeypatch.setattr(da, "get_settings", lambda: SimpleNamespace(alert_currency="usd"))
    monkeypatch.setattr(da, "_seen_ids", type(da._seen_ids)())
    return da


DONATION_SCENARIOS = {
    "streamlabs": dict(username="Ann", amount="5", currency="usd", message=" hi ", source="streamlabs", event_id="sl-1"),
    "streamelements": dict(username="", amount=3.5, currency="USD", source="streamelements", event_id="se:2"),
    "youtube_sticker": dict(username="Yo", amount=2, currency="USD", source="youtube", event_id="yt1",
                            is_supersticker=True),
    "streamlabs_test": dict(username="Kevin", amount=5, currency="USD", message="A test", source="streamlabs",
                            event_id="sl-t", is_test=True),
    "no_enqueue": dict(username="D", amount=2, currency="USD", source="youtube", enqueue=False),
}


@pytest.mark.parametrize("scenario", sorted(DONATION_SCENARIOS))
def test_donation_contract(donations, capture, scenario):
    donations.emit_donation_alert(**DONATION_SCENARIOS[scenario])
    check_contract("donation", scenario, capture.calls, new_sinks={"stats"})


def test_donation_contract_duplicate(donations, capture):
    for _ in range(2):
        donations.emit_donation_alert(username="A", amount=1, currency="USD", source="streamlabs", event_id="dup")
    check_contract("donation", "duplicate", capture.calls, new_sinks={"stats"})


def test_donation_contract_queue_failure(donations, capture, monkeypatch):
    from modules import alert_processor

    def boom(alert):
        raise RuntimeError("queue down")

    monkeypatch.setattr(alert_processor, "enqueue_alert", boom)
    donations.emit_donation_alert(username="E", amount=5, currency="USD", source="streamlabs", event_id="z")
    check_contract("donation", "queue_failure", capture.calls, new_sinks={"stats"})


# ---------------------------------------------------------------------- Discord

DISCORD_MESSAGE = {"username": "mika", "display_name": "Mika", "user_id": "7", "message": "!Hello there",
                   "message_clean": "!Hello there", "attachment_urls": "https://cdn.example/a.png",
                   "is_command": True, "command": "Hello", "channel_id": "100", "channel_name": "general",
                   "guild_id": "200", "guild_name": "Server", "message_id": "300"}
DISCORD_JOIN = {"username": "bo", "display_name": "Bo", "user_id": "8", "guild_id": "200",
                "guild_name": "Server", "member_count": 42}


@pytest.mark.parametrize("scenario,event_type,fields", [
    ("message", "discord_message", DISCORD_MESSAGE),
    ("member_join", "discord_member_join", DISCORD_JOIN),
])
def test_discord_contract(capture, scenario, event_type, fields):
    from modules import discord_service as ds

    ds._emit_discord_event(event_type, dict(fields))
    check_contract("discord", scenario, capture.calls)


# ---------------------------------------------------------------------- YouTube


@pytest.fixture
def youtube(monkeypatch, capture):
    from types import SimpleNamespace

    from modules import donation_alerts as da
    from modules import poll_manager
    from modules import youtube as yt
    from modules.dataobjects import YouTubeData

    monkeypatch.setattr(yt, "_is_youtube_chat_overlay_enabled", lambda: True)
    monkeypatch.setattr(yt, "_own_messages", yt._OwnMessages())
    monkeypatch.setattr(da, "get_settings", lambda: SimpleNamespace(alert_currency="usd"))
    monkeypatch.setattr(da, "_seen_ids", type(da._seen_ids)())
    monkeypatch.setattr(poll_manager, "get_poll_manager", lambda: SimpleNamespace(
        try_moderator_start=lambda m: capture.add("poll_start", m),
        try_register_vote=lambda m: capture.add("poll_vote", m)))
    client = object.__new__(yt.YouTubeClient)
    client.youtube_data = YouTubeData(bot_channel_id="UCbot")
    return client


def _yt(mtype, snippet=None, author=None, item_id="I1"):
    return {"id": item_id, "snippet": dict(snippet or {}, type=mtype),
            "authorDetails": dict({"displayName": "Viewer", "channelId": "UCv"}, **(author or {}))}


YOUTUBE_SCENARIOS = {
    "chat_viewer": _yt("textMessageEvent", {"textMessageDetails": {"messageText": "!hello world"}},
                       {"isChatModerator": True}),
    "chat_owner_display_only": _yt("textMessageEvent", {"displayMessage": "hi"}, {"isChatOwner": True}),
    "chat_bot": _yt("textMessageEvent", {"displayMessage": "Thanks!"}, {"channelId": "UCbot"}),
    "chat_empty": _yt("textMessageEvent", {}),
    "sponsor": _yt("newSponsorEvent", {"newSponsorDetails": {"memberLevelName": "Gold"}, "displayMessage": "hey"}),
    "sponsor_upgrade": _yt("newSponsorEvent", {"newSponsorDetails": {"memberLevelName": "Gold", "isUpgrade": True}}),
    "gift_received": _yt("giftMembershipReceivedEvent", {"giftMembershipReceivedDetails": {"memberLevelName": "Gold"}}),
    "jewels": _yt("giftEvent", {"giftDetails": {"giftName": "Rose", "jewelsAmount": 50, "comboCount": 2,
                                                 "giftUrl": "https://yt3.example/rose.png", "altText": "A rose"}}),
    "deleted": _yt("tombstone", {"authorChannelId": "UCbad"}, item_id="m1"),
    "banned": _yt("userBannedEvent", {"userBannedDetails": {"bannedUserDetails": {
        "channelId": "UCbad", "displayName": "Bad"}, "banType": "temporary", "banDurationSeconds": "300"}}),
    "milestone_1": _yt("memberMilestoneChatEvent", {"memberMilestoneChatDetails": {"memberMonth": 1}}),
    "milestone_12": _yt("memberMilestoneChatEvent", {"memberMilestoneChatDetails": {
        "memberMonth": 12, "memberLevelName": "Gold", "userComment": "still here"}}),
    "gift": _yt("membershipGiftingEvent", {"membershipGiftingDetails": {
        "giftMembershipsCount": 5, "giftMembershipsLevelName": "Gold"}, "displayMessage": "gifted!"}),
    "superchat": _yt("superChatEvent", {"superChatDetails": {
        "amountMicros": "5000000", "currency": "USD", "amountDisplayString": "$5.00", "userComment": "gg"}}),
    "supersticker": _yt("superStickerEvent", {"superStickerDetails": {
        "amountMicros": 2500000, "superStickerMetadata": {"altText": "dancing cat"}}}),
    "fan_funding": _yt("fanFundingEvent", {"fanFundingEventDetails": {"amountMicros": "1000000",
                                                                      "userComment": "thanks"}}),
}


@pytest.mark.parametrize("scenario", sorted(YOUTUBE_SCENARIOS))
def test_youtube_contract(youtube, capture, scenario):
    youtube._route_live_chat_message(YOUTUBE_SCENARIOS[scenario])
    check_contract("youtube", scenario, capture.calls, extra_keys={"new-message": {"avatar"}})


@pytest.mark.parametrize("scenario", ["sponsor", "milestone_12", "gift", "superchat"])
def test_youtube_contract_alerts_off(youtube, capture, scenario):
    youtube.youtube_data.alerts_enabled = False
    youtube._route_live_chat_message(YOUTUBE_SCENARIOS[scenario])
    check_contract("youtube", f"{scenario}_alerts_off", capture.calls)
