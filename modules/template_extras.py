# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""What a shared template needs besides its own assets folder.

* **Fonts** the streamer added to Mycelian's fonts folder. They travel in ``fonts/`` of a ``.mycelian``
  file, once for the whole file, and are added to the fonts folder when it is installed. Fonts that
  come with Mycelian are everywhere already.
* **Media in other folders** (another template's, or added next to Mycelian's own). Those are copied
  into the template's assets in the file, and its addresses point there.

Used by :mod:`modules.template_bundles` and :mod:`modules.template_packs`. Mycelian versions that
don't know ``fonts/`` ignore it.
"""

from __future__ import annotations

import json
import logging
import os
import re
import urllib.parse
import zipfile
from pathlib import PurePosixPath
from typing import Any, Dict, Iterable, List, Mapping, Optional, Set, Tuple

logger = logging.getLogger(__name__)

FOLDER = "fonts/"
MAX_FONTS = 50
MAX_FONT_BYTES = 40 * 1024 * 1024
# The first bytes of a .ttf, .otf, .woff and .woff2 file.
_FONT_STARTS = (b"\x00\x01\x00\x00", b"OTTO", b"true", b"wOFF", b"wOF2")
_FONT_URL = re.compile(r"(default_assets/fonts/)([^\"'()<>?#\\\r\n]+)")
_NOT_A_FONT_NAME = re.compile(r"font[a-z_]*?(?:size|weight|style|color|spacing)", re.I)
_NOT_MEDIA = frozenset({".json", ".txt", ".css"})


def _fonts_folder() -> str:
    from .path_utils import get_assets_path

    return os.path.join(get_assets_path(), "default_assets", "fonts")


def _shipped() -> Set[str]:
    from .shipped_files import shipped_files

    return {path.lower() for path in shipped_files()}


# ---------------------------------------------------------------------------
# Fonts: where a template names them
# ---------------------------------------------------------------------------


def _match(value: str, names: Iterable[str]) -> Optional[str]:
    """The font file a setting means, like ``fonts_registry.resolve_font_filename``: its name, with or without the ending."""
    value = value.strip()
    if not value or "/" in value or "\\" in value:
        return None
    files = {n.lower(): n for n in names}
    if value.lower() in files:
        return files[value.lower()]
    stem = PurePosixPath(value).stem if PurePosixPath(value).suffix.lower() in (".ttf", ".otf", ".woff", ".woff2") else value
    same = [n for low, n in files.items() if PurePosixPath(low).stem == stem.lower()]
    return next((n for n in same if n.lower().endswith(".ttf")), same[0] if same else None)


def _walk_fonts(node: Any, names: List[str], new: Mapping[str, str], used: Set[str], key: str = "") -> Any:
    """``node`` with the fonts in ``new`` renamed. Every one of ``names`` it uses lands in ``used``."""
    if isinstance(node, dict):
        # In Source Settings and in the values of a rule the name of the setting is next to the value.
        owner = str(node.get("id") or node.get("field") or node.get("property") or node.get("prop") or "")
        return {k: _walk_fonts(v, names, new, used, owner if k in ("value", "default") else str(k)) for k, v in node.items()}
    if isinstance(node, list):
        return [_walk_fonts(v, names, new, used, key) for v in node]
    if not isinstance(node, str):
        return node
    if "font" in key.lower() and not _NOT_A_FONT_NAME.search(key):
        name = _match(node, names)
        if name:
            used.add(name)
            return new.get(name, node)

    def in_address(m: "re.Match[str]") -> str:
        name = _match(urllib.parse.unquote(m.group(2)), names)
        if not name:
            return m.group()
        used.add(name)
        return m.group(1) + urllib.parse.quote(new[name]) if name in new else m.group()

    return _FONT_URL.sub(in_address, node) if "default_assets/fonts/" in node else node


def fonts_used(value: Any, names: Iterable[str]) -> Set[str]:
    """Which of the font files ``names`` these models, settings or looks use."""
    used: Set[str] = set()
    _walk_fonts(value, list(names), {}, used)
    return used


def point_fonts(value: Any, new_names: Mapping[str, str]) -> Any:
    """``value`` with every font in ``{file name: new file name}`` under its new name."""
    return _walk_fonts(value, list(new_names), new_names, set()) if new_names else value


# ---------------------------------------------------------------------------
# Sharing
# ---------------------------------------------------------------------------


def own_fonts(value: Any) -> Dict[str, str]:
    """``{file name: full path}`` of the fonts ``value`` uses that don't come with Mycelian."""
    from .spore_studio.fonts_registry import list_default_font_files
    from .template_bundles import usable_asset

    shipped, folder = _shipped(), _fonts_folder()
    added = [n for n in list_default_font_files() if f"assets/default_assets/fonts/{n}".lower() not in shipped and usable_asset(n)]
    return {n: os.path.join(folder, n) for n in sorted(fonts_used(value, added)) if os.path.isfile(os.path.join(folder, n))}


def _address_pattern() -> "re.Pattern[str]":
    from .template_bundles import ASSET_TYPES

    endings = "|".join(sorted((t[1:] for t in ASSET_TYPES - _NOT_MEDIA), key=len, reverse=True))
    return re.compile(r"(?<![\w-])assets/([^\"'<>|?#\\\r\n]+?\.(?:" + endings + r"))(?![\w.])", re.I)


