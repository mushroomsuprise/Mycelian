# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Quick actions (tray menu, app hotkeys): the actions, the hotkey store and listener dispatch,
the tray controller's handling and the alert queue clear."""

from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pytest  # noqa: E402

from modules import alert_processor, database_manager, quick_actions as qa, quick_hotkeys as qh, web_engine  # noqa: E402


@pytest.fixture
def engine(monkeypatch):
    calls = []
    monkeypatch.setattr(web_engine, "ALERTS_PAUSED", False)
    monkeypatch.setattr(web_engine, "ALERTS_MUTED", False)

    def set_paused(v):
        web_engine.ALERTS_PAUSED = v
        calls.append(("paused", v))

    def set_muted(v):
        web_engine.ALERTS_MUTED = v
        calls.append(("muted", v))

    monkeypatch.setattr(web_engine, "set_alerts_paused", set_paused)
    monkeypatch.setattr(web_engine, "set_alerts_muted", set_muted)
    emitted = []
    monkeypatch.setattr(web_engine, "web_engine_instance",
                        SimpleNamespace(pause_status_update=lambda: calls.append("broadcast"),
                                        safe_emit=lambda ev, data: emitted.append(ev)))
    monkeypatch.setattr(web_engine, "skip_alert_from_payload",
                        lambda data, source="": {"ok": source == "quick_action" and data == {"type": "current"}})
    return SimpleNamespace(calls=calls, emitted=emitted)


def test_alert_actions(engine):
    assert qa.run("toggle_pause") == (True, "Alerts paused") and qa.alerts_paused()
    assert qa.run("pause_alerts") == (True, "Alerts paused")  # already paused: no change
    assert qa.run("resume_alerts") == (True, "Alerts resumed")
    assert engine.calls == [("paused", True), "broadcast", ("paused", False), "broadcast"]
    assert qa.run("toggle_mute") == (True, "Alert sounds muted") and qa.alerts_muted()
    assert qa.run("skip_alert") == (True, "Skipped the alert")
    assert qa.run("refresh_overlays")[0] and engine.emitted == ["refresh-alerts"]
    assert qa.run("nope")[0] is False
    assert set(qa.options()) == set(qa.BY_ID) and qa.grouped()[0][0] == "Alerts"


def test_failing_action_is_reported(monkeypatch):
    monkeypatch.setitem(qa.BY_ID, "boom", qa.QuickAction("boom", "Boom", "X", "x", lambda: 1 / 0))
    ok, msg = qa.run("boom")
    assert not ok and msg.startswith("Boom failed")


def test_clear_alert_queue(monkeypatch):
    monkeypatch.setattr(alert_processor, "_broadcast_queue_state", lambda: None)
    alert_processor.ALERT_QUEUE.clear()
    alert_processor.ALERT_QUEUE.extend([object(), object()])
    assert qa.run("clear_queue") == (True, "Removed 2 queued alerts")
    assert not alert_processor.ALERT_QUEUE and alert_processor.clear_alert_queue() == 0


class FakeListener:
    def __init__(self):
        self.ids = {}

    def register_hotkey(self, cid, combo):
        self.ids.setdefault(combo, []).append(cid)

    def unregister_hotkey(self, cid, combo=None):
        self.ids.get(combo, []).remove(cid)


def test_hotkey_store_and_registration(monkeypatch):
    store = {}
    monkeypatch.setattr(database_manager, "set_data", lambda path, data: store.update({path: data}) or True)
    monkeypatch.setattr(database_manager, "get_data_checked", lambda path: (store.get(path), path in store))
    listener = FakeListener()
    from modules import hotkey_listener

    monkeypatch.setattr(hotkey_listener, "get_listener", lambda: listener)
    monkeypatch.setattr(qh, "_registered", [])
    rows = [{"action": "skip_alert", "combo": "Ctrl+Shift+S"}, {"action": "", "combo": "ctrl+x"},
            {"action": "bogus", "combo": "ctrl+y"}]
    assert qh.save(rows)
    assert qh.load()[1] == {"action": "", "combo": "ctrl+x"}  # half-filled rows stay for the page
    combo = hotkey_listener.normalize_hotkey_combo("Ctrl+Shift+S")
    assert listener.ids == {combo: ["quick:skip_alert"]}
    qh.save([])
    assert listener.ids == {combo: []}


def test_listener_runs_quick_actions_without_connector_event(monkeypatch):
    from modules import hotkey_listener

    ran = []
    monkeypatch.setattr(qa, "run_in_background", lambda action_id, on_done=None: ran.append(action_id))
    lst = hotkey_listener.HotkeyListener()
    combo = hotkey_listener.normalize_hotkey_combo("ctrl+shift+p")
    lst.hotkey_mappings[combo] = ["quick:toggle_pause"]
    sent = []
    from modules import connector_manager

    monkeypatch.setattr(connector_manager, "get_connector_loop", lambda: sent.append("loop") or None)
    lst._on_hotkey_pressed(combo)
    assert ran == ["toggle_pause"] and sent == []


def test_tray_controller_quick_and_state(monkeypatch, engine):
    from modules import tray_controller as tc

    sent = []
    monkeypatch.setattr(tc, "_send_to_tray", lambda payload: sent.append(payload) or True)
    monkeypatch.setattr(tc, "_alert_state_sent", None)
    tc.sync_alert_state()
    tc.sync_alert_state()  # unchanged: not sent again
    assert sent == [{"cmd": "set_alerts", "paused": False, "muted": False}]
    done = []
    monkeypatch.setattr(qa, "run_in_background", lambda action_id, on_done=None: done.append(action_id) or on_done(False, "No alert is playing"))
    tc._run_quick_action("skip_alert")
    assert done == ["skip_alert"] and sent[-1] == {"cmd": "notify", "title": "Mycelian", "message": "No alert is playing"}
