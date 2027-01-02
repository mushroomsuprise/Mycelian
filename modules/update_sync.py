#!/usr/bin/env python3
"""
MIT License

Copyright (c) 2024-2026 Mycelian

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
"""

import asyncio
import hashlib
import json
import logging
import lzma
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any, Callable, Dict, List, Optional
from urllib.parse import quote

import aiohttp

logger = logging.getLogger(__name__)

MANIFEST_REPO_PATH = "packaged/manifest.json"
LOCAL_MANIFEST_RELATIVE = os.path.join("data", "update_manifest.json")
UPDATE_RESULT_RELATIVE = os.path.join("data", "update_result.txt")
TEMPLATE_BACKUPS_RELATIVE = os.path.join("data", "update_backups")
TEMPLATE_BACKUPS_KEPT = 5
_ACTIONS = frozenset({"replace", "merge", "if-missing", "symlink"})
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
_CREATE_NEW_PROCESS_GROUP = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x00000200)
_DETACHED_PROCESS = getattr(subprocess, "DETACHED_PROCESS", 0x00000008)
_CREATE_BREAKAWAY_FROM_JOB = getattr(subprocess, "CREATE_BREAKAWAY_FROM_JOB", 0x01000000)
_CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)


class UpdateSyncError(Exception):
    """A release could not be staged. The running app is left in place."""


class MissingReleaseFile(UpdateSyncError):
    """The release manifest names a path GitHub does not have."""


class UpdateCancelled(UpdateSyncError):
    """The user cancelled before any installed file was changed."""


def can_apply_updates() -> bool:
    """File sync is for a frozen install. A source checkout is never modified."""
    return bool(getattr(sys, "frozen", False))


def current_platform() -> str:
    if sys.platform == "win32":
        return "windows"
    if sys.platform == "darwin":
        return "macos"
    return "linux"


def install_layout() -> tuple[Path, Optional[Path]]:
    """Return ``(data_root, bundle_root)``.

    Shared files land in ``data_root`` (the folder that contains the
    executable, or ``Contents/MacOS`` inside a macOS bundle). ``bundle_root``
    is the ``.app`` directory on macOS and ``None`` everywhere else.
    """
    exe = Path(sys.executable).resolve()
    if sys.platform == "darwin":
        bundle = next((parent for parent in exe.parents if parent.suffix == ".app"), None)
        if bundle is None:
            raise UpdateSyncError("Could not find the Mycelian.app bundle.")
        return bundle / "Contents" / "MacOS", bundle
    return exe.parent, None


def local_manifest_path() -> Path:
    from .path_utils import get_data_path

    return Path(get_data_path(LOCAL_MANIFEST_RELATIVE))


def update_result_path() -> Path:
    """Where the apply helper records whether the last update went in."""
    from .path_utils import get_data_path

    return Path(get_data_path(UPDATE_RESULT_RELATIVE))


def take_update_result() -> Optional[tuple[bool, str]]:
    """``(applied, message)`` from the last apply helper run, then forget it."""
    path = update_result_path()
    try:
        text = path.read_text(encoding="utf-8-sig").strip()
    except OSError:
        return None
    try:
        path.unlink()
    except OSError:
        pass
    status, _, message = text.partition("\t")
    return status.strip() == "ok", message.strip()


def safe_relative(value: str) -> Path:
    """Reject absolute paths and any ``..`` segment."""
    if not isinstance(value, str) or not value.strip():
        raise UpdateSyncError("Update manifest path is empty.")
    text = value.replace("\\", "/")
    if text.startswith("/") or re.match(r"^[A-Za-z]:", text):
        raise UpdateSyncError(f"Refusing absolute update path: {value}")
    pure = PurePosixPath(text)
    if pure.is_absolute() or any(part in ("", ".", "..") for part in pure.parts):
        raise UpdateSyncError(f"Refusing unsafe update path: {value}")
    return Path(*pure.parts)


def _is_within(path: Path, root: Path) -> bool:
    try:
        path.resolve().relative_to(root.resolve())
    except ValueError:
        return False
    return True


def destination_for(
    entry: Dict[str, Any],
    data_root: Path,
    bundle_root: Optional[Path],
) -> Path:
    relative = safe_relative(str(entry.get("install", "")))
    if entry.get("bundle"):
        if bundle_root is None:
            raise UpdateSyncError(
                "The manifest contains a macOS bundle file, but this install is not an app bundle."
            )
        root = bundle_root
    else:
        root = data_root
    # Resolve the folder only. The last part may itself be a link the update
    # replaces, and following it would aim the write at the link's target.
    dest = (root / relative.parent).resolve() / relative.name
    if not _is_within(dest.parent, root):
        raise UpdateSyncError(
            f"Refusing to write outside the install folder: {entry.get('install')}"
        )
    return dest


def _validate_entry(entry: Dict[str, Any]) -> None:
    if not isinstance(entry, dict):
        raise UpdateSyncError("Update manifest contains an entry that is not an object.")
    action = entry.get("action")
    if action not in _ACTIONS:
        raise UpdateSyncError(f"Update manifest has an unknown action: {action!r}")
    safe_relative(str(entry.get("path", "")))
    safe_relative(str(entry.get("install", "")))
    sha = entry.get("sha256")
    if not isinstance(sha, str) or _SHA256_RE.fullmatch(sha) is None:
        raise UpdateSyncError(
            f"Update manifest hash is invalid for {entry.get('path')!r}."
        )
    size = entry.get("size")
    if type(size) is not int or size < 0:
        raise UpdateSyncError(
            f"Update manifest size is invalid for {entry.get('path')!r}."
        )
    packed = entry.get("packed")
    if packed is not None and (
        not isinstance(packed, dict)
        or not isinstance(packed.get("sha256"), str)
        or _SHA256_RE.fullmatch(packed["sha256"]) is None
        or type(packed.get("size")) is not int
        or packed["size"] < 0
    ):
        raise UpdateSyncError(f"Update manifest download is invalid for {entry.get('path')!r}.")
    if action == "symlink":
        target = entry.get("target")
        if not isinstance(target, str) or not target.strip():
            raise UpdateSyncError(f"Update manifest link has no target: {entry.get('path')!r}.")
        if target.startswith("/") or "\\" in target or re.match(r"^[A-Za-z]:", target):
            raise UpdateSyncError(f"Refusing an absolute link target: {target!r}")
        if _sha256_bytes(target.encode("utf-8")) != sha:
            raise UpdateSyncError(f"Update manifest link hash is invalid for {entry.get('path')!r}.")


def symlink_target_within(entry: Dict[str, Any], dest: Path, root: Path) -> bool:
    """True when a manifest link resolves inside ``root`` (checked before the link exists)."""
    joined = os.path.normpath(os.path.join(str(dest.parent), str(entry.get("target") or "")))
    root_text = os.path.normpath(str(root.resolve()))
    return joined == root_text or joined.startswith(root_text + os.sep)


def symlink_matches(path: Path, target: str) -> bool:
    try:
        return path.is_symlink() and os.readlink(path) == target
    except OSError:
        return False


def entries_for_platform(manifest: Dict[str, Any], platform: str) -> List[Dict[str, Any]]:
    files = manifest.get("files") if isinstance(manifest, dict) else None
    if not isinstance(files, list):
        raise UpdateSyncError("Update manifest is missing a file list.")
    selected: List[Dict[str, Any]] = []
    for entry in files:
        _validate_entry(entry)
        entry_os = entry.get("os")
        if entry_os and entry_os != platform:
            continue
        selected.append(entry)
    if not any(entry.get("os") == platform for entry in selected):
        raise UpdateSyncError(
            f"This release has no packaged {platform} build yet."
        )
    return selected


def load_local_manifest(path: Path) -> Dict[str, Any]:
    if not path.is_file():
        return {"version": "", "files": {}}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        logger.warning("Ignoring unreadable update manifest %s: %s", path, exc)
        return {"version": "", "files": {}}
    files = data.get("files") if isinstance(data, dict) else None
    if not isinstance(files, dict):
        return {"version": "", "files": {}}
    return {"version": str(data.get("version") or ""), "files": files}


