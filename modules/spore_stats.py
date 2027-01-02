# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Statistics for overlays: leaderboards and end-of-stream credits.

Overlays ask through the socket ``get_data`` event (Spore runtime ``sporeDbGet``):

* ``statistics/leaderboard/<metric>/<period>[/<limit>]`` → ``[{username, value}]``
* ``statistics/credits/<period>`` → ``{followers: [...], subscribers: [...], …}``
* ``statistics/latest/<kind>`` → ``{username, amount, currency, timestamp}`` of the last follow,
  sub, giftsub, bit, donation or raid, or nothing
* ``statistics/top/<metric>/<period>`` → ``{username, amount}`` of who is first, or nothing
* ``statistics/recent/<kinds, comma separated, or any>/<limit>`` → the last stored alerts, newest
  first, with the fields a live alert has

A leaderboard or credits path may end in ``?without=<names, comma separated>&hidden=1`` to leave
out those names, and the viewers hidden in Statistics.

The last three only read: nothing is counted again. Test alerts are in neither the statistics
nor the stored alerts.

``period`` is ``session`` (since Mycelian started), ``today``, ``week``, ``month``
or ``all``. Reads the statistics database, so callers on the overlay server run
these off the gevent hub.
"""

from __future__ import annotations

import logging
import os
import re
import time
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional, Sequence, Tuple
from urllib.parse import parse_qs

from .viewer_directory import ANONYMOUS_NAMES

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

# kind -> event types, for "Latest follower" and so on
LATEST: Dict[str, Tuple[str, ...]] = {
    "follow": ("follow",),
    "sub": ("sub", "resub"),
    "giftsub": ("giftsub",),
    "bit": ("bit",),
    "donation": ("donation",),
    "raid": ("raid",),
}

# The newest stored alerts that are looked through for statistics/recent.
_RECENT_SCAN = 2000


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


def _top(event_type: str, start: float, end: float, limit: int, without: Sequence[str] = ()) -> List[Dict[str, Any]]:
    from .statistics_manager import get_statistics_manager

    left_out = {"without": list(without)} if without else {}
    return get_statistics_manager().get_top_users_in_range(start, end, event_type=event_type, limit=limit, **left_out) or []


def leaderboard(
    metric: str, period: str = "session", limit: int = 10, now: Optional[float] = None, without: Sequence[str] = ()
) -> List[Dict[str, Any]]:
    """Top viewers for ``metric`` in ``period``, highest first, leaving out the names in ``without``."""
    types, how = METRICS.get(metric, METRICS["bits"])
    limit = max(1, min(_MAX_LIMIT, int(limit or 10)))
    start, end = period_range(period, now)
    totals: Dict[str, float] = {}
    names: Dict[str, str] = {}
    for event_type in types:
        for row in _top(event_type, start, end, _MAX_LIMIT, without):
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


def credits(
    period: str = "session", per_section: int = 50, now: Optional[float] = None, without: Sequence[str] = ()
) -> Dict[str, Any]:
    """Names for an end-of-stream credits roll, one list per section (empty sections left out)."""
    start, end = period_range(period, now)
    per_section = max(1, min(_MAX_LIMIT, int(per_section or 50)))
    sections: List[Dict[str, Any]] = []
    for key, heading, types, show_amount in CREDITS_SECTIONS:
        seen: Dict[str, Dict[str, Any]] = {}
        for event_type in types:
            for row in _top(event_type, start, end, per_section, without):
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


def _number(value: Any) -> Any:
    try:
        number = float(value or 0)
    except (TypeError, ValueError):
        return 0
    return int(number) if number.is_integer() else round(number, 2)


def latest(kind: str) -> Optional[Dict[str, Any]]:
    """Who followed, subbed, gifted, cheered, tipped or raided last. None when nobody did yet."""
    from .statistics_manager import get_statistics_manager

    types = LATEST.get(kind)
    if types is None:
        return None
    row = get_statistics_manager().get_latest_event(types)
    if row is None:
        # Statistics that were reset or are newer than the Activity Feed.
        row = next(iter(recent_alerts(types, 1)), None)
        if row is None:
            return None
        amount = {"giftsub": row.get("gift_qty"), "bit": row.get("amt_cheered"), "raid": row.get("raider_count")}.get(kind)
        row = {**row, "amount": amount or row.get("amount"), "unit": row.get("currency")}
    return {
        "username": str(row.get("username") or "").strip() or "Anonymous",
        "amount": _number(row.get("amount")),
        "currency": str(row.get("unit") or "") if kind == "donation" else "",
        "timestamp": float(row.get("timestamp") or 0),
    }


def top(metric: str, period: str = "session", now: Optional[float] = None) -> Optional[Dict[str, Any]]:
    """The first of a leaderboard. Anonymous people and viewers hidden in Statistics don't count."""
    from .stream_report import hidden_viewers

    rows = leaderboard(metric, period, 1, now, without=[*hidden_viewers(), *ANONYMOUS_NAMES])
    return {"username": rows[0]["username"], "amount": rows[0]["value"]} if rows else None


