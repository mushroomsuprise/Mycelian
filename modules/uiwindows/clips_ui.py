# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""The Clips window: every Twitch clip of the channel, with filters and a video player.

Opened from Settings > Twitch and the command palette, in a native window of its own
(``clips_window.py``) or, without one, as a dialog. ``clip_library.py`` has the clips. The player
itself is ``assets/default_assets/clips_player.js``: it gets one clip at a time from here and reports
back with ``clips`` events, so the order of the clips is only kept in Python.
"""

from __future__ import annotations

import asyncio
import json
import logging
import random
import time
import webbrowser
from datetime import datetime
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from nicegui import run, ui

from .. import clip_library as lib, statistics_jobs, twitch_overlay_data
from ..background_writer import BackgroundWriter
from ..help_system.help_render import inject_page_stylesheet, promote_color_importance, scope_selectors
from ..notification_engine import nav_actions_settings, notify
from ..ui_buttons import outline_button, primary_button
from ..ui_kit import esc, gone as _gone, icon_span
from ..ui_tooltip import icon_label, tip
from .clips_styles import CLIPS_CSS, CLIPS_MENU_CSS
from .clips_window import CLIPS
from .tabs.integration_ui import IntegrationPage, copy_to_clipboard, hint, icon_html, page_dialog

logger = logging.getLogger(__name__)

HEAD: Dict[str, Any] = dict(title="Clips", subtitle="Every clip of your Twitch channel", icon="movie", help_topic="twitch_clips",
                            help_tooltip="Clips help")
PAGE = 48        # clips drawn at once
UP_NEXT = 30
MENU_ROWS = 40
CHECK_S = 1.0
REDRAW_S = 3.0       # while clips come in
IDLE_CHECK_S = 60.0
ASK_AGAIN_S = 600.0  # an empty list is checked again when the window opens, but not every time

_writer = BackgroundWriter("clip-marks")
_script_shared = False


def _manager() -> Any:
    from ..statistics_manager import get_statistics_manager

    return get_statistics_manager()


def inject_clip_styles() -> None:
    inject_page_stylesheet("mycelian-clips", promote_color_importance(scope_selectors(CLIPS_CSS, ".clp")))
    inject_page_stylesheet("mycelian-clips-menus", CLIPS_MENU_CSS)


def _script() -> str:
    from ..path_utils import get_assets_path

    try:
        with open(get_assets_path("default_assets/clips_player.js"), encoding="utf-8") as fh:
            return fh.read()
    except OSError as exc:
        logger.error("The clip player's script is missing: %s", exc)
        return ""


# ----- pieces of HTML -------------------------------------------------------------------------


def length_text(seconds: float) -> str:
    whole = int(seconds)
    return f"{whole // 60}:{whole % 60:02d}"


def _date(when: float) -> str:
    d = datetime.fromtimestamp(when)
    return f"{d.day} {d:%b %Y}"


def _count(n: int, one: str, many: str = "") -> str:
    return f"{n:,} {one if n == 1 else many or one + 's'}"


def _ago(seconds: float) -> str:
    if seconds < 90:
        return "just now"
    for size, name in ((86400, "day"), (3600, "hour"), (60, "minute")):
        if seconds >= size:
            return f"{_count(int(seconds // size), name)} ago"
    return "just now"


def picture_html(clip: lib.Clip, marks: str = "") -> str:
    # Not loading="lazy": WebKit may never start a lazy image added to an open page.
    img = (f'<img src="{esc(clip.picture)}" alt="" referrerpolicy="no-referrer" onerror="this.remove()">'
           if clip.picture.startswith("https://") else "")
    return f'<span class="clp-pic">{img}{marks}<span class="clp-tag is-right">{length_text(clip.duration)}</span></span>'


def card_html(clip: lib.Clip, now: float) -> str:
    marks = (f'<span class="clp-tag is-left">{icon_html("visibility")}{clip.views:,}</span>'
             + ('<span class="clp-new">New</span>' if clip.is_new(now) else "")
             + f'<span class="clp-hover">{icon_html("play_arrow")}</span>')
    star = "Remove from favorites" if clip.favorite else "Add to favorites"
    return (f'<div class="clp-card"><button type="button" class="clp-open" data-clip="{esc(clip.id)}">{picture_html(clip, marks)}'
            f'<span class="clp-title" title="{esc(clip.title)}">{esc(clip.title)}</span><span class="clp-sub">{esc(clip.category)}</span>'
            f'<span class="clp-sub">Clipped by {esc(clip.by)} · {_date(clip.when)}</span></button>'
            f'<button type="button" class="clp-star{" is-on" if clip.favorite else ""}" data-star="{esc(clip.id)}" aria-pressed="{str(clip.favorite).lower()}" '
            f'aria-label="{star}" title="{star}">{icon_html("star" if clip.favorite else "star_border")}</button></div>')


def line_html(clip: lib.Clip, at: int, now_playing: bool) -> str:
    return (f'<button type="button" class="clp-line{" is-now" if now_playing else ""}" data-at="{at}"{" aria-current=true" if now_playing else ""}>'
            f'{picture_html(clip)}<span class="clp-linetext"><span class="clp-title">{esc(clip.title)}</span>'
            f'<span class="clp-sub">{esc(clip.by)} · {_count(clip.views, "view")}</span><span class="clp-sub">{esc(clip.category)}</span></span></button>')


_GRID_CLICK = ("(e) => { const s = e.target.closest('[data-star]'), c = e.target.closest('[data-clip]');"
               " if (s) { emit('star', s.dataset.star); } else if (c) { emit('play', c.dataset.clip); } }")
# In the page, because the grid is already hidden when a question from Python arrives.
_KEEP_SCROLL = "(e) => { const b = e.currentTarget.closest('.itg-body'); if (b) { b.dataset.clips = b.scrollTop; } }"
_LIST_CLICK = "(e) => { const c = e.target.closest('[data-at]'); if (c) { emit(Number(c.dataset.at)); } }"


def _link(label: str, run_it: Callable[[], Any], icon: str = "") -> None:
    with ui.element("button").props("type=button").classes("clp-link").on("click", run_it):
        ui.html(f"{icon_html(icon) if icon else ''}{esc(label)}", sanitize=False).classes("clp-link")


class ClipsWindow:
    def __init__(self) -> None:
        self.library = lib.Library()
        self.filters = lib.Filters()
        self.shown: List[lib.Clip] = []
        self.limit = PAGE
        self.queue: List[lib.Clip] = []
        self.at = -1
        self.shuffled = False
        self.full = False
        self.state: Dict[str, Any] = lib.clean_preferences({})
        self.loaded = False
        self._turn = 0          # a later click makes the answer for an earlier clip useless
        self._typing = 0
        self._checking = False
        self._asked = 0.0
        self._no_answer = False
        self._next_check = 0.0
        self._signature = lib.Signature()
        self._reading = False
        self._save_button: Any = None
        self._open_menu: Any = None
        self.dialog: Any = None

    # ----- building ---------------------------------------------------------------------------

    def build(self, parent: Any) -> None:
        """Fill the page of the native window."""
        page = IntegrationPage(parent, "", **HEAD)
        page.root.classes("is-window is-page")
        self._fill(page)

    def open(self) -> None:
        """As a dialog in the app's page."""
        self.dialog, page = page_dialog(**HEAD, width=1240)
        self._fill(page)
        # Not "hide": page_dialog deletes the window then, and nothing reaches the player any more.
        self.dialog.on_value_change(lambda e: None if e.value else self._closed())
        self.dialog.open()

    def _fill(self, page: IntegrationPage) -> None:
        self.page = page
        inject_clip_styles()
        self._load_script()
        with self.page.head:
            refresh = ui.button(icon="refresh", on_click=self.check_twitch).props("flat round dense size=sm").props(
                icon_label("Check Twitch for new clips")).classes("itg-ibtn")
            refresh.move(target_index=3)  # before the help and close buttons
        with self.page.wide(top=True), ui.element("div").classes("clp"):
            self.browse = ui.element("div").on("click", js_handler=_KEEP_SCROLL)
            with self.browse:
                with ui.element("div").classes("clp-tools"):
                    self.bar = ui.element("div").classes("clp-bar")
                    self.count = ui.element("div").classes("clp-count")
                self.grid = ui.html("", sanitize=False).classes("clp-grid")
                self.grid.on("click", lambda e: self._grid_click(*e.args), js_handler=_GRID_CLICK)
                self.foot = ui.element("div")
            self.watch = ui.element("div")
            self._build_watch()
            self.watch.set_visibility(False)
        self._build_bar()
        with self.foot:
            ui.label("Loading your clips…").classes("clp-empty")
        with self.page.root:
            ui.timer(0.05, self._start, once=True)
            ui.timer(CHECK_S, self._tick)

    def _load_script(self) -> None:
        global _script_shared
        script = _script()
        if not script:
            return
        if not _script_shared:
            ui.add_head_html(f"<script>{script}</script>", shared=True)
            _script_shared = True
        ui.run_javascript(script)  # does nothing when the page has it already

    def _build_watch(self) -> None:
        with self.watch:
            with ui.element("div").classes("clp-watchhead"):
                _link("All clips", self.back, "arrow_back")
                self.where = ui.html("", sanitize=False)
            with ui.element("div").classes("clp-watch"):
                with ui.element("div").style("min-width:0"):
                    self.player = ui.element("div").on("clips", lambda e: self._from_player(e.args), js_handler="(e) => emit(e.detail)")
                    self.about = ui.html("", sanitize=False)
                    self.actions = ui.element("div").classes("clp-actions")
                    self.note = ui.element("div")
                with ui.element("div").classes("clp-side"), ui.element("div").classes("clp-sidebox"):
                    with ui.element("div").classes("clp-sidehead"):
                        self.next_head = ui.html("Up next", sanitize=False)
                        ui.element("div").classes("clp-gap")
                        self.autoplay = ui.switch("Autoplay", value=True, on_change=lambda e: self._set_autoplay(bool(e.value))).props("dense size=sm")
                        tip(self.autoplay, "Play the next clip by itself")
                    self.next_list = ui.html("", sanitize=False).classes("clp-list")
                    self.next_list.on("click", lambda e: self.play_at(int(e.args)), js_handler=_LIST_CLICK)

    def _js(self, method: str, *args: Any) -> None:
        """Call the player. Nothing happens when the window has closed."""
        if not _gone(self.player):
            values = "".join(f", {json.dumps(a)}" for a in args)
            self.player.client.run_javascript(
                f"window.MycelianClips && MycelianClips.call({json.dumps(self.player.html_id)}, {json.dumps(method)}{values})")

    # ----- loading ----------------------------------------------------------------------------

    def _read(self) -> Tuple[lib.Library, Dict[str, Any], lib.Signature]:
        manager = _manager()
        return lib.load(manager), lib.preferences(manager), lib.signature(manager)

    async def _start(self) -> None:
        await self.reload()
        if _gone(self.grid):
            return
        self.autoplay.set_value(self.state["autoplay"])
        self.player.client.run_javascript(
            f"window.MycelianClips && MycelianClips.mount({json.dumps(self.player.html_id)}, {json.dumps(self.state)})")
        if not self.library.clips and not (self.library.complete and time.time() - self.library.updated < ASK_AGAIN_S):
            self._ask_twitch()

    async def reload(self) -> None:
        if self._reading:
            return
        self._reading = True
        try:
            library, state, signature = await run.io_bound(self._read)
        except Exception:
            logger.warning("The clips could not be read", exc_info=True)
            if not _gone(self.foot) and not self.loaded:
                self._message("Your clips couldn't be read. Close this window and open it again.")
            return
        finally:
            self._reading = False
        if _gone(self.grid):
            return
        if not self.loaded:
            self.state = state
        self.library, self._signature, self.loaded = library, signature, True
        known = {c.id: c for c in library.clips}
        self.queue = [known.get(c.id, c) for c in self.queue]
        if self._open_menu is None:  # building the filters again would close it
            self._build_bar()
        self.show()
        self._status()

    def _status(self) -> None:
        pills = [("ok", _count(len(self.library.clips), "clip"))]
        if self._checking:
            pills.append(("busy", "Checking Twitch…"))
        elif self._no_answer:
            pills.append(("warn", "Twitch didn't answer"))
        elif self.library.updated and not self.library.complete:
            pills.append(("busy", "Still reading older clips"))
        elif self.library.updated:
            pills.append(("off", f"Updated {_ago(time.time() - self.library.updated)}"))
        self.page.set_status(pills)

    def _ask_twitch(self) -> bool:
        if not statistics_jobs.twitch_ready():
            return False
        statistics_jobs.run_soon("clips")
        self._checking, self._asked, self._no_answer = True, time.time(), False
        self._next_check = 0.0
        self._status()
        return True

    def check_twitch(self) -> None:
        if not self._ask_twitch():
            notify("Connect your main account first.", type="warning", source="twitch", title="Twitch isn't connected",
                   actions=nav_actions_settings("Twitch"))

    async def _tick(self) -> None:
        """Show new clips while Twitch is being read; look now and then otherwise."""
        now = time.monotonic()
        if not self.loaded or self._reading or _gone(self.grid) or now < self._next_check:
            return
        busy = statistics_jobs.busy("clips")  # before reading, so the last reading has everything
        asked = self._asked
        self._next_check = now + (IDLE_CHECK_S if not busy else REDRAW_S if self.library.clips else 0.0)
        try:
            signature = await run.io_bound(lambda: lib.signature(_manager()))
        except Exception:
            logger.debug("The clips could not be checked", exc_info=True)
            self._next_check = now + REDRAW_S
            return
        if self._checking and not busy and asked == self._asked:  # not when asked again meanwhile
            self._checking = False
            self._no_answer = signature.updated < self._asked - 1
        if signature != self._signature:
            await self.reload()
        elif not _gone(self.grid):
            self._status()

    # ----- filters ----------------------------------------------------------------------------

    def _build_bar(self) -> None:
        """The row of filters. Built again after each choice, except for the search field."""
        if _gone(self.bar):
            return
        f, clips = self.filters, self.library.clips
        if not self.bar.default_slot.children:
            with self.bar, ui.element("label").classes("clp-search"):
                ui.html(icon_html("search"), sanitize=False)
                ui.element("input").props('type="search" placeholder="Search clips" aria-label="Search clips"').on(
                    "input", lambda e: self._search(e.args), js_handler="(e) => emit(e.target.value)")
            with self.bar:
                self.pills = ui.element("div").style("display:contents")
        self.pills.clear()
        with self.pills:
            periods = lib.periods(clips)
            self._pill("date_range", "Date", "" if f.period == "all" else periods.get(f.period, ""), lambda: self._set(period="all"),
                       lambda m: self._single(m, periods, f.period, "period"))
            names = {key: name for key, name, _n in lib.categories(clips)}
            self._pill("sports_esports", "Category", self._picked(f.categories, names), lambda: self._set(categories=set()),
                       lambda m: self._several(m, lib.categories(clips), "categories", "Find a category"))
            people = {key: name for key, name, _n in lib.makers(clips)}
            self._pill("person", "Clipped by", self._picked(f.makers, people), lambda: self._set(makers=set()),
                       lambda m: self._several(m, lib.makers(clips), "makers", "Find a person"))
            self._pill("timer", "Length", lib.LENGTHS[f.length] if f.length else "", lambda: self._set(length=""),
                       lambda m: self._single(m, lib.LENGTHS, f.length, "length"))
            self._toggle("star", "Favorites", "favorites")
            self._toggle("fiber_new", "Not watched", "unwatched")
            ui.element("div").classes("clp-gap")
            self._pill("sort", "Sort", lib.SORTS[f.sort], None, lambda m: self._single(m, lib.SORTS, f.sort, "sort"))

    @staticmethod
    def _picked(keys: Any, names: Dict[str, str]) -> str:
        if len(keys) == 1:
            return names.get(next(iter(keys)), "1 chosen")
        return f"{len(keys)} chosen" if keys else ""

    def _pill(self, icon: str, label: str, value: str, clear: Optional[Callable[[], None]], fill: Callable[[Any], None]) -> None:
        """A filter with a menu. ``clear``: what the cross does; without one the value isn't a filter (sorting)."""
        on = bool(value and clear)
        with ui.element("div").classes("clp-pill" + (" is-on" if on else "")):
            with ui.element("button").props("type=button aria-haspopup=true"):
                text = f"{esc(label)}: <b>{esc(value)}</b>" if value else esc(label)
                ui.html(f'{icon_html(icon)}<span>{text}</span>{"" if on else icon_html("expand_more")}', sanitize=False).classes("clp-pill-text")
                with ui.menu().classes("clp-menu").props("no-focus") as menu:
                    menu.on_value_change(lambda e: setattr(self, "_open_menu", menu if e.value else None))
                    fill(menu)
            if on:
                x = ui.element("button").props("type=button").props(icon_label(f"Clear {label.lower()}")).classes("clp-pill-x").on("click", clear)
                with x:
                    ui.html(icon_html("close"), sanitize=False)

    def _toggle(self, icon: str, label: str, name: str) -> None:
        on = bool(getattr(self.filters, name))
        with ui.element("div").classes("clp-pill" + (" is-on" if on else "")):
            b = ui.element("button").props(f"type=button aria-pressed={str(on).lower()}").on("click", lambda: self._set(**{name: not on}))
            with b:
                ui.html(f"{icon_html(icon)}<span>{esc(label)}</span>", sanitize=False).classes("clp-pill-text")

    def _option(self, name: str, on: bool, icon: str, pick: Callable[[], None], count: str = "") -> None:
        b = ui.element("button").props(f"type=button aria-pressed={str(on).lower()}").classes("clp-opt" + (" is-on" if on else "")).on("click", pick)
        with b:
            ui.html(f'{icon_span(icon)}<span class="n">{esc(name)}</span>{f"<em>{esc(count)}</em>" if count else ""}', sanitize=False)

    def _single(self, menu: Any, options: Dict[str, str], current: str, name: str) -> None:
        for key, label in options.items():
            def pick(k: str = key) -> None:
                menu.close()
                self._set(**{name: k})
            self._option(label, key == current, "radio_button_checked" if key == current else "radio_button_unchecked", pick)

    def _several(self, menu: Any, options: List[Tuple[str, str, int]], name: str, find: str) -> None:
        """A list to tick. The choice counts right away; the menu stays open until it is closed."""
        chosen: set = set(getattr(self.filters, name))
        words = {"text": ""}
        if len(options) > 8:
            ui.element("input").props(f'type="search" placeholder="{find}" aria-label="{find}"').on(
                "input", lambda e: (words.update(text=str(e.args or "")), draw()), js_handler="(e) => emit(e.target.value)")
        box = ui.element("div")

        def draw() -> None:
            text = words["text"].casefold().strip()
            found = sorted((o for o in options if text in o[1].casefold()), key=lambda o: o[0] not in chosen)
            box.clear()
            with box:
                if not found:
                    ui.label("Nothing found." if options else "No clips yet.").classes("clp-note")
                for key, label, n in found[:MENU_ROWS]:
                    self._option(label, key in chosen, "check_box" if key in chosen else "check_box_outline_blank",
                                 lambda k=key: toggle(k), _count(n, "clip"))
                if len(found) > MENU_ROWS:
                    ui.label(f"{len(found) - MENU_ROWS:,} more. Search to find them.").classes("clp-note")

        def toggle(key: str) -> None:
            chosen.symmetric_difference_update({key})
            self._set(rebuild=False, **{name: set(chosen)})
            draw()

        draw()
        # The pill shows the choice once the menu is out of the way: building it again would close the menu.
        menu.on_value_change(lambda e: None if e.value or chosen == before else self._build_bar())
        before = set(chosen)

    def _set(self, rebuild: bool = True, **changes: Any) -> None:
        for name, value in changes.items():
            setattr(self.filters, name, value)
        self.limit = PAGE
        if rebuild:
            self._build_bar()
        self.show()

    async def _search(self, text: Any) -> None:
        self._typing = turn = self._typing + 1
        await asyncio.sleep(0.2)
        if turn == self._typing and not _gone(self.grid):
            self._set(rebuild=False, text=str(text or ""))

    def clear_filters(self) -> None:
        self.filters.clear()
        self.bar.clear()  # the search field too
        self._set()

    # ----- the grid ---------------------------------------------------------------------------

    def show(self) -> None:
        if _gone(self.grid):
            return
        self.shown = lib.arrange(self.library.clips, self.filters)
        self._draw_grid()
        self.count.clear()
        if not self.library.clips:
            return
        with self.count:
            ui.html(f"<b>{_count(len(self.shown), 'clip')}</b> · {_count(sum(c.views for c in self.shown), 'view')}", sanitize=False)
            if self.filters.active():
                _link("Clear filters", self.clear_filters)
            ui.element("div").classes("clp-gap")
            if self.shown:
                outline_button("Shuffle", self.shuffle, icon="shuffle").props("dense").classes("px-3")
                primary_button("Play all", lambda: self.play(self.shown), icon="play_arrow").props("dense").classes("px-3")

    def _draw_grid(self) -> None:
        now = time.time()
        self.grid.set_content("".join(card_html(c, now) for c in self.shown[:self.limit]))
        self.foot.clear()
        if not self.library.clips:
            self._message(self._why_empty())
        elif not self.shown:
            self._message("No clip matches these filters.")
        elif len(self.shown) > self.limit:
            with self.foot, ui.element("div").classes("clp-more"):
                outline_button(f"Show more ({len(self.shown) - self.limit:,})", self.more, icon="expand_more").props("dense").classes("px-3")

    def _why_empty(self) -> str:
        if not statistics_jobs.twitch_ready():
            return "Connect your main account in Settings > Twitch to see your clips."
        if self.library.complete:
            return "Nobody made a clip on your channel yet."
        return "Reading your clips from Twitch. The first time takes a few minutes if you have a lot of them."

    def _message(self, text: str) -> None:
        self.foot.clear()
        with self.foot:
            ui.label(text).classes("clp-empty")

    def more(self) -> None:
        self.limit += PAGE
        self._draw_grid()

    def _grid_click(self, what: str, clip_id: str) -> None:
        at = next((i for i, c in enumerate(self.shown) if c.id == clip_id), None)
        if at is None:
            return
        if what == "star":
            clip = self.shown[at]
            self.favorite(clip)
            if self.filters.favorites:
                self.show()
            else:
                self._swap_card(clip)
        else:
            self.play(self.shown, at)

    def _swap_card(self, clip: lib.Clip) -> None:
        """Draw one card again in the page. Sending the whole grid would load every picture again."""
        self.grid.client.run_javascript(
            f"(() => {{ const c = document.getElementById({json.dumps(self.grid.html_id)})?.querySelector('[data-star=' + CSS.escape({json.dumps(clip.id)}) + ']')"
            f"?.closest('.clp-card'); if (c) {{ c.outerHTML = {json.dumps(card_html(clip, time.time()))}; }} }})()")

    # ----- playing ----------------------------------------------------------------------------

    def shuffle(self) -> None:
        clips = list(self.shown)
        random.shuffle(clips)
        self.play(clips, shuffled=True)

    def play(self, clips: Sequence[lib.Clip], at: int = 0, shuffled: bool = False) -> None:
        """Watch these clips one after the other, beginning with number *at*."""
        if not clips:
            return
        self.queue, self.shuffled = list(clips), shuffled
        self.browse.set_visibility(False)
        self.watch.set_visibility(True)
        self.play_at(at)

    def _scroll_back(self) -> None:
        """To where the grid was when a clip was picked."""
        self.grid.client.run_javascript(
            f"requestAnimationFrame(() => {{ const b = document.getElementById({json.dumps(self.grid.html_id)})?.closest('.itg-body');"
            " if (b) { b.scrollTop = Number(b.dataset.clips || 0); } })")

    def _around(self) -> Tuple[bool, Optional[Dict[str, str]]]:
        following = self.queue[self.at + 1] if self.at + 1 < len(self.queue) else None
        return self.at > 0, {"title": following.title, "picture": following.picture} if following else None

    def play_at(self, at: int) -> None:
        if not 0 <= at < len(self.queue) or _gone(self.player):
            return
        self.at = at
        self._turn += 1
        clip = self.queue[at]
        self._js("wait", self._clip_data(clip))
        self._draw_watch()
        with self.page.root:
            ui.timer(0, lambda t=self._turn: self._load(t, clip), once=True)

    def _clip_data(self, clip: lib.Clip, src: str = "") -> Dict[str, Any]:
        before, following = self._around()
        return {"id": clip.id, "title": clip.title, "sub": f"Clipped by {clip.by} · {clip.category}", "src": src, "duration": clip.duration,
                "poster": clip.picture if clip.picture.startswith("https://") else "", "prev": before, "next": following}

    async def _load(self, turn: int, clip: lib.Clip) -> None:
        src = await run.io_bound(twitch_overlay_data.video_url, clip.id)
        if turn != self._turn or _gone(self.player):
            return
        self._show_clip(clip, src if src.startswith("https://") else "")
        if src and self.at + 1 < len(self.queue):
            # Twitch takes a moment to make a link: have the next one ready.
            await run.io_bound(twitch_overlay_data.video_url, self.queue[self.at + 1].id)

    def _show_clip(self, clip: lib.Clip, src: str) -> None:
        self._js("load", self._clip_data(clip, src))
        if self._save_button is not None:
            self._save_button.set_enabled(bool(src))
        self.note.clear()
        if not src:
            from ..twitch_goals import scope_status

            with self.note:
                if scope_status("channel:manage:clips") == "missing":
                    hint("This is Twitch's own player. Click Connect in Settings > Twitch once to get Mycelian's player, autoplay and Save video.")
                else:
                    hint("Twitch has no video link for this clip right now, so it plays in Twitch's own player.")

    def _draw_watch(self) -> None:
        clip, total = self.queue[self.at], len(self.queue)
        order = "shuffled" if self.shuffled else "by title" if self.filters.sort == "title" else f"{lib.SORTS[self.filters.sort].lower()} first"
        self.where.set_content(f"{_count(total, 'clip')} · {esc(order)}")
        self.about.set_content(
            f'<div class="clp-h">{esc(clip.title)}</div><div class="clp-meta"><span>{icon_html("person")}Clipped by {esc(clip.by)}</span>'
            f'<span>{icon_html("sports_esports")}{esc(clip.category)}</span><span>{icon_html("visibility")}{_count(clip.views, "view")}</span>'
            f'<span>{icon_html("event")}{_date(clip.when)}</span></div>')
        self.note.clear()
        self._draw_actions(clip, can_save=False)
        self._draw_next()

    def _draw_actions(self, clip: lib.Clip, can_save: bool) -> None:
        self.actions.clear()
        with self.actions:
            primary_button("Copy link", lambda: copy_to_clipboard(clip.url, "Clip link copied"), icon="link").props("dense").classes("px-3")
            self._save_button = outline_button("Save video", lambda: self.save(clip), icon="download").props("dense").classes("px-3")
            self._save_button.set_enabled(can_save)
            outline_button("Favorite", lambda: self._favorite_here(clip), icon="star" if clip.favorite else "star_border").props(
                f"dense aria-pressed={str(clip.favorite).lower()}").classes("px-3")
            outline_button("Open on Twitch", lambda: webbrowser.open(clip.url), icon="open_in_new").props("dense").classes("px-3")

    def _draw_next(self) -> None:
        self.next_head.set_content(f"Up next <small>{self.at + 1:,} of {len(self.queue):,}</small>")
        self.next_list.set_content("".join(line_html(c, i, i == self.at) for i, c in enumerate(self.queue[self.at:self.at + UP_NEXT], self.at)))

    def _from_player(self, event: Any) -> None:
        event = event if isinstance(event, dict) else {}
        what, clip = event.get("do"), self.queue[self.at] if 0 <= self.at < len(self.queue) else None
        if what in ("next", "ended"):
            self.play_at(self.at + 1)
        elif what == "prev":
            self.play_at(self.at - 1)
        elif what == "full":
            self._set_full(bool(event.get("on")))
        elif what == "state":
            self._remember(**{k: event[k] for k in ("volume", "muted", "speed") if k in event})
        elif clip is None or event.get("id") != clip.id:
            return
        elif what == "played" and not clip.watched:
            clip.watched = True
            _writer.submit(f"watched:{clip.id}", lambda: lib.set_watched(_manager(), clip.id))
        elif what == "failed":
            self._show_clip(clip, "")

    def _remember(self, **changes: Any) -> None:
        self.state = lib.clean_preferences({**self.state, **changes})
        state = dict(self.state)
        _writer.submit("preferences", lambda: lib.save_preferences(_manager(), state))

    def _set_autoplay(self, on: bool) -> None:
        if on != self.state["autoplay"]:
            self._remember(autoplay=on)
        self._js("autoplay", on)

    def _set_full(self, on: bool) -> None:
        if on != self.full:
            self.full = on
            CLIPS.call("fullscreen", on)

    def _stop(self) -> None:
        self._turn += 1
        if self.full:
            self._js("setFull", False)
            self._set_full(False)

    def back(self) -> None:
        """To the grid, which now knows what was watched."""
        self._stop()
        self._js("stop")
        self.watch.set_visibility(False)
        self.browse.set_visibility(True)
        self.show()
        self._scroll_back()

    def _closed(self) -> None:
        self._stop()
        self._js("destroy")

    # ----- favorites and saving ---------------------------------------------------------------

    def favorite(self, clip: lib.Clip) -> None:
        on = clip.favorite = not clip.favorite
        _writer.submit(f"favorite:{clip.id}", lambda: lib.set_favorite(_manager(), clip.id, on))

    def _favorite_here(self, clip: lib.Clip) -> None:
        # Reading the clips again makes new objects: change the one that is in the list now.
        current = next((c for c in self.library.clips if c.id == clip.id), clip)
        self.favorite(current)
        if self.queue[self.at].id == current.id:
            self.queue[self.at] = current
            self._draw_actions(current, can_save=self._save_button.enabled)

    async def save(self, clip: lib.Clip) -> None:
        button = self._save_button
        button.props("loading")
        try:
            path = await run.io_bound(lib.save_video, clip)
        except lib.SaveProblem as exc:
            notify(str(exc), type="error", source="twitch", title="Couldn't save the video")
            return
        except Exception as exc:
            logger.warning("A clip could not be saved", exc_info=True)
            notify("Try again in a minute.", type="error", source="twitch", title="Couldn't save the video", details=type(exc).__name__)
            return
        finally:
            if not _gone(button):
                button.props(remove="loading")
        notify(f"Saved to {path}.", type="success", source="twitch", title="Clip saved", actions=[
            {"kind": "call", "label": "Open folder", "icon": "folder_open", "fn": lambda: _show_file(path)},
            {"kind": "copy", "text": str(path), "label": "Copy path"}])


