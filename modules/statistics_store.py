# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""The statistics tables that belong to one topic (emotes, clips, categories ...), in statistics.db.

Each topic module lists its tables in ``TABLES`` and reads and writes them through :func:`read` and
:func:`write`. :func:`since` says when Mycelian started counting a topic, so a card can tell why an
older date range looks empty.
"""

from __future__ import annotations

import json
import logging
import sqlite3
import time
from contextlib import contextmanager
from typing import Any, Callable, Dict, Iterator, List, Optional, Sequence, Tuple

logger = logging.getLogger(__name__)

# Things that started being counted at some point without having their own table.
COUNTED = ("amounts",)


def _topics() -> Dict[str, Any]:
    """Modules with a ``TABLES`` list of SQL statements."""
    from . import channel_history, chat_words, clip_stats, emote_stats, stream_categories

    return {"emotes": emote_stats, "clips": clip_stats, "categories": stream_categories, "streams": channel_history,
            "words": chat_words}


def create_tables(cursor: sqlite3.Cursor) -> None:
    cursor.execute("CREATE TABLE IF NOT EXISTS topic_since (topic TEXT PRIMARY KEY, since REAL NOT NULL)")
    cursor.execute("CREATE TABLE IF NOT EXISTS topic_state (name TEXT PRIMARY KEY, value TEXT NOT NULL)")
    now = time.time()
    topics = _topics()
    for module in topics.values():
        for statement in module.TABLES:
            cursor.execute(statement)
    for topic in (*topics, *COUNTED):
        cursor.execute("INSERT OR IGNORE INTO topic_since (topic, since) VALUES (?, ?)", (topic, now))


@contextmanager
def connection(manager: Any) -> Iterator[sqlite3.Connection]:
    """A database connection that goes back to the pool. Raises when statistics have no database."""
    conn = manager._get_stats_db_connection(flush_events=False)
    if conn is None:
        raise sqlite3.OperationalError("statistics have no database")
    try:
        yield conn
    except Exception:
        conn.rollback()
        raise
    finally:
        manager._return_stats_db_connection(conn)


def read(manager: Any, sql: str, params: Sequence[Any] = ()) -> List[Tuple[Any, ...]]:
    """Rows of a query, [] when the database isn't there."""
    if not getattr(manager, "_stats_db_initialized", False):
        return []
    with connection(manager) as conn:
        return [tuple(r) for r in conn.execute(sql, tuple(params)).fetchall()]


def write(manager: Any, work: Callable[[sqlite3.Connection], Any]) -> Any:
    """Run *work* in one transaction."""
    with connection(manager) as conn:
        result = work(conn)
        conn.commit()
        return result


def since(manager: Any, topic: str) -> Optional[float]:
    rows = read(manager, "SELECT since FROM topic_since WHERE topic = ?", (topic,))
    return float(rows[0][0]) if rows else None


def state(manager: Any, name: str) -> Dict[str, Any]:
    """What a topic remembers between runs, e.g. how far it has read."""
    rows = read(manager, "SELECT value FROM topic_state WHERE name = ?", (name,))
    try:
        found = json.loads(rows[0][0]) if rows else {}
    except ValueError:
        found = {}
    return found if isinstance(found, dict) else {}


def save_state(manager: Any, name: str, value: Dict[str, Any]) -> None:
    write(manager, lambda conn: conn.execute("INSERT OR REPLACE INTO topic_state (name, value) VALUES (?, ?)", (name, json.dumps(value))))
