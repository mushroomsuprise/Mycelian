# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Settings → Now Playing: where the song on your overlays comes from."""

from __future__ import annotations

import sys
from typing import Any, Dict, Optional

from nicegui import run, ui

from ... import system_media as media
from ...notification_engine import notify
from ...ui_kit import esc
from ...ui_timer import layout_schedule
from ...ui_tooltip import clickable
from ..unread_guard import tell_not_saved
from .integration_ui import IntegrationPage, banner, banner_html, hint, icon_html, media_html, section, switch_row

_KEY_JS = "(e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); emit(); } }"


def choices(platform: str = sys.platform) -> Dict[str, tuple]:
    """source -> (icon, name, what it does) on this system."""
    mac = platform == "darwin"
    players = "The Music or Spotify app on this Mac" if mac else "Any player or browser on this computer"
    return {
        media.SPOTIFY: ("cloud", "Spotify account", "The account you connect in Settings > Spotify, on any device"),
        media.COMPUTER: ("computer", "This computer", players + ". Needs no account"),
        media.AUTO: ("autorenew", "Automatic", "Your Spotify account while it plays, otherwise this computer"),
    }


def system_note(platform: str = sys.platform) -> str:
    if platform == "darwin":
        return ("macOS only lets Mycelian see the <b>Music</b> and <b>Spotify</b> apps. Browsers and other players don't work here. "
                "The first time, macOS asks whether Mycelian may control the app: click <b>Allow</b>.")
    if platform == "win32":
        return ("Works with every player that shows up in the Windows media controls (press the volume key to see them): Apple Music, TIDAL, "
                "YouTube Music, VLC, browsers and more.")
    return "Works with every player that supports MPRIS: most Linux music players, VLC, Firefox, Chrome and more."


class NowPlayingTab:
    name = "Now Playing"

    def __init__(self) -> None:
        self.page: Optional[IntegrationPage] = None
        self.cards: Dict[str, Any] = {}
        self.browsers: Any = None
        self.song: Any = None
        self.problem: Any = None
        self._timer: Any = None
        self._shown: Any = None

    def on_enter(self) -> None:
        if self._timer is not None:
            self._timer.active = True
        layout_schedule(0.05, self.refresh, once=True)

    def on_exit(self) -> None:
        if self._timer is not None:
            self._timer.active = False

    def save(self) -> None:
        """Every choice is saved when it is made."""

    def discard(self) -> None:
        pass

    def has_unsaved_changes(self) -> bool:
        return False

    def build(self, parent_container: Any) -> None:
        settings = media.get_system_media().settings()
        self.page = IntegrationPage(parent_container, "", self.name, "Where the song on your overlays comes from", icon="music_note",
                                    help_topic="now_playing", help_tooltip="Now playing help")
        with self.page.column(), section("input", "Source"):
            with ui.element("div").classes("itg-choices").props('role=radiogroup aria-label="Source"'):
                for key, (icon, name, sub) in choices().items():
                    card = clickable(ui.element("div").classes("itg-choice").props("role=radio tabindex=0"))
                    with card:
                        ui.html(f'<div class="itg-choice-top">{icon_html(icon)}<span class="itg-choice-name">{esc(name)}</span>'
                                f'<span class="itg-choice-check"></span></div><div class="itg-choice-sub">{esc(sub)}</div>',
                                sanitize=False).style("display: contents")
                    card.on("click", lambda _e, k=key: self.choose(k))
                    card.on("keydown", lambda _e, k=key: self.choose(k), js_handler=_KEY_JS)
                    self.cards[key] = card
            self.browsers = ui.element("div").classes("w-full mt-2")
            with self.browsers:
                if sys.platform != "darwin":
                    switch_row("Leave out web browsers", "So a video you watch never shows up as a song. This also hides music that plays in a "
                               "browser tab.", settings["skip_browsers"], self.set_skip)
                hint(system_note())
        with self.page.column(), section("music_note", "On your overlays now"):
            self.problem = banner().style("margin: 0 0 8px")
            self.song = ui.html("", sanitize=False)
            hint("Every overlay that shows Spotify follows this: the Spotify overlay and Spore Studio's Now playing block. "
                 "Song requests and Spotify controls keep using your Spotify account.")
        self._timer = layout_schedule(1.0, self.refresh, active=True)
        self.refresh()

    async def _save(self, **changes: Any) -> None:
        service = media.get_system_media()
        if service.stored_unread:
            tell_not_saved()
        elif not await run.io_bound(lambda: service.save_settings(**changes)):
            notify("Try again.", type="error", source="app", title="Couldn't save the now playing settings")
        self.refresh()

    async def choose(self, source: str) -> None:
        if source != media.get_system_media().source:
            await self._save(source=source)

    async def set_skip(self, on: bool) -> None:
        await self._save(skip_browsers=on)

    def refresh(self) -> None:
        if self.song is None or self.song.is_deleted:
            return
        service = media.get_system_media()
        source, data = service.source, service.payload()
        playing = data["track_name"] if data["track_name"] != media.NOTHING else ""
        shown = (source, playing, data["artist_name"], data["is_playing"], service.problem)
        if shown == self._shown:
            return
        self._shown = shown
        for key, card in self.cards.items():
            card.classes(add="is-on" if key == source else "", remove="" if key == source else "is-on")
            card.props(f"aria-checked={'true' if key == source else 'false'}")
        self.browsers.set_visibility(source != media.SPOTIFY)
        self.problem.set_visibility(bool(service.problem) and source != media.SPOTIFY)
        self.problem.set_content(banner_html("Can't read your players.", service.problem))
        if playing:
            artist = data["artist_name"] or "Unknown artist"
            self.song.set_content(media_html("music_note", playing, artist if data["is_playing"] else f"{artist} · paused"))
        else:
            self.song.set_content(media_html("music_off", media.NOTHING, muted=True))
