# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""
Help window

Help opens in its own native window so the docs can stay open beside Mycelian
(``modules/side_window.py``), showing the ``/help`` page served here.

- Opening help while the window is already open navigates it in place (history is
  kept) and brings it forward.
- Without a native window (e.g. browser mode) callers fall back to the dialog.
"""

from __future__ import annotations

import logging
from typing import Optional

from ..side_window import SideWindow

logger = logging.getLogger(__name__)

HELP = SideWindow("help", "Mycelian Help", "/help", (720, 480))


def _help_page(topic: str = "", category: str = "") -> None:
    from nicegui import ui

    from .help_browser import HelpBrowser

    HELP.prepare_page()
    ui.add_head_html(
        "<style>"
        ".nicegui-content{padding:0!important;height:100vh;}"
        ".help-window-root{width:100vw;height:100vh;overflow:hidden;"
        "background:var(--color-bg-elevated);color:var(--color-text-primary);}"
        "</style>"
    )

    browser = HelpBrowser()
    browser.build_page(initial_topic=topic or None, category=category or None)
    HELP.add_page(browser)


def register_shot_files() -> bool:
    """Serve ``assets/shots`` at ``help_render.SHOTS_URL`` for ``{{shot:}}`` images.

    Used by the help window and the in-app help dialog (same server). The folder is
    resolved like every other help asset, so it works from source and from the
    PyInstaller bundle (build.py ships ``modules/help_system/assets`` whole).
    """
    from .help_render import SHOTS_URL, shots_dir

    folder = shots_dir()
    if not folder.is_dir():
        logger.debug("help window: no screenshot folder at %s", folder)
        return False
    try:
        from nicegui import app

        app.add_static_files(SHOTS_URL, str(folder), max_cache_age=300)
        return True
    except Exception as e:
        logger.warning("help window: could not serve help screenshots: %s", e)
        return False


def register_help_page() -> None:
    """Add the ``/help`` route and the geometry listener. Call before ``ui.run``."""
    if HELP.register(_help_page):
        register_shot_files()


def open_help_window(topic_id: Optional[str] = None, category: Optional[str] = None) -> bool:
    """Show help in the help window. Returns False when no window can be used."""
    live = HELP.live_page()
    if live is not None:
        client, browser = live
        try:
            with client:
                if topic_id:
                    browser.navigate_to(topic_id)
                elif category:
                    browser._navigate_to_category(category)
            HELP.call("focus")
            return True
        except Exception as e:
            logger.debug("help window: in-place navigation failed, reloading: %s", e)
    return HELP.open(topic=topic_id, category=category)
