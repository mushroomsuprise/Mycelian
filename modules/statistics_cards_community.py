# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""The Community cards of the Statistics page, and the Leaderboards cards about support."""

from __future__ import annotations

from collections import Counter
from datetime import datetime
from typing import Any, Callable, Dict, List, Tuple

from . import channel_history as history, chat_words, community_stats as community, statistics_services as services, statistics_store as store
from .donation_currency import format_money
from .statistics_card_types import OVER_TIME, RANKED, CardData, CardSpec, Query
from .statistics_insights import bucket_for, bucket_keys, bucket_label, bucket_of

NO_STREAMS = "No finished streams in this range yet."
NOBODY = "Nobody yet in this range."
_LISTS = ("list", "bars", "table")


def _day(ts: float) -> str:
    return f"{datetime.fromtimestamp(ts):%b %d, %Y}"


# ----- who comes back ---------------------------------------------------------------------------------


def _streams(q: Query) -> List[history.Stream]:
    return q.once(("streams", q.platforms), lambda: history.streams(q.manager, q.rng, q.platforms))


def _people(q: Query) -> List[community.Attendee]:
    return q.once(("attendance", q.platforms, q.hidden),
                  lambda: community.attendance(q.manager, _streams(q), q.platforms, q.hidden))


def _loyal(q: Query, rows: List[Dict[str, Any]], empty: str = NOBODY) -> CardData:
    first = q.once("first stream", lambda: history.first_stream(q.manager))
    return CardData(rows=rows, unit="streams", note=q.known_since(first, "Streams are"), empty=empty if _streams(q) else NO_STREAMS)


def _regulars(q: Query) -> CardData:
    total = len(_streams(q))
    people = sorted(_people(q), key=lambda p: (-len(p.at), -p.last, p.name.casefold()))[:q.limit]
    return _loyal(q, [{"username": p.name, "value": len(p.at), "text": f"{len(p.at)} of {total}", "detail": f"Last seen {_day(p.last)}"} for p in people])


def _runs(q: Query) -> CardData:
    total = len(_streams(q))
    runs = sorted(((p, *p.longest_run()) for p in _people(q)), key=lambda r: (-r[1], -r[2], r[0].name.casefold()))[:q.limit]
    return _loyal(q, [{"username": p.name, "value": run, "detail": "Still going" if last == total - 1 else ""} for p, run, last in runs])


def _lapsed(q: Query) -> CardData:
    found = community.lapsed(_people(q), len(_streams(q)))[:q.limit]
    return _loyal(q, [{"username": p.name, "value": len(p.at), "detail": f"Last seen {_day(p.last)}"} for p in found],
                  f"None of your regulars missed the last {community.LAPSED_AFTER} streams.")


# ----- who is new --------------------------------------------------------------------------------------


def _active(q: Query) -> List[Tuple[str, float, bool]]:
    return q.once(("active", q.hidden), lambda: community.active(q.manager, q.rng, q.without, q.hidden))


def _new_or_not(q: Query) -> CardData:
    people = _active(q)
    new = sum(p[2] for p in people)
    rows = [{"username": name, "value": n, "viewer": False} for name, n in (("Returning", len(people) - new), ("New", new)) if n]
    return CardData(rows=rows, unit="viewers", total=len(people), empty=NOBODY)


def _newest(q: Query) -> CardData:
    new = sorted((p for p in _active(q) if p[2]), key=lambda p: -p[1])
    more = len(new) - q.limit
    return CardData(rows=[{"username": name, "value": 0, "text": _day(since)} for name, since, _new in new[:q.limit]], unit="first seen",
                    note=f"And {more:,} more." if more > 0 else "", empty="Nobody new in this range.")


def _new_over_time(q: Query) -> CardData:
    bucket = bucket_for(q.rng)
    counts: Counter = Counter()
    for _name, since, new in _active(q):
        if new:
            counts[bucket_of(since, bucket)] += 1
    keys = bucket_keys(q.rng, bucket)
    return CardData(labels=[bucket_label(k, bucket) for k in keys], values=[counts.get(k, 0) for k in keys], unit="new viewers",
                    empty="Nobody new in this range.")


# ----- chat ----------------------------------------------------------------------------------------------


