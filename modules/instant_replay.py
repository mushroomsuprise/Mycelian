# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Instant replay: save the OBS replay buffer and play the clip on overlays.

The saved file is served at ``/replay/<token>``. Only files registered here can be
fetched: the token is random and maps to one path, and only video file types are kept.
Overlays get ``instant_replay`` ({url, id, file_name}) and an Instant replay block plays it.

OBS writes the file on the computer it runs on, so this only works when OBS runs on
this computer (or the folder is shared at the same path).
"""

from __future__ import annotations

import logging
import os
import secrets
import threading
import time
from collections import OrderedDict
from typing import Any, Dict, Optional, Tuple

from .hub_safe_lock import HubSafeLock

logger = logging.getLogger(__name__)

VIDEO_TYPES = {
    ".mp4": "video/mp4",
    ".m4v": "video/mp4",
    ".mov": "video/quicktime",
    ".webm": "video/webm",
    ".mkv": "video/x-matroska",
}
_KEEP = 12  # registered replays kept servable
SAVE_TIMEOUT_S = 12.0
MODES = ("save", "last")

_lock = HubSafeLock()
_files: "OrderedDict[str, str]" = OrderedDict()


def register(path: str) -> Optional[str]:
    """Token for *path* (an existing video file), or None."""
    path = os.path.abspath(str(path or ""))
    if os.path.splitext(path)[1].lower() not in VIDEO_TYPES or not os.path.isfile(path):
        return None
    token = secrets.token_urlsafe(12)
    with _lock:
        _files[token] = path
        while len(_files) > _KEEP:
            _files.popitem(last=False)
    return token


def lookup(token: str) -> Optional[str]:
    with _lock:
        path = _files.get(str(token or ""))
    return path if path and os.path.isfile(path) else None


def mimetype_for(path: str) -> str:
    return VIDEO_TYPES.get(os.path.splitext(path)[1].lower(), "application/octet-stream")


def _emit(payload: Dict[str, Any]) -> bool:
    try:
        from . import web_engine

        engine = web_engine.web_engine_instance
        if engine is None:
            return False
        engine.safe_emit("instant_replay", payload)
        return True
    except Exception:
        logger.debug("instant_replay emit failed", exc_info=True)
        return False


def play_file(path: str) -> Tuple[bool, str]:
    """Send a saved replay to overlays."""
    path = str(path or "").strip()
    if not path:
        return False, "No replay has been saved yet."
    ext = os.path.splitext(path)[1].lower()
    if ext not in VIDEO_TYPES:
        return False, f"Overlays can't play {ext or 'this'} files. Set the recording format to MP4 or Fragmented MP4 in OBS."
    if not os.path.isfile(path):
        return False, ("The replay file isn't on this computer. Instant replay needs OBS running on the same "
                       "computer as Mycelian.")
    token = register(path)
    if not token:
        return False, "The replay file couldn't be opened."
    name = os.path.basename(path)
    if not _emit({"url": f"/replay/{token}", "id": token, "file_name": name, "ts": time.time()}):
        return False, "The overlay server isn't running."
    logger.info("Instant replay: playing %s", name)
    return True, name


def _last_saved_path(obs: Any) -> str:
    path = obs.last_replay_path()
    if path:
        return path
    try:
        res = obs.enqueue_obs_request("__last_replay__", {}).result(timeout=6.0)
    except Exception:
        return ""
    if isinstance(res, tuple) and res and res[0] and len(res) > 2:
        return str(res[2] or "")
    return ""


def trigger(mode: str = "save", timeout_s: float = SAVE_TIMEOUT_S) -> Tuple[bool, str]:
    """Blocking: save the replay buffer (mode "save") or reuse the last save ("last"), then play it.

    Call from a worker thread, never the UI thread."""
    from .obs_service import obs_service

    if not obs_service.is_connected():
        return False, "OBS isn't connected (Settings → OBS)."
    if mode == "last":
        return play_file(_last_saved_path(obs_service))
    waiter = obs_service.expect_replay_save()
    try:
        res = obs_service.enqueue_obs_request("save_replay_buffer", {}).result(timeout=timeout_s)
    except Exception as exc:
        return False, f"OBS didn't answer: {exc}"
    if not (isinstance(res, tuple) and res and res[0]):
        err = res[1] if isinstance(res, tuple) and len(res) > 1 else ""
        return False, ("OBS couldn't save a replay. Start the replay buffer first (OBS Settings → Output → "
                       f"Replay Buffer, then Start Replay Buffer). {err}").strip()
    try:
        path = waiter.result(timeout=timeout_s)
    except Exception:
        path = _last_saved_path(obs_service)  # no event client: ask OBS for the last file
    return play_file(path)


def trigger_in_background(mode: str = "save") -> None:
    """Run :func:`trigger` on a daemon thread and log the outcome."""

    def run() -> None:
        ok, msg = trigger(mode if mode in MODES else "save")
        if not ok:
            logger.warning("Instant replay failed: %s", msg)

    threading.Thread(target=run, name="InstantReplay", daemon=True).start()
