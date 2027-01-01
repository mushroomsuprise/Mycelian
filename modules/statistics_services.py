# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Which services the statistics show: the ones that are set up and signed in.

A short outage doesn't count as "not connected", so cards never jump away during a stream. The data
of a service that isn't connected is kept and comes back with it.
"""

from __future__ import annotations

import logging
import time
from typing import Callable, Dict, FrozenSet, Iterable, List, Optional, Sequence, Tuple

logger = logging.getLogger(__name__)

NAMES: Dict[str, str] = {
    "twitch": "Twitch", "youtube": "YouTube", "kick": "Kick",
    "streamlabs": "Streamlabs", "streamelements": "StreamElements",
    "psn": "PlayStation", "steam": "Steam", "retro": "RetroAchievements",
}
CHAT = ("twitch", "youtube", "kick")
TIPS = ("youtube", "streamlabs", "streamelements")
GAMES = ("psn", "steam", "retro")
# What the ``platform`` of an event can be.
EVENT_PLATFORMS = ("twitch", "youtube", "kick", "streamlabs", "streamelements")
KEEP_S = 10.0


def _twitch() -> bool:
    from .connection_status_tracker import twitch_configured
    from .dataobjects import state_manager

    data = state_manager.get_twitch_data()
    return twitch_configured() and bool(getattr(data, "auth_token", "") or getattr(data, "refresh_token", ""))


def _youtube() -> bool:
    from .dataobjects import state_manager

    data = state_manager.get_youtube_data()
    return bool(getattr(data, "access_token", "") or getattr(data, "refresh_token", ""))


def _kick() -> bool:
    from .kick_service import get_kick_service

    settings = get_kick_service().settings
    return bool(settings.can_read() or (settings.enabled and settings.signed_in()))


def _retro() -> bool:
    from .retroapi import load_settings

    settings = load_settings()
    return bool(settings.username and settings.api_key)


def _tracked(key: str) -> Callable[[], bool]:
    def check() -> bool:
        from .connection_status_tracker import service_configured

        return service_configured(key)

    return check


_CHECKS: Dict[str, Callable[[], bool]] = {
    "twitch": _twitch, "youtube": _youtube, "kick": _kick, "retro": _retro,
    **{key: _tracked(key) for key in ("streamlabs", "streamelements", "psn", "steam")},
}
_known: Tuple[float, FrozenSet[str]] = (float("-inf"), frozenset())


def connected(clock: Callable[[], float] = time.monotonic) -> FrozenSet[str]:
    """Keys of the services that are set up and signed in (remembered for a few seconds)."""
    global _known
    at, found = _known
    if clock() - at < KEEP_S:
        return found
    ready = set()
    for key, check in _CHECKS.items():
        try:
            if check():
                ready.add(key)
        except Exception:
            logger.debug("%s could not be checked", key, exc_info=True)
    _known = (clock(), frozenset(ready))
    return _known[1]


def forget() -> None:
    """Look again next time."""
    global _known
    _known = (float("-inf"), frozenset())


def names(keys: Iterable[str]) -> List[str]:
    keys = set(keys)
    return [name for key, name in NAMES.items() if key in keys]


def left_out(have: Iterable[str], chosen: Optional[Sequence[str]] = None) -> Tuple[str, ...]:
    """Event platforms to leave out of a query, for :class:`~.statistics_insights.Insights`.

    Events of an unknown service ("", from before services were kept) stay, unless the user *chose*
    services without Twitch: nearly all of those events are Twitch's.
    """
    have = set(have)
    wanted = have & set(chosen) if chosen else have
    out = [p for p in EVENT_PLATFORMS if p not in wanted]
    if chosen and "twitch" not in wanted:
        out.append("")
    return tuple(out)
