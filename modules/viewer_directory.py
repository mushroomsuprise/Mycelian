# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Who is who in the statistics: one entry per viewer, found by platform ID, whatever their name is now.

The directory lives in the statistics database (tables ``viewers`` and ``viewer_names``) and is kept
in memory in full, so looking somebody up while chat is busy never waits for the disk. Changes are
queued; the statistics manager writes them together with the events that need them.

Each viewer has a *label*: their current name, made unique. When a Kick viewer has the same name as
a Twitch viewer, the second one is called ``Bob (Kick)``. Labels are what the Statistics pages show
and pass around, and what the lifetime rows are stored under. When a viewer is renamed the label
changes, and :meth:`ViewerDirectory.write_pending` moves the lifetime rows along.

A viewer without an ID (from before IDs were kept, or from a service that only sends names) is
*name-only*. It gets its ID as soon as one turns up.
"""

from __future__ import annotations

import json
import logging
import re
import sqlite3
import time
from contextlib import nullcontext
from dataclasses import dataclass
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Set, Tuple

from .hub_safe_lock import HubSafeRLock

logger = logging.getLogger(__name__)

SYSTEM_USERNAME = "__system__"
PLATFORM_NAMES = {"twitch": "Twitch", "youtube": "YouTube", "kick": "Kick"}
# Names that stand for "we don't know who": never looked up on Twitch, never given an ID.
ANONYMOUS_NAMES = frozenset({"anonymous", "ananonymousgifter", "ananonymouscheerer", "someone", "unknown", "a viewer"})
_LOGIN_RE = re.compile(r"[a-z0-9_]{1,25}")  # other names can't be looked up on Twitch
SEEN_STEP_S = 300.0  # last_seen is saved in steps of this, not once per message


@dataclass
class Viewer:
    key: int
    platform: str = ""     # twitch, youtube, kick, or "" when it isn't known
    user_id: str = ""      # the platform's own ID, "" for a name-only viewer
    login: str = ""
    name: str = ""         # as the platform shows it
    label: str = ""        # name, made unique
    checked: float = 0.0   # when Twitch was last asked about this viewer
    first_seen: float = 0.0
    last_seen: float = 0.0
    same_as: int = 0       # the viewer this one was combined into
    gone: bool = False     # the name belongs to somebody else by now


def create_tables(cursor: sqlite3.Cursor) -> None:
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS viewers (
            id INTEGER PRIMARY KEY,
            platform TEXT NOT NULL DEFAULT '',
            user_id TEXT NOT NULL DEFAULT '',
            login TEXT NOT NULL DEFAULT '',
            name TEXT NOT NULL DEFAULT '',
            label TEXT NOT NULL,
            label_lower TEXT NOT NULL,
            checked REAL NOT NULL DEFAULT 0,
            first_seen REAL NOT NULL DEFAULT 0,
            last_seen REAL NOT NULL DEFAULT 0,
            same_as INTEGER NOT NULL DEFAULT 0,
            gone INTEGER NOT NULL DEFAULT 0,
            canon INTEGER NOT NULL
        )
        """
    )
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_viewers_label ON viewers(label_lower)")
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS viewer_names (
            viewer INTEGER NOT NULL,
            name_lower TEXT NOT NULL,
            name TEXT NOT NULL,
            last_seen REAL NOT NULL DEFAULT 0,
            PRIMARY KEY (viewer, name_lower)
        )
        """
    )
    columns = {row[1] for row in cursor.execute("PRAGMA table_info(user_events)").fetchall()}
    for column, kind in (("viewer", "INTEGER"), ("platform", "TEXT"), ("unit", "TEXT")):
        if columns and column not in columns:
            cursor.execute(f"ALTER TABLE user_events ADD COLUMN {column} {kind}")
    if columns:
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_ue_viewer_type_ts ON user_events(viewer, event_type, timestamp)")


def fold(name: Any) -> str:
    return str(name or "").strip().lower()


def who(data: Any) -> Dict[str, str]:
    """``user_id``, ``login`` and ``platform`` from an event's fields, for the statistics counters."""
    data = data if isinstance(data, dict) else {}
    hints = (data.get("platform"), data.get("source"), str(data.get("event_type") or "").split("_")[0])
    return {"user_id": str(data.get("user_id") or data.get("userid") or ""),
            "login": str(data.get("user_login") or data.get("userlogin") or ""),
            "platform": next((str(h) for h in hints if h in PLATFORM_NAMES), "")}


