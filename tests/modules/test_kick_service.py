# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Kick: realtime frame parsing, routing to Mycelian, channel lookup, OAuth (PKCE), sending chat."""

from __future__ import annotations

import base64
import hashlib
import json
import threading
import time
from types import SimpleNamespace
from urllib.parse import parse_qs, urlparse

import pytest

from modules import database_manager
from modules import kick_service as ks
from modules import live_platforms as lp
from modules import reconnect


class Resp:
    def __init__(self, status=200, body=None):
        self.status_code = status
        self._body = body if body is not None else {}
        self.content = b"x"
        self.text = json.dumps(self._body)

    def json(self):
        return self._body


class Http:
    def __init__(self):
        self.calls, self.routes = [], []

    def _answer(self, method, url, **kw):
        self.calls.append((method, url, kw))
        for m, part, resp in self.routes:
            if m == method and part in url:
                return resp(kw) if callable(resp) else resp
        return Resp(404)

    def get(self, url, **kw):
        return self._answer("GET", url, **kw)

    def post(self, url, **kw):
        return self._answer("POST", url, **kw)


@pytest.fixture
def svc(monkeypatch):
    store = {}
    monkeypatch.setattr(database_manager, "set_data", lambda path, data: store.update({path: data}) or True)
    monkeypatch.setattr(database_manager, "get_data_checked", lambda path: (store.get(path), True))
    s = ks.KickService()
    s.http = Http()
    s.store = store
    s.events = []  # every Event published to the bus
    monkeypatch.setattr(ks, "publish_event", s.events.append)
    from modules import alertutils

    for name in ("fetch_follow_alert", "fetch_sub_alert", "fetch_resub_alert", "fetch_giftsub_alert",
                 "fetch_bits_alert", "fetch_raid_alert"):
        monkeypatch.setattr(alertutils, name, lambda *a: alertutils.AlertObj())
    s.load()
    return s


def connectors(svc):
    return [c for ev in svc.events for c in (ev.payloads.get("connector") or {}).get("events", [])]


def alerts(svc):
    return [ev.payloads["alert"] for ev in svc.events if "alert" in ev.payloads]


def frame(event, data, channel="chatrooms.1.v2"):
    return json.dumps({"event": event, "channel": channel, "data": json.dumps(data)})


CHAT = {"id": "m1", "content": "!hello world", "type": "message",
        "sender": {"id": 7, "username": "Mika", "slug": "mika",
                   "identity": {"color": "#ff0000", "badges": [{"type": "subscriber", "text": "Sub", "count": 6},
                                                               {"type": "moderator", "text": "Mod"}]}}}


def test_badges_and_parse_events():
    assert ks.badges_text(CHAT["sender"]["identity"]) == ("subscriber/6,moderator/1", 6)
    kind, info = ks.parse_event("App\\Events\\ChatMessageEvent", json.dumps(CHAT))
    assert kind == "chat" and info["username"] == "Mika" and info["badges"] == "subscriber/6,moderator/1"
    assert ks.parse_event("App\\Events\\SubscriptionEvent", '{"username":"a","months":3}') == ("sub", {"username": "a", "months": 3})
    assert ks.parse_event("App\\Events\\SubscriptionEvent", '{"username":"a"}')[1]["months"] == 1
    assert ks.parse_event("App\\Events\\GiftedSubscriptionsEvent",
                          '{"gifter_username":"g","gifted_usernames":["x","y"]}')[1]["count"] == 2
    assert ks.parse_event("App\\Events\\StreamHostEvent", '{"host_username":"h","number_viewers":12}')[1]["viewers"] == 12
    assert ks.parse_event("App\\Events\\FollowersUpdated", '{"username":"f","followed":false}') is None
    assert ks.parse_event("App\\Events\\FollowersUpdated", '{"username":"f","followed":true}')[0] == "follow"
    assert ks.parse_event("App\\Events\\StreamerIsLive", '{"livestream":{"session_title":"T"}}') == ("online", {"title": "T"})
    assert ks.parse_event("App\\Events\\Nope", "{}") is None
    assert ks.parse_event("App\\Events\\ChatMessageEvent", "not json")[1]["message"] == ""


