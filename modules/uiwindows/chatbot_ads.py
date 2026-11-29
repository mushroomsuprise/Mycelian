# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Ads tab of the Chatbot window: the ad manager (see :mod:`modules.ad_manager`): chat warnings
before Twitch ads, messages when a break starts and ends, and Snooze / Run buttons.

Settings save as you change them. The status refreshes once a second while the tab shows.
"""

from __future__ import annotations

import logging
import time
from typing import Any, Callable, Optional

from nicegui import ui

from ..ad_manager import RUN_LENGTHS, get_ad_manager
from ..notification_engine import notify
from ..ui_buttons import outline_button
from ..ui_timer import layout_schedule
from .chatbot_gp_styles import card, inject_styles, open_in_spore_studio, toggle
from .tab_visibility import chatbot_subtab_hidden, on_chatbot_subtab_shown

logger = logging.getLogger(__name__)

TAB = "Ads"


def _clock(seconds: float) -> str:
    s = max(0, int(seconds))
    return f"{s // 60}:{s % 60:02d}"


class AdsPanel:
    def __init__(self) -> None:
        self.root: Optional[ui.element] = None
        self.status: Optional[ui.label] = None
        self.detail: Optional[ui.label] = None
        self._timer = None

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
        mgr = get_ad_manager()
        mgr.load()
        s = mgr.settings
        self.root.clear()
        with self.root:
            with ui.element("div").classes("gp-cols"):
                with ui.element("div").classes("gp-col"):
                    self._status_card()
                with ui.element("div").classes("gp-col"):
                    self._settings_card(s)
        self._tick()

    def _tick(self) -> None:
        if self.root is None or self.root.is_deleted:
            self._stop_timer()
            return
        if chatbot_subtab_hidden(TAB) or self.status is None or self.status.is_deleted:
            return
        st = get_ad_manager().snapshot()
        now = time.time()
        if not st["enabled"]:
            text, detail = "Off", "Turn the ad manager on to warn chat and show a countdown."
        elif st["state"] == "break":
            text, detail = f"Ad break · {_clock(st['break_ends_at'] - now)} left", "Ads are playing."
        elif st["next_ad_at"]:
            text = f"Next ad in {_clock(st['next_ad_at'] - now)}"
            bits = [f"{st['ad_seconds']} s ad" if st["ad_seconds"] else ""]
            if st["snoozes"] is not None:
                bits.append(f"{st['snoozes']} snoozes left")
            detail = " · ".join(b for b in bits if b)
        else:
            text = "No ad scheduled"
            detail = "Twitch schedules ads while you're live." if not st["live"] else ""
        self.status.set_text(text)
        if self.detail is not None:
            self.detail.set_text(detail + (f"  {st['message']}" if st.get("message") else ""))

    # -- cards -------------------------------------------------------------------------

    def _status_card(self) -> None:
        _head, body = card("Next ad", "campaign")
        with body:
            self.status = ui.label("").style("font-size:1.25rem;font-weight:700")
            self.detail = ui.label("").classes("gp-hint")
            with ui.element("div").classes("gp-btns"):
                outline_button("Snooze 5 minutes", lambda: self._control("snooze"), icon="snooze")
            with ui.element("div").classes("gp-btns"):
                for secs in (60, 90, 180):
                    label = f"Run {secs} s" if secs < 120 else f"Run {secs // 60} min"
                    ui.button(label, icon="play_arrow", on_click=lambda v=secs: self._control("run", v)).props(
                        "flat dense no-caps")
            ui.label("The ad schedule comes from Twitch (it can take 30 seconds to update). Snoozing pushes the next "
                     "ad back 5 minutes; Twitch gives a few snoozes and refills them over time.").classes("gp-hint")

    def _control(self, op: str, length: Any = None) -> None:
        result = get_ad_manager().control(op, length)
        if not result.get("ok"):
            notify("", type="warning", source="chatbot", title="Couldn't reach Twitch", hint=result.get("message", ""))
        elif op == "run":
            notify(f"Starting a {result.get('length')}-second ad", type="info", source="chatbot")

    def _save(self, apply: Callable[[Any], None], rebuild: bool = False) -> None:
        mgr = get_ad_manager()
        settings = mgr.settings
        apply(settings)
        if not mgr.save_settings(settings):
            notify("", type="error", source="chatbot", title="Couldn't save the ad settings", hint="Try again.")
        elif rebuild:
            self.refresh()

    def _text(self, label: str, value: str, key: str, hint: str) -> None:
        box = ui.input(label, value=value).props("outlined dense").classes("w-full")
        box.on("blur", lambda: self._save(lambda s: setattr(s, key, str(box.value or ""))))
        box.tooltip(hint)

    def _settings_card(self, s: Any) -> None:
        _head, body = card("Ad manager", "tune", "On" if s.enabled else "Off", badge_live=s.enabled)
        with body:
            toggle("Use the ad manager", "Warn chat before ads and show the Ad countdown on stream", s.enabled,
                   lambda v: self._save(lambda st: setattr(st, "enabled", v), rebuild=True))
            warn = ui.number("Warn this many seconds before", value=s.warn_seconds, min=5, step=5, format="%d").props(
                "outlined dense debounce=500")
            warn.on_value_change(lambda e: self._save(lambda st: setattr(st, "warn_seconds", max(5, int(e.value or 60)))))
            self._text("Warning", s.warn_message, "warn_message", "{seconds} or {minutes}. Empty: no warning in chat.")
            self._text("When the break starts", s.start_message, "start_message", "{seconds}. Empty: say nothing.")
            self._text("When the break ends", s.end_message, "end_message", "Empty: say nothing.")
            toggle("Also show the warning on the chat banner", "", s.banner,
                   lambda v: self._save(lambda st: setattr(st, "banner", v)))
            ui.label("Show the countdown with an Ad countdown block in Spore Studio, and add the Ad manager dock in "
                     "OBS (Settings → OBS → OBS docks). Ads need a Twitch sign-in that allows reading and running "
                     f"ads. Ad lengths: {', '.join(str(v) for v in RUN_LENGTHS)} seconds.").classes("gp-hint")
            with ui.element("div").classes("gp-btns"):
                ui.button("Open Spore Studio", icon="auto_awesome", on_click=lambda: open_in_spore_studio("")).props(
                    "outline no-caps dense color=primary")
