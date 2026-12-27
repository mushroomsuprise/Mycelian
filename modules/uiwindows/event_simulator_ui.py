# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""The event simulator window: pick a script of pretend events, choose a speed and play it.

Opened from the Alerts tab and the command palette. It is docked beside the app, so overlays
and alert settings stay usable while a script runs.
"""

from __future__ import annotations

import html
from typing import Any, Dict, List, Optional

from nicegui import context, run, ui

from .. import event_simulator as sim
from ..notification_engine import notify
from ..ui_buttons import outline_button, primary_button
from ..ui_dialog_layout import confirm_dialog
from ..ui_form_controls import form_select
from ..ui_tooltip import icon_label
from .tabs.integration_ui import field, field_label, fields, form_panel, hint, list_box, page_dialog, reveal, row_text_html

PHASES = {"alerts": "Waiting for the last alerts to finish", "reloading": "Reloading overlays with your real numbers"}


def _gone(element: Any) -> bool:
    return element is None or bool(getattr(element, "is_deleted", False))


def _icon(icon: str, label: str, on_click: Any) -> Any:
    return ui.button(icon=icon, on_click=on_click).props("flat round dense size=sm").props(icon_label(label)).classes("itg-ibtn")


class SimulatorWindow:
    def __init__(self) -> None:
        self.dialog: Any = None
        self.page: Any = None
        self.banner: Any = None
        self.list: Any = None
        self.editor: Any = None
        self.actions: Any = None
        self.steps_box: Any = None
        self.speed = 1.0
        self.shown: Any = None  # what the banner says now, so it is only redrawn on a change
        self.editing: Optional[Dict[str, Any]] = None
        self.name: Any = None
        self.steps: List[Dict[str, Any]] = []

    def open(self) -> None:
        self.dialog, self.page = page_dialog("Event simulator", "Try your overlays with pretend events", icon="science", width=560,
                                             help_topic="event_simulator", help_tooltip="Event simulator help", beside=True)
        with self.page.wide(top=True), ui.element("div").classes("itg-sec"):
            self.banner = ui.element("div").classes("w-full")
            with ui.element("div").classes("mt-2"):
                field_label("Speed")
                form_select(tooltip="How long to wait between events. Alerts always play at their own length.", options=sim.SPEEDS,
                            value=self.speed, on_change=self._set_speed).props("dense outlined").classes("w-full")
            self.list = list_box().classes("mt-2").style("max-height:44vh; overflow-y:auto")
            self.editor = ui.element("div").classes("w-full")
            self.actions = ui.element("div").classes("itg-actions-end")
            with self.actions:
                primary_button("New script", lambda: self.edit({}), icon="add").props("dense").classes("px-3")
            hint("Nothing is counted: statistics, the activity feed, chat and connectors don't get these events. "
                 "Overlays go back to their real numbers afterwards.")
        self.show()
        self.dialog.open()
        with self.page.root:
            ui.timer(0.4, self._tick)

    def _set_speed(self, e: Any) -> None:
        self.speed = float(e.value or 1.0)

    # ----- the list ---------------------------------------------------------------------

    def show(self) -> None:
        if _gone(self.list):
            return
        busy = sim.get_simulator().running
        self.list.clear()
        with self.list:
            for script in [*sim.store().all(), *sim.EXAMPLES]:
                example = script["id"].startswith("example:")
                with ui.element("div").classes("itg-li"):
                    ui.html(row_text_html(script["name"], sim.summary(script)), sanitize=False).classes("itg-li-text")
                    outline_button("Play", lambda _e=None, s=script: self.play(s), icon="play_arrow").props(
                        "dense no-wrap").classes("px-3").set_enabled(not busy)
                    if example:
                        _icon("content_copy", "Copy and change", lambda _e=None, s=script: self.edit(
                            {"name": f"{s['name']} (copy)", "steps": s["steps"]}))
                    else:
                        _icon("edit", "Edit", lambda _e=None, s=script: self.edit(s))
                        _icon("delete", "Delete", lambda _e=None, s=script: self.delete(s))
        self._tick()

    def delete(self, script: Dict[str, Any]) -> None:
        def go() -> None:
            if not sim.store().delete(script["id"]):
                notify("Try again.", type="error", source="app", title="Couldn't delete the script")
            elif self.editing and self.editing.get("id") == script["id"]:
                self.close_editor()
            self.show()

        with context.client.layout:
            confirm_dialog(f"Delete “{script['name']}”?", "This can't be undone.", on_confirm=go, confirm="Delete", danger=True)

    # ----- playing ----------------------------------------------------------------------

    async def play(self, script: Dict[str, Any]) -> None:
        ok, why = await run.io_bound(sim.get_simulator().start, script, self.speed)
        if not ok:
            notify(why, type="warning", source="alerts", title="The simulation didn't start")
        self.show()

    def stop(self) -> None:
        sim.get_simulator().stop()

    def _tick(self) -> None:
        if _gone(self.banner):
            return
        s = sim.get_simulator()
        state = (s.running, s.step, s.phase, len(s.notes), s.ended)
        if state == self.shown:
            return
        was_running = bool(self.shown and self.shown[0])
        self.shown = state
        self.page.set_status([("busy", "Running")] if s.running else [])
        self.banner.clear()
        if s.script is not None:
            with self.banner:
                self._show_run(s)
        if was_running != s.running:
            self.show()

    def _show_run(self, s: Any) -> None:
        steps = s.script["steps"]
        if s.running:
            now = PHASES.get(s.phase) or f"Step {max(s.step, 0) + 1} of {len(steps)}: {sim.step_text(steps[max(s.step, 0)])}"
            title = f"Playing {s.script['name']}"
        elif s.ended:
            title, now = f"{s.script['name']} was stopped", s.ended
        else:
            title, now = f"{s.script['name']} is finished", "Overlays show your real numbers again."
        with ui.element("div").classes("itg-tool"):
            ui.html(row_text_html(title, now), sanitize=False).classes("itg-tool-text")
            if s.running and s.phase != "reloading":
                outline_button("Stop", self.stop, icon="stop").props("dense").classes("px-3")
        for number, note in sorted(s.notes.items()):
            if note:
                hint(html.escape(f"{sim.step_text(steps[number])}: {note}"))

    # ----- the add/edit form ------------------------------------------------------------

    def close_editor(self) -> None:
        self.editing = None
        self.editor.clear()
        self.actions.set_visibility(True)

    def edit(self, script: Dict[str, Any]) -> None:
        self.editing = script
        self.steps = [dict(s) for s in script.get("steps") or [sim.clean_step({"kind": "raid"})]]
        self.actions.set_visibility(False)
        self.editor.clear()
        with self.editor, form_panel("Edit script" if script.get("id") else "New script") as panel:
            with fields(one=True):
                self.name = field("Name", value=script.get("name", "")).props("maxlength=60")
            self.steps_box = ui.element("div").classes("w-full")
            with ui.element("div").classes("itg-actions-end"):
                outline_button("Add event", self.add_step, icon="add").props("dense").classes("px-3")
                outline_button("Cancel", self.close_editor).props("dense").classes("px-3")
                primary_button("Save script", self.save, icon="check").props("dense").classes("px-3")
        self.show_steps()
        reveal(panel)

    def show_steps(self) -> None:
        self.steps_box.clear()
        with self.steps_box:
            for index, step in enumerate(self.steps):
                self._step_form(index, step)

    def _step_form(self, index: int, step: Dict[str, Any]) -> None:
        kind = sim.KINDS[step["kind"]]

        def keep(key: str) -> Any:
            return lambda e: step.__setitem__(key, e.value)

        with ui.element("div").classes("itg-detail").style("margin-top:10px"):
            with ui.element("div").classes("itg-fold-head"):
                ui.html(f'<span class="itg-icon">{kind.icon}</span>', sanitize=False)
                ui.label(f"Event {index + 1}").classes("itg-fold-title").style("flex:1")
                _icon("arrow_upward", "Move up", lambda: self.move_step(index, -1)).set_enabled(index > 0)
                _icon("arrow_downward", "Move down", lambda: self.move_step(index, 1)).set_enabled(index < len(self.steps) - 1)
                _icon("close", "Remove event", lambda: self.remove_step(index)).set_enabled(len(self.steps) > 1)
            with fields():
                with ui.element("div").style("min-width:0"):
                    field_label("What happens")
                    form_select(tooltip="Kind of event", options={k: v.label for k, v in sim.KINDS.items()}, value=step["kind"],
                                on_change=lambda e: self.change_kind(index, str(e.value))).props("dense outlined").classes("w-full")
                if kind.amount:
                    field(kind.amount, value=str(step["amount"])).props("inputmode=decimal").on_value_change(keep("amount"))
                field("From", value=step["name"], placeholder="A made-up name").props("maxlength=40").on_value_change(keep("name"))
                field("Seconds until the next event", value=f"{step['wait']:g}").props("inputmode=decimal").on_value_change(keep("wait"))
            if kind.message:
                with fields(one=True):
                    field("Message", value=step["message"],
                          placeholder="Random messages" if step["kind"] == "chat" else "None").props(
                        "maxlength=500").on_value_change(keep("message"))

    def _tidy_steps(self) -> None:
        """Typed values made valid, so redrawing the form shows what will be saved."""
        self.steps = [sim.clean_step(s) or s for s in self.steps]

    def change_kind(self, index: int, kind: str) -> None:
        if kind == self.steps[index]["kind"]:
            return
        self._tidy_steps()
        step = self.steps[index]
        self.steps[index] = sim.clean_step({**step, "kind": kind, "amount": None})
        self.show_steps()

    def add_step(self) -> None:
        self._tidy_steps()
        if len(self.steps) >= sim.MAX_STEPS:
            notify(f"A script can have {sim.MAX_STEPS} events.", type="info", source="app", title="No more room")
            return
        self.steps.append(sim.clean_step({"kind": "follow"}))
        self.show_steps()

    def move_step(self, index: int, by: int) -> None:
        self._tidy_steps()
        self.steps.insert(index + by, self.steps.pop(index))
        self.show_steps()

    def remove_step(self, index: int) -> None:
        self._tidy_steps()
        del self.steps[index]
        self.show_steps()

    def save(self) -> None:
        name = str(self.name.value or "").strip()
        if not name:
            notify("Give the script a name first.", type="warning", source="app", title="Name missing")
            return
        if sim.store().save({"id": (self.editing or {}).get("id"), "name": name, "steps": self.steps}) is None:
            notify("Try again.", type="error", source="app", title="Couldn't save the script")
            return
        self.close_editor()
        self.show()


def open_simulator() -> SimulatorWindow:
    window = SimulatorWindow()
    window.open()
    return window