def test_frames_subscribe_pong_and_route(svc):
    sent = []
    ws = SimpleNamespace(send=lambda p: sent.append(json.loads(p)))
    svc.settings.chatroom_id, svc.settings.channel_id, svc.settings.channel_slug = "1", "9", "mika"
    svc.on_frame(json.dumps({"event": "pusher:connection_established", "data": "{}"}), ws)
    assert [m["data"]["channel"] for m in sent] == ["chatrooms.1.v2", "chatroom_1", "channel.9", "channel_9"]
    assert svc.status == "connected"
    svc.on_frame(json.dumps({"event": "pusher:ping"}), ws)
    assert sent[-1] == {"event": "pusher:pong", "data": {}}
    svc.on_frame(frame("App\\Events\\ChatMessageEvent", CHAT), ws)
    svc.on_frame(frame("App\\Events\\ChatMessageEvent", CHAT), ws)  # same id again: once
    svc.on_frame(frame("App\\Events\\ChatMessageEvent", dict(CHAT, id="m2"), channel="chatroom_1"), ws)  # duplicate feed
    (ev,) = svc.events
    assert ev.platform == "kick" and ev.kind == "chat" and ev.source_id == "m1" and ev.dedup_key == "kick:m1"
    show = ev.payloads["overlay_chat"]
    assert show["msg"]["platform"] == "kick" and show["flag"] == "EnableKickChat"
    assert ev.payloads["gate"] == {"msg": show["msg"], "mode": "check"}
    assert ev.payloads["chat_command"] == {"msg": show["msg"], "origin": "kick", "lane": "kick"}
    (conn,) = connectors(svc)
    assert conn["event_type"] == "kick_chat_message" and conn["command"] == "hello"
    assert ev.payloads["connector"]["fire_when_blocked"] is True
    assert "chatbot_events" not in ev.payloads  # off until turned on in the Kick tab
    svc.on_frame(json.dumps({"event": "pusher:error", "data": json.dumps({"message": "bad key"})}), ws)
    assert svc.status == "error" and svc.detail == "bad key"


def test_events_become_alerts_and_connectors(svc):
    svc.handle("sub", {"username": "a", "months": 1})
    svc.handle("sub", {"username": "b", "months": 4})
    svc.handle("gift", {"username": "g", "count": 3, "gifted": ["x", "y", "z"]})
    svc.handle("host", {"username": "h", "viewers": 20, "message": "hi"})
    svc.handle("follow", {"username": "f"})
    svc.handle("kicks", {"username": "k", "amount": 50, "gift_name": "Hype"})
    got = [(a["obj"].alert_type, a["obj"].username) for a in alerts(svc)]
    assert got == [("sub", "a"), ("resub", "b"), ("giftsub", "g"), ("raid", "h"), ("follow", "f"), ("bit", "k")]
    gift = alerts(svc)[2]
    assert gift["obj"].amount == 3 and "gifted 3 subs on Kick" in gift["feed"]["message"]
    triggers = [c["event_type"] for c in connectors(svc)]
    assert triggers == ["kick_subscription", "kick_subscription", "kick_gift_subscription", "kick_host",
                        "kick_follow", "kick_kicks_gifted"]
    assert [ev.payloads["stats"][0][1] if "stats" in ev.payloads else None for ev in svc.events] == [
        ["sub"], ["resub"], ["giftsub"], ["raid"], ["follow"], ["kicks"]]
    svc.settings.alerts_enabled = False
    svc.handle("follow", {"username": "f2"})
    last = alerts(svc)[-1]
    assert last["obj"] is None and last["instant"] is None and last["feed"]["username"] == "f2"
    assert last["feed"]["alert_id"] is None  # nothing is stored, so there is nothing to replay
    svc.handle("online", {"title": "T"})
    assert svc.live and connectors(svc)[-1]["event_type"] == "kick_stream_online"
    assert svc.events[-1].kind == "stream_online"


