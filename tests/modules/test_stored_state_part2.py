# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""More features built on modules/stored_state.py: a failed read never costs the user their Archipelago, smart light,
phone remote, RetroAchievements, hotkey, music volume, now playing or alert rule settings, or the looks they can undo.
The Stream Deck pairing code has its own tests in test_streamdeck_pairing.py."""

from __future__ import annotations

import copy
import sys
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
for _path in (str(ROOT), str(ROOT / "tests"), str(Path(__file__).resolve().parent)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

import pytest  # noqa: E402
from nicegui import Client, ui  # noqa: E402

from _stored_state_env import db  # noqa: E402,F401
from modules import (alert_rules, archipelago_service, audio_ducking, encryption_utils, hotkey_listener,  # noqa: E402
                     overlay_looks, phone_remote, quick_hotkeys, retroapi, smart_lights, stored_state, stream_profiles, system_media)
from modules.smart_light_drivers import WLED, LightError  # noqa: E402
from modules.uiwindows import alert_rules_ui, unread_guard  # noqa: E402
from modules.uiwindows.tabs import app_settings_tab, archipelago_tab, now_playing_tab, retro_tab, service_tab, smart_lights_tab, spotify_tab  # noqa: E402
from ui_sim import run_ui  # noqa: E402

DESK = {"id": "wled:1", "name": "Desk", "kind": WLED, "host": "10.0.0.7"}
LAMP = {"id": "wled:2", "name": "Lamp", "kind": WLED, "host": "10.0.0.8"}
PIN, SECRET = "123456", "s" * 64
HOTKEY = {"action": "skip_alert", "combo": "ctrl+shift+s"}


class Listener:
    def __init__(self):
        self.combos = []

    def register_hotkey(self, _id, combo):
        self.combos.append(combo)

    def unregister_hotkey(self, _id, combo=None):
        self.combos.remove(combo)


@pytest.fixture
def world(db, monkeypatch):
    """Each feature fresh, as after a start, with the user's settings in the database."""
    secret = encryption_utils.ensure_encrypted
    db.store.update({
        archipelago_service.DB_PATH: {"enabled": True, "server": "archipelago.gg:1", "slot": "Mossling", "password": secret("pw")},
        smart_lights.DB_PATH: {"lights": [DESK], "bridges": []},
        phone_remote.DB_PATH: {"enabled": True, "pin": secret(PIN), "secret": secret(SECRET)},
        retroapi.DB_PATH: {"enabled": True, "username": "Ada", "api_key": secret("key"), "hardcore_only": True},
        quick_hotkeys.DB_PATH: {"rows": [HOTKEY]},
        audio_ducking.DB_PATH: {"enabled": True, "level": 45, "restore": {}},
        system_media.SETTINGS_PATH: {"source": "computer", "skip_browsers": True},
        alert_rules._DB_PATH: {"types": {"raid": {"enabled": False, "min_amount": 5}}, "tts": {"engine": "edge", "voice": "x"}},
    })
    db.archipelago = archipelago_service.ArchipelagoService()
    db.starts = []
    monkeypatch.setattr(db.archipelago, "start", lambda: db.starts.append("archipelago"))
    monkeypatch.setattr(db.archipelago, "restart", lambda: None)
    db.lights = smart_lights.SmartLights({WLED: SimpleNamespace(find=lambda host: LAMP)})
    db.remote = phone_remote.PhoneRemote()
    db.ducker = audio_ducking.AudioDucker(client=lambda: None)
    monkeypatch.setattr(db.ducker, "_send", lambda message: db.starts.append(message))
    db.media = system_media.SystemMedia(lambda: None)
    monkeypatch.setattr(db.media, "apply", lambda: db.starts.append("media"))
    db.listener = Listener()
    monkeypatch.setattr(hotkey_listener, "get_listener", lambda: db.listener)
    monkeypatch.setattr(quick_hotkeys, "_registered", [])
    monkeypatch.setattr(quick_hotkeys, "_stored", quick_hotkeys._StoredRows())
    monkeypatch.setattr(retroapi, "_stored", retroapi._StoredSettings())
    monkeypatch.setattr(alert_rules, "_stored", alert_rules._StoredRules())
    return db


