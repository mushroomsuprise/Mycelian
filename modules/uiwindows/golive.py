# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""The Go Live window: the checklist to run before a stream.

Opened from the rocket button in the window header and from the command palette.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any, List

from nicegui import run, ui

from .. import golive_checks
from ..notification_engine import notify
from ..ui_buttons import outline_button, primary_button
from .tabs.integration_ui import list_box, list_empty, page_dialog, row_text_html

logger = logging.getLogger(__name__)

_ICONS = {golive_checks.OK: "check_circle", golive_checks.WARN: "warning", golive_checks.PROBLEM: "error"}
_WORDS = {golive_checks.OK: "OK", golive_checks.WARN: "Check this", golive_checks.PROBLEM: "Problem"}


def _gone(element: Any) -> bool:
    return element is None or bool(getattr(element, "is_deleted", False))


class GoLiveDialog:
    def __init__(self) -> None:
        self.dialog: Any = None
        self.page: Any = None
        self.list: Any = None
        self.checks: List[golive_checks.Check] = []
        self.busy = False

    def open(self) -> None:
        self.dialog, self.page = page_dialog("Go Live", "Check your setup before you stream", icon="rocket_launch", width=620,
                                             help_topic="go_live", help_tooltip="Go Live help")
        with self.page.wide(top=True), ui.element("div").classes("itg-sec"):
            self.list = list_box()
            with self.list:
                list_empty("Checking your services, OBS and Twitch…")
            with ui.element("div").classes("itg-actions-end"):
                outline_button("Check again", self.refresh, icon="refresh").props("dense").classes("px-3")
                primary_button("Send test alert", self.test_alert, icon="notifications_active").props("dense").classes("px-3")
        self.dialog.open()
        with self.list:
            ui.timer(0.05, self.refresh, once=True)

    async def refresh(self) -> None:
        if self.busy or _gone(self.list):
            return
        self.busy = True
        self.page.set_status([("busy", "Checking…")])
        try:
            self.checks = await run.io_bound(golive_checks.run_checks) or []
        finally:
            self.busy = False
        self.show_checks()

    def show_checks(self) -> None:
        if _gone(self.list):
            return
        wrong = sum(c.status != golive_checks.OK for c in self.checks)
        problem = any(c.status == golive_checks.PROBLEM for c in self.checks)
        self.page.set_status([("ok", "Ready to go live")] if not wrong else
                             [("error" if problem else "warn", f"{wrong} to look at")])
        self.list.clear()
        with self.list:
            for check in self.checks:
                with ui.element("div").classes(f"itg-li itg-check is-{check.status}"):
                    ui.html(f'<span class="itg-icon" role="img" aria-label="{_WORDS[check.status]}">{_ICONS[check.status]}</span>',
                            sanitize=False).classes("itg-check-icon")
                    ui.html(row_text_html(check.title, check.text), sanitize=False).classes("itg-li-text")
                    if check.fix:
                        outline_button(check.fix_label, lambda _e=None, c=check: self.fix(c)).props("dense no-wrap").classes("px-3")

    async def fix(self, check: golive_checks.Check) -> None:
        kind, _, arg = check.fix.partition(":")
        if kind == "settings":
            from ..help_system.contextual_help import navigate_to_settings_subtab

            self.dialog.close()
            navigate_to_settings_subtab(arg)
            return
        try:
            ok = await run.io_bound(golive_checks.apply_fix, check.fix)
        except Exception:
            logger.warning("Go-live fix %s failed", check.fix, exc_info=True)
            ok = False
        if not ok:
            notify("Try it in OBS or Mycelian by hand.", type="error", source="app", title=f"“{check.fix_label}” didn't work")
        elif kind == "refresh":
            await asyncio.sleep(2.0)  # the pages need a moment to load and report in
        await self.refresh()

    async def test_alert(self) -> None:
        ok = await golive_checks.send_test_alert()
        notify("It plays your Follow alert. Look and listen in OBS." if ok else "Set up a Follow alert in the Alerts tab first.",
               type="info" if ok else "warning", source="alerts",
               title="Test alert sent" if ok else "No test alert was sent")


def open_golive() -> GoLiveDialog:
    window = GoLiveDialog()
    window.open()
    return window
