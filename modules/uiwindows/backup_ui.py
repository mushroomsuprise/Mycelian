# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Settings > Database: the Backup and restore section. Its forms open inside the page."""

from __future__ import annotations

import logging
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, Optional

from nicegui import background_tasks, context, run, ui

from .. import backup
from ..notification_engine import notify
from ..ui_buttons import destructive_button, outline_button, primary_button
from ..ui_kit import esc
from .tabs.integration_ui import field, fields, form_panel, hint, reveal, section, switch_row, tool_row

logger = logging.getLogger(__name__)


def _size(count: float) -> str:
    return f"{count / 1024 ** 3:.1f} GB" if count >= 1024 ** 3 else f"{max(1, round(count / 1024 ** 2))} MB"


def _password_field(label: str, tip: str = "") -> Any:
    return field(label, password=True, tip=tip).props("autocomplete=new-password")


def _note(text: str) -> Any:
    return ui.label(text).classes("itg-row-sub")


async def _with_progress(status: Any, work: Callable[[backup.Progress], Any]) -> Any:
    """Run *work* on a worker thread, showing what it reports in *status*."""
    text = {"now": "Starting"}
    status.set_text("Starting…")
    timer = ui.timer(0.3, lambda: status.set_text(text["now"] + "…"))
    try:
        return await run.io_bound(work, lambda now: text.__setitem__("now", now))
    finally:
        timer.cancel()
        status.set_text("")


