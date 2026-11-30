# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Phone remote: PIN sign-in, rate limits, signed tokens, settings storage and what it can run."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pytest  # noqa: E402

from modules import database_manager, phone_remote as pr  # noqa: E402


class Clock:
    def __init__(self):
        self.t = 1_000_000.0

    def __call__(self):
        return self.t


@pytest.fixture
def remote(monkeypatch):
    store = {}
    monkeypatch.setattr(database_manager, "set_data", lambda path, data: store.update({path: data}) or True)
    monkeypatch.setattr(database_manager, "get_data_checked", lambda path: (store.get(path), path in store))
    r = pr.PhoneRemote(clock=Clock())
    r.store = store
    r.notes = []
    monkeypatch.setattr(r, "_notify_lockout", lambda detail: r.notes.append(detail))
    return r


def test_off_by_default_and_settings_encrypted(remote):
    assert not remote.is_enabled()
    pin = remote.current_pin()
    assert pin.isdigit() and len(pin) == 6
    assert remote.try_pin("1.2.3.4", pin) == (False, "off")
    assert remote.set_enabled(True)
    saved = remote.store[pr.DB_PATH]
    assert saved["enabled"] is True and saved["pin"] != pin and saved["secret"] != remote.secret
    again = pr.PhoneRemote()
    assert again.is_enabled() and again.current_pin() == pin and again.secret == remote.secret


def test_pin_signin_and_tokens(remote):
    remote.set_enabled(True)
    ok, token = remote.try_pin("10.0.0.5", remote.current_pin())
    assert ok and remote.token_ok(token)
    assert not remote.token_ok(token[:-1] + ("0" if token[-1] != "0" else "1"))
    assert not remote.token_ok("garbage") and not remote.token_ok(None)
    remote.clock.t += pr.TOKEN_MAX_AGE_S + 1
    assert not remote.token_ok(token)  # expired
    ok, token = remote.try_pin("10.0.0.5", remote.current_pin())
    remote.regenerate()
    assert not remote.token_ok(token)  # new PIN signs everyone out
    remote.set_enabled(False)
    assert not remote.token_ok(remote.issue_token())
    old = remote.issue_token()
    remote.set_enabled(True)
    assert not remote.token_ok(old)  # turning it on again signs old phones out
    assert not remote.token_ok("1.2.é") and not remote.token_ok("9" * 20 + "." + "a" * 32 + ".x")


def test_wrong_pins_lock_out(remote):
    remote.set_enabled(True)
    pin = remote.current_pin()
    wrong = "000000" if pin != "000000" else "111111"
    for _ in range(pr.IP_MAX_FAILS):
        assert remote.try_pin("10.0.0.9", wrong) == (False, "wrong")
    assert remote.try_pin("10.0.0.9", pin) == (False, "locked")  # even the right PIN waits
    assert 0 < remote.locked_for("10.0.0.9") <= pr.IP_LOCK_S
    assert remote.try_pin("10.0.0.10", pin)[0]  # other devices aren't affected
    remote.clock.t += pr.IP_LOCK_S + 1
    assert remote.try_pin("10.0.0.9", pin)[0]


def test_global_lockout(remote):
    remote.set_enabled(True)
    pin = remote.current_pin()
    wrong = "000000" if pin != "000000" else "111111"
    for i in range(pr.GLOBAL_MAX_FAILS):
        remote.try_pin(f"10.0.1.{i}", wrong)
    assert remote.try_pin("10.0.9.9", pin) == (False, "locked")
    remote.clock.t += pr.GLOBAL_LOCK_S + 1
    assert remote.try_pin("10.0.9.9", pin)[0]


def test_only_curated_actions_and_streamdeck_connectors(remote, monkeypatch):
    from modules import quick_actions

    monkeypatch.setattr(quick_actions, "run", lambda action_id: (True, f"ran {action_id}"))
    assert remote.run_action("skip_alert") == (True, "ran skip_alert")
    assert remote.run_action("rm -rf") == (False, "Unknown action")
    monkeypatch.setattr(pr.PhoneRemote, "connectors", staticmethod(lambda: [{"id": "c1", "name": "Hype"}]))
    from modules import streamdeck_plugin_utils

    sent = []
    monkeypatch.setattr(streamdeck_plugin_utils, "enqueue_streamdeck_connector_event", lambda ev: sent.append(ev) or True)
    assert remote.run_connector("c1") == (True, "Started") and sent[0]["source"] == "phone_remote"
    assert remote.run_connector("other") == (False, "That connector isn't available")


