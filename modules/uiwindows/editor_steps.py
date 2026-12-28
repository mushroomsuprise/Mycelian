# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""The numbered steps in the connector and chatbot editors."""

from __future__ import annotations

from typing import Callable, List, Optional

from nicegui import ui

from .editor_variables import raw_html


class EditorSteps:
    """Expects ``self._live``: functions that refresh a label and return False once it is gone."""

    _live: List[Callable[[], bool]]

    def _step(self, n: int, key: str, title: str, sub: str, body: Callable[[ui.element], None],
              tag: Optional[Callable[[], str]] = None) -> ui.element:
        """One step: its number and titles, an optional live *tag*, and what *body* builds."""
        with ui.element("section").classes("ce-step"):
            raw_html(f'<div class="ce-step-rail"><span class="ce-step-n">{n}</span></div>', "contents")
            with ui.element("div").classes("ce-step-main"):
                with ui.element("div").classes("ce-step-head"):
                    ui.label(key).classes("ce-step-key")
                    ui.label(title).classes("ce-step-title")
                    ui.label(sub).classes("ce-step-sub")
                    ui.element("div").classes("ce-spacer")
                    if tag is not None:
                        tag_label = ui.label("").classes("ce-tag")

                        def upd() -> bool:
                            if tag_label.is_deleted:
                                return False
                            text = tag()
                            tag_label.set_text(text)
                            tag_label.set_visibility(bool(text))
                            return True

                        upd()
                        self._live.append(upd)
                container = ui.element("div").classes("ce-stack")
                with container:
                    body(container)
        return container