class BackupSection:
    def __init__(self) -> None:
        self.settings: Dict[str, Any] = {}
        self.box: Any = None
        self.backup_panel: Any = None
        self.restore_panel: Any = None
        self.form: Dict[str, Any] = {}
        self.info: Optional[backup.BackupInfo] = None

    def build(self) -> None:
        self.settings = backup.load_settings()
        with section("backup", "Backup and restore"):
            self.box = ui.element("div").classes("w-full")
            self.show()

    def show(self) -> None:
        """Draw the section with both forms closed."""
        self.form, self.info = {}, None
        self.box.clear()
        with self.box:
            with ui.element("div").classes("flex flex-col gap-2 w-full"):
                if backup.restore_waiting():
                    with ui.element("div"), tool_row("hourglass_top", "Ready to restore",
                                                     "Close Mycelian, then open it again. The restore finishes while it starts. "
                                                     "Anything you change before closing is replaced."):
                        outline_button("Cancel it", self.cancel_restore).props("dense no-wrap").classes("px-3")
                        primary_button("Close Mycelian", self.close_app, icon="logout").props("dense no-wrap").classes("px-3")
                with ui.element("div"):
                    with tool_row("save", "Back up now", "Settings, statistics, connectors, overlays and media in one file."):
                        primary_button("Back up", self.open_backup, icon="save").props("dense no-wrap").classes("px-3")
                    self.backup_panel = ui.element("div").classes("w-full")
                with ui.element("div"):
                    with tool_row("restore", "Restore a backup", "Your current data is backed up first."):
                        outline_button("Choose file", self.pick_backup, icon="folder_open").props("dense no-wrap").classes("px-3")
                    self.restore_panel = ui.element("div").classes("w-full")
                with ui.element("div"), tool_row("folder", "Backup folder", self.settings["folder"]):
                    outline_button("Change", self.pick_folder, icon="edit").props("dense").classes("px-3")
            with ui.element("div").classes("mt-2"):
                switch_row("Weekly backup", f"Keeps the newest {backup.AUTO_KEEP}. Never while OBS is streaming.",
                           self.settings["auto"], lambda on: self.save(auto=on))
                switch_row("Include media", "Your pictures, sounds and videos. Turn off for smaller backups.",
                           self.settings["media"], lambda on: self.save(media=on))
            hint("Keep a copy on another drive too: a backup on this computer is lost with it.")

    def save(self, **changes: Any) -> None:
        self.settings.update(changes)
        if not backup.save_settings(**changes):
            notify("Try again.", type="error", source="app", title="Couldn't save the backup settings")

    def cancel_restore(self) -> None:
        backup.cancel_restore()
        self.show()

    @staticmethod
    def close_app() -> None:
        from ..unsaved_work import request_quit

        request_quit("restore_backup")

    def pick_folder(self) -> None:
        from .file_picker import open_file_picker

        def chosen(result: Any) -> None:
            self.save(folder=str(result.path))
            self.show()

        open_file_picker(title="Choose the backup folder", subtitle="Another drive or a synced folder is safest",
                         extensions=(), on_pick=chosen, mode="folder", scope="system", icon="folder",
                         start=self.settings["folder"])

    def _close_forms(self) -> None:
        self.form, self.info = {}, None
        self.backup_panel.clear()
        self.restore_panel.clear()

    # ----- back up ------------------------------------------------------------------------

    def open_backup(self) -> None:
        self._close_forms()
        with self.backup_panel, form_panel("New backup") as panel:
            sign_ins = switch_row("Include sign-ins", "Only needed to move to another computer. On this one, your sign-ins keep "
                                  "working after a restore.", False, lambda _on: None)
            with ui.element("div").classes("w-full") as box:
                with fields():
                    first = _password_field("Password")
                    second = _password_field("Password again")
                hint("Mycelian can't recover this password. Anyone with the file and the password can use your accounts.",
                     "warning_amber", warn=True)
            box.bind_visibility_from(sign_ins, "value")
            status = _note("")
            with ui.element("div").classes("itg-actions-end"):
                outline_button("Cancel", self._close_forms).props("dense").classes("px-3")
                button = primary_button("Save backup", self.run_backup, icon="save").props("dense").classes("px-3")
        self.form = {"sign_ins": sign_ins, "first": first, "second": second, "status": status, "button": button}
        reveal(panel)

    async def run_backup(self) -> None:
        form = self.form
        password = ""
        if form["sign_ins"].value:
            password = form["first"].value or ""
            if len(password) < backup.MIN_PASSWORD:
                form["first"].error = f"Use at least {backup.MIN_PASSWORD} characters"
                return
            if password != form["second"].value:
                form["second"].error = "The passwords don't match"
                return
        form["button"].disable()
        try:
            path = await _with_progress(form["status"], lambda progress: backup.create(
                Path(self.settings["folder"]), include_media=self.settings["media"], password=password, progress=progress))
        except backup.BackupError as exc:
            notify(str(exc), type="error", source="app", title="The backup failed")
            return
        finally:
            form["button"].enable()
        if self.form is form:
            self._close_forms()
        notify(f"{path} ({_size(path.stat().st_size)})", type="success", source="app", title="Backup saved")

    # ----- restore ------------------------------------------------------------------------

    def pick_backup(self) -> None:
        from .file_picker import open_file_picker

        client = context.client

        async def check(result: Any) -> None:
            try:
                info = await run.io_bound(backup.inspect, result.path)
            except backup.BackupError as exc:
                notify(str(exc), type="error", source="app", title="Can't restore that file")
                return
            with client:
                self.open_restore(info)

        def chosen(result: Any) -> None:
            background_tasks.create(check(result), name="check-backup")

        open_file_picker(title="Choose a backup", subtitle="A .zip file Mycelian made", extensions=(".zip",),
                         on_pick=chosen, scope="system", icon="restore", start=self.settings["folder"])

    def open_restore(self, info: backup.BackupInfo) -> None:
        made = datetime.fromtimestamp(info.created).strftime("%Y-%m-%d %H:%M") if info.created else "an unknown date"
        self._close_forms()
        self.info = info
        password = overwrite = None
        with self.restore_panel, form_panel("Restore this backup?") as panel:
            ui.html(f'<div class="itg-row-title" style="overflow-wrap:anywhere"><b>{esc(info.path.name)}</b></div>'
                    f'<div class="itg-row-sub">From {esc(made)}, Mycelian {esc(info.app_version or "version unknown")}. '
                    f'{info.templates} overlays, {info.media} media files.</div>', sanitize=False)
            hint("Replaces your settings, statistics, connectors and overlays with the ones in the backup. Overlays and media "
                 "you added later stay.")
            hint("Only restore backups you made. A backup can hold connectors that run programs and overlays with code.",
                 "warning_amber", warn=True)
            if info.has_sign_ins:
                with fields(one=True):
                    password = _password_field("Password for the sign-ins", "Leave empty to skip the sign-ins")
            else:
                hint("This backup has no sign-ins. On another computer you have to sign in to your services again.")
            if backup.uses_online_database():
                overwrite = switch_row("Also overwrite my online database", "It isn't changed unless you turn this on. Your sign-ins are in it, so they stay as they are too.",
                                       False, lambda _on: None)
            status = _note("")
            with ui.element("div").classes("itg-actions-end"):
                outline_button("Cancel", self._close_forms).props("dense").classes("px-3")
                button = destructive_button("Restore", self.run_restore, icon="restore").props("dense").classes("px-3")
        self.form = {"password": password, "overwrite": overwrite, "status": status, "button": button}
        reveal(panel)

    async def run_restore(self) -> None:
        form, info = self.form, self.info
        if info is None:
            return
        password, overwrite = form["password"], form["overwrite"]
        form["button"].disable()
        try:
            await _with_progress(form["status"], lambda progress: backup.stage_restore(
                info.path, password=(password.value or "") if password is not None else "",
                overwrite_online=bool(overwrite is not None and overwrite.value),
                safety_folder=Path(self.settings["folder"]), progress=progress))
        except backup.BackupError as exc:
            notify(str(exc), type="error", source="app", title="Nothing was restored")
            return
        finally:
            form["button"].enable()
        self.show()
        reveal(self.box)
