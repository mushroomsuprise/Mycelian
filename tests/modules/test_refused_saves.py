# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""An overlay on another computer that wants to save: the user hears why it can't, once."""

from __future__ import annotations

import pytest

from modules import notification_engine, refused_saves


@pytest.fixture
def notes(monkeypatch):
    out = []
    monkeypatch.setattr(refused_saves, "_told", {})
    monkeypatch.setattr(notification_engine, "notify", lambda message, **kw: out.append({"message": message, **kw}))
    return out


@pytest.mark.parametrize("referer,name", [
    ("http://192.168.1.2:5000/subcounter?a=1", "subcounter"), ("http://h/my%20overlay/", "my overlay"),
    ("", ""), ("http://h/", ""), ("http://[bad", ""), ("http://h/a%0Ab", ""),
])
def test_the_overlays_name(referer, name):
    assert refused_saves.overlay_name(referer) == name


def test_told_once_per_overlay_and_computer(notes, monkeypatch):
    page = "http://192.168.1.2:5000/subcounter"
    assert [refused_saves.refused(page, "192.168.1.50") for _ in range(5)] == [True] + [False] * 4
    assert refused_saves.refused(page, "192.168.1.51") and refused_saves.refused("", "192.168.1.50")
    assert notes[0]["message"].startswith("“subcounter” runs on another computer (192.168.1.50).")
    assert notes[2]["message"].startswith("An overlay runs") and notes[0]["type"] == "warning" and "OBS" in notes[0]["hint"]
    monkeypatch.setattr(refused_saves, "MAX_TOLD", 3)
    assert not refused_saves.refused("http://h/new", "192.168.1.50")
