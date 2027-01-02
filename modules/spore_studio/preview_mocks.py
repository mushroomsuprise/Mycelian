#!/usr/bin/env python3
# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""
One-shot mock payload factory for Spore Studio's preview iframe.

The Spore Studio preview dialog renders a row of "Emit mock <event>"
buttons sourced from :mod:`event_registry`. Clicking a button POSTs to
``/api/spore-studio/preview/emit`` and the server calls
:func:`build_mock_payload` here to produce a single
``(socket_event, payload)`` tuple to push out over Socket.IO to the
iframe's sid.

The payloads deliberately reuse the demo-data pools defined inside
:mod:`web_engine` (``_DEMO_USERNAMES``, ``_DEMO_CHAT_MESSAGES``,
``_DEMO_ALERT_PRESETS``, etc.) so that the manual buttons render
identical-shape events to what the (now removed) auto-demo loop used
to emit. Imports are lazy so this module stays import-cycle-safe.
"""

from __future__ import annotations

import json
import logging
import random
import time
from typing import Any, Dict, List, Optional, Tuple

from ..hub_safe_lock import HubSafeLock

logger = logging.getLogger(__name__)

_preview_queue_seq = 0
_preview_queue_seq_lock = HubSafeLock()


def _assign_preview_alert_queue_seq() -> int:
    """Preview-only sequence; never touches live EXPECTED_ALERT_COMPLETE_SEQ."""
    global _preview_queue_seq
    with _preview_queue_seq_lock:
        _preview_queue_seq -= 1
        return _preview_queue_seq

# Canonical alert types for per-type preview toolbar buttons.
_PREVIEW_ALERT_TYPES: Tuple[Tuple[str, str], ...] = (
    ("follow", "Follow"),
    ("sub", "Sub"),
    ("resub", "Resub"),
    ("giftsub", "Gift sub"),
    ("bit", "Bits"),
    ("raid", "Raid"),
    ("donation", "Donation"),
    ("point", "Points"),
    ("streak", "Streak"),
    ("hype_train", "Hype train"),
)

_ALERT_SOCKET_EVENTS = frozenset({"next_alert", "instant_alert"})
_ACTIVITY_FEED_SOCKET_EVENTS = frozenset({"activity_feed_alert"})


_FALLBACK_POOLS: Dict[str, Any] = {
    "usernames": ("PreviewUser",),
    "chat": ("Hello chat o/", "GG!", "Pog moment!"),
    "colors": ("#1E90FF", "#FF4500", "#9ACD32"),
    "alerts": (
        {"alert_type": "follow"},
        {"alert_type": "sub", "tier": "1000"},
        {"alert_type": "raid", "raider_count": 12},
    ),
    "titles": ("Just Chatting",),
}


def _demo_pools() -> Dict[str, Any]:
    """
    Lazily pull the demo-data tables out of :mod:`web_engine`. Falls
    back to ``_FALLBACK_POOLS`` if the import fails (e.g. running
    inside a stripped-down test environment without ``eventlet``).
    """
    try:
        from .. import web_engine as _we
    except Exception as e:  # pragma: no cover - prod always has the deps
        logger.debug("web_engine import skipped for mock pools: %s", e)
        return _FALLBACK_POOLS
    return {
        "usernames": getattr(_we, "_DEMO_USERNAMES", _FALLBACK_POOLS["usernames"]),
        "chat": getattr(_we, "_DEMO_CHAT_MESSAGES", _FALLBACK_POOLS["chat"]),
        "colors": getattr(_we, "_DEMO_CHAT_COLORS", _FALLBACK_POOLS["colors"]),
        "alerts": getattr(_we, "_DEMO_ALERT_PRESETS", _FALLBACK_POOLS["alerts"]),
        "titles": getattr(_we, "_DEMO_GAME_TITLES", _FALLBACK_POOLS["titles"]),
    }


def _alert_payload(pools: Dict[str, Any]) -> Dict[str, Any]:
    preset = dict(random.choice(pools["alerts"]))
    preset["username"] = random.choice(pools["usernames"])
    preset.setdefault("duration", 5)
    preset["timestamp"] = time.time()
    return preset


def _hype_train_payload(pools: Dict[str, Any]) -> Dict[str, Any]:
    """A running hype train part-way through a level, two minutes left."""
    from datetime import datetime, timedelta, timezone

    goal = random.choice((1500, 2000, 3000))
    return {
        "active": True,
        "event_type": random.choice(("start", "progress", "progress")),
        "level": random.randint(1, 4),
        "progress": random.randint(goal // 5, goal - 100),
        "goal": goal,
        "conductor_name": random.choice(pools["usernames"]),
        "expires_at": (datetime.now(timezone.utc) + timedelta(minutes=2)).isoformat(),
        "timestamp": time.time(),
    }


# Global Twitch emotes (name, id) for mock chat messages.
_MOCK_EMOTES = [("Kappa", "25"), ("LUL", "425618"), ("PogChamp", "305954156"), ("HeyGuys", "30259"),
                ("<3", "555555584"), ("SeemsGood", "64138")]


def _is_plain_message(message: str) -> bool:
    return not str(message or "").startswith("/")


# Emotes that aren't Twitch's: (platform, service, name, id).
_MOCK_OTHER_EMOTES = [
    ("kick", "kick", "KEKW", "37226"), ("twitch", "7tv", "peepoHappy", "01GCW60HF80003A7ECGBKF859Y"),
    ("youtube", "7tv", "PartyParrot", "01FKXHN0JR0008TM5NY9QEGD84"), ("twitch", "bttv", "SourPls", "566ca38765dbbdab32ec0560"),
    ("twitch", "ffz", "LilZ", "28136"),
]


def _mixed_chat_payload(pools: Dict[str, Any]) -> Dict[str, Any]:
    """A chat message from any platform, now and then with badges or an emote that isn't Twitch's."""
    from ..emote_catalog import picture

    payload = _chat_payload(pools)
    payload["platform"] = "twitch"
    if random.random() < 0.4:
        payload["badges"] = random.choice(("moderator/1", "vip/1", "subscriber/0", "broadcaster/1,subscriber/0"))
    if not payload["fragments"] and _is_plain_message(payload["message"]):
        platform, service, name, emote_id = random.choice(_MOCK_OTHER_EMOTES)
        text = f"{payload['message']} "
        payload.update(platform=platform, message=text + name, emote_parts=[
            {"text": text}, {"text": name, "url": picture(service, emote_id), "service": service}])
        payload.pop("reply", None)
    return payload


def _chat_payload(pools: Dict[str, Any]) -> Dict[str, Any]:
    uname = random.choice(pools["usernames"])
    parent = random.choice(pools["usernames"])
    if random.random() < 0.2:
        message = "/me waves to chat"
    elif random.random() < 0.15:
        message = "/notacommand hello"
    else:
        message = random.choice(pools["chat"])
    payload: Dict[str, Any] = {
        "username": uname,
        "message": message,
        "color": random.choice(pools["colors"]),
        "badges": None,
        "emotes": "",
        "fragments": None,
        "message_type": "text",
        "userid": str(random.randint(10_000_000, 99_999_999)),
        "type": "chat",
        "id": f"mock-{int(time.time() * 1000)}",
        "twmsgid": f"mock-{int(time.time() * 1000)}",
        "timestamp": time.time(),
    }
    # Most mock messages carry a few Twitch emotes, so emote widgets have something to show.
    if _is_plain_message(message) and random.random() < 0.6:
        picks = random.sample(_MOCK_EMOTES, k=random.randint(1, 3))
        fragments: List[Dict[str, Any]] = [{"type": "text", "text": message + " "}]
        for name, emote_id in picks:
            fragments.append({"type": "emote", "text": name, "emote_id": emote_id, "emote_name": name})
            fragments.append({"type": "text", "text": " "})
        payload["message"] = message + " " + " ".join(name for name, _id in picks)
        payload["fragments"] = fragments
    if random.random() < 0.25:
        payload["reply"] = {
            "parent_message_id": f"mock-parent-{int(time.time())}",
            "parent_message_body": f"@{parent} " + random.choice(pools["chat"]),
            "parent_user_name": parent,
            "parent_user_login": parent.lower(),
            "thread_message_id": f"mock-thread-{int(time.time())}",
        }
    return payload


def _chat_reply_payload(pools: Dict[str, Any]) -> Dict[str, Any]:
    """Twitch-style reply: parent context in header, @mention stripped from body."""
    uname = random.choice(pools["usernames"])
    parent_login = "utbsb"
    parent_display = "utbsb"
    msg_id = f"mock-{int(time.time() * 1000)}"
    return {
        "username": uname,
        "message": f"@{parent_login} oh yeah",
        "color": random.choice(pools["colors"]),
        "badges": None,
        "emotes": "",
        "fragments": None,
        "message_type": "text",
        "userid": str(random.randint(10_000_000, 99_999_999)),
        "type": "chat",
        "id": msg_id,
        "twmsgid": msg_id,
        "timestamp": time.time(),
        "reply": {
            "parent_message_id": f"mock-parent-{int(time.time())}",
            "parent_message_body": "ready for hades II solid?",
            "parent_user_name": parent_display,
            "parent_user_login": parent_login,
            "thread_message_id": f"mock-thread-{int(time.time())}",
        },
    }


def _connector_chat_payload(pools: Dict[str, Any]) -> Dict[str, Any]:
    msg = random.choice(pools["chat"])
    uname = random.choice(pools["usernames"])
    return {
        "username": uname,
        "message_text": msg,
        "message": msg,
        "text": msg,
        "is_moderator": random.random() < 0.2,
    }


def _random_tier() -> int:
    return random.choice((1, 2, 3))


def _typed_alert_fields(alert_type: str) -> Dict[str, Any]:
    """Type-specific fields for a mock alert payload (no username/timestamp)."""
    at = (alert_type or "follow").strip().lower()
    if at == "follow":
        return {}
    if at == "sub":
        return {"tier": _random_tier()}
    if at == "resub":
        return {
            "tier": _random_tier(),
            "cumulative_months": random.randint(2, 48),
            "message": random.choice(
                ("Thanks for sticking around!", "Month streak!", "Still here!")
            ),
        }
    if at == "giftsub":
        return {"tier": _random_tier(), "gift_qty": random.randint(1, 10)}
    if at == "bit":
        return {
            "amt_cheered": random.randint(1, 10_000),
            "message": random.choice(
                ("Cheer preview!", "PogChamp", "Take my bits!")
            ),
        }
    if at == "raid":
        return {"raider_count": random.randint(2, 200)}
    if at == "donation":
        return {
            "amount": round(random.uniform(1.0, 100.0), 2),
            "currency": random.choice(("USD", "EUR", "GBP")),
            "message": "Thanks for the support!",
        }
    if at == "point":
        return {
            "alert_name": random.choice(
                ("Hydrate", "Sound alert", "Highlight message")
            ),
            "message": "Channel point redemption preview",
        }
    if at == "streak":
        return {
            "streak_count": random.randint(2, 12),
            "channel_points_awarded": random.randint(0, 500),
        }
    if at == "hype_train":
        return {
            "level": random.randint(1, 5),
            "total": random.randint(10, 500),
        }
    return {}


def _sample_pictures(kind: str) -> Dict[str, str]:
    """The pictures an alert of this kind can bring (``alert_images``), as one that is always there."""
    names = {"donation": (), "hype_train": ("badge",), "bit": ("avatar", "cheermote", "cheermote_moving"),
             "point": ("avatar", "reward")}.get(kind, ("avatar", "badge") if "sub" in kind else ("avatar",))
    return {name: _SAMPLE_IMAGE for name in names}


def _as_real_alert(alert_system: str, facts: Dict[str, Any]) -> Dict[str, Any]:
    """A sample alert with the field names the real one has, so a rule that works in the preview
    works live.

    *facts* is the kind (``alert_type``) and its numbers and words under the names rules use.
    The services' own names come from the event simulator and the alert object; the names rules
    use are added the way the app adds them (``alert_payloads``).
    """
    from ..alert_payloads import with_common_names
    from ..alertutils import AlertObj
    from ..event_simulator import instant_payload

    facts = dict(facts)
    kind = str(facts.pop("alert_type", "") or "follow")
    name = facts.pop("username", "")
    if str(facts.get("tier") or "").endswith("000"):
        facts["tier"] = int(facts["tier"]) // 1000
    alert_id = f"mock-{time.time_ns()}"
    amount = next((facts[k] for k in ("amount", "amt_cheered", "gift_qty", "raider_count", "streak_count",
                                      "cumulative_months") if k in facts), 0)
    real = instant_payload({"kind": kind, "amount": amount, "message": facts.get("message", "")}, name, alert_id)
    real.pop("simulated", None)
    if kind == "donation":
        currency = facts.get("currency") or real["currency"]
        real.update(platform="streamlabs", source="streamlabs", currency=currency, original_currency=currency,
                    donation_text=f"{amount:,.2f} {currency}")
    elif kind == "point":
        real.update(type="points", twitch_reward_id="mock-reward", point_cost=500)
    elif kind == "hype_train":
        real.pop("username", None)
        real.update(type="hype_train_progress", progress=facts.get("total", 0), goal=facts.get("total", 0) + 500)
    common = {k: v for k, v in facts.items() if k not in ("amount", "duration")}
    pictures = {"images": _sample_pictures(kind)} if _sample_pictures(kind) else {}
    if str(alert_system or "queue").strip().lower() != "queue":
        return with_common_names({**real, **common, **pictures, "event_id": alert_id})
    alert = AlertObj(alert_type="hype_train_level" if kind == "hype_train" else kind,
                     duration=facts.get("duration", 5))
    for key, value in {**real, **common}.items():
        if hasattr(alert, key):
            setattr(alert, key, value)
    alert.resub_month = facts.get("cumulative_months", 0)
    alert.hype_train_level, alert.hype_train_total = facts.get("level", 0), facts.get("total", 0)
    return with_common_names({**vars(alert), **pictures, "event_id": alert_id})


def build_typed_alert_payload(
    alert_system: str,
    alert_type: str,
    pools: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    Build a single alert mock with a fixed ``alert_type`` and realistic fields.
    """
    pools = pools if pools is not None else _demo_pools()
    at = (alert_type or "follow").strip().lower()
    payload = _as_real_alert(alert_system, {
        "alert_type": at, "username": random.choice(pools["usernames"]), **_typed_alert_fields(at)})
    if str(alert_system or "queue").strip().lower() == "queue":
        payload["queue_seq"] = _assign_preview_alert_queue_seq()
    return payload


