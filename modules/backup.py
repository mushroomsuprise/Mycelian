# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Backup and restore: one zip with the user's data.

Layout::

    manifest.json     {"format": "mycelian-backup", "format_version": 1, "app_version": ...}
    db/main.db        the main database. Firebase and MongoDB data is exported to the same format
    db/<name>.db      statistics, games tracker, subscriber registry
    files/...         themes, small settings files and earlier versions of templates, relative to the data folder
    templates/...     overlays, Spore Studio models and scenes, Source Settings
    assets/...        the user's pictures, sounds and videos (optional)
    sign-ins.enc      only with a password: the encryption key and app credentials

Saved sign-ins are encrypted in the database, and the key is left out unless a password is
given. Spore Studio's unsaved work and its bin stay out: both are for this computer and for a
short while, and the bin can hold large videos. A backup without one still restores them on the computer it was made on, because the
key is still there. The database connection (``config.json``) is never included.

Restoring happens in two steps. :func:`stage_restore` checks the zip, makes a safety backup
and unpacks to ``data/restore_pending``. :func:`apply_pending` runs at the next launch, before
anything opens a database, and moves the files into place. An interrupted restore carries on
at the launch after that.
"""

from __future__ import annotations

import base64
import json
import logging
import os
import re
import shutil
import sqlite3
import stat
import sys
import tempfile
import threading
import time
import zipfile
from contextlib import closing
from dataclasses import dataclass, field, replace
from pathlib import Path, PurePosixPath
from typing import Any, Callable, Dict, Iterator, List, Optional, Set, Tuple

from .hub_safe_lock import HubSafeLock

logger = logging.getLogger(__name__)

FORMAT = "mycelian-backup"
FORMAT_VERSION = 1
SETTINGS_PATH = "Backup/Settings"
AUTO_PREFIX = "mycelian-auto-"
MANUAL_PREFIX = "mycelian-backup-"
SAFETY_PREFIX = "mycelian-before-restore-"
AUTO_EVERY_S = 7 * 24 * 3600
AUTO_KEEP = 5
MIN_PASSWORD = 8
MAX_FILES = 100_000
MAX_JSON_BYTES = 20 * 1024 * 1024
MAX_ATTEMPTS = 3

SIGN_INS = "sign-ins.enc"
KEY_FILE = ".encryption_key"
CREDENTIALS_FILE = "api_credentials.json"
MAIN_DB = "db/main.db"
DATA_DBS = ("statistics.db", "game_tracker.db", "twitch_subscriber_registry.db")
DATA_FILES = (
    "notification_center_history.json", "template_preview_settings.json",
    "data/greeting_flags.json", "data/twitch_avatars.json", "data/spore_studio_ui_prefs.json",
    "data/spore_studio/renames.json",
)
# Earlier versions of templates: <folder>/<template>/<time>.json
VERSIONS = "data/spore_studio/versions"
_VERSION_RE = re.compile(re.escape(f"files/{VERSIONS}/") + r"[^/]+/\d{13}\.json")
MEDIA = frozenset({
    ".png", ".jpg", ".jpeg", ".gif", ".webp", ".apng", ".avif", ".bmp", ".ico", ".svg",
    ".mp3", ".wav", ".ogg", ".oga", ".m4a", ".aac", ".flac", ".opus", ".weba",
    ".mp4", ".webm", ".mov", ".m4v", ".mkv", ".ogv",
    ".ttf", ".otf", ".ttc", ".woff", ".woff2", ".json", ".txt", ".css", ".js",
})
# Already compressed: packing them again only costs time.
_STORED = frozenset({".jpg", ".jpeg", ".png", ".gif", ".webp", ".avif", ".mp3", ".ogg", ".m4a", ".aac", ".opus",
                     ".weba", ".mp4", ".webm", ".mov", ".m4v", ".mkv", ".ogv", ".woff", ".woff2"})

# Page code and data only belong in an overlay's own folder, not beside the app's own files.
_LOOSE_MEDIA = MEDIA - {".json", ".txt", ".css", ".js"}

Progress = Callable[[str], None]


class BackupError(Exception):
    """Something the user has to know about; the message is for them."""


@dataclass
class BackupInfo:
    path: Path
    app_version: str
    created: float
    has_sign_ins: bool
    templates: int
    media: int
    unpacked_bytes: int
    files: List[str] = field(default_factory=list)


# ----- places -----------------------------------------------------------------------------


def _data(relative: str = "") -> Path:
    from .path_utils import get_data_path

    return Path(get_data_path(relative))


def _roots() -> Dict[str, Path]:
    """Where each part of the zip lives on this computer."""
    from .path_utils import get_assets_path, get_template_path

    return {"files": _data(), "templates": Path(get_template_path()), "assets": Path(get_assets_path())}


def pending_dir() -> Path:
    return _data(os.path.join("data", "restore_pending"))


def _old_sign_ins(safety_backup: str) -> Path:
    """This computer's own key from before a restore replaced it. The safety backup made then can't hold the
    key (it has no password), so restoring that backup takes it from here."""
    return _data(os.path.join("data", "sign_ins_before_restore", Path(safety_backup).stem))


def _result_file() -> Path:
    return _data(os.path.join("data", "restore_result.json"))


def default_folder() -> Path:
    """Outside the app folder, so removing Mycelian doesn't remove the backups."""
    documents = Path.home() / "Documents"
    return (documents if documents.is_dir() else Path.home()) / "Mycelian Backups"


