# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Kick: realtime frame parsing, routing to Mycelian, channel lookup, OAuth (PKCE), sending chat."""

from __future__ import annotations

import base64
import hashlib
import json
from types import SimpleNamespace
from urllib.parse import parse_qs, urlparse

import pytest

from modules import database_manager
from modules import kick_service as ks
from modules import live_platforms as lp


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
    monkeypatch.setattr(database_manager, "get_data_checked", lambda path: (store.get(path), path in store))
    s = ks.KickService()
    s.http = Http()
    s.store = store
    s.events = []
    for name in ("show_chat", "run_chat", "emit_connector", "emit_alert", "record_stat"):
        monkeypatch.setattr(lp, name, lambda *a, _n=name, **k: s.events.append((_n, a, k)))
    s.load()
    return s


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
    names = [e[0] for e in svc.events]
    assert names.count("show_chat") == 1 and names.count("run_chat") == 1
    show = next(e for e in svc.events if e[0] == "show_chat")
    assert show[1][0]["platform"] == "kick" and show[1][1] == "EnableKickChat"
    conn = next(e for e in svc.events if e[0] == "emit_connector")
    assert conn[1][0] == "kick_chat_message" and conn[1][1]["command"] == "hello"
    svc.on_frame(json.dumps({"event": "pusher:error", "data": json.dumps({"message": "bad key"})}), ws)
    assert svc.status == "error" and svc.detail == "bad key"


def test_events_become_alerts_and_connectors(svc):
    svc.handle("sub", {"username": "a", "months": 1})
    svc.handle("sub", {"username": "b", "months": 4})
    svc.handle("gift", {"username": "g", "count": 3, "gifted": ["x", "y", "z"]})
    svc.handle("host", {"username": "h", "viewers": 20, "message": "hi"})
    svc.handle("follow", {"username": "f"})
    svc.handle("kicks", {"username": "k", "amount": 50, "gift_name": "Hype"})
    alerts = [(e[1][1], e[1][2]) for e in svc.events if e[0] == "emit_alert"]
    assert alerts == [("sub", "a"), ("resub", "b"), ("giftsub", "g"), ("raid", "h"), ("follow", "f"), ("bits", "k")]
    gift = next(e for e in svc.events if e[0] == "emit_alert" and e[1][1] == "giftsub")
    assert gift[2]["amount"] == 3 and "gifted 3 subs on Kick" in gift[2]["feed_message"]
    triggers = [e[1][0] for e in svc.events if e[0] == "emit_connector"]
    assert triggers == ["kick_subscription", "kick_subscription", "kick_gift_subscription", "kick_host",
                        "kick_follow", "kick_kicks_gifted"]
    svc.settings.alerts_enabled = False
    svc.handle("follow", {"username": "f2"})
    last_alert = [e for e in svc.events if e[0] == "emit_alert"][-1]
    assert last_alert[1][2] == "f2" and last_alert[2]["alerts_on"] is False
    svc.handle("online", {"title": "T"})
    assert svc.live and svc.events[-1][1][0] == "kick_stream_online"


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
    conns = [e[1][1] for e in svc.events if e[0] == "emit_connector"]
    # The echo still shows in chat but only the viewer's message reaches connectors,
    # and the command keeps its case like Twitch chat.
    assert [c["message"] for c in conns] == ["!Hello there"] and conns[0]["command"] == "Hello"
    assert [e[0] for e in svc.events].count("show_chat") == 2
    # The same text later (a viewer typing it) counts again.
    svc.handle("chat", {"id": "e3", "username": "Viewer", "user_id": "5", "message": "Thanks for the follow!"})
    assert len([e for e in svc.events if e[0] == "emit_connector"]) == 2


def test_host_and_kicks_pass_their_message(svc):
    svc.handle("host", {"username": "h", "viewers": 20, "message": "hi"})
    svc.handle("kicks", {"username": "k", "amount": 50, "gift_name": "Hype", "message": "gg"})
    conns = {e[1][0]: e[1][1] for e in svc.events if e[0] == "emit_connector"}
    assert conns["kick_host"]["message"] == "hi" and conns["kick_kicks_gifted"]["message"] == "gg"
