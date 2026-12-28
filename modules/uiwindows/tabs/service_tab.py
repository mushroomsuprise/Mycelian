# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Shared base of the simple service pages in Settings: a buffer of one settings dataclass,
fields bound to it, a status that refreshes while the page is open, and Save / Discard."""

from __future__ import annotations

import copy
import logging
from typing import Any, Dict, Optional

from ...notification_engine import notify
from ...ui_timer import layout_schedule
from .base import ServicePageTab
from .integration_ui import IntegrationPage, field, switch_row

logger = logging.getLogger(__name__)


class ServiceTab(ServicePageTab):
    name = ""  # the tab's label in ui_tab_registry
    key = ""  # brand key for the page (integration_ui.BRAND_COLORS)
    title = ""
    subtitle = ""
    icon: Optional[str] = None  # a Material icon when the service has no brand mark
    help_topic = ""
    help_tooltip = ""
    source = "app"  # notification source
    refresh_s = 2.0
    live_timers = ("_timer",)

    def __init__(self) -> None:
        self.buffer: Any = None
        self.dirty = False
        self.ui_elements: Dict[str, Any] = {}
        self._page: Optional[IntegrationPage] = None
        self._timer: Any = None

    # -- for each page to fill in ----------------------------------------------------------

    def read_settings(self) -> Any:
        """The saved settings (a dataclass instance)."""
        raise NotImplementedError

    def write_settings(self, settings: Any) -> bool:
        raise NotImplementedError

    def settings_unread(self) -> bool:
        """True while the saved settings couldn't be read (``StoredState.stored_unread``)."""
        return False

    def problem(self, settings: Any) -> str:
        """Why these settings can't be saved ("" when they can)."""
        return ""

    def build_body(self, page: IntegrationPage) -> None:
        raise NotImplementedError

    def show_status(self) -> None:
        """Bring pills, cards and lists up to date."""

    def after_reload(self) -> None:
        """The fields were just filled from the saved settings again."""

    # -- lifecycle -------------------------------------------------------------------------

    def on_enter(self) -> None:
        self._set_live(True)
        layout_schedule(0.05, self.refresh_status, once=True)

    def build(self, parent_container) -> None:
        self.buffer = copy.deepcopy(self.read_settings())
        self._note_shown(self.settings_unread())
        self.dirty = False
        self._page = IntegrationPage(
            parent_container, self.key, self.title, self.subtitle, on_save=self.save, on_discard=self.discard,
            is_dirty=self.has_unsaved_changes, help_topic=self.help_topic, help_tooltip=self.help_tooltip, icon=self.icon,
        )
        self.build_body(self._page)
        self._timer = layout_schedule(self.refresh_s, self.refresh_status, active=True)
        self.refresh_status()

    def refresh_status(self) -> None:
        try:
            self.show_status()
        except Exception:
            logger.debug("%s status refresh failed", self.name, exc_info=True)

    # -- fields ----------------------------------------------------------------------------

    def set_value(self, key: str, value: Any) -> None:
        if getattr(self.buffer, key) != value:
            setattr(self.buffer, key, value)
            self.mark_changed()

    def mark_changed(self) -> None:
        self.dirty = True
        if self._page is not None:
            self._page.refresh_dirty()

    def text_field(self, key: str, label: str, **kwargs: Any) -> Any:
        el = field(label, value=getattr(self.buffer, key), on_change=lambda e: self.set_value(key, str(e.value or "").strip()), **kwargs)
        self.ui_elements[key] = el
        return el

    def port_field(self, key: str, label: str, default: int, **kwargs: Any) -> Any:
        def changed(e: Any) -> None:
            text = str(e.value or "").strip()
            self.set_value(key, int(text) if text.isdigit() else 0 if text else default)

        el = field(label, value=str(getattr(self.buffer, key)), placeholder=str(default), on_change=changed, **kwargs)
        self.ui_elements[key] = el
        return el

    def switch(self, key: str, title: str, sub: str) -> Any:
        el = switch_row(title, sub, bool(getattr(self.buffer, key)), lambda v: self.set_value(key, bool(v)))
        self.ui_elements[key] = el
        return el

    # -- save ------------------------------------------------------------------------------

    def save(self) -> None:
        if self._save_blocked(self.settings_unread(), self.discard):
            return
        problem = self.problem(self.buffer)
        if problem:
            notify(problem, type="warning", source=self.source, title=f"{self.title} settings not saved")
            return
        if self.write_settings(copy.deepcopy(self.buffer)):
            notify("", type="success", source=self.source, title=f"{self.title} settings saved")
            self.dirty = False
            if self._page is not None:
                self._page.refresh_dirty()
        else:
            notify("Try again; the details are in the log.", type="error", source=self.source,
                   title=f"Couldn't save the {self.title} settings")
        self.refresh_status()

    def discard(self) -> None:
        self.buffer = copy.deepcopy(self.read_settings())
        self._note_shown(self.settings_unread())
        for key, el in self.ui_elements.items():
            if hasattr(self.buffer, key) and hasattr(el, "value"):
                value = getattr(self.buffer, key)
                el.value = str(value) if isinstance(value, int) and not isinstance(value, bool) else value
        self.after_reload()
        self.dirty = False


def port_problem(port: Any) -> str:
    return "" if isinstance(port, int) and 1 <= port <= 65535 else "Use a port between 1 and 65535."
