# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Tests for modules/spore_studio/kept_files.py."""

from __future__ import annotations

import sys
import time
from pathlib import Path

if str(Path(__file__).resolve().parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parent))

import pytest  # noqa: E402

from modules.spore_studio import kept_files as kf  # noqa: E402


@pytest.fixture(autouse=True)
def scratch(tmp_path, monkeypatch):
    monkeypatch.setattr(kf, "get_data_path", lambda rel: str(tmp_path / rel))
    return tmp_path / "data" / "spore_studio"


def test_a_name_never_leaves_the_folder_and_stays_different():
    stems = [kf.file_stem(n) for n in ("../../etc", "a/b", "a\\b", "a:b", "a.b", "my overlay", "", "..")]
    assert not any(c in s for s in stems for c in "/\\.:")
    assert len(set(stems)) == len(stems) and stems[5] == "my overlay"


def test_a_file_is_written_whole_or_not_at_all(scratch, monkeypatch):
    path = scratch / "x.json"
    kf.write_json(str(path), {"a": 1})
    with pytest.raises(TypeError):
        kf.write_json(str(path), {"a": object()})
    assert kf.read_json(str(path)) == {"a": 1} and [p.name for p in scratch.iterdir()] == ["x.json"]


def test_what_cant_be_read_is_none(scratch):
    scratch.mkdir(parents=True)
    (scratch / "bad.json").write_text("{", encoding="utf-8")
    (scratch / "list.json").write_text("[]", encoding="utf-8")
    assert [kf.read_json(str(scratch / n)) for n in ("bad.json", "list.json", "none.json")] == [None] * 3


def test_later_renames_are_repeated_in_order_and_earlier_ones_are_not():
    kf.note_rename("x", "never", {})
    time.sleep(0.02)
    since = time.time()
    time.sleep(0.02)
    kf.note_rename("a", "b", {"a_go": "b_go"})
    kf.note_rename("b", "c", {"b_go": "c_go"})
    value = {"src": "/assets/a/p.png", "event": "a_go", "other": "/assets/x/p.png"}
    assert kf.bring_up_to_date(value, since) == {"src": "/assets/c/p.png", "event": "c_go", "other": "/assets/x/p.png"}


def test_a_damaged_list_of_renames_isnt_replaced(scratch):
    scratch.mkdir(parents=True)
    (scratch / "renames.json").write_text("{broken", encoding="utf-8")
    kf.note_rename("a", "b", {})
    assert (scratch / "renames.json").read_text(encoding="utf-8") == "{broken"
