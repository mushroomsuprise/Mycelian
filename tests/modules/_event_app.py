# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""The app's real receivers behind the real event bus, for tests of what each one gets.

``_event_contracts.Capture`` fakes every destination and checks the payload that leaves the bus.
Here the destinations are real, so a test sees what they make of it: an overlay page is a Socket.IO
client connected to a running overlay server, alerts go through the rules into the real queue and
store, connectors run on their own thread, statistics go to a SQLite file. Only the edge of the app
is replaced: what the chatbot would post is recorded instead of sent.
"""

from __future__ import annotations

import asyncio
import itertools
import socket
import threading
from collections import defaultdict
from types import SimpleNamespace
from typing import Any, Dict, List

import socketio

from _twitch_wire import wait_until


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class OverlayPage:
    """One overlay as OBS opens it: a Socket.IO connection that writes down what it receives."""

    def __init__(self, engine: Any) -> None:
        self.engine = engine
        self.events: List[tuple] = []
        self._numbers = itertools.count(1)
        self.client = socketio.Client(reconnection=False)
        self.client.on("*", lambda name, data=None: self.events.append((name, data)))
        self.client.connect(f"http://127.0.0.1:{engine.port}", transports=["websocket"])

    def settle(self) -> "OverlayPage":
        """Wait until everything sent so far has arrived."""
        marker = f"test_marker_{next(self._numbers)}"
        self.engine.safe_emit(marker, {})
        wait_until(lambda: any(name == marker for name, _ in self.events), what="the overlay page")
        return self

    def got(self, name: str) -> List[Any]:
        self.settle()
        return [data for event, data in list(self.events) if event == name]

    def close(self) -> None:
        """Vanish, as a closed OBS source does. A polite goodbye would wait 3 seconds for an answer."""
        self.client.eio.ws.shutdown()


def start_server(template_dir: str) -> Any:
    from modules import web_engine as we

    engine = we.WebEngine(template_dir=template_dir, host="127.0.0.1", port=free_port())
    engine.start()
    wait_until(engine._port_is_open, what="the overlay server")
    return engine


class App:
    """The receivers, and what a test asks them afterwards."""

    def __init__(self, engine: Any, monkeypatch: Any, tmp_path: Any) -> None:
        self.engine = engine
        self.said: List[tuple] = []  # (text, targets) the chatbot would post
        self.runs: Dict[str, List[Dict[str, Any]]] = defaultdict(list)  # event type -> connector runs
        # The Twitch fixtures of the contract tests note a few calls here.
        self.raw: Dict[str, List[Any]] = defaultdict(list)
        self.calls = self.raw
        self._install(monkeypatch, tmp_path)
        self.page = OverlayPage(engine)

    def add(self, sink: str, payload: Any) -> None:
        self.raw[sink].append(payload)

    def _install(self, monkeypatch: Any, tmp_path: Any) -> None:
        from modules import (alert_processor, alert_rules, alertutils, bingo, chat_moderation, chat_pulse, chatbot,
                             chatbot_manager, connector_manager, live_platforms, statistics_manager, stream_sessions,
                             web_engine)
        from modules.events import bus as bus_mod
        from modules.uiwindows import activity_feed

        data = tmp_path / "data"
        data.mkdir()
        monkeypatch.setenv("MYCELIAN_DATA_DIR", str(data))
        monkeypatch.setattr(bus_mod, "_bus", None)
        monkeypatch.setattr(web_engine, "web_engine_instance", self.engine)

        monkeypatch.setattr(alert_processor, "ALERT_QUEUE", type(alert_processor.ALERT_QUEUE)())
        self.rules = alert_rules.AlertRules()
        monkeypatch.setattr(alert_rules, "get_rules", lambda: self.rules)
        monkeypatch.setattr(alertutils, "alert_state_manager", alertutils.AlertStateManager())
        monkeypatch.setattr(activity_feed.activity_feed_state, "live_alerts", [])
        self._feed = activity_feed.activity_feed_state
        self._queue = alert_processor

        self.stats = statistics_manager.StatisticsManager()
        monkeypatch.setattr(statistics_manager, "get_statistics_manager", lambda: self.stats)
        monkeypatch.setattr(connector_manager, "get_statistics_manager", lambda: self.stats)

        self.moderation = chat_moderation.ChatModeration()
        self.moderation.load = lambda: None
        monkeypatch.setattr(chat_moderation, "get_moderation", lambda: self.moderation)
        self.pulse = chat_pulse.ChatPulse()
        monkeypatch.setattr(chat_pulse, "_pulse", self.pulse)
        self.bingo = SimpleNamespace(is_open=True, chat=[], events=[])
        self.bingo.on_chat = lambda *a: self.bingo.chat.append(a)
        self.bingo.on_event = lambda name, event: self.bingo.events.append(name)
        monkeypatch.setattr(bingo, "get_bingo", lambda: self.bingo)
        self.streams = stream_sessions.StreamSessions()
        monkeypatch.setattr(stream_sessions, "get_stream_sessions", lambda: self.streams)
        monkeypatch.setattr(live_platforms, "chat_overlay_enabled", lambda flag: True)

        self.chatbot = chatbot_manager.ChatbotManager()
        monkeypatch.setattr(chatbot_manager, "get_manager", lambda: self.chatbot)
        monkeypatch.setattr(chatbot, "deliver_chatbot_output",
                            lambda text, targets=None, **kw: self.said.append((text, list(targets or []))) or True)
        self._start_connectors(monkeypatch, connector_manager)

    # -- connectors ----------------------------------------------------------------------

    def _start_connectors(self, monkeypatch: Any, module: Any) -> None:
        self.connectors = manager = module.ConnectorManager()
        monkeypatch.setattr(module, "get_manager", lambda: manager)
        monkeypatch.setattr(manager, "load_connectors", lambda: None)
        manager.start()
        # Not start_connector_thread(): that one starts a stopped loop again.
        loop = manager.connector_loop = asyncio.new_event_loop()
        self._connector_thread = threading.Thread(target=loop.run_forever, daemon=True, name="TestConnectors")
        self._connector_thread.start()
        loop.call_soon_threadsafe(manager.ensure_processing_task)
        wait_until(lambda: manager.event_queue is not None, what="the connector queue")

    def connect(self, event_type: str, **settings: Any) -> None:
        """Add a real connector for *event_type* whose action notes each run in :attr:`runs`."""
        from modules.connector_core import ActionType, BaseAction, Connector, TriggerType
        from modules.connector_triggers import create_trigger

        runs = self.runs

        class Note(BaseAction):
            async def execute(self, trigger_data, event_data):
                runs[event_type].append(dict(event_data))
                return True

        trigger = create_trigger(TriggerType(event_type), f"t-{event_type}", event_type, **settings)
        self.connectors.connectors[event_type] = Connector(
            event_type, event_type, trigger=trigger,
            actions=[Note(f"a-{event_type}", ActionType.SEND_CHAT_MESSAGE, "Note the run")])

    def ran(self, event_type: str) -> List[Dict[str, Any]]:
        """The runs of that connector, once every event sent so far has been handled."""
        handled = threading.Event()

        async def process_event(event: Dict[str, Any]) -> bool:
            if event["event_type"] == "test_marker":
                handled.set()
            return False

        self.connectors.connectors["marker"] = SimpleNamespace(
            connector_id="marker", name="marker", enabled=True, trigger=object(), actions=[], process_event=process_event)
        assert self.connectors._schedule_event_on_connector_loop({"event_type": "test_marker"})
        assert handled.wait(10), "the connector queue didn't get to the end"
        del self.connectors.connectors["marker"]
        return self.runs[event_type]

    # -- what the others got ---------------------------------------------------------------

    def queued(self) -> List[Any]:
        return self._queue.snapshot_alert_queue()

    def feed(self) -> List[Dict[str, Any]]:
        return list(self._feed.live_alerts)

    def counted(self) -> List[tuple]:
        """(viewer, event type, amount) rows of the statistics database, oldest first."""
        self.stats._flush_pending_events()
        conn = self.stats._get_stats_db_connection()
        try:
            return conn.execute("SELECT username, event_type, amount FROM user_events ORDER BY rowid").fetchall()
        finally:
            self.stats._return_stats_db_connection(conn)

    def close(self) -> None:
        self.page.settle().close()  # nothing of this test may reach the next one's page
        loop = self.connectors.connector_loop
        asyncio.run_coroutine_threadsafe(self.connectors.stop(), loop).result(10)
        loop.call_soon_threadsafe(loop.stop)
        self._connector_thread.join(10)
        loop.close()
        self.chatbot.cleanup()
        self.stats._close_statistics_db()
