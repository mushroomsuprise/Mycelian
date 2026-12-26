# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Settings → Archipelago: status wording, saving (address check, reconnect), discard, the page."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
for _p in (ROOT, ROOT / "tests"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

import pytest  # noqa: E402
from nicegui import ui  # noqa: E402

from modules import archipelago_service as ap, database_manager  # noqa: E402
from modules.uiwindows.tabs import archipelago_tab as at  # noqa: E402
from ui_sim import run_ui  # noqa: E402


def test_status_parts():
    s = ap.ArchipelagoSettings()
    assert at.ArchipelagoTab.status_parts({}, s)[:2] == ("off", "Turned off")
    s.enabled = True
    assert at.ArchipelagoTab.status_parts({}, s)[1] == "Not set up"
    assert "slot name" in at.ArchipelagoTab.status_parts({}, s)[3]
    s.no_join = True
    assert at.ArchipelagoTab.status_parts({}, s)[3] == "Add the room link below, then Save"
    s.no_join = False
    s.server, s.slot = "archipelago.gg:1", "Mossling"
    kind, short, name, line = at.ArchipelagoTab.status_parts(
        {"status": "connected", "slot": "Mossling", "detail": "Connected as Mossling: 3 players, 2 games"}, s)
    assert (kind, short, name) == ("ok", "Connected", "Mossling") and "3 players" in line
    assert at.ArchipelagoTab.status_parts({"status": "error", "detail": "bad slot"}, s)[3] == "bad slot"
    assert at.ArchipelagoTab.status_parts({"status": "connecting"}, s)[:2] == ("busy", "Connecting")


@pytest.fixture
def svc(monkeypatch):
    store = {}
    monkeypatch.setattr(database_manager, "set_data", lambda path, data: store.update({path: data}) or True)
    monkeypatch.setattr(database_manager, "get_data_checked", lambda path: (store.get(path), path in store))
    s = ap.ArchipelagoService()
    s.restarts = []
    monkeypatch.setattr(s, "restart", lambda: s.restarts.append(1))
    monkeypatch.setattr(at, "get_archipelago_service", lambda: s)
    notes = []
    monkeypatch.setattr(at, "notify", lambda *a, **k: notes.append((a, k)))
    s.notes = notes
    s.store = store

    class SyncThread:
        def __init__(self, target, **_kw):
            self.target = target

        def start(self):
            self.target()

    monkeypatch.setattr(at.threading, "Thread", SyncThread)
    monkeypatch.setattr(at, "layout_schedule", lambda *a, **k: None)
    return s


def test_save_checks_address_then_saves_and_reconnects(svc):
    tab = at.ArchipelagoTab()
    tab._load()
    tab._set("server", "ftp://nope")
    tab._set("slot", "Mossling")
    tab.save()
    assert tab.dirty and ap.DB_PATH not in svc.store and svc.restarts == []
    assert svc.notes[-1][1]["type"] == "error"

    tab._set("server", "https://archipelago.gg/room/abc")
    tab._set("password", "pw")
    tab.save()
    assert not tab.dirty and svc.restarts == [1]
    assert svc.settings.server == "https://archipelago.gg/room/abc" and svc.settings.password == "pw"
    assert svc.store[ap.DB_PATH]["password"] != "pw"


def test_save_without_joining_needs_a_room_link(svc):
    tab = at.ArchipelagoTab()
    tab._load()
    assert tab.buffer.no_join is False
    tab._set("no_join", True)
    tab._set("server", "archipelago.gg:38281")
    tab.save()
    assert tab.dirty and ap.DB_PATH not in svc.store and "room link" in svc.notes[-1][0][0]
    tab._set("server", "https://archipelago.gg/room/abc")
    tab.save()
    assert not tab.dirty and svc.store[ap.DB_PATH]["no_join"] is True


def test_save_failure_keeps_changes(svc, monkeypatch):
    monkeypatch.setattr(svc, "save_settings", lambda settings, restart=True: False)
    tab = at.ArchipelagoTab()
    tab._set("slot", "Mossling")
    tab.save()
    assert tab.dirty and svc.restarts == [] and svc.notes[-1][1]["type"] == "error"


def test_set_only_marks_real_changes(svc):
    tab = at.ArchipelagoTab()
    tab._load()
    tab._set("slot", "")
    assert not tab.dirty
    tab._set("enabled", True)
    assert tab.dirty and tab.has_unsaved_changes()


def test_build_and_discard(svc):
    svc.save_settings(ap.ArchipelagoSettings(True, "localhost", "Mossling", ""), restart=False)
    tab = at.ArchipelagoTab()

    def build():
        tab.build(ui.element("div"))
        tab._set("slot", "Changed")
        tab.ui_elements["no_join"].value = True
        assert tab.buffer.no_join
        tab.discard()

    async def check(user):
        await user.should_see("Connect to my room")
        await user.should_see("Room link or server address")
        await user.should_see("Slot name")
        await user.should_see("Reconnect")
        await user.should_see("Follow without joining")
        assert tab.ui_elements["no_join"].value is False
        assert tab.buffer.slot == "Mossling" and not tab.dirty
        assert tab.ui_elements["slot"].value == "Mossling"

    run_ui(build, check)