def merge_totals(a: Dict[str, Any], b: Dict[str, Any]) -> Dict[str, Any]:
    """Two lifetime rows of the same viewer as one."""
    out = dict(a)
    for key, value in b.items():
        mine = out.get(key)
        if mine is None:
            out[key] = value
        elif isinstance(mine, dict) and isinstance(value, dict):
            out[key] = merge_totals(mine, value)
        elif isinstance(mine, (int, float)) and isinstance(value, (int, float)):
            if key == "first_seen":
                out[key] = min(x for x in (mine, value) if x) if (mine or value) else 0
            elif key == "last_seen" or key.startswith("highest_"):
                out[key] = max(mine, value)
            else:
                out[key] = mine + value
    return out


class ViewerDirectory:
    def __init__(self, clock: Callable[[], float] = time.time, outer: Any = None) -> None:
        """*outer* is the lock :attr:`on_relabel` needs. It is always taken before this one."""
        self._clock = clock
        self._outer = outer if outer is not None else nullcontext()
        self._lock = HubSafeRLock()
        self._viewers: Dict[int, Viewer] = {}
        self._by_id: Dict[Tuple[str, str], int] = {}
        self._by_name: Dict[str, Set[int]] = {}   # every name a viewer has had
        self._names: Dict[int, Dict[str, Tuple[str, float]]] = {}
        self._labels: Dict[str, int] = {}
        self._next = 1
        self._changed: Set[int] = set()
        self._changed_names: Set[Tuple[int, str]] = set()
        self._moves: List[Tuple[str, str, str]] = []  # (old label, new label, as written), in order
        self.renames = 0  # goes up with every label change
        # Called with (old label, new label) while the directory is locked.
        self.on_relabel: Optional[Callable[[str, str], None]] = None

    # ----- reading ----------------------------------------------------------------------

    def load(self, conn: sqlite3.Connection) -> None:
        rows = conn.execute(
            "SELECT id, platform, user_id, login, name, label, checked, first_seen, last_seen, same_as, gone FROM viewers"
        ).fetchall()
        names = conn.execute("SELECT viewer, name_lower, name, last_seen FROM viewer_names").fetchall()
        with self._lock:
            for r in rows:
                v = Viewer(int(r[0]), r[1], r[2], r[3], r[4], r[5], float(r[6]), float(r[7]), float(r[8]), int(r[9]), bool(r[10]))
                self._viewers[v.key] = v
                self._labels[fold(v.label)] = v.key
                if v.user_id:
                    self._by_id[(v.platform, v.user_id)] = v.key
                self._next = max(self._next, v.key + 1)
            for viewer, lowered, name, seen in names:
                if viewer in self._viewers:
                    self._names.setdefault(viewer, {})[lowered] = (name, float(seen))
                    self._by_name.setdefault(lowered, set()).add(viewer)

    def __len__(self) -> int:
        return len(self._viewers)

    def get(self, key: int) -> Optional[Viewer]:
        return self._viewers.get(key)

    def canonical(self, viewer: Viewer) -> Viewer:
        """The viewer this one was combined into, or itself."""
        with self._lock:
            return self._viewers.get(viewer.same_as, viewer) if viewer.same_as else viewer

    def group(self, viewer: Viewer) -> List[Viewer]:
        """The viewer and everybody combined with them, the main one first."""
        with self._lock:
            main = self.canonical(viewer)
            return [main] + [v for v in self._viewers.values() if v.same_as == main.key]

    def find(self, text: Any) -> Optional[Viewer]:
        """The viewer somebody means: by label, then by current name, then by a name they had before."""
        with self._lock:
            viewer = self.owner(text)
            return self.canonical(viewer) if viewer is not None else None

    def owner(self, text: Any) -> Optional[Viewer]:
        """Like :meth:`find`, but the viewer itself when they were combined into another one."""
        lowered = fold(text)
        if not lowered:
            return None
        with self._lock:
            key = self._labels.get(lowered)
            if key is None:
                known = [self._viewers[k] for k in self._by_name.get(lowered, ())]
                if not known:
                    return None
                key = max(known, key=lambda v: (lowered in (fold(v.name), v.login), v.last_seen)).key
            return self._viewers[key]

    def past_names(self, viewer: Viewer) -> List[str]:
        """Other names this viewer (and everybody combined with them) had, newest first."""
        with self._lock:
            main = self.canonical(viewer)
            found: Dict[str, Tuple[str, float]] = {}
            for v in self.group(main):
                for lowered, (name, seen) in self._names.get(v.key, {}).items():
                    if lowered not in found or found[lowered][1] < seen:
                        found[lowered] = (name, seen)
            for current in (fold(main.name), main.login):
                found.pop(current, None)
            return [name for name, _seen in sorted(found.values(), key=lambda n: -n[1])]

    def by_id(self, platform: str, user_id: Any) -> Optional[Viewer]:
        """The viewer with this ID (the main one of a combined group), None when they were never seen."""
        with self._lock:
            viewer = self._viewers.get(self._by_id.get((platform, str(user_id or "")), 0))
            return self.canonical(viewer) if viewer is not None else None

    def keys_for(self, names: Iterable[Any]) -> Tuple[Set[int], Set[str]]:
        """(main viewer keys, lowercased names) that *names* stand for, for leaving viewers out."""
        keys: Set[int] = set()
        lowered: Set[str] = set()
        for name in names:
            text = fold(name)
            if not text:
                continue
            lowered.add(text)
            viewer = self.find(text)
            if viewer is not None:
                keys.add(viewer.key)
                lowered.update(fold(v.label) for v in self.group(viewer))
        return keys, lowered

    def labels(self) -> List[str]:
        """Everybody's label, combined viewers once."""
        with self._lock:
            return [v.label for v in self._viewers.values() if not v.same_as]

    # ----- somebody did something --------------------------------------------------------

    def resolve(self, name: Any, user_id: Any = "", login: Any = "", platform: str = "",
                when: Optional[float] = None) -> Optional[Viewer]:
        """The viewer behind an event, added when they are new. None for the app itself."""
        name = str(name or "").strip()
        login = fold(login)
        user_id = str(user_id or "").strip()
        platform = platform if platform in PLATFORM_NAMES else ""
        name = name or login
        if fold(name) == SYSTEM_USERNAME or not name:
            return None
        if fold(name) in ANONYMOUS_NAMES:
            user_id = ""
        now = self._clock() if when is None else when
        with self._outer, self._lock:
            if user_id and platform:
                viewer = self._resolve_id(platform, user_id, login, name, now)
            else:
                viewer = self._resolve_name(platform, login or fold(name), name, now)
            if now - viewer.last_seen >= SEEN_STEP_S:
                viewer.first_seen = min(viewer.first_seen, now)  # 0 stays: from before dates were kept
                viewer.last_seen = max(viewer.last_seen, now)
                self._changed.add(viewer.key)
            return viewer

    def _resolve_id(self, platform: str, user_id: str, login: str, name: str, now: float) -> Viewer:
        key = self._by_id.get((platform, user_id))
        if key is not None:
            viewer = self._viewers[key]
        else:
            viewer = (self._name_only(platform, login) or self._name_only(platform, fold(name))
                      or self._add(platform, login, name, now, user_id))
            self._give_id(viewer, platform, user_id)
        self._set_name(viewer, name, login, now)
        return viewer

    def _name_only(self, platform: str, lowered: str) -> Optional[Viewer]:
        """A viewer known by this name only, who may be the one that just showed an ID."""
        if not lowered or lowered in ANONYMOUS_NAMES:
            return None
        found = [self._viewers[k] for k in self._by_name.get(lowered, ())]
        found = [v for v in found if not v.user_id and not v.gone and lowered in (fold(v.name), v.login)]
        for viewer in found:
            if viewer.platform == platform:
                return viewer
        for viewer in found:
            # Names from before platforms were kept are nearly always Twitch's. Another platform
            # only gets one after Twitch said it doesn't know the name.
            if not viewer.platform and (platform == "twitch") == (not viewer.checked):
                return viewer
        return None

    def _resolve_name(self, platform: str, lowered: str, name: str, now: float) -> Viewer:
        """Who has this name now. A name somebody had *before* doesn't count: it may be anyone's."""
        found = [self._viewers[k] for k in self._by_name.get(lowered, ())]
        found = [v for v in found if not v.gone and lowered in (fold(v.name), v.login)]
        if platform:
            mine = [v for v in found if v.platform == platform]
            found = mine or ([v for v in found if not v.platform] if platform == "twitch" else [])
        if found:
            return max(found, key=lambda v: (v.platform == "twitch", v.last_seen))
        return self._add(platform, "", name, now)

    def _add(self, platform: str, login: str, name: str, now: float, user_id: str = "") -> Viewer:
        viewer = Viewer(self._next, platform=platform, user_id=user_id, login=login, name=name, first_seen=now, last_seen=now)
        self._next += 1
        self._viewers[viewer.key] = viewer
        self._note_name(viewer, name, now)
        if login:
            self._note_name(viewer, login, now, only_new=True)
        self._claim_label(viewer)
        return viewer

    def _give_id(self, viewer: Viewer, platform: str, user_id: str) -> None:
        viewer.platform, viewer.user_id = platform, user_id
        self._by_id[(platform, user_id)] = viewer.key
        self._changed.add(viewer.key)

    def _note_name(self, viewer: Viewer, name: str, now: float, only_new: bool = False) -> None:
        lowered = fold(name)
        names = self._names.setdefault(viewer.key, {})
        if lowered in names and (only_new or (names[lowered][0] == name and now - names[lowered][1] < 86400)):
            return
        names[lowered] = (name, now)
        self._by_name.setdefault(lowered, set()).add(viewer.key)
        self._changed_names.add((viewer.key, lowered))

    def _set_name(self, viewer: Viewer, name: str, login: str, now: float) -> None:
        if login and login != viewer.login:
            viewer.login = login
            self._changed.add(viewer.key)
            self._note_name(viewer, login, now, only_new=True)
        if name and name != viewer.name:
            viewer.name = name
            self._changed.add(viewer.key)
            self._note_name(viewer, name, now)
            self._claim_label(viewer)

    # ----- labels -----------------------------------------------------------------------

    def _claim_label(self, viewer: Viewer) -> None:
        wanted = viewer.name or viewer.login or f"Viewer {viewer.key}"
        holder = self._viewers.get(self._labels.get(fold(wanted), 0))
        if holder is not None and holder is not viewer:
            if self._outdated(holder, viewer):
                # Twitch names are unique, so the other one was renamed: ask for the new name soon.
                holder.checked = 0.0 if holder.user_id else holder.checked
                self._relabel(holder, self._free_label(f"{holder.name} (former)"))
            else:
                suffix = PLATFORM_NAMES.get(viewer.platform)
                wanted = self._free_label(f"{wanted} ({suffix})" if suffix else wanted, viewer)
        self._relabel(viewer, wanted)

    @staticmethod
    def _outdated(holder: Viewer, viewer: Viewer) -> bool:
        if holder.gone:
            return True
        return viewer.platform == "twitch" == holder.platform and bool(viewer.user_id or not holder.user_id)

    def _free_label(self, wanted: str, viewer: Optional[Viewer] = None) -> str:
        label, n = wanted, 2
        while self._labels.get(fold(label), viewer.key if viewer else None) != (viewer.key if viewer else None):
            label = f"{wanted[:-1]} {n})" if wanted.endswith(")") else f"{wanted} ({n})"
            n += 1
        return label

    def _relabel(self, viewer: Viewer, label: str) -> None:
        old = viewer.label
        if old == label:
            return
        if old and self._labels.get(fold(old)) == viewer.key:
            del self._labels[fold(old)]
        viewer.label = label
        self._labels[fold(label)] = viewer.key
        self._changed.add(viewer.key)
        if old:
            self.renames += 1
            self._moves.append((old, label, label))
            if self.on_relabel is not None:
                self.on_relabel(old, label)

    # ----- what Twitch knows ---------------------------------------------------------------

    def add_names(self, names: Iterable[Tuple[str, float, float]]) -> None:
        """Name-only viewers from older data: (name, first seen, last seen), 0 when unknown. Known names are kept."""
        with self._outer, self._lock:
            for name, first, last in names:
                lowered = fold(name)
                if not lowered or lowered == SYSTEM_USERNAME:
                    continue
                viewer = self.owner(lowered)
                if viewer is None:
                    viewer = self._add("", "", str(name).strip(), last)
                    viewer.first_seen = first
                elif first and (not viewer.first_seen or first < viewer.first_seen):
                    viewer.first_seen = first
                    self._changed.add(viewer.key)

    def link(self, name: str, platform: str, user_id: str) -> bool:
        """This name-only viewer is known to have this ID. True when somebody was linked."""
        lowered = fold(name)
        with self._outer, self._lock:
            viewer = self._name_only(platform, lowered)
            if viewer is None or not user_id or lowered in ANONYMOUS_NAMES:
                return False
            self._link(viewer, platform, str(user_id))
            return True

    def _link(self, viewer: Viewer, platform: str, user_id: str) -> bool:
        """Give the ID, or count the viewer as the one who has it already (False)."""
        other = self._viewers.get(self._by_id.get((platform, user_id), 0))
        if other is None or other is viewer:
            self._give_id(viewer, platform, user_id)
            return True
        viewer.same_as = viewer.same_as or self.canonical(other).key
        viewer.platform = platform
        self._changed.add(viewer.key)
        return False

    def unchecked_names(self, limit: int = 100) -> List[Viewer]:
        """Name-only viewers Twitch wasn't asked about yet, the latest seen first."""
        with self._lock:
            found = [v for v in self._viewers.values()
                     if not v.user_id and not v.checked and v.platform in ("", "twitch")
                     and not v.same_as and not v.gone and fold(v.name) not in ANONYMOUS_NAMES
                     and _LOGIN_RE.fullmatch(v.login or fold(v.name))]
        return sorted(found, key=lambda v: -v.last_seen)[:limit]

    def stale(self, older_than: float, limit: int = 100) -> List[Viewer]:
        """Twitch viewers whose name wasn't checked since *older_than*, the latest seen first."""
        with self._lock:
            found = [v for v in self._viewers.values()
                     if v.platform == "twitch" and v.user_id
                     and (max(v.checked, v.last_seen) < older_than or (not v.checked and v.label.endswith("(former)")))]
        return sorted(found, key=lambda v: (bool(v.checked), -v.last_seen))[:limit]

    def found_on_twitch(self, viewer: Viewer, user_id: str, login: str, name: str, created: float = 0.0) -> None:
        """Twitch's answer about a viewer: who they are, and their name now.

        *created* is when the account was made. An account younger than the viewer's first activity
        can't be them: somebody else has the name now.
        """
        with self._outer, self._lock:
            now = self._clock()
            viewer.checked = now
            self._changed.add(viewer.key)
            if not viewer.user_id:
                if created and viewer.first_seen and created > viewer.first_seen + 86400:
                    viewer.gone, viewer.platform = True, "twitch"
                    return
                if not self._link(viewer, "twitch", user_id):
                    return
            self._set_name(viewer, name or login, fold(login), now)

    def not_on_twitch(self, viewer: Viewer) -> None:
        """Twitch doesn't know them (renamed, closed, or from another platform): the last name stays."""
        with self._lock:
            viewer.checked = self._clock()
            self._changed.add(viewer.key)

    # ----- combining --------------------------------------------------------------------

    def combine(self, main: Viewer, other: Viewer) -> bool:
        """Count *other* as *main*. Nothing is rewritten, so :meth:`separate` undoes it."""
        with self._lock:
            main, other = self.canonical(main), self.canonical(other)
            if main.key == other.key:
                return False
            for viewer in self.group(other):
                viewer.same_as = main.key
                self._changed.add(viewer.key)
            return True

    def separate(self, viewer: Viewer) -> bool:
        with self._lock:
            if not viewer.same_as:
                return False
            viewer.same_as = 0
            self._changed.add(viewer.key)
            return True

    # ----- writing ----------------------------------------------------------------------

    @property
    def has_pending(self) -> bool:
        return bool(self._changed or self._changed_names or self._moves)

    @property
    def has_moves(self) -> bool:
        return bool(self._moves)

    def take_pending(self) -> Tuple[List[Tuple[Any, ...]], List[Tuple[Any, ...]], List[Tuple[str, str, str]]]:
        with self._lock:
            viewers = [self._row(self._viewers[k]) for k in sorted(self._changed)]
            names = [(key, lowered, *self._names[key][lowered]) for key, lowered in sorted(self._changed_names)]
            moves, self._moves = self._moves, []
            self._changed, self._changed_names = set(), set()
            return viewers, names, moves

    def give_back(self, pending: Tuple[List[Any], List[Any], List[Any]]) -> None:
        """The write failed: queue it again, before anything that came up since."""
        viewers, names, moves = pending
        with self._lock:
            self._changed.update(row[0] for row in viewers)
            self._changed_names.update((row[0], row[1]) for row in names)
            self._moves = list(moves) + self._moves

    @staticmethod
    def _row(v: Viewer) -> Tuple[Any, ...]:
        return (v.key, v.platform, v.user_id, v.login, v.name, v.label, fold(v.label), v.checked, v.first_seen,
                v.last_seen, v.same_as, int(v.gone), v.same_as or v.key)

    @staticmethod
    def write_pending(conn: sqlite3.Connection, pending: Tuple[List[Any], List[Any], List[Any]]) -> None:
        """Write what :meth:`take_pending` returned. The caller commits."""
        viewers, names, moves = pending
        conn.executemany(
            "INSERT OR REPLACE INTO viewers (id, platform, user_id, login, name, label, label_lower, checked, first_seen, "
            "last_seen, same_as, gone, canon) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)", viewers)
        conn.executemany(
            "INSERT OR REPLACE INTO viewer_names (viewer, name_lower, name, last_seen) VALUES (?,?,?,?)", names)
        for old, new, written in moves:
            move_lifetime_rows(conn, old, new, written)


