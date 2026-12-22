# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Hype Cup settings table (modules/spore_studio/hype_cup_fields.py): every prop once, a usable
default for its kind, words for Source Settings, and its sections in the order the editor shows them."""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from modules.spore_studio.hype_cup_fields import (  # noqa: E402
    EVENT_TITLES,
    EVENTS,
    HYPE_CUP_FIELDS,
    field_label,
    group_start,
)

KINDS = {"checkbox", "number", "text", "textarea", "select", "color"}


def test_every_prop_once_with_a_default_that_fits_its_kind():
    keys = [f[0] for f in HYPE_CUP_FIELDS]
    assert len(keys) == len(set(keys))
    for key, kind, default, *opts in HYPE_CUP_FIELDS:
        assert key.startswith("hc_") and kind in KINDS, key
        if kind == "checkbox":
            assert isinstance(default, bool), key
        elif kind == "number":
            assert isinstance(default, (int, float)) and not isinstance(default, bool), key
        elif kind == "select":
            assert opts and default in opts[0], key
        else:
            assert isinstance(default, str), key


def test_every_event_has_its_switch_and_a_section():
    keys = {f[0] for f in HYPE_CUP_FIELDS}
    for ev in EVENTS:
        assert f"hc_{ev}_on" in keys
        assert group_start(f"hc_{ev}_on") == EVENT_TITLES[ev]


def test_words_for_source_settings():
    for key, *_ in HYPE_CUP_FIELDS:
        label = field_label(key)
        assert label and label[0].isupper() and "_" not in label, key
    assert field_label("hc_sub_tiers").startswith("Tiers: tier")
    assert field_label("hc_tip_tiers").startswith("Amount tiers")
    assert field_label("hc_mods").startswith("Modifiers")


def test_sections_start_in_order_and_hold_their_new_settings():
    starts = [(f[0], group_start(f[0])) for f in HYPE_CUP_FIELDS if group_start(f[0])]
    names = [name for _key, name in starts]
    assert len(names) == len(set(names)), "each section starts once"
    order = [f[0] for f in HYPE_CUP_FIELDS]
    after = lambda key, section: order.index(key) > order.index(next(k for k, n in starts if n == section))  # noqa: E731
    assert after("hc_bounce_heavy", "Bounciness") and after("hc_smash_stamp", "Channel point actions")
    assert group_start("hc_bounce") == "Bounciness"
    assert group_start("hc_rewards") == "Channel point actions"
    assert group_start("hc_mods") == "Modifiers"


def test_rewards_and_modifiers_start_empty():
    defaults = {f[0]: f[2] for f in HYPE_CUP_FIELDS}
    assert defaults["hc_rewards"] == ""
    assert json.loads(defaults["hc_mods"]) == []
    assert defaults["hc_smash_stamp"] is True and defaults["hc_smash_text"] == "SMASHED BY {username}"
