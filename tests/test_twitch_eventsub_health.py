#!/usr/bin/env python3
# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Tests for EventSub reconnecting health and keepalive log filter."""

from __future__ import annotations

import asyncio
import json
import logging
import sys
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from modules.log_filters import KeepaliveMissedFilter  # noqa: E402
from modules.twitch import (  # noqa: E402
    EVENTSUB_LIBRARY_RECONNECT_MAX_SEC,
    EVENTSUB_RESTART_AFTER_SEC,
    Twitch_API,
    attempt_auto_reconnect,
    is_twitch_disconnected_for_monitor,
    on_network_restored,
)


class EventSubReconnectingHealthTests(unittest.TestCase):
    def _api(self, *, reconnecting: bool, session=object(), ready: bool = True) -> Twitch_API:
        api = object.__new__(Twitch_API)
        api.eventsub = SimpleNamespace(
            _is_reconnecting=reconnecting,
            active_session=session,
        )
        api.is_connected = True
        api._eventsub_subscriptions_ready = ready
        return api

    def test_reconnecting_counts_as_live(self) -> None:
        api = self._api(reconnecting=True, session=None, ready=False)
        self.assertTrue(api._eventsub_is_reconnecting())
        self.assertTrue(api.is_eventsub_live())

    def test_idle_without_session_is_not_live(self) -> None:
        api = self._api(reconnecting=False, session=None, ready=False)
        self.assertFalse(api._eventsub_is_reconnecting())
        self.assertFalse(api.is_eventsub_live())

    def test_auto_reconnect_skipped_while_library_reconnecting(self) -> None:
        api = self._api(reconnecting=True)
        api.reconnect = MagicMock()
        with (
            patch("modules.twitch.twitch_has_tokens_configured", return_value=True),
            patch("modules.twitch.twitch_api", api),
        ):
            self.assertFalse(attempt_auto_reconnect())
        api.reconnect.assert_not_called()


