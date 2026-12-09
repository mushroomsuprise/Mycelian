#!/usr/bin/env python3
# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""
mtime-poll watcher for ``assets/{template_name}/``.

The Spore Studio editor needs to know when the user adds, removes, or
modifies asset files outside the editor (drag-drop into the folder, copy
from somewhere else, etc.) so the asset browser can refresh. We use a
simple mtime poll — running templates only have a handful of assets and
this avoids pulling in a new dependency like ``watchdog``.

The poller runs as a Flask-SocketIO **background task** (see
:func:`ensure_background_poller`) so ``socketio.emit`` runs on the same
async model as the web engine (gevent), not a plain ``threading.Thread``.

Public surface:

* :func:`ensure_background_poller` — schedule the global poller (idempotent;
  call from a Socket.IO handler after the server is running).
* :func:`request_snapshot` — return the current asset tree for one template
  (also used by the HTTP endpoint directly).
* :func:`stop_watcher` — request shutdown of the background poller.
"""

from __future__ import annotations

import logging
import os
import re
import subprocess
import sys
import threading
import time
import unicodedata
from typing import Any, Dict, List
from urllib.parse import quote

from ..hub_safe_lock import HubSafeLock
from ..path_utils import get_assets_path, ensure_directory_exists

logger = logging.getLogger(__name__)

# One folder name under assets/. Matches what TemplateConfigParser accepts
# (older and hand-made templates can have spaces or dots), minus characters
# Windows can't put in a folder name.
_TEMPLATE_NAME_RE = re.compile(r'^[^/\\<>:"|?*\x00-\x1f]+$')


_POLL_INTERVAL_SECONDS = 1.5
_IDLE_POLL_INTERVAL_SECONDS = 8.0
_lock = HubSafeLock()
_poller_lock = HubSafeLock()
_poller_started = False
_stop_event = threading.Event()
_known: Dict[str, Dict[str, float]] = {}


_AUDIO_EXTS = {".mp3", ".wav", ".ogg", ".m4a", ".flac"}
_VIDEO_EXTS = {".mp4", ".webm", ".mov", ".m4v"}
_IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg", ".bmp"}
_FONT_EXTS = {".ttf", ".otf", ".woff", ".woff2"}


def _classify(path: str) -> str:
    ext = os.path.splitext(path)[1].lower()
    if ext in _AUDIO_EXTS:
        return "audio"
    if ext in _VIDEO_EXTS:
        return "video"
    if ext in _IMAGE_EXTS:
        return "image"
    if ext in _FONT_EXTS:
        return "font"
    return "other"


def _validated_template_assets_dir(template_name: str) -> str:
    """Return the realpath of ``assets/<name>`` if the name is safe, else raise."""
    if (
        not isinstance(template_name, str)
        or not _TEMPLATE_NAME_RE.fullmatch(template_name)
        or template_name != template_name.strip()
        or template_name.startswith(".")
        or template_name.endswith(".")
    ):
        raise ValueError("Invalid template name")
    root = os.path.realpath(get_assets_path())
    candidate = os.path.realpath(os.path.join(root, template_name))
    if candidate != root and not candidate.startswith(root + os.sep):
        raise ValueError("Invalid template path")
    return candidate


def _scan_template(template_name: str) -> Dict[str, Any]:
    """Walk the assets folder for one template and return a flat file list."""
    template_assets = _validated_template_assets_dir(template_name)
    files: List[Dict[str, Any]] = []
    if os.path.isdir(template_assets):
        for root, _, file_names in os.walk(template_assets):
            for name in file_names:
                full = os.path.join(root, name)
                rel = os.path.relpath(full, template_assets).replace(os.sep, "/")
                try:
                    stat = os.stat(full)
                except OSError:
                    continue
                files.append(
                    {
                        "name": name,
                        "rel_path": rel,
                        "url": asset_url(template_name, rel),
                        "kind": _classify(name),
                        "size": stat.st_size,
                        "mtime": stat.st_mtime,
                    }
                )
    files.sort(key=lambda entry: entry["rel_path"].lower())
    return {
        "template": template_name,
        "root": template_assets,
        "files": files,
        "scanned_at": time.time(),
    }


def _safe_asset_destination(template_name: str, rel_path: str) -> str:
    folder = _validated_template_assets_dir(template_name)
    rel = (rel_path or "").replace("\\", "/").lstrip("/")
    if not rel or rel in (".", "..") or any(part in ("", ".", "..") for part in rel.split("/")):
        raise ValueError("Invalid asset path")
    dest = os.path.realpath(os.path.join(folder, rel))
    root = os.path.realpath(folder)
    if dest != root and not dest.startswith(root + os.sep):
        raise ValueError("Invalid asset path")
    return dest


def asset_url(template_name: str, rel_path: str) -> str:
    """``/assets/<template>/<rel>`` with each path segment percent-encoded.

    Names with ``#``, ``%``, ``?`` or spaces otherwise break as a URL (``a#b.png``
    loads ``a``). The ``/assets/`` route decodes them again.
    """
    parts = [template_name] + str(rel_path or "").split("/")
    return "/assets/" + "/".join(quote(part, safe="") for part in parts)


# Upload takes only the kinds the editor can use; anything else stays out of a
# folder that is served from the app's own address.
_UPLOAD_EXTS = _AUDIO_EXTS | _VIDEO_EXTS | _IMAGE_EXTS | _FONT_EXTS
# Characters no Windows/macOS/Linux file name can safely hold, plus control characters.
_BAD_FILENAME_CHARS_RE = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_WINDOWS_RESERVED_NAMES = frozenset(
    ["CON", "PRN", "AUX", "NUL"]
    + [f"COM{i}" for i in range(1, 10)]
    + [f"LPT{i}" for i in range(1, 10)]
)
_MAX_UPLOAD_STEM = 120


def _fold_name(name: str) -> str:
    """Compare names the way case-insensitive (Windows/macOS) file systems do."""
    return unicodedata.normalize("NFC", name).casefold()


def _clean_upload_name(filename: Any) -> str:
    """One safe file name from an uploaded name, or ValueError.

    Drops any folder part (``/`` or ``\\`` from any OS), replaces characters other
    systems refuse, trims trailing dots/spaces (Windows drops them) and refuses
    types the editor can't use.
    """
    raw = str(filename or "").replace("\\", "/").rsplit("/", 1)[-1]
    name = unicodedata.normalize("NFC", raw)
    name = _BAD_FILENAME_CHARS_RE.sub("_", name).strip().rstrip(". ")
    stem, ext = os.path.splitext(name)
    if not stem or stem.startswith("."):
        raise ValueError("Invalid file name")
    if ext.lower() not in _UPLOAD_EXTS:
        raise ValueError(
            f"“{name}” can't be added: the assets folder takes images, sounds, videos and fonts."
        )
    if stem.split(".")[0].strip().upper() in _WINDOWS_RESERVED_NAMES:
        stem = "_" + stem
    return stem[:_MAX_UPLOAD_STEM].rstrip(". ") + ext


def save_uploaded_asset(template_name: str, filename: str, data: bytes) -> Dict[str, Any]:
    """Write one file into ``assets/<template>/`` and return a fresh snapshot.

    A name already in the folder is never overwritten: the new file is saved as
    ``name-1.ext`` (``-2``, ...). The snapshot's ``saved_as`` is the name used.
    """
    name = _clean_upload_name(filename)
    folder = _validated_template_assets_dir(template_name)
    ensure_directory_exists(folder)
    try:
        taken = {_fold_name(entry) for entry in os.listdir(folder)}
    except OSError:
        taken = set()
    stem, ext = os.path.splitext(name)
    for n in range(1000):
        candidate = name if n == 0 else f"{stem}-{n}{ext}"
        if _fold_name(candidate) in taken:
            continue
        dest = _safe_asset_destination(template_name, candidate)
        try:
            # "x": fail rather than replace a file that appeared since the listing.
            with open(dest, "xb") as handle:
                try:
                    handle.write(data)
                except BaseException:
                    handle.close()
                    os.remove(dest)
                    raise
        except FileExistsError:
            continue
        snapshot = request_snapshot(template_name)
        snapshot["saved_as"] = candidate
        return snapshot
    raise ValueError("Too many files with that name. Rename the file and upload it again.")


def delete_asset(template_name: str, rel_path: str) -> Dict[str, Any]:
    """Remove one asset file and return a fresh snapshot."""
    dest = _safe_asset_destination(template_name, rel_path)
    if os.path.isfile(dest):
        os.remove(dest)
    return request_snapshot(template_name)


def reveal_assets_folder(template_name: str) -> str:
    """Open the template asset folder in the system file manager."""
    folder = _validated_template_assets_dir(template_name)
    ensure_directory_exists(folder)
    if sys.platform == "darwin":
        subprocess.Popen(["open", folder])
    elif sys.platform == "win32":
        os.startfile(folder)  # type: ignore[attr-defined]
    else:
        subprocess.Popen(["xdg-open", folder])
    return folder


def request_snapshot(template_name: str) -> Dict[str, Any]:
    """
    Return the current asset tree for ``template_name``.

    Always reads from disk; do NOT cache here because the HTTP endpoint
    that calls this is the user's explicit "refresh" path.
    """
    if template_name:
        ensure_directory_exists(_validated_template_assets_dir(template_name))
    return _scan_template(template_name)


def _broadcast_changes(template_name: str, snapshot: Dict[str, Any]) -> None:
    """Push the new snapshot to any connected editor over Socket.IO."""
    try:
        from .. import web_engine as web_engine_module
    except Exception:
        return
    inst = getattr(web_engine_module, "web_engine_instance", None)
    if inst is None:
        return
    sio = getattr(inst, "socketio", None)
    if sio is None:
        return
    try:
        sio.emit(
            "spore_studio_assets_changed",
            {"template": template_name, "snapshot": snapshot},
        )
    except Exception as e:
        logger.warning("Failed to emit spore_studio_assets_changed: %s", e)


def _watched_templates() -> List[str]:
    """Templates with active preview/editor sessions (see WebEngine registry)."""
    try:
        from .. import web_engine

        inst = getattr(web_engine, "web_engine_instance", None)
        if inst is not None and hasattr(inst, "get_assets_watch_templates"):
            active = inst.get_assets_watch_templates()
            if active:
                return list(active)
    except Exception as e:
        logger.debug("assets watcher template list fallback: %s", e)
    return []


def _poll_once() -> None:
    watched = _watched_templates()
    if not watched:
        return
    for template_name in watched:
        try:
            snapshot = _scan_template(template_name)
        except ValueError:
            continue
        signature: Dict[str, float] = {
            f["rel_path"]: f["mtime"] for f in snapshot["files"]
        }
        with _lock:
            previous = _known.get(template_name)
            _known[template_name] = signature
        if previous is None:
            continue
        if previous != signature:
            _broadcast_changes(template_name, snapshot)


def _seed_baseline() -> None:
    with _lock:
        for template_name in _watched_templates():
            try:
                snapshot = _scan_template(template_name)
            except ValueError:
                continue
            _known[template_name] = {
                f["rel_path"]: f["mtime"] for f in snapshot["files"]
            }


def _background_poll_loop(socketio: Any) -> None:
    global _poller_started
    try:
        logger.debug("Spore Studio assets watcher loop starting")
        _seed_baseline()
        while not _stop_event.is_set():
            watched = _watched_templates()
            if watched:
                try:
                    _poll_once()
                except Exception as e:
                    logger.warning("Spore Studio assets watcher poll failed: %s", e)
            if _stop_event.is_set():
                break
            delay = (
                _POLL_INTERVAL_SECONDS if watched else _IDLE_POLL_INTERVAL_SECONDS
            )
            try:
                socketio.sleep(delay)
            except Exception:
                break
    finally:
        with _poller_lock:
            _poller_started = False


def ensure_background_poller(socketio: Any) -> None:
    """
    Schedule the mtime poller once (idempotent).

    Must be called from the Socket.IO stack after ``socketio.run`` is
    active — typically the first ``connect`` handler.
    """
    global _poller_started
    with _poller_lock:
        if _poller_started:
            return
        _stop_event.clear()
        _poller_started = True
    try:
        socketio.start_background_task(_background_poll_loop, socketio)
    except Exception as e:
        with _poller_lock:
            _poller_started = False
        logger.warning("Could not schedule Spore Studio assets poller: %s", e)
        return
    logger.info("Spore Studio assets watcher started (Socket.IO background task)")


def start_watcher() -> None:
    """
    Deprecated: the poller is scheduled via :func:`ensure_background_poller`
    on the first websocket ``connect``. Kept for compatibility with older
    call sites (no-op).
    """
    logger.debug(
        "start_watcher() is deprecated; use ensure_background_poller from connect"
    )


def stop_watcher() -> None:
    """Signal the background poller to stop (used during application shutdown)."""
    _stop_event.set()
