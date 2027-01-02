# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""What the Stream schedule and Clip player blocks show: the channel's Twitch schedule and clips.

Overlays ask through the overlay server (``stream_schedule_request``, ``clip_list_request`` and
``clip_video_request``). Answers are cached for a few minutes, so several overlays or a scene that
reloads often don't use up Twitch's request limit.

A video link for a clip needs the ``channel:manage:clips`` permission and only works for the
streamer's own channel. Without it the block plays the clip in Twitch's own player.
"""

from __future__ import annotations

import logging
import random
import re
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Dict, List, Tuple

from .hub_safe_lock import HubSafeLock

logger = logging.getLogger(__name__)

SCHEDULE_CACHE_S = 300
# Asked for by a rule (Read the schedule again): only answers this new are used again.
SCHEDULE_FRESH_S = 10
CLIPS_CACHE_S = 600
# Twitch's video links stop working after a while.
VIDEO_CACHE_S = 1800
MAX_SEGMENTS = 25  # the most Twitch sends at once
MAX_CLIPS = 50
RANDOM_POOL = 100
PERIODS = {"7": 7, "30": 30, "90": 90, "365": 365, "all": 0}
ORDERS = ("top", "new", "random")

_CLIP_LINK = re.compile(r"(?:clips\.twitch\.tv/(?:embed\?clip=)?|twitch\.tv/\w+/clip/)([\w-]+)", re.I)
_CLIP_ID = re.compile(r"^[\w-]{4,120}$")

_cache: Dict[Tuple[Any, ...], Tuple[float, Any]] = {}
_lock = HubSafeLock()


def clear_cache() -> None:
    with _lock:
        _cache.clear()


def _cached(key: Tuple[Any, ...], seconds: float, make: Callable[[], Any]) -> Any:
    """*make*'s answer, kept for *seconds*. Failures raise and are not kept."""
    now = time.monotonic()
    with _lock:
        hit = _cache.get(key)
        if hit and now - hit[0] < seconds:
            return hit[1]
    value = make()
    with _lock:
        for old in [k for k, (at, _v) in _cache.items() if now - at > VIDEO_CACHE_S]:
            del _cache[old]
        _cache[key] = (now, value)
    return value


def _run(make_coro: Callable[[], Any], timeout: float = 15.0) -> Any:
    from . import chatbot_lookups as cl

    return cl.run_blocking(make_coro, timeout)


# -- schedule -------------------------------------------------------------------------------


async def _read_schedule(me: str) -> Dict[str, Any]:
    from . import chatbot_lookups as cl

    try:
        _status, data = await cl.helix_request("GET", f"{cl.HELIX}/schedule", {"broadcaster_id": me, "first": str(MAX_SEGMENTS)})
    except cl.HelixError as exc:
        if exc.status == 404:  # no schedule was ever set up
            return {"segments": [], "vacation": None}
        raise
    body = data.get("data") if isinstance(data, dict) else None
    body = body if isinstance(body, dict) else {}
    away = body.get("vacation") if isinstance(body.get("vacation"), dict) else None
    return {
        "segments": [{
            "start": str(s.get("start_time") or ""),
            "end": str(s.get("end_time") or ""),
            "title": str(s.get("title") or ""),
            "category": str((s.get("category") or {}).get("name") or ""),
            "cancelled": bool(s.get("canceled_until")),
        } for s in body.get("segments") or [] if isinstance(s, dict) and s.get("start_time")],
        "vacation": {"start": str(away.get("start_time") or ""), "end": str(away.get("end_time") or "")} if away else None,
    }


def schedule(fresh: bool = False) -> Dict[str, Any]:
    """``{ok, segments, vacation}``; ok is False when Twitch can't be read now. Blocking.

    *fresh* asks Twitch again even when the last answer is only minutes old.
    """
    from . import chatbot_lookups as cl

    me = cl.broadcaster_id()
    if not me:
        return {"ok": False, "reason": "not_connected"}
    try:
        return {"ok": True, **_cached(("schedule", me), SCHEDULE_FRESH_S if fresh else SCHEDULE_CACHE_S, lambda: _run(lambda: _read_schedule(me)))}
    except Exception as exc:
        logger.debug("The Twitch schedule could not be read: %s", exc)
        return {"ok": False, "reason": getattr(exc, "reason", "error")}


# -- clips ----------------------------------------------------------------------------------


def clip_id(text: Any) -> str:
    """The clip in a link or a plain id; "" when there is none."""
    raw = str(text or "").strip()
    found = _CLIP_LINK.search(raw)
    if found:
        return found.group(1)
    return raw if _CLIP_ID.match(raw) else ""