def add_light(w):
    try:
        return w.lights.add_wled("10.0.0.8") == 1
    except LightError:
        return False


# name -> (path, load and tell whether the user's own settings show, save something, still unread?)
FEATURES = {
    "archipelago": (archipelago_service.DB_PATH, lambda w: (w.archipelago.load().slot, w.archipelago.settings.password) == ("Mossling", "pw"),
                    lambda w: w.archipelago.save_settings(archipelago_service.ArchipelagoSettings()), lambda w: w.archipelago.stored_unread),
    "lights": (smart_lights.DB_PATH, lambda w: [x["name"] for x in w.lights.lights()] == ["Desk"], add_light, lambda w: w.lights.stored_unread),
    "remote": (phone_remote.DB_PATH, lambda w: (w.remote.is_enabled(), w.remote.current_pin(), w.remote.secret) == (True, PIN, SECRET),
               lambda w: w.remote.set_enabled(False), lambda w: w.remote.stored_unread),
    "retro": (retroapi.DB_PATH, lambda w: retroapi.load_settings() == retroapi.RetroSettings(True, "Ada", "key", True),
              lambda w: retroapi.save_settings(retroapi.RetroSettings()), lambda w: retroapi.settings_unread()),
    "hotkeys": (quick_hotkeys.DB_PATH, lambda w: quick_hotkeys.load() == [HOTKEY], lambda w: quick_hotkeys.save([]),
                lambda w: quick_hotkeys.unread()),
    "ducking": (audio_ducking.DB_PATH, lambda w: w.ducker.load() == audio_ducking.DuckingSettings(True, 45),
                lambda w: w.ducker.save_settings(audio_ducking.DuckingSettings(False, 30)), lambda w: w.ducker.stored_unread),
    "now playing": (system_media.SETTINGS_PATH, lambda w: w.media.settings() == {"source": "computer", "skip_browsers": True},
                    lambda w: w.media.save_settings(source=system_media.AUTO), lambda w: w.media.stored_unread),
    "rules": (alert_rules._DB_PATH, lambda w: not alert_rules.get_rules().for_type("raid").enabled and alert_rules.get_rules().tts.engine == "edge",
              lambda w: alert_rules.save_rules(alert_rules.AlertRules()), lambda w: alert_rules.rules_unread()),
}


@pytest.mark.parametrize("name", FEATURES)
def test_failed_read_never_overwrites_the_saved_settings(name, world):
    path, mine, save, unread = FEATURES[name]
    before = copy.deepcopy(world.store)
    world.readable = False
    assert not mine(world) and unread(world)
    assert save(world) is False
    assert world.writes == [] and world.store == before

    world.readable = True
    stored_state.retry_unread()
    assert mine(world) and not unread(world) and world.store == before
    assert save(world) is True and world.writes == [path]  # saving works again


@pytest.mark.parametrize("name", FEATURES)
def test_first_run_with_nothing_stored_can_save(name, world):
    path, mine, save, unread = FEATURES[name]
    world.store.clear()
    assert not mine(world) and not unread(world)
    assert save(world) is True and path in world.store


@pytest.mark.parametrize("name", FEATURES)
def test_a_good_start_shows_the_saved_settings(name, world):
    _path, mine, _save, unread = FEATURES[name]
    assert mine(world) and not unread(world) and world.threads == [] and world.writes == []


# --------------------------------------------------------------------------- what goes on when the settings are back


def test_archipelago_connects_once_its_settings_are_back(world):
    world.readable = False
    world.archipelago.load()
    world.readable = True
    stored_state.retry_unread()
    assert world.starts == ["archipelago"]


def test_now_playing_follows_the_players_once_its_settings_are_back(world, titles, monkeypatch):
    monkeypatch.setattr(system_media, "_media", world.media)
    world.readable = False
    assert world.media.source == system_media.SPOTIFY
    page = now_playing_tab.NowPlayingTab()

    async def check(user):
        with user.client:
            await page.choose(system_media.AUTO)
        assert titles == ["Settings not saved"] and world.writes == []
        back(world)
        assert world.starts == ["media"] and world.media.source == system_media.COMPUTER

    run_ui(lambda: page.build(ui.column()), check)


