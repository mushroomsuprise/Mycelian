# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Send something from a feature to overlays, connectors or chat.

A feature must keep working when the overlay server, connectors or the chatbot isn't running
or fails, so nothing here raises: a problem goes to the debug log. The modules are imported
when needed, because they import the features themselves.
"""

from __future__ import annotations

import logging
from typing import Any, Callable, Dict, Iterable, List, Optional, Union

logger = logging.getLogger(__name__)

CHATS = ("twitch", "youtube", "kick")  # chats the chatbot can post in


def send_to_overlays(event: str, payload: Union[Any, Callable[[], Any]]) -> bool:
    """Send *event* to every open overlay. False when the server isn't running or sending failed.

    *payload* may be a function; it is only called when there is a server to send to.
    """
    try:
        from . import web_engine

        engine = web_engine.web_engine_instance
        if engine is None:
            return False
        engine.safe_emit(event, payload() if callable(payload) else payload)
        return True
    except Exception:
        logger.debug("%s emit failed", event, exc_info=True)
        return False


def fire_connector(source: str, event_type: str, fields: Dict[str, Any]) -> None:
    """Fire a connector trigger. Nothing happens while connectors aren't running."""
    try:
        from .connector_integration import emit_event

        emit_event(source, event_type, fields)
    except Exception:
        logger.debug("%s connector event %s skipped", source, event_type, exc_info=True)


def say_in_chat(text: str, source: str, platforms: Optional[Iterable[str]] = None) -> None:
    """Send *text* to chat as the chatbot; *source* names the feature in the log.

    *platforms* says which chats: the one a viewer wrote in (:func:`chat_of`) for an answer, or
    :func:`live_chats` for something everyone should read. Those messages go out in order on the
    chatbot's own thread, so a slow platform holds nothing up. Without *platforms* it is Twitch.
    """
    if not text:
        return
    try:
        if platforms is None:
            from .chatbot import send_chatbot_message

            send_chatbot_message(text)
            return
        from .chatbot import enqueue_chatbot_dispatch

        targets = [p for p in CHATS if p in set(platforms)]
        if targets:
            enqueue_chatbot_dispatch(text, reply_targets=targets)
    except Exception:
        logger.debug("%s chat message failed", source, exc_info=True)


def chat_of(data: Any) -> str:
    """The chat a message or event came from. Twitch when it doesn't say."""
    data = data if isinstance(data, dict) else {}
    for key in ("platform", "source"):
        name = str(data.get(key) or "").strip().lower()
        if name in CHATS:
            return name
    return "twitch"


def viewer_key(data: Any) -> str:
    """One viewer of one chat: the plain id (or name) on Twitch, ``kick:<id>`` elsewhere.

    Every platform numbers its viewers itself, so the same id on two of them is two people.
    """
    data = data if isinstance(data, dict) else {}
    name = str(data.get("username") or data.get("display_name") or "").lower()
    ident = str(data.get("user_id") or data.get("userid") or name).strip()
    platform = chat_of(data)
    return ident if platform == "twitch" or not ident else f"{platform}:{ident}"


def can_post_in(platform: str, *, commands: bool = False) -> bool:
    """Whether the chatbot can post in *platform*'s chat (and, for *commands*, reads commands there)."""
    try:
        if platform == "kick":
            from .kick_service import get_kick_service

            kick = get_kick_service().load()
            return bool(kick.enabled and kick.signed_in() and (kick.chat_commands_enabled or not commands))
        if platform == "youtube":
            from . import youtube

            client = youtube.youtube_client
            return bool(client is not None and client.has_oauth_tokens()
                        and (getattr(client.youtube_data, "chat_commands_enabled", False) or not commands))
        from . import twitch

        return bool(twitch.twitch_api and twitch.twitch_api.is_connected)
    except Exception:
        logger.debug("Could not check the %s chat", platform, exc_info=True)
        return False


def live_chats(*, commands: bool = False) -> List[str]:
    """The chats for a message no viewer asked for: every platform the stream is live on.

    Platforms the chatbot can't post in are left out, and with *commands* (a game viewers join by
    typing a command) also those whose chat doesn't run commands. While nothing is live: Twitch,
    or the platforms that are connected when Twitch isn't.
    """
    try:
        from .stream_sessions import get_stream_sessions

        live = list((get_stream_sessions().snapshot() or {}).get("live") or [])
    except Exception:
        live = []
    out = [p for p in CHATS if p in live and (p == "twitch" or can_post_in(p, commands=commands))]
    if out or can_post_in("twitch"):
        return out or ["twitch"]
    return [p for p in CHATS[1:] if can_post_in(p, commands=commands)] or ["twitch"]
