# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""The channel's past: every stream, its categories, its viewers, who was there, and growth.

``stream_sessions`` tracks the running stream and keeps the last 300. Each finished one is copied
into the statistics here, where it stays. Follower and subscriber totals are sampled on the way.
"""

from __future__ import annotations

import json
import logging
import time
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from . import statistics_store as store, stream_categories
from .stream_sessions import _from_iso

logger = logging.getLogger(__name__)

TABLES = (
    # "totals": the report's headline numbers by metric key, as JSON.
    "CREATE TABLE IF NOT EXISTS stream_log (id TEXT PRIMARY KEY, started REAL NOT NULL, ended REAL NOT NULL, platforms TEXT NOT NULL, "
    "peak INTEGER, average REAL, totals TEXT NOT NULL, attended INTEGER NOT NULL DEFAULT 0)",
    "CREATE INDEX IF NOT EXISTS idx_stream_log_time ON stream_log(started)",
    # "category" is the platform's ID, "" when only the name is known.
    "CREATE TABLE IF NOT EXISTS category_spans (stream TEXT NOT NULL, platform TEXT NOT NULL, category TEXT NOT NULL, name TEXT NOT NULL, "
    "started REAL NOT NULL, ended REAL NOT NULL)",
    "CREATE INDEX IF NOT EXISTS idx_category_spans_stream ON category_spans(stream)",
    # kind: viewers (watching), followers, subs or sub_points.
    "CREATE TABLE IF NOT EXISTS channel_samples (timestamp REAL NOT NULL, platform TEXT NOT NULL, kind TEXT NOT NULL, value INTEGER NOT NULL, "
    "PRIMARY KEY (kind, platform, timestamp)) WITHOUT ROWID",
    "CREATE TABLE IF NOT EXISTS attendance (stream TEXT NOT NULL, viewer INTEGER NOT NULL, messages INTEGER NOT NULL, first REAL NOT NULL, "
    "last REAL NOT NULL, PRIMARY KEY (stream, viewer)) WITHOUT ROWID",
    "CREATE INDEX IF NOT EXISTS idx_attendance_viewer ON attendance(viewer)",
)

LIVE_S = 300.0
CARRY_SLOTS = 3              # a platform that said nothing for longer than this many samples wasn't live
IDLE_S = 6 * 3600.0
TOTALS_LIVE_S = 1800.0
SAME_TOTAL_S = 20 * 3600.0   # an unchanged total is only stored this often
IMPORT_S = 3600.0
HYPE_STATE = "hype_train"
# What shows that somebody was there. A gift sub or a raid can also come from, or go to, somebody who isn't.
PRESENT = ("chat_message", "bit", "point_redeem", "watch_streak", "chatbot_command", "quote_redeem", "giveaway_entry", "kicks", "jewels")


# ----- samples ------------------------------------------------------------------------------------


def note_total(manager: Any, platform: str, kind: str, value: Any, when: Optional[float] = None) -> None:
    """Keep a follower or subscriber total when it changed, and once a day when it didn't."""
    try:
        value = int(value)
    except (TypeError, ValueError):
        return
    when = time.time() if when is None else when
    last = store.read(manager, "SELECT timestamp, value FROM channel_samples WHERE kind = ? AND platform = ? ORDER BY timestamp DESC LIMIT 1",
                      (kind, platform))
    if last and last[0][1] == value and when - last[0][0] < SAME_TOTAL_S:
        return
    store.write(manager, lambda conn: conn.execute(
        "INSERT OR REPLACE INTO channel_samples (timestamp, platform, kind, value) VALUES (?, ?, ?, ?)", (when, platform, kind, value)))


_totals_read = float("-inf")


def sample(context: Any) -> Optional[float]:
    """Viewers and category on Kick, follower and subscriber totals (a job of ``statistics_jobs``).

    Twitch's viewers and category come from ``stream_sessions``, YouTube's numbers from ``youtube``.
    """
    global _totals_read
    from .stream_sessions import get_stream_sessions

    sessions = get_stream_sessions()
    live, now = sessions.is_live(), time.monotonic()
    if now - _totals_read >= (TOTALS_LIVE_S if live else IDLE_S - 60):
        if _twitch_totals(context.manager):
            _totals_read = now
    _kick(context.manager, sessions)
    return LIVE_S if live or _totals_read != now else IDLE_S