def _app_version() -> str:
    from .template_bundles import _app_version as version

    return version()


def _version_key(text: str) -> Tuple[int, ...]:
    numbers = [int(n) for n in re.findall(r"\d+", text)[:4]]
    while numbers and numbers[-1] == 0:
        numbers.pop()
    return tuple(numbers)


def allowed(name: str) -> bool:
    """Whether *name* is something a backup may contain. Used both ways, so a zip can't add anything else."""
    parts = name.split("/")
    if name != PurePosixPath(name).as_posix() or name.startswith("/") or any(p in ("", ".", "..") for p in parts):
        return False
    if re.search(r"[\\\x00-\x1f]", name) or re.match(r"[A-Za-z]:", parts[-1]):
        return False
    group, rest = parts[0], "/".join(parts[1:])
    suffix = PurePosixPath(name).suffix.lower()
    if group == "db":
        return rest == "main.db" or rest in DATA_DBS
    if group == "files":
        return rest in DATA_FILES or bool(_VERSION_RE.fullmatch(name)) or (len(parts) == 3 and parts[1] == "themes" and suffix == ".json")
    if group == "templates":
        return (rest == ".forced_settings_applied.json" or (len(parts) == 2 and suffix == ".html")
                or (parts[1] in ("_spore", "_containers", "template_configs") and suffix in (".json", ".html")))
    if group == "assets":
        loose = len(parts) == 2 or parts[1] == "default_assets"
        return suffix in (_LOOSE_MEDIA if loose else MEDIA)
    return False


def _fits_here(name: str) -> bool:
    """Windows can't store some names that macOS and Linux allow."""
    return sys.platform != "win32" or not (
        re.search(r'[:*?"<>|]', name) or any(p != p.rstrip(" .") for p in name.split("/")))


# ----- making a backup --------------------------------------------------------------------


def _collect(include_media: bool) -> Iterator[Tuple[str, Path]]:
    """(name in the zip, file) for everything but the databases."""
    roots, shipped = _roots(), _shipped_files() if include_media else set()
    for relative in DATA_FILES:
        if (roots["files"] / relative).is_file():
            yield f"files/{relative}", roots["files"] / relative
    places = [("files", roots["files"] / "themes"), ("files", roots["files"] / VERSIONS), ("templates", roots["templates"])]
    if include_media:
        places.append(("assets", roots["assets"]))
    for group, start in places:
        for folder, dirs, names in os.walk(start, followlinks=False):
            dirs.sort()
            for file_name in sorted(names):
                full = Path(folder) / file_name
                name = f"{group}/{full.relative_to(roots[group]).as_posix()}"
                if name.startswith("assets/default_assets/") and name in shipped:
                    continue  # the app brings these itself; only what the user added is theirs
                if allowed(name) and not full.is_symlink() and full.is_file():
                    yield name, full


def _copy_sqlite(source: Path, dest: Path) -> None:
    """A consistent copy of a database that may be in use, checked before it is trusted."""
    with closing(sqlite3.connect(str(source), timeout=30)) as src, closing(sqlite3.connect(str(dest))) as out:
        src.backup(out)
        out.execute("PRAGMA journal_mode=DELETE")
        _check_sqlite(out, source.name)


