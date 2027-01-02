# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Cutting a Firebase tree into the paths the app reads, and that no path in the code is missing."""

from __future__ import annotations

import ast
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pytest  # noqa: E402

from modules.database_paths import DOCUMENTS, FOLDERS, split_node  # noqa: E402

CALLS = {"get_data", "get_data_checked", "set_data", "update_data", "delete_data"}
PATH = re.compile(r"[A-Za-z_]+(/[A-Za-z_]+)*/?")


def _texts(node):
    """The fixed start of every string in *node*: of ``f"Alerts/Settings/{name}"`` that is "Alerts/Settings/"."""
    if isinstance(node, ast.JoinedStr):
        first = node.values[0]
        if isinstance(first, ast.Constant) and isinstance(first.value, str) and "/" in first.value:
            yield first.value[:first.value.rindex("/") + 1]
        return
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        yield node.value
    for child in ast.iter_child_nodes(node):
        yield from _texts(child)


def stored_paths():
    """{path: file} for the database calls with a literal path, ``*_PATH`` constants and ``*_paths`` tables."""
    found = {}
    for file in sorted((ROOT / "modules").rglob("*.py")):
        source = file.read_text(encoding="utf-8-sig")
        if "database_manager" not in source and "stored_state" not in source:
            continue
        for node in ast.walk(ast.parse(source)):
            texts = []
            if isinstance(node, ast.Call) and node.args:
                name = getattr(node.func, "attr", getattr(node.func, "id", ""))
                if name in CALLS:
                    texts = list(_texts(node.args[0]))
            elif isinstance(node, (ast.Assign, ast.AnnAssign)) and node.value is not None:
                targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                names = [getattr(t, "attr", getattr(t, "id", "")) for t in targets]
                if any(n.endswith("_PATH") for n in names) and isinstance(node.value, (ast.Constant, ast.JoinedStr)):
                    texts = list(_texts(node.value))
                elif any(n in ("_paths", "_alert_paths") for n in names) and isinstance(node.value, ast.Dict):
                    texts = [t for value in node.value.values for t in _texts(value)]
            found.update({t: file.name for t in texts if PATH.fullmatch(t)})
    return found


PATHS = stored_paths()


def test_the_scan_finds_the_known_kinds():
    assert {"AppSettings", "connectors", "Connectors/LastErrors", "Alerts/BitAlerts", "Alerts/AlertStorage/",
            "BotData/Commands"} <= set(PATHS)


@pytest.mark.parametrize("path", sorted(PATHS))
def test_every_path_in_the_code_survives_a_copy_from_firebase(path):
    """A new path belongs in modules/database_paths.py, or a move from Firebase puts its data elsewhere."""
    parts = path.rstrip("/").split("/")
    folders = ["/".join(parts[:i]) for i in range(1, len(parts) + (1 if path.endswith("/") else 0))]
    missing = [f for f in folders if f not in FOLDERS]
    assert missing == [], f"{PATHS[path]}: add {missing} to FOLDERS"
    if len(parts) == 1 and not path.endswith("/"):
        assert path in DOCUMENTS or path in FOLDERS, f"{PATHS[path]}: add {path!r} to DOCUMENTS"


def test_folders_and_documents_dont_overlap():
    assert not FOLDERS & DOCUMENTS
    assert all(f.rpartition("/")[0] in FOLDERS for f in FOLDERS if "/" in f)


def test_split():
    tree = {"Settings": {"rules": {"rules": [1]}}, "AlertStorage": {"a": {"id": "a"}}, "BitAlerts": {"x": {"y": 1}}}
    assert split_node("Alerts", tree) == {
        "Alerts/Settings/rules": {"rules": [1]}, "Alerts/AlertStorage/a": {"id": "a"}, "Alerts/BitAlerts": {"x": {"y": 1}}}
    assert split_node("connectors", {"c1": {"name": "A"}}) == {"connectors": {"c1": {"name": "A"}}}
    assert split_node("AppSettings", {"nested": {"x": 1}}) == {"AppSettings": {"nested": {"x": 1}}}


def test_split_of_numbered_keys():
    """Firebase sends a dict with the keys 0, 1, 2… as a list."""
    assert split_node("Alerts", {"AlertStorage": [None, {"id": "1"}]}) == {"Alerts/AlertStorage/1": {"id": "1"}}


def test_split_keeps_overlay_data_both_ways():
    assert split_node("MyOverlay", {"scores": {"a": 1}, "title": "x"}) == {
        "MyOverlay": {"scores": {"a": 1}, "title": "x"}, "MyOverlay/scores": {"a": 1}}
    assert split_node("Count", 5) == {"Count": 5} and split_node("BotData", 5) == {"BotData": 5}