def _twitch_totals(manager: Any) -> bool:
    """False when Twitch is set up but not ready yet."""
    from . import chatbot_lookups, statistics_jobs, statistics_services

    if not statistics_jobs.twitch_ready():
        return "twitch" not in statistics_services.connected()
    who = {"broadcaster_id": chatbot_lookups.broadcaster_id(), "first": "1"}
    followers = statistics_jobs.helix("/channels/followers", who)
    if followers and "total" in followers:
        note_total(manager, "twitch", "followers", followers["total"])
    subs = statistics_jobs.helix("/subscriptions", who)  # refused for channels that can't have subscribers
    if subs and "total" in subs:
        note_total(manager, "twitch", "subs", subs["total"])
        note_total(manager, "twitch", "sub_points", subs.get("points"))
    hype = statistics_jobs.helix("/hypetrain/status", {"broadcaster_id": who["broadcaster_id"]})
    best = next((r.get("all_time_high") for r in statistics_jobs.rows(hype)), None)
    if isinstance(best, dict) and best.get("level"):
        store.save_state(manager, HYPE_STATE, {"level": int(best["level"]), "total": int(best.get("total") or 0),
                                               "when": _from_iso(best.get("achieved_at"))})
    return True


def _kick(manager: Any, sessions: Any) -> None:
    from .kick_service import get_kick_service

    service = get_kick_service()
    if not service.settings.enabled or not service.settings.signed_in():
        return
    state = service.channel_state()
    if state is None:
        return
    note_total(manager, "kick", "subs", state["subs"])
    if state["live"]:
        sessions.note_viewers(state["viewers"], "kick")
        sessions.note_category("kick", state["category_id"], state["category"])


# ----- finished streams ----------------------------------------------------------------------------


def import_streams(context: Any) -> Optional[float]:
    """Copy finished streams into the statistics and count who was there (a job of ``statistics_jobs``)."""
    from . import stream_sessions, viewer_conversion

    manager = context.manager
    known = {str(i): float(ended) for i, ended in store.read(manager, "SELECT id, ended FROM stream_log")}
    for session in stream_sessions.history():
        if known.get(session["id"]) != session["ended"]:
            store.write(manager, lambda conn, s=session: _save(conn, s))
    if not viewer_conversion.is_done(manager):
        return 60.0  # older events get their viewers first
    manager._flush_pending_events()
    for stream, started, ended in store.read(manager, "SELECT id, started, ended FROM stream_log WHERE attended = 0"):
        store.write(manager, lambda conn: _count_attendance(conn, stream, started, ended))
        if context.pause(0.02):
            return None
    learn_categories(manager)
    return None


def _save(conn: Any, session: Dict[str, Any]) -> None:
    stream, started, ended = session["id"], session["started"], session["ended"]
    peak, average = viewers(session)
    for table in ("stream_log WHERE id", "category_spans WHERE stream"):
        conn.execute(f"DELETE FROM {table} = ?", (stream,))
    conn.execute("INSERT INTO stream_log (id, started, ended, platforms, peak, average, totals) VALUES (?, ?, ?, ?, ?, ?, ?)",
                 (stream, started, ended, ",".join(session.get("platforms") or []), peak, average, json.dumps(session.get("totals") or {})))
    conn.executemany("INSERT INTO category_spans (stream, platform, category, name, started, ended) VALUES (?, ?, ?, ?, ?, ?)",
                     [(stream, *span) for span in category_spans(session)])
    conn.executemany("INSERT OR REPLACE INTO channel_samples (timestamp, platform, kind, value) VALUES (?, ?, 'viewers', ?)",
                     [(t, platform, n) for platform, points in _points(session).items() for t, n in points])


def _count_attendance(conn: Any, stream: str, started: float, ended: float) -> None:
    conn.execute("DELETE FROM attendance WHERE stream = ?", (stream,))
    conn.execute(
        "INSERT INTO attendance (stream, viewer, messages, first, last) SELECT ?, viewer, SUM(event_type = 'chat_message'), "
        "MIN(timestamp), MAX(timestamp) FROM user_events WHERE timestamp >= ? AND timestamp <= ? AND viewer IS NOT NULL "
        f"AND event_type IN ({','.join('?' * len(PRESENT))}) GROUP BY viewer", (stream, started, ended, *PRESENT))
    conn.execute("UPDATE stream_log SET attended = 1 WHERE id = ?", (stream,))


def _points(session: Dict[str, Any]) -> Dict[str, List[Tuple[float, int]]]:
    """Platform -> (time, viewers)."""
    found = {"twitch": (session.get("viewers") or {}).get("points") or []}
    found.update({p: (v or {}).get("points") or [] for p, v in (session.get("other_viewers") or {}).items()})
    return {p: [(float(t), int(n)) for t, n in points] for p, points in found.items() if points}


