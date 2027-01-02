# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Local SQLite store for the Games Tracker (data/game_tracker.db).

Holds every tracked game, the log of changes (for recent unlocks and period totals),
the tracker settings, the per-platform baseline (which account the silent first
import was for) and a catalog of game data that rarely changes (trophy and achievement
definitions, Steam schemas and global percentages; see ``catalog.py``). PSN identity (presence name, NPWR ID, NP Title ID) stays in the PSN
game cache; ``psn_sync`` keeps the two in step.
"""

from __future__ import annotations

import json
import logging
import os
import sqlite3
import time
from typing import Any, Container, Dict, Iterable, List, Optional

from .deltas import NEW_PLAY
from .goals import GameGoal, sorted_goals
from .speedrun import SpeedrunLink, sorted_links
from .models import GameEvent, TrackedGame, TrackerSettings

from ..hub_safe_lock import HubSafeLock, HubSafeRLock

logger = logging.getLogger(__name__)

DB_FILE = os.path.join("data", "game_tracker.db")
EVENT_LOG_MAX = 20000  # newest change events kept

_SETTINGS_KEY = "settings"
_BASELINE_KEY = "baseline:{platform}"
# {"removed": [game IDs taken out of the tracker], "swept": the whole library was read since this list exists}
_SEEN_KEY = "seen:{platform}"


class GameTrackerStore:
    """Reads of games and meta come from memory (loaded once, kept in step with every write);
    ``version`` goes up whenever a game row is written or removed, so callers can tell whether
    anything changed without comparing rows."""

    def __init__(self, db_path: Optional[str] = None):
        self._db_path = db_path or self._default_db_path()
        self._lock = HubSafeRLock()
        # (platform, game_id) -> the row's JSON; None until first read. JSON so every read is a fresh copy.
        self._games: Optional[Dict[tuple, str]] = None
        self._meta: Dict[str, Optional[str]] = {}  # key -> JSON (None: not set)
        # speedrun link id -> (platform, game_id, JSON); None until first read. The split-file
        # watcher lists these every 2 s, which opened the database each time.
        self._speedruns: Optional[Dict[str, tuple]] = None
        self.version = 0
        self._ensure_db()

    @staticmethod
    def _default_db_path() -> str:
        from ..path_utils import get_data_path

        return get_data_path(DB_FILE)

    @property
    def path(self) -> str:
        return self._db_path

    def _connect(self) -> sqlite3.Connection:
        parent = os.path.dirname(self._db_path)
        if parent:
            os.makedirs(parent, exist_ok=True)
        conn = sqlite3.connect(self._db_path, check_same_thread=False, timeout=10)
        conn.execute("PRAGMA journal_mode=WAL")
        return conn

    def _ensure_db(self) -> None:
        with self._lock:
            conn = self._connect()
            try:
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS games (
                        platform TEXT NOT NULL,
                        game_id TEXT NOT NULL,
                        data TEXT NOT NULL,
                        updated_at REAL NOT NULL,
                        PRIMARY KEY (platform, game_id)
                    )
                    """
                )
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS events (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        ts REAL NOT NULL,
                        platform TEXT NOT NULL,
                        game_id TEXT NOT NULL,
                        kind TEXT NOT NULL,
                        grade TEXT DEFAULT '',
                        data TEXT NOT NULL
                    )
                    """
                )
                conn.execute("CREATE INDEX IF NOT EXISTS idx_events_ts ON events(ts)")
                conn.execute("CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS goals (
                        id TEXT PRIMARY KEY,
                        platform TEXT NOT NULL,
                        game_id TEXT NOT NULL,
                        data TEXT NOT NULL,
                        updated_at REAL NOT NULL
                    )
                    """
                )
                conn.execute("CREATE INDEX IF NOT EXISTS idx_goals_game ON goals(platform, game_id)")
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS speedruns (
                        id TEXT PRIMARY KEY,
                        platform TEXT NOT NULL,
                        game_id TEXT NOT NULL,
                        data TEXT NOT NULL,
                        updated_at REAL NOT NULL
                    )
                    """
                )
                conn.execute("CREATE INDEX IF NOT EXISTS idx_speedruns_game ON speedruns(platform, game_id)")
                conn.execute("CREATE INDEX IF NOT EXISTS idx_events_game ON events(platform, game_id)")
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS catalog (
                        kind TEXT NOT NULL,
                        key TEXT NOT NULL,
                        data TEXT NOT NULL,
                        fetched_at REAL NOT NULL,
                        PRIMARY KEY (kind, key)
                    )
                    """
                )
                conn.commit()
            finally:
                conn.close()

    # ----- games -----

    def _game_rows(self) -> Dict[tuple, str]:
        """Every game row's JSON by (platform, game_id); read from the DB once (caller holds the lock)."""
        if self._games is None:
            conn = self._connect()
            try:
                rows = conn.execute("SELECT platform, game_id, data FROM games").fetchall()
            finally:
                conn.close()
            self._games = {(p, str(g)): raw for p, g, raw in rows}
        return self._games

    def list_games(self, platform: Optional[str] = None) -> List[TrackedGame]:
        with self._lock:
            raws = [raw for (p, _g), raw in self._game_rows().items() if not platform or p == platform]
        out: List[TrackedGame] = []
        for raw in raws:
            try:
                out.append(TrackedGame.from_dict(json.loads(raw)))
            except Exception as e:
                logger.debug("Games Tracker: skipped an unreadable game row: %s", e)
        return out

    def games_by_id(self, platform: str) -> Dict[str, TrackedGame]:
        return {g.game_id: g for g in self.list_games(platform)}

    def get_game(self, platform: str, game_id: str) -> Optional[TrackedGame]:
        with self._lock:
            raw = self._game_rows().get((platform, str(game_id)))
        return TrackedGame.from_dict(json.loads(raw)) if raw else None

    def upsert_games(self, games: Iterable[TrackedGame]) -> int:
        now = time.time()
        rows = []
        for g in games:
            g.updated_at = now
            rows.append((g.platform, str(g.game_id), json.dumps(g.to_dict(), separators=(",", ":")), now))
        if not rows:
            return 0
        with self._lock:
            conn = self._connect()
            try:
                conn.executemany(
                    "INSERT INTO games (platform, game_id, data, updated_at) VALUES (?, ?, ?, ?) "
                    "ON CONFLICT(platform, game_id) DO UPDATE SET data = excluded.data, updated_at = excluded.updated_at",
                    rows,
                )
                conn.commit()
            finally:
                conn.close()
            if self._games is not None:
                for platform, game_id, raw, _ts in rows:
                    self._games[(platform, game_id)] = raw
            self.version += 1
            for platform in {r[0] for r in rows}:
                self._forget_removed(platform, {r[1] for r in rows if r[0] == platform})
        return len(rows)

    def save_readings(self, games: Iterable[TrackedGame], had: Container[str] = ()) -> int:
        """Write games a sync has read. What the user did meanwhile wins: a changed title or hidden
        state stays, and a game from ``had`` (the IDs the sync started with) that was removed isn't put back."""
        with self._lock:
            keep = []
            for g in games:
                current = self.get_game(g.platform, g.game_id)
                if current is not None:
                    g.title_override, g.hidden = current.title_override, current.hidden
                elif g.game_id in had:
                    continue
                keep.append(g)
            return self.upsert_games(keep)

    def delete_game(self, platform: str, game_id: str, *, keep_goals: bool = False) -> bool:
        with self._lock:
            conn = self._connect()
            try:
                cur = conn.execute("DELETE FROM games WHERE platform = ? AND game_id = ?", (platform, str(game_id)))
                if not keep_goals:
                    conn.execute("DELETE FROM goals WHERE platform = ? AND game_id = ?", (platform, str(game_id)))
                    conn.execute("DELETE FROM speedruns WHERE platform = ? AND game_id = ?", (platform, str(game_id)))
                conn.commit()
            finally:
                conn.close()
            if self._games is not None:
                self._games.pop((platform, str(game_id)), None)
            if not keep_goals and self._speedruns is not None:
                for link_id in [i for i, (p, g, _r) in self._speedruns.items() if p == platform and g == str(game_id)]:
                    del self._speedruns[link_id]
            self.version += 1
            if cur.rowcount > 0:
                seen = self._seen(platform)
                seen["removed"] = sorted({*seen["removed"], str(game_id)})
                self.set_meta(_SEEN_KEY.format(platform=platform), seen)
            return cur.rowcount > 0

    # ----- games the tracker had before (see ``deltas``) -----

    def _seen(self, platform: str) -> Dict[str, Any]:
        raw = self.get_meta(_SEEN_KEY.format(platform=platform))
        raw = raw if isinstance(raw, dict) else {}
        return {"removed": [str(x) for x in raw.get("removed") or []], "swept": bool(raw.get("swept"))}

    def _forget_removed(self, platform: str, game_ids: set) -> None:
        seen = self._seen(platform)
        if game_ids.intersection(seen["removed"]):
            seen["removed"] = [x for x in seen["removed"] if x not in game_ids]
            self.set_meta(_SEEN_KEY.format(platform=platform), seen)

    def seen_before(self, platform: str, game_id: str) -> bool:
        """True when a game that isn't in the tracker now isn't new play: it was removed or its ID was
        corrected. Older versions kept no list, so until the first whole sweep every unknown game counts."""
        seen = self._seen(platform)
        return not seen["swept"] or str(game_id) in seen["removed"]

    def library_swept(self, platform: str) -> bool:
        return self._seen(platform)["swept"]

    def set_library_swept(self, platform: str) -> None:
        """The whole library was read: from now on an unknown game is new play."""
        with self._lock:
            seen = self._seen(platform)
            if not seen["swept"]:
                self.set_meta(_SEEN_KEY.format(platform=platform), {**seen, "swept": True})

    def rekey_game(self, platform: str, old_id: str, new_id: str) -> Optional[TrackedGame]:
        """Move a game to a new ID (a corrected NPWR ID). Returns the moved game."""
        old_id, new_id = str(old_id), str(new_id)
        if old_id == new_id:
            return self.get_game(platform, old_id)
        with self._lock:
            game = self.get_game(platform, old_id)
            if game is None:
                return None
            game.game_id = new_id
            self.upsert_games([game])
            self.delete_game(platform, old_id, keep_goals=True)
            conn = self._connect()
            try:
                conn.execute("UPDATE events SET game_id = ? WHERE platform = ? AND game_id = ?", (new_id, platform, old_id))
                conn.commit()
            finally:
                conn.close()
            goals = self.list_goals(platform, old_id)
            for goal in goals:
                goal.game_id = new_id
            self.upsert_goals(goals)
            for link in self.list_speedruns(platform, old_id):
                link.game_id = new_id
                self.upsert_speedrun(link)
            return game

    def clear_platform(self, platform: str) -> None:
        """Forget a platform's games and history (another account was connected).

        Goals stay: they belong to the game IDs and come back when the same games import again."""
        with self._lock:
            conn = self._connect()
            try:
                conn.execute("DELETE FROM games WHERE platform = ?", (platform,))
                conn.execute("DELETE FROM events WHERE platform = ?", (platform,))
                conn.commit()
            finally:
                conn.close()
            if self._games is not None:
                for key in [k for k in self._games if k[0] == platform]:
                    del self._games[key]
            self.version += 1
            self.delete_meta(_SEEN_KEY.format(platform=platform))

    # ----- goals -----

    def list_goals(self, platform: Optional[str] = None, game_id: Optional[str] = None) -> List[GameGoal]:
        sql, args = "SELECT data FROM goals", []
        if platform:
            sql += " WHERE platform = ?"
            args.append(platform)
            if game_id is not None:
                sql += " AND game_id = ?"
                args.append(str(game_id))
        with self._lock:
            conn = self._connect()
            try:
                rows = conn.execute(sql, args).fetchall()
            finally:
                conn.close()
        out: List[GameGoal] = []
        for (raw,) in rows:
            try:
                out.append(GameGoal.from_dict(json.loads(raw)))
            except Exception as e:
                logger.debug("Games Tracker: skipped an unreadable goal row: %s", e)
        return sorted_goals(out)

    def goals_by_game(self, platform: Optional[str] = None) -> Dict[str, List[GameGoal]]:
        """``{"psn:NPWR..." : [goals in order]}`` for every game that has goals."""
        out: Dict[str, List[GameGoal]] = {}
        for goal in self.list_goals(platform):
            out.setdefault(goal.key, []).append(goal)
        return out

    def get_goal(self, goal_id: str) -> Optional[GameGoal]:
        with self._lock:
            conn = self._connect()
            try:
                row = conn.execute("SELECT data FROM goals WHERE id = ?", (str(goal_id),)).fetchone()
            finally:
                conn.close()
        return GameGoal.from_dict(json.loads(row[0])) if row else None

    def upsert_goals(self, goals: Iterable[GameGoal]) -> int:
        now = time.time()
        rows = [(g.id, g.platform, str(g.game_id), json.dumps(g.to_dict(), separators=(",", ":")), now) for g in goals]
        if not rows:
            return 0
        with self._lock:
            conn = self._connect()
            try:
                conn.executemany(
                    "INSERT INTO goals (id, platform, game_id, data, updated_at) VALUES (?, ?, ?, ?, ?) "
                    "ON CONFLICT(id) DO UPDATE SET platform = excluded.platform, game_id = excluded.game_id, "
                    "data = excluded.data, updated_at = excluded.updated_at",
                    rows,
                )
                conn.commit()
            finally:
                conn.close()
        return len(rows)

    def delete_goal(self, goal_id: str) -> bool:
        with self._lock:
            conn = self._connect()
            try:
                cur = conn.execute("DELETE FROM goals WHERE id = ?", (str(goal_id),))
                conn.commit()
                return cur.rowcount > 0
            finally:
                conn.close()

    # ----- speedrun links (LiveSplit split files, one row per file) -----

    def _speedrun_rows(self) -> Dict[str, tuple]:
        """Every speedrun link by id; read from the DB once (caller holds the lock)."""
        if self._speedruns is None:
            conn = self._connect()
            try:
                rows = conn.execute("SELECT id, platform, game_id, data FROM speedruns").fetchall()
            finally:
                conn.close()
            self._speedruns = {str(i): (p, str(g), raw) for i, p, g, raw in rows}
        return self._speedruns

    def list_speedruns(self, platform: Optional[str] = None, game_id: Optional[str] = None) -> List[SpeedrunLink]:
        with self._lock:
            rows = [
                (raw,)
                for p, g, raw in self._speedrun_rows().values()
                if not platform or (p == platform and (game_id is None or g == str(game_id)))
            ]
        out = []
        for (raw,) in rows:
            try:
                out.append(SpeedrunLink.from_dict(json.loads(raw)))
            except Exception as e:
                logger.debug("Games Tracker: skipped an unreadable speedrun row: %s", e)
        return sorted_links(out)

    def speedruns_by_game(self) -> Dict[str, List[SpeedrunLink]]:
        """``{"psn:NPWR..." : [split files in order]}`` for every game that has any."""
        out: Dict[str, List[SpeedrunLink]] = {}
        for link in self.list_speedruns():
            out.setdefault(link.key, []).append(link)
        return out

    def get_speedrun(self, link_id: str) -> Optional[SpeedrunLink]:
        with self._lock:
            row = self._speedrun_rows().get(str(link_id))
        return SpeedrunLink.from_dict(json.loads(row[2])) if row else None

    def upsert_speedrun(self, link: SpeedrunLink) -> None:
        raw = json.dumps(link.to_dict(), separators=(",", ":"))
        with self._lock:
            conn = self._connect()
            try:
                conn.execute(
                    "INSERT INTO speedruns (id, platform, game_id, data, updated_at) VALUES (?, ?, ?, ?, ?) "
                    "ON CONFLICT(id) DO UPDATE SET platform = excluded.platform, game_id = excluded.game_id, "
                    "data = excluded.data, updated_at = excluded.updated_at",
                    (link.id, link.platform, str(link.game_id), raw, time.time()),
                )
                conn.commit()
                if self._speedruns is not None:
                    self._speedruns[str(link.id)] = (link.platform, str(link.game_id), raw)
            finally:
                conn.close()

    def delete_speedrun(self, link_id: str) -> bool:
        with self._lock:
            conn = self._connect()
            try:
                cur = conn.execute("DELETE FROM speedruns WHERE id = ?", (str(link_id),))
                conn.commit()
                if self._speedruns is not None:
                    self._speedruns.pop(str(link_id), None)
                return cur.rowcount > 0
            finally:
                conn.close()

    # ----- change log -----

    def record_events(self, events: Iterable[GameEvent]) -> int:
        rows = [
            (e.ts, e.platform, str(e.game_id), e.kind, e.unlock_grade or "", json.dumps(e.to_dict(), separators=(",", ":")))
            for e in events
        ]
        if not rows:
            return 0
        with self._lock:
            conn = self._connect()
            try:
                conn.executemany("INSERT INTO events (ts, platform, game_id, kind, grade, data) VALUES (?, ?, ?, ?, ?, ?)", rows)
                count = conn.execute("SELECT COUNT(*) FROM events").fetchone()[0]
                if count > EVENT_LOG_MAX:
                    conn.execute(
                        "DELETE FROM events WHERE id IN (SELECT id FROM events ORDER BY ts ASC, id ASC LIMIT ?)",
                        (count - EVENT_LOG_MAX,),
                    )
                conn.commit()
            finally:
                conn.close()
        return len(rows)

    def recent_events(
        self,
        limit: int = 10,
        *,
        platform: Optional[str] = None,
        game_id: Optional[str] = None,
        kinds: Iterable[str] = ("unlock",),
    ) -> List[GameEvent]:
        kinds = tuple(kinds)
        sql = f"SELECT data FROM events WHERE kind IN ({','.join('?' * len(kinds))})"
        args: List[Any] = list(kinds)
        if platform:
            sql += " AND platform = ?"
            args.append(platform)
        if game_id:
            sql += " AND game_id = ?"
            args.append(str(game_id))
        sql += " ORDER BY ts DESC, id DESC LIMIT ?"
        args.append(int(limit))
        with self._lock:
            conn = self._connect()
            try:
                rows = conn.execute(sql, args).fetchall()
            finally:
                conn.close()
        out = []
        for (raw,) in rows:
            try:
                out.append(GameEvent(**json.loads(raw)))
            except Exception:
                continue
        return out

    def event_counts(self, since: float = 0.0, platform: Optional[str] = None) -> Dict[str, int]:
        """Counts since a time: ``{kind: n}`` plus ``grade:<grade>`` for unlocks."""
        sql = "SELECT kind, grade, COUNT(*) FROM events WHERE ts >= ?"
        args: List[Any] = [float(since)]
        if platform:
            sql += " AND platform = ?"
            args.append(platform)
        sql += " GROUP BY kind, grade"
        with self._lock:
            conn = self._connect()
            try:
                rows = conn.execute(sql, args).fetchall()
            finally:
                conn.close()
        out: Dict[str, int] = {}
        for kind, grade, n in rows:
            out[kind] = out.get(kind, 0) + n
            if kind == "unlock" and grade:
                out[f"grade:{grade}"] = out.get(f"grade:{grade}", 0) + n
        return out

    # ----- meta: settings and baselines -----

    def get_meta(self, key: str, default: Any = None) -> Any:
        with self._lock:
            if key in self._meta:
                raw = self._meta[key]
            else:
                conn = self._connect()
                try:
                    row = conn.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
                finally:
                    conn.close()
                raw = self._meta[key] = row[0] if row else None
        if raw is None:
            return default
        try:
            return json.loads(raw)
        except ValueError:
            return default

    def set_meta(self, key: str, value: Any) -> None:
        with self._lock:
            conn = self._connect()
            try:
                raw = json.dumps(value)
                conn.execute(
                    "INSERT INTO meta (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                    (key, raw),
                )
                conn.commit()
            finally:
                conn.close()
            self._meta[key] = raw

    def delete_meta(self, key: str) -> None:
        with self._lock:
            conn = self._connect()
            try:
                conn.execute("DELETE FROM meta WHERE key = ?", (key,))
                conn.commit()
            finally:
                conn.close()
            self._meta[key] = None

    # ----- catalog: game data that rarely changes (see catalog.py) -----

    def catalog_get(self, kind: str, key: str) -> Optional[tuple]:
        """(data, fetched_at) or None."""
        with self._lock:
            conn = self._connect()
            try:
                row = conn.execute("SELECT data, fetched_at FROM catalog WHERE kind = ? AND key = ?", (kind, str(key))).fetchone()
            finally:
                conn.close()
        if not row:
            return None
        try:
            return json.loads(row[0]), float(row[1])
        except ValueError:
            return None

    def catalog_put(self, kind: str, key: str, data: Any, fetched_at: Optional[float] = None) -> None:
        with self._lock:
            conn = self._connect()
            try:
                conn.execute(
                    "INSERT INTO catalog (kind, key, data, fetched_at) VALUES (?, ?, ?, ?) "
                    "ON CONFLICT(kind, key) DO UPDATE SET data = excluded.data, fetched_at = excluded.fetched_at",
                    (kind, str(key), json.dumps(data), time.time() if fetched_at is None else float(fetched_at)),
                )
                conn.commit()
            finally:
                conn.close()

    def catalog_delete(self, kind: str, key: Optional[str] = None) -> int:
        """Forget one entry, or every entry of a kind."""
        with self._lock:
            conn = self._connect()
            try:
                if key is None:
                    cur = conn.execute("DELETE FROM catalog WHERE kind = ?", (kind,))
                else:
                    cur = conn.execute("DELETE FROM catalog WHERE kind = ? AND key = ?", (kind, str(key)))
                conn.commit()
                return cur.rowcount
            finally:
                conn.close()

    def load_settings(self) -> TrackerSettings:
        return TrackerSettings.from_dict(self.get_meta(_SETTINGS_KEY, {}))

    def save_settings(self, settings: TrackerSettings) -> None:
        self.set_meta(_SETTINGS_KEY, TrackerSettings.from_dict(settings.to_dict()).to_dict())

    def baseline(self, platform: str) -> Optional[Dict[str, Any]]:
        value = self.get_meta(_BASELINE_KEY.format(platform=platform))
        return value if isinstance(value, dict) else None

    def baseline_done(self, platform: str, account: str, changed: str) -> bool:
        """True when the silent first import for this account is done.

        Another account wipes the old one's games; *changed* says what changed, for the log.
        """
        base = self.baseline(platform)
        if base is None:
            return False
        if base.get("account") != account:
            logger.info("Games Tracker: %s changed; starting a new silent import", changed)
            self.clear_platform(platform)
            self.delete_meta(_BASELINE_KEY.format(platform=platform))
            return False
        return True

    def set_baseline(self, platform: str, account: str) -> None:
        self.set_meta(_BASELINE_KEY.format(platform=platform), {"account": str(account), "at": time.time()})
        self.set_library_swept(platform)

    def reset_baseline(self, platform: str) -> None:
        """Treat current progress as the starting point: games are re-read silently on the next sync."""
        games = self.list_games(platform)
        for g in games:
            g.baselined = False
            g.extra.pop(NEW_PLAY, None)
        self.upsert_games(games)


_store: Optional[GameTrackerStore] = None
_store_lock = HubSafeLock()


def get_store() -> GameTrackerStore:
    global _store
    with _store_lock:
        if _store is None:
            _store = GameTrackerStore()
        return _store


def set_store(store: Optional[GameTrackerStore]) -> None:
    """Swap the shared store (tests)."""
    global _store
    with _store_lock:
        _store = store
