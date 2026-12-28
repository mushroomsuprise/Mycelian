# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Tests for modules/uiwindows/tabs/base.py: the tab protocol and what the service pages share."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from types import SimpleNamespace
from typing import Protocol

import pytest

from modules.uiwindows.tabs.base import ServicePageTab, TabBase, event_text


def test_tabbase_is_a_protocol_with_expected_members():
    assert Protocol in TabBase.__mro__ or getattr(TabBase, "_is_protocol", False)
    for member in ("build", "on_enter", "on_exit", "save", "discard"):
        assert callable(getattr(TabBase, member))
    assert TabBase.__annotations__ == {"name": "str", "dirty": "bool"}


def test_protocol_method_stubs_return_none():
    class Impl(TabBase):
        name = "x"
        dirty = False

    impl = Impl()
    assert impl.build(object()) is None
    assert impl.on_enter() is None
    assert impl.on_exit() is None
    assert impl.save() is None
    assert impl.discard() is None
    assert impl.name == "x" and impl.dirty is False


@pytest.mark.parametrize("event, text", [
    ({"value": "abc"}, "abc"), ({"value": 0}, "0"), ({"value": ""}, ""),
    ({"args": "abc"}, "abc"),  # the text itself, not its first character
    ({"args": ["abc", "x"]}, "abc"), ({"value": None, "args": ("abc",)}, "abc"),
    ({"value": ["x"], "args": ["abc"]}, "abc"), ({"args": []}, ""), ({"args": None}, ""), ({}, ""),
])
def test_event_text_is_the_full_text(event, text):
    assert event_text(SimpleNamespace(**event)) == text


class FakeButton:
    text, enabled = "Testing...", False

    def set_text(self, text):
        self.text = text

    def enable(self):
        self.enabled = True


class Page(ServicePageTab):
    name = "Example"
    live_timers = ("_status_timer", "_usage_timer")

    def __init__(self):
        self.dirty = False
        self.calls = []
        self.ui_elements = {}
        self._status_timer = SimpleNamespace(active=True)
        self._usage_timer = None  # not built yet
        self._page = SimpleNamespace(set_active=lambda live: self.calls.append(("page", live)))

    def discard(self):
        self.calls.append("discard")


def test_timers_run_only_while_the_page_shows():
    page = Page()
    page.on_exit()
    assert page._status_timer.active is False and page.calls == [("page", False)]
    page._set_live(True)
    assert page._status_timer.active is True and page.calls[-1] == ("page", True)
    page._page = None  # left before it was built
    page.on_exit()
    assert page._status_timer.active is False


def test_unsaved_changes_follow_the_dirty_flag():
    page = Page()
    assert page.has_unsaved_changes() is False
    page.dirty = True
    assert page.has_unsaved_changes() is True


def test_clearing_reloads_the_fields_then_the_status():
    page = Page()
    page._after_clear()  # a page without a status line
    page._refresh_status = lambda: page.calls.append("status")
    page._after_clear()
    assert page.calls == ["discard", "discard", "status"]


def test_test_button_works_again_after_a_test():
    page = Page()
    page._test_in_progress = True
    page._cleanup_test()  # the page has no button
    assert page._test_in_progress is False
    page.ui_elements["test_button"] = button = FakeButton()
    page._cleanup_test()
    assert button.text == "Test" and button.enabled is True
    page.ui_elements["test_button"] = None  # a broken page must not stop the caller
    page._cleanup_test()


def test_every_timer_a_page_names_exists():
    """A misspelled name would leave a timer running on a hidden page, or crash on leaving it."""
    import importlib
    import inspect
    import pkgutil

    from modules.uiwindows import tabs

    checked = 0
    for info in pkgutil.iter_modules(tabs.__path__):
        module = importlib.import_module(f"{tabs.__name__}.{info.name}")
        for cls in vars(module).values():
            if not (isinstance(cls, type) and issubclass(cls, ServicePageTab) and cls.__module__ == module.__name__):
                continue
            source = "".join(inspect.getsource(c) for c in cls.__mro__ if c.__module__.startswith("modules.") and c is not ServicePageTab)
            for timer in cls.live_timers:
                if cls is not ServicePageTab:
                    assert f"self.{timer}" in source, f"{cls.__name__}: {timer}"
                    checked += 1
    assert checked >= 15
