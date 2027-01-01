# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Command palette (Ctrl+K on Windows / Linux, Cmd+K on macOS).

One search box over everything in the app window: tabs and sub-tabs, quick actions
(pause or mute alerts, skip the current alert), chatbot commands and events,
connectors, overlay templates and help topics. Pick a result with the mouse or the
arrow keys and Enter.

The index is rebuilt each time the palette opens, so it always matches what exists.
Each source is read defensively: one that fails (say, the chatbot manager is not up
yet) is simply left out.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, FrozenSet, List, Optional

from nicegui import context, ui

from .ui_kit import esc

logger = logging.getLogger(__name__)

_MAX_RESULTS = 40


@dataclass
class PaletteItem:
    title: str
    group: str
    icon: str
    run: Callable[[], Any]
    keywords: str = ""
    hint: str = ""
    # Lower sorts first among equal matches (tabs and actions before long lists).
    rank: int = 5
    # Question words this item puts up with ("how do i make a …"); they never match on their own.
    filler: FrozenSet[str] = frozenset()
    _haystack: str = field(default="", repr=False)

    def haystack(self) -> str:
        if not self._haystack:
            self._haystack = f"{self.title} {self.group} {self.keywords} {self.hint}".lower()
        return self._haystack


# ----- index ---------------------------------------------------------------------


def _nav():
    from .help_system import contextual_help

    return contextual_help


def _tab_items() -> List[PaletteItem]:
    from .ui_tab_registry import CHATBOT_TABS, MAIN_TABS, SETTINGS_TABS

    items = [
        PaletteItem(spec.label, "Go to", spec.icon or "tab", lambda s=spec: _nav().navigate_to_main_tab(s.label),
                    keywords="tab open", rank=0)
        for spec in MAIN_TABS
    ]
    items += [
        PaletteItem(f"Settings › {spec.label}", "Go to", spec.tab_icon() or "settings",
                    lambda s=spec: _nav().navigate_to_settings_subtab(s.label), keywords="settings tab", rank=1)
        for spec in SETTINGS_TABS
    ]
    items += [
        PaletteItem(f"Chatbot › {spec.label}", "Go to", spec.icon or "smart_toy",
                    lambda s=spec: _nav().navigate_to_chatbot_subtab(s.label), keywords="chatbot tab", rank=1)
        for spec in CHATBOT_TABS
    ]
    try:
        from .uiwindows.alertsettings import ALERT_TAB_TO_TYPE

        items += [
            PaletteItem(f"Alerts › {label}", "Go to", "notifications_active",
                        lambda n=label: _nav().navigate_to_alerts_subtab(n), keywords="alert tab", rank=1)
            for label in ALERT_TAB_TO_TYPE
        ]
    except Exception:
        logger.debug("palette: alert tabs unavailable", exc_info=True)
    return items


