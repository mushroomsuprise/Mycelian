# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""modules/youtube.py: which live chat items play and which are history, and what each kind becomes.

Chat pages arrive as YouTube answers them, through the real polling loop."""

# Fixtures come from the shared files, so each test that takes one "redefines" an import.
# ruff: noqa: F811

from __future__ import annotations

import sys
from datetime import datetime, timezone
from email.utils import formatdate
from pathlib import Path
from types import SimpleNamespace

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import pytest

from modules import chat_moderation, discord_service, stream_sessions, youtube as yt
from _youtube_fakes import Resp, _no_browser, client, clock, creds, state  # noqa: F401
from test_events__contracts import _yt, youtube  # noqa: F401
from test_events__receivers import app, capture, engine  # noqa: F401

OPENED = datetime(2027, 1, 2, 10, 0, 0, tzinfo=timezone.utc).timestamp()  # when Mycelian starts


def at(seconds):
    """A time as YouTube writes it, *seconds* after Mycelian started."""
    return datetime.fromtimestamp(OPENED + seconds, timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def text(msg_id, seconds, words="hi"):
    return _yt("textMessageEvent", {"publishedAt": at(seconds), "textMessageDetails": {"messageText": words}},
               item_id=msg_id)


def live(started=None, chat="CH", title="Frog hour"):
    snippet = {"liveChatId": chat, "title": title}
    if started is not None:
        snippet["actualStartTime"] = at(started)
    return {"items": [{"id": "V1", "snippet": snippet}]}


def page(*items, token="T"):
    return {"items": list(items), "nextPageToken": token, "pollingIntervalMillis": 5000}


NONE = {"items": []}
ENDED = Resp(403, {"error": {"errors": [{"reason": "liveChatEnded"}]}})
CHAT_OFF = Resp(403, {"error": {"errors": [{"reason": "liveChatDisabled"}]}})
UNKNOWN_CHAT = Resp(404, {}, text="x")
OLD_PAGE = Resp(400, {}, text="x")


@pytest.fixture
def stream(client, clock, monkeypatch):
    """``run(*answers)``: the real loop on YouTube's answers. Each one is an answer, or a function
    that changes something first and returns one. Returns the ids of the items that were played."""
    from modules import events

    played, asked, told = [], [], []
    monkeypatch.setattr(events, "publish", lambda ev: played.append(ev))
    monkeypatch.setattr(discord_service, "notify_platform_live", lambda p, **k: told.append((p, k)))
    monkeypatch.setattr(discord_service, "notify_platform_offline", lambda p: None)
    monkeypatch.setattr(stream_sessions, "get_stream_sessions", lambda: SimpleNamespace(platform_live=lambda *a, **k: None))
    monkeypatch.setattr(client, "_sample_statistics", lambda: None)
    monkeypatch.setattr(client, "ensure_valid_access_token", lambda: True)
    client.youtube_data.refresh_token = "RT"
    client.youtube_data.oauth_client_id = client.youtube_data.oauth_client_secret = "x"
    client.youtube_data.live_chat_status = "Offline"
    clock.now = OPENED

    def run(*answers, pc_is_off_by=0.0, date=True):
        left = list(answers)
        clock.now = OPENED + pc_is_off_by

        def get(url, **kw):
            asked.append((url.rsplit("/v3/", 1)[1], kw["params"]))
            answer = left.pop(0)
            if callable(answer):
                answer = answer()
            response = answer if isinstance(answer, Resp) else Resp(200, answer)
            response.headers = {"Date": formatdate(clock.now - pc_is_off_by, usegmt=True)} if date else {}
            return response

        def sleep(seconds):
            clock.now += seconds
            if not left:
                client._live_running = False

        monkeypatch.setattr(yt.requests, "get", get)
        monkeypatch.setattr(client, "_live_sleep", sleep)
        client.start_live_chat_monitoring()
        return [ev.source_id for ev in played if ev.platform == "youtube" and ev.source_id]

    run.played, run.asked, run.told = played, asked, told
    return run


# --------------------------------------------------------------------------- what is history


@pytest.mark.parametrize("pc_is_off_by", [0, -600, 600])
def test_opening_mycelian_in_mid_stream_replays_nothing(stream, pc_is_off_by):
    first = page(text("hour-ago", -3600), text("just-before", -1), text("just-after", 2))
    assert stream(live(started=-7200), first, page(text("next", 8)), pc_is_off_by=pc_is_off_by) == ["just-after", "next"]


def test_a_stream_that_starts_while_mycelian_runs_loses_nothing(stream):
    # It starts 20 seconds after one look for it and is found with the next, a minute later.
    first = page(text("waiting-room", 15), text("first-second", 20), text("before-discovery", 45))
    assert stream(NONE, live(started=20), first) == ["first-second", "before-discovery"]


def test_waiting_room_messages_dont_play_on_later_pages_either(stream):
    assert stream(NONE, live(started=20), page(text("a", 30)), page(text("late-arrival", 10), text("b", 70))) == ["a", "b"]


def test_a_start_time_that_was_missing_is_filled_in_later(client, monkeypatch):
    answers = {"videos": {"items": [{"liveStreamingDetails": {"actualStartTime": at(20)}}]}, "channels": {}}
    monkeypatch.setattr(client, "_oauth_get", lambda path, params: answers[path])
    client._live_chat_id, client._live_video_id = "CH", "V1"
    client._sample_statistics()
    assert client._live_started_at == OPENED + 20


@pytest.mark.parametrize("started", [None, "soon"])
def test_without_a_start_time_only_messages_since_mycelian_listens_count(stream, started):
    found = live()
    if started:
        found["items"][0]["snippet"]["actualStartTime"] = started
    assert stream(found, page(text("old", -5), text("new", 5))) == ["new"]


def test_without_a_date_header_this_pcs_clock_counts(stream):
    assert stream(live(started=-60), page(text("old", -5), text("new", 5)), date=False) == ["new"]


def test_items_without_a_time_are_history_on_the_first_page_only(stream):
    def undated(msg_id):
        item = text(msg_id, 0)
        del item["snippet"]["publishedAt"]
        return item

    assert stream(live(started=-60), page(undated("a")), page(undated("a"), undated("b"))) == ["b"]


@pytest.mark.parametrize("trouble", [
    [UNKNOWN_CHAT, live(started=-60)], [CHAT_OFF, live(started=-60)], [OLD_PAGE], [Resp(500, {}, text="x")],
    [UNKNOWN_CHAT, UNKNOWN_CHAT, live(started=-60)]])
def test_messages_sent_while_the_chat_was_out_of_reach_play_once(stream, trouble):
    after = page(text("old", -30), text("seen", 3), text("meanwhile", 12))
    assert stream(live(started=-60), page(text("old", -30), text("seen", 3)), *trouble, after, after) == [
        "seen", "meanwhile"]


def test_reading_goes_on_at_the_same_page_when_chat_comes_back(stream):
    stream(live(started=-60), page(token="P1"), CHAT_OFF, live(started=-60), page(), UNKNOWN_CHAT,
           live(started=-60), page())
    tokens = [params.get("pageToken") for path, params in stream.asked if path == "liveChat/messages"]
    assert tokens == [None, "P1", "P1", "T", None]  # a token YouTube may not know isn't asked for again


def test_another_stream_starts_with_its_own_first_page(stream):
    assert stream(live(started=-60), page(text("a", 5)), ENDED, live(started=66, chat="CH2"),
                  page(text("waiting", 60), text("b", 67))) == ["a", "b"]


def test_what_was_said_while_live_chat_was_turned_off_isnt_played(stream, client):
    def turn(on, answer):
        def change():
            client.youtube_data.live_chat_enabled = on
            return answer
        return change

    real_should_run = client.should_run_live_chat
    looks = []

    def should_run():
        looks.append(1)
        if not client.youtube_data.live_chat_enabled and len(looks) > 4:
            client.youtube_data.live_chat_enabled = True
        return real_should_run()

    client.should_run_live_chat = should_run
    # Off after the first page (at 0 s); the loop looks again after a minute.
    played = stream(live(started=-60), turn(False, page(text("a", 3))), page(text("off", 30), text("on", 200)))
    assert played == ["a", "on"]


# --------------------------------------------------------------------------- odd items


def test_an_odd_item_doesnt_cost_the_rest_of_the_page(stream):
    odd = [None, "x", {"id": "s", "snippet": "text"}, {"id": "n", "snippet": None}, {"snippet": {}},
           _yt("giftEvent", {"publishedAt": at(3), "giftDetails": ["x"]}, item_id="g"),
           _yt("superChatEvent", {"publishedAt": at(3), "superChatDetails": "x"}, item_id="sc")]
    assert stream(live(started=-60), page(text("a", 2), *odd, text("b", 4))) == ["a", "b"]


# --------------------------------------------------------------------------- moderation


def _moderated(stream):
    return [ev.payloads["socket"][0][1] for ev in stream.played if "socket" in ev.payloads]


def test_a_deleted_message_leaves_the_overlays_once(stream):
    gone = {"id": "m1", "snippet": {"type": "tombstone", "authorChannelId": "UCbad", "publishedAt": at(3)}}
    also = _yt("messageDeletedEvent", {"publishedAt": at(9), "messageDeletedDetails": {"deletedMessageId": "m1"}},
               {"displayName": "Mod", "channelId": "UCmod"}, item_id="d1")
    old = {"id": "m0", "snippet": {"type": "tombstone", "publishedAt": at(-50)}}
    assert stream(live(started=-60), page(text("m1", 3)), page(old, gone), page(gone)) == ["m1", "deleted:m1"]
    (told,) = _moderated(stream)
    assert told["platform"] == "youtube" and told["action"] == "delete"
    assert told["actions"] == {"delete": {"user_id": "UCbad", "user_name": "", "message_id": "m1"}}

    stream.played.clear()
    stream(page(also))
    (told,) = _moderated(stream)
    assert told["message_id"] == "m1" and told["moderator_name"] == "Mod"
    assert stream.played[0].source_id == "deleted:m1"  # the event bus drops the second of both


@pytest.mark.parametrize("ban, actions", [
    ({"banType": "permanent"}, {"ban": {"permanent": True}}),
    ({"banType": "temporary", "banDurationSeconds": "300"}, {"timeout": {"duration": 300}})])
def test_a_ban_names_the_viewer_and_the_moderator(stream, ban, actions):
    item = _yt("userBannedEvent", {"publishedAt": at(4), "userBannedDetails": {
        "bannedUserDetails": {"channelId": "UCbad", "displayName": "Bad"}, **ban}},
        {"displayName": "Mod", "channelId": "UCmod"}, item_id="u1")
    assert stream(live(started=-60), page(item)) == ["u1"]
    (told,) = _moderated(stream)
    (action, details), = actions.items()
    assert told["actions"] == {action: {"user_id": "UCbad", "user_name": "Bad", "reason": None, **details}}
    assert (told["user_id"], told["moderator_id"], told["moderator_name"]) == ("UCbad", "UCmod", "Mod")


@pytest.mark.parametrize("action, ids, method, path, sent", [
    ("delete", {"message_id": "m1"}, "delete", "messages", {"params": {"id": "m1"}}),
    ("timeout", {"user_id": "UCbad", "seconds": 60}, "post", "bans", {"params": {"part": "snippet"}, "json": {"snippet": {
        "liveChatId": "CH", "type": "temporary", "banDurationSeconds": 60, "bannedUserDetails": {"channelId": "UCbad"}}}}),
    ("ban", {"user_id": "UCbad"}, "post", "bans", {"params": {"part": "snippet"}, "json": {"snippet": {
        "liveChatId": "CH", "type": "permanent", "bannedUserDetails": {"channelId": "UCbad"}}}}),
])
def test_moderating_on_youtube_itself(client, monkeypatch, action, ids, method, path, sent):
    calls, answer = [], [Resp(204)]

    def call(url, **kw):
        kw.pop("headers"), kw.pop("timeout")
        calls.append((url, kw))
        if isinstance(answer[0], Exception):
            raise answer[0]
        return answer[0]

    monkeypatch.setattr(yt.requests, method, call)
    monkeypatch.setattr(yt, "youtube_client", client)
    monkeypatch.setattr(client, "ensure_valid_access_token", lambda: True)
    client._live_chat_id = "CH"
    assert yt.moderate_chat(action, **ids) is True
    assert calls == [(f"{yt.YOUTUBE_API_BASE}/liveChat/{path}", sent)]
    for answer[0] in (Resp(403, {}, text="not allowed"), RuntimeError("offline")):
        assert yt.moderate_chat(action, **ids) is False
    assert yt.moderate_chat(action) is False and yt.moderate_chat("warn", **ids) is False
    monkeypatch.setattr(client, "ensure_valid_access_token", lambda: False)
    assert yt.moderate_chat(action, **ids) is False
    monkeypatch.setattr(yt, "youtube_client", None)
    assert yt.moderate_chat(action, **ids) is False


def test_a_message_the_chat_filters_catch_starts_nothing(app, youtube, monkeypatch):
    settings = chat_moderation.ModerationSettings(enabled=True)
    settings.words.enabled, settings.words.words = True, "badword"
    monkeypatch.setattr(app.moderation, "settings", settings)
    monkeypatch.setattr(app.moderation, "load", lambda: None)
    app.connect("youtube_chat_message")
    youtube.youtube_data.chat_commands_enabled = True
    youtube._route_live_chat_message(text("m1", 1, "!so badword"))
    assert app.page.got("new-message") == []
    assert [r for r in app.counted() if r[1] == "chat_message"] == []
    assert app.ran("youtube_chat_message")[0]["blocked"] is True
    youtube._route_live_chat_message(_yt("textMessageEvent", {"displayMessage": "badword"}, {"isChatModerator": True},
                                         item_id="m2"))
    assert [m["id"] for m in app.page.got("new-message")] == ["m2"]


# --------------------------------------------------------------------------- Jewels


def gift(msg_id, seconds, combo=None, jewels=100):
    details = {"giftName": "Rose", "jewelsAmount": jewels, "giftUrl": "https://yt3.example/rose.png", "altText": "A rose"}
    if combo:
        details["comboCount"] = combo
    return _yt("giftEvent", {"publishedAt": at(seconds), "giftDetails": details}, item_id=msg_id)


def _jewels(stream):
    return [(ev.source_id, ev.amount, ev.payloads["connector"]["events"][0]["combo_count"])
            for ev in stream.played if ev.kind == "jewels"]


def test_a_combo_counts_only_what_was_added(stream):
    stream(live(started=-60), page(gift("g", 3, 1)), page(gift("g", 3, 1)), page(gift("g", 3, 4)), page(gift("g", 3, 2)),
           page(gift("single", 20, jewels=500)))
    assert _jewels(stream) == [("g:1", 100, 1), ("g:4", 300, 4), ("single:1", 500, 1)]
    stats = [ev.payloads["stats"][0] for ev in stream.played if ev.kind == "jewels"]
    assert [(call[1], call[2]["amount"]) for call in stats] == [(["jewels"], 100), (["jewels"], 300), (["jewels"], 500)]


def test_a_combo_with_a_running_total_isnt_multiplied(stream):
    stream(live(started=-60), page(gift("g", 3, 1, 100)), page(gift("g", 3, 3, 300)))
    assert _jewels(stream) == [("g:1", 100, 1), ("g:3", 200, 3)]


def test_of_a_combo_that_began_before_mycelian_opened_only_the_rest_counts(stream):
    stream(live(started=-60), page(gift("g", -5, 2)), page(gift("g", -5, 2)), page(gift("g", -5, 3)))
    assert _jewels(stream) == [("g:3", 100, 3)]


def test_a_jewels_gift_reaches_every_part_of_the_app(app, youtube):
    from modules.uiwindows.activity_feed_model import feed_row_model

    app.connect("youtube_gift")
    youtube._route_live_chat_message(gift("g", 3, 2, 50))
    (alert,), (row,), (instant,), (run,) = app.queued(), app.feed(), app.page.got("instant_alert"), app.ran("youtube_gift")
    assert (alert.alert_type, alert.amt_cheered, alert.username) == ("bit", 100, "Viewer")
    assert instant["images"]["gift"] == "https://yt3.example/rose.png" and instant["gift_name"] == "Rose"
    assert (run["gift_name"], run["amount"], run["combo_count"], run["user_id"]) == ("Rose", 100, 2, "UCv")
    assert ("Viewer", "jewels", 100) in [tuple(r) for r in app.counted()]
    shown = feed_row_model(row)
    assert shown["kind"] == "jewels" and shown["amount"] == "100 Jewels"


def test_a_stored_jewels_alert_is_still_known_as_one(app, youtube, monkeypatch):
    from modules import alertutils
    from modules.uiwindows.activity_feed_model import feed_row_model

    stored = []
    monkeypatch.setattr(alertutils.alert_state_manager, "store_completed_alert", lambda aid, data: stored.append(data))
    youtube._route_live_chat_message(gift("g", 3, 2, 50))
    row = feed_row_model(stored[0])
    assert (row["kind"], row["amount"]) == ("jewels", "100 Jewels") and "Rose" in row["what"]


def test_jewels_with_alerts_off_still_count(youtube, app):
    youtube.youtube_data.alerts_enabled = False
    youtube._route_live_chat_message(gift("g", 3))
    assert app.queued() == app.feed() == [] and ("Viewer", "jewels", 100) in [tuple(r) for r in app.counted()]


# --------------------------------------------------------------------------- members and Super Chats


def test_an_upgrade_is_no_new_member(app, youtube):
    app.connect("youtube_member")
    youtube._route_live_chat_message(_yt("newSponsorEvent", {"newSponsorDetails": {
        "memberLevelName": "Platinum", "isUpgrade": True}}, item_id="u"))
    youtube._route_live_chat_message(_yt("newSponsorEvent", {"newSponsorDetails": {"memberLevelName": "Gold"}},
                                         {"displayName": "Newbie"}, item_id="n"))
    assert {r["message"] for r in app.feed()} == {"Viewer upgraded their membership to Platinum!",
                                                  "Newbie became a channel member (Gold)!"}
    assert [e["is_upgrade"] for e in app.ran("youtube_member")] == [True, False]
    assert [tuple(r)[:2] for r in app.counted() if r[1] == "sub"] == [("Newbie", "sub")]


def test_who_got_a_gifted_membership_is_only_counted(app, youtube):
    youtube._route_live_chat_message(_yt("giftMembershipReceivedEvent", {"giftMembershipReceivedDetails": {
        "memberLevelName": "Gold", "gifterChannelId": "UCg"}}, {"displayName": "Lucky"}, item_id="r"))
    assert [tuple(r)[:2] for r in app.counted()] == [("Lucky", "giftsub_received")]
    assert app.queued() == app.feed() == []


@pytest.mark.parametrize("item, event", [
    (_yt("superChatEvent", {"displayMessage": "$5.00 from Viewer", "superChatDetails": {
        "amountMicros": "5000000", "currency": "USD", "amountDisplayString": "$5.00"}}), "youtube_superchat"),
    (_yt("superStickerEvent", {"displayMessage": "$5.00 from Viewer", "superStickerDetails": {
        "amountMicros": "5000000", "currency": "USD"}}), "youtube_supersticker"),
    (_yt("memberMilestoneChatEvent", {"displayMessage": "Viewer has been a member for 6 months",
                                      "memberMilestoneChatDetails": {"memberMonth": 6}}), "youtube_member_milestone")])
def test_youtubes_own_line_isnt_the_viewers_message(app, youtube, item, event):
    app.connect(event)
    youtube._route_live_chat_message(item)
    (alert,) = app.queued()
    assert (alert.message or "") == "" and app.ran(event)[0]["message"] == ""


# --------------------------------------------------------------------------- going live


def test_the_title_and_link_of_the_stream_go_along(stream, client, monkeypatch):
    said = []
    monkeypatch.setattr(client, "_emit_stream_state", lambda kind, **fields: said.append((kind, fields)))
    stream(live(started=-5, title="Frog hour"), page(), page())
    about = {"title": "Frog hour", "url": "https://www.youtube.com/watch?v=V1"}
    assert stream.told == [("youtube", about)]
    assert said == [("youtube_stream_online", about)]


# --------------------------------------------------------------------------- long replies


@pytest.fixture
def sender(client, clock, monkeypatch):
    sent, refuse = [], []

    def post(url, **kw):
        words = kw["json"]["snippet"]["textMessageDetails"]["messageText"]
        if len(sent) in refuse:
            return Resp(403, {}, text="no")
        sent.append(words)
        return Resp(200, {"id": f"own-{len(sent)}"})

    monkeypatch.setattr(yt.requests, "post", post)
    monkeypatch.setattr(yt, "_own_messages", yt._OwnMessages())
    monkeypatch.setattr(client, "ensure_valid_access_token", lambda: True)
    client._live_chat_id = "CH"
    return SimpleNamespace(client=client, sent=sent, refuse=refuse)


def test_a_long_reply_goes_out_in_parts_that_are_all_known_as_our_own(sender):
    words = " ".join(f"word{n}" for n in range(70))
    assert sender.client.send_live_chat_message(words) is True
    assert len(sender.sent) == 3 and all(len(part) <= 200 for part in sender.sent) and " ".join(sender.sent) == words
    for part in sender.sent:
        assert sender.client._is_own_message("other-id", "UCme", True, part)
        assert not sender.client._is_own_message("other-id", "UCme", True, part)


def test_a_part_that_fails_is_reported_and_ends_the_reply(sender):
    sender.refuse.append(1)
    assert sender.client.send_live_chat_message("word " * 100) is False
    assert len(sender.sent) == 1
    assert len(yt._own_messages._texts) == 1  # only the part that went out comes back
