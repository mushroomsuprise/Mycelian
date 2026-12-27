# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Raid finder: which followed Twitch channels are live, best matches first, and the raid itself.

Reading followed channels needs ``user:read:follows``, which sign-ins from before this feature
don't have; everything else keeps working without it.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any, Dict, List, Tuple

logger = logging.getLogger(__name__)

SCOPE = "user:read:follows"
PAGES = 5  # 100 live channels each
COUNTDOWN_S = 90  # Twitch sends the viewers over after this long

SORTS = {"size": "Closest to my size", "most": "Most viewers", "fewest": "Fewest viewers"}


@dataclass
class Channel:
    id: str
    login: str
    name: str
    title: str
    category: str
    viewers: int
    started: str
    same_category: bool = False


@dataclass
class Found:
    channels: List[Channel] = field(default_factory=list)
    category: str = ""   # what the user streams
    viewers: int = 0     # how many are watching the user; 0 when offline


def scope_status() -> str:
    """"ok", "missing" (sign in again), "offline" or "unknown"."""
    from .twitch_goals import scope_status as status

    return status(SCOPE)


async def _find() -> Found:
    from . import chatbot_lookups as cl, stream_presets

    me = cl.broadcaster_id()
    mine = await stream_presets.current()
    live = cl._rows(await cl._get("/streams", {"user_id": me}))
    found = Found(category=mine["category"], viewers=int((live[0] if live else {}).get("viewer_count") or 0))
    params: Dict[str, Any] = {"user_id": me, "first": "100"}
    for _ in range(PAGES):
        data = await cl._get("/streams/followed", params)
        for row in cl._rows(data):
            if str(row.get("user_id")) == me:
                continue
            found.channels.append(Channel(
                id=str(row.get("user_id") or ""), login=str(row.get("user_login") or ""),
                name=str(row.get("user_name") or row.get("user_login") or ""), title=str(row.get("title") or ""),
                category=str(row.get("game_name") or ""), viewers=int(row.get("viewer_count") or 0),
                started=str(row.get("started_at") or ""),
                same_category=bool(mine["category_id"]) and str(row.get("game_id") or "") == mine["category_id"]))
        cursor = str((data.get("pagination") or {}).get("cursor") or "") if isinstance(data, dict) else ""
        if not cursor:
            break
        params["after"] = cursor
    return found


def find() -> Found:
    """Blocking; raises LookupFailure when Twitch can't be read."""
    from . import chatbot_lookups as cl

    return cl.run_blocking(_find, 25.0)


def arrange(found: Found, sort: str = "size", text: str = "") -> List[Channel]:
    """The channels to show: your category first, then by *sort*. *text* filters name, category and title."""
    words = text.casefold().split()
    rows = [c for c in found.channels
            if all(w in f"{c.name} {c.login} {c.category} {c.title}".casefold() for w in words)]
    if sort == "most":
        key = lambda c: -c.viewers  # noqa: E731
    elif sort == "fewest" or not found.viewers:
        key = lambda c: c.viewers  # noqa: E731
    else:
        # By ratio, so 10 and 1,000 are equally far from 100.
        key = lambda c: max(c.viewers, 1) / found.viewers if c.viewers > found.viewers else found.viewers / max(c.viewers, 1)  # noqa: E731
    return sorted(rows, key=lambda c: (not c.same_category, key(c), c.name.casefold()))


def _explain(exc: Exception) -> str:
    status, text = getattr(exc, "status", 0), str(getattr(exc, "message", "") or exc)
    low = text.casefold()
    if status == 409 or "already in the process" in low:
        return "You're already raiding someone. Cancel that raid first."
    if "accept raids" in low or "settings do not allow" in low:
        return "This channel doesn't accept raids from you."
    if "blocked" in low:
        return "This channel has blocked you."
    if "too many viewers" in low:
        return "You have too many viewers for this channel's raid settings."
    if status == 429:
        return "Twitch allows 10 raids in 10 minutes. Wait a little and try again."
    return f"Twitch said: {text}" if text else "Twitch didn't answer."


def raid(user_id: str) -> Tuple[bool, str]:
    """Start the raid countdown. Returns (started, why not). Blocking."""
    from . import chatbot_lookups as cl

    try:
        cl.run_blocking(lambda: cl.start_raid(user_id), 12.0)
        return True, ""
    except Exception as exc:
        logger.debug("The raid could not start", exc_info=True)
        return False, _explain(exc)


def cancel() -> Tuple[bool, str]:
    """Stop the raid while its countdown runs. Returns (stopped, why not). Blocking."""
    from . import chatbot_lookups as cl

    try:
        cl.run_blocking(lambda: cl.helix_request("DELETE", f"{cl.HELIX}/raids", {"broadcaster_id": cl.broadcaster_id()}), 12.0)
        return True, ""
    except Exception as exc:
        logger.debug("The raid could not be cancelled", exc_info=True)
        if getattr(exc, "status", 0) == 404:
            return False, "The raid has already gone through."
        return False, _explain(exc)
