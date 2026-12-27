# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""The template gallery: packs by Mycelian and other people, kept in a public GitHub repository.

The repository holds ``index.json``, ``packs/<id>.mycelian`` and ``previews/<id>.<ext>``. The list is
only fetched when the gallery opens and is kept for an hour (and on disk, for when there is no
internet). A pack is only opened after its size and SHA-256 match the list, and then goes through the
same checks as any file someone sends you.

``gallery_repo/`` in the source tree is a clone of that repository; git ignores it here.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import urlencode

import requests

from . import template_packs
from .template_bundles import EXTENSION, BundleError

logger = logging.getLogger(__name__)

OWNER, REPO = "mushroomsuprise", "mycelian-gallery"
FILES_URL = f"https://raw.githubusercontent.com/{OWNER}/{REPO}/main/"
PAGE_URL = f"https://github.com/{OWNER}/{REPO}"
INDEX_FORMAT = "mycelian-gallery"
INDEX_VERSION = 1
MAX_INDEX_BYTES = 2 * 1024 * 1024
MAX_PACK_BYTES = 10 * 1024 * 1024
MAX_LISTED = 2000
KEEP_S = 3600.0
_TIMEOUT = (8, 20)
_HEADERS = {"User-Agent": "Mycelian"}
_ID = re.compile(r"[a-z0-9][a-z0-9-]{0,59}")
_SHA = re.compile(r"[0-9a-f]{64}")
_PICTURES = ("webp", "png", "jpg")


class GalleryError(Exception):
    """The gallery or one of its packs isn't available; the message is for the user."""


@dataclass(frozen=True)
class Listing:
    id: str
    title: str
    author: str
    description: str
    category: str
    sha256: str
    size: int
    templates: int = 0
    scenes: int = 0
    looks: int = 0
    custom_code: bool = False
    min_app: str = ""
    added: str = ""
    picture: str = ""  # web address, "" without one

    @property
    def url(self) -> str:
        return f"{FILES_URL}packs/{self.id}{EXTENSION}"


@dataclass
class Gallery:
    packs: List[Listing] = field(default_factory=list)
    fetched: float = 0.0
    offline: bool = False  # an older copy, because the list couldn't be loaded


_kept: Optional[Gallery] = None


def _folder() -> Path:
    from .path_utils import get_data_path

    return Path(get_data_path(os.path.join("data", "cache", "pack_gallery")))


# ---------------------------------------------------------------------------
# The list
# ---------------------------------------------------------------------------


def _count(value: Any) -> int:
    return value if isinstance(value, int) and not isinstance(value, bool) and 0 <= value <= 1000 else 0


def _listing(raw: Any) -> Optional[Listing]:
    """One entry, or None when something in it isn't what a pack has. File addresses are never taken from the list."""
    if not isinstance(raw, dict):
        return None
    pack_id, sha, size = raw.get("id"), raw.get("sha256"), raw.get("size")
    title = template_packs._text(raw.get("title"), "title")
    if not (isinstance(pack_id, str) and _ID.fullmatch(pack_id) and isinstance(sha, str) and _SHA.fullmatch(sha) and title):
        return None
    if not isinstance(size, int) or isinstance(size, bool) or not 0 < size <= MAX_PACK_BYTES:
        return None
    picture = raw.get("picture")
    return Listing(
        id=pack_id, title=title, author=template_packs._text(raw.get("author"), "author"),
        description=template_packs._text(raw.get("description"), "description"),
        category=raw.get("category") if raw.get("category") in template_packs.CATEGORIES else "Other",
        sha256=sha, size=size, templates=_count(raw.get("templates")), scenes=_count(raw.get("scenes")), looks=_count(raw.get("looks")),
        custom_code=raw.get("custom_code") is not False,
        min_app=str(raw.get("min_app") or "")[:20], added=str(raw.get("added") or "")[:10],
        picture=f"{FILES_URL}previews/{pack_id}.{picture}" if picture in _PICTURES else "")


def parse_index(data: bytes) -> List[Listing]:
    try:
        index = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise GalleryError("The gallery's list is damaged. Try again later.") from exc
    if not isinstance(index, dict) or index.get("format") != INDEX_FORMAT or not isinstance(index.get("packs"), list):
        raise GalleryError("The gallery's list is damaged. Try again later.")
    version = index.get("version")
    if isinstance(version, int) and version > INDEX_VERSION:
        raise GalleryError("The gallery needs a newer Mycelian. Update Mycelian to browse it.")
    found: Dict[str, Listing] = {}
    for raw in index["packs"][:MAX_LISTED]:
        listing = _listing(raw)
        if listing is not None:
            found.setdefault(listing.id, listing)
    return list(found.values())


def _get(url: str, limit: int) -> bytes:
    """The file at ``url``, at most ``limit`` bytes. Raises GalleryError."""
    try:
        with requests.get(url, headers=_HEADERS, timeout=_TIMEOUT, stream=True) as reply:
            if reply.status_code == 404:
                raise GalleryError("missing")
            if reply.status_code != 200:
                raise GalleryError(f"GitHub didn't send the file (error {reply.status_code}). Try again later.")
            data = bytearray()
            for chunk in reply.iter_content(64 * 1024):
                data += chunk
                if len(data) > limit:
                    raise GalleryError("The file is larger than it should be, so it wasn't downloaded.")
            return bytes(data)
    except requests.RequestException as exc:
        logger.debug("The gallery can't be reached: %s", exc)
        raise GalleryError("Couldn't reach the gallery. Check your internet connection.") from exc


