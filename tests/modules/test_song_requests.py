# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Spotify song requests (!sr / !skip) and the Spotify control API (Helix-style fakes)."""

from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pytest  # noqa: E402

from modules import database_manager, song_requests as sr, spotify  # noqa: E402
from modules.dataobjects import SpotifyData  # noqa: E402


def track(tid="t1", title="Dreams", artist="Fleetwood Mac", secs=200, explicit=False):
    return {"id": tid, "uri": f"spotify:track:{tid}", "title": title, "artist": artist, "duration_s": secs,
            "explicit": explicit, "url": f"https://open.spotify.com/track/{tid}"}


class FakeSpotify:
    def __init__(self):
        self.tracks = {"dreams": track(), "long": track("t2", "Epic", "Band", 900), "rude": track("t3", "Bad", "X", 100, True)}
        self.queued, self.controls = [], []
        self.queue_ok = (True, "")

    def find_track(self, query):
        t = self.tracks.get(query.lower())
        return (t, "") if t else (None, f"No song found for “{query}”.")

    def queue_uri(self, uri):
        self.queued.append(uri)
        return self.queue_ok

    def control(self, op, value=""):
        self.controls.append(op)
        return True, op, {}


@pytest.fixture
def songs(monkeypatch):
    store = {}
    monkeypatch.setattr(database_manager, "set_data", lambda path, data: store.update({path: data}) or True)
    monkeypatch.setattr(database_manager, "get_data_checked", lambda path: (store.get(path), True))
    fake = FakeSpotify()
    s = sr.SongRequests(spotify=lambda: fake)
    s.fake, s.store, s.emits = fake, store, []
    monkeypatch.setattr(s, "_emit", lambda: s.emits.append(s.overlay_state()))
    s.save_settings(enabled=True, cooldown_seconds=0)
    return s


def test_request_adds_to_spotify_and_list(songs):
    ok, reply = songs.request("Ann", "1", "dreams", now=100)
    assert ok and reply == "@Ann added Dreams by Fleetwood Mac (#1 in line)"
    assert songs.fake.queued == ["spotify:track:t1"]
    assert songs.overlay_state()["upcoming"] == [{"title": "Dreams", "artist": "Fleetwood Mac", "username": "Ann"}]
    assert songs.request("Bo", "2", "dreams")[1] == "@Bo that song is already in the queue."
    assert songs.store[sr._QUEUE_PATH]["items"][0]["track_id"] == "t1"


def test_request_limits(songs):
    assert songs.request("Ann", "1", "")[1].startswith("@Ann add a song name")
    assert songs.request("Ann", "1", "nothing")[1] == "@Ann No song found for “nothing”."
    assert "longer than 10 minutes" in songs.request("Ann", "1", "long")[1]
    songs.save_settings(allow_explicit=False, blocklist="fleetwood\n")
    assert songs.request("Ann", "1", "rude")[1] == "@Ann explicit songs aren't allowed."
    assert songs.request("Ann", "1", "dreams")[1] == "@Ann that song can't be requested."
    songs.save_settings(blocklist="", per_user_limit=1, cooldown_seconds=30)
    assert songs.request("Ann", "1", "dreams", now=100)[0]
    assert songs.request("Ann", "1", "rude", now=110) == (False, "")  # cooldown: silent
    assert "already have 1" in songs.request("Ann", "1", "rude", now=200)[1]  # checked before asking Spotify
    songs.save_settings(allow_explicit=True)
    songs.fake.queue_ok = (False, "Controlling playback needs Spotify Premium.")
    assert songs.request("Bo", "2", "rude", now=200)[1] == "@Bo Controlling playback needs Spotify Premium."
    assert sr.blocked(track(), "t1") and not sr.blocked(track(), "\n  \n")


def test_track_changes_and_skip_votes(songs, monkeypatch):
    songs.request("Ann", "1", "dreams")
    songs.on_track_changed("other")
    assert songs.current() is None
    songs.on_track_changed("t1")
    assert songs.overlay_state()["title"] == "Dreams" and songs.overlay_state()["username"] == "Ann"
    monkeypatch.setattr(spotify, "spotify_client", SimpleNamespace(spotify_data=SimpleNamespace(track_id="t1")))
    assert songs.vote_skip("Bo", "2", False) == "@Bo skip vote 1/3"
    assert songs.vote_skip("Bo", "2", False) == "@Bo skip vote 1/3"  # one vote per viewer
    assert songs.vote_skip("Mod", "9", True) == "Skipped."
    assert songs.fake.controls == ["next"] and songs.snapshot()["history"][0]["status"] == sr.SKIPPED
    songs.save_settings(skip_votes=0)
    assert songs.vote_skip("Cy", "3", False) == ""


