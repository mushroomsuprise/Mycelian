# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""The 7TV, BetterTTV and FrankerFaceZ emotes of the channel, to recognize them in chat.

Those emotes are plain words in a message, so their public lists are needed to tell them apart. The
lists are kept on disk: statistics work right after the start and while a service is down. The
order in which a name is looked up is the same as in the chat overlay (``templates/chat.html``).
"""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path
from typing import Any, Callable, Dict, List, NamedTuple, Optional, Tuple

import requests

from . import statistics_services as services
from .hub_safe_lock import HubSafeLock
from .json_file import read_json_file
from .path_utils import get_data_path

logger = logging.getLogger(__name__)

LIVE_S = 1800.0
IDLE_S = 6 * 3600.0
TIMEOUT_S = 15.0
CHANNEL_TWITCH = "twitch_channel"


class Emote(NamedTuple):
    service: str  # twitch, 7tv, bttv, ffz, kick, youtube or emoji
    id: str
    name: str
    picture: str = ""
    over: bool = False  # drawn on top of the emote before it (7TV's zero-width emotes)


def picture(service: str, emote_id: str) -> str:
    return {
        "twitch": f"https://static-cdn.jtvnw.net/emoticons/v2/{emote_id}/default/dark/2.0",
        "7tv": f"https://cdn.7tv.app/emote/{emote_id}/2x.webp",
        "bttv": f"https://cdn.betterttv.net/emote/{emote_id}/2x",
        "ffz": f"https://cdn.frankerfacez.com/emote/{emote_id}/2",
        "kick": f"https://files.kick.com/emotes/{emote_id}/fullsize",
    }.get(service, "")


def _dicts(value: Any) -> List[Dict[str, Any]]:
    return [v for v in value if isinstance(v, dict)] if isinstance(value, list) else []


def _seventv_over(emote: Dict[str, Any]) -> bool:
    """The zero-width flag, read like the chat overlay does."""
    data = emote.get("data")
    flags = data.get("flags") if isinstance(data, dict) and data.get("flags") is not None else emote.get("flags")
    return isinstance(flags, int) and bool(flags & 256)


def _seventv_set(data: Any) -> List[Tuple[Any, ...]]:
    return [(e.get("id"), e.get("name"), *([True] if _seventv_over(e) else [])) for e in _dicts(data.get("emotes"))]


def _seventv_user(data: Any) -> List[Tuple[Any, ...]]:
    return _seventv_set(data.get("emote_set") or {})


def _bttv_global(data: Any) -> List[Tuple[Any, Any]]:
    return [(e.get("id"), e.get("code")) for e in _dicts(data)]


def _bttv_user(data: Any) -> List[Tuple[Any, Any]]:
    return _bttv_global(data.get("channelEmotes")) + _bttv_global(data.get("sharedEmotes"))


def _ffz_global(data: Any) -> List[Tuple[Any, Any]]:
    sets = data.get("sets") or {}
    return [(e.get("id"), e.get("name")) for key in data.get("default_sets") or [] for e in _dicts((sets.get(str(key)) or {}).get("emoticons"))]


def _ffz_room(data: Any) -> List[Tuple[Any, Any]]:
    wanted = str((data.get("room") or {}).get("set"))
    return [(e.get("id"), e.get("name")) for e in _dicts(((data.get("sets") or {}).get(wanted) or {}).get("emoticons"))]


# (list, service, address, reader). A name in a later list wins. "{id}" is the Twitch channel.
# A reader gives (id, name) rows, with a third True for an emote drawn over the one before it.
SOURCES: Tuple[Tuple[str, str, str, Callable[[Any], List[Tuple[Any, ...]]]], ...] = (
    ("ffz_channel", "ffz", "https://api.frankerfacez.com/v1/room/id/{id}", _ffz_room),
    ("ffz_global", "ffz", "https://api.frankerfacez.com/v1/set/global", _ffz_global),
    ("7tv_channel", "7tv", "https://7tv.io/v3/users/twitch/{id}", _seventv_user),
    ("7tv_global", "7tv", "https://7tv.io/v3/emote-sets/global", _seventv_set),
    ("bttv_channel", "bttv", "https://api.betterttv.net/3/cached/users/twitch/{id}", _bttv_user),
    ("bttv_global", "bttv", "https://api.betterttv.net/3/cached/emotes/global", _bttv_global),
)
_SERVICE = {key: service for key, service, _url, _read in SOURCES}


class EmoteCatalog:
    def __init__(self, path: Optional[Path] = None) -> None:
        self._path = path
        self._lock = HubSafeLock()
        self._channel = ""
        self._lists: Dict[str, List[Tuple[str, str]]] = {}
        self._over: Dict[str, List[str]] = {}  # list: ids of its zero-width emotes
        self._words: Dict[str, Emote] = {}
        self._seventv: Dict[str, Emote] = {}
        self._loaded = False

    def find(self, word: str, platform: str) -> Optional[Emote]:
        """The emote a word in chat stands for. BetterTTV and FrankerFaceZ only count on Twitch."""
        return (self._words if platform == "twitch" else self._seventv).get(word)

    def channel_emotes(self) -> List[Emote]:
        """The channel's own emotes of every service, for finding the unused ones."""
        with self._lock:
            lists = [(key, list(rows)) for key, rows in self._lists.items() if key.endswith("_channel")]
        return [self._emote(key, *row) for key, rows in lists for row in rows]

    @staticmethod
    def _emote(key: str, emote_id: str, name: str) -> Emote:
        service = _SERVICE.get(key, "twitch")
        return Emote(service, emote_id, name, picture(service, emote_id))

    def _rebuild(self) -> None:
        words: Dict[str, Emote] = {}
        seventv: Dict[str, Emote] = {}
        for key, service, _url, _read in SOURCES:
            over = set(self._over.get(key) or ())
            for row in self._lists.get(key) or []:
                emote = self._emote(key, *row)._replace(over=row[0] in over)
                words[emote.name] = emote
                if service == "7tv":
                    seventv[emote.name] = emote
        self._words, self._seventv = words, seventv

    def set_list(self, key: str, rows: List[Tuple[Any, ...]]) -> None:
        with self._lock:
            self._lists[key] = [(str(i), str(n)) for i, n, *_over in rows if i and n and not any(c.isspace() for c in str(n))]
            self._over[key] = [str(row[0]) for row in rows if len(row) > 2 and row[2]]
            self._rebuild()

    def use_channel(self, channel: str) -> None:
        """Another Twitch account signed in: its emotes replace the old ones."""
        with self._lock:
            if channel == self._channel:
                return
            self._channel = channel
            for key in [k for k in self._lists if k.endswith("_channel")]:
                del self._lists[key]
                self._over.pop(key, None)
            self._rebuild()

    # ----- disk -----

    def _file(self) -> Path:
        return self._path or Path(get_data_path("data/emote_lists.json"))

    def load(self) -> None:
        if self._loaded:
            return
        self._loaded = True
        try:
            raw = read_json_file(self._file())
            lists = {str(k): [(str(i), str(n)) for i, n in rows] for k, rows in raw["lists"].items()}
            channel = str(raw["channel"])
            over = {str(k): [str(i) for i in ids] for k, ids in (raw.get("over") or {}).items()}  # not in older files
        except FileNotFoundError:
            return
        except Exception:
            logger.debug("The saved emote lists could not be read", exc_info=True)
            return
        with self._lock:
            self._channel, self._lists, self._over = channel, lists, over
            self._rebuild()

    def save(self) -> None:
        with self._lock:
            raw = {"channel": self._channel, "lists": {k: list(rows) for k, rows in self._lists.items()},
                   "over": {k: list(ids) for k, ids in self._over.items() if ids}}
        path = self._file()
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(".tmp")
            tmp.write_text(json.dumps(raw, separators=(",", ":"), ensure_ascii=False), encoding="utf-8")
            os.replace(tmp, path)
        except OSError:
            logger.debug("The emote lists could not be saved", exc_info=True)


