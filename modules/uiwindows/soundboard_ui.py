# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""The soundboard window: play, add, edit and arrange sound pads.

Opened from the button in the window header and from the command palette. It isn't modal, so
pads can be used while working elsewhere in the app.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Dict, Optional

from nicegui import context, run, ui

from .. import soundboard
from ..notification_engine import notify
from ..ui_buttons import outline_button, primary_button
from ..ui_dialog_layout import confirm_dialog
from ..ui_tooltip import icon_label
from .tabs.integration_ui import field, field_label, fields, form_panel, list_empty, page_dialog, reveal, row

logger = logging.getLogger(__name__)

COLORS = ("#6750a4", "#1e88e5", "#00897b", "#43a047", "#f4511e", "#d81b60", "#6d4c41", "#546e7a")


def _gone(element: Any) -> bool:
    return element is None or bool(getattr(element, "is_deleted", False))


def _sound_folder() -> str:
    """Where Browse starts: ``assets/soundboard``, made on first use."""
    from .file_picker import assets_root

    try:
        (assets_root() / "soundboard").mkdir(parents=True, exist_ok=True)
        return "/assets/soundboard/"
    except OSError:
        return "/assets/"


class SoundboardWindow:
    def __init__(self) -> None:
        self.dialog: Any = None
        self.client_id = ""
        self.grid: Any = None
        self.editor: Any = None
        self.actions: Any = None
        self.arrange_button: Any = None
        self.arranging = False
        self.form: Dict[str, Any] = {}
        self.editing: Optional[Dict[str, Any]] = None

    def open(self) -> None:
        self.dialog, page = page_dialog("Soundboard", "Plays through the alerts overlay", icon="graphic_eq", width=460,
                                        help_topic="soundboard", help_tooltip="Soundboard help", beside=True)
        self.client_id = context.client.id  # the app window is rebuilt when it comes back from the tray
        with page.wide(top=True), ui.element("div").classes("itg-sec"):
            self.grid = ui.element("div").classes("sbd-grid")
            self.editor = ui.element("div").classes("w-full")
            self.actions = ui.element("div").classes("itg-actions-end")
            with self.actions:
                self.arrange_button = outline_button("Edit pads", self.toggle_arrange, icon="edit").props("dense").classes("px-3")
                outline_button("Stop all", self.stop, icon="stop").props("dense").classes("px-3")
                primary_button("Add sound", lambda: self.edit({}), icon="add").props("dense").classes("px-3")
            with ui.element("div").classes("mt-2"):
                _row, ctrl = row("Volume", "For the whole soundboard. Each pad has its own too.")
                with ctrl:
                    ui.slider(min=0, max=100, step=1, value=soundboard.volume()).props(
                        'label aria-label="Soundboard volume"').classes("sbd-slider").on(
                        "change", lambda e: self.set_volume(e.args), args=[None])
        self.show()
        self.dialog.open()

    def toggle_arrange(self) -> None:
        self.arranging = not self.arranging
        self.show()

    def show(self) -> None:
        if _gone(self.grid):
            return
        self.grid.clear()
        pads = soundboard.store().all()
        self.arranging = self.arranging and bool(pads)
        self.arrange_button.set_visibility(bool(pads))
        self.arrange_button.set_text("Done" if self.arranging else "Edit pads")
        with self.grid:
            if not pads:
                list_empty("No sounds yet. OBS picks them up with your alerts, so you don't need a new source.").classes("sbd-empty")
            for index, pad in enumerate(pads):
                with ui.element("div").classes("sbd-pad").style(f"--pad:{pad['color'] or COLORS[0]}"):
                    ui.button(pad["name"], on_click=lambda _e=None, i=pad["id"]: self.play(i)).props(
                        "flat no-caps").classes("sbd-play")
                    if self.arranging:
                        with ui.element("div").classes("sbd-tools"):
                            for icon, label, step in (("chevron_left", "Move earlier", -1), ("chevron_right", "Move later", 1)):
                                self._icon(icon, label, lambda _e=None, i=pad["id"], s=step: self.move(i, s)).set_enabled(
                                    0 <= index + step < len(pads))
                            self._icon("edit", "Edit", lambda _e=None, p=pad: self.edit(p))
                            self._icon("delete", "Delete", lambda _e=None, p=pad: self.delete(p))

    @staticmethod
    def _icon(icon: str, label: str, on_click: Any) -> Any:
        return ui.button(icon=icon, on_click=on_click).props("flat round dense size=sm").props(icon_label(label)).classes("itg-ibtn")

    def play(self, pad_id: str) -> None:
        ok, message = soundboard.play(pad_id)
        if not ok:
            notify(message, type="warning", source="app", title="The sound didn't play")

    def stop(self) -> None:
        ok, message = soundboard.stop_all()
        if not ok:
            notify(message, type="warning", source="app", title="Couldn't stop the sounds")

    async def set_volume(self, value: Any) -> None:
        if isinstance(value, (list, tuple)):
            value = value[0] if value else 100
        if not await run.io_bound(soundboard.set_volume, value):
            notify("It applies until Mycelian closes.", type="warning", source="app", title="Couldn't save the volume")

    def move(self, pad_id: str, step: int) -> None:
        soundboard.store().move(pad_id, step)
        self.show()

    def delete(self, pad: Dict[str, Any]) -> None:
        def go() -> None:
            if not soundboard.store().delete(pad["id"]):
                notify("Try again.", type="error", source="app", title="Couldn't delete the sound")
            elif self.editing and self.editing.get("id") == pad["id"]:
                self.close_editor()
            self.show()

        with context.client.layout:
            confirm_dialog(f"Delete “{pad['name']}”?", "The sound file stays in your assets folder. Hotkeys and connectors "
                           "that use this pad stop working.", on_confirm=go, confirm="Delete", danger=True)

    # ----- the add/edit form --------------------------------------------------------------

    def close_editor(self) -> None:
        self.editing = None
        self.form = {}
        self.editor.clear()
        self.actions.set_visibility(True)

    def edit(self, pad: Dict[str, Any]) -> None:
        self.editing = pad
        self.actions.set_visibility(False)
        self.editor.clear()
        self.form = {"color": pad.get("color") or COLORS[0]}
        with self.editor, form_panel("Edit sound" if pad.get("id") else "Add a sound") as panel:
            with fields(one=True):
                with ui.element("div").style("min-width:0"):
                    field_label("Sound file")
                    with ui.element("div").classes("itg-add").style("margin-top:0"):
                        self.form["sound"] = ui.input(value=pad.get("sound", ""), placeholder="No file chosen").props(
                            "outlined dense readonly").props('aria-label="Sound file"')
                        outline_button("Browse", self.pick, icon="folder_open").props("dense").classes("px-3")
            with fields():
                self.form["name"] = field("Name", value=pad.get("name", "")).props("maxlength=40")
                with ui.element("div").style("min-width:0"):
                    field_label("Volume")
                    self.form["volume"] = ui.slider(min=0, max=100, step=1, value=pad.get("volume", 100)).props(
                        'label aria-label="Volume of this sound"').classes("px-2")
            with fields(one=True):
                with ui.element("div"):
                    field_label("Color")
                    self.form["swatches"] = ui.element("div").classes("flex gap-2")
            self.show_colors()
            with ui.element("div").classes("itg-actions-end"):
                outline_button("Cancel", self.close_editor).props("dense").classes("px-3")
                primary_button("Save sound", self.save, icon="check").props("dense").classes("px-3")
        reveal(panel)

    def show_colors(self) -> None:
        self.form["swatches"].clear()
        with self.form["swatches"]:
            for number, color in enumerate(COLORS, start=1):
                chosen = color == self.form["color"]
                ui.button(icon="check" if chosen else None, on_click=lambda _e=None, c=color: self.choose_color(c)).props(
                    "unelevated round size=sm text-color=white").props(
                    icon_label(f"Color {number}{' (chosen)' if chosen else ''}")).style(f"background:{color} !important")

    def choose_color(self, color: str) -> None:
        self.form["color"] = color
        self.show_colors()

    def pick(self) -> None:
        from .file_picker import open_file_picker

        form = self.form

        def chosen(result: Any) -> None:
            if not result.web_path:
                return
            form["sound"].value = result.web_path
            if not str(form["name"].value or "").strip():
                form["name"].value = Path(result.web_path).stem.replace("_", " ").replace("-", " ").strip()[:40]

        open_file_picker(title="Choose a sound", subtitle="MP3, WAV, OGG and more from your assets folder",
                         extensions=soundboard.EXTENSIONS, on_pick=chosen, kind="audio",
                         start=form["sound"].value or _sound_folder(), volume=int(form["volume"].value or 0))

    def save(self) -> None:
        form, pad = self.form, self.editing
        if not form or pad is None:
            return
        if not form["sound"].value:
            notify("Click Browse and pick a sound file.", type="warning", source="app", title="No sound chosen")
            return
        if not str(form["name"].value or "").strip():
            form["name"].error = "Give it a name"
            return
        if soundboard.store().save({"id": pad.get("id"), "name": form["name"].value, "sound": form["sound"].value,
                                    "volume": form["volume"].value, "color": form["color"]}) is None:
            notify("Try again.", type="error", source="app", title="Couldn't save the sound")
            return
        self.close_editor()
        self.show()


_window: Optional[SoundboardWindow] = None


def _is_open() -> bool:
    if _window is None or _window.client_id != context.client.id:
        return False
    return not _gone(_window.dialog) and bool(_window.dialog.value)


def open_soundboard() -> SoundboardWindow:
    global _window
    if _window is None or not _is_open():
        _window = SoundboardWindow()
        _window.open()
    return _window


def toggle_soundboard() -> None:
    """The header button: open the soundboard, or close it when it is open."""
    if _window is not None and _is_open():
        _window.dialog.close()
    else:
        open_soundboard()
