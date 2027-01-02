# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""
Read-only analytics over the statistics event log for the Statistics tab.

Everything here only SELECTs from ``user_events`` through the StatisticsManager's
connection pool. Nothing writes: charts, deltas and leaderboards are derived at read
time from the rows the manager already records. Viewers are told apart with the shared
SQL in ``viewer_directory``, so somebody who changed their name is still one viewer.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional, Sequence, Tuple

from .viewer_directory import (
    NOT_SYSTEM, by_viewer, distinct_viewers, fold, viewer_clause, without_platforms, without_viewers,
)

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class EventType:
    key: str
    label: str
    icon: str  # Material icon name
    amount_label: str = ""  # what ``amount`` means, when it is meaningful


# Every event type the StatisticsManager records (see ``_record_event``).
EVENT_TYPES: Dict[str, EventType] = {
    e.key: e
    for e in (
        EventType("chat_message", "Chat messages", "chat"),
        EventType("bit", "Bits", "diamond", "bits"),
        EventType("sub", "New subs", "star"),
        EventType("resub", "Resubs", "autorenew", "months"),
        EventType("giftsub", "Gift subs", "redeem", "subs gifted"),
        EventType("giftsub_received", "Gift subs received", "card_giftcard", "subs received"),
        EventType("kicks", "Kicks", "bolt", "Kicks"),
        EventType("sub_upgrade", "Sub upgrades", "upgrade"),
        EventType("jewels", "Jewels", "redeem", "Jewels"),
        EventType("donation", "Donations", "volunteer_activism"),
        EventType("charity", "Charity donations", "favorite_border"),
        EventType("point_redeem", "Point redeems", "toll", "points"),
        EventType("follow", "Follows", "favorite"),
        EventType("raid", "Raids", "groups", "raiders"),
        EventType("watch_streak", "Watch streaks", "local_fire_department", "streak"),
        EventType("connector", "Connector runs", "cable"),
        EventType("chatbot_command", "Bot commands", "terminal"),
        EventType("chatbot_event", "Bot events", "smart_toy"),
        EventType("quote_redeem", "Quote redeems", "format_quote"),
        EventType("giveaway_entry", "Giveaway entries", "confirmation_number"),
        EventType("giveaway_win", "Giveaway wins", "emoji_events"),
        EventType("giveaway_draw_complete", "Giveaway draws", "casino"),
        EventType("poll_complete", "Polls finished", "ballot"),
        EventType("poll_win", "Poll wins", "how_to_vote"),
        EventType("prediction_complete", "Predictions paid out", "insights", "points"),
        EventType("prediction_win", "Prediction winnings", "emoji_events", "points won"),
        EventType("game_unlock", "Trophies & achievements", "military_tech"),
        EventType("game_completed", "Games completed", "workspace_premium"),
        EventType("game_started", "Games started", "sports_esports"),
        EventType("game_milestone", "Game milestones", "flag"),
    )
}


@dataclass(frozen=True)
class Metric:
    """A headline number: a combination of event types and how to aggregate them."""

    key: str
    label: str
    icon: str
    parts: Tuple[Tuple[str, str], ...]  # (event_type, "count" | "sum")
    distinct_users: bool = False


METRICS: Tuple[Metric, ...] = (
    Metric("chat", "Chat messages", "chat", (("chat_message", "count"),)),
    Metric("viewers", "Active viewers", "groups", (), distinct_users=True),
    Metric("bits", "Bits cheered", "diamond", (("bit", "sum"),)),
    Metric("subs", "Subs", "star", (("sub", "count"), ("resub", "count"))),
    Metric("upgrades", "Sub upgrades", "upgrade", (("sub_upgrade", "count"),)),
    Metric("gifts", "Gifted subs", "redeem", (("giftsub", "sum"),)),
    Metric("points", "Channel points", "toll", (("point_redeem", "sum"),)),
    Metric("follows", "Follows", "favorite", (("follow", "count"),)),
    Metric("raids", "Raids", "groups_2", (("raid", "count"),)),
    Metric("donations", "Donations", "volunteer_activism", (("donation", "count"),)),
    Metric("kicks", "Kicks", "bolt", (("kicks", "sum"),)),
    Metric("commands", "Bot commands", "terminal", (("chatbot_command", "count"),)),
)
METRICS_BY_KEY: Dict[str, Metric] = {m.key: m for m in METRICS}


