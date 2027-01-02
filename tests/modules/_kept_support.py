# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""The ``kept`` fixture: real templates in a scratch folder, with a data/spore_studio of their own."""

from __future__ import annotations

import sys
from pathlib import Path

if str(Path(__file__).resolve().parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parent))

import pytest  # noqa: E402

from pack_env import env, sb  # noqa: E402,F401
from test_overlay_rename_and_copy import element, files, model  # noqa: E402,F401
from modules.spore_studio import kept_files, save_pipeline as sp, template_parser_back as back, template_versions as tv  # noqa: E402


@pytest.fixture
def kept(files, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setattr(kept_files, "get_data_path", lambda rel: str(tmp_path / rel))
    for name in ("_moved", "_renamed"):  # renames in other tests, of templates with the same names
        monkeypatch.setattr(tv, name, type(getattr(tv, name))())
    files.kept = tmp_path / "data" / "spore_studio"
    return files


def text(el_id, words="hi"):
    return element(el_id, "text", {"text": words})


def save(name, *elements, **more):
    return sp.save_template(model(name, elements=list(elements), **more))


def ids(name):
    return [e["id"] for e in back.load_sidecar(name)["elements"]]
