# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""
Shared layout helpers for themed dialogs.

- :func:`app_form_dialog`: header + body + footer form shell.
- :func:`confirm_dialog`: a yes/no question (``danger=True`` for deletes).
- :func:`confirm_unsaved`: Keep editing / Discard / Save before leaving unsaved work.

Dialog widths come from :data:`DIALOG_SIZES` (``sm`` / ``md`` / ``lg``) so dialogs
across the app line up instead of each picking its own pixel width.
"""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any, Callable, Generator, Optional

from nicegui import ui

from .ui_tooltip import icon_label

DIALOG_SIZES = {
    "sm": "w-[400px] max-w-[92vw]",
    "md": "w-[460px] max-w-[92vw]",
    "lg": "w-[640px] max-w-[94vw]",
}


def dialog_width(size: str) -> str:
    """Tailwind width classes for a dialog card of ``size`` (sm / md / lg)."""
    return DIALOG_SIZES.get(size, DIALOG_SIZES["md"])


@dataclass
class FormDialogSlots:
    """Body and footer regions inside an app_form_dialog shell."""

    dialog: Any
    body: Any
    footer: Any
    close: Callable[[], None]


@contextmanager
def app_form_dialog(
    title: str,
    *,
    width: str = "min-w-[32rem] max-w-[42rem] w-[90vw]",
    on_close: Optional[Callable[[], None]] = None,
) -> Generator[FormDialogSlots, None, None]:
    """
    Themed persistent dialog: header + body column + footer row.

    Usage:
        with app_form_dialog("Add Quote") as slots:
            with slots.body:
                ...
            with slots.footer:
                ui.button("Cancel", on_click=slots.close).props("flat")
    """
    dialog = ui.dialog().props("persistent")

    def close() -> None:
        dialog.close()
        if on_close:
            on_close()

    with dialog:
        with ui.card().classes(
            f"{width} content-card border border-theme-subtle"
        ):
            with ui.column().classes("w-full"):
                with ui.row().classes(
                    "w-full items-center justify-between p-4 border-b border-theme-subtle"
                ):
                    ui.label(title).classes(
                        "text-lg font-semibold text-theme-primary"
                    )
                    ui.button(icon="close", on_click=close).props(
                        "flat round"
                    ).props(icon_label("Close")).classes("secondary-text")

                body = ui.column().classes("p-4 gap-4 w-full")
                footer = ui.row().classes(
                    "w-full items-center justify-end gap-2 px-4 pb-4"
                )

                yield FormDialogSlots(
                    dialog=dialog,
                    body=body,
                    footer=footer,
                    close=close,
                )


def confirm_dialog(
    title: str,
    body: str = "",
    *,
    on_confirm: Callable[[], Any],
    confirm: str = "Confirm",
    cancel: str = "Cancel",
    on_cancel: Optional[Callable[[], Any]] = None,
    danger: bool = False,
    icon: Optional[str] = None,
    size: str = "md",
) -> Any:
    """Ask a yes/no question. The dialog closes before ``on_confirm`` runs."""
    from .ui_buttons import destructive_button, primary_button

    dialog = ui.dialog().props("persistent")

    def do_cancel() -> None:
        dialog.close()
        if on_cancel:
            on_cancel()

    def do_confirm() -> Any:
        dialog.close()
        return on_confirm()  # NiceGUI awaits it when it is async

    with dialog, ui.card().classes(f"{dialog_width(size)} p-4 gap-2"):
        ui.label(title).classes("text-lg font-semibold")
        if body:
            ui.label(body).classes("secondary-text")
        with ui.row().classes("w-full justify-end gap-2 mt-2"):
            ui.button(cancel, on_click=do_cancel).props("flat")
            if danger:
                destructive_button(confirm, do_confirm, icon=icon or "delete")
            else:
                primary_button(confirm, do_confirm, icon=icon)
    dialog.open()
    return dialog


def confirm_unsaved(
    message: str,
    *,
    on_discard: Callable[[], Any],
    on_save: Optional[Callable[[Callable[[bool], None]], Any]] = None,
    on_stay: Optional[Callable[[], Any]] = None,
    on_done: Optional[Callable[[], Any]] = None,
    title: str = "Unsaved changes",
    discard_label: str = "Discard and leave",
    save_label: str = "Save and leave",
    failed_text: str = (
        "Couldn't save, so you're still here and your changes are kept. "
        "Fix the problem, or discard the changes."
    ),
    size: str = "md",
) -> Any:
    """Keep editing / Discard / Save, the one unsaved-changes prompt used app-wide.

    ``on_save`` receives a ``done(ok)`` callback; on ``ok=False`` the dialog stays
    open and says so (the save itself reports why). ``on_done`` runs after a
    successful save or a discard, ``on_stay`` when the user keeps editing.
    """
    dialog = ui.dialog().props("persistent")

    with dialog, ui.card().classes(f"{dialog_width(size)} p-4"):
        ui.label(title).classes("text-lg font-bold mb-2")
        ui.label(message).classes("secondary-text mb-4")
        failed = ui.label(failed_text).classes("text-negative text-sm mb-3")
        failed.set_visibility(False)
        busy = {"saving": False}  # ignore clicks while a save is still running

        def stay() -> None:
            if busy["saving"]:
                return
            dialog.close()
            if on_stay:
                on_stay()

        def discard() -> None:
            if busy["saving"]:
                return
            dialog.close()
            on_discard()
            if on_done:
                on_done()

        def save() -> None:
            if busy["saving"]:
                return
            busy["saving"] = True

            def finished(ok: bool) -> None:
                busy["saving"] = False
                if not ok:
                    failed.set_visibility(True)
                    return
                dialog.close()
                if on_done:
                    on_done()

            on_save(finished)

        with ui.row().classes("w-full justify-end gap-2"):
            ui.button("Keep editing", on_click=stay).props("outline")
            ui.button(discard_label, on_click=discard).props("outline color=negative")
            if on_save is not None:
                ui.button(save_label, on_click=save).props("color=primary unelevated")
    dialog.open()
    return dialog