def _check_sqlite(conn: sqlite3.Connection, name: str) -> None:
    try:
        ok = conn.execute("PRAGMA quick_check").fetchone()[0] == "ok"
    except sqlite3.DatabaseError:
        ok = False
    if not ok:
        raise BackupError(f"The database {name} is damaged.")


def _export_main_db(dest: Path) -> None:
    from .database_manager import DatabaseConfig, database_manager

    config = replace(database_manager.get_config())
    if config.database_type == "sql":
        from .path_utils import get_data_path

        path = Path(config.sql_database_path or "mycelian.db")
        source = path if path.is_absolute() else Path(get_data_path(str(path)))
        if not source.is_file():
            raise BackupError(f"The database file wasn't found: {source}")
        _copy_sqlite(source, dest)
        return
    raw = dest.with_name("export.db")
    if not database_manager._migrate_data(config, DatabaseConfig(database_type="sql", sql_database_path=str(raw))):
        why = database_manager.last_migration_result
        raise BackupError(why.get("error") or f"{why.get('failed', 'Some')} items couldn't be read from the online database.")
    _copy_sqlite(raw, dest)


def _fernet(password: str, salt: bytes) -> Any:
    from cryptography.fernet import Fernet
    from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

    key = Scrypt(salt=salt, length=32, n=2 ** 15, r=8, p=1).derive(password.encode("utf-8"))
    return Fernet(base64.urlsafe_b64encode(key))


def _pack_sign_ins(password: str) -> bytes:
    from .encryption_utils import _get_encryption_key

    parts = {KEY_FILE: _get_encryption_key().decode("ascii")}
    credentials = _data(CREDENTIALS_FILE)
    if credentials.is_file():
        parts[CREDENTIALS_FILE] = credentials.read_text(encoding="utf-8")
    salt = os.urandom(16)
    return salt + _fernet(password, salt).encrypt(json.dumps(parts).encode("utf-8"))


def _unpack_sign_ins(blob: bytes, password: str) -> Dict[str, str]:
    from cryptography.fernet import Fernet, InvalidToken

    try:
        parts = json.loads(_fernet(password, blob[:16]).decrypt(blob[16:]))
        Fernet(parts[KEY_FILE].encode("ascii"))
        json.loads(parts.get(CREDENTIALS_FILE) or "{}")
    except InvalidToken:
        raise BackupError("That password doesn't open this backup.") from None
    except (KeyError, TypeError, ValueError, AttributeError):
        raise BackupError("The sign-ins in this backup are damaged.") from None
    return {name: parts[name] for name in (KEY_FILE, CREDENTIALS_FILE) if parts.get(name)}


_busy = HubSafeLock()


def create(folder: Path, *, include_media: bool = True, password: str = "", prefix: str = MANUAL_PREFIX,
           progress: Optional[Progress] = None) -> Path:
    """Write a backup into *folder* and return its path. The zip only gets its name once it is complete."""
    if password and len(password) < MIN_PASSWORD:
        raise BackupError(f"Use a password of at least {MIN_PASSWORD} characters.")
    if not _busy.acquire(blocking=False):
        raise BackupError("Another backup or restore is still running.")
    try:
        return _create(Path(folder), include_media, password, prefix, progress or (lambda _text: None))
    except OSError as exc:
        raise BackupError(f"The backup couldn't be written: {exc.strerror or exc}") from exc
    except sqlite3.Error as exc:
        raise BackupError(f"A database couldn't be copied: {exc}") from exc
    finally:
        _busy.release()


