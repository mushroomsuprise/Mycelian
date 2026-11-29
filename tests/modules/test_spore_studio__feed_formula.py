# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Data feed formulas (Python mirror). The same cases run against the JS engine in
tests/js/feed_formula.test.mjs, so both sides agree."""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pytest  # noqa: E402

from modules.spore_studio import feed_formula as ff  # noqa: E402

CASES = json.loads((ROOT / "tests" / "fixtures" / "feed_formula_cases.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("case", CASES["cases"], ids=[c["src"] or "<empty>" for c in CASES["cases"]])
def test_shared_cases(case):
    ok, message, pos = ff.check(case["src"])
    if "error" in case or "error_prefix" in case:
        assert not ok
        if "error" in case:
            assert message == case["error"]
        else:
            assert message.startswith(case["error_prefix"])
        if "pos" in case:
            assert pos == case["pos"]
        return
    assert ok, message
    got = ff.run(case["src"], CASES["context"])
    want = case["value"]
    if isinstance(want, bool) or isinstance(want, str):
        assert got == want
    else:
        assert got == pytest.approx(want)


def test_random_functions_use_the_given_source():
    assert ff.run("random(1, 6)", {}, rand=lambda: 0.0) == 1
    assert ff.run("random(1, 6)", {}, rand=lambda: 0.9999) == 6
    assert ff.run("random(6, 1)", {}, rand=lambda: 0.5) == 4
    assert ff.run("randomf(1, 2)", {}, rand=lambda: 0.5) == 1.5


def test_fields_and_run_number():
    assert ff.fields("{a} * pick({b}, 1:{c}, else:{a})") == ["a", "b", "c"]
    assert ff.fields("oops(") == []
    assert ff.run_number("{x} * 2", {"x": "4"}) == 8
    assert ff.run_number("bad formula ((", {}) == 0