def _action_items() -> List[PaletteItem]:
    def toggle_pause() -> None:
        from .mainuiwindow import toggle_alerts

        toggle_alerts()

    def toggle_mute() -> None:
        from .mainuiwindow import toggle_mute as mute

        mute()

    def skip() -> None:
        from .uiwindows.activity_feed import skip_alert

        skip_alert({"type": "current"})

    def notifications() -> None:
        from .notify_center import open_panel

        open_panel()

    def help_home() -> None:
        from .help_system.help_browser import show_help_browser

        show_help_browser()

    items = [
        PaletteItem("Pause or resume alerts", "Action", "pause_circle", toggle_pause, keywords="stop hold queue", rank=2),
        PaletteItem("Mute or unmute alert sound", "Action", "volume_off", toggle_mute, keywords="audio silence", rank=2),
        PaletteItem("Skip the current alert", "Action", "skip_next", skip, keywords="next stop", rank=2),
        PaletteItem("Open status and notifications", "Action", "notifications", notifications,
                    keywords="bell history services connections status", rank=2),
        PaletteItem("Open help", "Action", "help_outline", help_home, keywords="docs guide manual", rank=2),
    ]
    try:
        from .setup_wizard import open_setup_wizard

        items.append(PaletteItem("Run the setup wizard", "Action", "auto_fix_high", open_setup_wizard,
                                 keywords="first run getting started onboarding connect", rank=2))
    except Exception:
        pass

    def go_live() -> None:
        from .uiwindows.golive import open_golive

        open_golive()

    def soundboard() -> None:
        from .uiwindows.soundboard_ui import open_soundboard

        open_soundboard()

    def stream_bingo() -> None:
        from .uiwindows.bingo_ui import open_bingo

        open_bingo()

    def raid_finder() -> None:
        from .uiwindows.raid_finder_ui import open_raid_finder

        open_raid_finder()

    def clips() -> None:
        from .uiwindows.clips_ui import open_clips

        open_clips()

    def simulator() -> None:
        from .uiwindows.event_simulator_ui import open_simulator

        open_simulator()

    def packs(view: str = "gallery") -> None:
        from .uiwindows.packs_ui import open_packs

        open_packs(view)

    def last_report() -> None:
        from . import stream_sessions
        from .notification_engine import notify
        from .uiwindows.stream_report_ui import open_report

        streams = stream_sessions.history()
        if streams:
            open_report(streams[0]["id"])
        else:
            notify("It shows up after your next stream.", type="info", source="statistics", title="No stream report yet")

    items += [
        PaletteItem("Find a channel to raid", "Action", "groups_2", raid_finder,
                    keywords="raid finder followed live twitch end stream", rank=2),
        PaletteItem("Watch your clips", "Action", "movie", clips,
                    keywords="twitch clips video player favorites download save highlights", rank=2),
        PaletteItem("Simulate stream events", "Action", "science", simulator,
                    keywords="event simulator test alerts overlays fake raid gift bomb hype train script", rank=2),
        PaletteItem("Template packs", "Action", "widgets", packs,
                    keywords="overlay packs gallery browse community download themes templates install speedrun subathon neon forest starting "
                             "soon screens import", rank=2),
        PaletteItem("Share my overlays as a pack", "Action", "ios_share", lambda: packs("share"),
                    keywords="export gallery submit publish mycelian", rank=3),
        PaletteItem("Open the last stream report", "Action", "insights", last_report,
                    keywords="recap summary statistics clips markers regulars", rank=3),
        PaletteItem("Go-live checklist", "Action", "rocket_launch", go_live,
                    keywords="start stream ready check before mic title", rank=2),
        PaletteItem("Manage stream profiles and title presets", "Action", "switch_account",
                    lambda: _nav().navigate_to_settings_subtab("Stream Profiles"),
                    keywords="stream presets title category game tags twitch turn on off", rank=3),
        PaletteItem("Open the soundboard", "Action", "graphic_eq", soundboard,
                    keywords="sounds pads effects sfx play", rank=2),
        PaletteItem("Open stream bingo", "Action", "grid_on", stream_bingo,
                    keywords="bingo board squares card round game chat winner", rank=2),
    ]
    return items


def _user_action_items() -> List[PaletteItem]:
    """Stream presets and other actions made from things the user saved."""
    from . import quick_actions
    from .notification_engine import notify

    def runner(action: "quick_actions.QuickAction") -> Callable[[], None]:
        def done(ok: bool, message: str) -> None:
            notify("" if ok else message, type="success" if ok else "error", source="app",
                   title=message if ok else f"“{action.label}” didn't work")

        return lambda: quick_actions.run_in_background(action.id, on_done=done)

    return [PaletteItem(a.label, a.group, a.icon, runner(a), keywords="apply play run", rank=3)
            for a in quick_actions.user_actions()]


def _chatbot_items() -> List[PaletteItem]:
    from .chatbot_manager import get_manager

    manager = get_manager()

    def edit(item_id: str, kind: str, tab: str) -> Callable[[], None]:
        def run() -> None:
            _nav().navigate_to_chatbot_subtab(tab)
            from .uiwindows.chatbot import show_edit_chatbot_dialog

            show_edit_chatbot_dialog(item_id, kind)

        return run

    items = []
    for cid, cmd in dict(manager.commands).items():
        name = getattr(cmd, "command_name", "") or getattr(cmd, "name", "") or "command"
        items.append(PaletteItem(f"!{name}", "Command", "terminal", edit(cid, "command", "Commands"),
                                 keywords=f"chatbot {getattr(cmd, 'name', '')} {' '.join(getattr(cmd, 'aliases', None) or [])}",
                                 rank=4))
    for eid, event in dict(manager.events).items():
        items.append(PaletteItem(getattr(event, "name", "") or "Event", "Event", "celebration",
                                 edit(eid, "event", "Events"),
                                 keywords=f"chatbot {getattr(event, 'event_type', '')}", rank=4))
    return items


