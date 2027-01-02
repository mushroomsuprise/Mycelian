# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Twitch from the wire to every destination, through the real twitchAPI library.

A stand-in server (``_twitch_wire``) sends the messages in Twitch's documentation. They pass the
library's websocket and classes, the app's patches for it, the app's own subscribe routine and the
handlers. The other Twitch tests give handlers ready-made objects, which hides what the library does.
"""

from __future__ import annotations

import asyncio
import datetime
import enum
import logging
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from twitchAPI.object.base import TwitchObject
from twitchAPI.twitch import Twitch

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from modules import ad_manager, alertutils, bingo, twitch as tw, twitch_goals, twitch_moderators  # noqa: E402
from modules import twitch_predictions, twitch_subscriber_registry  # noqa: E402

from _service_payloads import payloads  # noqa: E402
from _twitch_wire import TwitchServer, wait_until  # noqa: E402
from test_events__twitch_contracts import _alert, _quiet_side_hooks, api, capture  # noqa: E402,F401

EVENTS = payloads("twitch")["events"]


class Everything:
    """Sign-in scopes of a user who allowed everything."""

    def __contains__(self, scope):
        return True


class Wire:
    def __init__(self, api, server, capture):  # noqa: F811
        self.api, self.server, self.capture, self.seen = api, server, capture, []

    def notify(self, key, variant="", **changes):
        """Send one event and wait until its handler is done."""
        count = len(self.seen)
        self.server.notify(key, variant, **changes)
        wait_until(lambda: len(self.seen) > count, what=f"the {key} handler")
        return self.seen[-1].event

    def got(self, sink):
        return self.capture.raw.get(sink, [])

    def connector(self):
        (event,) = self.got("connector")
        return event


@pytest.fixture
def server():
    s = TwitchServer().start()
    yield s
    s.stop()


@pytest.fixture
def wire(server, api, capture, monkeypatch, caplog):  # noqa: F811
    api.user = SimpleNamespace(id="1337", display_name="Me")
    api.user_id = "1337"
    channel_info, api.twitch = api.twitch.get_channel_information, Twitch("client-id", authenticate_app=False,
                                                                          base_url=server.helix_url,
                                                                          auth_base_url=server.auth_url)
    api.twitch.auto_refresh_auth = False
    api.twitch.get_channel_information = channel_info
    asyncio.run(api.twitch.set_user_authentication("token", [], validate=False))
    api.auth_token = "token"

    async def yes(*a, **k):
        return True

    for name in ("stage_twitch_api", "_ensure_user_authenticated", "_seed_current_category"):
        monkeypatch.setattr(api, name, yes)
    monkeypatch.setattr(api, "start_health_check", lambda: None)
    monkeypatch.setattr(tw, "token_scopes", lambda token: Everything())
    monkeypatch.setattr(tw, "is_twitch_api_ready", lambda: True)
    monkeypatch.setattr(twitch_moderators, "get_moderator_cache", lambda: SimpleNamespace(refresh=yes))
    registry = twitch_subscriber_registry.get_subscriber_registry()
    registry.sync_from_helix = yes
    registry.was_new_sub_alerted_recently.return_value = False
    monkeypatch.setattr(twitch_goals, "refresh_from_twitch", lambda: None)
    monkeypatch.setattr(twitch_goals, "_goals", {})
    updates = []
    monkeypatch.setattr(twitch_predictions, "handle_event",
                        lambda kind, event: updates.append((kind, twitch_predictions.normalize(event, kind=kind))))
    breaks = []
    monkeypatch.setattr(ad_manager, "get_ad_manager", lambda: SimpleNamespace(on_ad_break_begin=breaks.append))
    for name, value in (("fetch_resub_alert", lambda *a: _alert("Resub")), ("fetch_sub_alert", lambda *a: _alert("Sub")),
                        ("fetch_streak_alert", lambda n: _alert("Streak"))):
        monkeypatch.setattr(alertutils, name, value)

    w = Wire(api, server, capture)
    w.predictions, w.ad_breaks = updates, breaks
    real = tw.EventSubWebsocket

    def local(twitch, **kw):
        sub = real(twitch, connection_url=server.socket_url, subscription_url=server.helix_url, **kw)
        add = sub._add_callback

        def add_watched(sub_id, callback, event):
            async def watched(data):
                try:
                    await callback(data)
                finally:
                    w.seen.append(data)

            add(sub_id, watched, event)

        sub._add_callback = add_watched
        return sub

    monkeypatch.setattr(tw, "EventSubWebsocket", local)
    with caplog.at_level(logging.WARNING):
        assert asyncio.run(api.intialize_twitch_api())
        capture.raw.clear()
        capture.calls.clear()
        yield w
        errors = [r.getMessage() for r in caplog.records if r.levelno >= logging.ERROR]
    asyncio.run(api.eventsub.stop())
    assert errors == []


def test_the_app_asks_twitch_for_every_event_in_the_documented_way(wire):
    assert wire.server.refused == []
    assert set(wire.server.subscriptions) == set(EVENTS)
    assert wire.api.is_connected and wire.api._eventsub_subscriptions_ready
    ids = {v for row in wire.server.subscriptions.values() for v in row["condition"].values() if v}
    assert ids == {"1337"}


# Fields of Twitch's samples that twitchAPI drops and the app does without.
NOT_USED = {
    "is_free_trial", "locked_at", "stream.offline@1:id",
    # The library calls the charity ones broadcaster_id and so on, which Twitch never sends.
    *(f"channel.charity_campaign.{step}@1:broadcaster_user_{part}"
      for step in ("donate", "progress") for part in ("id", "login", "name")),
}


def _dropped(sent, got, path=""):
    for key, value in sent.items():
        if value is None:
            continue
        if not hasattr(got, key):
            yield path + key
            continue
        have = getattr(got, key)
        if isinstance(value, dict) and isinstance(have, TwitchObject):
            yield from _dropped(value, have, f"{path}{key}.")
        elif isinstance(value, list) and value and isinstance(value[0], dict):
            assert len(have) == len(value)
            for a, b in zip(value, have):
                if isinstance(b, TwitchObject):
                    yield from _dropped(a, b, f"{path}{key}[].")
        elif not isinstance(have, (datetime.datetime, enum.Enum)):
            assert have == value, path + key


@pytest.mark.parametrize("key", sorted(EVENTS))
def test_no_field_gets_lost_on_the_way(wire, key):
    event = wire.notify(key)
    lost = [p for p in _dropped(EVENTS[key], event) if p.split(".")[-1] not in NOT_USED and f"{key}:{p}" not in NOT_USED]
    assert lost == []


def test_follow(wire):
    wire.notify("channel.follow@2")
    assert (wire.connector()["event_type"], wire.connector()["username"]) == ("twitch_follow", "Cool_User")
    assert [a["username"] for a in wire.got("next_alert")] == ["Cool_User"]


def test_the_same_message_twice_counts_once(wire):
    wire.notify("channel.follow@2", message_id="same")
    wire.server.notify("channel.follow@2", message_id="same")
    wire.notify("channel.unban@1")  # comes after it, so the repeat was handled by now
    assert len(wire.got("next_alert")) == 1


def test_chat_message(wire):
    wire.notify("channel.chat.message@1")
    (msg,) = wire.got("new-message")
    assert (msg["username"], msg["message"], msg["color"]) == ("viewer32", "Hi chat", "#00FF7F")
    assert msg["badges"].startswith("moderator/1,subscriber/12")
    assert wire.connector()["message"] == "Hi chat"


def test_resub_keeps_months_streak_and_message(wire):
    wire.notify("channel.subscription.message@1")
    event = wire.connector()
    assert (event["event_type"], event["username"], event["months"]) == ("twitch_resub", "Cool_User", 15)
    assert event["streak_months"] == 1
    (reply,) = wire.got("chatbot_event")
    assert (reply["data"]["months"], reply["data"]["streak_months"]) == (15, 1)
    (alert,) = wire.got("next_alert")
    assert alert["alert_type"] == "resub" and alert["message"] == "Love the stream! FevziGG"
    assert (alert["resub_month"], alert["tier"]) == (15, 1)
    assert alert["emotes"] == [{"begin": 17, "end": 23, "id": "302976485"}]


def test_resub_of_a_viewer_who_hides_the_streak(wire):
    wire.notify("channel.subscription.message@1", streak_months=None)
    assert wire.connector()["streak_months"] == 0


def test_bits(wire):
    wire.notify("channel.bits.use@1")
    event = wire.connector()
    assert (event["event_type"], event["username"], event["amount"], event["message"]) == (
        "twitch_bits", "Cool_User", 2, "cheer1 hi cheer1")


def test_cheer_alert(wire):
    wire.notify("channel.cheer@1")
    (alert,) = wire.got("next_alert")
    assert (alert["alert_type"], alert["amt_cheered"], alert["message"]) == ("bit", 1000, "Cheer1000 pogchamp")


def test_raid(wire):
    wire.notify("channel.raid@1")
    event = wire.connector()
    assert (event["event_type"], event["viewer_count"], event["from_user_id"]) == ("twitch_raid", 9001, "1234")
    assert [(a["alert_type"], a["raider_count"]) for a in wire.got("next_alert")] == [("raid", 9001)]


def test_channel_points(wire):
    wire.notify("channel.channel_points_custom_reward_redemption.add@1")
    event = wire.connector()
    assert (event["username"], event["reward_title"], event["user_input"]) == ("Cooler_User", "title", "pogchamp")


def test_gift_subs(wire):
    wire.notify("channel.subscription.gift@1")
    event = wire.connector()
    assert (event["username"], event["gift_count"], event["cumulative_total"], event["tier"]) == ("Cool_User", 2, 284, 1)
    assert [a["gift_qty"] for a in wire.got("next_alert")] == [2]


def _gift_events(gifter, recipient):
    """Twitch's three messages for one gifted sub. channel.subscribe doesn't say who gifted it."""
    return {
        "gift": ("channel.subscription.gift@1", "", {
            "user_id": gifter + "-id", "user_login": gifter.lower(), "user_name": gifter, "total": 1}),
        "notice": ("channel.chat.notification@1", "", {
            "notice_type": "sub_gift", "resub": None,
            "chatter_user_id": gifter + "-id", "chatter_user_login": gifter.lower(), "chatter_user_name": gifter,
            "sub_gift": {**payloads("twitch")["variants"]["notice_sub_gift"]["sub_gift"], "recipient_user_id": recipient + "-id",
                         "recipient_user_login": recipient.lower(), "recipient_user_name": recipient}}),
        "subscribe": ("channel.subscribe@1", "", {
            "user_id": recipient + "-id", "user_login": recipient.lower(), "user_name": recipient, "is_gift": True}),
    }


@pytest.mark.parametrize("first, second", [
    (order, other)
    for order in (("gift", "notice", "subscribe"), ("gift", "subscribe", "notice"), ("notice", "subscribe", "gift"),
                  ("subscribe", "notice", "gift"), ("notice", "gift", "subscribe"), ("subscribe", "gift", "notice"))
    for other in (("gift", "notice", "subscribe"), ("subscribe", "notice", "gift"))])
def test_each_single_gift_names_its_own_recipient(wire, first, second):
    tw._clear_pending_single_gifts_for_tests()
    for gifter, recipient, order in (("Ann", "Rita", first), ("Bob", "Sam", second)):
        events = _gift_events(gifter, recipient)
        for name in order:
            key, variant, changes = events[name]
            wire.notify(key, variant, **changes)
    assert [(a["username"], a["recipient"]) for a in wire.got("next_alert")] == [("Ann", "Rita"), ("Bob", "Sam")]
    tw._clear_pending_single_gifts_for_tests()


def test_single_gifts_at_the_same_moment_go_to_the_right_gifter(wire):
    tw._clear_pending_single_gifts_for_tests()
    ann, bob = _gift_events("Ann", "Rita"), _gift_events("Bob", "Sam")
    for key, variant, changes in (ann["gift"], bob["gift"], bob["subscribe"], ann["subscribe"], ann["notice"], bob["notice"]):
        wire.notify(key, variant, **changes)
    assert sorted((a["username"], a["recipient"]) for a in wire.got("next_alert")) == [("Ann", "Rita"), ("Bob", "Sam")]
    tw._clear_pending_single_gifts_for_tests()


def _js_substring(text, begin, end):
    """text.substring(begin, end + 1) as a browser does it: an emoji is two units."""
    units = text.encode("utf-16-le")
    return units[begin * 2:(end + 1) * 2].decode("utf-16-le")


EMOJI_TEXT = "\U0001F600\U0001F600 hello Kappa \U0001F389 Kappa"


def _emoji_message():
    part = {"cheermote": None, "emote": None, "mention": None, "gif": None}
    emote = {"type": "emote", "text": "Kappa", **part, "emote": {"id": "25", "emote_set_id": "0", "owner_id": "0", "format": ["static"]}}
    return {"text": EMOJI_TEXT, "fragments": [
        {"type": "text", "text": "\U0001F600\U0001F600 hello ", **part}, emote, {"type": "text", "text": " \U0001F389 ", **part}, emote]}


def test_chat_emote_positions_work_in_a_browser_after_an_emoji(wire):
    wire.notify("channel.chat.message@1", message=_emoji_message())
    (msg,) = wire.got("new-message")
    emote_id, places = msg["emotes"].split(":")
    cut = [_js_substring(msg["message"], *map(int, place.split("-"))) for place in places.split(",")]
    assert (emote_id, cut) == ("25", ["Kappa", "Kappa"])


def test_resub_emote_positions_work_in_a_browser_after_an_emoji(wire):
    """Twitch counts characters here: the first Kappa starts at 9."""
    emotes = [{"begin": 9, "end": 13, "id": "25"}, {"begin": 17, "end": 21, "id": "25"}]
    wire.notify("channel.subscription.message@1", message={"text": EMOJI_TEXT, "emotes": emotes})
    (alert,) = wire.got("next_alert")
    assert [_js_substring(alert["message"], e["begin"], e["end"]) for e in alert["emotes"]] == ["Kappa", "Kappa"]


def test_bits_emote_positions_work_in_a_browser_after_an_emoji():
    fragments = [SimpleNamespace(**dict(f, emote=f["emote"] and SimpleNamespace(**f["emote"]))) for f in _emoji_message()["fragments"]]
    found = tw.extract_emotes_positions_from_fragments(EMOJI_TEXT, fragments)
    assert [_js_substring(EMOJI_TEXT, e["begin"], e["end"]) for e in found] == ["Kappa", "Kappa"]


def test_new_sub_comes_from_the_chat_notice_and_only_once(wire):
    wire.notify("channel.subscribe@1")  # Twitch sends this one for the same sub
    assert wire.got("next_alert") == [] and wire.got("connector") == []
    wire.notify("channel.chat.notification@1", "notice_sub")
    event = wire.connector()
    assert (event["event_type"], event["username"], event["user_id"]) == ("twitch_sub", "viewer23", "49912639")
    assert [(a["alert_type"], a["username"]) for a in wire.got("next_alert")] == [("sub", "viewer23")]


def test_a_category_change_reaches_overlays_without_the_sign_in(wire):
    wire.notify("channel.update@2")
    event = wire.connector()
    assert (event["title"], event["category"], event["language"]) == ("Best Stream Ever", "Grand Theft Auto", "en")
    (data,) = wire.got("socket:twitch_data_update")
    assert data["current_category"] == "Grand Theft Auto"
    assert not any(data[k] for k in ("auth_token", "refresh_token", "client_secret"))


def test_one_event_id_reaches_everything_a_resub_starts(wire):
    wire.notify("channel.subscription.message@1")
    ids = {p["event_id"] for sink in ("next_alert", "instant_alert", "feed", "connector") for p in wire.got(sink)}
    ids |= {p["data"]["event_id"] for p in wire.got("chatbot_event")}
    assert len(ids) == 1


def test_bingo_sees_every_twitch_event_its_squares_wait_for(wire, monkeypatch):
    seen = {}
    monkeypatch.setattr(bingo, "get_bingo", lambda: SimpleNamespace(
        is_open=True, on_chat=lambda *a: None, on_event=lambda name, event: seen.update({name: event})))
    for key, variant in (("channel.follow@2", ""), ("channel.subscription.message@1", ""),
                         ("channel.chat.notification@1", "notice_sub"), ("channel.subscription.gift@1", ""),
                         ("channel.bits.use@1", ""), ("channel.raid@1", ""), ("channel.hype_train.begin@2", "")):
        wire.notify(key, variant)
    wanted = {name: field for when in bingo.WHENS.values() for name, field in when.events.items()
              if name.startswith("twitch_")}
    assert set(seen) == set(wanted)
    assert all(seen[name][field] > 0 for name, field in wanted.items() if field)


def test_hype_train(wire):
    for step in ("begin", "progress", "end"):
        wire.notify(f"channel.hype_train.{step}@2")
    kinds = [e["event_type"] for e in wire.got("connector")]
    assert "twitch_hype_train_start" in kinds and "twitch_hype_train_end" in kinds


def test_watch_streak(wire):
    wire.notify("channel.chat.notification@1", "notice_watch_streak")
    event = wire.connector()
    assert (event["event_type"], event["username"], event["streak_count"], event["channel_points"]) == (
        "twitch_watch_streak", "viewer23", 5, 450)


def test_ban_has_its_length_in_seconds(wire):
    wire.notify("channel.ban@1")
    event = wire.connector()
    assert (event["username"], event["reason"], event["is_permanent"], event["duration_seconds"]) == (
        "Cool_User", "Offensive language", False, 60)
    wire.capture.raw.clear()
    wire.notify("channel.ban@1", is_permanent=True, ends_at=None)
    assert (wire.connector()["is_permanent"], wire.connector()["duration_seconds"]) == (True, 0)


def _action(wire, variant):
    wire.notify("channel.moderate@2", variant)
    ((data,),) = wire.got("engine:message_moderation")
    # The fields Spore Studio rules offer say the same as the details.
    for name, details in data["actions"].items():
        assert (data["action"], data["user_id"]) == (name, details["user_id"])
    return data["actions"]


def test_moderation_actions_reach_the_overlays(wire):
    assert _action(wire, "")["warning"]["reason"] == "cut it out"
    wire.capture.raw.clear()
    assert _action(wire, "moderate_delete")["delete"]["message_id"] == "ab24e0b0-2260-4bac-94e4-05eedd4ecd0e"
    wire.capture.raw.clear()
    ban = _action(wire, "moderate_ban")["ban"]
    assert (ban["user_id"], ban["reason"], ban["permanent"]) == ("141981764", "spam", True)
    wire.capture.raw.clear()
    assert _action(wire, "moderate_raid") == {} and wire.got("engine:clear_chat") == []
    wire.capture.raw.clear()
    assert _action(wire, "moderate_clear") == {} and wire.got("engine:clear_chat") == [["twitch"]]


def test_a_timeout_says_how_long_it_lasts(wire, monkeypatch):
    ends = datetime.datetime.fromisoformat("2024-11-26T23:02:15.1+00:00").timestamp()
    monkeypatch.setattr(tw.time, "time", lambda: ends - 600.4)
    timeout = _action(wire, "moderate_timeout")["timeout"]
    assert (timeout["user_name"], timeout["reason"], timeout["duration"]) == ("TwitchDev", "calm down", 600)


def test_charity(wire):
    wire.notify("channel.charity_campaign.donate@1")
    event = wire.connector()
    assert (event["amount"], event["currency"], event["charity_name"]) == (100.0, "USD", "Example name")
    wire.capture.raw.clear()
    wire.notify("channel.charity_campaign.progress@1")
    event = wire.connector()
    assert (event["current_amount"], event["target_amount"]) == (2600.0, 15000.0)


def test_goal(wire):
    for step in ("begin", "progress", "end"):
        wire.notify(f"channel.goal.{step}@1")
    events = wire.got("connector")
    assert [e["event_type"] for e in events] == ["twitch_goal_progress", "twitch_goal_progress", "twitch_goal_end"]
    assert events[2]["is_achieved"] is EVENTS["channel.goal.end@1"]["is_achieved"]


def test_prediction(wire):
    for step in ("begin", "progress", "lock", "end"):
        wire.notify(f"channel.prediction.{step}@1")
    assert [kind for kind, _ in wire.predictions] == ["begin", "progress", "lock", "end"]
    assert all([o["name"] for o in p["outcomes"]] == ["Yeah!", "No!"] for _, p in wire.predictions)
    end = wire.predictions[-1][1]
    assert end["winning_outcome_id"] == "12345" and end["outcomes"][0]["points"] == 600
    assert end["outcomes"][0]["top_predictors"][0] == {"name": "Cool_User", "points_used": 500, "points_won": 667}


def test_ad_break(wire):
    wire.notify("channel.ad_break.begin@1")
    assert wire.ad_breaks == [60] and wire.connector()["is_automatic"] is EVENTS["channel.ad_break.begin@1"]["is_automatic"]


@pytest.mark.parametrize("key,event_type,fields", [
    ("channel.vip.add@1", "twitch_vip_change", {"username": "Mod_User", "added": True}),
    ("channel.vip.remove@1", "twitch_vip_change", {"username": "Mod_User", "added": False}),
    ("channel.moderator.add@1", "twitch_mod_change", {"username": "Mod_User", "added": True}),
    ("channel.moderator.remove@1", "twitch_mod_change", {"username": "Not_Mod_User", "added": False}),
    ("channel.shield_mode.begin@1", "twitch_shield_mode", {"active": True, "moderator": "ParticularlyParticular123"}),
    ("channel.shield_mode.end@1", "twitch_shield_mode", {"active": False, "moderator": "ParticularlyParticular123"}),
    ("channel.unban@1", "twitch_unban", {"username": "Cool_User", "moderator": "Mod_User"}),
    ("channel.shoutout.receive@1", "twitch_shoutout_received", {"username": "SimplySimple", "viewer_count": 860}),
    ("stream.online@1", "twitch_stream_online", {}),
    ("stream.offline@1", "twitch_stream_offline", {}),
])
def test_simple_events_fire_their_connector(wire, key, event_type, fields):
    wire.notify(key)
    event = wire.connector()
    assert event["event_type"] == event_type
    assert {k: event[k] for k in fields} == fields


def test_moving_to_another_twitch_server_keeps_the_events_coming(wire):
    session = dict(payloads("twitch")["session"], status="reconnecting", keepalive_timeout_seconds=10,
                   reconnect_url=wire.server.socket_url)
    wire.server.send("session_reconnect", {"session": session})
    wait_until(lambda: wire.api.eventsub.active_session.id == "session-2", what="the move")
    wire.notify("channel.follow@2")
    assert len(wire.got("next_alert")) == 1


def test_a_lost_connection_subscribes_to_everything_again(wire):
    # The library notices a closed socket when two keepalives are missed.
    wire.api.eventsub.active_session.keepalive_timeout_seconds = 0.1
    wire.server.send("session_keepalive", {})
    wire.server.subscriptions.clear()
    wire.server.close_socket()
    wait_until(lambda: set(wire.server.subscriptions) == set(EVENTS), what="the new subscriptions")
    wait_until(lambda: len(wire.api.eventsub._active_subscriptions) == len(EVENTS), what="the library")
    wire.notify("channel.follow@2")
    assert len(wire.got("next_alert")) == 1 and wire.server.refused == []