def move_lifetime_rows(conn: sqlite3.Connection, old: str, new: str, written: str) -> None:
    """Store one viewer's lifetime rows under their new label."""
    if fold(old) == fold(new):
        conn.execute("UPDATE user_lifetime SET username = ? WHERE username_lower = ?", (written, fold(new)))
        return
    for category, data_json in conn.execute(
            "SELECT category, data_json FROM user_lifetime WHERE username_lower = ?", (fold(old),)).fetchall():
        there = conn.execute("SELECT data_json FROM user_lifetime WHERE username_lower = ? AND category = ?",
                             (fold(new), category)).fetchone()
        if there is not None:
            try:
                data_json = json.dumps(merge_totals(json.loads(there[0]), json.loads(data_json)))
            except (TypeError, ValueError, AttributeError):
                logger.debug("Lifetime rows of %s could not be merged", category)
        conn.execute("INSERT OR REPLACE INTO user_lifetime (username_lower, category, username, data_json) VALUES (?,?,?,?)",
                     (fold(new), category, written, data_json))
    conn.execute("DELETE FROM user_lifetime WHERE username_lower = ?", (fold(old),))


# ----- shared SQL ---------------------------------------------------------------------------
#
# Every statistic about viewers groups events the same way: by the viewer they belong to (the main
# one of a combined group), or by name for rows that have no viewer yet.