def fetch(url: str, read: Callable[[Any], List[Tuple[Any, ...]]]) -> Optional[List[Tuple[Any, ...]]]:
    """A service's list. [] when the channel has no account there, None when it can't be read now."""
    try:
        answer = requests.get(url, timeout=TIMEOUT_S)
        if answer.status_code == 404:
            return []
        answer.raise_for_status()
        return read(answer.json())
    except Exception as exc:
        logger.debug("The emote list %s could not be read: %s", url.split("/")[2], exc)
        return None


_catalog = EmoteCatalog()


def get_catalog() -> EmoteCatalog:
    return _catalog


def run(context: Any) -> Optional[float]:
    """Keep the lists up to date (a job of ``statistics_jobs``)."""
    from . import chatbot_lookups, statistics_jobs
    from .stream_sessions import get_stream_sessions

    catalog = get_catalog()
    catalog.load()
    if not services.connected() & set(services.CHAT):
        return None
    channel = chatbot_lookups.broadcaster_id() if statistics_jobs.twitch_ready() else ""
    if channel:
        catalog.use_channel(channel)
    missing = False
    for key, _service, url, read in SOURCES:
        if "{id}" in url and not channel:
            missing = missing or "twitch" in services.connected()
            continue
        rows = fetch(url.format(id=channel), read)
        if rows is not None:
            catalog.set_list(key, rows)
        missing = missing or rows is None
        if context.pause(0.2):
            return None
    if channel:
        own = statistics_jobs.helix("/chat/emotes", {"broadcaster_id": channel})
        if own is not None:
            catalog.set_list(CHANNEL_TWITCH, [(e.get("id"), e.get("name")) for e in statistics_jobs.rows(own)])
    catalog.save()
    if missing:
        return 300.0
    return LIVE_S if get_stream_sessions().is_live() else IDLE_S
