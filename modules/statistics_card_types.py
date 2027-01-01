# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""What a card on the Statistics page is, and what its function gets to read its numbers.

The cards themselves are listed in ``statistics_cards.py``; how the user arranged them is in
``statistics_layout.py``; ``uiwindows/tabs/statistics_board.py`` draws them.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Callable, Dict, FrozenSet, Iterable, List, Mapping, Optional, Sequence, Tuple

from . import statistics_services as services, statistics_store
from .statistics_insights import DateRange, Insights, preset_range

# Sections that hold cards. Viewer lookup and Export highlights are pages of their own.
SECTIONS: Tuple[Tuple[str, str, str], ...] = (
    ("overview", "Overview", "insights"),
    ("streams", "Streams", "live_tv"),
    ("categories", "Categories", "category"),
    ("community", "Community", "groups"),
    ("leaders", "Leaderboards", "leaderboard"),
    ("emotes", "Emotes", "mood"),
    ("clips", "Clips", "movie"),
    ("lifetime", "Lifetime", "all_inclusive"),
)

WIDTHS: Dict[int, str] = {2: "Small", 3: "Half", 4: "Wide", 6: "Full"}  # of 6 columns
VIEWS: Dict[str, Tuple[str, str]] = {
    "list": ("List", "format_list_numbered"), "bars": ("Bars", "align_horizontal_left"),
    "columns": ("Columns", "bar_chart"), "line": ("Line", "show_chart"),
    "donut": ("Donut", "donut_large"), "table": ("Table", "table_rows"), "facts": ("Numbers", "pin"),
}
RANKED = ("list", "bars", "donut", "table")
OVER_TIME = ("columns", "line", "table")
ROWS = (3, 5, 10, 15, 25, 50)
RANGES: Dict[str, str] = {"": "Same as the page", "today": "Today", "7d": "7 days", "30d": "30 days",
                          "90d": "90 days", "all": "All time"}


@dataclass
class CardData:
    """What a card shows. Which fields are filled decides which views can draw it."""

    # {"username", "value"} and optional "detail", "text" (the value as text), "picture", "url";
    # "viewer": False for things that aren't people.
    rows: List[Dict[str, Any]] = field(default_factory=list)
    unit: str = ""
    total: float = 0.0  # what the rows are part of, for a donut
    labels: List[str] = field(default_factory=list)     # over time, or per named step
    dated: bool = True   # the labels are dates
    from_zero: bool = True  # False: a line may start at its lowest value (totals that barely move)
    values: List[float] = field(default_factory=list)
    previous: Optional[List[float]] = None
    facts: List[Tuple[str, str, str]] = field(default_factory=list)  # (label, value, more)
    change: float = 0.0  # how much a total grew in the range
    rows_title: str = ""  # above the rows when a card shows numbers and a list
    sub: str = ""       # replaces the card's subtitle
    note: str = ""      # e.g. since when something is counted
    empty: str = ""     # replaces "Nothing here in this range yet."
    special: Any = None  # for cards with their own drawing

    @property
    def has_content(self) -> bool:
        return bool(self.rows or self.facts or any(self.values) or self.special is not None)


@dataclass(frozen=True)
class Choice:
    """An extra setting of a card: (value, label) pairs, the first is the default."""

    key: str
    label: str
    options: Tuple[Tuple[str, str], ...]
    inline: bool = False  # as buttons on the card itself instead of in its menu
    draw_only: bool = False  # changes how the card draws the same numbers
    # Option -> services it's for. Left out while none of them is connected.
    needs: Mapping[str, Tuple[str, ...]] = field(default_factory=dict, hash=False)

    def offered(self, have: Iterable[str]) -> List[Tuple[str, str]]:
        have = set(have)
        return [o for o in self.options if not have or o[0] not in self.needs or have & set(self.needs[o[0]])]


@dataclass(frozen=True)
class CardSpec:
    key: str
    title: str
    icon: str
    section: str
    query: Callable[["Query"], CardData]
    views: Tuple[str, ...] = RANKED
    width: int = 2
    sub: str = ""
    rows: int = 0                       # how many entries a list shows; 0: not a list
    needs: Tuple[str, ...] = ()         # shown when one of these is connected; (): always
    platforms: Tuple[str, ...] = ()     # services the user can choose between
    choices: Tuple[Choice, ...] = ()
    special: str = ""                   # drawn by the page itself under this name
    bare: bool = False                  # brings its own cards, so it gets no frame
    ranged: bool = True                 # follows a date range
    optional: bool = False              # only shown after the user adds it


