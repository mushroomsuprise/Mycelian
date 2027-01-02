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
    """Twitch counts UTF-8 bytes here, the last one included: each emoji is four."""
    emotes = [{"begin": 15, "end": 19, "id": "25"}, {"begin": 26, "end": 30, "id": "25"}]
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


def _notice(kind, **fields):
    """The changes that make Twitch's sample chat notice one of *kind*."""
    return {"resub": None, "notice_type": kind, kind: fields}


def test_bingo_sees_every_twitch_event_its_squares_wait_for(wire, monkeypatch):
    seen = {}
    monkeypatch.setattr(bingo, "get_bingo", lambda: SimpleNamespace(
        is_open=True, on_chat=lambda *a: None, on_event=lambda name, event: seen.update({name: event})))
    for key, variant in (("channel.follow@2", ""), ("channel.subscription.message@1", ""),
                         ("channel.chat.notification@1", "notice_sub"), ("channel.subscription.gift@1", ""),
                         ("channel.bits.use@1", ""), ("channel.raid@1", ""), ("channel.hype_train.begin@2", "")):
        wire.notify(key, variant)
    wire.notify("channel.chat.notification@1", **_notice("prime_paid_upgrade", sub_tier="2000"))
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


# ------------------------------------------------- /me, cheers and shared chat

PLAIN = {"cheermote": None, "emote": None, "mention": None, "gif": None}
KAPPA = {**PLAIN, "type": "emote", "text": "Kappa",
         "emote": {"id": "25", "emote_set_id": "0", "owner_id": "0", "format": ["static"]}}
SHARED = {"source_broadcaster_user_id": "99", "source_broadcaster_user_name": "Other",
          "source_broadcaster_user_login": "other"}


def _text(text):
    return {"text": text, "fragments": [{"type": "text", "text": text, **PLAIN}]}


def _stats(wire, event=""):
    """The statistics calls, or only the record_event ones of one kind as (name, amount, unit)."""
    calls = wire.got("stats")
    if not event:
        return [c["call"] for c in calls]
    return [(c["args"][1], c["args"][2], c["kwargs"].get("unit")) for c in calls
            if c["call"] == "record_event" and c["args"][0] == event]


def test_me_message_is_plain_text_for_everything_but_the_overlay(wire):
    wire.notify("channel.chat.message@1", message={"text": "\x01ACTION !waves Kappa\x01", "fragments": [
        {"type": "text", "text": "!waves ", **PLAIN}, KAPPA]})
    (overlay,) = wire.got("new-message")
    (command,) = wire.got("chat_command")
    event = wire.connector()
    assert overlay["message"] == "\x01ACTION !waves Kappa\x01" and overlay["is_action"] is True
    assert (command["message"], command["is_action"]) == ("!waves Kappa", True)
    assert (event["message"], event["is_action"], event["is_command"]) == ("!waves Kappa", True, True)
    # The positions count from the start of what the viewer wrote.
    places = overlay["emotes"].split(":")[1].split("-")
    assert _js_substring(command["message"], *map(int, places)) == "Kappa"


def test_an_ordinary_message_is_no_action(wire):
    wire.notify("channel.chat.message@1")
    assert wire.got("new-message")[0]["is_action"] is False and wire.connector()["is_action"] is False


@pytest.mark.parametrize("who", [
    {"user_id": None, "user_login": None, "user_name": None},
    {"user_id": "407665396", "user_login": "ananonymouscheerer", "user_name": "AnAnonymousCheerer"}])
def test_an_anonymous_cheer_has_no_name_in_connectors(wire, who):
    wire.notify("channel.bits.use@1", bits=100, **who)
    event = wire.connector()
    assert (event["username"], event["user_id"], event["is_anonymous"], event["amount"]) == ("Anonymous", "", True, 100)


@pytest.mark.parametrize("order", [
    "cheer A, bits A, cheer B, bits B", "bits A, bits B, cheer A, cheer B", "bits A, cheer B, cheer A, bits B"])
