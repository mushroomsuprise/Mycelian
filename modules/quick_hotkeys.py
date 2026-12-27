# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""App hotkeys bound straight to built-in quick actions (no connector needed).

Saved under ``App/QuickHotkeys`` as ``[{"action": "skip_alert", "combo": "ctrl+shift+s"}]``.
They share the connectors' global hotkey listener, registered with ids ``quick:<action>``;
the listener runs those actions itself (see :mod:`modules.quick_actions`).
"""

from __future__ import annotations

import logging
from typing import Dict, List

from .hub_safe_lock import HubSafeLock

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


def load() -> List[Dict[str, str]]:
    """Saved rows (unchecked: the settings page shows half-filled rows too)."""
    try:
        from . import database_manager

        data, found = database_manager.get_data_checked(DB_PATH)
    except Exception:
        return []
    rows = data.get("rows") if found and isinstance(data, dict) else None
    return [{"action": str(r.get("action") or ""), "combo": str(r.get("combo") or "")}
            for r in rows or [] if isinstance(r, dict)][:MAX_ROWS]


def save(rows: List[Dict[str, str]]) -> bool:
    rows = [{"action": str(r.get("action") or ""), "combo": str(r.get("combo") or "")} for r in rows][:MAX_ROWS]
    try:
        from . import database_manager

        ok = bool(database_manager.set_data(DB_PATH, {"rows": rows}))
    except Exception:
        logger.warning("Couldn't save quick-action hotkeys", exc_info=True)
        ok = False
    apply(rows)
    return ok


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
