# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Queue tab of the Chatbot window: the viewer queue (join list) for viewer games
(see :mod:`modules.viewer_queue`): open / close, pick the next viewers, edit the list, settings.

Settings save as you change them. The list refreshes on a light timer (skipped while hidden).
"""

from __future__ import annotations

import logging
from typing import Any, Callable, Optional

from nicegui import ui

from ..notification_engine import notify
from ..ui_buttons import outline_button, primary_button
from ..ui_timer import layout_schedule
from ..viewer_queue import get_viewer_queue
from .chatbot_gp_styles import card, inject_styles, open_in_spore_studio, toggle
from .tab_visibility import chatbot_subtab_hidden, on_chatbot_subtab_shown

logger = logging.getLogger(__name__)

TAB = "Queue"


class QueuePanel:
    def __init__(self) -> None:
        self.root: Optional[ui.element] = None
        self.list_box: Optional[ui.element] = None
        self._timer = None
        self._sig: Any = None

    def build(self, container: ui.element) -> None:
        inject_styles()
        self._stop_timer()
        container.clear()
        with container:
            with ui.scroll_area().classes("w-full grow"), ui.element("div").classes("cnx w-full"):
                self.root = ui.element("div").classes("gp-wrap w-full")
        self.refresh()
        on_chatbot_subtab_shown(TAB, self._tick)
        self._timer = layout_schedule(1.0, self._tick)

    def _stop_timer(self) -> None:
        if self._timer is not None:
            try:
                self._timer.cancel()
            except Exception:
                pass
            self._timer = None

    def refresh(self) -> None:
        if self.root is None or self.root.is_deleted:
            return
        q = get_viewer_queue()
        q.load()
        s = q.settings
        self.root.clear()
        with self.root:
            with ui.element("div").classes("gp-cols"):
                with ui.element("div").classes("gp-col"):
                    self.list_box = ui.element("div").classes("w-full")
                with ui.element("div").classes("gp-col"):
                    self._settings_card(s)
        self._sig = None
        self._render_list()

    def _tick(self) -> None:
        if self.root is None or self.root.is_deleted:
            self._stop_timer()
            return
        if chatbot_subtab_hidden(TAB):
            return
        self._render_list()

    # -- the queue ----------------------------------------------------------------------

    def _render_list(self) -> None:
        box = self.list_box
        if box is None or box.is_deleted:
            return
        st = get_viewer_queue().state()
        sig = (st["enabled"], st["open"], tuple((e["name"], e["note"]) for e in st["entries"]),
               tuple(p["name"] for p in st["playing"]))
        if sig == self._sig:
            return
        self._sig = sig
        box.clear()
        with box:
            badge = "Off" if not st["enabled"] else ("Open" if st["open"] else "Closed")
            head, body = card("Viewer queue", "groups", badge, badge_live=st["open"])
            with body:
                if not st["enabled"]:
                    ui.label("Turn the queue on in the settings to let viewers join with "
                             f"{st['command']}.").classes("gp-hint")
                    return
                with ui.element("div").classes("gp-btns"):
                    if st["open"]:
                        outline_button("Close the queue", lambda: self._control("close"), icon="lock")
                    else:
                        primary_button("Open the queue", lambda: self._control("open"), icon="lock_open")
                    primary_button("Pick next", lambda: self._control("next"), icon="skip_next").props(
                        "" if st["entries"] else "disable")
                    outline_button("Pick random", lambda: self._control("random"), icon="shuffle").props(
                        "" if st["entries"] else "disable")
                ui.label("Playing").classes("gp-hint").style("font-weight:700;margin-top:6px")
                if st["playing"]:
                    for p in st["playing"]:
                        ui.label(f"▶  {p['name']}" + (f"  ·  {p['note']}" if p["note"] else "")).style("font-weight:600")
                else:
                    ui.label("Nobody yet.").classes("gp-hint")
                ui.label(f"Waiting ({len(st['entries'])})").classes("gp-hint").style("font-weight:700;margin-top:8px")
                if not st["entries"]:
                    ui.label(f"Nobody is waiting. Viewers type {st['command']} (with an optional note, "
                             "such as their in-game name).").classes("gp-hint")
                for e in st["entries"]:
                    with ui.row().classes("w-full items-center no-wrap gap-1"):
                        ui.label(f"{e['position']}.").classes("gp-hint").style("width:2em")
                        ui.label(e["name"]).style("font-weight:600")
                        if e["note"]:
                            ui.label(e["note"]).classes("gp-hint")
                        ui.element("div").classes("grow")
                        ui.button(icon="arrow_upward", on_click=lambda n=e["name"]: self._move(n, -1)).props(
                            "flat dense round size=sm").tooltip("Move up")
                        ui.button(icon="arrow_downward", on_click=lambda n=e["name"]: self._move(n, 1)).props(
                            "flat dense round size=sm").tooltip("Move down")
                        ui.button(icon="close", on_click=lambda n=e["name"]: self._control("remove", n)).props(
                            "flat dense round size=sm color=negative").tooltip(f"Remove {e['name']}")
                if st["entries"]:
                    with ui.element("div").classes("gp-btns"):
                        ui.button("Clear the queue", icon="delete_sweep", on_click=lambda: self._control("clear")).props(
                            "flat dense no-caps color=negative")

    def _control(self, op: str, name: str = "") -> None:
        result = get_viewer_queue().control(op, name)
        if op in ("next", "random") and not result.get("ok"):
            notify("", type="info", source="chatbot", title="The queue is empty")
        self._sig = None
        self._render_list()

    def _move(self, name: str, delta: int) -> None:
        get_viewer_queue().move(name, delta)
        self._sig = None
        self._render_list()

    # -- settings ---------------------------------------------------------------------------

    def _save(self, apply: Callable[[Any], None], rebuild: bool = False) -> None:
        q = get_viewer_queue()
        settings = q.settings
        apply(settings)
        if not q.save_settings(settings):
            notify("", type="error", source="chatbot", title="Couldn't save the queue settings", hint="Try again.")
        elif rebuild:
            self.refresh()

    def _cmd_input(self, label: str, value: str, key: str, default: str) -> None:
        box = ui.input(label, value=value).props("outlined dense prefix=!").classes("gp-mono")
        box.on("blur", lambda: self._save(lambda s: setattr(s, key, str(box.value or default))))

    def _settings_card(self, s: Any) -> None:
        _head, body = card("Queue settings", "tune")
        with body:
            toggle("Use the viewer queue", "Viewers can join while you have it open", s.enabled,
                   lambda v: self._save(lambda st: setattr(st, "enabled", v), rebuild=True))
            with ui.element("div").style("display:grid;grid-template-columns:1fr 1fr;gap:8px"):
                self._cmd_input("Join", s.join_command, "join_command", "join")
                self._cmd_input("Leave", s.leave_command, "leave_command", "leave")
                self._cmd_input("Position", s.position_command, "position_command", "position")
                self._cmd_input("Pick next (mods)", s.next_command, "next_command", "next")
                for label, key, minimum, hint in (("Most people", "max_size", 0, "0 = no limit"),
                                                  ("Picked at a time", "pick_count", 1, "")):
                    box = ui.number(label, value=getattr(s, key), min=minimum, step=1, format="%d").props(
                        "outlined dense debounce=500")
                    box.on_value_change(lambda e, k=key, m=minimum: self._save(
                        lambda st: setattr(st, k, max(m, int(e.value or 0)))))
                    if hint:
                        box.tooltip(hint)
            toggle("Subscribers go first", "Subs, VIPs and mods join ahead of everyone else", s.subs_first,
                   lambda v: self._save(lambda st: setattr(st, "subs_first", v)))
            toggle("Let picked viewers join again", "", s.allow_rejoin,
                   lambda v: self._save(lambda st: setattr(st, "allow_rejoin", v)))
            toggle("Answer in chat", "Confirm joins and positions, and name who's up", s.reply_in_chat,
                   lambda v: self._save(lambda st: setattr(st, "reply_in_chat", v)))
            ui.label("During a marble race's join time, !join enters the race instead. Show the queue on stream with "
                     "a Viewer queue block in Spore Studio, and add the Viewer queue dock in OBS "
                     "(Settings → OBS → OBS docks).").classes("gp-hint")
            with ui.element("div").classes("gp-btns"):
                ui.button("Open Spore Studio", icon="auto_awesome", on_click=lambda: open_in_spore_studio("")).props(
                    "outline no-caps dense color=primary")
