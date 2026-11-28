# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Q&A tab of the Chatbot window: the question on screen, questions waiting for a mod,
the queue, and the ``!ask`` settings (see :mod:`modules.qa_queue`).

The lists refresh on a light timer (skipped while the tab is hidden) whenever the queue
changes, so questions from chat appear without touching anything.
"""

from __future__ import annotations

import logging
import time
from typing import Any, Dict, List, Optional

from nicegui import ui

from ..chatbot_core import PERMISSION_CHOICES
from ..notification_engine import notify
from ..qa_queue import get_qa_queue
from ..ui_buttons import outline_button, primary_button
from ..ui_timer import layout_schedule
from .chatbot_gp_styles import ago, card, esc, inject_styles, open_in_spore_studio, toggle
from .editor_variables import raw_html
from .tab_visibility import chatbot_subtab_hidden, on_chatbot_subtab_shown

logger = logging.getLogger(__name__)

TAB = "Q&A"

QA_CSS = """
.qa-item { display: flex; align-items: flex-start; gap: 10px; padding: 8px 10px; border-radius: 10px;
  border: 1px solid var(--color-border); background: var(--color-bg-surface); }
.qa-item + .qa-item { margin-top: 6px; }
.qa-item .qa-body { flex: 1; min-width: 0; }
.qa-item .qa-who { font-size: .72rem; color: var(--color-text-muted); }
.qa-item .qa-who b { color: var(--color-text-primary); font-weight: 650; }
.qa-item .qa-text { font-size: .86rem; color: var(--color-text-primary); overflow-wrap: anywhere; }
.qa-item .qa-tools { display: flex; gap: 2px; flex: none; }
.qa-now { font-size: 1.05rem; font-weight: 650; color: var(--color-text-primary); overflow-wrap: anywhere; }
.qa-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 8px; }
"""


def _inject_qa_styles() -> None:
    from ..help_system.help_render import inject_page_stylesheet, promote_color_importance, scope_selectors

    inject_page_stylesheet("mycelian-chatbot-qa", promote_color_importance(scope_selectors(QA_CSS, ".cnx")))


class QaPanel:
    def __init__(self) -> None:
        self.root: Optional[ui.element] = None
        self.live: Optional[ui.element] = None
        self._timer = None
        self._version = -1

    def build(self, container: ui.element) -> None:
        inject_styles()
        _inject_qa_styles()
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
        qa = get_qa_queue()
        qa.load()
        self.root.clear()
        with self.root:
            with ui.element("div").classes("gp-cols"):
                with ui.element("div").classes("gp-col"):
                    self.live = ui.element("div").classes("gp-col")
                with ui.element("div").classes("gp-col"):
                    self._settings_card(qa)
                    self._overlay_card()
        self._version = -1
        self._render_live()

    def _tick(self) -> None:
        if self.root is None or self.root.is_deleted:
            self._stop_timer()
            return
        if chatbot_subtab_hidden(TAB):
            return
        self._render_live()

    # -- live lists ---------------------------------------------------------------

    def _render_live(self) -> None:
        qa = get_qa_queue()
        if self.live is None or self.live.is_deleted:
            return
        version = qa.version
        if version == self._version:
            return
        self._version = version
        snap = qa.snapshot()
        self.live.clear()
        with self.live:
            self._now_card(snap)
            if qa.settings.require_approval or snap["pending"]:
                self._pending_card(snap["pending"])
            self._queue_card(snap["queued"], snap["current"])

    def _now_card(self, snap: Dict[str, Any]) -> None:
        cur = snap["current"]
        queued = [q for q in snap["queued"] if not cur or q["id"] != cur["id"]]
        _head, body = card("On screen", "live_tv", "Showing" if cur else "", badge_live=bool(cur))
        with body:
            if cur:
                raw_html(f'<div class="gp-row"><b>{esc(cur.get("username", ""))}</b> asked {esc(ago(time.time() - float(cur.get("ts") or 0)))}</div>'
                         f'<div class="qa-now">{esc(cur.get("text", ""))}</div>', "")
            else:
                ui.label("No question is showing.").classes("gp-hint")
            with ui.element("div").classes("gp-btns"):
                primary_button("Next question" if queued else "Nothing waiting", self._next, icon="skip_next").set_enabled(bool(queued))
                outline_button("Hide", self._hide, icon="visibility_off").set_enabled(bool(cur))

    def _item(self, item: Dict[str, Any], tools: List[tuple]) -> None:
        with ui.element("div").classes("qa-item"):
            raw_html(f'<div class="qa-body"><div class="qa-who"><b>{esc(item.get("username", ""))}</b> · '
                     f'{esc(ago(time.time() - float(item.get("ts") or 0)))}</div>'
                     f'<div class="qa-text">{esc(item.get("text", ""))}</div></div>', "")
            with ui.element("div").classes("qa-tools"):
                for tip, name, color, handler in tools:
                    ui.button(icon=name, on_click=handler).props(f"flat dense round size=sm color={color}").tooltip(tip).props(
                        f'aria-label="{tip}"')

    def _pending_card(self, pending: List[Dict[str, Any]]) -> None:
        qa = get_qa_queue()
        head, body = card("Waiting for a mod", "pending_actions", str(len(pending)) if pending else "")
        with head:
            if len(pending) > 1:
                ui.button("Approve all", on_click=lambda: [qa.approve(p["id"]) for p in pending]).props(
                    "flat dense no-caps color=positive")
        with body:
            if not pending:
                ui.label("New questions wait here until you approve them.").classes("gp-hint")
            for item in pending:
                iid = item["id"]
                self._item(item, [
                    ("Approve", "check", "positive", lambda _e=None, i=iid: qa.approve(i)),
                    ("Show now", "live_tv", "primary", lambda _e=None, i=iid: qa.show(i)),
                    ("Reject", "close", "negative", lambda _e=None, i=iid: qa.reject(i)),
                ])

    def _queue_card(self, queued: List[Dict[str, Any]], current: Optional[Dict[str, Any]]) -> None:
        qa = get_qa_queue()
        waiting = [q for q in queued if not current or q["id"] != current["id"]]
        head, body = card("Queue", "format_list_numbered", str(len(waiting)) if waiting else "")
        with head:
            if waiting:
                ui.button("Clear", on_click=self._confirm_clear).props("flat dense no-caps")
        with body:
            if not waiting:
                ui.label("Approved questions line up here. Next question shows the oldest.").classes("gp-hint")
            for item in waiting:
                iid = item["id"]
                self._item(item, [
                    ("Show now", "live_tv", "primary", lambda _e=None, i=iid: qa.show(i)),
                    ("Remove", "delete", "negative", lambda _e=None, i=iid: qa.remove(i)),
                ])

    def _next(self) -> None:
        get_qa_queue().next()
        self._render_live()

    def _hide(self) -> None:
        get_qa_queue().hide()
        self._render_live()

    def _confirm_clear(self) -> None:
        from ..ui_dialog_layout import confirm_dialog

        confirm_dialog("Clear the Q&A queue?", "Every waiting question (approved and pending) is removed.",
                       on_confirm=lambda: get_qa_queue().clear(), confirm="Clear", danger=True)

    # -- settings -------------------------------------------------------------------

    def _settings_card(self, qa: Any) -> None:
        s = qa.settings
        _head, body = card("Setup", "tune", "On" if s.enabled else "Off", badge_live=s.enabled)
        with body:
            toggle(f"Let viewers ask with !{s.command}", "Off: the command does nothing", s.enabled,
                   lambda v: self._save(enabled=v))
            toggle("Approve questions first", "Off: questions go straight into the queue", s.require_approval,
                   lambda v: self._save(require_approval=v))
            with ui.element("div").classes("qa-grid"):
                command = ui.input("Command", value=s.command).props("outlined dense prefix=!").classes("gp-mono")
                command.on("blur", lambda: self._save(command=command.value))
                ui.select({p: p.capitalize() for p in PERMISSION_CHOICES}, value=s.permission, label="Who can ask",
                          on_change=lambda e: self._save(permission=e.value)).props("outlined dense")
                for label, key, minimum, hint in (
                    ("Longest question", "max_length", 20, "Characters; longer questions are cut"),
                    ("Waiting per viewer", "per_user_limit", 0, "0 = no limit"),
                    ("Cooldown per viewer (s)", "cooldown_seconds", 0, "Seconds between questions"),
                ):
                    ui.number(label, value=getattr(s, key), min=minimum, step=1, format="%d",
                              on_change=lambda e, k=key: self._save(**{k: int(e.value or 0)})).props(
                        "outlined dense debounce=500").tooltip(hint)
            ui.label("Chat reply").classes("gp-lbl")
            reply = ui.input(value=s.reply_held if s.require_approval else s.reply_queued).props("outlined dense").classes("w-full")
            reply.tooltip("{username}, {position} (place in the queue), {question}. Empty = no reply.")
            reply.on("blur", lambda: self._save(**{("reply_held" if get_qa_queue().settings.require_approval else "reply_queued"): reply.value or ""}))

    def _save(self, **updates: Any) -> None:
        if not get_qa_queue().save_settings(**updates):
            notify("", type="error", source="chatbot", title="Couldn't save the Q&A settings", hint="Try again.")
            return
        if {"enabled", "require_approval", "command"} & set(updates):
            self.refresh()

    def _overlay_card(self) -> None:
        _head, body = card("Overlay", "slideshow")
        with body:
            ui.label("Add a Q&A card block to an overlay in Spore Studio to show the question on stream. "
                     "Source Controls and the Stream Deck can show the next question, hide it and approve the oldest.").classes("gp-hint")
            with ui.element("div").classes("gp-btns"):
                ui.button("Open Spore Studio", icon="auto_awesome", on_click=lambda: open_in_spore_studio("")).props(
                    "outline no-caps dense color=primary")
