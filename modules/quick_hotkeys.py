# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""App hotkeys bound straight to built-in quick actions (no connector needed).

Saved under ``App/QuickHotkeys`` as ``[{"action": "skip_alert", "combo": "ctrl+shift+s"}]``.
They share the connectors' global hotkey listener, registered with ids ``quick:<action>``;
the listener runs those actions itself (see :mod:`modules.quick_actions`).
"""

from __future__ import annotations

import logging
from typing import Any, Dict, List

from .hub_safe_lock import HubSafeLock, HubSafeRLock
from .stored_state import StoredState

logger = logging.getLogger(__name__)

DB_PATH = "App/QuickHotkeys"
PREFIX = "quick:"
MAX_ROWS = 30

_lock = HubSafeLock()
_registered: List[Dict[str, str]] = []


def clean(rows: object) -> List[Dict[str, str]]:
    """Valid rows only: a known action and a combination the listener understands."""
    from .hotkey_listener import normalize_hotkey_combo
    from .quick_actions import options

    known = options()
    out: List[Dict[str, str]] = []
    for row in rows if isinstance(rows, list) else []:
        if not isinstance(row, dict):
            continue
        action = str(row.get("action") or "")
        combo = normalize_hotkey_combo(str(row.get("combo") or ""))
        if action in known and combo:
            out.append({"action": action, "combo": combo})
    return out[:MAX_ROWS]


def _tidy(rows: object) -> List[Dict[str, str]]:
    return [{"action": str(r.get("action") or ""), "combo": str(r.get("combo") or "")}
            for r in (rows if isinstance(rows, list) else []) if isinstance(r, dict)][:MAX_ROWS]


class _StoredRows(StoredState):
    stored_name = "App hotkeys"
    stored_paths = (DB_PATH,)

    def __init__(self) -> None:
        self._lock = HubSafeRLock()
        self.rows: List[Dict[str, str]] = []

    def load(self) -> List[Dict[str, str]]:
        self._read_stored()
        return _tidy(self.rows)

    def _apply_stored(self, data: Any) -> None:
        self.rows = _tidy(data.get("rows") if isinstance(data, dict) else None)

    def _recovered(self) -> None:
        apply()

    def save(self, rows: List[Dict[str, str]]) -> bool:
        if not self._may_save():
            return False
        rows = _tidy(rows)
        try:
            from . import database_manager

            ok = bool(database_manager.set_data(DB_PATH, {"rows": rows}))
        except Exception:
            logger.warning("Couldn't save quick-action hotkeys", exc_info=True)
            ok = False
        if ok:
            with self._lock:
                self.rows, self._loaded = rows, True
        apply(rows)
        return ok


_stored = _StoredRows()


def load() -> List[Dict[str, str]]:
    """Saved rows (unchecked: the settings page shows half-filled rows too)."""
    return _stored.load()


def save(rows: List[Dict[str, str]]) -> bool:
    return _stored.save(rows)


def unread() -> bool:
    """True while the saved hotkeys couldn't be read."""
    return _stored.stored_unread


def apply(rows: object = None) -> List[Dict[str, str]]:
    """Register the valid rows with the hotkey listener (replacing the previous ones)."""
    from .hotkey_listener import get_listener

    wanted = clean(load() if rows is None else rows)
    listener = get_listener()
    with _lock:
        for row in _registered:
            listener.unregister_hotkey(PREFIX + row["action"], row["combo"])
        for row in wanted:
            listener.register_hotkey(PREFIX + row["action"], row["combo"])
        _registered[:] = wanted
    if wanted:
        logger.info("Quick-action hotkeys: %s", ", ".join(f"{r['combo']} → {r['action']}" for r in wanted))
    return wanted