def test_chatbot_toggles(svc):
    from modules.chatbot_core import EventType

    svc.settings.chatbot_events_enabled = True
    svc.settings.chat_commands_enabled = False
    svc.handle("chat", {"id": "c1", "username": "Mika", "user_id": "7", "message": "hi"})
    svc.handle("gift", {"username": "g", "count": 2, "gifted": ["x", "y"]})
    svc.handle("online", {})
    chat, gift, online = svc.events
    assert "chat_command" not in chat.payloads
    assert chat.payloads["chatbot_events"]["events"][0][0] is EventType.KICK_CHAT_MESSAGE
    (etype, data), = gift.payloads["chatbot_events"]["events"]
    assert etype is EventType.KICK_GIFT_SUBSCRIPTION and data["count"] == 2 and data["recipients"] == "x, y"
    assert "chatbot_events" not in online.payloads


def test_channel_lookup_and_realtime_key(svc):
    svc.settings.channel_slug = "Mika"
    svc.http.routes.append(("GET", "/api/v2/channels/mika", Resp(200, {"id": 9, "user_id": 77, "chatroom": {"id": 1}})))
    assert svc.resolve_channel()
    assert (svc.settings.chatroom_id, svc.settings.channel_id, svc.settings.broadcaster_user_id) == ("1", "9", "77")
    assert svc.store[ks.DB_PATH]["chatroom_id"] == "1"
    svc.http.routes = [("GET", "/api/v2/channels/", Resp(403))]
    svc.settings.chatroom_id = ""
    assert not svc.resolve_channel() and "chatroom ID" in svc.detail
    assert svc.pusher_key() == ks.FALLBACK_PUSHER
    # The real answer is in test_kick_service__wire.py; this is the short shape Mycelian also accepts.
    svc.http.routes.append(("POST", "realtime/connection", Resp(200, {"app_key": "newkey", "cluster": "eu"})))
    assert svc.pusher_key() == ("newkey", "eu")


def test_pkce_and_authorize_url(svc):
    verifier, challenge = ks.pkce_pair()
    expected = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    assert challenge == expected and 43 <= len(verifier) <= 128
    svc.settings.client_id = "cid"
    q = parse_qs(urlparse(svc.authorize_url(challenge, "st")).query)
    assert q["code_challenge_method"] == ["S256"] and q["redirect_uri"] == [ks.REDIRECT_URI]
    assert q["scope"] == [ks.SCOPES] and q["state"] == ["st"] and q["client_id"] == ["cid"]


def test_connect_flow(svc, monkeypatch):
    assert svc.connect()[0] is False  # no app keys yet
    svc.settings.client_id, svc.settings.client_secret = "cid", "sec"

    class FakeServer:
        def __init__(self, port, title):
            pass

        def start(self):
            return True

        def wait(self, timeout):
            return {"code": "c1", "state": FakeServer.state}

        def stop(self):
            pass

    monkeypatch.setattr(lp, "OAuthCallbackServer", FakeServer)

    def browser(url):
        FakeServer.state = parse_qs(urlparse(url).query)["state"][0]

    token_bodies = []
    svc.http.routes += [
        ("POST", "oauth/token", lambda kw: token_bodies.append(kw["data"]) or Resp(200, {"access_token": "at", "refresh_token": "rt", "expires_in": 3600})),
        ("GET", "/public/v1/users", Resp(200, {"data": [{"user_id": 77, "name": "Mika"}]})),
        ("GET", "/public/v1/channels", Resp(200, {"data": [{"broadcaster_user_id": 77, "slug": "mika"}]})),
    ]
    ok, message = svc.connect(open_browser=browser)
    assert ok and message == "Signed in to Kick as Mika"
    assert token_bodies[0]["grant_type"] == "authorization_code" and token_bodies[0]["code_verifier"]
    assert svc.settings.access_token == "at" and svc.settings.broadcaster_user_id == "77"
    assert svc.settings.channel_slug == "mika"


