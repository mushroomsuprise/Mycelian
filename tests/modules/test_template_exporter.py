# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""modules/template_exporter.py: the one export used by Source Settings and Spore Studio."""

from __future__ import annotations

from pathlib import Path

import pytest

from modules import template_exporter as te
from modules.template_bundles import BundleError


@pytest.fixture
def notes(monkeypatch):
    seen = []
    monkeypatch.setattr(te, "notify", lambda message="", **kw: seen.append((message, kw)))
    return seen


@pytest.fixture
def bundles(monkeypatch):
    """export_bundle writes a stand-in file and records what it was asked for."""
    calls = []

    def fake(name, out_path):
        calls.append((name, out_path))
        Path(out_path).write_bytes(b"zip")
        return out_path

    monkeypatch.setattr(te, "export_bundle", fake)
    return calls


def test_downloads_folder_falls_back_to_home(monkeypatch, tmp_path):
    monkeypatch.setattr(te.Path, "home", classmethod(lambda cls: tmp_path))
    assert te.downloads_folder() == tmp_path
    (tmp_path / "Downloads").mkdir()
    assert te.downloads_folder() == tmp_path / "Downloads"


def test_bundle_path_is_safe_and_never_overwrites(tmp_path, monkeypatch):
    assert te.bundle_path("ne/on", tmp_path).name == "ne_on.mycelian"
    assert te.bundle_path("", tmp_path).name == "template.mycelian"
    (tmp_path / "neon.mycelian").write_bytes(b"x")
    (tmp_path / "neon 2.mycelian").write_bytes(b"x")
    assert te.bundle_path("neon", tmp_path).name == "neon 3.mycelian"
    monkeypatch.setattr(te, "downloads_folder", lambda: tmp_path)
    assert te.bundle_path("other") == tmp_path / "other.mycelian"


def test_export_template_writes_into_the_folder(tmp_path, monkeypatch, bundles):
    monkeypatch.setattr(te, "downloads_folder", lambda: tmp_path)
    assert te.export_template("neon") == tmp_path / "neon.mycelian"
    out = tmp_path / "out"
    out.mkdir()
    assert te.export_template("neon", out) == out / "neon.mycelian"
    assert te.export_template("neon", out) == out / "neon 2.mycelian"
    assert [name for name, _ in bundles] == ["neon"] * 3


def test_export_template_refuses_no_name_or_a_missing_folder(tmp_path, bundles):
    with pytest.raises(BundleError, match="Choose a template"):
        te.export_template("  ")
    with pytest.raises(BundleError, match="doesn't exist"):
        te.export_template("neon", tmp_path / "gone")
    assert bundles == []


def test_export_and_notify_success_offers_show_in_folder(tmp_path, monkeypatch, notes, bundles):
    revealed = []
    monkeypatch.setattr(te, "reveal", lambda path: revealed.append(path))
    result = te.export_and_notify("neon", tmp_path, source="spore_studio")
    assert result.ok and result.path == tmp_path / "neon.mycelian" and result.error == ""
    ((message, kw),) = notes
    assert "neon.mycelian" in message and str(tmp_path) in message
    assert kw["type"] == "positive" and kw["source"] == "spore_studio" and kw["title"] == "Template exported"
    (action,) = kw["actions"]
    assert action["label"] == "Show in folder"
    action["fn"]()
    assert revealed == [tmp_path / "neon.mycelian"]


def test_export_and_notify_reports_failures(tmp_path, monkeypatch, notes):
    def refuse(name, out_path):
        raise BundleError("“old” isn't a Spore Studio template.")

    monkeypatch.setattr(te, "export_bundle", refuse)
    result = te.export_and_notify("old", tmp_path, source="source_settings")
    assert not result.ok and result.error == "“old” isn't a Spore Studio template."
    assert notes[-1][1]["type"] == "warning" and notes[-1][1]["source"] == "source_settings"

    def crash(name, out_path):
        raise OSError("disk full")

    monkeypatch.setattr(te, "export_bundle", crash)
    result = te.export_and_notify("neon", tmp_path, source="spore_studio")
    assert not result.ok and "log" in result.error
    assert notes[-1][1]["type"] == "error" and "disk full" in notes[-1][1]["details"]


def test_reveal_opens_the_parent_folder_and_swallows_errors(tmp_path, monkeypatch):
    from modules import path_utils

    opened = []
    monkeypatch.setattr(path_utils, "reveal_in_file_manager", lambda p: opened.append(p))
    te.reveal(tmp_path / "neon.mycelian")
    assert opened == [tmp_path]
    monkeypatch.setattr(path_utils, "reveal_in_file_manager", lambda p: (_ for _ in ()).throw(OSError("no")))
    te.reveal(tmp_path / "neon.mycelian")
