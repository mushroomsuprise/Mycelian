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
    assert "Settings › Twitch" in titles and {"Pause or resume alerts", "Watch your clips"} <= titles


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


def test_connector_actions_test_toggle_and_run(monkeypatch):
    from modules import connector_manager, streamdeck_plugin_utils
    from modules.connector_core import TriggerType
    from modules.uiwindows import connectors as tab

    sd = SimpleNamespace(name="Hype", enabled=True, description="", trigger=SimpleNamespace(trigger_type=TriggerType.STREAMDECK))
    off = SimpleNamespace(name="Quiet", enabled=False, description="", trigger=SimpleNamespace(trigger_type=TriggerType.TIMER))
    monkeypatch.setattr(connector_manager, "get_manager",
                        lambda: SimpleNamespace(get_all_connectors=lambda: {"s": sd, "o": off}))
    items = cp._connector_items()
    titles = [i.title for i in items]
    assert titles == ["Hype", "Run “Hype”", "Test “Hype”", "Turn off “Hype”", "Quiet", "Test “Quiet”", "Turn on “Quiet”"]
    # Typing a name shows the editor result first, its actions right after.
    found = [i.title for i in cp.search(items, "hype")]
    assert found[0] == "Hype" and set(found[1:]) == {"Run “Hype”", "Test “Hype”", "Turn off “Hype”"}

    tested, toggled, sent = [], [], []
    monkeypatch.setattr(tab, "test_connector", lambda cid: tested.append(cid))
    monkeypatch.setattr(tab, "connectors_container", object())
    monkeypatch.setattr(tab, "toggle_connector", lambda cid, on: toggled.append((cid, on)))
    monkeypatch.setattr(streamdeck_plugin_utils, "enqueue_streamdeck_connector_event", lambda ev: sent.append(ev) or True)
    by_title = {i.title: i for i in items}
    by_title["Test “Quiet”"].run()
    by_title["Turn on “Quiet”"].run()
    by_title["Run “Hype”"].run()
    assert tested == ["o"] and toggled == [("o", True)]
    assert sent[0]["connector_id"] == "s" and sent[0]["source"] == "command_palette"


def test_connector_toggle_without_the_tab_uses_the_manager(monkeypatch):
    from modules import connector_manager
    from modules.uiwindows import connectors as tab

    calls = []
    conn = SimpleNamespace(name="Quiet")
    mgr = SimpleNamespace(get_connector=lambda cid: conn, last_save_ok=True,
                          set_connector_enabled=lambda cid, on: calls.append((cid, on)) or True)
    monkeypatch.setattr(connector_manager, "get_manager", lambda: mgr)
    monkeypatch.setattr(tab, "connectors_container", None)
    from modules import notification_engine

    notes = []
    monkeypatch.setattr(notification_engine, "notify", lambda msg="", **kw: notes.append(msg))
    cp._toggle_connector("o", True)
    assert calls == [("o", True)] and notes == ["“Quiet” turned on"]


def test_guides_answer_a_typed_question(monkeypatch):
    from modules.uiwindows.spore_studio import editor_view

    guides = cp._guide_items()
    for typed, title in (("How can I make a sub goal?", "How do I make a sub goal?"), ("death counter", "How do I make a death counter?"),
                         ("why doesn't my overlay react?", "Why doesn't my overlay react?")):
        assert cp.search(guides, typed)[0].title == title
    # Words every question has don't list the guides by themselves.
    assert cp.search(guides, "stream") == [] and cp.search(guides, "how do i") == [] and cp.search(guides, "") == []
    went = []
    monkeypatch.setattr(cp, "_nav", lambda: SimpleNamespace(navigate_to_main_tab=went.append))
    monkeypatch.setattr(editor_view, "open_guide", went.append)
    cp.search(guides, "death counter")[0].run()
    assert went == ["Spore Studio", "death_counter"]