class EventSubGaveUpTests(unittest.TestCase):
    """After a long outage twitchAPI stops trying but still looks connected."""

    def _api(self, *, reconnecting=False, tasks_done=(False, False), since=None) -> Twitch_API:
        api = object.__new__(Twitch_API)
        api.eventsub = SimpleNamespace(
            _is_reconnecting=reconnecting,
            active_session=object(),
            _running=True,
            _tasks=[SimpleNamespace(done=lambda d=d: d) for d in tasks_done],
        )
        api.is_connected = True
        api._eventsub_subscriptions_ready = True
        api._eventsub_reconnecting_since = since
        api.reconnect = MagicMock()
        return api

    def _disconnected(self, api) -> bool:
        with (
            patch("modules.twitch.twitch_has_tokens_configured", return_value=True),
            patch("modules.twitch.twitch_api", api),
        ):
            return is_twitch_disconnected_for_monitor()

    def test_healthy_and_retrying_sessions_are_left_alone(self) -> None:
        self.assertFalse(self._disconnected(self._api()))
        self.assertFalse(self._disconnected(self._api(reconnecting=True)))

    def test_ended_library_task_counts_as_disconnected(self) -> None:
        for done in ((True, False), (False, True)):
            for reconnecting in (True, False):
                self.assertTrue(self._disconnected(self._api(reconnecting=reconnecting, tasks_done=done)))

    def test_overdue_retry_counts_as_disconnected(self) -> None:
        since = time.monotonic() - EVENTSUB_LIBRARY_RECONNECT_MAX_SEC - 1
        self.assertTrue(self._disconnected(self._api(reconnecting=True, since=since)))

    def test_outage_end_restarts_only_a_slow_retry(self) -> None:
        now = time.monotonic()
        for since, tasks_done, reconnecting, expected in (
            (None, (False, False), False, 0),  # healthy
            (now, (False, False), True, 0),  # the library has only just started
            (now - EVENTSUB_RESTART_AFTER_SEC - 5, (False, False), True, 1),
            (None, (True, False), True, 1),  # gave up
        ):
            api = self._api(reconnecting=reconnecting, tasks_done=tasks_done, since=since)
            api.restart_eventsub_after_outage()
            self.assertEqual(api.reconnect.call_count, expected)

    def test_network_restored_waits_for_startup(self) -> None:
        api, staging = MagicMock(), threading.Event()
        called = threading.Event()
        api.restart_eventsub_after_outage.side_effect = called.set
        with (
            patch("modules.twitch.twitch_has_tokens_configured", return_value=True),
            patch("modules.twitch.twitch_api", api),
            patch("modules.twitch._staging_complete", staging),
        ):
            on_network_restored()
            self.assertFalse(called.wait(0.05))
            staging.set()
            on_network_restored()
            self.assertTrue(called.wait(5))

    def test_lost_subscriptions_need_two_checks(self) -> None:
        api = self._api()
        api._eventsub_expected_subs, api._eventsub_missing_checks = 3, 0
        api.eventsub._active_subscriptions = {"a": 1}
        self.assertFalse(api._eventsub_lost_subscriptions())  # may still be re-subscribing
        self.assertTrue(api._eventsub_lost_subscriptions())
        api.eventsub._active_subscriptions = {"a": 1, "b": 2, "c": 3}
        self.assertFalse(api._eventsub_lost_subscriptions())
        self.assertEqual(api._eventsub_missing_checks, 0)

    def test_real_library_giving_up_is_noticed(self) -> None:
        """The installed twitchAPI, connected to a local server that then goes away."""
        import aiohttp
        from aiohttp import web
        from twitchAPI.eventsub.websocket import EventSubWebsocket

        loop = asyncio.new_event_loop()
        runner_box, sockets = {}, []

        async def handler(request):
            ws = web.WebSocketResponse()
            await ws.prepare(request)
            sockets.append(ws)
            await ws.send_str(json.dumps({
                "metadata": {"message_type": "session_welcome"},
                "payload": {"session": {"id": "s1", "keepalive_timeout_seconds": 1, "status": "connected"}},
            }))
            async for _ in ws:
                pass
            return ws

        async def serve():
            app = web.Application()
            app.router.add_get("/ws", handler)
            runner = runner_box["runner"] = web.AppRunner(app, shutdown_timeout=0.1)
            await runner.setup()
            site = web.TCPSite(runner, "127.0.0.1", 0)
            await site.start()
            return site._server.sockets[0].getsockname()[1]

        async def go_away():
            for ws in sockets:
                await ws.close()
            await runner_box["runner"].cleanup()

        server = threading.Thread(target=loop.run_forever, daemon=True)
        server.start()
        port = asyncio.run_coroutine_threadsafe(serve(), loop).result(10)
        fake_twitch = SimpleNamespace(
            has_required_auth=lambda *a: True,
            session_timeout=aiohttp.ClientTimeout(total=5),
            base_url="http://127.0.0.1:1/",
        )
        eventsub = EventSubWebsocket(fake_twitch, connection_url=f"ws://127.0.0.1:{port}/ws")
        eventsub.reconnect_delay_steps = [0, 0]
        api = self._api()
        api.eventsub = eventsub
        try:
            eventsub.start()
            self.assertTrue(api.is_eventsub_live())
            asyncio.run_coroutine_threadsafe(go_away(), loop).result(10)
            deadline = time.monotonic() + 10
            while api.is_eventsub_live() and time.monotonic() < deadline:
                time.sleep(0.05)
            self.assertFalse(api.is_eventsub_live())
            self.assertIsNotNone(eventsub.active_session)  # the library itself still says "connected"
            self.assertTrue(self._disconnected(api))
        finally:
            asyncio.run(eventsub.stop())
            loop.call_soon_threadsafe(loop.stop)
            server.join(5)


class KeepaliveMissedFilterTests(unittest.TestCase):
    def test_first_warning_passes_then_debug(self) -> None:
        filt = KeepaliveMissedFilter()
        first = logging.LogRecord(
            "twitchAPI.eventsub.websocket",
            logging.WARNING,
            __file__,
            1,
            "keepalive missed, connection lost. reconnecting...",
            (),
            None,
        )
        self.assertTrue(filt.filter(first))
        self.assertEqual(first.levelno, logging.WARNING)

        second = logging.LogRecord(
            "twitchAPI.eventsub.websocket",
            logging.WARNING,
            __file__,
            1,
            "keepalive missed, connection lost. reconnecting...",
            (),
            None,
        )
        self.assertTrue(filt.filter(second))
        self.assertEqual(second.levelno, logging.DEBUG)

    def test_unrelated_warnings_pass(self) -> None:
        filt = KeepaliveMissedFilter()
        record = logging.LogRecord(
            "twitchAPI.eventsub.websocket",
            logging.WARNING,
            __file__,
            1,
            "connection attempt failed, retry in 1 seconds...",
            (),
            None,
        )
        self.assertTrue(filt.filter(record))
        self.assertEqual(record.levelno, logging.WARNING)


if __name__ == "__main__":
    unittest.main()
