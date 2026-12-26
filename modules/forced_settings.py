# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Template settings a release resets for everyone (FORCE_TEMPLATE_SETTINGS in build.py).

Updates keep each user's template values. When a release has to change one anyway, build.py
adds it to ``forced_settings.json``, which ships with the app::

    {"settings": [{"template": "chat", "id": "BGOpacity", "value": 0.5, "version": "1.15.0"}]}

Mycelian applies the entries it hasn't applied before when it starts, and after an update
that didn't need a restart. Doing it here rather than while files are being merged covers
every way to get a release: the updater (also the one in older versions, which knows nothing
about forced settings), the installers, and updates that skip versions. What was applied is
recorded next to the templates, so a value the user changes afterwards stays theirs.
"""

from __future__ import annotations

import json
import logging
import os
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)

FILE_NAME = "forced_settings.json"
RECORD_NAME = ".forced_settings_applied.json"


def _read_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        return None


def _write_json(path: Path, data: Any) -> None:
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
    os.replace(tmp, path)


def entry_key(entry: Dict[str, Any]) -> str:
    return f"{entry['template']}/{entry['id']}@{entry['version']}"


def load_entries(path: Path) -> List[Dict[str, Any]]:
    """Valid entries of a forced settings file; an empty list when there is none."""
    data = _read_json(path)
    items = data.get("settings") if isinstance(data, dict) else None
    out = []
    for item in items if isinstance(items, list) else []:
        if (
            isinstance(item, dict)
            and all(isinstance(item.get(k), str) and item[k] for k in ("template", "id", "version"))
            and "value" in item
            and Path(item["template"]).name == item["template"]
        ):
            out.append(item)
        else:
            logger.warning("Ignoring an invalid forced template setting: %r", item)
    return out


def apply_forced_settings(source: Path, templates_dir: Path) -> List[str]:
    """Apply entries of ``source`` not applied to ``templates_dir`` yet; returns changed templates."""
    from merge_template_configs import force_setting

    entries = load_entries(source)
    if not entries:
        return []
    record_path = templates_dir / RECORD_NAME
    try:
        record = _read_json(record_path)
    except (OSError, ValueError) as exc:
        logger.warning("Rebuilding the list of applied forced settings: %s", exc)
        record = None
    applied: Dict[str, Any] = record.get("applied", {}) if isinstance(record, dict) else {}
    if not isinstance(applied, dict):
        applied = {}

    by_template: Dict[str, List[Dict[str, Any]]] = {}
    for entry in entries:
        if entry_key(entry) not in applied:
            by_template.setdefault(entry["template"], []).append(entry)
    if not by_template:
        return []

    changed = []
    for template, items in by_template.items():
        path = templates_dir / "template_configs" / f"{template}.json"
        try:
            config = _read_json(path)
            before = json.dumps(config, sort_keys=True)
            replaced = {entry_key(item): force_setting(config, item) for item in items}
            if json.dumps(config, sort_keys=True) != before:
                _write_json(path, config)
                changed.append(template)
                logger.info("Release settings applied to %s: %s", template, replaced)
        except (OSError, ValueError) as exc:
            # Not recorded, so the next start tries again.
            logger.error("Could not apply release settings to %s: %s", template, exc)
            continue
        # The user's old values stay in the record in case they want them back.
        applied.update({key: {"replaced": old} for key, old in replaced.items()})
    try:
        _write_json(record_path, {"applied": applied})
    except OSError as exc:
        logger.error("Could not record applied release settings: %s", exc)
    return changed


def apply_pending(source: Optional[Path] = None, templates_dir: Optional[Path] = None) -> List[str]:
    """Apply this release's forced settings to the installed templates.

    A source checkout is left alone: its template files are the shipped ones.
    """
    from .path_utils import get_resource_path, get_template_path

    if source is None and not getattr(sys, "frozen", False):
        return []
    try:
        return apply_forced_settings(
            source or Path(get_resource_path(FILE_NAME)), templates_dir or Path(get_template_path())
        )
    except Exception:
        logger.exception("Could not apply this release's template settings")
        return []
