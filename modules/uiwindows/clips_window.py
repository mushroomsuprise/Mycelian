# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""The native window of Clips and the ``/clips`` page it shows.

The page itself is in ``clips_ui.py``, which is only loaded when the window opens.
"""

from __future__ import annotations

from ..side_window import SideWindow

CLIPS = SideWindow("clips", "Mycelian Clips", "/clips", (560, 480))

# Fixed, because 100vh is too tall when the app's own zoom (App Settings) is on.
_PAGE_CSS = (
    "<style>"
    "html,body{overflow:hidden;background:var(--color-bg-surface);}"
    ".clips-window{position:fixed;inset:0;overflow:hidden;background:var(--color-bg-surface);color:var(--color-text-primary);}"
    "</style>"
)


def _clips_page() -> None:
    from nicegui import ui

    from ..ui_font import apply_ui_scale
    from .clips_ui import ClipsWindow

    CLIPS.prepare_page(help_topic="twitch_clips")
    ui.add_head_html(_PAGE_CSS)
    apply_ui_scale()
    view = ClipsWindow()
    CLIPS.add_page(view)
    view.build(ui.element("div").classes("clips-window"))


def register_clips_page() -> None:
    """Add the ``/clips`` route and the geometry listener. Call before ``ui.run``."""
    CLIPS.register(_clips_page)