# "Custom…" in the preview and the rule window: what each kind of alert can be given. The number's
# name, what it starts with and which field of the alert it is.
_CUSTOM_FIELDS: Dict[str, Tuple[Tuple[str, ...], str, float, str]] = {
    "follow": (("name",), "", 0, ""),
    "sub": (("name", "tier", "message"), "", 0, ""),
    "resub": (("name", "tier", "months", "message"), "", 0, ""),
    "giftsub": (("name", "amount", "tier"), "Gifted subs", 5, "gift_qty"),
    "bit": (("name", "amount", "message"), "Bits", 100, "amt_cheered"),
    "raid": (("name", "amount"), "Raiders", 25, "raider_count"),
    "donation": (("name", "amount", "message"), "Amount", 5, "amount"),
    "point": (("name", "reward", "amount", "message"), "Cost in points", 500, "point_cost"),
    "streak": (("name", "amount", "message"), "Streams in a row", 5, "streak_count"),
    "hype_train": (("amount",), "Level", 3, "level"),
}
# As long as a Twitch name can be, in the widest letter: shows whether names fit.
LONGEST_NAME = "WWWWWWWWWWWWWWWWWWWWWWWWW"


def custom_alert_kinds() -> List[Dict[str, Any]]:
    """The editor's form for a test alert with your own details."""
    return [{"id": kind, "label": label, "fields": list(_CUSTOM_FIELDS[kind][0]),
             "amount_label": _CUSTOM_FIELDS[kind][1], "amount": _CUSTOM_FIELDS[kind][2]}
            for kind, label in _PREVIEW_ALERT_TYPES]


