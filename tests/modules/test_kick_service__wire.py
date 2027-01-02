# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Kick: frames as Kick's websocket sends them, from the socket callback to the published events."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from modules import kick_service as ks  # noqa: E402
from modules import stream_sessions  # noqa: E402

from _service_payloads import payloads  # noqa: E402
from test_kick_service import Resp, alerts, connectors, svc  # noqa: E402,F401

FRAMES = payloads("kick")["frames"]


def send(svc, name, channel=None, **data):  # noqa: F811
    frame = dict(FRAMES[name])
    if channel:
        frame["channel"] = channel
    if data:
        frame["data"] = json.dumps(dict(json.loads(frame["data"]), **data))
    svc.on_frame(json.dumps(frame))


def test_a_chat_message_keeps_its_name_badges_color_and_months(svc):  # noqa: F811
    send(svc, "chat")
    (ev,) = svc.events
    msg = ev.payloads["overlay_chat"]["msg"]
    assert (msg["username"], msg["user_id"], msg["message"]) == ("Mossy_Cap", "501", "hello chat")
    assert (msg["badges"], msg["color"], msg["twmsgid"]) == ("subscriber/3", "#31D6C2", "01a2bf3c-0001")
    assert connectors(svc)[0]["message"] == "hello chat" and "emote_parts" not in msg


def test_emotes_show_as_their_names(svc):  # noqa: F811
    send(svc, "chat_emotes")
    (ev,) = svc.events
    assert ev.payloads["overlay_chat"]["msg"]["message"] == "so good KEKW KEKW POLICE"
    assert ev.message == "so good KEKW KEKW POLICE" and connectors(svc)[0]["message"] == ev.message
    parts = ev.payloads["overlay_chat"]["msg"]["emote_parts"]
    assert "".join(p["text"] for p in parts) == ev.message
    assert [p["url"] for p in parts if "url" in p] == [f"https://files.kick.com/emotes/{i}/fullsize" for i in (37226, 37226, 37230)]
    assert ks.readable_text("[emote:x:y] [link] [emote:1:]") == "[emote:x:y] [link] [emote:1:]"
    assert ks.readable_text(None) == ""


def test_our_own_message_with_an_emote_is_still_recognised(svc):  # noqa: F811
    svc._note_sent("thanks [emote:37226:KEKW]")
    send(svc, "chat", content="thanks [emote:37226:KEKW]")
    assert connectors(svc) == []


@pytest.mark.parametrize("name", ["chatroom_updated", "kicks_leaderboard"])
def test_other_frames_are_ignored(svc, name):  # noqa: F811
    send(svc, name)
    assert svc.events == []


def moderated(svc):  # noqa: F811
    """What overlays are told; nothing else in the app may hear of it."""
    out = []
    for ev in svc.events:
        assert set(ev.payloads) == {"socket"}
        ((name, data),) = ev.payloads["socket"]
        assert (name, data["platform"]) == ("message_moderation", "kick")
        out.append(data)
    return out


def test_a_deleted_message_names_the_message(svc):  # noqa: F811
    send(svc, "chat")
    shown = svc.events.pop().payloads["overlay_chat"]["msg"]
    send(svc, "message_deleted")
    (data,) = moderated(svc)
    assert data["actions"]["delete"]["message_id"] == shown["id"] == "01a2bf3c-0001"
    assert (data["action"], data["message_id"]) == ("delete", shown["id"])


def test_a_kick_timeout_and_ban_look_like_the_ones_from_twitch(svc):  # noqa: F811
    send(svc, "user_banned")
    send(svc, "user_banned", id="d8c75a44-0002", permanent=True, duration=None)
    timeout, ban = moderated(svc)
    assert timeout["actions"] == {"timeout": {
        "user_id": "503", "user_name": "PuffballPete", "reason": None, "duration": 300}}  # Kick says 5 minutes
    assert ban["actions"] == {"ban": {
        "user_id": "503", "user_name": "PuffballPete", "reason": None, "permanent": True}}
    assert (ban["action"], ban["user_id"], ban["moderator_name"]) == ("ban", "503", "ModMorel")


@pytest.mark.parametrize("name, broken", [
    ("message_deleted", {"message": None}), ("message_deleted", {"message": {}}),
    ("user_banned", {"user": None}), ("user_banned", {"user": {"username": "PuffballPete"}})])
