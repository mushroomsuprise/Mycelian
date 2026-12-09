# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Viewer Q&A queue: ``!ask`` in chat, held for approval, shown on an overlay one at a time.

* Chat: the built-in ask command (``!ask`` by default, off until turned on) adds a question.
  With approval on, questions wait in *pending* until a mod approves them in the Chatbot
  tab's Q&A page; otherwise they go straight to the *queue*.
* Show: :meth:`QaQueue.next` puts the next queued question on screen (the one showing moves
  to *answered*); :meth:`QaQueue.hide` takes it off. Source Controls and the Stream Deck use
  the same operations through the ``qa_control`` socket event.
* Overlays get ``qa_update`` (see :meth:`QaQueue.overlay_state`) on every change, and can ask
  for it with ``qa_request_state``.

Settings live under ``Chatbot/QA/settings``; the queue (so a restart keeps it) under
``Chatbot/QA/queue``.
"""

from __future__ import annotations

import logging
import time
import uuid
from dataclasses import asdict, dataclass, fields
from typing import Any, Callable, Dict, List, Optional, Tuple

from .hub_safe_lock import HubSafeLock, HubSafeRLock

logger = logging.getLogger(__name__)

_SETTINGS_PATH = "Chatbot/QA/settings"
_QUEUE_PATH = "Chatbot/QA/queue"
_HISTORY_KEEP = 100
_UPCOMING_SHOWN = 5

PENDING, QUEUED, ANSWERED, REJECTED = "pending", "queued", "answered", "rejected"
OPS = ("next", "hide", "approve_next", "clear_queue")


def _emit_connector(event_type: str, fields: Dict[str, Any]) -> None:
    """Fire a connector trigger (never raises; nothing happens while connectors aren't running)."""
    try:
        from .connector_integration import emit_event

        emit_event("qa", event_type, fields)
    except Exception:
        logger.debug("Q&A connector event %s skipped", event_type, exc_info=True)


def _emit_shown(item: Optional[Dict[str, Any]]) -> None:
    if item:
        _emit_connector("qa_question_shown", {"username": item.get("username", ""), "question": item.get("text", "")})


@dataclass
class QaSettings:
    enabled: bool = False
    command: str = "ask"
    permission: str = "everyone"
    require_approval: bool = True
    max_length: int = 300
    per_user_limit: int = 1           # questions one viewer may have waiting (0 = no limit)
    cooldown_seconds: int = 30        # per viewer
    reply_queued: str = "@{username} got it! You're #{position} in line."
    reply_held: str = "@{username} thanks! Your question is waiting for a mod."


def _clean_command(value: Any) -> str:
    text = str(value or "").strip().lstrip("!").split()
    return text[0].lower() if text else "ask"


def _fmt(template: str, values: Dict[str, Any]) -> str:
    out = str(template or "")
    for key, value in values.items():
        out = out.replace("{" + key + "}", str(value))
    return out


class QaQueue:
    def __init__(self) -> None:
        self._lock = HubSafeRLock()
        self.settings = QaSettings()
        self.items: List[Dict[str, Any]] = []
        self.current_id: str = ""
        self._last_ask: Dict[str, float] = {}
        self._listeners: List[Callable[[], None]] = []
        self._loaded = False
        self.version = 0  # bumps on every change (the Chatbot tab redraws when it moves)

    # -- storage -----------------------------------------------------------------

    def load(self) -> None:
        if self._loaded:
            return
        self._loaded = True
        try:
            from . import database_manager

            raw, ok = database_manager.get_data_checked(_SETTINGS_PATH)
            if ok and isinstance(raw, dict):
                known = {f.name for f in fields(QaSettings)}
                self.settings = QaSettings(**{k: v for k, v in raw.items() if k in known})
                self.settings.command = _clean_command(self.settings.command)
            raw, ok = database_manager.get_data_checked(_QUEUE_PATH)
            if ok and isinstance(raw, dict):
                self.items = [i for i in raw.get("items") or [] if isinstance(i, dict) and i.get("id")]
                self.current_id = str(raw.get("current_id") or "")
        except Exception:
            logger.debug("Q&A load failed", exc_info=True)

    def _save_queue(self) -> None:
        try:
            from . import database_manager

            database_manager.set_data(_QUEUE_PATH, {"items": self.items, "current_id": self.current_id})
        except Exception:
            logger.warning("Could not save the Q&A queue", exc_info=True)

    def save_settings(self, **updates: Any) -> bool:
        with self._lock:
            self.load()
            data = asdict(self.settings)
            data.update({k: v for k, v in updates.items() if k in data})
            data["command"] = _clean_command(data.get("command"))
            self.settings = QaSettings(**data)
            try:
                from . import database_manager

                ok = bool(database_manager.set_data(_SETTINGS_PATH, asdict(self.settings)))
            except Exception:
                logger.error("Could not save Q&A settings", exc_info=True)
                ok = False
        self._changed(emit=False)
        return ok

    # -- listeners -----------------------------------------------------------------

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
                logger.debug("Q&A listener failed", exc_info=True)

    def _emit(self) -> None:
        try:
            from . import web_engine

            engine = web_engine.web_engine_instance
            if engine is not None:
                engine.safe_emit("qa_update", self.overlay_state())
        except Exception:
            logger.debug("qa_update emit failed", exc_info=True)

    # -- views ---------------------------------------------------------------------

    def _by_status(self, status: str) -> List[Dict[str, Any]]:
        return [i for i in self.items if i.get("status") == status]

    def current(self) -> Optional[Dict[str, Any]]:
        return next((i for i in self.items if i.get("id") == self.current_id), None) if self.current_id else None

    def snapshot(self) -> Dict[str, Any]:
        with self._lock:
            self.load()
            return {
                "current": dict(self.current()) if self.current() else None,
                "pending": [dict(i) for i in self._by_status(PENDING)],
                "queued": [dict(i) for i in self._by_status(QUEUED)],
                "history": [dict(i) for i in self.items if i.get("status") in (ANSWERED, REJECTED)][-20:][::-1],
            }

    def overlay_state(self) -> Dict[str, Any]:
        """What overlays get on ``qa_update``: the question on screen and what is waiting."""
        with self._lock:
            self.load()
            cur = self.current()
            queued = self._by_status(QUEUED)
            return {
                "showing": bool(cur),
                "id": cur["id"] if cur else "",
                "username": cur.get("username", "") if cur else "",
                "question": cur.get("text", "") if cur else "",
                "asked_at": cur.get("ts", 0) if cur else 0,
                "queued": len(queued),
                "pending": len(self._by_status(PENDING)),
                "upcoming": [{"username": i.get("username", ""), "question": i.get("text", "")}
                             for i in queued[:_UPCOMING_SHOWN]],
            }

    # -- chat ----------------------------------------------------------------------

    def handles(self, command_name: str) -> bool:
        self.load()
        return bool(self.settings.enabled) and command_name == self.settings.command

    def handle_chat(self, arguments: List[str], message_data: Dict[str, Any]) -> Tuple[str, str]:
        """``!ask <question>`` from chat; returns ``(reply, command)`` ("" reply = say nothing)."""
        from .chatbot_core import permission_allows

        name = self.settings.command
        if not permission_allows(self.settings.permission, message_data):
            return "", name
        ok, reply = self.submit(
            str(message_data.get("username") or message_data.get("display_name") or "someone"),
            str(message_data.get("user_id") or message_data.get("userid") or ""),
            " ".join(arguments),
        )
        return reply, name

    def submit(self, username: str, user_id: str, text: str, now: Optional[float] = None) -> Tuple[bool, str]:
        now = time.time() if now is None else now
        text = " ".join(str(text or "").split())
        if not text:
            return False, ""
        with self._lock:
            self.load()
            s = self.settings
            key = (user_id or username).lower()
            last = self._last_ask.get(key)
            if s.cooldown_seconds and last is not None and now - last < s.cooldown_seconds:
                return False, ""
            if s.per_user_limit:
                waiting = [i for i in self.items if i.get("status") in (PENDING, QUEUED)
                           and (i.get("user_id") or i.get("username", "")).lower() == key]
                if len(waiting) >= s.per_user_limit:
                    return False, ""
            if s.max_length and len(text) > s.max_length:
                text = text[: s.max_length].rstrip() + "…"
            item = {"id": uuid.uuid4().hex[:12], "username": username, "user_id": user_id, "text": text,
                    "ts": now, "status": PENDING if s.require_approval else QUEUED}
            self.items.append(item)
            self._last_ask[key] = now
            self._trim()
            self._save_queue()
            position = len(self._by_status(QUEUED))
            reply = _fmt(s.reply_held if s.require_approval else s.reply_queued,
                         {"username": username, "position": position, "question": text})
        self._changed()
        _emit_connector("qa_question_asked", {"username": username, "user_id": user_id, "question": text,
                                              "needs_approval": item["status"] == PENDING, "position": position})
        return True, reply

    # -- moderation / showing --------------------------------------------------------

    def _find(self, item_id: str) -> Optional[Dict[str, Any]]:
        return next((i for i in self.items if i.get("id") == item_id), None)

    def _set_status(self, item_id: str, status: str) -> bool:
        with self._lock:
            self.load()
            item = self._find(item_id)
            if item is None:
                return False
            item["status"] = status
            if status in (PENDING, QUEUED, REJECTED) and self.current_id == item_id:
                self.current_id = ""
            self._trim()
            self._save_queue()
        self._changed()
        return True

    def approve(self, item_id: str) -> bool:
        return self._set_status(item_id, QUEUED)

    def reject(self, item_id: str) -> bool:
        return self._set_status(item_id, REJECTED)

    def remove(self, item_id: str) -> bool:
        with self._lock:
            self.load()
            before = len(self.items)
            self.items = [i for i in self.items if i.get("id") != item_id]
            if self.current_id == item_id:
                self.current_id = ""
            if len(self.items) == before:
                return False
            self._save_queue()
        self._changed()
        return True

    def show(self, item_id: str) -> bool:
        """Put this question on screen now (the one showing counts as answered)."""
        with self._lock:
            self.load()
            item = self._find(item_id)
            if item is None:
                return False
            self._finish_current()
            item["status"] = QUEUED
            self.current_id = item_id
            self._save_queue()
            shown = dict(item)
        self._changed()
        _emit_shown(shown)
        return True

    def _finish_current(self) -> None:
        cur = self.current()
        if cur is not None:
            cur["status"] = ANSWERED
        self.current_id = ""

    def next(self) -> Optional[Dict[str, Any]]:
        """Answer the question showing and show the next one in the queue (None when empty)."""
        with self._lock:
            self.load()
            self._finish_current()
            nxt = next(iter(self._by_status(QUEUED)), None)
            if nxt is not None:
                self.current_id = nxt["id"]
            self._trim()
            self._save_queue()
        self._changed()
        _emit_shown(nxt)
        return dict(nxt) if nxt else None

    def approve_next(self) -> bool:
        """Approve the oldest pending question (Stream Deck "approve" button)."""
        with self._lock:
            self.load()
            first = next(iter(self._by_status(PENDING)), None)
        return self.approve(first["id"]) if first else False

    def hide(self) -> None:
        """Take the question off screen (it counts as answered)."""
        with self._lock:
            self.load()
            self._finish_current()
            self._trim()
            self._save_queue()
        self._changed()

    def clear(self, statuses: Tuple[str, ...] = (PENDING, QUEUED)) -> int:
        with self._lock:
            self.load()
            before = len(self.items)
            self.items = [i for i in self.items if i.get("status") not in statuses or i.get("id") == self.current_id]
            removed = before - len(self.items)
            self._save_queue()
        self._changed()
        return removed

    def control(self, op: str) -> Dict[str, Any]:
        """Source Controls / Stream Deck: ``next``, ``hide``, ``approve_next``, ``clear_queue``."""
        op = str(op or "").strip().lower()
        if op == "next":
            self.next()
        elif op == "hide":
            self.hide()
        elif op == "approve_next":
            self.approve_next()
        elif op == "clear_queue":
            self.clear()
        else:
            return {"ok": False, "reason": "unknown operation"}
        return {"ok": True, **self.overlay_state()}

    def _trim(self) -> None:
        done = [i for i in self.items if i.get("status") in (ANSWERED, REJECTED) and i.get("id") != self.current_id]
        extra = len(done) - _HISTORY_KEEP
        if extra > 0:
            drop = {i["id"] for i in done[:extra]}
            self.items = [i for i in self.items if i.get("id") not in drop]


_instance: Optional[QaQueue] = None
_instance_lock = HubSafeLock()


def get_qa_queue() -> QaQueue:
    global _instance
    with _instance_lock:
        if _instance is None:
            _instance = QaQueue()
        return _instance
