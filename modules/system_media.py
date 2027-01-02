# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Now playing from any player on this computer, for the overlays that show Spotify.

Overlays get the same ``spotify_data_update`` as always, so none of them has to know where a song
comes from. ``Settings > Now Playing`` picks the source: Spotify (the account), this computer, or
automatic (Spotify while it plays, otherwise this computer).

* Windows: the system media controls, which nearly every player and browser uses.
* Linux: MPRIS over the session D-Bus, likewise.
* macOS: Apple closed general access in 15.4, so only the Music and Spotify apps, through AppleScript.

A thread reads once a second, and only runs while a source other than Spotify is chosen. The song's
picture is kept in memory and served at ``/now-playing-art/<key>``.
"""

from __future__ import annotations

import base64
import hashlib
import io
import logging
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Callable, Dict, List, NamedTuple, Optional, Tuple

from .hub_safe_lock import HubSafeLock, HubSafeRLock
from .stored_state import StoredState

logger = logging.getLogger(__name__)

SETTINGS_PATH = "NowPlaying/Settings"
SPOTIFY, COMPUTER, AUTO = "spotify", "computer", "auto"
SOURCES = (AUTO, SPOTIFY, COMPUTER)
ART_ROUTE = "/now-playing-art/"
ART_SIZE = 640
ART_AGAIN_SEC = 3.0
MAX_ART_BYTES = 20 * 1024 * 1024
NOTHING = "Nothing playing"  # what Spotify sends too; overlays hide themselves on it

# Parts of the names browsers register with (Windows app ids, MPRIS names). 308046b0af4a39cb is Firefox.
BROWSERS = ("chrome", "chromium", "msedge", "microsoftedge", "firefox", "308046b0af4a39cb", "brave", "opera", "vivaldi", "librewolf",
            "zen", "waterfox", "plasma-browser")


class Track(NamedTuple):
    title: str
    artist: str = ""
    album: str = ""
    position: float = 0.0
    length: float = 0.0
    playing: bool = False
    app: str = ""       # the player's own id
    art: Any = None     # whatever the reader needs to fetch the picture

    @property
    def key(self) -> Tuple[str, str, str, str]:
        return self.app, self.title, self.artist, self.album


class ReaderError(Exception):
    """A readable reason why players can't be read."""


# ---- readers: ``tracks()`` lists the players' songs, ``picture(track)`` gives image bytes or a web address ----


class WindowsReader:
    interval = 1.0

    def __init__(self) -> None:
        try:
            from winrt.runtime import ApartmentType, init_apartment
            from winrt.windows.media.control import (
                GlobalSystemMediaTransportControlsSessionManager as Manager,
                GlobalSystemMediaTransportControlsSessionPlaybackStatus as Status,
            )
        except Exception as exc:
            raise ReaderError("Windows media controls are not available in this installation.") from exc
        import asyncio

        try:
            init_apartment(ApartmentType.MULTI_THREADED)
        except Exception:
            logger.debug("COM was already set up on this thread", exc_info=True)
        self._manager_type, self._playing = Manager, Status.PLAYING
        self._loop = asyncio.new_event_loop()
        self._manager: Any = None

    def _run(self, make: Callable[[], Any]) -> Any:
        import asyncio

        async def go() -> Any:
            return await asyncio.wait_for(asyncio.ensure_future(make()), 5)

        return self._loop.run_until_complete(go())

    def tracks(self) -> List[Track]:
        async def read() -> List[Track]:
            if self._manager is None:
                self._manager = await self._manager_type.request_async()
            current = self._manager.get_current_session()
            first = current.source_app_user_model_id if current else ""
            sessions = sorted(self._manager.get_sessions(), key=lambda s: s.source_app_user_model_id != first)
            found = []
            for session in sessions:
                try:
                    found.append(await self._track(session))
                except Exception:
                    logger.debug("A player could not be read", exc_info=True)
            return found

        return self._run(read)

    async def _track(self, session: Any) -> Track:
        info = await session.try_get_media_properties_async()
        times = session.get_timeline_properties()
        playing = session.get_playback_info().playback_status == self._playing
        position, length = times.position.total_seconds(), (times.end_time - times.start_time).total_seconds()
        if playing and length > 0:
            # Players report their position now and then; the clock has run on since.
            try:
                since = time.time() - times.last_updated_time.timestamp()
            except (OSError, OverflowError, ValueError):
                since = 0.0  # never updated
            if 0.0 < since < length:
                position += since
        return Track(info.title, info.artist or info.album_artist, info.album_title, position, length, playing,
                     session.source_app_user_model_id, info.thumbnail)

    def picture(self, track: Track) -> Any:
        async def read() -> bytes:
            from winrt.windows.storage.streams import Buffer, InputStreamOptions

            stream = await track.art.open_read_async()
            size = min(int(stream.size), MAX_ART_BYTES)
            buffer = Buffer(size)
            await stream.read_async(buffer, size, InputStreamOptions.READ_AHEAD)
            return bytes(memoryview(buffer))

        return self._run(read) if track.art is not None else None

    def close(self) -> None:
        self._manager = None
        self._loop.close()


