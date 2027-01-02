# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Emotes used in chat: who used which one, when and how often.

Twitch marks its own emotes in a message, Kick writes them as ``[emote:ID:NAME]`` and YouTube as
``:name:``. 7TV, BetterTTV and FrankerFaceZ emotes are plain words, recognized with the lists in
``emote_catalog``. Emoji are counted too, as a service of their own.
"""

from __future__ import annotations

import re
import sqlite3
from collections import Counter
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from . import statistics_store as store
from .emote_catalog import Emote, EmoteCatalog, get_catalog, picture
from .statistics_insights import bucket_expression, bucket_for, bucket_keys, bucket_label
from .viewer_directory import top_viewers, without_platforms, without_viewers

TABLES = (
    "CREATE TABLE IF NOT EXISTS emotes (id INTEGER PRIMARY KEY, service TEXT NOT NULL, emote_id TEXT NOT NULL, "
    "name TEXT NOT NULL, UNIQUE (service, emote_id))",
    # One row per message and emote. "emote" is emotes.id, "viewer" is viewers.id.
    "CREATE TABLE IF NOT EXISTS emote_uses (timestamp REAL NOT NULL, emote INTEGER NOT NULL, viewer INTEGER NOT NULL, "
    "platform TEXT NOT NULL, uses INTEGER NOT NULL)",
    "CREATE INDEX IF NOT EXISTS idx_emote_uses_time ON emote_uses(timestamp, emote, viewer, platform, uses)",
    "CREATE INDEX IF NOT EXISTS idx_emote_uses_viewer ON emote_uses(viewer, timestamp)",
    "CREATE INDEX IF NOT EXISTS idx_emote_uses_emote ON emote_uses(emote, timestamp)",
)

SERVICE_NAMES = {"twitch": "Twitch", "7tv": "7TV", "bttv": "BetterTTV", "ffz": "FrankerFaceZ", "kick": "Kick",
                 "youtube": "YouTube", "emoji": "Emoji"}
# Where each service's emotes can be used.
SERVICE_NEEDS: Dict[str, Tuple[str, ...]] = {
    "twitch": ("twitch",), "7tv": ("twitch", "kick", "youtube"), "bttv": ("twitch",), "ffz": ("twitch",),
    "kick": ("kick",), "youtube": ("youtube",), "emoji": ("twitch", "kick", "youtube"),
}

_KICK = re.compile(r"\[emote:(\d+):([^\]\s]*)\]")
_YOUTUBE = re.compile(r":(?=[^:\s]*[A-Za-z])([A-Za-z0-9_\-]{2,64}):")
_PICTO = "[\U0001F000-\U0001F1E5\U0001F200-\U0001F3FA\U0001F400-\U0001FAFF\u2600-\u27BF\u2B05-\u2B07\u2B1B\u2B1C\u2B50\u2B55\u231A\u231B\u23E9-\u23F3\u23F8-\u23FA]"
_EMOJI_PART = _PICTO + "[\U0001F3FB-\U0001F3FF]?\uFE0F?"
_EMOJI = re.compile(f"[\U0001F1E6-\U0001F1FF]{{2}}|[0-9#*]\uFE0F?\u20E3|{_EMOJI_PART}(?:\u200D{_EMOJI_PART})*")


def split_marked(platform: str, text: str, fragments: Sequence[Dict[str, Any]]) -> Tuple[Counter, str]:
    """(emotes the service marked itself, the rest of the message)."""
    found: Counter = Counter()
    plain = text
    if platform == "twitch" and fragments:
        words = []
        for part in fragments:
            if part.get("type") == "emote" and part.get("emote_id"):
                name = str(part.get("emote_name") or part.get("text") or "")
                found[Emote("twitch", str(part["emote_id"]), name)] += 1
            elif part.get("type") == "text":
                words.append(str(part.get("text") or ""))
        plain = " ".join(words)
    elif platform == "kick":
        for emote_id, name in _KICK.findall(text):
            found[Emote("kick", emote_id, name or emote_id)] += 1
        plain = _KICK.sub(" ", text)
    elif platform == "youtube":
        for name in _YOUTUBE.findall(text):
            found[Emote("youtube", name, name)] += 1
        plain = _YOUTUBE.sub(" ", text)
    return found, plain


def find(platform: str, text: str, fragments: Sequence[Dict[str, Any]], catalog: EmoteCatalog) -> Counter:
    """How often each :class:`Emote` is in a message."""
    found, plain = split_marked(platform, text, fragments)
    for word in plain.split():
        emote = catalog.find(word, platform)
        if emote is not None:
            found[emote._replace(picture="")] += 1
    if not plain.isascii():
        for emoji in _EMOJI.findall(plain):
            emoji = emoji.replace("\uFE0F", "")
            found[Emote("emoji", emoji, emoji)] += 1
    return found


def count(manager: Any, messages: Iterable[Any]) -> None:
    catalog = get_catalog()
    found = [(m, emotes) for m in messages if (emotes := find(m.platform, m.text, m.fragments, catalog))]
    if found:
        store.write(manager, lambda conn: _save(conn, found))


def _save(conn: sqlite3.Connection, found: List[Tuple[Any, Counter]]) -> None:
    keys: Dict[Tuple[str, str], int] = {}
    for emote in {e for _m, emotes in found for e in emotes}:
        conn.execute("INSERT INTO emotes (service, emote_id, name) VALUES (?, ?, ?) "
                     "ON CONFLICT (service, emote_id) DO UPDATE SET name = excluded.name WHERE name != excluded.name",
                     (emote.service, emote.id, emote.name))
        keys[emote[:2]] = conn.execute("SELECT id FROM emotes WHERE service = ? AND emote_id = ?", emote[:2]).fetchone()[0]
    conn.executemany("INSERT INTO emote_uses (timestamp, emote, viewer, platform, uses) VALUES (?, ?, ?, ?, ?)",
                     [(m.when, keys[e[:2]], m.viewer, m.platform, n) for m, emotes in found for e, n in emotes.items()])


# ----- reading ------------------------------------------------------------------------------


class EmoteReader:
    """Queries over one date range. *service*: only that service's emotes; "" is all except emoji."""

    def __init__(self, manager: Any, rng: Any, without: Sequence[str] = (), service: str = "", once_per_message: bool = False) -> None:
        self.manager = manager
        self.rng = rng
        self.value = "COUNT(*)" if once_per_message else "SUM(uses)"
        platforms, params = without_platforms(without)
        kind, kind_params = ("service = ?", [service]) if service else ("service != 'emoji'", [])
        self._where = f"timestamp >= ? AND timestamp <= ?{platforms} AND emote IN (SELECT id FROM emotes WHERE {kind})"
        self._params = [rng.start_ts, rng.end_ts, *params, *kind_params]

    def _read(self, sql: str, *more: Any) -> List[Tuple[Any, ...]]:
        return store.read(self.manager, sql, [*self._params, *more])

    def top(self, limit: int) -> List[Tuple[Emote, int]]:
        rows = self._read(
            "SELECT e.service, e.emote_id, e.name, g.n FROM "
            f"(SELECT emote, {self.value} AS n FROM emote_uses WHERE {self._where} GROUP BY emote) g "
            "JOIN emotes e ON e.id = g.emote ORDER BY g.n DESC, e.name LIMIT ?", limit)
        return [(Emote(s, i, n, picture(s, i)), int(uses)) for s, i, n, uses in rows]

    def by_service(self) -> List[Tuple[str, int]]:
        rows = self._read(
            "SELECT e.service, SUM(g.n) FROM "
            f"(SELECT emote, {self.value} AS n FROM emote_uses WHERE {self._where} GROUP BY emote) g "
            "JOIN emotes e ON e.id = g.emote GROUP BY e.service ORDER BY 2 DESC")
        return [(str(s), int(n)) for s, n in rows]

    def totals(self) -> Tuple[int, int, int]:
        """(uses, different emotes, viewers who used one)."""
        rows = self._read(
            f"SELECT {self.value}, COUNT(DISTINCT emote), COUNT(DISTINCT COALESCE(v.canon, u.viewer)) FROM "
            f"(SELECT emote, viewer, uses FROM emote_uses WHERE {self._where}) u LEFT JOIN viewers v ON v.id = u.viewer")
        return tuple(int(v or 0) for v in rows[0]) if rows else (0, 0, 0)

    def people(self, limit: int, hidden: Sequence[str] = (), different: bool = False) -> List[Dict[str, Any]]:
        """Viewers by emotes used, or by how many *different* ones they used."""
        keep, excluded = without_viewers(self.manager.viewers, hidden)
        if different:
            # Counted per person: two combined viewers may have used the same emote.
            inner = f"SELECT DISTINCT viewer, emote AS value FROM emote_uses WHERE {self._where}"
            sql = top_viewers(inner, "COUNT(DISTINCT g.value)")
        else:
            sql = top_viewers(f"SELECT viewer, {self.value} AS value FROM emote_uses WHERE {self._where} GROUP BY viewer")
        rows = self._read(f"SELECT username, value FROM {sql} WHERE {keep} ORDER BY value DESC, username LIMIT ?", *excluded, limit)
        return [{"username": name, "value": int(value)} for name, value in rows]

    def over_time(self) -> Tuple[List[str], List[int]]:
        bucket = bucket_for(self.rng)
        keys = bucket_keys(self.rng, bucket)
        found = dict(self._read(
            f"SELECT {bucket_expression(bucket)} AS b, {self.value} FROM emote_uses WHERE {self._where} GROUP BY b"))
        return [bucket_label(k, bucket) for k in keys], [int(found.get(k) or 0) for k in keys]


