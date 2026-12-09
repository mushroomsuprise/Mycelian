#!/usr/bin/env python3
# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""The update check always finishes: its poll timer stops and the check is released.

NiceGUI timers ignore the callback's return value, so the check has to cancel its
own poll timer. A second "safety" timer used to pause the poll after the worker
finished but before the result was read, leaving the check running forever.
"""

from __future__ import annotations

import sys
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from modules import updater  # noqa: E402


class _FakeTimer:
    def __init__(self, interval, callback, once=False):
        self.interval = interval
        self.callback = callback
        self.once = once
        self.cancelled = False
        self.active = True

    def cancel(self):
        self.cancelled = True

    def deactivate(self):
        self.active = False


class _Scheduler:
    def __init__(self):
        self.timers = []

    def __call__(self, interval, callback, *, once=False, active=True):
        timer = _FakeTimer(interval, callback, once)
        self.timers.append(timer)
        return timer

    def live(self):
        return [t for t in self.timers if not t.cancelled and not t.once]

    def tick(self):
        for timer in list(self.live()):
            if timer.active:
                timer.callback()


class UpdateCheckPollTests(unittest.TestCase):
    def setUp(self):
        self.sched = _Scheduler()
        self.release = threading.Event()
        self.result = {"value": None}
        self.work = mock.MagicMock()

        async def fake_check(_version, *, force_refresh=False):
            self.release.wait(5)
            return self.result["value"]

        settings = SimpleNamespace(version="1.20.0", auto_update=True)
        patches = [
            mock.patch.object(updater, "app_schedule", self.sched),
            mock.patch.object(updater, "check_for_updates", fake_check),
            mock.patch.object(updater, "notify_progress", return_value=self.work),
            mock.patch.object(updater, "notify"),
            mock.patch.object(updater, "last_update_check_error", return_value=None),
            mock.patch(
                "modules.database_manager.database_manager",
                SimpleNamespace(_initialized=True),
            ),
            mock.patch(
                "modules.dataobjects.state_manager",
                SimpleNamespace(get_app_settings=lambda: settings),
            ),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        self.mgr = updater.UpdateManager()
        self.mgr._dialog_is_open = lambda: False

    def _run_until_released(self):
        self.mgr.trigger_manual_check()
        self.assertTrue(self.mgr.is_checking)
        self.sched.tick()  # worker still blocked
        self.assertTrue(self.mgr.is_checking)
        self.release.set()
        for _ in range(200):
            if not self.mgr.is_checking:
                break
            threading.Event().wait(0.01)
            self.sched.tick()

    def test_up_to_date_finishes_and_cancels_timer(self):
        self._run_until_released()
        self.assertFalse(self.mgr.is_checking)
        self.assertEqual(self.mgr.last_check_result, "up_to_date")
        self.assertEqual(self.sched.live(), [])
        self.work.done.assert_called_once()

    def test_result_is_reported_once(self):
        self._run_until_released()
        for _ in range(5):
            self.sched.tick()
        self.work.done.assert_called_once()

    def test_timeout_releases_check_once(self):
        clock = {"now": 1000.0}
        with mock.patch.object(updater.time, "monotonic", lambda: clock["now"]):
            self.mgr.trigger_manual_check()
            self.sched.tick()
            self.assertTrue(self.mgr.is_checking)
            clock["now"] += updater.CHECK_TIMEOUT_SECONDS + 1
            self.sched.tick()
            self.assertFalse(self.mgr.is_checking)
            self.assertEqual(self.mgr.last_check_result, "error")
            self.assertEqual(self.sched.live(), [])
            self.sched.tick()
        self.work.done.assert_called_once()
        self.release.set()

    def test_manual_click_while_checking_says_so(self):
        self.mgr._check_running = True
        self.mgr.trigger_manual_check()
        updater.notify.assert_called_once()
        self.assertEqual(self.sched.timers, [])


if __name__ == "__main__":
    unittest.main()