def test_send_chat_prefers_the_bot_and_refreshes(svc):
    s = svc.settings
    s.broadcaster_user_id, s.access_token, s.token_expires_at = "77", "main", 9e12
    s.bot_access_token, s.bot_refresh_token, s.bot_token_expires_at, s.send_as_bot = "old", "brt", 0, True
    s.client_id = s.client_secret = "x"
    posts = []
    svc.http.routes += [
        ("POST", "oauth/token", Resp(200, {"access_token": "botnew", "expires_in": 60})),
        ("POST", "/public/v1/chat", lambda kw: posts.append(kw) or Resp(200, {})),
    ]
    assert svc.send_chat("hi " * 300)
    assert posts[0]["headers"]["Authorization"] == "Bearer botnew"
    assert posts[0]["json"]["broadcaster_user_id"] == 77 and len(posts[0]["json"]["content"]) == 500
    assert " ".join(p["json"]["content"] for p in posts) == ("hi " * 300).strip()
    svc.http.routes = [("POST", "/public/v1/chat", lambda kw: posts.append(kw) or Resp(401 if "botnew" in kw["headers"]["Authorization"] else 200, {}))]
    assert svc.send_chat("again")  # the bot failed; the channel account posted
    assert posts[-1]["headers"]["Authorization"] == "Bearer main"
    s.broadcaster_user_id = ""
    assert not svc.send_chat("x")


def test_settings_round_trip(svc):
    svc.settings.client_secret = "shh"
    svc.settings.channel_slug = "mika"
    assert svc._persist()
    other = ks.KickService()
    other.load()
    assert other.settings.channel_slug == "mika" and other.settings.client_secret == "shh"


def test_own_kick_messages_dont_trigger_connectors(svc):
    s = svc.settings
    s.broadcaster_user_id, s.access_token, s.token_expires_at = "77", "main", 9e12
    svc.http.routes += [("POST", "/public/v1/chat", Resp(200, {}))]
    assert svc.send_chat("Thanks for the follow!")
    svc.handle("chat", {"id": "e1", "username": "Me", "user_id": "77", "message": "Thanks for the follow!"})
    svc.handle("chat", {"id": "e2", "username": "Viewer", "user_id": "5", "message": "!Hello there"})
    conns = connectors(svc)
    # The echo still shows in chat but only the viewer's message reaches connectors,
    # and the command keeps its case like Twitch chat.
    assert [c["message"] for c in conns] == ["!Hello there"] and conns[0]["command"] == "Hello"
    assert sum("overlay_chat" in ev.payloads for ev in svc.events) == 2
    assert ["chat_command" in ev.payloads for ev in svc.events] == [False, True]  # nor does it run a command
    # The same text later (a viewer typing it) counts again.
    svc.handle("chat", {"id": "e3", "username": "Viewer", "user_id": "5", "message": "Thanks for the follow!"})
    assert len(connectors(svc)) == 2


def test_host_and_kicks_pass_their_message(svc):
    svc.handle("host", {"username": "h", "viewers": 20, "message": "hi"})
    svc.handle("kicks", {"username": "k", "amount": 50, "gift_name": "Hype", "message": "gg"})
    conns = {c["event_type"]: c for c in connectors(svc)}
    assert conns["kick_host"]["message"] == "hi" and conns["kick_kicks_gifted"]["message"] == "gg"


def test_kicks_gift_pictures_reach_the_alert(svc):
    kind, info = ks.parse_event("App\\Events\\KicksGifted", {
        "sender": {"username": "k", "profile_picture": "https://kick.example/k.webp"},
        "gift": {"gift_id": "hype_wave", "amount": 50, "name": "Hype"}})
    assert kind == "kicks"
    assert info["images"] == {"avatar": "https://kick.example/k.webp",
                              "gift": "https://files.kick.com/kicks/gifts/hype-wave.webp"}
    assert svc.build_event(kind, info).payloads["alert"]["instant"]["images"] == info["images"]
    _, plain = ks.parse_event("KicksGifted", {"sender": {"username": "k"}, "gift": {"amount": 5, "gift_id": "../x"}})
    assert "images" not in plain