ROW_NAME = "COALESCE(username_lower, lower(username), '')"
NOT_SYSTEM = f"{ROW_NAME} != '{SYSTEM_USERNAME}'"

_JOINS = (
    "LEFT JOIN viewers v ON v.id = g.viewer "
    "LEFT JOIN viewers vl ON g.viewer IS NULL AND vl.label_lower = g.nm "
)
PERSON = "COALESCE(v.canon, vl.canon, g.nm)"


def by_viewer(where: str) -> str:
    """A subquery with one row per viewer for the ``user_events`` rows matching *where*.

    Columns: ``person`` (viewer key, or a lowercased name), ``username`` (the label), ``n`` (events),
    ``total``, ``peak`` (of amount), ``first`` and ``last`` (timestamps).
    """
    return (
        f"(SELECT {PERSON} AS person, COALESCE(c.label, MIN(g.username)) AS username, SUM(g.n) AS n, "
        "SUM(g.total) AS total, MAX(g.peak) AS peak, MIN(g.first) AS first, MAX(g.last) AS last FROM ("
        f"SELECT viewer, CASE WHEN viewer IS NULL THEN {ROW_NAME} END AS nm, MIN(username) AS username, "
        "COUNT(*) AS n, COALESCE(SUM(amount), 0) AS total, COALESCE(MAX(amount), 0) AS peak, "
        f"MIN(timestamp) AS first, MAX(timestamp) AS last FROM user_events WHERE {where} GROUP BY 1, 2) g "
        + _JOINS + "LEFT JOIN viewers c ON c.id = COALESCE(v.canon, vl.canon) GROUP BY 1)"
    )


