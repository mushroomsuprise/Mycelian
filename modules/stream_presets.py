# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Stream presets: a saved Twitch title, category and tags, applied in one go.

A field left empty is not changed. Titles can use connector variables such as
``{global.day}``. Presets are saved at ``Twitch/StreamPresets`` and show up as quick actions
(tray, hotkeys, phone remote), in the command palette and as a connector action.
"""

from __future__ import annotations

import asyncio
import logging
import re
from typing import Any, Dict, List, Optional, Tuple

from .saved_items import Item, SavedItems

logger = logging.getLogger(__name__)

DB_PATH = "Twitch/StreamPresets"
QUICK_PREFIX = "preset:"
MAX_TITLE = 140
MAX_TAGS = 10
MAX_TAG = 25
TIMEOUT_S = 15.0

_TAG_BAD = re.compile(r"[\W_]+")


def clean_tags(raw: Any) -> List[str]:
    """Twitch tags: up to 10, letters and digits only, at most 25 characters, no repeats."""
    parts = raw if isinstance(raw, (list, tuple)) else re.split(r"[,\n]", str(raw or ""))
    out: List[str] = []
    for part in parts:
        tag = _TAG_BAD.sub("", str(part))[:MAX_TAG]
        if tag and tag.casefold() not in {t.casefold() for t in out}:
            out.append(tag)
    return out[:MAX_TAGS]


def clean_preset(raw: Item) -> Optional[Item]:
    name = str(raw.get("name") or "").strip()[:60]
    if not name:
        return None
    category = str(raw.get("category") or "").strip()[:200]
    return {
        "name": name,
        # Variables make the saved text longer than the title it becomes.
        "title": str(raw.get("title") or "").strip()[:500],
        "category": category,
        "category_id": str(raw.get("category_id") or "") if category else "",
        "tags": clean_tags(raw.get("tags")),
    }


_store = SavedItems(DB_PATH, clean_preset)


def store() -> SavedItems:
    return _store


def options() -> Dict[str, str]:
    return {p["id"]: p["name"] for p in store().all()}


def summary(preset: Item) -> str:
    return " · ".join(p for p in (preset["title"], preset["category"], ", ".join(preset["tags"])) if p)


# ----- Twitch -----------------------------------------------------------------------------


async def find_category(name: str) -> Tuple[str, str]:
    """(category id, its exact name) for the best Twitch match."""
    from . import chatbot_lookups as cl

    rows = cl._rows(await cl._get("/search/categories", {"query": name, "first": "20"}))
    if not rows:
        raise cl.LookupFailure("not_found", f"Twitch has no category called {name}")
    best = next((r for r in rows if str(r.get("name") or "").casefold() == name.casefold()), rows[0])
    return str(best.get("id") or ""), str(best.get("name") or name)


async def current() -> Dict[str, Any]:
    """The channel's title, category and tags right now (works while offline too)."""
    from . import chatbot_lookups as cl

    rows = cl._rows(await cl._get("/channels", {"broadcaster_id": cl.broadcaster_id()}))
    row = rows[0] if rows else {}
    return {
        "title": str(row.get("title") or ""),
        "category": str(row.get("game_name") or ""),
        "category_id": str(row.get("game_id") or ""),
        "tags": clean_tags(row.get("tags") or []),
    }


async def apply(preset: Item, title: Optional[str] = None) -> Dict[str, str]:
    """Send *preset* to Twitch. *title* is its title with the variables filled in."""
    from . import chatbot_lookups as cl

    body: Dict[str, Any] = {}
    title = (render_title(preset["title"]) if title is None else title).strip()[:MAX_TITLE]
    if title:
        body["title"] = title
    category = preset["category"]
    if category:
        category_id = preset["category_id"]
        if not category_id:
            category_id, category = await find_category(category)
        body["game_id"] = category_id
    if preset["tags"]:
        body["tags"] = preset["tags"]
    if not body:
        raise cl.LookupFailure("no_text", "This preset is empty")
    await cl._patch_channel(body)
    return {"preset": preset["name"], "new_title": title, "new_game": category, "new_tags": ", ".join(preset["tags"])}


def render_title(title: str) -> str:
    if "{" not in title:
        return title
    from .connector_actions import _render_text

    return _render_text(title, {}, {})


def run(ref: str) -> Tuple[bool, str]:
    """Apply a preset by id or name and wait for Twitch (never call on the UI thread)."""
    preset = store().find(ref)
    if preset is None:
        return False, "That stream preset no longer exists"
    return run_preset(preset)


def run_preset(preset: Item) -> Tuple[bool, str]:
    from . import chatbot_lookups as cl

    async def work() -> Dict[str, str]:
        return await asyncio.wait_for(apply(preset), TIMEOUT_S)

    try:
        cl.run_blocking(work, TIMEOUT_S + 1)
    except cl.LookupFailure as exc:
        return False, exc.message
    except (asyncio.TimeoutError, TimeoutError):
        return False, "Twitch did not answer in time"
    return True, f"Stream preset “{preset['name']}” applied"
