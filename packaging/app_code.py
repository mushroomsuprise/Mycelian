#!/usr/bin/env python3
# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Ship Mycelian's own code as loose .pyc files next to the runtime (loaded by the build spec).

PyInstaller normally packs every module into Mycelian.exe, so a one-line fix changed the
whole 26 MB file and every update downloaded it again. In the Windows folder layout:

- ``modules.*`` and ``merge_template_configs`` leave the archive inside the exe and are
  written to ``runtime/`` as one .pyc per module;
- ``main.py`` becomes ``runtime/main.pyc``, run by the small, unchanging
  ``packaging/launcher.py``, which is the exe's entry script.

The exe then holds third-party code only and changes when a dependency does.
PyInstaller's importer falls back to files in its contents folder for any module that is
not in its archive, and an older exe that still has the modules inside ignores the files.

The same source must give the same bytes on every build, or unchanged files would be
downloaded again: file names inside the code are relative, the .pyc header holds no
timestamp, and each file is compiled in an interpreter of its own (``marshal`` output
depends on what else the same process compiled before). This directory must not contain
``__init__.py`` (see payload.py).
"""

from __future__ import annotations

import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ENTRY_SCRIPT = "main"
LAUNCHER_SCRIPT = "launcher"
TOP_LEVEL_MODULES = ("merge_template_configs",)
APP_PACKAGE = "modules"
# Same level the spec gives PyInstaller: no asserts, docstrings kept.
OPTIMIZE = 1

# argv: source, name inside the code, output, optimize. The header is a PEP 552 hash-based
# .pyc that is never checked against a source file.
_COMPILE_ONE = """
import marshal, sys
from _imp import pyc_magic_number_token as magic
source, name, target, level = sys.argv[1:]
with open(source, "rb") as f:
    code = compile(f.read(), name, "exec", dont_inherit=True, optimize=int(level))
data = magic.to_bytes(4, "little") + bytes([1, 0, 0, 0]) + bytes(8) + marshal.dumps(code)
with open(target, "wb") as f:
    f.write(data)
"""


def is_app_module(name: str) -> bool:
    return name == APP_PACKAGE or name.startswith(APP_PACKAGE + ".") or name in TOP_LEVEL_MODULES


def compile_pyc(source: Path, relative: str, target: Path) -> None:
    """Write the .pyc for ``source``: the same bytes for the same source on every build."""
    target.parent.mkdir(parents=True, exist_ok=True)
    env = {k: v for k, v in os.environ.items() if not k.startswith("PYTHON")}
    env["PYTHONHASHSEED"] = "0"
    result = subprocess.run(
        [sys.executable, "-S", "-s", "-P", "-c", _COMPILE_ONE,
         str(source), relative, str(target), str(OPTIMIZE)],
        capture_output=True,
        text=True,
        env=env,
    )
    if result.returncode != 0:
        raise SystemExit(f"app code split: could not compile {relative}\n{result.stderr.strip()}")


def split_app_code(pure, scripts, project_root: Path, work_dir: Path) -> list:
    """Take Mycelian's modules out of ``pure`` and ``main`` out of ``scripts`` (both in place).

    Returns ``(dest, source, "DATA")`` entries for the .pyc files to add to the bundle.
    """
    project_root, work_dir = Path(project_root).resolve(), Path(work_dir)
    sources = []
    kept = []
    for entry in pure:
        name, src = entry[0], entry[1]
        if is_app_module(name) and src and src != "-":
            sources.append(Path(src).resolve())
        else:
            kept.append(entry)
    pure[:] = kept
    entry_sources = [Path(e[1]).resolve() for e in scripts if e[0] == ENTRY_SCRIPT]
    scripts[:] = [e for e in scripts if e[0] != ENTRY_SCRIPT]
    if not entry_sources or not any(e[0] == LAUNCHER_SCRIPT for e in scripts):
        raise SystemExit("app code split: main.py or packaging/launcher.py is missing from the build")
    package_init = project_root / APP_PACKAGE / "__init__.py"
    if package_init not in sources:
        raise SystemExit("app code split: the modules package was not collected")

    def build(source: Path) -> tuple:
        relative = source.relative_to(project_root).as_posix()
        dest = str(Path(relative).with_suffix(".pyc"))
        compile_pyc(source, relative, work_dir / dest)
        return dest, str(work_dir / dest), "DATA"

    with ThreadPoolExecutor(max_workers=min(8, os.cpu_count() or 2)) as pool:
        return list(pool.map(build, sorted(set(sources + entry_sources))))
