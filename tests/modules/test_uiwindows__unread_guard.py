# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Tests for modules/uiwindows/unread_guard.py: a page never saves defaults it showed by mistake."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
for _path in (str(ROOT), str(ROOT / "tests")):
    if _path not in sys.path:
        sys.path.insert(0, _path)

import pytest  # noqa: E402

from modules.uiwindows import unread_guard  # noqa: E402


@pytest.fixture
def page(monkeypatch):
    guard = unread_guard.UnreadGuard()
    guard.notes, guard.reloads = [], []
    monkeypatch.setattr(unread_guard, "notify", lambda message, **kw: guard.notes.append(kw["title"]))

    def reload():
        guard.reloads.append(1)
        guard._note_shown(False)

    guard.reload = reload
    return guard


def test_a_normal_page_saves(page):
    page._note_shown(False)
    assert page._save_blocked(False, page.reload) is False
    assert page.notes == [] and page.reloads == []


def test_nothing_is_saved_while_the_settings_are_unread(page):
    page._note_shown(True)
    assert page._save_blocked(True, page.reload) is True
    assert page.notes == ["Settings not saved"] and page.reloads == []


def test_a_page_that_showed_defaults_reloads_first_and_saves_the_next_time(page):
    page._note_shown(True)
    assert page._save_blocked(False, page.reload) is True
    assert page.notes == ["Your saved settings are back"] and page.reloads == [1]
    assert page._save_blocked(False, page.reload) is False