def viewers(session: Dict[str, Any]) -> Tuple[Optional[int], Optional[float]]:
    """(most, average) watching, all platforms together. None when nobody said."""
    points = _points(session)
    own = session.get("viewers") or {}
    if set(points) <= {"twitch"}:
        return own.get("peak"), (own["sum"] / own["n"] if own.get("n") else None)
    # Each platform is asked about every 5 minutes, not at the same moment.
    slots: Dict[int, Dict[str, int]] = {}
    for platform, samples in points.items():
        for t, n in samples:
            slots.setdefault(int(t // LIVE_S), {})[platform] = n
    # A number holds until that platform's next one, but not past its last: its stream ended there.
    for platform in points:
        own_slots = sorted(slot for slot, counts in slots.items() if platform in counts)
        for slot, following in zip(own_slots, own_slots[1:]):
            if following - slot <= CARRY_SLOTS:
                for between in range(slot + 1, following):
                    slots.get(between, {})[platform] = slots[slot][platform]
    sums = [sum(counts.values()) for counts in slots.values()]
    return max([*sums, int(own.get("peak") or 0)]), sum(sums) / len(sums)


def category_spans(session: Dict[str, Any]) -> List[Tuple[str, str, str, float, float]]:
    """(platform, category ID, name, from, to) of each category in a stream."""
    noted = [(float(c["t"]), str(c.get("platform") or ""), str(c.get("id") or ""), str(c.get("name") or ""))
             for c in session.get("categories") or []]
    if not any(platform == "twitch" for _t, platform, _i, _n in noted):
        # Streams from before categories were kept only have the changes that the report shows.
        noted += [(float(c["t"]), "twitch", "", str(c.get("category") or "")) for c in session.get("changes") or []]
    spans: List[Tuple[str, str, str, float, float]] = []
    for platform in {p for _t, p, _i, _n in noted}:
        own = sorted(n for n in noted if n[1] == platform)
        for i, (t, _p, category, name) in enumerate(own):
            # The first one was already set when the stream started.
            start = session["started"] if i == 0 else max(t, session["started"])
            end = min(own[i + 1][0], session["ended"]) if i + 1 < len(own) else session["ended"]
            if not name or end <= start:
                continue
            if spans and spans[-1][0] == platform and spans[-1][2] == name and spans[-1][4] == start:
                spans[-1] = (platform, category or spans[-1][1], name, spans[-1][3], end)  # only the title changed
            else:
                spans.append((platform, category, name, start, end))
    return spans


def learn_categories(manager: Any) -> None:
    for platform in ("twitch", "kick"):
        rows = store.read(manager, "SELECT DISTINCT category, name FROM category_spans k WHERE platform = ? AND category != '' AND NOT EXISTS "
                          "(SELECT 1 FROM categories c WHERE c.platform = k.platform AND c.category_id = k.category)", (platform,))
        stream_categories.learn(manager, platform, [(i, n, "") for i, n in rows])


# ----- reading -------------------------------------------------------------------------------------


class Stream:
    __slots__ = ("id", "started", "ended", "platforms", "peak", "average", "totals")

    def __init__(self, row: Sequence[Any]) -> None:
        self.id, self.started, self.ended = str(row[0]), float(row[1]), float(row[2])
        self.platforms = [p for p in str(row[3]).split(",") if p]
        self.peak, self.average = row[4], row[5]
        try:
            self.totals: Dict[str, float] = dict(json.loads(row[6]))
        except (TypeError, ValueError):
            self.totals = {}

    @property
    def seconds(self) -> float:
        return self.ended - self.started


def streams(manager: Any, rng: Any, platforms: Iterable[str]) -> List[Stream]:
    """The streams that started in the range on one of *platforms*, oldest first."""
    wanted = set(platforms)
    start = 0.0 if getattr(rng, "all_time", False) else rng.start_ts
    rows = store.read(manager, "SELECT id, started, ended, platforms, peak, average, totals FROM stream_log "
                      "WHERE started >= ? AND started <= ? ORDER BY started", (start, rng.end_ts))
    found = [Stream(row) for row in rows]
    return [s for s in found if wanted & set(s.platforms)]


def first_stream(manager: Any) -> Optional[float]:
    rows = store.read(manager, "SELECT MIN(started) FROM stream_log")
    return float(rows[0][0]) if rows and rows[0][0] is not None else None


class Category:
    """What one category did in the chosen streams."""

    __slots__ = ("name", "picture", "seconds", "streams", "longest", "last", "average", "follows", "spans")

    def __init__(self, name: str) -> None:
        self.name, self.picture = name, ""
        self.seconds = self.longest = self.last = 0.0
        self.streams = self.follows = 0
        self.average: Optional[float] = None
        self.spans: List[Tuple[float, float]] = []


def categories(manager: Any, found: Sequence[Stream], platforms: Iterable[str]) -> List[Category]:
    """Every category of these streams, the longest played first.

    The same category on two platforms at once counts once: they are put together by name.
    """
    wanted, ids = set(platforms), {s.id for s in found}
    rows = store.read(manager, "SELECT k.stream, k.platform, COALESCE(c.name, k.name), COALESCE(c.picture, p.picture, ''), k.started, k.ended "
                      "FROM category_spans k LEFT JOIN categories c ON c.platform = k.platform AND c.category_id = k.category "
                      "LEFT JOIN (SELECT name, MAX(picture) AS picture FROM categories WHERE platform = 'twitch' GROUP BY name) p ON p.name = k.name "
                      "ORDER BY k.platform = 'twitch' DESC, k.started")
    return _by_name([(stream, name, picture, a, b) for stream, platform, name, picture, a, b in rows if stream in ids and platform in wanted])


def categories_of(session: Dict[str, Any]) -> List[Category]:
    """The categories of one stream as ``stream_sessions`` keeps it."""
    spans = sorted(category_spans(session), key=lambda s: (s[0] != "twitch", s[3]))
    return _by_name([("", name, "", a, b) for _platform, _id, name, a, b in spans])


def _by_name(rows: Sequence[Tuple[str, str, str, float, float]]) -> List[Category]:
    """*rows* are (stream, name, picture, from, to)."""
    by_name: Dict[str, Category] = {}
    runs: Dict[Tuple[str, str], List[Tuple[float, float]]] = {}
    for stream, name, picture, started, ended in rows:
        key = str(name).casefold()
        category = by_name.setdefault(key, Category(str(name)))
        category.picture = category.picture or str(picture or "")
        runs.setdefault((key, stream), []).append((float(started), float(ended)))
    for (key, _stream), spans in runs.items():
        category = by_name[key]
        merged = _merge(spans)
        category.streams += 1
        category.spans += merged
        category.seconds += sum(b - a for a, b in merged)
        category.longest = max(category.longest, *(b - a for a, b in merged))
        category.last = max(category.last, merged[-1][1])
    return sorted(by_name.values(), key=lambda c: (-c.seconds, c.name.casefold()))


def _merge(spans: List[Tuple[float, float]]) -> List[Tuple[float, float]]:
    out: List[Tuple[float, float]] = []
    for start, end in sorted(spans):
        if out and start <= out[-1][1]:
            out[-1] = (out[-1][0], max(out[-1][1], end))
        else:
            out.append((start, end))
    return out


def add_viewers(manager: Any, found: Sequence[Category], platforms: Iterable[str]) -> None:
    """Fill in each category's average viewers: the platforms' own averages added up."""
    spans = sorted((a, b) for c in found for a, b in c.spans if b > a)
    if not spans:
        return
    marks = list(platforms)
    rows = store.read(manager, f"SELECT timestamp, platform, value FROM channel_samples WHERE kind = 'viewers' AND platform IN ({','.join('?' * len(marks))}) "
                      "AND timestamp BETWEEN ? AND ? ORDER BY timestamp", (*marks, spans[0][0], max(b for _a, b in spans)))
    for category in found:
        sums: Dict[str, List[int]] = {}
        for value, platform in _inside(((t, (v, p)) for t, p, v in rows), category.spans):
            sums.setdefault(platform, []).append(value)
        category.average = sum(sum(v) / len(v) for v in sums.values()) if sums else None


def add_follows(manager: Any, found: Sequence[Category], without: Sequence[str]) -> None:
    from .viewer_directory import without_platforms

    spans = [span for c in found for span in c.spans]
    if not spans:
        return
    clause, params = without_platforms(without)
    rows = store.read(manager, f"SELECT timestamp FROM user_events WHERE event_type = 'follow' AND timestamp BETWEEN ? AND ?{clause} ORDER BY timestamp",
                      (min(a for a, _b in spans), max(b for _a, b in spans), *params))
    for category in found:
        category.follows = len(_inside(((t, 1) for t, in rows), category.spans))


def _inside(timed: Iterable[Tuple[float, Any]], spans: Sequence[Tuple[float, float]]) -> List[Any]:
    """The values whose time lies in one of *spans*. Both are in order of time."""
    left, out = sorted(spans), []
    at = 0
    for t, value in timed:
        while at < len(left) and left[at][1] <= t:
            at += 1
        if at == len(left):
            break
        if left[at][0] <= t:
            out.append(value)
    return out


def totals(manager: Any, kind: str, rng: Any, platform: str) -> List[Tuple[float, int]]:
    """(time, value) samples of a total in the range, starting with the last one from before it."""
    start = 0.0 if getattr(rng, "all_time", False) else rng.start_ts
    before = store.read(manager, "SELECT timestamp, value FROM channel_samples WHERE kind = ? AND platform = ? AND timestamp < ? "
                        "ORDER BY timestamp DESC LIMIT 1", (kind, platform, start))
    rows = store.read(manager, "SELECT timestamp, value FROM channel_samples WHERE kind = ? AND platform = ? AND timestamp BETWEEN ? AND ? "
                      "ORDER BY timestamp", (kind, platform, start, rng.end_ts))
    return [(start, int(v)) for _t, v in before] + [(float(t), int(v)) for t, v in rows]