class LinuxReader:
    interval = 1.0
    PREFIX = "org.mpris.MediaPlayer2."

    def __init__(self) -> None:
        try:
            from jeepney.io.blocking import open_dbus_connection
        except ImportError as exc:
            raise ReaderError("The jeepney package is missing from this installation.") from exc
        try:
            self._bus = open_dbus_connection(bus="SESSION")
        except Exception as exc:
            raise ReaderError("There is no desktop session bus (D-Bus) to ask players on.") from exc

    def _ask(self, message: Any, timeout: float) -> Any:
        from jeepney import MessageType

        reply = self._bus.send_and_get_reply(message, timeout=timeout)
        if reply.header.message_type == MessageType.error:
            raise RuntimeError(str(reply.body))
        return reply.body[0]

    def tracks(self) -> List[Track]:
        from jeepney import DBusAddress, Properties, new_method_call

        bus = DBusAddress("/org/freedesktop/DBus", bus_name="org.freedesktop.DBus", interface="org.freedesktop.DBus")
        found = []
        for name in sorted(self._ask(new_method_call(bus, "ListNames"), 3)):
            # playerctld only repeats another player.
            if not name.startswith(self.PREFIX) or name.endswith(".playerctld"):
                continue
            player = DBusAddress("/org/mpris/MediaPlayer2", bus_name=name, interface="org.mpris.MediaPlayer2.Player")
            try:
                found.append(self.track(name[len(self.PREFIX):], self._ask(Properties(player).get_all(), 0.5)))
            except (RuntimeError, TimeoutError, LookupError, TypeError, ValueError):
                logger.debug("%s did not answer", name, exc_info=True)
        return found

    @staticmethod
    def track(app: str, props: Dict[str, Any]) -> Track:
        """*props*: ``{name: (signature, value)}`` as D-Bus variants arrive."""

        def plain(source: Dict[str, Any], key: str, default: Any = "") -> Any:
            return source[key][1] if key in source else default

        info = plain(props, "Metadata", {})
        artists = plain(info, "xesam:artist", [])
        return Track(str(plain(info, "xesam:title")), ", ".join(map(str, artists)) if isinstance(artists, (list, tuple)) else str(artists),
                     str(plain(info, "xesam:album")), float(plain(props, "Position", 0) or 0) / 1e6,
                     float(plain(info, "mpris:length", 0) or 0) / 1e6, plain(props, "PlaybackStatus") == "Playing", app,
                     str(plain(info, "mpris:artUrl")))

    def picture(self, track: Track) -> Any:
        url = str(track.art or "")
        if url.startswith(("http://", "https://")):
            return url
        if url.startswith("data:"):
            head, _, body = url.partition(",")
            return base64.b64decode(body) if head.endswith(";base64") else urllib.parse.unquote_to_bytes(body)
        path = Path(urllib.request.url2pathname(urllib.parse.urlsplit(url).path)) if url.startswith("file://") else None
        if path is None or not path.is_file() or path.stat().st_size > MAX_ART_BYTES:
            return None
        return path.read_bytes()

    def close(self) -> None:
        self._bus.close()