def test_fetch_avatar_goes_from_name_to_id_to_picture(svc):
    s = svc.settings
    assert svc.fetch_avatar("Some_Name") == ""  # not signed in
    s.access_token, s.token_expires_at = "main", 9e12
    svc.http.routes += [("GET", "/channels", lambda kw: Resp(200, {"data": [{"broadcaster_user_id": 9}]
                                                                   if kw["params"] == {"slug": "some-name"} else []})),
                        ("GET", "/users", Resp(200, {"data": [{"user_id": 9, "profile_picture": "https://kick.example/9"}]}))]
    assert svc.fetch_avatar("Some_Name") == "https://kick.example/9"
    assert svc.fetch_avatar("nobody") == "" and svc.fetch_avatar("not a name!") == ""


# -- reconnecting ------------------------------------------------------------------------


class FakeStop:
    def __init__(self, rounds):
        self.rounds, self.waits = rounds, []

    def is_set(self):
        return len(self.waits) >= self.rounds

    def wait(self, timeout=None):
        self.waits.append(timeout)
        return self.is_set()


def test_reconnect_delays_grow_and_reset_after_a_good_connection(svc, monkeypatch):
    now = [0.0]
    monkeypatch.setattr(reconnect.time, "monotonic", lambda: now[0])
    monkeypatch.setattr(reconnect.random, "uniform", lambda a, b: 0.0)
    up_for = iter([0.0, 0.0, 3600.0])

    def run(_app, _stop, **_kw):
        svc.on_frame(json.dumps({"event": "pusher:connection_established"}))
        now[0] += next(up_for)

    monkeypatch.setattr(ks, "run_websocket", run)
    svc.resolve_channel = lambda: True
    svc.pusher_key = lambda: ("k", "us2")
    svc._stop = FakeStop(3)
    svc._run()
    assert svc._stop.waits == [2.0, 4.0, 2.0]
    assert svc.status == "off" and svc._ws is None


def test_failed_channel_lookup_retries_soon(svc, monkeypatch):
    monkeypatch.setattr(reconnect.random, "uniform", lambda a, b: 0.0)
    svc.resolve_channel = lambda: False
    svc._stop = FakeStop(3)
    svc._run()
    assert svc._stop.waits == [2.0, 4.0, 8.0]


