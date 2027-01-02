# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""The cards of one Statistics section, and the tools to arrange them.

:class:`CardBoard` puts up a frame per card at once and fills them one after another from a worker
thread, so the window never waits for the database. **Edit layout** adds a bar to every card (drag,
settings, hide) and a handle to change its width; everything the mouse does is also in the card's
menu for keyboard users.

*page* is the Statistics page (``statistics_tab.StatisticsTab``).
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from nicegui import background_tasks, run, ui

from ... import statistics_services as services
from ...statistics_card_types import RANGES, ROWS, SECTIONS, VIEWS, WIDTHS, CardData, CardSpec, Choice, Item, Query
from ...statistics_cards import by_key
from ...statistics_insights import DateRange
from ...ui_dialog_layout import confirm_dialog
from ...ui_kit import esc, gone
from ...ui_tooltip import icon_label
from .statistics_overview import HEAD_TOOLS, SPECIALS
from .statistics_views import Drawn, draw, empty, icon_html

logger = logging.getLogger(__name__)

LIVE_REST = 20  # a live update rests this many times as long as it took

_CLEAR_DROP = "el.classList.remove('is-drop-before', 'is-drop-after');"
_AFTER = "const r = el.getBoundingClientRect(); const after = (e.clientX - r.left) >= r.width / 2;"
_EDITING = "const el = e.currentTarget; if (!el.closest('.mst-board.is-editing')) return;"
DRAGSTART_JS = (f"(e) => {{ {_EDITING} e.dataTransfer.effectAllowed = 'move';"
                " e.dataTransfer.setData('text/plain', el.dataset.card); }")
DRAGOVER_JS = (f"(e) => {{ {_EDITING} e.preventDefault(); {_AFTER} {_CLEAR_DROP}"
               " el.classList.add(after ? 'is-drop-after' : 'is-drop-before'); }")
DRAGLEAVE_JS = f"(e) => {{ const el = e.currentTarget; if (!el.contains(e.relatedTarget)) {{ {_CLEAR_DROP} }} }}"
DROP_JS = (f"(e) => {{ {_EDITING} e.preventDefault(); {_AFTER} {_CLEAR_DROP}"
           " emit({card: e.dataTransfer.getData('text/plain'), after: after}); }")
# Follows the pointer and snaps to the nearest card width; reports it once, on release.
RESIZE_JS = """(e) => {
  e.preventDefault(); e.stopPropagation();
  const card = e.currentTarget.closest('.mst-frame'), column = card.parentElement.getBoundingClientRect().width / 6;
  const left = card.getBoundingClientRect().left, widths = %s;
  let width = 0;
  const move = (m) => {
    const want = (m.clientX - left) / column;
    width = widths.reduce((a, b) => Math.abs(b - want) < Math.abs(a - want) ? b : a);
    widths.forEach((w) => card.classList.toggle('mst-w' + w, w === width));
  };
  const stop = () => {
    window.removeEventListener('pointermove', move); window.removeEventListener('pointerup', stop);
    window.removeEventListener('pointercancel', stop);
    if (width) emit(width);
  };
  window.addEventListener('pointermove', move); window.addEventListener('pointerup', stop);
  window.addEventListener('pointercancel', stop);
}""" % list(WIDTHS)


@dataclass
class Frame:
    """One card on screen."""

    spec: CardSpec
    item: Item
    el: Any = None
    bar: Any = None                 # the Edit layout bar
    title: Any = None
    sub: Any = None
    tag: Any = None                 # what the card shows when that differs from the page
    note: Any = None
    body: Any = None
    inline: Dict[str, Dict[str, Any]] = field(default_factory=dict)
    data: Optional[CardData] = None
    drawn: Optional[Drawn] = None
    tool: Any = None


