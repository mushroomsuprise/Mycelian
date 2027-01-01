# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""The stream report: the window that opens after a stream, and past streams in Statistics.

Both draw the same report (:class:`ReportView`) from ``modules/stream_report.py``.
"""

from __future__ import annotations

import html
import logging
import os
import time
import webbrowser
from datetime import datetime
from typing import Any, Callable, Dict, List, Optional

from nicegui import background_tasks, context, run, ui

from .. import dataobjects, stream_report, stream_sessions
from ..discord_service import duration_text
from ..notification_engine import notify
from ..statistics_insights import compact
from ..ui_buttons import outline_button
from ..ui_dialog_layout import confirm_dialog
from ..ui_kit import gone as _gone
from ..ui_tooltip import icon_label
from .tabs.integration_ui import list_box, list_empty, page_dialog, row_text_html, switch_row
from .tabs.statistics_charts import ChartColors, time_columns

logger = logging.getLogger(__name__)

PLATFORM_NAMES = {"twitch": "Twitch", "youtube": "YouTube", "kick": "Kick"}
MOMENT_ICONS = {"change": "title", "clip": "movie", "marker": "bookmark"}
MAX_NAMES = 40
RAID_BUTTON_S = 1800.0  # the raid button only makes sense right after the stream


def _icon(name: str) -> str:
    return f'<span class="material-icons" aria-hidden="true">{name}</span>'


def when_text(session: Dict[str, Any]) -> str:
    d = datetime.fromtimestamp(session["started"])
    return f"{d:%A, %B} {d.day}, {d:%Y}"


def detail_text(session: Dict[str, Any]) -> str:
    """Length, platforms and what was streamed."""
    games = list(dict.fromkeys(c["category"] for c in session.get("changes") or [] if c.get("category")))
    more = f" and {len(games) - 3} more" if len(games) > 3 else ""
    parts = [duration_text(session["ended"] - session["started"]),
             ", ".join(PLATFORM_NAMES.get(p, p) for p in session.get("platforms") or []), ", ".join(games[:3]) + more]
    return " · ".join(p for p in parts if p)


def _clock(seconds: int) -> str:
    return f"{seconds // 3600}:{seconds % 3600 // 60:02d}:{seconds % 60:02d}"


class ReportView:
    """One stream's report, drawn into *box*. ``on_viewer(name)`` makes viewers clickable."""

    def __init__(self, box: Any, session_id: str, on_viewer: Optional[Callable[[str], None]] = None,
                 is_shown: Callable[["ReportView"], bool] = lambda _view: True) -> None:
        self.is_shown = is_shown  # false once another report took the box
        self.box = box
        self.session_id = session_id
        self.on_viewer = on_viewer
        self.report: Optional[Dict[str, Any]] = None
        self.message = ""

    async def load(self) -> None:
        session = stream_sessions.find(self.session_id)
        try:
            self.report = await run.io_bound(stream_report.build, session) if session else None
            self.message = "" if session else "This stream is no longer saved."
        except Exception:
            logger.error("The stream report could not be built", exc_info=True)
            self.message = "The report couldn't be read. Details are in the log."
        if _gone(self.box) or not self.is_shown(self):
            return
        self.box.clear()
        with self.box:
            if self.report is None:
                ui.html(f'<div class="mst-card mst-empty">{_icon("error_outline")}{self.message}</div>', sanitize=False)
            else:
                self._draw()

    # ----- parts --------------------------------------------------------------------------

    @staticmethod
    def _card(title: str, sub: str = "") -> Any:
        card = ui.element("div").classes("mst-card")
        with card, ui.element("div").classes("mst-card-head"):
            text = f'<div class="mst-card-title">{html.escape(title)}</div>'
            if sub:
                text += f'<div class="mst-card-sub">{html.escape(sub)}</div>'
            ui.html(text, sanitize=False)
        return card

    def _draw(self) -> None:
        r = self.report
        session = r["session"]
        last = r["last"]
        with ui.element("div").classes("mst-toolbar"):
            ui.html(f'<div class="mst-card-title">{html.escape(when_text(session))}</div>'
                    f'<div class="mst-card-sub">{html.escape(detail_text(session))}</div>', sanitize=False).classes("grow")
            if session.get("ended", 0) > time.time() - RAID_BUTTON_S and "twitch" in (session.get("platforms") or []):
                outline_button("Find a channel to raid", open_finder, icon="groups_2").props("dense").classes("px-3")
            outline_button("Save image", self.save_image, icon="photo_camera").props("dense").classes("px-3")
            outline_button("Post to Discord", self.post_recap, icon="send").props("dense").classes("px-3").tooltip(
                "Posts your recap message to your go-live channels")
        with ui.element("div").classes("mst-kpis").style("grid-template-columns:repeat(auto-fill, minmax(150px, 1fr))"):
            for t in r["tiles"]:
                self._tile(t, last is not None)
        ui.label(f"Compared with {when_text(last)} ({duration_text(last['ended'] - last['started'])})." if last else
                 "Your next stream is compared with this one.").classes("mst-muted")
        self._viewers_chart(session)
        if r["boards"]:
            with ui.element("div").classes("mst-grid mst-grid-3"):
                for board in r["boards"]:
                    with self._card(board["title"]):
                        self._ranking(board)
        if r.get("emotes") or r.get("categories"):
            from .tabs.statistics_views import ranked_list

            with ui.element("div").classes("mst-grid mst-grid-2"):
                if r.get("emotes"):
                    with self._card("Top emotes"):
                        ranked_list([{"username": e["username"], "value": e["count"], "picture": e["picture"], "viewer": False}
                                     for e in r["emotes"]], "uses")
                if r.get("categories"):
                    with self._card("Time per category"):
                        ranked_list([{"username": c["username"], "value": c["minutes"], "text": c["text"], "viewer": False}
                                     for c in r["categories"]], "minutes")
        with ui.element("div").classes("mst-grid mst-grid-2"):
            with self._card("New regulars", "Chatted in at least 3 of your last 5 streams for the first time"):
                self._names(r["new_regulars"], "No new regulars this time." if r["regulars_ready"] else
                            "Shown once you have streamed at least 3 times.")
            with self._card("First-time chatters", "Not seen in your statistics before this stream"):
                self._names(r["first_timers"], "Nobody new this time.")
        with self._card("Clips, markers and title changes", "Times are from the start of the stream"):
            self._moments(stream_report.moments(session))

    @staticmethod
    def _tile(t: Dict[str, Any], comparing: bool) -> None:
        from .tabs.statistics_views import delta_html

        with ui.element("div").classes("mst-tile is-static"):
            ui.html(f'<div class="mst-tile-label">{_icon(t["icon"])}{html.escape(t["label"])}</div>', sanitize=False)
            ui.label(compact(t["value"])).classes("mst-tile-value")
            ui.html(delta_html(t["value"], t["previous"], comparing), sanitize=False).classes("mst-tile-foot")

    def _viewers_chart(self, session: Dict[str, Any]) -> None:
        points = (session.get("viewers") or {}).get("points") or []
        if len(points) < 3:
            return
        from ..theme_manager import get_theme_manager

        try:
            colors = ChartColors.from_theme(get_theme_manager().get_theme())
        except Exception:
            colors = ChartColors.from_theme(None)
        with self._card("Viewers during the stream", "Twitch viewers, every 5 minutes"):
            ui.echart(time_columns([f"{datetime.fromtimestamp(t):%H:%M}" for t, _n in points], [n for _t, n in points], colors,
                                   series_name="Viewers", as_line=True)).classes("mst-chart").style("height:200px")

    def _ranking(self, board: Dict[str, Any]) -> None:
        peak = max(r["value"] for r in board["rows"]) or 1
        with ui.element("div").classes("mst-rank"):
            for i, r in enumerate(board["rows"], start=1):
                row = ui.element("div").classes("mst-rank-row" + ("" if self.on_viewer else " is-static"))
                with row:
                    ui.label(str(i)).classes("mst-rank-pos")
                    ui.html(f'<div class="mst-rank-name">{html.escape(r["username"])}</div>'
                            f'<div class="mst-rank-bar" style="width:{max(r["value"] / peak * 100, 2):.1f}%"></div>', sanitize=False)
                    ui.label(compact(r["value"])).classes("mst-rank-value").tooltip(f"{r['value']:,.0f} {board['unit']}")
                self._clickable(row, r["username"])

    def _names(self, names: List[str], empty: str) -> None:
        if not names:
            ui.label(empty).classes("mst-muted")
            return
        with ui.element("div").classes("mst-chips"):
            for name in names[:MAX_NAMES]:
                chip = ui.element("div").classes("mst-chip").style("" if self.on_viewer else "cursor:default")
                with chip:
                    ui.label(name)
                self._clickable(chip, name)
            if len(names) > MAX_NAMES:
                ui.label(f"and {len(names) - MAX_NAMES} more").classes("mst-muted").style("align-self:center")

    def _clickable(self, element: Any, name: str) -> None:
        if self.on_viewer is not None:
            from ..ui_tooltip import clickable

            clickable(element).on("click", lambda _e, n=name: self.on_viewer(n))

    @staticmethod
    def _moments(rows: List[Dict[str, Any]]) -> None:
        if not rows:
            ui.label("No clips or markers were made. The Create a clip and Stream marker connector actions make them for you.").classes("mst-muted")
            return
        with ui.element("div").classes("mst-timeline"):
            for row in rows:
                detail = f' <span class="mst-tl-detail">{html.escape(row["detail"])}</span>' if row["detail"] else ""
                with ui.element("div").classes("mst-tl-row"):
                    ui.html(f'<div class="mst-tl-icon">{_icon(MOMENT_ICONS[row["kind"]])}</div>', sanitize=False)
                    ui.html(f'<div class="mst-tl-main" title="{html.escape(row["text"])}">{html.escape(row["text"])}{detail}</div>', sanitize=False)
                    with ui.element("div").classes("flex items-center gap-1 no-wrap"):
                        ui.label(_clock(row["at"])).classes("mst-tl-time")
                        if str(row.get("url") or "").startswith("https://"):
                            ui.button(icon="open_in_new", on_click=lambda _e=None, u=row["url"]: webbrowser.open(u)).props(
                                "flat round dense size=sm").props(icon_label("Open clip"))

    # ----- buttons ------------------------------------------------------------------------

    async def save_image(self) -> None:
        from ..path_utils import get_data_path, reveal_in_file_manager
        from ..theme_manager import get_theme_manager
        from .tabs.statistics_tab import StatisticsTab

        session = self.report["session"]
        path = os.path.join(get_data_path("exports"), f"stream_{datetime.fromtimestamp(session['started']):%Y%m%d_%H%M}.png")
        name, theme = StatisticsTab._channel_name(), get_theme_manager().get_theme()

        def work() -> bool:
            picture = stream_report.image(session, self.report, name, theme)
            if picture is None:
                return False
            os.makedirs(os.path.dirname(path), exist_ok=True)
            picture.convert("RGB").save(path, "PNG")
            return True

        try:
            saved = await run.io_bound(work)
        except Exception as exc:
            logger.error("The stream image could not be saved", exc_info=True)
            notify("Check there's free space and the Mycelian data folder is writable.", type="error", source="statistics",
                   title="Couldn't save the image", details=f"{type(exc).__name__}: {exc}")
            return
        if not saved:
            notify("The event log has nothing from this stream.", type="info", source="statistics", title="Nothing to show in an image")
            return
        notify(f"Saved to {path}.", type="success", source="statistics", title="Stream image saved",
               actions=[{"kind": "call", "label": "Show in folder", "icon": "folder_open", "fn": lambda: reveal_in_file_manager(path)}])

    async def post_recap(self) -> None:
        from .. import discord_service

        session = self.report["session"]
        titles = [c["title"] for c in session.get("changes") or [] if c.get("title")]
        if not discord_service.recap_channels():
            notify("Pick channels in Settings > Discord first.", type="warning", source="discord", title="No Discord channel to post to")
            return
        ok = await run.io_bound(discord_service.post_recap, session["started"], session["ended"], titles[-1] if titles else "")
        if ok:
            notify("", type="success", source="discord", title="Recap posted to Discord")
        else:
            notify("Check that the bot is connected in Settings > Discord.", type="error", source="discord", title="Couldn't post the recap")


