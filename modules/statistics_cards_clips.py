# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""The Clips cards of the Statistics page. Dates are about when a clip was made."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Callable, Dict, List

from .clip_stats import ClipReader
from .statistics_card_types import OVER_TIME, RANKED, CardData, CardSpec, Query

NOBODY = "No clips were made in this range."
READING = "Older clips are still being read from Twitch."


def _reader(q: Query) -> ClipReader:
    return q.once("clips", lambda: ClipReader(q.manager, q.rng))


def _data(q: Query, **shown: Any) -> CardData:
    return CardData(empty=NOBODY, note="" if _reader(q).complete else READING, **shown)


def _top(q: Query) -> CardData:
    rows = [{"username": c["title"] or "Untitled clip", "value": c["views"], "detail": f"{c['by']} · {datetime.fromtimestamp(c['when']):%b %d, %Y}",
             "url": c["url"], "picture": c["picture"], "viewer": False} for c in _reader(q).top(q.limit)]
    return _data(q, rows=rows, unit="views")


def _makers(value: str, unit: str) -> Callable[[Query], CardData]:
    def read(q: Query) -> CardData:
        people = q.once(("clip makers", q.hidden), lambda: _reader(q).makers(q.hidden))
        ranked = sorted(people, key=lambda p: (-p[value], p["username"].lower()))
        rows: List[Dict[str, Any]] = [
            {"username": p["username"], "value": p[value], "viewer": p["known"],
             "detail": p["title"] if value == "best" else ""} for p in ranked[:q.limit]]
        total = 0 if value == "best" else sum(p[value] for p in people)
        return _data(q, rows=rows, unit=unit, total=total)

    return read


def _categories(q: Query) -> CardData:
    rows = [{"username": name, "value": n, "picture": picture, "viewer": False} for name, picture, n in _reader(q).categories(q.limit)]
    return _data(q, rows=rows, unit="clips", total=_reader(q).totals()["clips"])


def _over_time(q: Query) -> CardData:
    labels, values = _reader(q).over_time()
    return _data(q, labels=labels, values=values, unit="new clips")


def _numbers(q: Query) -> CardData:
    totals = _reader(q).totals()
    if not totals["clips"]:
        return _data(q)
    clips = totals["clips"]
    return _data(q, facts=[
        ("Clips", f"{clips:,}", ""), ("Views", f"{totals['views']:,}", ""), ("Views per clip", f"{totals['views'] / clips:,.1f}", ""),
        ("People who clipped", f"{len(_reader(q).makers()):,}", ""), ("Average length", f"{totals['seconds'] / clips:.0f} seconds", ""),
        ("Most views on one clip", f"{totals['best']:,}", "")])


def _card(key: str, title: str, icon: str, query: Callable[[Query], CardData], views: Any, width: int = 2, **more: Any) -> CardSpec:
    return CardSpec(key, title, icon, "clips", query, views, width, needs=("twitch",), **more)


_LISTS = ("list", "bars", "table")
CLIP_CARDS: List[CardSpec] = [
    _card("clip_top", "Most viewed clips", "movie", _top, _LISTS, 3, rows=5, sub="Click a clip to watch it on Twitch"),
    _card("clip_best", "Viewers with the most viewed clip", "military_tech", _makers("best", "views"), _LISTS, 3, rows=5,
          sub="Each viewer's best clip"),
    _card("clip_makers", "Who clips the most", "content_cut", _makers("clips", "clips"), RANKED, rows=10),
    _card("clip_views", "Most clip views in total", "visibility", _makers("views", "views"), RANKED, rows=10),
    _card("clip_categories", "Clips per category", "category", _categories, RANKED, rows=10),
    _card("clip_time", "New clips over time", "show_chart", _over_time, OVER_TIME, 4),
    _card("clip_numbers", "Clips in numbers", "pin", _numbers, ("facts",)),
]
