# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Tests for modules/uiwindows/backup_ui.py: the Backup and restore section."""

from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(ROOT / "tests") not in sys.path:
    sys.path.insert(0, str(ROOT / "tests"))

import pytest  # noqa: E402
from nicegui import ui  # noqa: E402

from modules import backup, unsaved_work  # noqa: E402
from modules.uiwindows import backup_ui as mod, file_picker  # noqa: E402
from ui_sim import run_ui, until  # noqa: E402


@pytest.fixture
def env(monkeypatch, tmp_path):
    e = SimpleNamespace(notes=[], made=[], staged=[], quit=[], waiting=False, online=False, saved={}, folder=tmp_path)
    monkeypatch.setattr(mod, "notify", lambda *a, **k: e.notes.append(k.get("title")))
    monkeypatch.setattr(backup, "load_settings",
                        lambda: {"auto": False, "folder": str(tmp_path), "media": True, "last_auto": 0})
    monkeypatch.setattr(backup, "save_settings", lambda **c: e.saved.update(c) or True)
    monkeypatch.setattr(backup, "restore_waiting", lambda: e.waiting)
    monkeypatch.setattr(backup, "cancel_restore", lambda: setattr(e, "waiting", False))
    monkeypatch.setattr(backup, "uses_online_database", lambda: e.online)

    def create(folder, **kwargs):
        e.made.append((folder, kwargs["include_media"], kwargs["password"]))
        path = tmp_path / "b.zip"
        path.write_bytes(b"x")
        return path

    def stage(path, **kwargs):
        if kwargs["password"] == "wrong":
            raise backup.BackupError("That password doesn't open this backup.")
        e.staged.append((path, kwargs["password"], kwargs["overwrite_online"]))
        e.waiting = True

    monkeypatch.setattr(backup, "create", create)
    monkeypatch.setattr(backup, "stage_restore", stage)
    monkeypatch.setattr(backup, "inspect", lambda path: backup.BackupInfo(path, "1.15.0", 1.7e9, True, 3, 4, 10))
    monkeypatch.setattr(unsaved_work, "request_quit", e.quit.append)
    return e


def test_back_up_with_and_without_a_password(env):
    section = mod.BackupSection()

    async def check(user):
        user.find(kind=ui.button, content="Back up").click()
        await user.should_see("New backup")
        section.form["sign_ins"].value = True
        section.form["second"].value = "something else"
        user.find(kind=ui.button, content="Save backup").click()
        await user.should_see("Use at least 8 characters")
        section.form["first"].value = "long enough"
        user.find(kind=ui.button, content="Save backup").click()
        await user.should_see("The passwords don't match")
        assert env.made == []

    run_ui(section.build, check)


def test_plain_backup(env):
    async def check(user):
        user.find(kind=ui.button, content="Back up").click()
        await user.should_see("New backup")
        user.find(kind=ui.button, content="Save backup").click()
        assert await until(lambda: "Backup saved" in env.notes)
        assert env.made == [(env.folder, True, "")]

    run_ui(lambda: mod.BackupSection().build(), check)


def test_restore_asks_then_offers_to_close(env, monkeypatch):
    env.online = True
    monkeypatch.setattr(file_picker, "open_file_picker",
                        lambda **k: k["on_pick"](SimpleNamespace(path=env.folder / "old.zip")))

    section = mod.BackupSection()

    async def check(user):
        user.find(kind=ui.button, content="Choose file").click()
        await user.should_see("Restore this backup?")
        await user.should_see("3 overlays, 4 media files.")
        section.form["password"].value = "wrong"
        user.find(kind=ui.button, content="Restore").click()
        assert await until(lambda: env.notes == ["Nothing was restored"]) and env.staged == []
        section.form["password"].value = "right one"
        user.find(kind=ui.button, content="Restore").click()
        assert await until(lambda: env.staged == [(env.folder / "old.zip", "right one", False)])
        await user.should_see("Ready to restore")
        await user.should_not_see("Restore this backup?")
        user.find(kind=ui.button, content="Close Mycelian").click()
        assert env.quit == ["restore_backup"]
        user.find(kind=ui.button, content="Cancel it").click()
        assert env.waiting is False

    run_ui(section.build, check)


def test_settings_and_bad_files(env, monkeypatch):
    def refuse(path):
        raise backup.BackupError("no")

    monkeypatch.setattr(backup, "inspect", refuse)
    monkeypatch.setattr(file_picker, "open_file_picker", lambda **k: k["on_pick"](SimpleNamespace(path=env.folder / "new")))

    async def check(user):
        user.find(kind=ui.button, content="Change").click()
        assert env.saved == {"folder": str(env.folder / "new")}
        user.find(kind=ui.button, content="Choose file").click()
        assert await until(lambda: env.notes == ["Can't restore that file"])

    run_ui(lambda: mod.BackupSection().build(), check)


def test_sizes():
    assert mod._size(10) == "1 MB" and mod._size(3 * 1024 ** 3) == "3.0 GB"
