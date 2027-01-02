# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Earlier versions of a template, for Template settings → Earlier versions.

A save first puts the version it replaces aside (:func:`keep`): the last ten, plus the last one of
each day for a week. Only the layout is kept, with the values that were set in Source Settings.
Media files aren't, so :func:`load` says which ones a version needs that are gone by now.

Restoring is an edit in the open editor: nothing changes on stream until the user saves, and Undo
goes back.
"""

from __future__ import annotations

import logging
import os
import re
import shutil
import time
from typing import Any, Dict, List, Optional
from urllib.parse import unquote

from ..hub_safe_lock import HubSafeLock
from . import kept_files

logger = logging.getLogger(__name__)

KEEP_LAST = 10
KEEP_DAYS = 7
SAVED, UNSAVED = "saved", "unsaved"

_ID_RE = re.compile(r"^\d{13}$")
_ASSET_RE = re.compile(r"/?assets/([^/\"'?#()]+)/([^\"'?#()]+)")

_lock = HubSafeLock()


def _folder(name: str) -> str:
    return kept_files.folder("versions", kept_files.file_stem(name))


def _ids(name: str) -> List[str]:
    """Newest first. An id is the time the version was saved, in milliseconds."""
    try:
        entries = os.listdir(_folder(name))
    except OSError:
        return []
    return sorted((e[:-5] for e in entries if e.endswith(".json") and _ID_RE.match(e[:-5])), reverse=True)


def _day(version_id: str) -> str:
    return time.strftime("%Y-%m-%d", time.localtime(int(version_id) / 1000))


def _to_keep(ids: List[str], now: float) -> List[str]:
    """Which of ``ids`` (newest first) stay."""
    kept = ids[:KEEP_LAST]
    days = {_day(i) for i in kept}
    oldest = time.strftime("%Y-%m-%d", time.localtime(now - KEEP_DAYS * 86400))
    for version_id in ids[KEEP_LAST:]:
        day = _day(version_id)
        if day >= oldest and day not in days:
            days.add(day)
            kept.append(version_id)
    return kept


def _put_aside(name: str, model: Dict[str, Any], saved_at: float, kind: str, now: float) -> None:
    with _lock:
        ids = _ids(name)
        # Never in the future and never before the newest one, whatever the file's date says.
        version_id = max(int(min(saved_at, now) * 1000), int(ids[0]) + 1 if ids else 0)
        folder = _folder(name)
        if ids and (kept_files.read_json(os.path.join(folder, f"{ids[0]}.json")) or {}).get("model") == model:
            return  # the save after it failed, and this is the next try
        kept_files.write_json(os.path.join(folder, f"{version_id:013d}.json"),
                              {"name": name, "kind": kind, "saved_at": saved_at, "model": model})
        ids = [f"{version_id:013d}", *ids]
        for old in set(ids) - set(_to_keep(ids, now)):
            kept_files.remove_file(os.path.join(folder, f"{old}.json"))


def _saved(name: str) -> Dict[str, Any]:
    """The saved layout as the editor would open it, Source Settings changes included."""
    from . import template_parser_back as back

    model = back.parse_existing(name)
    back.forget_editor_values(model.pop(back.EDITOR_SESSION, None))
    return model


def keep(name: str, *, now: Optional[float] = None) -> bool:
    """Put the saved template aside before it is replaced. Never stops a save: False when it didn't work."""
    from . import template_parser_back as back

    path = back._spore_sidecar_path(name)
    try:
        saved_at = os.path.getmtime(path)
    except OSError:
        forget(name)  # a new template; what is left is of an older one with this name
        return False
    try:
        model = _saved(name)
        if model.get("legacy") or not (model.get("elements") or str(model.get("advanced_js") or "").strip()):
            return False  # nothing in it yet, as right after making a new template
        _put_aside(name, model, saved_at, SAVED, time.time() if now is None else now)
        return True
    except Exception:
        logger.warning("The earlier version of %s couldn't be kept", name, exc_info=True)
        return False


