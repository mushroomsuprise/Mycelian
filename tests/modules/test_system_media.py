# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Now playing from any player (modules/system_media.py): choosing, the update for overlays, the readers."""

from __future__ import annotations

import datetime
import io
import subprocess
import sys
import threading
import time
from pathlib import Path
from types import ModuleType, SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from modules import database_manager, spotify, system_media as sm, web_engine  # noqa: E402
from modules.dataobjects import state_manager  # noqa: E402

T = sm.Track


def png(color="red"):
    from PIL import Image

    out = io.BytesIO()
    Image.new("RGBA", (900, 900), color).save(out, "PNG")
    return out.getvalue()


class Reader:
    interval = 0.01

    def __init__(self, *tracks, art=None):
        self.list, self.pictures, self.asked, self.closed = list(tracks), art, 0, False

    def tracks(self):
        if isinstance(self.list, Exception):
            raise self.list
        return self.list

    def picture(self, track):
        self.asked += 1
        if isinstance(self.pictures, Exception):
            raise self.pictures
        return self.pictures

    def close(self):
        self.closed = True


@pytest.fixture
def env(monkeypatch):
    docs, sent, songs, now = {}, [], [], [100.0]
    monkeypatch.setattr(database_manager, "get_data_checked", lambda path: (docs.get(path), True))
    monkeypatch.setattr(database_manager, "set_data", lambda path, data: docs.update({path: data}) or True)
    monkeypatch.setattr(web_engine, "web_engine_instance", SimpleNamespace(safe_emit=lambda e, d, **k: sent.append(d)))
    monkeypatch.setattr(spotify.SpotifyClient, "_emit_song_changed", staticmethod(lambda *a: songs.append(a[:2])))
    account = SimpleNamespace(track_name="Theirs", artist_name="Spotify", is_playing=False, connection_status="Connected")
    monkeypatch.setattr(state_manager, "get_spotify_data", lambda: account)
    monkeypatch.setattr(spotify, "spotify_client", SimpleNamespace(is_authenticated=True))

    def build(source=sm.COMPUTER, reader=None, **settings):
        docs[sm.SETTINGS_PATH] = {"source": source, **settings}
        return sm.SystemMedia(lambda: reader, clock=lambda: now[0])

    return SimpleNamespace(build=build, docs=docs, sent=sent, songs=songs, now=now, account=account)


def test_choosing_a_song():
    video, paused, song = T("Cat video", playing=True, app="Chrome"), T("Old", app="tidal"), T("New", playing=True, app="vlc")
    assert sm.choose([]) is None and sm.choose([T(" ", playing=True)]) is None
    assert sm.choose([paused, video, song]) is video
    assert sm.choose([paused, video, song], skip_browsers=True) is song
    assert sm.choose([video, song], last_app="vlc") is song, "stays with the player it showed before"
    assert sm.choose([paused, video], skip_browsers=True) is paused
    assert all(map(sm.is_browser, ("308046B0AF4A39CB", "MSEdge", "chromium.instance12", "firefox.instance_1_9")))
    assert not any(map(sm.is_browser, ("SpotifyAB.SpotifyMusic", "vlc", "AppleInc.AppleMusicWin", "")))


def test_settings_start_at_spotify_and_bad_ones_are_cleaned(env, monkeypatch):
    assert sm.clean_settings(None) == {"source": "spotify", "skip_browsers": False} == sm.clean_settings({"source": "winamp"})
    media = env.build(sm.AUTO)
    assert media.source == "auto"
    monkeypatch.setattr(database_manager, "get_data_checked", lambda path: (None, False))
    assert sm.SystemMedia().source == "spotify"


def test_the_update_has_exactly_the_fields_of_a_spotify_update(env):
    media = env.build(reader=None)
    media.look(Reader(T("Resonance", "HOME", "Odyssey", 60, 212, True, "tidal"), art=png()))
    env.now[0] += 2.5
    data = media.payload()
    assert set(data) == set(spotify.public_spotify_payload(None))
    assert (data["track_name"], data["artist_name"], data["album_name"], data["is_playing"]) == ("Resonance", "HOME", "Odyssey", True)
    assert (data["current_tracktime"], data["track_length"], data["current_tracktime_seconds"]) == ("1:02", "3:32", 62.5)
    assert data["progress_percentage"] == pytest.approx(62.5 / 212 * 100)
    env.now[0] += 1000
    assert media.payload()["progress_percentage"] == 100
    media.look(Reader(T("Live radio", playing=True)))
    assert media.payload()["progress_percentage"] == 0 and media.payload()["track_length"] == "0:00"