def favorite(manager: Any, viewers: Sequence[int], rng: Any = None) -> Optional[Tuple[Emote, int]]:
    """The emote that one person (all their viewer keys) used most."""
    if not viewers:
        return None
    marks = ",".join("?" * len(viewers))
    clause, params = (" AND u.timestamp BETWEEN ? AND ?", [rng.start_ts, rng.end_ts]) if rng is not None else ("", [])
    rows = store.read(manager, "SELECT e.service, e.emote_id, e.name, SUM(u.uses) FROM emote_uses u JOIN emotes e ON e.id = u.emote "
                      f"WHERE u.viewer IN ({marks}){clause} AND e.service != 'emoji' GROUP BY u.emote ORDER BY 4 DESC LIMIT 1",
                      [*viewers, *params])
    if not rows:
        return None
    service, emote_id, name, uses = rows[0]
    return Emote(service, emote_id, name, picture(service, emote_id)), int(uses)


def unused(manager: Any, rng: Any, catalog: Optional[EmoteCatalog] = None) -> List[Tuple[Emote, Optional[float]]]:
    """The channel's own emotes nobody used in the range, with when each was last used. Never used ones first."""
    own = (catalog or get_catalog()).channel_emotes()
    last, used = {}, set()
    for service, emote_id, when, in_range in store.read(
            manager, "SELECT e.service, e.emote_id, MAX(u.timestamp), SUM(u.timestamp BETWEEN ? AND ?) "
                     "FROM emotes e JOIN emote_uses u ON u.emote = e.id GROUP BY e.id", (rng.start_ts, rng.end_ts)):
        last[(service, emote_id)] = when
        if in_range:
            used.add((service, emote_id))
    found = [(emote, last.get(emote[:2])) for emote in own if emote[:2] not in used]
    return sorted(found, key=lambda e: (e[1] or 0, e[0].name.lower()))
