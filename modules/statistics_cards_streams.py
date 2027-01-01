# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""The Streams and Categories cards of the Statistics page, and the growth of the channel."""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from . import channel_history as history, statistics_services as services
from .channel_history import Category, Stream
from .statistics_card_types import OVER_TIME, RANKED, CardData, CardSpec, Choice, Query
from .statistics_insights import bucket_for, bucket_keys, bucket_label, bucket_of, custom_range

NO_STREAMS = "No finished streams in this range yet."
WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")


def duration(seconds: float) -> str:
    hours, minutes = divmod(int(seconds // 60), 60)
    return f"{hours:,} h {minutes} min" if hours else f"{minutes} min"


def _day(ts: float) -> str:
    return f"{datetime.fromtimestamp(ts):%b %d, %Y}"


def _streams(q: Query) -> List[Stream]:
    return q.once(("streams", q.platforms), lambda: history.streams(q.manager, q.rng, q.platforms))


def _data(q: Query, **shown: Any) -> CardData:
    first = q.once("first stream", lambda: history.first_stream(q.manager))
    return CardData(empty=NO_STREAMS, note=q.known_since(first, "Streams are"), **shown)


def _average(values: Sequence[Optional[float]]) -> Optional[float]:
    known = [v for v in values if v is not None]
    return sum(known) / len(known) if known else None


# ----- streams -------------------------------------------------------------------------------------


def _numbers(q: Query) -> CardData:
    found = _streams(q)
    if not found:
        return _data(q)
    seconds = sum(s.seconds for s in found)
    facts = [("Streams", f"{len(found):,}", ""), ("Time live", duration(seconds), ""),
             ("Average length", duration(seconds / len(found)), "")]
    counted = [s for s in found if s.average is not None]
    if counted:
        watched = sum(s.average * s.seconds for s in counted) / sum(s.seconds for s in counted)
        facts += [("Average viewers", f"{watched:,.0f}", ""), ("Most viewers", f"{max(s.peak or 0 for s in counted):,}", ""),
                  ("Hours watched", f"{sum(s.average * s.seconds for s in counted) / 3600:,.0f}", "")]
    days = len({datetime.fromtimestamp(s.started).date() for s in found})
    facts.append(("Days with a stream", f"{days:,}", ""))
    return _data(q, facts=facts)


def _hours(q: Query) -> CardData:
    found = _streams(q)
    if not found:
        return _data(q)
    rng = q.rng.reaching(found[0].started)
    bucket = bucket_for(rng)
    keys = bucket_keys(rng, bucket)
    sums: Dict[str, float] = defaultdict(float)
    for s in found:
        sums[bucket_of(s.started, bucket)] += s.seconds / 3600
    return _data(q, labels=[bucket_label(k, bucket) for k in keys], values=[round(sums.get(k, 0), 1) for k in keys], unit="hours live")


def _viewers(q: Query) -> CardData:
    counted = [s for s in _streams(q) if s.average is not None]
    data = _data(q, labels=[f"{datetime.fromtimestamp(s.started):%b %d}" for s in counted],
                 values=[round(s.average) for s in counted], unit="average viewers")
    data.empty = "No stream with a known number of viewers in this range."
    return data


# What "best" can mean: key -> (label, unit, reader).
MEASURES: Dict[str, Tuple[str, str, Callable[[Stream], Optional[float]]]] = {
    "viewers": ("Average viewers", "average viewers", lambda s: s.average),
    "follows": ("New follows", "follows per stream", lambda s: s.totals.get("follows")),
    "chat": ("Chat messages", "messages per stream", lambda s: s.totals.get("chat")),
}
_MEASURE = Choice("measure", "Compare", tuple((k, v[0]) for k, v in MEASURES.items()))


def _steps(q: Query, labels: Sequence[str], step: Callable[[datetime], int], skip_empty: bool = False) -> CardData:
    """The average of a measure per step (weekday, hour) over the streams that started in it."""
    _label, unit, measure = MEASURES[q.option("measure")]
    groups: Dict[int, List[float]] = defaultdict(list)
    for s in _streams(q):
        value = measure(s)
        if value is not None:
            groups[step(datetime.fromtimestamp(s.started))].append(float(value))
    shown = range(len(labels)) if not skip_empty or not groups else range(min(groups), max(groups) + 1)
    values = [round(_average(groups.get(i, [])) or 0, 1) for i in shown]
    data = _data(q, labels=[labels[i] for i in shown], values=values, unit=unit, dated=False)
    if any(values):
        best = max(range(len(values)), key=values.__getitem__)
        n = len(groups[list(shown)[best]])
        data.sub = f"Best: {data.labels[best]}, from {n} stream{'s' if n != 1 else ''}"
    return data


def _weekdays(q: Query) -> CardData:
    return _steps(q, WEEKDAYS, lambda when: when.weekday())


def _start_hours(q: Query) -> CardData:
    return _steps(q, [f"{h:02d}:00" for h in range(24)], lambda when: when.hour, skip_empty=True)


def _records(q: Query) -> CardData:
    found = _streams(q)
    rows: List[Dict[str, Any]] = []

    def add(title: str, value: Callable[[Stream], Optional[float]], text: Callable[[float], str] = lambda v: f"{v:,.0f}") -> None:
        best = max(found, key=lambda s: value(s) or 0, default=None)
        if best is not None and value(best):
            rows.append({"username": title, "value": 0, "text": text(value(best)), "detail": _day(best.started), "viewer": False})

    add("Longest stream", lambda s: s.seconds, duration)
    add("Most viewers", lambda s: s.peak)
    add("Highest average viewers", lambda s: s.average)
    for key, title in (("viewers", "Most people active in chat"), ("chat", "Most chat messages"), ("follows", "Most new follows"),
                       ("subs", "Most subs"), ("gifts", "Most gifted subs"), ("bits", "Most bits"), ("kicks", "Most Kicks")):
        if key != "bits" and key != "kicks" or ("twitch" if key == "bits" else "kick") in q.have:
            add(title, lambda s, k=key: s.totals.get(k))
    run = _longest_run(found)
    if run[0] > 1:
        rows.append({"username": "Most weeks in a row with a stream", "value": 0, "text": f"{run[0]}", "detail": f"Since {_day(run[1])}", "viewer": False})
    return _data(q, rows=rows, unit="record")


def _longest_run(found: Sequence[Stream]) -> Tuple[int, float]:
    """(weeks in a row, first stream of them)."""
    best, start, count, last = (0, 0.0), 0.0, 0, None
    for s in found:
        day = datetime.fromtimestamp(s.started).date()
        week = (day.toordinal() - 1) // 7  # Mondays start a week
        if week == last:
            continue
        if last is None or week != last + 1:
            count, start = 0, s.started
        count, last = count + 1, week
        if count > best[0]:
            best = (count, start)
    return best


# ----- growth ----------------------------------------------------------------------------------------


def _growth(kind: str, unit: str) -> Callable[[Query], CardData]:
    def read(q: Query) -> CardData:
        samples = {p: history.totals(q.manager, kind, q.rng, p) for p in q.platforms if p in (q.spec.platforms or services.CHAT)}
        samples = {p: s for p, s in samples.items() if s}
        empty = "Nothing known yet. Totals are kept from now on."
        if not samples:
            return CardData(empty=empty)
        rng = q.rng
        if rng.all_time:
            rng = custom_range(datetime.fromtimestamp(min(s[0][0] for s in samples.values())), rng.end)
        bucket = bucket_for(rng)
        keys = bucket_keys(rng, bucket)
        now = bucket_of(datetime.now().timestamp(), bucket)
        per_key: Dict[str, Dict[str, int]] = defaultdict(dict)
        for platform, found in samples.items():
            for ts, value in found:
                per_key[max(bucket_of(ts, bucket), keys[0])][platform] = value
        labels, values, current = [], [], {}
        for key in keys:
            if key > now:
                break
            current.update(per_key.get(key, {}))
            if current:
                labels.append(bucket_label(key, bucket))
                values.append(sum(current.values()))
        # A service that joined later isn't growth.
        change = sum(found[-1][1] - found[0][1] for found in samples.values())
        return CardData(labels=labels, values=values, unit=unit, from_zero=False, empty=empty, change=change,
                        sub=f"{sum(s[-1][1] for s in samples.values()):,} now, {change:+,} in this range")

    return read


# ----- categories --------------------------------------------------------------------------------------


def _categories(q: Query) -> List[Category]:
    return q.once(("categories", q.platforms), lambda: history.categories(q.manager, _streams(q), q.platforms))


def _ranked(value: Callable[[Category], Optional[float]], unit: str, text: Optional[Callable[[Category], str]] = None,
            fill: Optional[Callable[[Query, List[Category]], None]] = None, whole: bool = True) -> Callable[[Query], CardData]:
    def read(q: Query) -> CardData:
        found = _categories(q)
        if fill is not None:
            q.once((unit, q.platforms), lambda: fill(q, found))
        ranked = sorted((c for c in found if value(c)), key=lambda c: (-value(c), c.name.casefold()))
        rows = [{"username": c.name, "value": value(c), "picture": c.picture, "viewer": False, **({"text": text(c)} if text else {})}
                for c in ranked[:q.limit]]
        return _data(q, rows=rows, unit=unit, total=sum(value(c) for c in ranked) if whole else 0)

    return read


def _last(q: Query) -> CardData:
    found = sorted(_categories(q), key=lambda c: -c.last)[:q.limit]
    return _data(q, rows=[{"username": c.name, "value": 0, "text": _day(c.last), "picture": c.picture, "viewer": False,
                           "detail": f"{c.streams} stream{'s' if c.streams != 1 else ''}, {duration(c.seconds)}"} for c in found], unit="last streamed")


def _category_numbers(q: Query) -> CardData:
    found, streams = _categories(q), _streams(q)
    if not found:
        return _data(q)
    most, longest = found[0], max(found, key=lambda c: c.longest)
    per_stream = sum(c.streams for c in found) / max(1, len(streams))
    return _data(q, facts=[
        ("Different categories", f"{len(found):,}", ""), ("Categories per stream", f"{per_stream:.1f}", ""),
        ("Most streamed", most.name, duration(most.seconds)), ("Longest in one go", longest.name, duration(longest.longest)),
        ("Streamed only once", f"{sum(c.streams == 1 for c in found):,}", "")])


def _fill_viewers(q: Query, found: List[Category]) -> None:
    history.add_viewers(q.manager, found, q.platforms)


def _fill_follows(q: Query, found: List[Category]) -> None:
    history.add_follows(q.manager, found, q.without)


_CHAT = services.CHAT
_PLAYED = ("twitch", "kick")
_LISTS = ("list", "bars", "table")


def _stream_card(key: str, title: str, icon: str, query: Callable[[Query], CardData], views: Tuple[str, ...], width: int = 3, **more: Any) -> CardSpec:
    return CardSpec(key, title, icon, "streams", query, views, width, needs=more.pop("needs", _CHAT), platforms=more.pop("platforms", _CHAT), **more)


def _category_card(key: str, title: str, icon: str, query: Callable[[Query], CardData], views: Tuple[str, ...], width: int = 2, **more: Any) -> CardSpec:
    return CardSpec(key, title, icon, "categories", query, views, width, needs=_PLAYED, platforms=_PLAYED, **more)


STREAM_CARDS: List[CardSpec] = [
    _stream_card("stream_numbers", "Your streams in numbers", "pin", _numbers, ("facts",)),
    _stream_card("stream_records", "Records", "emoji_events", _records, ("list", "table")),
    _stream_card("stream_hours", "Hours live", "schedule", _hours, OVER_TIME),
    _stream_card("stream_viewers", "Viewers per stream", "visibility", _viewers, ("line", "columns", "table")),
    _stream_card("followers", "Followers", "favorite", _growth("followers", "followers"), ("line", "table"),
                 needs=("twitch", "youtube"), platforms=("twitch", "youtube")),
    _stream_card("sub_totals", "Subscribers", "star", _growth("subs", "subscribers"), ("line", "table"), needs=_PLAYED, platforms=_PLAYED),
    _stream_card("stream_weekdays", "Best day to stream", "event", _weekdays, ("columns", "table"), choices=(_MEASURE,)),
    _stream_card("stream_starts", "Best time to start", "alarm", _start_hours, ("columns", "table"), choices=(_MEASURE,)),
]
CATEGORY_CARDS: List[CardSpec] = [
    _category_card("category_time", "Time in each category", "timelapse",
                   _ranked(lambda c: round(c.seconds / 3600, 1), "hours", lambda c: duration(c.seconds)), RANKED, rows=10),
    _category_card("category_streams", "Streams in each category", "live_tv", _ranked(lambda c: c.streams, "streams", whole=False), _LISTS, rows=10),
    _category_card("category_numbers", "Categories in numbers", "pin", _category_numbers, ("facts",)),
    _category_card("category_viewers", "Average viewers per category", "visibility",
                   _ranked(lambda c: round(c.average) if c.average else None, "average viewers", fill=_fill_viewers, whole=False), _LISTS, rows=10),
    _category_card("category_follows", "New follows per category", "favorite",
                   _ranked(lambda c: c.follows, "follows", fill=_fill_follows), RANKED, rows=10),
    _category_card("category_last", "Last streamed", "history", _last, ("list", "table"), rows=10),
]