def plan_changes(
    entries: List[Dict[str, Any]],
    local_manifest: Dict[str, Any],
    dest_exists: Callable[[Dict[str, Any]], bool],
    installed_unchanged: Optional[Callable[[Dict[str, Any]], bool]] = None,
) -> Dict[str, Any]:
    """Decide downloads, links and deletions from manifest hashes.

    ``if-missing`` files are downloaded only when the destination is absent.
    ``replace`` files and ``symlink`` entries are checked against what is
    installed, so a file that is missing or was changed on disk is repaired
    even when the last applied release had the same hash. Without
    ``installed_unchanged`` they fall back to the last applied release hash.
    ``merge`` files are compared by the last applied release hash, because the
    installed JSON contains user values, and are merged again if the file is gone.
    Only ``replace`` and ``symlink`` paths that disappeared from the release are
    deleted, so a user's files are never removed.
    """
    local_files = local_manifest.get("files") if isinstance(local_manifest, dict) else None
    if not isinstance(local_files, dict):
        local_files = {}

    downloads: List[Dict[str, Any]] = []
    links: List[Dict[str, Any]] = []
    for entry in entries:
        action = entry["action"]
        if action == "if-missing":
            if not dest_exists(entry):
                downloads.append(entry)
            continue
        previous = local_files.get(entry["install"])
        previous_sha = previous.get("sha256") if isinstance(previous, dict) else None
        if action in ("replace", "symlink") and installed_unchanged is not None:
            if installed_unchanged(entry):
                continue
        elif previous_sha == entry["sha256"] and (action != "merge" or dest_exists(entry)):
            continue
        (links if action == "symlink" else downloads).append(entry)

    remote_installs = {entry["install"] for entry in entries}
    deletes: List[Dict[str, Any]] = []
    for install, meta in local_files.items():
        if not isinstance(meta, dict) or meta.get("action") not in ("replace", "symlink"):
            continue
        if install in remote_installs:
            continue
        deletes.append({"install": install, "bundle": bool(meta.get("bundle"))})

    record = {
        entry["install"]: {
            "sha256": entry["sha256"],
            "action": entry["action"],
            "bundle": bool(entry.get("bundle")),
        }
        for entry in entries
    }
    return {"downloads": downloads, "links": links, "deletes": deletes, "files": record}


def _plan_with_parallel_checks(
    entries: List[Dict[str, Any]],
    local_manifest: Dict[str, Any],
    dest_exists: Callable[[Dict[str, Any]], bool],
    installed_unchanged: Callable[[Dict[str, Any]], bool],
) -> Dict[str, Any]:
    """``plan_changes`` with the installed files read and hashed several at a time."""
    checked = [entry for entry in entries if entry["action"] in ("replace", "symlink")]
    with ThreadPoolExecutor(max_workers=8, thread_name_prefix="update-check") as pool:
        same = dict(zip(map(id, checked), pool.map(installed_unchanged, checked)))
    return plan_changes(entries, local_manifest, dest_exists, lambda entry: same[id(entry)])


_COMMIT_SHA_RE = re.compile(r"^[0-9a-f]{40}$")


def normalize_commit_sha(value: Any) -> Optional[str]:
    """Return a full commit SHA, or None when ``value`` is not one.

    Branch names such as ``main`` are rejected. Release downloads must use the
    commit the published tag points at, not a branch that keeps moving.
    """
    if not isinstance(value, str):
        return None
    sha = value.strip().lower()
    if _COMMIT_SHA_RE.fullmatch(sha) is None:
        return None
    return sha


def release_file_url(owner: str, repo: str, commit_sha: str, path: str) -> str:
    """Raw URL for one file at a release commit. Refuses branch names and tags."""
    sha = normalize_commit_sha(commit_sha)
    if sha is None:
        raise UpdateSyncError("The release commit is not a commit SHA.")
    safe_path = quote(path.replace("\\", "/"), safe="/")
    return f"https://raw.githubusercontent.com/{owner}/{repo}/{sha}/{safe_path}"


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def content_matches(data: bytes, expected: str) -> bool:
    """True when ``data`` is the release file, ignoring CR/LF differences in text.

    The manifest hash may be the Windows working copy while GitHub serves the
    LF blob stored in git. Both describe the same text file.
    """
    if _sha256_bytes(data) == expected:
        return True
    if b"\0" in data:
        return False
    normalized = data.replace(b"\r\n", b"\n").replace(b"\r", b"\n")
    if _sha256_bytes(normalized) == expected:
        return True
    return _sha256_bytes(normalized.replace(b"\n", b"\r\n")) == expected


def file_matches(path: Path, expected: str, expected_size: Optional[int] = None) -> bool:
    """True when an installed file already has the release contents."""
    try:
        if not path.is_file():
            return False
        size = path.stat().st_size
        # Keep newline folding off large binaries. Text payload files are small.
        if size > 8 * 1024 * 1024:
            if expected_size is not None and size != expected_size:
                return False
            return _sha256_file(path) == expected
        return content_matches(path.read_bytes(), expected)
    except OSError:
        return False


def can_install_on_close() -> bool:
    """False when installing would need a permission prompt, which can't appear while closing."""
    try:
        data_root, bundle_root = install_layout()
    except UpdateSyncError:
        return False
    return can_apply_updates() and all(
        _directory_writable(root) for root in (data_root, bundle_root) if root is not None
    )


def _directory_writable(path: Path) -> bool:
    if not path.is_dir():
        return False
    probe = path / f".mycelian_write_test_{os.getpid()}"
    try:
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
        return True
    except OSError:
        try:
            if probe.exists():
                probe.unlink()
        except OSError:
            pass
        return False


# (phase, step title, share of the total progress bar)
UPDATE_STEPS = (
    ("listing", "Reading the release", 0.03),
    ("comparing", "Checking installed files", 0.07),
    ("downloading", "Downloading changed files", 0.78),
    ("merging", "Merging your settings", 0.06),
    ("restarting", "Installing", 0.06),
)
# Seconds the steps after the download usually take, for the ETA while downloading.
_POST_DOWNLOAD_SECONDS = 3.0


def _report(state: Dict[str, Any], phase: str, fraction: float, speed: float, label: str) -> None:
    """Publish progress for the update window.

    ``progress`` is the current step's fraction. ``total_progress`` weights it by
    ``UPDATE_STEPS``. ``speed_bps`` is only non-zero while downloading. The
    download step reads ``bytes_done``/``bytes_total`` from ``state`` for its ETA.
    """
    fraction = max(0.0, min(1.0, float(fraction)))
    phases = [step[0] for step in UPDATE_STEPS]
    if phase in phases:
        index = phases.index(phase)
        total = sum(step[2] for step in UPDATE_STEPS[:index]) + UPDATE_STEPS[index][2] * fraction
    else:  # "current": nothing left to do
        index = len(UPDATE_STEPS) - 1
        total = 1.0
    speed = float(speed or 0.0) if phase == "downloading" else 0.0

    now = time.monotonic()
    started = state.setdefault("started_at", now)
    eta: Optional[float] = None
    if total >= 1.0:
        eta = 0.0
    elif phase == "downloading" and speed > 0:
        remaining = max(0, int(state.get("bytes_total") or 0) - int(state.get("bytes_done") or 0))
        eta = remaining / speed + _POST_DOWNLOAD_SECONDS
    elif total >= 0.02 and now > started:
        eta = (now - started) * (1.0 - total) / total

    state["phase"] = phase
    state["progress"] = fraction
    state["speed_bps"] = speed
    state["label"] = label
    state["step_index"] = index + 1
    state["step_count"] = len(UPDATE_STEPS)
    state["step_title"] = UPDATE_STEPS[index][1]
    state["total_progress"] = min(1.0, total)
    state["eta_seconds"] = eta


def _cancelled(cancel_event: Optional[threading.Event]) -> bool:
    return cancel_event is not None and cancel_event.is_set()