@dataclass(frozen=True)
class Item:
    """One card as the user arranged it."""

    card: str
    width: int = 2
    view: str = ""
    rows: int = 0
    range: str = ""
    platforms: Tuple[str, ...] = ()
    options: Tuple[Tuple[str, str], ...] = ()
    off: bool = False


# ----- reading the numbers ----------------------------------------------------------------------


class Query:
    """What a card's function gets: the date range, the filters and the database.

    Results that several cards share are read once per *memo*.
    """

    def __init__(self, manager: Any, spec: CardSpec, item: Item, page_range: DateRange, comparing: bool,
                 have: Iterable[str], hidden: Sequence[str] = (), extra: Optional[Dict[str, Any]] = None,
                 memo: Optional[Dict[Any, Any]] = None) -> None:
        self.manager = manager
        self.spec = spec
        self.item = item
        self.have: FrozenSet[str] = frozenset(have)
        self.hidden = tuple(hidden)
        self.extra = extra or {}
        self._memo: Dict[Any, Any] = {} if memo is None else memo
        chosen = [p for p in item.platforms if p in self.have]
        self.platforms = tuple(chosen or [p for p in (spec.platforms or services.CHAT) if p in self.have])
        self.without = services.left_out(self.have, chosen)
        self.insights = Insights(manager, self.without)
        self.rng, self.comparing = page_range, comparing
        if item.range:
            first = self.insights.first_event_ts() if item.range == "all" else None
            self.rng, self.comparing = preset_range(item.range, first_event_ts=first), item.range != "all"

    @property
    def limit(self) -> int:
        return self.item.rows or self.spec.rows or 10

    def option(self, key: str) -> str:
        chosen = dict(self.item.options).get(key)
        for choice in self.spec.choices:
            if choice.key == key:
                offered = choice.offered(self.have)
                return chosen if chosen in dict(offered) else offered[0][0]
        return ""

    def once(self, key: Any, read: Callable[[], Any]) -> Any:
        full = (key, self.rng.start_ts, self.rng.end_ts, self.without)
        if full not in self._memo:
            self._memo[full] = read()
        return self._memo[full]

    def counted_since(self, topic: str, what: str) -> str:
        """A note for a card when the range goes back further than Mycelian counts *topic*."""
        return self.known_since(self.once(("since", topic), lambda: statistics_store.since(self.manager, topic)), what)

    def known_since(self, since: Optional[float], what: str) -> str:
        first = self.once("first", self.insights.first_event_ts)
        if not since or first is None or since - max(first, self.rng.start_ts) < 86400:
            return ""
        return f"{what} counted since {datetime.fromtimestamp(since):%b %d, %Y}."

    # Shared readings

    def summary(self) -> Dict[str, Any]:
        return self.once("summary", lambda: self.insights.summary(self.rng))

    def previous_summary(self) -> Optional[Dict[str, Any]]:
        return self.once("previous", lambda: self.insights.summary(self.rng.previous())) if self.comparing else None

    def series(self) -> Dict[str, Any]:
        return self.once("series", lambda: self.insights.timeseries(self.rng))

    def previous_series(self) -> Optional[Dict[str, Any]]:
        if not self.comparing:
            return None
        bucket = self.series()["bucket"]
        return self.once("previous_series", lambda: self.insights.timeseries(self.rng.previous(), bucket=bucket))

    def leaders(self, types: Sequence[str], agg: str, limit: Optional[int] = None) -> List[Dict[str, Any]]:
        return self.insights.leaders(self.rng, types, agg, limit or self.limit, exclude=self.hidden)

    def all_time_leaders(self, types: Sequence[str], agg: str) -> List[Dict[str, Any]]:
        first = self.once("first", self.insights.first_event_ts)
        if first is None:
            return []
        return self.insights.leaders(preset_range("all", first_event_ts=first), types, agg, self.limit, exclude=self.hidden)
