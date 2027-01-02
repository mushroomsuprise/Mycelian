# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Moderation tab of the Chatbot window: chat filters (links, caps, spam, banned words), who is
exempt, and the latest messages the filters caught (see :mod:`modules.chat_moderation`).

Settings save as you change them.
"""

from __future__ import annotations

import logging
import time
from typing import Any, Callable, Optional

from nicegui import ui

from ..chat_moderation import ACTIONS, FILTER_LABELS, get_moderation
from ..notification_engine import notify
from .chatbot_gp_styles import card, esc, inject_styles, toggle
from .editor_variables import raw_html
from .tab_visibility import chatbot_subtab_hidden, on_chatbot_subtab_shown
from .unread_guard import UnreadGuard

logger = logging.getLogger(__name__)

TAB = "Moderation"
RECENT_LABELS = {"hide": "Kept off the overlay"}  # Kick, and YouTube while actions there are off
PLATFORM_NAMES = {"kick": "Kick", "youtube": "YouTube"}
ACTION_LABELS = {"delete": "Delete the message", "timeout": "Time out", "ban": "Ban", "warn": "Only warn in chat"}
FILTER_ICONS = {"links": "link", "caps": "text_fields", "spam": "content_copy", "words": "do_not_disturb_on"}


class ModerationPanel(UnreadGuard):
    def __init__(self) -> None:
        self.root: Optional[ui.element] = None
        self.recent_box: Optional[ui.element] = None
        self._recent_sig: Any = None

    def build(self, container: ui.element) -> None:
        inject_styles()
        container.clear()
        with container:
            with ui.scroll_area().classes("w-full grow"), ui.element("div").classes("cnx w-full"):
                self.root = ui.element("div").classes("gp-wrap w-full")
        self.refresh()
        on_chatbot_subtab_shown(TAB, self._render_recent)

    def refresh(self) -> None:
        if self.root is None or self.root.is_deleted:
            return
        mod = get_moderation()
        mod.load()
        self._note_shown(mod.stored_unread)
        s = mod.settings
        self.root.clear()
        with self.root:
            with ui.element("div").classes("gp-cols"):
                with ui.element("div").classes("gp-col"):
                    self._general_card(s)
                    self._links_card(s)
                    self._caps_card(s)
                with ui.element("div").classes("gp-col"):
                    self._spam_card(s)
                    self._words_card(s)
                    self.recent_box = ui.element("div").classes("w-full")
        self._recent_sig = None
        self._render_recent()

    # -- saving --------------------------------------------------------------------

    def _save(self, apply: Callable[[Any], None], rebuild: bool = False) -> None:
        mod = get_moderation()
        if self._save_blocked(mod.stored_unread, self.refresh):
            return
        settings = mod.settings
        apply(settings)
        if not mod.save(settings):
            notify("", type="error", source="chatbot", title="Couldn't save the moderation settings", hint="Try again.")
        elif rebuild:
            self.refresh()

    def _number(self, label: str, value: Any, apply: Callable[[Any, int], None], *, minimum: int = 0, hint: str = "") -> None:
        box = ui.number(label, value=value, min=minimum, step=1, format="%d").props("outlined dense debounce=500")
        box.on_value_change(lambda e: self._save(lambda s: apply(s, int(e.value or 0))))
        if hint:
            box.tooltip(hint)

    def _text(self, label: str, value: str, apply: Callable[[Any, str], None], *, hint: str = "",
              classes: str = "w-full") -> None:
        box = ui.input(label, value=value).props("outlined dense").classes(classes)
        box.on("blur", lambda: self._save(lambda s: apply(s, str(box.value or ""))))
        if hint:
            box.tooltip(hint)

    def _action_row(self, name: str, f: Any) -> None:
        """Action, timeout length and warning text shared by every filter."""
        with ui.element("div").classes("mg-grid").style("display:grid;grid-template-columns:1fr 1fr;gap:8px"):
            ui.select({a: ACTION_LABELS[a] for a in ACTIONS}, value=f.action, label="Then",
                      on_change=lambda e: self._save(lambda s: setattr(getattr(s, name), "action", e.value),
                                                     rebuild=True)).props("outlined dense")
            if f.action == "timeout":
                self._number("Timeout (s)", f.timeout_seconds,
                             lambda s, v: setattr(getattr(s, name), "timeout_seconds", max(1, v)), minimum=1)
        self._text("Warning in chat", f.message, lambda s, v: setattr(getattr(s, name), "message", v),
                   hint="{user} is their name. Leave empty to act without a message.")

    def _filter_card(self, name: str, s: Any, hint: str) -> Any:
        f = getattr(s, name)
        head, body = card(FILTER_LABELS[name], FILTER_ICONS[name], "On" if f.enabled else "Off", badge_live=f.enabled)
        with body:
            toggle(f"Filter {FILTER_LABELS[name].lower()}", hint, f.enabled,
                   lambda v: self._save(lambda st: setattr(getattr(st, name), "enabled", v), rebuild=True))
        return f, body

    # -- cards -----------------------------------------------------------------------

    def _general_card(self, s: Any) -> None:
        _head, body = card("Chat filters", "shield", "On" if s.enabled else "Off", badge_live=s.enabled)
        with body:
            toggle("Use chat filters", "Check Twitch, Kick and YouTube chat with the filters below", s.enabled,
                   lambda v: self._save(lambda st: setattr(st, "enabled", v), rebuild=True))
            toggle("Warn first", "Someone's first catch in 10 minutes only deletes the message, "
                   "instead of a timeout or ban", s.warn_first,
                   lambda v: self._save(lambda st: setattr(st, "warn_first", v)))
            toggle("Don't filter VIPs", "", s.exempt_vips, lambda v: self._save(lambda st: setattr(st, "exempt_vips", v)))
            toggle("Don't filter subscribers", "", s.exempt_subs,
                   lambda v: self._save(lambda st: setattr(st, "exempt_subs", v)))
            toggle("Also act on YouTube", "Delete, time out, ban and warn in YouTube chat too. Off: caught "
                   "YouTube messages only stay off your overlays", s.youtube_actions,
                   lambda v: self._save(lambda st: setattr(st, "youtube_actions", v)))
            ui.label("You, your mods and the chatbot are never filtered. Caught messages stay off the chat overlay "
                     "and never run commands. Kick messages are only kept off the overlay, not deleted.").classes("gp-hint")

    def _links_card(self, s: Any) -> None:
        f, body = self._filter_card("links", s, "Web addresses, except the sites below")
        with body:
            if f.enabled:
                self._text("Allowed sites", f.allowed, lambda st, v: setattr(st.links, "allowed", v),
                           hint="Separated by commas. Covers their subdomains too (twitch.tv allows clips.twitch.tv).")
                with ui.element("div").style("display:grid;grid-template-columns:1fr 1fr;gap:8px"):
                    cmd = ui.input("Permit command", value=f.permit_command).props("outlined dense prefix=!").classes("gp-mono")
                    cmd.on("blur", lambda: self._save(lambda st: setattr(st.links, "permit_command", cmd.value or "permit")))
                    self._number("Permit lasts (s)", f.permit_seconds,
                                 lambda st, v: setattr(st.links, "permit_seconds", max(5, v)), minimum=5)
                ui.label("Mods type !permit name to let that person post one link.").classes("gp-hint")
                self._action_row("links", f)

    def _caps_card(self, s: Any) -> None:
        f, body = self._filter_card("caps", s, "Messages that are mostly capital letters")
        with body:
            if f.enabled:
                with ui.element("div").style("display:grid;grid-template-columns:1fr 1fr;gap:8px"):
                    self._number("Only messages with at least (letters)", f.min_letters,
                                 lambda st, v: setattr(st.caps, "min_letters", max(1, v)), minimum=1)
                    self._number("Caps allowed (%)", f.max_percent,
                                 lambda st, v: setattr(st.caps, "max_percent", min(100, max(1, v))), minimum=1)
                self._action_row("caps", f)

    def _spam_card(self, s: Any) -> None:
        f, body = self._filter_card("spam", s, "Repeated messages, emote walls, symbols and very long messages")
        with body:
            if f.enabled:
                with ui.element("div").style("display:grid;grid-template-columns:1fr 1fr;gap:8px"):
                    self._number("Same message, times", f.repeat_count,
                                 lambda st, v: setattr(st.spam, "repeat_count", v), hint="0 = don't check repeats")
                    self._number("…within (s)", f.repeat_window_s, lambda st, v: setattr(st.spam, "repeat_window_s", v))
                    self._number("Most emotes", f.max_emotes, lambda st, v: setattr(st.spam, "max_emotes", v),
                                 hint="0 = no limit")
                    self._number("Symbols allowed (%)", f.max_symbols_percent,
                                 lambda st, v: setattr(st.spam, "max_symbols_percent", v),
                                 hint="For messages of 10+ characters. 0 = no limit")
                    self._number("Longest message", f.max_length, lambda st, v: setattr(st.spam, "max_length", v),
                                 hint="Characters. 0 = no limit")
                self._action_row("spam", f)

    def _words_card(self, s: Any) -> None:
        f, body = self._filter_card("words", s, "Words and phrases you don't want in chat")
        with body:
            if f.enabled:
                area = ui.textarea("Banned words", value=f.words).props(
                    "outlined autogrow input-style='min-height:6rem;font-family:monospace'").classes("w-full")
                area.on("blur", lambda: self._save(lambda st: setattr(st.words, "words", str(area.value or ""))))
                ui.label("One per line. * matches any letters: bad* also catches badly. Case doesn't matter.").classes("gp-hint")
                self._action_row("words", f)

    # -- recent ---------------------------------------------------------------------

    def _render_recent(self) -> None:
        box = self.recent_box
        if box is None or box.is_deleted or chatbot_subtab_hidden(TAB):
            return
        rows = list(get_moderation().recent)[:15]
        sig = tuple((r["at"], r["user"]) for r in rows)
        if sig == self._recent_sig:
            return
        self._recent_sig = sig
        box.clear()
        with box:
            head, body = card("Recently caught", "history", str(len(rows)) if rows else "")
            with head:
                ui.button(icon="refresh", on_click=self._force_recent).props("flat dense round").tooltip("Refresh")
            with body:
                if not rows:
                    ui.label("Nothing caught since Mycelian started.").classes("gp-hint")
                    return
                html = []
                for r in rows:
                    when = time.strftime("%H:%M", time.localtime(r["at"]))
                    what = (ACTION_LABELS | RECENT_LABELS).get(r["action"], r["action"]).lower()
                    where = PLATFORM_NAMES.get(r.get("platform"), "")
                    html.append(
                        f'<div style="display:flex;gap:8px;font-size:.8rem;padding:2px 0"><span class="gp-hint">{when}</span>'
                        f'<b>{esc(r["user"])}</b><span class="gp-hint">{esc(where + " · " if where else "")}{esc(FILTER_LABELS.get(r["filter"], r["filter"]))} '
                        f'· {esc(r["reason"])} · {esc(what)}</span></div>'
                        f'<div class="gp-hint" style="font-size:.75rem;margin:0 0 4px 44px;overflow:hidden;'
                        f'text-overflow:ellipsis;white-space:nowrap">{esc(r["message"])}</div>')
                raw_html("".join(html), "")

    def _force_recent(self) -> None:
        self._recent_sig = None
        self._render_recent()
