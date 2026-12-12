# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""YouTube bot account: sign-in, token refresh, sending chat as the bot with fallback, ignoring its echo."""

from __future__ import annotations

import copy
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pytest  # noqa: E402

from modules import youtube as yt  # noqa: E402
from modules.dataobjects import YouTubeData  # noqa: E402


class Resp:
    def __init__(self, status=200, payload=None, text=""):
        self.status_code, self._payload, self.text = status, payload, text

    def json(self):
        return self._payload


class State:
    def __init__(self):
        self.data = YouTubeData()
        self.cleared = []
        self.saves = 0

    def get_youtube_data(self):
        return copy.deepcopy(self.data)

    def update_youtube_field(self, field, value):
        setattr(self.data, field, value)
        return True

    def save_changes(self):
        self.saves += 1
        return True

    def clear_fields(self, key, fields):
        self.cleared.append((key, dict(fields)))
        return True

    def initialize(self):
        pass


@pytest.fixture
def client(monkeypatch):
    st = State()
    monkeypatch.setattr(yt, "state_manager", st)
    c = yt.YouTubeClient()
    c.youtube_data.oauth_client_id, c.youtube_data.oauth_client_secret = "id", "sec"
    c.youtube_data.oauth_channel_id = "UCmain"
    return c


@pytest.fixture
def http(monkeypatch):
    calls = []
    routes = {}

    def pick(method, url, **kw):
        calls.append((method, url, kw))
        for suffix, value in routes.items():
            if url.endswith(suffix):
                return value.pop(0) if isinstance(value, list) else value
        raise AssertionError(url)

    monkeypatch.setattr(yt.requests, "get", lambda url, **kw: pick("GET", url, **kw))
    monkeypatch.setattr(yt.requests, "post", lambda url, **kw: pick("POST", url, **kw))
    return calls, routes


def channel(cid, title):
    return Resp(200, {"items": [{"id": cid, "snippet": {"title": title}}]})


def test_bot_oauth_url_asks_for_the_account():
    c = yt.YouTubeClient.__new__(yt.YouTubeClient)
    c.youtube_data = YouTubeData(oauth_client_id="id")
    assert "prompt=consent%20select_account" in c.build_oauth_url("bot")
    assert c.build_oauth_url().endswith("prompt=consent")


def test_complete_bot_oauth(client, http):
    calls, routes = http
    routes["/token"] = Resp(200, {"access_token": "BAT", "refresh_token": "BRT", "expires_in": 3600})
    routes["/channels"] = channel("UCbot", "MyBot")
    assert client.complete_bot_oauth("CODE") == (True, "MyBot")
    d = client.youtube_data
    assert (d.bot_access_token, d.bot_refresh_token, d.bot_channel_id, d.bot_channel_title) == ("BAT", "BRT", "UCbot", "MyBot")
    assert calls[1][2]["headers"] == {"Authorization": "Bearer BAT"}
    # signing in with the channel's own account is refused and changes nothing
    routes["/token"] = Resp(200, {"access_token": "X", "refresh_token": "Y"})
    routes["/channels"] = channel("UCmain", "Me")
    ok, msg = client.complete_bot_oauth("CODE")
    assert not ok and "channel's own account" in msg and d.bot_access_token == "BAT"
    routes["/token"] = Resp(400, text="bad")
    assert client.complete_bot_oauth("CODE")[0] is False


def test_connect_bot_account_flow(client, monkeypatch):
    class Server:
        def __init__(self, *a):
            pass

        def start(self):
            return True

        def stop(self):
            pass

        def wait_for_callback(self):
            return {"success": True, "code": "C"}

    opened = []
    monkeypatch.setattr(yt, "YouTubeOAuthCallbackServer", Server)
    monkeypatch.setattr(yt.webbrowser, "open", opened.append)
    monkeypatch.setattr(client, "complete_bot_oauth", lambda code: (code == "C", "ok"))
    assert client.connect_bot_account() == (True, "ok") and "select_account" in opened[0]
    Server.wait_for_callback = lambda self: {"success": False, "error": "timeout"}
    assert client.connect_bot_account() == (False, "Timed out waiting for Google.")
    client.youtube_data.oauth_client_secret = ""
    assert client.connect_bot_account()[0] is False


