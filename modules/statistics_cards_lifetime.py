# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""The Lifetime cards: all-time totals that don't follow the date range."""

from __future__ import annotations

from typing import Any, Callable, Dict, List, Sequence, Tuple

from . import statistics_services as services
from .statistics_card_types import CardData, CardSpec, Query

_TWITCH = ("twitch",)
# (label, group in get_all_statistics(), key, services it needs)
Fact = Tuple[str, str, str, Tuple[str, ...]]


def whole(value: Any) -> str:
    return f"{int(value or 0):,}"


def _group(q: Query, name: str) -> Dict[str, Any]:
    return q.once("lifetime", q.manager.get_all_statistics).get(name) or {}


def _facts(q: Query, facts: Sequence[Fact]) -> List[Tuple[str, str, str]]:
    return [(label, whole(_group(q, group).get(key)), "") for label, group, key, needs in facts
            if not needs or q.have & set(needs)]


def _top(counts: Dict[str, Any], limit: int, viewers: bool = False) -> List[Dict[str, Any]]:
    rows = [{"username": str(name), "value": value, "viewer": viewers} for name, value in counts.items() if value]
    return sorted(rows, key=lambda r: r["value"], reverse=True)[:limit]


ALERTS: Tuple[Fact, ...] = (
    ("Bits cheered", "alerts", "total_bits", _TWITCH), ("Bit alerts", "alerts", "bit_alerts_played", _TWITCH),
    ("New subs", "alerts", "new_subs_played", ()), ("Resubs", "alerts", "resubs_played", ()),
    ("Subs gifted", "alerts", "total_gift_subs", ()), ("Gift sub alerts", "alerts", "gift_subs_played", ()),
    ("Follows", "alerts", "follow_alerts_played", ()), ("Raids", "alerts", "raids", ()),
    ("Channel points spent", "alerts", "total_channel_points_redeemed", _TWITCH),
    ("Point redeems", "alerts", "point_alerts_redeemed", _TWITCH),
    ("Watch streak alerts", "alerts", "watch_streak_alerts_played", _TWITCH),
    ("Longest watch streak", "alerts", "highest_watch_streak_seen", _TWITCH),
    ("Chat messages", "chat", "twitch_messages_received", ()),
)
GAMES: Tuple[Fact, ...] = (
    ("Trophies earned", "game_tracker", "trophies", ("psn",)),
    ("Platinum trophies", "game_tracker", "trophies_platinum", ("psn",)),
    ("Gold", "game_tracker", "trophies_gold", ("psn",)), ("Silver", "game_tracker", "trophies_silver", ("psn",)),
    ("Bronze", "game_tracker", "trophies_bronze", ("psn",)),
    ("Achievements", "game_tracker", "steam_achievements", ("steam",)),
    ("Lists completed (PSN)", "game_tracker", "platinums", ("psn",)),
    ("Perfect games", "game_tracker", "perfect_games", ("steam", "retro")),
    ("New games started", "game_tracker", "games_started", ()),
    ("Progress milestones", "game_tracker", "milestones", ()),
)


def _plain(facts: Sequence[Fact]) -> Callable[[Query], CardData]:
    return lambda q: CardData(facts=_facts(q, facts))


def _hype(q: Query) -> CardData:
    levels: Dict[int, int] = {}
    for level, count in (_group(q, "hype_trains").get("level_completions") or {}).items():
        try:
            levels[int(level)] = int(count or 0)
        except (TypeError, ValueError):
            pass
    keys = range(1, max([5, *levels]) + 1)
    return CardData(labels=[f"Level {k}" for k in keys], values=[levels.get(k, 0) for k in keys], unit="completed",
                    dated=False, empty="No hype trains completed yet.")


def _chatbot(q: Query) -> CardData:
    return CardData(
        facts=_facts(q, (("Commands", "chatbot", "commands_created", ()), ("Command uses", "chatbot", "commands_triggered", ()),
                         ("Bot events", "chatbot", "events_created", ()), ("Event runs", "chatbot", "events_triggered", ()))),
        rows=_top({c["command_name"]: c["usage_count"] for c in q.manager.get_top_commands(limit=q.limit)}, q.limit),
        rows_title="Most used commands", unit="uses")


def _connectors(q: Query) -> CardData:
    return CardData(
        facts=_facts(q, (("Connectors", "connectors", "connectors_created", ()),
                         ("Distinct ran", "connectors", "connectors_triggered", ()),
                         ("Total runs", "connectors", "total_triggers", ()))),
        rows=_top({c["connector_name"]: c["trigger_count"] for c in q.manager.get_top_connectors(limit=q.limit)}, q.limit),
        rows_title="Most active connectors", unit="runs")


