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
from typing import Any, Optional

from .hub_safe_lock import HubSafeRLock
from .stored_state import StoredState

logger = logging.getLogger(__name__)

DB_PATH = "App/StreamDeckPairing"
HEADER = "X-Mycelian-Pairing"
ROUTE_PREFIX = "/api/streamdeck/"
PAIRING_FILE = "pairing.json"
# No 0/O, 1/I/L: easy to read off the screen and type on another PC.
_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"
_CODE_LEN = 8


def new_code() -> str:
    raw = "".join(secrets.choice(_ALPHABET) for _ in range(_CODE_LEN))
    return f"{raw[:4]}-{raw[4:]}"


def normalize(code: object) -> str:
    """Upper case without spaces or dashes, so 'abcd efgh' matches 'ABCD-EFGH'."""
    return "".join(ch for ch in str(code or "").upper() if ch.isalnum())


class _StoredCode(StoredState):
    stored_name = "Stream Deck pairing code"
    stored_paths = (DB_PATH,)

    def __init__(self) -> None:
        self._lock = HubSafeRLock()
        self.code = ""

    def load(self) -> str:
        """The saved code, made on first use. While it can't be read: the one the installed plugin
        already has, or one for now that isn't saved."""
        self._read_stored()
        with self._lock:
            if not self.code:
                self.code = _installed_code() or new_code()
            return self.code

    def _apply_stored(self, data: Any) -> None:
        saved = _decrypted(data)
        self.code = saved or self.code or new_code()
        if not saved:
            self._write()

    def _recovered(self) -> None:
        write_to_installed_plugin()

    def _write(self) -> bool:
        try:
            from . import database_manager
            from .encryption_utils import ensure_encrypted

            return bool(database_manager.set_data(DB_PATH, {"code": ensure_encrypted(self.code)}))
        except Exception as exc:
            logger.warning("Stream Deck pairing code save failed: %s", exc)
            return False

    def renew(self) -> bool:
        self.load()
        if not self._may_save():
            return False
        with self._lock:
            self.code = new_code()
            self._write()
        return True


def _decrypted(data: Any) -> str:
    try:
        from .encryption_utils import ensure_decrypted

        return (ensure_decrypted(data["code"]) or "") if isinstance(data, dict) and data.get("code") else ""
    except Exception as exc:
        logger.debug("Stream Deck pairing code load failed: %s", exc)
        return ""


def _installed_code() -> str:
    """The code Mycelian wrote into the installed plugin earlier ("" when there is none)."""
    try:
        from .streamdeck_plugin_utils import get_installed_plugin_dir

        folder = get_installed_plugin_dir()
        if folder is None:
            return ""
        code = json.loads((Path(folder) / PAIRING_FILE).read_text(encoding="utf-8")).get("pairingCode")
        return code if isinstance(code, str) and len(normalize(code)) == _CODE_LEN else ""
    except Exception:
        return ""


_stored = _StoredCode()


def get_code() -> str:
    """The current pairing code, made (and saved) on first use."""
    return _stored.load()


def code_unread() -> bool:
    """True while the saved code couldn't be read, so :func:`get_code` may not be the saved one."""
    _stored.load()
    return _stored.stored_unread


def regenerate() -> str:
    """Make a new code. Plugins on other PCs need the new code typed in again.

    Does nothing while the saved code couldn't be read: that one would come back later.
    """
    if _stored.renew():
        write_to_installed_plugin()
    return get_code()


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
