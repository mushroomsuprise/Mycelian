# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""The stylesheets of the Clips window are well-formed and cover every class the window and player use."""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pytest  # noqa: E402

from modules.help_system.help_render import promote_color_importance, scope_selectors  # noqa: E402
from modules.uiwindows.clips_styles import CLIPS_CSS, CLIPS_MENU_CSS  # noqa: E402

WINDOW = (ROOT / "modules" / "uiwindows" / "clips_ui.py").read_text(encoding="utf-8")
PLAYER = (ROOT / "assets" / "default_assets" / "clips_player.js").read_text(encoding="utf-8")


@pytest.mark.parametrize("css", [CLIPS_CSS, CLIPS_MENU_CSS, promote_color_importance(scope_selectors(CLIPS_CSS, ".clp"))])
def test_parses_without_errors(css):
    tinycss2 = pytest.importorskip("tinycss2")
    assert css.count("{") == css.count("}") and css.count("/*") == css.count("*/")
    rules = tinycss2.parse_stylesheet(css, skip_comments=True, skip_whitespace=True)
    assert rules and not [r for r in rules if r.type == "error"]
    for rule in (r for r in rules if r.type == "qualified-rule"):
        found = tinycss2.parse_declaration_list(rule.content, skip_comments=True, skip_whitespace=True)
        assert not [d for d in found if d.type == "error"], tinycss2.serialize(rule.prelude)


def test_every_class_is_styled():
    styled = set(re.findall(r"\.(clp[a-z0-9-]*)", CLIPS_CSS + CLIPS_MENU_CSS))
    used = set(re.findall(r"\bclp-[a-z0-9-]*[a-z0-9]\b", WINDOW + PLAYER))
    # Names every button of the player, for the few that look different.
    assert used - styled <= {"clp-pb"} | {c for c in used if c.startswith("clp-pb-")}


def test_menus_open_outside_the_window():
    """Quasar puts menus at the end of the page, where nothing under ``.clp`` reaches them."""
    for selector in re.findall(r"([^{}]+)\{", re.sub(r"/\*.*?\*/", "", CLIPS_MENU_CSS, flags=re.S)):
        assert all(".clp-menu" in part for part in selector.split(",")), selector


def test_colors_come_from_the_theme_except_on_the_video():
    # The star is gold on a dark disc on the picture, in every theme.
    for css in (CLIPS_CSS.replace("#ffc94d", ""), CLIPS_MENU_CSS):
        assert set(c.lower() for c in re.findall(r"#[0-9a-fA-F]{3,8}\b", css)) <= {"#fff", "#000"}
        assert "var(--color-" in css