# ----- date ranges -----

@dataclass(frozen=True)
class DateRange:
    start: datetime
    end: datetime  # inclusive, end of day
    label: str
    all_time: bool = False

    @property
    def start_ts(self) -> float:
        return self.start.timestamp()

    @property
    def end_ts(self) -> float:
        return self.end.timestamp()

    @property
    def days(self) -> int:
        return max(1, (self.end.date() - self.start.date()).days + 1)

    def previous(self) -> "DateRange":
        """The equally long period right before this one (for deltas)."""
        span = timedelta(days=self.days)
        return DateRange(self.start - span, self.end - span, "previous period")

    def reaching(self, first_ts: Optional[float]) -> "DateRange":
        """For things older than the first event: "All time" starts at *first_ts* then."""
        if not self.all_time or not first_ts or first_ts >= self.start_ts:
            return self
        return DateRange(_day_start(datetime.fromtimestamp(first_ts)), self.end, self.label, True)


def _day_start(d: datetime) -> datetime:
    return d.replace(hour=0, minute=0, second=0, microsecond=0)


def _day_end(d: datetime) -> datetime:
    return d.replace(hour=23, minute=59, second=59, microsecond=999999)


PRESETS: Tuple[Tuple[str, str], ...] = (
    ("today", "Today"),
    ("7d", "7 days"),
    ("30d", "30 days"),
    ("90d", "90 days"),
    ("all", "All time"),
)


def preset_range(key: str, *, now: Optional[datetime] = None, first_event_ts: Optional[float] = None) -> DateRange:
    now = now or datetime.now()
    end = _day_end(now)
    if key == "today":
        return DateRange(_day_start(now), end, "Today")
    if key == "all":
        start = datetime.fromtimestamp(first_event_ts) if first_event_ts else now - timedelta(days=29)
        return DateRange(_day_start(start), end, "All time", True)
    days = {"7d": 7, "30d": 30, "90d": 90}.get(key, 30)
    return DateRange(_day_start(now - timedelta(days=days - 1)), end, f"Last {days} days")


def custom_range(start: datetime, end: datetime) -> DateRange:
    if end < start:
        start, end = end, start
    label = f"{start:%b %d, %Y} – {end:%b %d, %Y}"
    return DateRange(_day_start(start), _day_end(end), label)


# ----- buckets -----

def bucket_for(rng: DateRange) -> str:
    """Hourly buckets for a single day, daily otherwise (weekly past ~6 months)."""
    if rng.days <= 1:
        return "hour"
    if rng.days > 190:
        return "week"
    return "day"


_BUCKET_SQL = {
    "hour": "strftime('%Y-%m-%d %H', timestamp, 'unixepoch', 'localtime')",
    "day": "strftime('%Y-%m-%d', timestamp, 'unixepoch', 'localtime')",
    # Monday-based week key: the date of that week's Monday.
    "week": "date(timestamp, 'unixepoch', 'localtime', '-' || ((CAST(strftime('%w', timestamp, 'unixepoch', 'localtime') AS INTEGER) + 6) % 7) || ' days')",
}


def bucket_expression(bucket: str) -> str:
    """SQL that turns ``timestamp`` into one of :func:`bucket_keys`."""
    return _BUCKET_SQL[bucket]


def bucket_of(ts: float, bucket: str) -> str:
    """The key of :func:`bucket_keys` that a time belongs to."""
    when = datetime.fromtimestamp(ts)
    if bucket == "week":
        when -= timedelta(days=when.weekday())
    return when.strftime("%Y-%m-%d %H" if bucket == "hour" else "%Y-%m-%d")


