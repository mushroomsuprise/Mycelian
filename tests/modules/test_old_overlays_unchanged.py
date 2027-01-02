#!/usr/bin/env python3
# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""
An overlay saved before a block got a new setting compiles to the blocks it always had.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
for entry in (str(ROOT), str(ROOT / "tests" / "modules")):
    if entry not in sys.path:
        sys.path.insert(0, entry)

import _old_overlay_models as old  # noqa: E402
import pytest  # noqa: E402

_BEFORE = json.loads(Path(old.DATA).read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def now():
    return old.compiled()


@pytest.mark.parametrize("block", sorted(_BEFORE["blocks"]))
def test_the_block_is_the_same(now, block):
    assert now["blocks"][block] == _BEFORE["blocks"][block]


def test_the_script_lines_are_the_same(now):
    assert now["in_page"] and now["script"] == _BEFORE["script"]


def test_source_settings_keep_their_ids_and_values(now):
    assert now["settings"] == _BEFORE["settings"]