def _minutes(q: Query) -> CardData:
    rows = [{"username": f"{datetime.fromtimestamp(ts):%b %d, %Y at %H:%M}", "value": n, "viewer": False}
            for ts, n in community.busiest_minutes(q.manager, q.rng, q.limit, q.without)]
    return CardData(rows=rows, unit="messages", empty="No chat messages in this range.")


def _words(q: Query) -> CardData:
    rows = [{"username": word, "value": n, "viewer": False} for word, n in chat_words.top_words(q.manager, q.rng, q.limit, q.without)]
    on = chat_words.counting_words()
    return CardData(rows=rows, unit="times", note=q.counted_since("words", "Words are") if on else "Counting words is switched off.",
                    empty="No words counted in this range yet.")


def _ties(kind: str, unit: str) -> Callable[[Query], CardData]:
    def read(q: Query) -> CardData:
        return CardData(rows=chat_words.top_ties(q.manager, q.rng, kind, q.limit, q.without, q.hidden), unit=unit,
                        note=q.counted_since("words", "These are"), empty=NOBODY)

    return read


# ----- support --------------------------------------------------------------------------------------------


def _amounts_note(q: Query) -> str:
    return q.counted_since("amounts", "Amounts are")


def _money(types: Tuple[str, ...], one: str, empty: str) -> Callable[[Query], CardData]:
    """Totals per currency, for events whose amount is money."""
    def read(q: Query) -> CardData:
        rows = [{"username": currency.upper(), "value": round(total, 2), "text": format_money(total, currency), "viewer": False,
                 "detail": f"{n:,} {one}{'s' if n != 1 else ''}"}
                for currency, n, total in community.by_label(q.manager, q.rng, types, "unit", q.without)]
        return CardData(rows=rows, unit="received", note=_amounts_note(q), empty=empty)

    return read


_tips = _money(("donation",), "tip", "No tips in this range.")
_charity = _money(("charity",), "donation", "No charity donations in this range.")


def _tippers(q: Query) -> CardData:
    people = community.tippers(q.manager, q.rng, q.without, q.hidden)
    # Different currencies can't be compared: the one most people used ranks, the others are named.
    used = Counter(currency for _name, money in people for currency in money)
    order = [c for c, _n in used.most_common()]
    people.sort(key=lambda p: [-p[1].get(c, 0) for c in order])
    rows = [{"username": name, "value": round(money.get(order[0], 0), 2),
             "text": " + ".join(format_money(money[c], c) for c in order if c in money)} for name, money in people[:q.limit]]
    sub = f"Ranked by {order[0]}, the currency most people used" if len(order) > 1 else ""
    return CardData(rows=rows, unit="tipped", note=_amounts_note(q), empty=NOBODY, **({"sub": sub} if sub else {}))


def _top(types: Tuple[str, ...], agg: str, unit: str, note: bool = False) -> Callable[[Query], CardData]:
    def read(q: Query) -> CardData:
        return CardData(rows=q.leaders(types, agg), unit=unit, note=_amounts_note(q) if note else "", empty=NOBODY)

    return read


_TIERS = {"1": "Tier 1", "2": "Tier 2", "3": "Tier 3", "PRIME": "Prime"}


def _tiers(q: Query) -> CardData:
    counts: Counter = Counter()
    for tier, n, _total in community.by_label(q.manager, q.rng, ("sub", "resub"), "unit", q.without):
        counts[_TIERS.get(tier.upper(), tier)] += n
    rows = [{"username": tier, "value": n, "viewer": False} for tier, n in counts.most_common()]
    return CardData(rows=rows, unit="subs", total=sum(counts.values()), note=_amounts_note(q), empty="No subs in this range yet.")


_UPGRADES = {"prime": "From Prime", "gift": "From a gifted sub"}


def _upgrades(q: Query) -> CardData:
    rows = [{"username": _UPGRADES.get(how, how), "value": n, "viewer": False}
            for how, n, _total in community.by_label(q.manager, q.rng, ("sub_upgrade",), "unit", q.without)]
    return CardData(rows=rows, unit="upgrades", total=sum(r["value"] for r in rows), empty="No sub upgrades in this range.")


def _rewards(q: Query) -> CardData:
    found = community.by_label(q.manager, q.rng, ("point_redeem",), "alert_name", q.without)
    rows = [{"username": name, "value": n, "viewer": False, "detail": f"{total:,.0f} points"} for name, n, total in found[:q.limit]]
    return CardData(rows=rows, unit="redeems", total=sum(n for _name, n, _t in found), empty="No rewards were redeemed in this range.")