class CardBoard:
    def __init__(self, page: Any, section: str, editing: bool = False) -> None:
        self.page = page
        self.section = section
        self.editing = editing
        self.frames: Dict[str, Frame] = {}
        self.grid: Any = None
        self.tools: Any = None
        self.nothing: Any = None
        self._busy = False
        self._rest_until = 0.0

    # ----- building -----

    def build(self) -> None:
        self.tools = ui.element("div").classes("mst-edit-tools")
        self.nothing = empty("No cards here. Use Edit layout to add some.", "dashboard_customize")
        self.grid = ui.element("div").classes("mst-board" + (" is-editing" if self.editing else ""))
        for item in self.page.layout.shown(self.section, self.page.have):
            self._add_frame(item)
        self._draw_tools()
        self.load(list(self.frames.values()))

    def load(self, frames: Sequence[Frame]) -> None:
        """Read these cards from the database, one after another, and draw each as soon as it is there."""
        background_tasks.create(self._load(list(frames)), name="statistics_cards")

    def reload(self, frame: Frame) -> None:
        self.load([frame])

    def _add_frame(self, item: Item) -> Frame:
        spec = by_key()[item.card]
        frame = Frame(spec, item)
        self.frames[item.card] = frame
        with self.grid:
            frame.el = ui.element("div").classes(f"mst-frame mst-w{item.width}" + ("" if spec.bare else " mst-card"))
        frame.el.props(f"data-card={spec.key}")
        frame.el.on("dragstart", js_handler=DRAGSTART_JS)
        frame.el.on("dragover", js_handler=DRAGOVER_JS)
        frame.el.on("dragleave", js_handler=DRAGLEAVE_JS)
        frame.el.on("drop", lambda e, key=spec.key: self._dropped(key, e.args), js_handler=DROP_JS)
        with frame.el:
            frame.bar = ui.element("div").classes("contents")
            if not spec.bare:
                self._head(frame)
            frame.note = ui.label("").classes("mst-muted mb-2")
            frame.note.set_visibility(False)
            frame.body = ui.element("div").classes("mst-frame-body")
            with frame.body, ui.element("div").classes("mst-empty" + (" mst-card" if spec.bare else "")):
                ui.spinner("dots").props("size=2rem")
        self._mark(frame)
        if self.editing:
            self._edit_bar(frame)
        return frame

    def _head(self, frame: Frame) -> None:
        spec = frame.spec
        with ui.element("div").classes("mst-card-head"):
            with ui.column().classes("mst-card-name gap-0"):
                with ui.row().classes("items-center gap-2 no-wrap"):
                    ui.html(icon_html(spec.icon), sanitize=False).classes("mst-card-icon")
                    frame.title = ui.label(spec.title).classes("mst-card-title")
                    frame.tag = ui.label("").classes("mst-card-tag")
                frame.sub = ui.label(spec.sub).classes("mst-card-sub")
            with ui.row().classes("items-center gap-1 no-wrap"):
                for choice in spec.choices:
                    if choice.inline:
                        self._inline(frame, choice)
                if spec.key in HEAD_TOOLS:
                    frame.tool = HEAD_TOOLS[spec.key](self, frame)
                self._menu_button(frame, "more_vert")

    def _inline(self, frame: Frame, choice: Choice) -> None:
        buttons = frame.inline[choice.key] = {}
        with ui.element("div").classes("mst-seg"):
            for value, label in choice.options:
                buttons[value] = self.page.button(esc(label), "mst-seg-btn",
                                                  lambda v=value: self.set_option(frame, choice, v))

    # ----- reading and drawing -----

    def _query(self, frame: Frame, rng: DateRange, memo: Dict[Any, Any]) -> CardData:
        page = self.page
        return frame.spec.query(Query(page.mgr, frame.spec, frame.item, rng, page.comparing, page.have,
                                      page.hidden_viewers, page.query_extra(), memo))

    async def _load(self, frames: List[Frame], live: bool = False) -> None:
        memo: Dict[Any, Any] = {}
        rng: Optional[DateRange] = None
        for frame in frames:
            if gone(frame.el) or gone(self.grid):
                continue
            asked = frame.item
            try:
                rng = rng or await run.io_bound(self.page.date_range)
                data = await run.io_bound(self._query, frame, rng, memo)
            except Exception:
                logger.error("The statistics card %s could not be read", frame.spec.key, exc_info=True)
                data = None
            if gone(frame.el) or frame.item is not asked:
                continue  # hidden, or changed meanwhile: that change reads it again
            if data is None and live:
                continue  # keep what is on screen
            if live and data == frame.data:
                continue
            self._draw(frame, data)

    def _draw(self, frame: Frame, data: Optional[CardData]) -> None:
        kept, frame.data = frame.drawn, data
        frame.drawn = None
        try:
            if data is not None and data.has_content and kept is not None and kept.update(data):
                frame.drawn = kept
            else:
                frame.body.clear()
                with frame.body:
                    frame.drawn = self._draw_new(frame, data)
        except Exception:
            logger.error("The statistics card %s could not be drawn", frame.spec.key, exc_info=True)
            frame.body.clear()
            with frame.body:
                empty("This card could not be loaded. Details are in the log.", "error_outline")
        if data is not None:
            frame.note.set_text(data.note)
            frame.note.set_visibility(bool(data.note))
            if frame.sub is not None and not frame.spec.special:  # those write their own
                frame.sub.set_text(data.sub or frame.spec.sub)

    def _draw_new(self, frame: Frame, data: Optional[CardData]) -> Optional[Drawn]:
        if data is None:
            empty("This card could not be loaded. Details are in the log.", "error_outline")
        elif frame.spec.special:
            return SPECIALS[frame.spec.special](self, frame, data)
        elif not data.has_content:
            empty(data.empty or ("Nothing here in this range yet." if frame.spec.ranged else "Nothing here yet."), frame.spec.icon)
        else:
            return draw(frame.item.view, data, self.page.colors, self.page.open_viewer)
        return None

    def redraw(self, frame: Frame) -> None:
        """Draw the numbers already here again, after a change that needs no new ones."""
        if frame.data is not None and not gone(frame.el):
            self._draw(frame, frame.data)

    async def refresh(self) -> None:
        """Live update: read every card again and touch only those whose numbers changed."""
        began = time.monotonic()
        if self._busy or began < self._rest_until:
            return
        self._busy = True
        try:
            now = self.page.shows_now()
            await self._load([f for f in self.frames.values() if now or f.item.range or not f.spec.ranged], live=True)
        finally:
            self._busy = False
            # Years of events take seconds to add up: then update less often.
            done = time.monotonic()
            self._rest_until = done + LIVE_REST * (done - began)

    # ----- settings of a card -----

    def option(self, frame: Frame, key: str) -> str:
        chosen = dict(frame.item.options).get(key)
        choice = next(c for c in frame.spec.choices if c.key == key)
        allowed = [value for value, _label in self._options_of(choice)]
        return chosen if chosen in allowed else allowed[0]

    def _options_of(self, choice: Choice) -> Sequence[Tuple[str, str]]:
        return choice.offered(self.page.have)

    def metric(self) -> str:
        """The headline number that "Activity over time" shows."""
        frame = self.frames.get("trend")
        return self.option(frame, "metric") if frame else ""

    def select_metric(self, key: str) -> None:
        frame = self.frames.get("trend")
        if frame is None or key == self.metric():
            return
        self.set_option(frame, next(c for c in frame.spec.choices if c.key == "metric"), key)
        if "tiles" in self.frames:
            self.redraw(self.frames["tiles"])

    def set_option(self, frame: Frame, choice: Choice, value: str) -> None:
        item = self.page.layout.set_option(self.section, frame.spec.key, choice.key, value)
        self._changed(frame, item, read=not choice.draw_only)

    def change(self, frame: Frame, **changes: Any) -> None:
        """Change a card's view, rows, period, services or width."""
        if all(getattr(frame.item, k) == v for k, v in changes.items()):
            return
        item = self.page.layout.change(self.section, frame.spec.key, **changes)
        if set(changes) == {"width"}:
            frame.item = item or frame.item
            self._mark(frame)
            return
        # A donut also needs the whole, so it is read again.
        self._changed(frame, item, read=changes.get("view", "donut") == "donut")

    def _changed(self, frame: Frame, item: Optional[Item], read: bool) -> None:
        if item is None:
            return
        changed_view = item.view != frame.item.view
        frame.item = item
        self._mark(frame)
        if changed_view and not frame.spec.special:
            frame.drawn = None
        self.reload(frame) if read or frame.data is None else self.redraw(frame)

    def _mark(self, frame: Frame) -> None:
        """Bring the frame's width, tag and inline buttons in line with its settings."""
        for width in WIDTHS:
            frame.el.classes(add=f"mst-w{width}") if width == frame.item.width else frame.el.classes(remove=f"mst-w{width}")
        if frame.tag is not None:
            chosen = [p for p in frame.item.platforms if p in self.page.have]
            said = [RANGES[frame.item.range]] if frame.item.range else []
            frame.tag.set_text(" · ".join(said + ([", ".join(services.names(chosen))] if chosen else [])))
            frame.tag.set_visibility(bool(frame.tag.text))
        for key, buttons in frame.inline.items():
            active = self.option(frame, key)
            for value, el in buttons.items():
                el.classes(add="is-active") if value == active else el.classes(remove="is-active")

    def _menu_button(self, frame: Frame, icon: str) -> None:
        with ui.button(icon=icon).props("flat round dense size=sm").props(icon_label(f"Settings for {frame.spec.title}")).classes("mst-card-menu"):
            menu = ui.menu().props("anchor='bottom right' self='top right'")
            with menu:
                box = ui.column().classes("mst mst-menu")
            # Filled when it opens: a page has dozens of cards and most menus are never used.
            menu.on_value_change(lambda e: self._fill_menu(frame, box, menu) if e.value else None)

    def _fill_menu(self, frame: Frame, box: Any, menu: Any) -> None:
        spec, item = frame.spec, frame.item

        def buttons(title: str, options: Sequence[Tuple[Any, str]], active: Sequence[Any], pick: Callable[[Any], None]) -> None:
            ui.label(title).classes("mst-option-label")
            with ui.element("div").classes("mst-seg mb-2"):
                for value, label in options:
                    on = value in active
                    el = self.page.button(label, "mst-seg-btn" + (" is-active" if on else ""),
                                          lambda v=value: (pick(v), self._fill_menu(frame, box, menu)))
                    el.props(f"aria-pressed={'true' if on else 'false'}")

        def action(label: str, icon: str, run_it: Callable[[], Any]) -> None:
            ui.button(label, icon=icon, on_click=lambda: (menu.close(), run_it())).props("flat dense no-caps align=left").classes("w-full")

        box.clear()
        with box:
            if len(spec.views) > 1:
                buttons("View", [(v, icon_html(VIEWS[v][1]) + esc(VIEWS[v][0])) for v in spec.views], [item.view],
                        lambda v: self.change(frame, view=v))
            for choice in spec.choices:
                if not choice.inline:
                    buttons(choice.label, [(v, esc(label)) for v, label in self._options_of(choice)], [self.option(frame, choice.key)],
                            lambda v, c=choice: self.set_option(frame, c, v))
            if spec.rows:
                buttons("Rows", [(n, str(n)) for n in ROWS], [item.rows], lambda n: self.change(frame, rows=n))
            if spec.ranged:
                buttons("Period", [(k, esc(v)) for k, v in RANGES.items()], [item.range], lambda k: self.change(frame, range=k))
            choices = [p for p in spec.platforms if p in self.page.have]
            if len(choices) > 1:
                shown = [p for p in item.platforms if p in choices] or choices
                buttons("Services", [(p, esc(services.NAMES[p])) for p in choices], shown, lambda p: self._toggle_service(frame, choices, p))
            buttons("Width", [(w, esc(name)) for w, name in WIDTHS.items()], [item.width], lambda w: self.change(frame, width=w))
            ui.separator().classes("my-1")
            action("Move earlier", "arrow_upward", lambda: self.step(frame, -1))
            action("Move later", "arrow_downward", lambda: self.step(frame, 1))
            action("Hide card", "visibility_off", lambda: self.hide(frame))

    def _toggle_service(self, frame: Frame, choices: Sequence[str], platform: str) -> None:
        shown = [p for p in frame.item.platforms if p in choices] or list(choices)
        shown = [p for p in choices if (p in shown) != (p == platform)]
        if shown:  # at least one stays
            self.change(frame, platforms=() if len(shown) == len(choices) else tuple(shown))

    # ----- edit layout -----

    def set_editing(self, on: bool) -> None:
        self.editing = on
        self.grid.classes(add="is-editing") if on else self.grid.classes(remove="is-editing")
        for frame in self.frames.values():
            self._edit_bar(frame)
        self._draw_tools()
        self.page.editing_changed()

    def _edit_bar(self, frame: Frame) -> None:
        frame.bar.clear()
        frame.el.props("draggable=true") if self.editing else frame.el.props(remove="draggable")
        if not self.editing:
            return
        with frame.bar:
            with ui.element("div").classes("mst-edit-bar"):
                ui.html(icon_html("drag_indicator") + f"<span>{esc(frame.spec.title)}</span>", sanitize=False).classes("mst-edit-name")
                if frame.spec.bare:
                    self._menu_button(frame, "tune")
                ui.button(icon="close", on_click=lambda: self.hide(frame)).props("flat round dense size=sm").props(
                    icon_label(f"Hide {frame.spec.title}"))
            handle = ui.element("div").classes("mst-resize").props("aria-hidden=true title='Drag to change the width'")
            handle.on("pointerdown", lambda e: self._resized(frame, e.args), js_handler=RESIZE_JS)

    def _draw_tools(self) -> None:
        self.tools.clear()
        self.tools.set_visibility(self.editing)
        self.nothing.set_visibility(not self.frames and not self.editing)
        if not self.editing:
            return
        with self.tools:
            ui.label("Drag a card to move it, or its right edge to change its width. Every card also has a menu.").classes("mst-muted grow")
            with ui.button("Add card", icon="add").props("outline dense no-caps color=primary").classes("px-2"):
                menu = ui.menu().props("anchor='bottom right' self='top right'")
                with menu:
                    box = ui.column().classes("mst mst-menu")
                menu.on_value_change(lambda e: self._fill_add(box, menu) if e.value else None)
            ui.button("Reset section", icon="restart_alt", on_click=self._ask_reset).props("flat dense no-caps color=primary")
            ui.button("Done", icon="check", on_click=lambda: self.set_editing(False)).props("unelevated dense no-caps color=primary").classes("px-2")

    def _fill_add(self, box: Any, menu: Any) -> None:
        names = {key: label for key, label, _icon in SECTIONS}
        box.clear()
        with box:
            section = ""
            for spec in self.page.layout.addable(self.section, self.page.have):
                if spec.section != section:
                    section = spec.section
                    ui.label(names[section]).classes("mst-option-label")
                ui.button(spec.title, icon=spec.icon, on_click=lambda s=spec: (menu.close(), self.add(s.key))).props(
                    "flat dense no-caps align=left").classes("w-full")
            if not section:
                ui.label("Every card is already here.").classes("mst-muted")

    def _ask_reset(self) -> None:
        with self.page.root:
            confirm_dialog("Reset this section?", "Its cards go back to how they came. Your statistics stay as they are.",
                           on_confirm=self.reset, confirm="Reset")

    def reset(self) -> None:
        self.page.layout.reset(self.section)
        self.page.rebuild()

    def add(self, card: str) -> None:
        self.page.layout.add(self.section, card)
        item = next((i for i in self.page.layout.shown(self.section, self.page.have) if i.card == card), None)
        if item is None or card in self.frames:
            return
        frame = self._add_frame(item)
        self._draw_tools()
        self.reload(frame)

    def hide(self, frame: Frame) -> None:
        self.page.layout.hide(self.section, frame.spec.key)
        self.frames.pop(frame.spec.key, None)
        frame.el.delete()
        self._draw_tools()

    def step(self, frame: Frame, by: int) -> None:
        if self.page.layout.step(self.section, frame.spec.key, by, self.page.have):
            self._place(frame.spec.key)

    def _dropped(self, target: str, args: Any) -> None:
        card = str((args or {}).get("card") or "")
        if card in self.frames and self.page.layout.move(self.section, card, target, bool(args.get("after"))):
            self._place(card)

    def _place(self, card: str) -> None:
        order = [i.card for i in self.page.layout.shown(self.section, self.page.have)]
        self.frames[card].el.move(self.grid, order.index(card))

    def _resized(self, frame: Frame, width: Any) -> None:
        if width in WIDTHS:
            self.change(frame, width=int(width))