def keep_unsaved(name: str, model: Dict[str, Any], saved_at: float) -> bool:
    """Unsaved work the user didn't put back but didn't throw away either."""
    try:
        _put_aside(name, model, saved_at, UNSAVED, time.time())
        return True
    except (OSError, TypeError, ValueError):
        logger.warning("The unsaved work of %s couldn't be kept as a version", name, exc_info=True)
        return False


def _read(name: str, version_id: str) -> Optional[Dict[str, Any]]:
    if not _ID_RE.match(str(version_id or "")):
        return None
    with _lock:
        row = kept_files.read_json(os.path.join(_folder(name), f"{version_id}.json"))
    return row if row and isinstance(row.get("model"), dict) else None


def _blocks(model: Any) -> Dict[str, Any]:
    rows = model.get("elements") if isinstance(model, dict) else None
    return {str(e.get("id")): e for e in rows or [] if isinstance(e, dict) and e.get("id")}


def _differences(model: Dict[str, Any], now: Dict[str, Any]) -> Dict[str, List[str]]:
    """Blocks only in the version (``removed`` since), only in the saved one (``added``), and ``changed``."""
    then, today = _blocks(model), _blocks(now)
    return {"removed": [i for i in then if i not in today], "added": [i for i in today if i not in then],
            "changed": [i for i in then if i in today and then[i] != today[i]]}


def _up_to_date(name: str, version_id: str, row: Dict[str, Any]) -> Dict[str, Any]:
    model = kept_files.bring_up_to_date(row["model"], int(version_id) / 1000)
    model["template_name"] = name
    return model


def listing(name: str) -> List[Dict[str, Any]]:
    """Newest first: when it was saved, its size, how many blocks, and what changed since."""
    try:
        now = _saved(name)
    except (OSError, ValueError):
        now = {}
    out = []
    for version_id in _ids(name):
        row = _read(name, version_id)
        if row is None:
            continue
        model = _up_to_date(name, version_id, row)
        design = model.get("design") if isinstance(model.get("design"), dict) else {}
        out.append({"id": version_id, "kind": row.get("kind") or SAVED, "saved_at": row.get("saved_at") or int(version_id) / 1000,
                    "blocks": len(_blocks(model)), "width": design.get("width"), "height": design.get("height"),
                    **_differences(model, now)})
    return out


def missing_media(name: str, model: Any) -> List[str]:
    """Files in ``assets/<name>/`` that the layout uses and that aren't there."""
    from .save_pipeline import get_assets_path

    root = os.path.realpath(os.path.join(get_assets_path(), name))
    missing: List[str] = []

    def walk(node: Any) -> None:
        if isinstance(node, dict):
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)
        elif isinstance(node, str) and "assets/" in node:
            for owner, rel in _ASSET_RE.findall(node):
                rel = unquote(rel).strip()
                full = os.path.realpath(os.path.join(root, rel))
                if unquote(owner) == name and rel not in missing and full.startswith(root + os.sep) and not os.path.isfile(full):
                    missing.append(rel)

    walk(model)
    return missing


def load(name: str, version_id: str) -> Optional[Dict[str, Any]]:
    """``{model, saved_at, kind, missing}`` of one version, None when it is gone."""
    row = _read(name, version_id)
    if row is None:
        return None
    model = _up_to_date(name, version_id, row)
    return {"model": model, "saved_at": row.get("saved_at") or int(version_id) / 1000, "kind": row.get("kind") or SAVED,
            "missing": missing_media(name, model)}


def renamed(old: str, new: str) -> None:
    """The versions go along with a rename."""
    source, target = _folder(old), _folder(new)
    with _lock:
        if source == target or not os.path.isdir(source):
            return
        try:
            if os.path.isdir(target) and not os.path.samefile(source, target):
                shutil.rmtree(target)  # left from another template that had this name
            os.rename(source, target)
        except OSError:
            logger.warning("The earlier versions of %s couldn't follow its new name", old, exc_info=True)


def forget(name: str) -> None:
    with _lock:
        folder = _folder(name)
        if os.path.isdir(folder):
            shutil.rmtree(folder, ignore_errors=True)


def folder_of(name: str) -> str:
    """Where the versions are, for the bin."""
    return _folder(name)
