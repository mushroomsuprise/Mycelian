# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Shared reconnect behaviour for every integration that keeps its own connection.

* :class:`Backoff` - growing delays with jitter. The delay goes back to the start only
  after a connection has stayed up for a while, so a server that accepts and then drops
  us straight away is not hammered.
* :class:`StopSignal` - a ``threading.Event`` stand-in whose timed waits also end when
  the internet comes back, so nobody sits out a long delay on a working network.
* :func:`run_websocket` - ``WebSocketApp.run_forever`` with a limit on how long the
  connection and handshake may take. The library has none by default and can hang.

``connection_monitor`` calls :func:`notify_network_restored`.
"""

from __future__ import annotations

import logging
import random
import threading
import time
import weakref
from typing import Any, Optional

from .hub_safe_lock import HubSafeLock

logger = logging.getLogger(__name__)

CONNECT_TIMEOUT_S = 15.0
STABLE_AFTER_S = 60.0
JITTER = 0.2

_signals_lock = HubSafeLock()
_signals: "weakref.WeakSet[StopSignal]" = weakref.WeakSet()
_network_generation = 0


def notify_network_restored() -> None:
    """End every pending reconnect delay: the internet is back or the computer woke up."""
    global _network_generation
    with _signals_lock:
        _network_generation += 1
        signals = list(_signals)
    for signal in signals:
        signal.wake()


def network_generation() -> int:
    """Goes up each time the network comes back, for loops that sleep in small steps."""
    return _network_generation


class StopSignal:
    """``threading.Event`` whose timed ``wait`` also returns (False) on :meth:`wake`."""

    def __init__(self) -> None:
        self._cond = threading.Condition()
        self._flag = False
        self._wakes = 0
        with _signals_lock:
            _signals.add(self)

    def is_set(self) -> bool:
        return self._flag

    def set(self) -> None:
        with self._cond:
            self._flag = True
            self._cond.notify_all()

    def clear(self) -> None:
        with self._cond:
            self._flag = False

    def wake(self) -> None:
        with self._cond:
            self._wakes += 1
            self._cond.notify_all()

    def wait(self, timeout: Optional[float] = None) -> bool:
        with self._cond:
            seen = self._wakes
            self._cond.wait_for(
                lambda: self._flag or (timeout is not None and self._wakes != seen),
                timeout,
            )
            return self._flag


class Backoff:
    """Delays between attempts: ``first``, then ``factor`` times longer up to ``maximum``."""

    def __init__(
        self,
        first: float = 2.0,
        maximum: float = 60.0,
        factor: float = 2.0,
        stable_after: float = STABLE_AFTER_S,
    ) -> None:
        self.first = first
        self.maximum = maximum
        self.factor = factor
        self.stable_after = stable_after
        self._delay = first
        self._up_since: Optional[float] = None
        self._generation = _network_generation

    def connected(self) -> None:
        """Call when a connection is fully up (signed in, not merely opened)."""
        if self._up_since is None:
            self._up_since = time.monotonic()

    def reset(self) -> None:
        self._delay = self.first
        self._up_since = None

    def next(self) -> float:
        """Seconds to wait before the next attempt. Call after a failure or a drop."""
        up_since, self._up_since = self._up_since, None
        stable = up_since is not None and time.monotonic() - up_since >= self.stable_after
        if stable or self._generation != _network_generation:
            self._delay = self.first
        self._generation = _network_generation
        delay = self._delay
        self._delay = min(delay * self.factor, self.maximum)
        return delay + random.uniform(0.0, delay * JITTER)


def run_websocket(
    app: Any, stop: Any, *, ping_interval: float, ping_timeout: float, **kwargs: Any
) -> Any:
    """Run a ``websocket.WebSocketApp`` until it closes; blocks like ``run_forever``.

    ``stop`` is checked again once the socket opens, because closing an app before
    ``run_forever`` has begun is otherwise forgotten by the library.
    """
    if stop.is_set():
        return False
    try:
        import websocket

        # Read by run_forever for the connect and the TLS/WebSocket handshake.
        websocket.setdefaulttimeout(CONNECT_TIMEOUT_S)
    except Exception:
        logger.debug("could not set the WebSocket connect timeout", exc_info=True)

    on_open = getattr(app, "on_open", None)

    def opened(ws: Any, *args: Any) -> None:
        if stop.is_set():
            ws.close()
            return
        sock = getattr(ws, "sock", None)
        if hasattr(sock, "settimeout"):
            # Pings now decide whether the link is alive; a quiet one must not time out.
            sock.settimeout(ping_interval + ping_timeout + CONNECT_TIMEOUT_S)
        if on_open is not None:
            on_open(ws, *args)

    app.on_open = opened
    return app.run_forever(ping_interval=ping_interval, ping_timeout=ping_timeout, **kwargs)
