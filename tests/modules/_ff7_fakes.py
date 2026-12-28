# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Shared fake game memory for the modules/game_hooks/ff7_hook.py tests (not a test file itself)."""

from __future__ import annotations

import struct
import sys
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import pytest

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from modules.game_hooks import ff7_hook as ff7  # noqa: E402

BASE = ff7.CANON_IMAGE_BASE  # module base == canonical base, so _rebase is the identity


class FakeMemory:
    """ProcessMemory stand-in: sparse byte store with failure switches and call logs."""

    def __init__(self) -> None:
        self.mem: Dict[int, int] = {}
        self.available = True
        self.attached = True
        self.attach_result: Tuple[bool, Optional[str]] = (True, None)
        self.fail_read: set = set()
        self.fail_write: set = set()
        self.fail_all_writes = False
        self.fail_protect = False
        self.protect_stores = True
        self.writes: List[Tuple[int, bytes]] = []
        self.protect_writes: List[Tuple[int, bytes, bool, int]] = []
        self.shellcode: List[Tuple[bytes, str]] = []
        self.shellcode_ok = True
        self.attach_calls: List = []
        self.closed = 0

    pid = property(lambda self: 4242)
    handle = property(lambda self: 7)
    module_base = property(lambda self: BASE)

    def is_available(self):
        return self.available

    def is_attached(self):
        return self.attached

    def attach(self, names, *, canon_image_base=BASE):
        self.attach_calls.append(("attach", names, canon_image_base))
        return self.attach_result

    def ensure_attached(self, names, *, canon_image_base=BASE):
        self.attach_calls.append(("ensure", names, canon_image_base))
        return self.attach_result

    def close(self):
        self.closed += 1

    def read(self, addr, size):
        if addr in self.fail_read:
            return None
        return bytes(self.mem.get(addr + i, 0) for i in range(size))

    def write(self, addr, data):
        if self.fail_all_writes or addr in self.fail_write:
            return False
        self.writes.append((addr, bytes(data)))
        self.put(addr, data)
        return True

    def protect_write(self, addr, data, *, flush_icache=True, page_protect=0x40):
        self.protect_writes.append((addr, bytes(data), flush_icache, page_protect))
        if self.fail_protect:
            return False
        if self.protect_stores:
            self.put(addr, data)
        return True

    def run_remote_shellcode(self, sc, label):
        self.shellcode.append((bytes(sc), label))
        return self.shellcode_ok

    def put(self, addr, data):
        for i, b in enumerate(bytes(data)):
            self.mem[addr + i] = b

    def get(self, addr, n):
        return bytes(self.mem.get(addr + i, 0) for i in range(n))

SM_ADDR = ff7.ADDR_SAVEMAP_BASE


def blank_savemap() -> bytearray:
    sm = bytearray(ff7.SAVEMAP_SIZE)
    sm[ff7.SAVE_OFF_INV_ITEMS: ff7.SAVE_OFF_INV_ITEMS + ff7.INV_ITEM_SLOTS * 2] = b"\xff" * (ff7.INV_ITEM_SLOTS * 2)
    sm[ff7.SAVE_OFF_INV_MATERIA: ff7.SAVE_OFF_INV_MATERIA + ff7.INV_MATERIA_SLOTS * 4] = b"\xff" * (ff7.INV_MATERIA_SLOTS * 4)
    for off in ff7._CHAR_BLOCK:
        sm[off + 0x40: off + 0x80] = b"\xff" * 0x40
        sm[off + ff7.REC_OFF_ACCESSORY] = 0xFF
        sm[off + ff7.REC_OFF_ROW] = ff7.ROW_ORDER_FRONT
    sm[ff7.SAVE_OFF_PARTY_SLOTS: ff7.SAVE_OFF_PARTY_SLOTS + 3] = b"\xff\xff\xff"
    sm[ff7.SAVE_OFF_GIL: ff7.SAVE_OFF_GIL + 4] = struct.pack("<I", 1000)
    return sm


def put_char(sm, cid, *, name="Cloud", level=7, hp=100, max_hp=200, mp=10, max_mp=20, limit=50, weapon=0, armor=0,
             acc=0xFF, field_status=0, row=ff7.ROW_ORDER_FRONT):
    off = ff7._CHAR_BLOCK[cid]
    sm[off + ff7.REC_OFF_LEVEL] = level
    sm[off + 0x0F] = limit
    sm[off + ff7.REC_OFF_NAME: off + ff7.REC_OFF_NAME + 12] = ff7._encode_ff7_name(name)
    struct.pack_into("<H", sm, off + ff7.REC_OFF_HP, hp)
    struct.pack_into("<H", sm, off + ff7.REC_OFF_MAX_HP, max_hp)
    struct.pack_into("<H", sm, off + ff7.REC_OFF_MP, mp)
    struct.pack_into("<H", sm, off + ff7.REC_OFF_MAX_MP, max_mp)
    sm[off + ff7.REC_OFF_WEAPON] = weapon
    sm[off + ff7.REC_OFF_ARMOR] = armor
    sm[off + ff7.REC_OFF_ACCESSORY] = acc
    sm[off + ff7.REC_OFF_FIELD_STATUS] = field_status
    sm[off + ff7.REC_OFF_ROW] = row
    return off


def standard_savemap() -> bytearray:
    sm = blank_savemap()
    put_char(sm, 0, name="Cloud", level=10)
    put_char(sm, 1, name="Barret", level=12, row=ff7.ROW_ORDER_BACK, field_status=0x10)
    put_char(sm, 2, name="Tifa", level=11, max_hp=0, max_mp=0, hp=80, mp=5)
    sm[ff7.SAVE_OFF_PARTY_SLOTS: ff7.SAVE_OFF_PARTY_SLOTS + 3] = bytes([0, 1, 2])
    return sm


@pytest.fixture
def mem():
    return FakeMemory()


@pytest.fixture
def hook(mem):
    return ff7.FF7Hook(memory=mem)


@pytest.fixture
def loaded(mem, hook):
    """Hook with the standard savemap in fake memory."""
    sm = standard_savemap()
    mem.put(SM_ADDR, sm)
    return sm


def battle_actor(mem, slot, *, status=0, hp=100, max_hp=200, mp=10, max_mp=20, level=0, flags=0, back=False):
    raw = bytearray(ff7.BATTLE_ACTOR_STRIDE)
    struct.pack_into("<I", raw, 0, status)
    raw[4] = 0x40 if back else 0
    raw[5] = flags
    struct.pack_into("<i", raw, ff7.BATTLE_OFF_HP, hp)
    struct.pack_into("<i", raw, ff7.BATTLE_OFF_MAX_HP, max_hp)
    struct.pack_into("<h", raw, ff7.BATTLE_OFF_MP, mp)
    struct.pack_into("<h", raw, ff7.BATTLE_OFF_MAX_MP, max_mp)
    raw[0x24] = level
    mem.put(ff7.ADDR_BATTLE_CHAR_BASE + slot * ff7.BATTLE_ACTOR_STRIDE, raw)
