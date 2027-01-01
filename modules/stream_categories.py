# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""The names and pictures of the categories (games) that statistics mention, by their ID.

A category keeps its ID when it's renamed, so numbers stay together under the newest name.
"""

from __future__ import annotations

import logging
from typing import Any, Dict, Iterable, List, Tuple

from . import statistics_store as store

logger = logging.getLogger(__name__)

TABLES = (
    "CREATE TABLE IF NOT EXISTS categories (platform TEXT NOT NULL, category_id TEXT NOT NULL, name TEXT NOT NULL, "
    "picture TEXT NOT NULL DEFAULT '', PRIMARY KEY (platform, category_id))",
)
PER_CALL = 100


def learn(manager: Any, platform: str, found: Iterable[Tuple[str, str, str]]) -> None:
    """Keep (ID, name, picture) of categories. An empty picture doesn't replace a known one."""
    rows = [(platform, str(i), str(n), str(p or "")) for i, n, p in found if i and n]
    if rows:
        store.write(manager, lambda conn: conn.executemany(
            "INSERT INTO categories (platform, category_id, name, picture) VALUES (?, ?, ?, ?) "
            "ON CONFLICT (platform, category_id) DO UPDATE SET name = excluded.name, "
            "picture = CASE WHEN excluded.picture = '' THEN picture ELSE excluded.picture END", rows))


def box_art(url: Any) -> str:
    """Twitch's picture address with a size filled in."""
    return str(url or "").replace("{width}", "104").replace("{height}", "144")


def _unknown_sql() -> str:
    return ("SELECT DISTINCT game FROM clips WHERE game != '' AND NOT EXISTS (SELECT 1 FROM categories c "
            "WHERE c.platform = 'twitch' AND c.category_id = game AND c.picture != '')")


def look_up(context: Any) -> bool:
    """Ask Twitch for the names of categories that are only known by their ID. False when it can't answer now."""
    from . import statistics_jobs

    unknown: List[str] = [str(r[0]) for r in store.read(context.manager, _unknown_sql())]
    for at in range(0, len(unknown), PER_CALL):
        batch = unknown[at:at + PER_CALL]
        answer = statistics_jobs.helix("/games", [("id", i) for i in batch])
        if answer is None:
            return False
        found: Dict[str, Dict[str, Any]] = {str(r.get("id")): r for r in statistics_jobs.rows(answer)}
        learn(context.manager, "twitch", [(i, r.get("name") or "", box_art(r.get("box_art_url"))) for i, r in found.items()])
        if context.pause(0.2):
            return True
    return True