def _hype(q: Query) -> CardData:
    best = store.state(q.manager, history.HYPE_STATE)
    if not best.get("level"):
        return CardData(empty="No hype train record yet.")
    return CardData(facts=[("Highest level", f"{int(best['level'])}", _day(best["when"]) if best.get("when") else ""),
                           ("Points in that train", f"{int(best.get('total') or 0):,}", "")])


_CHAT = services.CHAT
_TWITCH = ("twitch",)


def _card(key: str, title: str, icon: str, query: Callable[[Query], CardData], views: Tuple[str, ...], width: int = 2, **more: Any) -> CardSpec:
    return CardSpec(key, title, icon, "community", query, views, width, needs=_CHAT, platforms=_CHAT, **more)


def _support(key: str, title: str, icon: str, query: Callable[[Query], CardData], views: Tuple[str, ...], needs: Tuple[str, ...], **more: Any) -> CardSpec:
    return CardSpec(key, title, icon, "leaders", query, views, 2, needs=needs, **more)


COMMUNITY_CARDS: List[CardSpec] = [
    _card("regulars", "Your regulars", "diversity_3", _regulars, _LISTS, rows=10, sub="Viewers who were at the most streams"),
    _card("attendance_runs", "Most streams in a row", "local_fire_department", _runs, _LISTS, rows=10, sub="Without missing one"),
    _card("lapsed", "Regulars you haven't seen lately", "waving_hand", _lapsed, _LISTS, rows=10,
          sub=f"Not at your last {community.LAPSED_AFTER} streams"),
    _card("new_returning", "New and returning viewers", "group_add", _new_or_not, ("donut", "bars", "table")),
    _card("new_over_time", "New viewers over time", "trending_up", _new_over_time, OVER_TIME, 4),
    _card("newest", "Newest viewers", "fiber_new", _newest, ("list", "table"), rows=10, sub="First time in your chat"),
    _card("busy_minutes", "Busiest minutes in chat", "speed", _minutes, _LISTS, rows=5),
    _card("top_words", "Top words", "format_quote", _words, _LISTS, rows=10, sub="Without commands, links, names and very common words"),
    _card("most_replied", "Who gets the most replies", "reply", _ties("reply", "replies"), _LISTS, rows=10),
    _card("most_mentioned", "Who gets mentioned most", "alternate_email", _ties("mention", "mentions"), _LISTS, rows=10),
]
SUPPORT_CARDS: List[CardSpec] = [
    _support("top_tippers", "Top tippers", "volunteer_activism", _tippers, ("list", "table"), services.TIPS, rows=10),
    _support("tips_currency", "Tips by currency", "payments", _tips, ("list", "table"), services.TIPS),
    _support("top_kicks", "Most Kicks given", "bolt", _top(("kicks",), "sum", "Kicks"), _LISTS, ("kick",), rows=10),
    _support("biggest_raids", "Biggest raids", "groups", _top(("raid",), "max", "viewers", note=True), _LISTS, ("twitch", "kick"), rows=10,
             platforms=("twitch", "kick")),
    _support("gifts_received", "Gift subs received", "card_giftcard", _top(("giftsub_received",), "count", "subs", note=True), _LISTS,
             ("twitch", "kick"), rows=10, platforms=("twitch", "kick")),
    _support("sub_months", "Longest subscribers", "workspace_premium", _top(("resub",), "max", "months", note=True), _LISTS, _CHAT, rows=10,
             platforms=_CHAT),
    _support("sub_tiers", "Subs by tier", "stars", _tiers, ("donut", "bars", "table"), _TWITCH),
    _support("sub_upgrades", "Sub upgrades", "upgrade", _upgrades, ("donut", "bars", "table"), _TWITCH,
             sub="Prime and gifted subs that became paid ones"),
    _support("charity", "Charity donations", "favorite_border", _charity, ("list", "table"), _TWITCH),
    _support("top_jewels", "Most Jewels given", "redeem", _top(("jewels",), "sum", "Jewels"), _LISTS, ("youtube",), rows=10),
    _support("rewards", "Favorite rewards", "toll", _rewards, RANKED, ("twitch", "kick"), rows=10, platforms=("twitch", "kick")),
    _support("hype_record", "Hype train record", "train", _hype, ("facts",), _TWITCH, ranged=False),
]