def test_lan_address_is_an_ip():
    import ipaddress

    ipaddress.ip_address(pr.lan_address())


def test_settings_address(monkeypatch):
    from types import SimpleNamespace

    from modules import web_engine
    from modules.uiwindows.tabs.app_settings_tab import AppSettingsTab

    monkeypatch.setattr(pr, "lan_address", lambda: "192.168.1.20")
    monkeypatch.setattr(web_engine, "web_engine_instance", SimpleNamespace(port=5123))
    assert AppSettingsTab.remote_address() == "http://192.168.1.20:5123/remote"


def test_daily_cap_stops_signin_until_new_pin(remote):
    remote.set_enabled(True)
    pin = remote.current_pin()
    wrong = "000000" if pin != "000000" else "111111"
    for i in range(pr.DAY_MAX_FAILS):
        remote.clock.t += 61  # slow enough to dodge the 10-minute limits
        remote.try_pin(f"10.2.{i // 250}.{i % 250}", wrong)
    assert remote.hard_locked and remote.try_pin("10.9.9.9", pin) == (False, "locked")
    assert any("New PIN" in n for n in remote.notes)
    new = remote.regenerate()
    assert not remote.hard_locked and remote.try_pin("10.9.9.9", new)[0]


def test_ip_lockout_is_notified(remote):
    remote.set_enabled(True)
    for _ in range(pr.IP_MAX_FAILS):
        remote.try_pin("10.0.0.9", "x")
    assert remote.notes and "10.0.0.9" in remote.notes[0]


@pytest.mark.parametrize("host,ok", [
    ("192.168.1.20:5000", True), ("127.0.0.1", True), ("[::1]:5000", True), ("localhost:5000", True),
    ("evil.example:5000", False), ("", False), ("192.168.1.20.nip.io", False)])
def test_host_check(host, ok):
    assert pr.host_ok(host) is ok


def test_own_hostname_allowed(monkeypatch):
    monkeypatch.setattr(pr.socket, "gethostname", lambda: "StreamPC")
    assert pr.host_ok("streampc:5000") and pr.host_ok("streampc.local") and not pr.host_ok("streampc.evil.com")


def test_connector_list_tells_same_names_apart(monkeypatch):
    from types import SimpleNamespace

    from modules import connector_manager

    rows = [
        SimpleNamespace(connector_id="aaaa1111", name="Hype", description="", enabled=True),
        SimpleNamespace(connector_id="bbbb2222", name="hype", description="Big cheer", enabled=True),
        SimpleNamespace(connector_id="cccc3333", name="Solo", description="", enabled=True),
        SimpleNamespace(connector_id="dddd4444", name="Hype", description="", enabled=False),
    ]
    monkeypatch.setattr(connector_manager, "get_manager",
                        lambda: SimpleNamespace(get_connectors_by_trigger_type=lambda t: rows))
    # Switched-off connectors are listed too (greyed on the phone), after the ones that are on.
    assert pr.PhoneRemote.connectors() == [
        {"id": "aaaa1111", "name": "Hype (#aaaa)", "enabled": True},
        {"id": "bbbb2222", "name": "hype (Big cheer)", "enabled": True},
        {"id": "cccc3333", "name": "Solo", "enabled": True},
        {"id": "dddd4444", "name": "Hype (#dddd)", "enabled": False},
    ]


def test_switched_off_connector_cannot_run(remote, monkeypatch):
    monkeypatch.setattr(pr.PhoneRemote, "connectors",
                        staticmethod(lambda: [{"id": "c1", "name": "Hype", "enabled": False}]))
    from modules import streamdeck_plugin_utils

    sent = []
    monkeypatch.setattr(streamdeck_plugin_utils, "enqueue_streamdeck_connector_event", lambda ev: sent.append(ev) or True)
    assert remote.run_connector("c1") == (False, "That connector is switched off")
    assert sent == []
