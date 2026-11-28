# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Tests for twitch._hype_train_timing: progress/goal/expiry sent to overlays."""

from __future__ import annotations

import sys
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from modules import twitch  # noqa: E402


def test_timing_fields_present_and_missing():
    when = datetime(2026, 11, 28, 20, 0, tzinfo=timezone.utc)
    out = twitch._hype_train_timing(SimpleNamespace(progress=300, goal=1500, expires_at=when))
    assert out == {"progress": 300, "goal": 1500, "expires_at": "2026-11-28T20:00:00+00:00"}
    assert twitch._hype_train_timing(SimpleNamespace()) == {}
    assert twitch._hype_train_timing(SimpleNamespace(progress="x", expires_at="2026-01-01")) == {"expires_at": "2026-01-01"}
