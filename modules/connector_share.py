# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Export connectors to a ``.mycelian-connector`` file and import them again.

File format (JSON)::

    {"format": "mycelian-connectors", "version": 1, "exported_at": 1732900000.0,
     "folder": "Optional folder name", "connectors": [<stored connector form>, ...]}

Export strips what belongs to this computer only: run counts, last-run times, the
webhook key and the connector's last error. Import never trusts the file:

* every connector, trigger and action gets a new ID, and the name is made unique;
* imported connectors start switched off;
* a webhook trigger gets a fresh key;
* actions that run or switch another connector of the file point at its imported copy;
* connectors with a trigger this version doesn't know are skipped, and actions it
  doesn't know are dropped, each with a plain reason;
* actions that can touch this computer (run a command, write a file, web request,
  key press) are listed so the UI can ask before importing.
"""

from __future__ import annotations

import json
import secrets
import time
import uuid
from copy import deepcopy
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

EXTENSION = ".mycelian-connector"
FORMAT = "mycelian-connectors"
VERSION = 1
MAX_FILE_BYTES = 2 * 1024 * 1024
MAX_CONNECTORS = 500

# action_type -> plain label for the "this file can …" warning
RISKY_ACTIONS = {
    "execute_command": "Run a command",
    "write_file": "Write to a file",
    "api_call": "Web request",
    "key_press": "Press keys",
}

# Actions with a ``connector`` (an ID, or a name in old data) that they run or switch.
LINK_ACTIONS = ("run_connector", "set_connector_enabled")

_RUNTIME_KEYS = ("last_triggered", "trigger_count")


class ShareError(Exception):
    """A file that can't be exported or imported; the message is safe to show."""


@dataclass
class ImportPreview:
    connectors: List[Dict[str, Any]] = field(default_factory=list)
    skipped: List[Tuple[str, str]] = field(default_factory=list)  # (name, reason)
    dropped_actions: List[Tuple[str, str]] = field(default_factory=list)  # (connector name, action type)
    risky: List[Tuple[str, str]] = field(default_factory=list)  # (connector name, action label)
    folder: str = ""


def _new_secret() -> str:
    return secrets.token_urlsafe(24)


def clean_for_export(data: Dict[str, Any]) -> Dict[str, Any]:
    """The stored form of one connector without what belongs to this computer."""
    out = deepcopy(data)
    for key in _RUNTIME_KEYS:
        out.pop(key, None)
    out.pop("created_at", None)
    meta = dict(out.get("metadata") or {})
    for key in [k for k in meta if str(k).startswith("_") or k in ("last_error", "last_error_at")]:
        meta.pop(key, None)
    out["metadata"] = meta
    trigger = out.get("trigger")
    if isinstance(trigger, dict):
        for key in _RUNTIME_KEYS:
            trigger.pop(key, None)
        if "secret_key" in trigger:
            trigger["secret_key"] = ""
    return out


def build_export(connector_dicts: Iterable[Dict[str, Any]], folder: str = "") -> Dict[str, Any]:
    payload: Dict[str, Any] = {
        "format": FORMAT,
        "version": VERSION,
        "exported_at": time.time(),
        "connectors": [clean_for_export(d) for d in connector_dicts if isinstance(d, dict)],
    }
    if folder:
        payload["folder"] = str(folder)
    return payload


def export_file(connector_dicts: Iterable[Dict[str, Any]], path: str, folder: str = "") -> str:
    payload = build_export(connector_dicts, folder)
    if not payload["connectors"]:
        raise ShareError("There's nothing to export.")
    target = Path(path)
    target.write_text(json.dumps(payload, indent=2, ensure_ascii=False, default=str), encoding="utf-8")
    return str(target)


def safe_file_stem(name: str, fallback: str = "connector") -> str:
    stem = "".join(c if c.isalnum() or c in " _-" else "_" for c in str(name or "")).strip()
    return stem[:60] or fallback


def free_path(folder: Path, name: str) -> Path:
    stem = safe_file_stem(name)
    path = folder / f"{stem}{EXTENSION}"
    n = 2
    while path.exists():
        path = folder / f"{stem} {n}{EXTENSION}"
        n += 1
    return path


def _known_types() -> Tuple[set, set]:
    from .connector_core import ActionType, TriggerType

    return {t.value for t in TriggerType}, {a.value for a in ActionType}


