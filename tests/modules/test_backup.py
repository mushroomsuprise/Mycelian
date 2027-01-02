# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Tests for modules/backup.py: making, checking and restoring backups, always in temporary folders."""

from __future__ import annotations

import json
import os
import sqlite3
import sys
import zipfile
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pytest  # noqa: E402

from modules import backup, config_manager as cm, database_manager as dm  # noqa: E402
from modules import encryption_utils, notification_engine, path_utils  # noqa: E402


def write(path: Path, content) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(content, bytes):
        path.write_bytes(content)
    else:
        path.write_text(content if isinstance(content, str) else json.dumps(content), encoding="utf-8")
    return path


def make_db(path: Path, value: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(str(path))) as conn:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("CREATE TABLE IF NOT EXISTS t (v TEXT)")
        conn.execute("DELETE FROM t")
        conn.execute("INSERT INTO t VALUES (?)", (value,))
        conn.commit()


def read_db(path: Path) -> str:
    with closing(sqlite3.connect(str(path))) as conn:
        return conn.execute("SELECT v FROM t").fetchone()[0]


class Computer:
    """One pretend computer: its folders, app version and database settings."""

    def __init__(self, home: Path, monkeypatch):
        self.home, self.mp = home, monkeypatch
        self.version, self.config = "1.15.0", dm.DatabaseConfig(database_type="sql", sql_database_path="mycelian.db")
        self.key = encryption_utils.Fernet.generate_key()
        (home / "data").mkdir(parents=True)
        write(home / ".encryption_key", self.key)

    def use(self) -> "Computer":
        mp, home = self.mp, self.home
        mp.setattr(path_utils, "get_data_path", lambda rel="": os.path.join(str(home), rel))
        mp.setattr(path_utils, "get_template_path", lambda rel="": os.path.join(str(home), "templates", rel))
        mp.setattr(path_utils, "get_assets_path", lambda rel="": os.path.join(str(home), "assets", rel))
        mp.setattr(dm, "get_data_path", path_utils.get_data_path)
        mp.setattr(encryption_utils, "_cached_key", None)
        mp.setattr(backup, "_app_version", lambda: self.version)
        mp.setattr(backup, "default_folder", lambda: home.parent / f"{home.name}-backups")
        mp.setattr(dm.database_manager, "get_config", lambda: self.config)
        mp.setattr(cm.config_manager, "get_database_config", lambda: dict(self.config.__dict__))
        return self

    def fill(self, tag: str) -> "Computer":
        make_db(self.home / "mycelian.db", f"main {tag}")
        make_db(self.home / "data" / "statistics.db", f"stats {tag}")
        write(self.home / "api_credentials.json", {"id": tag})
        write(self.home / "config.json", {"mongodb_connection_string": "secret"})
        write(self.home / "data" / "greeting_flags.json", {"tag": tag})
        write(self.home / "data" / "update_manifest.json", {"tag": tag})
        write(self.home / "themes" / "mine.json", {"tag": tag})
        write(self.home / "templates" / "chat.html", f"chat {tag}")
        write(self.home / "templates" / "_spore" / "goal.spore.json", {"tag": tag})
        write(self.home / "templates" / "template_configs" / "chat.json",
              {"elements": [{"id": "Size", "value": tag, "label": f"Label {tag}"}]})
        write(self.home / "assets" / "alerts" / "horn ä.mp3", tag.encode())
        write(self.home / "assets" / "default_assets" / "app.js", tag)
        write(self.home / "assets" / "alerts" / "run.exe", tag)
        return self

    def text(self, relative: str) -> str:
        return (self.home / relative).read_text(encoding="utf-8")


@pytest.fixture
def pc(tmp_path, monkeypatch):
    return Computer(tmp_path / "pc", monkeypatch).use().fill("old")


@pytest.fixture
def out(tmp_path):
    return tmp_path / "out"


def names(path: Path):
    with zipfile.ZipFile(path) as zf:
        return set(zf.namelist())


def rebuild(source: Path, dest: Path, change) -> Path:
    """A copy of a backup with *change(entries)* applied."""
    with zipfile.ZipFile(source) as zf:
        entries = {n: zf.read(n) for n in zf.namelist()}
    change(entries)
    with zipfile.ZipFile(dest, "w") as zf:
        for name, content in entries.items():
            zf.writestr(name, content)
    return dest


# ----- making ------------------------------------------------------------------------------