def test_two_threads_refresh_the_token_once(svc):
    s = svc.settings
    s.access_token, s.refresh_token, s.token_expires_at = "old", "once", 0
    calls = []

    def request(form):
        calls.append(form["refresh_token"])
        time.sleep(0.05)
        return True, {"access_token": "new", "refresh_token": "next", "expires_in": 3600}

    svc._token_request = request
    out = []
    threads = [threading.Thread(target=lambda: out.append(svc._valid_token(False))) for _ in range(3)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(5)
    assert out == ["new"] * 3 and calls == ["once"]


@pytest.mark.parametrize("stream,expected", [
    ({"is_live": True, "created_at": "2026-12-27 18:00:00"}, [("kick", 1798394400.0)]), ({"is_live": True}, [("kick", 0.0)]),
    ({"is_live": False}, []), (None, [])])
def test_a_stream_that_already_runs_is_found_when_connecting(svc, monkeypatch, stream, expected):
    from types import SimpleNamespace

    from modules import stream_sessions

    seen = []
    monkeypatch.setattr(stream_sessions, "get_stream_sessions", lambda: SimpleNamespace(
        platform_live=lambda *a: seen.append(a), platform_offline=lambda *a: None))
    svc.settings.channel_slug = "mika"
    svc.http.routes.append(("GET", "/api/v2/channels/mika", Resp(200, {"id": 9, "chatroom": {"id": 1}, "livestream": stream})))
    assert svc.resolve_channel() and seen == expected and svc.live is bool(expected)


def test_channel_state_reads_the_signed_in_channel_and_hides_the_stream_key(svc, caplog):
    assert svc.channel_state() is None
    svc.settings.access_token, svc.settings.token_expires_at = "T", time.time() + 999
    row = {"broadcaster_user_id": 77, "slug": "mika", "active_subscribers_count": 12, "category": {"id": 15, "name": "Just Chatting", "thumbnail": ""},
           "stream": {"is_live": True, "viewer_count": 321, "start_time": "2026-01-01T00:00:00Z", "key": "sk_secret", "url": ""}}
    svc.http.routes = [("GET", "/public/v1/channels", Resp(200, {"data": [row]}))]
    with caplog.at_level("DEBUG"):
        assert svc.channel_state() == {"live": True, "viewers": 321, "category_id": "15", "category": "Just Chatting", "title": "", "subs": 12}
    assert "sk_secret" not in caplog.text
    svc.http.routes = [("GET", "/public/v1/channels", Resp(200, {"data": [{"slug": "mika", "stream": None, "category": None}]}))]
    assert svc.channel_state() == {"live": False, "viewers": 0, "category_id": "", "category": "", "title": "", "subs": None}
    for answer in (Resp(500), Resp(200, {"data": []})):
        svc.http.routes = [("GET", "/public/v1/channels", answer)]
        assert svc.channel_state() is None


def test_reading_starts_after_a_sign_in_that_filled_in_the_channel(svc, monkeypatch):
    svc.settings.client_id, svc.settings.client_secret, svc.settings.enabled = "cid", "sec", True
    started = []
    monkeypatch.setattr(svc, "_run", lambda: started.append(svc.settings.channel_slug))

    class FakeServer:
        def __init__(self, port, title):
            pass

        def start(self):
            return True

        def wait(self, timeout):
            return {"code": "c1", "state": FakeServer.state}

        def stop(self):
            pass

    monkeypatch.setattr(lp, "OAuthCallbackServer", FakeServer)
    svc.http.routes += [
        ("POST", "oauth/token", Resp(200, {"access_token": "at", "refresh_token": "rt", "expires_in": 3600})),
        ("GET", "/public/v1/users", Resp(200, {"data": [{"user_id": 77, "name": "Mika"}]})),
        ("GET", "/public/v1/channels", Resp(200, {"data": [{"broadcaster_user_id": 77, "slug": "mika"}]})),
    ]
    assert svc.connect(open_browser=lambda url: setattr(
        FakeServer, "state", parse_qs(urlparse(url).query)["state"][0]))[0]
    svc._thread.join(5)
    assert started == ["mika"]


def test_an_echo_that_beats_the_answer_is_still_our_own(svc):
    s = svc.settings
    s.broadcaster_user_id, s.access_token, s.token_expires_at = "77", "main", 9e12

    def answer(kw):
        svc.handle("chat", {"id": "e1", "username": "Me", "user_id": "77", "message": "Hello!"})
        return Resp(200, {})

    svc.http.routes += [("POST", "/public/v1/chat", answer)]
    assert svc.send_chat("Hello!")
    assert connectors(svc) == []
    svc.handle("chat", {"id": "e2", "username": "Viewer", "user_id": "5", "message": "Hello!"})
    assert len(connectors(svc)) == 1


def test_a_refused_message_isnt_waited_for(svc):
    s = svc.settings
    s.broadcaster_user_id, s.access_token, s.token_expires_at = "77", "main", 9e12
    svc.http.routes += [("POST", "/public/v1/chat", Resp(403, {}))]
    assert not svc.send_chat("Hello!")
    assert not svc.is_own_echo("Hello!")


def test_another_channel_name_drops_the_old_channels_ids(svc, monkeypatch):
    monkeypatch.setattr(svc, "restart", lambda: None)
    found = ks.KickSettings(enabled=True, channel_slug="mika", chatroom_id="555", channel_id="9")
    assert svc.save_settings(found)
    svc.save_settings(ks.KickSettings(enabled=True, channel_slug="robin", chatroom_id="555", channel_id="9"))
    assert (svc.settings.chatroom_id, svc.settings.channel_id) == ("", "")
    assert svc.resolve_channel() is False  # Kick blocks the lookup (404): nothing old is read instead
    svc.save_settings(ks.KickSettings(enabled=True, channel_slug="mika", chatroom_id="777"))
    assert svc.settings.chatroom_id == "777"  # typed in together with the name


@pytest.fixture
def signed_in(svc):
    svc.settings.broadcaster_user_id, svc.settings.access_token, svc.settings.token_expires_at = "77", "main", 9e12
    return svc


def test_every_part_of_a_long_reply_is_recognised_as_our_own(signed_in):
    svc, posts = signed_in, []
    svc.http.routes += [("POST", "/public/v1/chat", lambda kw: posts.append(kw["json"]["content"]) or Resp(200, {}))]
    assert svc.send_chat("!hug " * 200)  # two equal parts
    assert len(posts) == 2 and all(len(p) <= ks.CHAT_LIMIT for p in posts)
    for n, text in enumerate([*posts, posts[0]]):
        svc.handle("chat", {"id": f"e{n}", "username": "Me", "user_id": "77", "message": text})
    assert ["chat_command" in ev.payloads for ev in svc.events] == [False, False, True]


def test_a_long_reply_fails_when_a_part_is_not_sent(signed_in):
    svc, posts = signed_in, []
    svc.http.routes += [("POST", "/public/v1/chat", lambda kw: posts.append(kw) or Resp(200 if len(posts) != 2 else 500))]
    assert not svc.send_chat("word " * 300)
    assert len(posts) == 2  # the third part would make no sense without the second


def test_a_message_kick_accepts_but_doesnt_post_is_a_failure(signed_in):
    answer = {"data": {"is_sent": False, "message_id": ""}, "message": "OK"}
    signed_in.http.routes += [("POST", "/public/v1/chat", Resp(200, answer))]
    assert not signed_in.send_chat("Hello!") and not signed_in.is_own_echo("Hello!")
    answer["data"]["is_sent"] = True
    assert signed_in.send_chat("Hello!")


def test_rewards_find_their_alert_by_name(svc, monkeypatch):
    from modules import alertutils

    entry = {"alert_name": "Hydrate!", "twitch_reward_id": "tw-1", "enable_alert": True, "gif_name": "water.gif"}
    monkeypatch.setattr(alertutils, "alert_state_manager", alertutils.AlertStateManager())
    monkeypatch.setattr(alertutils.alert_state_manager, "initialize", lambda: None)
    monkeypatch.setattr(alertutils.alert_state_manager, "get_alerts_by_type", lambda kind, **kw: {"tw-1": entry})
    svc.handle("reward", {"username": "a", "title": "hydrate! ", "user_input": "now", "cost": 50})
    svc.handle("reward", {"username": "a", "title": "Dance", "user_input": "", "cost": 0})
    entry["enable_alert"] = False
    svc.handle("reward", {"username": "a", "title": "Hydrate!", "user_input": ""})
    found, unknown, off = alerts(svc)
    assert (found["obj"].alert_type, found["obj"].gif_name, found["obj"].point_cost, found["obj"].message) == ("point", "water.gif", 50, "now")
    assert found["stored"]["twitch_reward_id"] == "tw-1" and found["instant"]["type"] == "points"
    for payload in (unknown, off):  # like Twitch: kept and sent to overlays, but not queued
        assert payload["obj"] is None and payload["stored"]["alert_id"] == payload["alert_id"] == payload["instant"]["alert_id"]
    svc.settings.alerts_enabled = False
    svc.handle("reward", {"username": "a", "title": "Hydrate!", "user_input": ""})
    silent = alerts(svc)[-1]
    assert (silent["obj"], silent["stored"], silent["instant"], silent["feed"]["alert_id"]) == (None, None, None, None)