def parse_payload(payload: Any) -> ImportPreview:
    """Check a decoded file and prepare what would be imported (nothing is saved)."""
    if not isinstance(payload, dict) or payload.get("format") != FORMAT:
        raise ShareError("This isn't a Mycelian connector file.")
    try:
        version = int(payload.get("version") or 0)
    except (TypeError, ValueError):
        version = 0
    if version < 1:
        raise ShareError("This connector file is damaged (no version).")
    if version > VERSION:
        raise ShareError("This file was made by a newer Mycelian. Update Mycelian, then import it again.")
    items = payload.get("connectors")
    if not isinstance(items, list) or not items:
        raise ShareError("This file has no connectors in it.")
    if len(items) > MAX_CONNECTORS:
        raise ShareError(f"This file has more than {MAX_CONNECTORS} connectors.")
    triggers, actions = _known_types()
    preview = ImportPreview(folder=str(payload.get("folder") or "")[:60])
    for raw in items:
        if not isinstance(raw, dict):
            preview.skipped.append(("(unnamed)", "it isn't a connector"))
            continue
        name = str(raw.get("name") or "").strip()[:100] or "Imported connector"
        trigger = raw.get("trigger")
        if not isinstance(trigger, dict) or str(trigger.get("trigger_type") or "") not in triggers:
            kind = trigger.get("trigger_type") if isinstance(trigger, dict) else None
            preview.skipped.append(
                (name, f"its trigger ({kind}) isn't in this version of Mycelian" if kind else "it has no trigger")
            )
            continue
        kept_actions = []
        for act in raw.get("actions") or []:
            kind = str(act.get("action_type") or "") if isinstance(act, dict) else ""
            if kind not in actions:
                preview.dropped_actions.append((name, kind or "unknown"))
                continue
            kept_actions.append(act)
            if kind in RISKY_ACTIONS:
                preview.risky.append((name, RISKY_ACTIONS[kind]))
        data = deepcopy(raw)
        data["name"] = name
        data["actions"] = deepcopy(kept_actions)
        preview.connectors.append(data)
    return preview


def read_import(path: str) -> ImportPreview:
    p = Path(path)
    try:
        size = p.stat().st_size
    except OSError:
        raise ShareError("That file couldn't be opened.") from None
    if size > MAX_FILE_BYTES:
        raise ShareError("That file is too big to be a connector file.")
    try:
        payload = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ValueError):
        raise ShareError("This isn't a Mycelian connector file (it couldn't be read).") from None
    return parse_payload(payload)


def unique_name(base: str, taken: set) -> str:
    base = (base or "").strip() or "Imported connector"
    if base not in taken:
        return base
    n = 2
    while f"{base} ({n})" in taken:
        n += 1
    return f"{base} ({n})"


def _links(data: Dict[str, Any]) -> List[Dict[str, Any]]:
    """The actions of a stored connector that run or switch a connector."""
    return [a for a in data.get("actions") or []
            if isinstance(a, dict) and a.get("action_type") in LINK_ACTIONS and str(a.get("connector") or "").strip()]


def _link_key(ref: Any, connectors: List[Dict[str, Any]]) -> Optional[int]:
    """Which of *connectors* an action means, by ID or else by name (like the action itself); None: none of them."""
    ref = str(ref).strip()
    by_id = [i for i, c in enumerate(connectors) if str(c.get("connector_id") or "") == ref]
    by_name = [i for i, c in enumerate(connectors) if str(c.get("name") or "").casefold() == ref.casefold()]
    return next(iter(by_id + by_name), None)


def relink(data: Dict[str, Any], connectors: List[Dict[str, Any]], new_ids: List[str]) -> None:
    """Point *data*'s actions at the copies (*new_ids*) of *connectors*. Links to other connectors stay."""
    for action in _links(data):
        index = _link_key(action["connector"], connectors)
        if index is not None:
            action["connector"] = new_ids[index]


def broken_links(preview: ImportPreview, known: Iterable[str]) -> List[str]:
    """Names of connectors that run or switch one that is neither in the file nor in *known* (IDs and names here)."""
    here = {str(k).casefold() for k in known}
    return [str(c.get("name") or "") for c in preview.connectors
            if any(_link_key(a["connector"], preview.connectors) is None and str(a["connector"]).strip().casefold() not in here
                   for a in _links(c))]


