# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Memory of the 2026 PC release of FF7 (``FFVII.exe``), at the addresses of the older version.

That release is the old 32-bit game translated to 64-bit code. It keeps the old addresses and
looks each one up in a page table of its own: entry ``address >> 12`` holds the real address of
that 4 KB page. :class:`TranslatedProcessMemory` does the same lookup from outside, so the
addresses in ``ff7_hook.py`` work for both versions.

Where the table is depends on the build. The lookup function names it, so this finds that
function: first where the first builds have it, then anywhere in the program.

Its data can be changed like that too. Its code can't: the old code is not what runs, and the new
code keeps its registers in shared memory, so a call from another thread would disturb the running
game. Both are refused; ``FF7Hook2026`` does the work of the few functions the older version calls.
"""

from __future__ import annotations

import logging
import re
import struct
import time
from typing import List, Optional, Tuple

from .base import ProcessMemory

logger = logging.getLogger(__name__)

PAGE_SIZE = 0x1000
_DATA_START = 0x007BA000  # below it: the old code and constants
_FIRST_RESOLVER_OFFSET = 0x3F0A0
_SCAN_CHUNK = 0x100000
_SCAN_LIMIT = 0x8000000
_SCAN_EVERY_S = 5.0
_SCAN_EVERY_LATER_S = 60.0
# The game unpacks itself and loads for a while before the table can be read.
_GIVE_UP_AFTER_S = 60.0

# test ecx,ecx / jne / xor eax,eax / ret / mov eax,ecx / lea rdx,[TABLE] / mov ecx,ecx / shr rcx,12 /
# mov rcx,[rdx+rcx*8] / test rcx,rcx / je / and eax,0FFFh / add rax,rcx / ret / lea rax,[UNMAPPED] / ret
_RESOLVER = re.compile(
    re.escape(bytes.fromhex("85C9750333C0C38BC1488D15"))
    + rb"(?P<table>.{4})"
    + re.escape(bytes.fromhex("8BC948C1E90C488B14CA4885D2740925FF0F00004803C2C3488D05"))
    + rb"(?P<unmapped>.{4})\xC3",
    re.DOTALL,
)
_RESOLVER_SIZE = 48

NOT_READY = "Not attached: the game is still loading"
UNKNOWN_BUILD = "Mycelian can't read this version of Final Fantasy VII yet. Check for a Mycelian update"


class TranslatedProcessMemory:
    """Wraps the memory backend of this system; ``probe_addr`` must be readable once the game runs."""

    def __init__(self, inner: ProcessMemory, probe_addr: int) -> None:
        self._inner = inner
        self._probe_addr = probe_addr
        self._canon_base = 0x00400000
        self._reset()

    def _reset(self) -> None:
        self._table = 0
        self._unmapped = 0
        self._waiting_since: Optional[float] = None
        self._next_scan = 0.0

    @property
    def pid(self) -> Optional[int]:
        return self._inner.pid

    @property
    def handle(self) -> Optional[int]:
        return self._inner.handle

    @property
    def module_base(self) -> Optional[int]:
        """The old version's base: the page table takes the old addresses as they are."""
        return self._canon_base if self.is_attached() else None

    def is_available(self) -> bool:
        return self._inner.is_available()

    def is_attached(self) -> bool:
        return bool(self._table) and self._inner.is_attached()

    def is_process_running(self, process_names: Tuple[str, ...]) -> bool:
        return self._inner.is_process_running(process_names)

    def attach(
        self, process_names: Tuple[str, ...], *, canon_image_base: int = 0x00400000
    ) -> Tuple[bool, Optional[str]]:
        self.close()
        return self.ensure_attached(process_names, canon_image_base=canon_image_base)

    def ensure_attached(
        self, process_names: Tuple[str, ...], *, canon_image_base: int = 0x00400000
    ) -> Tuple[bool, Optional[str]]:
        self._canon_base = canon_image_base
        before = self._inner.pid
        ok, err = self._inner.ensure_attached(process_names, canon_image_base=canon_image_base)
        if not ok:
            self._reset()
            return ok, err
        if self._inner.pid != before:
            self._reset()
        if self._table:
            return True, None
        now = time.monotonic()
        if self._waiting_since is None:
            self._waiting_since = now
        if self._find_table(now):
            return True, None
        return False, NOT_READY if now - self._waiting_since < _GIVE_UP_AFTER_S else UNKNOWN_BUILD

    def close(self) -> None:
        self._inner.close()
        self._reset()

    # -- the page table -------------------------------------------------------------------

    def _find_table(self, now: float) -> bool:
        base = int(self._inner.module_base or 0)
        code = self._inner.read(base + _FIRST_RESOLVER_OFFSET, _RESOLVER_SIZE)
        if code and self._use_resolver(base + _FIRST_RESOLVER_OFFSET, _RESOLVER.match(code)):
            return True
        if now < self._next_scan:
            return False
        waited = now - (self._waiting_since if self._waiting_since is not None else now)
        self._next_scan = now + (_SCAN_EVERY_S if waited < _GIVE_UP_AFTER_S else _SCAN_EVERY_LATER_S)
        tail = b""
        for offset in range(0, min(self._image_size(base), _SCAN_LIMIT), _SCAN_CHUNK):
            chunk = self._inner.read(base + offset, _SCAN_CHUNK)
            if chunk is None:
                # A part of it can't be read: go page by page.
                chunk = b"".join(
                    self._inner.read(base + offset + page, PAGE_SIZE) or bytes(PAGE_SIZE)
                    for page in range(0, _SCAN_CHUNK, PAGE_SIZE)
                )
            data = tail + chunk
            for match in _RESOLVER.finditer(data):
                if self._use_resolver(base + offset - len(tail) + match.start(), match):
                    return True
            tail = data[-(_RESOLVER_SIZE - 1):]
        return False

    def _image_size(self, base: int) -> int:
        header = self._inner.read(base, PAGE_SIZE)
        if not header or header[:2] != b"MZ":
            return 0
        pe = struct.unpack_from("<I", header, 0x3C)[0]
        if pe + 0x54 > len(header) or header[pe:pe + 4] != b"PE\0\0":
            return 0
        return int(struct.unpack_from("<I", header, pe + 0x50)[0])

    def _use_resolver(self, address: int, match: Optional["re.Match[bytes]"]) -> bool:
        """Take the table this function names, if the game's state can be read through it."""
        if match is None:
            return False
        start = match.start()
        # Offsets in x64 code count from the end of the instruction they are part of.
        table, unmapped = (
            address + match.end(name) - start + struct.unpack("<i", match[name])[0] for name in ("table", "unmapped")
        )
        self._table, self._unmapped = table, unmapped
        if self.read(self._probe_addr, 1) is None:
            self._table = 0
            return False
        logger.info("FF7 (2026): page table found at +0x%X", table - int(self._inner.module_base or 0))
        return True

    # -- access ---------------------------------------------------------------------------

    def _parts(self, addr: int, size: int) -> Optional[List[Tuple[int, int]]]:
        """(real address, length) of each page's share, or None when one of the pages isn't there."""
        if not self._table or addr <= 0 or size <= 0 or addr + size > 1 << 32:
            return None
        parts = []
        end = addr + size
        while addr < end:
            entry = self._inner.read(self._table + (addr >> 12) * 8, 8)
            page = struct.unpack("<Q", entry)[0] if entry else 0
            if page in (0, self._unmapped):
                return None
            offset = addr % PAGE_SIZE
            length = min(PAGE_SIZE - offset, end - addr)
            parts.append((page + offset, length))
            addr += length
        return parts

    def read(self, addr: int, size: int) -> Optional[bytes]:
        parts = self._parts(addr, size)
        if parts is None:
            return None
        out = b""
        for real, length in parts:
            data = self._inner.read(real, length)
            if data is None:
                return None
            out += data
        return out

    def write(self, addr: int, data: bytes) -> bool:
        # Every page is looked up before the first byte changes, so nothing is written by halves.
        parts = self._parts(addr, len(data)) if addr >= _DATA_START else None
        if parts is None:
            return False
        done = 0
        for real, length in parts:
            if not self._inner.write(real, data[done:done + length]):
                return False
            done += length
        return True

    def protect_write(
        self, addr: int, data: bytes, *, flush_icache: bool = True, page_protect: int = 0x40
    ) -> bool:
        return self.write(addr, data)  # its data pages are never protected

    def run_remote_shellcode(self, sc: bytes, label: str) -> bool:
        return False

    def rebase(self, canon_addr: int, *, canon_image_base: int = 0x00400000) -> int:
        return canon_addr
