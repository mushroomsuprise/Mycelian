# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Shared base of the Chatbot window's tabs that show live data (Ads, Games, Giveaways, Polls,
Predictions, Q&A, Queue, Songs): the scrolling page and the timer that refreshes it.

A tab's own module starts the timer and decides what a tick redraws; this base only stops it.
"""

from __future__ import annotations

import logging
from typing import Any, Dict, Optional

from nicegui import ui

from .unread_guard import UnreadGuard

logger = logging.getLogger(__name__)


class ChatbotPanel(UnreadGuard):
    def __init__(self) -> None:
        self.root: Optional[ui.element] = None
        self._timer: Any = None
        self._seen: Dict[str, str] = {}  # what _set_html last showed, per key

    def _build_root(self, container: ui.element) -> None:
        """Empty *container* and put the scrolling page (``self.root``) in it."""
        container.clear()
        with container:
            with ui.scroll_area().classes("w-full grow"), ui.element("div").classes("cnx w-full"):
                self.root = ui.element("div").classes("gp-wrap w-full")

    def _stop_timer(self) -> None:
        if self._timer is not None:
            try:
                self._timer.cancel()
            except Exception:
                pass
            self._timer = None

    def _root_gone(self) -> bool:
        return self.root is None or self.root.is_deleted

    def _closed(self) -> bool:
        """For a tick: True when the page no longer exists. Stops the timer then."""
        if not self._root_gone():
            return False
        self._stop_timer()
        return True

    def _set_html(self, element: Optional[ui.html], key: str, markup: str) -> None:
        """Update *element* only when its content changed since the last call with this *key*."""
        if element is None or element.is_deleted or self._seen.get(key) == markup:
            return
        self._seen[key] = markup
        element.set_content(markup)

    def _open_twitch_settings(self) -> None:
        try:
            from ..help_system.contextual_help import navigate_to_settings_subtab

            navigate_to_settings_subtab("Twitch", main_tab="Settings")
        except Exception:
            logger.debug("Could not open Settings → Twitch", exc_info=True)