def _connector_items() -> List[PaletteItem]:
    from . import connector_manager

    def edit(cid: str) -> Callable[[], None]:
        def run() -> None:
            _nav().navigate_to_main_tab("Connectors")
            from .uiwindows.connectors import show_edit_connector_dialog

            show_edit_connector_dialog(cid)

        return run

    items: List[PaletteItem] = []
    for cid, conn in connector_manager.get_manager().get_all_connectors().items():
        name = getattr(conn, "name", "") or "Untitled connector"
        desc = getattr(conn, "description", "") or ""
        items.append(PaletteItem(name, "Connector", "hub", edit(cid), keywords=f"automation {desc}", rank=4))
        items.extend(connector_action_items(cid, conn))
    return items


def connector_action_items(cid: str, conn: Any) -> List[PaletteItem]:
    """Test / Turn on-off (and Run, for Stream Deck connectors) for one connector.

    Ranked after the plain "open in editor" result, so typing a name shows the editor
    first and the actions right under it.
    """
    from .connector_core import TriggerType

    name = getattr(conn, "name", "") or "Untitled connector"
    enabled = bool(getattr(conn, "enabled", False))
    trigger = getattr(conn, "trigger", None)
    kw = f"connector automation {name}"
    items = [
        PaletteItem(f"Test “{name}”", "Connector actions", "play_arrow", lambda: _test_connector(cid),
                    keywords=f"{kw} try sample run", hint="Runs once with sample data", rank=5),
        PaletteItem(f"Turn {'off' if enabled else 'on'} “{name}”", "Connector actions",
                    "toggle_off" if enabled else "toggle_on", lambda: _toggle_connector(cid, not enabled),
                    keywords=f"{kw} enable disable switch", rank=5),
    ]
    if enabled and getattr(trigger, "trigger_type", None) == TriggerType.STREAMDECK:
        items.insert(0, PaletteItem(f"Run “{name}”", "Connector actions", "bolt", lambda: _run_connector(cid),
                                    keywords=f"{kw} press fire go stream deck", hint="Same as pressing its Stream Deck key",
                                    rank=5))
    return items


def _test_connector(cid: str) -> None:
    from .uiwindows.connectors import test_connector

    test_connector(cid)


def _toggle_connector(cid: str, enabled: bool) -> None:
    from .uiwindows import connectors as tab

    if tab.connectors_container is not None:  # tab built: also updates the card
        tab.toggle_connector(cid, enabled)
        return
    from . import connector_manager
    from .notification_engine import notify

    manager = connector_manager.get_manager()
    conn = manager.get_connector(cid)
    if conn is None:
        notify("That connector no longer exists.", type="info", source="connectors")
        return
    if manager.set_connector_enabled(cid, enabled) and manager.last_save_ok:
        notify(f"“{conn.name}” turned {'on' if enabled else 'off'}", type="success", source="connectors")


def _run_connector(cid: str) -> None:
    import time

    from .notification_engine import notify
    from .streamdeck_plugin_utils import enqueue_streamdeck_connector_event

    ok = enqueue_streamdeck_connector_event({"event_type": "streamdeck", "connector_id": cid,
                                             "source": "command_palette", "timestamp": time.time()})
    if not ok:
        notify("Connectors aren't running yet. Try again in a moment.", type="info", source="connectors")


def _template_items() -> List[PaletteItem]:
    from .template_config_parser import get_shared_parser
    from .uiwindows.customsources import _listed_config_names

    return [
        PaletteItem(name, "Template", "tune", lambda n=name: _nav().navigate_to_source_settings_template(n),
                    keywords="overlay browser source settings", rank=4)
        for name in _listed_config_names(get_shared_parser())
    ]


def _guide_items() -> List[PaletteItem]:
    """Spore Studio's "How do I…?" guides: picking one starts it in the editor."""
    from .spore_studio.guide_index import FILLER, GUIDES

    def start(guide_id: str) -> Callable[[], None]:
        def run() -> None:
            from .uiwindows.spore_studio.editor_view import open_guide

            _nav().navigate_to_main_tab("Spore Studio")
            open_guide(guide_id)

        return run

    return [
        PaletteItem(g.question, "Guide", "explore", start(g.id), keywords=g.keywords,
                    hint="Spore Studio walks you through it", rank=5, filler=FILLER)
        for g in GUIDES
    ]


def _help_items() -> List[PaletteItem]:
    from .help_system.help_manager import get_help_manager

    def show(topic_id: str) -> Callable[[], None]:
        def run() -> None:
            from .help_system.help_browser import show_help_browser

            show_help_browser(topic_id=topic_id)

        return run

    return [
        PaletteItem(topic.title, "Help", "menu_book", show(tid),
                    keywords=" ".join(topic.keywords or []), hint=topic.summary or "", rank=6)
        for tid, topic in get_help_manager().topics.items()
    ]


