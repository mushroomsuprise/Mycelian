# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Tests for modules/overlay_looks.py: restyling chat and alerts, and bringing the old look back."""

from __future__ import annotations

import sys
from pathlib import Path

if str(Path(__file__).resolve().parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parent))

import pytest  # noqa: E402

from pack_env import env, model, sb  # noqa: E402,F401
from modules import overlay_looks as ol  # noqa: E402
from modules.spore_studio import save_pipeline as sp  # noqa: E402


def test_only_overlays_made_by_hand_have_a_look(env):
    sp.save_template(model("neon"))
    assert ol.available()[:2] == ["alerts", "chat"] and "neon" not in ol.available()
    assert ol.current("neon") == {} and ol.current("nothing") == {}
    assert {"FontColor", "MessageBG"} <= set(ol.current("chat")) and {"BackgroundColor", "Font"} <= set(ol.current("alerts"))


def test_own_values_are_all_accepted(env):
    for name in ("chat", "alerts"):
        assert ol.clean(name, ol.current(name)) == ol.current(name)


@pytest.mark.parametrize("key, value", [
    ("FontColor", "red; background: url(//x.example/a)"), ("FontColor", 5), ("MessageBG", "{{ config }}"), ("FontName", "../../secret.ttf"),
    ("MessageRadius", "8px"), ("UsernameTextShadow", "url(http://x.example)"), ("UsernameTextShadow", "0 0 1px red;}</style>"),
    ("MessageAnimation", "explode"), ("ShowBadges", False), ("Nonsense", "#fff"),
])
def test_values_the_settings_page_would_refuse_are_dropped(env, key, value):
    assert ol.clean("chat", {key: value, "FontColor2": 1}) == {}


def test_clean_survives_junk(env):
    assert ol.clean("chat", None) == {} and ol.clean("chat", ["x"]) == {} and ol.apply({"chat": 5, "nope": {"a": 1}}, "x") == [] and ol.history() == []


def test_apply_and_undo_in_turn(env):
    first = {n: ol.current(n) for n in ("chat", "alerts")}
    assert ol.apply({"chat": {"FontColor": "#111111"}, "alerts": {"TextColor": "#222222"}}, "One") == ["chat", "alerts"]
    ol.apply({"chat": {"FontColor": "#333333"}}, "Two")
    assert ol.current("chat")["FontColor"] == "#333333" and [h["title"] for h in ol.history()] == ["Two", "One"]
    assert ol.undo()["title"] == "Two" and ol.current("chat")["FontColor"] == "#111111"
    assert ol.undo()["title"] == "One" and {n: ol.current(n) for n in first} == first
    assert ol.undo() is None


def test_history_is_capped(env):
    for i in range(ol.HISTORY_MAX + 3):
        ol.apply({"chat": {"FontColor": f"#0000{i:02d}"}}, str(i))
    assert len(ol.history()) == ol.HISTORY_MAX


def test_nothing_changes_when_the_old_look_cant_be_kept(env, monkeypatch):
    before = ol.current("chat")
    monkeypatch.setattr(ol, "_keep", lambda items: False)
    with pytest.raises(OSError, match="nothing was changed"):
        ol.apply({"chat": {"FontColor": "#111111"}}, "x")
    assert ol.current("chat") == before


def test_a_failed_write_brings_everything_back(env, monkeypatch):
    before, real = ol.current("chat"), ol._write
    monkeypatch.setattr(ol, "_write", lambda n, v: False if n == "alerts" and v.get("TextColor") == "#222222" else real(n, v))
    with pytest.raises(OSError, match="alerts"):
        ol.apply({"chat": {"FontColor": "#111111"}, "alerts": {"TextColor": "#222222"}}, "x")
    assert ol.current("chat") == before and ol.history() == []
