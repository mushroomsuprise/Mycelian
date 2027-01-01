# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Everything counted from what people write in chat (Twitch, Kick and YouTube).

The services hand over each message that passed moderation with
``StatisticsManager.note_chat_message``. It waits here for a moment, in memory only, until the
background thread counts it. Messages are never stored.
"""

from __future__ import annotations

import logging
from collections import deque
from dataclasses import dataclass
from typing import Any, Deque, Dict, List, Optional, Tuple

from . import chat_words, emote_stats

logger = logging.getLogger(__name__)

EVERY_S = 2.0
MAX_WAITING = 20000


@dataclass(frozen=True)
class ChatMessage:
    viewer: int                                   # key in the viewer directory
    platform: str
    when: float
    text: str
    fragments: Tuple[Dict[str, Any], ...] = ()    # Twitch's parts of the message
    reply_to: Tuple[str, str] = ("", "")          # (user ID, name) of who it answers


_waiting: Deque[ChatMessage] = deque(maxlen=MAX_WAITING)
COUNTERS = (emote_stats.count, chat_words.count)


def add(message: ChatMessage) -> None:
    _waiting.append(message)


def take() -> List[ChatMessage]:
    out: List[ChatMessage] = []
    while True:
        try:
            out.append(_waiting.popleft())
        except IndexError:
            return out


def run(context: Any) -> Optional[float]:
    """Count the waiting messages (a job of ``statistics_jobs``)."""
    count(context.manager)
    return chat_words.tidy_daily(context.manager)


def count(manager: Any) -> None:
    messages = take()
    if not messages:
        return
    manager._flush_pending_events()  # the viewers they point at are stored first
    for counter in COUNTERS:
        try:
            counter(manager, messages)
        except Exception:
            logger.warning("Chat messages could not be counted by %s", counter.__module__, exc_info=True)
