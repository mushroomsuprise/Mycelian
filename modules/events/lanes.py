# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Ordered worker threads ("lanes") for chatbot work that must not run on a platform's own loop.

Discord replies go back through the Discord client's loop, so chatbot work started on that
loop would wait on itself. YouTube polling shouldn't stall on chatbot lookups. Each lane is
one FIFO thread with its own asyncio loop, so jobs run in arrival order and the chatbot code
takes the same "running loop" paths it takes on the Twitch EventSub loop.

``"inline"`` (or an empty name) means run on the caller's thread.
"""

from __future__ import annotations

import asyncio
import collections
import concurrent.futures
import logging
import threading
from typing import Any, Callable, Dict, Optional

from ..hub_safe_lock import HubSafeLock

logger = logging.getLogger(__name__)

INLINE = "inline"


class OrderedLane:
    """One FIFO worker thread. A job whose future was cancelled before its turn is left out."""

    def __init__(self, name: str, thread_name: Optional[str] = None) -> None:
        self.name = name
        self._thread_name = thread_name or f"EventLane-{name}"
        self._cond = threading.Condition()
        self._jobs: "collections.deque" = collections.deque()
        self._pending = 0
        self._thread: Optional[threading.Thread] = None

    def busy(self) -> bool:
        with self._cond:
            return self._pending > 0

    def on_lane_thread(self) -> bool:
        return threading.current_thread() is self._thread

    def submit(self, fn: Callable[[], Any]) -> "concurrent.futures.Future":
        future: concurrent.futures.Future = concurrent.futures.Future()
        with self._cond:
            self._jobs.append((fn, future))
            self._pending += 1
            if self._thread is None or not self._thread.is_alive():
                self._thread = threading.Thread(
                    target=self._run, name=self._thread_name, daemon=True
                )
                self._thread.start()
            self._cond.notify()
        return future

    def run(self, fn: Callable[[], Any]) -> None:
        """Run *fn* on the lane (inline when already on it, so nested work can't deadlock)."""
        if self.on_lane_thread():
            fn()
            return
        self.submit(fn)

    def _run(self) -> None:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)

        async def _call(fn):
            return fn()

        while True:
            with self._cond:
                while not self._jobs:
                    self._cond.wait()
                fn, future = self._jobs.popleft()
            # A cancelled future can't take a result: trying would end this thread.
            wanted = future.set_running_or_notify_cancel()
            try:
                if wanted:
                    future.set_result(loop.run_until_complete(_call(fn)))
            except BaseException as exc:  # noqa: BLE001 - a lane job must never kill the lane
                logger.error("Event lane %s job failed: %s", self.name, exc, exc_info=True)
                future.set_exception(exc)
            finally:
                with self._cond:
                    self._pending -= 1


_lanes: Dict[str, OrderedLane] = {}
_lanes_lock = HubSafeLock()


def get_lane(name: str) -> OrderedLane:
    with _lanes_lock:
        lane = _lanes.get(name)
        if lane is None:
            lane = _lanes[name] = OrderedLane(name)
        return lane


def run_on_lane(name: Optional[str], fn: Callable[[], Any]) -> None:
    """Run *fn* on the named lane, or right here for ``"inline"`` / empty."""
    if not name or name == INLINE:
        fn()
        return
    get_lane(name).run(fn)
