# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""The list of cards on the Statistics page and what each one shows.

A new card only needs an entry in :data:`CARDS`. Nothing here draws anything.
"""

from __future__ import annotations

from typing import Callable, Dict, Iterable, List, Optional, Tuple

from . import statistics_services as services
from .statistics_card_types import RANKED, CardData, CardSpec, Choice, Query
from .statistics_cards_clips import CLIP_CARDS
from .statistics_cards_community import COMMUNITY_CARDS, SUPPORT_CARDS
from .statistics_cards_emotes import EMOTE_CARDS
from .statistics_cards_lifetime import LIFETIME_CARDS
from .statistics_cards_streams import CATEGORY_CARDS, STREAM_CARDS
from .statistics_insights import EVENT_TYPES, METRICS, Metric

# ----- today's cards ----------------------------------------------------------------------------

# What "Most active viewer" counts unless the Spotlight filter narrows it.
MOST_ACTIVE_TYPES: Tuple[str, ...] = tuple(k for k in EVENT_TYPES if k != "giveaway_draw_complete")

# Spotlight picks: (key, kicker, icon, event types or None for "Most active", aggregation, unit)
SPOTLIGHT_PICKS: Tuple[Tuple[str, str, str, Optional[Tuple[str, ...]], str, str], ...] = (
    ("active", "Most active viewer", "bolt", None, "count", "events"),
    ("chat", "Top chatter", "chat", ("chat_message",), "count", "messages"),
    ("bits", "Biggest supporter (bits)", "diamond", ("bit",), "sum", "bits"),
    ("gifts", "Top gifter", "redeem", ("giftsub",), "sum", "subs gifted"),
    ("streak", "Longest watch streak", "local_fire_department", ("watch_streak",), "max", "streams"),
)
HEATMAP_SCOPES = {"chat": ("Chat messages", ("chat_message",), "messages"), "all": ("All events", None, "events")}


def _spotlight(q: Query) -> CardData:
    """(kicker, icon, top row, unit) for each Spotlight pick the filters leave shown."""
    hidden = set(q.extra.get("spotlight_hidden") or ())
    active = q.extra.get("spotlight_active_types") or MOST_ACTIVE_TYPES
    return CardData(special=tuple(
        (kicker, icon, q.leaders(types or active, agg, 1), unit)
        for key, kicker, icon, types, agg, unit in SPOTLIGHT_PICKS if key not in hidden))


def _trend(q: Query) -> CardData:
    return CardData(special={"series": q.series(), "prev_series": q.previous_series()})


def _tiles(q: Query) -> CardData:
    summary = q.summary()
    return CardData(special={"summary": summary, "prev": q.previous_summary(), "series": q.series(),
                             # Nothing here: say which dates do have something.
                             "log": None if summary["total_events"] else q.manager.get_event_log_summary()})


def _heatmap(q: Query) -> CardData:
    types = HEATMAP_SCOPES[q.option("scope")][1]
    return CardData(special=q.insights.heatmap(q.rng, types))


def _leaderboard(types: Tuple[str, ...], agg: str, unit: str) -> Callable[[Query], CardData]:
    def read(q: Query) -> CardData:
        data = CardData(rows=q.leaders(types, agg), unit=unit, empty="Nobody yet in this range.")
        if data.rows and q.item.view == "donut":
            counted = q.summary()["types"]
            data.total = sum((counted.get(t) or {}).get("total" if agg == "sum" else "count") or 0 for t in types)
        return data

    return read


def _board(key: str, title: str, icon: str, types: Tuple[str, ...], agg: str, unit: str, needs: Tuple[str, ...] = (),
           platforms: Tuple[str, ...] = ()) -> CardSpec:
    return CardSpec(key, title, icon, "leaders", _leaderboard(types, agg, unit),
                    tuple(v for v in RANKED if v != "donut" or agg != "max"), rows=10, needs=needs, platforms=platforms)


_CHAT = services.CHAT
_TWITCH = ("twitch",)

METRIC_NEEDS: Dict[str, Tuple[str, ...]] = {
    "chat": _CHAT, "bits": _TWITCH, "subs": _CHAT, "gifts": _CHAT, "upgrades": _TWITCH, "points": ("twitch", "kick"), "follows": ("twitch", "kick"),
    "raids": ("twitch", "kick"), "donations": services.TIPS, "kicks": ("kick",), "commands": _CHAT,
}

CARDS: List[CardSpec] = [
    CardSpec("tiles", "Headline numbers", "pin", "overview", _tiles, (), 6, special="tiles", bare=True, platforms=_CHAT),
    CardSpec("trend", "Activity over time", "bar_chart", "overview", _trend, ("columns", "line"), 4, special="trend",
             platforms=_CHAT, choices=(
                 Choice("metric", "Shows", tuple((m.key, m.label) for m in METRICS), draw_only=True, needs=METRIC_NEEDS),
                 Choice("compare", "Previous period average", (("on", "Show"), ("off", "Hide")), draw_only=True))),
    CardSpec("spotlight", "Spotlight", "star", "overview", _spotlight, (), 2, "Click a name to see that viewer's activity",
             special="spotlight", platforms=_CHAT),
    CardSpec("mix", "What happened", "stacked_bar_chart", "overview", lambda q: CardData(special=q.summary()), (), 3,
             special="mix", platforms=_CHAT),
    CardSpec("heatmap", "When your community is active", "calendar_view_week", "overview", _heatmap, (), 3,
             special="heatmap", platforms=_CHAT,
             choices=(Choice("scope", "Count", tuple((k, v[0]) for k, v in HEATMAP_SCOPES.items()), inline=True),)),

    *STREAM_CARDS,
    CardSpec("stream_reports", "Your streams", "live_tv", "streams", lambda _q: CardData(special=True), (), 6,
             special="stream_reports", bare=True, ranged=False),

    *CATEGORY_CARDS,
    *COMMUNITY_CARDS,

    _board("top_chatters", "Top chatters", "chat", ("chat_message",), "count", "messages", _CHAT, _CHAT),
    _board("top_cheerers", "Top cheerers", "diamond", ("bit",), "sum", "bits", _TWITCH),
    _board("top_gifters", "Top gifters", "redeem", ("giftsub",), "sum", "gifted", _CHAT, _CHAT),
    _board("channel_points", "Channel points", "toll", ("point_redeem",), "sum", "points", ("twitch", "kick"), ("twitch", "kick")),
    _board("subscribers", "Subscribers", "star", ("sub", "resub"), "count", "subs", _CHAT, _CHAT),
    _board("watch_streaks", "Longest watch streaks", "local_fire_department", ("watch_streak",), "max", "streams", _TWITCH),
    _board("raiders", "Raiders", "groups_2", ("raid",), "count", "raids", ("twitch", "kick"), ("twitch", "kick")),
    _board("giveaway_entries", "Giveaway entries", "confirmation_number", ("giveaway_entry",), "count", "entries"),
    _board("prediction_winners", "Prediction winners", "insights", ("prediction_win",), "sum", "points won", _TWITCH),
    _board("command_users", "Bot command users", "terminal", ("chatbot_command",), "count", "uses", _CHAT, _CHAT),

    *SUPPORT_CARDS,

    *EMOTE_CARDS,
    *CLIP_CARDS,
    *LIFETIME_CARDS,
]


def by_key() -> Dict[str, CardSpec]:
    return {spec.key: spec for spec in CARDS}


def usable(spec: CardSpec, have: Iterable[str]) -> bool:
    return not spec.needs or bool(set(spec.needs) & set(have))


def metrics_for(have: Iterable[str]) -> List[Metric]:
    """The headline numbers that make sense with these services. All of them when nothing is connected."""
    have = set(have)
    return [m for m in METRICS if not have or m.key not in METRIC_NEEDS or have & set(METRIC_NEEDS[m.key])]
