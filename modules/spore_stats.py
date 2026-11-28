# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Statistics for overlays: leaderboards and end-of-stream credits.

Overlays ask through the socket ``get_data`` event (Spore runtime ``sporeDbGet``):

* ``statistics/leaderboard/<metric>/<period>[/<limit>]`` → ``[{username, value}]``
* ``statistics/credits/<period>`` → ``{followers: [...], subscribers: [...], …}``

``period`` is ``session`` (since Mycelian started), ``today``, ``week``, ``month``
or ``all``. Reads the statistics database, so callers on the overlay server run
these off the gevent hub.
"""

from __future__ import annotations

import logging
import os
import time
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)

PERIODS = ("session", "today", "week", "month", "all")

# metric -> (event types, value: "amount" sums the event amount, "count" counts events)
METRICS: Dict[str, Tuple[Tuple[str, ...], str]] = {
    "bits": (("bit",), "amount"),
    "gift_subs": (("giftsub",), "amount"),
    "subs": (("sub", "resub"), "count"),
    "donations": (("donation",), "amount"),
    "raids": (("raid",), "amount"),
    "chat": (("chat_message",), "count"),
    "redeems": (("point_redeem",), "count"),
    "watch_streaks": (("watch_streak",), "count"),
}

# Credits sections, in roll order: (key, heading, event types, show amount)
CREDITS_SECTIONS: Tuple[Tuple[str, str, Tuple[str, ...], bool], ...] = (
    ("followers", "New followers", ("follow",), False),
    ("subscribers", "Subscribers", ("sub", "resub"), False),
    ("gifters", "Gifted subs", ("giftsub",), True),
    ("cheerers", "Cheers", ("bit",), True),
    ("donors", "Donations", ("donation",), True),
    ("raiders", "Raids", ("raid",), True),
    ("chatters", "Chatters", ("chat_message",), False),
)

_MAX_LIMIT = 200


def session_started() -> float:
    """When this run of Mycelian started (the "session" period)."""
    try:
        import psutil

        return float(psutil.Process(os.getpid()).create_time())
    except Exception:
        return _IMPORT_TIME


_IMPORT_TIME = time.time()


def period_range(period: str, now: Optional[float] = None) -> Tuple[float, float]:
    now = time.time() if now is None else now
    local = datetime.fromtimestamp(now)
    if period == "today":
        start = local.replace(hour=0, minute=0, second=0, microsecond=0)
    elif period == "week":
        start = (local - timedelta(days=local.weekday())).replace(hour=0, minute=0, second=0, microsecond=0)
    elif period == "month":
        start = local.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    elif period == "all":
        return 0.0, now
    else:
        return session_started(), now
    return start.timestamp(), now


def _top(event_type: str, start: float, end: float, limit: int) -> List[Dict[str, Any]]:
    from .statistics_manager import get_statistics_manager

    return get_statistics_manager().get_top_users_in_range(start, end, event_type=event_type, limit=limit) or []


def leaderboard(metric: str, period: str = "session", limit: int = 10, now: Optional[float] = None) -> List[Dict[str, Any]]:
    """Top viewers for ``metric`` in ``period``, highest first."""
    types, how = METRICS.get(metric, METRICS["bits"])
    limit = max(1, min(_MAX_LIMIT, int(limit or 10)))
    start, end = period_range(period, now)
    totals: Dict[str, float] = {}
    names: Dict[str, str] = {}
    for event_type in types:
        for row in _top(event_type, start, end, _MAX_LIMIT):
            name = str(row.get("username") or "").strip()
            if not name:
                continue
            key = name.lower()
            names.setdefault(key, name)
            value = float(row.get("total_amount") or 0) if how == "amount" else float(row.get("event_count") or 0)
            totals[key] = totals.get(key, 0.0) + value
    ranked = sorted(totals.items(), key=lambda kv: (-kv[1], names[kv[0]].lower()))[:limit]
    return [{"rank": i + 1, "username": names[k], "value": int(v) if float(v).is_integer() else round(v, 2)}
            for i, (k, v) in enumerate(ranked) if v > 0]


def credits(period: str = "session", per_section: int = 50, now: Optional[float] = None) -> Dict[str, Any]:
    """Names for an end-of-stream credits roll, one list per section (empty sections left out)."""
    start, end = period_range(period, now)
    per_section = max(1, min(_MAX_LIMIT, int(per_section or 50)))
    sections: List[Dict[str, Any]] = []
    for key, heading, types, show_amount in CREDITS_SECTIONS:
        seen: Dict[str, Dict[str, Any]] = {}
        for event_type in types:
            for row in _top(event_type, start, end, per_section):
                name = str(row.get("username") or "").strip()
                if not name:
                    continue
                entry = seen.setdefault(name.lower(), {"username": name, "amount": 0.0})
                entry["amount"] += float(row.get("total_amount") or 0)
        if not seen:
            continue
        people = sorted(seen.values(), key=lambda e: (-e["amount"], e["username"].lower()))[:per_section]
        sections.append({
            "key": key,
            "heading": heading,
            "names": [p["username"] for p in people],
            "amounts": [int(p["amount"]) if float(p["amount"]).is_integer() else round(p["amount"], 2)
                        for p in people] if show_amount else [],
        })
    return {"period": period, "sections": sections}


def handle_path(path: str) -> Optional[Dict[str, Any]]:
    """Answer a ``statistics/leaderboard/...`` or ``statistics/credits/...`` path; None if not ours."""
    parts = [p for p in str(path or "").split("/") if p]
    if len(parts) < 2 or parts[0] != "statistics":
        return None
    try:
        if parts[1] == "leaderboard":
            metric = parts[2] if len(parts) > 2 else "bits"
            period = parts[3] if len(parts) > 3 and parts[3] in PERIODS else "session"
            limit = int(parts[4]) if len(parts) > 4 and parts[4].isdigit() else 10
            return {"data": leaderboard(metric, period, limit), "path": path}
        if parts[1] == "credits":
            period = parts[2] if len(parts) > 2 and parts[2] in PERIODS else "session"
            return {"data": credits(period), "path": path}
    except Exception as exc:
        logger.debug("statistics path %s failed: %s", path, exc, exc_info=True)
        return {"data": [] if parts[1] == "leaderboard" else {"period": "session", "sections": []}, "path": path}
    return None
