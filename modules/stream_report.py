# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""The report about one finished stream: numbers against the last one, viewers, clips, markers.

Built from the statistics event log for the stream's time span. The headline numbers are also
saved with the stream (:func:`totals`), so old reports keep them.
"""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Any, Dict, List, Optional, Sequence

from .statistics_insights import METRICS, METRICS_BY_KEY, DateRange, Insights, pct_change
from .viewer_directory import NOT_SYSTEM, by_viewer, without_viewers

logger = logging.getLogger(__name__)

TOP = 5
REGULAR_OF = 5     # a regular chatted in at least REGULAR_MIN of the last REGULAR_OF streams
REGULAR_MIN = 3
OPEN_WITHIN_S = 900.0  # the report window opens by itself only this soon after the stream

# Top viewer lists: (title, icon, event types, aggregation, unit)
BOARDS = (
    ("Top chatters", "chat", ("chat_message",), "count", "messages"),
    ("Top cheerers", "diamond", ("bit",), "sum", "bits"),
    ("Top gifters", "redeem", ("giftsub",), "sum", "gifted"),
)


def _span(start: float, end: float) -> DateRange:
    """A range to the second (the Statistics tab's ranges cover whole days)."""
    return DateRange(datetime.fromtimestamp(start), datetime.fromtimestamp(end), "stream")


def _insights() -> Insights:
    from .statistics_manager import get_statistics_manager

    return Insights(get_statistics_manager())


def hidden_viewers() -> List[str]:
    """Viewers the user left out of the statistics rankings."""
    try:
        from . import dataobjects

        saved = getattr(dataobjects.state_manager.get_app_settings(), "statistics_filters", None) or {}
        return [str(v) for v in saved.get("hidden_viewers") or [] if str(v or "").strip()]
    except Exception:
        logger.debug("statistics filters not read", exc_info=True)
        return []


def totals(start: float, end: float) -> Dict[str, float]:
    summary = _insights().summary(_span(start, end))
    return {m.key: Insights.metric_value(summary, m) for m in METRICS}


def average_viewers(session: Dict[str, Any]) -> Optional[int]:
    v = session.get("viewers") or {}
    return round(v["sum"] / v["n"]) if v.get("n") else None


_CHATTED = f"timestamp >= ? AND timestamp <= ? AND event_type = 'chat_message' AND {NOT_SYSTEM}"


def _chatters(insights: Insights, session: Dict[str, Any], hidden: Sequence[str] = ()) -> Dict[Any, str]:
    """{viewer: name} of everyone who chatted during *session*, without the *hidden* viewers."""
    keep, excluded = without_viewers(insights._viewers, hidden)
    rows = insights._query(f"SELECT person, username FROM {by_viewer(_CHATTED)} WHERE {keep}",
                           (session["started"], session["ended"], *excluded))
    return {r[0]: str(r[1]) for r in rows if r[0]}


def first_timers(insights: Insights, session: Dict[str, Any], names: Dict[Any, str]) -> List[str]:
    """Chatters with nothing in the event log from before this stream."""
    first = insights.first_event_ts()
    if not names or first is None or first >= session["started"]:
        return []  # nothing older to compare with: everyone would look new
    rows = insights._query(
        f"SELECT person FROM {by_viewer('timestamp < ?')}", (session["started"],))
    known = {r[0] for r in rows}
    return sorted((name for key, name in names.items() if key not in known), key=str.casefold)


def new_regulars(insights: Insights, session: Dict[str, Any], names: Dict[Any, str],
                 earlier: Sequence[Dict[str, Any]]) -> List[str]:
    """Chatters who became regulars with this stream (they weren't at the previous one).

    *earlier* is the streams before this one, newest first.
    """
    if len(earlier) < REGULAR_MIN - 1:
        return []
    seen = [set(_chatters(insights, s)) for s in earlier[:REGULAR_OF]]
    out = []
    for key, name in names.items():
        now = 1 + sum(key in s for s in seen[:REGULAR_OF - 1])
        before = sum(key in s for s in seen)
        if now >= REGULAR_MIN > before:
            out.append(name)
    return sorted(out, key=str.casefold)


def build(session: Dict[str, Any]) -> Dict[str, Any]:
    """Everything the report shows. Reads the database: call it off the UI thread."""
    from . import stream_sessions

    insights = _insights()
    earlier = [s for s in stream_sessions.history() if s["started"] < session["started"] and s["id"] != session.get("id")]
    last = earlier[0] if earlier else None
    span = _span(session["started"], session["ended"])
    now = totals(session["started"], session["ended"])
    if not any(now.values()):
        now = session.get("totals") or now  # the event log was cleared or moved since
    before = (last.get("totals") or totals(last["started"], last["ended"])) if last else {}

    def tile(key: str, label: str, icon: str, value: Optional[float], old: Optional[float]) -> Dict[str, Any]:
        change = pct_change(value, old) if value is not None and old is not None else None
        return {"key": key, "label": label, "icon": icon, "value": value, "previous": old, "change": change}

    # Only Twitch says how many are watching.
    where = "Twitch viewers" if len(session.get("platforms") or []) > 1 else "viewers"
    tiles = [tile("average", "Average " + where, "visibility", average_viewers(session), average_viewers(last) if last else None),
             tile("peak", "Peak " + where, "trending_up", (session.get("viewers") or {}).get("peak"),
                  ((last or {}).get("viewers") or {}).get("peak"))]
    tiles = [t for t in tiles if t["value"] is not None]
    for key in ("viewers", "chat", "follows", "subs", "gifts", "bits", "donations", "raids", "points"):
        m = METRICS_BY_KEY[key]
        value, old = float(now.get(key) or 0), float(before.get(key) or 0) if last else None
        if value or old or key in ("viewers", "chat", "follows"):
            label = "Active in chat" if key == "viewers" else m.label
            tiles.append(tile(key, label, m.icon, value, old))

    hidden = hidden_viewers()
    names = _chatters(insights, session, hidden)
    boards = [{"title": title, "icon": icon, "unit": unit, "rows": insights.leaders(span, types, agg, TOP, hidden)}
              for title, icon, types, agg, unit in BOARDS]
    return {
        "session": session,
        "last": last,
        "tiles": tiles,
        "boards": [b for b in boards if b["rows"]],
        "first_timers": first_timers(insights, session, names),
        "new_regulars": new_regulars(insights, session, names, earlier),
        "regulars_ready": len(earlier) >= REGULAR_MIN - 1,
        "emotes": _emotes(insights.mgr, span),
        "categories": _categories(session),
    }


def _emotes(manager: Any, span: DateRange) -> List[Dict[str, Any]]:
    from . import statistics_highlights, statistics_services

    try:
        return statistics_highlights.top_emotes(manager, span, statistics_services.connected())
    except Exception:
        logger.debug("The stream's emotes could not be read", exc_info=True)
        return []


def _categories(session: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Time per category, the longest first. The same category on two platforms counts once."""
    from . import channel_history, statistics_highlights

    return statistics_highlights.categories(channel_history.categories_of(session))


def moments(session: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Title changes, clips and markers in one list by time. ``at`` is seconds into the stream."""
    rows = [{"kind": "change", "t": c["t"], "text": c.get("title") or "", "detail": c.get("category") or ""}
            for c in session.get("changes") or []]
    rows += [{"kind": "clip", "t": c["t"], "text": c.get("title") or "Clip", "url": c.get("url") or "",
              "detail": f"by {c['by']}" if c.get("by") else ""} for c in session.get("clips") or []]
    rows += [{"kind": "marker", "t": m["t"], "text": m.get("text") or "Marker", "detail": ""} for m in session.get("markers") or []]
    for row in rows:
        row["at"] = max(0, int(row["t"] - session["started"]))
    return sorted(rows, key=lambda r: r["t"])


def image(session: Dict[str, Any], report: Dict[str, Any], streamer: str, theme: Any) -> Any:
    """The highlights picture for this stream, or None when nothing was recorded."""
    from . import statistics_highlights
    from .statistics_export import render_highlights_image

    insights, span = _insights(), _span(session["started"], session["ended"])
    highlights, source = insights.mgr.get_highlights_for_export(session["started"], session["ended"], exclude_users=hidden_viewers())
    if source != "event_log":
        return None
    highlights["top_emotes"] = statistics_highlights.with_pictures(report.get("emotes") or [])
    highlights["top_categories"] = report.get("categories") or []
    series = insights.timeseries(span)
    counts = [sum(row["count"][i] for kind, row in series["types"].items() if kind != "giveaway_draw_complete")
              for i in range(len(series["keys"]))]
    extra = {"activity_labels": series["labels"], "activity_values": counts, "activity_bucket": series["bucket"],
             "deltas": {t["key"]: t["change"] for t in report["tiles"]} if report["last"] else {}}
    return render_highlights_image(highlights, span.start, span.end, streamer_name=streamer, theme=theme, extra=extra, source=source)


# ----- when a stream ends -------------------------------------------------------------------


def opens_by_itself() -> bool:
    try:
        from . import dataobjects

        return bool(getattr(dataobjects.state_manager.get_app_settings(), "stream_report_opens", True))
    except Exception:
        return True


def announce(session: Dict[str, Any]) -> None:
    """Tell the user the report is ready, and open it when the stream has only just ended."""
    import time

    from .discord_service import duration_text
    from .notification_engine import notify

    def show() -> None:
        from .uiwindows.stream_report_ui import show_report

        show_report(session["id"])

    notify(f"You streamed for {duration_text(session['ended'] - session['started'])}.", type="success", source="statistics",
           title="Your stream report is ready", dedupe_key=f"stream_report:{session['id']}",
           actions=[{"kind": "call", "label": "Open report", "fn": show}])
    if opens_by_itself() and time.time() - session["ended"] < OPEN_WITHIN_S:
        show()
