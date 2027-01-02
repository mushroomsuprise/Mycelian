#!/usr/bin/env python3
# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Stage the installer payload shared by the Arch package and the macOS pkg.

The file list matches the uncommented ``[Files]`` entries in ``Mycelian.iss``.
Template JSON is copied only to ``templates/template_configs_temp``. The live
``templates/template_configs`` directory is never shipped, so an upgrade can
merge user values instead of overwriting them.

This directory must not contain ``__init__.py``. A ``packaging`` package on
the project path would shadow the third-party ``packaging`` dependency.
"""

import shutil
from pathlib import Path, PurePosixPath


# Stems of the HTML templates and matching template JSON shipped by Mycelian.iss.
# Commented-out templates in that script (combobar, follow, memecalc, salary,
# ttimer, and anything else not listed there) are intentionally omitted.
TEMPLATE_STEMS = (
    "activity_feed",
    "bitbar",
    "bitboss",
    "chat",
    "counter",
    "pausedalerts",
    "roulette",
    "source_controls",
    "subbar",
    "title",
    "alerts",
    "giveaway",
    "poll",
    "ff7",
    "factorio",
    "bitcounter",
    "spotify",
    "trophies",
    "steam_achievements",
    "predictions",
    "starting_soon",
    "be_right_back",
    "stream_ending",
    "stream_health",
    "queue_dock",
    "ads_dock",
    "archipelago",
    "hype_cup",
    "subcounter",
    "splits",
)

# Spore Studio sidecars shipped with their built-in templates (needed to open them in
# Spore Studio and, for poll, to list the overlay in Chatbot -> Polls).
SPORE_SIDECARS = ("bitcounter", "giveaway", "poll", "steam_achievements", "predictions",
                  "starting_soon", "be_right_back", "stream_ending", "archipelago",
                  "hype_cup", "subcounter", "splits")

# Directories copied in full on every install (Inno ``ignoreversion``).
ALWAYS_DIRS = (
    "sd_plugin",
    "factorio_mod",
    "assets/default_assets",
    "assets/ff7",
)

# Copied into installer_defaults/ and installed only when the destination
# path does not already exist (Inno ``onlyifdoesntexist``).
ONLY_IF_MISSING = (
    "themes",
    "assets/pausedalerts",
    "assets/bitboss",
    "assets/bitcounter",
    "assets/trophies",
    "assets/roulette",
)


_SKIP_NAMES = {".DS_Store"}


def iter_payload_files(project_root: Path):
    """Yield ``(relative_path, action)`` for every file the updater may install.

    ``relative_path`` is posix-style and is both the repo path and the path
    relative to the install folder. Template JSON is ``merge`` so user values
    survive. ``if-missing`` files are installed only when the destination does
    not already exist.

    The separate ``merge_template_configs`` executable is not part of this list.
    """
    root = Path(project_root)
    yield from _one_file(root / "README.md", "README.md", "replace")

    for relative in ALWAYS_DIRS:
        yield from _tree(root / relative, relative, "replace")

    for stem in TEMPLATE_STEMS:
        yield from _one_file(
            root / "templates" / f"{stem}.html",
            f"templates/{stem}.html",
            "replace",
        )
        yield from _one_file(
            root / "templates" / "template_configs" / f"{stem}.json",
            f"templates/template_configs/{stem}.json",
            "merge",
        )

    yield from _tree(
        root / "templates" / "_boilerplates",
        "templates/_boilerplates",
        "replace",
    )
    for stem in SPORE_SIDECARS:
        yield from _one_file(
            root / "templates" / "_spore" / f"{stem}.spore.json",
            f"templates/_spore/{stem}.spore.json",
            "replace",
        )

    for relative in ONLY_IF_MISSING:
        yield from _tree(root / relative, relative, "if-missing")


def _runtime_junk(path: Path) -> bool:
    """Local logs and caches are not part of a release."""
    if path.name in _SKIP_NAMES or "__pycache__" in path.parts:
        return True
    if path.suffix.lower() == ".log" or "logs" in path.parts:
        return True
    return False


def _one_file(src: Path, relative: str, action: str):
    if not src.is_file():
        raise FileNotFoundError(f"Installer payload file missing: {src}")
    if _runtime_junk(src):
        return
    yield relative.replace("\\", "/"), action


def _tree(src_dir: Path, prefix: str, action: str):
    if not src_dir.is_dir():
        raise FileNotFoundError(f"Installer payload file missing: {src_dir}")
    prefix_path = PurePosixPath(prefix)
    for path in sorted(p for p in src_dir.rglob("*") if p.is_file()):
        if _runtime_junk(path):
            continue
        rel = path.relative_to(src_dir).as_posix()
        install = prefix_path.as_posix() if not rel else f"{prefix_path.as_posix()}/{rel}"
        yield install, action


def stage_install_payload(dest: Path, project_root: Path) -> None:
    """Copy installer data files into ``dest``.

    Does not copy the application binary or ``merge_template_configs``.
    The caller adds those for the OS it is packaging.
    """
    dest.mkdir(parents=True, exist_ok=True)
    _require_copy(project_root / "README.md", dest / "README.md")

    for relative in ALWAYS_DIRS:
        _require_copy(project_root / relative, dest / relative)

    templates = dest / "templates"
    for stem in TEMPLATE_STEMS:
        _require_copy(
            project_root / "templates" / f"{stem}.html",
            templates / f"{stem}.html",
        )
        _require_copy(
            project_root / "templates" / "template_configs" / f"{stem}.json",
            templates / "template_configs_temp" / f"{stem}.json",
        )

    _require_copy(
        project_root / "templates" / "_boilerplates",
        templates / "_boilerplates",
    )
    for stem in SPORE_SIDECARS:
        _require_copy(
            project_root / "templates" / "_spore" / f"{stem}.spore.json",
            templates / "_spore" / f"{stem}.spore.json",
        )

    defaults = dest / "installer_defaults"
    for relative in ONLY_IF_MISSING:
        _require_copy(project_root / relative, defaults / relative)


def _require_copy(src: Path, dest: Path) -> None:
    if not src.exists():
        raise FileNotFoundError(f"Installer payload file missing: {src}")
    if src.is_dir():
        shutil.copytree(src, dest, dirs_exist_ok=True)
        return
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dest)
