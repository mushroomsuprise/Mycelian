# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Tells chat overlays whether the chat they remember still belongs to this stream.

A chat overlay keeps its own lines in the browser (``assets/default_assets/chat_memory.js``) and
puts them back after a refresh. No message is kept here. This module answers two questions a page
asks when it loads (socket ``chat_session_request``):

* **Is it still the same session?** A session lasts as long as Mycelian or OBS is open. It ends once
  both have been closed, so the next stream starts with an empty chat. A small file remembers when
  Mycelian was last open; if the OBS that runs now was started before that, one of the two was open
  all the time. OBS on another computer can't be looked up, so there a page that stayed open in
  OBS is the proof.
* **What was removed meanwhile?** A page that wasn't loaded when a moderator deleted a message would
  show it again. The last removals (ids and names, no messages) are kept in memory for that.
"""

from __future__ import annotations

import json
import logging
import os
import threading
import time
import uuid
from collections import deque
from pathlib import Path
from typing import Any, Callable, Deque, Dict, List, Optional, Tuple

from .hub_safe_lock import HubSafeLock

logger = logging.getLogger(__name__)

EVENTS = frozenset({"remove-messages", "message_moderation", "clear-chat", "chat_display_banner"})
MAX_REMOVALS = 500
MAX_SESSIONS = 5
SAVE_EVERY_SEC = 30.0
# Two clocks are compared: a program's start and the time in the file.
CLOCK_SLACK_SEC = 5.0


def _obs_running_since() -> Optional[float]:
    from .obs_browser_docks import obs_running_since

    return obs_running_since()


def _removes(event: str, data: Any) -> bool:
    if event == "message_moderation":
        actions = data.get("actions") if isinstance(data, dict) else None
        return isinstance(actions, dict) and any(actions.get(a) for a in ("delete", "timeout", "ban"))
    if event == "chat_display_banner":
        return isinstance(data, dict) and data.get("action") == "clear"
    return True


class ChatSession:
    def __init__(self, obs_since: Callable[[], Optional[float]] = _obs_running_since,
                 clock: Callable[[], float] = time.time) -> None:
        self._obs_since = obs_since
        self._clock = clock
        self._lock = HubSafeLock()
        self._save_lock = HubSafeLock()
        self._removals: Deque[Tuple[float, str, Any]] = deque(maxlen=MAX_REMOVALS)
        self._sessions: List[str] = [uuid.uuid4().hex]  # the newest last; all of them are this session
        self._unproven: List[str] = []  # from the last time, until something shows that OBS stayed open
        self._path: Optional[Path] = None
        self._saved_at = 0.0
        self._loaded = threading.Event()
        self._loaded.set()

    # ------------------------------------------------------------ removals

    def note(self, event: str, data: Any) -> None:
        """Follow a chat event on its way to the overlays. Never fails."""
        try:
            if _removes(event, data):
                with self._lock:
                    self._removals.append((self._clock(), event, data))
        except Exception as e:
            logger.warning("A removed chat message could not be noted: %s", e)

    # ------------------------------------------------------------- session

    def start(self, path: str) -> None:
        """Compare with the last time, in the background: looking for OBS can take a moment."""
        if self._path is not None:
            return
        self._path = Path(path)
        self._loaded.clear()
        threading.Thread(target=self._load, name="ChatSession", daemon=True).start()
        from .shutdown import register_shutdown_flush

        register_shutdown_flush("chat session", self.save)

    def _load(self) -> None:
        try:
            old, alive_at = self._read()
            if old:
                since = self._obs_since()
                with self._lock:
                    if since is not None and since <= alive_at + CLOCK_SLACK_SEC:
                        self._sessions = (old + self._sessions)[-MAX_SESSIONS:]
                    else:
                        self._unproven = old
        except Exception as e:
            logger.warning("The chat of the last time could not be checked: %s", e)
        finally:
            self._loaded.set()

    def _read(self) -> Tuple[List[str], float]:
        try:
            doc = json.loads(self._path.read_text(encoding="utf-8"))
            return [str(s) for s in doc["sessions"] if s][-MAX_SESSIONS:], float(doc["alive_at"])
        except FileNotFoundError:
            return [], 0.0
        except (OSError, ValueError, KeyError, TypeError) as e:
            # Nothing is lost by starting a new session over it: chat starts empty.
            logger.warning("The chat session file could not be read: %s", e)
            return [], 0.0

    def save(self) -> None:
        """Write down that Mycelian is open now."""
        path = self._path
        if path is None or not self._loaded.is_set():
            return
        with self._save_lock:
            with self._lock:
                doc = {"sessions": list(self._sessions), "alive_at": self._clock()}
                self._saved_at = doc["alive_at"]
            tmp = path.with_name(path.name + ".tmp")
            try:
                path.parent.mkdir(parents=True, exist_ok=True)
                tmp.write_text(json.dumps(doc), encoding="utf-8", newline="\n")
                os.replace(tmp, path)
            except OSError as e:
                logger.warning("The chat session file could not be written: %s", e)

    def answer(self, data: Any, from_obs: bool) -> Dict[str, Any]:
        """For a page that asks. ``data``: {session: the one it knows, alive: it never closed}.

        Waits for the check at the start and writes a file, so not on the overlay server's own thread.
        """
        data = data if isinstance(data, dict) else {}
        self._loaded.wait(10)
        with self._lock:
            if from_obs and data.get("alive") is True and data.get("session") in self._unproven:
                self._sessions = (self._unproven + self._sessions)[-MAX_SESSIONS:]
                self._unproven = []
            now = self._clock()
            out = {"session": self._sessions[-1], "sessions": list(self._sessions),
                   "removed": [{"event": event, "data": item, "age_s": round(max(0.0, now - at), 3)}
                               for at, event, item in self._removals]}
            due = abs(now - self._saved_at) >= SAVE_EVERY_SEC
        if due:
            self.save()
        return out


_session = ChatSession()


def get_chat_session() -> ChatSession:
    return _session
