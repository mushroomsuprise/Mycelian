# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""The list behind the Clips window: every clip of the channel, with favorites and what was watched.

The clips come from the statistics (``clip_stats.py`` keeps them up to date), so the window opens
without waiting for Twitch. Favorites and watched clips are Mycelian's own and stay in a table of
their own (``clip_marks``), because the clips themselves are written again with every reading.
"""

from __future__ import annotations

import logging
import os
import time
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, NamedTuple, Optional, Sequence, Set, Tuple

from . import clip_stats, statistics_store as store
from .coerce import bool_or

logger = logging.getLogger(__name__)

DAY = 86400.0
NEW_S = 14 * DAY  # a clip this young that wasn't watched gets the "New" mark
NO_CATEGORY = "No category"
PREFERENCES = "clip_player"

SORTS = {"views": "Most viewed", "new": "Newest", "old": "Oldest", "long": "Longest", "short": "Shortest", "title": "Title (A to Z)"}
PERIODS = {"all": "All time", "7": "Last 7 days", "30": "Last 30 days", "90": "Last 90 days", "365": "Last year"}
LENGTHS = {"": "Any length", "short": "Under 15 seconds", "medium": "15 to 30 seconds", "long": "Over 30 seconds"}
SPEEDS = (0.5, 1.0, 1.25, 1.5, 2.0)


@dataclass
class Clip:
    id: str
    title: str
    views: int = 0
    when: float = 0.0
    duration: float = 0.0
    category: str = NO_CATEGORY
    maker: str = ""  # the same for every clip of one person, also after a name change
    by: str = ""
    url: str = ""
    picture: str = ""
    favorite: bool = False
    watched: bool = False

    def is_new(self, now: float) -> bool:
        return not self.watched and now - self.when < NEW_S


@dataclass
class Library:
    clips: List[Clip] = field(default_factory=list)
    updated: float = 0.0  # when Twitch was asked last, also when it had no clips
    complete: bool = False  # all clips were read from Twitch at least once


@dataclass
class Filters:
    text: str = ""
    period: str = "all"  # a key of PERIODS, or a year like "y2025"
    categories: Set[str] = field(default_factory=set)
    makers: Set[str] = field(default_factory=set)
    length: str = ""
    favorites: bool = False
    unwatched: bool = False
    sort: str = "views"

    def active(self) -> bool:
        """Whether clips are left out. The order doesn't count."""
        return bool(self.text.strip() or self.period != "all" or self.categories or self.makers or self.length
                    or self.favorites or self.unwatched)

    def clear(self) -> None:
        self.__dict__.update(Filters(sort=self.sort).__dict__)


# ----- reading ------------------------------------------------------------------------------

_COLUMNS = ("SELECT k.id, k.title, k.views, k.timestamp, k.duration, COALESCE(c.name, ''), k.creator_id, k.creator, k.url, k.picture, "
            "COALESCE(m.favorite, 0), COALESCE(m.watched, 0) FROM clips k "
            "LEFT JOIN categories c ON c.platform = 'twitch' AND c.category_id = k.game "
            "LEFT JOIN clip_marks m ON m.id = k.id WHERE k.channel = ? ORDER BY k.timestamp DESC")


class Signature(NamedTuple):
    """Changes when Twitch was asked again."""

    clips: int = 0
    updated: float = 0.0
    complete: bool = False


def _channel(manager: Any) -> str:
    return str(store.state(manager, clip_stats.STATE).get("channel") or "")


def _clips(manager: Any, channel: str, limit: Optional[int] = None) -> List[Clip]:
    rows = store.read(manager, _COLUMNS + (" LIMIT ?" if limit else ""), (channel, limit) if limit else (channel,))
    makers: Dict[str, Tuple[str, str]] = {}
    found = []
    for clip, title, views, when, duration, category, creator_id, creator, url, picture, favorite, watched in rows:
        if creator_id not in makers:
            viewer = manager.viewers.by_id("twitch", creator_id) if creator_id else None
            makers[creator_id] = (f"v{viewer.key}", viewer.label) if viewer is not None else (creator_id or creator, creator)
        maker, by = makers[creator_id] if creator_id else (creator, creator)
        found.append(Clip(clip, title, int(views), float(when), float(duration), category or NO_CATEGORY, maker, by, url, picture,
                          bool(favorite), bool(watched)))
    return found


