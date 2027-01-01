# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""The channel's Twitch clips: who made them, how often they were watched, in which category.

Twitch knows every clip ever made, so these statistics are complete from the first day. All clips
are read once in the beginning and then every week, because their views keep growing; the recent
ones more often. YouTube and Kick offer no list of clips.
"""

from __future__ import annotations

import logging
import time
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Sequence, Tuple

from . import statistics_store as store, stream_categories
from .statistics_insights import DateRange, bucket_expression, bucket_for, bucket_keys, bucket_label
from .stream_sessions import _from_iso, _iso

logger = logging.getLogger(__name__)

TABLES = (
    "CREATE TABLE IF NOT EXISTS clips (id TEXT PRIMARY KEY, channel TEXT NOT NULL, creator_id TEXT NOT NULL, creator TEXT NOT NULL, "
    "title TEXT NOT NULL, views INTEGER NOT NULL, timestamp REAL NOT NULL, duration REAL NOT NULL, game TEXT NOT NULL, "
    "url TEXT NOT NULL, picture TEXT NOT NULL, checked REAL NOT NULL)",
    "CREATE INDEX IF NOT EXISTS idx_clips_time ON clips(channel, timestamp)",
    "CREATE INDEX IF NOT EXISTS idx_clips_creator ON clips(creator_id)",
    # What the user did with a clip in the Clips window (clip_library.py).
    "CREATE TABLE IF NOT EXISTS clip_marks (id TEXT PRIMARY KEY, favorite INTEGER NOT NULL DEFAULT 0, watched REAL NOT NULL DEFAULT 0)",
)

EVERY_S = 6 * 3600.0
WAIT_FOR_TWITCH_S = 120.0
RETRY_S = 300.0
FULL_EVERY_S = 7 * 86400.0
RECENT_S = 14 * 86400.0
WINDOW_S = 180 * 86400.0
SHORTEST_WINDOW_S = 3600.0
# Twitch stops near 1,000 clips per search without saying so. A window with this many is split.
MANY = 900
PAUSE_S = 0.3
FIRST_CLIPS = datetime(2016, 5, 1, tzinfo=timezone.utc).timestamp()  # Twitch had no clips before
STATE = "clips"


# ----- reading them from Twitch ------------------------------------------------------------------


def run(context: Any) -> Optional[float]:
    """Keep the clips up to date (a job of ``statistics_jobs``)."""
    from . import chatbot_lookups, statistics_jobs

    if not statistics_jobs.twitch_ready():
        return WAIT_FOR_TWITCH_S
    manager, channel, now = context.manager, str(chatbot_lookups.broadcaster_id()), time.time()
    state = store.state(manager, STATE)
    if state.get("channel") != channel:
        state = {"channel": channel}
        store.save_state(manager, STATE, state)
    if not _read_window(context, channel, now - RECENT_S, now):
        return None if context.stop.is_set() else RETRY_S
    state["checked"] = now  # also when there were no clips: the list itself can't tell then
    store.save_state(manager, STATE, state)
    if now - float(state.get("complete") or 0) >= FULL_EVERY_S and not _read_all(context, channel, state, now):
        return None if context.stop.is_set() else RETRY_S
    return None if stream_categories.look_up(context) else RETRY_S


def _read_all(context: Any, channel: str, state: Dict[str, Any], now: float) -> bool:
    """Every clip, newest first. Goes on where it stopped when it was interrupted."""
    from . import statistics_jobs

    manager = context.manager
    if not state.get("left"):
        users = statistics_jobs.helix("/users", {"id": channel})
        if users is None:
            return False
        account = next((_from_iso(r.get("created_at")) for r in statistics_jobs.rows(users)), 0.0)
        state.update(began=now, left=now, oldest=max(FIRST_CLIPS, account))
    while state["left"] > state["oldest"]:
        start = max(state["oldest"], state["left"] - WINDOW_S)
        if not _read_window(context, channel, start, state["left"]):
            return False
        state["left"] = start
        store.save_state(manager, STATE, state)
    store.write(manager, lambda conn: _drop_deleted(conn, channel, state["began"]))
    store.save_state(manager, STATE, {"channel": channel, "complete": now, "checked": state.get("checked", now)})
    return True


def _read_window(context: Any, channel: str, start: float, end: float) -> bool:
    """Store the clips made between two times. False when Twitch can't be asked now."""
    found = _ask(context, channel, start, end)
    if found is None:
        return False
    if len(found) >= MANY and end - start > SHORTEST_WINDOW_S:
        middle = (start + end) / 2
        return _read_window(context, channel, middle, end) and _read_window(context, channel, start, middle)
    _save(context.manager, channel, found)
    return True


