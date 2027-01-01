# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""A real StatisticsManager on a scratch database, without the main database and without Twitch."""

from __future__ import annotations

import os
import sqlite3
import threading
from types import SimpleNamespace

import modules.statistics_manager as sm


def close(m):
    m.is_running = False
    m._close_statistics_db()
    for t in (m._event_flush_thread, m._username_backfill_thread, m._periodic_thread):
        if isinstance(t, threading.Thread):
            t.join(2)


def make_env(tmp_path, monkeypatch):
    """``make()`` starts a manager on the same files again; ``notes`` collects notifications."""
    root = tmp_path / "data_root"
    (root / "data").mkdir(parents=True)
    monkeypatch.setattr(sm, "get_data_path", lambda rel: os.path.join(str(root), rel))
    monkeypatch.setattr(sm, "get_data", lambda path: None)
    monkeypatch.setattr(sm, "set_data", lambda path, value: True)
    env = SimpleNamespace(root=root, db=root / "data" / "statistics.db", notes=[], managers=[])
    monkeypatch.setattr(sm, "_notify_stats_problem", lambda title, message, **kw: env.notes.append(title))

    def make():
        m = sm.StatisticsManager()
        m._username_backfill_thread.join(2)
        env.managers.append(m)
        return m

    env.make = make
    env.close = lambda: [close(m) for m in env.managers]
    return env


OLD_SCHEMA = """
CREATE TABLE user_events (id INTEGER PRIMARY KEY AUTOINCREMENT, username TEXT NOT NULL, event_type TEXT NOT NULL,
  amount REAL DEFAULT 0, alert_name TEXT DEFAULT '', timestamp REAL NOT NULL, created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
  username_lower TEXT);
CREATE TABLE user_lifetime (username_lower TEXT NOT NULL, category TEXT NOT NULL, username TEXT NOT NULL,
  data_json TEXT NOT NULL, PRIMARY KEY (username_lower, category));
"""


def old_database(path, events):
    """A statistics.db as the version before viewer IDs wrote it. *events*: (name, type, amount, time)."""
    conn = sqlite3.connect(path)
    conn.executescript(OLD_SCHEMA)
    conn.executemany("INSERT INTO user_events (username, event_type, amount, timestamp, username_lower) "
                     "VALUES (?, ?, ?, ?, ?)", [(n, t, a, ts, n.lower()) for n, t, a, ts in events])
    conn.commit()
    conn.close()


def add_events(m, *events):
    """Store (name, type, amount, time, platform) events the way the services do."""
    for name, kind, amount, when, platform in events:
        viewer = m.viewers.resolve(name, platform=platform)
        conn = sqlite3.connect(m._stats_db_path)
        conn.execute("INSERT INTO user_events (username, event_type, amount, timestamp, username_lower, viewer, platform) "
                     "VALUES (?, ?, ?, ?, ?, ?, ?)", (viewer.label, kind, amount, when, viewer.label.lower(), viewer.key, platform))
        conn.commit()
        conn.close()
    m._flush_pending_events()
