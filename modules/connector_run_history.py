# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Recent runs of each connector, and the last error each one hit.

* The last :data:`MAX_RUNS` runs per connector live in memory only (time, test or
  live, what happened, which actions failed). The editor's History section and the
  card's red dot read them.
* The last error (text and time) is also kept in the database at :data:`DB_PATH`,
  one key per connector, so the red dot survives a restart. Writes are debounced. A new
  error only touches its own key; clearing one writes the whole document, because SQLite
  and MongoDB can't delete one key of it.
* :meth:`RunHistory.changed_since` gives the UI a cheap way to find which cards to
  patch: every record bumps a version counter.

Live events that a connector skipped (conditions didn't match, cooldown, switched
off) are not recorded: a chat trigger would otherwise fill the list with every chat
message. Tests are always recorded, skipped or not.
"""

from __future__ import annotations

import logging
import threading
import time
from collections import deque
from dataclasses import asdict, dataclass, field
from typing import Any, Deque, Dict, List, Optional, Set, Tuple

from .hub_safe_lock import HubSafeLock, HubSafeRLock

logger = logging.getLogger(__name__)

MAX_RUNS = 20
DB_PATH = "Connectors/LastErrors"
SAVE_DELAY_S = 5.0
LOAD_RETRY_S = 30.0
MAX_TEXT = 300

# result -> plain words for the History list
RESULT_TEXT = {
    "ran": "Ran",
    "failed": "Something didn't work",
    "conditions": "Skipped: the event didn't pass the conditions",
    "cooldown": "Skipped: still cooling down",
    "off": "Skipped: switched off",
    "game_hook": "Skipped: the game hook isn't ready",
    "no_trigger": "Skipped: no trigger",
}


@dataclass
class RunRecord:
    at: float
    test: bool
    result: str
    actions_run: int = 0
    text: str = ""
    failures: List[Dict[str, Any]] = field(default_factory=list)

    def as_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @property
    def summary(self) -> str:
        base = RESULT_TEXT.get(self.result, self.result.replace("_", " ").capitalize())
        if self.result == "ran":
            base = f"Ran {self.actions_run} action{'s' if self.actions_run != 1 else ''}"
        return base


def _clip(text: Any) -> str:
    s = " ".join(str(text or "").split())
    return s if len(s) <= MAX_TEXT else s[: MAX_TEXT - 1] + "…"


def failure_text(failures: List[Dict[str, Any]]) -> str:
    """'Action 2 (Send chat message): Twitch isn't connected' for the first failure (+N more)."""
    rows = [f for f in failures or [] if isinstance(f, dict)]
    if not rows:
        return ""
    first = rows[0]
    text = f"Action {first.get('index', '?')} ({first.get('label') or 'action'})"
    if first.get("reason"):
        text += f": {first['reason']}"
    if len(rows) > 1:
        text += f" (+{len(rows) - 1} more)"
    return _clip(text)


def classify(
    *, triggered: bool, reason: str = "", failures: Optional[List[Dict[str, Any]]] = None,
    actions_run: int = 0, error: str = "",
) -> Tuple[str, str]:
    """(result, text) for one run."""
    if error:
        return "failed", _clip(error)
    if failures:
        return "failed", failure_text(failures)
    if reason and not triggered and not actions_run:
        return reason, ""
    return "ran", ""