def _custom_number(value: Any, default: float, lowest: float = 0, whole: bool = True) -> Any:
    try:
        number = float(str(value).replace(",", "."))
    except (TypeError, ValueError):
        number = default
    if number != number:  # NaN
        number = default
    number = min(1_000_000_000, max(lowest, number))
    return int(number) if whole or number == int(number) else round(number, 2)


def build_custom_alert_payload(alert_system: str, values: Any) -> Dict[str, Any]:
    """A test alert with the user's own ``name``, ``amount``, ``tier`` (1, 2, 3 or "prime"),
    ``months``, ``message`` and ``reward``, in the shape of a real one."""
    values = values if isinstance(values, dict) else {}
    kind = str(values.get("kind") or "follow").strip().lower()
    kind = kind if kind in _CUSTOM_FIELDS else "follow"
    fields, _label, default, key = _CUSTOM_FIELDS[kind]
    facts: Dict[str, Any] = {"alert_type": kind, "message": ""}
    facts["username"] = str(values.get("name") or "").strip()[:100] or random.choice(_demo_pools()["usernames"])
    if "amount" in fields:
        facts[key] = _custom_number(values.get("amount"), default, whole=kind != "donation")
    if kind == "donation":
        facts["currency"] = str(values.get("currency") or "USD").strip().upper()[:3]
    if "tier" in fields:
        tier = str(values.get("tier") or "1").strip().lower()
        facts["tier"] = int(tier) if tier in ("1", "2", "3") else 1
        if kind == "sub":
            facts["is_prime"] = tier == "prime"
    if "months" in fields:
        facts["cumulative_months"] = _custom_number(values.get("months"), 12, 1)
    if "message" in fields:
        facts["message"] = str(values.get("message") or "")[:500]
    if "reward" in fields:
        facts["alert_name"] = str(values.get("reward") or "").strip()[:100] or "Hydrate"
    if kind == "hype_train":
        facts["total"] = facts["level"] * 1000
    payload = _as_real_alert(alert_system, facts)
    if kind == "point":
        payload["point_cost"] = facts["point_cost"]
    if str(alert_system or "queue").strip().lower() == "queue":
        payload["queue_seq"] = _assign_preview_alert_queue_seq()
    return payload


def _next_alert_queue_payload(pools: Dict[str, Any]) -> Dict[str, Any]:
    preset: Dict[str, Any] = {}
    for _ in range(10):
        preset = _alert_payload(pools)
        if preset.get("alert_type") != "follow":
            break
    preset = _as_real_alert("queue", preset)
    preset["queue_seq"] = _assign_preview_alert_queue_seq()
    return preset


def _activity_feed_alert_payload(pools: Dict[str, Any]) -> Any:
    from ..uiwindows.activity_feed import iter_activity_feed_preview_payloads

    payloads = list(iter_activity_feed_preview_payloads())
    return random.choice(payloads) if payloads else {"message": "Preview activity"}


def _giveaway_keywords() -> Tuple[str, ...]:
    return ("!join", "!enter", "!giveaway", "!raffle")


def _giveaway_start_payload(pools: Dict[str, Any]) -> Dict[str, Any]:
    return {"keyword": random.choice(_giveaway_keywords())}


def _giveaway_entry_payload(pools: Dict[str, Any]) -> Dict[str, Any]:
    name = random.choice(pools["usernames"])
    others = [n for n in pools["usernames"] if n != name][:6]
    return {
        "username": name,
        "pool_size": len(others) + 1,
        "pool_entries": [name] + others,
    }


def _giveaway_sync_payload(pools: Dict[str, Any]) -> Dict[str, Any]:
    names = list(pools["usernames"])[:8]
    return {
        "keyword": random.choice(_giveaway_keywords()),
        "accepting": True,
        "pool_size": len(names),
        "pool_entries": names,
    }


def _poll_payload(ended: bool) -> Dict[str, Any]:
    """A sample poll (no template name, so every Poll widget in the preview paints it)."""
    now = time.time()
    rows = [("Hollow Knight", "#hollowknight"), ("Celeste", "#celeste"), ("Hades II", "#hadesii"), ("Balatro", "#balatro")]
    votes = sorted((random.randint(0, 50) for _ in rows), reverse=True)
    total = sum(votes)
    options = [
        {"id": f"mock{i}", "name": name, "keyword": kw, "votes": v,
         "percent": round(v * 100 / total, 1) if total else 0, "winner": ended and i == 0 and v > 0}
        for i, ((name, kw), v) in enumerate(zip(rows, votes))
    ]
    return {
        "status": "ended" if ended else "open",
        "permanent": False,
        "duration_seconds": 120,
        "ends_at": None if ended else now + 75,
        "ended_at": now if ended else None,
        "server_now": now,
        "remaining_seconds": None if ended else 75,
        "options": options,
        "total_votes": total,
        "winners": [o for o in options if o["winner"]],
    }


