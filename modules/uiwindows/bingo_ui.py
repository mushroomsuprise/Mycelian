# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""The stream bingo window: run a round, tick squares, and set up what can be on the board.

Opened from the Chatbot tab and from the command palette. It isn't modal, so
squares can be ticked while working elsewhere in the app.
"""

from __future__ import annotations

from typing import Any, Dict, Optional

from nicegui import context, run, ui

from .. import bingo
from ..notification_engine import nav_spore_template, notify
from ..ui_buttons import outline_button, primary_button
from ..ui_dialog_layout import confirm_dialog
from ..ui_form_controls import form_select
from ..ui_kit import esc
from ..ui_tooltip import icon_label
from .tabs.integration_ui import (
    CredentialsFold, field, field_label, fields, form_panel, hint, list_box, list_empty, page_dialog, reveal, row_text_html, switch_row,
)


def _gone(element: Any) -> bool:
    return element is None or bool(getattr(element, "is_deleted", False))


def _icon(icon: str, label: str, on_click: Any) -> Any:
    return ui.button(icon=icon, on_click=on_click).props("flat round dense size=sm").props(icon_label(label)).classes("itg-ibtn")


def when_text(square: Dict[str, Any]) -> str:
    """How a square gets ticked, for the list."""
    if square["when"] == "chat":
        return f"Someone says “{square['words']}”" if square["words"] else "Someone says in chat… (no words yet)"
    if not square["when"]:
        return "You tick it"
    when = bingo.WHENS[square["when"]]
    return f"{when.label}, at least {square['amount']:g}" if square["amount"] else when.label


class BingoWindow:
    def __init__(self) -> None:
        self.dialog: Any = None
        self.page: Any = None
        self.client_id = ""
        self.board: Any = None
        self.squares_fold: Any = None
        self.list: Any = None
        self.editor: Any = None
        self.add_row: Any = None
        self.setup: Any = None
        self.seen = -1  # the game's version on screen
        self.form: Dict[str, Any] = {}
        self.editing: Optional[Dict[str, Any]] = None

    def open(self) -> None:
        self.dialog, self.page = page_dialog("Stream bingo", "One board on stream that chat plays together", icon="grid_on", width=520,
                                             help_topic="bingo", help_tooltip="Stream bingo help", beside=True)
        self.client_id = context.client.id  # the app window is rebuilt when it comes back from the tray
        with self.page.wide(top=True):
            self.board = ui.element("div").classes("itg-sec")
            self.squares_fold = CredentialsFold("Squares", icon="list")
            with self.squares_fold.body:
                self.list = list_box().style("max-height:36vh; overflow-y:auto")
                self.editor = ui.element("div").classes("w-full")
                self.add_row = ui.element("div").classes("itg-actions-end")
                with self.add_row:
                    primary_button("Add square", lambda: self.edit({}), icon="add").props("dense").classes("px-3")
            with CredentialsFold("Round settings", icon="tune").body:
                self.setup = ui.element("div").classes("w-full")
        self.show_settings()
        self._tick()
        self.dialog.open()
        with self.page.root:
            ui.timer(0.5, self._tick)

    def _tick(self) -> None:
        """Redraw when a square was ticked or someone joined, wherever that came from."""
        game = bingo.get_bingo()
        if _gone(self.board) or game.version == self.seen:
            return
        self.show_board()
        self.show_squares()
        self.seen = game.version

    # ----- the round ----------------------------------------------------------------------

    def show_board(self) -> None:
        state = bingo.get_bingo().state()
        running = state["state"] != bingo.IDLE
        self.page.set_status([("ok", "Round on")] if state["state"] == bingo.OPEN else [])
        self.board.clear()
        with self.board:
            if not running:
                hint("Start a round to put a random pick of your squares on the board. Viewers type the chat command to get their own "
                     "few squares, and the first one with all of them ticked wins.")
            else:
                over = state["state"] == bingo.OVER
                players = f"{state['players']} {'player' if state['players'] == 1 else 'players'}"
                text = f"{players} · {state['done']} of {len(state['squares'])} squares ticked"
                ui.html(row_text_html("Round over" if over else "Click a square when it happens", text), sanitize=False).classes("mb-2")
                with ui.element("div").classes("bng-board").style(f"grid-template-columns:repeat({state['size']}, minmax(0, 1fr))"):
                    for sq in state["squares"]:
                        cell = ui.button(on_click=lambda _e=None, n=sq["n"], on=not sq["done"]: self.tick(n, on)).props(
                            f'flat no-caps aria-pressed={"true" if sq["done"] else "false"}').classes("bng-cell" + (" is-done" if sq["done"] else ""))
                        with cell:
                            ui.html(f"<small>{sq['n']}</small>{esc(sq['text'])}", sanitize=False)
                if state["winners"]:
                    names = ", ".join(f"{w['place']}. {w['name']}" for w in state["winners"])
                    ui.html(row_text_html("Winner" if len(state["winners"]) == 1 else "Winners", names), sanitize=False).classes("mt-2")
            with ui.element("div").classes("itg-actions-end"):
                outline_button("Create overlay", self.create_overlay, icon="add_to_queue").props("dense").classes("px-3")
                if running:
                    outline_button("End round", self.end, icon="stop").props("dense").classes("px-3")
                if state["state"] != bingo.OPEN:
                    primary_button("New round" if running else "Start round", self.start, icon="play_arrow").props("dense").classes("px-3")

    async def start(self) -> None:
        ok, why = await run.io_bound(bingo.get_bingo().start)
        if not ok:
            notify(why, type="warning", source="app", title="The round didn't start")
        self._tick()

    def end(self) -> None:
        async def go() -> None:
            await run.io_bound(bingo.get_bingo().end)
            self._tick()

        if not bingo.get_bingo().is_open:
            return go()
        with context.client.layout:
            confirm_dialog("End this round?", "The board leaves the stream and viewers lose their squares.", on_confirm=go, confirm="End round")
        return None

    async def tick(self, number: int, on: bool) -> None:
        await run.io_bound(bingo.get_bingo().tick, number, on)
        self._tick()

    async def create_overlay(self) -> None:
        ok, result = await run.io_bound(bingo.create_overlay)
        if ok:
            notify(f"Add “{result}” to OBS from Settings → About, or change its look in Spore Studio. You can also add a Stream bingo "
                   "block to an overlay you already have.", type="success", source="app", title="Bingo overlay created",
                   actions=nav_spore_template(result))
        else:
            notify(result, type="warning", source="app", title="Couldn't create the overlay")

    # ----- squares ------------------------------------------------------------------------

    def show_squares(self) -> None:
        settings = bingo.get_bingo().settings()
        need, have = settings["size"] ** 2, len(settings["squares"])
        self.squares_fold.title = f"Squares ({have})"
        self.squares_fold.set_saved(False if have < need else None, f"{need - have} more needed")
        self.list.clear()
        with self.list:
            if not settings["squares"]:
                list_empty("No squares yet. Add things that often happen on your stream.")
            for square in settings["squares"]:
                with ui.element("div").classes("itg-li"):
                    ui.html(row_text_html(square["text"], when_text(square)), sanitize=False).classes("itg-li-text")
                    _icon("edit", "Edit", lambda _e=None, s=square: self.edit(s))
                    _icon("delete", "Delete", lambda _e=None, s=square: self.delete(s))

    def _store(self, changes: Dict[str, Any]) -> bool:
        game = bingo.get_bingo()
        if game.save_settings({**game.settings(), **changes}):
            return True
        notify("Try again.", type="error", source="app", title="Couldn't save the bingo settings")
        return False

    def delete(self, square: Dict[str, Any]) -> None:
        def go() -> None:
            rows = [s for s in bingo.get_bingo().settings()["squares"] if s["id"] != square["id"]]
            if self._store({"squares": rows}) and self.editing and self.editing.get("id") == square["id"]:
                self.close_editor()
            self._tick()

        with context.client.layout:
            confirm_dialog(f"Delete “{square['text']}”?", "A round that is on keeps its board.", on_confirm=go, confirm="Delete", danger=True)

    def close_editor(self) -> None:
        self.editing = None
        self.form = {}
        self.editor.clear()
        self.add_row.set_visibility(True)

    def edit(self, square: Dict[str, Any]) -> None:
        self.editing = square
        self.add_row.set_visibility(False)
        self.editor.clear()
        with self.editor, form_panel("Edit square" if square.get("id") else "Add a square") as panel:
            with fields(one=True):
                self.form["text"] = field("What happens", value=square.get("text", ""), placeholder="Falls off the map").props(
                    f"maxlength={bingo.MAX_TEXT}")
                with ui.element("div").style("min-width:0"):
                    field_label("Ticked when")
                    self.form["when"] = form_select(
                        tooltip="Pick a stream event to have the square tick itself", options={k: w.label for k, w in bingo.WHENS.items()},
                        value=square.get("when", ""), on_change=lambda _e: self.show_when()).props("dense outlined").classes("w-full")
                self.form["words"] = field("Words", value=square.get("words", ""), placeholder="gg, well played",
                                           tip="Whole words or phrases, with commas between them. Any one of them counts.")
                self.form["amount"] = field("Amount", value=f"{square.get('amount') or 0:g}").props('type=number min=0')
            self.form["amount_label"] = self.form["amount"].parent_slot.children[0]
            self.show_when()
            with ui.element("div").classes("itg-actions-end"):
                outline_button("Cancel", self.close_editor).props("dense").classes("px-3")
                primary_button("Save square", self.save, icon="check").props("dense").classes("px-3")
        reveal(panel)

    def show_when(self) -> None:
        when = bingo.WHENS[self.form["when"].value or ""]
        self.form["words"].parent_slot.parent.set_visibility(self.form["when"].value == "chat")
        self.form["amount"].parent_slot.parent.set_visibility(bool(when.amount))
        if when.amount:
            self.form["amount_label"].set_content(esc(when.amount) + " (0 for any)")

    def save(self) -> None:
        form, editing = self.form, self.editing
        if not form or editing is None:
            return
        square = bingo.clean_square({"id": editing.get("id"), **{k: form[k].value for k in ("text", "when", "words", "amount")}})
        if square is None:
            form["text"].error = "Say what happens"
            return
        if square["when"] == "chat" and not square["words"]:
            form["words"].error = "Type the words to listen for"
            return
        rows = bingo.get_bingo().settings()["squares"]
        if any(s["id"] == square["id"] for s in rows):
            rows = [square if s["id"] == square["id"] else s for s in rows]
        elif len(rows) >= bingo.MAX_SQUARES:
            notify(f"{bingo.MAX_SQUARES} squares is the most. Delete one first.", type="warning", source="app", title="Too many squares")
            return
        else:
            rows.append(square)
        if self._store({"squares": rows}):
            self.close_editor()
        self._tick()

    # ----- settings -----------------------------------------------------------------------

    def show_settings(self) -> None:
        s = bingo.get_bingo().settings()

        def change(key: str, value: Any) -> None:
            if value is None or not self._store({key: value}):
                return
            if key == "size":
                self.show_settings()  # fewer squares each fit on a smaller board
            self._tick()

        def pick(label: str, key: str, options: Any, tip: str) -> None:
            with ui.element("div").style("min-width:0"):
                field_label(label)
                form_select(tooltip=tip, options=options, value=s[key], on_change=lambda e: change(key, e.value)).props(
                    "dense outlined").classes("w-full")

        def text(label: str, key: str, value: str, tip: str) -> None:
            box = field(label, value=value, tip=tip)
            box.on("change", lambda _e: change(key, box.value))

        self.setup.clear()
        with self.setup:
            with fields():
                text("Title", "title", s["title"], "Shown over the board and in chat")
                text("Chat command", "command", "!" + s["command"], "What viewers type to get their squares")
                pick("Board", "size", {n: f"{n} by {n} ({n * n} squares)" for n in bingo.SIZES}, "How many squares are on the board")
                pick("Squares per viewer", "card", list(range(2, s["size"] ** 2 // 2 + 1)), "Fewer squares make a shorter round")
                pick("Winners", "winners", list(range(1, 11)), "The round goes on until this many viewers have won")
            with ui.element("div").classes("mt-2"):
                switch_row("Answer in chat", "Viewers only learn their squares from chat, so turn this off only to play it yourself.",
                           s["reply"], lambda on: change("reply", on))
            hint("Changes count from the next round.")


_window: Optional[BingoWindow] = None


def _is_open() -> bool:
    if _window is None or _window.client_id != context.client.id:
        return False
    return not _gone(_window.dialog) and bool(_window.dialog.value)


def open_bingo() -> BingoWindow:
    global _window
    if _window is None or not _is_open():
        _window = BingoWindow()
        _window.open()
    return _window


def toggle_bingo() -> None:
    """The header button: open the window, or close it when it is open."""
    if _window is not None and _is_open():
        _window.dialog.close()
    else:
        open_bingo()