def test_hotkeys_work_once_they_are_back(world):
    world.readable = False
    assert quick_hotkeys.apply() == [] and world.listener.combos == []
    world.readable = True
    stored_state.retry_unread()
    assert world.listener.combos == ["ctrl+shift+s"]


def test_refused_hotkeys_do_not_change_the_registered_ones(world):
    world.readable = False
    quick_hotkeys.load()
    assert quick_hotkeys.save([HOTKEY]) is False and world.listener.combos == []


def test_music_left_quiet_by_a_crash_comes_back_later(world):
    world.store[audio_ducking.DB_PATH]["restore"] = {"original": 60, "ducked": 20}
    world.readable = False
    world.ducker.recover()
    assert world.starts == []
    world.readable = True
    stored_state.retry_unread()
    assert world.starts == ["recover"]


def test_phone_remote_stays_closed_until_it_can_check_the_pin(world):
    world.readable = False
    shown = world.remote.current_pin()
    assert shown != PIN and world.remote.try_pin("10.0.0.2", shown) == (False, "off") and world.remote.try_pin("10.0.0.2", "") == (False, "off")
    assert world.remote.regenerate() == shown and world.remote.set_enabled(True) is False and not world.remote.is_enabled()
    world.readable = True
    stored_state.retry_unread()
    assert world.remote.try_pin("10.0.0.2", PIN)[0] and world.writes == []


def test_lights_are_not_paired_for_nothing(world, monkeypatch):
    monkeypatch.setattr(smart_lights.drivers, "certificate_fingerprint", lambda host: pytest.fail("asked the bridge"))
    world.readable = False
    with pytest.raises(LightError, match="saved lights couldn't be read"):
        world.lights.connect_hue("10.0.0.9")
    assert world.lights.rename("wled:1", "New") is False and world.lights.remove("wled:1") is False and world.writes == []


def test_stream_profile_does_not_switch_on_unread_alert_rules(world, monkeypatch):
    profile = {"id": "p1", "name": "Quiet", "preset": "", "categories": [], "off": ["alert:raids"], "on": []}
    monkeypatch.setattr(stream_profiles, "_find", lambda ref: profile)
    monkeypatch.setattr(stream_profiles, "_read_active", lambda: {"id": "default", "auto": False, "base": {}})
    world.readable = False
    ok, message = stream_profiles.switch("p1")
    assert not ok and "alert settings can't be read" in message and world.writes == []


def test_earlier_looks_are_not_lost(db, monkeypatch):
    old = {"title": "Old", "at": 1.0, "before": {"chat": {"FontColor": "#fff"}}}
    db.store[overlay_looks.HISTORY_PATH] = {"items": [old]}
    monkeypatch.setattr(overlay_looks, "clean", lambda name, look: look)
    monkeypatch.setattr(overlay_looks, "current", lambda name: {"FontColor": "#000"})
    monkeypatch.setattr(overlay_looks, "_config", lambda name: {"elements": []})
    changed = []
    monkeypatch.setattr(overlay_looks, "_write", lambda name, values: changed.append(name) or True)
    db.readable = False
    for call in (lambda: overlay_looks.apply({"chat": {"FontColor": "#111"}}, "New"), overlay_looks.undo):
        with pytest.raises(OSError, match="nothing was changed"):
            call()
    assert db.writes == [] and changed == [] and overlay_looks.history() == []
    db.readable = True
    assert overlay_looks.apply({"chat": {"FontColor": "#111"}}, "New") == ["chat"]
    assert [x["title"] for x in db.store[overlay_looks.HISTORY_PATH]["items"]] == ["New", "Old"]


# --------------------------------------------------------------------------- their pages


