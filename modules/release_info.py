# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""The version this copy of Mycelian reports. build.py stamps the three values.

They live in a module of their own so a release that changes only overlays or help
pages changes only this one code file. The updater can then put it in place and call
``reload_from_disk()`` instead of restarting Mycelian.
"""

from __future__ import annotations

import sys

VERSION = "1.14.8"
BUILD_NUMBER = "88f839a259f5b2f72b34c7c0cd3aaaadbd761feb"
BUILD_DATE = "December 22nd 2026"


def version() -> str:
    return VERSION


def build_number() -> str:
    return BUILD_NUMBER


def build_date() -> str:
    return BUILD_DATE


def reload_from_disk() -> str:
    """Read the stamped values again after an update replaced this file; returns the version.

    The module object is reused, so the functions above (AppSettings holds on to them)
    return the new values.
    """
    import importlib

    importlib.invalidate_caches()
    return importlib.reload(sys.modules[__name__]).VERSION
