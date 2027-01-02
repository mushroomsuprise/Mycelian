# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Connectors tab buttons for sharing connectors (see :mod:`modules.connector_share`).

Export writes a ``.mycelian-connector`` file to Downloads (same as template bundles,
so it works the same in the app window and in a browser). Import uses the app's own
file picker, shows what is in the file, and asks first when the file has actions that
can change things on the computer.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Callable, List, Optional

from nicegui import run, ui

from .. import connector_layout_store, connector_manager, connector_share
from ..notification_engine import notify
from ..ui_buttons import outline_button, primary_button

logger = logging.getLogger(__name__)


def _reveal(path: str) -> None:
    from ..path_utils import reveal_in_file_manager

    try:
        reveal_in_file_manager(Path(path).parent)
    except Exception:
        logger.debug("reveal failed", exc_info=True)


async def export_connectors(connector_ids: List[str], name: str, folder: str = "") -> None:
    """Write the connectors (in this order) to ``Downloads/<name>.mycelian-connector``."""
    from ..template_exporter import downloads_folder

    manager = connector_manager.get_manager()
    dicts = []
    for cid in connector_ids:
        connector = manager.get_connector(cid)
        if connector is not None:
            dicts.append(manager.connector_to_dict(connector))
    if not dicts:
        notify("There's nothing to export.", type="info", source="connectors")
        return
    target = connector_share.free_path(downloads_folder(), name)
    try:
        written = await run.io_bound(connector_share.export_file, dicts, str(target), folder)
    except connector_share.ShareError as exc:
        notify(str(exc), type="warning", source="connectors", title="Couldn't export")
        return
    except Exception as exc:
        logger.error("Connector export failed", exc_info=True)
        notify("See the log for details.", type="error", source="connectors", title="Couldn't export",
               details=f"{type(exc).__name__}: {exc}")
        return
    count = len(dicts)
    notify(f"Saved {Path(written).name} in {Path(written).parent}. Anyone with Mycelian can add "
           f"{'it' if count == 1 else 'them'} with Import on the Connectors tab. Webhook keys aren't included.",
           type="positive", source="connectors",
           title=f"Exported {count} connector{'s' if count != 1 else ''}",
           actions=[{"kind": "call", "label": "Show in folder", "icon": "folder_open",
                     "fn": lambda: _reveal(written)}])


def import_connectors(on_done: Callable[[List[str]], None]) -> None:
    """Pick a file, preview it, confirm, add. ``on_done(new_ids)`` refreshes the list."""
    from .file_picker import open_file_picker
    from ..template_exporter import downloads_folder

    def picked(result) -> None:
        ui.timer(0.01, lambda: _preview(str(result.path), on_done), once=True)

    open_file_picker(title="Import connectors", subtitle="A .mycelian-connector file someone shared with you",
                     extensions=[connector_share.EXTENSION], on_pick=picked, scope="system", icon="file_open",
                     start=str(downloads_folder()), confirm_label="Open")


async def _preview(path: str, on_done: Callable[[List[str]], None]) -> None:
    try:
        preview = await run.io_bound(connector_share.read_import, path)
    except connector_share.ShareError as exc:
        notify(str(exc), type="warning", source="connectors", title="Couldn't import")
        return
    except Exception as exc:
        logger.error("Connector import preview failed", exc_info=True)
        notify("See the log for details.", type="error", source="connectors", title="Couldn't import",
               details=f"{type(exc).__name__}: {exc}")
        return
    if not preview.connectors:
        notify("; ".join(connector_share.describe_preview(preview)[1:]) or "Nothing in this file can be imported.",
               type="warning", source="connectors", title="Nothing to import")
        return
    show_import_dialog(preview, on_done)


def show_import_dialog(preview: connector_share.ImportPreview, on_done: Callable[[List[str]], None]) -> None:
    risky = connector_share.risky_summary(preview)
    with ui.dialog() as dialog, ui.card().style("min-width:360px;max-width:560px"):
        ui.label("Import connectors").classes("text-lg font-medium")
        names = [str(c.get("name") or "") for c in preview.connectors]
        shown = ", ".join(f"“{n}”" for n in names[:6]) + (f" and {len(names) - 6} more" if len(names) > 6 else "")
        ui.label(shown).classes("text-sm")
        here = connector_manager.get_manager().get_all_connectors()
        for line in connector_share.describe_preview(preview, [*here, *(c.name for c in here.values())]):
            ui.label(line).classes("text-sm text-[var(--color-text-secondary)]")
        if preview.folder:
            ui.label(f"They'll go in a new folder: “{preview.folder}”.").classes("text-sm text-[var(--color-text-secondary)]")
        if risky:
            with ui.row().classes("items-start gap-2 no-wrap mt-1"):
                ui.icon("warning").classes("text-[var(--color-warning)]")
                ui.label(risky).classes("text-sm")
        with ui.row().classes("w-full justify-end gap-2 mt-2"):
            outline_button("Cancel", dialog.close)
            primary_button("Import anyway" if risky else "Import",
                           lambda: _install(preview, dialog, on_done))
    dialog.open()


def _install(preview: connector_share.ImportPreview, dialog: Optional[ui.dialog],
             on_done: Callable[[List[str]], None]) -> None:
    if dialog is not None:
        dialog.close()
    manager = connector_manager.get_manager()
    try:
        added, failed = connector_share.install(preview, manager)
    except Exception as exc:
        logger.error("Connector import failed", exc_info=True)
        notify("See the log for details.", type="error", source="connectors", title="Couldn't import",
               details=f"{type(exc).__name__}: {exc}")
        return
    if added and preview.folder:
        try:
            layout = connector_layout_store.load_layout()
            connector_layout_store.save_layout(connector_share.add_folder(layout, preview.folder, added))
        except Exception:
            logger.debug("Couldn't put imported connectors in a folder", exc_info=True)
    try:
        on_done(added)
    except Exception:
        logger.debug("import refresh failed", exc_info=True)
    if added:
        msg = "They're switched off. Check each one, then turn it on."
        if failed:
            msg += " Not added: " + "; ".join(f"“{n}” ({why})" for n, why in failed[:3])
        notify(msg, type="positive" if not failed else "warning", source="connectors",
               title=f"Imported {len(added)} connector{'s' if len(added) != 1 else ''}")
    else:
        notify("; ".join(f"“{n}” ({why})" for n, why in failed[:3]) or "Nothing was added.",
               type="warning", source="connectors", title="Couldn't import")
