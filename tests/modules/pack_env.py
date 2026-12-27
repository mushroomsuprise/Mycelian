# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Shared by the overlay pack tests: a scratch templates and assets folder with chat and alerts, and a database in memory."""

from __future__ import annotations

import copy
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
for _folder in (ROOT, ROOT / "tests", ROOT / "tests" / "modules"):
    if str(_folder) not in sys.path:
        sys.path.insert(0, str(_folder))

import pytest  # noqa: E402

from modules import database_manager, template_config_parser  # noqa: E402
from modules import overlay_looks  # noqa: E402
from test_template_bundles import model, sb  # noqa: E402,F401

PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 40
# Mycelian's own packs, as they are in the gallery (scripts/packs/build.py makes them).
GALLERY = ROOT / "gallery_repo"
PACKS = [GALLERY / "packs" / f"{name}.mycelian" for name in ("speedrun-layout", "subathon", "neon-arcade", "mushroom-forest", "print-shop")]
# The gallery is a repository of its own and not part of this one, so a fresh copy of the source has no packs.
HAS_GALLERY = (GALLERY / "tools" / "gallery.py").is_file()
NO_GALLERY = "gallery_repo/ is not cloned (see .gitignore)"
needs_gallery = pytest.mark.skipif(not HAS_GALLERY, reason=NO_GALLERY)


@pytest.fixture
def env(sb, monkeypatch):  # noqa: F811
    docs = {}
    monkeypatch.setattr(database_manager, "get_data_checked", lambda p, *a, **k: (copy.deepcopy(docs.get(p)), True))
    monkeypatch.setattr(database_manager, "set_data", lambda p, v, *a, **k: docs.__setitem__(p, copy.deepcopy(v)) or True)
    parser = template_config_parser.TemplateConfigParser()
    monkeypatch.setattr(template_config_parser, "get_shared_parser", lambda: parser)
    for name in ("chat", "alerts"):
        shutil.copy(ROOT / "templates" / "template_configs" / f"{name}.json", parser.get_config_path(name))
        (sb.templates / f"{name}.html").write_text("<html></html>", encoding="utf-8")
    sb.docs, sb.parser, sb.looks = docs, parser, overlay_looks
    return sb