@pytest.fixture
def titles(world, monkeypatch):
    told = []

    def note(message="", **kw):
        told.append(kw.get("title") or message)

    for module in (unread_guard, alert_rules_ui, app_settings_tab, archipelago_tab, service_tab, spotify_tab):
        monkeypatch.setattr(module, "notify", note)
    monkeypatch.setattr(Client, "shared_head_html", Client.shared_head_html)
    monkeypatch.setattr(archipelago_tab, "get_archipelago_service", lambda: world.archipelago)
    monkeypatch.setattr(smart_lights, "get_smart_lights", lambda: world.lights)
    monkeypatch.setattr(phone_remote, "get_phone_remote", lambda: world.remote)
    monkeypatch.setattr(audio_ducking, "get_audio_ducker", lambda: world.ducker)
    return told


def back(world):
    world.readable = True
    stored_state.retry_unread()


@pytest.mark.parametrize("name", ["archipelago", "retro"])
def test_page_opened_with_defaults_reloads_instead_of_saving_them(name, world, titles, monkeypatch):
    path, mine, _save, _unread = FEATURES[name]
    page = {"archipelago": archipelago_tab.ArchipelagoTab, "retro": retro_tab.RetroTab}[name]()
    monkeypatch.setattr(retro_tab.retroapi, "get_client", lambda: None)
    from modules.game_tracker import service

    monkeypatch.setattr(service, "get_service", lambda: SimpleNamespace(sync_now=lambda platform: None))
    monkeypatch.setattr(page, "_reconnect", lambda: None, raising=False)
    world.readable = False

    async def check(user):
        with user:
            page.save()
            assert titles == ["Settings not saved"] and world.writes == []
            back(world)
            page.save()  # still shows the defaults
            assert titles[1:] == ["Your saved settings are back"] and world.writes == [] and mine(world)
            page.save()
            assert world.writes == [path] and mine(world)

    run_ui(lambda: page.build(ui.column()), check)


def test_lights_page_tells_the_lights_could_not_be_read(world, titles):
    page = smart_lights_tab.SmartLightsTab()
    world.readable = False

    async def check(user):
        await user.should_see("Your saved lights couldn't be read. Mycelian keeps trying.")
        await user.should_not_see("No lights yet")
        back(world)
        with user:
            page.refresh()
        await user.should_see("Desk")

    run_ui(lambda: page.build(ui.column()), check)


def app_settings(box):
    tab = app_settings_tab.AppSettingsTab()
    box.append(tab)
    tab._build_phone_remote()
    tab._build_hotkeys()


def test_hotkey_page_reloads_instead_of_saving_its_empty_list(world, titles):
    box = []
    world.readable = False

    async def check(user):
        tab = box[0]
        with user:
            tab._add_hotkey()
            tab._set_hotkey(0, "action", "toggle_mute")
            assert titles == ["Settings not saved"] and world.writes == []
            back(world)
            tab._set_hotkey(0, "combo", "ctrl+m")
            assert titles[1:] == ["Your saved settings are back"] and tab._hotkey_rows == [HOTKEY] and world.writes == []
            tab._set_hotkey(0, "combo", "ctrl+m")
            assert world.store[quick_hotkeys.DB_PATH] == {"rows": [{"action": "skip_alert", "combo": "ctrl+m"}]}

    run_ui(lambda: app_settings(box), check)


def test_phone_remote_switch_goes_back_when_nothing_can_be_saved(world, titles, monkeypatch):
    box = []
    world.readable = False
    monkeypatch.setattr(app_settings_tab.AppSettingsTab, "remote_address", staticmethod(lambda: "http://10.0.0.1:5000/remote"))

    async def check(user):
        switch = box[0]._remote_switch
        with user:
            switch.value = True
            assert titles == ["Settings not saved"] and switch.value is False and world.writes == []
            back(world)
            switch.value = True  # already on: nobody is signed out and the PIN stays
            assert world.remote.is_enabled() and (world.remote.pin, world.remote.secret) == (PIN, SECRET)

    run_ui(lambda: app_settings(box), check)