class MacReader:
    interval = 2.0  # every look starts a small program
    APPS = ("Music", "Spotify")
    # Music gives its length in seconds, Spotify in milliseconds.
    TRACK = """tell application "{app}"
if player state is stopped then return ""
set t to current track
set s to character id 31
return (name of t) & s & (artist of t) & s & (album of t) & s & (player position as text) & s & (duration of t as text) & s & (player state as text)
end tell"""
    MUSIC_ART = """tell application "Music" to set d to raw data of artwork 1 of current track
set f to open for access POSIX file "{path}" with write permission
set eof f to 0
write d to f
close access f"""

    def _script(self, script: str) -> str:
        done = subprocess.run(["osascript", "-e", script], capture_output=True, text=True, encoding="utf-8", timeout=30)
        if done.returncode:
            if "-1743" in done.stderr:  # the user said no, or hasn't been asked yet
                raise ReaderError("Allow Mycelian to control Music or Spotify in System Settings > Privacy & Security > Automation.")
            raise RuntimeError(done.stderr.strip()[:200])
        return done.stdout.rstrip("\n")

    def _running(self) -> List[str]:
        # Asking an app that isn't open would start it.
        return [app for app in self.APPS if subprocess.run(["pgrep", "-x", app], capture_output=True, timeout=10).returncode == 0]

    def tracks(self) -> List[Track]:
        found, refused = [], None
        for app in self._running():
            try:
                track = self.track(app, self._script(self.TRACK.replace("{app}", app)))
            except ReaderError as exc:
                refused = exc
                continue
            except (RuntimeError, ValueError, subprocess.TimeoutExpired):
                logger.debug("%s could not be read", app, exc_info=True)  # between two songs there is no current one
                continue
            if track:
                found.append(track)
        if refused and not found:
            raise refused
        return found

    @staticmethod
    def track(app: str, answer: str) -> Optional[Track]:
        parts = answer.split("\x1f")
        if len(parts) != 6:
            return None

        def number(text: str) -> float:
            return float(text.replace(",", ".") or 0) if text != "missing value" else 0.0  # decimal commas follow the system language

        length = number(parts[4]) / (1000 if app == "Spotify" else 1)
        return Track(parts[0], parts[1], parts[2], number(parts[3]), length, parts[5] == "playing", app)

    def picture(self, track: Track) -> Any:
        if track.app == "Spotify":
            return self._script('tell application "Spotify" to return artwork url of current track') or None
        with tempfile.TemporaryDirectory(prefix="mycelian_art_") as folder:
            path = Path(folder) / "art"
            self._script(self.MUSIC_ART.replace("{path}", str(path)))
            return path.read_bytes()

    def close(self) -> None:
        pass


def make_reader() -> Any:
    if sys.platform == "win32":
        return WindowsReader()
    if sys.platform == "darwin":
        return MacReader()
    return LinuxReader()


# ---- which song counts, and what overlays get ----


def is_browser(app: str) -> bool:
    return any(part in app.lower() for part in BROWSERS)


def same_song(a: Optional[Tuple[str, str]], b: Optional[Tuple[str, str]]) -> bool:
    """Whether two (title, artist) name one song: one source lists every artist, another only the first."""
    if not a or not b:
        return False
    (title, artist), (title_b, artist_b) = (tuple(part.strip().casefold() for part in song) for song in (a, b))
    return title == title_b and (artist in artist_b or artist_b in artist)


def choose(tracks: List[Track], skip_browsers: bool = False, last_app: str = "") -> Optional[Track]:
    """The song to show: one that is playing, from the same player as before when there are several."""
    usable = [t for t in tracks if t.title.strip() and not (skip_browsers and is_browser(t.app))]
    usable.sort(key=lambda t: (not t.playing, t.app != last_app))  # keeps the reader's order otherwise
    return usable[0] if usable else None


def clean_settings(raw: Any) -> Dict[str, Any]:
    raw = raw if isinstance(raw, dict) else {}
    source = raw.get("source")
    # Spotify until the user chooses: a video's title from a browser must never surprise anyone on stream.
    return {"source": source if source in SOURCES else SPOTIFY, "skip_browsers": bool(raw.get("skip_browsers", False))}


def shrink_picture(data: bytes) -> bytes:
    """A JPEG no bigger than an overlay needs. Raises when *data* is no picture."""
    from PIL import Image

    with Image.open(io.BytesIO(data)) as image:
        image.thumbnail((ART_SIZE, ART_SIZE))
        out = io.BytesIO()
        image.convert("RGB").save(out, "JPEG", quality=88)
    return out.getvalue()


