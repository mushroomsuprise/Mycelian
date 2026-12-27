# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Tests for modules/ui_tab_registry.py: the single list of the window's tabs."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from modules import ui_tab_registry as reg, ui_tab_transitions  # noqa: E402
from modules.uiwindows import tab_visibility  # noqa: E402


def test_labels_are_unique_and_every_tab_has_an_icon():
    for specs in (reg.MAIN_TABS, reg.SETTINGS_TABS, reg.CHATBOT_TABS):
        names = reg.labels(specs)
        assert len(names) == len(set(names))
        assert all(spec.icon or spec.service for spec in specs)
    assert reg.MAIN_TAB_LABELS[0] == "Activity Feed" and reg.MAIN_TAB_LABELS[-1] == "Settings"
    assert reg.SETTINGS_TAB_LABELS[-1] == "About"


def test_service_tabs_use_the_brand_icon():
    twitch = next(spec for spec in reg.SETTINGS_TABS if spec.label == "Twitch")
    assert twitch.tab_icon() and twitch.tab_icon() != twitch.icon
    theme = next(spec for spec in reg.SETTINGS_TABS if spec.label == "Theme")
    assert theme.tab_icon() == "palette"


def test_other_helpers_read_the_registry():
    assert ui_tab_transitions.MAIN_TAB_ORDER == reg.MAIN_TAB_LABELS
    assert ui_tab_transitions.SETTINGS_TAB_ORDER == reg.SETTINGS_TAB_LABELS
    assert tab_visibility._MAIN_TAB_LABELS == frozenset(reg.MAIN_TAB_LABELS)
    assert tab_visibility._CHATBOT_SUB_TABS == frozenset(reg.CHATBOT_TAB_LABELS)


def test_every_settings_page_is_in_one_group():
    assert len(set(reg.SETTINGS_TAB_LABELS)) == len(reg.SETTINGS_TAB_LABELS)
    assert reg.settings_group_of("OBS") == "Streaming" and reg.settings_group_of("nope") == ""
    assert set(reg.RENAMED_SETTINGS_TABS.values()) <= set(reg.SETTINGS_TAB_LABELS)
    assert not set(reg.RENAMED_SETTINGS_TABS) & set(reg.SETTINGS_TAB_LABELS)
