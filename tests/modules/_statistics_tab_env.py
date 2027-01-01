# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Shared fixtures for the Settings → Statistics tab tests (not a test file itself)."""

from __future__ import annotations

import json
import os
import sqlite3
import sys
import time
from datetime import datetime
from pathlib import Path
from types import ModuleType, SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
TESTS = ROOT / "tests"
if str(TESTS) not in sys.path:
    sys.path.insert(0, str(TESTS))

import pytest  # noqa: E402
from nicegui import ui  # noqa: E402
from nicegui.testing.user_interaction import UserInteraction  # noqa: E402
from PIL import Image  # noqa: E402
from ui_sim import run_ui, until  # noqa: E402

import modules  # noqa: E402
import modules.statistics_manager as sm  # noqa: E402
import modules.uiwindows.tabs.statistics_lookup as lookupmod  # noqa: E402
import modules.uiwindows.tabs.statistics_tab as tabmod  # noqa: E402
from modules.statistics_services import NAMES  # noqa: E402


# --------------------------------------------------------------------------- fixtures and helpers


class FakeTimer:
    def __init__(self, interval, callback, active=True):
        self.interval, self.callback, self.active = interval, callback, active


@pytest.fixture
def ctx(tmp_path, monkeypatch):
    root = tmp_path / "data_root"
    root.mkdir()
    monkeypatch.setattr(sm, "get_data_path", lambda rel: os.path.join(str(root), rel))
    monkeypatch.setattr(sm, "get_data", lambda path: None)
    monkeypatch.setattr(sm, "set_data", lambda path, value: True)
    import modules.notification_engine as ne

    monkeypatch.setattr(ne, "notify", lambda *a, **k: None)
    m = sm.StatisticsManager()
    m._username_backfill_thread.join(2)
    monkeypatch.setattr(tabmod, "get_statistics_manager", lambda: m)

    import modules.help_system.help_render as hr

    sheets = []
    monkeypatch.setattr(hr, "inject_page_stylesheet", lambda sid, css: sheets.append((sid, css)))
    timers = []

    def schedule(interval, callback, *, once=False, active=True):
        t = FakeTimer(interval, callback, active)
        timers.append(t)
        return t

    monkeypatch.setattr(tabmod, "layout_schedule", schedule)
    notes = []
    for module in (tabmod, lookupmod):
        monkeypatch.setattr(module, "notify", lambda message, **kw: notes.append(dict(kw, message=message)))

    from modules.theme_manager import ThemeColors
    import modules.theme_manager as tm

    theme = ThemeColors(**json.loads((ROOT / "themes" / "dark_theme.json").read_text()))
    monkeypatch.setattr(tm, "get_theme_manager", lambda: SimpleNamespace(get_theme=lambda: theme))
    settings = SimpleNamespace(streamer_name="Streamy")
    saved = []

    def set_app_settings(values):
        saved.append(values)
        for key, value in values.items():
            setattr(settings, key, value)
        return True

    monkeypatch.setattr(tabmod.dataobjects, "state_manager",
                        SimpleNamespace(get_app_settings=lambda: settings, set_app_settings=set_app_settings))
    status = {"user_name": "TwitchName"}
    twitch = ModuleType("modules.twitch")
    twitch.get_twitch_connection_status = lambda: status
    monkeypatch.setitem(sys.modules, "modules.twitch", twitch)
    monkeypatch.setattr(modules, "twitch", twitch, raising=False)

    import modules.statistics_export as ex

    renders = []

    def fake_render(highlights, start, end, **kw):
        renders.append(dict(kw, highlights=highlights, start=start, end=end))
        return Image.new("RGB", (64, 36), (10, 20, 30))

    monkeypatch.setattr(ex, "render_highlights_image", fake_render)
    import modules.path_utils as pu

    exports_root = tmp_path / "exports_root"
    monkeypatch.setattr(pu, "get_data_path", lambda rel: os.path.join(str(exports_root), rel))
    reveals = []
    monkeypatch.setattr(pu, "reveal_in_file_manager", lambda p: reveals.append(p))

    ns = SimpleNamespace(mgr=m, sheets=sheets, timers=timers, notes=notes, theme=theme, settings=settings,
                         saved=saved, have=frozenset(NAMES), status=status, renders=renders, reveals=reveals, exports_root=exports_root, twitch=twitch)
    monkeypatch.setattr(tabmod.statistics_services, "connected", lambda: ns.have)
    yield ns
    tabmod._layout_writer.flush()
    m._close_statistics_db()
    m._event_flush_thread.join(2)


def recent(seconds_ago: float = 60) -> float:
    """A moment earlier today (never before midnight)."""
    midnight = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
    return max(midnight + 1, time.time() - seconds_ago)


def add(m, rows):
    """rows: (username, event_type, amount, alert_name, timestamp)."""
    conn = sqlite3.connect(m._stats_db_path)
    conn.executemany(
        "INSERT INTO user_events (username, event_type, amount, alert_name, timestamp, username_lower) "
        "VALUES (?, ?, ?, ?, ?, lower(?))",
        [(*r, r[0]) for r in rows],
    )
    conn.commit()
    conn.close()


def seed(m):
    t = recent()
    add(m, [
        ("Alice", "chat_message", 1, "", t), ("Alice", "chat_message", 1, "", t), ("Alice", "chat_message", 1, "", t),
        ("Bob", "chat_message", 1, "", t), ("Bob", "bit", 500, "Cheer", t), ("Cara", "giftsub", 3, "", t),
        ("Dan", "watch_streak", 12, "", t), ("Eve", "sub", 0, "", t), ("Eve", "follow", 0, "", t),
        ("__system__", "giveaway_draw_complete", 1, "", t),
        ("Alice", "chat_message", 1, "", time.time() - 45 * 86400),  # previous period
    ])


def clickable(el):
    while el is not None:
        if any(listener.type == "click" for listener in el._event_listeners.values()):
            return el
        el = el.parent_slot.parent if el.parent_slot else None
    return None


def click_text(user, text, index=0):
    """Click the nearest clickable ancestor of the index-th element showing ``text``."""
    targets = []
    for el in sorted(user.find(text).elements, key=lambda e: e.id):
        target = clickable(el)
        if target is not None and target not in targets:
            targets.append(target)
    assert targets, f"nothing clickable shows {text!r}"
    UserInteraction(user, {targets[index]}, None).click()


def icon_button(user, icon):
    buttons = [e for e in user.find(kind=ui.button).elements if e.props.get("icon") == icon]
    assert buttons, icon
    return buttons[0]


async def settled(tab):
    """Wait until every card on the page has its numbers."""
    def done():
        return tab.have is not None and not any(
            isinstance(e, ui.spinner) or "is-busy" in e.classes for e in tab.body.descendants())

    assert await until(lambda: tab.body is not None and done(), timeout=5), "the page kept loading"


def frame(tab, key):
    return tab.board.frames[key]


def find_class(user, name):
    return sorted((e for e in user.find(kind=ui.element).elements if name in e.classes), key=lambda e: e.id)


def html_with(user, text):
    """The content of every ui.html that has *text* in it."""
    return [e.content for e in user.find(kind=ui.html).elements if text in str(e.content)]


def run_tab(build_tab, check):
    def build():
        build_tab.build(ui.column())

    async def settled_check(user):
        await settled(build_tab)
        await check(user)

    run_ui(build, settled_check)