def _ask(context: Any, channel: str, start: float, end: float) -> Optional[List[Dict[str, Any]]]:
    from . import statistics_jobs

    found: List[Dict[str, Any]] = []
    cursor = ""
    while True:
        params = {"broadcaster_id": channel, "started_at": _iso(start), "ended_at": _iso(end), "first": "100"}
        answer = statistics_jobs.helix("/clips", {**params, "after": cursor} if cursor else params)
        if answer is None:
            return None
        rows = statistics_jobs.rows(answer)
        found += rows
        cursor = str((answer.get("pagination") or {}).get("cursor") or "")
        if context.pause(PAUSE_S):
            return None
        if not cursor or not rows or len(found) >= MANY and end - start > SHORTEST_WINDOW_S:
            return found


def _save(manager: Any, channel: str, found: Sequence[Dict[str, Any]]) -> None:
    now = time.time()
    rows = [(str(r["id"]), channel, str(r.get("creator_id") or ""), str(r.get("creator_name") or ""), str(r.get("title") or ""),
             int(r.get("view_count") or 0), _from_iso(r.get("created_at")), float(r.get("duration") or 0), str(r.get("game_id") or ""),
             str(r.get("url") or ""), str(r.get("thumbnail_url") or ""), now) for r in found if r.get("id")]
    if rows:
        store.write(manager, lambda conn: conn.executemany(
            "INSERT OR REPLACE INTO clips (id, channel, creator_id, creator, title, views, timestamp, duration, game, url, picture, checked) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", rows))


def _drop_deleted(conn: Any, channel: str, began: float) -> None:
    """Forget clips that a complete reading didn't find. Not when most are missing: that looks like a fault at Twitch."""
    total, gone = conn.execute("SELECT COUNT(*), COALESCE(SUM(checked < ?), 0) FROM clips WHERE channel = ?", (began, channel)).fetchone()
    if gone and gone * 2 <= total:
        conn.execute("DELETE FROM clips WHERE channel = ? AND checked < ?", (channel, began))


# ----- reading ------------------------------------------------------------------------------


