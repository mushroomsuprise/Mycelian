# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Tests for modules/uiwindows/file_picker_styles.py: the file picker stylesheet is well-formed."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import pytest  # noqa: E402

from _css_checks import assert_colors_follow_the_theme, assert_well_formed_css, css_selectors  # noqa: E402

from modules.uiwindows.file_picker_styles import FILE_PICKER_CSS as CSS  # noqa: E402


def test_well_formed():
    assert_well_formed_css(CSS)


def test_selectors_use_module_prefix():
    assert any(".fpk" in s for s in css_selectors(CSS))


def test_colors_come_from_theme_variables():
    assert_colors_follow_the_theme(CSS, "fpk")


@pytest.mark.parametrize("bad", [
    "", ".a { color: red; ", ".a { color red; }", ".a { color: red; } }", "{ color: red; }", ".a { width: calc(1px; }",
    ".a { content: 'x; }", "/* note .a { color: red; }", "<style>.a { color: red; }</style>",
])
def test_the_shared_check_rejects_bad_css(bad):
    with pytest.raises(AssertionError):
        assert_well_formed_css(bad)


@pytest.mark.parametrize("bad", [".a { color: red; }", ".a { color: var(--other); }", ".a { color: var(--fpk-x, #123456); }"])
def test_the_shared_check_rejects_fixed_colors(bad):
    with pytest.raises(AssertionError):
        assert_colors_follow_the_theme(bad, "fpk")