def bucket_keys(rng: DateRange, bucket: str) -> List[str]:
    keys: List[str] = []
    if bucket == "hour":
        cur = rng.start
        while cur <= rng.end:
            keys.append(cur.strftime("%Y-%m-%d %H"))
            cur += timedelta(hours=1)
        return keys
    cur = rng.start
    if bucket == "week":
        cur = cur - timedelta(days=cur.weekday())
        step = timedelta(days=7)
    else:
        step = timedelta(days=1)
    while cur <= rng.end:
        keys.append(cur.strftime("%Y-%m-%d"))
        cur += step
    return keys


def bucket_label(key: str, bucket: str) -> str:
    if bucket == "hour":
        return datetime.strptime(key, "%Y-%m-%d %H").strftime("%H:00")
    d = datetime.strptime(key, "%Y-%m-%d")
    if bucket == "week":
        return "Week of " + d.strftime("%b %d")
    return d.strftime("%b %d")


# ----- queries -----

class Insights:
    """Read-only queries. Each call borrows one pooled connection and returns it."""

    def __init__(self, manager: Any, without: Sequence[str] = ()):
        """*without* names services (twitch, youtube, kick) whose events are left out."""
        self.mgr = manager
        self._pc, self._pp = without_platforms(without)

    @property
    def _viewers(self) -> Any:
        return getattr(self.mgr, "viewers", None)

    def _query(self, sql: str, params: Sequence[Any] = ()) -> List[Tuple[Any, ...]]:
        if not getattr(self.mgr, "_stats_db_initialized", False):
            return []
        conn = None
        try:
            # Reads don't flush the pending event batch: that turned every UI read into an
            # INSERT + commit under the event write lock. The flusher writes within ~1 s.
            conn = self.mgr._get_stats_db_connection(flush_events=False)
            if conn is None:
                return []
            cur = conn.cursor()
            cur.execute(sql, tuple(params))
            return [tuple(r) for r in cur.fetchall()]
        except Exception as e:
            logger.error("statistics insights query failed: %s", e, exc_info=True)
            return []
        finally:
            self.mgr._return_stats_db_connection(conn)

    def _rows(self, username: Optional[str] = None) -> Tuple[str, List[Any]]:
        """`` AND ...`` for one viewer's events (or everybody's) on the services that are shown."""
        if not username:
            return self._pc, list(self._pp)
        clause, params = viewer_clause(self._viewers, username)
        return f" AND {clause}{self._pc}", [*params, *self._pp]

    # -- spans --

    def first_event_ts(self) -> Optional[float]:
        rows = self._query("SELECT MIN(timestamp) FROM user_events")
        return float(rows[0][0]) if rows and rows[0][0] is not None else None

    # -- per-type summary --

    def summary(self, rng: DateRange, username: Optional[str] = None) -> Dict[str, Any]:
        """``{"types": {type: {"count", "total", "peak"}}, "unique_users", "total_events"}``."""
        uc, up = self._rows(username)
        rows = self._query(
            "SELECT event_type, COUNT(*), COALESCE(SUM(amount), 0), COALESCE(MAX(amount), 0) "
            "FROM user_events WHERE timestamp >= ? AND timestamp <= ?" + uc + " GROUP BY event_type",
            [rng.start_ts, rng.end_ts, *up],
        )
        types = {
            r[0]: {"count": int(r[1] or 0), "total": float(r[2] or 0), "peak": float(r[3] or 0)}
            for r in rows
        }
        users = self._query(
            distinct_viewers(f"timestamp >= ? AND timestamp <= ? AND {NOT_SYSTEM}{uc}"),
            [rng.start_ts, rng.end_ts, *up],
        )
        return {
            "types": types,
            "unique_users": int(users[0][1] or 0) if users else 0,
            "total_events": sum(t["count"] for t in types.values()),
        }

    @staticmethod
    def metric_value(summary: Dict[str, Any], metric: Metric) -> float:
        if metric.distinct_users:
            return float(summary.get("unique_users", 0))
        types = summary.get("types", {})
        total = 0.0
        for event_type, agg in metric.parts:
            row = types.get(event_type) or {}
            total += float(row.get("total" if agg == "sum" else "count", 0) or 0)
        return total

    # -- time series --

    def timeseries(
        self, rng: DateRange, bucket: Optional[str] = None, username: Optional[str] = None
    ) -> Dict[str, Any]:
        """Per-bucket counts and sums for every event type, plus distinct users.

        Returns ``{"bucket", "keys", "labels", "types": {type: {"count": [...], "total": [...]}},
        "viewers": [...]}`` with zero-filled buckets.
        """
        bucket = bucket or bucket_for(rng)
        keys = bucket_keys(rng, bucket)
        index = {k: i for i, k in enumerate(keys)}
        expr = _BUCKET_SQL[bucket]
        uc, up = self._rows(username)
        rows = self._query(
            f"SELECT {expr} AS b, event_type, COUNT(*), COALESCE(SUM(amount), 0) FROM user_events "
            "WHERE timestamp >= ? AND timestamp <= ?" + uc + " GROUP BY b, event_type",
            [rng.start_ts, rng.end_ts, *up],
        )
        types: Dict[str, Dict[str, List[float]]] = {}
        for b, event_type, count, total in rows:
            i = index.get(b)
            if i is None:
                continue
            row = types.setdefault(event_type, {"count": [0] * len(keys), "total": [0.0] * len(keys)})
            row["count"][i] += int(count or 0)
            row["total"][i] += float(total or 0)
        viewers = [0] * len(keys)
        for b, n in self._query(
            distinct_viewers(f"timestamp >= ? AND timestamp <= ? AND {NOT_SYSTEM}{uc}", expr),
            [rng.start_ts, rng.end_ts, *up],
        ):
            i = index.get(b)
            if i is not None:
                viewers[i] = int(n or 0)
        return {
            "bucket": bucket,
            "keys": keys,
            "labels": [bucket_label(k, bucket) for k in keys],
            "types": types,
            "viewers": viewers,
        }

    @staticmethod
    def metric_series(series: Dict[str, Any], metric: Metric) -> List[float]:
        n = len(series.get("keys", []))
        if metric.distinct_users:
            return list(series.get("viewers", [0] * n))
        out = [0.0] * n
        for event_type, agg in metric.parts:
            row = series.get("types", {}).get(event_type)
            if not row:
                continue
            vals = row["total"] if agg == "sum" else row["count"]
            for i, v in enumerate(vals):
                out[i] += v
        return out

    # -- heatmap --

    def heatmap(self, rng: DateRange, event_types: Optional[Sequence[str]] = None) -> List[List[int]]:
        """7×24 grid of event counts, rows Monday..Sunday, columns hour 0..23 (local time)."""
        grid = [[0] * 24 for _ in range(7)]
        type_clause, params = self._pc, [rng.start_ts, rng.end_ts, *self._pp]
        if event_types:
            type_clause += " AND event_type IN (" + ",".join("?" * len(event_types)) + ")"
            params += list(event_types)
        for dow, hour, n in self._query(
            "SELECT CAST(strftime('%w', timestamp, 'unixepoch', 'localtime') AS INTEGER), "
            "CAST(strftime('%H', timestamp, 'unixepoch', 'localtime') AS INTEGER), COUNT(*) "
            "FROM user_events WHERE timestamp >= ? AND timestamp <= ?" + type_clause + " GROUP BY 1, 2",
            params,
        ):
            grid[(int(dow) + 6) % 7][int(hour)] = int(n or 0)  # SQLite %w: 0 = Sunday
        return grid

    # -- leaderboards --

    def leaders(
        self,
        rng: DateRange,
        event_types: Sequence[str],
        agg: str = "count",
        limit: int = 10,
        exclude: Sequence[str] = (),
    ) -> List[Dict[str, Any]]:
        """Top viewers for the given event types. ``agg`` is count, sum or max.

        ``exclude`` names viewers to leave out (any case, any name they have had).
        """
        if not event_types:
            return []
        value = {"count": "n", "sum": "total", "max": "peak"}[agg]
        placeholders = ",".join("?" * len(event_types))
        keep, excluded = without_viewers(self._viewers, exclude)
        where = f"timestamp >= ? AND timestamp <= ? AND event_type IN ({placeholders}) AND {NOT_SYSTEM}{self._pc}"
        rows = self._query(
            f"SELECT username, {value}, n FROM {by_viewer(where)} WHERE {keep} ORDER BY 2 DESC, n DESC LIMIT ?",
            [rng.start_ts, rng.end_ts, *event_types, *self._pp, *excluded, limit],
        )
        return [{"username": r[0] or "?", "value": float(r[1] or 0), "events": int(r[2] or 0)} for r in rows]

    def recent_events(
        self, rng: DateRange, username: str, event_types: Optional[Sequence[str]] = None, limit: int = 200
    ) -> List[Dict[str, Any]]:
        uc, up = self._rows(username)
        type_clause = ""
        params: List[Any] = [rng.start_ts, rng.end_ts, *up]
        if event_types:
            type_clause = " AND event_type IN (" + ",".join("?" * len(event_types)) + ")"
            params += list(event_types)
        rows = self._query(
            "SELECT event_type, amount, alert_name, timestamp FROM user_events "
            "WHERE timestamp >= ? AND timestamp <= ?" + uc + type_clause + " ORDER BY timestamp DESC LIMIT ?",
            [*params, limit],
        )
        return [
            {"event_type": r[0], "amount": float(r[1] or 0), "alert_name": r[2] or "", "timestamp": float(r[3] or 0)}
            for r in rows
        ]

    def twitch_viewers(self, usernames: Sequence[str]) -> set:
        """Lowercased names among ``usernames`` known to be Twitch viewers.

        The viewer directory knows most of them. Events from before platforms were kept go by
        Twitch-only event types and by the Twitch chat counter; subs and gifts are left out
        (YouTube memberships look alike).
        """
        names, found = [], set()
        for name in sorted({fold(u) for u in usernames if fold(u)}):
            viewer = self._viewers.find(name) if self._viewers is not None else None
            if viewer is None or not viewer.platform:
                names.append(name)
            elif viewer.platform == "twitch":
                found.add(name)
        if not names:
            return found
        marks = ",".join("?" * len(names))
        rows = self._query(
            "SELECT DISTINCT IFNULL(username_lower, lower(username)) FROM user_events "
            "WHERE event_type IN ('bit', 'point_redeem', 'follow', 'raid', 'watch_streak') AND IFNULL(platform, '') IN ('', 'twitch') "
            f"AND IFNULL(username_lower, lower(username)) IN ({marks})",
            names,
        )
        found |= {str(r[0]) for r in rows if r and r[0]}
        chat = getattr(getattr(getattr(self.mgr, "data", None), "chat", None), "user_stats", None) or {}
        for key, stats in list(chat.items()):
            lowered = str(key).strip().lower()
            if lowered in names and int(getattr(stats, "twitch_messages_received", 0) or 0) > 0:
                found.add(lowered)
        return found

    def user_span(self, username: str) -> Tuple[Optional[float], Optional[float], int]:
        uc, up = self._rows(username)
        rows = self._query("SELECT MIN(timestamp), MAX(timestamp), COUNT(*) FROM user_events WHERE 1=1" + uc, up)
        if not rows or rows[0][2] == 0:
            return None, None, 0
        return float(rows[0][0]), float(rows[0][1]), int(rows[0][2])


def pct_change(current: float, previous: float) -> Optional[float]:
    """Percent change, or None when there is no previous value to compare against."""
    if previous <= 0:
        return None
    return (current - previous) / previous * 100.0


def compact(n: float) -> str:
    """1,284 / 12.9K / 4.2M."""
    n = float(n or 0)
    a = abs(n)
    if a >= 1_000_000:
        return f"{n / 1_000_000:.1f}M".replace(".0M", "M")
    if a >= 10_000:
        return f"{n / 1_000:.1f}K".replace(".0K", "K")
    if n == int(n):
        return f"{int(n):,}"
    return f"{n:,.1f}"
