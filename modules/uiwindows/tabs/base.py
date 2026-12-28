# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
from __future__ import annotations

import logging
from typing import Any, Protocol, Tuple

from ..unread_guard import UnreadGuard

logger = logging.getLogger(__name__)


class TabBase(Protocol):
    """Protocol for a settings tab component.

    Each tab is responsible for:
    - Building its own UI within the provided container
    - Buffering its own data and tracking a dirty flag
    - Saving/discarding changes independently
    - Managing any timers/resources on enter/exit
    """

    name: str
    dirty: bool

    def build(self, parent_container) -> None:
        """Build the tab UI inside parent_container."""

    def on_enter(self) -> None:
        """Called when the tab becomes active."""

    def on_exit(self) -> None:
        """Called when the tab is no longer active."""

    def save(self) -> None:
        """Persist buffered changes to the appropriate manager(s)."""

    def discard(self) -> None:
        """Reset buffer and UI from persisted state; clear dirty state."""


def event_text(e: Any) -> str:
    """The full text of an input's value event.

    ``e.args`` can be the text itself: taking ``args[0]`` then would keep only the first character.
    """
    value = getattr(e, "value", None)
    if value is not None and not isinstance(value, (list, tuple)):
        return str(value)
    args = getattr(e, "args", None)
    if isinstance(args, str):
        return args
    if isinstance(args, (list, tuple)) and len(args) > 0:
        return str(args[0])
    return ""


class ServicePageTab(UnreadGuard):
    """What the service pages in Settings share. Expects ``dirty``, ``_page`` and ``discard()``.

    A page with a new, simple service starts from ``service_tab.ServiceTab`` instead.
    """

    live_timers: Tuple[str, ...] = ("_status_timer",)  # attributes with timers that pause while hidden
    _str_from_value_event = staticmethod(event_text)

    def _set_live(self, live: bool) -> None:
        """Run the page's timers only while it shows, so a hidden page costs nothing."""
        for name in self.live_timers:
            timer = getattr(self, name)
            if timer is not None:
                timer.active = live
        if self._page is not None:
            self._page.set_active(live)

    def on_exit(self) -> None:
        self._set_live(False)

    def has_unsaved_changes(self) -> bool:
        """The dirty flag. The page's Save calls save() directly, so the Settings field
        snapshot (taken when the tab opened) goes stale after a save."""
        return bool(self.dirty)

    def _after_clear(self) -> None:
        """Show the cleared credentials: reload the fields from the (now blank) saved settings."""
        self.discard()
        refresh = getattr(self, "_refresh_status", None)
        if callable(refresh):
            refresh()

    def _cleanup_test(self) -> None:
        """Make the Test button usable again after a connection test."""
        try:
            self._test_in_progress = False
            if "test_button" in self.ui_elements:
                self.ui_elements["test_button"].set_text("Test")
                self.ui_elements["test_button"].enable()
        except Exception as e:
            logger.error(f"Error cleaning up {self.name} test: {str(e)}")