def test_the_picture_is_shrunk_served_and_asked_for_until_it_is_there(env):
    from PIL import Image

    media = env.build()
    reader = Reader(T("A", playing=True))
    media.look(reader)
    media.look(reader)
    assert reader.asked == 2 and media.payload()["album_image_url"] == ""
    reader.pictures = png()
    media.look(reader)
    media.look(reader)
    assert reader.asked == 3
    url = media.payload()["album_image_url"]
    data = media.art(url[len(sm.ART_ROUTE):])
    assert url.startswith("/now-playing-art/") and Image.open(io.BytesIO(data)).size == (640, 640)
    assert media.art("") == b"" == media.art("other")
    reader.list, reader.pictures = [T("B", playing=True)], b"not a picture"
    media.look(reader)
    assert media.payload()["album_image_url"] == "", "never the picture of the song before"
    reader.list, reader.pictures = [T("C", playing=True)], "https://i.scdn.co/x"
    media.look(reader)
    assert media.payload()["album_image_url"] == "https://i.scdn.co/x"


def test_a_picture_that_comes_after_the_title_replaces_the_old_one(env):
    reader = Reader(T("A", playing=True, art="https://a"))
    reader.picture = lambda track: track.art
    media = env.build(reader=reader)
    media.look(reader)
    for art in ("https://a", "https://b"):  # the title changes first
        reader.list = [T("B", playing=True, art=art)]
        media.look(reader)
    assert media.own_payload()["album_image_url"] == "https://b"

    # Where the picture is no address, it is read once more a few seconds into the song.
    reader = Reader(T("A", playing=True), art=png("red"))
    media = env.build(reader=reader)
    media.look(reader)
    first = media.own_payload()["album_image_url"]
    reader.list = [T("B", playing=True)]
    media.look(reader)
    assert media.own_payload()["album_image_url"] == first
    reader.pictures = png("blue")
    env.now[0] += sm.ART_AGAIN_SEC
    media.look(reader)
    assert media.own_payload()["album_image_url"] != first
    asked = reader.asked
    env.now[0] += 60
    media.look(reader)
    assert reader.asked == asked


def test_a_song_the_spotify_account_announced_is_not_announced_again(env):
    reader = Reader(T("Old", "X", playing=True))
    media = env.build(sm.AUTO, reader)
    media.look(reader)
    media.push()
    env.account.is_playing = True
    media.push()
    env.account.is_playing = False
    reader.list = [T("Theirs", "Spotify", playing=True)]
    media.look(reader)
    media.push()
    assert env.songs == []


def test_which_source_counts(env):
    song = Reader(T("Mine", playing=True))
    auto = env.build(sm.AUTO)
    auto.look(song)
    assert auto.payload()["track_name"] == "Mine"
    env.account.is_playing = True
    assert auto.payload()["track_name"] == "Theirs"
    spotify.spotify_client.is_authenticated = False
    assert auto.payload()["track_name"] == "Mine", "a song left over from the last session doesn't count"
    mine = env.build(sm.COMPUTER)
    assert (mine.payload()["track_name"], mine.payload()["is_playing"]) == ("Nothing playing", False)
    theirs = env.build(sm.SPOTIFY)
    theirs.look(song)
    assert theirs.payload()["track_name"] == "Theirs"


def test_overlays_hear_about_a_stop_once_and_connectors_about_new_songs(env):
    media, reader = env.build(), Reader(T("A", "x", playing=True))

    def step(*tracks):
        reader.list = list(tracks)
        media.look(reader)
        media.push()
        return [d["track_name"] for d in env.sent]

    step(T("A", "x", playing=True))
    assert env.songs == [], "the first song seen isn't a change"
    assert step(T("B", "x", playing=True)) == ["A", "B"] and env.songs == [("B", "x")]
    step(T("B", "x"))
    step(T("B", "x"))
    assert step() == ["A", "B", "B"] and env.sent[-1]["is_playing"] is False
    step(T("B", "x", playing=True))
    assert env.songs == [("B", "x")]