def open_finder() -> None:
    from .raid_finder_ui import open_raid_finder

    open_raid_finder()


# ----- the window ------------------------------------------------------------------------


def _styles() -> None:
    from ..help_system.help_render import inject_page_stylesheet, promote_color_importance, scope_selectors
    from .tabs.statistics_styles import STATISTICS_CSS

    inject_page_stylesheet("mycelian-statistics", promote_color_importance(scope_selectors(STATISTICS_CSS, ".mst")))


def open_report(session_id: str) -> ReportView:
    """Open the report window in the current page."""
    _styles()
    dialog, page = page_dialog("Stream report", "How your stream went", icon="insights", width=980,
                               help_topic="stream_report", help_tooltip="Stream report help")
    with page.wide(top=True):
        box = ui.element("div").classes("mst").style("padding:14px 16px 18px")
        with box:
            ui.html('<div class="mst-empty">Reading your statistics…</div>', sanitize=False)
        view = ReportView(box, session_id)
        ui.timer(0.05, view.load, once=True)
    dialog.open()
    return view


def show_report(session_id: str) -> bool:
    """Open the report in the app window, from any thread. False when there is no window."""
    from ..unsaved_work import in_main_page

    return in_main_page(lambda: open_report(session_id))


# ----- past streams in Statistics -----------------------------------------------------------


