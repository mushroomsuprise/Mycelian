# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Gives the events from before viewer IDs their viewer, and keeps names up to date.

Older versions knew viewers by name only. This background job

1. copies the statistics database (no copy, no conversion),
2. adds every name in it to the viewer directory,
3. uses the Twitch IDs Mycelian already has (subscriber list, custom greetings),
4. links the events to their viewer in small batches, and
5. asks Twitch who the remaining names are.

It can stop at any point and goes on at the next start. The statistics work the whole time: events
without a viewer count by name. Afterwards the job only looks for names that changed.
"""

from __future__ import annotations

import json
import logging
import os
import shutil
import sqlite3
import threading
import time
from contextlib import closing
from typing import Any, Dict, Iterable, List, Optional, Tuple

from .statistics_jobs import Context, helix, rows, twitch_ready
from .viewer_directory import SYSTEM_USERNAME, fold

logger = logging.getLogger(__name__)

EVERY_S = 6 * 3600.0
WAIT_FOR_TWITCH_S = 120.0
STALE_S = 7 * 86400.0
MIGRATION = "viewer_ids"
COPY_NAME = "statistics_before_viewer_ids.db"
BATCH = 2000        # events per transaction, so chat never waits long for the database
USERS_PER_CALL = 100
SPARE_BYTES = 200 * 1024 * 1024


def run(ctx: Context) -> Optional[float]:
    mgr = ctx.manager
    thread = getattr(mgr, "_username_backfill_thread", None)
    if thread is not None and thread.is_alive():
        return 5.0  # lowercased names are filled in first
    if not convert(mgr, ctx.stop):
        return None
    if not twitch_ready():
        return WAIT_FOR_TWITCH_S
    return None if look_up(ctx) else WAIT_FOR_TWITCH_S


# ----- 1 to 4: the event log ------------------------------------------------------------------


def convert(mgr: Any, stop: threading.Event) -> bool:
    """Link every event to its viewer. False when it couldn't be done."""
    names = _unlinked_names(mgr)
    done = is_done(mgr)
    if names and not done and not _copy_first(mgr):
        return False
    people = mgr.viewers
    if not done:
        people.add_names(_lifetime_names(mgr))
    people.add_names((name, first, last) for name, _lowered, first, last in names)
    for name, user_id in _known_ids():
        people.link(name, "twitch", user_id)
    mgr._flush_pending_events()
    for name, lowered, _first, _last in names:
        viewer = people.owner(name)
        if viewer is not None and not _link_events(mgr, lowered, viewer.key, stop):
            return False
    if not done and not stop.is_set():
        with closing_connection(mgr) as conn:
            conn.execute("INSERT OR IGNORE INTO migrations (migration_name) VALUES (?)", (MIGRATION,))
            conn.commit()
        if names:
            logger.info("Statistics: %d viewer names converted", len(names))
    return not stop.is_set()


class closing_connection:
    """Borrow a statistics connection and give it back."""

    def __init__(self, mgr: Any) -> None:
        self._mgr = mgr
        self._conn: Optional[sqlite3.Connection] = None

    def __enter__(self) -> sqlite3.Connection:
        self._conn = self._mgr._get_stats_db_connection(flush_events=False)
        if self._conn is None:
            raise sqlite3.OperationalError("The statistics database is closed")
        return self._conn

    def __exit__(self, kind: Any, *_exc: Any) -> None:
        if kind is not None and self._conn is not None:
            self._conn.rollback()
        self._mgr._return_stats_db_connection(self._conn)


def is_done(mgr: Any) -> bool:
    with closing_connection(mgr) as conn:
        return conn.execute("SELECT 1 FROM migrations WHERE migration_name = ?", (MIGRATION,)).fetchone() is not None


def _unlinked_names(mgr: Any) -> List[Tuple[str, str, float, float]]:
    """(name, lowercased, first seen, last seen) in events without a viewer."""
    with closing_connection(mgr) as conn:
        found = conn.execute(
            "SELECT MIN(username), username_lower, MIN(timestamp), MAX(timestamp) FROM user_events "
            "WHERE viewer IS NULL AND username_lower IS NOT NULL AND username_lower != ? GROUP BY username_lower",
            (SYSTEM_USERNAME,)).fetchall()
    return [(str(r[0]), str(r[1]), float(r[2] or 0), float(r[3] or 0)) for r in found if fold(r[0])]


def _lifetime_names(mgr: Any) -> List[Tuple[str, float, float]]:
    """(name, first seen, last seen) of everybody with totals. 0 when that wasn't kept."""
    found: Dict[str, Tuple[float, float]] = {}
    with closing_connection(mgr) as conn:
        for username, text in conn.execute("SELECT username, data_json FROM user_lifetime"):
            try:
                data = json.loads(text)
                first, last = (float(data.get(key) or 0) for key in ("first_seen", "last_seen"))
            except (AttributeError, TypeError, ValueError):
                first = last = 0.0
            known = found.get(str(username), (0.0, 0.0))
            found[str(username)] = (min(first or known[0], known[0] or first), max(last, known[1]))
    return [(name, first, last) for name, (first, last) in found.items()]