def _create(folder: Path, include_media: bool, password: str, prefix: str, progress: Progress) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    base = prefix + time.strftime("%Y-%m-%d-%H%M%S")
    target, number = folder / f"{base}.zip", 2
    while target.exists():
        target, number = folder / f"{base}-{number}.zip", number + 1
    partial = target.with_name(target.name + ".partial")
    work = Path(tempfile.mkdtemp(prefix="mycelian-backup-"))
    try:
        progress("Copying your data")
        _export_main_db(work / "main.db")
        databases = [(MAIN_DB, work / "main.db")]
        for name in DATA_DBS:
            source = _data(os.path.join("data", name))
            if source.is_file():
                _copy_sqlite(source, work / name)
                databases.append((f"db/{name}", work / name))
        progress("Copying overlays and media")
        files = list(_collect(include_media))
        manifest = {"format": FORMAT, "format_version": FORMAT_VERSION, "app_version": _app_version(),
                    "created": time.time(), "platform": sys.platform, "sign_ins": bool(password)}
        with zipfile.ZipFile(partial, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("manifest.json", json.dumps(manifest, indent=2))
            if password:
                zf.writestr(SIGN_INS, _pack_sign_ins(password))
            for name, path in databases:
                zf.write(path, name)
            for name, path in files:
                packed = path.suffix.lower() in _STORED
                try:
                    zf.write(path, name, compress_type=zipfile.ZIP_STORED if packed else zipfile.ZIP_DEFLATED)
                except FileNotFoundError:
                    logger.info("Backup: %s disappeared while backing up", name)
                except ValueError:  # a file date the zip format can't hold
                    zf.writestr(name, path.read_bytes())
        progress("Checking the backup")
        with zipfile.ZipFile(partial) as zf:
            bad = zf.testzip()
        if bad:
            raise BackupError(f"The backup didn't read back correctly ({bad}). Try another folder or drive.")
        os.replace(partial, target)
    finally:
        shutil.rmtree(work, ignore_errors=True)
        partial.unlink(missing_ok=True)
    logger.info("Backup written: %s (%d files)", target, len(files) + len(databases))
    return target


# ----- reading a backup -------------------------------------------------------------------


def inspect(path: Path) -> BackupInfo:
    """Check a backup without unpacking it."""
    try:
        with zipfile.ZipFile(path) as zf:
            return _inspect(zf, Path(path))
    except (zipfile.BadZipFile, EOFError, NotImplementedError):
        raise BackupError("That file isn't a Mycelian backup, or it is damaged.") from None
    except OSError as exc:
        raise BackupError(f"The backup couldn't be read: {exc.strerror or exc}") from exc


def _inspect(zf: zipfile.ZipFile, path: Path) -> BackupInfo:
    infos = [i for i in zf.infolist() if not i.is_dir()]
    names = [i.filename for i in infos]
    if len(infos) > MAX_FILES or len(set(names)) != len(names):
        raise BackupError("That backup has too many files or lists one twice, so it wasn't opened.")
    for info in infos:
        if info.filename not in ("manifest.json", SIGN_INS) and not allowed(info.filename):
            raise BackupError(f"The backup contains a file that doesn't belong there ({info.filename!r}), so it wasn't opened.")
        if info.flag_bits & 0x1 or stat.S_ISLNK(info.external_attr >> 16):
            raise BackupError(f"The backup contains something Mycelian can't restore ({info.filename!r}).")
    if "manifest.json" not in names or MAIN_DB not in names:
        raise BackupError("That zip isn't a Mycelian backup.")
    try:
        if zf.getinfo("manifest.json").file_size > MAX_JSON_BYTES:
            raise ValueError("too large")
        manifest = json.loads(zf.read("manifest.json"))
        if manifest["format"] != FORMAT:
            raise ValueError("another format")
        newer = int(manifest["format_version"]) > FORMAT_VERSION
        version, created = str(manifest.get("app_version") or ""), float(manifest.get("created") or 0)
    except (KeyError, TypeError, ValueError):
        raise BackupError("That zip isn't a Mycelian backup.") from None
    if newer or _version_key(version) > _version_key(_app_version()) > ():
        raise BackupError(f"This backup was made by a newer Mycelian{f' ({version})' if version else ''}. Update first, "
                          "then restore it.")
    return BackupInfo(
        path=path, app_version=version, created=created, has_sign_ins=SIGN_INS in names,
        templates=sum(n.startswith("templates/") and n.endswith(".html") and n.count("/") == 1 for n in names),
        media=sum(n.startswith("assets/") for n in names), unpacked_bytes=sum(i.file_size for i in infos), files=names)


# ----- restoring --------------------------------------------------------------------------


def uses_online_database() -> bool:
    from .database_manager import database_manager

    return database_manager.get_config().database_type != "sql"


def restore_waiting() -> bool:
    return (pending_dir() / "pending.json").is_file()


def cancel_restore() -> None:
    shutil.rmtree(pending_dir(), ignore_errors=True)


def stage_restore(path: Path, *, password: str = "", overwrite_online: bool = False, safety_folder: Optional[Path] = None,
                  progress: Optional[Progress] = None) -> Path:
    """Prepare a restore for the next launch. Returns the safety backup made first.

    With an online database, its data is only replaced when *overwrite_online* is true.
    """
    from .database_manager import switch_waiting

    progress = progress or (lambda _text: None)
    info = inspect(path)
    if switch_waiting():  # the restore would go into a database nobody backed up
        raise BackupError("You chose another database in Settings. Restart Mycelian first, then restore the backup.")
    if password and not info.has_sign_ins:
        password = ""
    pending = pending_dir()
    if shutil.disk_usage(_data()).free < info.unpacked_bytes * 2 + 200 * 1024 * 1024:
        raise BackupError("There isn't enough free disk space to restore this backup.")
    sign_ins: Dict[str, str] = {}
    if password:
        with zipfile.ZipFile(path) as zf:
            sign_ins = _unpack_sign_ins(zf.read(SIGN_INS), password)
    elif (old := _old_sign_ins(info.path.name)).is_dir():
        sign_ins = {name: (old / name).read_text(encoding="utf-8") for name in (KEY_FILE, CREDENTIALS_FILE) if (old / name).is_file()}
    if uses_online_database() and not overwrite_online:
        sign_ins = {}  # the sign-ins in the online database only open with the key that is here now
    progress("Backing up what you have now")
    safety = create(safety_folder or default_folder(), prefix=SAFETY_PREFIX)
    if not _busy.acquire(blocking=False):
        raise BackupError("Another backup or restore is still running.")
    try:
        progress("Unpacking the backup")
        cancel_restore()
        online = uses_online_database()
        skipped = [name for name in info.files if not _fits_here(name)]
        skip = set(skipped) | ({MAIN_DB} if online and not overwrite_online else set())
        with zipfile.ZipFile(path) as zf:
            for name in info.files:
                if name in ("manifest.json", SIGN_INS) or name in skip:
                    continue
                dest = pending / "new" / name
                dest.parent.mkdir(parents=True, exist_ok=True)
                with zf.open(name) as src, open(dest, "wb") as out:  # a wrong checksum raises here
                    shutil.copyfileobj(src, out, 1024 * 1024)
                if name.startswith("db/"):
                    with closing(sqlite3.connect(str(dest))) as conn:
                        _check_sqlite(conn, name)
        for name, text in sign_ins.items():
            dest = pending / "sign-ins" / name
            dest.parent.mkdir(parents=True, exist_ok=True)
            _write_private(dest, text)
        plan = {"app_version": info.app_version, "same_version": _version_key(info.app_version) == _version_key(_app_version()),
                "backup": Path(path).name, "safety": str(safety), "attempts": 0, "skipped": skipped}
        # Last: without this file nothing is applied.
        _write_json(pending / "pending.json", plan)
    except BaseException as exc:
        cancel_restore()
        if isinstance(exc, (OSError, zipfile.BadZipFile, sqlite3.Error, EOFError)):
            raise BackupError(f"The backup couldn't be unpacked: {exc}") from exc
        raise
    finally:
        _busy.release()
    return safety


def _write_private(path: Path, text: str) -> None:
    """Only this user may read it."""
    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as out:
        out.write(text)


def _write_json(path: Path, data: Any) -> None:
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)


