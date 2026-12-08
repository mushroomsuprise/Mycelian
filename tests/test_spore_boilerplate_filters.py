# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Binding filters in the Spore Studio boilerplates match typed payload values.

Filters typed in the editor used to be saved as text, so a number filter ("10") never
matched the number in an alert payload (10). sporeMatchesFilter now compares numbers and
true/false values as text when their types differ.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
BOILERPLATES = ["queue_alert.html", "instant_alert.html"]


def _matcher_source(name: str) -> str:
    html = (ROOT / "templates" / "_boilerplates" / name).read_text(encoding="utf-8")
    match = re.search(r"function sporeMatchesFilter\(payload, filter\) \{.*?\n        \}\r?\n", html, re.S)
    assert match, f"sporeMatchesFilter not found in {name}"
    return match.group(0)


@pytest.mark.parametrize("name", BOILERPLATES)
def test_filters_match_numbers_and_booleans_saved_as_text(name):
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    cases = [
        [{"raider_count": 10}, {"raider_count": "10"}, True],
        [{"raider_count": 10}, {"raider_count": 10}, True],
        [{"raider_count": 9}, {"raider_count": "10"}, False],
        [{"tier": "3000"}, {"tier": 3000}, True],
        [{"is_gift": True}, {"is_gift": "true"}, True],
        [{"is_gift": False}, {"is_gift": "true"}, False],
        [{"username": "Bob"}, {"username": "bob"}, False],
        [{"obj": {"a": 1}}, {"obj": "[object Object]"}, False],
        [{}, {"username": "bob"}, False],
        [None, {"username": "bob"}, False],
        [{"username": "bob"}, None, True],
    ]
    script = (
        _matcher_source(name)
        + "\nconst cases = " + json.dumps(cases) + ";\n"
        + "console.log(JSON.stringify(cases.map(([p, f]) => sporeMatchesFilter(p, f))));\n"
    )
    out = subprocess.run([node, "-e", script], capture_output=True, text=True, check=True).stdout
    assert json.loads(out) == [c[2] for c in cases]