class ClipReader:
    """Queries over the clips that were made in a date range."""

    def __init__(self, manager: Any, rng: DateRange) -> None:
        self.manager = manager
        state = store.state(manager, STATE)
        self.channel = str(state.get("channel") or "")
        self.complete = bool(state.get("complete"))
        first = store.read(manager, "SELECT MIN(timestamp) FROM clips WHERE channel = ?", (self.channel,))
        self.rng = rng.reaching(first[0][0] if first else None)
        self._params = [self.channel, self.rng.start_ts, self.rng.end_ts]

    def _read(self, sql: str, *more: Any) -> List[Tuple[Any, ...]]:
        """*sql* has one ``{clips}`` where the clips of the range go."""
        source = "(SELECT * FROM clips WHERE channel = ? AND timestamp >= ? AND timestamp <= ?)"
        return store.read(self.manager, sql.replace("{clips}", source), [*self._params, *more])

    def top(self, limit: int, creators: Optional[Sequence[str]] = None) -> List[Dict[str, Any]]:
        """The most viewed clips, of certain *creators* (Twitch IDs) when given."""
        only, params = "", []
        if creators is not None:
            only, params = f"WHERE creator_id IN ({','.join('?' * len(creators))}) ", list(creators)
        rows = self._read("SELECT title, views, creator_id, creator, timestamp, url, picture FROM {clips} "
                          f"{only}ORDER BY views DESC, timestamp DESC LIMIT ?", *params, limit)
        return [{"title": title, "views": int(views), "by": self._name(creator_id, creator), "when": when, "url": url, "picture": picture}
                for title, views, creator_id, creator, when, url, picture in rows]

    def made_by(self, creators: Sequence[str]) -> Tuple[int, int]:
        """(clips, views) of these Twitch IDs."""
        rows = self._read(f"SELECT COUNT(*), COALESCE(SUM(views), 0) FROM {{clips}} WHERE creator_id IN ({','.join('?' * len(creators))})", *creators)
        return (int(rows[0][0]), int(rows[0][1])) if rows else (0, 0)

    def _name(self, creator_id: str, creator: str) -> str:
        viewer = self.manager.viewers.by_id("twitch", creator_id)
        return viewer.label if viewer is not None else creator

    def makers(self, hidden: Sequence[str] = ()) -> List[Dict[str, Any]]:
        """Everybody who made a clip: name, clips, views, and their most viewed clip."""
        rows = self._read(
            "SELECT creator_id, creator, COUNT(*), SUM(views), MAX(views), title, url FROM {clips} GROUP BY creator_id")
        keys, names = self.manager.viewers.keys_for(hidden)
        people: Dict[Any, Dict[str, Any]] = {}
        for creator_id, creator, clips, views, best, title, url in rows:
            viewer = self.manager.viewers.by_id("twitch", creator_id)
            name = viewer.label if viewer is not None else creator
            if (viewer is not None and viewer.key in keys) or name.lower() in names:
                continue
            person = people.setdefault(viewer.key if viewer is not None else creator_id, {
                "username": name, "known": viewer is not None, "clips": 0, "views": 0, "best": -1})
            person["clips"] += clips
            person["views"] += views
            if best > person["best"]:
                person.update(best=best, title=title, url=url)
        return list(people.values())

    def categories(self, limit: int) -> List[Tuple[str, str, int]]:
        """(name, picture, clips)."""
        rows = self._read("SELECT COALESCE(c.name, ''), COALESCE(c.picture, ''), COUNT(*) FROM {clips} k LEFT JOIN categories c "
                          "ON c.platform = 'twitch' AND c.category_id = k.game GROUP BY 1 ORDER BY 3 DESC, 1 LIMIT ?", limit)
        return [(str(name) or "No category", str(picture), int(n)) for name, picture, n in rows]

    def totals(self) -> Dict[str, float]:
        """clips, views, makers (people), seconds and best (most views on one clip)."""
        rows = self._read("SELECT COUNT(*), COALESCE(SUM(views), 0), COALESCE(SUM(duration), 0), COALESCE(MAX(views), 0) FROM {clips}")
        clips, views, seconds, best = rows[0] if rows else (0, 0, 0, 0)
        return {"clips": clips, "views": views, "seconds": seconds, "best": best}

    def over_time(self) -> Tuple[List[str], List[int]]:
        bucket = bucket_for(self.rng)
        found = dict(self._read(f"SELECT {bucket_expression(bucket)} AS b, COUNT(*) FROM {{clips}} GROUP BY b"))
        keys = bucket_keys(self.rng, bucket)
        return [bucket_label(k, bucket) for k in keys], [int(found.get(k) or 0) for k in keys]


def twitch_ids(manager: Any, name: str) -> List[str]:
    """The Twitch IDs of a viewer, including those combined with them."""
    viewer = manager.viewers.find(name)
    return [v.user_id for v in manager.viewers.group(viewer) if v.platform == "twitch" and v.user_id] if viewer is not None else []