def test_bot_token_refresh(client, http):
    calls, routes = http
    assert client.ensure_valid_bot_token() is False
    d = client.youtube_data
    d.bot_refresh_token, d.bot_access_token = "BRT", "old"
    d.bot_token_expiry = (datetime.now(timezone.utc) + timedelta(minutes=5)).isoformat()
    assert client.ensure_valid_bot_token() is True and calls == []
    d.bot_token_expiry = (datetime.now(timezone.utc) - timedelta(minutes=5)).isoformat()
    routes["/token"] = [Resp(200, {"access_token": "new", "expires_in": 3600}), Resp(400, text="revoked")]
    assert client.ensure_valid_bot_token() is True and d.bot_access_token == "new"
    assert calls[0][2]["data"]["refresh_token"] == "BRT"
    d.bot_token_expiry = ""
    assert client.ensure_valid_bot_token() is False


def test_send_as_bot_then_fall_back(client, http, monkeypatch):
    calls, routes = http
    client._live_chat_id = "CHAT"
    d = client.youtube_data
    d.bot_refresh_token, d.bot_access_token, d.access_token = "BRT", "BOT", "MAIN"
    monkeypatch.setattr(client, "ensure_valid_bot_token", lambda: True)
    monkeypatch.setattr(client, "ensure_valid_access_token", lambda: True)
    routes["/liveChat/messages"] = [Resp(200), Resp(403, text="not allowed"), Resp(200), Resp(200)]
    assert client.send_live_chat_message("hi") is True
    assert calls[-1][2]["headers"]["Authorization"] == "Bearer BOT"
    assert client.send_live_chat_message("hi") is True  # bot refused -> channel
    assert [c[2]["headers"]["Authorization"] for c in calls[-2:]] == ["Bearer BOT", "Bearer MAIN"]
    d.bot_send_enabled = False
    assert client.send_live_chat_message("hi") is True
    assert calls[-1][2]["headers"]["Authorization"] == "Bearer MAIN"


def test_disconnect_bot(client):
    client.youtube_data.bot_refresh_token = "BRT"
    client.disconnect_bot()
    assert client.youtube_data.bot_refresh_token == "" and not client.has_bot_tokens()
    assert yt.state_manager.cleared[0][0] == "youtube_data"


def test_bot_messages_skip_commands_but_show(client, monkeypatch):
    published = []
    monkeypatch.setattr(client, "_publish", lambda kind, eid, user, payloads, **f: published.append(payloads))
    monkeypatch.setattr(yt, "_is_youtube_chat_overlay_enabled", lambda: True)
    client.youtube_data.bot_channel_id = "UCbot"
    client.youtube_data.chat_commands_enabled = True
    item = {"snippet": {"textMessageDetails": {"messageText": "Thanks!"}}}
    client._emit_youtube_chat_message(item, "MyBot", "UCbot")
    (payloads,) = published
    assert list(payloads) == ["overlay_chat"] and payloads["overlay_chat"]["msg"]["message"] == "Thanks!"


def test_tab_bot_status(monkeypatch):
    from modules.uiwindows.tabs import youtube_tab as tab

    data = YouTubeData()
    monkeypatch.setattr(tab.state_manager, "get_youtube_data", lambda: data)
    assert tab.YouTubeTab._bot_status()[:3] == (False, "Not connected", "off")
    data.bot_refresh_token, data.bot_channel_title = "BRT", "MyBot"
    assert tab.YouTubeTab._bot_status()[:3] == (True, "MyBot", "ok")
    data.bot_send_enabled = False
    assert tab.YouTubeTab._bot_status()[2] == "warn"