def test_votes_that_come_late_dont_skip_the_next_song(songs, monkeypatch):
    now = [100.0]
    monkeypatch.setattr(sr.time, "monotonic", lambda: now[0])
    monkeypatch.setattr(spotify, "spotify_client", SimpleNamespace(spotify_data=SimpleNamespace(track_id="t1")))
    songs.save_settings(skip_votes=2)
    assert songs.vote_skip("Ann", "1", False) == "@Ann skip vote 1/2"
    assert songs.vote_skip("Bo", "2", False) == "Skipped."
    # Spotify still reports the old song for a moment while more votes arrive.
    assert songs.vote_skip("Cy", "3", False) == "" and songs.vote_skip("Di", "4", False) == ""
    assert songs.fake.controls == ["next"]
    spotify.spotify_client.spotify_data.track_id = "t2"
    assert songs.vote_skip("Cy", "3", False) == "@Cy skip vote 1/2"  # the next song starts at zero
    now[0] += 60
    spotify.spotify_client.spotify_data.track_id = "t1"  # the first song comes back later
    assert songs.vote_skip("Ann", "1", False) == "@Ann skip vote 1/2"


def test_chat_routing_settings_and_controls(songs):
    assert songs.handles("sr") and songs.handles("skip") and not songs.handles("ask")
    songs.save_settings(command="!Song", skip_command="song")
    assert songs.settings.command == "song" and songs.settings.skip_command == "skip"
    reply, name = songs.handle_chat("song", ["dreams"], {"username": "Ann", "user_id": "1"})
    assert name == "song" and "added Dreams" in reply
    songs.save_settings(permission="moderator")
    assert songs.handle_chat("song", ["rude"], {"username": "Bo", "user_id": "2"}) == ("", "song")
    item = songs.snapshot()["queued"][0]
    assert songs.remove(item["id"]) and not songs.remove(item["id"])
    songs.request("Ann", "1", "rude")
    assert songs.control("clear_queue") == {"ok": True, "removed": 1}
    assert songs.control("skip")["ok"] and songs.control("bogus")["ok"] is False
    again = sr.SongRequests(spotify=lambda: songs.fake)
    again.load()
    assert again.settings.command == "song" and again.items


class Resp:
    def __init__(self, status=200, payload=None, text=""):
        self.status_code, self._payload, self.text = status, payload, text
        self.content = b"x" if payload is not None else b""

    def json(self):
        return self._payload


@pytest.fixture
def client(monkeypatch):
    c = spotify.SpotifyClient.__new__(spotify.SpotifyClient)
    c.spotify_data = SpotifyData(refresh_token="r", access_token="a", granted_scopes="")
    c.calls, c.answers = [], []
    monkeypatch.setattr(c, "refresh_token", lambda force=False: True, raising=False)

    def api(method, url, headers=None, data=None, allow_during_auth_cooldown=False, params=None, json_body=None):
        c.calls.append((method, url.replace(spotify.SPOTIFY_API, ""), params))
        return c.answers.pop(0)

    monkeypatch.setattr(c, "_api_request", api, raising=False)
    monkeypatch.setattr(c, "update_field", lambda f, v: setattr(c.spotify_data, f, v), raising=False)
    return c


def test_spotify_control_calls(client):
    item = {"id": "A" * 22, "name": "Song", "artists": [{"name": "Art"}], "duration_ms": 61000, "uri": "spotify:track:x"}
    client.answers = [Resp(200, {"tracks": {"items": [item]}}), Resp(204)]
    ok, msg, info = client.control("queue", "some song")
    assert ok and msg == "Queued Song by Art" and info["duration_s"] == 61
    assert client.calls[0][2]["type"] == "track" and client.calls[1] == ("POST", "/me/player/queue", {"uri": "spotify:track:x"})
    client.answers = [Resp(200, item)]
    assert client.find_track("https://open.spotify.com/track/" + "A" * 22 + "?si=1")[0]["title"] == "Song"
    assert client.calls[-1][1] == "/tracks/" + "A" * 22
    client.answers = [Resp(204)]
    assert client.control("volume", "150%")[2] == {"volume": 100}
    assert client.control("volume", "loud")[0] is False
    client.answers = [Resp(403, text='{"error":{"reason":"PREMIUM_REQUIRED"}}')]
    assert client.control("next")[1] == "Controlling playback needs Spotify Premium."
    client.answers = [Resp(404, text="NO_ACTIVE_DEVICE")]
    assert "isn't playing on any device" in client.control("pause")[1]
    client.answers = [Resp(403, text="Insufficient client scope")]
    assert "Reconnect Spotify" in client.control("play")[1]
    assert client.can_control() is False and client.control("play")[0] is False  # remembered
    assert client.control("dance")[0] is False


