# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Chat messages in pieces, with the emotes that only Mycelian knows: Kick, 7TV, BetterTTV, FrankerFaceZ.

Twitch marks its own emotes in a message. The others are plain words there, and Kick's are taken out
of the text before anyone reads it. ``with_parts`` adds ``emote_parts`` to a message for the overlays
(Chat box, Emote rain, Emote combo, Chat avatars)::

    [{"text": "so good "}, {"text": "KEKW", "url": "https://...", "service": "kick"}]

The texts together are the message. ``over`` marks an emote that is drawn on top of the one before it
(7TV calls these zero-width). A message without such emotes stays as it is.
"""

from __future__ import annotations

import logging
import re
from typing import Any, Dict, List, Optional

from .emote_catalog import EmoteCatalog, get_catalog, picture

logger = logging.getLogger(__name__)

Part = Dict[str, Any]

_KICK = re.compile(r"\[emote:(\d+):([^\]\s]+)\]")
_SPACES = re.compile(r"(\s+)")


def kick_text(content: Any) -> str:
    """Kick's text with a space between emotes in a row; they have none."""
    return re.sub(r"(?<=\])(?=\[emote:)", " ", str(content or ""))


def kick_parts(content: Any) -> List[Part]:
    """The pieces of a Kick message (``[emote:37226:KEKW]``); [] when it has no emotes."""
    text, parts, at = kick_text(content), [], 0
    for found in _KICK.finditer(text):
        if found.start() > at:
            parts.append({"text": text[at:found.start()]})
        emote_id, name = found.groups()
        parts.append({"text": name, "url": picture("kick", emote_id), "service": "kick"})
        at = found.end()
    if parts and at < len(text):
        parts.append({"text": text[at:]})
    return parts


def _twitch_parts(fragments: List[Any]) -> List[Part]:
    parts: List[Part] = []
    for piece in fragments:
        if not isinstance(piece, dict):
            continue
        text = str(piece.get("text") or piece.get("emote_name") or "")
        if piece.get("type") == "emote" and piece.get("emote_id"):
            parts.append({"text": text, "url": picture("twitch", str(piece["emote_id"])), "service": "twitch"})
        elif piece.get("type") == "gif" and piece.get("url"):
            parts.append({"text": text, "url": str(piece["url"]), "service": "gif"})
        elif text:
            parts.append({"text": text})
    return parts


def _words(text: str, platform: str, catalog: EmoteCatalog) -> List[Part]:
    """A piece of plain text, with the words that are emotes as pieces of their own."""
    parts: List[Part] = []
    plain = ""
    for word in _SPACES.split(text):
        emote = catalog.find(word, platform) if word else None
        if emote is None:
            plain += word
            continue
        if plain:
            parts.append({"text": plain})
            plain = ""
        parts.append({"text": word, "url": emote.picture, "service": emote.service, **({"over": True} if emote.over else {})})
    if plain:
        parts.append({"text": plain})
    return parts


def find_parts(message: Dict[str, Any], catalog: Optional[EmoteCatalog] = None) -> List[Part]:
    """``emote_parts`` for a chat message, [] when it has no emotes besides Twitch's own."""
    text = str(message.get("message") or "")
    if not text or message.get("type") == "event":
        return []
    platform = str(message.get("platform") or "twitch").lower()
    given, fragments = message.get("emote_parts"), message.get("fragments")
    if isinstance(given, list) and given:
        parts = given
    elif isinstance(fragments, list) and fragments:
        parts = _twitch_parts(fragments)
    elif message.get("emotes"):
        return []  # only positions are known: overlays read those themselves
    else:
        parts = [{"text": text}]
    catalog = catalog or get_catalog()
    out: List[Part] = []
    for part in parts:
        out.extend([part] if part.get("url") else _words(part["text"], platform, catalog))
    return out if any(p.get("service") not in (None, "twitch", "gif") for p in out) else []


def with_parts(message: Any) -> Any:
    """The message with ``emote_parts`` when it has any. Never fails: chat goes on without pictures."""
    if not isinstance(message, dict):
        return message
    try:
        parts = find_parts(message)
    except Exception as exc:
        logger.debug("The emotes in a chat message could not be found: %s", exc)
        return message
    return {**message, "emote_parts": parts} if parts else message
