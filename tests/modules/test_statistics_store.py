# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""The tables that belong to one topic."""

from __future__ import annotations

import sys
import sqlite3
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import pytest  # noqa: E402

from _statistics_env import make_env  # noqa: E402
from modules import statistics_store as store  # noqa: E402


@pytest.fixture
def env(tmp_path, monkeypatch):
    env = make_env(tmp_path, monkeypatch)
    yield env
    env.close()


def test_every_topic_has_its_tables_and_a_start_date_that_stays(env):
    m = env.make()
    for module in store._topics().values():
        assert module.TABLES
    first = store.since(m, "emotes")
    assert abs(first - time.time()) < 60 and store.since(m, "amounts") and store.since(m, "nothing") is None
    store.write(m, lambda c: c.execute("UPDATE topic_since SET since = 5 WHERE topic = 'emotes'"))
    assert store.since(env.make(), "emotes") == 5


def test_a_failed_write_changes_nothing(env):
    m = env.make()

    def work(conn):
        conn.execute("INSERT INTO topic_since VALUES ('x', 1)")
        raise ValueError("no")

    with pytest.raises(ValueError):
        store.write(m, work)
    assert store.since(m, "x") is None
    assert store.write(m, lambda c: c.execute("INSERT INTO topic_since VALUES ('x', 2)").rowcount) == 1
    assert store.since(m, "x") == 2


def test_without_a_database_reading_is_empty_and_writing_fails(env, monkeypatch):
    m = env.make()
    monkeypatch.setattr(m, "_get_stats_db_connection", lambda **kw: None)
    with pytest.raises(sqlite3.OperationalError):
        store.write(m, lambda c: None)
    m._stats_db_initialized = False
    assert store.read(m, "SELECT 1") == []
