# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""
Persisted layout for Connectors tab: root-level folders and connector ordering.

Stored at database path ``connectors_layout`` (separate from connector definitions).
"""

from __future__ import annotations

import logging
import uuid
from copy import deepcopy
from typing import Any, Dict, List, Optional, Set, Tuple

from . import database_manager
from .notification_engine import nav_actions_main_tab, notify

logger = logging.getLogger(__name__)

LAYOUT_PATH = "connectors_layout"
LAYOUT_VERSION = 1


# True after a read of LAYOUT_PATH failed (a failed read looks like an empty
# layout). save_layout re-reads it first so folders are never wiped.
_layout_read_failed = False


def default_layout() -> Dict[str, Any]:
    return {"version": LAYOUT_VERSION, "root_items": [], "folders": {}}


def load_layout() -> Dict[str, Any]:
    global _layout_read_failed
    raw, ok = database_manager.get_data_checked(LAYOUT_PATH)
    if not ok:
        _layout_read_failed = True
        logger.warning(
            "%s could not be read; it will be re-read before it is saved", LAYOUT_PATH
        )
    else:
        # A good read: what the UI now holds is the full layout again, so a
        # save replaces it (merging would undo this session's moves).
        _layout_read_failed = False
    return _parse_layout(raw)


def _parse_layout(raw: Any) -> Dict[str, Any]:
    if not isinstance(raw, dict) or not raw:
        return default_layout()
    layout = default_layout()
    if raw.get("version") == LAYOUT_VERSION:
        layout["root_items"] = list(raw.get("root_items") or [])
        folders = raw.get("folders") or {}
        if isinstance(folders, dict):
            layout["folders"] = {
                str(k): {
                    "name": str(v.get("name") or "Folder"),
                    "connector_ids": [
                        str(x) for x in (v.get("connector_ids") or []) if x
                    ],
                }
                for k, v in folders.items()
                if isinstance(v, dict)
            }
    return layout


def _merge_into_stored(stored: Dict[str, Any], layout: Dict[str, Any]) -> Dict[str, Any]:
    """Stored layout as the base, plus what ``layout`` added on top of an empty one.

    ``layout`` was built from a failed (empty) read, so its folders and root rows
    the stored copy lacks are the user's later changes. Connectors it put in a
    new folder leave their stored spot; other new connectors go at the end.
    """
    merged = deepcopy(stored)
    folders = merged.setdefault("folders", {})
    root_items = merged.setdefault("root_items", [])
    new_folders = {
        fid: spec
        for fid, spec in (layout.get("folders") or {}).items()
        if fid not in folders and isinstance(spec, dict)
    }
    moved = {str(cid) for spec in new_folders.values() for cid in spec.get("connector_ids") or []}
    if moved:

        def _moved_row(item: Any) -> bool:
            parsed = _normalize_root_item(item)
            return bool(parsed) and parsed[0] == "connector" and parsed[1] in moved

        root_items[:] = [item for item in root_items if not _moved_row(item)]
        for spec in folders.values():
            spec["connector_ids"] = [
                cid for cid in spec.get("connector_ids") or [] if str(cid) not in moved
            ]
    folders.update(deepcopy(new_folders))
    placed: Set[str] = set()
    for item in root_items:
        parsed = _normalize_root_item(item)
        if parsed:
            placed.add(parsed[1])
    for spec in folders.values():
        placed.update(str(cid) for cid in spec.get("connector_ids") or [])
    for item in layout.get("root_items") or []:
        parsed = _normalize_root_item(item)
        if not parsed:
            continue
        kind, iid = parsed
        if kind == "folder" and iid in new_folders and iid not in placed:
            root_items.append({"kind": "folder", "id": iid})
            placed.add(iid)
        elif kind == "connector" and iid not in placed:
            root_items.append({"kind": "connector", "id": iid})
            placed.add(iid)
    return merged


def save_layout(layout: Dict[str, Any]) -> bool:
    global _layout_read_failed
    if _layout_read_failed:
        raw, ok = database_manager.get_data_checked(LAYOUT_PATH)
        if not ok:
            logger.warning(
                "Not saving %s: it could not be read from the database", LAYOUT_PATH
            )
            return False
        stored = _parse_layout(raw)
        if stored.get("root_items") or stored.get("folders"):
            layout = _merge_into_stored(stored, layout)
        _layout_read_failed = False
        logger.info("Re-read %s after a failed load; local changes kept", LAYOUT_PATH)
    try:
        payload = {
            "version": LAYOUT_VERSION,
            "root_items": list(layout.get("root_items") or []),
            "folders": {
                k: {
                    "name": str(v.get("name") or "Folder"),
                    "connector_ids": list(v.get("connector_ids") or []),
                }
                for k, v in (layout.get("folders") or {}).items()
                if isinstance(v, dict)
            },
        }
        # Reported here with layout context, not by the database layer.
        with database_manager.quiet_notifications():
            ok = database_manager.set_data(LAYOUT_PATH, payload)
            problem = database_manager.last_write_problem()
        if ok is False:
            logger.error("Saving the connectors layout failed: the database write returned False")
            reason = ": ".join(str(p) for p in problem if p) if problem else ""
            _notify_layout_save_failed(
                f"Database write returned no success for {LAYOUT_PATH}" + (f" ({reason})" if reason else "")
            )
            return False
        return True
    except Exception as e:
        logger.error(f"Error saving connectors layout: {e}", exc_info=True)
        _notify_layout_save_failed(f"{type(e).__name__}: {e}")
        return False


def _notify_layout_save_failed(details: str) -> None:
    notify(
        "Folders and the order of your connectors may go back to how they were after a restart. "
        "The connectors themselves are not affected.",
        type="warning",
        source="connectors",
        title="Couldn't save the Connectors layout",
        hint="Check Settings → Database, then move a connector again to retry.",
        details=details,
        actions=nav_actions_main_tab("Connectors"),
        dedupe_key="connectors:layout_save",
        dedupe_cooldown_sec=300,
    )


def _normalize_root_item(item: Any) -> Optional[Tuple[str, str]]:
    if not isinstance(item, dict):
        return None
    kind = item.get("kind")
    iid = item.get("id")
    if kind not in ("connector", "folder") or not iid:
        return None
    return str(kind), str(iid)


def layout_connector_ids(layout: Dict[str, Any]) -> Set[str]:
    """Every connector id the layout mentions, on the main grid or in a folder."""
    rows = [_normalize_root_item(item) for item in layout.get("root_items") or []]
    ids = {row[1] for row in rows if row and row[0] == "connector"}
    for spec in (layout.get("folders") or {}).values():
        ids.update(str(cid) for cid in spec.get("connector_ids") or [])
    return ids


def reconcile_layout(
    layout: Dict[str, Any], existing_ids: Set[str]
) -> Dict[str, Any]:
    """Return a new layout dict synced with connector ids present in the manager."""
    out = deepcopy(layout)
    if out.get("version") != LAYOUT_VERSION:
        out = default_layout()

    folders: Dict[str, Any] = dict(out.get("folders") or {})
    # Filter folder member lists to known ids only (dedupe within folder)
    for fid, spec in list(folders.items()):
        if not isinstance(spec, dict):
            del folders[fid]
            continue
        seen: Set[str] = set()
        new_ids: List[str] = []
        for cid in spec.get("connector_ids") or []:
            s = str(cid)
            if s in existing_ids and s not in seen:
                new_ids.append(s)
                seen.add(s)
        spec["name"] = str(spec.get("name") or "Folder")
        spec["connector_ids"] = new_ids
        if not new_ids:
            del folders[fid]

    root_items_raw = list(out.get("root_items") or [])
    root_items: List[Dict[str, str]] = []
    occupied: Set[str] = set()

    for item in root_items_raw:
        parsed = _normalize_root_item(item)
        if not parsed:
            continue
        kind, iid = parsed
        if kind == "connector":
            if iid not in existing_ids or iid in occupied:
                continue
            root_items.append({"kind": "connector", "id": iid})
            occupied.add(iid)
        else:  # folder
            if iid not in folders:
                continue
            members = folders[iid].get("connector_ids") or []
            if not members:
                del folders[iid]
                continue
            # drop members already placed elsewhere (shouldn't happen)
            filtered: List[str] = []
            for m in members:
                if m in existing_ids and m not in occupied:
                    filtered.append(m)
                    occupied.add(m)
            if not filtered:
                del folders[iid]
                continue
            folders[iid]["connector_ids"] = filtered
            root_items.append({"kind": "folder", "id": iid})

    folder_ids_on_root = {it["id"] for it in root_items if it["kind"] == "folder"}
    for fid in list(folders.keys()):
        if fid not in folder_ids_on_root:
            del folders[fid]

    missing = sorted(existing_ids - occupied)
    for cid in missing:
        root_items.append({"kind": "connector", "id": cid})

    out["folders"] = folders
    out["root_items"] = root_items
    out["version"] = LAYOUT_VERSION
    return out


def find_root_slot_index(layout: Dict[str, Any], connector_id: str) -> int:
    """Index in root_items of the folder or connector row that contains this connector."""
    root_items = layout.get("root_items") or []
    folders = layout.get("folders") or {}
    for idx, item in enumerate(root_items):
        if item.get("kind") == "connector" and item.get("id") == connector_id:
            return idx
        if item.get("kind") == "folder":
            fid = item.get("id")
            spec = folders.get(fid) or {}
            if connector_id in (spec.get("connector_ids") or []):
                return idx
    return len(root_items)


def remove_connector_from_layout(layout: Dict[str, Any], connector_id: str) -> None:
    """Remove connector from root_items and from any folder; drop empty folders from root."""
    root_items: List[Dict[str, str]] = list(layout.get("root_items") or [])
    folders: Dict[str, Any] = dict(layout.get("folders") or {})

    root_items = [
        it for it in root_items if not (it.get("kind") == "connector" and it.get("id") == connector_id)
    ]

    empty_folder_ids: List[str] = []
    for fid, spec in list(folders.items()):
        ids = [c for c in (spec.get("connector_ids") or []) if c != connector_id]
        if not ids:
            empty_folder_ids.append(fid)
            del folders[fid]
        else:
            folders[fid] = {**spec, "connector_ids": ids}

    layout["folders"] = folders
    layout["root_items"] = [
        it
        for it in root_items
        if not (it.get("kind") == "folder" and it.get("id") in empty_folder_ids)
    ]


def merge_into_new_folder(
    layout: Dict[str, Any], dragged_id: str, target_id: str, new_name: str = "New folder"
) -> Tuple[Dict[str, Any], str]:
    """
    Create a new folder with [target_id, dragged_id] at the root slot that held target.
    Returns (mutated layout copy, new_folder_id).
    """
    if dragged_id == target_id:
        return layout, ""

    layout = deepcopy(layout)
    # Take the dragged card out first, so its old slot doesn't shift the
    # target's (dragging A onto B in [A, B, C] gives [Folder, C]).
    remove_connector_from_layout(layout, dragged_id)
    insert_at = find_root_slot_index(layout, target_id)
    remove_connector_from_layout(layout, target_id)

    new_id = str(uuid.uuid4())
    layout.setdefault("folders", {})[new_id] = {
        "name": new_name,
        "connector_ids": [target_id, dragged_id],
    }

    root_items = list(layout.get("root_items") or [])
    # insert_at may be past end after removals; clamp
    insert_at = min(insert_at, len(root_items))
    root_items.insert(insert_at, {"kind": "folder", "id": new_id})
    layout["root_items"] = root_items
    return layout, new_id


def move_connector_to_folder(
    layout: Dict[str, Any], connector_id: str, folder_id: str
) -> Dict[str, Any]:
    layout = deepcopy(layout)
    if folder_id not in (layout.get("folders") or {}):
        return layout
    if not any(
        it.get("kind") == "folder" and it.get("id") == folder_id
        for it in (layout.get("root_items") or [])
    ):
        return layout
    if connector_id in (layout["folders"][folder_id].get("connector_ids") or []):
        # Already there (removing it first would drop a folder left empty)
        return layout

    remove_connector_from_layout(layout, connector_id)

    folders = layout["folders"]
    members: List[str] = list(folders[folder_id].get("connector_ids") or [])
    if connector_id not in members:
        members.append(connector_id)
    folders[folder_id]["connector_ids"] = members
    return layout


def move_connector_to_root(layout: Dict[str, Any], connector_id: str) -> Dict[str, Any]:
    """Remove from folder if present; ensure a root connector entry exists."""
    layout = deepcopy(layout)
    remove_connector_from_layout(layout, connector_id)
    root_items = list(layout.get("root_items") or [])
    root_items.append({"kind": "connector", "id": connector_id})
    layout["root_items"] = root_items
    return layout


def rename_folder(layout: Dict[str, Any], folder_id: str, name: str) -> Dict[str, Any]:
    layout = deepcopy(layout)
    folders = layout.get("folders") or {}
    if folder_id in folders:
        folders[folder_id]["name"] = name.strip() or "Folder"
    layout["folders"] = folders
    return layout


def delete_folder_keep_connectors(layout: Dict[str, Any], folder_id: str) -> Dict[str, Any]:
    """Remove folder from root and release members as root-level connectors (preserve order)."""
    layout = deepcopy(layout)
    folders = dict(layout.get("folders") or {})
    spec = folders.pop(folder_id, None)
    members: List[str] = list((spec or {}).get("connector_ids") or [])

    root_items = list(layout.get("root_items") or [])
    insert_at = len(root_items)
    for i, it in enumerate(root_items):
        if it.get("kind") == "folder" and it.get("id") == folder_id:
            insert_at = i
            break
    root_items = [
        it
        for it in root_items
        if not (it.get("kind") == "folder" and it.get("id") == folder_id)
    ]
    for offset, cid in enumerate(members):
        root_items.insert(insert_at + offset, {"kind": "connector", "id": cid})

    layout["root_items"] = root_items
    layout["folders"] = folders
    return layout


def list_folder_connector_ids(layout: Dict[str, Any], folder_id: str) -> List[str]:
    spec = (layout.get("folders") or {}).get(folder_id) or {}
    return list(spec.get("connector_ids") or [])


def delete_folder_record_only(
    layout: Dict[str, Any], folder_id: str
) -> Tuple[Dict[str, Any], List[str]]:
    """Remove folder from layout without placing members on root. Returns (layout, member_ids)."""
    layout = deepcopy(layout)
    folders = dict(layout.get("folders") or {})
    spec = folders.pop(folder_id, None) or {}
    members: List[str] = list(spec.get("connector_ids") or [])
    layout["folders"] = folders
    layout["root_items"] = [
        it
        for it in (layout.get("root_items") or [])
        if not (it.get("kind") == "folder" and it.get("id") == folder_id)
    ]
    return layout, members


def place_connector_near(
    layout: Dict[str, Any], connector_id: str, target_id: str, after: bool = False
) -> Dict[str, Any]:
    """Move ``connector_id`` right before (or after) ``target_id``.

    It joins the target's folder when the target is inside one, otherwise the main
    grid. Returns a new layout; unknown targets leave the layout unchanged.
    """
    layout = deepcopy(layout)
    if connector_id == target_id:
        return layout
    folders = layout.get("folders") or {}
    target_folder = next(
        (fid for fid, spec in folders.items() if target_id in (spec.get("connector_ids") or [])),
        None,
    )
    on_root = any(
        it.get("kind") == "connector" and it.get("id") == target_id
        for it in (layout.get("root_items") or [])
    )
    if target_folder is None and not on_root:
        return layout

    remove_connector_from_layout(layout, connector_id)

    if target_folder is not None:
        spec = layout["folders"][target_folder]
        ids = [c for c in (spec.get("connector_ids") or []) if c != connector_id]
        at = ids.index(target_id) + (1 if after else 0)
        ids.insert(at, connector_id)
        layout["folders"][target_folder] = {**spec, "connector_ids": ids}
        return layout

    items = list(layout.get("root_items") or [])
    at = next(
        i for i, it in enumerate(items) if it.get("kind") == "connector" and it.get("id") == target_id
    ) + (1 if after else 0)
    items.insert(at, {"kind": "connector", "id": connector_id})
    layout["root_items"] = items
    return layout