def recent_alerts(kinds: Sequence[str] = (), limit: int = 10) -> List[Dict[str, Any]]:
    """The last stored alerts of these kinds (all when empty), newest first, shaped like live ones.

    Deleted alerts are gone from the storage, and so from here.
    """
    from . import alertutils
    from .alert_payloads import alert_kind, with_common_names

    wanted = {str(k).strip().lower() for k in kinds if str(k).strip()} - {"any"}
    limit = max(1, min(_MAX_LIMIT, int(limit or 10)))
    out: List[Dict[str, Any]] = []
    for stored in alertutils.alert_state_manager.get_stored_alerts_since(0, _RECENT_SCAN):
        if stored.get("is_test") or stored.get("is_replay") or stored.get("is_simulation"):
            continue
        payload = alertutils.build_replay_instant_payload(stored, str(stored.get("alert_id") or ""))
        for key in ("is_replay", "original_alert_id", "original_event_id"):
            payload.pop(key, None)
        payload["timestamp"] = alertutils.safe_alert_timestamp(stored.get("timestamp", 0))
        payload = with_common_names(payload)
        if wanted and alert_kind(payload) not in wanted:
            continue
        out.append(payload)
        if len(out) >= limit:
            break
    return out


def _live_path(parts: List[str], path: str) -> Dict[str, Any]:
    """latest, top and recent. A failed read is an error: the overlay keeps what it shows."""
    try:
        if parts[1] == "latest":
            data: Any = latest(parts[2] if len(parts) > 2 else "")
        elif parts[1] == "top":
            period = parts[3] if len(parts) > 3 and parts[3] in PERIODS else "session"
            data = top(parts[2] if len(parts) > 2 else "bits", period)
        else:
            kinds = parts[2].split(",") if len(parts) > 2 else []
            data = recent_alerts(kinds, int(parts[3]) if len(parts) > 3 and parts[3].isdigit() else 10)
        return {"data": data, "path": path}
    except Exception as exc:
        logger.debug("statistics path %s failed: %s", path, exc, exc_info=True)
        return {"error": "The statistics couldn't be read.", "path": path}


def _left_out(query: str) -> List[str]:
    """The names a leaderboard or credits path leaves out."""
    from .stream_report import hidden_viewers

    asked = parse_qs(query)
    names = [n.strip().lstrip("@") for n in re.split(r"[,\n]", ",".join(asked.get("without", [])))]
    return [n for n in names if n] + (hidden_viewers() if asked.get("hidden") == ["1"] else [])


def handle_path(path: str) -> Optional[Dict[str, Any]]:
    """Answer one of the ``statistics/...`` paths of this module; None if not ours."""
    place, _, query = str(path or "").partition("?")
    parts = [p for p in place.split("/") if p]
    if len(parts) < 2 or parts[0] != "statistics":
        return None
    if parts[1] in ("latest", "top", "recent"):
        return _live_path(parts, path)
    try:
        if parts[1] == "leaderboard":
            metric = parts[2] if len(parts) > 2 else "bits"
            period = parts[3] if len(parts) > 3 and parts[3] in PERIODS else "session"
            limit = int(parts[4]) if len(parts) > 4 and parts[4].isdigit() else 10
            return {"data": leaderboard(metric, period, limit, without=_left_out(query)), "path": path}
        if parts[1] == "credits":
            period = parts[2] if len(parts) > 2 and parts[2] in PERIODS else "session"
            return {"data": credits(period, without=_left_out(query)), "path": path}
    except Exception as exc:
        logger.debug("statistics path %s failed: %s", path, exc, exc_info=True)
        return {"data": [] if parts[1] == "leaderboard" else {"period": "session", "sections": []}, "path": path}
    return None
