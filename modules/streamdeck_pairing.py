# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Pairing code for the Stream Deck plugin's HTTP routes (``/api/streamdeck/*``).

The routes stay open to this computer and the local network (a Stream Deck on a second PC
must keep working; public-internet peers are already refused by ``LocalOnlyMiddleware``).
What this adds is protection against web pages opened in a browser on the network:

* Every request needs the ``X-Mycelian-Pairing`` header holding the pairing code. A web page
  can't send a custom header to another site without a CORS preflight, and these routes
  never approve one (no CORS headers at all).
* Requests that carry a browser ``Origin`` or a cross-site ``Sec-Fetch-Site`` are refused,
  so even "simple" form posts and image loads are turned away.

The Stream Deck plugin sends the code from its own Node process. On this computer Mycelian
writes the code into the installed plugin folder (``pairing.json``) so it pairs by itself;
a Stream Deck on another PC takes the code typed into the action's settings.

The code is stored encrypted under ``App/StreamDeckPairing``.
"""

from __future__ import annotations

import hmac
import json
import logging
import secrets
from pathlib import Path
from typing import Optional

from .hub_safe_lock import HubSafeLock

logger = logging.getLogger(__name__)

DB_PATH = "App/StreamDeckPairing"
HEADER = "X-Mycelian-Pairing"
ROUTE_PREFIX = "/api/streamdeck/"
PAIRING_FILE = "pairing.json"
# No 0/O, 1/I/L: easy to read off the screen and type on another PC.
_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"
_CODE_LEN = 8

_lock = HubSafeLock()
_code: Optional[str] = None


def new_code() -> str:
    raw = "".join(secrets.choice(_ALPHABET) for _ in range(_CODE_LEN))
    return f"{raw[:4]}-{raw[4:]}"


def normalize(code: object) -> str:
    """Upper case without spaces or dashes, so 'abcd efgh' matches 'ABCD-EFGH'."""
    return "".join(ch for ch in str(code or "").upper() if ch.isalnum())


def _load() -> str:
    try:
        from . import database_manager
        from .encryption_utils import ensure_decrypted

        data, found = database_manager.get_data_checked(DB_PATH)
        if found and isinstance(data, dict) and data.get("code"):
            return ensure_decrypted(data["code"]) or ""
    except Exception as exc:
        logger.debug("Stream Deck pairing code load failed: %s", exc)
    return ""


def _save(code: str) -> bool:
    try:
        from . import database_manager
        from .encryption_utils import ensure_encrypted

        return bool(database_manager.set_data(DB_PATH, {"code": ensure_encrypted(code)}))
    except Exception as exc:
        logger.warning("Stream Deck pairing code save failed: %s", exc)
        return False


def get_code() -> str:
    """The current pairing code, made (and saved) on first use."""
    global _code
    with _lock:
        if _code:
            return _code
        code = _load()
        if not code:
            code = new_code()
            _save(code)
        _code = code
        return code


def regenerate() -> str:
    """Make a new code. Plugins on other PCs need the new code typed in again."""
    global _code
    code = new_code()
    with _lock:
        _code = code
        _save(code)
    write_to_installed_plugin()
    return code


def check(value: object) -> bool:
    given = normalize(value)
    if not given:
        return False
    return hmac.compare_digest(given.encode(), normalize(get_code()).encode())


def write_to_installed_plugin(plugin_dir: Optional[Path] = None) -> bool:
    """Write the code into the installed plugin so a Stream Deck on this PC pairs by itself."""
    try:
        if plugin_dir is None:
            from .streamdeck_plugin_utils import get_installed_plugin_dir

            plugin_dir = get_installed_plugin_dir()
        if plugin_dir is None or not Path(plugin_dir).is_dir():
            return False
        target = Path(plugin_dir) / PAIRING_FILE
        payload = json.dumps({"pairingCode": get_code()})
        if target.is_file() and target.read_text(encoding="utf-8", errors="ignore") == payload:
            return True
        target.write_text(payload, encoding="utf-8")
        return True
    except Exception as exc:
        logger.debug("Could not write the Stream Deck pairing file: %s", exc)
        return False


def is_streamdeck_route(path: str) -> bool:
    return (path or "").startswith(ROUTE_PREFIX)


def request_refusal(origin: Optional[str], fetch_site: Optional[str], pairing: Optional[str]):
    """None when a Stream Deck request may continue, else ``(status, body)``.

    A browser page always sends ``Origin`` on cross-origin fetches and posts, and modern
    browsers send ``Sec-Fetch-Site`` on every request, so either marks a request that didn't
    come from the plugin's Node process.
    """
    site = (fetch_site or "").strip().lower()
    if (origin or "").strip() or (site and site != "none"):
        return 403, {
            "success": False,
            "error": "browser_blocked",
            "message": "Stream Deck routes can't be called from a web page.",
        }
    if not check(pairing):
        return 401, {
            "success": False,
            "error": "pairing_required",
            "message": (
                "Enter the pairing code from Mycelian (Settings > App Settings > "
                "Stream Deck plugin) in the Stream Deck action's settings."
            ),
        }
    return None