def distinct_viewers(where: str, bucket: str = "''") -> str:
    """``SELECT bucket, viewers`` counting different viewers per *bucket* expression."""
    return (
        f"SELECT g.b, COUNT(DISTINCT {PERSON}) FROM (SELECT DISTINCT {bucket} AS b, viewer, "
        f"CASE WHEN viewer IS NULL THEN {ROW_NAME} END AS nm FROM user_events WHERE {where}) g "
        + _JOINS + "GROUP BY g.b"
    )


def top_viewers(inner: str, value: str = "SUM(g.value)") -> str:
    """A subquery (person, username, value) from *inner*, which selects ``viewer`` and ``value``.

    For tables that always know the viewer. *value* puts the numbers of combined viewers together.
    """
    return (f"(SELECT COALESCE(v.canon, g.viewer) AS person, COALESCE(c.label, '?') AS username, {value} AS value "
            f"FROM ({inner}) g LEFT JOIN viewers v ON v.id = g.viewer "
            "LEFT JOIN viewers c ON c.id = COALESCE(v.canon, g.viewer) GROUP BY 1)")


def viewer_clause(directory: Optional[ViewerDirectory], name: Any) -> Tuple[str, List[Any]]:
    """The ``user_events`` rows of one viewer, whatever name they used."""
    lowered = fold(name)
    viewer = directory.find(lowered) if directory is not None else None
    if viewer is None:
        return f"{ROW_NAME} = ?", [lowered]
    group = directory.group(viewer)
    labels = sorted({fold(v.label) for v in group})
    marks = ",".join("?" * len(group))
    return (f"(viewer IN ({marks}) OR (viewer IS NULL AND {ROW_NAME} IN ({','.join('?' * len(labels))})))",
            [v.key for v in group] + list(labels))


def without_platforms(platforms: Sequence[str]) -> Tuple[str, List[Any]]:
    """`` AND ...`` for ``user_events`` rows, leaving services out ("" is an unknown service)."""
    found = sorted({str(p) for p in platforms})
    return (f" AND IFNULL(platform, '') NOT IN ({','.join('?' * len(found))})", list(found)) if found else ("", [])


def without_viewers(directory: Optional[ViewerDirectory], names: Sequence[Any]) -> Tuple[str, List[Any]]:
    """A condition on :func:`by_viewer`'s ``person`` that leaves *names* out ("1" when there are none)."""
    lowered = {fold(n) for n in names if fold(n)}
    if not lowered:
        return "1", []
    keys: Set[int] = set()
    if directory is not None:
        keys, lowered = directory.keys_for(lowered)
    out: List[Any] = sorted(keys) + sorted(lowered)
    return f"person NOT IN ({','.join('?' * len(out))})", out
