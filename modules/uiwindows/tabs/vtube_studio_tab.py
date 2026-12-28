# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Settings → VTube Studio: connect to it, and see what connectors can use."""

from __future__ import annotations

from typing import Any, Optional, Tuple

from nicegui import run

from ... import vtube_studio_service as vts
from ...notification_engine import notify
from ...ui_buttons import outline_button
from .integration_ui import AccountCard, button_row, fields, hint, section, steps
from .service_tab import ServiceTab, port_problem


class VTubeStudioTab(ServiceTab):
    name = "VTube Studio"
    key = "vtube_studio"
    title = "VTube Studio"
    subtitle = "Hotkeys, expressions and thrown items for your model"
    icon = "face"
    help_topic = "vtube_studio"
    help_tooltip = "VTube Studio setup"

    def __init__(self) -> None:
        super().__init__()
        self._card: Optional[AccountCard] = None
        self._again: Any = None
        self._refresh: Any = None
        self._throw: Any = None

    def read_settings(self) -> vts.VTubeStudioSettings:
        return vts.get_vtube_studio_service().load()

    def write_settings(self, settings: vts.VTubeStudioSettings) -> bool:
        return vts.get_vtube_studio_service().save_settings(settings)

    def settings_unread(self) -> bool:
        return vts.get_vtube_studio_service().stored_unread

    def problem(self, settings: vts.VTubeStudioSettings) -> str:
        return port_problem(settings.port)

    def build_body(self, page) -> None:
        with page.column():
            with section("face", "Connection"):
                self._card = AccountCard("vtube_studio", "VTube Studio")
                with self._card.actions:
                    self._again = outline_button("Connect again", self.connect_again, icon="refresh").props("dense").classes("px-3")
                    self._refresh = outline_button("Refresh lists", self.refresh_lists, icon="sync").props("dense").classes("px-3")
                self.switch("enabled", "Connect to VTube Studio", "Whenever both programs run")
                with fields():
                    self.text_field("host", "Computer", placeholder="127.0.0.1",
                                    tip="127.0.0.1 is this computer. For VTube Studio on another computer, enter its IP address")
                    self.port_field("port", "Port", vts.DEFAULT_PORT, tip="VTube Studio → settings → Allow Plugin API access → Port")
                with button_row():
                    self._throw = outline_button("Throw a test item", self.test_throw, icon="sports_baseball").props("dense").classes("px-3")
        with page.column():
            with section("checklist", "Use it"):
                steps([
                    ("In VTube Studio, open the settings and turn on <b>Allow Plugin API access</b>.", False),
                    ("Turn on <b>Connect to VTube Studio</b> here and <b>Save</b>.", False),
                    ("VTube Studio asks about Mycelian: click <b>Allow</b>. It only asks once.", False),
                    ("In <b>Connectors</b>, add the action <b>VTube Studio</b> to a redeem, a sub, bits or anything else.", False),
                ])
                hint("Items to throw come from VTube Studio's own Items folder. Add your own pictures or GIFs there, then use "
                     "<b>Refresh lists</b>.")

    # -- buttons ---------------------------------------------------------------------------

    async def connect_again(self) -> None:
        await run.io_bound(vts.get_vtube_studio_service().restart)
        self.refresh_status()

    async def _try(self, what: str, call: Any, *args: Any) -> bool:
        try:
            await run.io_bound(call, *args)
            return True
        except vts.VTubeStudioError as e:
            notify(f"{e}.", type="warning", source="app", title=what)
            return False
        finally:
            self.refresh_status()

    async def refresh_lists(self) -> None:
        await self._try("Couldn't read the lists", vts.get_vtube_studio_service().refresh)

    async def test_throw(self) -> None:
        await self._try("Nothing was thrown", vts.get_vtube_studio_service().throw_item, vts.ANY_ITEM)

    # -- status ----------------------------------------------------------------------------

    @staticmethod
    def status_parts(status: str, detail: str, model: str) -> Tuple[str, str, str]:
        """(pill kind, pill text, card line)."""
        if status == "connected":
            return "ok", "Connected", model or "Connected · no model loaded"
        if status == "approve":
            return "warn", "Waiting for you", detail
        if status == "error":
            return "error", "Problem", detail
        if status == "connecting":
            return "busy", "Waiting", detail or "Connecting…"
        return "off", "Turned off", "Turn it on below to use VTube Studio"

    def show_status(self) -> None:
        service = vts.get_vtube_studio_service()
        kind, pill, line = self.status_parts(service.status, service.status_detail, service.model)
        if self._page is not None:
            self._page.set_status([(kind, pill)])
        if self._card is None:
            return
        self._card.set("VTube Studio", kind, line, icon="face")
        self._card.set_meta([("Hotkeys", str(len(service.hotkeys)), "", ""), ("Expressions", str(len(service.expressions)), "", ""),
                             ("Items", str(len(service.items)), "", "")] if kind == "ok" else [])
        self._again.set_visibility(kind == "error")
        self._refresh.set_visibility(kind == "ok")
        self._throw.set_visibility(kind == "ok" and bool(service.items) and bool(service.model))
