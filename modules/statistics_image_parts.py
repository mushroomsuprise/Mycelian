# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""What the user can put in the highlights image: headline tiles, one chart and any number of lists.

Lists and charts come from the cards of the Statistics tab, so a new card can be picked here
without extra work. ``statistics_export`` draws what :func:`read` returns.
"""

from __future__ import annotations

import logging
import re
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from typing import Any, Callable, Dict, FrozenSet, Iterable, List, Mapping, Optional, Sequence, Tuple

from . import statistics_highlights
from .statistics_card_types import SECTIONS, CardData, CardSpec, Query
from .statistics_cards import CARDS, by_key, metrics_for, usable
from .statistics_insights import METRICS_BY_KEY, DateRange, Insights
from .statistics_layout import default_item

logger = logging.getLogger(__name__)

ROWS = 5
ACTIVITY = "activity"   # the chart with everything that happened
NONE = "none"           # saved when the user turned everything off; an empty list means "not chosen yet"

DEFAULT_TILES = ("viewers", "chat", "bits", "subs", "gifts")
DEFAULT_LISTS = ("top_chatters", "top_cheerers", "top_gifters", "channel_points", "emote_top", "category_time")
# Keys of the leaderboards in settings from before every list could be picked.
OLD_LISTS = {"chatters": "top_chatters", "cheerers": "top_cheerers", "gifters": "top_gifters", "points": "channel_points",
             "emotes": "emote_top", "categories": "category_time"}

# Names that fit above a narrow list.
SHORT = {
    "category_time": "Time per category", "category_streams": "Streams per category", "category_viewers": "Viewers per category",
    "category_follows": "Follows per category", "attendance_runs": "Most streams in a row", "lapsed": "Regulars gone quiet",
    "new_returning": "New and returning", "busy_minutes": "Busiest minutes", "most_replied": "Most replied to",
    "most_mentioned": "Most mentioned", "watch_streaks": "Watch streaks", "emote_top": "Top emotes", "emote_people": "Top emote users",
    "emote_services": "Favorite per service", "emote_variety": "Widest emote taste", "emote_unused": "Unused emotes",
    "clip_best": "Best clip per viewer", "clip_makers": "Who clips the most", "clip_views": "Most clip views",
}


@dataclass(frozen=True)
class Part:
    key: str
    label: str
    group: str = ""


@dataclass(frozen=True)
class Tile:
    """A headline number that comes from a card."""

    label: str
    card: str
    read: Callable[[CardData], Tuple[Any, str]]  # (value, change)


def _fact(name: str) -> Callable[[CardData], Tuple[Any, str]]:
    def read(data: CardData) -> Tuple[Any, str]:
        text = next((value for label, value, _more in data.facts if label == name), "")
        hours = re.match(r"([\d,]+) h ", text)
        return (f"{hours.group(1)} h" if hours else text), ""

    return read


def _latest(data: CardData) -> Tuple[Any, str]:
    return (data.values[-1] if data.values else ""), (f"{data.change:+,}" if data.change else "")


def _new(data: CardData) -> Tuple[Any, str]:
    return next((row["value"] for row in data.rows if row["username"] == "New"), ""), ""


TILES: Dict[str, Tile] = {
    "streams": Tile("Streams", "stream_numbers", _fact("Streams")),
    "time_live": Tile("Time live", "stream_numbers", _fact("Time live")),
    "average_viewers": Tile("Average viewers", "stream_numbers", _fact("Average viewers")),
    "peak_viewers": Tile("Most viewers", "stream_numbers", _fact("Most viewers")),
    "hours_watched": Tile("Hours watched", "stream_numbers", _fact("Hours watched")),
    "followers": Tile("Followers", "followers", _latest),
    "subscribers": Tile("Subscribers", "sub_totals", _latest),
    "new_viewers": Tile("New viewers", "new_returning", _new),
    "categories": Tile("Categories", "category_numbers", _fact("Different categories")),
    "emotes_used": Tile("Emotes used", "emote_numbers", _fact("Emotes used")),
    "clips": Tile("New clips", "clip_numbers", _fact("Clips")),
    "clip_views": Tile("Views of new clips", "clip_numbers", _fact("Views")),
    "hype_level": Tile("Best hype train level", "hype_record", _fact("Highest level")),
}


# ----- what can be picked ---------------------------------------------------------------------------


def _title(spec: CardSpec) -> str:
    return SHORT.get(spec.key, spec.title)


def _offered(spec: CardSpec, have: Iterable[str]) -> bool:
    have = set(have)
    return spec.section != "lifetime" and not spec.special and (not have or usable(spec, have))


def tiles(have: Iterable[str]) -> List[Part]:
    specs, have = by_key(), set(have)
    return ([Part(m.key, m.label) for m in metrics_for(have)]
            + [Part(key, tile.label) for key, tile in TILES.items() if _offered(specs[tile.card], have)])


def lists(have: Iterable[str]) -> List[Part]:
    names = {key: label for key, label, _icon in SECTIONS}
    return [Part(s.key, _title(s), names[s.section]) for s in CARDS if {"list", "bars"} & set(s.views) and _offered(s, have)]


def charts(have: Iterable[str]) -> List[Part]:
    have = set(have)
    return ([Part(ACTIVITY, "All activity")] + [Part(m.key, m.label) for m in metrics_for(have)]
            + [Part(s.key, s.title) for s in CARDS if {"columns", "line"} & set(s.views) and _offered(s, have)])


def chosen_lists(filters: Mapping[str, Sequence[str]], have: Iterable[str]) -> List[str]:
    """The picked lists, in the order they were picked."""
    hidden = {OLD_LISTS.get(k, k) for k in filters.get("export_hidden_boards") or ()}
    return _chosen(filters.get("export_lists"), DEFAULT_LISTS, hidden, lists(have))


def chosen_tiles(filters: Mapping[str, Sequence[str]], have: Iterable[str]) -> List[str]:
    return _chosen(filters.get("export_tiles"), DEFAULT_TILES, set(filters.get("export_hidden_kpis") or ()), tiles(have))


def chosen_chart(filters: Mapping[str, Sequence[str]], have: Iterable[str]) -> str:
    picked = (list(filters.get("export_chart") or ()) or [ACTIVITY])[0]
    return picked if picked in {p.key for p in charts(have)} else ACTIVITY


def _chosen(saved: Optional[Sequence[str]], default: Sequence[str], hidden: Iterable[str], offered: Sequence[Part]) -> List[str]:
    known, hidden = {p.key for p in offered}, set(hidden)
    return [k for k in (saved or [k for k in default if k not in hidden]) if k in known]


def toggled(saved: Optional[Sequence[str]], shown: Sequence[str], key: str) -> List[str]:
    """What to save after a click on *key*. Picks of services that aren't connected right now stay."""
    away = [k for k in saved or () if k != NONE and k not in shown and k != key]
    picked = [k for k in shown if k != key] if key in shown else [*shown, key]
    return [*picked, *away] or [NONE]


