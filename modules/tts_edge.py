# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Microsoft Edge neural voices for alert text-to-speech (optional, needs internet).

:func:`synthesize` turns text into an MP3 in ``assets/_tts_cache`` and returns the
path the alerts overlay plays it from. Clips are cached by voice + text, and the
cache keeps the newest :data:`_CACHE_LIMIT` files. Any failure (no internet, the
service refuses) raises, and the caller falls back to the browser's own voice.

Runs on the alert queue thread, never on the UI or overlay event loop.
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import os
from typing import List

logger = logging.getLogger(__name__)

CACHE_DIR_NAME = "_tts_cache"
_CACHE_LIMIT = 200
_TIMEOUT_SEC = 10.0


def _cache_dir() -> str:
    from .path_utils import get_assets_path

    path = os.path.join(get_assets_path(), CACHE_DIR_NAME)
    os.makedirs(path, exist_ok=True)
    return path


def _web_path(file_name: str) -> str:
    # Same "assets/<folder>/<file>" form the overlay uses for alert sounds.
    return f"assets/{CACHE_DIR_NAME}/{file_name}"


def _trim_cache(folder: str) -> None:
    try:
        files: List[os.DirEntry] = [e for e in os.scandir(folder) if e.is_file() and e.name.endswith(".mp3")]
    except OSError:
        return
    if len(files) <= _CACHE_LIMIT:
        return
    files.sort(key=lambda e: e.stat().st_mtime)
    for entry in files[: len(files) - _CACHE_LIMIT]:
        try:
            os.remove(entry.path)
        except OSError:
            pass


async def _save(text: str, voice: str, path: str) -> None:
    import edge_tts

    communicate = edge_tts.Communicate(text, voice)
    await asyncio.wait_for(communicate.save(path), timeout=_TIMEOUT_SEC)


def synthesize(text: str, voice: str) -> str:
    """MP3 for ``text`` in ``voice``; returns the overlay path. Raises on failure."""
    text = str(text or "").strip()
    if not text:
        return ""
    folder = _cache_dir()
    digest = hashlib.sha1(f"{voice}\n{text}".encode("utf-8")).hexdigest()[:20]
    name = f"{digest}.mp3"
    path = os.path.join(folder, name)
    if os.path.isfile(path) and os.path.getsize(path) > 0:
        os.utime(path)  # recently used: keep it in the cache
        return _web_path(name)
    tmp = path + ".part"
    try:
        asyncio.run(_save(text, voice, tmp))
        if not os.path.isfile(tmp) or os.path.getsize(tmp) == 0:
            raise RuntimeError("Edge TTS returned no audio")
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            try:
                os.remove(tmp)
            except OSError:
                pass
    _trim_cache(folder)
    return _web_path(name)


async def list_voices() -> List[str]:
    """Every Edge voice id (network call; for the settings picker)."""
    import edge_tts

    voices = await asyncio.wait_for(edge_tts.list_voices(), timeout=_TIMEOUT_SEC)
    return sorted(str(v.get("ShortName")) for v in voices if v.get("ShortName"))
