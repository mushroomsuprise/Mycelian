# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Tests for modules/alert_rules.py and modules/tts_edge.py."""

from __future__ import annotations

import os
import random
import sys
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pytest  # noqa: E402

from modules import alert_rules as ar  # noqa: E402
from modules import path_utils, tts_edge  # noqa: E402


def alert(**kw):
    base = dict(alert_type="bit", username="ann", anonymous=False, is_test=False, is_replay=False,
                amt_cheered=0, resub_month=0)
    base.update(kw)
    return SimpleNamespace(**base)


@pytest.fixture
def assets(monkeypatch, tmp_path):
    monkeypatch.setattr(path_utils, "get_assets_path", lambda rel="": str(tmp_path / rel))
    return tmp_path


def test_round_trip_and_bad_data(monkeypatch):
    from modules import database_manager

    store = {}
    monkeypatch.setattr(database_manager, "set_data", lambda path, data: store.update({path: data}) or True)
    monkeypatch.setattr(database_manager, "get_data_checked", lambda path: (store.get(path), True))
    ar.clear_cache()
    rules = ar.get_rules()
    assert rules.types == {} and rules.tts.engine == "browser"
    rules.types["raid"] = ar.TypeRules(priority=3, ignore_users=["x"])
    rules.tts = ar.TtsRules(engine="edge", voice="en-US-GuyNeural", max_chars=40)
    assert ar.save_rules(rules)
    ar.clear_cache()
    again = ar.get_rules()
    assert again.for_type("raid").priority == 3 and again.tts.voice == "en-US-GuyNeural"
    junk = ar._from_dict({"types": {"bit": {"priority": 2, "bogus": 1}, "x": "nope"}, "tts": {"engine": "robot"}})
    assert junk.for_type("bit").priority == 2 and "x" not in junk.types and junk.tts.engine == "browser"
    ar.clear_cache()


def test_filter_reasons():
    rules = ar.AlertRules(types={
        "bit": ar.TypeRules(min_amount=100, skip_anonymous=True, ignore_users=["@NightBot"]),
        "resub": ar.TypeRules(min_months=6),
    })
    assert "below the minimum" in ar.filter_reason(alert(amt_cheered=99), rules)
    assert ar.filter_reason(alert(amt_cheered=100), rules) == ""
    assert "anonymous" in ar.filter_reason(alert(amt_cheered=500, anonymous=True), rules)
    assert "ignore list" in ar.filter_reason(alert(amt_cheered=500, username="nightbot"), rules)
    assert "6-month minimum" in ar.filter_reason(alert(alert_type="resub", resub_month=3), rules)
    assert ar.filter_reason(alert(alert_type="resub", resub_month=6), rules) == ""
    assert ar.filter_reason(alert(amt_cheered=1, is_test=True), rules) == ""
    assert ar.filter_reason(alert(amt_cheered=1, is_test=True, is_simulation=True), rules)  # the simulator follows the rules
    assert ar.filter_reason(alert(amt_cheered=1, is_replay=True), rules) == ""
    assert ar.filter_reason(alert(alert_type="follow"), rules) == ""


def test_priority_and_interrupt_defaults():
    rules = ar.AlertRules(types={"raid": ar.TypeRules(priority=4, interrupt=True)})
    assert ar.priority_of(alert(alert_type="raid"), rules) == 4 and ar.interrupts(alert(alert_type="raid"), rules)
    assert ar.priority_of(alert(alert_type="follow"), rules) == 0 and not ar.interrupts(alert(), rules)


def test_random_visual_picks_an_image_inside_assets(assets):
    folder = assets / "alerts" / "pool"
    folder.mkdir(parents=True)
    for name in ("a.gif", "b.png", "notes.txt", "c.webp"):
        (folder / name).write_bytes(b"x")
    assert ar.visual_files("assets/alerts/pool") == ["a.gif", "b.png", "c.webp"]
    data = {"gif_random": True, "gif_random_dir": "assets/alerts/pool/", "gif_dir": "assets/x", "gif_name": "fixed.gif"}
    assert ar.pick_random_visual(data, random.Random(1)) is True
    assert data["gif_dir"] == "assets/alerts/pool" and data["gif_name"] in {"a.gif", "b.png", "c.webp"}
    # Off, empty folder, or a folder outside the assets folder: the fixed image stays.
    for bad in ({"gif_random": False, "gif_random_dir": "assets/alerts/pool"},
                {"gif_random": True, "gif_random_dir": "assets/nothing"},
                {"gif_random": True, "gif_random_dir": "../../etc"}):
        bad.update(gif_name="fixed.gif")
        assert ar.pick_random_visual(bad) is False and bad["gif_name"] == "fixed.gif"


