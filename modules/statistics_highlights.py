# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Emotes, clips and categories for the highlights image and the stream report."""

from __future__ import annotations

import io
import logging
from collections import OrderedDict
from typing import Any, Dict, List, Optional, Sequence

import requests

from . import channel_history, statistics_services as services
from .clip_stats import ClipReader
from .emote_stats import EmoteReader
from .hub_safe_lock import HubSafeLock
from .statistics_insights import DateRange

logger = logging.getLogger(__name__)

TOP = 5
PICTURE_TIMEOUT_S = 5.0
MAX_PICTURE_BYTES = 2_000_000
_pictures: "OrderedDict[str, Optional[bytes]]" = OrderedDict()
_lock = HubSafeLock()


def picture(url: str) -> Any:
    """A small picture from the web as a PIL image, or None. Blocking; remembered until Mycelian closes."""
    if not url.startswith("https://"):
        return None
    with _lock:
        known, data = url in _pictures, _pictures.get(url)
    if not known:
        data = _download(url)
        with _lock:
            _pictures[url] = data
            while len(_pictures) > 100:
                _pictures.popitem(last=False)
    if not data:
        return None
    try:
        from PIL import Image

        with Image.open(io.BytesIO(data)) as image:
            return image.convert("RGBA")
    except Exception:
        logger.debug("An emote picture could not be read", exc_info=True)
        return None


def _download(url: str) -> Optional[bytes]:
    try:
        answer = requests.get(url, timeout=PICTURE_TIMEOUT_S)
        answer.raise_for_status()
        return answer.content if len(answer.content) <= MAX_PICTURE_BYTES else None
    except Exception as exc:
        logger.debug("An emote picture could not be loaded: %s", type(exc).__name__)
        return None


def top_emotes(manager: Any, rng: DateRange, have: Sequence[str], limit: int = TOP) -> List[Dict[str, Any]]:
    rows = EmoteReader(manager, rng, services.left_out(have)).top(limit)
    return [{"username": emote.name, "count": uses, "picture": emote.picture} for emote, uses in rows]


def categories(found: Sequence[channel_history.Category], limit: int = TOP) -> List[Dict[str, Any]]:
    from .statistics_cards_streams import duration

    return [{"username": c.name, "minutes": round(c.seconds / 60), "text": duration(c.seconds),
             # Whole hours where there is little room.
             "short": f"{round(c.seconds / 3600):,} h" if c.seconds >= 36000 else duration(c.seconds)} for c in found[:limit] if c.seconds >= 60]


def clips(manager: Any, rng: DateRange, have: Sequence[str], hidden: Sequence[str] = ()) -> Dict[str, Any]:
    """The most viewed clip and who made the most, for the highlights image. Empty parts are left out."""
    found: Dict[str, Any] = {}
    if "twitch" in have:
        reader = ClipReader(manager, rng)
        _keys, names = manager.viewers.keys_for(hidden)
        makers = sorted(reader.makers(hidden), key=lambda p: (-p["clips"], -p["views"]))
        # A hidden viewer's clip isn't named either.
        clip = next((c for c in reader.top(20) if c["by"].lower() not in names), None)
        if clip and clip["views"]:
            found["top_clip"] = {"title": clip["title"] or "Untitled clip", "username": clip["by"], "views": clip["views"]}
        if makers:
            found["top_clipper"] = {"username": makers[0]["username"], "clips": makers[0]["clips"]}
    return found


def with_pictures(emotes: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """The same rows with the emotes' pictures loaded, for an image."""
    return [{**e, "image": picture(str(e.get("picture") or ""))} for e in emotes]
