# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""A short, ordered list of user-made items (stream presets, soundboard pads) in the database.

Every item is a plain dict with an ``id`` and a ``name``. The list is stored in one document
as ``{"items": [...]}``. If the saved list can't be read, nothing is written over it.
"""

from __future__ import annotations

import copy
import logging
import uuid
from typing import Any, Callable, Dict, List, Optional

from .hub_safe_lock import HubSafeRLock

logger = logging.getLogger(__name__)

Item = Dict[str, Any]


class SavedItems:
    def __init__(self, path: str, clean: Callable[[Item], Optional[Item]], limit: int = 200) -> None:
        self.path = path
        self.limit = limit
        self._clean = clean
        self._lock = HubSafeRLock()
        self._items: Optional[List[Item]] = None

    def _tidy(self, raw: Any) -> Optional[Item]:
        if not isinstance(raw, dict):
            return None
        item = self._clean(raw)
        if item is not None:
            item["id"] = str(raw.get("id") or uuid.uuid4().hex[:12])
        return item

    def _load(self) -> Optional[List[Item]]:
        """The live list, or None while the database can't be read."""
        if self._items is None:
            try:
                from . import database_manager

                data, ok = database_manager.get_data_checked(self.path)
            except Exception:
                logger.debug("%s could not be read", self.path, exc_info=True)
                return None
            if not ok:
                return None
            rows = data.get("items") if isinstance(data, dict) else None
            self._items = [i for i in map(self._tidy, rows or []) if i is not None][:self.limit]
        return self._items

    def all(self) -> List[Item]:
        with self._lock:
            return copy.deepcopy(self._load() or [])

    def find(self, ref: Any) -> Optional[Item]:
        """By id, or by name ignoring case."""
        ref = str(ref or "").strip()
        items = self.all()
        found = next((i for i in items if i["id"] == ref), None)
        return found or next((i for i in items if ref and i["name"].casefold() == ref.casefold()), None)

    def _write(self, items: List[Item]) -> bool:
        try:
            from . import database_manager

            ok = bool(database_manager.set_data(self.path, {"items": items}))
        except Exception:
            logger.warning("%s could not be saved", self.path, exc_info=True)
            ok = False
        if ok:
            self._items = items
        return ok

    def save(self, raw: Item) -> Optional[Item]:
        """Add an item, or replace the one with the same id. None when it is invalid or not saved."""
        with self._lock:
            current = self._load()
            item = self._tidy(raw)
            if current is None or item is None:
                return None
            items = list(current)
            index = next((n for n, i in enumerate(items) if i["id"] == item["id"]), None)
            if index is None:
                if len(items) >= self.limit:
                    return None
                items.append(item)
            else:
                items[index] = item
            return copy.deepcopy(item) if self._write(items) else None

    def delete(self, item_id: str) -> bool:
        with self._lock:
            current = self._load()
            if current is None:
                return False
            return self._write([i for i in current if i["id"] != item_id])

    def move(self, item_id: str, step: int) -> bool:
        """Move an item *step* places (−1 is one up)."""
        with self._lock:
            items = list(self._load() or [])
            index = next((n for n, i in enumerate(items) if i["id"] == item_id), None)
            if index is None or not 0 <= index + step < len(items):
                return False
            items.insert(index + step, items.pop(index))
            return self._write(items)