def test_contents_and_what_is_left_out(pc, out):
    path = backup.create(out)
    assert names(path) == {
        "manifest.json", "db/main.db", "db/statistics.db", "files/data/greeting_flags.json", "files/themes/mine.json",
        "templates/chat.html", "templates/_spore/goal.spore.json", "templates/template_configs/chat.json",
        "assets/alerts/horn ä.mp3"}
    with zipfile.ZipFile(path) as zf:
        everything = b"".join(zf.read(n) for n in zf.namelist())
    assert pc.key not in everything and b"secret" not in everything
    info = backup.inspect(path)
    assert (info.app_version, info.templates, info.media, info.has_sign_ins) == ("1.15.0", 1, 1, False)
    assert not any(n.startswith("assets/") for n in names(backup.create(out, include_media=False)))
    assert len(list(out.iterdir())) == 2  # same second: two names, and no partial files


def test_database_in_use_is_copied_with_its_newest_data(pc, out):
    with closing(sqlite3.connect(str(pc.home / "mycelian.db"))) as live:
        live.execute("UPDATE t SET v = 'not checkpointed'")
        live.commit()
        path = backup.create(out)
    with zipfile.ZipFile(path) as zf:
        write(out / "x.db", zf.read("db/main.db"))
    assert read_db(out / "x.db") == "not checkpointed"


def test_failures_leave_nothing_behind(pc, out, monkeypatch):
    with pytest.raises(backup.BackupError, match="at least 8"):
        backup.create(out, password="short")
    write(pc.home / "data" / "statistics.db", b"SQLite format 3\0" + b"junk" * 500)
    for suffix in ("-wal", "-shm"):
        (pc.home / "data" / f"statistics.db{suffix}").unlink(missing_ok=True)
    with pytest.raises(backup.BackupError):
        backup.create(out)
    assert list(out.iterdir()) == []
    assert backup._busy.acquire(blocking=False)
    try:
        with pytest.raises(backup.BackupError, match="still running"):
            backup.create(out)
    finally:
        backup._busy.release()


# ----- restoring ---------------------------------------------------------------------------


def test_round_trip_on_the_same_computer(pc, out):
    path = backup.create(out)
    pc.fill("new")
    write(pc.home / "templates" / "later.html", "added later")
    safety = backup.stage_restore(path)
    assert read_db(pc.home / "mycelian.db") == "main new" and backup.restore_waiting()  # nothing changes until relaunch
    assert backup.apply_pending() and not backup.restore_waiting()
    assert read_db(pc.home / "mycelian.db") == "main old" and read_db(pc.home / "data/statistics.db") == "stats old"
    assert pc.text("templates/chat.html") == "chat old" and pc.text("templates/later.html") == "added later"
    assert pc.text("assets/alerts/horn ä.mp3") == "old" and "old" in pc.text("themes/mine.json")
    # Not part of a backup, so untouched.
    assert "new" in pc.text("data/update_manifest.json") and pc.text("assets/default_assets/app.js") == "new"
    assert "new" in pc.text("api_credentials.json") and pc.text(".encryption_key") == pc.key.decode()
    result = backup.take_result()
    assert result["problems"] == [] and result["safety"] == str(safety) and backup.take_result() is None
    # The safety backup brings the newer data back.
    backup.stage_restore(safety)
    assert backup.apply_pending() and read_db(pc.home / "mycelian.db") == "main new"
    assert backup.apply_pending() is False


def test_media_added_beside_the_apps_own_files_moves_along(pc, out, tmp_path, monkeypatch):
    """The file picker puts a file in the folder that is open: the top of assets, or one of the default folders."""
    added = ("assets/cheer.mp3", "assets/default_assets/images/mine.png", "assets/default_assets/fonts/My Font.ttf")
    for name in added:
        write(pc.home / name, "mine")
    built_in = "assets/default_assets/images/Mycelian.png"
    write(pc.home / built_in, "1.15")
    path = backup.create(out)
    assert set(added) <= names(path)
    assert built_in not in names(path) and "assets/default_assets/app.js" not in names(path)
    assert not any(n.startswith("assets/") for n in names(backup.create(out, include_media=False)))

    other = Computer(tmp_path / "other", monkeypatch).use().fill("other")
    write(other.home / built_in, "this version")
    backup.stage_restore(rebuild(path, out / "edited.zip", lambda e: e.update({built_in: b"from the zip"})))
    assert backup.apply_pending()
    assert [other.text(name) for name in added] == ["mine"] * 3
    assert other.text(built_in) == "this version"


