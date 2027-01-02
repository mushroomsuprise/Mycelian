# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""modules/youtube.py with the real settings store: signing in and out while the app runs, which
stream counts as on air, own chat messages, and the status after a used-up quota."""

# Fixtures come from the shared file, so each test that takes one "redefines" an import.
# ruff: noqa: F811

from __future__ import annotations

import sys
import time
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import pytest

from modules import dataobjects, discord_service, youtube as yt
from _youtube_fakes import (  # noqa: F401  (fixtures are used by name)
    CID, Resp, _no_browser, client, clock, creds, http, notices, quota_403, state,
)

KEYS = {"client_id": "cid", "client_secret": "sec"}


# --------------------------------------------------------------------------- the real settings store


@pytest.fixture
def real(monkeypatch, creds):
    """The YouTube module on a real StateManager (the test session's database)."""
    from modules import database_manager

    database_manager.set_data("YouTubeData", {})
    sm = dataobjects.StateManager()
    sm.initialize()
    monkeypatch.setattr(yt, "state_manager", sm)
    creds["value"] = dict(KEYS)
    for name, value in (("youtube_client", None), ("youtube_thread", None), ("youtube_live_thread", None),
                        ("is_running", False)):
        monkeypatch.setattr(yt, name, value)
    monkeypatch.setattr(discord_service, "notify_platform_live", lambda p, **k: None)
    monkeypatch.setattr(discord_service, "notify_platform_offline", lambda p: None)
    yield sm
    yt.stop_youtube_service(join_timeout=3.0)
    database_manager.set_data("YouTubeData", {})


def _stored():
    fresh = dataobjects.StateManager()
    fresh.initialize()
    return fresh.get_youtube_data()


def _google(http):
    return http({"/token": Resp(200, {"access_token": "AT", "refresh_token": "RT", "expires_in": 3600}),
                 "/channels": Resp(200, {"items": [{"id": "UCme", "snippet": {"title": "Me"}}]}),
                 "/liveBroadcasts": Resp(200, {"items": []})})


def _reads_chat():
    thread = yt.youtube_live_thread
    return thread is not None and thread.is_alive() and yt.youtube_client._live_running


def _wait(check):
    end = time.monotonic() + 5
    while not check() and time.monotonic() < end:
        time.sleep(0.01)
    return check()


def test_live_chat_starts_after_signing_in_without_a_restart(real, http, monkeypatch):
    _google(http)
    monkeypatch.setattr(yt.YouTubeOAuthCallbackServer, "start", lambda self: True)
    monkeypatch.setattr(yt.YouTubeOAuthCallbackServer, "stop", lambda self: None)
    monkeypatch.setattr(yt.YouTubeOAuthCallbackServer, "wait_for_callback", lambda self: {"success": True, "code": "C"})
    assert yt.start_youtube_service()
    yt.youtube_live_thread.join(3)
    assert not _reads_chat()
    assert yt.trigger_youtube_oauth_flow() is True
    assert _wait(_reads_chat)
    thread = yt.youtube_live_thread
    yt.restart_youtube_live_chat_if_needed()  # Save: one loop stays one loop
    assert yt.youtube_live_thread is thread


def test_live_chat_starts_when_it_is_turned_on(real, http):
    _google(http)
    for field, value in (("refresh_token", "RT"), ("live_chat_enabled", False)):
        real.update_youtube_field(field, value)
    assert yt.start_youtube_service()
    yt.youtube_live_thread.join(3)
    yt.restart_youtube_live_chat_if_needed()
    assert not _reads_chat()
    real.update_youtube_field("live_chat_enabled", True)
    yt.restart_youtube_live_chat_if_needed()
    assert _wait(_reads_chat)


def test_disconnect_really_forgets_the_sign_in(real, http):
    _google(http)
    c = yt.initialize_youtube()
    assert c.complete_oauth_flow("CODE") and _stored().refresh_token == "RT"
    yt.disconnect_youtube_oauth()
    yt.restart_youtube_live_chat_if_needed()  # what Save does
    assert not c.has_oauth_tokens()
    for data in (real.get_youtube_data(), _stored()):
        assert (data.access_token, data.refresh_token, data.token_expiry, data.oauth_channel_title) == ("", "", "", "")
    assert _stored().oauth_client_secret == "sec"  # the keys stay


def test_a_blank_field_still_keeps_the_stored_sign_in(real, http):
    _google(http)
    assert yt.initialize_youtube().complete_oauth_flow("CODE")
    real.update_youtube_field("refresh_token", "")
    real.save_changes()
    assert _stored().refresh_token == "RT"


@pytest.mark.parametrize("prefix, disconnect, refresh", [
    ("", "disconnect_oauth", "_refresh_access_token"), ("bot_", "disconnect_bot", "_refresh_bot_token")])
def test_a_refresh_that_answers_after_disconnect_brings_nothing_back(real, monkeypatch, prefix, disconnect, refresh):
    c = yt.initialize_youtube()
    c.update_field(prefix + "refresh_token", "RT")

    def post(*a, **k):
        getattr(c, disconnect)()
        return Resp(200, {"access_token": "AT2", "refresh_token": "RT2"})

    monkeypatch.setattr(yt.requests, "post", post)
    assert getattr(c, refresh)() is False
    data = _stored()
    assert getattr(data, prefix + "access_token") == "" and getattr(data, prefix + "refresh_token") == ""


def test_the_service_runs_again_after_clearing_credentials(real, http, monkeypatch):
    from modules import api_credentials_manager, credentials_reset

    _google(http)
    monkeypatch.setattr(dataobjects, "state_manager", real)
    monkeypatch.setattr(api_credentials_manager, "clear_service_credentials", lambda s: True)
    c = yt.initialize_youtube()
    assert c.complete_oauth_flow("CODE") and yt.start_youtube_service() and _wait(_reads_chat)
    c.is_connected = True
    assert credentials_reset.clear("youtube") == (True, [])
    assert yt.is_running and yt.youtube_thread.is_alive() and not c.is_connected
    yt.youtube_live_thread.join(3)
    assert not _reads_chat() and _stored().refresh_token == ""
    assert c._sync_oauth_client_credentials() and c.complete_oauth_flow("CODE")
    yt.restart_youtube_live_chat_if_needed()
    assert _wait(_reads_chat)


# --------------------------------------------------------------------------- on air


LIVE = Resp(200, {"items": [{"id": "V1", "snippet": {"liveChatId": "CH"}}]})
LIVE_2 = Resp(200, {"items": [{"id": "V2", "snippet": {"liveChatId": "CH2"}}]})
NONE = Resp(200, {"items": []})
MESSAGES = Resp(200, {"items": [], "nextPageToken": "p", "pollingIntervalMillis": 1000})
ENDED = Resp(403, {"error": {"errors": [{"reason": "liveChatEnded"}]}})


@pytest.fixture
def stream(client, monkeypatch, notices):
    """``run(answers, **saved)``: the real loop on YouTube's answers; returns what was announced."""
    from modules import stream_sessions

    told = []
    monkeypatch.setattr(discord_service, "notify_platform_live", lambda p, **k: told.append("discord live"))
    monkeypatch.setattr(discord_service, "notify_platform_offline", lambda p: told.append("discord offline"))
    monkeypatch.setattr(stream_sessions, "get_stream_sessions", lambda: SimpleNamespace(platform_live=lambda p: None))
    monkeypatch.setattr(client, "_emit_stream_state", lambda kind, **k: told.append(kind.removeprefix("youtube_stream_")))
    monkeypatch.setattr(client, "_sample_statistics", lambda: None)
    monkeypatch.setattr(client, "ensure_valid_access_token", lambda: True)

    def run(answers, **saved):
        told.clear()
        left = list(answers)
        for field, value in {"refresh_token": "RT", "oauth_client_id": "i", "oauth_client_secret": "s", **saved}.items():
            setattr(client.youtube_data, field, value)
        client._live_chat_id = None

        def sleep(seconds):
            client._quota_exceeded_until = 0.0
            if not left:
                client._live_running = False

        monkeypatch.setattr(client, "_live_sleep", sleep)
        monkeypatch.setattr(yt.requests, "get", lambda url, **kw: left.pop(0))
        client.start_live_chat_monitoring()
        return list(told)

    return run


ONLINE, OFFLINE = ["discord live", "online"], ["discord offline", "offline"]


@pytest.mark.parametrize("trouble", [[], [quota_403()], [Resp(500, text="x")]])
def test_the_end_of_a_stream_is_noticed_whatever_happened_before(stream, client, trouble):
    assert stream([LIVE, MESSAGES, *trouble, ENDED], live_chat_status="Offline") == ONLINE + OFFLINE
    assert client.youtube_data.live_broadcast_id == ""


def test_the_end_is_noticed_after_a_failed_token_refresh(stream, client):
    client._on_air = False

    def failed(*a, **k):
        client.update_field("live_chat_status", "Token refresh failed")
        return MESSAGES

    assert stream([LIVE, MESSAGES], live_chat_status="Offline") == ONLINE
    client.update_field("live_chat_status", "Token refresh failed")
    assert stream([NONE]) == ["discord offline"]  # the app was closed meanwhile


def test_an_old_live_status_is_corrected_for_discord_only(stream, client):
    assert stream([NONE, NONE], live_chat_status="Live") == ["discord offline"]
    assert client.youtube_data.live_chat_status == "Offline"


CHAT_OFF = Resp(403, {"error": {"errors": [{"reason": "liveChatDisabled"}]}})
LIVE_NO_CHAT = Resp(200, {"items": [{"id": "V1", "snippet": {}}]})


def test_turning_chat_off_in_mid_stream_is_no_end(stream, client):
    off = [CHAT_OFF, LIVE, CHAT_OFF, LIVE_NO_CHAT, LIVE, CHAT_OFF]
    assert stream([LIVE, MESSAGES, *off], live_chat_status="Offline") == ONLINE
    assert client.youtube_data.live_chat_status == yt._LIVE_CHAT_OFF_TEXT
    assert client.youtube_data.live_broadcast_id == "V1"


@pytest.mark.parametrize("after, said, status", [([LIVE, MESSAGES], [], "Live"), ([NONE], OFFLINE, "Offline")])
def test_chat_comes_back_or_the_stream_ends_after_chat_was_off(stream, client, after, said, status):
    assert stream([LIVE, MESSAGES, CHAT_OFF, *after], live_chat_status="Offline") == ONLINE + said
    assert client.youtube_data.live_chat_status == status


def test_another_stream_without_chat_doesnt_keep_the_announced_one_on(stream, client):
    other = Resp(200, {"items": [{"id": "V9", "snippet": {}}]})
    assert stream([LIVE, MESSAGES, CHAT_OFF, other], live_chat_status="Offline") == ONLINE + OFFLINE


def test_a_new_stream_after_an_unseen_end_is_announced(stream, client):
    assert stream([LIVE_2, MESSAGES], live_chat_status="Live", live_broadcast_id="V1") == ["discord offline", *ONLINE]
    assert client.youtube_data.live_broadcast_id == "V2"


@pytest.mark.parametrize("known", ["V1", ""])  # "": saved by a version that didn't keep the id
def test_a_restart_in_mid_stream_isnt_announced_again(stream, client, known):
    assert stream([LIVE, MESSAGES], live_chat_status="Live", live_broadcast_id=known) == []
    assert client.youtube_data.live_broadcast_id == "V1"


def test_a_restart_with_two_streams_keeps_to_the_announced_one(stream, client):
    both = Resp(200, {"items": [LIVE_2.json()["items"][0], LIVE.json()["items"][0]]})
    assert stream([both, MESSAGES], live_chat_status="Live", live_broadcast_id="V1") == []
    assert client._live_chat_id == "CH"


def test_an_old_live_status_goes_away_when_live_chat_is_off(stream, client):
    assert stream([], live_chat_status="Live", live_chat_enabled=False) == ["discord offline"]
    assert client.youtube_data.live_chat_status == "Offline"


# --------------------------------------------------------------------------- own chat messages


@pytest.fixture
def chat(client, clock, monkeypatch):
    """``say(text)`` posts as the app; ``back(text, ...)`` is what a poll brings: the payload names."""
    from modules import events

    got = []
    monkeypatch.setattr(events, "publish", lambda ev: got.append(set(ev.payloads)))
    monkeypatch.setattr(yt, "_is_youtube_chat_overlay_enabled", lambda: True)
    monkeypatch.setattr(yt, "_own_messages", yt._OwnMessages())
    d = client.youtube_data
    d.refresh_token = "RT"
    d.oauth_channel_id, d.chat_commands_enabled = "UCme", True
    client._live_chat_id = "CH"
    monkeypatch.setattr(client, "ensure_valid_access_token", lambda: True)
    answer = {"value": Resp(200, {"id": "M1"})}
    monkeypatch.setattr(yt.requests, "post", lambda *a, **k: answer["value"])

    def back(text, msg_id="other", author="UCme", owner=True):
        got.clear()
        client._route_live_chat_message({
            "id": msg_id, "snippet": {"type": "textMessageEvent", "textMessageDetails": {"messageText": text}},
            "authorDetails": {"channelId": author, "displayName": "Someone", "isChatOwner": owner}})
        return got[0]

    return SimpleNamespace(say=client.send_live_chat_message, back=back, answer=answer, client=client)


def _starts_something(payloads):
    return bool(payloads & {"connector", "chatbot_events", "chat_command", "chatbot_run", "stats"})


@pytest.mark.parametrize("msg_id", ["M1", "another-id"])
def test_a_message_sent_as_the_channel_is_shown_but_starts_nothing(chat, msg_id):
    assert chat.say("join the  discord")
    assert chat.back("join the discord", msg_id) == {"overlay_chat"}
    assert _starts_something(chat.back("join the discord", "typed"))  # now the streamer types it


def test_the_echo_can_come_before_the_send_has_answered(chat, monkeypatch):
    seen = []
    monkeypatch.setattr(yt.requests, "post", lambda *a, **k: seen.append(chat.back("hi", "M1")) or Resp(200, {"id": "M1"}))
    assert chat.say("hi") and seen == [{"overlay_chat"}]


def test_what_others_or_the_streamer_type_still_counts(chat, clock):
    assert _starts_something(chat.back("hello"))
    chat.say("hello")
    assert _starts_something(chat.back("hello", author="UCviewer", owner=False))
    clock.now += yt._OWN_MESSAGE_SEC
    assert _starts_something(chat.back("hello"))


def test_a_message_that_wasnt_sent_isnt_waited_for(chat):
    chat.answer["value"] = Resp(403, {}, text="no")
    assert chat.say("hello") is False
    assert _starts_something(chat.back("hello"))


def test_a_bot_whose_channel_is_unknown_is_still_recognised(chat, monkeypatch):
    chat.client.youtube_data.bot_refresh_token = "BRT"
    monkeypatch.setattr(chat.client, "ensure_valid_bot_token", lambda: True)
    assert chat.say("hello")
    assert chat.back("hello", "another-id", author="UCbot", owner=False) == {"overlay_chat"}


# --------------------------------------------------------------------------- status after a used-up quota


def test_connected_status_returns_when_the_quota_is_back(client, state, http, clock, notices):
    d = state.data
    d.api_key, d.channel_urls = "k", f"https://www.youtube.com/channel/{CID}"
    d.channels = {CID: {"uploads_playlist_id": "UU", "channel_title": "Chan"}}
    d.connection_status = "Connected (1 channels)"
    client.load_youtube_data()
    client.is_connected = True
    video = Resp(200, {"items": [{"snippet": {"title": "T", "resourceId": {"videoId": "v"}, "publishedAt": "2026"}}]})
    http({"/playlistItems": [quota_403(), quota_403(), video]})
    client.update_video_data()
    clock.now += 3601
    client.update_video_data()  # still used up
    assert state.data.connection_status.startswith("Quota Exceeded")
    clock.now += 3601
    client.update_video_data()
    assert state.data.connection_status == "Connected (1 channels)"
