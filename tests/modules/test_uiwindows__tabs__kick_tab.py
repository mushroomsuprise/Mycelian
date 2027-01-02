# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Settings → Kick: status wording, saving keeps sign-in fields, building the page."""

from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
for _p in (ROOT, ROOT / "tests"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

import pytest  # noqa: E402
from nicegui import ui  # noqa: E402

from modules import database_manager, kick_service as ks  # noqa: E402
from modules.uiwindows.tabs import kick_tab as kt  # noqa: E402
from ui_sim import run_ui  # noqa: E402


def test_status_parts():
    s = ks.KickSettings()
    assert kt.KickTab.status_parts({}, s)[:2] == ("off", "Turned off")
    s.enabled = True
    assert kt.KickTab.status_parts({}, s)[1] == "Not set up"
    s.channel_slug = "mika"
    kind, short, line = kt.KickTab.status_parts({"status": "connected", "detail": "Reading"}, s)
    assert (kind, short) == ("ok", "Connected") and "not signed in" in line
    s.account_name = "Mika"
    assert "signed in as Mika" in kt.KickTab.status_parts({"status": "connected"}, s)[2]
    assert kt.KickTab.status_parts({"status": "error", "detail": "blocked"}, s)[2] == "blocked"
    assert kt.KickTab.status_parts({"status": "connecting"}, s)[0] == "busy"


@pytest.fixture
def svc(monkeypatch):
    store = {}
    monkeypatch.setattr(database_manager, "set_data", lambda path, data: store.update({path: data}) or True)
    monkeypatch.setattr(database_manager, "get_data_checked", lambda path: (store.get(path), True))
    s = ks.KickService()
    monkeypatch.setattr(s, "restart", lambda: None)
    monkeypatch.setattr(kt, "get_kick_service", lambda: s)
    monkeypatch.setattr(kt, "notify", lambda *a, **k: None)
    return s


def test_save_keeps_tokens_owned_by_sign_in(svc):
    svc.load().access_token = "tok"
    svc.settings.account_name = "Mika"
    tab = kt.KickTab()
    tab._load()
    tab.buffer.access_token = ""  # a stale copy in the form
    tab._set("channel_slug", "mika")
    assert tab.dirty
    tab.save()
    assert svc.settings.access_token == "tok" and svc.settings.channel_slug == "mika" and not tab.dirty


def test_build(svc):
    tab = kt.KickTab()

    def build():
        tab.build(ui.element("div"))

    async def check(user):
        await user.should_see("Use Kick")
        await user.should_see("Sign in the bot account")
        await user.should_see(ks.REDIRECT_URI)

    run_ui(build, check)


def test_an_unrelated_save_keeps_the_chatroom_that_was_found(svc, monkeypatch):
    restarts = []
    monkeypatch.setattr(svc, "restart", lambda: restarts.append(1))
    tab = kt.KickTab()
    tab._load()
    tab._set("channel_slug", "mika")
    tab.save()
    assert restarts == [1]
    svc.settings.chatroom_id = "555"  # the lookup
    tab._set("alerts_enabled", False)
    tab.save()
    assert svc.settings.chatroom_id == "555" and svc.settings.alerts_enabled is False and restarts == [1]
    tab._set("chatroom_id", "")  # cleared by hand
    tab.save()
    assert svc.settings.chatroom_id == ""


def test_signing_in_or_out_keeps_unsaved_edits_and_shows_what_changed(svc):
    tab = kt.KickTab()
    svc.load().bot_name = "Bot"
    tab._load()
    tab.ui_elements = {k: SimpleNamespace(value=getattr(tab.buffer, k)) for k in kt._FORM_FIELDS}
    tab._set("client_id", "typed")
    tab.ui_elements["client_id"].value = "typed"
    svc.settings.channel_slug = "mika"  # filled in by the sign-in
    tab._remove_bot()
    assert svc.settings.bot_name == "" and tab.dirty
    assert tab.ui_elements["client_id"].value == "typed" and tab.ui_elements["channel_slug"].value == "mika"
    tab.save()
    assert (svc.settings.client_id, svc.settings.channel_slug, svc.settings.bot_name) == ("typed", "mika", "")
    assert not tab.dirty