def test_moderation_without_an_id_removes_nothing(svc, name, broken):  # noqa: F811
    send(svc, name, **broken)
    assert svc.events == []


def test_support_frames_become_alerts(svc):  # noqa: F811
    for name in ("subscription", "host", "gifted_subs", "kicks_gifted"):
        send(svc, name)
    assert [(a["obj"].alert_type, a["obj"].username) for a in alerts(svc)] == [
        ("resub", "ChanterElla"), ("raid", "ButtonBud"), ("giftsub", "MorelSupport"), ("bit", "EnokiEcho")]
    sub, host, gift, kicks = connectors(svc)
    assert sub["months"] == 14
    assert host["viewers"] == 12 and host["message"] == ""
    assert (kicks["amount"], kicks["gift_name"], kicks["message"]) == (500, "Rage Quit", "take this")
    assert gift["recipients"] == "a_viewer, b_viewer, c_viewer"
    assert alerts(svc)[3]["instant"]["images"]["gift"].endswith("/rage-quit.webp")


def test_a_gift_counts_every_sub_and_not_only_the_named_viewers(svc):  # noqa: F811
    send(svc, "gifted_subs")
    assert connectors(svc)[0]["count"] == 50 and alerts(svc)[0]["obj"].amount == 50
    assert "gifted 50 subs" in alerts(svc)[0]["feed"]["message"]
    assert svc.events[0].payloads["stats"] == [
        ("record_event", ["giftsub"], {"username": "MorelSupport", "amount": 50, "platform": "kick", "user_id": ""}),
        *(("record_event", ["giftsub_received"], {"username": name, "amount": 1, "platform": "kick", "user_id": ""})
          for name in ("a_viewer", "b_viewer", "c_viewer"))]


def test_a_big_gift_in_two_parts_is_one_alert(svc):  # noqa: F811
    send(svc, "gifted_subs_first_part")
    send(svc, "gifted_subs_second_part")
    assert [c["count"] for c in connectors(svc)] == [150] and len(alerts(svc)) == 1
    gift, rest = svc.events
    assert set(rest.payloads) == {"stats"}  # only who else got one
    got = [call for ev in (gift, rest) for call in ev.payloads["stats"]]
    assert [(args[0], who["username"], who["amount"]) for _name, args, who in got] == [
        ("giftsub", "MorelSupport", 150), ("giftsub_received", "d_viewer", 1), ("giftsub_received", "e_viewer", 1)]


def test_a_gift_to_one_viewer_names_them(svc):  # noqa: F811
    send(svc, "gifted_subs", gifted_usernames=["a_viewer"], gifted_total=1)
    send(svc, "gifted_subs")
    one, many = alerts(svc)
    for part in (vars(one["obj"]), one["stored"], one["instant"], one["feed"]):
        assert part["recipient"] == "a_viewer"
    assert many["feed"]["recipient"] == "" and many["feed"]["recipients"] == "a_viewer, b_viewer, c_viewer"


def test_kicks_name_the_gift_and_who_sent_it(svc):  # noqa: F811
    send(svc, "kicks_gifted")
    (alert,), (ev,) = alerts(svc), svc.events
    for part in (alert["stored"], alert["instant"], alert["feed"]):
        assert (part["gift_name"], part["source"]) == ("Rage Quit", "kick")
    assert ev.user_id == ev.payloads["stats"][0][2]["user_id"] == connectors(svc)[0]["user_id"] == "505"


def test_statistics_and_connectors_hear_of_the_emotes(svc):  # noqa: F811
    from modules import emote_stats
    from modules.emote_catalog import EmoteCatalog

    send(svc, "chat_emotes")
    assert connectors(svc)[0]["emotes"] == "KEKW,KEKW,POLICE"
    text = svc.events[0].payloads["stats"][1][2]["message"]
    counted = emote_stats.find("kick", text, (), EmoteCatalog(Path("nowhere.json")))
    assert {(e.service, e.id, e.name): n for e, n in counted.items()} == {
        ("kick", "37226", "KEKW"): 2, ("kick", "37230", "POLICE"): 1}