def test_restore_waits_while_another_database_is_chosen(pc, out, monkeypatch):
    """The restore goes into the database config.json names, which isn't the one that is open and backed up here."""
    path = backup.create(out)
    chosen = dm.DatabaseConfig(database_type="sql", sql_database_path="other.db")
    monkeypatch.setattr(cm.config_manager, "get_database_config", lambda: dict(chosen.__dict__))
    with pytest.raises(backup.BackupError, match="Restart Mycelian first"):
        backup.stage_restore(path)
    assert not backup.restore_waiting()
    pc.use()
    backup.stage_restore(path)
    assert backup.restore_waiting()


def test_moving_to_another_computer_with_sign_ins(pc, out, tmp_path, monkeypatch):
    path = backup.create(out, password="correct horse")
    assert "sign-ins.enc" in names(path)
    other = Computer(tmp_path / "other", monkeypatch).use()
    make_db(other.home / "mycelian.db", "fresh")
    with pytest.raises(backup.BackupError, match="password doesn't open"):
        backup.stage_restore(path, password="wrong password")
    assert not backup.restore_waiting()
    backup.stage_restore(path, password="correct horse")
    assert backup.apply_pending()
    assert other.text(".encryption_key") == pc.key.decode() and "old" in other.text("api_credentials.json")
    assert read_db(other.home / "mycelian.db") == "main old"
    if os.name == "posix":
        assert (other.home / ".encryption_key").stat().st_mode & 0o077 == 0


def test_without_the_password_the_key_stays(pc, out, tmp_path, monkeypatch):
    path = backup.create(out, password="correct horse")
    other = Computer(tmp_path / "other", monkeypatch).use().fill("theirs")
    backup.stage_restore(path)
    assert backup.apply_pending() and other.text(".encryption_key") == other.key.decode()


def test_older_backup_keeps_this_versions_own_files(pc, out):
    path = backup.create(out)
    pc.version = "1.16.0"
    pc.fill("new")
    write(pc.home / "templates" / "mine.html", "my newer overlay")
    write(pc.home / "data" / "update_manifest.json",
          {"files": {"templates/chat.html": {}, "templates/template_configs/chat.json": {}}})
    path = rebuild(path, out / "b.zip", lambda e: e.update({"templates/mine.html": b"my older overlay"}))
    backup.stage_restore(path)
    assert backup.apply_pending()
    assert pc.text("templates/chat.html") == "chat new"  # shipped: the app's own version stays
    element = json.loads(pc.text("templates/template_configs/chat.json"))["elements"][0]
    assert element == {"id": "Size", "value": "old", "label": "Label new"}  # with the user's value
    assert pc.text("templates/mine.html") == "my older overlay"


def test_interrupted_restore_carries_on(pc, out, monkeypatch):
    path = backup.create(out)
    pc.fill("new")
    backup.stage_restore(path)
    real, broken = backup._put, [True]

    def flaky(source, dest, **kwargs):
        if broken[0] and dest.name == "mycelian.db":
            raise PermissionError("in use")
        real(source, dest, **kwargs)

    monkeypatch.setattr(backup, "_put", flaky)
    assert backup.apply_pending() is False and backup.restore_waiting()
    result = backup.take_result()
    assert result["again"] and "in use" in result["problems"][0]
    assert read_db(pc.home / "mycelian.db") == "main new" and pc.text("templates/chat.html") == "chat old"
    broken[0] = False
    assert backup.apply_pending() and read_db(pc.home / "mycelian.db") == "main old"


def test_a_restore_that_never_works_is_dropped(pc, out, monkeypatch):
    path = backup.create(out)
    backup.stage_restore(path)
    monkeypatch.setattr(backup, "_apply", lambda *a: ["always"])
    for left in (True, True, False):
        assert backup.apply_pending() is False and backup.restore_waiting() is left
    assert backup.take_result()["again"] is False


def test_damaged_marker_does_not_stop_the_app(pc):
    write(backup.pending_dir() / "pending.json", "{ not json")
    assert backup.apply_pending() is False and not backup.restore_waiting()


