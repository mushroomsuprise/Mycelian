# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Settings and lists a feature keeps in the database, safe when the database can't be read.

A failed read looks like "nothing stored yet". A feature that carries on with its defaults and
then saves would replace the user's settings with them. So after a failed read, a feature built
on :class:`StoredState` keeps running on its defaults, but saves nothing until the stored data
was read after all. One background thread keeps trying, because a read from an online database
can take half a minute and must not hold up the window, chat or overlays.
"""

from __future__ import annotations

import itertools
import logging
import threading
import weakref
from typing import Any, Dict, List, Optional, Tuple

from .hub_safe_lock import HubSafeLock
from .reconnect import StopSignal

logger = logging.getLogger(__name__)

RETRY_DELAYS_S = (5.0, 10.0, 20.0, 40.0, 60.0)  # then every 60 seconds

_retry_lock = HubSafeLock()
_unread: "weakref.WeakSet[StoredState]" = weakref.WeakSet()
_retry_thread: Optional[threading.Thread] = None


class StoredState:
    """Base of a feature with stored data. Expects a re-entrant ``self._lock``.

    A subclass names its database paths, fills itself in ``_apply_stored`` and asks
    ``_may_save`` before every write.
    """

    stored_name = ""  # for the log
    stored_paths: Tuple[str, ...] = ()
    _lock: Any
    _loaded = False
    _read_failed = False

    # -- for each feature to fill in ----------------------------------------------------

    def _apply_stored(self, *documents: Any) -> None:
        """Take over what was read: one document per path, None or {} when nothing is stored."""
        raise NotImplementedError

    def _recovered(self) -> None:
        """The stored data was read after all. Runs on the retry thread."""

    # -- reading and saving -------------------------------------------------------------

    @property
    def stored_unread(self) -> bool:
        """True while the stored data couldn't be read, so what is shown now are the defaults."""
        return self._read_failed

    def _read_stored(self) -> None:
        """Read once. After a failure this returns at once and the retry thread takes over."""
        if self._loaded or self._read_failed:
            return
        if not self._try_read():
            logger.warning("%s: the saved settings could not be read. Nothing is saved until they are.", self.stored_name)
            _retry_later(self)

    def _may_save(self) -> bool:
        """Whether a write is safe: False while it could replace data that wasn't read."""
        if self._read_failed:
            logger.debug("%s: not saved, the stored data could not be read yet", self.stored_name)
        return not self._read_failed

    def _with_unsaved(self, stored: List[Dict[str, Any]], current: List[Dict[str, Any]], key: str) -> List[Dict[str, Any]]:
        """*stored*, plus what came in while it couldn't be read."""
        if not self._read_failed:
            return stored
        known = {row.get(key) for row in stored}
        return stored + [row for row in current if row.get(key) not in known]

    def _try_read(self) -> bool:
        documents = self._documents()
        with self._lock:
            if self._loaded:
                return True  # another thread was faster
            if documents is None:
                self._read_failed = True
                return False
            try:
                self._apply_stored(*documents)
            except Exception:
                logger.warning("%s: the saved settings could not be used", self.stored_name, exc_info=True)
            self._loaded, self._read_failed = True, False
            return True

    def _documents(self) -> Optional[List[Any]]:
        """What is stored, or None when any of it couldn't be read."""
        documents = []
        try:
            from . import database_manager

            for path in self.stored_paths:
                document, ok = database_manager.get_data_checked(path)
                if not ok:
                    return None
                documents.append(document)
        except Exception:
            logger.debug("%s: read failed", self.stored_name, exc_info=True)
            return None
        return documents


def _retry_later(owner: StoredState) -> None:
    global _retry_thread
    with _retry_lock:
        _unread.add(owner)
        if _retry_thread is None:
            _retry_thread = threading.Thread(target=_retry_loop, name="StoredStateRetry", daemon=True)
            _retry_thread.start()


def _shutting_down() -> bool:
    from .shutdown import is_shutdown_in_progress

    return is_shutdown_in_progress()


def _retry_loop() -> None:
    global _retry_thread
    signal = StopSignal()  # also wakes when the internet comes back
    for delay in itertools.chain(RETRY_DELAYS_S, itertools.repeat(RETRY_DELAYS_S[-1])):
        signal.wait(delay)
        if _shutting_down():
            return
        retry_unread()
        with _retry_lock:
            if not _unread:
                _retry_thread = None
                return


def retry_unread() -> None:
    """Try once more for every feature whose stored data couldn't be read."""
    from .database_manager import quiet_notifications

    with _retry_lock:
        waiting = list(_unread)
    for owner in waiting:
        with quiet_notifications():  # the user already knows the database has a problem
            if not owner._try_read():
                continue
        with _retry_lock:
            _unread.discard(owner)
        if _shutting_down():
            return
        logger.info("%s: the saved settings were read after all", owner.stored_name)
        try:
            owner._recovered()
        except Exception:
            logger.warning("%s: could not continue with the saved settings", owner.stored_name, exc_info=True)