def test_connector_action(monkeypatch):
    import asyncio

    from modules import connector_actions as ca
    from modules.connector_core import ActionType

    monkeypatch.setattr(spotify, "spotify_control", lambda op, value="": (op == "queue", "nope", track()))
    act = ca.create_action(ActionType.SPOTIFY_CONTROL, "a", "a", operation="queue", value="{message}")
    results = {}
    assert asyncio.run(act.execute({"action_index": 1, "action_results": results}, {"message": "dreams"}))
    assert results["1"]["title"] == "Dreams"
    act.operation = "next"
    assert asyncio.run(act.execute({}, {})) is False
    from modules.uiwindows import connector_action_schemas as schemas

    assert schemas.summarize("spotify_control", {"operation": "volume", "value": "40"}) == "Set the volume: 40%"


def test_request_and_skip_fire_connector_triggers(songs, monkeypatch):
    from modules import connector_integration

    seen = []
    monkeypatch.setattr(connector_integration, "emit_event", lambda source, et, fields=None: seen.append((et, fields)))
    ok, _ = songs.request("Ann", "1", "dreams", now=100)
    assert ok
    et, fields = seen[-1]
    assert et == "song_request_added" and fields["username"] == "Ann" and fields["position"] == 1
    item = songs.items[-1]
    item["status"] = sr.PLAYING
    songs.skip()
    assert seen[-1] == ("song_request_skipped", {"username": "Ann", "title": item["title"], "artist": item["artist"]})


def test_songs_skipped_before_spotify_reported_them_dont_stay_waiting(songs):
    songs.fake.tracks.update({n: track(n, n.upper(), "Band") for n in ("a", "b", "c", "d")})
    for user, name in (("Ann", "a"), ("Bo", "b"), ("Cy", "c"), ("Di", "d")):
        assert songs.request(user, user, name)[0]
    assert songs.skip()[0] and songs.skip()[0]  # the song before the requests, then A
    assert [i["title"] for i in songs.snapshot()["queued"]] == ["B", "C", "D"]
    songs.on_track_changed("c")  # B was skipped in Spotify itself
    snap = songs.snapshot()
    assert snap["current"]["title"] == "C" and [i["title"] for i in snap["queued"]] == ["D"]
    assert {i["title"]: i["status"] for i in snap["history"]} == {"A": sr.SKIPPED, "B": sr.SKIPPED}
    assert songs.request("Ann", "Ann", "a")[0]  # may be asked for again


def test_a_later_skip_is_for_the_song_that_plays(songs, monkeypatch):
    now = [100.0]
    monkeypatch.setattr(sr.time, "monotonic", lambda: now[0])
    songs.request("Ann", "1", "dreams")
    songs.skip()
    now[0] += 60  # Spotify had nothing to report, so this is the same song again
    songs.skip()
    assert len(songs.snapshot()["queued"]) == 1
    songs.on_track_changed("other")
    songs.skip()
    assert len(songs.snapshot()["queued"]) == 1


def test_a_request_passed_over_by_mistake_still_shows_when_it_plays(songs):
    songs.fake.tracks.update({n: track(n, n.upper(), "Band") for n in ("a", "b")})
    songs.request("Ann", "1", "a")
    songs.request("Bo", "2", "b")
    songs.on_track_changed("b")  # started by hand; A is still in Spotify's queue
    songs.on_track_changed("a")
    assert songs.snapshot()["current"]["username"] == "Ann"
    songs.on_track_changed("x")
    songs.on_track_changed("a")  # the streamer plays it once more: that's no request
    assert songs.current() is None


def test_song_commands_are_kept_off_the_twitch_loop(songs, monkeypatch):
    from modules.chatbot_manager import ChatbotManager

    manager = ChatbotManager.__new__(ChatbotManager)
    manager.commands, manager.events = {}, {}
    monkeypatch.setattr(sr, "_instance", songs)
    may = lambda text: manager.message_may_call_api({"message": text})  # noqa: E731
    assert may("!sr dreams") and may("!SKIP") and not may("!hello") and not may("sr dreams")
    songs.save_settings(enabled=False)
    assert not may("!sr dreams")
    fresh = sr.SongRequests(spotify=lambda: None)
    monkeypatch.setattr(sr, "_instance", fresh)
    assert may("!sr dreams")  # not read yet: reading may be slow too