def prepare_for_install(data: Dict[str, Any], taken_names: set, new_id: str = "") -> Dict[str, Any]:
    """New IDs, unique name, switched off, fresh webhook key, no run history."""
    out = deepcopy(data)
    new_id = new_id or str(uuid.uuid4())
    out["connector_id"] = new_id
    out["name"] = unique_name(str(out.get("name") or ""), taken_names)
    out["enabled"] = False
    out["created_at"] = time.time()
    out["last_triggered"] = 0
    out["trigger_count"] = 0
    out["metadata"] = {k: v for k, v in dict(out.get("metadata") or {}).items() if not str(k).startswith("_")}
    trigger = out.get("trigger")
    if isinstance(trigger, dict):
        trigger["trigger_id"] = str(uuid.uuid4())
        trigger["last_triggered"] = 0
        trigger.pop("trigger_count", None)
        if "connector_id" in trigger:
            trigger["connector_id"] = new_id
        if str(trigger.get("trigger_type")) == "webhook" or "secret_key" in trigger:
            trigger["secret_key"] = _new_secret()
    for action in out.get("actions") or []:
        if isinstance(action, dict):
            action["action_id"] = str(uuid.uuid4())
    return out


def install(preview: ImportPreview, manager: Any) -> Tuple[List[str], List[Tuple[str, str]]]:
    """Add the previewed connectors. Returns (new connector IDs, [(name, reason) that failed])."""
    taken = {getattr(c, "name", "") for c in manager.get_all_connectors().values()}
    added: List[str] = []
    failed: List[Tuple[str, str]] = []
    new_ids = [str(uuid.uuid4()) for _ in preview.connectors]
    for data, new_id in zip(preview.connectors, new_ids):
        prepared = prepare_for_install(data, taken, new_id)
        relink(prepared, preview.connectors, new_ids)
        connector = manager.connector_from_dict(prepared)
        if connector is None:
            failed.append((prepared["name"], "its settings couldn't be read"))
            continue
        if not manager.add_connector(connector):
            failed.append((prepared["name"], "it couldn't be saved"))
            continue
        taken.add(prepared["name"])
        added.append(prepared["connector_id"])
    return added, failed


def add_folder(layout: Dict[str, Any], name: str, connector_ids: List[str]) -> Dict[str, Any]:
    """A copy of *layout* with a new folder holding *connector_ids* at the end of the grid."""
    layout = deepcopy(layout)
    ids = set(connector_ids)
    root = [
        it for it in (layout.get("root_items") or [])
        if not (isinstance(it, dict) and it.get("kind") == "connector" and it.get("id") in ids)
    ]
    folders = layout.setdefault("folders", {})
    for spec in folders.values():
        if isinstance(spec, dict):
            spec["connector_ids"] = [c for c in spec.get("connector_ids") or [] if c not in ids]
    folder_id = str(uuid.uuid4())
    folders[folder_id] = {"name": name or "Imported", "connector_ids": list(connector_ids)}
    root.append({"kind": "folder", "id": folder_id})
    layout["root_items"] = root
    return layout


def describe_preview(preview: ImportPreview, known: Iterable[str] = ()) -> List[str]:
    """Plain lines for the confirm dialog. *known*: IDs and names of the connectors that are here already."""
    lines: List[str] = []
    n = len(preview.connectors)
    lines.append(f"{n} connector{'s' if n != 1 else ''} will be added, switched off.")
    if preview.skipped:
        lines.append("Skipped: " + "; ".join(f"“{name}” ({why})" for name, why in preview.skipped[:5])
                     + (f" and {len(preview.skipped) - 5} more" if len(preview.skipped) > 5 else ""))
    if preview.dropped_actions:
        kinds = sorted({kind for _n, kind in preview.dropped_actions})
        lines.append(f"{len(preview.dropped_actions)} action(s) this version doesn't know were left out ({', '.join(kinds)}).")
    broken = broken_links(preview, known)
    if broken:
        names = ", ".join(f"“{n}”" for n in broken[:5]) + (f" and {len(broken) - 5} more" if len(broken) > 5 else "")
        lines.append(f"{names} run{'s' if len(broken) == 1 else ''} or switch{'es' if len(broken) == 1 else ''} a connector that "
                     "isn't in this file. Pick another one in that action after importing.")
    return lines


def risky_summary(preview: ImportPreview) -> Optional[str]:
    if not preview.risky:
        return None
    labels = sorted({label for _n, label in preview.risky})
    return ("This file has actions that can change things on your computer: " + ", ".join(labels)
            + ". Only import it if you trust where it came from, and check those actions before turning it on.")
