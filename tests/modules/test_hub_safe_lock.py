#!/usr/bin/env python3
# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Greenlets on the overlay hub can share a lock held across a yielding DB read.

Freeze dumps from a cold start showed the WebEngine hub and the main window both
waiting on ``get_giveaway_manager``'s lock forever: a greenlet built the manager
under a plain ``threading.Lock`` and yielded inside the database read, then a second
overlay request blocked the hub thread on that lock, so the holder never resumed.
"""

from __future__ import annotations

import sys
import threading
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import gevent  # noqa: E402

from modules import giveaway_manager  # noqa: E402
from modules.hub_safe_lock import HubSafeLock, HubSafeRLock  # noqa: E402


def _run_on_hub_thread(fn, timeout: float = 5.0) -> dict:
    """Run ``fn`` on a fresh OS thread with its own gevent hub; report if it finished."""
    out: dict = {"done": False, "error": None}

    def target():
        try:
            fn()
            out["done"] = True
        except BaseException as e:  # pragma: no cover - reported to the test
            out["error"] = e

    t = threading.Thread(target=target, daemon=True)
    t.start()
    t.join(timeout)
    return out


class HubSafeLockTests(unittest.TestCase):
    def test_two_greenlets_share_lock_across_yield(self):
        lock = HubSafeLock()
        order = []

        def holder():
            with lock:
                order.append("a-in")
                gevent.sleep(0.05)  # what a hub DB read does while waiting
                order.append("a-out")

        def waiter():
            with lock:
                order.append("b")

        def scenario():
            a = gevent.spawn(holder)
            gevent.sleep(0)
            b = gevent.spawn(waiter)
            gevent.joinall([a, b], raise_error=True)

        out = _run_on_hub_thread(scenario)
        self.assertIsNone(out["error"])
        self.assertTrue(out["done"], "greenlets deadlocked on the lock")
        self.assertEqual(order, ["a-in", "a-out", "b"])

    def test_plain_thread_lock_semantics(self):
        lock = HubSafeLock()
        self.assertTrue(lock.acquire())
        self.assertTrue(lock.locked())
        self.assertFalse(lock.acquire(blocking=False))
        self.assertFalse(lock.acquire(timeout=0.01))
        lock.release()
        self.assertFalse(lock.locked())

    def test_hub_wait_honours_timeout(self):
        lock = HubSafeLock()
        lock.acquire()
        result = {}

        def scenario():
            result["got"] = gevent.spawn(lock.acquire, True, 0.05).get()

        out = _run_on_hub_thread(scenario)
        lock.release()
        self.assertTrue(out["done"])
        self.assertFalse(result["got"])

    def test_hub_waits_for_lock_held_by_native_thread_without_blocking(self):
        """A hub greenlet waiting on a lock a native thread holds lets others run."""
        for factory in (HubSafeLock, HubSafeRLock):
            lock = factory()
            holding = threading.Event()
            release = threading.Event()

            def native_holder():
                with lock:
                    holding.set()
                    release.wait(5)

            t = threading.Thread(target=native_holder, daemon=True)
            t.start()
            holding.wait(5)
            ticks = []

            def scenario():
                def ticker():
                    for _ in range(5):
                        ticks.append(1)
                        gevent.sleep(0.01)
                    release.set()

                waiter = gevent.spawn(lambda: lock.acquire() and lock.release())
                gevent.joinall([gevent.spawn(ticker), waiter], raise_error=True)

            out = _run_on_hub_thread(scenario)
            t.join(5)
            self.assertTrue(out["done"], f"{factory.__name__} blocked the hub")
            self.assertEqual(len(ticks), 5)

    def test_rlock_is_reentrant_per_thread(self):
        lock = HubSafeRLock()
        with lock:
            with lock:
                self.assertTrue(lock._is_owned())
        self.assertFalse(lock._is_owned())
        got = []
        lock.acquire()
        t = threading.Thread(target=lambda: got.append(lock.acquire(timeout=0.05)))
        t.start()
        t.join(2)
        lock.release()
        self.assertEqual(got, [False])

    def test_condition_over_hub_safe_locks(self):
        for factory in (HubSafeLock, HubSafeRLock):
            cond = threading.Condition(factory())
            flag = []

            def producer():
                with cond:
                    flag.append(1)
                    cond.notify()

            with cond:
                threading.Thread(target=producer, daemon=True).start()
                self.assertTrue(cond.wait_for(lambda: flag, timeout=2), factory.__name__)

    def test_concurrent_giveaway_requests_on_hub_build_one_manager(self):
        reads = []

        def slow_read(path):
            reads.append(path)
            gevent.sleep(0.05)  # cold-start Firebase read waiting on the hub
            return {}, True

        got = []

        def scenario():
            greenlets = [
                gevent.spawn(lambda: got.append(giveaway_manager.get_giveaway_manager()))
                for _ in range(4)
            ]
            gevent.joinall(greenlets, raise_error=True)

        with mock.patch.object(giveaway_manager, "_giveaway_manager", None), mock.patch(
            "modules.database_manager.get_data_checked", slow_read
        ), mock.patch("modules.shutdown.register_shutdown_flush"):
            out = _run_on_hub_thread(scenario)

        self.assertIsNone(out["error"])
        self.assertTrue(out["done"], "overlay requests deadlocked building the manager")
        self.assertEqual(len(got), 4)
        self.assertEqual(len({id(m) for m in got}), 1)
        self.assertEqual(len(reads), 1)


if __name__ == "__main__":
    unittest.main()