def test_tts_text_filters():
    rules = ar.AlertRules(tts=ar.TtsRules(min_amount=100, max_chars=20, blocked_words=["darn"]))
    base = {"tts_enabled": True, "alert_type": "bit", "amt_cheered": 500, "message": "Well   darn this is a long message"}
    assert ar.tts_text(base, rules) == "Well beep this is a"
    assert ar.tts_text(dict(base, amt_cheered=50), rules) == ""  # below the speaking minimum
    assert ar.tts_text(dict(base, tts_enabled=False), rules) == ""
    custom = dict(base, tts_source="custom_message", tts_custom_message="Darned good")
    assert ar.tts_text(custom, rules) == "Darned good"  # whole words only
    signs = ar.AlertRules(tts=ar.TtsRules(blocked_words=["a$$", "@home", "w.t.f"]))
    assert ar.tts_text(dict(base, message="what an A$$ at @home, w.t.f! bra$$ stays"), signs) == (
        "what an beep at beep, beep! bra$$ stays")


def test_prepare_tts_edge_and_fallback(monkeypatch):
    rules = ar.AlertRules(tts=ar.TtsRules(engine="edge", voice="en-US-GuyNeural"))
    data = {"tts_enabled": True, "alert_type": "follow", "message": "hello"}
    monkeypatch.setattr(tts_edge, "synthesize", lambda text, voice: f"assets/_tts_cache/{voice}.mp3")
    ar.prepare_tts(data, rules)
    assert data["tts_text"] == "hello" and data["tts_audio_url"] == "assets/_tts_cache/en-US-GuyNeural.mp3"

    def offline(text, voice):
        raise OSError("no internet")

    monkeypatch.setattr(tts_edge, "synthesize", offline)
    ar.prepare_tts(data, rules)
    assert data["tts_audio_url"] == "" and data["tts_text"] == "hello"  # browser voice speaks instead
    ar.prepare_tts(data, ar.AlertRules(tts=ar.TtsRules(voice="Samantha")))
    assert data["tts_voice"] == "Samantha" and data["tts_audio_url"] == ""


def test_edge_synthesize_caches_and_trims(assets, monkeypatch):
    calls = []

    async def fake_save(text, voice, path):
        calls.append(text)
        Path(path).write_bytes(b"mp3")

    monkeypatch.setattr(tts_edge, "_save", fake_save)
    first = tts_edge.synthesize("Hi there", "en-US-AriaNeural")
    assert first.startswith("assets/_tts_cache/") and first.endswith(".mp3")
    assert tts_edge.synthesize("Hi there", "en-US-AriaNeural") == first and calls == ["Hi there"]  # cached
    assert tts_edge.synthesize("", "x") == ""
    monkeypatch.setattr(tts_edge, "_CACHE_LIMIT", 2)
    for i in range(4):
        tts_edge.synthesize(f"line {i}", "v")
    assert len([n for n in os.listdir(assets / "_tts_cache") if n.endswith(".mp3")]) == 2

    async def empty_save(text, voice, path):
        Path(path).write_bytes(b"")

    monkeypatch.setattr(tts_edge, "_save", empty_save)
    with pytest.raises(RuntimeError):
        tts_edge.synthesize("silent", "v")
    assert not any(n.endswith(".part") for n in os.listdir(assets / "_tts_cache"))


def test_a_type_that_is_off_never_plays_but_tests_do():
    rules = ar.AlertRules(types={"raid": ar.TypeRules(enabled=False)})
    raid = SimpleNamespace(alert_type="raid", username="x")
    assert "turned off" in ar.filter_reason(raid, rules)
    assert ar.filter_reason(SimpleNamespace(alert_type="bit", username="x"), rules) == ""
    assert ar.filter_reason(SimpleNamespace(alert_type="raid", username="x", is_test=True), rules) == ""
    assert ar._from_dict({"types": {"raid": {"priority": 1}}}).for_type("raid").enabled  # saved before this existed