_SOURCES: List[Callable[[], List[PaletteItem]]] = [
    _tab_items, _action_items, _user_action_items, _chatbot_items, _connector_items, _template_items,
    _guide_items, _help_items,
]


def build_index() -> List[PaletteItem]:
    items: List[PaletteItem] = []
    for source in _SOURCES:
        try:
            items.extend(source())
        except Exception:
            logger.debug("palette: %s skipped", source.__name__, exc_info=True)
    return items


# ----- matching ------------------------------------------------------------------


def score(item: PaletteItem, query: str) -> Optional[float]:
    """Lower is better; None when ``item`` does not match. Every word must appear."""
    words = [w for w in (word.rstrip("?,.") for word in query.lower().split()) if w]
    if not words:
        # Nothing typed: just the main tabs and quick actions, not every sub-tab,
        # command and help page.
        return float(item.rank) if item.rank in (0, 2) else None
    hay = item.haystack()
    title = item.title.lower()
    total = float(item.rank)
    if item.filler:
        words = [w for w in words if w not in item.filler]
        if not words:
            return None
    for word in words:
        if word not in hay:
            return None
        if title.startswith(word) or title.lstrip("!").startswith(word):
            total -= 3
        elif f" {word}" in f" {title}":
            total -= 2
        elif word in title:
            total -= 1
    return total


def search(items: List[PaletteItem], query: str, limit: int = _MAX_RESULTS) -> List[PaletteItem]:
    scored = [(s, i, item) for i, item in enumerate(items) if (s := score(item, query)) is not None]
    scored.sort(key=lambda t: (t[0], t[1]))
    return [item for _s, _i, item in scored[:limit]]


# ----- dialog --------------------------------------------------------------------


def _icon_html(icon: str) -> str:
    """A Material icon, or a brand mark when ``icon`` is an ``img:`` data URI."""
    if icon.startswith("img:"):
        return f'<img class="mcp-ic mcp-ic-img" src="{esc(icon[4:])}" alt="" aria-hidden="true">'
    return f'<span class="material-icons mcp-ic" aria-hidden="true">{esc(icon)}</span>'


class CommandPalette:
    def __init__(self) -> None:
        self.items: List[PaletteItem] = []
        self.results: List[PaletteItem] = []
        self.selected = 0
        self.dialog: Any = None
        self.input: Any = None
        self.list: Any = None
        self.client: Any = None

    def open(self) -> None:
        self.client = context.client
        self.items = build_index()
        self.selected = 0
        with self.client.layout:
            self.dialog = ui.dialog().props("position=top")
            with self.dialog, ui.card().classes("mcp w-[640px] max-w-[94vw] p-0 gap-0 items-stretch"):
                with ui.element("div").classes("mcp-head"):
                    ui.icon("search").classes("mcp-glass")
                    self.input = ui.input(placeholder="Search tabs, actions, commands, connectors, templates, help…").props(
                        "borderless dense autofocus debounce=80").classes("mcp-input grow")
                    self.input.on_value_change(lambda e: self._render(str(e.value or "")))
                    self.input.on("keydown.down.prevent", lambda: self._move(1))
                    self.input.on("keydown.up.prevent", lambda: self._move(-1))
                    self.input.on("keydown.enter", lambda: self._run(self.selected))
                    ui.label("Esc").classes("mcp-kbd")
                self.list = ui.element("div").classes("mcp-list")
                ui.html('<div class="mcp-foot"><span>↑↓ to choose</span><span>Enter to open</span>'
                        '<span>Esc to close</span></div>', sanitize=False)
            self.dialog.on_value_change(lambda e: None if e.value else self._dispose())
        self._render("")
        self.dialog.open()

    def _dispose(self) -> None:
        dialog, self.dialog = self.dialog, None
        if dialog is not None:
            try:
                dialog.delete()
            except Exception:
                pass

    def _render(self, query: str) -> None:
        self.results = search(self.items, query)
        self.selected = 0
        self._paint()

    def _paint(self) -> None:
        if self.list is None or getattr(self.list, "is_deleted", False):
            return
        self.list.clear()
        with self.list:
            if not self.results:
                ui.html('<div class="mcp-empty">Nothing matches.</div>', sanitize=False)
                return
            last_group = None
            for i, item in enumerate(self.results):
                if item.group != last_group:
                    ui.html(f'<div class="mcp-group">{esc(item.group)}</div>', sanitize=False)
                    last_group = item.group
                row = ui.element("div").classes("mcp-row" + (" is-sel" if i == self.selected else ""))
                row.on("click", lambda _e, idx=i: self._run(idx))
                with row:
                    hint = f'<span class="mcp-hint">{esc(item.hint)}</span>' if item.hint else ""
                    ui.html(_icon_html(item.icon) + f'<span class="mcp-title">{esc(item.title)}</span>{hint}',
                            sanitize=False).classes("contents")
        try:
            self.client.run_javascript("document.querySelector('.mcp-row.is-sel')?.scrollIntoView({block:'nearest'})")
        except Exception:
            pass

    def _move(self, step: int) -> None:
        if not self.results:
            return
        self.selected = (self.selected + step) % len(self.results)
        self._paint()

    def _run(self, index: int) -> None:
        if not (0 <= index < len(self.results)):
            return
        item = self.results[index]
        client = self.client
        if self.dialog is not None:
            self.dialog.close()
        try:
            # Outside the palette's slot: editors and dialogs it opens must outlive it.
            with client.layout:
                item.run()
        except Exception as exc:
            logger.error("Palette action %r failed: %s", item.title, exc, exc_info=True)
            from .notification_engine import notify

            notify("", type="error", source="app", title=f"Couldn't open “{item.title}”",
                   details=f"{type(exc).__name__}: {exc}")


