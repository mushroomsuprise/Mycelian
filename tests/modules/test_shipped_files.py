# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""The list of files that come with the app matches the repository.

Run this file directly to write the list again.
"""

import re
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from modules.backup import allowed  # noqa: E402
from modules.shipped_files import shipped_files  # noqa: E402


def in_repository():
    try:
        out = subprocess.run(["git", "ls-files", "-z", "templates", "assets"], cwd=ROOT, capture_output=True, check=True).stdout
    except (OSError, subprocess.CalledProcessError):
        return None
    names = [n for n in out.decode("utf-8").split("\0") if n]
    return {n for n in names if not n.rsplit("/", 1)[1].startswith(".")
            and (not n.startswith("assets/default_assets/") or allowed(n))}


def test_the_list_matches_the_repository():
    known = in_repository()
    if not known:
        pytest.skip("needs the git repository")
    assert shipped_files() == known, "run: python tests/modules/test_shipped_files.py"


def test_private_overlays_are_not_listed():
    assert not [n for n in shipped_files() if "backlog_basket" in n]


def write_list():
    folders = {}
    for name in sorted(in_repository() or ()):
        folder, _, file_name = name.rpartition("/")
        folders.setdefault(folder, []).append(file_name.replace(" ", "%20"))
    lines = []
    for folder, names in folders.items():
        lines.append(f'    "{folder}": """')
        lines += textwrap.wrap(" ".join(names), 110, initial_indent=" " * 8, subsequent_indent=" " * 8,
                               break_long_words=False, break_on_hyphens=False)
        lines.append('    """,')
    path = ROOT / "modules" / "shipped_files.py"
    text = path.read_text(encoding="utf-8")
    new = re.sub(r"SHIPPED = \{\n.*?^\}", lambda _m: "SHIPPED = {\n" + "\n".join(lines) + "\n}", text, flags=re.S | re.M)
    path.write_text(new, encoding="utf-8", newline="\n")


if __name__ == "__main__":
    write_list()