async def _categories(ids: List[str]) -> Dict[str, str]:
    from . import chatbot_lookups as cl

    wanted = sorted({i for i in ids if i})
    if not wanted:
        return {}
    try:
        rows = cl._rows(await cl._get("/games", {"id": wanted[:100]}))
    except cl.LookupFailure:
        return {}  # clips still play without their category
    return {str(g.get("id")): str(g.get("name") or "") for g in rows}


async def _read_clips(params: Dict[str, Any], me: str) -> List[Dict[str, Any]]:
    from . import chatbot_lookups as cl

    rows = [c for c in cl._rows(await cl._get("/clips", params)) if c.get("id")]
    games = await _categories([str(c.get("game_id") or "") for c in rows])
    return [{
        "id": str(c["id"]), "title": str(c.get("title") or ""), "creator": str(c.get("creator_name") or ""),
        "category": games.get(str(c.get("game_id") or ""), ""), "views": int(c.get("view_count") or 0),
        "duration": float(c.get("duration") or 0), "created": str(c.get("created_at") or ""),
        "url": str(c.get("url") or ""), "embed_url": str(c.get("embed_url") or ""),
        "own": bool(me) and str(c.get("broadcaster_id") or "") == me,
    } for c in rows]


async def _channel_clips(channel: str, days: int, amount: int, me: str) -> List[Dict[str, Any]]:
    from . import chatbot_lookups as cl

    who = me
    if channel:
        users = cl._rows(await cl._get("/users", {"login": channel}))
        if not users:
            raise cl.LookupFailure("not_found", f"Twitch knows no channel called {channel}")
        who = str(users[0].get("id") or "")
    params: Dict[str, Any] = {"broadcaster_id": who, "first": str(amount)}
    if days:
        # Without an end Twitch only looks at one week from the start.
        now = datetime.now(timezone.utc)
        params["started_at"] = (now - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ")
        params["ended_at"] = now.strftime("%Y-%m-%dT%H:%M:%SZ")
    return await _read_clips(params, me)


def clips(options: Any) -> Dict[str, Any]:
    """``{ok, clips}`` for a Clip player block. Blocking.

    *options*: ``clip`` (one clip's link), or ``channel`` ("" is the streamer's own), ``order``,
    ``period`` and ``count``.
    """
    from . import chatbot_lookups as cl

    options = options if isinstance(options, dict) else {}
    me = cl.broadcaster_id()
    if not me:
        return {"ok": False, "reason": "not_connected", "clips": []}
    try:
        if options.get("clip"):
            one = clip_id(options["clip"])
            if not one:
                return {"ok": False, "reason": "not_found", "clips": []}
            return {"ok": True, "clips": _cached(("clip", one), CLIPS_CACHE_S, lambda: _run(lambda: _read_clips({"id": one}, me)))}
        channel = cl.clean_login(options.get("channel"))
        order = options.get("order") if options.get("order") in ORDERS else "top"
        days = PERIODS.get(str(options.get("period")), 30)
        try:
            count = max(1, min(MAX_CLIPS, int(float(options.get("count") or 10))))
        except (TypeError, ValueError, OverflowError):
            count = 10
        # Twitch only sorts by views: newest and random pick from a bigger list.
        amount = count if order == "top" else RANDOM_POOL
        found = list(_cached(("clips", me, channel, days, amount), CLIPS_CACHE_S,
                             lambda: _run(lambda: _channel_clips(channel, days, amount, me), 20.0)))
        if order == "new":
            found.sort(key=lambda c: c["created"], reverse=True)
        elif order == "random":
            random.shuffle(found)
        return {"ok": True, "clips": found[:count]}
    except Exception as exc:
        logger.debug("Clips could not be read: %s", exc)
        return {"ok": False, "reason": getattr(exc, "reason", "error"), "clips": []}


async def _read_video(clip: str, me: str) -> str:
    from . import chatbot_lookups as cl

    rows = cl._rows(await cl._get("/clips/downloads", {"editor_id": me, "broadcaster_id": me, "clip_id": clip}))
    row = rows[0] if rows else {}
    url = str(row.get("landscape_download_url") or row.get("portrait_download_url") or "")
    if not url:
        raise LookupError("Twitch has no video link for this clip yet")  # an error isn't kept: the next try asks again
    return url


def video_url(clip: Any) -> str:
    """A video link for one of the streamer's own clips, or "" (the block then uses Twitch's player). Blocking."""
    from . import chatbot_lookups as cl
    from .twitch_goals import scope_status

    wanted, me = clip_id(clip), cl.broadcaster_id()
    if not wanted or not me or scope_status("channel:manage:clips") == "missing":
        return ""
    try:
        return _cached(("video", wanted), VIDEO_CACHE_S / 2, lambda: _run(lambda: _read_video(wanted, me)))
    except Exception as exc:
        logger.debug("No video link for clip %s: %s", wanted, exc)
        return ""
