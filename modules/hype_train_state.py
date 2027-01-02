# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""The Twitch hype train that runs right now, so an overlay that (re)loads can show it at once.

``web_engine.hype_train_status_update`` passes every update through :meth:`HypeTrainState.note`, which
remembers it and adds ``window_seconds``: how long the train had when its end time was set. Train
meters need that to draw the countdown bar. ``hype_train_request_state`` answers with :meth:`current`.
"""

from __future__ import annotations

import time
from datetime import datetime, timezone
from typing import Any, Callable, Dict, Optional

from .hub_safe_lock import HubSafeLock

DEFAULT_WINDOW_S = 300.0  # a train without an end time runs for five minutes, as the overlays assume


def _timestamp(value: Any) -> Optional[float]:
    try:
        when = datetime.fromisoformat(str(value).strip().replace("Z", "+00:00"))
        return (when if when.tzinfo else when.replace(tzinfo=timezone.utc)).timestamp()
    except (ValueError, OverflowError, OSError):
        return None


class HypeTrainState:
    def __init__(self, clock: Callable[[], float] = time.time) -> None:
        self._clock = clock
        self._lock = HubSafeLock()
        self._last: Dict[str, Any] = {}
        self._ends_at = 0.0
        self._window = 0.0
        self._ended = False  # we saw a train end (not: Mycelian started after it did)

    def note(self, status: Dict[str, Any]) -> Dict[str, Any]:
        """Remember this update; returns it with ``window_seconds`` while the train runs."""
        now = self._clock()
        status = dict(status)
        with self._lock:
            if not status.get("active"):
                self._last, self._ends_at, self._window, self._ended = {}, 0.0, 0.0, True
                return status
            if status.get("event_type") == "start" or self._ends_at <= now:
                self._last = {}  # a new train: nothing of the last one (its end may never have come)
            ends_at = _timestamp(status.get("expires_at")) if status.get("expires_at") else None
            if ends_at is None:
                ends_at = now + DEFAULT_WINDOW_S
            # Every contribution repeats the same end time; a new level sets a later one.
            if not self._last or abs(ends_at - self._ends_at) > 1:
                self._ends_at, self._window = ends_at, max(1.0, ends_at - now)
            status["window_seconds"] = round(self._window, 1)
            # An update can leave out what an earlier one said (the start has no goal).
            self._last = {**self._last, **status}
            return status

    def current(self) -> Dict[str, Any]:
        """The running train (with ``seconds_left``), or ``{"active": False}``.

        ``ended`` tells a meter that still shows a train that it is over; after a restart of
        Mycelian nobody knows, and the meter keeps counting down by itself.
        """
        with self._lock:
            left = self._ends_at - self._clock()
            if not self._last:
                return {"active": False, "ended": self._ended}
            if left <= 0:  # its end never reached us
                return {"active": False, "ended": True}
            return {**self._last, "seconds_left": round(left, 1),
                    "expires_at": datetime.fromtimestamp(self._ends_at, timezone.utc).isoformat()}
