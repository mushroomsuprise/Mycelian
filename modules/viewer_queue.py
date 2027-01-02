# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Viewer queue (join list) for viewer games: ``!join`` and ``!leave`` in chat.

Off until turned on in Chatbot → Queue. While the queue is open, viewers join with ``!join``
(anything after it, such as their in-game name, is kept as a note), leave with ``!leave`` and
see their place with ``!position``. The streamer or a mod picks the next viewers (in order or
at random) from the app, the OBS dock (``/viewer_queue``), Source Controls / Stream Deck, or
with ``!next`` in chat (mods only). Picked viewers move to *Playing* until the next pick.

Overlays get ``viewer_queue_update`` (see :meth:`ViewerQueue.state`) whenever it changes and
can ask for it with ``viewer_queue_request_state``. The queue is saved under
``Chatbot/ViewerQueue`` so a restart keeps it.
"""

from __future__ import annotations

import logging
import random
import time
from dataclasses import asdict, dataclass
from typing import Any, Callable, Dict, Iterable, List, Optional, Tuple

from .broadcast import chat_of, fire_connector, live_chats, say_in_chat, send_to_overlays, viewer_key
from .coerce import dataclass_from, truncated_int_or as _int
from .hub_safe_lock import HubSafeLock, HubSafeRLock
from .stored_state import StoredState

logger = logging.getLogger(__name__)

DB_PATH = "Chatbot/ViewerQueue"
OPS = ("next", "random", "open", "close", "clear", "remove", "clear_playing")


@dataclass
class QueueSettings:
    enabled: bool = False
    join_command: str = "join"
    leave_command: str = "leave"
    position_command: str = "position"
    next_command: str = "next"        # mods only
    max_size: int = 50                # 0 = no limit
    pick_count: int = 1               # viewers moved to Playing per pick
    subs_first: bool = False          # subscribers join ahead of non-subscribers
    allow_rejoin: bool = True         # picked viewers can join again
    reply_in_chat: bool = True


def settings_from_dict(raw: Any) -> QueueSettings:
    return dataclass_from(QueueSettings, raw)


def _cmd(value: Any, default: str) -> str:
    parts = str(value or "").strip().lstrip("!").split()
    return parts[0].lower() if parts else default


class ViewerQueue(StoredState):
    stored_name = "Viewer queue"
    stored_paths = (DB_PATH,)

    def __init__(self, clock: Callable[[], float] = time.time) -> None:
        self._lock = HubSafeRLock()
        self._clock = clock
        self.settings = QueueSettings()
        self.is_open = False
        self.entries: List[Dict[str, Any]] = []   # {key, name, note, sub, joined_at, platform}
        self.playing: List[Dict[str, Any]] = []
        self.picked_total = 0
        self.rng = random.Random()

    # -- storage -------------------------------------------------------------------

    def load(self) -> None:
        self._read_stored()

    def _apply_stored(self, raw: Any) -> None:
        if not isinstance(raw, dict):
            return
        self.settings = settings_from_dict(raw.get("settings"))
        self.is_open = bool(raw.get("open")) or (self._read_failed and self.is_open)  # opened in the meantime
        entries = [e for e in raw.get("entries") or [] if isinstance(e, dict) and e.get("key")]
        playing = [e for e in raw.get("playing") or [] if isinstance(e, dict) and e.get("key")]
        self.entries = self._with_unsaved(entries, self.entries, "key")
        self.playing = self._with_unsaved(playing, self.playing, "key")

    def _recovered(self) -> None:
        self._changed()

    def _persist(self) -> bool:
        if not self._may_save():
            return False
        try:
            from . import database_manager

            return bool(database_manager.set_data(DB_PATH, {
                "settings": asdict(self.settings), "open": self.is_open,
                "entries": self.entries, "playing": self.playing}))
        except Exception:
            logger.error("Could not save the viewer queue", exc_info=True)
            return False

    def save_settings(self, settings: QueueSettings) -> bool:
        with self._lock:
            self.load()
            if not self._may_save():
                return False
            self.settings = settings_from_dict(asdict(settings))
            ok = self._persist()
        self._emit()
        return ok

    def _changed(self) -> None:
        self._persist()
        self._emit()

    def _emit(self) -> None:
        send_to_overlays("viewer_queue_update", self.state)

    def _say(self, text: str, platforms: Optional[Iterable[str]] = None) -> None:
        """Answer in *platforms*' chats, or tell every chat the stream is live in."""
        if self.settings.reply_in_chat:
            say_in_chat(text, "Viewer queue", live_chats(commands=True) if platforms is None else platforms)

    # -- views ----------------------------------------------------------------------

    def state(self) -> Dict[str, Any]:
        with self._lock:
            self.load()
            s = self.settings
            return {
                "enabled": s.enabled, "open": self.is_open and s.enabled,
                "size": len(self.entries), "max": _int(s.max_size),
                "command": "!" + _cmd(s.join_command, "join"),
                "entries": [{"position": i + 1, "name": e["name"], "note": e.get("note", ""), "sub": bool(e.get("sub"))}
                            for i, e in enumerate(self.entries)],
                "playing": [{"name": e["name"], "note": e.get("note", "")} for e in self.playing],
                "server_now": self._clock(),
            }

    def position_of(self, key: str) -> int:
        for i, e in enumerate(self.entries):
            if e["key"] == key:
                return i + 1
        return 0

    def _key_of(self, message_data: Dict[str, Any], name: str) -> str:
        """The viewer's key. Queues saved before keys named the platform keep their places."""
        key = viewer_key(message_data) or "someone"
        old = key.partition(":")[2]
        if chat_of(message_data) != "twitch" and old:
            with self._lock:
                for e in self.entries + self.playing:
                    if e["key"] == old.lower() and not e.get("platform") and str(e.get("name")) == name:
                        return e["key"]
        return key

    # -- changes --------------------------------------------------------------------

    def join(self, key: str, name: str, note: str = "", sub: bool = False, platform: str = "twitch") -> Tuple[bool, str]:
        with self._lock:
            self.load()
            s = self.settings
            if not s.enabled or not self.is_open:
                return False, "closed"
            if self.position_of(key):
                return False, "already"
            if not s.allow_rejoin and any(e["key"] == key for e in self.playing):
                return False, "played"
            if s.max_size and len(self.entries) >= _int(s.max_size):
                return False, "full"
            entry = {"key": key, "name": name, "note": note[:80], "sub": bool(sub), "joined_at": self._clock(),
                     "platform": platform}
            if s.subs_first and sub:
                at = next((i for i, e in enumerate(self.entries) if not e.get("sub")), len(self.entries))
                self.entries.insert(at, entry)
            else:
                self.entries.append(entry)
            position = self.position_of(key)
            size = len(self.entries)
        self._changed()
        fire_connector("viewer_queue", "viewer_queue_joined", {"username": name, "note": entry["note"], "position": position,
                                                               "queue_size": size, "is_sub": bool(sub)})
        return True, "joined"

    def leave(self, key: str) -> bool:
        with self._lock:
            self.load()
            before = len(self.entries)
            self.entries = [e for e in self.entries if e["key"] != key]
            changed = len(self.entries) != before
        if changed:
            self._changed()
        return changed

    def remove_name(self, name: str) -> bool:
        wanted = str(name or "").strip().lstrip("@").lower()
        with self._lock:
            self.load()
            match = next((e for e in self.entries if e["name"].lower() == wanted or e["key"] == wanted), None)
        return self.leave(match["key"]) if match else False

    def pick(self, randomly: bool = False, count: Optional[int] = None) -> List[Dict[str, Any]]:
        """Move the next viewers (or random ones) from the queue to Playing, and call them in their own chats."""
        with self._lock:
            self.load()
            n = max(1, _int(count if count is not None else self.settings.pick_count, 1))
            picked: List[Dict[str, Any]] = []
            for _ in range(min(n, len(self.entries))):
                idx = self.rng.randrange(len(self.entries)) if randomly else 0
                picked.append(self.entries.pop(idx))
            if not picked:
                return []
            self.playing = picked
            self.picked_total += len(picked)
            left = len(self.entries)
        self._changed()
        fire_connector("viewer_queue", "viewer_queue_picked", {"username": picked[0]["name"],
                                                               "picked": ", ".join(p["name"] for p in picked),
                                                               "count": len(picked), "random": bool(randomly), "queue_size": left})
        names = ", ".join(("@" + p["name"]) + (f" ({p['note']})" if p.get("note") else "") for p in picked)
        self._say(f"You're up: {names}!", {p.get("platform") or "twitch" for p in picked})
        return picked

    def set_open(self, value: bool) -> None:
        with self._lock:
            self.load()
            changed = self.is_open != bool(value)
            self.is_open = bool(value)
        if changed:
            self._changed()
            cmd = "!" + _cmd(self.settings.join_command, "join")
            self._say(f"The queue is open! Type {cmd} to get in line." if value else "The queue is closed.")

    def clear(self) -> None:
        with self._lock:
            self.load()
            self.entries = []
        self._changed()

    def move(self, name: str, delta: int) -> bool:
        with self._lock:
            self.load()
            idx = next((i for i, e in enumerate(self.entries) if e["name"] == name), -1)
            new = idx + delta
            if idx < 0 or not 0 <= new < len(self.entries):
                return False
            self.entries.insert(new, self.entries.pop(idx))
        self._changed()
        return True

    def control(self, op: str, value: Any = None) -> Dict[str, Any]:
        op = str(op or "").strip().lower()
        if op == "next":
            picked = self.pick()
            return {"ok": bool(picked), "picked": [p["name"] for p in picked]}
        if op == "random":
            picked = self.pick(randomly=True)
            return {"ok": bool(picked), "picked": [p["name"] for p in picked]}
        if op in ("open", "close"):
            self.set_open(op == "open")
        elif op == "toggle":
            self.set_open(not self.is_open)
        elif op == "clear":
            self.clear()
        elif op == "clear_playing":
            with self._lock:
                self.playing = []
            self._changed()
        elif op == "remove":
            return {"ok": self.remove_name(str(value or ""))}
        else:
            return {"ok": False, "message": "unknown operation"}
        return {"ok": True}

    # -- chat ------------------------------------------------------------------------

    def on_chat(self, message_data: Dict[str, Any]) -> None:
        """``!join [note]``, ``!leave``, ``!position``, and ``!next`` for mods."""
        self.load()
        s = self.settings
        if not s.enabled:
            return
        text = str(message_data.get("message") or "").strip()
        if not text.startswith("!"):
            return
        parts = text[1:].split(None, 1)
        cmd = parts[0].lower() if parts else ""
        rest = parts[1].strip() if len(parts) > 1 else ""
        name = str(message_data.get("username") or message_data.get("display_name") or "someone")
        key = self._key_of(message_data, name)
        chat = (chat_of(message_data),)
        from .chatbot_core import user_permission_level

        level = user_permission_level(message_data)
        if cmd == _cmd(s.join_command, "join"):
            if _minigame_wants(cmd):
                return  # a mini-game's join phase uses the same command
            ok, why = self.join(key, name, rest, sub=level in ("subscriber", "vip", "moderator", "broadcaster"),
                                platform=chat[0])
            if ok:
                self._say(f"@{name} you're #{self.position_of(key)} in the queue.", chat)
            elif why == "already":
                self._say(f"@{name} you're already #{self.position_of(key)} in the queue.", chat)
            elif why == "full":
                self._say(f"@{name} the queue is full, sorry!", chat)
            elif why == "played":
                self._say(f"@{name} you've already played this round.", chat)
        elif cmd == _cmd(s.leave_command, "leave"):
            if self.leave(key):
                self._say(f"@{name} you left the queue.", chat)
        elif cmd == _cmd(s.position_command, "position"):
            pos = self.position_of(key)
            if pos:
                self._say(f"@{name} you're #{pos} of {len(self.entries)} in the queue.", chat)
            elif self.is_open:
                self._say(f"@{name} you're not in the queue. Type !{_cmd(s.join_command, 'join')} to get in.", chat)
        elif cmd == _cmd(s.next_command, "next") and level in ("moderator", "broadcaster"):
            if not self.pick():
                self._say("The queue is empty.", chat)


def _minigame_wants(cmd: str) -> bool:
    try:
        from .minigames import JOINING, get_minigames

        games = get_minigames()
        return games.phase == JOINING and _cmd(games.settings.marble_race.join_command, "join") == cmd
    except Exception:
        return False


_instance: Optional[ViewerQueue] = None
_instance_lock = HubSafeLock()


def get_viewer_queue() -> ViewerQueue:
    global _instance
    with _instance_lock:
        if _instance is None:
            _instance = ViewerQueue()
        return _instance
