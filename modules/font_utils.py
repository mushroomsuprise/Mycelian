# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""System font family discovery for the app font setting."""

from __future__ import annotations

import logging
import os
import platform
import re
import struct
import subprocess
from pathlib import Path
from typing import BinaryIO, List, Optional, Set

logger = logging.getLogger(__name__)

SYSTEM_DEFAULT_LABEL = "System default"
_DEFAULT_STACK = "'Inter', -apple-system, BlinkMacSystemFont, sans-serif"

_cached_families: Optional[List[str]] = None

_FONT_EXTENSIONS = frozenset({".ttf", ".otf", ".ttc", ".woff", ".woff2"})


def _normalize_family_name(raw: str) -> str:
    name = raw.strip()
    if not name:
        return ""
    # Drop style suffixes from filenames like "Arial-Bold"
    name = re.sub(r"[-_](Bold|Italic|Regular|Light|Medium|Black).*$", "", name, flags=re.I)
    return name.strip()


def _families_in_file(path: Path) -> Set[str]:
    """The family names written in a font file (a .ttc holds several fonts). Empty when it can't be read."""
    try:
        with open(path, "rb") as font:
            head = font.read(12)
            starts = [0]
            if head[:4] == b"ttcf":
                count = min(struct.unpack(">I", head[8:12])[0], 256)
                starts = list(struct.unpack(f">{count}I", font.read(4 * count)))
            elif head[:4] not in (b"\0\1\0\0", b"OTTO", b"true"):
                return set()
            return {name for name in (_family_at(font, start) for start in starts) if name}
    except (OSError, struct.error):
        return set()


def _family_at(font: BinaryIO, start: int) -> str:
    """The family of the font that begins at *start*, from its ``name`` table."""
    font.seek(start + 4)
    tables = struct.unpack(">H", font.read(2))[0]
    font.seek(start + 12)
    records = font.read(16 * tables)
    at = next((i for i in range(0, len(records), 16) if records[i:i + 4] == b"name"), None)
    if at is None:
        return ""
    offset, length = struct.unpack(">II", records[at + 8:at + 16])
    font.seek(offset)
    table = font.read(length)
    _version, count, texts = struct.unpack(">3H", table[:6])
    best, family = (-1, -1), ""
    for i in range(count):
        system, _encoding, language, kind, size, where = struct.unpack(">6H", table[6 + 12 * i:18 + 12 * i])
        if kind not in (1, 16):  # the family; 16 is the one without "Light" or "Condensed" in it
            continue
        english = (system, language) in ((3, 0x409), (1, 0)) or system == 0
        rank = (kind, (2 if system == 3 else 1) if english else 0)
        raw = table[texts + where:texts + where + size]
        name = raw.decode("mac_roman" if system == 1 else "utf-16-be", "ignore").strip("\0 ")
        if name and rank > best:
            best, family = rank, name
    return family


def _families_from_paths(paths: List[Path]) -> Set[str]:
    found: Set[str] = set()
    for base in paths:
        if not base.is_dir():
            continue
        try:
            for path in base.rglob("*"):
                if path.suffix.lower() not in _FONT_EXTENSIONS:
                    continue
                # Without a readable name inside, the file name is the best guess.
                for family in _families_in_file(path) or {_normalize_family_name(path.stem)}:
                    if family and not family.startswith("."):
                        found.add(family)
        except OSError as exc:
            logger.debug("Font scan skipped for %s: %s", base, exc)
    return found


def _families_fc_list() -> Set[str]:
    try:
        out = subprocess.run(
            ["fc-list", ":", "family"],
            capture_output=True,
            text=True,
            timeout=8,
            check=False,
        )
    except (FileNotFoundError, subprocess.TimeoutExpired, OSError):
        return set()
    families: Set[str] = set()
    for line in (out.stdout or "").splitlines():
        # "Family Name,Family Name:style=Regular"
        head = line.split(":", 1)[0].strip()
        for part in head.split(","):
            part = part.strip()
            if part:
                families.add(part)
    return families


def _font_directories() -> List[Path]:
    system = platform.system()
    if system == "Darwin":
        home = Path.home()
        return [
            Path("/System/Library/Fonts"),
            Path("/Library/Fonts"),
            home / "Library/Fonts",
        ]
    if system == "Windows":
        windir = Path(os.environ.get("WINDIR", r"C:\Windows"))
        return [windir / "Fonts"]
    return [
        Path("/usr/share/fonts"),
        Path("/usr/local/share/fonts"),
        Path.home() / ".fonts",
        Path.home() / ".local/share/fonts",
    ]


def get_available_font_families(*, refresh: bool = False) -> List[str]:
    """Return sorted font family names with System default first."""
    global _cached_families
    if _cached_families is not None and not refresh:
        return list(_cached_families)

    # fontconfig is quicker than opening every font file.
    families = _families_fc_list() if platform.system() == "Linux" else set()
    if not families:
        families = _families_from_paths(_font_directories())

    sorted_names = sorted(families, key=lambda s: s.lower())
    _cached_families = [SYSTEM_DEFAULT_LABEL] + sorted_names
    return list(_cached_families)


def resolve_font_css(family: Optional[str]) -> str:
    """CSS font-family value for AppSettings.ui_font_family."""
    if not family or family == SYSTEM_DEFAULT_LABEL:
        return _DEFAULT_STACK
    safe = str(family).replace("\\", "\\\\").replace("'", "\\'")
    return f"'{safe}', -apple-system, BlinkMacSystemFont, sans-serif"