def _put(source: Path, dest: Path, before_swap: Callable[[], None] = lambda: None) -> None:
    """Move *source* over *dest*. The old file stays whole until the new one is complete."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(dest.name + ".restoring")
    shutil.copyfile(source, tmp)
    if dest.name in (KEY_FILE, CREDENTIALS_FILE):
        os.chmod(tmp, 0o600)
    before_swap()
    for attempt in range(5):  # an antivirus or indexer can hold a file for a moment
        try:
            os.replace(tmp, dest)
            break
        except PermissionError:
            if attempt == 4:
                tmp.unlink(missing_ok=True)
                raise
            time.sleep(0.3)
    source.unlink()


def _shipped_files() -> Set[str]:
    """Files that came with this release, relative to the data folder. Only the in-app updater writes a list;
    an install that never updated itself uses the built-in one."""
    from .shipped_files import shipped_files
    from .update_sync import load_local_manifest, local_manifest_path

    files = load_local_manifest(local_manifest_path())["files"]
    return {str(name).replace("\\", "/") for name in files} or shipped_files()


def _put_file(name: str, source: Path, dest: Path, same_version: bool, shipped: Set[str]) -> None:
    """Put one file back. One that comes with the app keeps this version's file, with the user's values."""
    if name.startswith("assets/default_assets/") and name in shipped and dest.is_file():
        source.unlink()
        return
    if not same_version and dest.is_file():
        relative = name[len("files/"):] if name.startswith("files/") else name
        ours = relative in shipped
        if ours and name.startswith("templates/template_configs/"):
            from merge_template_configs import merge_config

            merged = merge_config(json.loads(dest.read_text(encoding="utf-8-sig")),
                                  json.loads(source.read_text(encoding="utf-8-sig")))
            _write_json(source, merged)
        elif ours and name != "templates/.forced_settings_applied.json":
            source.unlink()
            return
    _put(source, dest)


def _put_database(source: Path, dest: Path) -> None:
    def drop_old_parts() -> None:  # they belong to the old file, and may hold its newest changes until then
        for suffix in ("-wal", "-shm"):
            Path(str(dest) + suffix).unlink(missing_ok=True)

    _put(source, dest, before_swap=drop_old_parts)


def _put_main_db(source: Path) -> None:
    from .config_manager import config_manager
    from .database_manager import DatabaseConfig, database_manager

    known = DatabaseConfig.__dataclass_fields__
    config = DatabaseConfig(**{k: v for k, v in (config_manager.get_database_config() or {}).items() if k in known})
    if config.database_type == "sql":
        path = Path(config.sql_database_path or "mycelian.db")
        _put_database(source, path if path.is_absolute() else _data(str(path)))
        return
    if not database_manager._migrate_data(DatabaseConfig(database_type="sql", sql_database_path=str(source)), config):
        why = database_manager.last_migration_result
        raise BackupError(why.get("error") or f"{why.get('failed', 'Some')} items couldn't be written to the online database")
    source.unlink()


def apply_pending() -> bool:
    """Finish a staged restore. Runs at launch before any database is open; never raises."""
    pending = pending_dir()
    marker = pending / "pending.json"
    if not marker.is_file():
        return False
    problems: List[str] = []
    plan: Dict[str, Any] = {}
    try:
        plan = json.loads(marker.read_text(encoding="utf-8"))
        plan["attempts"] = int(plan.get("attempts") or 0) + 1
        _write_json(marker, plan)
        problems = _apply(pending, bool(plan.get("same_version")), str(plan.get("safety") or ""))
    except Exception as exc:
        logger.exception("Restore: could not be applied")
        problems = [str(exc) or type(exc).__name__]
    if problems and int(plan.get("attempts") or MAX_ATTEMPTS) < MAX_ATTEMPTS:
        logger.warning("Restore: %d problems; trying again at the next launch: %s", len(problems), problems[:5])
    else:
        cancel_restore()
    problems += [f"{name}: Windows can't use this file name" for name in plan.get("skipped") or []]
    try:
        _write_json(_result_file(), {"problems": problems[:20], "backup": plan.get("backup", ""),
                                     "safety": plan.get("safety", ""), "again": restore_waiting()})
    except OSError:
        logger.warning("Restore: the result could not be saved", exc_info=True)
    logger.info("Restore from %s finished with %d problems", plan.get("backup"), len(problems))
    return not problems


def _apply(pending: Path, same_version: bool, safety: str = "") -> List[str]:
    problems: List[str] = []
    roots, shipped = _roots(), _shipped_files()
    new = pending / "new"
    files = sorted(p for p in new.rglob("*") if p.is_file() and not p.name.endswith(".tmp")) if new.is_dir() else []
    for source in files:
        name = source.relative_to(new).as_posix()
        if not allowed(name):
            continue
        try:
            if name == MAIN_DB:
                _put_main_db(source)
            elif name.startswith("db/"):
                _put_database(source, _data(os.path.join("data", source.name)))
            else:
                group, _, rest = name.partition("/")
                _put_file(name, source, roots[group] / rest, same_version, shipped)
        except Exception as exc:
            logger.warning("Restore: %s was not restored", name, exc_info=True)
            problems.append(f"{name}: {exc}")
    # The restored database is only readable with its own key, and the one that is here now only with this one.
    if not (new / MAIN_DB).is_file():
        try:
            _put_sign_ins(pending / "sign-ins", safety)
        except OSError as exc:
            logger.warning("Restore: the sign-ins were not restored", exc_info=True)
            problems.append(f"Sign-ins: {exc}")
    return problems


def _put_sign_ins(folder: Path, safety: str) -> None:
    sources = [folder / name for name in (CREDENTIALS_FILE, KEY_FILE) if (folder / name).is_file()]
    if not sources:
        return
    if safety:
        kept = _old_sign_ins(safety)
        kept.mkdir(parents=True, exist_ok=True)
        for name in (CREDENTIALS_FILE, KEY_FILE):
            if _data(name).is_file() and not (kept / name).exists():  # a second attempt must not keep the new one
                _write_private(kept / name, _data(name).read_text(encoding="utf-8"))
    for source in sources:
        _put(source, _data(source.name))


def take_result() -> Optional[Dict[str, Any]]:
    """What the last restore did, once."""
    path = _result_file()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        path.unlink()
        return data if isinstance(data, dict) else None
    except (OSError, ValueError):
        return None


# ----- settings and the weekly backup -----------------------------------------------------


def _read_settings() -> Tuple[Any, bool]:
    try:
        from . import database_manager

        return database_manager.get_data_checked(SETTINGS_PATH)
    except Exception:
        logger.debug("Backup settings could not be read", exc_info=True)
        return None, False


def load_settings() -> Dict[str, Any]:
    return _clean_settings(_read_settings()[0])


def _clean_settings(data: Any) -> Dict[str, Any]:
    data = data if isinstance(data, dict) else {}
    try:
        last = float(data.get("last_auto") or 0)
    except (TypeError, ValueError):
        last = 0.0
    return {"auto": data.get("auto") is True, "folder": str(data.get("folder") or default_folder()),
            "media": data.get("media") is not False, "last_auto": last}


def save_settings(**changes: Any) -> bool:
    from . import database_manager

    data, ok = _read_settings()
    if not ok:
        return False  # saving now would put the defaults over everything else
    try:
        return bool(database_manager.set_data(SETTINGS_PATH, {**_clean_settings(data), **changes}))
    except Exception:
        logger.warning("Backup settings could not be saved", exc_info=True)
        return False


def _streaming() -> bool:
    try:
        from .obs_service import obs_service

        return bool(obs_service.get_connector_snapshot().get("stream_output_active"))
    except Exception:
        return False


def run_auto_if_due(now: Optional[float] = None) -> Optional[Path]:
    """Make the weekly backup when it is due, and keep the newest :data:`AUTO_KEEP`. Not while streaming."""
    now = time.time() if now is None else now
    settings = load_settings()
    # A clock that was set back must not stop backups for good.
    if not settings["auto"] or 0 <= now - settings["last_auto"] < AUTO_EVERY_S or _streaming():
        return None
    folder = Path(settings["folder"])
    made = create(folder, include_media=settings["media"], prefix=AUTO_PREFIX)
    save_settings(last_auto=now)
    pattern = re.compile(re.escape(AUTO_PREFIX) + r"\d{4}-\d\d-\d\d-\d{6}(-\d+)?\.zip")
    old = sorted((p for p in folder.iterdir() if pattern.fullmatch(p.name)), key=lambda p: p.name, reverse=True)
    for path in old[AUTO_KEEP:]:
        try:
            path.unlink()
        except OSError:
            logger.warning("Old backup %s could not be deleted", path, exc_info=True)
    return made


def _report_restore() -> None:
    from .notification_engine import notify

    result = take_result()
    if result is None:
        return
    safety = f"Your data from before is in {result.get('safety')}."
    if not result.get("problems"):
        notify(safety, type="success", source="app", title="Backup restored")
        return
    notify("Mycelian tries the rest again at the next start." if result.get("again") else safety, type="error", source="app",
           title="Some of the backup wasn't restored", details="\n".join(map(str, result["problems"])))


_stop = threading.Event()


def _loop(first_wait: float = 300.0, every: float = 3600.0) -> None:
    wait, reported = first_wait, False
    while not _stop.wait(wait):
        wait = every
        try:
            run_auto_if_due()
            reported = False
        except Exception as exc:
            logger.warning("The weekly backup failed", exc_info=True)
            if not reported:  # once per outage, not every hour
                from .notification_engine import notify

                notify(str(exc), type="warning", source="app", title="The weekly backup failed",
                       hint="Check the backup folder in Settings → Database.")
                reported = True


def start_backup_service() -> None:
    _report_restore()
    _stop.clear()
    threading.Thread(target=_loop, name="WeeklyBackup", daemon=True).start()


def stop_backup_service() -> None:
    _stop.set()
