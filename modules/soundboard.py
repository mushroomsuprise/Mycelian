# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Soundboard: sound pads that play through the alerts overlay.

The alerts overlay is already in OBS, so sounds reach the stream without a new source. Pads
are saved at ``Soundboard/Pads`` and the overall volume at ``Soundboard/Settings``. Muting or
pausing alerts doesn't affect the soundboard; it has its own volume and :func:`stop_all`.
"""

from __future__ import annotations

import logging
import re
from pathlib import Path
from typing import Any, Dict, Optional, Tuple
from urllib.parse import quote

from .saved_items import Item, SavedItems

logger = logging.getLogger(__name__)

DB_PATH = "Soundboard/Pads"
SETTINGS_PATH = "Soundboard/Settings"
QUICK_PREFIX = "sound:"
STOP_ID = QUICK_PREFIX + "stop"
OVERLAY_ROUTE = "alerts"
EXTENSIONS = (".mp3", ".wav", ".ogg", ".m4a", ".flac", ".aac", ".opus", ".weba")
NOT_OPEN = "The alerts overlay isn't open. Add it to OBS to hear the soundboard."


def _percent(value: Any, default: int = 100) -> int:
    try:
        return max(0, min(100, int(round(float(value)))))
    except (TypeError, ValueError, OverflowError):
        return default


def clean_pad(raw: Item) -> Optional[Item]:
    name = str(raw.get("name") or "").strip()[:40]
    sound = str(raw.get("sound") or "").strip().replace("\\", "/")
    if not name or not sound:
        return None
    color = str(raw.get("color") or "")
    return {"name": name, "sound": sound, "volume": _percent(raw.get("volume", 100)),
            "color": color if re.fullmatch(r"#[0-9a-fA-F]{6}", color) else ""}


_store = SavedItems(DB_PATH, clean_pad)
_volume: Optional[int] = None


def store() -> SavedItems:
    return _store


def options() -> Dict[str, str]:
    return {p["id"]: p["name"] for p in store().all()}


def volume() -> int:
    """Overall soundboard volume, 0-100."""
    global _volume
    if _volume is None:
        try:
            from . import database_manager

            data, ok = database_manager.get_data_checked(SETTINGS_PATH)
        except Exception:
            logger.debug("Soundboard volume could not be read", exc_info=True)
            return 100
        if not ok:
            return 100
        _volume = _percent((data if isinstance(data, dict) else {}).get("volume", 100))
    return _volume


def set_volume(value: Any) -> bool:
    global _volume
    from . import database_manager

    _volume = _percent(value)
    try:
        return bool(database_manager.set_data(SETTINGS_PATH, {"volume": _volume}))
    except Exception:
        logger.warning("Soundboard volume could not be saved", exc_info=True)
        return False


def sound_file(web_path: str) -> Optional[Path]:
    """The file behind ``/assets/...``, or None when it is missing, not a sound or outside assets."""
    from . import path_utils

    if not web_path.startswith("/assets/") or not web_path.lower().endswith(EXTENSIONS):
        return None
    root = Path(path_utils.get_assets_path()).resolve()
    try:
        path = (root / web_path[len("/assets/"):]).resolve()
        return path if path.is_relative_to(root) and path.is_file() else None
    except (OSError, ValueError):
        return None


def _engine() -> Any:
    from . import web_engine

    return web_engine.web_engine_instance


def play(ref: Any) -> Tuple[bool, str]:
    """Play a pad by id or name."""
    pad = store().find(ref)
    if pad is None:
        return False, "That sound no longer exists"
    if sound_file(pad["sound"]) is None:
        return False, f"The file for “{pad['name']}” is missing: {pad['sound']}"
    engine = _engine()
    if engine is None:
        return False, "The overlay server isn't running"
    if OVERLAY_ROUTE not in {route.lower() for route in engine._overlay_connected_routes()}:
        return False, NOT_OPEN
    engine.safe_emit("soundboard_play", {"url": quote(pad["sound"]), "volume": pad["volume"] * volume() / 10000})
    return True, f"Playing “{pad['name']}”"


def stop_all() -> Tuple[bool, str]:
    engine = _engine()
    if engine is None:
        return False, "The overlay server isn't running"
    engine.safe_emit("soundboard_stop", {})
    return True, "Sounds stopped"
