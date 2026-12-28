# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Tests for modules/uiwindows/tabs/app_settings_styles.py: the App Settings stylesheet is well-formed."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from _css_checks import assert_colors_follow_the_theme, assert_well_formed_css, css_selectors  # noqa: E402

from modules.uiwindows.tabs.app_settings_styles import APP_SETTINGS_CSS as CSS  # noqa: E402


def test_well_formed():
    assert_well_formed_css(CSS)


def test_selectors_use_module_prefix():
    assert any(".aps" in s for s in css_selectors(CSS))


def test_colors_come_from_theme_variables():
    assert_colors_follow_the_theme(CSS, "aps")
