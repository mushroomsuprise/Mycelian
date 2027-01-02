# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Windows beside the main one that the user can move around by themselves: Help and Clips.

Each is a native window owned by the webview process (``SideWindow`` in
``native_window_bridge.py``) that shows a page of this app's own server. This is the side of
the main process: the page, the theme, and the size and position, which are kept in AppSettings
(``<name>_window_*``). A theme switch reaches open windows right away.

Without a native window (browser mode) ``open`` returns False and the caller shows a dialog.
"""

from __future__ import annotations

import json
import logging
import re
from typing import Any, Callable, Dict, List, Optional, Tuple
from urllib.parse import urlencode

logger = logging.getLogger(__name__)

_THEME_STYLE_ID = "mycelian-side-theme"

_windows: List["SideWindow"] = []


# ----- theme -----

def _current_theme() -> Tuple[Any, str]:
    from .theme_manager import get_theme_manager

    manager = get_theme_manager()
    theme = manager.get_theme()
    theme_type = manager.get_theme_type(theme.name) if theme else "dark"
    return theme, theme_type


def _theme_css(theme: Any) -> str:
    from .mainuiwindow import _get_quasar_brand_css
    from .theme_manager import generate_css_variables

    return generate_css_variables(theme) + _get_quasar_brand_css(theme)


def rgb_to_hex(value: str) -> Optional[str]:
    """pywebview wants ``#RRGGBB``; themes store ``rgb(r, g, b)``."""
    value = (value or "").strip()
    if re.fullmatch(r"#[0-9a-fA-F]{6}", value):
        return value
    m = re.match(r"rgba?\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)", value)
    if not m:
        return None
    return "#" + "".join(f"{min(int(c), 255):02x}" for c in m.groups())


def push_theme() -> None:
    """Give every open side window the active theme (called after a theme switch)."""
    clients = [client for window in _windows for client, _view in list(window.live.values())]
    if not clients:
        return
    try:
        theme, theme_type = _current_theme()
        if theme is None:
            return
        css = json.dumps(_theme_css(theme))
    except Exception as e:
        logger.debug("side window: could not build theme update: %s", e)
        return
    js = f"""
    (function() {{
        var style = document.getElementById('{_THEME_STYLE_ID}');
        if (!style) {{
            style = document.createElement('style');
            style.id = '{_THEME_STYLE_ID}';
            document.head.appendChild(style);
        }}
        style.textContent = {css};
        if (window.Quasar && Quasar.Dark) Quasar.Dark.set({"true" if theme_type == "dark" else "false"});
    }})();
    """
    for client in clients:
        try:
            client.run_javascript(js)
        except Exception as e:
            logger.debug("side window: theme push failed: %s", e)


# ----- windows -----

def is_side_client(client: Any) -> bool:
    """Whether this page is a side window. Dialogs of the app don't belong there."""
    return any(getattr(client, "id", None) in window.live for window in _windows)


def native_available() -> bool:
    try:
        from nicegui import app

        return getattr(app.native, "main_window", None) is not None
    except Exception:
        return False


def show_main_window() -> None:
    """Bring the main window to the front, also from the tray."""
    from . import tray_controller

    if tray_controller.is_minimized():
        tray_controller.restore_from_tray(reason="side_window")
    else:
        tray_controller.push_window_method("mycelian_bring_to_front")


def show_main_window_from_here() -> None:
    """``show_main_window`` when the click that runs now came from a side window."""
    try:
        from nicegui.slot import Slot

        from_side = bool(Slot.get_stack()) and is_side_client(Slot.get_stack()[-1].parent.client)
    except Exception:
        return
    if from_side:
        show_main_window()


