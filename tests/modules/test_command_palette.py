# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Tests for modules/command_palette.py: the index, matching and the dialog."""

from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(ROOT / "tests") not in sys.path:
    sys.path.insert(0, str(ROOT / "tests"))

from nicegui import ui  # noqa: E402
from nicegui.testing.user_interaction import UserInteraction  # noqa: E402

from modules import command_palette as cp  # noqa: E402
from ui_sim import run_ui  # noqa: E402


def item(title, group="Go to", rank=5, keywords="", run=None):
    return cp.PaletteItem(title, group, "tab", run or (lambda: None), keywords=keywords, rank=rank)


def test_score_needs_every_word_and_prefers_title_starts():
    a = item("Settings › Twitch", rank=1)
    b = item("Twitch Integration", group="Help", rank=6)
    c = item("!discord", group="Command", rank=4, keywords="chatbot invite")
    assert cp.score(a, "") is None  # nothing typed: sub-tabs are left out
    assert cp.score(item("Alerts", rank=0), "") == 0.0 and cp.score(item("Pause", rank=2), "") == 2.0
    assert cp.score(a, "twitch zzz") is None
    assert cp.score(b, "twitch") < cp.score(b, "integ") + 1  # title start beats a later word
    assert cp.score(c, "disc") == 1.0  # "!" prefix is ignored for commands
    assert cp.score(c, "invite") == 4.0  # keyword-only match keeps the rank
    assert [i.title for i in cp.search([b, a, c], "twitch")] == ["Settings › Twitch", "Twitch Integration"]
    assert len(cp.search([item(str(n)) for n in range(100)], "x", limit=7)) == 0
    assert len(cp.search([item(f"x{n}") for n in range(100)], "x", limit=7)) == 7


def test_build_index_skips_broken_sources(monkeypatch):
    def broken():
        raise RuntimeError("not ready")

    monkeypatch.setattr(cp, "_SOURCES", [broken, lambda: [item("Alerts")]])
    assert [i.title for i in cp.build_index()] == ["Alerts"]


def test_real_index_has_tabs_actions_and_help():
    groups = {i.group for i in cp.build_index()}
    assert {"Go to", "Action", "Help"} <= groups
    titles = {i.title for i in cp.build_index()}
    assert "Settings › Twitch" in titles and "Pause or resume alerts" in titles


def test_dialog_filters_moves_and_runs(monkeypatch):
    ran = []
    items = [item("Alerts", rank=0, run=lambda: ran.append("alerts")),
             item("Settings › OBS", rank=1, run=lambda: ran.append("obs")),
             item("Broken", rank=2, run=lambda: 1 / 0)]
    monkeypatch.setattr(cp, "build_index", lambda: list(items))
    notes = []
    from modules import notification_engine

    monkeypatch.setattr(notification_engine, "notify", lambda *a, **kw: notes.append(kw))
    state = {}

    def build():
        ui.label("host")

    async def check(user):
        with user.client:
            cp.open_palette()
        pal = cp._palette_by_client[user.client.id]
        state["pal"] = pal
        # Nothing typed: main tabs and actions only (the OBS sub-tab needs a search).
        assert [i.title for i in pal.results] == ["Alerts", "Broken"]
        with user.client:
            cp.open_palette()  # already open: same palette
        assert cp._palette_by_client[user.client.id] is pal
        pal._move(1)
        assert pal.selected == 1
        pal._move(1)
        assert pal.selected == 0  # wraps
        with user.client:
            pal._render("obs")
        assert [i.title for i in pal.results] == ["Settings › OBS"] and pal.selected == 0
        rows = [e for e in pal.list.descendants() if "mcp-row" in e.classes]
        UserInteraction(user, {rows[0]}, None).click()
        assert ran == ["obs"]
        with user.client:
            cp.open_palette()
        pal2 = cp._palette_by_client[user.client.id]
        with user.client:
            pal2._render("broken")
            pal2._run(0)
        assert notes and notes[-1]["title"] == "Couldn't open “Broken”"
        pal2._run(9)  # out of range: ignored
        with user.client:
            cp.open_palette()
        pal3 = cp._palette_by_client[user.client.id]
        with user.client:
            pal3._render("nothing at all")
        assert any("Nothing matches." in str(getattr(e, "content", "")) for e in pal3.list.descendants())

    run_ui(build, check)


def test_shortcut_routes_to_the_palette(monkeypatch):
    from modules import layout_events, ui_shortcuts

    seen = {}
    monkeypatch.setattr(layout_events, "set_default", lambda event, handler: seen.update({event: handler}))
    ui_shortcuts.install()
    assert seen[layout_events.EVENT_PALETTE] is ui_shortcuts._on_palette
    assert "'mycelian-palette'" in ui_shortcuts.SHORTCUTS_HEAD_HTML
    opened = []
    monkeypatch.setattr(cp, "open_palette", lambda e=None: opened.append(e))
    ui_shortcuts._on_palette(SimpleNamespace())
    assert len(opened) == 1


def test_brand_icons_render_as_images():
    assert cp._icon_html("img:data:image/svg+xml;base64,AAA").startswith('<img class="mcp-ic mcp-ic-img"')
    assert 'class="material-icons mcp-ic"' in cp._icon_html("tune")