_palette_by_client: Dict[str, CommandPalette] = {}


def open_palette(_event: Any = None) -> None:
    """Open the palette on the current page (ignored while one is already open)."""
    client = context.client
    palette = _palette_by_client.get(client.id)
    if palette is not None and palette.dialog is not None and not getattr(palette.dialog, "is_deleted", False):
        return
    palette = CommandPalette()
    _palette_by_client[client.id] = palette
    palette.open()


PALETTE_CSS = """
.mcp { overflow: hidden; border: 1px solid var(--color-border-default); }
/* NiceGUI cards don't stretch children; every row spans the card. */
.mcp.q-card { align-items: stretch !important; }
.mcp > * { width: 100%; align-self: stretch; }
.mcp-head { display: flex; align-items: center; gap: 10px; padding: 10px 14px; border-bottom: 1px solid var(--color-border-subtle); }
.mcp-glass { font-size: 20px; color: var(--color-text-muted); }
.mcp-input { flex: 1 1 auto; min-width: 0; font-size: 1rem; }
/* One clean search line: no field outline or focus ring inside the head. */
.mcp-input .q-field__control, .mcp-input .q-field__native { background: transparent !important; border: none !important; box-shadow: none !important; }
.mcp-input.q-field--focused .q-field__control { border: none !important; box-shadow: none !important; }
.mcp-input .q-field__control::before, .mcp-input .q-field__control::after { border: none !important; box-shadow: none !important; }
.mcp-input input, .mcp-input input:focus, .mcp-input input:focus-visible { outline: none !important; box-shadow: none !important; }
.mcp-ic-img { width: 18px; height: 18px; object-fit: contain; }
.mcp-kbd { font-size: .72rem; padding: 2px 6px; border-radius: 4px; border: 1px solid var(--color-border-default); color: var(--color-text-muted); }
.mcp-list { max-height: min(60vh, 520px); overflow-y: auto; padding: 6px; }
.mcp-group { padding: 8px 10px 4px; font-size: .72rem; font-weight: 700; letter-spacing: .06em; text-transform: uppercase; color: var(--color-text-muted); }
.mcp-row { display: flex; align-items: center; gap: 10px; padding: 7px 10px; border-radius: 8px; cursor: pointer; min-width: 0; }
.mcp-row:hover { background: var(--color-hover-overlay); }
.mcp-row.is-sel { background: color-mix(in srgb, var(--color-primary) 16%, transparent); }
.mcp-ic { font-size: 18px; color: var(--color-text-secondary); flex: 0 0 auto; }
.mcp-row.is-sel .mcp-ic { color: var(--color-primary); }
.mcp-title { flex: 0 1 auto; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.mcp-hint { flex: 1 1 auto; min-width: 0; font-size: .8rem; color: var(--color-text-muted); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.mcp-empty { padding: 18px; text-align: center; color: var(--color-text-muted); }
.mcp-foot { display: flex; gap: 16px; padding: 8px 14px; border-top: 1px solid var(--color-border-subtle); font-size: .75rem; color: var(--color-text-muted); }
"""