class StreamsSection:
    """Statistics > Streams: every saved stream and its report."""

    def __init__(self, on_viewer: Callable[[str], None]) -> None:
        self.on_viewer = on_viewer
        self.selected = ""
        self.rows: Any = None
        self.box: Any = None
        self.view: Optional[ReportView] = None

    def build(self) -> None:
        with ui.element("div").classes("mst-export"):
            with ui.element("div").classes("mst-card itg"):
                self.rows = list_box(scroll=True).style("max-height:560px")
                switch_row("Open the report after a stream", "Otherwise you only get a notification", stream_report.opens_by_itself(),
                           self.set_opens)
            self.box = ui.element("div").classes("mst")
        self.show()

    @staticmethod
    def set_opens(on: bool) -> None:
        dataobjects.state_manager.set_app_settings({"stream_report_opens": on})

    def show(self) -> None:
        streams = stream_sessions.history()
        if not any(s["id"] == self.selected for s in streams):
            self.selected = streams[0]["id"] if streams else ""
        self._list(streams)
        self.box.clear()
        with self.box:
            if not streams:
                ui.html(f'<div class="mst-card mst-empty">{_icon("live_tv")}Your streams show up here once one has ended. '
                        "Mycelian has to be open while you stream.</div>", sanitize=False)
                return
            ui.html('<div class="mst-card mst-empty">Reading your statistics…</div>', sanitize=False)
        self.view = ReportView(self.box, self.selected, self.on_viewer, is_shown=lambda view: self.view is view)
        background_tasks.create(self.view.load(), name="stream_report")

    def _list(self, streams: List[Dict[str, Any]]) -> None:
        self.rows.clear()
        with self.rows:
            if not streams:
                list_empty("No streams yet.")
            for s in streams:
                line = ui.element("div").classes("itg-li is-click" + (" is-active" if s["id"] == self.selected else ""))
                with line:
                    ui.html(row_text_html(f"{datetime.fromtimestamp(s['started']):%b %d, %Y %H:%M}", detail_text(s)),
                            sanitize=False).classes("itg-li-text")
                    ui.button(icon="delete").props("flat round dense size=sm").props(icon_label("Delete")).classes("itg-ibtn").on(
                        "click.stop", lambda _e=None, x=s: self.delete(x))
                line.on("click", lambda _e=None, i=s["id"]: self.select(i))

    def select(self, session_id: str) -> None:
        self.selected = session_id
        self.show()

    def delete(self, session: Dict[str, Any]) -> None:
        def go() -> None:
            if not stream_sessions.delete(session["id"]):
                notify("Try again.", type="error", source="statistics", title="Couldn't delete the stream")
            self.show()

        with context.client.layout:
            confirm_dialog(f"Delete the stream from {when_text(session)}?",
                           "Only the saved report is deleted. Your statistics keep everything that happened.",
                           on_confirm=go, confirm="Delete", danger=True)
