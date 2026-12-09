#!/usr/bin/env python3
# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Locks the overlay server's gevent hub can wait on without deadlocking.

Every overlay request runs as a greenlet on one OS thread (the WebEngine hub).
Database reads made from that thread wait by yielding to the hub so other overlay
requests keep being served. If a greenlet holds a plain ``threading.Lock`` across
such a read, the next greenlet that wants the same lock blocks the whole OS thread:
the holder can never resume to release it, so the overlay server and every other
thread that wants the lock (the main window included) hang for good.

That is what froze Mycelian on a cold start: many OBS sources connect at once,
each asks for a manager that is built lazily under a module lock, and the first
build reads the database.

``HubSafeLock`` and ``HubSafeRLock`` behave exactly like ``threading.Lock`` and
``threading.RLock`` everywhere except on a gevent hub thread, where waiting for a
lock someone else holds yields to the hub instead of blocking the thread. Ownership
is unchanged: an ``HubSafeRLock`` is still owned by an OS thread, so greenlets on
the hub thread re-enter it as they did a ``threading.RLock``.

Use these for every lock in app code. Off the hub, an uncontended acquire costs one
extra Python call.
"""

from __future__ import annotations

import sys
import threading
import time
from typing import Any, Optional

_POLL_SEC = 0.005


def _waiting_on_gevent_hub() -> bool:
    """True when the caller is a greenlet (not the hub itself) on a gevent hub thread."""
    if "gevent" not in sys.modules:
        return False
    try:
        from gevent import getcurrent
        from gevent._hub_local import get_hub_if_exists
    except Exception:
        return False
    hub = get_hub_if_exists()
    if hub is None:
        return False
    # The hub greenlet itself cannot sleep (gevent raises), so it blocks normally.
    return getcurrent() is not hub


def _acquire(lock: Any, blocking: bool, timeout: float) -> bool:
    if lock.acquire(False):
        return True
    if not blocking:
        return False
    if not _waiting_on_gevent_hub():
        return lock.acquire(True, timeout)
    from gevent import sleep

    deadline: Optional[float] = (
        None if timeout is None or timeout < 0 else time.monotonic() + timeout
    )
    while not lock.acquire(False):
        if deadline is not None and time.monotonic() >= deadline:
            return False
        sleep(_POLL_SEC)
    return True


class HubSafeLock:
    """``threading.Lock`` that a gevent hub thread waits on by yielding."""

    __slots__ = ("_lock",)

    def __init__(self) -> None:
        self._lock = threading.Lock()

    def acquire(self, blocking: bool = True, timeout: float = -1) -> bool:
        return _acquire(self._lock, blocking, timeout)

    def release(self) -> None:
        self._lock.release()

    def locked(self) -> bool:
        return self._lock.locked()

    def __enter__(self) -> bool:
        return _acquire(self._lock, True, -1)

    def __exit__(self, *exc: Any) -> None:
        self._lock.release()

    def _at_fork_reinit(self) -> None:
        self._lock._at_fork_reinit()

    def __repr__(self) -> str:
        return f"<HubSafeLock locked={self._lock.locked()}>"


class HubSafeRLock:
    """``threading.RLock`` that a gevent hub thread waits on by yielding."""

    __slots__ = ("_lock",)

    def __init__(self) -> None:
        self._lock = threading.RLock()

    def acquire(self, blocking: bool = True, timeout: float = -1) -> bool:
        return _acquire(self._lock, blocking, timeout)

    def release(self) -> None:
        self._lock.release()

    def locked(self) -> bool:
        """Whether any thread holds the lock (``threading.Condition`` binds this)."""
        return self._lock.locked()

    def __enter__(self) -> bool:
        return _acquire(self._lock, True, -1)

    def __exit__(self, *exc: Any) -> None:
        self._lock.release()

    def _at_fork_reinit(self) -> None:
        self._lock._at_fork_reinit()

    # threading.Condition uses these when present (as it does for an RLock).
    def _is_owned(self) -> bool:
        return self._lock._is_owned()

    def _release_save(self) -> Any:
        return self._lock._release_save()

    def _acquire_restore(self, state: Any) -> None:
        self._lock._acquire_restore(state)

    def __repr__(self) -> str:
        return f"<HubSafeRLock {self._lock!r}>"