def _show_file(path: Any) -> None:
    from ..path_utils import reveal_in_file_manager

    try:
        reveal_in_file_manager(path)
    except Exception as exc:
        logger.debug("Could not open the folder: %s", exc)
        notify(f"It's at {path}.", type="warning", source="files", title="Couldn't open the folder", hint="Open it yourself in your file manager.")


def open_clips() -> Optional[ClipsWindow]:
    """Open the Clips window or bring it to the front. Returns the dialog where there are no native windows."""
    if CLIPS.open():
        return None
    window = ClipsWindow()
    window.open()
    return window


# ----- the section on the Twitch page -----------------------------------------------------------


class ClipsSection:
    """The newest clips and the button to the window, for Settings > Twitch."""

    def __init__(self) -> None:
        inject_clip_styles()
        with ui.element("div").classes("clp").style("padding:0"):
            self.strip = ui.html("", sanitize=False).classes("clp-strip")
            self.strip.set_visibility(False)
            with ui.element("div").classes("clp-foot"):
                self.text = ui.html("", sanitize=False)
                primary_button("Open clips", open_clips, icon="play_arrow").props("dense no-wrap").classes("px-3")
        self._say("Every clip of your channel, with a player and filters.")

    def _say(self, sub: str) -> None:
        self.text.set_content(f'<div class="itg-row-title">Watch your clips</div><div class="itg-row-sub">{esc(sub)}</div>')

    async def refresh(self) -> None:
        try:
            found = await run.io_bound(lambda: lib.summary(_manager()))
        except Exception:
            logger.debug("The newest clips could not be read", exc_info=True)
            return
        if _gone(self.strip) or not found["clips"]:
            return
        newest = found["newest"]
        self.strip.set_content("".join(picture_html(c) for c in newest))
        self.strip.set_visibility(True)
        parts = [_count(found["clips"], "clip")]
        if found["unwatched"]:
            parts.append(f"{found['unwatched']:,} not watched yet")
        self._say(f"{', '.join(parts)}. Newest: {newest[0].title}")