def test_two_equal_cheers_keep_their_own_message(wire, order):
    for step in order.split(", "):
        kind, name = step.split()
        if kind == "bits":
            wire.notify("channel.bits.use@1", bits=100, message=_text(f"Cheer100 {name}"))
        else:
            wire.notify("channel.cheer@1", user_id="1234", bits=100, message=f"Cheer100 {name}")
    wanted = [f"Cheer100 {step[-1]}" for step in order.split(", ") if step.startswith("cheer")]
    assert [a["message"] for a in wire.got("next_alert")] == wanted


def test_a_message_from_another_channel_is_only_shown(wire, monkeypatch):
    from modules import chat_moderation

    acted = []
    monkeypatch.setattr(chat_moderation, "get_moderation", lambda: SimpleNamespace(
        handle=acted.append, check=lambda msg, hide_only=False: None))
    wire.notify("channel.chat.message@1", message=_text("!join"), source_message_id="theirs", source_badges=[], **SHARED)
    assert set(wire.capture.raw) == {"new-message"} and acted == []
    (msg,) = wire.got("new-message")
    assert (msg["from_shared_chat"], msg["source_channel"], msg["source_channel_login"]) == (True, "Other", "other")


def test_a_filtered_message_from_another_channel_is_hidden_but_not_punished(wire, monkeypatch):
    from modules import chat_moderation

    moderation = chat_moderation.ChatModeration()
    monkeypatch.setattr(moderation, "load", lambda: None)
    monkeypatch.setattr(moderation, "enforce", lambda *a: pytest.fail("acted on another channel's viewer"))
    moderation.settings.enabled = moderation.settings.links.enabled = True
    monkeypatch.setattr(chat_moderation, "get_moderation", lambda: moderation)
    wire.notify("channel.chat.message@1", message=_text("see www.evil.com"), badges=[], source_message_id="theirs",
                source_badges=[], **SHARED)
    assert wire.capture.raw == {}


def test_our_own_message_in_a_shared_chat_counts(wire):
    own = {"source_broadcaster_user_id": EVENTS["channel.chat.message@1"]["broadcaster_user_id"],
           "source_broadcaster_user_name": "Me", "source_broadcaster_user_login": "me"}
    wire.notify("channel.chat.message@1", source_message_id="x", source_badges=[], **own)
    assert "from_shared_chat" not in wire.got("new-message")[0]
    assert wire.got("chat_command") and wire.connector()["event_type"] == "twitch_chat_message"


@pytest.mark.parametrize("action", ["delete", "timeout", "ban"])
def test_moderation_by_a_shared_channel_works_like_our_own(wire, action):
    details = payloads("twitch")["variants"][f"moderate_{action}"][action]
    own = _action(wire, f"moderate_{action}")
    wire.capture.raw.clear()
    wire.notify("channel.moderate@2", action=f"shared_chat_{action}", warn=None,
                source_broadcaster_user_id="99", **{f"shared_chat_{action}": details})
    ((data,),) = wire.got("engine:message_moderation")
    assert set(data["actions"]) == {action}
    mine, theirs = own[action], data["actions"][action]
    assert {k: v for k, v in theirs.items() if k != "duration"} == {k: v for k, v in mine.items() if k != "duration"}


def test_a_shared_delete_finds_the_message_by_its_id_in_the_other_channel(wire):
    wire.notify("channel.chat.message@1", source_message_id="theirs", source_badges=[], **SHARED)
    details = dict(payloads("twitch")["variants"]["moderate_delete"]["delete"], message_id="theirs")
    wire.notify("channel.moderate@2", action="shared_chat_delete", warn=None, shared_chat_delete=details)
    ((data,),) = wire.got("engine:message_moderation")
    assert data["actions"]["delete"]["message_id"] == EVENTS["channel.chat.message@1"]["message_id"]


@pytest.mark.parametrize("kind", ["sub", "resub", "prime_paid_upgrade", "pay_it_forward", "sub_gift"])
def test_notices_of_another_channel_do_nothing(wire, kind):
    wire.notify("channel.chat.notification@1", resub=None, notice_type=f"shared_chat_{kind}", **SHARED)
    wire.notify("channel.chat.notification@1", **SHARED, **_notice("bits_badge_tier", tier=1000))
    assert wire.capture.raw == {}


