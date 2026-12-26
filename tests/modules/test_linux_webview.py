#!/usr/bin/env python3
# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""modules/linux_webview.py: a page asking for the clipboard must not end the app."""

from __future__ import annotations

import logging
import sys
import types

import pytest

from modules import linux_webview as lw


class Page:
    class PermissionPolicy:
        PermissionGrantedByUser = "granted"
        PermissionDeniedByUser = "denied"

    def __init__(self):
        self.answers = []

    def setFeaturePermission(self, url, feature, policy):  # noqa: N802 (Qt's name)
        self.answers.append((feature, policy))

    def onFeaturePermissionRequested(self, url, feature):  # noqa: N802
        raise TypeError("what pywebview does")


@pytest.fixture
def qt(monkeypatch):
    page_class = type("WebPage", (Page,), {})
    module = types.ModuleType("webview.platforms.qt")
    module.BrowserView = types.SimpleNamespace(WebPage=page_class)
    monkeypatch.setitem(sys.modules, "webview", types.ModuleType("webview"))
    monkeypatch.setitem(sys.modules, "webview.platforms", types.ModuleType("webview.platforms"))
    monkeypatch.setitem(sys.modules, "webview.platforms.qt", module)
    monkeypatch.setattr(lw.sys, "platform", "linux")
    monkeypatch.setattr(lw.sys, "excepthook", sys.__excepthook__)
    return page_class


@pytest.mark.parametrize("host,answer", [
    ("127.0.0.1", "granted"), ("localhost", "granted"), ("www.playstation.com", "denied"), ("", "denied"),
])
def test_only_our_own_page_may_use_the_clipboard(qt, host, answer):
    lw.install()
    lw.install()
    page = qt()
    page.onFeaturePermissionRequested(types.SimpleNamespace(host=lambda: host), "clipboard")
    assert page.answers == [("clipboard", answer)]


def test_errors_are_logged_instead_of_ending_the_process(qt, caplog):
    lw.install()
    assert sys.excepthook is lw._log_uncaught
    with caplog.at_level(logging.ERROR, logger=lw.logger.name):
        sys.excepthook(ValueError, ValueError("broken slot"), None)
    assert "Uncaught error in the window process" in caplog.text


def test_an_existing_error_hook_is_kept(qt, monkeypatch):
    def mine(*args):
        pass

    monkeypatch.setattr(lw.sys, "excepthook", mine)
    lw.install()
    assert sys.excepthook is mine


def test_without_qt_or_on_other_systems_nothing_happens(qt, monkeypatch):
    original = qt.onFeaturePermissionRequested
    monkeypatch.setattr(lw.sys, "platform", "darwin")
    lw.install()
    assert qt.onFeaturePermissionRequested is original and sys.excepthook is sys.__excepthook__
    monkeypatch.setattr(lw.sys, "platform", "linux")
    monkeypatch.setitem(sys.modules, "webview.platforms.qt", None)
    lw.install()
    assert qt.onFeaturePermissionRequested is original
