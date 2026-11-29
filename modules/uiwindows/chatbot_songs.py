# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Songs tab of the Chatbot window: Spotify song requests (``!sr`` / ``!skip``), the request
playing, the waiting list and the settings (see :mod:`modules.song_requests`)."""

from __future__ import annotations

import logging
import time
from typing import Any, Dict, Optional

from nicegui import run, ui

from ..chatbot_core import PERMISSION_CHOICES
from ..notification_engine import notify
from ..song_requests import get_song_requests
from ..ui_buttons import outline_button
from ..ui_timer import layout_schedule
from .chatbot_gp_styles import ago, card, esc, inject_styles, open_in_spore_studio, toggle
from .chatbot_qa import _inject_qa_styles
from .editor_variables import raw_html
from .tab_visibility import chatbot_subtab_hidden, on_chatbot_subtab_shown

logger = logging.getLogger(__name__)

TAB = "Songs"


def spotify_ready() -> tuple:
    """(ready, reason) for song requests: Spotify connected with control allowed."""
    try:
        from .. import spotify

        client = spotify.spotify_client
        if client is None or not (client.spotify_data.refresh_token or "").strip():
            return False, "Connect Spotify in Settings → Spotify first."
        if not client.can_control():
            return False, "Reconnect Spotify (Settings → Spotify → Connect) so Mycelian may add songs to your queue."
    except Exception:
        return False, "Spotify isn't available."
    return True, ""


class SongsPanel:
    def __init__(self) -> None:
        self.root: Optional[ui.element] = None
        self.live: Optional[ui.element] = None
        self._timer = None
        self._version = -1

    def build(self, container: ui.element) -> None:
        inject_styles()
        _inject_qa_styles()
        if self._timer is not None:
            self._timer.cancel()
        container.clear()
        with container:
            with ui.scroll_area().classes("w-full grow"), ui.element("div").classes("cnx w-full"):
                self.root = ui.element("div").classes("gp-wrap w-full")
        self.refresh()
        on_chatbot_subtab_shown(TAB, self._tick)
        self._timer = layout_schedule(1.0, self._tick)

    def refresh(self) -> None:
        if self.root is None or self.root.is_deleted:
            return
        songs = get_song_requests()
        songs.load()
        self.root.clear()
        with self.root:
            with ui.element("div").classes("gp-cols"):
                with ui.element("div").classes("gp-col"):
                    self.live = ui.element("div").classes("gp-col")
                with ui.element("div").classes("gp-col"):
                    self._settings_card(songs)
                    self._overlay_card()
        self._version = -1
        self._render_live()

    def _tick(self) -> None:
        if self.root is None or self.root.is_deleted:
            if self._timer is not None:
                self._timer.cancel()
                self._timer = None
            return
        if chatbot_subtab_hidden(TAB):
            return
        self._render_live()

    def _render_live(self) -> None:
        songs = get_song_requests()
        if self.live is None or self.live.is_deleted or songs.version == self._version:
            return
        self._version = songs.version
        snap = songs.snapshot()
        self.live.clear()
        with self.live:
            self._now_card(snap)
            self._queue_card(snap)

    def _row(self, item: Dict[str, Any], tools: list) -> None:
        with ui.element("div").classes("qa-item"):
            raw_html(f'<div class="qa-body"><div class="qa-who"><b>{esc(item.get("username", ""))}</b> · '
                     f'{esc(ago(time.time() - float(item.get("ts") or 0)))}</div>'
                     f'<div class="qa-text">{esc(item.get("title", ""))} · {esc(item.get("artist", ""))}</div></div>', "")
            with ui.element("div").classes("qa-tools"):
                for tip, name, color, handler in tools:
                    ui.button(icon=name, on_click=handler).props(f"flat dense round size=sm color={color}").tooltip(
                        tip).props(f'aria-label="{tip}"')

    def _now_card(self, snap: Dict[str, Any]) -> None:
        cur = snap["current"]
        _head, body = card("Playing", "music_note", "Request" if cur else "", badge_live=bool(cur))
        with body:
            if cur:
                raw_html(f'<div class="qa-now">{esc(cur.get("title", ""))} · {esc(cur.get("artist", ""))}</div>'
                         f'<div class="gp-row">requested by <b>{esc(cur.get("username", ""))}</b></div>', "")
            else:
                ui.label("No request is playing. Requests start when Spotify reaches them in its queue.").classes("gp-hint")
            with ui.element("div").classes("gp-btns"):
                outline_button("Skip song", self._skip, icon="skip_next")

    def _queue_card(self, snap: Dict[str, Any]) -> None:
        songs = get_song_requests()
        waiting = snap["queued"]
        head, body = card("Requests waiting", "queue_music", str(len(waiting)) if waiting else "")
        with head:
            if waiting:
                ui.button("Clear", on_click=self._confirm_clear).props("flat dense no-caps")
        with body:
            if not waiting:
                ui.label(f"Songs requested with !{songs.settings.command} line up here.").classes("gp-hint")
            for item in waiting:
                iid = item["id"]
                self._row(item, [("Remove from the list", "delete", "negative", lambda _e=None, i=iid: songs.remove(i))])
            if waiting:
                ui.label("Removing a song only takes it off this list: Spotify can't remove songs from its own queue, "
                         "so skip it when it comes up.").classes("gp-hint")

    async def _skip(self) -> None:
        ok, message = await run.io_bound(get_song_requests().skip)
        if not ok:
            notify(message, type="warning", source="chatbot", title="Couldn't skip the song")
        self._render_live()

    def _confirm_clear(self) -> None:
        from ..ui_dialog_layout import confirm_dialog

        confirm_dialog("Clear the song requests?", "The waiting requests leave Mycelian's list. Spotify's queue keeps them.",
                       on_confirm=lambda: get_song_requests().clear(), confirm="Clear", danger=True)

    def _settings_card(self, songs: Any) -> None:
        s = songs.settings
        _head, body = card("Setup", "tune", "On" if s.enabled else "Off", badge_live=s.enabled)
        with body:
            ready, reason = spotify_ready()
            if not ready:
                raw_html(f'<div class="gp-alert">{esc(reason)} Song requests also need Spotify Premium.</div>', "")
            toggle(f"Let viewers request songs with !{s.command}", "Off: the commands do nothing", s.enabled,
                   lambda v: self._save(enabled=v))
            toggle("Allow explicit songs", "Off: explicit tracks are refused", s.allow_explicit,
                   lambda v: self._save(allow_explicit=v))
            with ui.element("div").classes("qa-grid"):
                command = ui.input("Request command", value=s.command).props("outlined dense prefix=!").classes("gp-mono")
                command.on("blur", lambda: self._save(command=command.value))
                skip = ui.input("Skip command", value=s.skip_command).props("outlined dense prefix=!").classes("gp-mono")
                skip.on("blur", lambda: self._save(skip_command=skip.value))
                ui.select({p: p.capitalize() for p in PERMISSION_CHOICES}, value=s.permission, label="Who can request",
                          on_change=lambda e: self._save(permission=e.value)).props("outlined dense")
                for label, key, minimum, hint in (
                    ("Waiting per viewer", "per_user_limit", 0, "0 = no limit"),
                    ("Cooldown per viewer (s)", "cooldown_seconds", 0, "Seconds between requests"),
                    ("Longest song (s)", "max_duration_s", 0, "0 = any length"),
                    ("Votes to skip", "skip_votes", 0, "Viewer !skip votes needed; mods skip at once. 0 = mods only"),
                ):
                    ui.number(label, value=getattr(s, key), min=minimum, step=1, format="%d",
                              on_change=lambda e, k=key: self._save(**{k: int(e.value or 0)})).props(
                        "outlined dense debounce=500").tooltip(hint)
            ui.label("Blocked words, artists or song links (one per line)").classes("gp-lbl")
            block = ui.textarea(value=s.blocklist).props("outlined dense autogrow").classes("w-full")
            block.on("blur", lambda: self._save(blocklist=block.value or ""))
            ui.label("Chat reply when added").classes("gp-lbl")
            reply = ui.input(value=s.reply_added).props("outlined dense").classes("w-full")
            reply.tooltip("{username}, {title}, {artist}, {position}, {url}. Empty = no reply.")
            reply.on("blur", lambda: self._save(reply_added=reply.value or ""))

    def _save(self, **updates: Any) -> None:
        if not get_song_requests().save_settings(**updates):
            notify("", type="error", source="chatbot", title="Couldn't save the song request settings", hint="Try again.")
            return
        if {"enabled", "command", "skip_command"} & set(updates):
            self.refresh()

    def _overlay_card(self) -> None:
        _head, body = card("Overlay", "slideshow")
        with body:
            ui.label("Add a Song requests block to an overlay in Spore Studio to show the request playing and the "
                     "next ones. Source Controls and the Stream Deck can skip songs and control Spotify.").classes("gp-hint")
            with ui.element("div").classes("gp-btns"):
                ui.button("Open Spore Studio", icon="auto_awesome", on_click=lambda: open_in_spore_studio("")).props(
                    "outline no-caps dense color=primary")
