# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Spotify song requests from chat: ``!sr <song or link>`` and ``!skip`` votes.

* ``!sr`` finds the track (a Spotify link, or the best search match), checks the limits
  (length, blocked words/artists/tracks, explicit songs, one viewer's waiting songs,
  duplicates, cooldown) and adds it to Spotify's queue. Needs Spotify Premium and a
  Spotify sign-in that allows playback control.
* ``!skip``: mods (and the broadcaster) skip at once; viewers vote, and the song skips
  when enough votes come in.
* Requests are tracked here so overlays can show who asked for what: a request becomes
  *playing* when Spotify starts it (the now-playing poll calls :meth:`on_track_changed`)
  and *played* when the next song starts.

Overlays get ``song_requests_update`` (:meth:`SongRequests.overlay_state`) and can ask
with ``song_requests_request_state``. Settings: ``Chatbot/SongRequests/settings``;
the list: ``Chatbot/SongRequests/queue``.
"""

from __future__ import annotations

import logging
import time
import uuid
from dataclasses import asdict, dataclass
from typing import Any, Callable, Dict, List, Optional, Tuple

from .broadcast import fire_connector, send_to_overlays
from .coerce import dataclass_from, fill_placeholders
from .hub_safe_lock import HubSafeLock, HubSafeRLock
from .stored_state import StoredState

logger = logging.getLogger(__name__)

_SETTINGS_PATH = "Chatbot/SongRequests/settings"
_QUEUE_PATH = "Chatbot/SongRequests/queue"
_HISTORY_KEEP = 50
_UPCOMING_SHOWN = 5
_SKIP_SETTLES_S = 15.0  # Spotify can take this long to report the song after a skip
_PASSED_OVER_S = 900.0  # a request taken for skipped still counts when it plays within this time

QUEUED, PLAYING, PLAYED, SKIPPED, REMOVED = "queued", "playing", "played", "skipped", "removed"


OPS = ("skip", "clear_queue")


@dataclass
class SongRequestSettings:
    enabled: bool = False
    command: str = "sr"
    skip_command: str = "skip"
    permission: str = "everyone"
    per_user_limit: int = 2            # songs one viewer may have waiting (0 = no limit)
    cooldown_seconds: int = 30         # per viewer
    max_duration_s: int = 600          # longest song allowed (0 = any)
    allow_explicit: bool = True
    blocklist: str = ""                # one per line: words in the title/artist, or track links/IDs
    skip_votes: int = 3                # viewer votes to skip (0 = only mods can skip)
    reply_added: str = "@{username} added {title} by {artist} (#{position} in line)"
    reply_error: str = "@{username} {reason}"


def _clean_command(value: Any, default: str) -> str:
    text = str(value or "").strip().lstrip("!").split()
    return text[0].lower() if text else default


def blocked(track: Dict[str, Any], blocklist: str) -> bool:
    """True when the title, artist or track ID matches a blocklist line (case-insensitive)."""
    haystack = f"{track.get('title', '')} {track.get('artist', '')}".casefold()
    tid = str(track.get("id") or "")
    for raw in str(blocklist or "").splitlines():
        entry = raw.strip()
        if not entry:
            continue
        if tid and tid in entry:
            return True
        if entry.casefold() in haystack:
            return True
    return False


class SongRequests(StoredState):
    stored_name = "Song requests"
    stored_paths = (_SETTINGS_PATH, _QUEUE_PATH)

    def __init__(self, spotify: Optional[Callable[[], Any]] = None) -> None:
        self._lock = HubSafeRLock()
        self.settings = SongRequestSettings()
        self.items: List[Dict[str, Any]] = []
        self._last_request: Dict[str, float] = {}
        self._skip_votes: Dict[str, set] = {}  # track id -> voter keys
        self._voted_out: Tuple[str, float] = ("", 0.0)  # the song chat skipped last, and when
        self._skipped_at = 0.0  # when the last skip was sent, 0 once Spotify has reported the next song
        self._listeners: List[Callable[[], None]] = []
        self.version = 0
        self._spotify = spotify

    # -- Spotify ---------------------------------------------------------------------

    def spotify(self) -> Any:
        if self._spotify is not None:
            return self._spotify()
        from . import spotify

        if not spotify.spotify_client:
            spotify.initialize_spotify()
        return spotify.spotify_client

    # -- storage -----------------------------------------------------------------------

    def load(self) -> None:
        self._read_stored()

    def _apply_stored(self, settings: Any, queue: Any) -> None:
        if isinstance(settings, dict):
            self.settings = dataclass_from(SongRequestSettings, settings)
            self._tidy_settings()
        if isinstance(queue, dict):
            items = [i for i in queue.get("items") or [] if isinstance(i, dict) and i.get("id")]
            self.items = self._with_unsaved(items, self.items, "id")

    def _recovered(self) -> None:
        with self._lock:
            self._save_queue()
        self._changed()

    def _tidy_settings(self) -> None:
        s = self.settings
        s.command = _clean_command(s.command, "sr")
        s.skip_command = _clean_command(s.skip_command, "skip")
        if s.skip_command == s.command:
            s.skip_command = "skip" if s.command != "skip" else "srskip"

    def _save_queue(self) -> None:
        if not self._may_save():
            return
        try:
            from . import database_manager

            database_manager.set_data(_QUEUE_PATH, {"items": self.items})
        except Exception:
            logger.warning("Could not save the song request list", exc_info=True)

    def save_settings(self, **updates: Any) -> bool:
        with self._lock:
            self.load()
            if not self._may_save():
                return False
            data = asdict(self.settings)
            data.update({k: v for k, v in updates.items() if k in data})
            self.settings = SongRequestSettings(**data)
            self._tidy_settings()
            try:
                from . import database_manager

                ok = bool(database_manager.set_data(_SETTINGS_PATH, asdict(self.settings)))
            except Exception:
                logger.error("Could not save song request settings", exc_info=True)
                ok = False
        self._changed(emit=False)
        return ok

    # -- listeners / overlay -------------------------------------------------------------

    def add_listener(self, callback: Callable[[], None]) -> None:
        if callback not in self._listeners:
            self._listeners.append(callback)

    def remove_listener(self, callback: Callable[[], None]) -> None:
        if callback in self._listeners:
            self._listeners.remove(callback)

    def _changed(self, emit: bool = True) -> None:
        self.version += 1
        if emit:
            self._emit()
        for callback in list(self._listeners):
            try:
                callback()
            except Exception:
                logger.debug("song request listener failed", exc_info=True)

    def _emit(self) -> None:
        send_to_overlays("song_requests_update", self.overlay_state)

    def _by_status(self, status: str) -> List[Dict[str, Any]]:
        return [i for i in self.items if i.get("status") == status]

    def current(self) -> Optional[Dict[str, Any]]:
        return next(iter(self._by_status(PLAYING)), None)

    def snapshot(self) -> Dict[str, Any]:
        with self._lock:
            self.load()
            cur = self.current()
            return {
                "current": dict(cur) if cur else None,
                "queued": [dict(i) for i in self._by_status(QUEUED)],
                "history": [dict(i) for i in self.items if i.get("status") in (PLAYED, SKIPPED, REMOVED)][-20:][::-1],
            }

    def overlay_state(self) -> Dict[str, Any]:
        with self._lock:
            self.load()
            cur = self.current()
            queued = self._by_status(QUEUED)

            def row(i: Dict[str, Any]) -> Dict[str, Any]:
                return {"title": i.get("title", ""), "artist": i.get("artist", ""), "username": i.get("username", "")}

            return {
                "playing": bool(cur),
                "title": cur.get("title", "") if cur else "",
                "artist": cur.get("artist", "") if cur else "",
                "username": cur.get("username", "") if cur else "",
                "queued": len(queued),
                "upcoming": [row(i) for i in queued[:_UPCOMING_SHOWN]],
                "enabled": bool(self.settings.enabled),
                "command": self.settings.command,
            }

    # -- chat ------------------------------------------------------------------------------

    def may_handle(self, command_name: str) -> bool:
        """``handles`` without waiting for a lock or the database; True while the settings aren't read yet."""
        s = self.settings
        return not self._loaded or (bool(s.enabled) and command_name in (s.command, s.skip_command))

    def handles(self, command_name: str) -> bool:
        self.load()
        s = self.settings
        return bool(s.enabled) and command_name in (s.command, s.skip_command)

    def handle_chat(self, command_name: str, arguments: List[str], message_data: Dict[str, Any]) -> Tuple[str, str]:
        from .chatbot_core import permission_allows

        username = str(message_data.get("username") or message_data.get("display_name") or "someone")
        user_id = str(message_data.get("user_id") or message_data.get("userid") or "")
        if command_name == self.settings.skip_command:
            return self.vote_skip(username, user_id, permission_allows("moderator", message_data)), command_name
        if not permission_allows(self.settings.permission, message_data):
            return "", command_name
        ok, reply = self.request(username, user_id, " ".join(arguments))
        return reply, command_name

    def _error(self, username: str, reason: str) -> Tuple[bool, str]:
        return False, fill_placeholders(self.settings.reply_error, {"username": username, "reason": reason})

    def request(self, username: str, user_id: str, query: str, now: Optional[float] = None) -> Tuple[bool, str]:
        now = time.time() if now is None else now
        query = " ".join(str(query or "").split())
        with self._lock:
            self.load()
            s = self.settings
            key = (user_id or username).lower()
            if not query:
                return self._error(username, f"add a song name or a Spotify link, e.g. !{s.command} artist - song")
            last = self._last_request.get(key)
            if s.cooldown_seconds and last is not None and now - last < s.cooldown_seconds:
                return False, ""
            if s.per_user_limit:
                waiting = [i for i in self._by_status(QUEUED) if (i.get("user_id") or i.get("username", "")).lower() == key]
                if len(waiting) >= s.per_user_limit:
                    return self._error(username, f"you already have {len(waiting)} song(s) waiting.")
        client = self.spotify()
        if client is None:
            return self._error(username, "song requests aren't available right now.")
        track, err = client.find_track(query)
        if track is None:
            return self._error(username, err)
        with self._lock:
            if s.max_duration_s and track["duration_s"] > s.max_duration_s:
                return self._error(username, f"that song is longer than {s.max_duration_s // 60} minutes.")
            if not s.allow_explicit and track.get("explicit"):
                return self._error(username, "explicit songs aren't allowed.")
            if blocked(track, s.blocklist):
                return self._error(username, "that song can't be requested.")
            if any(i.get("track_id") == track["id"] for i in self.items if i.get("status") in (QUEUED, PLAYING)):
                return self._error(username, "that song is already in the queue.")
        ok, err = client.queue_uri(track["uri"])
        if not ok:
            return self._error(username, err)
        with self._lock:
            item = {"id": uuid.uuid4().hex[:12], "track_id": track["id"], "uri": track["uri"], "title": track["title"],
                    "artist": track["artist"], "duration_s": track["duration_s"], "url": track["url"],
                    "username": username, "user_id": user_id, "ts": now, "status": QUEUED}
            self.items.append(item)
            self._last_request[key] = now
            self._trim()
            self._save_queue()
            position = len(self._by_status(QUEUED))
        self._changed()
        logger.info("Song request from %s: %s - %s", username, track["artist"], track["title"])
        fire_connector("song_requests", "song_request_added", {"username": username, "title": track["title"], "artist": track["artist"],
                                                               "position": position, "url": track["url"]})
        return True, fill_placeholders(s.reply_added, {"username": username, "title": track["title"], "artist": track["artist"],
                                                       "position": position, "url": track["url"]})

    def vote_skip(self, username: str, user_id: str, is_mod: bool) -> str:
        from . import spotify as spotify_mod

        track_id = str(getattr(getattr(spotify_mod.spotify_client, "spotify_data", None), "track_id", "") or "")
        need = int(self.settings.skip_votes or 0)
        if not is_mod:
            if need <= 0:
                return ""
            with self._lock:
                gone, at = self._voted_out
                if at and track_id == gone and time.monotonic() - at < _SKIP_SETTLES_S:
                    return ""  # late votes for the song that was just skipped, not for the next one
                voters = self._skip_votes.setdefault(track_id, set())
                voters.add((user_id or username).lower())
                have = len(voters)
            if have < need:
                return f"@{username} skip vote {have}/{need}"
        ok, message = self.skip()
        if ok:
            with self._lock:
                self._skip_votes.pop(track_id, None)
                self._voted_out = (track_id, time.monotonic())
        return "Skipped." if ok else f"@{username} {message}"

    # -- playback ------------------------------------------------------------------------------

    def skip(self) -> Tuple[bool, str]:
        client = self.spotify()
        if client is None:
            return False, "Spotify isn't set up."
        ok, message, _ = client.control("next")
        if ok:
            with self._lock:
                now = time.monotonic()
                cur = self.current()
                if cur is None and self._skipped_at and now - self._skipped_at < _SKIP_SETTLES_S:
                    # A second skip before Spotify reported the song the first one started.
                    cur = next(iter(self._by_status(QUEUED)), None)
                    if cur is not None:
                        cur["passed_at"] = time.time()
                self._skipped_at = now
                skipped = dict(cur) if cur is not None else None
                if cur is not None:
                    cur["status"] = SKIPPED
                    self._save_queue()
            self._changed()
            if skipped:
                fire_connector("song_requests", "song_request_skipped", {"username": skipped.get("username", ""),
                                                                         "title": skipped.get("title", ""),
                                                                         "artist": skipped.get("artist", "")})
        return ok, message

    def on_track_changed(self, track_id: str) -> None:
        """Spotify started another song: mark the request that was playing as played and
        the matching waiting request (if any) as playing. Requests play in order, so those
        waiting before it were skipped before Spotify's poll saw them."""
        with self._lock:
            self.load()
            changed = False
            self._skipped_at = 0.0
            cur = self.current()
            if cur is not None and cur.get("track_id") != track_id:
                cur["status"] = PLAYED
                changed = True
            match = next((i for i in self._by_status(QUEUED) if i.get("track_id") == track_id), None)
            now = time.time()
            if match is None:
                # Passed over by mistake: the streamer started a later request by hand, for example.
                match = next((i for i in self._by_status(SKIPPED) if i.get("track_id") == track_id
                              and now - float(i.get("passed_at") or 0) < _PASSED_OVER_S), None)
            if match is not None:
                for item in self.items:
                    if item is match:
                        break
                    if item.get("status") == QUEUED:
                        item.update(status=SKIPPED, passed_at=now)
                match.pop("passed_at", None)
                match["status"] = PLAYING
                changed = True
            self._skip_votes = {k: v for k, v in self._skip_votes.items() if k == track_id}
            if changed:
                self._trim()
                self._save_queue()
        if changed:
            self._changed()

    def remove(self, item_id: str) -> bool:
        """Take a waiting request off the list (Spotify can't remove songs from its queue)."""
        with self._lock:
            self.load()
            item = next((i for i in self.items if i.get("id") == item_id), None)
            if item is None or item.get("status") not in (QUEUED, PLAYING):
                return False
            item["status"] = REMOVED
            self._trim()
            self._save_queue()
        self._changed()
        return True

    def clear(self) -> int:
        with self._lock:
            self.load()
            waiting = self._by_status(QUEUED)
            for item in waiting:
                item["status"] = REMOVED
            self._trim()
            self._save_queue()
        self._changed()
        return len(waiting)

    def control(self, op: str) -> Dict[str, Any]:
        """Source Controls / Stream Deck: ``skip`` or ``clear_queue``."""
        op = str(op or "").strip().lower()
        if op == "skip":
            ok, message = self.skip()
            return {"ok": ok, "message": message}
        if op == "clear_queue":
            return {"ok": True, "removed": self.clear()}
        return {"ok": False, "reason": "unknown operation"}

    def _trim(self) -> None:
        done = [i for i in self.items if i.get("status") in (PLAYED, SKIPPED, REMOVED)]
        extra = len(done) - _HISTORY_KEEP
        if extra > 0:
            drop = {i["id"] for i in done[:extra]}
            self.items = [i for i in self.items if i.get("id") not in drop]


_instance: Optional[SongRequests] = None
_instance_lock = HubSafeLock()


def get_song_requests() -> SongRequests:
    global _instance
    with _instance_lock:
        if _instance is None:
            _instance = SongRequests()
        return _instance