def test_names_windows_cannot_store_are_reported(pc, out, monkeypatch):
    write(pc.home / "assets" / "alerts" / "why?.mp3", b"x")
    path = backup.create(out)
    assert "assets/alerts/why?.mp3" in names(path)
    monkeypatch.setattr(backup, "_fits_here", lambda name: "?" not in name)
    backup.stage_restore(path)
    assert backup.apply_pending() is False and not backup.restore_waiting()
    assert "why?.mp3" in backup.take_result()["problems"][0]


def test_earlier_versions_are_in_it_but_not_unsaved_work_and_the_bin(pc, out):
    base = pc.home / "data" / "spore_studio"
    version = write(base / "versions" / "my ä" / "1750000000000.json", {"model": {}})
    write(base / "renames.json", {"renames": []})
    for other in ("drafts/template_goal.json", "bin/1750000000000/item.json", "versions/goal/1750000000000.json.tmp",
                  "versions/goal/notes.json"):
        write(base / other, {})
    path = backup.create(out)
    kept = "files/data/spore_studio/versions/my ä/1750000000000.json"
    assert {n for n in names(path) if "spore_studio/" in n} == {kept, "files/data/spore_studio/renames.json"}
    version.unlink()
    backup.stage_restore(path)
    assert backup.apply_pending() and version.is_file()


# ----- untrusted files ---------------------------------------------------------------------


@pytest.mark.parametrize("name", [
    "assets/../../evil.png", "/etc/passwd", "files/config.json", "files/.encryption_key", "assets/alerts/a.exe",
    "assets/default_assets/x.js", "templates/_other/x.html", "db/other.db", "assets\\a\\b.png", "files/themes/a/b.json",
    "assets/a//b.png", "main.py", "assets/x.js", "assets/x.json", "assets/default_assets/spore_studio/x.css",
    "assets/default_assets/x.html", "templates/x.py",
    "files/data/spore_studio/drafts/a.json", "files/data/spore_studio/versions/a/b/1750000000000.json",
    "files/data/spore_studio/versions/1750000000000.json"])
def test_files_that_do_not_belong_are_refused(pc, out, name):
    assert not backup.allowed(name)
    path = rebuild(backup.create(out), out / "bad.zip", lambda e: e.update({name: b"x"}))
    with pytest.raises(backup.BackupError):
        backup.stage_restore(path)
    assert not backup.restore_waiting()