# ------------------------------------------------- notices with a feed row only


@pytest.mark.parametrize("notice, upgrade, tier, gifter", [
    (("prime_paid_upgrade", {"sub_tier": "2000"}), "prime", 2, ""),
    (("gift_paid_upgrade", {"gifter_is_anonymous": False, "gifter_user_id": "1", "gifter_user_name": "Ann",
                            "gifter_user_login": "ann"}), "gift", "", "Ann"),
    (("gift_paid_upgrade", {"gifter_is_anonymous": True, "gifter_user_id": None, "gifter_user_name": None,
                            "gifter_user_login": None}), "gift", "", "")])
def test_a_sub_upgrade_has_a_row_but_no_alert(wire, notice, upgrade, tier, gifter):
    wire.notify("channel.chat.notification@1", **_notice(notice[0], **notice[1]))
    event = wire.connector()
    assert (event["event_type"], event["username"], event["user_id"]) == ("twitch_sub_upgrade", "viewer23", "49912639")
    assert (event["upgrade_type"], event["tier"], event["gifter_name"]) == (upgrade, tier, gifter)
    (reply,) = wire.got("chatbot_event")
    assert (reply["type"], reply["data"]["upgrade_type"]) == ("sub_upgrade", upgrade)
    (row,), (stored,) = wire.got("feed"), wire.got("stored_alert")
    assert row["badge_type"] == stored["alert_type"] == "sub_upgrade" and row["alert_id"] == stored["alert_id"]
    assert _stats(wire, "sub_upgrade") == [("viewer23", 1, upgrade)]
    assert not {"next_alert", "instant_alert", "new-message"} & set(wire.capture.raw)
    assert not [c for c in _stats(wire) if c != "record_event"]  # no sub and no resub


def test_a_passed_on_gift_and_a_bits_badge_have_a_row_but_no_alert(wire):
    wire.notify("channel.chat.notification@1", **_notice(
        "pay_it_forward", gifter_is_anonymous=False, gifter_user_id="1", gifter_user_name="Ann", gifter_user_login="ann",
        recipient_user_id="2", recipient_user_name="Rita", recipient_user_login="rita"))
    wire.notify("channel.chat.notification@1", **_notice("bits_badge_tier", tier=1000))
    forward, badge = wire.got("connector")
    assert (forward["event_type"], forward["gifter_name"], forward["recipient_name"]) == ("twitch_pay_it_forward", "Ann", "Rita")
    assert (badge["event_type"], badge["threshold"]) == ("twitch_bits_badge", 1000)
    assert [r["type"] for r in wire.got("chatbot_event")] == ["pay_it_forward", "bits_badge"]
    assert [r["badge_type"] for r in wire.got("feed")] == ["pay_it_forward", "bits_badge"]
    assert [s["alert_type"] for s in wire.got("stored_alert")] == ["pay_it_forward", "bits_badge"]
    assert not {"next_alert", "instant_alert", "stats"} & set(wire.capture.raw)


def test_feed_only_events_follow_the_twitch_alerts_switch(wire, monkeypatch):
    monkeypatch.setattr(tw, "_twitch_alerts_enabled", lambda: False)
    wire.notify("channel.chat.notification@1", **_notice("prime_paid_upgrade", sub_tier="1000"))
    wire.notify("channel.charity_campaign.donate@1")
    assert not {"feed", "stored_alert"} & set(wire.capture.raw)
    assert [e["event_type"] for e in wire.got("connector")] == ["twitch_sub_upgrade", "twitch_charity_donation"]
    assert _stats(wire, "sub_upgrade") and _stats(wire, "charity")


