# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Tests for ``modules.reconnect``: delays, wake-ups and WebSocket time limits."""

from __future__ import annotations

import socket
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pytest
import websocket

from modules import reconnect
from modules.reconnect import Backoff, StopSignal, notify_network_restored, run_websocket


@pytest.fixture
def clock(monkeypatch):
    now = [100.0]
    monkeypatch.setattr(reconnect.time, "monotonic", lambda: now[0])
    monkeypatch.setattr(reconnect.random, "uniform", lambda a, b: 0.0)
    return now


def test_backoff_grows_to_the_cap(clock):
    b = Backoff(2, 30)
    assert [b.next() for _ in range(6)] == [2, 4, 8, 16, 30, 30]
    b.reset()
    assert b.next() == 2


def test_backoff_resets_only_after_a_stable_connection(clock):
    b = Backoff(2, 60, stable_after=60)
    b.next()
    b.connected()
    clock[0] += 5  # accepted, then dropped straight away
    assert b.next() == 4
    b.connected()
    clock[0] += 30
    b.connected()  # another "connected" message doesn't restart the count
    clock[0] += 30
    assert b.next() == 2
    # The old connection doesn't count for the next failure.
    clock[0] += 500
    assert b.next() == 4


def test_backoff_starts_over_when_the_network_returns(clock):
    b = Backoff(2, 60)
    for _ in range(5):
        b.next()
    notify_network_restored()
    assert [b.next(), b.next()] == [2, 4]


def test_jitter_only_lengthens(monkeypatch):
    b = Backoff(10, 10)
    values = [b.next() for _ in range(200)]
    assert min(values) >= 10 and max(values) <= 12 and len(set(values)) > 1


def test_stop_signal_basics():
    s = StopSignal()
    assert not s.is_set() and s.wait(0.01) is False
    s.set()
    assert s.is_set() and s.wait() is True and s.wait(5) is True
    s.clear()
    assert not s.is_set()


def test_network_restored_ends_a_long_wait_but_not_an_endless_one():
    timed, endless = StopSignal(), StopSignal()
    results = {}
    threads = [
        threading.Thread(target=lambda: results.update(timed=timed.wait(30)), daemon=True),
        threading.Thread(target=lambda: results.update(endless=endless.wait()), daemon=True),
    ]
    for t in threads:
        t.start()
    time.sleep(0.1)
    notify_network_restored()
    threads[0].join(5)
    assert results == {"timed": False}
    endless.set()
    threads[1].join(5)
    assert results["endless"] is True


class App:
    def __init__(self, on_open=None):
        self.on_open = on_open
        self.closed = 0
        self.kwargs = None
        self.sock = None
        self.during = lambda: None

    def close(self):
        self.closed += 1

    def run_forever(self, **kwargs):
        self.kwargs = kwargs
        self.during()
        self.on_open(self)
        return "ran"


def test_run_websocket_passes_options_and_relaxes_the_timeout():
    opened, timeouts = [], []

    class Sock:
        settimeout = staticmethod(timeouts.append)

    app = App(on_open=opened.append)
    app.sock = Sock()
    assert run_websocket(app, StopSignal(), ping_interval=20, ping_timeout=10, sslopt={"a": 1}) == "ran"
    assert app.kwargs == {"ping_interval": 20, "ping_timeout": 10, "sslopt": {"a": 1}}
    assert opened == [app] and timeouts == [30 + reconnect.CONNECT_TIMEOUT_S]


def test_run_websocket_honours_a_stop_it_nearly_missed():
    stop, opened = StopSignal(), []
    app = App(on_open=opened.append)
    app.during = stop.set
    run_websocket(app, stop, ping_interval=20, ping_timeout=10)
    assert app.closed == 1 and opened == []
    again = App()
    assert run_websocket(again, stop, ping_interval=20, ping_timeout=10) is False
    assert again.kwargs is None


def test_run_websocket_gives_up_on_a_silent_server(monkeypatch):
    """A server that takes the connection but never answers used to hang the worker for good."""
    monkeypatch.setattr(reconnect, "CONNECT_TIMEOUT_S", 0.3)
    server = socket.create_server(("127.0.0.1", 0))
    errors = []
    try:
        app = websocket.WebSocketApp(f"ws://127.0.0.1:{server.getsockname()[1]}/",
                                     on_error=lambda _ws, e: errors.append(e))
        worker = threading.Thread(
            target=lambda: run_websocket(app, StopSignal(), ping_interval=20, ping_timeout=10), daemon=True)
        worker.start()
        worker.join(10)
        assert not worker.is_alive() and errors
    finally:
        server.close()
        websocket.setdefaulttimeout(None)
