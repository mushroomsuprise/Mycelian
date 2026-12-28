# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Tests for modules/spore_studio/single_block_overlay.py: the "Create overlay" buttons of bingo and splits."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
for _path in (str(ROOT), str(ROOT / "tests")):
    if _path not in sys.path:
        sys.path.insert(0, _path)

import pytest  # noqa: E402

from modules import bingo, livesplit_service, twitch_goals  # noqa: E402
from modules.spore_studio import save_pipeline  # noqa: E402
from modules.spore_studio import single_block_overlay as sbo  # noqa: E402
from modules.spore_studio.kit_blocks import KIT_FIELDS  # noqa: E402


@pytest.mark.parametrize("module", [bingo, livesplit_service])
def test_ready_made_overlays_hold_one_known_block(module):
    model = module.overlay_model("My overlay")
    assert model["template_name"] == "My overlay"
    assert model["alert_system"] == "instant" and model["queued"] is False  # always on screen, never waits for alerts
    (block,) = model["elements"]
    assert block["type"] in KIT_FIELDS
    assert {row[0]: row[2] for row in KIT_FIELDS[block["type"]]}.items() <= block["props"].items()
    assert set(block["source_settings_expose"]) == set(block["props"])  # every setting shows in Source Settings
    assert all(block["source_settings_expose"].values())


def test_block_fills_the_page_with_an_even_margin():
    block_type = next(iter(KIT_FIELDS))
    model = sbo.single_block_model("x", block_id="b1", block_type=block_type, category="c", width=300, height=200, border_radius=7)
    (block,) = model["elements"]
    assert model["design"] == {"width": 300, "height": 200}
    assert block["position"] == {"x": 10, "y": 10} and block["size"] == {"w": 280, "h": 180}
    assert block["id"] == "b1" and block["category"] == "c" and block["props"]["border_radius"] == 7


@pytest.fixture
def saved(monkeypatch):
    models = []
    monkeypatch.setattr(twitch_goals, "free_template_name", lambda base: f"{base}_2")
    monkeypatch.setattr(save_pipeline, "save_template", models.append)
    return models


def test_overlay_is_saved_under_a_free_name(saved):
    assert sbo.create_overlay("bingo", lambda name: {"template_name": name}, "bingo") == (True, "bingo_2")
    assert saved == [{"template_name": "bingo_2"}]


@pytest.mark.parametrize("error, text", [(OSError("disk full"), "disk full"), (ValueError(), "ValueError")])
def test_a_failed_save_gives_a_reason(saved, monkeypatch, error, text):
    def refuse(_model):
        raise error

    monkeypatch.setattr(save_pipeline, "save_template", refuse)
    assert sbo.create_overlay("bingo", lambda name: {}, "bingo") == (False, text)
