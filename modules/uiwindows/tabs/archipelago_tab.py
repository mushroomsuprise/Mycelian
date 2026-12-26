# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Settings → Archipelago: the multiworld room whose console overlays show."""

from __future__ import annotations

import copy
import logging
import threading
from typing import Any, Dict, Optional

from ...archipelago_service import ArchipelagoSettings, get_archipelago_service, parse_server
from ...notification_engine import notify
from ...ui_buttons import outline_button
from ...ui_timer import layout_schedule
from .integration_ui import AccountCard, IntegrationPage, field, fields, hint, section, steps, switch_row

logger = logging.getLogger(__name__)

_FIELDS = ("enabled", "no_join", "server", "slot", "password")


class ArchipelagoTab:
    name = "Archipelago"

    def __init__(self) -> None:
        self.buffer: ArchipelagoSettings = ArchipelagoSettings()
        self.dirty = False
        self.ui_elements: Dict[str, Any] = {}
        self._page: Optional[IntegrationPage] = None
        self._card: Optional[AccountCard] = None
        self._timer: Any = None

    # -- lifecycle -------------------------------------------------------------------------

    def on_enter(self) -> None:
        if self._timer is not None:
            self._timer.active = True
        if self._page is not None:
            self._page.set_active(True)
        layout_schedule(0.05, self._refresh_status, once=True)

    def on_exit(self) -> None:
        if self._timer is not None:
            self._timer.active = False
        if self._page is not None:
            self._page.set_active(False)

    def has_unsaved_changes(self) -> bool:
        return self.dirty

    def _load(self) -> None:
        self.buffer = copy.deepcopy(get_archipelago_service().load())
        self.dirty = False

    def _set(self, key: str, value: Any) -> None:
        if getattr(self.buffer, key) != value:
            setattr(self.buffer, key, value)
            self.dirty = True

    # -- status --------------------------------------------------------------------------

    @staticmethod
    def status_parts(snap: Dict[str, Any], settings: ArchipelagoSettings) -> tuple:
        """(pill kind, short text, card name, card line)."""
        name = settings.slot.strip() or "Archipelago"
        if not settings.enabled:
            return "off", "Turned off", name, "Turn it on below to show your room's console"
        if not settings.credentials_ready():
            needed = "the room link" if settings.no_join else "the room link and your slot name"
            return "off", "Not set up", name, f"Add {needed} below, then Save"
        status = snap.get("status")
        if status == "connected":
            return "ok", "Connected", str(snap.get("slot") or name), str(snap.get("detail") or "Connected")
        if status == "error":
            return "error", "Error", name, str(snap.get("detail") or "Couldn't connect")
        return "busy", "Connecting", name, str(snap.get("detail") or "Connecting…")

    def _refresh_status(self) -> None:
        try:
            svc = get_archipelago_service()
            snap = svc.snapshot()
            kind, short, name, line = self.status_parts(snap, svc.settings)
            if self._page is not None:
                self._page.set_status([(kind, short)])
            if self._card is not None:
                self._card.set(name, {"busy": "busy"}.get(kind, kind), line, icon="public")
                meta = []
                if snap.get("connected"):
                    meta.append(("Players", str(snap.get("players") or 0), "in the room", ""))
                    meta.append(("Games", str(snap.get("games") or 0), "in the room", ""))
                    if snap.get("seed"):
                        meta.append(("Seed", str(snap["seed"]), "", ""))
                self._card.set_meta(meta)
        except Exception:
            logger.debug("archipelago status refresh failed", exc_info=True)

    def _reconnect(self) -> None:
        # stop() joins the worker thread; keep that off the UI loop.
        threading.Thread(target=get_archipelago_service().restart, name="ArchipelagoRestart", daemon=True).start()
        layout_schedule(0.5, self._refresh_status, once=True)

    # -- build ---------------------------------------------------------------------------

    def build(self, parent_container) -> None:
        self._load()
        self._page = page = IntegrationPage(
            parent_container,
            "archipelago",
            "Archipelago",
            "Show your multiworld room's console on stream",
            on_save=self.save,
            on_discard=self.discard,
            is_dirty=self.has_unsaved_changes,
            help_topic="archipelago",
            help_tooltip="Archipelago setup",
            icon="public",
        )
        b = self.buffer
        with page.column():
            with section("lan", "Room"):
                self._card = AccountCard("archipelago", "Archipelago room")
                with self._card.actions:
                    outline_button("Reconnect", self._reconnect, icon="refresh").props("dense").classes("px-3")
                self.ui_elements["enabled"] = switch_row(
                    "Connect to my room",
                    "Read the room's messages whenever Mycelian runs",
                    bool(b.enabled),
                    lambda v: self._set("enabled", bool(v)),
                )
                self.ui_elements["no_join"] = switch_row(
                    "Follow without joining",
                    "Read the room's website instead of joining as your slot. Lines show 1 to 3 minutes late, "
                    "with items, hints and goals only",
                    bool(b.no_join),
                    lambda v: self._set("no_join", bool(v)),
                )
                with fields(one=True):
                    self.ui_elements["server"] = field(
                        "Room link or server address", value=b.server,
                        placeholder="https://archipelago.gg/room/… or archipelago.gg:38281",
                        tip="Paste the room page link from archipelago.gg (best: it follows the port when the room "
                            "restarts), or the address from /connect, such as archipelago.gg:54321 or localhost.",
                        on_change=lambda e: self._set("server", str(e.value or "").strip()),
                    )
                with fields():
                    self.ui_elements["slot"] = field(
                        "Slot name", value=b.slot, placeholder="Your player name",
                        tip="The name from your YAML, exactly as in the room's player list (not an alias). "
                            "Optional with Follow without joining, where it only marks which items are yours.",
                        on_change=lambda e: self._set("slot", str(e.value or "").strip()),
                    )
                    self.ui_elements["password"] = field(
                        "Room password", value=b.password, password=True, placeholder="Leave empty if none",
                        on_change=lambda e: self._set("password", str(e.value or "")),
                    )
                hint("Mycelian joins as a text-only viewer of your slot, so the room shows "
                     "&ldquo;<i>yourname</i> viewing &hellip; has joined&rdquo;. It never plays or sends items. "
                     "Turn on <b>Follow without joining</b> if you don't want that; it needs a room link.")
        with page.column():
            with section("checklist", "Use it"):
                steps([
                    ("Paste your room link and slot name, turn on <b>Connect to my room</b> and <b>Save</b>.", False),
                    ("In Spore Studio, add an <b>Archipelago console</b> block (Chat &amp; community).", False),
                    ("Pick which messages it shows and style it, then add the overlay to OBS as a browser source.",
                     False),
                ])
                hint("Every item sent in the room shows. Hints only show when they involve your slot "
                     "(the server sends other players' hints only to them), unless you follow without joining.")
        self._timer = layout_schedule(2.0, self._refresh_status, active=True)
        self._refresh_status()

    # -- save ----------------------------------------------------------------------------

    def save(self) -> None:
        if self.buffer.server.strip():
            try:
                target = parse_server(self.buffer.server)
                if self.buffer.no_join and "room_id" not in target:
                    raise ValueError("Follow without joining needs a room link (…/room/<id>), not a server address")
            except ValueError as exc:
                notify(str(exc), type="error", source="app", title="Check the room link")
                return
        if not get_archipelago_service().save_settings(copy.deepcopy(self.buffer), restart=False):
            notify("Try again; the details are in the log.", type="error", source="app",
                   title="Couldn't save the Archipelago settings")
            return
        notify("", type="success", source="app", title="Archipelago settings saved")
        self.dirty = False
        self._reconnect()

    def discard(self) -> None:
        self._load()
        for key in _FIELDS:
            el = self.ui_elements.get(key)
            if el is not None and hasattr(el, "value"):
                el.value = getattr(self.buffer, key)
        self.dirty = False
