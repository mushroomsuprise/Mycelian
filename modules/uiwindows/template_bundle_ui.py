# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Export and import dialogs for template share bundles, used by Source Settings and Spore Studio.

The export itself is :mod:`modules.template_exporter`; the file format is
:mod:`modules.template_bundles`.
"""

from __future__ import annotations

import logging
import time
from pathlib import Path
from typing import Callable

from nicegui import run, ui

from ..notification_engine import notify
from ..template_bundles import EXTENSION, BundleError, install_bundle, preview_bundle
from ..template_exporter import downloads_folder, export_and_notify

logger = logging.getLogger(__name__)


async def share_template(template_name: str, *, source: str = "source_settings") -> None:
    """Write ``<name>.mycelian`` to Downloads and offer to show it."""
    if not template_name:
        return
    await run.io_bound(export_and_notify, template_name, source=source)


def export_template_to(template_name: str, *, source: str = "source_settings") -> None:
    """Ask for a folder, then write ``<name>.mycelian`` there."""
    from .file_picker import open_file_picker

    if not template_name:
        return

    async def export(folder: str) -> None:
        await run.io_bound(export_and_notify, template_name, Path(folder), source=source)

    def picked(result) -> None:
        folder = str(result.path)
        ui.timer(0.01, lambda: export(folder), once=True)

    open_file_picker(title=f"Export “{template_name}”", subtitle="Choose the folder to save the .mycelian file in",
                     extensions=[], on_pick=picked, mode="folder", scope="system", icon="ios_share",
                     start=str(downloads_folder()), confirm_label="Save here")


def import_template(on_installed: Callable[[str], None]) -> None:
    """Pick a ``.mycelian`` file, show what is in it, then install it under a free name."""
    from .file_picker import open_file_picker

    def picked(result) -> None:
        ui.timer(0.01, lambda: _confirm(str(result.path), on_installed), once=True)

    open_file_picker(title="Import a template bundle", subtitle="A .mycelian file someone shared with you",
                     extensions=[EXTENSION], on_pick=picked, scope="system", icon="unarchive",
                     start=str(downloads_folder()), confirm_label="Open")


async def _confirm(path: str, on_installed: Callable[[str], None]) -> None:
    try:
        info = await run.io_bound(preview_bundle, path)
    except BundleError as exc:
        notify(str(exc), type="warning", source="source_settings", title="Couldn't open the bundle")
        return
    except Exception as exc:
        logger.error("Template bundle preview failed", exc_info=True)
        notify("See the log for details.", type="error", source="source_settings", title="Couldn't open the bundle",
               details=f"{type(exc).__name__}: {exc}")
        return
    with ui.dialog() as dialog, ui.card().style("min-width:360px;max-width:520px"):
        ui.label("Import a template").classes("text-lg font-medium")
        rows = [
            ("Template", info.template_name),
            ("Installs as", info.install_name),
            ("Blocks", str(info.elements)),
            ("Asset files", f"{info.asset_count} ({info.asset_bytes / (1024 * 1024):.1f} MB)"),
        ]
        if info.app_version:
            rows.append(("Made with Mycelian", info.app_version))
        if info.created:
            rows.append(("Shared on", time.strftime("%Y-%m-%d", time.localtime(info.created))))
        for label, value in rows:
            with ui.row().classes("w-full justify-between gap-4"):
                ui.label(label).classes("text-sm opacity-70")
                ui.label(value).classes("text-sm font-medium")
        if info.install_name != info.template_name:
            ui.label(f"A template named “{info.template_name}” already exists, so this one gets a new name. "
                     "Nothing is overwritten.").classes("text-sm opacity-75")
        if info.has_advanced_js:
            ui.label("This template runs its own JavaScript (Advanced JS) in the overlay. Only import bundles "
                     "from people you trust.").classes("text-sm text-warning")
        if info.skipped:
            ui.label(f"{len(info.skipped)} file(s) of types Mycelian doesn't use will be left out.").classes(
                "text-sm opacity-75")

        async def install() -> None:
            dialog.close()
            try:
                name = await run.io_bound(install_bundle, path)
            except BundleError as exc:
                notify(str(exc), type="warning", source="source_settings", title="Couldn't import the template")
                return
            except Exception as exc:
                logger.error("Template bundle install failed", exc_info=True)
                notify("See the log for details.", type="error", source="source_settings",
                       title="Couldn't import the template", details=f"{type(exc).__name__}: {exc}")
                return
            notify(f"“{name}” is ready in Source Settings and Spore Studio.", type="positive", source="source_settings",
                   title="Template imported")
            on_installed(name)

        with ui.row().classes("w-full justify-end gap-2 mt-2"):
            ui.button("Cancel", on_click=dialog.close).props("flat no-caps")
            ui.button("Import", icon="download", on_click=install).props("unelevated no-caps color=primary")
    dialog.open()
