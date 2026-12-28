# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Settings → LiveSplit: follow a speedrun live for the Splits block, overlays and connectors."""

from __future__ import annotations

from typing import Any, Dict, Optional, Tuple

from nicegui import run

from ... import livesplit_service as ls
from ...notification_engine import nav_spore_template, notify
from ...ui_buttons import outline_button
from .integration_ui import AccountCard, button_row, fields, hint, section, steps
from .service_tab import ServiceTab, port_problem

PHASE_WORDS = {ls.NOT_RUNNING: "Ready for a run", ls.RUNNING: "Run in progress", ls.PAUSED: "Run paused", ls.ENDED: "Run finished"}


class LiveSplitTab(ServiceTab):
    name = "LiveSplit"
    key = "livesplit"
    title = "LiveSplit"
    subtitle = "Your speedrun splits live on stream and in connectors"
    icon = "timer"
    help_topic = "livesplit"
    help_tooltip = "LiveSplit setup"

    def __init__(self) -> None:
        super().__init__()
        self._card: Optional[AccountCard] = None

    def read_settings(self) -> ls.LiveSplitSettings:
        return ls.get_livesplit_service().load()

    def write_settings(self, settings: ls.LiveSplitSettings) -> bool:
        return ls.get_livesplit_service().save_settings(settings)

    def settings_unread(self) -> bool:
        return ls.get_livesplit_service().stored_unread

    def problem(self, settings: ls.LiveSplitSettings) -> str:
        return port_problem(settings.port)

    def build_body(self, page) -> None:
        with page.column():
            with section("timer", "Connection"):
                self._card = AccountCard("livesplit", "LiveSplit")
                self.switch("enabled", "Follow my runs", "Connects whenever LiveSplit's TCP server is on")
                with fields():
                    self.text_field("host", "Computer", placeholder="127.0.0.1",
                                    tip="127.0.0.1 is this computer. For LiveSplit on another PC, enter that PC's IP address")
                    self.port_field("port", "Port", ls.DEFAULT_PORT, tip="LiveSplit → Settings → Server Port")
                hint("On another computer, ahead and behind still work. Gold splits and the time to beat for each split need LiveSplit "
                     "on this computer, because Mycelian reads them from your saved splits.")
        with page.column():
            with section("checklist", "Use it"):
                steps([
                    ("In LiveSplit, right-click the timer → <b>Control</b> → <b>Start TCP Server</b>.", False),
                    ("To skip that step next time, let the server start with LiveSplit: LiveSplit's <b>Settings</b> → <b>Startup "
                     "Behavior</b>.", False),
                    ("Turn on <b>Follow my runs</b> here and <b>Save</b>.", False),
                    ("Add the overlay below to OBS, or a <b>Splits</b> block to one of your own.", False),
                    ("Connectors can react to a start, split, gold split, finish, new record or reset.", False),
                ])
                with button_row():
                    outline_button("Create a splits overlay", self.create_overlay, icon="add").props("dense").classes("px-3")
                hint("LiveSplit itself is a Windows app. On macOS and Linux, connect to a Windows PC, or run it with Wine on Linux. "
                     "The web version, LiveSplit One, can't be followed.")

    async def create_overlay(self) -> None:
        ok, result = await run.io_bound(ls.create_overlay)
        if ok:
            notify(f"Add “{result}” to OBS from Settings → About, or change its look in Spore Studio.", type="success", source="app",
                   title="Splits overlay created", actions=nav_spore_template(result))
        else:
            notify(result, type="warning", source="app", title="Couldn't create the overlay")

    # -- status ----------------------------------------------------------------------------

    @staticmethod
    def status_parts(status: str, detail: str, state: Dict[str, Any]) -> Tuple[str, str, str, str]:
        """(pill kind, pill text, card name, card line)."""
        if status == "connected":
            name = " · ".join(x for x in (state.get("game"), state.get("category")) if x) or "No splits open"
            return "ok", "Connected", name, PHASE_WORDS.get(state.get("phase", ""), "Connected")
        if status == "error":
            return "error", "Problem", "LiveSplit", detail or "Couldn't connect"
        if status == "connecting":
            return "busy", "Waiting", "LiveSplit", detail or "Connecting…"
        return "off", "Turned off", "LiveSplit", "Turn it on below to follow your runs"

    def show_status(self) -> None:
        service = ls.get_livesplit_service()
        state = service.state()
        kind, pill, name, line = self.status_parts(service.status, service.status_detail, state)
        if self._page is not None:
            self._page.set_status([(kind, pill)])
        if self._card is None:
            return
        self._card.set(name, kind, line, icon="timer")
        meta = []
        if kind == "ok" and state["splits"]:
            meta = [("Splits", str(len(state["splits"])), "", ""), ("Attempts", str(state["attempts"]), "", ""),
                    ("Personal best", state["best_time"] or "None yet", "", ""),
                    ("Gold splits", "On" if service.compares else "Off", "" if service.compares else "see the note below",
                     "" if service.compares else "warn")]
        self._card.set_meta(meta)