def test_the_thread_only_runs_when_it_is_needed_and_reports_problems(env):
    reader = Reader(T("A", playing=True))
    media = env.build(sm.SPOTIFY, reader)
    media.apply()
    assert not media.running

    def until(check):
        end = time.time() + 5
        while time.time() < end and not check():
            time.sleep(0.01)
        return check()

    assert media.save_settings(source=sm.COMPUTER) and env.docs[sm.SETTINGS_PATH]["source"] == "computer"
    assert until(lambda: env.sent and env.sent[-1]["track_name"] == "A") and media.running
    reader.list = sm.ReaderError("No bus")
    assert until(lambda: media.problem == "No bus") and reader.closed
    assert until(lambda: media.payload()["track_name"] == "Nothing playing")
    thread = media._thread
    media.save_settings(source=sm.SPOTIFY)
    thread.join(5)
    assert not thread.is_alive() and not media.running and media.problem == ""
    assert threading.active_count() >= 1


def test_the_spotify_account_stays_quiet_when_this_computer_is_the_source(env, monkeypatch):
    client = spotify.SpotifyClient.__new__(spotify.SpotifyClient)
    client.spotify_data = env.account
    for source, sends in ((sm.SPOTIFY, 1), (sm.AUTO, 1), (sm.COMPUTER, 0)):
        env.sent.clear()
        monkeypatch.setattr(sm, "_media", env.build(source))
        client.send_websocket_data()
        assert len(env.sent) == sends, source


# ---- readers ----


def test_mpris_answers():
    props = {"PlaybackStatus": ("s", "Playing"), "Position": ("x", 61_500_000), "Metadata": ("a{sv}", {
        "xesam:title": ("s", "Song"), "xesam:artist": ("as", ["A", "B"]), "xesam:album": ("s", "LP"),
        "mpris:length": ("x", 180_000_000), "mpris:artUrl": ("s", "file:///tmp/a%20b.png")})}
    track = sm.LinuxReader.track("vlc", props)
    assert track == T("Song", "A, B", "LP", 61.5, 180.0, True, "vlc", "file:///tmp/a%20b.png")
    assert sm.LinuxReader.track("x", {}) == T("", app="x", art="")


def test_mpris_pictures(tmp_path):
    reader = sm.LinuxReader.__new__(sm.LinuxReader)
    picture = tmp_path / "a b.png"
    picture.write_bytes(b"img")
    assert reader.picture(T("s", art=picture.as_uri())) == b"img"
    assert reader.picture(T("s", art="https://x/y")) == "https://x/y"
    assert reader.picture(T("s", art="data:image/png;base64,aW1n")) == b"img"
    assert reader.picture(T("s", art="")) is None and reader.picture(T("s", art=(tmp_path / "gone").as_uri())) is None


def test_the_mac_apps(monkeypatch):
    reader, ran = sm.MacReader(), []
    answers = {"Music": (0, "Song\x1fMe\x1fLP\x1f61,5\x1f180,25\x1fplaying\n", "")}

    def fake(args, **kwargs):
        ran.append(args)
        if args[0] == "pgrep":
            return SimpleNamespace(returncode=0 if args[2] in answers else 1)
        code, out, err = next(a for app, a in answers.items() if f'"{app}"' in args[2])
        return SimpleNamespace(returncode=code, stdout=out, stderr=err)

    monkeypatch.setattr(subprocess, "run", fake)
    assert reader.tracks() == [T("Song", "Me", "LP", 61.5, 180.25, True, "Music")]
    assert not any("Spotify" in a[2] for a in ran if a[0] == "osascript"), "an app that isn't open is never started"
    answers["Spotify"] = (0, "Tune\x1fYou\x1f\x1f3.0\x1f200000\x1fpaused\n", "")
    assert reader.tracks()[1] == T("Tune", "You", "", 3.0, 200.0, False, "Spotify")
    answers["Music"] = (1, "", "execution error: Not authorized to send Apple events to Music. (-1743)")
    assert [t.app for t in reader.tracks()] == ["Spotify"]
    del answers["Spotify"]
    with pytest.raises(sm.ReaderError, match="Automation"):
        reader.tracks()
    answers["Music"] = (0, "\n", "")
    assert reader.tracks() == []