class RunHistory:
    def __init__(self) -> None:
        self._lock = HubSafeRLock()
        self._runs: Dict[str, Deque[RunRecord]] = {}
        self._version = 0
        self._changed: Dict[str, int] = {}
        self._last_errors: Dict[str, Dict[str, Any]] = {}
        self._loaded = False
        self._next_load_at = 0.0
        self._dirty: Set[str] = set()
        self._timer: Optional[threading.Timer] = None
        self._flush_registered = False

    # -- recording -------------------------------------------------------------------

    def record(
        self,
        connector_id: str,
        *,
        test: bool,
        triggered: bool,
        reason: str = "",
        failures: Optional[List[Dict[str, Any]]] = None,
        actions_run: int = 0,
        error: str = "",
        at: Optional[float] = None,
    ) -> Optional[RunRecord]:
        """Add one run. Returns None for a live skip, which isn't kept."""
        cid = str(connector_id or "")
        if not cid:
            return None
        result, text = classify(
            triggered=triggered, reason=reason, failures=failures, actions_run=actions_run, error=error
        )
        if not test and result not in ("ran", "failed"):
            return None
        rec = RunRecord(
            at=float(at if at is not None else time.time()),
            test=bool(test),
            result=result,
            actions_run=int(actions_run or 0),
            text=text,
            failures=[
                {"index": f.get("index"), "label": f.get("label", ""), "reason": f.get("reason", "")}
                for f in (failures or [])
                if isinstance(f, dict)
            ],
        )
        self._ensure_loaded()
        with self._lock:
            self._runs.setdefault(cid, deque(maxlen=MAX_RUNS)).append(rec)
            self._version += 1
            self._changed[cid] = self._version
            if result == "failed":
                self._last_errors[cid] = {"at": rec.at, "text": text or "It stopped with an error", "test": rec.test}
                self._mark_dirty(cid)
            elif result == "ran" and (cid in self._last_errors or not self._loaded):
                # Not read yet (database slow): mark it so a later read doesn't bring
                # back an error this good run already cleared.
                self._last_errors.pop(cid, None)
                self._mark_dirty(cid)
        return rec

    def forget(self, connector_id: str) -> None:
        """A connector was deleted: drop its runs and stored error."""
        cid = str(connector_id or "")
        with self._lock:
            self._runs.pop(cid, None)
            self._changed.pop(cid, None)
            if self._last_errors.pop(cid, None) is not None:
                self._mark_dirty(cid)

    # -- reading ---------------------------------------------------------------------

    def runs(self, connector_id: str) -> List[RunRecord]:
        """Newest first."""
        with self._lock:
            return list(reversed(self._runs.get(str(connector_id), ())))

    def last_error(self, connector_id: str) -> Optional[Dict[str, Any]]:
        self._ensure_loaded()
        with self._lock:
            err = self._last_errors.get(str(connector_id))
            return dict(err) if err else None

    @property
    def version(self) -> int:
        return self._version

    def changed_since(self, version: int) -> Tuple[int, Set[str]]:
        """(current version, connector IDs recorded after *version*)."""
        with self._lock:
            return self._version, {cid for cid, v in self._changed.items() if v > version}

    # -- storage ---------------------------------------------------------------------

    def _ensure_loaded(self) -> None:
        if self._loaded or time.time() < self._next_load_at:
            return
        try:
            from . import database_manager

            data, ok = database_manager.get_data_checked(DB_PATH)
        except Exception:
            logger.debug("connector run history: load failed", exc_info=True)
            data, ok = {}, False
        with self._lock:
            if not ok:
                self._next_load_at = time.time() + LOAD_RETRY_S
                return
            self._loaded = True
            if self._dirty:
                self._start_timer()  # errors cleared while the stored ones couldn't be read
            for cid, value in (data or {}).items() if isinstance(data, dict) else ():
                # Changes made before the read finished win over the stored value.
                if cid in self._dirty or not isinstance(value, dict):
                    continue
                self._last_errors[str(cid)] = {
                    "at": float(value.get("at") or 0),
                    "text": _clip(value.get("text")),
                    "test": bool(value.get("test")),
                }

    def _mark_dirty(self, cid: str) -> None:
        self._dirty.add(cid)
        self._start_timer()

    def _start_timer(self) -> None:
        if self._timer is not None:
            return
        self._timer = threading.Timer(SAVE_DELAY_S, self.save_now)
        self._timer.daemon = True
        self._timer.start()
        if not self._flush_registered:
            self._flush_registered = True
            try:
                from .shutdown import register_shutdown_flush

                register_shutdown_flush("connector_run_history", self.save_now)
            except Exception:
                logger.debug("connector run history: no shutdown flush", exc_info=True)

    def save_now(self) -> None:
        self._ensure_loaded()
        with self._lock:
            timer, self._timer = self._timer, None
            dirty, self._dirty = set(self._dirty), set()
            sets = {cid: dict(self._last_errors[cid]) for cid in dirty if cid in self._last_errors}
            deletes = [cid for cid in dirty if cid not in self._last_errors]
            everything = {cid: dict(err) for cid, err in self._last_errors.items()}
            loaded = self._loaded
            if not loaded:
                self._dirty.update(deletes)  # cleared for good once the stored errors can be read
        if timer is not None:
            timer.cancel()
        if not dirty:
            return
        try:
            from . import database_manager

            if deletes and loaded:
                database_manager.set_data(DB_PATH, everything)
            elif sets:
                database_manager.update_data(DB_PATH, sets)
        except Exception:
            logger.warning("Couldn't save connector errors", exc_info=True)


_history: Optional[RunHistory] = None
_history_lock = HubSafeLock()


def get_run_history() -> RunHistory:
    global _history
    if _history is None:
        with _history_lock:
            if _history is None:
                _history = RunHistory()
    return _history
