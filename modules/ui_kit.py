# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Shared building blocks for the app window's pages.

Small helpers every tab used to copy (HTML escaping, Material icon spans) live here
once. The settings-page layout pieces (section, row, field, hint, steps, copy row)
from ``uiwindows/tabs/integration_ui.py`` are re-exported so new pages reach for one
kit instead of growing another set of look-alike helpers.

Each tab keeps its own icon *class* (``cx-icon``, ``alr-icon``, …) because its CSS
sizes and colours icons differently; :func:`icon_span` takes that class.
"""

from __future__ import annotations

import html
from typing import Any


def esc(text: Any) -> str:
    """HTML-escape any value for ``ui.html`` (``None`` becomes an empty string)."""
    return html.escape(str(text if text is not None else ""))


def icon_span(name: str, cls: str = "material-icons", *, hidden: bool = True) -> str:
    """A Material icon as inline HTML. ``cls`` is the tab's icon class."""
    aria = ' aria-hidden="true"' if hidden else ""
    return f'<span class="{esc(cls)}"{aria}>{esc(name)}</span>'


def __getattr__(name: str) -> Any:
    """Layout pieces from the integration pages, imported on first use."""
    if name in _LAYOUT_NAMES:
        from .uiwindows.tabs import integration_ui

        return getattr(integration_ui, name)
    raise AttributeError(name)


_LAYOUT_NAMES = frozenset(
    {"section", "row", "fields", "field", "field_label", "hint", "steps_html", "CopyRow", "UsageRow"}
)

__all__ = ["esc", "icon_span", *sorted(_LAYOUT_NAMES)]
