# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Tests for modules/game_hooks/memory/translated.py: the 2026 release's page table, read from outside."""

from __future__ import annotations

import struct
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
for _path in (str(ROOT), str(Path(__file__).resolve().parent)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

from _ff7_fakes import FakeMemory, battle_actor, standard_savemap  # noqa: E402
from modules.game_hooks import ff7_hook as ff7  # noqa: E402
from modules.game_hooks.memory import translated as tr  # noqa: E402

NAMES = ("ffvii.exe",)
BASE = 0x7FF701780000
# The lookup function as the first Steam and GOG builds have it, at BASE + 0x3F0A0.
RESOLVER = bytes.fromhex(
    "85C9750333C0C38BC1488D15609F6F018BC948C1E90C488B14CA4885D2740925FF0F00004803C2C3488D05319C6F01C3"
)
TABLE, UNMAPPED = 0x1739010, 0x1738D00


class Process:
    """FFVII.exe from outside: the program image plus one heap block for each page of the old memory."""

    def __init__(self, resolver_at=0x3F0A0, image=0x200000):
        self.blocks = {}
        self.pid_now = 11
        self.attached = False
        self.fail = None
        self.closed = 0
        header = bytearray(0x1000)
        header[:2] = b"MZ"
        struct.pack_into("<I", header, 0x3C, 0x100)
        header[0x100:0x104] = b"PE\0\0"
        struct.pack_into("<I", header, 0x150, image)
        self.image = bytearray(image)
        self.image[:0x1000] = header
        if resolver_at is not None:
            code = bytearray(RESOLVER)
            struct.pack_into("<i", code, 12, TABLE - resolver_at - 16)
            struct.pack_into("<i", code, 43, UNMAPPED - resolver_at - 47)
            self.image[resolver_at:resolver_at + len(code)] = code
        self.pages = {}
        self.locked = set()

    pid = property(lambda self: self.pid_now if self.attached else None)
    handle = property(lambda self: 3)
    module_base = property(lambda self: BASE)

    def is_available(self):
        return True

    def is_attached(self):
        return self.attached

    def is_process_running(self, names):
        return names == NAMES

    def ensure_attached(self, names, *, canon_image_base=0x400000):
        assert names == NAMES
        self.attached = self.fail is None
        return self.fail is None, self.fail

    def close(self):
        self.closed += 1
        self.attached = False

    def put(self, addr, data):
        for i, byte in enumerate(bytes(data)):
            page = (addr + i) >> 12
            block = self.pages.setdefault(page, bytearray(0x1000))
            block[(addr + i) & 0xFFF] = byte

    @staticmethod
    def host(page):
        return 0x1D000000010 + page * 0x5000  # neither next to each other nor on a page boundary

    def read(self, addr, size):
        if BASE + TABLE <= addr < BASE + TABLE + (8 << 20):
            page = (addr - BASE - TABLE) // 8
            return struct.pack("<Q", self.host(page) if page in self.pages else BASE + UNMAPPED)
        if BASE <= addr and addr + size <= BASE + len(self.image):
            return bytes(self.image[addr - BASE:addr - BASE + size])
        page, offset = divmod(addr - self.host(0), 0x5000)
        if page in self.pages and offset + size <= 0x1000:
            return bytes(self.pages[page][offset:offset + size])
        return None

    def write(self, addr, data):
        page, offset = divmod(addr - self.host(0), 0x5000)
        assert page in self.pages and offset + len(data) <= 0x1000, "wrote outside the old memory"
        if page in self.locked:
            return False
        self.pages[page][offset:offset + len(data)] = data
        return True

    def protect_write(self, *a, **k):
        raise AssertionError("nothing in the 2026 release needs this")

    run_remote_shellcode = protect_write


@pytest.fixture
def clock(monkeypatch):
    now = {"t": 1000.0}
    monkeypatch.setattr(tr.time, "monotonic", lambda: now["t"])
    return now


def attached(process):
    process.put(ff7.ADDR_CURRENT_MODULE, b"\x01")
    mem = tr.TranslatedProcessMemory(process, ff7.ADDR_CURRENT_MODULE)
    assert mem.ensure_attached(NAMES) == (True, None)
    return mem


def test_known_build(clock):
    process = Process()
    assert bytes(process.image[0x3F0A0:0x3F0A0 + 48]) == RESOLVER
    mem = attached(process)
    assert mem.is_attached() and mem.pid == 11 and mem.module_base == 0x400000
    assert mem.rebase(0xDBFD38) == 0xDBFD38 and mem.is_available() and mem.is_process_running(NAMES)
    assert mem.handle == 3


def test_read_across_pages(clock):
    process = Process()
    data = bytes(range(256)) * 40
    process.put(0xDBFD38, data)
    mem = attached(process)
    assert mem.read(0xDBFD38, len(data)) == data
    assert mem.read(0xDBFFFE, 4) == data[0x2C6:0x2CA]


def test_unmapped_and_odd_addresses(clock):
    mem = attached(Process())
    for addr, size in ((0x500000, 4), (0, 4), (-5, 4), (ff7.ADDR_CURRENT_MODULE, 0), (0xFFFFFFFF, 8),
                       (ff7.ADDR_CURRENT_MODULE, 0x1000)):
        assert mem.read(addr, size) is None


def test_moved_function_is_found(clock):
    """A game update moves the function: here across the border of two blocks that are read at once."""
    process = Process(resolver_at=0x100000 - 20)
    process.put(0xDBFD38, b"save")
    assert attached(process).read(0xDBFD38, 4) == b"save"


def test_a_block_that_cannot_be_read_whole(clock):
    process = Process(resolver_at=0x150000)
    whole = process.read
    process.read = lambda addr, size: None if addr <= BASE + 0x1FF000 < addr + size else whole(addr, size)
    assert attached(process).is_attached()


def test_game_still_loading_then_ready(clock):
    process = Process()
    mem = tr.TranslatedProcessMemory(process, ff7.ADDR_CURRENT_MODULE)
    assert mem.ensure_attached(NAMES) == (False, tr.NOT_READY)
    assert not mem.is_attached() and mem.read(0xDBFD38, 4) is None and mem.module_base is None
    process.put(ff7.ADDR_CURRENT_MODULE, b"\x00")
    assert mem.ensure_attached(NAMES) == (True, None)


def test_unknown_build_says_so_after_a_while(clock):
    process = Process(resolver_at=None)
    scans = []
    whole = process.read
    process.read = lambda addr, size: scans.append(1) if size == 0x100000 else whole(addr, size)
    mem = tr.TranslatedProcessMemory(process, ff7.ADDR_CURRENT_MODULE)
    assert mem.ensure_attached(NAMES)[1] == tr.NOT_READY and len(scans) == 2
    clock["t"] += 1
    assert mem.ensure_attached(NAMES)[1] == tr.NOT_READY and len(scans) == 2  # not on every tick
    clock["t"] += 60
    assert mem.ensure_attached(NAMES)[1] == tr.UNKNOWN_BUILD and len(scans) == 4
    clock["t"] += 10
    assert mem.ensure_attached(NAMES)[1] == tr.UNKNOWN_BUILD and len(scans) == 4


@pytest.mark.parametrize("break_it", [
    lambda image: image.__setitem__(slice(0, 2), b"XX"),
    lambda image: struct.pack_into("<I", image, 0x3C, 0xFFF),
    lambda image: image.__setitem__(slice(0x100, 0x104), b"nope"),
])
def test_no_program_header(clock, break_it):
    process = Process(resolver_at=0x150000)
    break_it(process.image)
    process.put(ff7.ADDR_CURRENT_MODULE, b"\x01")
    assert tr.TranslatedProcessMemory(process, ff7.ADDR_CURRENT_MODULE).ensure_attached(NAMES)[0] is False


def test_process_gone_or_another_one(clock):
    process = Process()
    mem = attached(process)
    process.fail = "Process not found"
    assert mem.ensure_attached(NAMES) == (False, "Process not found") and not mem.is_attached()
    process.fail = None
    assert mem.attach(NAMES) == (True, None) and process.closed == 1
    process.pid_now = 12
    process.attached = False  # the backend attaches again by itself
    process.pages.clear()
    assert mem.ensure_attached(NAMES) == (False, tr.NOT_READY)
    mem.close()
    assert process.closed == 2 and mem.pid is None


def test_write_across_pages(clock):
    process = Process()
    process.put(0xDBF000, bytes(0x2000))
    mem = attached(process)
    assert mem.write(0xDBFFFE, b"save") and mem.read(0xDBFFFC, 8) == b"\0\0save\0\0"
    assert mem.protect_write(0xDBF000, b"xy", flush_icache=False, page_protect=4) and mem.read(0xDBF000, 3) == b"xy\0"


def test_a_write_that_cannot_be_done(clock):
    process = Process()
    process.put(0xDBF000, bytes(0x1000))  # the next page isn't there
    process.put(0x41B000, bytes(0x1000))
    mem = tr.TranslatedProcessMemory(process, ff7.ADDR_CURRENT_MODULE)
    assert mem.write(0xDBF000, b"x") is False  # not attached yet
    mem = attached(process)
    assert mem.write(0xDBFFFE, b"save") is False and mem.read(0xDBFFFE, 2) == b"\0\0"  # not by halves
    for addr, data in ((0x41B965, b"\x90"), (0, b"x"), (0xDBF000, b""), (0xFFFFFFFF, b"xy")):
        assert mem.write(addr, data) is False
    assert mem.read(0x41B965, 1) == b"\0"
    process.locked.add(0xDBF)
    assert mem.write(0xDBF000, b"x") is False


def test_no_calls_into_the_game(clock):
    assert attached(Process()).run_remote_shellcode(b"\xc3", "x") is False


def test_both_pc_versions_give_the_same_snapshot(clock):
    """The same game state, once at its old place and once behind the 2026 release's page table."""
    old, process = FakeMemory(), Process()
    guest = FakeMemory()
    guest.put(ff7.ADDR_SAVEMAP_BASE, standard_savemap())
    guest.put(ff7.ADDR_PARTY_MEMBER_IDS, bytes([0, 1, 2]))
    guest.put(ff7.ADDR_CURRENT_MODULE, b"\x02")
    guest.put(ff7.ADDR_MENU_COLOR_DISPLAY_BASE, bytes([120, 40, 10, 0x80] * 4))
    guest.put(ff7.ADDR_ENEMY_OBJ_BASE, b"\x00")
    for i in range(1, 6):
        guest.put(ff7.ADDR_ENEMY_OBJ_BASE + i * ff7.ENEMY_OBJ_STRIDE, b"\xff")
    guest.put(ff7.ADDR_ENEMY_DATA_BASE, ff7._encode_ff7_name("Reno", 24))
    guest.put(ff7.ADDR_BATTLE_ATB_BASE + 2, b"\xff\x7f")
    for slot in (0, 1, 2, 4):
        battle_actor(guest, slot, hp=50 + slot, status=8)
    for start, size in ((ff7.ADDR_BATTLE_OBJ_PTR & ~0xFFF, 0x20000), (ff7.ADDR_MENU_COLOR_DISPLAY_BASE & ~0xFFF, 0x1000),
                        (ff7.ADDR_CURRENT_MODULE & ~0xFFF, 0x1000), (ff7.ADDR_SAVEMAP_BASE & ~0xFFF, 0x3000)):
        data = guest.get(start, size)
        old.put(start, data)
        process.put(start, data)
    before = ff7.FF7Hook(memory=old).snapshot()
    now = ff7.FF7Hook2026(memory=process).snapshot()
    assert now["attached"] and now["battle"] and now["enemies"][0]["name"] == "Reno" and now["menu_theme"]
    assert now["party"][0]["atb"] == pytest.approx(0.5, abs=0.001)
    for snap in (before, now):
        for key in ("debug", "edition", "edition_name"):
            snap.pop(key)
    assert now == before
