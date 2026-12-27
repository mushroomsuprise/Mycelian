# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Export for template share bundles, used by Source Settings and Spore Studio. Import is in :mod:`.packs_ui`.

The export itself is :mod:`modules.template_exporter`; the file format is
:mod:`modules.template_bundles`.
"""

from __future__ import annotations

from pathlib import Path

from nicegui import run, ui

from ..template_exporter import downloads_folder, export_and_notify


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