def test_pairing_code_page_shows_no_wrong_code(world, titles, monkeypatch):
    from modules import streamdeck_pairing

    monkeypatch.setattr(streamdeck_pairing, "_stored", streamdeck_pairing._StoredCode())
    monkeypatch.setattr(streamdeck_pairing, "write_to_installed_plugin", lambda: True)
    world.store[streamdeck_pairing.DB_PATH] = {"code": encryption_utils.ensure_encrypted("AAAA-AAAA")}
    world.readable = False
    shown = []
    tab = app_settings_tab.AppSettingsTab()
    tab._pairing_label = SimpleNamespace(set_text=shown.append)
    tab._show_pairing_code()
    tab._new_pairing_code()
    assert shown == ["Can't be read right now"] and titles == ["Settings not saved"] and world.writes == []
    back(world)
    tab._show_pairing_code()
    assert shown[1:] == ["AAAA-AAAA"]
    tab._new_pairing_code()
    assert shown[2] == streamdeck_pairing.get_code() != "AAAA-AAAA" and titles[1:] == ["New Stream Deck pairing code"]


@pytest.fixture
def spotify_page(world, titles, monkeypatch):
    tab = spotify_tab.SpotifyTab()
    tab.buffer = SimpleNamespace()
    monkeypatch.setattr(tab, "_persist_credentials_to_state", lambda: None)
    monkeypatch.setattr(spotify_tab, "state_manager", SimpleNamespace(save_changes=lambda: True))
    tab.ui_elements = {"ducking_enabled": SimpleNamespace(value=False), "ducking_level": SimpleNamespace(value=30)}
    world.readable = False
    tab._load_ducking()
    return tab


def test_spotify_page_reloads_the_volume_settings_instead_of_saving_defaults(spotify_page, world, titles):
    spotify_page._set_ducking(level=80)
    spotify_page.save()
    assert titles == ["Settings not saved"] and world.writes == []
    back(world)
    spotify_page.save()
    assert titles[1:] == ["Your saved settings are back"] and world.writes == []
    assert (spotify_page.ui_elements["ducking_enabled"].value, spotify_page.ui_elements["ducking_level"].value) == (True, 45)
    spotify_page._set_ducking(level=80)
    spotify_page.save()
    assert world.store[audio_ducking.DB_PATH]["level"] == 80 and titles[2:] == ["Spotify settings saved"]


def test_other_spotify_settings_save_while_the_volume_settings_are_unread(spotify_page, world, titles):
    spotify_page.save()
    assert titles == ["Spotify settings saved"] and world.writes == []
    back(world)
    spotify_page.save()  # the volume settings weren't touched: they just show up
    assert titles == ["Spotify settings saved"] * 2 and world.writes == [] and spotify_page.ui_elements["ducking_level"].value == 45


@pytest.mark.parametrize("which", ["rules", "voice"])
def test_alert_rule_dialogs_reopen_instead_of_saving_defaults(which, world, titles, monkeypatch):
    async def no_voices(select):
        return None

    monkeypatch.setattr(alert_rules_ui, "_load_all_edge_voices", no_voices)
    monkeypatch.setattr(alert_rules_ui, "_load_browser_voices", no_voices)
    before = copy.deepcopy(world.store[alert_rules._DB_PATH])
    world.readable = False

    def save(user):
        buttons = [b for b in user.find(kind=ui.button).elements if b.text == "Save"]
        newest = max(buttons, key=lambda b: b.id)
        for listener in newest._event_listeners.values():
            if listener.type == "click":
                listener.handler(None)

    async def check(user):
        with user.client:
            alert_rules_ui.open_type_rules_dialog("raids", "Raids") if which == "rules" else alert_rules_ui.open_tts_dialog()
            save(user)
            assert titles == ["Settings not saved"] and world.writes == []
            back(world)
            save(user)
            assert titles[1:] == ["Your saved settings are back"] and world.writes == [] and world.store[alert_rules._DB_PATH] == before
            save(user)  # the dialog that opened again, with the user's own rules
        saved = world.store[alert_rules._DB_PATH]
        assert world.writes == [alert_rules._DB_PATH] and saved["tts"]["engine"] == "edge"
        assert saved["types"]["raid"]["enabled"] is False and saved["types"]["raid"]["min_amount"] == 5

    run_ui(lambda: ui.label("host"), check)
