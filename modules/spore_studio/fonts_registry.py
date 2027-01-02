#!/usr/bin/env python3
# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""List fonts shipped under assets/default_assets/fonts for Spore Studio."""

from __future__ import annotations

import os
import struct
from typing import Any, Dict, List, Optional, Tuple

from ..path_utils import get_assets_path

FONT_EXTS = frozenset({".ttf", ".otf", ".woff", ".woff2"})
_fonts_listing_cache: Optional[tuple] = None


def list_default_font_files() -> List[str]:
    """Return sorted font filenames in assets/default_assets/fonts."""
    global _fonts_listing_cache
    fonts_dir = os.path.join(get_assets_path(), "default_assets", "fonts")
    if not os.path.isdir(fonts_dir):
        return []
    try:
        mtime = os.path.getmtime(fonts_dir)
    except OSError:
        return []
    cached = _fonts_listing_cache
    if cached is not None and cached[0] == mtime:
        return list(cached[1])
    names: List[str] = []
    try:
        for entry in os.listdir(fonts_dir):
            _, ext = os.path.splitext(entry)
            if ext.lower() in FONT_EXTS:
                names.append(entry)
    except OSError:
        return []
    names.sort(key=str.lower)
    _fonts_listing_cache = (mtime, list(names))
    return names


def is_font_filename(value: str) -> bool:
    """True when ``value`` looks like a font file basename we can load."""
    if not value or not isinstance(value, str):
        return False
    base = value.strip()
    if "/" in base or "\\" in base:
        base = os.path.basename(base)
    _, ext = os.path.splitext(base)
    return ext.lower() in FONT_EXTS


DEFAULT_FONTS_URL = "/assets/default_assets/fonts/"


def own_font_url(value: Any) -> Optional[str]:
    """``value`` when it is the address of a font in an overlay's own media folder."""
    v = str(value or "").strip()
    if not v.startswith("/assets/") or v.startswith("/assets/default_assets/"):
        return None
    return v if is_font_filename(v) and "/../" not in v else None


def template_font_url(template_name: str, value: Any) -> Optional[str]:
    """The address of ``value`` (a file name) when that font is in ``assets/<template_name>/``."""
    from .assets_watcher import asset_url

    v = str(value or "").strip()
    if not is_font_filename(v) or os.path.basename(v) != v or "\\" in v:
        return None
    folder = os.path.basename(str(template_name or "").strip())
    if not folder or folder != str(template_name).strip() or folder in (".", "..", "default_assets"):
        return None
    if not os.path.isfile(os.path.join(get_assets_path(), folder, v)):
        return None
    return asset_url(folder, v)


def list_template_fonts(template_name: str) -> List[Dict[str, str]]:
    """Fonts in an overlay's own media folder: ``url`` (what the setting stores) and ``name``."""
    from .assets_watcher import asset_url

    folder = os.path.basename(str(template_name or "").strip())
    if not folder or folder != str(template_name).strip() or folder in (".", "..", "default_assets"):
        return []
    root = os.path.join(get_assets_path(), folder)
    found: List[str] = []
    for where, _dirs, files in os.walk(root):
        for name in files:
            if not name.startswith(".") and os.path.splitext(name)[1].lower() in FONT_EXTS:
                found.append(os.path.relpath(os.path.join(where, name), root).replace(os.sep, "/"))
    found.sort(key=str.lower)
    return [{"url": asset_url(folder, rel), "name": os.path.splitext(rel.rsplit("/", 1)[-1])[0]} for rel in found]


def resolve_font_filename(value: str) -> Optional[str]:
    """
    Match a picker label, family name, or filename to a file in default assets.

    Examples: ``Renogare`` → ``Renogare.ttf``, ``Renogare.ttf`` → ``Renogare.ttf``.
    A font from an overlay's own media folder is never one of these, whatever its name.
    """
    v = (value or "").strip()
    if not v or own_font_url(v):
        return None
    base = os.path.basename(v)
    files = list_default_font_files()
    if not files:
        return None
    by_lower = {name.lower(): name for name in files}
    if is_font_filename(base):
        exact = by_lower.get(base.lower())
        if exact:
            return exact
    stem = os.path.splitext(base)[0].lower()
    if not stem:
        return None
    matches = [
        by_lower[key]
        for key in by_lower
        if os.path.splitext(key)[0].lower() == stem
    ]
    if not matches:
        return None
    if len(matches) == 1:
        return matches[0]
    for name in matches:
        if name.lower().endswith(".ttf"):
            return name
    return matches[0]


def exposed_element_font_family(element_id: str) -> str:
    """CSS family for an element whose font file is driven by Source Settings."""
    slug = "".join(
        c if c.isalnum() or c in "_-" else "_"
        for c in str(element_id or "el")
    ).strip("_") or "el"
    return f"spore-el-{slug}"


