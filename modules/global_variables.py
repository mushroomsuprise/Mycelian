# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Global variables: named values connectors set and every connector or chat command can read.

* Connectors write them with the *Set a variable* and *Change a counter* actions.
* Connector text reads them as ``{global.name}``; chatbot responses too.
* They are saved in the database (``Connectors/GlobalVariables``), so they survive restarts.

Names are lower-case letters, digits and ``_`` (other characters become ``_``). Values
are text or numbers; counters stay numbers.
"""

from __future__ import annotations

import logging
import re
import threading
from typing import Any, Dict, Optional, Union

logger = logging.getLogger(__name__)

DB_PATH = "Connectors/GlobalVariables"
MAX_NAME = 64
MAX_VALUE = 2000
MAX_VARIABLES = 500
SAVE_DELAY_S = 1.0

Number = Union[int, float]
_NAME_BAD = re.compile(r"[^a-z0-9_]+")


def clean_name(name: Any) -> str:
    text = _NAME_BAD.sub("_", str(name or "").strip().lower()).strip("_")
    return text[:MAX_NAME]


def _number(value: Any) -> Optional[Number]:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return value
    try:
        num = float(str(value).strip())
    except (TypeError, ValueError):
        return None
    return int(num) if num.is_integer() and abs(num) < 1e15 else num


def _tidy(num: float) -> Number:
    num = round(num, 6)
    return int(num) if float(num).is_integer() else num


class GlobalVariables:
    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._values: Dict[str, Any] = {}
        self._loaded = False
        self._timer: Optional[threading.Timer] = None

    # -- storage ---------------------------------------------------------------------

    def _ensure_loaded(self) -> None:
        if self._loaded:
            return
        self._loaded = True
        try:
            from . import database_manager

            data, found = database_manager.get_data_checked(DB_PATH)
        except Exception:
            logger.debug("global variables: load failed", exc_info=True)
            return
        if found and isinstance(data, dict):
            for key, value in data.items():
                name = clean_name(key)
                if name and isinstance(value, (str, int, float)) and not isinstance(value, bool):
                    self._values[name] = value

    def _schedule_save(self) -> None:
        if self._timer is not None:
            self._timer.cancel()
        self._timer = threading.Timer(SAVE_DELAY_S, self.save_now)
        self._timer.daemon = True
        self._timer.start()

    def save_now(self) -> None:
        with self._lock:
            self._timer = None
            data = dict(self._values)
        try:
            from . import database_manager

            database_manager.set_data(DB_PATH, data)
        except Exception:
            logger.warning("Couldn't save global variables", exc_info=True)

    # -- reads -----------------------------------------------------------------------

    def get(self, name: Any) -> Optional[Any]:
        with self._lock:
            self._ensure_loaded()
            return self._values.get(clean_name(name))

    def all(self) -> Dict[str, Any]:
        with self._lock:
            self._ensure_loaded()
            return dict(sorted(self._values.items()))

    # -- writes ----------------------------------------------------------------------

    def set(self, name: Any, value: Any) -> Optional[Any]:
        """Store *value* (a number stays a number). Returns the stored value, None for a bad name."""
        key = clean_name(name)
        if not key:
            return None
        num = _number(value)
        stored: Any = num if num is not None else str(value if value is not None else "")[:MAX_VALUE]
        with self._lock:
            self._ensure_loaded()
            if key not in self._values and len(self._values) >= MAX_VARIABLES:
                logger.warning("Global variables are full (%d); %r not saved", MAX_VARIABLES, key)
                return None
            self._values[key] = stored
            self._schedule_save()
        return stored

    def change(self, name: Any, op: str, amount: Any = 1) -> Optional[Number]:
        """Counter: ``add`` / ``subtract`` *amount*, or ``reset`` to 0. A non-number counts as 0."""
        key = clean_name(name)
        if not key:
            return None
        step = _number(amount)
        step = 1 if step is None else step
        with self._lock:
            self._ensure_loaded()
            current = _number(self._values.get(key)) or 0
            if op == "reset":
                new: Number = 0
            elif op == "subtract":
                new = _tidy(current - step)
            else:
                new = _tidy(current + step)
        return self.set(key, new)

    def delete(self, name: Any) -> bool:
        key = clean_name(name)
        with self._lock:
            self._ensure_loaded()
            if key not in self._values:
                return False
            del self._values[key]
            self._schedule_save()
        return True


_instance: Optional[GlobalVariables] = None
_instance_lock = threading.Lock()


def get_global_variables() -> GlobalVariables:
    global _instance
    with _instance_lock:
        if _instance is None:
            _instance = GlobalVariables()
        return _instance
