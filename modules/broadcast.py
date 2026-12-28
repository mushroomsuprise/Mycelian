# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Send something from a feature to overlays, connectors or chat.

A feature must keep working when the overlay server, connectors or the chatbot isn't running
or fails, so nothing here raises: a problem goes to the debug log. The modules are imported
when needed, because they import the features themselves.
"""

from __future__ import annotations

import logging
from typing import Any, Callable, Dict, Union

logger = logging.getLogger(__name__)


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


def say_in_chat(text: str, source: str) -> None:
    """Send *text* to chat as the chatbot; *source* names the feature in the log."""
    if not text:
        return
    try:
        from .chatbot import send_chatbot_message

        send_chatbot_message(text)
    except Exception:
        logger.debug("%s chat message failed", source, exc_info=True)
