# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Media for blocks that are pasted into another template.

A block copied in one template shows pictures, sounds and fonts from that template's assets folder.
Pasted somewhere else it would depend on that folder: deleting the first template would break the
second. So the files come along: they are copied to ``assets/<template>/from_<other>/`` and the
blocks point there, the same way a shared template brings its media (:mod:`modules.template_extras`).

Nothing that is already there is changed. A file that came along before is used again.
"""

from __future__ import annotations

import filecmp
import logging
import os
import shutil
import urllib.parse
from typing import Any, Dict, List, Set, Tuple

from . import assets_watcher

logger = logging.getLogger(__name__)

MAX_BLOCKS = 2000


def _same_file(a: str, b: str) -> bool:
    try:
        return filecmp.cmp(a, b, shallow=False)
    except OSError:
        return False


def _own_files(template_name: str, root: str) -> List[Tuple[str, str]]:
    """The template's files, without the ones an earlier paste brought that are still the same."""
    folder = os.path.join(root, template_name)
    own = []
    for entry in assets_watcher.request_snapshot(template_name)["files"]:
        rel = entry["rel_path"]
        source = rel[len("from_"):] if rel.startswith("from_") and "/" in rel else ""
        full = os.path.join(folder, *rel.split("/"))
        if source and _same_file(os.path.join(root, *source.split("/")), full):
            continue
        own.append((rel, full))
    return own


def _missing(template_name: str, model: Any, root: str) -> List[str]:
    """Files of other templates the blocks still name that aren't on this computer."""
    from ..template_extras import _address_pattern

    pattern = _address_pattern()
    gone: Set[str] = set()

    def walk(node: Any) -> None:
        if isinstance(node, dict):
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)
        elif isinstance(node, str) and "assets/" in node:
            for found in pattern.finditer(node):
                path = urllib.parse.unquote(found.group(1))
                folder = path.partition("/")[0]
                if ".." in path.split("/") or folder in ("default_assets", template_name):
                    continue
                if not os.path.isfile(os.path.join(root, *path.split("/"))):
                    gone.add(path.rpartition("/")[2])

    walk(model)
    return sorted(gone)


def bring_to(template_name: str, elements: Any) -> Dict[str, Any]:
    """Copy the media ``elements`` use from other folders into the template's own.

    Returns ``{elements, copied, missing}``: the blocks pointing at the copies, how many files were
    written, and the names of files that no longer exist. Raises ``ValueError`` with a message for
    the user.
    """
    from ..path_utils import get_assets_path
    from ..template_extras import bring_media

    if not isinstance(elements, list) or not all(isinstance(el, dict) for el in elements) or len(elements) > MAX_BLOCKS:
        raise ValueError("These blocks can't be pasted.")
    assets_watcher._validated_template_assets_dir(template_name)
    root = os.path.realpath(get_assets_path())
    own = _own_files(template_name, root)
    model, _config, files = bring_media(template_name, {"elements": elements}, {}, own)
    copied = 0
    for rel, source in files[len(own):]:
        dest = assets_watcher._safe_asset_destination(template_name, rel)
        if os.path.exists(dest):
            continue  # the same file, from an earlier paste
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        part = f"{dest}.part"
        try:
            shutil.copyfile(source, part)
            os.replace(part, dest)
        except BaseException:
            if os.path.exists(part):
                os.remove(part)
            raise
        copied += 1
    return {"elements": model["elements"], "copied": copied, "missing": _missing(template_name, model, root)}