def load(manager: Any) -> Library:
    """Every clip, newest first. Blocking."""
    read = signature(manager)
    return Library(_clips(manager, _channel(manager)), read.updated, read.complete)


def signature(manager: Any) -> Signature:
    """Blocking."""
    state = store.state(manager, clip_stats.STATE)
    rows = store.read(manager, "SELECT COUNT(*), COALESCE(MAX(checked), 0) FROM clips WHERE channel = ?", (str(state.get("channel") or ""),))
    clips, newest = rows[0] if rows else (0, 0)
    complete = float(state.get("complete") or 0)
    return Signature(int(clips), max(float(newest), float(state.get("checked") or 0), complete), bool(complete))


def summary(manager: Any, newest: int = 3) -> Dict[str, Any]:
    """``{clips, unwatched, newest}`` for the Twitch page. Blocking."""
    channel = _channel(manager)
    rows = store.read(manager, "SELECT COUNT(*), COALESCE(SUM(m.watched IS NULL OR m.watched = 0), 0) FROM clips k "
                               "LEFT JOIN clip_marks m ON m.id = k.id WHERE k.channel = ?", (channel,))
    clips, unwatched = rows[0] if rows else (0, 0)
    return {"clips": int(clips), "unwatched": int(unwatched), "newest": _clips(manager, channel, newest)}


# ----- choosing -----------------------------------------------------------------------------


def _year(when: float) -> str:
    return f"y{datetime.fromtimestamp(when).year}"


def _in_period(clip: Clip, period: str, now: float) -> bool:
    if period.startswith("y"):
        return _year(clip.when) == period
    return period == "all" or clip.when >= now - int(period) * DAY


def _in_length(clip: Clip, length: str) -> bool:
    if length == "short":
        return clip.duration < 15
    if length == "medium":
        return 15 <= clip.duration <= 30
    return length != "long" or clip.duration > 30


_ORDER = {
    "views": lambda c: (-c.views, -c.when), "new": lambda c: -c.when, "old": lambda c: c.when,
    "long": lambda c: (-c.duration, -c.views), "short": lambda c: (c.duration, -c.views), "title": lambda c: (c.title.casefold(), -c.views),
}


def arrange(clips: Sequence[Clip], filters: Filters, now: Optional[float] = None) -> List[Clip]:
    """The clips that match *filters*, in their order."""
    now = time.time() if now is None else now
    words = filters.text.casefold().split()

    def fits(c: Clip) -> bool:
        if filters.favorites and not c.favorite or filters.unwatched and c.watched:
            return False
        if filters.categories and c.category not in filters.categories or filters.makers and c.maker not in filters.makers:
            return False
        if not _in_period(c, filters.period, now) or not _in_length(c, filters.length):
            return False
        if words:
            text = f"{c.title} {c.by} {c.category}".casefold()
            return all(w in text for w in words)
        return True

    return sorted(filter(fits, clips), key=_ORDER.get(filters.sort, _ORDER["views"]))


def categories(clips: Sequence[Clip]) -> List[Tuple[str, str, int]]:
    """(key, name, clips), the most used first."""
    return [(name, name, n) for name, n in sorted(Counter(c.category for c in clips).items(), key=lambda x: (-x[1], x[0].casefold()))]


def makers(clips: Sequence[Clip]) -> List[Tuple[str, str, int]]:
    """(key, name, clips) of everybody who made one, the busiest first."""
    names = {c.maker: c.by for c in clips}
    return [(key, names[key], n) for key, n in sorted(Counter(c.maker for c in clips).items(), key=lambda x: (-x[1], names[x[0]].casefold()))]


def periods(clips: Sequence[Clip]) -> Dict[str, str]:
    """The choices for the date: the usual ones, then every year that has clips."""
    years = sorted({_year(c.when) for c in clips}, reverse=True)
    return {**PERIODS, **{y: y[1:] for y in years}}


