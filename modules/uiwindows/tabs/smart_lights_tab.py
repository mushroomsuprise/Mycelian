# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Settings → Smart Lights: find Hue, Govee and WLED lights, name them and try them.

Everything here applies at once, so the page has no Save button.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any, Callable, Dict, Optional

from nicegui import run, ui

from ... import smart_lights as sl
from ...notification_engine import notify
from ...smart_light_drivers import KIND_LABELS, LightError, LinkButtonError, find_hue_bridges
from ...ui_buttons import outline_button, primary_button
from ...ui_timer import layout_schedule
from ...ui_tooltip import icon_label
from .integration_ui import IntegrationPage, button_row, field, hint, icon_html, list_box, list_empty, section, steps

logger = logging.getLogger(__name__)

GOVEE_GUIDE = "https://app-h5.govee.com/user-manual/wlan-guide"
PAIR_TRIES, PAIR_GAP_S = 15, 2.0  # half a minute to walk to the bridge
TEST_EFFECT = sl.Effect("flash", (139, 92, 246), 100, 2)


class SmartLightsTab:
    name = "Smart Lights"

    def __init__(self) -> None:
        self.dirty = False
        self.ui_elements: Dict[str, Any] = {}
        self._page: Optional[IntegrationPage] = None
        self._list: Any = None
        self._shown: Any = None
        self._timer: Any = None
        self._pair_note: Any = None
        self._pairing = False
        self._renaming = ""

    # -- lifecycle -------------------------------------------------------------------------

    def on_enter(self) -> None:
        if self._timer is not None:
            self._timer.active = True
        layout_schedule(0.05, self.refresh, once=True)

    def on_exit(self) -> None:
        self._pairing = False
        if self._timer is not None:
            self._timer.active = False

    def has_unsaved_changes(self) -> bool:
        return False

    def save(self) -> None:
        """Nothing to save: changes apply at once."""

    def discard(self) -> None:
        """Nothing to discard."""

    def build(self, parent_container) -> None:
        self._page = page = IntegrationPage(
            parent_container, "smart_lights", "Smart lights", "Hue, Govee and WLED lights that react to your stream", icon="lightbulb",
            help_topic="smart_lights", help_tooltip="Smart lights setup")
        with page.column():
            with section("lightbulb", "Your lights"):
                self._list = ui.element("div").classes("w-full")
            with section("checklist", "Use it"):
                steps([
                    ("Add your lights on the right, and try them with the bolt button.", False),
                    ("In <b>Connectors</b>, add the action <b>Set lights</b> to a sub, a raid, a redeem or anything else.", False),
                    ("Pick a color, a flash and how long. Your lights then go back to how they were.", False),
                ])
                hint("Lights are reached over your own network, so this computer and the lights have to be on the same one.")
        with page.column():
            with section("hub", "Philips Hue"):
                self.ui_elements["hue_host"] = field("Bridge address", placeholder="192.168.1.20", tip="Find it for me fills this in")
                with button_row():
                    outline_button("Find it for me", self.find_bridge, icon="search").props("dense").classes("px-3")
                    primary_button("Connect", self.connect_hue, icon="link").props("dense").classes("px-3")
                self._pair_note = ui.element("div").classes("w-full")
                hint("Finding a bridge asks Philips' website which bridge is on your internet connection. Everything else stays on your network.")
            with section("wb_incandescent", "Govee"):
                with button_row():
                    outline_button("Find my Govee lights", self.find_govee, icon="search").props("dense").classes("px-3")
                hint("First turn on <b>LAN Control</b> in the Govee app: open the light → settings. Not every model has it.",
                     link_label="Which models?", url=GOVEE_GUIDE)
            with section("memory", "WLED"):
                self.ui_elements["wled_host"] = field("Address", placeholder="192.168.1.50 or wled-desk.local",
                                                      tip="The address you open WLED with in your browser")
                with button_row():
                    primary_button("Add light", self.add_wled, icon="add").props("dense").classes("px-3")
        self._timer = layout_schedule(2.0, self.refresh, active=True)
        self.refresh()

    # -- the list --------------------------------------------------------------------------

    def refresh(self) -> None:
        service = sl.get_smart_lights()
        lights = service.lights()
        unread = service.stored_unread
        shown = ([(x["id"], x["name"]) for x in lights], dict(service.problems), self._renaming, unread)
        if shown == self._shown or self._list is None:
            return
        self._shown = shown
        if self._page is not None:
            self._page.set_status([("ok", f"{len(lights)} light{'' if len(lights) == 1 else 's'}")] if lights else [("error", "Not read") if unread else ("off", "No lights yet")])
        self._list.clear()
        with self._list, list_box():
            if not lights:
                list_empty("Your saved lights couldn't be read. Mycelian keeps trying." if unread else "No lights yet. Add them on the right.")
            for light in lights:
                self._row(light, service.problems.get(light["id"], ""))

    def _row(self, light: Dict[str, Any], problem: str) -> None:
        def button(icon: str, label: str, on_click: Callable[[], Any]) -> None:
            ui.button(icon=icon, on_click=on_click).props("flat round dense size=sm").props(icon_label(label)).classes("itg-ibtn").tooltip(label)

        with ui.element("div").classes("itg-li"):
            ui.html(icon_html("error_outline" if problem else "lightbulb"), sanitize=False).classes("itg-li-icon")
            if self._renaming == light["id"]:
                name = ui.input(value=light["name"]).props("outlined dense autofocus maxlength=60").classes("itg-li-main")
                name.on("keydown.enter", lambda _e: self._rename(light["id"], name.value))
                button("check", "Save the name", lambda: self._rename(light["id"], name.value))
                return
            ui.label(light["name"]).classes("itg-li-main")
            ui.label(problem or KIND_LABELS[light["kind"]]).classes("itg-li-muted")
            button("bolt", f"Try {light['name']}", lambda: self.test(light["id"]))
            button("edit", f"Rename {light['name']}", lambda: self._start_rename(light["id"]))
            button("close", f"Remove {light['name']}", lambda: self.remove(light["id"]))

    def _start_rename(self, light_id: str) -> None:
        self._renaming = light_id
        self.refresh()

    async def _rename(self, light_id: str, name: str) -> None:
        if str(name or "").strip():
            await run.io_bound(sl.get_smart_lights().rename, light_id, name)
        self._renaming = ""
        self.refresh()

    async def remove(self, light_id: str) -> None:
        await run.io_bound(sl.get_smart_lights().remove, light_id)
        self.refresh()

    async def test(self, light_id: str) -> None:
        await run.io_bound(sl.get_smart_lights().run, TEST_EFFECT, [light_id])

    # -- adding ----------------------------------------------------------------------------

    async def _add(self, title: str, call: Callable[..., int], *args: Any) -> bool:
        try:
            new = await run.io_bound(call, *args)
        except LightError as e:
            notify(f"{e}.", type="warning", source="app", title=title)
            return False
        notify(f"{new} new light{'' if new == 1 else 's'}." if new else "These lights were already in your list.", type="success", source="app",
               title="Lights added" if new else "Nothing new")
        self.refresh()
        return True

    async def find_bridge(self) -> None:
        hosts = await run.io_bound(find_hue_bridges)
        if hosts:
            self.ui_elements["hue_host"].value = hosts[0]
        else:
            notify("Look up its address in the Hue app or in your router, and type it here.", type="warning", source="app",
                   title="No Hue bridge found")

    async def connect_hue(self) -> None:
        """Ask the bridge for a key again and again until its button is pressed."""
        if self._pairing:
            return
        self._pairing = True
        host = str(self.ui_elements["hue_host"].value or "")
        service = sl.get_smart_lights()
        try:
            for _ in range(PAIR_TRIES):
                if not self._pairing:
                    return
                try:
                    new, name = await run.io_bound(service.connect_hue, host)
                except LinkButtonError:
                    self._note("Now press the round button on your bridge. Mycelian waits half a minute.")
                    await asyncio.sleep(PAIR_GAP_S)
                    continue
                except LightError as e:
                    notify(f"{e}.", type="warning", source="app", title="Hue bridge not connected")
                    return
                notify(f"{new} new light{'' if new == 1 else 's'}.", type="success", source="app", title=f"{name} connected")
                self.refresh()
                return
            notify("The button wasn't pressed in time. Try Connect again.", type="warning", source="app", title="Hue bridge not connected")
        finally:
            self._pairing = False
            self._note("")

    def _note(self, text: str) -> None:
        self._pair_note.clear()
        if text:
            with self._pair_note:
                hint(text, icon="touch_app", warn=True)

    async def find_govee(self) -> None:
        await self._add("No Govee lights found", sl.get_smart_lights().find_govee)

    async def add_wled(self) -> None:
        box = self.ui_elements["wled_host"]
        if await self._add("Light not added", sl.get_smart_lights().add_wled, str(box.value or "")):
            box.value = ""
