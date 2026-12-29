# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Tests for modules/uiwindows/alert_rules_ui.py: the Rules and Voice settings dialogs."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(ROOT / "tests") not in sys.path:
    sys.path.insert(0, str(ROOT / "tests"))

import pytest  # noqa: E402
from nicegui import ui  # noqa: E402

from modules import alert_rules  # noqa: E402
from modules.uiwindows import alert_rules_ui as aui  # noqa: E402
from ui_sim import run_ui  # noqa: E402


@pytest.fixture
def store(monkeypatch):
    state = {"rules": alert_rules.AlertRules(), "saved": 0, "notes": []}
    monkeypatch.setattr(alert_rules, "get_rules", lambda: state["rules"])

    def save(rules):
        state["rules"], state["saved"] = rules, state["saved"] + 1
        return True

    monkeypatch.setattr(alert_rules, "save_rules", save)
    monkeypatch.setattr(aui, "notify", lambda *a, **kw: state["notes"].append((a, kw)))
    from modules import tts_edge

    async def offline():
        raise OSError("tests never call the voice service")

    monkeypatch.setattr(tts_edge, "list_voices", offline)
    return state


def _field(user, label, kind):
    return next(e for e in user.find(kind=kind).elements if getattr(e, "label", None) == label
                or e.props.get("label") == label)


def test_subscription_rules_cover_subs_and_resubs(store):
    def build():
        ui.label("host")

    async def check(user):
        with user.client:
            aui.open_type_rules_dialog("subs", "Subscriptions")
        await user.should_see("Rules for Subscriptions")
        _field(user, "Priority", ui.number).value = 3
        _field(user, "Minimum resub months", ui.number).value = 6
        _field(user, "Ignore these users", ui.textarea).value = "nightbot, \nstreamelements"
        user.find(kind=ui.button, content="Save").click()
        rules = store["rules"]
        assert rules.for_type("sub").priority == 3 and rules.for_type("resub").priority == 3
        assert rules.for_type("resub").min_months == 6 and rules.for_type("sub").min_months == 0
        assert rules.for_type("sub").ignore_users == ["nightbot", "streamelements"]
        assert store["notes"][-1][0][0] == "Subscriptions rules saved"

    run_ui(build, check)


def test_bits_rules_have_amount_and_anonymous(store):
    def build():
        ui.label("host")

    async def check(user):
        with user.client:
            aui.open_type_rules_dialog("bits", "Bits")
        _field(user, "Minimum bits", ui.number).value = 100
        next(s for s in user.find(kind=ui.switch).elements if s.text == "Skip anonymous").value = True
        user.find(kind=ui.button, content="Save").click()
        bits = store["rules"].for_type("bit")
        assert bits.min_amount == 100 and bits.skip_anonymous is True

    run_ui(build, check)


@pytest.mark.parametrize("engine, name", [("browser", "Samantha"), ("edge", "en-US-GuyNeural"), ("edge", "nl-NL-ColetteNeural")])
def test_voice_settings_open_with_the_saved_voice(store, monkeypatch, engine, name):
    async def no_voices(select):
        return None

    monkeypatch.setattr(aui, "_load_all_edge_voices", no_voices)
    monkeypatch.setattr(aui, "_load_browser_voices", no_voices)
    store["rules"].tts = alert_rules.TtsRules(engine=engine, voice=name)

    async def check(user):
        with user.client:
            aui.open_tts_dialog()
        assert _field(user, "Voice", ui.select).value == name
        user.find(kind=ui.button, content="Save").click()
        assert store["rules"].tts.voice == name and store["saved"] == 1

    run_ui(lambda: ui.label("host"), check)


def test_voice_settings_save(store, monkeypatch):
    def build():
        ui.label("host")

    async def check(user):
        with user.client:
            aui.open_tts_dialog()
        await user.should_see("Voice settings")
        toggle = user.find(kind=ui.toggle).elements.pop()
        toggle.value = "edge"
        _field(user, "Longest message (characters)", ui.number).value = 120
        _field(user, "Words not to say", ui.textarea).value = "heck, darn"
        user.find(kind=ui.button, content="Save").click()
        tts = store["rules"].tts
        assert tts.engine == "edge" and tts.voice in alert_rules.EDGE_VOICES
        assert tts.max_chars == 120 and tts.blocked_words == ["heck", "darn"]

    run_ui(build, check)
