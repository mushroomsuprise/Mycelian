#!/usr/bin/env python3
# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Fill in a GitHub release draft after an all-platform build.

``build.py`` calls this once the installers are in ``Installers/``:

1. A draft called ``v<version>`` is made, or the one from an earlier build is updated.
2. The lines of ``RELEASE_NOTES.md`` become its text and the installers its files.
3. When everything is up, ``RELEASE_NOTES.md`` is emptied for the next version.

It stays a draft: only people who can push to the repository see it, the app doesn't offer it
as an update, and publishing is done by hand. A release that is already published is never
touched. The notes are also kept in ``Installers/``, in case the draft gets deleted.

This directory must not contain ``__init__.py`` (see payload.py).
"""

from __future__ import annotations

import hashlib
import re
import time
from pathlib import Path
from typing import Callable, Dict, List, Optional, Sequence, Tuple
from urllib.parse import quote

NOTES_FILE = "RELEASE_NOTES.md"
HEADINGS = ("New Features:", "Bugfixes:")
UPLOADS = "https://uploads.github.com"
TRIES = 4
MAX_NOTES = 125_000  # GitHub's limit
UPLOAD_TIMEOUT = (15, 900)
_HEADING_RE = re.compile(r"^(#+\s.*|[^\s\-*#].*:)$")

Say = Callable[[str], None]


class DraftError(RuntimeError):
    """The draft can't be made. The message is shown as is."""


# --------------------------------------------------------------------------- notes


def _sections(text: str) -> List[Tuple[str, List[str]]]:
    """(heading, lines) in order. Lines before the first heading have the heading ""."""
    found: List[Tuple[str, List[str]]] = [("", [])]
    for raw in text.lstrip("\ufeff").splitlines():
        line = raw.rstrip()
        if _HEADING_RE.match(line):
            found.append((line, []))
        elif line.strip():
            found[-1][1].append(line)
    return found


def clean_notes(text: str) -> str:
    """The notes without empty sections, one blank line between sections."""
    return merge_notes("", text)


def merge_notes(old: str, new: str) -> str:
    """``old`` plus the lines only ``new`` has, each under its own heading.

    A second build of one version finds the notes of the first in the draft already.
    """
    order: List[str] = []
    lines: Dict[str, List[str]] = {}
    for heading, found in (*_sections(old), *_sections(new)):
        if heading not in lines:
            order.append(heading)
            lines[heading] = []
        lines[heading] += [line for line in found if line not in lines[heading]]
    return "\n\n".join("\n".join(([h] if h else []) + lines[h]) for h in order if lines[h])