def bring_media(name: str, model: Dict[str, Any], config: Dict[str, Any], own: List[Tuple[str, str]],
                also_shared: Iterable[str] = ()) -> Tuple[Dict[str, Any], Dict[str, Any], List[Tuple[str, str]]]:
    """A template's model and settings with the media it uses from other folders among its own files.

    ``own``: ``(path in the assets folder, full path)`` of its own files. ``also_shared``: templates in
    the same file, whose media comes along anyway. Returns model, settings and all files.
    """
    from .path_utils import get_assets_path
    from .template_bundles import safe_member_path, usable_asset

    root = os.path.realpath(get_assets_path())
    shipped, here = _shipped(), {name.lower(), *(str(n).lower() for n in also_shared)}
    files, taken = list(own), {rel.lower() for rel, _full in own}
    moved: Dict[str, str] = {}  # path under assets/: path in this template's folder, "" to leave it

    def place(path: str) -> str:
        rel = safe_member_path(path)
        folder, _slash, inner = (rel or "").partition("/")
        if not inner or folder.lower() in here or f"assets/{rel}".lower() in shipped or rel.lower().startswith("default_assets/fonts/"):
            return ""
        full = os.path.join(root, *rel.split("/"))
        if os.path.islink(full) or not os.path.isfile(full) or not os.path.realpath(full).startswith(root + os.sep):
            return ""
        stem, dot, ending = f"from_{folder}/{inner}".rpartition(".")
        target, n = f"{stem}{dot}{ending}", 2
        while target.lower() in taken:
            target, n = f"{stem} {n}{dot}{ending}", n + 1
        if not usable_asset(target):
            return ""
        taken.add(target.lower())
        files.append((target, full))
        return target

    def address(m: "re.Match[str]") -> str:
        path = urllib.parse.unquote(m.group(1))
        if path not in moved:
            moved[path] = place(path)
        new = f"{name}/{moved[path]}"
        return f"assets/{urllib.parse.quote(new) if '%' in m.group(1) else new}" if moved[path] else m.group()

    pattern = _address_pattern()

    def walk(node: Any) -> Any:
        if isinstance(node, dict):
            return {k: walk(v) for k, v in node.items()}
        if isinstance(node, list):
            return [walk(v) for v in node]
        return pattern.sub(address, node) if isinstance(node, str) and "assets/" in node else node

    return walk(model), walk(config), files


def sharing_note(path: str) -> str:
    """What to say about a file that was just made: it holds fonts other people made. "" without any."""
    try:
        with zipfile.ZipFile(path) as zf:
            fonts = json.loads(zf.read("manifest.json")).get("fonts") or []
    except (OSError, ValueError, KeyError, zipfile.BadZipFile):
        return ""
    if not fonts:
        return ""
    names = ", ".join(str(f) for f in fonts[:3]) + (f" and {len(fonts) - 3} more" if len(fonts) > 3 else "")
    return f"It includes {'the font' if len(fonts) == 1 else 'the fonts'} {names}. Check that the license lets you share {'it' if len(fonts) == 1 else 'them'}."


# ---------------------------------------------------------------------------
# Installing
# ---------------------------------------------------------------------------


def font_members(zf: zipfile.ZipFile, members: Mapping[str, zipfile.ZipInfo], value: Any) -> Tuple[Dict[str, zipfile.ZipInfo], List[str]]:
    """The fonts in the file that ``value`` uses, and the ones left out because they aren't usable font files."""
    from .spore_studio.fonts_registry import is_font_filename
    from .template_bundles import usable_asset

    found: Dict[str, zipfile.ZipInfo] = {}
    skipped: List[str] = []
    for rel, info in members.items():
        if not rel.startswith(FOLDER):
            continue
        name = rel[len(FOLDER):]
        fine = "/" not in name and usable_asset(name) and is_font_filename(name) and info.file_size <= MAX_FONT_BYTES
        if fine:
            with zf.open(info) as fh:
                fine = fh.read(4) in _FONT_STARTS
        if fine and len(found) < MAX_FONTS and name.lower() not in {n.lower() for n in found}:
            found[name] = info
        else:
            skipped.append(name)
    used = fonts_used(value, found)
    return {n: i for n, i in found.items() if n in used}, skipped


def install_fonts(zf: zipfile.ZipFile, fonts: Mapping[str, zipfile.ZipInfo]) -> Tuple[Dict[str, str], List[str]]:
    """Add fonts to Mycelian's fonts folder. An existing font is never changed: another font with its name
    gets a free one. Returns ``{name in the file: new name}`` for those, and the files written."""
    folder = _fonts_folder()
    renamed: Dict[str, str] = {}
    written: List[str] = []
    if not fonts:
        return renamed, written
    os.makedirs(folder, exist_ok=True)
    here = {n.lower(): n for n in os.listdir(folder)}
    try:
        for name, info in fonts.items():
            with zf.open(info) as fh:
                data = fh.read(MAX_FONT_BYTES + 1)
            stem, ending = os.path.splitext(name)
            target, n = name, 2
            while target.lower() in here and not _same(os.path.join(folder, here[target.lower()]), data):
                target, n = f"{stem} {n}{ending}", n + 1
            if target.lower() in here:
                target = here[target.lower()]
            else:
                written.append(os.path.join(folder, target))
                with open(written[-1], "wb") as out:
                    out.write(data)
                here[target.lower()] = target
            if target != name:
                renamed[name] = target
    except Exception:
        remove_fonts(written)
        raise
    return renamed, written


def _same(path: str, data: bytes) -> bool:
    try:
        if os.path.getsize(path) != len(data):
            return False
        with open(path, "rb") as fh:
            return fh.read() == data
    except OSError:
        return False


def remove_fonts(written: Iterable[str]) -> None:
    for path in written:
        try:
            os.remove(path)
        except OSError:
            logger.debug("Couldn't take back the font %s", path, exc_info=True)
