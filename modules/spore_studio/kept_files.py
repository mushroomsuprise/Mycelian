# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Where Spore Studio keeps what can be brought back: ``data/spore_studio/``.

==============  =========================================  ======================
``drafts/``     unsaved work (``unsaved_work.py``)         not in backups
``versions/``   earlier versions (``earlier_versions.py``) in backups
``bin/``        deleted templates (``template_bin.py``)    not in backups
``backdrop/``   a picture (``canvas_background.py``)       not in backups
==============  =========================================  ======================

None of it is in exports or packs, which only read ``templates/`` and ``assets/``.

What is kept holds names of templates as they were then. :func:`note_rename` remembers every rename
and :func:`bring_up_to_date` repeats the later ones on something old, so its pictures, rules and
shared counters still lead somewhere.
"""

from __future__ import annotations

import json
import logging
import os
import re
import time
from typing import Any, Dict, List, Optional, Tuple

from ..hub_safe_lock import HubSafeLock
from ..overlay_names import rewrite
from ..path_utils import get_data_path

logger = logging.getLogger(__name__)

FOLDER = os.path.join("data", "spore_studio")
_RENAMES = "renames.json"
_MAX_RENAMES = 300

# File names made from template names, which older templates may fill with almost anything.
_UNSAFE_RE = re.compile(r'[^\w \-]')

_lock = HubSafeLock()


def folder(*parts: str) -> str:
    """A path in ``data/spore_studio``. Nothing is created."""
    return get_data_path(os.path.join(FOLDER, *parts))


def file_stem(name: str) -> str:
    """A file or folder name for a template or scene, the same on every system."""
    text = str(name or "").strip()
    return _UNSAFE_RE.sub(lambda m: f"%{ord(m.group()):04x}", text)[:150] or "_"


def read_json(path: str) -> Optional[Dict[str, Any]]:
    """The object in a file, None when it isn't there or can't be read."""
    try:
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as exc:
        logger.warning("Could not read %s: %s", path, exc)
        return None
    return data if isinstance(data, dict) else None


def write_json(path: str, data: Dict[str, Any]) -> None:
    """Write the whole file or leave the old one."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(data, fh, ensure_ascii=False, separators=(",", ":"))
        os.replace(tmp, path)
    except BaseException:
        remove_file(tmp)
        raise


def remove_file(path: str) -> bool:
    """False when the file is still there."""
    try:
        os.remove(path)
    except FileNotFoundError:
        return True
    except OSError as exc:
        logger.warning("Could not remove %s: %s", path, exc)
        return False
    return True


def _renames() -> List[Dict[str, Any]]:
    rows = (read_json(folder(_RENAMES)) or {}).get("renames")
    return [r for r in rows if isinstance(r, dict)] if isinstance(rows, list) else []


def note_rename(old: str, new: str, events: Dict[str, str]) -> None:
    """A template has a new name. ``events``: ``{old event: new event}`` of its keys and controls."""
    path = folder(_RENAMES)
    with _lock:
        rows = _renames()
        if not rows and os.path.exists(path):
            logger.warning("The list of renamed templates can't be read, so %s isn't added", new)
            return
        rows.append({"old": old, "new": new, "events": dict(events), "at": time.time()})
        try:
            write_json(path, {"renames": rows[-_MAX_RENAMES:]})
        except OSError:
            logger.warning("Could not remember that %s is now %s", old, new, exc_info=True)


def renames_since(since: float) -> List[Tuple[Dict[str, str], Dict[str, str]]]:
    """``({old name: new name}, {old event: new event})`` of every rename after ``since``, oldest first."""
    with _lock:
        rows = _renames()
    out = []
    for row in rows:
        try:
            if float(row.get("at") or 0) > since and row.get("old") and row.get("new"):
                out.append(({str(row["old"]): str(row["new"])}, dict(row.get("events") or {})))
        except (TypeError, ValueError):
            logger.debug("Skipped a damaged rename", exc_info=True)
    return out


def bring_up_to_date(value: Any, since: float) -> Any:
    """``value`` (a model, settings or scene) kept at ``since``, with the renames that came after it."""
    for names, events in renames_since(since):
        value = rewrite(value, names, events)
    return value