class SideWindow:
    """``name`` is the one in ``native_window_bridge.SIDE_WINDOWS`` and in the AppSettings fields."""

    def __init__(self, name: str, title: str, path: str, min_size: Tuple[int, int]) -> None:
        self.name, self.title, self.path, self.min_size = name, title, path, min_size
        # client id -> (client, what the page belongs to). Normally zero or one entry.
        self.live: Dict[str, Tuple[Any, Any]] = {}
        self._registered = False
        _windows.append(self)

    # ----- the page

    def register(self, page: Callable[..., None]) -> bool:
        """Serve ``page`` and listen for size and position. Call before ``ui.run``. True the first time."""
        if self._registered:
            return False
        from nicegui import ui

        ui.page(self.path, title=self.title)(page)
        try:
            from nicegui.native.event_manager import event_manager

            event_manager.on(f"mycelian_{self.name}_geometry", self.save_geometry)
        except ImportError:
            logger.debug("side window: native event_manager unavailable")
        self._registered = True
        return True

    def prepare_page(self, help_topic: str = "") -> None:
        """Call first in the page: the app's theme and font, message buttons, and F1 for ``help_topic``."""
        from nicegui import context, ui

        from . import layout_events

        def open_help(_event: Any) -> None:
            from .help_system.help_browser import show_help_browser

            if help_topic:
                show_help_browser(topic_id=help_topic)

        layout_events.install(context.client)  # before the page is drawn
        layout_events.listen(context.client, layout_events.EVENT_HELP, open_help)
        for event in (layout_events.EVENT_PALETTE, layout_events.EVENT_SAVE_SHORTCUT):
            layout_events.listen(context.client, event, lambda _e: None)  # these belong to the main window

        ui.colors(primary="var(--color-primary)")
        try:
            from .ui_font import get_app_font_css_block

            theme, theme_type = _current_theme()
            # The shared head carries the theme from app start; this page-level style sits
            # after it and holds the theme that is active now.
            ui.add_head_html(f'<style id="{_THEME_STYLE_ID}">{_theme_css(theme)}</style>')
            ui.add_head_html(f"<style>{get_app_font_css_block()}</style>")
            ui.dark_mode(theme_type == "dark")
        except Exception as e:
            logger.debug("side window: could not apply theme: %s", e)

    def add_page(self, view: Any = None) -> Any:
        """Remember the page being built, until it closes. Returns its client."""
        from nicegui import context

        client = context.client
        self.live[client.id] = (client, view)
        client.on_delete(lambda: self.live.pop(client.id, None))
        return client

    def live_page(self) -> Optional[Tuple[Any, Any]]:
        for client, view in list(self.live.values()):
            if getattr(client, "has_socket_connection", True):
                return client, view
        return None

    # ----- size and position

    def save_geometry(self, event: Any) -> None:
        args = getattr(event, "args", None) or {}
        try:
            from .dataobjects import state_manager

            width, height = int(args.get("width") or 0), int(args.get("height") or 0)
            updates: Dict[str, Any] = {}
            if width >= self.min_size[0] and height >= self.min_size[1]:
                updates.update(width=width, height=height)
            if args.get("x") is not None and args.get("y") is not None:
                updates.update(x=int(args["x"]), y=int(args["y"]), has_position=True)
            settings = state_manager.get_app_settings()
            changed = False
            for key, value in updates.items():
                field = f"{self.name}_window_{key}"
                if getattr(settings, field, None) != value:
                    changed = state_manager.update_app_setting(field, value) or changed
            if changed:
                from .mainuiwindow import save_ui_prefs_in_background

                save_ui_prefs_in_background()
        except Exception as e:
            logger.debug("side window: could not save the geometry of %s: %s", self.name, e)

    def options(self) -> Dict[str, Any]:
        options: Dict[str, Any] = {"title": self.title}
        try:
            from .dataobjects import state_manager

            settings = state_manager.get_app_settings()

            def saved(key: str) -> Any:
                return getattr(settings, f"{self.name}_window_{key}", 0) or 0

            width, height = int(saved("width")), int(saved("height"))
            if width >= self.min_size[0] and height >= self.min_size[1]:
                options.update(width=width, height=height)
            if saved("has_position"):
                options.update(x=int(saved("x")), y=int(saved("y")))
        except Exception as e:
            logger.debug("side window: could not read the geometry of %s: %s", self.name, e)
        try:
            theme, _ = _current_theme()
            background = rgb_to_hex(getattr(theme, "bg_elevated", "") if theme else "")
            if background:
                options["background_color"] = background
        except Exception:
            pass
        return options

    # ----- opening

    def call(self, what: str, *args: Any) -> bool:
        """``open``, ``focus``, ``close`` or ``fullscreen`` in the webview process."""
        from .tray_controller import push_window_method

        return push_window_method(f"mycelian_{what}_{self.name}_window", *args)

    def open(self, **query: Any) -> bool:
        """Open the window or bring it to the front. False when there can't be one."""
        from .tray_controller import get_window_url

        base = get_window_url() if native_available() else None
        if not base:
            return False
        url = base.rstrip("/") + self.path
        query = {k: v for k, v in query.items() if v}
        return self.call("open", f"{url}?{urlencode(query)}" if query else url, self.options())