def font_css_family_name(filename: str) -> str:
    """Stable CSS ``font-family`` identifier for a default-assets font file."""
    slug = filename.replace(".", "_")
    slug = "".join(c if c.isalnum() or c in "_-" else "_" for c in slug)
    return f"spore-font-{slug.strip('_') or 'custom'}"


_SFNT_TAGS = (b"\x00\x01\x00\x00", b"OTTO", b"true")
# Styles that add nothing to a family name ("Roboto", not "Roboto Regular").
_PLAIN_STYLES = frozenset({"", "regular", "normal", "book", "roman", "plain", "standard"})
# font path -> ((mtime, size), display name); refreshed when a file changes.
_display_name_cache: Dict[str, Tuple[Tuple[float, int], str]] = {}


def _clean_name(text: str) -> str:
    text = "".join(c for c in text if c.isprintable())
    return " ".join(text.split())[:80]


def _name_table_names(table: bytes) -> Dict[int, str]:
    """Best string per name id from an sfnt ``name`` table (Windows English first)."""
    if len(table) < 6:
        return {}
    count, str_offset = struct.unpack(">HH", table[2:6])
    best: Dict[int, Tuple[int, str]] = {}
    for i in range(min(count, 2048)):
        at = 6 + 12 * i
        if at + 12 > len(table):
            break
        platform, encoding, language, name_id, length, offset = struct.unpack(">6H", table[at:at + 12])
        if name_id not in (1, 2, 16, 17):
            continue
        raw = table[str_offset + offset:str_offset + offset + length]
        if platform == 3:
            rank = 3 if language == 0x409 else 2
            codec = "utf-16-be"
        elif platform == 0:
            rank, codec = 2, "utf-16-be"
        elif platform == 1 and encoding == 0:
            rank = 1 if language == 0 else 0
            codec = "mac_roman"
        else:
            continue
        try:
            text = _clean_name(raw.decode(codec))
        except (UnicodeDecodeError, LookupError):
            continue
        if text and rank > best.get(name_id, (-1, ""))[0]:
            best[name_id] = (rank, text)
    return {k: v[1] for k, v in best.items()}


def read_font_names(path: str) -> Tuple[str, str]:
    """(family, style) from a TrueType / OpenType file or the first font of a collection.

    Reads only the table directory and the ``name`` table (no font library needed). WOFF / WOFF2
    files (compressed tables) and anything unreadable give ``("", "")``.
    """
    try:
        with open(path, "rb") as fh:
            head = fh.read(12)
            if head[:4] == b"ttcf" and len(head) == 12:
                first = fh.read(4)
                if len(first) < 4:
                    return "", ""
                fh.seek(struct.unpack(">I", first)[0])
                head = fh.read(12)
            if len(head) < 12 or head[:4] not in _SFNT_TAGS:
                return "", ""
            num_tables = struct.unpack(">H", head[4:6])[0]
            directory = fh.read(16 * min(num_tables, 512))
            for i in range(len(directory) // 16):
                rec = directory[16 * i:16 * i + 16]
                if rec[:4] == b"name":
                    offset, length = struct.unpack(">II", rec[8:16])
                    fh.seek(offset)
                    names = _name_table_names(fh.read(min(length, 1 << 20)))
                    family = names.get(16) or names.get(1) or ""
                    style = names.get(17) or names.get(2) or ""
                    return family, style
    except (OSError, struct.error, ValueError):
        pass
    return "", ""


def font_display_name(filename: str) -> str:
    """Family and style of a default-assets font file ("Candara Bold"), else its file stem."""
    stem = os.path.splitext(filename)[0]
    path = os.path.join(get_assets_path(), "default_assets", "fonts", filename)
    try:
        st = os.stat(path)
        key = (st.st_mtime, st.st_size)
    except OSError:
        return stem
    cached = _display_name_cache.get(path)
    if cached is not None and cached[0] == key:
        return cached[1]
    family, style = read_font_names(path)
    if family:
        shown = family if style.lower() in _PLAIN_STYLES or style.lower() in family.lower() else f"{family} {style}"
    else:
        shown = stem
    _display_name_cache[path] = (key, shown)
    return shown


def get_font_registry() -> Dict[str, Any]:
    """Payload for ``GET /api/spore-studio/fonts``.

    ``label`` stays the file stem (saved templates may hold it as the font value); ``name`` is
    what the pickers show: the font's own family and style, made unique with the file name.
    """
    fonts = []
    for name in list_default_font_files():
        fonts.append(
            {
                "filename": name,
                "url": f"/assets/default_assets/fonts/{name}",
                "css_family": font_css_family_name(name),
                "label": os.path.splitext(name)[0],
                "name": font_display_name(name),
            }
        )
    counts: Dict[str, int] = {}
    for f in fonts:
        counts[f["name"].lower()] = counts.get(f["name"].lower(), 0) + 1
    for f in fonts:
        if counts[f["name"].lower()] > 1:
            f["name"] = f"{f['name']} ({f['filename']})"
    fonts.sort(key=lambda f: (f["name"].lower(), f["filename"].lower()))
    return {"fonts": fonts}
