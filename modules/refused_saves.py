# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Say it when an overlay on another computer wanted to save something.

Overlays can be opened from other computers in the home network, but only pages on the computer
Mycelian runs on may save values or send results to other overlays. Without a word that looks
like a bug: a counter starts over after every reload. One notification per overlay.
"""

from __future__ import annotations

import logging
import time
from typing import Dict
from urllib.parse import unquote, urlsplit

logger = logging.getLogger(__name__)

AGAIN_S = 6 * 3600.0
MAX_TOLD = 200
HINT = ("Open this overlay in OBS on the computer Mycelian runs on. On other computers it still shows alerts and "
        "live values, but what it counts starts over after a reload, and its results don't reach other overlays.")

_told: Dict[str, float] = {}


def overlay_name(referer: str) -> str:
    """The overlay's name from its page address; "" when that isn't known."""
    try:
        name = unquote(urlsplit(str(referer or "")).path).strip("/").split("/")[-1]
    except ValueError:
        return ""
    return name[:80] if name.isprintable() else ""


def refused(referer: str, address: str) -> bool:
    """A save or result from *address* was refused. True when the user was told now."""
    name = overlay_name(referer)
    key = f"{name}@{address}"
    now = time.monotonic()
    if now - _told.get(key, float("-inf")) < AGAIN_S or (key not in _told and len(_told) >= MAX_TOLD):
        return False
    _told[key] = now
    try:
        from .notification_engine import notify

        notify(f"{f'“{name}”' if name else 'An overlay'} runs on another computer ({address}). Only overlays on this "
               "computer may save values or send results.", type="warning", source="overlay_server",
               title="An overlay can't save from another computer", hint=HINT, dedupe_key=f"refused-save:{key}")
    except Exception:
        logger.debug("The refused save could not be shown", exc_info=True)
    return True