def merge_staged_templates(
    staging: Path,
    downloads: List[Dict[str, Any]],
    data_root: Path,
    bundle_root: Optional[Path],
    progress: Optional[Callable[[int, int, str], None]] = None,
) -> None:
    """Fold existing user values into staged template JSON before it is installed.

    ``progress(done, total, name)`` is called before each template is merged.
    """
    from merge_template_configs import merge_config

    merges = [entry for entry in downloads if entry.get("action") == "merge"]
    for index, entry in enumerate(merges):
        if progress is not None:
            progress(index, len(merges), Path(str(entry["install"])).name)
        staged = _staged_file(staging, entry)
        if not staged.is_file():
            raise UpdateSyncError(f"Staged template is missing: {entry.get('path')}")
        dest = destination_for(entry, data_root, bundle_root)
        if not dest.is_file():
            continue
        try:
            new_obj = json.loads(staged.read_text(encoding="utf-8"))
            old_obj = json.loads(dest.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise UpdateSyncError(
                f"Could not read template config {dest.name}: {exc}"
            ) from exc
        merged = merge_config(new_obj, old_obj)
        staged.write_text(
            json.dumps(merged, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
            newline="\n",
        )


def backup_template_configs(
    downloads: List[Dict[str, Any]],
    data_root: Path,
    bundle_root: Optional[Path],
    from_version: str,
) -> Optional[Path]:
    """Copy the user's template JSON aside before a merge rewrites it.

    A downgrade drops settings the older release does not know about, so the
    copy is the only place those values survive. The newest few are kept.
    """
    from .path_utils import get_data_path

    sources = []
    for entry in downloads:
        if entry.get("action") != "merge":
            continue
        dest = destination_for(entry, data_root, bundle_root)
        if dest.is_file():
            sources.append((dest, safe_relative(str(entry["install"]))))
    if not sources:
        return None
    root = Path(get_data_path(TEMPLATE_BACKUPS_RELATIVE))
    label = re.sub(r"[^0-9A-Za-z.]+", "_", from_version or "unknown")
    target = root / f"{time.strftime('%Y%m%d-%H%M%S')}_v{label}"
    for src, relative in sources:
        dest = target / relative
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dest)
    try:
        backups = sorted((p for p in root.iterdir() if p.is_dir()), key=lambda p: p.name)
        for old in backups[:-TEMPLATE_BACKUPS_KEPT]:
            shutil.rmtree(old, ignore_errors=True)
    except OSError as exc:
        logger.debug("Could not prune template backups: %s", exc)
    logger.info("Backed up %d template config(s) to %s", len(sources), target)
    return target


@dataclass
class StagedUpdate:
    """A downloaded release waiting to be installed."""

    staging: Path
    version: str
    from_version: str
    fetched: List[Dict[str, Any]]
    links: List[tuple[str, Path]]
    deletes: List[Dict[str, Any]]
    files: Dict[str, Any]
    data_root: Path
    bundle_root: Optional[Path]
    elevate: bool

    def destination(self, item: Dict[str, Any]) -> Path:
        return destination_for(item, self.data_root, self.bundle_root)

    @property
    def live(self) -> bool:
        """True when it can be installed while Mycelian runs, without a restart."""
        return (
            not self.elevate
            and not self.links
            and all(is_live_path(item) for item in (*self.fetched, *self.deletes))
        )

    def discard(self) -> None:
        shutil.rmtree(self.staging, ignore_errors=True)


def _is_application_binary(entry: Dict[str, Any]) -> bool:
    install = str(entry.get("install") or "").replace("\\", "/")
    if entry.get("bundle"):
        return install == "Contents/MacOS/Mycelian"
    return install in {"Mycelian.exe", "Mycelian"}


def _staged_file(staging: Path, entry: Dict[str, Any]) -> Path:
    kind = "bundle" if entry.get("bundle") else "files"
    dest = staging / kind / safe_relative(str(entry["install"]))
    if not _is_within(dest, staging):
        raise UpdateSyncError(f"Refusing to stage outside the download folder: {entry['install']}")
    return dest


def _download_size(entry: Dict[str, Any]) -> int:
    """Bytes to fetch: a file too big for GitHub is stored packed (Qt's web engine on Linux)."""
    return int((entry.get("packed") or entry)["size"])


def _unpack(packed: Path, dest: Path, expected_sha: str, size: int) -> None:
    """Unpack a downloaded .xz file to ``dest`` and check it against the release."""
    partial = dest.with_name(dest.name + ".partial")
    digest = hashlib.sha256()
    written = 0
    try:
        with lzma.open(packed, "rb") as source, open(partial, "wb") as out:
            while chunk := source.read(1024 * 1024):
                written += len(chunk)
                if written > size:
                    break
                digest.update(chunk)
                out.write(chunk)
        if written != size or digest.hexdigest() != expected_sha:
            raise UpdateSyncError(f"Unpacked {dest.name} did not match the release manifest.")
        partial.replace(dest)
    except (lzma.LZMAError, EOFError) as exc:
        raise UpdateSyncError(f"Could not unpack {dest.name}: {exc}") from exc
    finally:
        partial.unlink(missing_ok=True)
        packed.unlink(missing_ok=True)


# Requests at once. Most files are a few KB, so waiting for answers is the slow part.
DOWNLOAD_CONCURRENCY = 16
# Files this big are fetched in parts at the same time (one connection is often throttled).
LARGE_FILE_BYTES = 6 * 1024 * 1024
LARGE_FILE_PART_BYTES = 3 * 1024 * 1024
DOWNLOAD_ATTEMPTS = 4
_RETRY_DELAYS = (0.5, 2.0, 5.0)
_RETRY_AFTER_MAX = 30.0
_RETRY_STATUSES = frozenset({408, 429, 500, 502, 503, 504})


class _RetryableDownload(UpdateSyncError):
    """A failure that often goes away: a busy server or a damaged transfer."""

    def __init__(self, message: str, retry_after: float = 0.0):
        super().__init__(message)
        self.retry_after = retry_after


def _status_error(status: int, message: str, headers: Any = None) -> UpdateSyncError:
    if status not in _RETRY_STATUSES:
        return UpdateSyncError(message)
    try:
        wait = float((headers or {}).get("Retry-After") or 0)
    except (TypeError, ValueError):
        wait = 0.0
    return _RetryableDownload(message, max(0.0, min(wait, _RETRY_AFTER_MAX)))


async def _with_retries(
    attempt: Callable[[], Any], what: str, cancel_event: Optional[threading.Event]
) -> Any:
    """Await ``attempt()`` again after a dropped connection or a busy server."""
    for number in range(DOWNLOAD_ATTEMPTS):
        try:
            return await attempt()
        except (aiohttp.ClientError, asyncio.TimeoutError, _RetryableDownload) as exc:
            if number + 1 >= DOWNLOAD_ATTEMPTS:
                if isinstance(exc, UpdateSyncError):
                    raise
                raise UpdateSyncError(
                    f"The connection to GitHub was lost while downloading {what} "
                    f"({type(exc).__name__})."
                ) from exc
            delay = max(_RETRY_DELAYS[number], getattr(exc, "retry_after", 0.0))
            logger.info("Retrying %s in %.1fs: %s: %s", what, delay, type(exc).__name__, exc)
        deadline = time.monotonic() + delay
        while (left := deadline - time.monotonic()) > 0:
            if _cancelled(cancel_event):
                raise UpdateCancelled("Update cancelled.")
            await asyncio.sleep(min(0.25, left))


async def _download_file(
    session: aiohttp.ClientSession,
    url: str,
    dest: Path,
    expected_sha: str,
    progress: Callable[[int], None],
    cancel_event: Optional[threading.Event],
) -> None:
    """Download one file, trying again after a dropped connection or a busy server."""

    async def attempt() -> None:
        received = 0

        def count(nbytes: int) -> None:
            nonlocal received
            received += nbytes
            progress(nbytes)

        try:
            await _download_once(session, url, dest, expected_sha, count, cancel_event)
        except BaseException:
            if received:
                progress(-received)
            raise

    await _with_retries(attempt, dest.name, cancel_event)


async def _download_large_file(
    session: aiohttp.ClientSession,
    url: str,
    dest: Path,
    expected_sha: str,
    progress: Callable[[int], None],
    cancel_event: Optional[threading.Event],
    size: int,
    limit: asyncio.Semaphore,
) -> None:
    """Download one big file in parts at the same time.

    Falls back to a plain download when the server doesn't serve the exact parts.
    """
    dest.parent.mkdir(parents=True, exist_ok=True)
    partial = dest.with_name(dest.name + ".partial")
    received = 0
    with open(partial, "wb") as handle:
        handle.truncate(size)

    async def fetch_part(start: int) -> None:
        end = min(start + LARGE_FILE_PART_BYTES, size) - 1

        async def attempt() -> None:
            nonlocal received
            got = 0
            headers = {"Range": f"bytes={start}-{end}", "Accept-Encoding": "identity"}
            try:
                async with session.get(url, headers=headers) as response:
                    if response.status == 404:
                        raise MissingReleaseFile(dest.name)
                    if response.status in _RETRY_STATUSES:
                        raise _status_error(
                            response.status,
                            f"Download failed ({response.status}) for {dest.name}.",
                            response.headers,
                        )
                    expected_range = f"bytes {start}-{end}/{size}"
                    if response.status != 206 or response.headers.get("Content-Range") != expected_range:
                        raise _PartsNotServed(dest.name)
                    with open(partial, "r+b") as handle:
                        handle.seek(start)
                        async for chunk in response.content.iter_chunked(64 * 1024):
                            if _cancelled(cancel_event):
                                raise UpdateCancelled("Update cancelled.")
                            if got + len(chunk) > end - start + 1:
                                raise _PartsNotServed(dest.name)
                            handle.write(chunk)
                            got += len(chunk)
                            received += len(chunk)
                            progress(len(chunk))
                if got != end - start + 1:
                    raise _RetryableDownload(f"Download of {dest.name} was cut short.")
            except BaseException:
                received -= got
                if got:
                    progress(-got)
                raise

        async with limit:
            await _with_retries(attempt, dest.name, cancel_event)

    try:
        try:
            await _run_all_or_fail(
                [fetch_part(start) for start in range(0, size, LARGE_FILE_PART_BYTES)]
            )
            if await asyncio.to_thread(file_matches, partial, expected_sha):
                partial.replace(dest)
                return
            logger.warning("%s did not match after a download in parts", dest.name)
        except _PartsNotServed:
            logger.info("The server doesn't serve %s in parts", dest.name)
        if received:
            progress(-received)
        async with limit:
            await _download_file(session, url, dest, expected_sha, progress, cancel_event)
    finally:
        partial.unlink(missing_ok=True)


class _PartsNotServed(UpdateSyncError):
    """The server answered a range request with something else."""


async def _download_once(
    session: aiohttp.ClientSession,
    url: str,
    dest: Path,
    expected_sha: str,
    progress: Callable[[int], None],
    cancel_event: Optional[threading.Event],
) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    partial = dest.with_name(dest.name + ".partial")
    try:
        async with session.get(url) as response:
            if response.status == 404:
                raise MissingReleaseFile(dest.name)
            if response.status != 200:
                body = await response.text()
                detail = body.strip().splitlines()[0][:200] if body.strip() else ""
                raise _status_error(
                    response.status,
                    f"Download failed ({response.status}) for {dest.name}. {detail}".strip(),
                    getattr(response, "headers", None),
                )
            with open(partial, "wb") as handle:
                async for chunk in response.content.iter_chunked(64 * 1024):
                    if _cancelled(cancel_event):
                        raise UpdateCancelled("Update cancelled.")
                    handle.write(chunk)
                    progress(len(chunk))
        if not file_matches(partial, expected_sha):
            raise _RetryableDownload(
                f"Downloaded {dest.name} did not match the release manifest."
            )
        partial.replace(dest)
    finally:
        if partial.exists() and not dest.exists():
            try:
                partial.unlink()
            except OSError:
                pass


async def _run_all_or_fail(coros: List[Any]) -> None:
    """Run every coroutine; on the first error cancel the rest and raise that error.

    (``asyncio.TaskGroup`` would wrap it in an ExceptionGroup; callers catch
    UpdateCancelled / UpdateSyncError themselves.)
    """
    tasks = [asyncio.ensure_future(c) for c in coros]
    if not tasks:
        return
    try:
        done, pending = await asyncio.wait(tasks, return_when=asyncio.FIRST_EXCEPTION)
        # Read every error, or asyncio logs a traceback for each one that wasn't.
        failed = next(iter([t for t in tasks if t in done and t.exception()]), None)
        if failed is not None:
            for t in pending:
                t.cancel()
            await asyncio.gather(*pending, return_exceptions=True)
            raise failed.exception()
    except asyncio.CancelledError:
        for t in tasks:
            t.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        raise


async def _fetch_manifest(
    session: aiohttp.ClientSession,
    owner: str,
    repo: str,
    commit_sha: str,
) -> Dict[str, Any]:
    url = release_file_url(owner, repo, commit_sha, MANIFEST_REPO_PATH)

    async def attempt() -> Any:
        async with session.get(url) as response:
            if response.status != 200:
                raise _status_error(
                    response.status,
                    f"Could not read the release file list ({response.status}).",
                    getattr(response, "headers", None),
                )
            try:
                return await response.json(content_type=None)
            except (json.JSONDecodeError, aiohttp.ContentTypeError) as exc:
                raise UpdateSyncError("The release file list was not valid JSON.") from exc

    data = await _with_retries(attempt, "the release file list", None)
    if not isinstance(data, dict):
        raise UpdateSyncError("The release file list was not valid JSON.")
    return data


def _same_version(a: Any, b: Any) -> bool:
    from packaging.version import InvalidVersion, Version

    left, right = str(a or "").strip().lstrip("vV"), str(b or "").strip().lstrip("vV")
    try:
        return Version(left) == Version(right)
    except InvalidVersion:
        return left == right


def _plan_line(op: str, *args: str) -> str:
    for arg in args:
        if "\t" in arg or "\n" in arg or "\r" in arg:
            raise UpdateSyncError(f"Refusing an update path with unusual characters: {arg!r}")
    return "\t".join((op, *args))


def _relaunch_target(data_root: Path, bundle_root: Optional[Path]) -> tuple[str, Path]:
    if sys.platform == "win32":
        return "windows", data_root / "Mycelian.exe"
    if sys.platform == "darwin":
        if bundle_root is None:
            raise UpdateSyncError("Could not find the Mycelian.app bundle to restart.")
        return "macos", bundle_root
    return "linux", data_root / "Mycelian"


def _write_apply_plan(
    staging: Path,
    copies: List[tuple[Path, Path]],
    deletes: List[Path],
    chmod_paths: List[Path],
    launch_kind: str,
    launch_target: Path,
    links: Optional[List[tuple[str, Path]]] = None,
    result_path: Optional[Path] = None,
    relaunch: bool = True,
) -> None:
    """Write the plan the helper runs in file order.

    Deletes run first, so a directory link that is going away is gone before
    files are copied into a real directory at the same path.
    """
    lines = [
        _plan_line("PID", str(os.getpid())),
        _plan_line("STAGING", str(staging)),
        _plan_line("LAUNCH", launch_kind, str(launch_target)),
    ]
    if not relaunch:
        lines.append(_plan_line("NORELAUNCH"))
    if result_path is not None:
        lines.append(_plan_line("RESULT", str(result_path)))
    for path in deletes:
        lines.append(_plan_line("DELETE", str(path)))
    for src, dest in copies:
        lines.append(_plan_line("COPY", str(src), str(dest)))
    for target, dest in links or ():
        lines.append(_plan_line("LINK", target, str(dest)))
    for path in chmod_paths:
        lines.append(_plan_line("CHMOD", str(path)))
    text = "\n".join(lines) + "\n"
    plan_path = staging / "apply_plan.txt"
    if sys.platform == "win32":
        # PowerShell 5 reads UTF-8 reliably when the file has a BOM.
        plan_path.write_bytes(b"\xef\xbb\xbf" + text.encode("utf-8"))
    else:
        plan_path.write_text(text, encoding="utf-8", newline="\n")


def _windows_helper_script() -> str:
    return r"""$ErrorActionPreference = "Stop"
$planPath = Join-Path $PSScriptRoot "apply_plan.txt"
$log = Join-Path $env:TEMP "mycelian_update_apply.log"
function Write-Log([string]$Message) {
    Add-Content -LiteralPath $log -Value ("{0} {1}" -f (Get-Date -Format o), $Message)
}
Set-Content -LiteralPath (Join-Path $PSScriptRoot "helper.pid") -Value $PID -Encoding ascii
Write-Log "Helper started pid=$PID"

$ops = New-Object System.Collections.Generic.List[string]
Get-Content -LiteralPath $planPath -Encoding UTF8 | ForEach-Object { $ops.Add($_) }

$parent = 0
$staging = ""
$launchTarget = ""
$resultPath = ""
$relaunch = $true
foreach ($line in $ops) {
    if (-not $line) { continue }
    $parts = $line -split "`t", 3
    if ($parts[0] -eq "PID" -and $parts.Length -ge 2) { $parent = [int]$parts[1] }
    elseif ($parts[0] -eq "STAGING" -and $parts.Length -ge 2) { $staging = $parts[1] }
    elseif ($parts[0] -eq "LAUNCH" -and $parts.Length -ge 3) { $launchTarget = $parts[2] }
    elseif ($parts[0] -eq "RESULT" -and $parts.Length -ge 2) { $resultPath = $parts[1] }
    elseif ($parts[0] -eq "NORELAUNCH") { $relaunch = $false }
}

$moved = New-Object System.Collections.Generic.List[string]
$created = New-Object System.Collections.Generic.List[string]

function Invoke-WithRetry([scriptblock]$Action) {
    # Antivirus scanners and the exiting app can hold a file for a few seconds.
    for ($attempt = 1; ; $attempt++) {
        try { & $Action; return }
        catch {
            if ($attempt -ge 20) { throw }
            Start-Sleep -Milliseconds 500
        }
    }
}

function Wait-ForAppExit {
    if ($parent -gt 0) {
        while (Get-Process -Id $parent -ErrorAction SilentlyContinue) { Start-Sleep -Milliseconds 200 }
    }
    if ($launchTarget) {
        # A one-file build runs as two processes. The outer one keeps the exe open
        # while it cleans up, so wait for every process started from it.
        $deadline = (Get-Date).AddSeconds(60)
        while ((Get-Date) -lt $deadline) {
            $running = @(Get-Process -ErrorAction SilentlyContinue | Where-Object {
                try { $_.Path -and ($_.Path -ieq $launchTarget) } catch { $false }
            })
            if ($running.Count -eq 0) { break }
            Start-Sleep -Milliseconds 250
        }
    }
    # A file that is still held after this is retried by Invoke-WithRetry.
    Start-Sleep -Milliseconds 250
}

# .NET calls instead of Copy-Item / Move-Item: an update can be hundreds of small files,
# and each cmdlet call costs several milliseconds.
function Remove-Path([string]$Path) {
    if ([System.IO.File]::Exists($Path)) {
        [System.IO.File]::SetAttributes($Path, [System.IO.FileAttributes]::Normal)
        [System.IO.File]::Delete($Path)
    }
    elseif (Test-Path -LiteralPath $Path) { Remove-Item -LiteralPath $Path -Recurse -Force }
}

function Move-Path([string]$From, [string]$To) {
    if ([System.IO.File]::Exists($From)) { [System.IO.File]::Move($From, $To) }
    else { Move-Item -LiteralPath $From -Destination $To -Force }
}

function Set-Aside([string]$Path) {
    # Keep the installed copy so a failed update can put it back.
    $old = "$Path.mycelian-old"
    Invoke-WithRetry { Remove-Path $old }
    Invoke-WithRetry { Move-Path $Path $old }
    $moved.Add($Path)
}

function Invoke-Plan {
    foreach ($line in $ops) {
        if (-not $line) { continue }
        $parts = $line -split "`t", 3
        $op = $parts[0]
        if ($op -eq "DELETE" -and $parts.Length -ge 2) {
            if (Test-Path -LiteralPath $parts[1]) { Set-Aside $parts[1] }
        }
        elseif ($op -eq "COPY" -and $parts.Length -ge 3) {
            $src = $parts[1]
            $dest = $parts[2]
            $parentDir = Split-Path -Parent $dest
            if ($parentDir) { [void][System.IO.Directory]::CreateDirectory($parentDir) }
            $tmp = "$dest.mycelian-new"
            Invoke-WithRetry { [System.IO.File]::Copy($src, $tmp, $true) }
            if (Test-Path -LiteralPath $dest) { Set-Aside $dest } else { $created.Add($dest) }
            Invoke-WithRetry { Move-Path $tmp $dest }
        }
    }
}

function Undo-Plan {
    foreach ($path in $created) {
        Remove-Item -LiteralPath $path -Force -ErrorAction SilentlyContinue
    }
    for ($i = $moved.Count - 1; $i -ge 0; $i--) {
        $path = $moved[$i]
        try {
            Remove-Path $path
            Move-Path "$path.mycelian-old" $path
        }
        catch { Write-Log "Could not restore ${path}: $($_.Exception.Message)" }
    }
}

function Write-Result([string]$Text) {
    if (-not $resultPath) { return }
    try {
        $dir = Split-Path -Parent $resultPath
        if ($dir) { New-Item -ItemType Directory -Force -Path $dir | Out-Null }
        Set-Content -LiteralPath $resultPath -Value $Text -Encoding UTF8
    }
    catch { Write-Log "Could not record the update result: $($_.Exception.Message)" }
}

function Start-Mycelian {
    if (-not $launchTarget -or -not $relaunch) { return }
    $work = Split-Path -Parent $launchTarget
    foreach ($name in @(
        "_MEIPASS2",
        "_PYI_APPLICATION_HOME_DIR",
        "_PYI_ARCHIVE_FILE",
        "_PYI_PARENT_PROCESS_LEVEL",
        "_PYI_SPLASH_IPC",
        "_PYI_BOOTSTRAP",
        "PYTHONHOME",
        "PYTHONPATH"
    )) {
        Remove-Item -Path "Env:$name" -ErrorAction SilentlyContinue
    }
    $env:PYINSTALLER_RESET_ENVIRONMENT = "1"
    try { Start-Process -FilePath $launchTarget -WorkingDirectory $work }
    catch { Write-Log "Could not restart Mycelian: $($_.Exception.Message)" }
}

$success = $false
try {
    Wait-ForAppExit
    Invoke-Plan
    $success = $true
}
catch {
    $reason = $_.Exception.Message
    Write-Log "Update failed: $reason"
    Undo-Plan
    $elevatedFlag = Join-Path $PSScriptRoot "elevated.flag"
    $identity = [Security.Principal.WindowsIdentity]::GetCurrent()
    $principal = New-Object Security.Principal.WindowsPrincipal($identity)
    $isAdmin = $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
    if (-not $isAdmin -and -not (Test-Path -LiteralPath $elevatedFlag)) {
        Set-Content -LiteralPath $elevatedFlag -Value "1" -Encoding ascii
        $arg = "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$PSCommandPath`""
        try {
            Start-Process -FilePath "powershell.exe" -ArgumentList $arg -Verb RunAs
            exit 0
        }
        catch { Write-Log "Permission to retry was not granted: $($_.Exception.Message)" }
    }
    Write-Result "failed`t$reason"
    Start-Mycelian
    exit 1
}

Write-Result "ok"
Start-Mycelian
foreach ($path in $moved) {
    try { Remove-Path "$path.mycelian-old" } catch { Write-Log "Could not remove the old ${path}: $($_.Exception.Message)" }
}
Write-Log "Update applied"

if ($success -and $staging -and (Test-Path -LiteralPath $staging)) {
    $escaped = $staging.Replace("'", "''")
    $cleanup = "Start-Sleep -Seconds 2; Remove-Item -LiteralPath '$escaped' -Recurse -Force"
    Start-Process -FilePath "powershell.exe" -ArgumentList @("-NoProfile", "-WindowStyle", "Hidden", "-Command", $cleanup) -WindowStyle Hidden | Out-Null
}
"""


def _unix_helper_script() -> str:
    return """#!/bin/bash
# macOS ships bash 3.2: no empty-array expansion under set -u, no mapfile.
set -u
DIR=$(cd "$(dirname "$0")" && pwd)
PLAN="$DIR/apply_plan.txt"
LOG="${TMPDIR:-/tmp}/mycelian_update_apply.log"
echo $$ > "$DIR/helper.pid"
log() { echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) $*" >> "$LOG"; }
log "Helper started pid=$$"

parent=0
staging=""
launch_kind=""
launch_target=""
result=""
relaunch=1
while IFS=$'\\t' read -r op a b || [[ -n "${op:-}" ]]; do
    case "$op" in
        PID) parent="$a" ;;
        STAGING) staging="$a" ;;
        LAUNCH) launch_kind="$a"; launch_target="$b" ;;
        RESULT) result="$a" ;;
        NORELAUNCH) relaunch=0 ;;
    esac
done < "$PLAN"

if [[ "${parent:-0}" -gt 0 ]]; then
    while kill -0 "$parent" 2>/dev/null; do
        sleep 0.2
    done
fi
sleep 0.5

moved=()
created=()

# Starting a program for every file is most of the time an update takes, so the shell does
# what it can by itself.
make_parent() {
    [[ -d "${1%/*}" ]] || mkdir -p "${1%/*}"
}

# Keep the installed copy so a failed update can put it back.
set_aside() {
    if [[ -e "$1.mycelian-old" || -L "$1.mycelian-old" ]]; then
        rm -rf -- "$1.mycelian-old" || return 1
    fi
    mv -f -- "$1" "$1.mycelian-old" || return 1
    moved+=("$1")
}

make_room() {
    if [[ -e "$1" || -L "$1" ]]; then
        set_aside "$1" || return 1
    else
        created+=("$1")
    fi
}

apply_plan() {
    local op a b
    while IFS=$'\\t' read -r op a b || [[ -n "${op:-}" ]]; do
        case "$op" in
            DELETE)
                if [[ -e "$a" || -L "$a" ]]; then
                    set_aside "$a" || return 1
                fi
                ;;
            COPY)
                make_parent "$b" || return 1
                cp -f "$a" "$b.mycelian-new" || return 1
                make_room "$b" || return 1
                mv -f "$b.mycelian-new" "$b" || return 1
                ;;
            LINK)
                make_parent "$b" || return 1
                make_room "$b" || return 1
                ln -s "$a" "$b" || return 1
                ;;
            CHMOD)
                chmod +x "$a" || return 1
                ;;
        esac
    done < "$PLAN"
}

roll_back() {
    set +u
    local i p
    for p in "${created[@]}"; do
        [[ -n "$p" ]] && rm -rf -- "$p"
    done
    for (( i=${#moved[@]}-1; i>=0; i-- )); do
        p="${moved[$i]}"
        rm -rf -- "$p"
        mv -f -- "$p.mycelian-old" "$p" || log "Could not restore $p"
    done
    set -u
}

write_result() {
    if [[ -n "$result" ]]; then
        mkdir -p "$(dirname "$result")" && printf '%s\\n' "$1" > "$result"
    fi
}

applied=0
if apply_plan; then
    applied=1
    set +u
    if [[ ${#moved[@]} -gt 0 ]]; then
        printf '%s.mycelian-old\\0' "${moved[@]}" | xargs -0 rm -rf --
    fi
    set -u
    write_result "ok"
    log "Update applied"
else
    log "Update failed; restoring the previous files"
    roll_back
    write_result "failed"$'\\t'"Mycelian could not replace its files. See $LOG"
fi

if [[ -n "$launch_target" && "$relaunch" == 1 ]]; then
    unset _MEIPASS2 _PYI_APPLICATION_HOME_DIR _PYI_ARCHIVE_FILE \\
        _PYI_PARENT_PROCESS_LEVEL _PYI_SPLASH_IPC _PYI_BOOTSTRAP \\
        _PYI_LINUX_PROCESS_NAME PYTHONHOME PYTHONPATH
    export PYINSTALLER_RESET_ENVIRONMENT=1
    if [[ "$launch_kind" == "macos" ]]; then
        open "$launch_target"
    else
        cd "$(dirname "$launch_target")"
        nohup "$launch_target" >/dev/null 2>&1 &
    fi
fi
if [[ "$applied" == 1 && -n "$staging" ]]; then
    rm -rf "$staging"
fi
"""


_PYINSTALLER_ENV_VARS = (
    "_MEIPASS2",
    "_PYI_APPLICATION_HOME_DIR",
    "_PYI_ARCHIVE_FILE",
    "_PYI_PARENT_PROCESS_LEVEL",
    "_PYI_SPLASH_IPC",
    "_PYI_BOOTSTRAP",
    "_PYI_LINUX_PROCESS_NAME",
    "PYTHONHOME",
    "PYTHONPATH",
)


def _sanitized_env() -> dict:
    """Environment for the helper and the restarted app.

    A frozen build publishes ``_PYI_ARCHIVE_FILE`` and
    ``_PYI_APPLICATION_HOME_DIR``. A new process with the same exe path
    inherits that temporary folder. The folder is deleted when the old
    process exits, so the restart then fails to load python314.dll.
    ``PYINSTALLER_RESET_ENVIRONMENT`` makes the bootloader start clean.
    """
    from .linux_env import system_env

    env = system_env()
    for name in _PYINSTALLER_ENV_VARS:
        env.pop(name, None)
    env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
    return env


def _pid_alive(pid: int) -> bool:
    if not isinstance(pid, int) or pid <= 0:
        return False
    if sys.platform == "win32":
        import ctypes

        handle = ctypes.windll.kernel32.OpenProcess(0x1000, False, pid)
        if handle:
            ctypes.windll.kernel32.CloseHandle(handle)
            return True
        return False
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


def _windows_creationflags(*, breakaway: bool) -> int:
    # DETACHED_PROCESS makes powershell.exe exit before -File runs, so the
    # helper never writes its pid. CREATE_NO_WINDOW hides the console instead.
    flags = _CREATE_NEW_PROCESS_GROUP | _CREATE_NO_WINDOW
    if breakaway:
        flags |= _CREATE_BREAKAWAY_FROM_JOB
    return flags


def _powershell_executable() -> str:
    system_root = os.environ.get("SystemRoot", r"C:\Windows")
    candidate = os.path.join(
        system_root, "System32", "WindowsPowerShell", "v1.0", "powershell.exe"
    )
    if os.path.isfile(candidate):
        return candidate
    return "powershell.exe"


def _popen_hidden(args: list, log_path: Path) -> subprocess.Popen:
    log_handle = open(log_path, "ab")
    try:
        kwargs: Dict[str, Any] = dict(
            stdin=subprocess.DEVNULL,
            stdout=log_handle,
            stderr=log_handle,
            env=_sanitized_env(),
            close_fds=True,
        )
        if sys.platform == "win32":
            startupinfo = subprocess.STARTUPINFO()
            startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
            startupinfo.wShowWindow = subprocess.SW_HIDE
            kwargs["startupinfo"] = startupinfo
            try:
                return subprocess.Popen(
                    args,
                    creationflags=_windows_creationflags(breakaway=True),
                    **kwargs,
                )
            except OSError:
                logger.debug("CREATE_BREAKAWAY_FROM_JOB rejected; retrying update helper")
                return subprocess.Popen(
                    args,
                    creationflags=_windows_creationflags(breakaway=False),
                    **kwargs,
                )
        kwargs["start_new_session"] = True
        return subprocess.Popen(args, **kwargs)
    finally:
        log_handle.close()


def _write_helper_script(staging: Path) -> Path:
    if sys.platform == "win32":
        path = staging / "apply.ps1"
        path.write_bytes(b"\xef\xbb\xbf" + _windows_helper_script().encode("utf-8"))
        return path
    path = staging / "apply.sh"
    path.write_text(_unix_helper_script(), encoding="utf-8", newline="\n")
    path.chmod(0o755)
    return path


def _wait_for_helper_pid(pid_path: Path, timeout: float) -> int:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if pid_path.is_file():
            text = pid_path.read_text(encoding="ascii", errors="ignore").strip()
            try:
                pid = int(text)
            except ValueError:
                pid = 0
            if _pid_alive(pid):
                return pid
        time.sleep(0.2)
    return 0


def launch_apply_helper(staging: Path, *, elevate: bool) -> int:
    """Start the detached apply script and return its pid."""
    script = _write_helper_script(staging)
    log_path = staging / "launch.log"
    pid_path = staging / "helper.pid"
    if sys.platform == "win32":
        if elevate:
            vbs_path = staging / "elevate.vbs"
            script_arg = str(script).replace('"', '""')
            vbs_path.write_text(
                "\r\n".join(
                    [
                        'Set shell = CreateObject("Shell.Application")',
                        "shell.ShellExecute \"powershell.exe\", "
                        f"\"-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden "
                        f'-File ""{script_arg}""\", "", "runas", 0',
                        "",
                    ]
                ),
                encoding="utf-8",
                newline="\r\n",
            )
            _popen_hidden(["wscript.exe", str(vbs_path)], log_path)
            timeout = 120.0
        else:
            _popen_hidden(
                [
                    _powershell_executable(),
                    "-NoProfile",
                    "-ExecutionPolicy",
                    "Bypass",
                    "-WindowStyle",
                    "Hidden",
                    "-File",
                    str(script),
                ],
                log_path,
            )
            timeout = 15.0
    else:
        if elevate:
            raise UpdateSyncError(
                "Mycelian cannot write to its install folder. "
                "Run it with permission to update that folder and try again."
            )
        bash = "/bin/bash" if Path("/bin/bash").is_file() else "bash"
        _popen_hidden([bash, str(script)], log_path)
        timeout = 15.0

    pid = _wait_for_helper_pid(pid_path, timeout)
    if pid <= 0:
        detail = ""
        if log_path.is_file():
            detail = log_path.read_text(encoding="utf-8", errors="replace")[-500:].strip()
        message = "The update helper did not start."
        if elevate:
            message = "Update permission was not granted, so Mycelian was not changed."
        if detail:
            message = f"{message} {detail}"
        raise UpdateSyncError(message)
    logger.info("Update helper started pid=%s elevate=%s", pid, elevate)
    return pid


async def stage_release(
    *,
    commit_sha: str,
    owner: str,
    repo: str,
    state: Dict[str, Any],
    cancel_event: Optional[threading.Event] = None,
    expected_version: Optional[str] = None,
) -> Optional[StagedUpdate]:
    """Download what a release changes into a staging folder. Nothing installed is touched.

    ``commit_sha`` is the commit a published release tag points at: the latest
    release for an update, an older one for a downgrade. Files are read from
    that snapshot, never from the default branch.

    ``expected_version`` is the release's version. A manifest at that commit
    for any other version means the tag was cut before the build was
    committed, so nothing is installed.

    Returns ``None`` when the installed files already match the release.
    """
    if not can_apply_updates():
        raise UpdateSyncError(
            "This checkout is running from source. Install a packaged build to apply updates."
        )
    commit_sha = normalize_commit_sha(commit_sha) or ""
    if not commit_sha:
        raise UpdateSyncError("The release commit is missing.")

    data_root, bundle_root = install_layout()
    writable = _directory_writable(data_root) and (
        bundle_root is None or _directory_writable(bundle_root)
    )
    elevate = False
    if not writable:
        if sys.platform != "win32":
            raise UpdateSyncError(
                "Mycelian cannot write to its install folder. "
                "Run it with permission to update that folder and try again."
            )
        elevate = True

    _report(state, "listing", 0.0, 0.0, "Reading the release file list...")
    if _cancelled(cancel_event):
        raise UpdateCancelled("Update cancelled.")

    timeout = aiohttp.ClientTimeout(connect=30, sock_read=30)
    async with aiohttp.ClientSession(timeout=timeout) as session:
        manifest = await _fetch_manifest(session, owner, repo, commit_sha)
        if expected_version and not _same_version(manifest.get("version"), expected_version):
            raise UpdateSyncError(
                f"Release {expected_version} contains the files for version "
                f"{manifest.get('version') or 'unknown'}, so it can't be installed."
            )
        entries = entries_for_platform(manifest, current_platform())
        local = load_local_manifest(local_manifest_path())
        _report(state, "listing", 1.0, 0.0, "Read the release file list.")

        def dest_exists(entry: Dict[str, Any]) -> bool:
            return destination_for(entry, data_root, bundle_root).exists()

        def installed_unchanged(entry: Dict[str, Any]) -> bool:
            dest = destination_for(entry, data_root, bundle_root)
            if entry["action"] == "symlink":
                return symlink_matches(dest, str(entry["target"]))
            if dest.is_symlink():
                return False
            return file_matches(dest, str(entry["sha256"]), int(entry["size"]))

        _report(state, "comparing", 0.0, 0.0, "Comparing installed files with the release...")
        planned = await asyncio.to_thread(
            _plan_with_parallel_checks, entries, local, dest_exists, installed_unchanged
        )
        downloads: List[Dict[str, Any]] = planned["downloads"]
        links: List[Dict[str, Any]] = planned["links"]
        state["files_checked"] = len(entries)
        _report(
            state,
            "comparing",
            1.0,
            0.0,
            f"{len(downloads)} changed file{'s' if len(downloads) != 1 else ''} to download.",
        )
        if _cancelled(cancel_event):
            raise UpdateCancelled("Update cancelled.")

        if not downloads and not links and not planned["deletes"]:
            _report(state, "current", 1.0, 0.0, "Installed files already match this release.")
            return None

        link_ops: List[tuple[str, Path]] = []
        for entry in links:
            if sys.platform == "win32":
                raise UpdateSyncError("This release contains a link Windows cannot install.")
            root = bundle_root if entry.get("bundle") else data_root
            dest = destination_for(entry, data_root, bundle_root)
            if root is None or not symlink_target_within(entry, dest, root):
                raise UpdateSyncError(
                    f"Refusing a link that points outside the install folder: {entry['install']}"
                )
            link_ops.append((str(entry["target"]), dest))

        staging = Path(tempfile.mkdtemp(prefix="mycelian_update_"))
        try:
            total = sum(map(_download_size, downloads)) or 1
            state["bytes_total"] = total
            state["bytes_done"] = 0
            state["files_total"] = len(downloads)
            state["files_done"] = 0
            downloaded = 0
            window_start = time.perf_counter()
            window_bytes = 0
            speed = 0.0
            first_window = True
            skipped_installs: set[str] = set()
            got: List[bool] = [False] * len(downloads)
            done_count = 0
            label = ""

            def on_chunk(nbytes: int) -> None:
                nonlocal downloaded, window_start, window_bytes, speed, first_window
                # Negative when a failed attempt's bytes are taken back before a retry.
                downloaded += nbytes
                window_bytes = max(0, window_bytes + nbytes)
                now = time.perf_counter()
                elapsed = now - window_start
                if elapsed >= 0.5:
                    speed = window_bytes / elapsed
                    window_start = now
                    window_bytes = 0
                    first_window = False
                elif first_window:
                    speed = window_bytes / max(elapsed, 0.001)
                state["bytes_done"] = downloaded
                _report(state, "downloading", downloaded / total, speed, label)

            # A release can be thousands of small files (the Windows runtime folder), so
            # many download at once; each is still checked against its sha256.
            limit = asyncio.Semaphore(DOWNLOAD_CONCURRENCY)

            async def fetch(index: int, entry: Dict[str, Any]) -> None:
                if _download_size(entry) >= LARGE_FILE_BYTES:
                    # Its parts take download slots of their own.
                    await fetch_now(index, entry, limit)
                    return
                async with limit:
                    await fetch_now(index, entry, None)

            async def fetch_now(
                index: int, entry: Dict[str, Any], part_limit: Optional[asyncio.Semaphore]
            ) -> None:
                nonlocal downloaded, done_count, label
                if _cancelled(cancel_event):
                    raise UpdateCancelled("Update cancelled.")
                name = Path(str(entry["install"])).name
                label = f"Downloading {name} ({done_count + 1} of {len(downloads)})"
                _report(state, "downloading", downloaded / total, speed, label)
                staged_file = _staged_file(staging, entry)
                packed = entry.get("packed")
                fetched_file = staged_file.with_name(staged_file.name + ".xz") if packed else staged_file
                target = (
                    session,
                    release_file_url(owner, repo, commit_sha, str(entry["path"])),
                    fetched_file,
                    str((packed or entry)["sha256"]),
                    on_chunk,
                    cancel_event,
                )
                try:
                    if part_limit is None:
                        await _download_file(*target)
                    else:
                        await _download_large_file(*target, _download_size(entry), part_limit)
                    if packed:
                        await asyncio.to_thread(
                            _unpack, fetched_file, staged_file, str(entry["sha256"]), int(entry["size"])
                        )
                    got[index] = True
                except MissingReleaseFile:
                    if _is_application_binary(entry):
                        raise UpdateSyncError(
                            f"The release is missing the application ({entry['path']})."
                        ) from None
                    logger.warning(
                        "Release file is not in the repository; skipping %s",
                        entry["path"],
                    )
                    skipped_installs.add(str(entry["install"]))
                    downloaded += _download_size(entry)
                    state["bytes_done"] = downloaded
                done_count += 1
                state["files_done"] = done_count

            # Biggest first, so one large file isn't left downloading alone at the end.
            order = sorted(range(len(downloads)), key=lambda i: -_download_size(downloads[i]))
            await _run_all_or_fail([fetch(i, downloads[i]) for i in order])
            # Same order as the release file list, whatever order the downloads finished in.
            fetched: List[Dict[str, Any]] = [e for i, e in enumerate(downloads) if got[i]]
            state["files_done"] = len(downloads)

            if not fetched and not link_ops and not planned["deletes"]:
                shutil.rmtree(staging, ignore_errors=True)
                _report(
                    state,
                    "current",
                    1.0,
                    0.0,
                    "Installed files already match this release.",
                )
                return None

            return StagedUpdate(
                staging=staging,
                version=str(manifest.get("version") or ""),
                from_version=str(local.get("version") or ""),
                fetched=fetched,
                links=link_ops,
                deletes=planned["deletes"],
                files={
                    install: meta
                    for install, meta in planned["files"].items()
                    if install not in skipped_installs
                },
                data_root=data_root,
                bundle_root=bundle_root,
                elevate=elevate,
            )
        except BaseException:
            shutil.rmtree(staging, ignore_errors=True)
            raise


def _merge_and_back_up(
    staged: StagedUpdate, state: Dict[str, Any], cancel_event: Optional[threading.Event]
) -> List[tuple[Path, Path]]:
    """Put the user's settings into the staged templates; returns every file to copy.

    Done right before installing, so settings changed since the download are kept.
    """
    _report(state, "merging", 0.0, 0.0, "Merging your template settings...")
    if _cancelled(cancel_event):
        raise UpdateCancelled("Update cancelled.")

    def on_merge(done: int, count: int, name: str) -> None:
        _report(state, "merging", done / count, 0.0, f"Merging {name} · {done + 1} of {count} templates")

    merge_staged_templates(
        staged.staging, staged.fetched, staged.data_root, staged.bundle_root, on_merge
    )
    backup_template_configs(
        staged.fetched, staged.data_root, staged.bundle_root, staged.from_version
    )
    _report(state, "merging", 1.0, 0.0, "Merged your template settings.")
    staged_manifest = staged.staging / "update_manifest.json"
    staged_manifest.write_text(
        json.dumps({"version": staged.version, "files": staged.files}, indent=2) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    copies = [
        (_staged_file(staged.staging, entry), staged.destination(entry))
        for entry in staged.fetched
    ]
    # Last, so an interrupted install is still seen as the old version.
    copies.append((staged_manifest, local_manifest_path()))
    return copies


def _delete_paths(staged: StagedUpdate, copies: List[tuple[Path, Path]]) -> List[Path]:
    kept = {dest for _, dest in copies} | {dest for _, dest in staged.links}
    return [path for path in map(staged.destination, staged.deletes) if path not in kept]


def install_with_helper(
    staged: StagedUpdate,
    state: Dict[str, Any],
    cancel_event: Optional[threading.Event] = None,
    *,
    relaunch: bool = True,
) -> int:
    """Start the helper that replaces files once Mycelian has closed; returns its pid.

    With ``relaunch`` False it leaves Mycelian closed afterwards (an update the user
    asked to install when they close the app).
    """
    try:
        copies = _merge_and_back_up(staged, state, cancel_event)
        launch_kind, launch_target = _relaunch_target(staged.data_root, staged.bundle_root)
        chmod_paths: List[Path] = []
        if sys.platform != "win32":
            if sys.platform == "darwin" and staged.bundle_root is not None:
                chmod_paths.append(staged.bundle_root / "Contents" / "MacOS" / "Mycelian")
            else:
                chmod_paths.append(launch_target)
            for entry in staged.fetched:
                dest = staged.destination(entry)
                if entry.get("exec") and dest not in chmod_paths:
                    chmod_paths.append(dest)
        result_path = update_result_path()
        try:
            result_path.unlink()
        except OSError:
            pass
        _write_apply_plan(
            staged.staging,
            copies,
            _delete_paths(staged, copies),
            chmod_paths,
            launch_kind,
            launch_target,
            links=staged.links,
            result_path=result_path,
            relaunch=relaunch,
        )
        if staged.elevate:
            label = "Waiting for permission to replace installed files..."
        else:
            label = "Restarting Mycelian..." if relaunch else "Installing the update..."
        _report(state, "restarting", 1.0, 0.0, label)
        return launch_apply_helper(staged.staging, elevate=staged.elevate)
    except BaseException:
        staged.discard()
        raise


# ----- updates that don't need a restart --------------------------------------

# Files Mycelian reads again whenever it needs them. Everything else (the exe, libraries,
# Python code) is loaded once at startup, so changing it needs a restart.
_LIVE_FOLDERS = (
    "templates/",
    "assets/",
    "themes/",
    "factorio_mod/",
    "sd_plugin/",
    "runtime/assets/",
    "runtime/factorio_mod/",
    "runtime/modules/help_system/content/",
    "runtime/modules/help_system/assets/",
)
_LIVE_FILES = frozenset(
    {
        "README.md",
        "runtime/forced_settings.json",
        # Only the version text; the running app reads it again (release_info.reload_from_disk).
        "runtime/modules/release_info.pyc",
    }
)
_CODE_SUFFIXES = (".exe", ".dll", ".pyd", ".so", ".dylib", ".py", ".pyc")
_LIVE_RETRIES = 10
_LIVE_RETRY_SECONDS = 0.15


def is_live_path(item: Dict[str, Any]) -> bool:
    """True when the running app picks up a change to this installed file by itself."""
    install = str(item.get("install") or "").replace("\\", "/")
    if item.get("bundle") or item.get("exec"):
        return False
    if install in _LIVE_FILES:
        return True
    return install.startswith(_LIVE_FOLDERS) and not install.lower().endswith(_CODE_SUFFIXES)


def _retry_os(action: Callable[[], Any]) -> None:
    # On Windows a file being served or scanned can't be replaced for a moment.
    for attempt in range(1, _LIVE_RETRIES + 1):
        try:
            action()
            return
        except PermissionError:
            if attempt == _LIVE_RETRIES:
                raise
            time.sleep(_LIVE_RETRY_SECONDS)


def install_live(staged: StagedUpdate, state: Dict[str, Any]) -> None:
    """Replace the files of a ``staged.live`` update while Mycelian keeps running.

    Each file is swapped in one step, so an overlay loading at that moment gets the old
    or the new one. On any error everything is put back and ``UpdateSyncError`` is raised;
    the staged files are kept so the caller can use the helper instead.
    """
    if not staged.live:
        raise UpdateSyncError("This update needs a restart.")
    copies = _merge_and_back_up(staged, state, None)
    deletes = _delete_paths(staged, copies)
    set_aside: List[tuple[Path, Path]] = []
    created: List[Path] = []

    def keep_old(path: Path) -> None:
        old = path.with_name(path.name + ".mycelian-old")
        shutil.copy2(path, old)
        set_aside.append((path, old))

    try:
        for index, (src, dest) in enumerate(copies):
            _report(state, "restarting", index / len(copies), 0.0, f"Installing {dest.name}")
            dest.parent.mkdir(parents=True, exist_ok=True)
            new = dest.with_name(dest.name + ".mycelian-new")
            try:
                shutil.copyfile(src, new)
                if dest.exists():
                    keep_old(dest)
                else:
                    created.append(dest)
                _retry_os(lambda: os.replace(new, dest))
            finally:
                new.unlink(missing_ok=True)
        for path in deletes:
            if path.is_file() or path.is_symlink():
                keep_old(path)
                _retry_os(path.unlink)
    except Exception as exc:
        logger.warning("Could not update while running; restoring files: %s", exc)
        for path in created:
            try:
                path.unlink(missing_ok=True)
            except OSError as undo:
                logger.error("Could not remove %s: %s", path, undo)
        for path, old in reversed(set_aside):
            try:
                _retry_os(lambda: os.replace(old, path))
            except OSError as undo:
                logger.error("Could not restore %s: %s", path, undo)
        raise UpdateSyncError(f"Could not replace installed files: {exc}") from exc
    for _path, old in set_aside:
        try:
            old.unlink(missing_ok=True)
        except OSError as exc:
            logger.debug("Could not remove %s: %s", old, exc)
    staged.discard()
    _report(state, "restarting", 1.0, 0.0, "Update installed.")
