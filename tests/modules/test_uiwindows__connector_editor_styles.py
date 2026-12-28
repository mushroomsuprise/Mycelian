# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""uiwindows.connector_editor_styles: the CSS constants are non-empty, well-formed stylesheets."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import pytest  # noqa: E402

from _css_checks import assert_well_formed_css  # noqa: E402

from modules.uiwindows import connector_editor_styles as styles  # noqa: E402

NAMES = [n for n in dir(styles) if n.endswith("_CSS")]


def test_module_exports_css_constants():
    assert NAMES


@pytest.mark.parametrize("name", NAMES)
def test_css_is_well_formed(name):
    assert_well_formed_css(getattr(styles, name))
