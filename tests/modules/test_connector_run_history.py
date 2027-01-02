# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Tests for modules/connector_run_history.py and how the manager records runs."""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from modules import connector_run_history as rh  # noqa: E402


class FakeDb:
    def __init__(self, data=None, ok=True):
        self.data = dict(data or {})
        self.ok = ok
        self.updates = []
        self.sets = []

    def get_data_checked(self, path):
        assert path == rh.DB_PATH
        return (dict(self.data), True) if self.ok else ({}, False)

    def update_data(self, path, data):
        self.updates.append((path, data))
        self.data.update(data)
        return True

    def set_data(self, path, data):
        assert path == rh.DB_PATH
        self.sets.append(data)
        self.data = dict(data)
        return True


@pytest.fixture
def db(monkeypatch):
    from modules import database_manager

    fake = FakeDb()
    for name in ("get_data_checked", "update_data", "set_data"):
        monkeypatch.setattr(database_manager, name, getattr(fake, name))
    return fake


@pytest.fixture
def hist(db, monkeypatch):
    monkeypatch.setattr(rh, "SAVE_DELAY_S", 3600.0)  # tests call save_now themselves
    h = rh.RunHistory()
    yield h
    if h._timer is not None:
        h._timer.cancel()


FAIL = [{"index": 2, "label": "Send chat message", "reason": "Twitch isn't connected"}]


def test_classify():
    assert rh.classify(triggered=True, actions_run=2) == ("ran", "")
    assert rh.classify(triggered=False, reason="conditions") == ("conditions", "")
    assert rh.classify(triggered=False, reason="", failures=FAIL)[0] == "failed"
    assert rh.classify(triggered=True, failures=FAIL)[1] == "Action 2 (Send chat message): Twitch isn't connected"
    assert rh.classify(triggered=False, error="boom") == ("failed", "boom")
    two = FAIL + [{"index": 3, "label": "x", "reason": "y"}]
    assert rh.failure_text(two).endswith("(+1 more)")


def test_ring_buffer_keeps_last_twenty_newest_first(hist):
    for i in range(25):
        hist.record("c1", test=False, triggered=True, actions_run=1, at=1000 + i)
    runs = hist.runs("c1")
    assert len(runs) == rh.MAX_RUNS
    assert runs[0].at == 1024 and runs[-1].at == 1005
    assert runs[0].summary == "Ran 1 action"


def test_live_skips_are_not_kept_but_test_skips_are(hist):
    assert hist.record("c1", test=False, triggered=False, reason="conditions") is None
    assert hist.record("c1", test=False, triggered=False, reason="cooldown") is None
    assert hist.runs("c1") == []
    rec = hist.record("c1", test=True, triggered=False, reason="conditions")
    assert rec is not None and rec.result == "conditions" and "conditions" in rec.summary


def test_last_error_set_then_cleared_by_a_good_run_and_saved_per_key(hist, db):
    hist.record("c1", test=False, triggered=True, failures=FAIL, actions_run=2, at=50)
    err = hist.last_error("c1")
    assert err["text"].startswith("Action 2") and err["at"] == 50
    hist.save_now()
    assert db.updates == [(rh.DB_PATH, {"c1": {"at": 50, "text": err["text"], "test": False}})]
    # A skipped test doesn't clear it; a good run does.
    hist.record("c1", test=True, triggered=False, reason="conditions")
    assert hist.last_error("c1") is not None
    hist.record("c1", test=False, triggered=True, actions_run=2)
    assert hist.last_error("c1") is None
    hist.save_now()
    assert db.sets == [{}] and db.data == {}


def test_stored_errors_load_once_and_local_changes_win(db, monkeypatch):
    monkeypatch.setattr(rh, "SAVE_DELAY_S", 3600.0)
    db.data = {"old": {"at": 5, "text": "Old problem"}, "c1": {"at": 1, "text": "stale"}}
    db.ok = False  # database slow: the first read fails
    h = rh.RunHistory()
    h.record("c1", test=False, triggered=True, actions_run=1)  # good run before the read
    db.ok = True
    h._next_load_at = 0
    assert h.last_error("old")["text"] == "Old problem"
    assert h.last_error("c1") is None  # the good run wins over the stale stored error
    h.save_now()
    assert db.data == {"old": {"at": 5, "text": "Old problem", "test": False}}


