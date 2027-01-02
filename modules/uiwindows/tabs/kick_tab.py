# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Settings → Kick: channel, Kick app keys, sign-in (streamer and bot account), alerts."""

from __future__ import annotations

import copy
import logging
from typing import Any, Dict, Optional

from nicegui import run, ui

from ...kick_service import REDIRECT_URI, SCOPES, KickSettings, get_kick_service
from ...notification_engine import notify
from ...ui_buttons import outline_button, primary_button
from ...ui_timer import layout_schedule
from .base import ServicePageTab
from .integration_ui import AccountCard, IntegrationPage, field, fields, hint, section, steps, switch_row

logger = logging.getLogger(__name__)

# What this form edits. Everything else in KickSettings belongs to the sign-in and the channel lookup.
_FORM_FIELDS = ("enabled", "channel_slug", "chatroom_id", "client_id", "client_secret", "alerts_enabled", "send_as_bot",
                "chat_commands_enabled", "chatbot_events_enabled")


class KickTab(ServicePageTab):
    live_timers = ("_timer",)
    name = "Kick"

    def __init__(self) -> None:
        self.buffer = KickSettings()
        self._shown = KickSettings()  # the saved settings the form was filled from
        self.dirty = False
        self.ui_elements: Dict[str, Any] = {}
        self._page: Optional[IntegrationPage] = None
        self._card: Optional[AccountCard] = None
        self._timer: Any = None
        self._busy = False

    def on_enter(self) -> None:
        self._set_live(True)
        layout_schedule(0.05, self._refresh_status, once=True)

    def _load(self) -> None:
        self.buffer = copy.deepcopy(get_kick_service().load())
        self._shown = copy.deepcopy(self.buffer)
        self._note_shown(get_kick_service().stored_unread)
        self.dirty = False

    def _edits(self) -> Dict[str, Any]:
        return {key: getattr(self.buffer, key) for key in _FORM_FIELDS
                if getattr(self.buffer, key) != getattr(self._shown, key)}

    def _reload_keeping_edits(self) -> None:
        """After signing in or out: show what that changed, and keep what the user hasn't saved yet."""
        edits = self._edits()
        self._load()
        for key, value in edits.items():
            self._set(key, value)
        self._fill_form()

    def _fill_form(self) -> None:
        for key in _FORM_FIELDS:
            el = self.ui_elements.get(key)
            if el is not None and hasattr(el, "value"):
                el.value = getattr(self.buffer, key)

    def _set(self, key: str, value: Any) -> None:
        if getattr(self.buffer, key) != value:
            setattr(self.buffer, key, value)
            self.dirty = True

    @staticmethod
    def status_parts(snap: Dict[str, Any], s: KickSettings) -> tuple:
        """(pill kind, short text, card line)."""
        if not s.enabled:
            return "off", "Turned off", "Turn on Kick below to read your channel"
        if not (s.channel_slug or s.chatroom_id):
            return "off", "Not set up", "Type your Kick channel name, then Save"
        status = snap.get("status")
        signed = f" · signed in as {s.account_name}" if s.account_name else " · not signed in (can't send chat)"
        if status == "connected":
            return "ok", "Connected", (snap.get("detail") or "Reading chat") + signed
        if status == "error":
            return "error", "Error", str(snap.get("detail") or "Couldn't connect")
        return "busy", "Connecting", str(snap.get("detail") or "Connecting…")

    def _refresh_status(self) -> None:
        try:
            svc = get_kick_service()
            kind, short, line = self.status_parts(svc.snapshot(), svc.settings)
            if self._page is not None:
                self._page.set_status([(kind, short)])
            if self._card is not None:
                self._card.set(svc.settings.channel_slug or "Kick channel", kind, line)
                meta = []
                if svc.settings.bot_name:
                    meta.append(("Bot account", svc.settings.bot_name, "posts chat replies" if svc.settings.send_as_bot else "not used", ""))
                self._card.set_meta(meta)
        except Exception:
            logger.debug("Kick status refresh failed", exc_info=True)

    def build(self, parent_container) -> None:
        self._load()
        self._page = page = IntegrationPage(
            parent_container, "kick", "Kick", "Kick chat, subs, gifts and hosts in Mycelian",
            on_save=self.save, on_discard=self.discard, is_dirty=self.has_unsaved_changes,
            help_topic="integrations_kick", help_tooltip="Kick setup help",
        )
        b = self.buffer
        with page.column():
            with section("live_tv", "Channel"):
                self._card = AccountCard("kick", "Kick channel")
                with self._card.actions:
                    outline_button("Sign in", lambda: self._sign_in(False), icon="login").props("dense").classes("px-3")
                self.ui_elements["enabled"] = switch_row("Use Kick", "Read your channel's chat and events while Mycelian runs",
                                                         bool(b.enabled), lambda v: self._set("enabled", bool(v)))
                with fields():
                    self.ui_elements["channel_slug"] = field(
                        "Channel name", value=b.channel_slug, placeholder="yourname",
                        tip="As in kick.com/yourname",
                        on_change=lambda e: self._set("channel_slug", str(e.value or "").strip().lower().lstrip("@")))
                    self.ui_elements["chatroom_id"] = field(
                        "Chatroom ID (optional)", value=b.chatroom_id, placeholder="Found automatically",
                        tip="Only if Kick blocks the automatic lookup: open kick.com/api/v2/channels/yourname in a "
                            "browser and copy chatroom → id",
                        on_change=lambda e: self._set("chatroom_id", str(e.value or "").strip()))
                self.ui_elements["alerts_enabled"] = switch_row("Kick alerts", "Subs, gifted subs, hosts and follows play your alerts",
                                                                bool(b.alerts_enabled), lambda v: self._set("alerts_enabled", bool(v)))
                self.ui_elements["chat_commands_enabled"] = switch_row(
                    "Chatbot commands", "Kick chat runs your !commands, mini-games, Q&A and the viewer queue",
                    bool(b.chat_commands_enabled), lambda v: self._set("chat_commands_enabled", bool(v)))
                self.ui_elements["chatbot_events_enabled"] = switch_row(
                    "Chatbot events", "Kick chat, follows, subs, gifts, hosts and Kicks fire your Kick chatbot events",
                    bool(b.chatbot_events_enabled), lambda v: self._set("chatbot_events_enabled", bool(v)))
            with section("key", "Kick app (for sending chat)"):
                with fields():
                    self.ui_elements["client_id"] = field(
                        "Client ID", value=b.client_id, on_change=lambda e: self._set("client_id", str(e.value or "").strip()))
                    self.ui_elements["client_secret"] = field(
                        "Client secret", value=b.client_secret, password=True,
                        on_change=lambda e: self._set("client_secret", str(e.value or "").strip()))
                hint(f"Redirect URL to enter in your Kick app: <code>{REDIRECT_URI}</code><br>Scopes: <code>{SCOPES}</code>")
        with page.column():
            with section("smart_toy", "Bot account (optional)"):
                with ui.element("div").classes("gp-btns"):
                    primary_button("Sign in the bot account", lambda: self._sign_in(True), icon="smart_toy").props("dense")
                    ui.button("Remove bot", icon="logout", on_click=self._remove_bot).props("flat dense no-caps")
                self.ui_elements["send_as_bot"] = switch_row(
                    "Send chat as the bot account", "Chatbot replies and connector messages post from the bot",
                    bool(b.send_as_bot), lambda v: self._set("send_as_bot", bool(v)))
                hint("Sign in with a second Kick account in a private browser window, or sign out of your main "
                     "account on kick.com first. If the bot can't post, the message goes out from your channel.")
            with section("checklist", "Set it up"):
                steps([
                    ("Type your channel name, turn on <b>Use Kick</b> and <b>Save</b>. Chat and subs start arriving.", False),
                    ("To send chat: at <b>kick.com → Settings → Developer</b>, create an app with the redirect URL "
                     "above and the scopes listed, paste its client ID and secret here, <b>Save</b>, then <b>Sign in</b>.", False),
                    ("Show Kick chat on the overlay: in Source Settings → chat, turn on <b>Enable Kick Chat</b>.", False),
                    ("Chatbot commands work in Kick chat; pick <b>Kick</b> under <i>Send to</i> to answer there.", False),
                ])
                hint("Kick only sends follows and Kicks gifts to apps with a public web address, so those may not "
                     "show up. Subs, gifted subs, hosts and chat do.")
        self._timer = layout_schedule(2.0, self._refresh_status, active=True)
        self._refresh_status()

    async def _sign_in(self, bot: bool) -> None:
        if self._busy:
            return
        if self.dirty:
            self.save()
        self._busy = True
        notify("Finish signing in in your browser.", type="info", source="kick",
               title="Signing in the Kick bot account" if bot else "Signing in to Kick")
        try:
            ok, message = await run.io_bound(get_kick_service().connect, bot)
        finally:
            self._busy = False
        notify(message if not ok else "", type="success" if ok else "error", source="kick",
               title=message if ok else "Couldn't sign in to Kick")
        self._reload_keeping_edits()
        self._refresh_status()

    def _remove_bot(self) -> None:
        get_kick_service().disconnect_account(bot=True)
        self._reload_keeping_edits()
        self._refresh_status()

    def save(self) -> None:
        svc = get_kick_service()
        if self._save_blocked(svc.stored_unread, self.discard):
            return
        # Only what the user changed: the chatroom ID may have been found since the form was filled.
        merged = copy.deepcopy(svc.load())
        for key, value in self._edits().items():
            setattr(merged, key, value)
        if svc.save_settings(merged):
            notify("", type="success", source="kick", title="Kick settings saved")
            self._load()
            self._fill_form()
        else:
            notify("Try again; the details are in the log.", type="error", source="kick", title="Couldn't save the Kick settings")
        self._refresh_status()

    def discard(self) -> None:
        self._load()
        self._fill_form()
        self.dirty = False
