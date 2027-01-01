# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""The Emotes cards of the Statistics page."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Tuple

from . import emote_stats, statistics_services as services
from .emote_stats import SERVICE_NAMES, SERVICE_NEEDS, Emote, EmoteReader
from .statistics_card_types import OVER_TIME, RANKED, CardData, CardSpec, Choice, Query

_FROM = Choice("service", "Emotes from", (("all", "All, without emoji"), *SERVICE_NAMES.items()), needs=SERVICE_NEEDS)
_COUNT = Choice("count", "Count", (("uses", "Every use"), ("messages", "Once per message")))
NOBODY = "No emotes in this range yet."


def _reader(q: Query, service: str = "") -> EmoteReader:
    chosen = service or q.option("service")
    return EmoteReader(q.manager, q.rng, q.without, service="" if chosen == "all" else chosen,
                       once_per_message=q.option("count") == "messages")


def _unit(q: Query) -> str:
    return "messages" if q.option("count") == "messages" else "uses"


def _note(q: Query) -> str:
    return q.counted_since("emotes", "Emotes are")


def _row(emote: Emote, uses: int, detail: str = "") -> Dict[str, Any]:
    return {"username": emote.name, "value": uses, "picture": emote.picture, "viewer": False, "detail": detail}


def _top(q: Query) -> CardData:
    reader = _reader(q)
    data = CardData(rows=[_row(e, n, SERVICE_NAMES.get(e.service, "")) for e, n in reader.top(q.limit)], unit=_unit(q),
                    note=_note(q), empty=NOBODY)
    if data.rows and q.item.view == "donut":
        data.total = reader.totals()[0]
    return data


def _available(q: Query) -> List[str]:
    return [s for s, needs in SERVICE_NEEDS.items() if q.have & set(needs)]


def _per_service(q: Query) -> CardData:
    rows = []
    for service in _available(q):
        if service == "emoji" and q.option("emoji") != "on":
            continue
        for emote, uses in _reader(q, service).top(1):
            rows.append(_row(emote, uses, SERVICE_NAMES[service]))
    return CardData(rows=sorted(rows, key=lambda r: -r["value"]), unit=_unit(q), note=_note(q), empty=NOBODY)


def _people(different: bool) -> Any:
    def read(q: Query) -> CardData:
        reader = _reader(q)
        data = CardData(rows=reader.people(q.limit, q.hidden, different), unit="different emotes" if different else _unit(q),
                        note=_note(q), empty=NOBODY)
        if data.rows and q.item.view == "donut":
            data.total = reader.totals()[0]
        return data

    return read


def _by_service(q: Query) -> CardData:
    rows = [{"username": SERVICE_NAMES.get(s, s), "value": n, "viewer": False} for s, n in _reader(q, "all").by_service()]
    if q.option("emoji") == "on":
        emoji = _reader(q, "emoji").totals()[0]
        if emoji:
            rows.append({"username": SERVICE_NAMES["emoji"], "value": emoji, "viewer": False})
    rows.sort(key=lambda r: -r["value"])
    return CardData(rows=rows, unit=_unit(q), total=sum(r["value"] for r in rows), note=_note(q), empty=NOBODY)


def _over_time(q: Query) -> CardData:
    labels, values = _reader(q).over_time()
    return CardData(labels=labels, values=values, unit=_unit(q), note=_note(q), empty=NOBODY)


def _numbers(q: Query) -> CardData:
    uses, different, people = _reader(q, "all").totals()
    if not uses:
        return CardData(note=_note(q), empty=NOBODY)
    emoji = _reader(q, "emoji").totals()[0]
    facts: List[Tuple[str, str, str]] = [
        ("Emotes used", f"{uses:,}", ""), ("Different emotes", f"{different:,}", ""), ("Viewers who used one", f"{people:,}", ""),
        ("Per viewer", f"{uses / max(1, people):,.1f}", ""), ("Emoji used", f"{emoji:,}", "")]
    return CardData(facts=facts, note=_note(q))


def _unused(q: Query) -> CardData:
    found = emote_stats.unused(q.manager, q.rng)
    rows = []
    for emote, last in found[:q.limit]:
        text = f"Last on {datetime.fromtimestamp(last):%b %d, %Y}" if last else "Not seen yet"
        rows.append({**_row(emote, 0, SERVICE_NAMES.get(emote.service, "")), "text": text})
    known = bool(emote_stats.get_catalog().channel_emotes())
    more = len(found) - len(rows)
    return CardData(rows=rows, unit="last used", note=" ".join(t for t in (f"And {more:,} more." if more > 0 else "", _note(q)) if t),
                    empty="Every one of your emotes was used." if known else "Your channel's emotes aren't known yet. "
                          "They are read a few minutes after Twitch connects.")


_EMOJI = Choice("emoji", "Emoji", (("off", "Leave out"), ("on", "Count too")))
_CHAT = services.CHAT


def _card(key: str, title: str, icon: str, query: Any, views: Tuple[str, ...], width: int = 2, **more: Any) -> CardSpec:
    return CardSpec(key, title, icon, "emotes", query, views, width, needs=more.pop("needs", _CHAT),
                    platforms=more.pop("platforms", _CHAT), **more)


EMOTE_CARDS: List[CardSpec] = [
    _card("emote_top", "Most used emotes", "mood", _top, RANKED, rows=10, choices=(_FROM, _COUNT)),
    _card("emote_people", "Who uses the most emotes", "emoji_people", _people(False), RANKED, rows=10, choices=(_FROM, _COUNT)),
    _card("emote_services", "Favorite of each service", "hotel_class", _per_service, ("list", "bars", "table"), choices=(_EMOJI, _COUNT)),
    _card("emote_time", "Emotes over time", "show_chart", _over_time, OVER_TIME, 4, choices=(_FROM, _COUNT)),
    _card("emote_share", "Emotes by service", "donut_large", _by_service, ("donut", "bars", "list", "table"), choices=(_EMOJI, _COUNT)),
    _card("emote_numbers", "Emotes in numbers", "pin", _numbers, ("facts",)),
    _card("emote_variety", "Widest emote taste", "palette", _people(True), ("list", "bars", "table"), rows=10, choices=(_FROM,),
          sub="Viewers by how many different emotes they used"),
    _card("emote_unused", "Your emotes nobody used", "sentiment_dissatisfied", _unused, ("list", "table"), rows=10,
          needs=("twitch",), platforms=(), sub="Emotes of your channel on Twitch, 7TV, BetterTTV and FrankerFaceZ"),
]