def _clock(seconds: float) -> str:
    minutes, rest = divmod(int(max(0.0, seconds)), 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours}:{minutes:02d}:{rest:02d}" if hours else f"{minutes}:{rest:02d}"


class SystemMedia(StoredState):
    stored_name = "Now playing"
    stored_paths = (SETTINGS_PATH,)

    def __init__(self, reader: Callable[[], Any] = make_reader, clock: Callable[[], float] = time.monotonic) -> None:
        self._make_reader = reader
        self._clock = clock
        self._lock = HubSafeRLock()
        self._settings: Dict[str, Any] = clean_settings(None)
        self._thread: Optional[threading.Thread] = None
        self._stop = threading.Event()
        self._track: Optional[Track] = None
        self._read_at = 0.0
        self._art = ("", b"", "")  # (key, JPEG, web address)
        self._art_again = 0.0  # when a new song's picture is read once more
        self._song: Any = None  # the last one of ours that played
        self._sent_ours = False
        self.problem = ""

    # -- settings ---------------------------------------------------------------------------

    def settings(self) -> Dict[str, Any]:
        self._read_stored()
        with self._lock:
            return dict(self._settings)

    def _apply_stored(self, data: Any) -> None:
        self._settings = clean_settings(data)

    def _recovered(self) -> None:
        self.apply()

    def save_settings(self, **changes: Any) -> bool:
        from . import database_manager

        clean = clean_settings({**self.settings(), **changes})
        if not self._may_save():
            return False
        try:
            if not database_manager.set_data(SETTINGS_PATH, clean):
                return False
        except Exception:
            logger.warning("The now playing settings could not be saved", exc_info=True)
            return False
        with self._lock:
            self._settings = clean
        self.apply()
        self._send(self.payload())
        return True

    @property
    def source(self) -> str:
        return self.settings()["source"]

    # -- the thread -------------------------------------------------------------------------

    def apply(self) -> None:
        """Start or stop reading, as the settings ask."""
        if self.source == SPOTIFY:
            self.stop()
            return
        with self._lock:
            if self._thread is not None and self._thread.is_alive() and not self._stop.is_set():
                return
            self._stop = threading.Event()
            self._thread = threading.Thread(target=self._work, args=(self._stop,), name="SystemMedia", daemon=True)
            self._thread.start()

    def stop(self, join_timeout: float = 0.0) -> None:
        with self._lock:
            thread, self._thread = self._thread, None
            self._stop.set()
            self._track, self.problem, self._song = None, "", None
        if join_timeout and thread is not None and thread is not threading.current_thread():
            thread.join(join_timeout)

    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def _work(self, stop: threading.Event) -> None:
        reader, wait = None, 1.0
        try:
            while not stop.is_set():
                try:
                    if reader is None:
                        reader = self._make_reader()
                    self.look(reader, stop)
                    self._note("")
                    wait = reader.interval
                except Exception as exc:
                    if stop.is_set():
                        break
                    self._note(str(exc) if isinstance(exc, ReaderError) else "Your players can't be read right now.", exc)
                    with self._lock:
                        self._track = None
                    self._close(reader)
                    reader, wait = None, 15.0
                self.push()
                stop.wait(wait)
        finally:
            self._close(reader)

    def _note(self, problem: str, exc: Optional[BaseException] = None) -> None:
        if problem and problem != self.problem:
            logger.warning("Now playing from this computer: %s", problem, exc_info=None if isinstance(exc, ReaderError) else exc)
        self.problem = problem

    @staticmethod
    def _close(reader: Any) -> None:
        try:
            if reader is not None:
                reader.close()
        except Exception:
            logger.debug("Closing the media reader failed", exc_info=True)

    def look(self, reader: Any, stop: Optional[threading.Event] = None) -> None:
        """Read the players once."""
        with self._lock:
            last = self._track
        track = choose(reader.tracks(), self.settings()["skip_browsers"], last.app if last else "")
        read_at = self._clock()
        if track is not None:
            # Players often publish the picture a moment after the title: a missing one is asked for
            # again, and a new song's is read once more in case it was still the song before.
            new = last is None or last.key != track.key
            other = last is not None and isinstance(track.art, str) and track.art != last.art
            again = bool(self._art_again) and read_at >= self._art_again
            if new:
                self._art_again = read_at + ART_AGAIN_SEC
            elif again:
                self._art_again = 0.0
            if new or other or not self._art[0]:
                self._art = self._fetch_art(reader, track)
            elif again:
                found = self._fetch_art(reader, track)
                self._art = found if found[0] else self._art
        with self._lock:
            if stop is None or not stop.is_set():
                self._track, self._read_at = track, read_at

    def _fetch_art(self, reader: Any, track: Track) -> Tuple[str, bytes, str]:
        try:
            art = reader.picture(track)
            if isinstance(art, str) and art.startswith(("http://", "https://")):
                return art, b"", art
            if art:
                data = shrink_picture(art)
                key = hashlib.sha256(data).hexdigest()[:20]
                return key, data, ART_ROUTE + key
        except Exception:
            logger.debug("No picture for %s", track.title, exc_info=True)
        return "", b"", ""

    def art(self, key: str) -> bytes:
        """The current song's picture for the web server, b"" when *key* is an older one."""
        have, data, _url = self._art
        return data if key and key == have else b""

    # -- what overlays get ------------------------------------------------------------------

    def own_payload(self) -> Optional[Dict[str, Any]]:
        """This computer's song in the shape of a Spotify update, None when no player has one."""
        with self._lock:
            track, read_at = self._track, self._read_at
        if track is None:
            return None
        position = track.position + (self._clock() - read_at if track.playing else 0.0)
        if track.length > 0:
            position = min(position, track.length)
        return {
            "track_name": track.title, "artist_name": track.artist, "album_name": track.album, "album_image_url": self._art[2],
            "current_tracktime": _clock(position), "track_length": _clock(track.length),
            "current_tracktime_seconds": round(position, 3), "track_length_seconds": track.length, "is_playing": track.playing,
            "progress_percentage": position / track.length * 100 if track.length > 0 else 0, "connection_status": "Connected",
        }

    def payload(self) -> Dict[str, Any]:
        """The song overlays show now, from whichever source counts."""
        return self._pick()[0]

    def _pick(self) -> Tuple[Dict[str, Any], bool]:
        """(the update, whether it is this computer's song)."""
        from . import spotify
        from .dataobjects import state_manager

        source = self.source
        theirs = spotify.public_spotify_payload(state_manager.get_spotify_data())
        if source == SPOTIFY or (source == AUTO and theirs["is_playing"] and getattr(spotify.spotify_client, "is_authenticated", False)):
            return theirs, False
        own = self.own_payload()
        if own is not None:
            return own, True
        nothing = {"track_name": NOTHING, "artist_name": NOTHING, "connection_status": "Connected"}
        return {**spotify.public_spotify_payload(None), **nothing}, source == COMPUTER

    def push(self) -> None:
        """Send this computer's song on while it plays (and once when it stops), and tell connectors when it changed."""
        data, ours = self._pick()
        playing = ours and data["is_playing"]
        if playing or self._sent_ours:
            self._send(data)
        self._sent_ours = playing
        if not ours and data["is_playing"]:  # Spotify announces its own songs; know it when it becomes ours
            self._song = (data["track_name"], data["artist_name"])
        if playing:
            song = (data["track_name"], data["artist_name"])
            before, self._song = self._song, song
            if before is not None and not same_song(before, song):
                self._emit_song_changed(data)

    @staticmethod
    def _emit_song_changed(data: Dict[str, Any]) -> None:
        from . import spotify

        spotify.SpotifyClient._emit_song_changed(data["track_name"], data["artist_name"], data["album_name"], "", data["track_length"],
                                                 data["album_image_url"], "")

    @staticmethod
    def _send(data: Dict[str, Any]) -> None:
        try:
            from . import web_engine

            if web_engine.web_engine_instance:
                web_engine.web_engine_instance.safe_emit("spotify_data_update", data)
        except Exception:
            logger.debug("Now playing could not be sent", exc_info=True)


_media: Optional[SystemMedia] = None
_media_lock = HubSafeLock()


def get_system_media() -> SystemMedia:
    global _media
    with _media_lock:
        if _media is None:
            _media = SystemMedia()
        return _media


def start_system_media() -> None:
    get_system_media().apply()


def stop_system_media(join_timeout: float = 2.0) -> None:
    if _media is not None:
        _media.stop(join_timeout)
