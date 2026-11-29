# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Settings → Heart rate: Pulsoid or HypeRate, live BPM and how to use it."""

from __future__ import annotations

import copy
import logging
from typing import Any, Dict, Optional

from nicegui import ui

from ...heart_rate_service import PROVIDERS, HeartRateSettings, get_heart_rate_service
from ...notification_engine import notify
from ...ui_timer import layout_schedule
from .integration_ui import AccountCard, IntegrationPage, field, field_label, fields, hint, section, steps, switch_row

logger = logging.getLogger(__name__)

PROVIDER_LABELS = {"pulsoid": "Pulsoid", "hyperate": "HypeRate"}


class HeartRateTab:
    name = "Heart Rate"

    def __init__(self) -> None:
        self.buffer: HeartRateSettings = HeartRateSettings()
        self.dirty = False
        self.ui_elements: Dict[str, Any] = {}
        self._page: Optional[IntegrationPage] = None
        self._card: Optional[AccountCard] = None
        self._timer: Any = None
        self._provider_boxes: Dict[str, Any] = {}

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
        self.buffer = copy.deepcopy(get_heart_rate_service().load())
        self.dirty = False

    def _set(self, key: str, value: Any) -> None:
        if getattr(self.buffer, key) != value:
            setattr(self.buffer, key, value)
            self.dirty = True
        if key == "provider":
            self._show_provider()

    # -- status --------------------------------------------------------------------------

    @staticmethod
    def status_parts(snap: Dict[str, Any], settings: HeartRateSettings) -> tuple:
        """(pill kind, short text, card name, card line)."""
        name = PROVIDER_LABELS.get(settings.provider, "Heart rate")
        if not settings.enabled:
            return "off", "Turned off", name, "Turn it on below to read your heart rate"
        if not settings.credentials_ready():
            return "off", "Not set up", name, "Add your token below, then Save"
        status = snap.get("status")
        if status == "connected" and snap.get("bpm") is not None:
            return "ok", f"{snap['bpm']} BPM", name, f"Live · {snap['bpm']} BPM"
        if status == "connected":
            return "warn", "No reading", name, "Connected · waiting for your device to send a reading"
        if status == "error":
            return "error", "Error", name, str(snap.get("detail") or "Couldn't connect")
        return "busy", "Connecting", name, str(snap.get("detail") or "Connecting…")

    def _refresh_status(self) -> None:
        try:
            svc = get_heart_rate_service()
            snap = svc.snapshot()
            kind, short, name, line = self.status_parts(snap, svc.settings)
            if self._page is not None:
                self._page.set_status([(kind, short)])
            if self._card is not None:
                self._card.set(name, {"busy": "busy"}.get(kind, kind), line, icon="favorite")
                meta = []
                for key, label in (("min", "Lowest"), ("avg", "Average"), ("max", "Highest")):
                    if snap.get(key) is not None:
                        meta.append((label, f"{snap[key]} BPM", "this session", ""))
                self._card.set_meta(meta)
        except Exception:
            logger.debug("heart rate status refresh failed", exc_info=True)

    def _show_provider(self) -> None:
        for key, box in self._provider_boxes.items():
            box.set_visibility(key == self.buffer.provider)

    # -- build ---------------------------------------------------------------------------

    def build(self, parent_container) -> None:
        self._load()
        self._page = page = IntegrationPage(
            parent_container,
            "heart_rate",
            "Heart rate",
            "Show your live BPM on stream and react to it with connectors",
            on_save=self.save,
            on_discard=self.discard,
            is_dirty=self.has_unsaved_changes,
            help_topic="heart_rate",
            help_tooltip="Heart rate setup",
            icon="favorite",
        )
        with page.column():
            with section("monitor_heart", "Connection"):
                self._card = AccountCard("heart_rate", "Heart rate monitor")
                self.ui_elements["enabled"] = switch_row(
                    "Read my heart rate",
                    "Connect whenever Mycelian runs",
                    bool(self.buffer.enabled),
                    lambda v: self._set("enabled", bool(v)),
                )
                field_label("Service", "Which app sends your heart rate")
                self.ui_elements["provider"] = ui.toggle(
                    {k: PROVIDER_LABELS[k] for k in PROVIDERS}, value=self.buffer.provider,
                    on_change=lambda e: self._set("provider", e.value or "pulsoid"),
                ).props("no-caps dense unelevated")
                self._provider_boxes["pulsoid"] = box = ui.element("div").classes("w-full")
                with box:
                    with fields(one=True):
                        self.ui_elements["pulsoid_token"] = field(
                            "Pulsoid access token", value=self.buffer.pulsoid_token, password=True,
                            placeholder="xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx",
                            tip="pulsoid.net → Account → Tokens (or the BRO/Widgets page): create a token with data:heart_rate:read",
                            on_change=lambda e: self._set("pulsoid_token", str(e.value or "").strip()),
                        )
                self._provider_boxes["hyperate"] = box = ui.element("div").classes("w-full")
                with box:
                    with fields():
                        self.ui_elements["hyperate_api_key"] = field(
                            "HypeRate API key", value=self.buffer.hyperate_api_key, password=True,
                            tip="From HypeRate's developer program (hyperate.io)",
                            on_change=lambda e: self._set("hyperate_api_key", str(e.value or "").strip()),
                        )
                        self.ui_elements["hyperate_session"] = field(
                            "Session ID", value=self.buffer.hyperate_session, placeholder="ABCD",
                            tip="The ID the HypeRate app shows while it streams your heart rate",
                            on_change=lambda e: self._set("hyperate_session", str(e.value or "").strip()),
                        )
                self._show_provider()
        with page.column():
            with section("checklist", "Use it"):
                steps([
                    ("Pair your watch or chest strap with the Pulsoid or HypeRate app and start it.", False),
                    ("Paste the token here, turn on <b>Read my heart rate</b> and <b>Save</b>.", False),
                    ("In Spore Studio, add a <b>Data display</b> or <b>Text</b> block with a feed on "
                     "<b>Heart rate update</b> (field <code>bpm</code>).", False),
                    ("In Connectors, the <b>Heart rate crosses a value</b> trigger reacts when you pass a BPM.", False),
                ])
                hint("Chat commands and connector text can show <code>{heart_rate.bpm}</code>, "
                     "<code>{heart_rate.min}</code>, <code>{heart_rate.max}</code> and <code>{heart_rate.avg}</code> "
                     "(this session).")
        self._timer = layout_schedule(2.0, self._refresh_status, active=True)
        self._refresh_status()

    # -- save ----------------------------------------------------------------------------

    def save(self) -> None:
        if get_heart_rate_service().save_settings(copy.deepcopy(self.buffer)):
            notify("", type="success", source="app", title="Heart rate settings saved")
            self.dirty = False
        else:
            notify("Try again; the details are in the log.", type="error", source="app",
                   title="Couldn't save the heart rate settings")
        self._refresh_status()

    def discard(self) -> None:
        self._load()
        for key in ("pulsoid_token", "hyperate_api_key", "hyperate_session", "provider", "enabled"):
            el = self.ui_elements.get(key)
            if el is not None and hasattr(el, "value"):
                el.value = getattr(self.buffer, key)
        self._show_provider()
        self.dirty = False
