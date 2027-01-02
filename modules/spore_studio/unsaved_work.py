# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Unsaved work of the Spore Studio editor, kept so a crash or a power cut doesn't lose it.

The editor sends what is open a few seconds after the last change (:func:`keep`) and drops it after
a save or when the user discards it (:func:`drop`). On opening, :func:`offer` says whether there is
something newer than the saved file; only the user's answer puts it back.

One draft per template or scene. ``owner`` is the editor window that wrote it, so a window that
saves doesn't drop what another one still has unsaved.
"""

from __future__ import annotations

import logging
import os
import time
from typing import Any, Dict, Optional

from ..hub_safe_lock import HubSafeLock
from . import kept_files

logger = logging.getLogger(__name__)

TEMPLATE, SCENE = "template", "scene"
KINDS = (TEMPLATE, SCENE)
KEEP_DAYS = 30
MAX_BYTES = 20 * 1024 * 1024

# Made by the server for each load; never part of the work itself.
_NOT_WORK = ("preview_mocks", "editor_session", "loaded_revision", "draft")

_lock = HubSafeLock()


def _path(kind: str, name: str) -> str:
    if kind not in KINDS:
        raise ValueError("Unknown kind of draft")
    return kept_files.folder("drafts", f"{kind}_{kept_files.file_stem(name)}.json")


def _work(model: Dict[str, Any]) -> Dict[str, Any]:
    return {key: value for key, value in model.items() if key not in _NOT_WORK}


def keep(kind: str, name: str, model: Dict[str, Any], *, owner: str = "", revision: str = "", now: Optional[float] = None) -> float:
    """Write the draft and return its time. ``revision``: the saved version the work started from."""
    saved_at = time.time() if now is None else now
    path = _path(kind, name)
    with _lock:
        kept_files.write_json(path, {"kind": kind, "name": name, "saved_at": saved_at, "owner": str(owner or "")[:80],
                                     "revision": str(revision or ""), "model": _work(model)})
    return saved_at


def read(kind: str, name: str) -> Optional[Dict[str, Any]]:
    """``{name, saved_at, owner, revision, model}``, None without a usable draft."""
    with _lock:
        draft = kept_files.read_json(_path(kind, name))
    if not draft or not isinstance(draft.get("model"), dict) or not isinstance(draft.get("saved_at"), (int, float)):
        return None
    return draft


def drop(kind: str, name: str, *, owner: str = "") -> bool:
    """Forget the draft; with ``owner`` only when that window wrote it. True when none is left."""
    path = _path(kind, name)
    with _lock:
        if owner:
            draft = kept_files.read_json(path)
            if draft and draft.get("owner") and draft.get("owner") != owner:
                return False
        return kept_files.remove_file(path)


def _saved_model(kind: str, name: str) -> Optional[Dict[str, Any]]:
    if kind == SCENE:
        from .containers import load_container

        return load_container(name)
    from .template_parser_back import load_sidecar

    return load_sidecar(name)


def _saved_file(kind: str, name: str) -> str:
    if kind == SCENE:
        from .containers import container_path

        return container_path(name)
    from ..template_config_parser import TemplateConfigParser
    from .template_parser_back import _spore_sidecar_path

    path = _spore_sidecar_path(name)
    return path if os.path.isfile(path) else TemplateConfigParser().get_config_path(name)


def offer(kind: str, name: str, *, revision: str = "") -> Optional[Dict[str, Any]]:
    """The draft to offer when ``name`` opens: ``{saved_at, older, file_saved_at, owner, model}``, or None.

    ``older``: the template was saved after the draft was started, so the draft lacks that save.
    """
    draft = read(kind, name)
    if draft is None:
        return None
    model = draft["model"]
    if model == _work(_saved_model(kind, name) or {}):
        drop(kind, name)  # saved, and the power went before the draft was dropped
        return None
    try:
        file_saved_at = os.path.getmtime(_saved_file(kind, name))
    except (OSError, ValueError):
        file_saved_at = 0.0
    if kind == TEMPLATE and draft.get("revision") and revision:
        from .template_versions import same_layout

        older = not same_layout(draft["revision"], revision)
    else:
        older = file_saved_at > draft["saved_at"]
    model = kept_files.bring_up_to_date(model, draft["saved_at"])
    model["template_name" if kind == TEMPLATE else "route"] = name
    return {"saved_at": draft["saved_at"], "older": older, "file_saved_at": file_saved_at,
            "owner": str(draft.get("owner") or ""), "model": model}


def renamed(kind: str, old: str, new: str, *, before: str = "", after: str = "") -> None:
    """The draft goes along with a rename. What is in it is brought up to date when it is offered.

    ``before`` and ``after``: the revisions of the saved layout, which a rename writes again.
    """
    source, target = _path(kind, old), _path(kind, new)
    with _lock:
        draft = kept_files.read_json(source) if source != target else None
        if draft is None:
            return
        draft["name"] = new
        if after and draft.get("revision") == before:
            draft["revision"] = after
        try:
            kept_files.write_json(target, draft)
        except OSError:
            logger.warning("The unsaved work of %s couldn't follow its new name", old, exc_info=True)
            return
        kept_files.remove_file(source)


def clean_up(now: Optional[float] = None) -> None:
    """Drop drafts nobody came back for."""
    too_old = (time.time() if now is None else now) - KEEP_DAYS * 86400
    base = kept_files.folder("drafts")
    try:
        entries = os.listdir(base)
    except OSError:
        return
    for entry in entries:
        path = os.path.join(base, entry)
        try:
            if os.path.isfile(path) and os.path.getmtime(path) < too_old:
                kept_files.remove_file(path)
        except OSError:
            continue
