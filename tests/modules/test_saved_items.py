# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Tests for modules/saved_items.py: the stored, ordered list behind presets and sound pads."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pytest  # noqa: E402

from modules import database_manager  # noqa: E402
from modules.saved_items import SavedItems  # noqa: E402


def clean(raw):
    return {"name": raw["name"]} if raw.get("name") else None


@pytest.fixture
def docs(monkeypatch):
    state = {"docs": {}, "ok": True, "write": True}

    def set_data(path, value):
        if state["write"]:
            state["docs"][path] = value
        return state["write"]

    monkeypatch.setattr(database_manager, "get_data_checked", lambda path: (state["docs"].get(path), state["ok"]))
    monkeypatch.setattr(database_manager, "set_data", set_data)
    return state


def test_add_edit_move_delete_and_reload(docs):
    store = SavedItems("X/list", clean)
    a, b = store.save({"name": "A"}), store.save({"name": "B", "junk": 1})
    assert a["id"] != b["id"] and "junk" not in b
    assert store.save({"id": a["id"], "name": "A2"})["id"] == a["id"]
    assert [i["name"] for i in store.all()] == ["A2", "B"]
    assert store.move(b["id"], -1) and not store.move(b["id"], -1) and not store.move("nope", 1)
    assert [i["name"] for i in SavedItems("X/list", clean).all()] == ["B", "A2"]
    assert store.find(a["id"])["name"] == "A2" and store.find("a2")["id"] == a["id"]
    assert store.find("") is None and store.find(None) is None
    assert store.delete(a["id"]) and [i["name"] for i in store.all()] == ["B"]


def test_callers_get_copies(docs):
    store = SavedItems("X/list", clean)
    store.save({"name": "A"})
    store.all()[0]["name"] = "changed"
    assert store.all()[0]["name"] == "A"


def test_unreadable_database_is_never_overwritten(docs):
    docs["docs"]["X/list"] = {"items": [{"id": "1", "name": "Keep"}]}
    docs["ok"] = False
    store = SavedItems("X/list", clean)
    assert store.all() == [] and store.save({"name": "New"}) is None and not store.delete("1")
    assert docs["docs"]["X/list"]["items"] == [{"id": "1", "name": "Keep"}]
    docs["ok"] = True  # back again: the saved list shows without a restart
    assert [i["name"] for i in store.all()] == ["Keep"]


def test_failed_write_invalid_items_and_limit(docs):
    store = SavedItems("X/list", clean, limit=1)
    assert store.save({"name": ""}) is None
    docs["write"] = False
    assert store.save({"name": "A"}) is None and store.all() == []
    docs["write"] = True
    assert store.save({"name": "A"}) and store.save({"name": "B"}) is None


def test_bad_rows_are_skipped(docs):
    docs["docs"]["X/list"] = {"items": ["text", {"id": "1"}, {"id": "2", "name": "Fine"}]}
    assert [i["id"] for i in SavedItems("X/list", clean).all()] == ["2"]
