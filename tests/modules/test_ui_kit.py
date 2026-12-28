# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Tests for modules/ui_kit.py: shared escape/icon helpers and the layout re-exports."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pytest  # noqa: E402

from modules import ui_kit  # noqa: E402


def test_esc_and_icon_span():
    assert ui_kit.esc(None) == "" and ui_kit.esc('<b a="1">') == "&lt;b a=&quot;1&quot;&gt;"
    assert ui_kit.icon_span("bolt", "cx-icon") == '<span class="cx-icon" aria-hidden="true">bolt</span>'
    assert ui_kit.icon_span("x<", hidden=False) == '<span class="material-icons">x&lt;</span>'


def test_layout_pieces_come_from_integration_ui():
    from modules.uiwindows.tabs import integration_ui

    assert ui_kit.section is integration_ui.section and ui_kit.CopyRow is integration_ui.CopyRow
    with pytest.raises(AttributeError):
        ui_kit.not_a_thing  # noqa: B018


def test_tabs_share_one_escape_helper():
    from modules.uiwindows import chatbot_cards, customsources, editor_variables
    from modules.uiwindows.tabs import integration_ui

    assert chatbot_cards._esc is ui_kit.esc and customsources._esc is ui_kit.esc
    assert editor_variables.esc is ui_kit.esc and integration_ui.esc is ui_kit.esc


def test_gone_means_never_built_or_closed():
    from types import SimpleNamespace

    assert ui_kit.gone(None) and ui_kit.gone(SimpleNamespace(is_deleted=True))
    assert not ui_kit.gone(SimpleNamespace(is_deleted=False)) and not ui_kit.gone(object())


@pytest.mark.parametrize("base, taken, expected", [
    ("Raid", [], "Raid copy"),
    ("Raid", ["raid COPY"], "Raid copy 2"),
    ("Raid", ["Raid copy", "Raid copy 2", "Raid copy 4", None, ""], "Raid copy 3"),
    ("  Raid ", [], "Raid copy"),
    ("", [], "Item copy"), ("   ", [], "Item copy"), (None, ["item copy"], "Item copy 2"),
])
def test_copy_name_is_free_and_readable(base, taken, expected):
    assert ui_kit.copy_name(base, taken, "Item") == expected
