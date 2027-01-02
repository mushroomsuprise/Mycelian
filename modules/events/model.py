# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""The one envelope every inbound platform event is wrapped in.

An :class:`Event` is one thing that happened on one platform (a chat message, a follow,
a donation ...). It gets a Mycelian ``event_id`` that is unique across restarts and sorts by
time, plus the platform's own id (``source_id``) used to drop duplicates.

During the move to the event bus, producers still build each sink's legacy payload
themselves and put it in :attr:`Event.payloads` under the sink's name, so every overlay,
alert, connector and chatbot payload stays exactly as it was (plus ``event_id``).
"""

from __future__ import annotations

import os
import time
from dataclasses import dataclass, field
from typing import Any, Dict

_CROCKFORD = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"


def new_event_id() -> str:
    """A 26-character ULID-style id: 48-bit millisecond time, then 80 random bits.

    Crockford base32, so ids sort by creation time (to the millisecond) and are safe in
    file names, URLs and socket payloads.
    """
    value = (int(time.time() * 1000) & ((1 << 48) - 1)) << 80
    value |= int.from_bytes(os.urandom(10), "big")
    out = []
    for _ in range(26):
        out.append(_CROCKFORD[value & 31])
        value >>= 5
    return "".join(reversed(out))


@dataclass
class Event:
    """One inbound event.

    Attributes:
        platform: twitch, kick, youtube, discord, streamlabs, streamelements ...
        kind: chat, follow, sub, resub, giftsub, bits, raid, host, donation, member,
            member_join, stream_online, stream_offline ...
        source_id: The platform's own id for this event. Empty means it is never deduped.
        raw_type: The platform's own event name (``channel.follow``, ``superChatEvent`` ...).
        fields: Extra normalized details. ``from_shared_chat`` marks a message from the other channel
            of a Twitch shared chat: only overlays and alerts get it (see ``bus.SHARED_CHAT_SINKS``).
        payloads: Prebuilt legacy payloads, keyed by sink name.
        blocked: Set by the moderation gate; only sinks that take blocked events run after it.
    """

    platform: str
    kind: str
    source_id: str = ""
    username: str = ""
    user_id: str = ""
    message: str = ""
    amount: float = 0.0
    currency: str = ""
    raw_type: str = ""
    fields: Dict[str, Any] = field(default_factory=dict)
    payloads: Dict[str, Any] = field(default_factory=dict)
    event_id: str = field(default_factory=new_event_id)
    received_at: float = field(default_factory=time.time)
    blocked: bool = False

    @property
    def dedup_key(self) -> str:
        source_id = str(self.source_id or "")
        return f"{self.platform}:{source_id}" if source_id else ""

    def stamp(self, payload: Dict[str, Any], *, platform: bool = False) -> Dict[str, Any]:
        """Add ``event_id`` (and ``platform`` when asked) without overwriting existing keys."""
        payload.setdefault("event_id", self.event_id)
        if platform:
            payload.setdefault("platform", self.platform)
        return payload