def _write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_bytes(data)
    os.replace(tmp, path)


def load(force: bool = False) -> Gallery:
    """The packs in the gallery. Uses the last list when there is no internet; raises GalleryError without one."""
    global _kept
    if not force and _kept is not None and not _kept.offline and time.time() - _kept.fetched < KEEP_S:
        return _kept
    saved = _folder() / "index.json"
    try:
        data = _get(FILES_URL + "index.json", MAX_INDEX_BYTES)
        gallery = Gallery(parse_index(data), time.time())
    except GalleryError as exc:
        if str(exc) == "missing":
            raise GalleryError("The gallery can't be found right now. Try again later. You can still open pack files and share your own.") from exc
        try:
            gallery = Gallery(parse_index(saved.read_bytes()), saved.stat().st_mtime, offline=True)
        except (OSError, GalleryError):
            raise exc from None
    else:
        try:
            _write(saved, data)
        except OSError:
            logger.debug("The gallery's list can't be kept", exc_info=True)
    _kept = gallery
    return gallery


def search(packs: List[Listing], text: str = "", category: str = "") -> List[Listing]:
    """Packs with every word of ``text`` in their title, creator, description or category, newest first."""
    words = text.casefold().split()
    hits = [p for p in packs if (not category or p.category == category)
            and all(w in f"{p.title} {p.author} {p.description} {p.category}".casefold() for w in words)]
    return sorted(sorted(hits, key=lambda p: p.title.casefold()), key=lambda p: p.added, reverse=True)


# ---------------------------------------------------------------------------
# One pack
# ---------------------------------------------------------------------------


def _too_old(min_app: str) -> bool:
    from packaging.version import InvalidVersion, Version

    from .template_bundles import _app_version

    try:
        return bool(min_app) and Version(_app_version()) < Version(min_app)
    except InvalidVersion:
        return False


def download(listing: Listing) -> template_packs.Pack:
    """Download a pack, check it against the list and read it. Nothing is installed yet."""
    if _too_old(listing.min_app):
        raise GalleryError(f"This pack needs Mycelian {listing.min_app} or newer. Update Mycelian to install it.")
    path = _folder() / f"{listing.id}{EXTENSION}"
    data = b""
    try:
        if path.stat().st_size == listing.size:
            data = path.read_bytes()
    except OSError:
        pass
    if hashlib.sha256(data).hexdigest() != listing.sha256:
        try:
            data = _get(listing.url, MAX_PACK_BYTES)
        except GalleryError as exc:
            if str(exc) == "missing":
                raise GalleryError("This pack isn't in the gallery anymore. Click Refresh to update the list.") from exc
            raise
        if len(data) != listing.size or hashlib.sha256(data).hexdigest() != listing.sha256:
            logger.warning("The gallery pack %s doesn't match its checksum", listing.id)
            raise GalleryError("The download doesn't match the gallery's checksum, so it wasn't opened. "
                               "It may have been updated just now: click Refresh and try again.")
        try:
            _clear(keep=8)
            _write(path, data)
        except OSError as exc:
            raise GalleryError(f"Couldn't save the download: {exc}") from exc
    try:
        return template_packs.read_pack(str(path))
    except BundleError as exc:
        raise GalleryError(str(exc)) from exc


def _clear(keep: int) -> None:
    """Drop all but the ``keep`` newest downloads."""
    files = sorted(_folder().glob(f"*{EXTENSION}"), key=lambda p: p.stat().st_mtime, reverse=True)
    for old in files[keep:]:
        old.unlink(missing_ok=True)


# ---------------------------------------------------------------------------
# Sharing one
# ---------------------------------------------------------------------------


def submit_url(pack: template_packs.Pack) -> str:
    """The GitHub form for a new pack, with the texts filled in. The creator attaches the file there."""
    return f"{PAGE_URL}/issues/new?" + urlencode({"template": "submit-pack.yml", "title": f"Pack: {pack.title}", "pack_title": pack.title,
                                                  "creator": pack.author, "description": pack.description})


def check_submission(path: str) -> template_packs.Pack:
    """The pack, when the gallery would take it. Raises GalleryError with what to change."""
    size = os.path.getsize(path)
    if size > MAX_PACK_BYTES:
        raise GalleryError(f"The pack is {size / (1024 * 1024):.1f} MB; the gallery takes up to {MAX_PACK_BYTES // (1024 * 1024)} MB. "
                           "Use smaller pictures, sounds or videos.")
    try:
        pack = template_packs.read_pack(path)
    except BundleError as exc:
        raise GalleryError(str(exc)) from exc
    missing = [what for what, there in (("your name or nickname", pack.author), ("a description", pack.description),
                                        ("a picture", pack.preview)) if not there]
    if missing:
        raise GalleryError(f"The gallery also needs {' and '.join(missing) if len(missing) < 3 else ', '.join(missing)}.")
    return pack