def _shorter(row: Dict[str, Any]) -> Dict[str, Any]:
    """Whole hours from ten hours on: lists in the image are narrow."""
    time = re.fullmatch(r"([\d,]+) h (\d+) min", str(row.get("text") or ""))
    if time is None or len(time.group(1)) < 2:
        return row
    return {**row, "short": f"{int(time.group(1).replace(',', '')) + (int(time.group(2)) >= 30):,} h"}


# ----- reading the numbers ----------------------------------------------------------------------------


class Reader:
    def __init__(self, manager: Any, rng: DateRange, have: Iterable[str], hidden: Sequence[str] = (), comparing: bool = False) -> None:
        self.manager, self.rng = manager, rng
        self.have: FrozenSet[str] = frozenset(have)
        self.hidden, self.comparing = tuple(hidden), comparing
        self._memo: Dict[Any, Any] = {}
        self._cards: Dict[str, Optional[CardData]] = {}

    def query(self, key: str) -> Query:
        spec = by_key()[key]
        # As a plain list: a donut would also add up the whole.
        item = replace(default_item(spec), view="list", rows=ROWS)
        return Query(self.manager, spec, item, self.rng, self.comparing, self.have, self.hidden, {}, self._memo)

    def card(self, key: str) -> Optional[CardData]:
        if key not in self._cards:
            try:
                self._cards[key] = by_key()[key].query(self.query(key))
            except Exception:
                logger.error("%s could not be read for the highlights image", key, exc_info=True)
                self._cards[key] = None
        return self._cards[key]

    def tile(self, key: str, deltas: Mapping[str, Optional[float]]) -> Optional[Tuple[str, Any, Optional[float], str]]:
        """(name, value, change in percent, change as text), None when there is nothing to show."""
        metric = METRICS_BY_KEY.get(key)
        if metric is not None:
            return metric.label, Insights.metric_value(self.query("tiles").summary(), metric), deltas.get(key), ""
        data = self.card(TILES[key].card)
        value, change = TILES[key].read(data) if data is not None else ("", "")
        return None if value == "" else (TILES[key].label, value, None, change)

    def list(self, key: str) -> Tuple[str, List[Dict[str, Any]]]:
        data = self.card(key)
        return _title(by_key()[key]), [_shorter(row) for row in data.rows[:ROWS]] if data is not None else []

    def chart(self, key: str) -> Optional[Dict[str, Any]]:
        """None for the chart with everything that happened."""
        if key == ACTIVITY:
            return None
        metric = METRICS_BY_KEY.get(key)
        if metric is not None:
            series = self.query("tiles").series()
            return {"title": metric.label, "sub": f"per {series['bucket']}", "labels": series["labels"],
                    "values": Insights.metric_series(series, metric)}
        data, title = self.card(key), by_key()[key].title
        if data is None:
            return {"title": title, "sub": "", "labels": [], "values": []}
        return {"title": title, "sub": data.sub or data.unit, "labels": data.labels, "values": data.values, "line": not data.from_zero}


def read(reader: Reader, tile_keys: Sequence[str], list_keys: Sequence[str], chart_key: str,
         deltas: Mapping[str, Optional[float]]) -> Dict[str, Any]:
    """``extra`` for the image: "tiles", "lists", "chart", and under "empty" the names of what has nothing to show."""
    empty: List[str] = []
    found_tiles, found_lists = [], []
    names = {p.key: p.label for p in tiles(())}
    for key in tile_keys:
        tile = reader.tile(key, deltas)
        if tile is None:
            empty.append(names[key])
        else:
            found_tiles.append(tile)
    for key in list_keys:
        title, rows = reader.list(key)
        if rows:
            found_lists.append((title, rows, "value"))
        else:
            empty.append(title)
    return {"tiles": found_tiles, "lists": _with_pictures(found_lists), "chart": reader.chart(chart_key), "empty": empty}


def _with_pictures(found: List[Tuple[str, List[Dict[str, Any]], str]]) -> List[Tuple[str, List[Dict[str, Any]], str]]:
    urls = list(dict.fromkeys(str(r["picture"]) for _t, rows, _k in found for r in rows if r.get("picture")))
    if not urls:
        return found
    with ThreadPoolExecutor(max_workers=6, thread_name_prefix="StatisticsPictures") as pool:
        pictures = dict(zip(urls, pool.map(statistics_highlights.picture, urls)))
    return [(title, [{**r, "image": pictures.get(str(r.get("picture") or ""))} for r in rows], key) for title, rows, key in found]
