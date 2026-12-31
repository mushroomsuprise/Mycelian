# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Tests for modules/game_hooks/ff7_lifestream.py: Lifestream's stream API as FF7 hook data."""

from __future__ import annotations

import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
for _path in (str(ROOT), str(Path(__file__).resolve().parent)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

from _ff7_fakes import FakeMemory, battle_actor, standard_savemap  # noqa: E402
from _lifestream_wire import TOKEN, LifestreamServer  # noqa: E402
from modules.game_hooks import ff7_hook as ff7  # noqa: E402
from modules.game_hooks import ff7_lifestream as ls  # noqa: E402


@pytest.fixture(autouse=True)
def folder(tmp_path, monkeypatch):
    path = tmp_path / "lifestream"
    monkeypatch.setattr(ls, "settings_dir", lambda: path)
    monkeypatch.setattr(ls, "Backoff", lambda *_a: type("B", (), {"next": lambda s: 0.02, "connected": lambda s: None})())
    return path


@pytest.fixture
def server(folder):
    s = LifestreamServer(folder)
    yield s
    s.close()


@pytest.fixture
def reader():
    r = ls.LifestreamReader()
    yield r
    r.close()


def wait_for(reader, check, timeout=5.0):
    deadline = time.monotonic() + timeout
    while True:
        snap = reader.snapshot()
        if check(snap):
            return snap
        assert time.monotonic() < deadline, snap
        time.sleep(0.01)


def test_field_snapshot(server, reader):
    snap = wait_for(reader, lambda s: s["attached"] and s["party"] and s["party"][0]["weapon_id"] >= 0)
    hello = server.hellos[0]
    assert hello == {"type": "hello", "protocol": 1, "token": TOKEN, "client": "Mycelian",
                     "topics": ["game", "party", "battle"], "events": True}
    assert server.asked == ["items"]
    assert snap["error"] is None and snap["battle"] is False
    assert (snap["current_module"], snap["current_module_name"]) == (1, "Field")
    assert snap["field_name"] == "Kalm" and snap["gil"] == 4200
    assert snap["playtime_seconds"] == 37230 and snap["playtime_text"] == "10:20:30"
    assert snap["avg_party_level"] == 36 and snap["equipped_materia_count"] == 2

    cloud, sephiroth = snap["party"]
    assert (cloud["party_slot"], cloud["id"], cloud["name"], cloud["level"]) == (0, 0, "Strife", 21)
    assert (cloud["hp"], cloud["max_hp"], cloud["mp"], cloud["max_mp"]) == (812, 1010, 90, 120)
    assert cloud["limit"] == 128 and cloud["row"] == "FR" and cloud["status_effect"] == "Sadness"
    assert (cloud["weapon_id"], cloud["armor_id"], cloud["accessory_id"]) == (2, 0, 0)
    assert (cloud["weapon_name"], cloud["accessory_name"]) == ("Hardedge", "Power Wrist")
    assert cloud["materia_weapon_slot_types"] == ff7._weapon_materia_slot_types(2)
    assert [m["empty"] for m in cloud["materia_weapon"]] == [False, True, True, False, True, True, True, True]
    assert cloud["materia_weapon"][0]["name"] == "Restore" and cloud["materia_weapon"][0]["orb"] == "materia_green"
    assert cloud["materia_weapon"][3]["orb"] == "materia_blue"
    assert "ailments" not in cloud
    assert (sephiroth["party_slot"], sephiroth["id"], sephiroth["row"], sephiroth["limit"]) == (2, 10, "BR", 255)
    assert sephiroth["accessory_id"] == -1 and sephiroth["accessory_name"] == ""


def test_same_fields_as_the_memory_hook(server, reader):
    """Overlays and connectors must find every field, whichever version runs."""
    mem = FakeMemory()
    mem.put(ff7.ADDR_SAVEMAP_BASE, standard_savemap())
    mem.put(ff7.ADDR_CURRENT_MODULE, b"\x01")
    memory_field = ff7.FF7Hook(memory=mem).snapshot()
    field = wait_for(reader, lambda s: s["attached"])
    assert set(memory_field) - {"menu_theme"} <= set(field)
    assert set(memory_field["party"][0]) <= set(field["party"][0])
    assert set(memory_field["party"][0]["materia_weapon"][0]) <= set(field["party"][0]["materia_weapon"][0])

    mem.put(ff7.ADDR_CURRENT_MODULE, b"\x02")
    for slot in range(6):
        mem.put(ff7.ADDR_ENEMY_OBJ_BASE + slot * ff7.ENEMY_OBJ_STRIDE, b"\xff" if slot else b"\x00")
    battle_actor(mem, 0)
    battle_actor(mem, 4)
    memory_battle = ff7.FF7Hook(memory=mem).snapshot()
    server.send("game_battle", "battle")
    battle = wait_for(reader, lambda s: s["battle"])
    # flags and scene_id are raw memory values without a use outside the hook
    assert set(memory_battle["party"][0]) - {"flags", "scene_id"} <= set(battle["party"][0])
    assert set(memory_battle["enemies"][0]) - {"flags", "scene_id"} <= set(battle["enemies"][0])


def test_battle_enemies_log_and_events(server, reader):
    wait_for(reader, lambda s: s["attached"])
    server.send("game_battle", "battle")
    snap = wait_for(reader, lambda s: s["battle"])
    assert snap["battle_ui"] is True and (snap["current_module"], snap["current_module_name"]) == (2, "Battle")
    enemy = snap["enemies"][0]
    assert (enemy["slot"], enemy["name"], enemy["hp"], enemy["max_hp"], enemy["level"]) == (4, "Guard Scorpion", 800, 800, 12)
    assert enemy["ailments"] == ["Slow", "Small", "MBarrier"]
    assert snap["party"][0]["ailments"] == ["Sadness"] and snap["party"][1]["ailments"] == ["Death"]
    assert snap["battle_log"] == []

    server.send("limit_used", "battle_won")
    snap = wait_for(reader, lambda s: s["enemies"] and s["enemies"][0]["hp"] == 0 and len(s["battle_log"]) > 1)
    assert snap["battle_log"][0] == "Strife used a limit break"
    assert "Guard Scorpion died" in snap["battle_log"] and "Guard Scorpion — cleared of Slow" in snap["battle_log"]

    server.send("battle_none", "game_field")
    assert wait_for(reader, lambda s: not s["battle"] and s["current_module"] == 1)["enemies"] == []
    server.send("battle")
    assert wait_for(reader, lambda s: s["battle"])["battle_log"] == []  # each battle starts a new log


def test_randomizer_item_is_the_recent_item(server, reader):
    assert wait_for(reader, lambda s: s["attached"])["recent_item"] is None
    server.send("location_checked")
    assert wait_for(reader, lambda s: s["recent_item"])["recent_item"]["name"] == "Hi-Potion"


def test_title_screen(server, reader):
    server.data["party"]["state"]["data"]["members"] = []
    server.state["game"] = "game_title"
    snap = wait_for(reader, lambda s: s["attached"])
    assert snap["party"] == [] and snap["current_module_name"] == "Start" and snap["playtime_text"] == "00:00:00"


def test_unknown_equipment_asks_for_the_ids_only_now_and_then(server, reader):
    server.answer_lists = False
    snap = wait_for(reader, lambda s: s["attached"] and server.asked)
    assert snap["party"][0]["weapon_id"] == -1 and snap["party"][0]["weapon_name"] == "Hardedge"
    for _ in range(5):
        reader.snapshot()
    assert server.asked == ["items"]


def test_api_off_then_turned_on(server, reader):
    server.set_access("Off")
    assert wait_for(reader, lambda s: s["error"])["error"] == ls.ERROR_API_OFF
    assert server.hellos == []
    server.set_access("Actions")
    assert wait_for(reader, lambda s: s["attached"])["error"] is None


@pytest.mark.parametrize("case,error", [("token", ls.ERROR_TOKEN), ("protocol", ls.ERROR_PROTOCOL)])
def test_refused(server, reader, folder, case, error):
    if case == "token":
        (folder / "stream-api-token.txt").write_text("wrong", encoding="utf-8")
    else:
        server.protocol = 2
    snap = wait_for(reader, lambda s: s["error"])
    assert snap["error"] == error and snap["attached"] is False


def test_no_answer_is_only_a_problem_after_a_while(server, reader, folder, monkeypatch):
    (folder / "stream-api-token.txt").unlink()  # the game writes it when it starts the server
    monkeypatch.setattr(ls, "_FAILURES_BEFORE_ERROR", 10**9)
    assert reader.snapshot()["error"] is None
    time.sleep(0.1)
    assert reader.snapshot()["error"] is None
    monkeypatch.setattr(ls, "_FAILURES_BEFORE_ERROR", 2)
    assert wait_for(reader, lambda s: s["error"])["error"] == ls.ERROR_NO_ANSWER


def test_reconnects_after_a_drop(server, reader):
    wait_for(reader, lambda s: s["attached"])
    server.drop()
    wait_for(reader, lambda _s: len(server.hellos) >= 2)
    assert wait_for(reader, lambda s: s["attached"])["party"]


def test_close_ends_the_connection_and_forgets(server, reader):
    wait_for(reader, lambda s: s["attached"])
    thread = reader._thread
    reader.close()
    assert not thread.is_alive() and reader._topics == {} and reader._thread is None


def test_the_token_is_never_logged(server, reader, caplog):
    caplog.set_level("DEBUG")
    wait_for(reader, lambda s: s["attached"])
    reader.close()
    assert TOKEN not in caplog.text


def test_odd_messages_are_ignored(reader):
    stop, backoff = ls.StopSignal(), ls.Backoff()
    for text in ("", "[]", "nope", None, '{"type": "state"}', '{"type": "state", "state": {"topic": "game", "data": 5}}',
                 '{"type": "event", "event": 1}', '{"type": "list_entries", "entries": [1, {}]}', '{"type": "new"}'):
        reader._on_message(None, text, stop, backoff)
    assert reader._topics == {} and reader._connected is False
    topics = {"game": {"scene": "somewhere"}, "battle": {"active": True, "enemies": [1, {}]},
              "party": {"members": [1, {"slot": 9}, {"slot": 0, "weapon": 3, "statuses": "x", "accessory": None}]}}
    fields = reader._live_fields(topics, {}, [])
    assert len(fields["party"]) == 1 and fields["enemies"][0]["name"] == "?"


def test_every_documented_status_is_known():
    names = ("death near_death sleep poison sadness fury confusion silence haste slow stop frog mini slow_numb petrify "
             "regen barrier magic_barrier reflect dual shield death_sentence manipulated berserk peerless paralysis "
             "darkness dual_drain death_force resist lucky_girl imprisoned").split()
    masks = [ls.status_mask([name]) for name in names]
    assert len(names) == 32 and sum(masks) == 0xFFFFFFFF
    assert ls.status_mask(["brand_new"]) == 0 and ls.status_mask(None) == 0


@pytest.mark.parametrize("percent,units", [(0, 0), (50, 128), (99, 252), (100, 255), (250, 255), (None, 0), (-5, 0)])
def test_limit_units(percent, units):
    assert ls.limit_units(percent) == units


@pytest.mark.parametrize("platform,env,expected", [
    ("win32", {"APPDATA": "/appdata"}, "/appdata/lifestream"),
    ("win32", {}, None),
    ("linux", {"HOME": "/home/me"}, "/home/me/.config/lifestream"),
    ("linux", {"HOME": "/home/me", "XDG_CONFIG_HOME": "/cfg"}, "/cfg/lifestream"),
    ("darwin", {"HOME": "/Users/me"}, "/Users/me/Library/Application Support/lifestream"),
    ("linux", {}, None),
])
def test_settings_dir(monkeypatch, platform, env, expected):
    monkeypatch.undo()
    monkeypatch.setattr(sys, "platform", platform)
    for name in ("APPDATA", "HOME", "XDG_CONFIG_HOME"):
        monkeypatch.delenv(name, raising=False)
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    found = ls.settings_dir()
    assert (found.as_posix() if found else None) == expected
    assert ls.process_names() == (("lifestream.exe",) if platform == "win32" else ("lifestream",))


@pytest.mark.parametrize("prefs,expected", [
    ('{"stream_api": {"access": "ReadOnly", "port": 9000}}', (True, 9000)),
    ('{"stream_api": {"access": "Actions", "port": 0}}', (True, ls.DEFAULT_PORT)),
    ('{"stream_api": {"access": "Off"}}', (False, ls.DEFAULT_PORT)),
    ('{"music_volume": 5}', (False, ls.DEFAULT_PORT)),
    ("[]", (False, ls.DEFAULT_PORT)),
    ("broken", (False, ls.DEFAULT_PORT)),
])
def test_read_settings(folder, prefs, expected):
    folder.mkdir()
    (folder / "preferences.json").write_text(prefs, encoding="utf-8")
    assert ls.read_settings() == (*expected, "")
