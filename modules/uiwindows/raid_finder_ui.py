# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""The raid finder window: live channels you follow, each with a Raid button.

Opened from the Activity Feed tab, the command palette and the stream report.
"""

from __future__ import annotations

import html
import logging
import time
import webbrowser
from typing import Any, Dict, Optional

from nicegui import run, ui

from .. import raid_finder, twitch_avatars
from ..notification_engine import nav_actions_settings, notify
from ..ui_buttons import outline_button, primary_button
from ..ui_form_controls import form_select
from ..ui_timer import run_on_ui_loop
from ..ui_tooltip import icon_label
from .tabs.integration_ui import field, fields, list_box, list_empty, page_dialog, row_text_html

logger = logging.getLogger(__name__)

SHOWN = 60  # rows drawn at once; search narrows the rest


def _gone(element: Any) -> bool:
    return element is None or bool(getattr(element, "is_deleted", False))


def _avatar(channel: raid_finder.Channel, pictures: Dict[str, str]) -> str:
    picture = pictures.get(channel.login, "")
    img = (f'<img src="{html.escape(picture)}" alt="" referrerpolicy="no-referrer" onerror="this.remove()" '
           'style="position:absolute;inset:0;width:100%;height:100%;object-fit:cover">' if picture.startswith("https://") else "")
    return ('<div style="position:relative;flex:0 0 auto;width:36px;height:36px;border-radius:50%;overflow:hidden;display:flex;'
            'align-items:center;justify-content:center;font-weight:700;color:var(--color-primary);background:var(--color-primary-light)">'
            f'{html.escape(channel.name[:1].upper())}{img}</div>')


class RaidFinder:
    def __init__(self) -> None:
        self.found: Optional[raid_finder.Found] = None
        self.sort = "size"
        self.text = ""
        self.busy = False
        self.raiding: Optional[raid_finder.Channel] = None
        self.raid_ends = 0.0
        self.dialog: Any = None
        self.page: Any = None
        self.list: Any = None
        self.banner: Any = None
        self.countdown: Any = None

    def open(self) -> None:
        self.dialog, self.page = page_dialog("Raid finder", "Live channels you follow", icon="groups_2", width=700,
                                             help_topic="raid_finder", help_tooltip="Raid finder help")
        with self.page.wide(top=True), ui.element("div").classes("itg-sec"):
            self.banner = ui.element("div").classes("w-full")
            with fields():
                search = field("Search", placeholder="Channel, category or title")
                search.on_value_change(lambda e: self._filter(text=str(e.value or "")))
                with ui.element("div").style("min-width:0"):
                    ui.html("Order", sanitize=False).classes("itg-field-label")
                    form_select(tooltip="Channels in your category always come first", options=raid_finder.SORTS, value=self.sort,
                                on_change=lambda e: self._filter(sort=str(e.value))).props("dense outlined").classes("w-full")
            self.list = list_box().style("max-height:52vh; overflow-y:auto")
            with self.list:
                list_empty("Looking for live channels…")
            with ui.element("div").classes("itg-actions-end"):
                outline_button("Refresh", self.refresh, icon="refresh").props("dense").classes("px-3")
        self.dialog.open()
        with self.list:
            ui.timer(0.05, self.refresh, once=True)
        with self.page.root:
            ui.timer(1.0, self._tick)

    def _filter(self, *, text: Optional[str] = None, sort: Optional[str] = None) -> None:
        self.text = self.text if text is None else text
        self.sort = sort or self.sort
        self.show()

    # ----- the list -----------------------------------------------------------------------

    async def refresh(self) -> None:
        if self.busy or _gone(self.list):
            return
        self.busy = True
        self.page.set_status([("busy", "Loading…")])
        problem = ""
        try:
            status = await run.io_bound(raid_finder.scope_status)
            if status == "missing":
                problem = "missing"
            elif status == "offline":
                problem = "Connect Twitch in Settings > Twitch first."
            else:
                self.found = await run.io_bound(raid_finder.find)
        except Exception as exc:
            logger.debug("The raid finder could not load", exc_info=True)
            problem = str(getattr(exc, "message", "") or exc) or "Twitch didn't answer."
        finally:
            self.busy = False
        if _gone(self.list):
            return
        if problem:
            self.page.set_status([("warn", "Not available")])
            self._show_problem(problem)
        else:
            self.show()

    def _show_problem(self, problem: str) -> None:
        self.list.clear()
        with self.list:
            if problem != "missing":
                list_empty(problem)
                return
            list_empty("Mycelian needs one more Twitch permission to see which channels you follow. "
                       "Click Connect in Settings > Twitch and approve it. Everything else keeps working until then.")
            with ui.element("div").classes("flex justify-center").style("padding:0 0 14px"):
                primary_button("Open Twitch settings", self._open_settings, icon="open_in_new").props("dense").classes("px-3")

    def _open_settings(self) -> None:
        from ..help_system.contextual_help import navigate_to_settings_subtab

        self.dialog.close()
        navigate_to_settings_subtab("Twitch")

    def show(self) -> None:
        if self.found is None or _gone(self.list):
            return
        rows = raid_finder.arrange(self.found, self.sort, self.text)
        self.page.set_status([("ok", f"{len(self.found.channels)} live")])
        names = [c.login for c in rows[:SHOWN]]
        pictures = twitch_avatars.cached_avatars(names)
        if len(pictures) < len(names):
            twitch_avatars.request_avatars(names, on_update=lambda: run_on_ui_loop(self.show))
        self.list.clear()
        with self.list:
            if not rows:
                list_empty("No live channel matches." if self.found.channels else "None of the channels you follow are live right now.")
            for c in rows[:SHOWN]:
                with ui.element("div").classes("itg-li"):
                    ui.html(_avatar(c, pictures), sanitize=False)
                    same = f"{c.category} (same as you)" if c.same_category else c.category
                    details = " · ".join(p for p in (f"{c.viewers:,} viewer{'' if c.viewers == 1 else 's'}", same, c.title) if p)
                    ui.html(row_text_html(c.name, details), sanitize=False).classes("itg-li-text")
                    ui.button(icon="open_in_new", on_click=lambda _e=None, x=c: webbrowser.open(f"https://twitch.tv/{x.login}")).props(
                        "flat round dense size=sm").props(icon_label("Open channel")).classes("itg-ibtn")
                    button = primary_button("Raid", lambda _e=None, x=c: self.raid(x)).props("dense no-wrap").classes("px-3")
                    button.set_enabled(self.raiding is None)
            if len(rows) > SHOWN:
                list_empty(f"{len(rows) - SHOWN} more. Search to find them.")

    # ----- raiding ------------------------------------------------------------------------

    async def raid(self, channel: raid_finder.Channel) -> None:
        if self.raiding is not None:
            return
        self.raiding, self.raid_ends = channel, time.monotonic() + raid_finder.COUNTDOWN_S
        ok, why = await run.io_bound(raid_finder.raid, channel.id)
        if not ok:
            self.raiding = None
            notify(why, type="error", source="twitch", title=f"Couldn't raid {channel.name}",
                   actions=nav_actions_settings("Twitch") if "scope" in why.casefold() else None)
        else:
            notify(f"Your viewers go to {channel.name} in {raid_finder.COUNTDOWN_S} seconds, or when you click Raid Now on Twitch.",
                   type="success", source="twitch", title="Raid started")
        self._show_banner()
        self.show()

    async def cancel(self) -> None:
        ok, why = await run.io_bound(raid_finder.cancel)
        notify("" if ok else why, type="success" if ok else "error", source="twitch",
               title="Raid cancelled" if ok else "Couldn't cancel the raid")
        if ok:
            self.raiding = None
            self._show_banner()
            self.show()

    def _left(self) -> int:
        return max(0, round(self.raid_ends - time.monotonic()))

    def _show_banner(self) -> None:
        if _gone(self.banner):
            return
        self.banner.clear()
        if self.raiding is None:
            return
        with self.banner, ui.element("div").classes("itg-tool"):
            ui.html(row_text_html(f"Raiding {self.raiding.name}", "Twitch sends your viewers over when the countdown ends"),
                    sanitize=False).classes("itg-tool-text")
            self.countdown = ui.label(f"{self._left()} s")
            outline_button("Cancel raid", self.cancel, icon="close").props("dense").classes("px-3")

    def _tick(self) -> None:
        if self.raiding is None or _gone(self.banner):
            return
        if self._left() == 0:
            self.raiding = None
            self._show_banner()
            self.show()
        elif not _gone(self.countdown):
            self.countdown.set_text(f"{self._left()} s")


def open_raid_finder() -> RaidFinder:
    window = RaidFinder()
    window.open()
    return window
