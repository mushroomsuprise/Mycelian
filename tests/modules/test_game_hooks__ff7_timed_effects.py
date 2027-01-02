# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Timed Final Fantasy VII effects always end at the value from before the first one: when they overlap,
when the game closes and when Mycelian stops in between."""

from __future__ import annotations

import struct
import sys
import types
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from _ff7_fakes import SM_ADDR, FakeMemory, blank_savemap, ff7, standard_savemap  # noqa: E402

OVERRIDES, EFFECTS = ff7._FF7_CONNECTOR_OVERRIDES_PATH, ff7._FF7_TIMED_EFFECTS_PATH
SPEED_AT, ATB_AT = SM_ADDR + ff7.SAVE_OFF_BATTLE_SPEED, SM_ADDR + ff7.SAVE_OFF_GENERAL_CONFIG
FPS = (ff7.ADDR_FIELD_FPS, ff7.ADDR_BATTLE_FPS, ff7.ADDR_WORLD_FPS)
NOPS = (ff7.ADDR_FPS_NOP_INIT_1, ff7.ADDR_FPS_NOP_INIT_2, ff7.ADDR_FPS_NOP_INIT_3)
TITLE, FIELD, BATTLE, MENU = 0, 1, 2, 5


class Game(FakeMemory):
    """A running PC version. ``save`` is what a save file holds."""

    def __init__(self, module=FIELD, pid=70001):
        super().__init__()
        self.pid_ = pid
        self.module(module)
        for addr in FPS:
            self.put(addr, struct.pack("<d", 333333.0))
        for addr in NOPS:
            self.put(addr, b"\x01\x02\x03\x04\x05\x06")

    pid = property(lambda self: self.pid_)

    def module(self, number):
        self.put(ff7.ADDR_CURRENT_MODULE, bytes([number]))

    def save(self):
        return self.get(SM_ADDR, ff7.SAVEMAP_SIZE)

    def load(self, save):
        self.put(SM_ADDR, save)
        self.module(FIELD)

    def quit(self):
        self.attached = False
        self.fail_all_writes = self.fail_protect = True
        self.read = lambda addr, size: None

    def byte(self, addr):
        return self.get(addr, 1)[0]

    def word(self, addr):
        return struct.unpack("<H", self.get(addr, 2))[0]


def new_game(**changes):
    game = Game()
    save = standard_savemap()
    save[ff7.SAVE_OFF_BATTLE_SPEED] = 80
    save[ff7.SAVE_OFF_GENERAL_CONFIG] = 0x05
    game.load(bytes(save))
    game.put(ff7.ADDR_MENU_VISIBILITY, struct.pack("<H", 0x03FF))
    game.put(ff7.ADDR_MENU_LOCKS, struct.pack("<H", 0))
    return game


@pytest.fixture
def world(monkeypatch):
    """Database, clock and the connector actions of one computer; Mycelian and the game can restart on it."""
    import modules.database_manager as dbm
    import modules.template_config_parser as tcp

    store, state = {}, types.SimpleNamespace(now=1000.0, readable=True)
    monkeypatch.setattr(dbm.database_manager, "get_data_checked",
                        lambda path: (store.get(path), True) if state.readable else ({}, False))
    monkeypatch.setattr(dbm.database_manager, "get_data", lambda path: store.get(path) if state.readable else {})
    monkeypatch.setattr(dbm.database_manager, "set_data", lambda path, data: store.__setitem__(path, data))
    monkeypatch.setattr(tcp, "get_shared_parser", lambda: types.SimpleNamespace(load_config=lambda *a, **k: {"elements": []}))
    monkeypatch.setattr(ff7, "get_memory_backend", lambda: None)
    monkeypatch.setattr(ff7.time, "monotonic", lambda: state.now)
    monkeypatch.setattr(ff7.time, "time", lambda: 5_000_000.0 + state.now)
    monkeypatch.setattr(sys, "platform", "win32")
    return types.SimpleNamespace(store=store, state=state)


class Mycelian:
    """The hook with its worker loop: writes, due jobs, then a snapshot (``_HookWorker._loop``)."""

    def __init__(self, world, game, core=ff7.FF7Hook):
        self.world, self.queue = world, []
        self.hook = ff7.Ff7GameHook()
        self.hook.set_write_enqueue(lambda op, kw: self.queue.append((op, dict(kw))))
        self.core = core
        self.attach(game)

    def attach(self, game):
        self.game = game
        core = self.core(memory=game)
        core._mem = game
        core.snapshot = lambda: {"attached": self.game.attached, "current_module": self.game.byte(ff7.ADDR_CURRENT_MODULE)}
        self.hook._core = core
        self.run()

    def run(self, seconds=0.0):
        end = self.world.state.now + seconds
        while True:
            for _ in range(2):  # what a tick queued runs in the next one
                while self.queue:
                    self.hook.execute_operation(*self.queue.pop(0))
                self.hook.drain_timed_jobs(lambda op, kw: self.queue.append((op, dict(kw))))
                self.hook.tick()
            while self.queue:
                self.hook.execute_operation(*self.queue.pop(0))
            if self.world.state.now >= end:
                return
            self.world.state.now = min(end, self.world.state.now + 1.0)

    def do(self, op, seconds=0, **kwargs):
        ok, error, _out = self.hook.execute_operation(op, {**kwargs, "duration_sec": seconds})
        assert ok, error

    def stop(self):
        self.hook.close()


def speed_of(game):
    return [struct.unpack("<d", game.get(addr, 8))[0] for addr in FPS] + [game.get(addr, 6) for addr in NOPS]


CASES = {
    "battle speed": (lambda m, n, sec: m.do("set_battle_speed", sec, speed=str(n)), lambda g: g.byte(SPEED_AT)),
    "atb": (lambda m, n, sec: m.do("set_battle_atb_mode", sec, mode=("wait", "recommended")[n % 2]), lambda g: g.byte(ATB_AT)),
    "game speed": (lambda m, n, sec: m.do("set_game_speed", sec, speed=str(2 + n % 2)), speed_of),
    "row access": (lambda m, n, sec: m.do("set_menu_row_access", sec, menu_name="Item", access="block"),
                   lambda g: (g.word(ff7.ADDR_MENU_VISIBILITY), g.word(ff7.ADDR_MENU_LOCKS))),
    "row visibility": (lambda m, n, sec: m.do("set_menu_visibility", sec, menu_name="Item", enabled="0"),
                       lambda g: g.word(ff7.ADDR_MENU_VISIBILITY)),
    "row lock": (lambda m, n, sec: m.do("set_menu_lock", sec, menu_name=("Item", "Magic")[n % 2], locked="1"),
                 lambda g: g.word(ff7.ADDR_MENU_LOCKS)),
}
IN_THE_SAVE = [c for c in CASES if c != "game speed"]


@pytest.mark.parametrize("case", CASES)
@pytest.mark.parametrize("first,second,gap", [(30, 30, 10), (30, 5, 10), (10, 60, 5), (30, 30, 0)])
def test_overlapping_effects_end_at_the_first_value(world, case, first, second, gap):
    change, value = CASES[case]
    game = new_game()
    mycelian = Mycelian(world, game)
    before = value(game)
    change(mycelian, 1, first)
    mycelian.run(gap)
    change(mycelian, 2, second)
    changed = value(game)
    assert changed != before
    if case != "row lock":  # two different rows each have their own end
        mycelian.run(second - 1)
        assert value(game) == changed, "the first effect's end must not cut the second one short"
    mycelian.run(first + second)
    assert value(game) == before
    assert mycelian.hook._timed_jobs == [] and world.store[EFFECTS]["effects"] == []


def test_rows_end_on_their_own_and_leave_the_rest_of_the_word_alone(world):
    game = new_game()
    mycelian = Mycelian(world, game)
    mycelian.do("set_menu_lock", 30, menu_name="Item", locked="1")
    mycelian.do("set_menu_lock", 10, menu_name="Magic", locked="1")
    game.put(ff7.ADDR_MENU_LOCKS, struct.pack("<H", game.word(ff7.ADDR_MENU_LOCKS) | 1 << 9))  # the story locks Save
    mycelian.run(11)
    assert game.word(ff7.ADDR_MENU_LOCKS) == 1 | 1 << 9
    mycelian.run(20)
    assert game.word(ff7.ADDR_MENU_LOCKS) == 1 << 9


def test_a_menu_row_whose_second_half_failed_goes_back(world):
    game = new_game()
    mycelian = Mycelian(world, game)
    game.fail_write.add(ff7.ADDR_MENU_LOCKS)
    assert not mycelian.hook.execute_operation("set_menu_row_access", {"menu_name": "Item", "access": "block", "duration_sec": 10})[0]
    assert game.word(ff7.ADDR_MENU_VISIBILITY) == 0x03FE
    mycelian.run(11)
    assert game.word(ff7.ADDR_MENU_VISIBILITY) == 0x03FF


@pytest.mark.parametrize("case", CASES)
def test_a_change_without_an_end_takes_over(world, case):
    change, value = CASES[case]
    game = new_game()
    mycelian = Mycelian(world, game)
    change(mycelian, 2, 10)
    change(mycelian, 4, 0)
    lasting = value(game)
    mycelian.run(30)
    assert value(game) == lasting
    if not case.startswith("row"):
        change(mycelian, 5, 10)  # and a timed one on top goes back to it
        assert value(game) != lasting
        mycelian.run(11)
        assert value(game) == lasting


@pytest.mark.parametrize("case", CASES)
def test_stopping_mycelian_puts_everything_back(world, case):
    change, value = CASES[case]
    game = new_game()
    mycelian = Mycelian(world, game)
    before = value(game)
    change(mycelian, 1, 30)
    change(mycelian, 3, 30)
    mycelian.stop()
    assert value(game) == before and world.store[EFFECTS]["effects"] == []


@pytest.mark.parametrize("case", CASES)
@pytest.mark.parametrize("away", [5, 500])
def test_a_crash_of_mycelian_in_between(world, case, away):
    change, value = CASES[case]
    game = new_game()
    mycelian = Mycelian(world, game)
    before = value(game)
    change(mycelian, 1, 30)
    changed = value(game)
    world.state.now += away  # no stop(): it was killed, the game goes on
    again = Mycelian(world, game)
    again.run(1)
    assert value(game) == (changed if away < 30 else before)
    again.run(40)
    assert value(game) == before and world.store[EFFECTS]["effects"] == []


@pytest.mark.parametrize("case", IN_THE_SAVE)
@pytest.mark.parametrize("away", [5, 500])
@pytest.mark.parametrize("mycelian_restarts", [True, False])
def test_the_game_was_saved_and_closed_in_between(world, case, away, mycelian_restarts):
    change, value = CASES[case]
    game = new_game()
    mycelian = Mycelian(world, game)
    before = value(game)
    change(mycelian, 1, 30)
    changed, save = value(game), game.save()
    game.quit()
    mycelian.stop()
    world.state.now += away
    game = Game(module=TITLE, pid=70002)
    if mycelian_restarts:
        mycelian = Mycelian(world, game)
    else:
        mycelian.attach(game)
    mycelian.run(3)  # the title screen
    game.load(save)
    assert value(game) == changed
    mycelian.run(60)
    assert value(game) == before and world.store[EFFECTS]["effects"] == []


def test_another_save_keeps_its_own_values(world):
    game = new_game()
    mycelian = Mycelian(world, game)
    mycelian.do("set_battle_speed", 30, speed="1")
    other = bytearray(game.save())
    other[ff7.SAVE_OFF_BATTLE_SPEED] = 200
    game.quit()
    mycelian.stop()
    world.state.now += 500
    game = Game(module=TITLE, pid=70002)
    mycelian.attach(game)
    game.load(bytes(other))
    mycelian.run(60)
    assert game.byte(SPEED_AT) == 200 and world.store[EFFECTS]["effects"] == []


def test_game_speed_of_a_closed_game_is_not_written_into_the_next(world):
    game = new_game()
    mycelian = Mycelian(world, game)
    mycelian.do("set_game_speed", 30, speed="2")
    game.quit()
    world.state.now += 500  # Mycelian was closed hard too
    game = new_game()
    game.pid_ = 70002
    normal = speed_of(game)
    mycelian = Mycelian(world, game)
    mycelian.run(5)
    assert speed_of(game) == normal and game.protect_writes == [] and world.store[EFFECTS]["effects"] == []


def test_a_lasting_change_under_a_timed_one_survives_a_restart(world):
    game = new_game()
    normal = speed_of(game)
    mycelian = Mycelian(world, game)
    mycelian.do("set_game_speed", 0, speed="2")
    twice = speed_of(game)
    mycelian.do("set_game_speed", 30, speed="4")
    mycelian.do("set_game_speed", 30, speed="3")
    game.quit()
    mycelian.stop()
    for away in (5, 500):
        world.state.now += away
        game = new_game()
        game.pid_ += away
        assert speed_of(game) == normal
        mycelian = Mycelian(world, game)
        mycelian.run(40)
        assert speed_of(game) == twice
    entries = world.store[OVERRIDES]["entries"]
    assert [(e["kwargs"]["speed"], e["expires_at_ms"]) for e in entries] == [("2", None)]


def test_an_effect_that_ends_on_the_title_screen_waits_for_the_save(world):
    game = new_game()
    mycelian = Mycelian(world, game)
    mycelian.do("set_battle_speed", 10, speed="1")
    save = game.save()
    game.module(TITLE)  # game over
    mycelian.run(20)
    game.load(save)
    mycelian.run(1)
    assert game.byte(SPEED_AT) == 80


def test_an_effect_ends_while_the_menu_is_open(world):
    game = new_game()
    mycelian = Mycelian(world, game)
    mycelian.do("set_menu_lock", 10, menu_name="Save", locked="1")
    game.module(MENU)
    mycelian.run(11)
    assert game.word(ff7.ADDR_MENU_LOCKS) == 0


def test_an_effect_asked_for_on_the_title_screen_ends_at_the_saves_value(world):
    save = new_game().save()
    game = Game(module=TITLE)
    game.put(SM_ADDR, blank_savemap())
    mycelian = Mycelian(world, game)
    mycelian.do("set_battle_speed", 30, speed="1")
    mycelian.run(5)
    game.load(save)
    mycelian.run(1)
    assert game.byte(SPEED_AT) != 80
    mycelian.run(40)
    assert game.byte(SPEED_AT) == 80


def test_a_value_that_cannot_be_put_back_is_tried_again(world):
    game = new_game()
    mycelian = Mycelian(world, game)
    mycelian.do("set_battle_speed", 10, speed="1")
    game.fail_write.add(SPEED_AT)
    mycelian.run(20)
    game.fail_write.clear()
    mycelian.run(6)
    assert game.byte(SPEED_AT) == 80


def test_a_player_who_changes_the_setting_keeps_it(world):
    game = new_game()
    mycelian = Mycelian(world, game)
    mycelian.do("set_battle_speed", 10, speed="1")
    game.put(SPEED_AT, b"\x21")
    mycelian.run(20)
    assert game.byte(SPEED_AT) == 0x21 and world.store[EFFECTS]["effects"] == []


def test_effects_that_could_not_be_read_are_not_overwritten(world):
    game = new_game()
    mycelian = Mycelian(world, game)
    mycelian.do("set_battle_speed", 30, speed="1")
    stored = world.store[EFFECTS]
    world.state.now += 500
    world.state.readable = False
    again = Mycelian(world, game)
    again.do("set_menu_lock", 5, menu_name="Item", locked="1")
    again.run(6)
    assert world.store[EFFECTS] is stored
    world.state.readable = True
    again.run(40)
    assert game.byte(SPEED_AT) == 80 and world.store[EFFECTS]["effects"] == []


@pytest.mark.parametrize("effects", ["x", [None, 5], [{"edition": "pc"}], [
    {"edition": "pc", "key": "game_speed", "op": "restore_game_speed", "kwargs": {}, "before": "x", "process": "?"},
    {"edition": "pc", "key": "battle_speed", "op": "restore_game_speed", "kwargs": {}},
    {"edition": "pc_2026", "key": "battle_speed", "op": "restore_battle_speed", "kwargs": {"prev_byte": 1}, "written": 80},
]])
def test_stored_effects_that_make_no_sense_change_nothing(world, effects):
    world.store[EFFECTS] = {"version": 1, "effects": effects}
    game = new_game()
    Mycelian(world, game).run(5)
    assert game.byte(SPEED_AT) == 80 and game.writes == [] and game.protect_writes == []


# --------------------------------------------------------------------------- infinite items


def items(game):
    return game.get(ff7.ADDR_BATTLE_PARTY_ITEMS, 3)


def test_infinite_items_overlap_and_end(world):
    game = new_game()
    game.put(ff7.ADDR_BATTLE_PARTY_ITEMS, b"\x05\x00\x03")
    mycelian = Mycelian(world, game)
    mycelian.do("set_infinite_items", 30, enabled="1")
    game.put(ff7.ADDR_BATTLE_PARTY_ITEMS, b"\x05\x00\x63")  # topped up
    mycelian.run(10)
    mycelian.do("set_infinite_items", 30, enabled="1")
    mycelian.run(25)
    assert mycelian.hook._core._infinite_items_active
    mycelian.run(10)
    assert items(game) == b"\x05\x00\x03" and not mycelian.hook._core._infinite_items_active


def test_infinite_items_without_an_end_outlast_a_timed_one(world):
    mycelian = Mycelian(world, new_game())
    mycelian.do("set_infinite_items", 0, enabled="1")
    mycelian.do("set_infinite_items", 10, enabled="1")
    mycelian.run(20)
    assert mycelian.hook._core._infinite_items_active
    assert [e["expires_at_ms"] for e in world.store[OVERRIDES]["entries"]] == [None]


SLOTS = ff7.BATTLE_PARTY_ITEMS_NUM_SLOTS


def bag(*slots):
    """The battle items: (item ID, amount) per slot, the rest empty."""
    out = b"".join(struct.pack("<HB3x", *s) for s in slots)
    return out + b"\xff\xff\x00\x00\x00\x00" * (SLOTS - len(slots))


@pytest.mark.parametrize("away", [5, 500])
def test_infinite_items_end_after_a_crash_of_mycelian(world, away):
    game = new_game()
    game.put(ff7.ADDR_BATTLE_PARTY_ITEMS, bag((5, 3), (6, 20), (7, 1)))
    Mycelian(world, game).do("set_infinite_items", 30, enabled="1")
    # Filled up, then: one used, a slot used up that now holds something else, and a new item won.
    now = bag((5, 98), (9, 99), (7, 99), (8, 2))
    game.put(ff7.ADDR_BATTLE_PARTY_ITEMS, now)
    world.state.now += away  # no stop(): it was killed, the game goes on
    again = Mycelian(world, game)
    again.run(1)
    if away < 30:
        assert game.get(ff7.ADDR_BATTLE_PARTY_ITEMS, len(now)) == now and again.hook._core._infinite_items_active
    again.run(60)
    assert game.get(ff7.ADDR_BATTLE_PARTY_ITEMS, len(now)) == bag((5, 3), (9, 99), (7, 1), (8, 2))
    assert not again.hook._core._infinite_items_active and world.store[EFFECTS]["effects"] == []


def test_infinite_items_of_a_closed_game_are_not_written_into_the_next(world):
    game = new_game()
    game.put(ff7.ADDR_BATTLE_PARTY_ITEMS, bag((5, 3)))
    Mycelian(world, game).do("set_infinite_items", 30, enabled="1")
    world.store.pop(OVERRIDES, None)
    world.state.now += 5
    other = Game(pid=70002)
    other.put(ff7.ADDR_BATTLE_PARTY_ITEMS, bag((5, 99)))
    Mycelian(world, other).run(60)
    assert other.get(ff7.ADDR_BATTLE_PARTY_ITEMS, 6) == bag((5, 99))[:6]


@pytest.mark.parametrize("before", ["zz", "0500", None])
def test_damaged_infinite_items_change_nothing(world, before):
    game = new_game()
    game.put(ff7.ADDR_BATTLE_PARTY_ITEMS, bag((5, 3)))
    Mycelian(world, game).do("set_infinite_items", 30, enabled="1")
    world.store.pop(OVERRIDES, None)
    world.store[EFFECTS]["effects"][0]["before"] = before
    game.put(ff7.ADDR_BATTLE_PARTY_ITEMS, bag((5, 99)))
    Mycelian(world, game).run(60)
    assert game.get(ff7.ADDR_BATTLE_PARTY_ITEMS, 6) == bag((5, 99))[:6]


def test_infinite_items_are_off_after_the_game_closed(world):
    game = new_game()
    mycelian = Mycelian(world, game)
    mycelian.do("set_infinite_items", 30, enabled="1")
    game.quit()
    core = mycelian.hook._core
    core.close()
    assert not core._infinite_items_active and core._infinite_items_backup is None and core.running_effects() == {}


# --------------------------------------------------------------------------- the 2026 version


def frames(game):
    return [round(struct.unpack("<d", game.get(a, 8))[0]) for a in FPS]


def game_2026(pid=70001):
    game = new_game()
    game.pid_ = pid
    game.put(ff7.ADDR_ENGINE_OBJ_PTR, struct.pack("<I", 0x1000000))
    game.put(0x1000030, struct.pack("<d", 1e7))
    for addr, value in zip(FPS, (1e7 / 30 - 10000, 1e7 / 15, 1e7 / 30)):
        game.put(addr, struct.pack("<d", value))
    return game


@pytest.mark.parametrize("lasting", [None, "2"])
def test_2026_game_speed_overlap_stop_and_crash(world, lasting):
    game = game_2026()
    mycelian = Mycelian(world, game, ff7.FF7Hook2026)
    if lasting:
        mycelian.do("set_game_speed", 0, speed=lasting)
    before = frames(game)
    for end in ("time", "stop", "crash"):
        mycelian.do("set_game_speed", 30, speed="4")
        mycelian.run(5)
        mycelian.do("set_game_speed", 20, speed="3")
        mycelian.run(18)
        assert frames(game) != before
        if end == "time":
            mycelian.run(5)
        elif end == "stop":
            mycelian.stop()
            assert frames(game) == before
            world.state.now += 60
        else:
            world.state.now += 60
        if end != "time":
            mycelian = Mycelian(world, game, ff7.FF7Hook2026)
            mycelian.run(1)
        assert frames(game) == before, end