def _prediction_payload(ended: bool) -> Dict[str, Any]:
    """A sample prediction (no template name, so every Prediction widget in the preview paints it)."""
    now = time.time()
    names = ["Yes, first try", "No, it takes a few"]
    points = [random.randint(2_000, 60_000) for _ in names]
    users = [random.randint(3, 60) for _ in names]
    total_points, total_users = sum(points), sum(users)
    winner = 0 if points[0] >= points[1] else 1
    outcomes = []
    for i, (name, p, u) in enumerate(zip(names, points, users)):
        won = ended and i == winner
        outcomes.append({
            "id": f"mock{i}", "name": name, "color": "blue" if i == 0 else "pink",
            "users": u, "points": p,
            "percent": round(p * 100 / total_points, 1) if total_points else 0,
            "user_percent": round(u * 100 / total_users, 1) if total_users else 0,
            "ratio": round(total_points / p, 2) if p else None,
            "winner": won,
            "top_predictors": [{"name": f"Viewer{i + 1}", "points_used": p // 4,
                                "points_won": (round(p // 4 * total_points / p) if won else None)}],
        })
    return {
        "status": "resolved" if ended else "active",
        "title": "Will they beat the boss?",
        "prediction_id": "mock",
        "outcomes": outcomes,
        "total_points": total_points,
        "total_users": total_users,
        "locks_at": None if ended else now + 75,
        "locked_at": now - 30 if ended else None,
        "ended_at": now if ended else None,
        "server_now": now,
        "remaining_seconds": None if ended else 75,
        "winning_outcome_id": f"mock{winner}" if ended else None,
    }


_MINIGAME_MOCK_TURN = [0]


MINIGAME_KINDS = ("trivia", "marble_race", "bar_race", "plinko")


def _minigame_payload(pools: Dict[str, Any], kind: str = "") -> Dict[str, Any]:
    """Each press shows the next game, so every mini-game block gets a turn in the preview
    (*kind*: this one)."""
    kinds = MINIGAME_KINDS
    if not kind:
        kind = kinds[_MINIGAME_MOCK_TURN[0] % len(kinds)]
        _MINIGAME_MOCK_TURN[0] += 1
    names = list((pools or {}).get("usernames") or []) or ["MossyMika", "SporeKid", "GlowShroom", "PixelPip"]
    now = time.time()
    base = {"kind": kind, "server_now": now, "winners": [], "message": "", "players": len(names[:6])}
    colors = ["#f43f5e", "#22c55e", "#3b82f6", "#eab308", "#a855f7", "#f97316"]
    if kind == "trivia":
        return dict(base, phase="question", title="Trivia", ends_at=now + 15, remaining=15, trivia={
            "index": 2, "total": 5, "question": "Which planet is known as the Red Planet?",
            "choices": ["Venus", "Jupiter", "Mars", "Saturn"], "answer": -1, "answered": 7, "correct": [],
            "leaderboard": [{"name": names[0], "score": 3}]})
    if kind == "marble_race":
        rng = random.Random()
        race = []
        for i, name in enumerate(names[:6]):
            t, times = 0.0, []
            for _ in range(8):
                t += rng.uniform(1.6, 2.6)
                times.append(round(t, 2))
            race.append({"name": name, "color": colors[i % 6], "boosts": 0, "times": times, "finish": times[-1]})
        race.sort(key=lambda r: r["finish"])
        for place, r in enumerate(race, start=1):
            r["place"] = place
        return dict(base, phase="racing", title="Marble race", ends_at=now + race[-1]["finish"] + 1, remaining=20,
                    marble={"track_seed": rng.randint(1, 2**31 - 1), "players": [], "race": race,
                            "race_started_at": now, "checkpoints": 8})
    if kind == "plinko":
        rng = random.Random()
        slots = [100, 40, 15, 5, 2, 1, 2, 5, 15, 40, 100]
        drops = []
        for i, name in enumerate(names[:6]):
            path = [rng.randint(0, 1) for _ in range(10)]
            drops.append({"id": i + 1, "name": name, "color": colors[i % 6], "path": path, "slot": sum(path),
                          "points": slots[sum(path)], "at": round(now + i * 0.6, 3), "bonus": False})
        board = [{"name": names[0], "score": 55, "color": colors[0]}, {"name": names[1], "score": 17, "color": colors[1]}]
        return dict(base, phase="running", title="Plinko", ends_at=now + 60, remaining=60,
                    plinko={"rows": 10, "slots": slots, "ball_seconds": 3.5, "command": "!drop", "drops": drops,
                            "drops_total": len(drops), "leaderboard": board})
    bars = [{"name": "Red", "color": colors[0], "value": random.randint(200, 900), "members": 4},
            {"name": "Blue", "color": colors[2], "value": random.randint(200, 900), "members": 5}]
    if (_MINIGAME_MOCK_TURN[0] - 1) // len(kinds) % 2:
        return dict(base, phase="running", title="Tug of war", ends_at=now + 90, remaining=90,
                    bar={"mode": "tug", "bars": bars, "max": max(b["value"] for b in bars),
                         "command": "!pull", "win_lead": 1000})
    return dict(base, phase="running", title="Bits race", ends_at=now + 90, remaining=90,
                bar={"mode": "teams", "bars": bars, "max": max(b["value"] for b in bars)})


_COMBO_MOCK = {"count": 0, "pick": 0}


def _chat_combo_payload(pools: Dict[str, Any]) -> Dict[str, Any]:
    """Each press is one more viewer joining in; after ten of them the next combo starts."""
    if _COMBO_MOCK["count"] >= 10:
        _COMBO_MOCK.update(count=0, pick=_COMBO_MOCK["pick"] + 1)
    _COMBO_MOCK["count"] += 1
    picks = [*_MOCK_EMOTES[:3], ("GG", "")]
    name, emote_id = picks[_COMBO_MOCK["pick"] % len(picks)]
    others = _COMBO_MOCK["count"] + 1
    return {"text": name, "emote": bool(emote_id), "picture": emote_id, "viewers": others + 1,
            "recent_ages": [round(0.3 * (i + 1), 1) for i in range(others)], "own_age": None,
            "username": random.choice(list((pools or {}).get("usernames") or ["MossyMika"])), "platform": "twitch"}


_BINGO_MOCK_TURN = [0]


def _bingo_payload(pools: Dict[str, Any]) -> Dict[str, Any]:
    """Each press ticks one more square; the last one has a winner."""
    texts = ["Dies to fall damage", "Someone gifts a sub", "One more game", "Cat on camera", "Forgets to unmute",
             "Raid!", "Chat says F", "Rage laugh", "Drinks water"]
    order = [4, 0, 8, 2, 6]
    turn = _BINGO_MOCK_TURN[0] % len(order) + 1
    _BINGO_MOCK_TURN[0] += 1
    done = set(order[:turn])
    winner = random.choice(list((pools or {}).get("usernames") or ["MossyMika"])) if turn == len(order) else ""
    return {"state": "over" if winner else "open", "title": "Stream bingo", "size": 3, "command": "!bingo", "players": 14,
            "done": len(done), "last_square": texts[order[turn - 1]], "winner": winner,
            "winners": [{"name": winner, "place": 1}] if winner else [],
            "squares": [{"n": i + 1, "text": t, "done": i in done} for i, t in enumerate(texts)]}


_RUN_MOCK_TURN = [0]
_RUN_MOCK_SPLITS = (("Forgotten Crossroads", 182000, -1400), ("Greenpath", 401000, -3200), ("Fungal Wastes", 655000, 2100),
                    ("Mantis Lords", 868000, -900), ("City of Tears", 1175000, -6400), ("The Hollow Knight", 2121000, -8600))


def _run_payload() -> Dict[str, Any]:
    """Each press is one split further; after the last one the run starts over."""
    turn = _RUN_MOCK_TURN[0] % (len(_RUN_MOCK_SPLITS) + 1)
    _RUN_MOCK_TURN[0] += 1
    ended = turn == len(_RUN_MOCK_SPLITS)
    splits, before = [], 0
    for i, (name, pb, delta) in enumerate(_RUN_MOCK_SPLITS):
        splits.append({"name": name, "pb_ms": pb, "best_ms": pb - before - 1500, "time_ms": pb + delta if i < turn else None,
                       "delta_ms": delta if i < turn else None, "gold": i == 1 and i < turn})
        before = pb
    done = splits[turn - 1] if turn else None
    delta = "" if done is None else f"{'-' if done['delta_ms'] < 0 else '+'}{abs(done['delta_ms']) / 1000:.2f}"
    return {"connected": True, "phase": "Ended" if ended else "Running", "running": not ended, "index": turn,
            "time_ms": done["time_ms"] if done else 0, "game": "Hollow Knight", "category": "Any%", "attempts": 128, "timing": "real",
            "splits": splits, "current_split": "" if ended else splits[turn]["name"], "delta": delta, "best_time": "35:21.00",
            "progress": round(turn * 100 / len(splits))}


def _run_event_payload() -> Dict[str, Any]:
    kind = random.choice(["split", "gold"])
    return {"kind": kind, "username": "", "game": "Hollow Knight", "category": "Any%", "attempts": 128, "split_name": "Mantis Lords",
            "split_number": 4, "split_count": 6, "time": "14:27.10", "time_seconds": 867.1, "delta": "-0.90", "delta_seconds": -0.9,
            "ahead": True, "segment_time": "3:30.00", "gold": kind == "gold", "personal_best": False, "best_time": "35:21.00",
            "finished": False}


def _qa_payload(pools: Dict[str, Any]) -> Dict[str, Any]:
    questions = ["What's your favourite game this year?", "How long have you been streaming?",
                 "Any tips for a new streamer?", "What keyboard do you use?"]
    names = list((pools or {}).get("usernames") or []) or ["MossyMika", "SporeKid", "GlowShroom"]
    pick = random.choice(questions)
    return {
        "showing": True, "id": "mock", "username": random.choice(names), "question": pick,
        "asked_at": time.time() - 40, "queued": 3, "pending": 1,
        "upcoming": [{"username": n, "question": q} for n, q in zip(names, [q for q in questions if q != pick])],
    }


def _twitch_goal_payload() -> Dict[str, Any]:
    """A sample Twitch Creator Goal part way to its target."""
    now = time.time()
    target = random.choice([50, 100, 250, 500])
    current = random.randint(1, target - 1)
    return {
        "id": "mock-goal",
        "type": random.choice(["follower", "subscription"]),
        "description": "Road to the next emote slot",
        "current_amount": current,
        "target_amount": target,
        "percent": round(current * 100 / target, 1),
        "is_achieved": False,
        "status": "active",
        "started_at": now - 3600,
        "ended_at": None,
    }


def _twitch_goal_end_payload() -> Dict[str, Any]:
    """A sample Twitch Creator Goal that reached its target."""
    goal = _twitch_goal_payload()
    goal.update(current_amount=goal["target_amount"], percent=100.0, is_achieved=True, status="ended",
                ended_at=time.time())
    return goal


# A picture every installation has, for samples that show one.
_SAMPLE_IMAGE = "/assets/default_assets/images/Mycelian.png"


def _now_playing_payload() -> Dict[str, Any]:
    from ..dataobjects import SpotifyData
    from ..spotify import public_spotify_payload

    return public_spotify_payload(SpotifyData(
        connection_status="Connected", track_name="Midnight City", artist_name="M83",
        album_name="Hurry Up, We're Dreaming", album_image_url=_SAMPLE_IMAGE, current_tracktime="1:41",
        track_length="4:03", current_tracktime_seconds=101.0, track_length_seconds=243.0, is_playing=True,
        progress_percentage=41.6))


def _steam_achievement() -> Dict[str, Any]:
    return {
        "api_name": "ACH_PREVIEW", "name": "Into the Undergrowth", "description": "Reach the deepest cave.",
        "icon_url": _SAMPLE_IMAGE, "icon_gray_url": _SAMPLE_IMAGE, "achieved": True,
        "unlock_time": int(time.time()), "hidden": False, "global_percent": 12.4,
    }


def _steam_data_payload(pools: Dict[str, Any]) -> Dict[str, Any]:
    from ..steam_data import SteamData
    from ..steamapi import public_payload

    last = _steam_unlock_payload()
    return public_payload(SteamData(
        persona_name=random.choice(pools["usernames"]), avatar_url=_SAMPLE_IMAGE, persona_state="Online",
        is_online=True, steam_level=42, connection_status="Connected", current_game_name="Mossy Hollow",
        current_game_appid=1, current_game_art_url=_SAMPLE_IMAGE, has_achievements=True,
        achievement_counts={"unlocked": 18, "total": 40}, current_game_progress=45,
        current_game_achievements=[last], recent_unlocks=[last], last_unlock=last))


def _steam_unlock_payload() -> Dict[str, Any]:
    return {**_steam_achievement(), "game_name": "Mossy Hollow", "appid": 1}


def _tracked_game() -> Tuple[Any, List[Any]]:
    """A made-up game with two goals, as the Games Tracker keeps it."""
    from ..game_tracker.goals import GameGoal
    from ..game_tracker.models import TrackedGame

    now = time.time()
    game = TrackedGame(
        platform="steam", game_id="preview", title="Mossy Hollow", platform_label="Steam", progress=45,
        unlocked_ids=[str(i) for i in range(18)], total_achievements=40, playtime_min=1260, last_played=now)
    goals = [GameGoal(platform="steam", game_id="preview", name="Get every ending", target=5, current=2),
             GameGoal(platform="steam", game_id="preview", name="Beat the final boss", target=1, current=1, order=1)]
    return game, goals


def _tracker_event_payload() -> Dict[str, Any]:
    from ..game_tracker.models import GameEvent

    event = GameEvent(
        kind="unlock", platform="steam", game_id="preview", game_title="Mossy Hollow", platform_label="Steam",
        progress=45, earned=18, total=40, unlock_name="Into the Undergrowth", unlock_grade="achievement",
        unlock_description="Reach the deepest cave.", unlock_rarity=12.4, unlock_icon=_SAMPLE_IMAGE,
        goals_done=1, goals_total=2)
    return event.fields_for_events()


def _tracker_game_payload() -> Dict[str, Any]:
    from ..game_tracker.goals import game_payload

    return game_payload(*_tracked_game())


def _tracker_totals_payload() -> Dict[str, Any]:
    from ..game_tracker.service import summarize

    game, goals = _tracked_game()
    return summarize([game], {game.key: goals})


def _giveaway_winner_payload(pools: Dict[str, Any]) -> Dict[str, Any]:
    names = list(pools["usernames"])
    if len(names) < 2:
        names = list(names) + ["PreviewUser", "MockViewer", "SampleChat"]
    k = min(5, len(names))
    users = random.sample(names, k=k)
    # A real draw takes the winner out of the pool before it is announced.
    winner = users.pop()
    return {
        "winners": [winner],
        "pool_entries": list(users),
        "pool_size": len(users),
    }


def _streamer_info_payload(pools: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "streamer_name": "PreviewStreamer",
        "user_id": "0",
        "channel_points_icon": {
            "url_1x": "https://static-cdn.jtvnw.net/custom-reward-images/default-1.png",
            "url_2x": "https://static-cdn.jtvnw.net/custom-reward-images/default-2.png",
            "url_4x": "https://static-cdn.jtvnw.net/custom-reward-images/default-4.png",
        },
    }


def _twitch_category_payload(pools: Dict[str, Any]) -> Dict[str, Any]:
    return {"current_category": random.choice(pools["titles"])}


def _bitbar_add_payload(pools: Dict[str, Any]) -> Dict[str, Any]:
    return {"amount": random.randint(50, 400)}


def _subbar_instant_payload(pools: Dict[str, Any]) -> Dict[str, Any]:
    preset_type = random.choice(("sub", "sub", "giftsub", "resub"))
    payload: Dict[str, Any] = {
        "username": random.choice(pools["usernames"]),
        "alert_type": preset_type,
        "tier": "1000",
        "is_replay": False,
    }
    if preset_type == "giftsub":
        payload["quantity"] = random.randint(1, 5)
    elif preset_type == "resub":
        payload["months"] = random.randint(2, 24)
    return payload


def _counter_tick_payload(pools: Dict[str, Any]) -> Dict[str, Any]:
    return {"message": str(random.randint(0, 99))}


def _moderation_payload() -> Dict[str, Any]:
    return {
        "action": random.choice(("delete", "timeout", "ban")),
        "user_id": str(random.randint(10_000_000, 99_999_999)),
        "message_id": f"mock-msg-{int(time.time() * 1000)}",
    }


def _twitch_api_response_payload() -> Dict[str, Any]:
    return {
        "success": True,
        "requestId": f"mock-{int(time.time() * 1000)}",
        "data": {
            "data": [
                {"id": str(random.randint(10_000_000, 99_999_999)),
                 "login": random.choice(("previewuser", "mockstreamer")),
                 "display_name": "PreviewStreamer"},
            ],
        },
    }


# Maps toolbar / registry event_name -> (socket_event_to_emit, payload_builder).
_BUILDERS: Dict[str, Tuple[str, Any]] = {
    "next_alert": (
        "next_alert",
        lambda pools: _next_alert_queue_payload(pools),
    ),
    "instant_alert": (
        "instant_alert",
        lambda pools: _as_real_alert("instant", _alert_payload(pools)),
    ),
    "alerts_play_alert": (
        "alerts_play_alert",
        lambda pools: _alert_payload(pools),
    ),
    "refresh-alerts": (
        "refresh-alerts",
        lambda pools: {},
    ),
    "alerts_paused": (
        "alerts_paused",
        lambda pools: {"paused": True},
    ),
    "alerts_resumed": (
        "alerts_resumed",
        lambda pools: {"paused": False},
    ),
    "pause_status_update": (
        "pause_status_update",
        lambda pools: {"paused": random.random() < 0.5},
    ),
    "pause_status_on": (
        "pause_status_update",
        lambda pools: {"paused": True},
    ),
    "pause_status_off": (
        "pause_status_update",
        lambda pools: {"paused": False},
    ),
    "new-message": (
        "new-message",
        lambda pools: _mixed_chat_payload(pools),
    ),
    "chat_add_message": (
        "chat_add_message",
        lambda pools: _connector_chat_payload(pools),
    ),
    "chat_display_banner": (
        "chat_display_banner",
        lambda pools: {
            "message": "Stream starting soon — grab a drink and say hello.",
            "duration": 10,
            "permanent": False,
            "source": "preview",
        },
    ),
    "message_moderation": (
        "message_moderation",
        lambda pools: _moderation_payload(),
    ),
    "twitch-api-response": (
        "twitch-api-response",
        lambda pools: _twitch_api_response_payload(),
    ),
    "activity_feed_alert": (
        "activity_feed_alert",
        lambda pools: _activity_feed_alert_payload(pools),
    ),
    "giveaway_start": (
        "giveaway_start",
        lambda pools: _giveaway_start_payload(pools),
    ),
    "giveaway_entry": (
        "giveaway_entry",
        lambda pools: _giveaway_entry_payload(pools),
    ),
    "giveaway_stop": (
        "giveaway_stop",
        lambda pools: {},
    ),
    "hype_train_active": (
        "hype_train_active",
        lambda pools: _hype_train_payload(pools),
    ),
    "giveaway_winner": (
        "giveaway_winner",
        lambda pools: _giveaway_winner_payload(pools),
    ),
    "giveaway_clear": (
        "giveaway_clear",
        lambda pools: {},
    ),
    "giveaway_sync": (
        "giveaway_sync",
        lambda pools: _giveaway_sync_payload(pools),
    ),
    "poll_state": (
        "poll_state",
        lambda pools: _poll_payload(False),
    ),
    "poll_ended": (
        "poll_ended",
        lambda pools: _poll_payload(True),
    ),
    "twitch_goal_begin": ("twitch_goal_begin", lambda pools: _twitch_goal_payload()),
    "twitch_goal_end": ("twitch_goal_end", lambda pools: _twitch_goal_end_payload()),
    "spotify_data_update": ("spotify_data_update", lambda pools: _now_playing_payload()),
    "steam_data_update": ("steam_data_update", lambda pools: _steam_data_payload(pools)),
    "steam_achievement_unlocked": ("steam_achievement_unlocked", lambda pools: _steam_unlock_payload()),
    "game_tracker_event": ("game_tracker_event", lambda pools: _tracker_event_payload()),
    "game_tracker_game": ("game_tracker_game", lambda pools: _tracker_game_payload()),
    "game_tracker_games": (
        "game_tracker_games",
        lambda pools: {"mode": "selected", "keys": [], "games": [_tracker_game_payload()]},
    ),
    "game_tracker_update": ("game_tracker_update", lambda pools: _tracker_totals_payload()),
    "twitch_goal_progress": (
        "twitch_goal_progress",
        lambda pools: _twitch_goal_payload(),
    ),
    "twitch_goal_sync": (
        "twitch_goal_sync",
        lambda pools: _twitch_goal_payload(),
    ),
    "minigame_update": (
        "minigame_update",
        lambda pools: _minigame_payload(pools),
    ),
    "qa_update": (
        "qa_update",
        lambda pools: _qa_payload(pools),
    ),
    "viewer_queue_update": (
        "viewer_queue_update",
        lambda pools: {"enabled": True, "open": True, "size": 4, "max": 50, "command": "!join",
                       "entries": [{"position": i + 1, "name": n, "note": note, "sub": i == 0}
                                   for i, (n, note) in enumerate([("MossyMika", "Mika#2231"), ("SporeKid", ""),
                                                                  ("GlowShroom", "glow_99"), ("PixelPip", "")])],
                       "playing": [{"name": "Fernling", "note": "fern.gg"}], "server_now": time.time()},
    ),
    "ad_schedule_update": (
        "ad_schedule_update",
        lambda pools: {"enabled": True, "state": "warning", "live": True, "server_now": time.time(),
                       "next_ad_at": time.time() + 45, "seconds_left": 45, "ad_seconds": 90, "snoozes": 2,
                       "break_ends_at": 0, "break_left": 0, "warn_seconds": 60, "message": ""},
    ),
    "song_requests_update": (
        "song_requests_update",
        lambda pools: {"playing": True, "title": "Midnight City", "artist": "M83",
                       "username": random.choice(list((pools or {}).get("usernames") or []) or ["MossyMika"]),
                       "queued": 2, "upcoming": [{"title": "Dreams", "artist": "Fleetwood Mac", "username": "SporeKid"},
                                                 {"title": "Heat Waves", "artist": "Glass Animals", "username": "Fernling"}],
                       "enabled": True, "command": "sr"},
    ),
    "heart_rate_update": (
        "heart_rate_update",
        lambda pools: {"bpm": random.randint(72, 150), "min": 64, "max": 151, "avg": 96, "connected": True,
                       "fresh": True, "provider": "pulsoid", "status": "connected"},
    ),
    "archipelago_message": (
        "archipelago_message",
        lambda pools: random.choice([
            {"id": 0, "ts": time.time(), "type": "ItemSend", "category": "item", "text":
             "Mossling sent Glowberry Tonic to Brightcap (Mossy Hollow Chest)", "sender": "Mossling",
             "receiver": "Brightcap", "item": "Glowberry Tonic", "item_class": "filler", "item_flags": 0,
             "location": "Mossy Hollow Chest", "sender_self": True, "receiver_self": False,
             "self_find": False, "involves_self": True, "segments": []},
            {"id": 0, "ts": time.time(), "type": "ItemSend", "category": "self_item", "text":
             "Inkcap found their Lantern Shard (Tidepool Cave Ledge)", "sender": "Inkcap", "receiver": "Inkcap",
             "item": "Lantern Shard", "item_class": "progression", "item_flags": 1,
             "location": "Tidepool Cave Ledge", "sender_self": False, "receiver_self": False, "self_find": True,
             "involves_self": False, "segments": []},
        ]),
    ),
    "chat_combo": ("chat_combo", lambda pools: _chat_combo_payload(pools)),
    "bingo_update": ("bingo_update", lambda pools: _bingo_payload(pools)),
    "livesplit_update": ("livesplit_update", lambda pools: _run_payload()),
    "livesplit_event": ("livesplit_event", lambda pools: _run_event_payload()),
    "instant_replay": (
        "instant_replay",
        lambda pools: {"url": "", "id": "preview", "file_name": "Replay 2026-03-14 19-30-00.mp4", "preview": True},
    ),
    "prediction_state": (
        "prediction_state",
        lambda pools: _prediction_payload(False),
    ),
    "prediction_ended": (
        "prediction_ended",
        lambda pools: _prediction_payload(True),
    ),
    "streamer-info": (
        "streamer-info",
        lambda pools: _streamer_info_payload(pools),
    ),
    "twitch_data_update": (
        "twitch_data_update",
        lambda pools: _twitch_category_payload(pools),
    ),
    "bitbar_add_bits": (
        "bitbar_add_bits",
        lambda pools: _bitbar_add_payload(pools),
    ),
    "bitbar_reset": (
        "bitbar_reset",
        lambda pools: {},
    ),
    "stream_started": ("stream_started", lambda pools: {"platform": "twitch", "platform_name": "Twitch"}),
    "stream_ended": ("stream_ended", lambda pools: {"platform": "twitch", "platform_name": "Twitch", "minutes": 185}),
    "stream_platform_change": (
        "stream_platform_change", lambda pools: {"platform": "twitch", "platform_name": "Twitch", "live": random.random() < 0.5}),
    "obs_scene_changed": ("obs_scene_changed", lambda pools: {"scene": "Gameplay", "previous_scene": "Starting soon"}),
    "obs_recording_started": ("obs_recording_started", lambda pools: {"recording": True}),
    "obs_recording_stopped": ("obs_recording_stopped", lambda pools: {"recording": False}),
    "obs_mute_changed": ("obs_mute_changed", lambda pools: {"input": "Mic/Aux", "muted": random.random() < 0.5}),
    "timer_tick": ("timer_tick", lambda pools: {"count": random.randint(1, 9), "live": True}),
    "subbar_instant_alert": (
        "instant_alert",
        lambda pools: _subbar_instant_payload(pools),
    ),
    "subbar_reset": (
        "subbar_reset",
        lambda pools: {},
    ),
    "counter_message": (
        "counter_message",
        lambda pools: _counter_tick_payload(pools),
    ),
    "roulette_spin": (
        "roulette_spin",
        lambda pools: {},
    ),
    "roulette_refresh": (
        "roulette_refresh",
        lambda pools: {},
    ),
}


# Events whose test event can't be made up from their field list alone: a block that shows a
# poll needs one that is running, with options.
SAMPLE_EVENTS: Tuple[str, ...] = (
    "hype_train_active", "giveaway_start", "giveaway_entry", "giveaway_winner", "giveaway_sync", "poll_state",
    "poll_ended", "prediction_state", "prediction_ended", "viewer_queue_update", "ad_schedule_update",
    "song_requests_update", "qa_update", "bingo_update", "livesplit_update", "game_tracker_games",
)


def event_samples() -> Dict[str, Any]:
    """The rule window's test events: ``samples`` per event, ``kinds`` per mini-game, and when
    they were made (``at``), so the editor can bring their times up to date."""
    pools = _demo_pools()
    samples: Dict[str, Any] = {}
    for name in SAMPLE_EVENTS:
        made = build_mock_payload(name)
        if made and isinstance(made[1], dict):
            samples[name] = made[1]
    return {
        "at": time.time(),
        "samples": samples,
        "kinds": {"minigame_update": {kind: _minigame_payload(pools, kind) for kind in MINIGAME_KINDS}},
    }


def build_mock_payload(
    event_name: str,
    *,
    alert_type: Optional[str] = None,
) -> Optional[Tuple[str, Any]]:
    """
    Return ``(socket_event, payload)`` for a one-shot mock emit, or
    ``None`` when ``event_name`` has no registered builder. Logged at
    debug level so a missing builder is easy to diagnose without
    spamming production logs.

    When ``alert_type`` is set and ``event_name`` is ``next_alert`` or
    ``instant_alert``, emits a typed alert mock instead of a random preset.
    """
    pools = _demo_pools()
    ev = str(event_name or "").strip()
    if alert_type and ev in _ACTIVITY_FEED_SOCKET_EVENTS:
        try:
            from ..uiwindows.activity_feed import (
                build_typed_activity_feed_preview_payload,
            )

            body = build_typed_activity_feed_preview_payload(alert_type)
            return ev, body
        except Exception as e:  # pragma: no cover
            logger.warning(
                "Typed activity feed mock for %s/%s raised %s: %s",
                ev,
                alert_type,
                type(e).__name__,
                e,
            )
            return None
    if alert_type == "reply" and ev == "new-message":
        try:
            return ev, _chat_reply_payload(pools)
        except Exception as e:  # pragma: no cover
            logger.warning(
                "Reply chat mock raised %s: %s", type(e).__name__, e
            )
            return None
    if alert_type and ev in _ALERT_SOCKET_EVENTS:
        try:
            system = "queue" if ev == "next_alert" else "instant"
            body = build_typed_alert_payload(system, alert_type, pools)
            return ev, body
        except Exception as e:  # pragma: no cover
            logger.warning(
                "Typed alert mock for %s/%s raised %s: %s",
                ev, alert_type, type(e).__name__, e,
            )
            return None
    spec = _BUILDERS.get(ev)
    if spec is None:
        sample = _template_output_mock(ev)
        if sample is not None:
            return sample
        logger.debug("No mock builder registered for event %r", ev)
        return None
    socket_event, builder = spec
    try:
        payload = builder(pools)
    except Exception as e:  # pragma: no cover - builder bugs surface in dev
        logger.warning(
            "Mock builder for %s raised %s: %s",
            ev, type(e).__name__, e,
        )
        return None
    return socket_event, payload


def _template_output_mock(event_name: str) -> Optional[Tuple[str, Any]]:
    """
    Mock for a template output (``roulette_result``, ``wheel_result``, ...).

    Outputs reach data feeds inside a ``template_output`` envelope, so the
    mock is emitted the same way a live relay would send it.
    """
    try:
        from .template_outputs import sample_envelope

        return sample_envelope(event_name)
    except Exception:  # pragma: no cover - discovery must never break previews
        return None


def _collect_bound_events(model: Dict[str, Any]) -> List[str]:
    """Unique socket event names referenced by bindings, counters, refresh_on."""
    found: List[str] = []
    seen: set[str] = set()

    def add(ev: Any) -> None:
        if not ev or not isinstance(ev, str):
            return
        name = ev.strip()
        if not name or name in seen:
            return
        seen.add(name)
        found.append(name)

    for element in model.get("elements") or []:
        if not isinstance(element, dict):
            continue
        for binding in element.get("bindings") or []:
            if isinstance(binding, dict) and binding.get("enabled") is not False:
                add(binding.get("event"))
        counter = element.get("counter")
        if isinstance(counter, dict):
            for rule in counter.get("rules") or []:
                if isinstance(rule, dict):
                    add(rule.get("event"))
        dd = element.get("data_display")
        if isinstance(dd, dict):
            for ev in dd.get("refresh_on") or []:
                add(ev)
        feeds = element.get("data_feed")
        for feed in feeds if isinstance(feeds, list) else []:
            if not isinstance(feed, dict) or feed.get("enabled") is False:
                continue
            src = feed.get("source") if isinstance(feed.get("source"), dict) else {}
            kind = src.get("kind")
            if kind == "event":
                for ev in src.get("events") or []:
                    add(ev)
            elif kind == "template_output":
                tout = src.get("template_output")
                if isinstance(tout, dict):
                    add(tout.get("event"))
            elif kind == "value":
                for ev in src.get("refresh_on") or []:
                    add(ev)
    return found


def _registry_event_label(event_name: str) -> str:
    try:
        from . import event_registry as _er

        row = _er.get_event(event_name)
        if row.get("label"):
            return str(row["label"])
    except Exception:
        pass
    return event_name.replace("_", " ").replace("-", " ").title()


def derive_preview_mocks(model: Dict[str, Any]) -> List[Dict[str, Any]]:
    """
    Build the ``preview_mocks`` list persisted in ``template_configs/*.json``
    and shown in Spore Studio / Custom Sources preview toolbars.
    """
    if not isinstance(model, dict):
        return []
    alert_system = str(model.get("alert_system") or "queue").strip().lower()
    if alert_system not in ("queue", "instant"):
        alert_system = "queue"
    primary = "next_alert" if alert_system == "queue" else "instant_alert"
    generic_label = (
        "Random queue alert" if primary == "next_alert" else "Random instant alert"
    )

    actions: List[Dict[str, Any]] = [
        {"event": primary, "label": generic_label},
    ]
    for at_key, at_label in _PREVIEW_ALERT_TYPES:
        actions.append(
            {
                "event": primary,
                "label": at_label,
                "alert_type": at_key,
            }
        )

    bound = _collect_bound_events(model)
    for ev in bound:
        if ev in _ALERT_SOCKET_EVENTS:
            continue
        if ev == "subbar_instant_alert":
            continue
        actions.append(
            {
                "event": ev,
                "label": _registry_event_label(ev),
            }
        )
    actions.extend(_rule_source_mocks(model, {a["event"] for a in actions}))
    actions.extend(_hype_cup_mocks(model))
    # These blocks get chat messages by themselves, which no rule of the template names.
    if any(isinstance(e, dict) and e.get("type") in ("chat_avatars", "chat_box") for e in model.get("elements") or []) \
            and not any(a["event"] == "new-message" for a in actions):
        actions.append({"event": "new-message", "label": _registry_event_label("new-message")})
    return actions


def _hype_cup_mocks(model: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Test buttons for a Hype Cup block, in groups, shaped like the alerts that really arrive."""
    from .hype_cup_fields import HYPE_CUP_FIELDS

    cup = next((e for e in model.get("elements") or [] if isinstance(e, dict) and e.get("type") == "hype_cup"), None)
    if cup is None:
        return []
    props = {f[0]: f[2] for f in HYPE_CUP_FIELDS}
    props.update(cup.get("props") if isinstance(cup.get("props"), dict) else {})
    event = "instant_alert"
    for feed in cup.get("data_feed") or []:
        if not isinstance(feed, dict) or not isinstance(feed.get("source"), dict):
            continue
        if any(isinstance(a, dict) and a.get("target") == "cup_drop" for a in feed.get("actions") or []):
            event = next((n for n in feed["source"].get("events") or [] if n in _ALERT_SOCKET_EVENTS), event)
    media = {"gif_dir": "assets/default_assets/images", "gif_name": "cheer10000.gif"}
    out: List[Dict[str, Any]] = []

    def drop(group: str, label: str, **fields: Any) -> None:
        data = {"username": "TestViewer", "platform": "twitch", "alert_media": dict(media), **fields}
        out.append({"event": event, "label": label, "group": group, "data": data})

    def tip(group: str, label: str, amount: float) -> None:
        drop(group, label, type="donation", donation_amount=amount, currency="USD", donation_text=f"${amount:,.2f}",
             platform="streamlabs")

    def control(group: str, label: str, action: str, **fields: Any) -> None:
        out.append({"event": "hype_cup_preview", "label": label, "group": group, "data": {"action": action, **fields}})

    for amount in (1, 5, 20, 50):
        tip("Amounts", f"${amount}", float(amount))
    for bits in (1, 100, 1000, 5000, 10000):
        drop("Amounts", f"{bits:,} bit{'' if bits == 1 else 's'}", type="cheer", amt_cheered=bits)

    for tier in (1, 2, 3):
        drop("Subs", f"Tier {tier}", type="sub", tier=tier)
    drop("Subs", "Prime", type="sub", tier=1, is_prime=True)
    drop("Subs", "6 months paid", type="sub", tier=1, duration_months=6)
    drop("Subs", "Tier 3 × 12 months", type="sub", tier=3, duration_months=12)
    drop("Subs", "Resub, 24 months", type="resub", tier=1, cumulative_months=24)
    drop("Subs", "Gift 5", type="giftsub", tier=1, gift_qty=5)
    drop("Subs", "Gift 1 tier 3", type="giftsub", tier=3, gift_qty=1)
    drop("Subs", "Gift 5 tier 2 × 3 months", type="giftsub", tier=2, gift_qty=5, duration_months=3)

    modes = {props.get("hc_art")} | {v for k, v in props.items() if k.startswith("hc_") and k.endswith("_art")}
    if "media" in modes:
        drop("Alert image", "With an image", type="follow")
        drop("Alert image", "Without an image", type="follow", alert_media={})

    try:
        limit = float(props.get("hc_tip_break") or 0)
    except (TypeError, ValueError):
        limit = 0.0
    if props.get("hc_break") is not False:
        by = props.get("hc_break_by") or "amount"
        control("Break", "Fill with small marbles", "fill", count=60)
        if limit > 0 and by == "amount":
            tip("Break", f"Tip ${limit:,.2f} (breaks)", limit)
            tip("Break", f"Tip ${limit - 0.01:,.2f} (doesn't)", round(limit - 0.01, 2))
        control("Break", "Break now", "break")
        # Durability: what a hit takes, and putting it back.
        control("Durability", "Damage 25%", "damage", percent=25, style="coin")
        control("Durability", "Repair all", "repair", percent=100)
    control("Cup", "Fill", "fill", count=40)
    control("Cup", "Empty", "empty")
    control("Cup", "Shake", "shake")

    # One redemption per channel point row, shaped like Twitch's (works without Twitch connected).
    for line in str(props.get("hc_rewards") or "").splitlines():
        cells = [c.strip() for c in line.split("|")]
        if not cells[0]:
            continue
        title = cells[0]
        reward_id = cells[1] if len(cells) > 1 else ""
        drop("Rewards", title, type="points", alert_name=title, twitch_reward_id=reward_id, point_cost=1000,
             message="")
    for style, label in (("wreck", "Wrecking ball"), ("hammer", "Giant hammer"), ("lightning", "Lightning strike")):
        control("Smash", label, "smash", style=style, reward="Smash the cup")

    # A Test button per modifier: one marble with it on, whatever its conditions (as hype_cup_mods.js reads them).
    for index, mod in enumerate(_hype_cup_mods(props.get("hc_mods"))):
        name = str(mod.get("name") or "").strip()[:60] or f"Modifier {index + 1}"
        control("Modifiers", name, "mod_test", index=index)
    return out


def _hype_cup_mods(text: Any) -> List[Dict[str, Any]]:
    """The block's modifiers, like ``parse`` in hype_cup_mods.js: objects only, at most 50."""
    try:
        raw = json.loads(text) if isinstance(text, str) else text
    except ValueError:
        return []
    return [m for m in raw if isinstance(m, dict)][:50] if isinstance(raw, list) else []


def _rule_source_mocks(model: Dict[str, Any], taken: set) -> List[Dict[str, Any]]:
    """Test buttons for rules on a Stream Deck key or a Twitch API request.

    Each carries ``data``: the press payload (the key's sample data) or a sample response
    with the rule's ``requestId``, which the emit route sends as-is.
    """
    from .data_feed_registry import streamdeck_key_event, twitch_request_id

    out: List[Dict[str, Any]] = []
    sdo = model.get("streamdeck_options") if isinstance(model.get("streamdeck_options"), dict) else {}
    keys = sdo.get("actions") if isinstance(sdo.get("actions"), dict) else {}
    seen: set = set(taken)
    for element in model.get("elements") or []:
        if not isinstance(element, dict):
            continue
        for feed in element.get("data_feed") or []:
            if not isinstance(feed, dict) or feed.get("enabled") is False:
                continue
            src = feed.get("source") if isinstance(feed.get("source"), dict) else {}
            kind = src.get("kind")
            for row in _moment_mocks(src):
                if row["label"] not in seen:
                    seen.add(row["label"])
                    out.append(row)
            if kind == "streamdeck":
                key_id = str(src.get("streamdeck_action") or "").strip()
                event = streamdeck_key_event(model, key_id)
                if not event or event in seen:
                    continue
                seen.add(event)
                spec = keys.get(key_id) if isinstance(keys.get(key_id), dict) else {}
                data = spec.get("default_data") if isinstance(spec.get("default_data"), dict) else {}
                name = str(spec.get("name") or key_id)
                out.append({"event": event, "label": f"Stream Deck: {name}", "data": dict(data)})
            elif kind == "twitch_api":
                rid = twitch_request_id(element.get("id"), feed.get("id"))
                if rid in seen:
                    continue
                seen.add(rid)
                # Fixed sample (it is saved in the template's config).
                sample = {
                    "success": True,
                    "requestId": rid,
                    "data": {"data": [{"id": "12345678", "login": "previewuser", "display_name": "PreviewStreamer"}]},
                }
                out.append({
                    "event": "twitch-api-response",
                    "label": f"Twitch API response ({element.get('id')})",
                    "data": sample,
                })
    return out


def _moment_mocks(src: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Buttons that play what a rule waits for: going live or offline, an OBS scene, a mute.

    A rule that checks for one scene or audio source gets a button for that one.
    """
    value = src.get("value") if isinstance(src.get("value"), dict) else {}
    source = str(value.get("source") or "") if src.get("kind") == "value" else ""
    which = str(value.get("source_id") or "").strip()

    def state(label: str, **data: Any) -> Dict[str, Any]:
        return {"event": "stream_state", "label": label, "data": data}

    if source in ("channel.is_live", "channel.uptime"):
        return [state("You are live", live=True, platforms=["twitch", "youtube", "kick"]),
                state("You are offline", live=False, platforms=[])]
    if source in ("obs.scene", "obs.in_scene"):
        return [state(f"OBS scene: {which or 'Gameplay'}", obs={"connected": True, "scene": which or "Gameplay"}),
                state("OBS: another scene", obs={"connected": True, "scene": "Another scene"})]
    if source == "obs.recording":
        return [state("OBS records", obs={"recording": True}), state("OBS doesn't record", obs={"recording": False})]
    if source == "obs.muted" and which:
        return [state(f"{which} muted", obs={"muted": {which: True}}), state(f"{which} unmuted", obs={"muted": {which: False}})]
    return []


def supported_events() -> Tuple[str, ...]:
    """Tuple of event names that have a mock builder. Useful for tests."""
    return tuple(_BUILDERS.keys())
