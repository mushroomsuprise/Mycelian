# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Export a template as a ``.mycelian`` share bundle.

Source Settings, Spore Studio and anything else that offers "export" call this one
module, so every export writes the same file under the same kind of name and the user
gets the same notification with "Show in folder".

Nothing here builds UI: it is safe to call from a NiceGUI worker thread
(``run.io_bound``) and from the web server's routes. The bundle format itself lives in
:mod:`modules.template_bundles`.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from .notification_engine import notify
from .template_bundles import EXTENSION, BundleError, export_bundle
from .template_extras import sharing_note

logger = logging.getLogger(__name__)


@dataclass
class ExportResult:
    """``path`` is the file written; ``error`` says why there is none (for the user)."""

    path: Optional[Path] = None
    error: str = ""

    @property
    def ok(self) -> bool:
        return self.path is not None


def downloads_folder() -> Path:
    """The user's Downloads folder, or their home folder when there isn't one."""
    home = Path.home()
    downloads = home / "Downloads"
    return downloads if downloads.is_dir() else home


def bundle_path(template_name: str, folder: Optional[Path] = None) -> Path:
    """A free ``<name>.mycelian`` path in ``folder`` (Downloads by default); never an existing file."""
    folder = Path(folder) if folder else downloads_folder()
    stem = "".join(c if c.isalnum() or c in " _-" else "_" for c in str(template_name or "")).strip() or "template"
    path = folder / f"{stem}{EXTENSION}"
    n = 2
    while path.exists():
        path = folder / f"{stem} {n}{EXTENSION}"
        n += 1
    return path


def export_template(template_name: str, folder: Optional[Path] = None) -> Path:
    """Write the template's bundle into ``folder`` (Downloads by default) and return its path.

    Raises :class:`BundleError` with a message for the user when it can't.
    """
    if not str(template_name or "").strip():
        raise BundleError("Choose a template to export first.")
    if folder is not None and not Path(folder).is_dir():
        raise BundleError(f"The folder {folder} doesn't exist anymore. Choose another one.")
    target = bundle_path(template_name, folder)
    return Path(export_bundle(template_name, str(target)))


def reveal(path: Path) -> None:
    """Open the folder holding ``path`` in the system file manager."""
    from .path_utils import reveal_in_file_manager

    try:
        reveal_in_file_manager(Path(path).parent)
    except Exception:
        logger.debug("Couldn't show %s in its folder", path, exc_info=True)


def notify_exported(path: Path, *, source: str) -> None:
    path = Path(path)
    fonts = sharing_note(str(path))
    notify(
        f"Saved {path.name} in {path.parent}. Send it to anyone with Mycelian; they open it with "
        "Import in Source Settings." + (f" {fonts}" if fonts else ""),
        type="positive",
        source=source,
        title="Template exported",
        actions=[{"kind": "call", "label": "Show in folder", "icon": "folder_open", "fn": lambda: reveal(path)}],
    )


def export_and_notify(template_name: str, folder: Optional[Path] = None, *, source: str) -> ExportResult:
    """Export, then tell the user how it went. Never raises."""
    try:
        path = export_template(template_name, folder)
    except BundleError as exc:
        notify(str(exc), type="warning", source=source, title="Couldn't export this template")
        return ExportResult(error=str(exc))
    except Exception as exc:
        logger.error("Template export failed for %r", template_name, exc_info=True)
        notify("See the log for details.", type="error", source=source, title="Couldn't export this template",
               details=f"{type(exc).__name__}: {exc}")
        return ExportResult(error="Something went wrong while exporting. See the log for details.")
    notify_exported(path, source=source)
    return ExportResult(path=path)