def test_the_windows_media_controls(monkeypatch):
    async def value(v):
        return v

    def session(app, title, status, position=10, updated=5.0):
        info = SimpleNamespace(title=title, artist="", album_artist="Band", album_title="LP", thumbnail=None)
        second = datetime.timedelta(seconds=1)
        at = datetime.datetime.now(datetime.timezone.utc) - second * updated if updated is not None else datetime.datetime(
            1601, 1, 1, tzinfo=datetime.timezone.utc)
        return SimpleNamespace(
            source_app_user_model_id=app, try_get_media_properties_async=lambda: value(info),
            get_timeline_properties=lambda: SimpleNamespace(position=second * position, start_time=second * 0, end_time=second * 200,
                                                            last_updated_time=at),
            get_playback_info=lambda: SimpleNamespace(playback_status=status))

    def broken():
        raise OSError("gone")

    sessions = [session("Chrome", "Video", 4, updated=None), session("tidal", "Song", 4), session("vlc", "Off", 5),
                SimpleNamespace(source_app_user_model_id="bad", try_get_media_properties_async=broken)]
    manager = SimpleNamespace(get_current_session=lambda: sessions[1], get_sessions=lambda: sessions)
    runtime, control = ModuleType("winrt.runtime"), ModuleType("winrt.windows.media.control")
    runtime.ApartmentType, runtime.init_apartment = SimpleNamespace(MULTI_THREADED=1), lambda kind: None
    control.GlobalSystemMediaTransportControlsSessionManager = SimpleNamespace(request_async=lambda: value(manager))
    control.GlobalSystemMediaTransportControlsSessionPlaybackStatus = SimpleNamespace(PLAYING=4)
    for name in ("winrt", "winrt.windows", "winrt.windows.media"):
        monkeypatch.setitem(sys.modules, name, ModuleType(name))
    monkeypatch.setitem(sys.modules, "winrt.runtime", runtime)
    monkeypatch.setitem(sys.modules, "winrt.windows.media.control", control)
    reader = sm.WindowsReader()
    try:
        song, video, off = reader.tracks()
        assert (song.title, song.artist, song.album, song.length, song.playing, song.app) == ("Song", "Band", "LP", 200.0, True, "tidal")
        assert song.position == pytest.approx(15, abs=1), "the clock has run on since the player last said"
        assert video.position == 10 and (off.position, off.playing) == (10, False)
        assert reader.picture(song) is None
    finally:
        reader.close()


def test_a_missing_package_is_a_readable_problem(monkeypatch):
    monkeypatch.setitem(sys.modules, "jeepney.io.blocking", None)
    monkeypatch.setitem(sys.modules, "winrt.runtime", None)
    for reader in (sm.LinuxReader, sm.WindowsReader):
        with pytest.raises(sm.ReaderError):
            reader()


def test_a_song_from_both_sources_is_announced_once(monkeypatch):
    from modules import connector_integration, song_requests

    fired = []
    monkeypatch.setattr(connector_integration, "emit_event", lambda s, e, f=None: fired.append((f["track_name"], f["track_id"])))
    monkeypatch.setattr(spotify, "_last_announced", (("", ""), 0.0))
    clock = [1000.0]
    monkeypatch.setattr(spotify.time, "monotonic", lambda: clock[0])
    here = {"track_name": "Two", "artist_name": "Band, Guest", "album_name": "", "track_length": "3:00", "album_image_url": ""}
    sm.SystemMedia._emit_song_changed(here)  # this computer's player, while Spotify's poll still says "paused"

    def poll(name, track_id):
        client.get_current_playback = lambda: {
            "progress_ms": 0, "is_playing": True,
            "item": {"id": track_id, "name": name, "artists": [{"name": "Band"}], "duration_ms": 1000, "album": {}}}
        client.update_playback_data()

    client = spotify.SpotifyClient.__new__(spotify.SpotifyClient)
    client.last_track_id, client.update_field = "1", lambda *a: None
    monkeypatch.setattr(song_requests, "_instance", SimpleNamespace(on_track_changed=lambda t: None))
    monkeypatch.setattr(sm, "_media", SimpleNamespace(source=sm.AUTO))
    poll("Two", "2")
    assert fired == [("Two", "")]
    poll("Three", "3")
    poll("Two", "2")
    assert fired[1:] == [("Three", "3"), ("Two", "2")]  # played again: that is a change


def test_same_song_with_more_or_fewer_artists():
    assert sm.same_song(("Two", "Band"), ("two ", "Band, Guest")) and sm.same_song(("Two", ""), ("Two", "Band"))
    assert not sm.same_song(("Two", "Band"), ("Two", "Other")) and not sm.same_song(None, ("Two", "Band"))
