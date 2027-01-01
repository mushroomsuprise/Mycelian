# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Questions about the community: who keeps coming back, who is new, who stopped coming, who supports.

Attendance is counted per finished stream in ``channel_history``.
"""

from __future__ import annotations

from collections import defaultdict
from typing import Any, Dict, List, Optional, Sequence, Tuple

from . import statistics_store as store
from .channel_history import PRESENT, Stream
from .viewer_directory import by_viewer, without_platforms, without_viewers

LAPSED_AFTER = 5   # streams in a row without them
REGULAR_FROM = 3   # streams somebody attended before they can be missed


class Attendee:
    __slots__ = ("name", "at", "last")

    def __init__(self, name: str) -> None:
        self.name = name
        self.at: List[int] = []  # which of the streams, by number
        self.last = 0.0

    def longest_run(self) -> Tuple[int, int]:
        """(streams in a row, number of the last one of them)."""
        best, run, before = (0, -1), 0, None
        for n in self.at:
            run = run + 1 if before is not None and n == before + 1 else 1
            before = n
            if run >= best[0]:
                best = (run, n)
        return best


def attendance(manager: Any, streams: Sequence[Stream], platforms: Sequence[str], hidden: Sequence[str] = ()) -> List[Attendee]:
    """Everybody who was at one of *streams* (which are in order of time)."""
    number = {s.id: i for i, s in enumerate(streams)}
    keys, _names = manager.viewers.keys_for(hidden)
    wanted = {*platforms, ""}
    people: Dict[int, Attendee] = {}
    rows = store.read(manager, "SELECT a.stream, COALESCE(v.canon, a.viewer), COALESCE(c.label, '?'), v.platform, a.last FROM attendance a "
                      "LEFT JOIN viewers v ON v.id = a.viewer LEFT JOIN viewers c ON c.id = COALESCE(v.canon, a.viewer)")
    for stream, person, name, platform, last in rows:
        n = number.get(stream)
        if n is None or person in keys or (platform or "") not in wanted:
            continue
        attendee = people.setdefault(person, Attendee(str(name)))
        attendee.at.append(n)
        attendee.last = max(attendee.last, last)
    for attendee in people.values():
        attendee.at = sorted(set(attendee.at))
    return list(people.values())


def lapsed(people: Sequence[Attendee], streams: int) -> List[Attendee]:
    """Regulars who missed the last streams, the most loyal first."""
    found = [p for p in people if len(p.at) >= REGULAR_FROM and streams - 1 - p.at[-1] >= LAPSED_AFTER]
    return sorted(found, key=lambda p: (-len(p.at), -p.last))


_ACTIVE = f"timestamp >= ? AND timestamp <= ? AND event_type IN ({','.join(repr(t) for t in PRESENT)})"


def active(manager: Any, rng: Any, without: Sequence[str] = (), hidden: Sequence[str] = ()) -> List[Tuple[str, float, bool]]:
    """(name, first seen, new in this range) of everybody who did something in the range."""
    clause, params = without_platforms(without)
    keep, excluded = without_viewers(manager.viewers, hidden)
    seen = dict(store.read(manager, "SELECT COALESCE(canon, id), MIN(first_seen) FROM viewers GROUP BY 1"))
    rows = store.read(manager, f"SELECT person, username, first FROM {by_viewer(_ACTIVE + clause)} WHERE {keep}",
                      (rng.start_ts, rng.end_ts, *params, *excluded))
    out = []
    for person, name, first in rows:
        since = seen.get(person)
        since = first if since is None else since  # 0: from before dates were kept, so not new
        out.append((str(name), float(since), since >= rng.start_ts))
    return out


def busiest_minutes(manager: Any, rng: Any, limit: int, without: Sequence[str] = ()) -> List[Tuple[float, int]]:
    """(start of the minute, messages)."""
    clause, params = without_platforms(without)
    rows = store.read(manager, "SELECT CAST(timestamp / 60 AS INTEGER) AS m, COUNT(*) FROM user_events WHERE event_type = 'chat_message' "
                      f"AND timestamp >= ? AND timestamp <= ?{clause} GROUP BY m ORDER BY 2 DESC, 1 DESC LIMIT ?",
                      (rng.start_ts, rng.end_ts, *params, limit))
    return [(float(m) * 60, int(n)) for m, n in rows]


def by_label(manager: Any, rng: Any, event_types: Sequence[str], column: str, without: Sequence[str] = ()) -> List[Tuple[str, int, float]]:
    """(reward name, tier or currency; events; sum of amounts). *column* is ``alert_name`` or ``unit``."""
    clause, params = without_platforms(without)
    marks = ",".join("?" * len(event_types))
    rows = store.read(manager, f"SELECT {column}, COUNT(*), COALESCE(SUM(amount), 0) FROM user_events WHERE event_type IN ({marks}) "
                      f"AND timestamp >= ? AND timestamp <= ? AND IFNULL({column}, '') != ''{clause} GROUP BY 1 ORDER BY 2 DESC, 1",
                      (*event_types, rng.start_ts, rng.end_ts, *params))
    return [(str(label), int(n), float(total)) for label, n, total in rows]


def tippers(manager: Any, rng: Any, without: Sequence[str] = (), hidden: Sequence[str] = ()) -> List[Tuple[str, Dict[str, float]]]:
    """(name, currency -> amount) of everybody who tipped."""
    clause, params = without_platforms(without)
    keys, names = manager.viewers.keys_for(hidden)
    rows = store.read(manager, "SELECT COALESCE(v.canon, e.viewer, e.username), COALESCE(c.label, e.username), e.unit, SUM(e.amount) FROM "
                      f"(SELECT viewer, username, unit, amount FROM user_events WHERE event_type = 'donation' AND amount > 0 "
                      f"AND IFNULL(unit, '') != '' AND timestamp >= ? AND timestamp <= ?{clause}) e "
                      "LEFT JOIN viewers v ON v.id = e.viewer LEFT JOIN viewers c ON c.id = COALESCE(v.canon, e.viewer) GROUP BY 1, 3",
                      (rng.start_ts, rng.end_ts, *params))
    people: Dict[Any, Tuple[str, Dict[str, float]]] = {}
    for person, name, currency, amount in rows:
        if person in keys or str(name).lower() in names:
            continue
        money = people.setdefault(person, (str(name), defaultdict(float)))[1]
        money[str(currency).upper()] += float(amount)
    return list(people.values())


def active_hour(manager: Any, clause: str, params: Sequence[Any]) -> Optional[int]:
    """The hour of the day with most chat messages of one viewer (*clause* from ``viewer_clause``)."""
    rows = store.read(manager, "SELECT CAST(strftime('%H', timestamp, 'unixepoch', 'localtime') AS INTEGER), COUNT(*) FROM user_events "
                      f"WHERE event_type = 'chat_message' AND {clause} GROUP BY 1 ORDER BY 2 DESC LIMIT 1", params)
    return int(rows[0][0]) if rows else None


def streams_attended(manager: Any, viewers: Sequence[int]) -> Tuple[int, int]:
    """(streams this viewer was at, streams since they were first at one)."""
    if not viewers:
        return 0, 0
    marks = ",".join("?" * len(viewers))
    rows = store.read(manager, "SELECT COUNT(DISTINCT a.stream), (SELECT COUNT(*) FROM stream_log WHERE started >= MIN(s.started)) "
                      f"FROM attendance a JOIN stream_log s ON s.id = a.stream WHERE a.viewer IN ({marks})", viewers)
    return (int(rows[0][0] or 0), int(rows[0][1] or 0)) if rows else (0, 0)