def test_a_charity_donation_reaches_the_feed_the_chatbot_and_statistics(wire):
    wire.notify("channel.charity_campaign.donate@1")
    name = EVENTS["channel.charity_campaign.donate@1"]["user_name"]
    (row,), (stored,), (reply,) = wire.got("feed"), wire.got("stored_alert"), wire.got("chatbot_event")
    assert row["badge_type"] == stored["alert_type"] == "charity_donation"
    assert (stored["amount"], stored["donation_amount"], stored["currency"]) == (100.0, 100.0, "USD")
    assert reply["type"] == "charity_donation" and reply["data"]["charity_name"] == "Example name"
    assert "100" in reply["data"]["formatted_amount"] and "100" in row["message"]
    assert _stats(wire, "charity") == [(name, 100.0, "USD")]
    assert not {"next_alert", "instant_alert"} & set(wire.capture.raw)


def test_a_modiversary_is_stored_for_after_a_restart(wire):
    wire.notify("channel.chat.notification@1", **_notice("modiversary", months=24))
    (stored,) = wire.got("stored_alert")
    assert (stored["alert_type"], stored["username"], stored["months"]) == ("modiversary", "viewer23", 24)
    assert wire.got("feed")[0]["alert_id"] == stored["alert_id"] and "next_alert" not in wire.capture.raw


# ------------------------------------------------- gifts, subs, raids


def _anonymous_gift(recipient):
    events = _gift_events("Nobody", recipient)
    events["gift"][2].update(user_id=None, user_login=None, user_name=None, is_anonymous=True, cumulative_total=None)
    events["notice"][2].update(chatter_user_id=None, chatter_user_login=None, chatter_user_name=None,
                               chatter_is_anonymous=True)
    return events


@pytest.mark.parametrize("order", [("gift", "notice", "subscribe"), ("notice", "subscribe", "gift"),
                                   ("subscribe", "gift", "notice")])
def test_an_anonymous_gift_leaves_the_next_gift_its_own_recipient(wire, order):
    tw._clear_pending_single_gifts_for_tests()
    for events in (_anonymous_gift("Rita"), _gift_events("Bob", "Sam")):
        for name in order:
            key, variant, changes = events[name]
            wire.notify(key, variant, **changes)
    assert [(a["username"], a["recipient"]) for a in wire.got("next_alert")] == [("Anonymous", "Rita"), ("Bob", "Sam")]
    tw._clear_pending_single_gifts_for_tests()


def test_the_chatbot_thanks_for_a_gift_when_the_recipient_is_known(wire):
    tw._clear_pending_single_gifts_for_tests()
    events = _gift_events("Ann", "Rita")
    wire.notify(events["gift"][0], **events["gift"][2])
    assert wire.got("chatbot_event") == [] and wire.got("next_alert") == []
    wire.notify(events["notice"][0], **events["notice"][2])
    (reply,), (alert,), (gift,) = wire.got("chatbot_event"), wire.got("next_alert"), wire.got("connector")
    assert (reply["data"]["recipient"], reply["data"]["recipient_name"], alert["recipient"]) == ("Rita", "Rita", "Rita")
    assert reply["data"]["event_id"] == alert["event_id"] == gift["event_id"]  # the gift's own, not the notice's
    tw._clear_pending_single_gifts_for_tests()


def test_a_new_sub_has_no_months_left_from_the_alert_it_copies(wire, monkeypatch):
    def used(*a):
        alert = _alert("Sub")
        alert.resub_month, alert.months_prepaid = 15, 6
        return alert

    monkeypatch.setattr(alertutils, "fetch_sub_alert", used)
    wire.notify("channel.chat.notification@1", "notice_sub")
    (alert,) = wire.got("next_alert")
    assert (alert["resub_month"], alert["months_prepaid"]) == (0, 0)


def test_a_raid_alert_does_not_wait_for_a_slow_category(wire, monkeypatch):
    async def hangs(*a, **k):
        await asyncio.sleep(60)

    monkeypatch.setattr(tw, "_RAID_LOOKUP_TIMEOUT_SECONDS", 0.05)
    monkeypatch.setattr(wire.api.twitch, "get_channel_information", hangs)
    wire.notify("channel.raid@1")
    assert [a["raider_count"] for a in wire.got("next_alert")] == [9001] and wire.connector()["viewer_count"] == 9001


