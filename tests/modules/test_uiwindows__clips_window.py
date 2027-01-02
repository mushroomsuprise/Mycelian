# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Tests for modules/uiwindows/clips_window.py: the page of the native Clips window."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT / "tests") not in sys.path:
    sys.path.insert(0, str(ROOT / "tests"))

from nicegui import ui  # noqa: E402

from modules import clip_library as lib  # noqa: E402
from modules.uiwindows import clips_ui, clips_window as mod  # noqa: E402
from ui_sim import run_ui, until  # noqa: E402


def test_the_page_shows_the_clips(monkeypatch):
    monkeypatch.setattr(clips_ui, "_manager", lambda: None)
    monkeypatch.setattr(lib, "load", lambda m: lib.Library([lib.Clip("C1", "Great save", 5, 1.0, 20.0, "Chess", "ann", "Ann", "", "")], 1e10, True))
    monkeypatch.setattr(lib, "preferences", lambda m: lib.clean_preferences({}))
    monkeypatch.setattr(lib, "signature", lambda m: lib.Signature(1, 1.0, True))

    async def check(user):
        client, view = mod.CLIPS.live_page()
        assert client is user.client and isinstance(view, clips_ui.ClipsWindow)
        assert await until(lambda: view.loaded)
        assert "Great save" in view.grid.content

    run_ui(mod._clips_page, check)
    assert mod.CLIPS.title == "Mycelian Clips"


def test_registered_once(monkeypatch):
    pages = []
    monkeypatch.setattr(ui, "page", lambda path, **k: lambda fn: pages.append((path, k["title"], fn)))
    monkeypatch.setattr(mod.CLIPS, "_registered", False)
    mod.register_clips_page()
    mod.register_clips_page()
    assert pages == [("/clips", "Mycelian Clips", mod._clips_page)]


def test_starting_the_app_doesnt_load_the_page():
    code = "import sys, modules.uiwindows.clips_window; print('modules.uiwindows.clips_ui' in sys.modules)"
    done = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True, timeout=60)
    assert done.stdout.strip() == "False", done.stderr