def test_other_and_damaged_files_are_refused(pc, out):
    good = backup.create(out)
    with pytest.raises(backup.BackupError, match="isn't a Mycelian backup"):
        backup.inspect(write(out / "a.zip", b"not a zip"))
    with pytest.raises(backup.BackupError, match="isn't a Mycelian backup"):
        backup.inspect(rebuild(good, out / "b.zip", lambda e: e.pop("manifest.json")))
    with pytest.raises(backup.BackupError, match="isn't a Mycelian backup"):
        backup.inspect(rebuild(good, out / "c.zip", lambda e: e.update({"manifest.json": b'{"format": "x"}'})))
    with pytest.raises(backup.BackupError):
        backup.inspect(out / "missing.zip")
    link = zipfile.ZipInfo("assets/alerts/link.png")
    link.external_attr = 0o120777 << 16
    with zipfile.ZipFile(good) as src, zipfile.ZipFile(out / "d.zip", "w") as zf:
        for n in src.namelist():
            zf.writestr(n, src.read(n))
        zf.writestr(link, "/etc/passwd")
    with pytest.raises(backup.BackupError, match="can't restore"):
        backup.inspect(out / "d.zip")
    bad_db = rebuild(good, out / "e.zip", lambda e: e.update({"db/main.db": b"SQLite format 3\0" + b"junk" * 500}))
    with pytest.raises(backup.BackupError):
        backup.stage_restore(bad_db)
    data = bytearray(good.read_bytes())
    data[len(data) // 3] ^= 0xFF
    with pytest.raises(backup.BackupError):
        backup.stage_restore(write(out / "f.zip", bytes(data)))
    assert not backup.restore_waiting() and read_db(pc.home / "mycelian.db") == "main old"


def test_newer_backups_are_refused(pc, out):
    pc.version = "2.0"
    path = backup.create(out)
    pc.version = "1.15.0"
    with pytest.raises(backup.BackupError, match=r"newer Mycelian \(2.0\)"):
        backup.inspect(path)
    pc.version = "2.0.0"
    assert backup.inspect(path).app_version == "2.0"


# ----- online databases --------------------------------------------------------------------


def test_online_database_is_exported_and_only_overwritten_when_asked(pc, out, monkeypatch):
    calls = []

    def migrate(source, target):
        calls.append((source.database_type, target.database_type))
        if target.database_type == "sql":
            make_db(Path(target.sql_database_path), "from the cloud")
        return True

    monkeypatch.setattr(dm.database_manager, "_migrate_data", migrate)
    pc.config = dm.DatabaseConfig(database_type="mongodb")
    path = backup.create(out)
    assert calls == [("mongodb", "sql")]
    backup.stage_restore(path)
    calls.clear()
    assert backup.apply_pending() and calls == [] and read_db(pc.home / "mycelian.db") == "main old"
    backup.stage_restore(path, overwrite_online=True)
    calls.clear()
    assert backup.apply_pending() and calls == [("sql", "mongodb")]


def test_partial_online_export_is_not_a_backup(pc, out, monkeypatch):
    monkeypatch.setattr(dm.database_manager, "_migrate_data", lambda s, t: False)
    monkeypatch.setattr(dm.database_manager, "last_migration_result", {"failed": 3})
    pc.config = dm.DatabaseConfig(database_type="firebase")
    with pytest.raises(backup.BackupError, match="3 items"):
        backup.create(out)
    assert list(out.iterdir()) == []


# ----- weekly backups ----------------------------------------------------------------------


@pytest.fixture
def saved(monkeypatch, out):
    docs = {backup.SETTINGS_PATH: {"auto": True, "folder": str(out), "media": False}}
    monkeypatch.setattr(dm, "get_data_checked", lambda path: (docs.get(path), True))
    monkeypatch.setattr(dm, "set_data", lambda path, value: docs.__setitem__(path, value) or True)
    monkeypatch.setattr(backup, "_streaming", lambda: False)
    return docs


def test_weekly_backup_when_due_and_old_ones_removed(pc, out, saved, monkeypatch):
    out.mkdir()
    for day in range(1, 8):
        write(out / f"mycelian-auto-2020-01-0{day}-120000.zip", b"x")
    keep = [write(out / n, b"x") for n in ("mycelian-backup-2020-01-01-120000.zip", "mycelian-auto-notes.zip", "holiday.zip")]
    made = backup.run_auto_if_due(now=1_000_000_000)
    assert made.name.startswith(backup.AUTO_PREFIX) and all(p.exists() for p in keep)
    assert len(list(out.glob("mycelian-auto-2*.zip"))) == backup.AUTO_KEEP and made.exists()
    assert backup.run_auto_if_due(now=1_000_000_000 + 3600) is None
    assert backup.run_auto_if_due(now=1_000_000_000 + backup.AUTO_EVERY_S) is not None
    assert backup.run_auto_if_due(now=5) is not None  # the clock was set back
    monkeypatch.setattr(backup, "_streaming", lambda: True)
    assert backup.run_auto_if_due(now=9_000_000_000) is None
    saved[backup.SETTINGS_PATH]["auto"] = False
    monkeypatch.setattr(backup, "_streaming", lambda: False)
    assert backup.run_auto_if_due(now=9_000_000_000) is None


def test_settings_defaults(pc, saved):
    saved.clear()
    settings = backup.load_settings()
    assert settings["auto"] is False and settings["media"] is True and settings["last_auto"] == 0
    assert backup.save_settings(auto=True) and saved[backup.SETTINGS_PATH]["auto"] is True


def test_loop_reports_a_failure_once(monkeypatch):
    notes, rounds = [], []

    def fail():
        rounds.append(1)
        raise backup.BackupError("The drive is gone")

    monkeypatch.setattr(notification_engine, "notify", lambda message, **k: notes.append(message))
    monkeypatch.setattr(backup, "run_auto_if_due", fail)
    monkeypatch.setattr(backup, "_stop", SimpleNamespace(wait=lambda seconds: len(rounds) >= 3))
    backup._loop()
    assert len(rounds) == 3 and notes == ["The drive is gone"]


def test_result_is_shown_at_the_next_start(pc, monkeypatch):
    notes = []
    monkeypatch.setattr(notification_engine, "notify", lambda message, **k: notes.append(k["title"]))
    backup._report_restore()
    write(backup._result_file(), {"problems": [], "safety": "x.zip"})
    backup._report_restore()
    write(backup._result_file(), {"problems": ["a"], "safety": "x.zip", "again": True})
    backup._report_restore()
    assert notes == ["Backup restored", "Some of the backup wasn't restored"]


# ----- what a restore must not lose -----------------------------------------------------------


def test_the_key_from_before_comes_back_with_its_safety_backup(pc, out, tmp_path, monkeypatch):
    path = backup.create(out, password="correct horse")
    other = Computer(tmp_path / "other", monkeypatch).use().fill("theirs")
    safety = backup.stage_restore(path, password="correct horse")
    assert backup.apply_pending() and other.text(".encryption_key") == pc.key.decode()
    backup.stage_restore(safety)
    assert backup.apply_pending()
    assert other.text(".encryption_key") == other.key.decode() and "theirs" in other.text("api_credentials.json")
    assert read_db(other.home / "mycelian.db") == "main theirs"


def test_the_key_stays_when_the_online_database_does(pc, out, monkeypatch):
    monkeypatch.setattr(dm.database_manager, "_migrate_data",
                        lambda _source, target: make_db(Path(target.sql_database_path), "cloud") or True)
    path = backup.create(out, password="correct horse")
    pc.config = dm.DatabaseConfig(database_type="mongodb")
    write(pc.home / ".encryption_key", "the key the online database needs")
    backup.stage_restore(path, password="correct horse")
    assert backup.apply_pending() and pc.text(".encryption_key") == "the key the online database needs"


def test_the_key_waits_for_its_database(pc, out, tmp_path, monkeypatch):
    path = backup.create(out, password="correct horse")
    other = Computer(tmp_path / "other", monkeypatch).use().fill("theirs")
    backup.stage_restore(path, password="correct horse")
    real = backup._put_main_db
    monkeypatch.setattr(backup, "_put_main_db", lambda source: (_ for _ in ()).throw(OSError("disk full")))
    assert not backup.apply_pending() and other.text(".encryption_key") == other.key.decode()
    monkeypatch.setattr(backup, "_put_main_db", real)
    assert backup.apply_pending() and other.text(".encryption_key") == pc.key.decode()


def test_own_files_come_back_without_an_updaters_list(pc, out):
    write(pc.home / "templates" / "my_own.html", "good")
    write(pc.home / "assets" / "mine" / "p.png", b"good")
    path = backup.create(out)
    pc.version = "1.16.0"
    pc.fill("new")
    (pc.home / "data" / "update_manifest.json").unlink()  # only the in-app updater writes it
    write(pc.home / "templates" / "my_own.html", "broken")
    write(pc.home / "assets" / "mine" / "p.png", b"broken")
    backup.stage_restore(path)
    assert backup.apply_pending()
    assert pc.text("templates/my_own.html") == "good" and pc.text("assets/mine/p.png") == "good"
    assert pc.text("templates/chat.html") == "chat new"


def test_a_failed_copy_leaves_the_database_whole(tmp_path, monkeypatch):
    make_db(tmp_path / "source.db", "restored")
    make_db(tmp_path / "live.db", "old")
    with closing(sqlite3.connect(str(tmp_path / "live.db"))) as conn:
        conn.execute("PRAGMA wal_autocheckpoint=0")
        conn.execute("UPDATE t SET v = 'newest'")
        conn.commit()
        for suffix in ("", "-wal"):  # as after a crash: the newest change is only in the -wal file
            (tmp_path / f"crashed.db{suffix}").write_bytes((tmp_path / f"live.db{suffix}").read_bytes())

    def full(*_args, **_kwargs):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(backup.shutil, "copyfile", full)
    with pytest.raises(OSError):
        backup._put_database(tmp_path / "source.db", tmp_path / "crashed.db")
    assert read_db(tmp_path / "crashed.db") == "newest"


def test_every_kind_of_media_the_app_offers_is_backed_up():
    from modules.uiwindows.file_picker import AUDIO_EXTS, IMAGE_EXTS, VIDEO_EXTS

    assert [e for e in (*VIDEO_EXTS, *AUDIO_EXTS, *IMAGE_EXTS) if not backup.allowed("assets/x/a" + e)] == []


def test_settings_that_could_not_be_read_are_not_replaced(pc, monkeypatch):
    saved = []
    monkeypatch.setattr(dm, "get_data_checked", lambda _path: ({}, False))
    monkeypatch.setattr(dm, "set_data", lambda *args: saved.append(args) or True)
    assert backup.save_settings(last_auto=5.0) is False and saved == []
