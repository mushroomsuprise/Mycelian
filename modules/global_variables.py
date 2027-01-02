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
import math
import re
import threading
import time
from typing import Any, Dict, Optional, Union

from .hub_safe_lock import HubSafeLock, HubSafeRLock

logger = logging.getLogger(__name__)

DB_PATH = "Connectors/GlobalVariables"
MAX_NAME = 64
MAX_VALUE = 2000
MAX_VARIABLES = 500
SAVE_DELAY_S = 1.0
# A variable that keeps changing is still saved about this often.
MAX_SAVE_WAIT_S = 5.0
# After a failed database read, wait this long before reading again.
RETRY_READ_S = 30.0

Number = Union[int, float]
_NAME_BAD = re.compile(r"[^a-z0-9_]+")


def clean_name(name: Any) -> str:
    text = _NAME_BAD.sub("_", str(name or "").strip().lower()).strip("_")
    return text[:MAX_NAME]


_PLAIN_NUMBER = re.compile(r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?")


def _number(value: Any) -> Optional[Number]:
    """The number *value* means, or None to keep it as text.

    Text stays text when turning it into a number would change it: leading
    zeros ("007"), underscores ("1_000"), "nan"/"inf", or more than 15 digits
    (IDs such as a Discord user ID would lose digits as a float).
    """
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return value if math.isfinite(value) else None
    text = str(value).strip() if value is not None else ""
    if not _PLAIN_NUMBER.fullmatch(text):
        return None
    digits = text.lstrip("+-")
    if len(digits) > 1 and digits[0] == "0" and digits[1].isdigit():
        return None
    if sum(ch.isdigit() for ch in digits.split("e")[0].split("E")[0]) > 15:
        return None
    try:
        num = float(text)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(num):
        return None
    return int(num) if num.is_integer() and abs(num) < 1e15 else num


def _tidy(num: float) -> Number:
    num = round(num, 6)
    return int(num) if float(num).is_integer() else num


class GlobalVariables:
    def __init__(self) -> None:
        self._lock = HubSafeRLock()
        self._values: Dict[str, Any] = {}
        self._loaded = False
        self._retry_at = 0.0
        # Changes made before the stored values could be read. Only these are
        # written (one key at a time) so a failed read never replaces the saved
        # set with just the new values.
        self._dirty: set = set()
        self._deleted: set = set()
        # Counters changed while their stored value is unknown: how much to add to it.
        self._unknown_steps: Dict[str, Number] = {}
        self._timer: Optional[threading.Timer] = None
        self._waiting_since = 0.0
        self._flush_registered = False

    # -- storage ---------------------------------------------------------------------

    def _ensure_loaded(self) -> None:
        if self._loaded or time.monotonic() < self._retry_at:
            return
        try:
            from . import database_manager

            data, ok = database_manager.get_data_checked(DB_PATH)
        except Exception:
            logger.debug("global variables: load failed", exc_info=True)
            data, ok = {}, False
        if not ok:
            # A failed or timed-out read looks like "no variables". Try again
            # later and never write the whole set back until a read works.
            self._retry_at = time.monotonic() + RETRY_READ_S
            logger.warning("Global variables couldn't be read; changes are kept and saved one by one")
            return
        self._loaded = True
        stored: Dict[str, Any] = {}
        if isinstance(data, dict):
            for key, value in data.items():
                name = clean_name(key)
                if name and isinstance(value, (str, int, float)) and not isinstance(value, bool):
                    stored[name] = value
        # Changes made while unreadable win over the stored values.
        for name in self._deleted:
            stored.pop(name, None)
        for name in self._dirty:
            if name in self._values:
                stored[name] = self._values[name]
        for name, step in self._unknown_steps.items():
            stored[name] = _tidy((_number(stored.get(name)) or 0) + step)
        self._values = stored
        changed = bool(self._dirty or self._deleted or self._unknown_steps)
        self._dirty.clear()
        self._deleted.clear()
        self._unknown_steps.clear()
        if changed:
            self._schedule_save()

    def _schedule_save(self) -> None:
        now = time.monotonic()
        if self._timer is None:
            self._waiting_since = now
        elif now - self._waiting_since >= MAX_SAVE_WAIT_S - SAVE_DELAY_S:
            return  # it has been put off long enough: let it run
        else:
            self._timer.cancel()
        self._timer = threading.Timer(SAVE_DELAY_S, self.save_now)
        self._timer.daemon = True
        self._timer.start()
        if not self._flush_registered:
            self._flush_registered = True
            try:
                from .shutdown import register_shutdown_flush

                register_shutdown_flush("global_variables", self.flush)
            except Exception:
                logger.debug("global variables: shutdown flush not registered", exc_info=True)

    def flush(self) -> None:
        """Save now if a save is waiting (used at shutdown)."""
        with self._lock:
            pending = self._timer is not None
            if self._timer is not None:
                self._timer.cancel()
        if pending:
            self.save_now()

    def save_now(self) -> None:
        with self._lock:
            self._ensure_loaded()
            if self._timer is not None:
                self._timer.cancel()
            self._timer = None
            loaded = self._loaded
            data = dict(self._values)
            dirty = {k: self._values[k] for k in self._dirty if k in self._values}
            deleted = set(self._deleted)
        try:
            from . import database_manager

            if loaded:
                database_manager.set_data(DB_PATH, data)
                return
            # Not readable yet: write only what changed, key by key.
            if dirty:
                database_manager.update_data(DB_PATH, dirty)
            for name in deleted:
                database_manager.delete_data(f"{DB_PATH}/{name}")
        except Exception:
            logger.warning("Couldn't save global variables", exc_info=True)

    def _mark_changed(self, key: str, deleted: bool = False) -> None:
        if self._loaded:
            return
        self._unknown_steps.pop(key, None)
        if deleted:
            self._dirty.discard(key)
            self._deleted.add(key)
        else:
            self._deleted.discard(key)
            self._dirty.add(key)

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
            old = self._values.get(key)
            self._values[key] = stored
            self._mark_changed(key)
            self._schedule_save()
        if old is None or old != stored:
            _emit_changed(key, stored, old)
        return stored

    def change(self, name: Any, op: str, amount: Any = 1) -> Optional[Number]:
        """Counter: ``add`` / ``subtract`` *amount*, or ``reset`` to 0. A non-number counts as 0."""
        key = clean_name(name)
        if not key:
            return None
        step = _number(amount)
        step = 1 if step is None else step
        with self._lock:  # RLock: set() re-enters, so read and write happen together
            self._ensure_loaded()
            unknown = not self._loaded and op != "reset" and key not in self._dirty | self._deleted
            steps = self._unknown_steps.get(key, 0)
            if unknown:  # set() below must not read the stored values halfway through
                self._retry_at = max(self._retry_at, time.monotonic() + 1.0)
            current = _number(self._values.get(key)) or 0
            if op == "reset":
                new: Number = 0
            elif op == "subtract":
                new = _tidy(current - step)
            else:
                new = _tidy(current + step)
            stored = self.set(key, new)
            if unknown and stored is not None:
                # Counts from 0 until the stored value can be read, then is added to it.
                self._dirty.discard(key)
                self._unknown_steps[key] = _tidy(steps + (-step if op == "subtract" else step))
            return stored

    def delete(self, name: Any) -> bool:
        key = clean_name(name)
        with self._lock:
            self._ensure_loaded()
            if key not in self._values:
                return False
            old = self._values.pop(key)
            self._mark_changed(key, deleted=True)
            self._schedule_save()
        _emit_changed(key, "", old, deleted=True)
        return True


def _tell_overlays(name: str, value: Any, deleted: bool) -> None:
    try:
        from .overlay_numbers import variable_changed

        variable_changed(name, value, deleted)
    except Exception:
        logger.debug("overlays weren't told about %r", name, exc_info=True)


def _emit_changed(name: str, value: Any, old: Any, deleted: bool = False) -> None:
    """Fire the "Variable changed" connector trigger.

    A change made by a connector carries that connector's id (it won't run from its
    own change) and a chain depth; past the limit the event is dropped so connectors
    that change each other's variables can't loop forever.
    """
    _tell_overlays(name, value, deleted)
    try:
        from .connector_core import chain_fields
        from .connector_integration import emit_event

        chain = chain_fields()
        if chain is None:
            logger.debug("variable_changed for %r dropped: connector chain too deep", name)
            return
        fields = {"variable": name, "value": value, "old_value": "" if old is None else old, "deleted": deleted}
        fields.update(chain)
        emit_event("variables", "variable_changed", fields)
    except Exception:
        logger.debug("variable_changed connector event skipped", exc_info=True)


_instance: Optional[GlobalVariables] = None
_instance_lock = HubSafeLock()


def get_global_variables() -> GlobalVariables:
    global _instance
    with _instance_lock:
        if _instance is None:
            _instance = GlobalVariables()
        return _instance