# ----- favorites, watched, and how the player was left ------------------------------------------


def _mark(manager: Any, clip: str, column: str, value: float) -> None:
    store.write(manager, lambda conn: conn.execute(
        f"INSERT INTO clip_marks (id, {column}) VALUES (?, ?) ON CONFLICT(id) DO UPDATE SET {column} = excluded.{column}", (clip, value)))


def set_favorite(manager: Any, clip: str, on: bool) -> None:
    _mark(manager, clip, "favorite", int(on))


def set_watched(manager: Any, clip: str) -> None:
    _mark(manager, clip, "watched", time.time())


def clean_preferences(raw: Any) -> Dict[str, Any]:
    """Volume (0 to 1), muted, speed and autoplay, whatever was saved."""
    raw = raw if isinstance(raw, dict) else {}

    def number(key: str, default: float) -> float:
        try:
            return float(raw.get(key, default))
        except (TypeError, ValueError):
            return default

    volume, speed = number("volume", 0.7), number("speed", 1.0)
    return {"volume": round(min(1.0, max(0.0, volume)), 2) if volume == volume else 0.7, "muted": bool_or(raw.get("muted"), False),
            "speed": speed if speed in SPEEDS else 1.0, "autoplay": bool_or(raw.get("autoplay"), True)}


def preferences(manager: Any) -> Dict[str, Any]:
    return clean_preferences(store.state(manager, PREFERENCES))


def save_preferences(manager: Any, value: Dict[str, Any]) -> None:
    store.save_state(manager, PREFERENCES, clean_preferences(value))


# ----- saving a video ---------------------------------------------------------------------------

CONNECT_S, READ_S = 10, 60
BIGGEST = 500 * 1024 * 1024


class SaveProblem(Exception):
    """Why a video couldn't be saved, in words for the user."""


def folder() -> Path:
    from .path_utils import get_data_path

    return Path(get_data_path(os.path.join("exports", "clips")))


def file_name(clip: Clip) -> str:
    """Date, title and the end of the clip's ID: readable, and never the same for two clips."""
    title = "".join(c if c.isalnum() or c in " _-" else " " for c in clip.title)
    title = " ".join(title.split())[:60].strip() or "Clip"
    tail = "".join(c for c in clip.id if c.isalnum())[-8:]
    return f"{datetime.fromtimestamp(clip.when):%Y-%m-%d} {title} ({tail}).mp4"


def save_video(clip: Clip) -> Path:
    """Download one of the channel's own clips. Blocking. Raises :class:`SaveProblem`."""
    import requests

    from . import twitch_overlay_data

    url = twitch_overlay_data.video_url(clip.id)
    if not url.startswith("https://"):
        raise SaveProblem("Twitch didn't give a link to this video. Try again in a minute, or open the clip on Twitch.")
    path = folder() / file_name(clip)
    part = path.with_suffix(".part")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with requests.get(url, stream=True, timeout=(CONNECT_S, READ_S)) as answer:
            answer.raise_for_status()
            size = 0
            with open(part, "wb") as out:
                for piece in answer.iter_content(256 * 1024):
                    size += len(piece)
                    if size > BIGGEST:
                        raise SaveProblem("This video is too large to save.")
                    out.write(piece)
            expected = answer.headers.get("Content-Length")
            if not size or expected and expected.isdigit() and not answer.headers.get("Content-Encoding") and int(expected) != size:
                raise SaveProblem("The download stopped early. Try again.")
        os.replace(part, path)
        return path
    except requests.RequestException as exc:
        logger.debug("Clip %s could not be downloaded: %s", clip.id, type(exc).__name__)
        raise SaveProblem("The video couldn't be downloaded. Check your internet connection and try again.") from exc
    except OSError as exc:
        raise SaveProblem("Check there's free space and the Mycelian data folder is writable, then try again.") from exc
    finally:
        try:
            part.unlink(missing_ok=True)
        except OSError:
            pass