def _quotes(q: Query) -> CardData:
    usage = _group(q, "quotes").get("individual_quote_usage") or {}
    return CardData(
        facts=_facts(q, (("Quotes saved", "quotes", "quotes_created", ()), ("Times redeemed", "quotes", "total_quotes_redeemed", ()))),
        rows=_top({f"Quote #{k}": v for k, v in usage.items()}, q.limit), rows_title="Most requested", unit="requests")


def _giveaways(q: Query) -> CardData:
    group = _group(q, "giveaways")
    hidden = {name.lower() for name in q.hidden}
    wins = {k: v for k, v in (group.get("user_wins") or {}).items() if str(k).lower() not in hidden}
    average = float(group.get("average_entries_per_giveaway") or 0)
    return CardData(
        facts=[*_facts(q, (("Draws", "giveaways", "giveaways_completed", ()), ("Entries", "giveaways", "total_entry_events", ()))),
               ("Entries per draw", f"{average:.1f}", "")],
        rows=_top(wins, q.limit, viewers=True), rows_title="Luckiest viewers", unit="wins")


def _polls(q: Query) -> CardData:
    group = _group(q, "polls")

    def named(key: str) -> str:
        best = group.get(key) or {}
        return f"{best['name']} ({whole(best.get('count'))})" if best.get("name") else "—"

    return CardData(facts=[
        *_facts(q, (("Polls run", "polls", "polls_completed", ()), ("Votes cast", "polls", "total_votes", ()))),
        ("Votes per poll", f"{float(group.get('average_votes_per_poll') or 0):.1f}", ""),
        ("Most voted option", named("most_votes"), ""), ("Most winning option", named("most_wins"), "")])


def _predictions(q: Query) -> CardData:
    group = _group(q, "predictions")
    pot = group.get("biggest_pot") or {}
    return CardData(
        facts=[*_facts(q, (("Paid out", "predictions", "predictions_completed", ()),
                           ("Refunded", "predictions", "predictions_canceled", ()),
                           ("Points bet", "predictions", "total_points", ()))),
               ("Predictors per prediction", f"{float(group.get('average_predictors') or 0):.1f}", ""),
               ("Biggest pot", f"{whole(pot.get('points'))} · {pot.get('title') or 'untitled'}" if pot.get("points") else "—", "")],
        rows=q.all_time_leaders(("prediction_win",), "sum"), rows_title="Biggest winners", unit="points won")


def _overlays(q: Query) -> CardData:
    return CardData(empty="None of your overlays has reported a counter yet.", facts=[
        (stat.replace("_", " ").capitalize(), f"{value:,}" if isinstance(value, (int, float)) else str(value), name)
        for name, saved in _group(q, "templates").items() for stat, value in ((saved or {}).get("custom_stats") or {}).items()])


def _card(key: str, title: str, icon: str, query: Callable[[Query], CardData], sub: str = "", width: int = 3, rows: int = 0,
          views: Tuple[str, ...] = ("facts",), needs: Tuple[str, ...] = ()) -> CardSpec:
    return CardSpec(key, title, icon, "lifetime", query, views, width, sub, rows=rows, needs=needs, ranged=False)


LIFETIME_CARDS: Tuple[CardSpec, ...] = (
    _card("life_alerts", "Alerts", "notifications_active", _plain(ALERTS), "Alerts played and what they brought in", 6),
    _card("life_hype", "Hype trains", "train", _hype, "Completions by level reached", views=("columns", "table"), needs=_TWITCH),
    _card("life_chatbot", "Chatbot", "smart_toy", _chatbot, "Commands and timed or event messages", rows=5),
    _card("life_connectors", "Connectors", "cable", _connectors, "Automations you've built and how often they ran", rows=5),
    _card("life_quotes", "Quotes", "format_quote", _quotes, rows=5),
    _card("life_giveaways", "Giveaways", "emoji_events", _giveaways, rows=5),
    _card("life_polls", "Polls", "ballot", _polls),
    _card("life_predictions", "Predictions", "insights", _predictions, "Twitch predictions run from Mycelian or the dashboard",
          rows=5, needs=_TWITCH),
    _card("life_games", "Games Tracker", "military_tech", _plain(GAMES),
          "PlayStation, Steam and RetroAchievements progress since each account's first import", needs=services.GAMES),
    _card("life_overlays", "Overlay statistics", "dashboard_customize", _overlays, "Counters reported by your overlays", 6),
)