def _link_events(mgr: Any, lowered: str, viewer: int, stop: threading.Event) -> bool:
    while not stop.is_set():
        with closing_connection(mgr) as conn:
            changed = conn.execute(
                "UPDATE user_events SET viewer = ? WHERE id IN "
                "(SELECT id FROM user_events WHERE viewer IS NULL AND username_lower = ? LIMIT ?)",
                (viewer, lowered, BATCH)).rowcount
            conn.commit()
        if changed < BATCH:
            return True
        stop.wait(0.01)
    return False


def _copy_first(mgr: Any) -> bool:
    """Keep the statistics as they were. True when the copy is there."""
    source = mgr._stats_db_path
    dest = os.path.join(os.path.dirname(source), COPY_NAME)
    if os.path.exists(dest):
        return True  # from a conversion that didn't get to the end
    partial = dest + ".tmp"
    try:
        if shutil.disk_usage(os.path.dirname(source)).free < os.path.getsize(source) * 2 + SPARE_BYTES:
            raise OSError("There isn't enough free space for a copy")
        if os.path.exists(partial):
            os.remove(partial)
        with closing(sqlite3.connect(source, timeout=30)) as src, closing(sqlite3.connect(partial)) as out:
            src.backup(out)
            out.execute("PRAGMA journal_mode=DELETE")
            if out.execute("PRAGMA quick_check").fetchone()[0] != "ok":
                raise sqlite3.DatabaseError("The copy is damaged")
        os.replace(partial, dest)
        return True
    except (OSError, sqlite3.Error) as exc:
        logger.warning("Statistics: no copy, so viewers are not converted: %s", exc)
        try:
            os.remove(partial)
        except OSError:
            pass
        from .statistics_manager import _notify_stats_problem

        _notify_stats_problem(
            "Older statistics still count viewers by name",
            "Mycelian couldn't make a copy of your statistics first, so it left them as they are. Nothing is lost.",
            hint="Free some disk space. Mycelian tries again at the next start.",
            details=str(exc), key="stats:viewer_copy", cooldown=86400)
        return False


def _known_ids() -> Iterable[Tuple[str, str]]:
    """(name, Twitch ID) pairs Mycelian already has."""
    found: Dict[str, str] = {}
    try:
        from .twitch_subscriber_registry import get_subscriber_registry

        found.update(get_subscriber_registry().ids_by_login())
    except Exception:
        logger.debug("The subscriber list could not be read", exc_info=True)
    try:
        from .chatbot_manager import get_manager

        for user_id, greeting in list(get_manager().greetings_by_user_id.items()):
            if str(user_id).isdigit() and greeting.username:
                found.setdefault(fold(greeting.username), str(user_id))
    except Exception:
        logger.debug("The greetings could not be read", exc_info=True)
    return list(found.items())


# ----- 5: names on Twitch ---------------------------------------------------------------------


def look_up(ctx: Context) -> bool:
    """Ask Twitch about names without an ID, then about names not checked for a while."""
    people = ctx.manager.viewers
    while True:
        batch = people.unchecked_names(USERS_PER_CALL)
        if not batch:
            break
        users = _users([("login", v.login or fold(v.name)) for v in batch])
        if users is None:
            return False
        by_login = {fold(u.get("login")): u for u in users}
        for viewer in batch:
            _answer(people, viewer, by_login.get(viewer.login or fold(viewer.name)))
        ctx.manager._flush_pending_events()
        if ctx.pause(1.0):
            return False
    while True:
        batch = people.stale(time.time() - STALE_S, USERS_PER_CALL)
        if not batch:
            return True
        users = _users([("id", v.user_id) for v in batch])
        if users is None:
            return False
        by_id = {str(u.get("id")): u for u in users}
        for viewer in batch:
            _answer(people, viewer, by_id.get(viewer.user_id))
        ctx.manager._flush_pending_events()
        if ctx.pause(1.0):
            return False


def _users(who: List[Tuple[str, str]]) -> Optional[List[Dict[str, Any]]]:
    data = helix("/users", who)
    return None if data is None else rows(data)


def _answer(people: Any, viewer: Any, user: Optional[Dict[str, Any]]) -> None:
    from .stream_sessions import _from_iso

    if not user or not user.get("id"):
        people.not_on_twitch(viewer)
        return
    people.found_on_twitch(viewer, str(user["id"]), str(user.get("login") or ""), str(user.get("display_name") or ""),
                           _from_iso(user.get("created_at")))