# ------------------------------------------------- hype train, polls, ads, channel


def test_the_first_hype_train_ever_breaks_no_record(wire, monkeypatch):
    asked = []
    monkeypatch.setattr(alertutils, "fetch_hype_train_alert", lambda level, record=False: asked.append((level, record)))
    wire.notify("channel.hype_train.begin@2", level=1, all_time_high_level=1, all_time_high_total=0)
    wire.notify("channel.hype_train.progress@2", level=2, all_time_high_level=1, all_time_high_total=0)
    assert asked and not any(record for _, record in asked)
    asked.clear()
    wire.notify("channel.hype_train.begin@2", id="second", level=1, all_time_high_level=1, all_time_high_total=500)
    wire.notify("channel.hype_train.progress@2", id="second", level=2, all_time_high_level=1, all_time_high_total=500)
    assert any(record for _, record in asked)


def test_a_hype_train_names_its_biggest_contributor_or_nobody(wire):
    people = [{"user_id": str(n), "user_login": name.lower(), "user_name": name, "type": "bits", "total": total}
              for n, name, total in ((1, "Small", 50), (2, "Big", 900))]
    wire.notify("channel.hype_train.begin@2", top_contributions=people)
    wire.notify("channel.hype_train.begin@2", id="second", top_contributions=[])
    big, nobody = [r["data"] for r in wire.got("chatbot_event")]
    assert (big["username"], big["user_login"], big["user_id"]) == ("Big", "big", "2")
    assert (nobody["username"], nobody["user_login"], nobody["user_id"]) == ("A viewer", "", "")
    rows = [r["message"] for r in wire.got("feed") if r["badge_type"] == "hype_train"]
    assert rows[0].startswith("Hype Train started by Big!") and rows[1].startswith("Hype Train started! Level")


def test_a_hype_level_alert_has_a_feed_row(wire, monkeypatch):
    monkeypatch.setattr(alertutils, "fetch_hype_train_alert", lambda level, record=False: _alert("Level"))
    wire.notify("channel.hype_train.begin@2", level=1, all_time_high_level=9, all_time_high_total=90000)
    rows = [r for r in wire.got("feed") if r["badge_type"] == "hype_train_level"]
    assert [(r["message"], r["level"]) for r in rows] == [("Hype Train Level 1!", 1)]


def test_the_end_of_a_hype_train_keeps_its_contributors(wire):
    wire.notify("channel.hype_train.end@2")
    (stored,) = [s for s in wire.got("stored_alert") if s["alert_type"] == "hype_train_end"]
    sent = EVENTS["channel.hype_train.end@2"]
    assert (stored["level"], stored["total_contributions"]) == (sent["level"], sent["total"])
    assert stored["message"].startswith("Top: ") and sent["top_contributions"][0]["user_name"] in stored["message"]


@pytest.mark.parametrize("statuses", [("completed", "archived"), ("archived",), ("terminated", "archived")])
def test_a_poll_ends_once(wire, statuses):
    for status in statuses:
        wire.notify("channel.poll.end@1", status=status)
    assert wire.connector()["status"] == statuses[0]
    wire.capture.raw.clear()
    wire.notify("channel.poll.end@1", id="another", status="completed")
    assert wire.connector()["event_type"] == "twitch_poll_end"


@pytest.mark.parametrize("automatic", [True, False])
def test_an_automatic_ad_break_was_requested_by_nobody(wire, automatic):
    wire.notify("channel.ad_break.begin@1", is_automatic=automatic)
    name = EVENTS["channel.ad_break.begin@1"]["requester_user_name"]
    assert name and wire.connector()["requester"] == ("" if automatic else name)


def test_a_channel_update_that_changes_nothing_here_is_skipped(wire):
    wire.notify("channel.update@2")
    wire.notify("channel.update@2", content_classification_labels=["MatureGame"])
    assert wire.connector()["title"] == "Best Stream Ever"
    wire.notify("channel.update@2", title="New title")
    assert [e["title"] for e in wire.got("connector")] == ["Best Stream Ever", "New title"]
