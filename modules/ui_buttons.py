# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""
Shared NiceGUI button factories for consistent styling across Mycelian.

Convention:
  - primary_button  — connect, new, save, apply (solid primary)
  - outline_button  — refresh, test connection, cancel, secondary actions
  - destructive_button — delete, disconnect, dangerous actions
  - browser_link    — text link that opens the system browser
  - apply_flat_btn_props — flat sentence-case props on an existing button
"""

from __future__ import annotations

from typing import Any, Callable, Optional

from nicegui import ui

_FLAT_BTN_PROPS = "flat no-caps"
_FLAT_DENSE_BTN_PROPS = "flat no-caps dense"


def apply_flat_btn_props(btn: ui.button, *, dense: bool = False) -> ui.button:
    """Strip Quasar primary fill so theme .btn-* / .control-button CSS applies."""
    btn.props(_FLAT_DENSE_BTN_PROPS if dense else _FLAT_BTN_PROPS)
    return btn


def _apply_btn_classes(btn: ui.button, extra_classes: str) -> ui.button:
    """Padding/hover helper — do not use legacy .control-button (breaks Quasar colors)."""
    btn.classes(f"mycelian-btn {extra_classes}".strip())
    return btn


def _styled_button(
    label: str,
    on_click: Callable[..., Any],
    *,
    icon: Optional[str] = None,
    extra_classes: str = "",
    quasar_props: str,
) -> ui.button:
    """Apply Quasar props first, then bind click — props() can drop handlers set in the constructor."""
    btn = ui.button(label, icon=icon)
    btn.props(quasar_props)
    btn.on_click(on_click)
    return _apply_btn_classes(btn, extra_classes)


def primary_button(
    label: str,
    on_click: Callable[..., Any],
    *,
    icon: Optional[str] = None,
    extra_classes: str = "",
) -> ui.button:
    """Solid primary action (connect, new, save)."""
    return _styled_button(
        label,
        on_click,
        icon=icon,
        extra_classes=extra_classes,
        quasar_props="color=primary unelevated no-caps",
    )


def outline_button(
    label: str,
    on_click: Callable[..., Any],
    *,
    icon: Optional[str] = None,
    extra_classes: str = "",
) -> ui.button:
    """Outlined secondary action (refresh, test, cancel)."""
    return _styled_button(
        label,
        on_click,
        icon=icon,
        extra_classes=extra_classes,
        quasar_props="outline color=primary no-caps",
    )


def destructive_button(
    label: str,
    on_click: Callable[..., Any],
    *,
    icon: Optional[str] = None,
    extra_classes: str = "",
) -> ui.button:
    """Destructive action (delete, remove)."""
    return _styled_button(
        label,
        on_click,
        icon=icon,
        extra_classes=extra_classes,
        quasar_props="color=negative outline no-caps",
    )


def browser_link(label: str, url: str) -> ui.button:
    """Text link that opens in the system browser, not inside the app window."""
    import webbrowser

    btn = ui.button(label)
    btn.props("flat dense no-caps align=left")
    btn.classes("text-theme-info px-0")
    btn.on_click(lambda u=url: webbrowser.open(u, new=2))
    return btn


def tab_tool(icon: str, label: str, on_click: Callable[[], Any]) -> Any:
    """A small button at the right end of a tab row, for a tool that belongs to that tab.

    Create it inside a ``mycelian-sub-tab-shell has-tab-buttons`` element.
    """
    from .ui_tooltip import icon_label

    with ui.element("div").classes("mycelian-tab-tools is-right"):
        return ui.button(icon=icon, on_click=on_click).props("flat round dense size=sm").props(icon_label(label))
