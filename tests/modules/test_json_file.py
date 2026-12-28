# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Tests for modules/json_file.py: settings files are read whatever encoding they were saved in."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
for _path in (str(ROOT), str(ROOT / "tests")):
    if _path not in sys.path:
        sys.path.insert(0, _path)

import json  # noqa: E402

import pytest  # noqa: E402

from modules import json_file  # noqa: E402

DATA = {"greeting": "Grüße, 日本 \U0001f344"}


@pytest.mark.parametrize("encoding", ["utf-8", "utf-8-sig"])
def test_utf8_with_and_without_a_byte_order_mark(tmp_path, encoding):
    path = tmp_path / "x.json"
    path.write_text(json.dumps(DATA, ensure_ascii=False), encoding=encoding)
    assert json_file.read_json_file(path) == DATA
    assert json_file.read_json_file(str(path)) == DATA


def test_a_file_from_an_older_windows_version(tmp_path, monkeypatch):
    monkeypatch.setattr(json_file.locale, "getencoding", lambda: "cp1252")
    path = tmp_path / "x.json"
    path.write_bytes('{"name": "Zoë"}'.encode("cp1252"))
    assert json_file.read_json_file(path) == {"name": "Zoë"}


def test_errors_are_the_ones_open_and_json_give(tmp_path):
    with pytest.raises(FileNotFoundError):
        json_file.read_json_file(tmp_path / "none.json")
    broken = tmp_path / "broken.json"
    broken.write_text("{", encoding="utf-8")
    with pytest.raises(json.JSONDecodeError):
        json_file.read_json_file(broken)