def test_cleared_error_waits_until_the_stored_ones_can_be_read(db, monkeypatch):
    monkeypatch.setattr(rh, "SAVE_DELAY_S", 3600.0)
    db.data = {"old": {"at": 5, "text": "Old problem"}, "c1": {"at": 1, "text": "stale"}}
    db.ok = False
    h = rh.RunHistory()
    h.record("c1", test=False, triggered=True, actions_run=1)
    h.save_now()
    assert db.sets == [] and set(db.data) == {"old", "c1"}  # unread, so not overwritten
    db.ok = True
    h._next_load_at = 0
    assert h.last_error("c1") is None
    assert h._timer is not None  # saved without waiting for another run
    h.save_now()
    assert set(db.data) == {"old"}


def test_cleared_error_stays_cleared_in_the_local_file(tmp_path, monkeypatch):
    from modules import database_manager as dbm

    manager = dbm.DatabaseManager()
    assert manager.initialize(dbm.DatabaseConfig(database_type="sql", sql_database_path=str(tmp_path / "x.db")))
    monkeypatch.setattr(dbm, "database_manager", manager)
    monkeypatch.setattr(rh, "SAVE_DELAY_S", 3600.0)
    h = rh.RunHistory()
    for cid in ("c1", "c2"):
        h.record(cid, test=False, triggered=True, failures=FAIL, actions_run=1)
    h.save_now()
    h.record("c1", test=False, triggered=True, actions_run=1)
    h.save_now()
    after_restart = rh.RunHistory()
    assert after_restart.last_error("c1") is None and after_restart.last_error("c2")
    for conn in manager._database._connection_pool:
        conn.close()


def test_failed_read_is_retried_later_and_nothing_is_overwritten(db, monkeypatch):
    db.ok = False
    h = rh.RunHistory()
    assert h.last_error("x") is None and not h._loaded
    db.ok = True
    db.data = {"x": {"at": 1, "text": "Saved"}}
    assert h.last_error("x") is None  # still inside the retry wait
    h._next_load_at = 0
    assert h.last_error("x")["text"] == "Saved"
    assert db.updates == [] and db.sets == []


def test_forget_and_changed_since(hist):
    v0 = hist.version
    hist.record("a", test=False, triggered=True, actions_run=1)
    hist.record("b", test=False, triggered=True, failures=FAIL)
    v1, changed = hist.changed_since(v0)
    assert changed == {"a", "b"} and v1 == v0 + 2
    assert hist.changed_since(v1)[1] == set()
    hist.forget("b")
    assert hist.runs("b") == [] and hist.last_error("b") is None


def test_manager_records_live_and_test_runs(monkeypatch, db):
    from modules import connector_manager as cm

    monkeypatch.setattr(rh, "_history", None)
    monkeypatch.setattr(rh, "SAVE_DELAY_S", 3600.0)

    from modules.connector_core import Connector

    async def live_ok(self, event_data, *, report_failures=True, test=False, run_info=None):
        run_info.update({"reason": "", "failures": [], "actions_run": 1})
        return True

    async def test_fail(self, event_data, *, report_failures=True, test=False, run_info=None):
        run_info.update({"reason": "", "failures": FAIL, "actions_run": 1})
        return False

    mgr = cm.ConnectorManager.__new__(cm.ConnectorManager)
    mgr._running = {}
    mgr.stats = {"actions_executed": 0, "triggers_fired": 0}
    conn = Connector(connector_id="c1", name="One", description="", enabled=True, trigger=None, actions=[])
    monkeypatch.setattr(Connector, "process_event", live_ok)
    assert asyncio.run(mgr._run_connector(conn, {"event_type": "x"})) is True
    runs = rh.get_run_history().runs("c1")
    assert len(runs) == 1 and runs[0].result == "ran" and not runs[0].test

    monkeypatch.setattr(Connector, "process_event", test_fail)
    cm._record_run("c1", {"failures": FAIL, "actions_run": 1}, triggered=False, test=True)
    assert rh.get_run_history().runs("c1")[0].result == "failed"
    assert rh.get_run_history().last_error("c1")["test"] is True