def read_notes(root: Path) -> str:
    try:
        return clean_notes((root / NOTES_FILE).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return ""


def clear_notes(root: Path) -> None:
    (root / NOTES_FILE).write_text("\n\n".join(HEADINGS) + "\n", encoding="utf-8", newline="\n")


def notes_copy(installer_dir: Path, version: str) -> Path:
    return installer_dir / f"Release notes v{version}.txt"


# --------------------------------------------------------------------------- installers


def find_installers(installer_dir: Path, version: str) -> List[Path]:
    """The installers of this version. ``Installers/`` keeps the ones of older versions too."""
    exact = re.compile(rf"(?<![\d.]){re.escape(version)}(?!\.?\d)")
    notes = notes_copy(installer_dir, version)
    return sorted(
        path for path in installer_dir.glob("*")
        if path.is_file() and not path.name.startswith(".") and path != notes and exact.search(path.name)
    )


def asset_name(path: Path) -> str:
    """The name GitHub gives an upload: it has no spaces."""
    return re.sub(r"\s+", ".", path.name)


# --------------------------------------------------------------------------- GitHub


def _json(response, what: str) -> dict:
    if response.status_code in (401, 403, 404):
        raise DraftError(
            f"GitHub refused to {what} (HTTP {response.status_code}). The saved login needs write access "
            "to the repository's contents."
        )
    if response.status_code not in (200, 201):
        raise DraftError(f"GitHub could not {what} (HTTP {response.status_code})")
    return response.json()


def find_release(github, version: str) -> Optional[dict]:
    """The release of this version, published or draft. Published wins."""
    matches: List[dict] = []
    page = 1
    while True:
        found = _json(github.send("GET", f"/releases?per_page=100&page={page}"), "list the releases")
        matches += [r for r in found if str(r.get("tag_name") or "").lower() in (f"v{version}", version)]
        if len(found) < 100:
            break
        page += 1
    return min(matches, key=lambda r: bool(r.get("draft")), default=None)


def is_published(github, version: str) -> bool:
    release = find_release(github, version)
    return bool(release) and not release.get("draft")


def _open_draft(github, version: str, target: str, body: str, sleep: Callable[[float], None]) -> dict:
    fields = {"tag_name": f"v{version}", "target_commitish": target, "name": f"v{version}", "body": body, "draft": True}
    for attempt in range(TRIES):
        if attempt:
            sleep(2 ** attempt)
        # Looked up again each time: an answer that got lost may still have made the draft.
        release = find_release(github, version)
        if release and not release.get("draft"):
            raise DraftError(f"v{version} is already published")
        if release:
            return _json(
                github.send("PATCH", f"/releases/{release['id']}", json={"body": body, "draft": True}),
                "update the draft",
            )
        response = github.send("POST", "/releases", json=fields, tries=1)
        if response is not None and response.status_code < 500 and response.status_code != 429:
            return _json(response, "make the draft")
    raise DraftError("GitHub can't be reached")


def _assets(github, release_id: int) -> Dict[str, dict]:
    found = _json(github.send("GET", f"/releases/{release_id}/assets?per_page=100"), "list the draft's files")
    return {str(a.get("name")): a for a in found}


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _same(asset: Optional[dict], size: int, sha256: str) -> bool:
    if not asset or asset.get("state") != "uploaded" or asset.get("size") != size:
        return False
    return asset.get("digest") in (None, "", f"sha256:{sha256}")


def _upload(github, release_id: int, path: Path, say: Say, sleep: Callable[[float], None]) -> None:
    name, size, sha256 = asset_name(path), path.stat().st_size, _sha256(path)
    say(f"Uploading {name} ({size / 1048576:.0f} MB)")
    for attempt in range(TRIES):
        if attempt:
            sleep(2 ** attempt)
        existing = _assets(github, release_id).get(name)
        if _same(existing, size, sha256) and (attempt or existing.get("digest")):
            return
        if existing:  # an earlier build's, or an upload that broke off
            github.send("DELETE", f"/releases/assets/{existing['id']}")
        with open(path, "rb") as handle:
            response = github.send(
                "POST", f"/releases/{release_id}/assets?name={quote(name)}", base=UPLOADS, data=handle, tries=1,
                headers={"Content-Type": "application/octet-stream", "Content-Length": str(size)},
                timeout=UPLOAD_TIMEOUT,
            )
        if response is None or response.status_code in (422, 429) or response.status_code >= 500:
            continue
        if _same(_json(response, f"take {name}"), size, sha256):
            return
    raise DraftError(f"{name} could not be uploaded")


# --------------------------------------------------------------------------- whole run


def make_draft(
    root: Path,
    github,
    version: str,
    installers: Sequence[Path],
    installer_dir: Path,
    target: str,
    say: Say,
    *,
    sleep: Callable[[float], None] = time.sleep,
) -> str:
    """Make or update the draft; returns its address. The notes are emptied only when all went well."""
    if not installers:
        raise DraftError(f"There are no installers of {version} in {installer_dir}")
    current = find_release(github, version)
    if current and not current.get("draft"):
        raise DraftError(f"v{version} is already published. Raise VERSION in build.py for a new release")
    copy = notes_copy(installer_dir, version)
    earlier = str(current.get("body") or "") if current else (copy.read_text(encoding="utf-8") if copy.is_file() else "")
    new = read_notes(root)
    body = merge_notes(earlier, new) if new else earlier
    if len(body) > MAX_NOTES:
        raise DraftError(f"The release notes are too long for GitHub ({len(body)} of {MAX_NOTES} characters)")
    if not body.strip():
        say(f"{NOTES_FILE} is empty, so the draft has no text yet")
    copy.write_text(body, encoding="utf-8", newline="\n")

    release = _open_draft(github, version, target, body, sleep)
    for path in installers:
        _upload(github, int(release["id"]), path, say, sleep)
    if new:
        clear_notes(root)
        say(f"Moved the release notes to the draft and emptied {NOTES_FILE} (copy: {copy.name})")
    return str(release.get("html_url") or "")
