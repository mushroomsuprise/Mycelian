# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Settings → RetroAchievements: the player whose unlocks the Games Tracker follows."""

from __future__ import annotations

import logging
import time
from typing import Any, Dict, Optional, Tuple

from nicegui import background_tasks, run

from ... import retroapi
from ...ui_buttons import outline_button
from .integration_ui import AccountCard, UsageRow, fields, hint, initial_of, open_url, section, steps
from .service_tab import ServiceTab

logger = logging.getLogger(__name__)

PROFILE_EVERY_S = 60.0
NEVER = float("-inf")


class RetroTab(ServiceTab):
    name = "RetroAchievements"
    key = "retro"
    title = "RetroAchievements"
    subtitle = "Achievements for classic games, in your Games Tracker, alerts and connectors"
    help_topic = "retroachievements"
    help_tooltip = "RetroAchievements setup"
    source = "retro"

    def __init__(self) -> None:
        super().__init__()
        self._card: Optional[AccountCard] = None
        self._usage: Any = None
        self._profile: Dict[str, Any] = {}
        self._error = ""
        self._asked_at = NEVER
        self._asking = False

    def read_settings(self) -> retroapi.RetroSettings:
        return retroapi.load_settings()

    def settings_unread(self) -> bool:
        return retroapi.settings_unread()

    def write_settings(self, settings: retroapi.RetroSettings) -> bool:
        if not retroapi.save_settings(settings):
            return False
        self._profile, self._error, self._asked_at = {}, "", NEVER
        from ...game_tracker.service import get_service

        get_service().sync_now("retro")
        return True

    def build_body(self, page) -> None:
        with page.column():
            with section("sports_esports", "Account"):
                self._card = AccountCard("retro", "Player")
                with self._card.actions:
                    outline_button("Get my key", lambda: open_url(f"{retroapi.SITE_URL}/settings"), icon="open_in_new").props(
                        "dense").classes("px-3")
                self.switch("enabled", "Follow my RetroAchievements", "Reads your games and new unlocks while Mycelian runs")
                with fields():
                    self.text_field("username", "Username", placeholder="Your RetroAchievements name")
                    self.text_field("api_key", "Web API key", password=True,
                                    tip="retroachievements.org → Settings → Keys → Web API Key")
                self.switch("hardcore_only", "Count hardcore unlocks only",
                            "Off: softcore and hardcore both count. Changing this starts a new silent import")
        with page.column():
            with section("checklist", "Use it"):
                steps([
                    ("Sign in to RetroAchievements in your emulator, so unlocks reach your profile.", False),
                    ("Enter your username and Web API key here, turn on <b>Follow my RetroAchievements</b> and <b>Save</b>.", False),
                    ("Your games show up in the <b>Games Tracker</b> tab. The first import is silent.", False),
                    ("New unlocks then fire the <b>Trophy or achievement unlocked</b> trigger, chat events and overlays.", False),
                ])
                hint("A new unlock usually shows up within half a minute.")
                self._usage = UsageRow(["RetroAchievements"], page=page)

    # -- status ----------------------------------------------------------------------------

    @staticmethod
    def status_parts(settings: retroapi.RetroSettings, profile: Dict[str, Any], error: str) -> Tuple[str, str, str]:
        """(pill kind, pill text, card line)."""
        if not settings.enabled:
            return "off", "Turned off", "Turn it on below to follow your unlocks"
        if not settings.ready():
            return "off", "Not set up", "Add your username and Web API key below, then Save"
        if error:
            return "error", "Problem", error
        if not profile:
            return "busy", "Checking", "Reading your profile…"
        return "ok", "Connected", profile.get("doing") or "Connected"

    def show_status(self) -> None:
        settings = retroapi.load_settings()
        kind, pill, line = self.status_parts(settings, self._profile, self._error)
        if self._page is not None:
            self._page.set_status([(kind, pill)])
        if self._card is not None:
            name = self._profile.get("user") or settings.username or "RetroAchievements"
            ok = kind == "ok"
            self._card.set(name, kind, line, initial=initial_of(name) if ok else None,
                           photo_url=self._profile.get("avatar") if ok else None)
            meta = []
            if ok:
                meta.append(("Points", f"{self._profile['points']:,}", "hardcore", ""))
                if self._profile.get("softcore_points"):
                    meta.append(("Points", f"{self._profile['softcore_points']:,}", "softcore", ""))
            self._card.set_meta(meta)
        if self._usage is not None:
            self._usage.refresh()
        if settings.ready() and not self._asking and time.monotonic() - self._asked_at > PROFILE_EVERY_S:
            self._asking = True
            background_tasks.create(self._read_profile(), name="retro_profile")

    async def _read_profile(self) -> None:
        client = retroapi.get_client()
        try:
            profile, error = (await run.io_bound(client.profile) if client else {}), ""
        except retroapi.RetroAPIError as e:
            profile, error = {}, f"{e}."
        except Exception:
            logger.debug("RetroAchievements profile read failed", exc_info=True)
            profile, error = {}, "Couldn't read the profile. The details are in the log."
        self._asked_at, self._asking = time.monotonic(), False
        if client is not None and client is retroapi.get_client():  # not for settings that changed meanwhile
            self._profile, self._error = profile or {}, error
        elif client is not None:
            self._asked_at = NEVER
        self.refresh_status()
