# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""
Settings → Statistics dashboard: the date range, the sections, viewer lookup and the highlights image.

The cards of the other sections come from ``statistics_cards``; :class:`~.statistics_board.CardBoard`
draws and arranges them. Every query runs on a worker thread. Services that aren't connected
(``statistics_services``) are left out everywhere.
"""

from __future__ import annotations

import base64
import io
import logging
import os
import time
from datetime import datetime
from typing import Any, Callable, Dict, FrozenSet, List, Optional, Sequence, Tuple

from nicegui import background_tasks, run, ui

from ... import chat_words, dataobjects, statistics_cards, statistics_highlights, statistics_image_parts as image_parts, statistics_services, twitch_avatars
from ...background_writer import BackgroundWriter
from ...notification_engine import notify
from ...statistics_insights import (
    PRESETS,
    DateRange,
    Insights,
    custom_range,
    pct_change,
    preset_range,
)
from ...statistics_card_types import SECTIONS as CARD_SECTIONS
from ...statistics_cards import MOST_ACTIVE_TYPES, metrics_for
from ...statistics_layout import Layout
from ...statistics_manager import get_statistics_manager
from ...ui_buttons import primary_button
from ...ui_dialog_layout import confirm_dialog
from ...ui_form_controls import form_input, form_select
from ...ui_kit import esc, gone
from ...ui_timer import layout_schedule, run_on_ui_loop
from .statistics_board import CardBoard
from .statistics_charts import ChartColors, chart_colors
from .statistics_lookup import ViewerLookup
from .statistics_styles import STATISTICS_CSS
from .statistics_views import avatar_html, empty, icon_html

logger = logging.getLogger(__name__)


SECTIONS: Tuple[Tuple[str, str, str], ...] = (
    *CARD_SECTIONS,
    ("lookup", "Viewer lookup", "person_search"),
    ("export", "Export highlights", "photo_camera"),
)
# A line above the cards of a section.
NOTES: Dict[str, str] = {
    **dict.fromkeys(("leaders", "emotes", "clips", "community"), "Click a viewer for details."),
    "lifetime": "All-time totals since you started using Mycelian. These update live and do not follow the date range.",
}
_layout_writer = BackgroundWriter("statistics-layout")

LIVE_INTERVAL_SEC = 5
LIVE_REQUERY_EVERY = 6  # ticks: read the cards again every 30s while live


class StatisticsTab:
    name = "Statistics"

    def __init__(self) -> None:
        self.dirty: bool = False  # nothing to save; statistics persist on their own
        self.ui_elements: Dict[str, Any] = {}

        self.section = "overview"
        self.range_key = "30d"
        self.custom_start: Optional[str] = None
        self.custom_end: Optional[str] = None
        self.lookup_username = ""
        self.lookup: Optional[ViewerLookup] = None
        self.export_layout = "wide"
        self.export_last_path: Optional[str] = None
        # Saved filters (App Settings → statistics_filters); every list holds what is hidden,
        # except spotlight_active_types (empty = MOST_ACTIVE_TYPES).
        self.filters: Dict[str, List[str]] = self._load_filters()
        self.layout = Layout(self._app_setting("statistics_layout"), self._save_layout)
        self.have: Optional[FrozenSet[str]] = None  # connected services; None until they were checked

        # Avatars still waiting for a Twitch profile picture: (name, login, extra class, element).
        self._pending_avatars: List[Tuple[str, str, str, Any]] = []

        self.root = None
        self.toolbar = None
        self.nav = None
        self.body = None
        self.live_enabled = True
        self.live_timer = None
        self._tick = 0
        self.board: Optional[CardBoard] = None
        self._edit_button = None
        self._session_label = None
        self._save_label = None
        self._live_badge = None
        self._export_preview = None
        self._export_note = None
        self._preview_token = 0

    # ----- lifecycle (TabBase) -----

    def on_enter(self) -> None:
        if self.root is not None:
            background_tasks.create(self._check_services(), name="statistics_services")
        if self.live_enabled:
            self._start_live()

    def on_exit(self) -> None:
        self._stop_live()

    def save(self) -> None:
        pass

    def discard(self) -> None:
        pass

    # ----- helpers -----

    @property
    def mgr(self):
        return get_statistics_manager()

    @property
    def insights(self) -> Insights:
        return Insights(self.mgr, statistics_services.left_out(self.have) if self.have is not None else ())

    def colors(self) -> ChartColors:
        return chart_colors()

    def date_range(self) -> DateRange:
        if self.range_key == "custom" and self.custom_start and self.custom_end:
            try:
                return custom_range(
                    datetime.strptime(self.custom_start[:10], "%Y-%m-%d"),
                    datetime.strptime(self.custom_end[:10], "%Y-%m-%d"),
                )
            except ValueError:
                pass
        first = self.insights.first_event_ts() if self.range_key == "all" else None
        return preset_range(self.range_key if self.range_key != "custom" else "30d", first_event_ts=first)

    @property
    def comparing(self) -> bool:
        return self.range_key != "all"

    def shows_now(self) -> bool:
        """Whether something that happens now falls in the date range."""
        return self.range_key != "custom" or self.date_range().end_ts >= time.time()

    async def _check_services(self) -> None:
        """Find out which services are connected, and build the page again when that changed."""
        have = await run.io_bound(statistics_services.connected)
        if have == self.have or gone(self.root):
            return
        self.have = have
        self._render_nav()
        self._render_section()

    # ----- saved filters -----

    FILTER_KEYS = (
        "hidden_viewers",
        "spotlight_hidden",
        "spotlight_active_types",
        "export_hidden_sections",
        "export_hidden_kpis",    # until the tiles and lists are picked the first time
        "export_hidden_boards",
        "export_tiles",
        "export_lists",
        "export_chart",
    )

    @staticmethod
    def _app_setting(name: str) -> Any:
        try:
            return getattr(dataobjects.state_manager.get_app_settings(), name, None) or {}
        except Exception as e:
            logger.debug("Could not read %s: %s", name, e)
            return {}

    @staticmethod
    def _save_layout(layout: Dict[str, Any]) -> None:
        manager = dataobjects.state_manager
        _layout_writer.submit("layout", lambda: manager.set_app_settings({"statistics_layout": layout}))

    @classmethod
    def _load_filters(cls) -> Dict[str, List[str]]:
        raw = cls._app_setting("statistics_filters")
        if not isinstance(raw, dict):
            raw = {}
        out: Dict[str, List[str]] = {}
        for key in cls.FILTER_KEYS:
            value = raw.get(key)
            out[key] = [str(v) for v in value if str(v or "").strip()] if isinstance(value, (list, tuple)) else []
        return out

    def set_filter(self, key: str, values: Sequence[str]) -> None:
        self.filters[key] = list(dict.fromkeys(str(v) for v in values))
        try:
            dataobjects.state_manager.set_app_settings({"statistics_filters": {k: list(v) for k, v in self.filters.items()}})
        except Exception as e:
            logger.debug("Could not save statistics filters: %s", e)

    def toggle_filter(self, key: str, item: str) -> bool:
        """Flip ``item`` in a hidden-list filter. Returns True when it is now shown."""
        hidden = self.filters.get(key) or []
        shown = item in hidden
        self.set_filter(key, [h for h in hidden if h != item] if shown else [*hidden, item])
        return shown

    @property
    def hidden_viewers(self) -> List[str]:
        return list(self.filters.get("hidden_viewers") or [])

    def active_types(self) -> Tuple[str, ...]:
        chosen = [t for t in self.filters.get("spotlight_active_types") or [] if t in MOST_ACTIVE_TYPES]
        return tuple(chosen) or MOST_ACTIVE_TYPES

    def spotlight_filtered(self) -> bool:
        return bool(self.filters.get("spotlight_hidden") or self.hidden_viewers or self.active_types() != MOST_ACTIVE_TYPES)

    def query_extra(self) -> Dict[str, Any]:
        """Filters for the Spotlight card's query."""
        return {"spotlight_hidden": self.filters.get("spotlight_hidden"), "spotlight_active_types": self.active_types()}

    def edit_hidden_viewers(self) -> None:
        """Dialog for the hidden-viewer list shared by Spotlight, Leaderboards and the export."""
        known: List[str] = []
        try:
            known = list(self.mgr.get_all_tracked_usernames() or [])
        except Exception:
            pass
        current = self.hidden_viewers
        lowered = {c.lower() for c in current}
        options = sorted({*current, *(k for k in known if k.lower() not in lowered)}, key=str.lower)
        with self.root, ui.dialog() as dialog, ui.card().classes("w-[460px] max-w-[92vw] p-4 gap-3"):
            ui.label("Hidden viewers").classes("text-lg font-semibold")
            ui.label(
                "Left out of every ranking, Spotlight and the highlights image, for example bots or your own account. "
                "Totals still count their activity."
            ).classes("text-sm text-theme-secondary")
            picker = form_select(
                tooltip="Type a username and press Enter, or pick a viewer from the list",
                options=options,
                label="Viewers",
                value=current,
                multiple=True,
                with_input=True,
                new_value_mode="add-unique",
                classes="w-full",
            )
            picker.props("use-chips clearable")

            def save() -> None:
                names: Dict[str, str] = {}
                for name in picker.value or []:
                    text = str(name or "").strip()
                    if text:
                        names.setdefault(text.lower(), text)
                self.set_filter("hidden_viewers", list(names.values()))
                dialog.close()
                self._after_hidden_viewers_change()

            with ui.row().classes("w-full justify-end gap-2"):
                ui.button("Cancel", on_click=dialog.close).props("flat no-caps")
                primary_button("Save", save)
        dialog.on("hide", lambda _e: dialog.delete())
        dialog.open()

    def hidden_viewers_text(self) -> str:
        count = len(self.hidden_viewers)
        return f"Hidden viewers ({count})" if count else "Hide viewers…"

    def _after_hidden_viewers_change(self) -> None:
        if self.section == "export":
            self._render_export_hidden()
            self._render_export_preview()
        elif self.board is not None:
            self._render_section()

    @staticmethod
    def button(html_content: str, classes: str, on_click: Callable[[], None], title: str = ""):
        el = ui.element("button").classes(classes).props(f'type=button title="{esc(title)}"' if title else "type=button")
        with el:
            ui.html(html_content, sanitize=False).classes("contents")
        el.on("click", lambda _e: on_click())
        return el

    # ----- building -----

    def build(self, parent_container) -> None:
        from ...help_system.help_render import inject_page_stylesheet, promote_color_importance, scope_selectors

        inject_page_stylesheet("mycelian-statistics", promote_color_importance(scope_selectors(STATISTICS_CSS, ".mst")))
        try:
            self.mgr.ensure_periodic_saving()
        except Exception as e:
            logger.debug("Could not ensure periodic saving: %s", e)

        with parent_container:
            self.root = ui.element("div").classes("mst")
            with self.root:
                self.toolbar = ui.element("div").classes("mst-toolbar")
                self.nav = ui.element("div").classes("mst-nav")
                self.body = ui.element("div").classes("mst").style("gap:12px")
        self._render_toolbar()
        self._render_nav()
        self._render_section()
        background_tasks.create(self._check_services(), name="statistics_services")
        self._start_live()

    def _render_toolbar(self) -> None:
        self.toolbar.clear()
        rng = self.date_range()
        with self.toolbar:
            with ui.element("div").classes("mst-seg"):
                for key, label in (*PRESETS, ("custom", "Custom")):
                    icon = icon_html("date_range") if key == "custom" else ""
                    self.button(
                        icon + esc(label),
                        "mst-seg-btn" + (" is-active" if key == self.range_key else ""),
                        lambda k=key: self.set_range(k),
                    )
            if self.range_key == "custom":
                start = form_input(tooltip="First day of the range", label="From", value=self.custom_start or rng.start.strftime("%Y-%m-%d"), classes="mst-date-input")
                start.props("type=date dense")
                end = form_input(tooltip="Last day of the range", label="To", value=self.custom_end or rng.end.strftime("%Y-%m-%d"), classes="mst-date-input")
                end.props("type=date dense")

                def apply_custom():
                    self.custom_start = str(start.value or "")[:10]
                    self.custom_end = str(end.value or "")[:10]
                    self._render_toolbar()
                    self.rebuild()

                primary_button("Apply", apply_custom)
            caption = rng.label
            if self.range_key != "custom" and self.range_key != "today":
                caption = f"{rng.start:%b %d} – {rng.end:%b %d, %Y}"
            if self.comparing:
                caption += f" · compared with the previous {rng.days} day{'s' if rng.days != 1 else ''}"
            ui.label(caption).classes("mst-range-caption")
            ui.element("div").classes("mst-spacer")

            self._live_badge = ui.element("div").classes("mst-live" + (" is-on" if self.live_enabled else ""))
            with self._live_badge:
                ui.element("span").classes("mst-live-dot")
                ui.label("Live" if self.live_enabled else "Paused").classes("font-semibold")
                ui.label("·")
                self._session_label = ui.label(self._session_text()).tooltip("This session's running time")
                ui.label("·")
                self._save_label = ui.label(self._save_text()).tooltip("Lifetime totals are saved automatically")
            ui.switch(value=self.live_enabled, on_change=lambda e: self._set_live(bool(e.value))).props("dense").tooltip(
                "Update numbers automatically"
            )
            ui.button(icon="refresh", on_click=self._refresh).props("flat round dense").tooltip("Refresh now")
            ui.button(icon="save", on_click=self._save_now).props("flat round dense").tooltip("Save lifetime totals now")

    def _shown_sections(self) -> List[Tuple[str, str, str]]:
        """The sections that have something to show with the connected services."""
        have = self.have or ()
        cards = [s for s in statistics_cards.CARDS if statistics_cards.usable(s, have)]
        filled = {s.section for s in cards} | {key for key, *_r in CARD_SECTIONS if self.layout.shown(key, have)}
        return [s for s in SECTIONS if s[0] in filled or s[0] in ("lookup", "export")]

    def _render_nav(self) -> None:
        self.nav.clear()
        sections = self._shown_sections()
        if self.have is not None and self.section not in {key for key, *_rest in sections}:
            self.section = "overview"
        with self.nav:
            for key, label, icon in sections:
                self.button(
                    icon_html(icon) + esc(label),
                    "mst-nav-btn" + (" is-active" if key == self.section else ""),
                    lambda k=key: self._set_section(k),
                )
            ui.element("div").classes("mst-spacer")
            self._edit_button = ui.button("Edit layout", icon="dashboard_customize", on_click=self._toggle_editing).props(
                "flat dense no-caps size=sm color=primary").tooltip("Show, hide, move and resize the cards")
        self.editing_changed()

    def _toggle_editing(self) -> None:
        if self.board is not None:
            self.board.set_editing(not self.board.editing)

    def editing_changed(self) -> None:
        if not gone(self._edit_button):
            self._edit_button.set_visibility(self.section in {key for key, *_rest in CARD_SECTIONS})
            self._edit_button.set_text("Done" if self.board is not None and self.board.editing else "Edit layout")

    def rebuild(self) -> None:
        """Build the section again, still in Edit layout when it was."""
        self._render_section(editing=bool(self.board and self.board.editing))

    def _render_section(self, editing: bool = False) -> None:
        self.body.clear()
        self.board = None
        self._export_preview = None
        try:
            with self.body:
                if self.have is None:
                    self._busy()
                elif self.section == "lookup":
                    self.lookup = ViewerLookup(self)
                    self.lookup.build()
                elif self.section == "export":
                    self._build_export()
                else:
                    self._build_board(editing)
        except Exception as e:
            logger.error("Error building statistics section %s: %s", self.section, e, exc_info=True)
            with self.body, ui.element("div").classes("mst-card"):
                empty("Statistics could not be loaded. Check the log for details.", "error_outline")
        self.editing_changed()

    @staticmethod
    def _busy() -> None:
        with ui.element("div").classes("mst-card mst-empty"):
            ui.spinner("dots").props("size=2rem")

    def _build_board(self, editing: bool) -> None:
        if not self.have:
            self._connect_notice()
        note = NOTES.get(self.section)
        if note:
            with ui.row().classes("w-full items-center gap-2"):
                ui.label(note).classes("mst-muted grow")
                if self.section == "community":
                    words = ui.switch("Count words", value=chat_words.counting_words(), on_change=lambda e: self._count_words(bool(e.value)))
                    words.props("dense").tooltip("Adds up the words in chat per day, without who said them. Messages are never stored.")
                if self.section != "lifetime":
                    ui.button(self.hidden_viewers_text(), icon="person_off", on_click=self.edit_hidden_viewers).props(
                        "flat dense no-caps size=sm" + (" color=primary" if self.hidden_viewers else "")
                    ).tooltip("Leave bots or your own account out of the rankings")
        self.board = CardBoard(self, self.section, editing)
        self.board.build()

    def _count_words(self, on: bool) -> None:
        dataobjects.state_manager.set_app_settings({"statistics_chat_words": on})
        if on:
            self.rebuild()
            return

        async def delete() -> None:
            await run.io_bound(chat_words.forget, self.mgr)
            self.rebuild()

        confirm_dialog("Delete the counted words too?", "Mycelian stops counting words now. The ones counted so far can stay or go.",
                       on_confirm=delete, confirm="Delete them", cancel="Keep them")

    @staticmethod
    def _connect_notice() -> None:
        from ...help_system.contextual_help import navigate_to_settings_subtab

        with ui.element("div").classes("mst-card"), ui.row().classes("items-center gap-3 w-full"):
            ui.icon("link_off").classes("text-theme-info")
            with ui.column().classes("gap-0 grow"):
                ui.label("No service is connected").classes("font-semibold")
                ui.label("Statistics show the services you are signed in to. Nothing recorded earlier is lost.").classes("mst-muted")
            for name in ("Twitch", "YouTube", "Kick"):
                ui.button(f"Set up {name}", on_click=lambda n=name: navigate_to_settings_subtab(n)).props(
                    "outline dense no-caps color=primary").classes("px-2")

    # ----- state changes -----

    def set_range(self, key: str) -> None:
        if key == "custom" and not self.custom_start:
            rng = self.date_range()
            self.custom_start, self.custom_end = rng.start.strftime("%Y-%m-%d"), rng.end.strftime("%Y-%m-%d")
        self.range_key = key
        self._render_toolbar()
        if key != "custom":
            self.rebuild()

    def _set_section(self, key: str) -> None:
        self.section = key
        self._render_nav()
        self._render_section()

    def open_viewer(self, username: str) -> None:
        if not username or username == "?":
            return
        self.lookup_username = username
        self._set_section("lookup")

    def _refresh(self) -> None:
        statistics_services.forget()
        self._render_toolbar()
        self.rebuild()
        background_tasks.create(self._check_services(), name="statistics_services")

    def _save_now(self) -> None:
        try:
            self.mgr.force_save()
            if getattr(self.mgr, "last_save_ok", True) is False:
                return  # the statistics manager already said what went wrong
            notify("", type="success", source="statistics", title="Statistics saved")
            if self._save_label:
                self._save_label.set_text(self._save_text())
        except Exception as e:
            logger.error("Error force saving statistics: %s", e, exc_info=True)
            notify(
                "Recent stream stats may be lost if Mycelian closes.",
                type="error",
                source="statistics",
                title="Couldn't save statistics",
                hint="Check that the Mycelian data folder is writable and has free space, then try again.",
                details=f"{type(e).__name__}: {e}",
            )

    # ----- live updates -----

    def _session_text(self) -> str:
        try:
            start = self.mgr.data.session.start_time
            secs = int(time.time() - start)
            return f"session {secs // 3600:d}:{secs % 3600 // 60:02d}:{secs % 60:02d}"
        except Exception:
            return "session —"

    def _save_text(self) -> str:
        try:
            ts = self.mgr.data.session.last_save_time
            return f"saved {datetime.fromtimestamp(ts):%H:%M:%S}" if ts else "not saved yet"
        except Exception:
            return "saved —"

    def _set_live(self, enabled: bool) -> None:
        self.live_enabled = enabled
        if enabled:
            self._start_live()
        else:
            self._stop_live()
        self._render_toolbar()

    def _start_live(self) -> None:
        if not self.live_enabled or self.root is None:
            return
        if self.live_timer is not None and getattr(self.live_timer, "active", False):
            return
        self.live_timer = layout_schedule(LIVE_INTERVAL_SEC, self._live_tick, active=True)

    def _stop_live(self) -> None:
        if self.live_timer is not None:
            try:
                self.live_timer.active = False
            except Exception:
                pass
        self.live_timer = None

    def _live_tick(self) -> None:
        if self.root is None or getattr(self.root, "is_deleted", False):
            self._stop_live()
            return
        self._tick += 1
        try:
            if self._session_label:
                self._session_label.set_text(self._session_text())
            if self._save_label:
                self._save_label.set_text(self._save_text())
            # Lifetime totals are in memory; the other cards ask the database.
            if self.board is not None and (self.section == "lifetime" or self._tick % LIVE_REQUERY_EVERY == 0):
                background_tasks.create(self.board.refresh(), name="statistics_refresh")
        except Exception as e:
            logger.debug("statistics live tick failed: %s", e)

    # ----- viewers' pictures -----

    def _login(self, name: str) -> str:
        """The Twitch login behind a viewer's name, which can differ from it (another alphabet, "Bob (former)")."""
        directory = getattr(self.mgr, "viewers", None)
        viewer = directory.find(name) if directory is not None else None
        return (viewer.login if viewer is not None else "") or name

    def profile_pictures(self, names: Sequence[str]) -> Dict[str, str]:
        """{name: picture} for Twitch viewers among ``names``; missing ones are fetched in the background."""
        twitch = self.insights.twitch_viewers(names)
        logins = {n: self._login(n) for n in names if str(n).strip().lower() in twitch}
        known = twitch_avatars.cached_avatars(logins.values())
        if any(login not in known for login in logins.values()):
            twitch_avatars.request_avatars(list(logins.values()), on_update=lambda: run_on_ui_loop(self._fill_pending_avatars))
        return {name: known[login] for name, login in logins.items() if login in known}

    def avatar(self, name: str, pictures: Dict[str, str], extra: str = "") -> None:
        picture = pictures.get(name, "")
        el = ui.html(avatar_html(name, picture, extra), sanitize=False)
        if not picture:
            self._pending_avatars.append((name, self._login(name), extra, el))

    def _fill_pending_avatars(self) -> None:
        """Put pictures that arrived into avatars already on screen (runs on the UI loop)."""
        pending = [entry for entry in self._pending_avatars if not entry[3].is_deleted]
        known = twitch_avatars.cached_avatars([login for _name, login, _extra, _el in pending])
        for name, login, extra, el in pending:
            if login in known:
                el.set_content(avatar_html(name, known[login], extra))
        self._pending_avatars = [entry for entry in pending if entry[1] not in known]

    @staticmethod
    def _set_active(buttons: Dict[Any, Any], active: Any) -> None:
        """Move ``is-active`` between segmented buttons without rebuilding them."""
        for key, el in buttons.items():
            el.classes(add="is-active") if key == active else el.classes(remove="is-active")

    # ======================================================================
    # Export highlights
    # ======================================================================

    def _build_export(self) -> None:
        rng = self.date_range()
        with ui.element("div").classes("mst-export"):
            with ui.element("div").classes("mst-card"):
                ui.label("Share your stream highlights").classes("mst-card-title")
                ui.label("A PNG of the selected date range with the numbers, lists and chart you pick. Colors follow your theme.").classes(
                    "mst-card-sub mb-3"
                )
                ui.label("Range").classes("mst-option-label")
                ui.label(rng.label if self.range_key in ("custom", "today", "all") else f"{rng.start:%b %d} – {rng.end:%b %d, %Y}").classes("font-semibold")
                ui.label("Change it in the bar above.").classes("mst-muted mb-3")
                ui.label("Layout").classes("mst-option-label")
                self._export_layout_buttons = {}
                with ui.element("div").classes("mst-seg mb-3"):
                    for key, label, icon in (("wide", "Wide 16:9", "crop_16_9"), ("portrait", "Portrait 4:5", "crop_portrait"),
                                             ("long", "Long", "receipt_long")):
                        self._export_layout_buttons[key] = self.button(
                            icon_html(icon) + esc(label),
                            "mst-seg-btn" + (" is-active" if key == self.export_layout else ""),
                            lambda k=key: self._set_export_layout(k),
                        )
                with ui.row().classes("gap-2"):
                    primary_button("Save PNG", self._export_save, icon="download")
                    ui.button(icon="folder_open", on_click=self._open_exports_folder).props("outline no-caps color=primary").tooltip("Open the exports folder")
                self._export_status = ui.column().classes("gap-1 mt-2 mb-3 w-full")
                self._render_export_status()
                self._build_export_filters()
            with ui.element("div").classes("mst-export-side"):
                self._export_note = ui.label("").classes("mst-muted mb-2")
                self._export_note.set_visibility(False)
                self._export_preview = ui.element("div").classes("mst-export-preview" + ("" if self.export_layout == "wide" else " is-portrait"))
        self._render_export_preview()

    def _set_export_layout(self, key: str) -> None:
        # Updated in place: rebuilding the section reset the settings scroll position (WebView2).
        if key == self.export_layout:
            return
        self.export_layout = key
        self._set_active(getattr(self, "_export_layout_buttons", None) or {}, key)
        if self._export_preview is not None and not self._export_preview.is_deleted:
            self._export_preview.classes(remove="is-portrait") if key == "wide" else self._export_preview.classes(add="is-portrait")
        self._render_export_preview()

    def _build_export_filters(self) -> None:
        """Chip toggles for what the image shows, plus the hidden-viewer list."""
        from ...statistics_export import EXPORT_SECTIONS, offered

        have = self.have or ()
        hidden_sections = set(self.filters.get("export_hidden_sections") or [])
        groups: Dict[str, Any] = {}

        def chips(items: Sequence[Tuple[str, str]], shown: Sequence[str], on_click: Callable[[str], bool]) -> None:
            """*on_click* gets the key and says whether the part is shown now."""
            def click(key: str, chip) -> None:
                mark(chip, on_click(key))
                self._render_export_preview()

            def mark(chip, on: bool) -> None:
                chip.classes(add="is-active") if on else chip.classes(remove="is-active")
                chip.props(f"aria-pressed={'true' if on else 'false'}")

            with ui.element("div").classes("mst-chips mb-3"):
                for key, label in items:
                    ref: Dict[str, Any] = {}
                    ref["chip"] = self.button(esc(label), "mst-chip", lambda k=key, r=ref: click(k, r["chip"]))
                    mark(ref["chip"], key in shown)

        def toggle_section(key: str) -> bool:
            shown = self.toggle_filter("export_hidden_sections", key)
            if key in groups:
                groups[key].set_visibility(shown)
            return shown

        def picker(name: str, chosen: Callable[..., List[str]], after: Callable[[], None] = lambda: None) -> Callable[[str], bool]:
            def toggle(key: str) -> bool:
                self.set_filter(name, image_parts.toggled(self.filters.get(name), chosen(self.filters, have), key))
                after()
                return key in chosen(self.filters, have)

            return toggle

        ui.label("Show").classes("mst-option-label")
        sections = offered(EXPORT_SECTIONS, have)
        chips(sections, [key for key, _label in sections if key not in hidden_sections], toggle_section)
        groups["kpis"] = ui.column().classes("gap-0 w-full")
        with groups["kpis"]:
            ui.label("Headline tiles").classes("mst-option-label")
            chips([(p.key, p.label) for p in image_parts.tiles(have)], image_parts.chosen_tiles(self.filters, have),
                  picker("export_tiles", image_parts.chosen_tiles))
        groups["activity"] = ui.column().classes("gap-0 w-full mb-3")
        with groups["activity"]:
            form_select(tooltip="What the chart in the image shows", label="Chart", options={p.key: p.label for p in image_parts.charts(have)},
                        value=image_parts.chosen_chart(self.filters, have), on_change=lambda e: self._set_export_chart(e.value), classes="w-full")
        groups["boards"] = ui.column().classes("gap-0 w-full mb-3")
        with groups["boards"]:
            ui.label("Lists").classes("mst-option-label")
            ui.label("Open a group to pick from it. They appear in the order you pick them.").classes("mst-muted mb-1")
            by_group: Dict[str, List[Tuple[str, str]]] = {}
            for part in image_parts.lists(have):
                by_group.setdefault(part.group, []).append((part.key, part.label))
            folds: Dict[str, Any] = {}

            def count() -> None:
                chosen = image_parts.chosen_lists(self.filters, have)
                for group, items in by_group.items():
                    n = sum(key in chosen for key, _label in items)
                    folds[group].set_text(f"{group} ({n})" if n else group)

            for group, items in by_group.items():
                folds[group] = ui.expansion(group).props("dense").classes("mst-export-fold w-full")
                with folds[group]:
                    chips(items, image_parts.chosen_lists(self.filters, have), picker("export_lists", image_parts.chosen_lists, count))
            count()
        for key, group in groups.items():
            group.set_visibility(key not in hidden_sections)
        ui.label("Hidden viewers").classes("mst-option-label")
        self._export_hidden = ui.row().classes("items-center gap-2 mb-3 no-wrap w-full")
        self._render_export_hidden()

    def _set_export_chart(self, key: str) -> None:
        self.set_filter("export_chart", [key])
        self._render_export_preview()

    def _render_export_hidden(self) -> None:
        box = getattr(self, "_export_hidden", None)
        if box is None or box.is_deleted:
            return
        box.clear()
        names = self.hidden_viewers
        with box:
            text = ", ".join(names) if names else "None. Every viewer can appear in the rankings."
            ui.label(text).classes("mst-muted grow min-w-0 truncate").tooltip(text)
            ui.button("Edit", icon="person_off", on_click=self.edit_hidden_viewers).props("flat dense no-caps size=sm color=primary")

    def _render_export_status(self) -> None:
        if not getattr(self, "_export_status", None):
            return
        self._export_status.clear()
        if self.export_last_path:
            with self._export_status:
                ui.label("Last saved").classes("mst-option-label")
                ui.label(self.export_last_path).classes("mst-path")

    def _export_inputs(self, rng: DateRange) -> Tuple[Dict[str, Any], str, Dict[str, Any]]:
        from ...statistics_export import EXPORT_BOARDS, EXPORT_KPIS, EXPORT_SECTIONS, offered

        have = self.have or ()
        highlights, source = self.mgr.get_highlights_for_export(
            rng.start_ts, rng.end_ts, exclude_users=self.hidden_viewers, without=statistics_services.left_out(have) if have else ())
        if highlights.get("total_events") and source != "lifetime":
            highlights.update(statistics_highlights.clips(self.mgr, rng, have, self.hidden_viewers))
        tiles, lists = image_parts.chosen_tiles(self.filters, have), image_parts.chosen_lists(self.filters, have)
        sections = {key for key, _label in offered(EXPORT_SECTIONS, have)}

        ins = self.insights
        series = ins.timeseries(rng)
        totals = [0.0] * len(series["keys"])
        for et, row in series["types"].items():
            if et == "giveaway_draw_complete":
                continue
            for i, v in enumerate(row["count"]):
                totals[i] += v
        extra = {
            "activity_labels": series["labels"],
            "activity_values": totals,
            "activity_bucket": series["bucket"],
            "hidden_sections": [*(self.filters.get("export_hidden_sections") or []),
                                *(key for key, _label in EXPORT_SECTIONS if key not in sections)],
            # Lifetime totals only have these.
            "hidden_kpis": [key for key, _label in EXPORT_KPIS if key not in tiles],
            "hidden_boards": [key for key, _label in EXPORT_BOARDS if image_parts.OLD_LISTS[key] not in lists],
        }
        if self.comparing:
            cur, prev = ins.summary(rng), ins.summary(rng.previous())
            extra["deltas"] = {m.key: pct_change(Insights.metric_value(cur, m), Insights.metric_value(prev, m)) for m in metrics_for(self.have or ())}
        if highlights.get("total_events") and source != "lifetime":
            off = set(extra["hidden_sections"])
            reader = image_parts.Reader(self.mgr, rng, have, self.hidden_viewers, self.comparing)
            extra.update(image_parts.read(reader, [] if "kpis" in off else tiles, [] if "boards" in off else lists,
                                          image_parts.ACTIVITY if "activity" in off else image_parts.chosen_chart(self.filters, have),
                                          extra.get("deltas") or {}))
        return highlights, source, extra

    def _render_image(self, rng: DateRange):
        from ...statistics_export import render_highlights_image
        from ...theme_manager import get_theme_manager

        highlights, source, extra = self._export_inputs(rng)
        if not highlights.get("total_events"):
            return None, source
        streamer = self._channel_name()
        image = render_highlights_image(
            highlights,
            rng.start,
            rng.end,
            streamer_name=streamer,
            theme=get_theme_manager().get_theme(),
            layout=self.export_layout,
            extra=extra,
            source=source,
        )
        image.info["empty"] = extra.get("empty") or []
        return image, source

    @staticmethod
    def _channel_name() -> str:
        """Connected Twitch display name, else the stored streamer name."""
        try:
            from ... import twitch

            name = str(twitch.get_twitch_connection_status().get("user_name") or "").strip()
            if name and name not in ("N/A", "None", "Unknown"):
                return name
        except Exception:
            pass
        settings = dataobjects.state_manager.get_app_settings()
        return (getattr(settings, "streamer_name", "") or "Mycelian").strip() or "Mycelian"

    def _render_export_preview(self) -> None:
        """Draw the image again on a worker thread; the old one stays until the new one is there."""
        box = self._export_preview
        if gone(box):
            return
        self._preview_token += 1
        box.classes(add="is-busy")
        if not box.default_slot.children:
            with box:
                ui.spinner("dots").props("size=2rem")
        background_tasks.create(self._load_export_preview(box, self._preview_token), name="statistics_export_preview")

    def _preview_data(self) -> Tuple[str, str]:
        """(the image as a small JPEG for an <img>, what is missing from it); "" when there is nothing to export."""
        image, _source = self._render_image(self.date_range())
        if image is None:
            return "", ""
        preview = image.copy()
        preview.thumbnail((1280, 8000))
        buf = io.BytesIO()
        preview.convert("RGB").save(buf, "JPEG", quality=88)
        return base64.b64encode(buf.getvalue()).decode(), self._missing_text(image.info)

    @staticmethod
    def _missing_text(info: Dict[str, Any]) -> str:
        said = []
        if info.get("left_out"):
            said.append(f"No room for {', '.join(info['left_out'])}. Choose Long to show everything, or turn something off.")
        if info.get("empty"):
            said.append(f"Nothing in this range: {', '.join(info['empty'])}.")
        return " ".join(said)

    async def _load_export_preview(self, box: Any, token: int) -> None:
        data, missing, text = "", "", "Nothing to export for this range yet."
        try:
            data, missing = await run.io_bound(self._preview_data)
        except Exception as e:
            logger.error("Highlights preview failed: %s", e, exc_info=True)
            text = "Couldn't draw the preview. Details are in the log."
        if token != self._preview_token or gone(box):
            return
        box.classes(remove="is-busy")
        box.clear()
        self._export_note.set_text(missing)
        self._export_note.set_visibility(bool(missing))
        with box:
            if data:
                ui.html(f'<img alt="Highlights preview" src="data:image/jpeg;base64,{data}">', sanitize=False).classes("w-full")
            else:
                empty(text, "image_not_supported")

    async def _export_save(self) -> None:
        from ...path_utils import get_data_path

        rng = self.date_range()
        try:
            image, source = await run.io_bound(self._render_image, rng)
            if image is None:
                notify(
                    "No events were recorded in this date range.",
                    type="info",
                    source="statistics",
                    title="Nothing to export",
                    hint="Pick a wider date range.",
                )
                return
            export_dir = get_data_path("exports")
            os.makedirs(export_dir, exist_ok=True)
            suffix = "" if self.export_layout == "wide" else f"_{self.export_layout}"
            path = os.path.join(export_dir, f"highlights_{rng.start:%Y%m%d}_{rng.end:%Y%m%d}{suffix}.png")
            await run.io_bound(lambda: image.convert("RGB").save(path, "PNG"))
            self.export_last_path = path
            self._render_export_status()
            note = " Numbers are lifetime totals because the event log has nothing in this range." if source == "lifetime" else ""
            notify(
                f"Saved to {path}.{note}",
                type="success",
                source="statistics",
                title="Highlights image saved",
                actions=[
                    {"kind": "call", "label": "Open folder", "icon": "folder_open", "fn": self._open_exports_folder},
                    {"kind": "copy", "text": path, "label": "Copy path"},
                ],
            )
        except Exception as e:
            logger.error("Error exporting highlights: %s", e, exc_info=True)
            notify(
                "",
                type="error",
                source="statistics",
                title="Couldn't save the highlights image",
                hint="Check there's free space and the Mycelian data folder is writable, then try again.",
                details=f"{type(e).__name__}: {e}",
            )

    def _open_exports_folder(self) -> None:
        from pathlib import Path

        from ...path_utils import get_data_path, reveal_in_file_manager

        path = Path(self.export_last_path) if self.export_last_path else Path(get_data_path("exports"))
        try:
            os.makedirs(get_data_path("exports"), exist_ok=True)
            reveal_in_file_manager(path)
        except Exception as e:
            logger.debug("Could not open exports folder: %s", e)
            notify(
                f"It's at {path}.",
                type="warning",
                source="files",
                title="Couldn't open the exports folder",
                hint="Open it yourself in your file manager.",
                actions=[{"kind": "copy", "text": str(path), "label": "Copy path"}],
            )