def test_a_reply_says_what_it_answers(svc):  # noqa: F811
    send(svc, "chat", type="reply", metadata={
        "original_sender": {"id": 502, "username": "SporeSprout"},
        "original_message": {"id": "01a2bf3c-0002", "content": "so good [emote:37226:KEKW]"}})
    send(svc, "chat", id="x2")
    reply, plain = svc.events
    assert reply.payloads["overlay_chat"]["msg"]["reply"] == {
        "parent_message_id": "01a2bf3c-0002", "parent_message_body": "so good KEKW", "parent_user_name": "SporeSprout",
        "parent_user_login": "sporesprout", "thread_message_id": "01a2bf3c-0002"}
    assert reply.payloads["stats"][1][2]["reply_to"] == ("502", "SporeSprout")
    assert "reply" not in plain.payloads["overlay_chat"]["msg"] and "reply_to" not in plain.payloads["stats"][1][2]


def test_a_reward_reaches_every_destination(svc):  # noqa: F811
    svc.settings.chatbot_events_enabled = True
    send(svc, "reward_redeemed", user_input="Drink [emote:1:Water]")
    (ev,) = svc.events
    (fields,), ((etype, said),) = connectors(svc), ev.payloads["chatbot_events"]["events"]
    assert (fields["event_type"], fields["username"], fields["user_id"], fields["reward_title"], fields["user_input"]) == (
        "kick_reward", "LilTruffle", "504", "Hydrate", "Drink Water")
    assert (fields["cost"], fields["status"]) == (0, "")  # this frame doesn't have them
    assert etype.value == "kick_reward" and (said["reward_title"], said["message"]) == ("Hydrate", "Drink Water")
    assert ev.payloads["stats"] == [("record_event", ["point_redeem"], {
        "username": "LilTruffle", "amount": 0, "platform": "kick", "user_id": "504", "alert_name": "Hydrate"})]
    feed = ev.payloads["alert"]["feed"]
    assert (feed["badge_type"], feed["source"], feed["user_message"]) == ("points", "kick", "Drink Water")


def test_one_redemption_counts_once_whatever_its_status_becomes(svc):  # noqa: F811
    webhook_names = {"reward_title": None, "reward": {"id": "r1", "title": "Hydrate", "cost": 100}}
    send(svc, "reward_redeemed", id="red-1", status="pending", **webhook_names)
    send(svc, "reward_redeemed", id="red-1", status="accepted", **webhook_names)
    send(svc, "reward_redeemed", id="red-2", status="pending", **webhook_names)
    send(svc, "reward_redeemed")
    send(svc, "reward_redeemed")  # without an id: redeemed twice
    assert [(c["cost"], c["status"]) for c in connectors(svc)] == [(100, "pending"), (100, "pending"), (0, ""), (0, "")]


@pytest.mark.parametrize("name", ["subscription", "host", "gifted_subs", "kicks_gifted"])
def test_the_same_event_on_two_channels_counts_once(svc, name):  # noqa: F811
    send(svc, name, channel="chatrooms.1001.v2")
    send(svc, name, channel="chatroom_1001")
    send(svc, name, channel="channel_2002")
    assert len(svc.events) == 1


def test_two_real_events_with_the_same_content_both_count(svc, monkeypatch):  # noqa: F811
    send(svc, "gifted_subs", correlation_id="one")
    send(svc, "gifted_subs", correlation_id="two")
    send(svc, "host")
    send(svc, "host")  # same channel: it really happened twice
    assert len(svc.events) == 4
    later = ks.time.time() + 11
    monkeypatch.setattr(ks, "time", SimpleNamespace(time=lambda: later))
    send(svc, "host", channel="chatroom_1001")
    assert len(svc.events) == 5


def test_broken_numbers_dont_lose_the_event(svc):  # noqa: F811
    send(svc, "host", number_viewers="many")
    send(svc, "gifted_subs", gifted_total="lots")
    send(svc, "kicks_gifted", gift={"amount": None, "name": None})
    assert [c.get("viewers", c.get("count", c.get("amount"))) for c in connectors(svc)] == [0, 3, 0]


def test_the_realtime_key_comes_from_kicks_answer(svc):  # noqa: F811
    svc.http.routes = [("POST", "realtime/connection", Resp(200, payloads("kick")["realtime_connection"]))]
    assert svc.pusher_key() == ("0123456789abcdef0123", "us3")


@pytest.mark.parametrize("answer", [
    payloads("kick")["realtime_connection_centrifugo"], {}, {"data": None}, {"data": {"connections": None}},
    {"data": {"connections": ["x", {"provider": "pusher"}, {"provider": "pusher", "credentials": {}}]}}, [], "text"])
