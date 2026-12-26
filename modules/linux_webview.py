#!/usr/bin/env python3
# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Linux: repairs for pywebview's Qt window. Runs in the window process.

pywebview answers a page's permission request (the clipboard, for one) with a plain number
where PyQt6 wants its enum. That raises, and PyQt6 ends the whole process when Python code it
called raises: pressing a copy button closed Mycelian.
"""

import logging
import sys

logger = logging.getLogger(__name__)

_APP_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})
_PATCH_ATTR = "_mycelian_permissions"


def _log_uncaught(kind, value, traceback) -> None:
    logger.error("Uncaught error in the window process", exc_info=(kind, value, traceback))


def _answer_permission(page, url, feature) -> None:
    """Allow what Mycelian's own page asks for, and nothing on other sites (sign-in pages)."""
    policy = type(page).PermissionPolicy
    allowed = url.host() in _APP_HOSTS
    page.setFeaturePermission(
        url, feature, policy.PermissionGrantedByUser if allowed else policy.PermissionDeniedByUser
    )


def install() -> None:
    """Call in the window process before the window is made."""
    if not sys.platform.startswith("linux"):
        return
    # With a hook of our own, PyQt6 carries on after an error instead of ending the process.
    if sys.excepthook is sys.__excepthook__:
        sys.excepthook = _log_uncaught
    try:
        from webview.platforms.qt import BrowserView
    except Exception as e:
        logger.debug("Qt window not available, nothing to repair: %s", e)
        return
    page_class = BrowserView.WebPage
    if getattr(page_class, _PATCH_ATTR, False):
        return
    page_class.onFeaturePermissionRequested = _answer_permission
    setattr(page_class, _PATCH_ATTR, True)