def test_an_answer_without_a_pusher_key_uses_the_last_known_one(svc, answer):  # noqa: F811
    svc.http.routes = [("POST", "realtime/connection", Resp(200, answer))]
    assert svc.pusher_key() == ks.FALLBACK_PUSHER


@pytest.fixture
def sessions(monkeypatch):
    calls = []
    monkeypatch.setattr(stream_sessions, "get_stream_sessions", lambda: SimpleNamespace(
        platform_live=lambda *a: calls.append(("live", *a)), platform_offline=lambda *a: calls.append(("offline", *a))))
    return calls


def lookup(svc, **answer):  # noqa: F811
    svc.settings.channel_slug = "mika"
    svc.http.routes = [("GET", "/api/v2/channels/mika", Resp(200, {"id": 9, "chatroom": {"id": 1}, **answer}))]
    assert svc.resolve_channel()


def test_a_stream_that_ended_while_disconnected_is_ended_on_reconnect(svc, sessions):  # noqa: F811
    lookup(svc, livestream={"is_live": True})
    assert svc.live and svc.events == []
    lookup(svc)  # Kick's answer says nothing about the stream: nothing changes
    assert svc.live and svc.events == []
    lookup(svc, livestream=None)
    assert not svc.live and [ev.kind for ev in svc.events] == ["stream_offline"]
    lookup(svc, livestream=None)
    assert len(svc.events) == 1  # said once


LIVE = {"id": 11, "is_live": True, "session_title": "Spores", "start_time": "2026-12-28 18:00:00"}


def kinds(svc):  # noqa: F811
    return [ev.kind for ev in svc.events]


def started(svc, stream_id=11):  # noqa: F811
    svc.on_frame(json.dumps({"event": "App\\Events\\StreamerIsLive", "channel": "channel.9",
                             "data": json.dumps({"livestream": {"id": stream_id, "session_title": "Spores"}})}))


def test_a_stream_that_started_while_disconnected_is_told_on_reconnect(svc, sessions):  # noqa: F811
    lookup(svc, livestream=None)
    lookup(svc, livestream=LIVE)
    assert kinds(svc) == ["stream_online"] and connectors(svc)[0]["title"] == "Spores"
    assert sessions[-1][:2] == ("live", "kick") and sessions[-1][2] > 0  # with the real start time
    lookup(svc, livestream=LIVE)
    started(svc)
    assert kinds(svc) == ["stream_online"]  # said once, whoever says it again


def test_a_start_the_websocket_told_is_not_told_again(svc, sessions):  # noqa: F811
    lookup(svc, livestream=None)
    started(svc)
    started(svc)
    lookup(svc, livestream=LIVE)
    lookup(svc, livestream=LIVE)
    assert kinds(svc) == ["stream_online"]
    lookup(svc, livestream=dict(LIVE, id=12))  # it ended and another one started meanwhile
    assert kinds(svc) == ["stream_online"] * 2


def test_a_stream_found_at_the_first_look_can_still_be_announced_once(svc, sessions):  # noqa: F811
    lookup(svc, livestream=LIVE)
    assert svc.live and svc.events == []
    started(svc)  # Mycelian connected in the seconds before Kick told
    started(svc)
    assert kinds(svc) == ["stream_online"]


def test_another_channel_starts_without_the_old_ones_stream(svc, sessions):  # noqa: F811
    lookup(svc, livestream=LIVE)
    other = ks.settings_from_dict({**vars(svc.settings), "channel_slug": "robin"})
    svc.save_settings(other, restart=False)
    assert not svc.live
    svc.http.routes = [("GET", "/channels/robin", Resp(200, {"id": 8, "chatroom": {"id": 2}, "livestream": dict(LIVE, id=99)}))]
    assert svc.resolve_channel() and svc.live and svc.events == []  # it was live already: no news
    svc.http.routes[0][2]._body["livestream"] = None
    svc.resolve_channel()
    assert kinds(svc) == ["stream_offline"]


def test_a_stream_that_ended_while_mycelian_was_closed_ends_its_report_quietly(svc, sessions):  # noqa: F811
    lookup(svc, livestream=None)
    assert sessions == [("offline", "kick")] and svc.events == []
