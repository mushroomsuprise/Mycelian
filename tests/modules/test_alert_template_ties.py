# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Tests for modules/alert_template_ties.py: tied template overlays and the name-pairing carry-over."""

from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from modules import alert_template_ties as ties  # noqa: E402
from modules import path_utils  # noqa: E402
from modules import template_config_parser as tcp  # noqa: E402
from modules.alertutils import AlertObj  # noqa: E402


@pytest.fixture
def tpl_dir(tmp_path, monkeypatch):
    for name in ("boo game.html", "wheel.html", "alerts.html", "_partial.html", "notes.txt"):
        (tmp_path / name).write_text("x", encoding="utf-8")
    monkeypatch.setattr(path_utils, "get_template_path", lambda: str(tmp_path))
    monkeypatch.setattr(ties, "_warned_missing", set())
    return tmp_path


# ------------------------------------------------------------------ templates

def test_template_exists(tpl_dir):
    assert ties.template_exists("boo game") and ties.template_exists(" wheel ")
    for route in ("", None, "alerts", "_partial", "nope", "notes"):
        assert not ties.template_exists(route)


def test_template_choices(tpl_dir):
    assert ties.template_choices() == ["boo game", "wheel"]


def test_template_choices_missing_dir(monkeypatch, tmp_path):
    monkeypatch.setattr(path_utils, "get_template_path", lambda: str(tmp_path / "gone"))
    assert ties.template_choices() == []


# ------------------------------------------------------------------ ties

def test_tied_template_and_apply_tie(tpl_dir):
    alert = AlertObj(alert_name="Spin", tied_template="wheel")
    assert ties.tied_template(alert) == "wheel"
    assert ties.apply_tie(alert) == "wheel" and alert.hold_queue_only is True
    assert ties.tied_template({"tied_template": "boo game"}) == "boo game"


def test_untied_alert_is_left_alone(tpl_dir):
    alert = AlertObj(alert_name="Spin")
    assert ties.apply_tie(alert) == "" and alert.hold_queue_only is False
    assert ties.tied_template({}) == ""


def test_missing_template_warns_once(tpl_dir, caplog):
    alert = AlertObj(alert_name="Spin", tied_template="gone")
    with caplog.at_level("WARNING", logger=ties.logger.name):
        assert ties.apply_tie(alert) == ""
        assert ties.apply_tie(alert) == ""
    assert alert.hold_queue_only is False
    assert caplog.text.count("'Spin' is tied to the 'gone' overlay, which no longer exists") == 1


@pytest.mark.parametrize("fields,reason", [
    ({"gif_dir": "d", "gif_name": "g.gif"}, "has gif"),
    ({"gif_random": True, "gif_random_dir": "pics"}, "has random gif"),
    ({"single_audio_dir": "d", "single_audio_name": "s.mp3"}, "has audio"),
    ({"randomized": True}, "randomized audio"),
    ({"tts_enabled": True}, "tts"),
    ({"gif_dir": " ", "gif_name": "g.gif", "single_audio_dir": "d"}, ""),
    ({"gif_random": True, "gif_random_dir": ""}, ""),
    ({}, ""),
])
def test_entry_media_reason(fields, reason):
    assert ties.entry_media_reason(fields) == reason
    assert ties.entry_media_reason(AlertObj(**fields)) == reason


# ------------------------------------------------------------------ carry-over

class FakeManager:
    def __init__(self, entries=None):
        self.entries = dict(entries or {})
        self.saved = []
        self.fail_read = False
        self.fail_save = False

    def get_alerts_by_type(self, alert_type, include_ranges=True):
        assert (alert_type, include_ranges) == ("points", False)
        if self.fail_read:
            raise RuntimeError("db down")
        return {k: dict(v) if isinstance(v, dict) else v for k, v in self.entries.items()}

    def save_alert(self, alert_type, alert_id, alert_data, update_collection=True, quiet_db_notices=False):
        if self.fail_save:
            raise RuntimeError("write failed")
        self.saved.append((alert_type, alert_id, alert_data))
        self.entries[alert_id] = alert_data
        return True

    def get_display_name(self, alert_type, alert_id, alert_data):
        return f"Points: {alert_data.get('title')}"


@pytest.fixture
def named(tpl_dir, monkeypatch):
    """Template configs reward titles pair with by name: "Boo Game" -> boo game.html."""
    configs = {
        "boogame": ("boo game", {"elements": [{"id": "Queued", "value": True},
                                              {"id": "Duration", "value": 3000}]}),
        "wheel": ("wheel", {"elements": [{"id": "Queued", "value": False},
                                         {"id": "Duration", "value": 5000}]}),
        "deleted": ("deleted", {"elements": [{"id": "Queued", "value": True}]}),
    }
    monkeypatch.setattr(tcp, "_match_template_for_reward_title",
                        lambda title: configs.get(tcp.normalize_template_match_key(title)))
    return configs


def test_autofill_ties_once_per_entry(named, caplog):
    mgr = FakeManager({
        "r1": {"title": "Boo Game", "duration": 10},
        "r2": {"title": "Boo Game", "duration": 10, "single_audio_dir": "d", "single_audio_name": "a.mp3"},
        "r3": {"title": "Hydrate", "duration": 2},
        "r4": {"title": "Boo Game", "tied_template": ""},
        "r5": "not a dict",
        "r6": {"alert_name": "Wheel"},
        "r7": {"title": "Deleted"},
    })
    with caplog.at_level("WARNING", logger=ties.logger.name):
        assert ties.autofill_ties(mgr) == 2
    saved = {rid: data for _, rid, data in mgr.saved}
    assert set(saved) == {"r1", "r2", "r3", "r6", "r7"}
    assert saved["r1"]["tied_template"] == "boo game" and saved["r1"]["duration"] == 3.0
    # Its own sound: the main overlay keeps playing it.
    assert saved["r2"]["tied_template"] == "" and saved["r2"]["duration"] == 10
    assert saved["r3"] == {"title": "Hydrate", "duration": 2, "tied_template": ""}
    assert saved["r6"]["tied_template"] == "wheel" and saved["r6"]["duration"] == 5.0
    # The template file is gone, so there's nothing to tie to.
    assert saved["r7"]["tied_template"] == ""
    assert "'Boo Game' reward is now tied to the 'boo game' overlay" in caplog.text
    # Second start: every entry has the key, nothing changes.
    mgr.saved.clear()
    assert ties.autofill_ties(mgr) == 0 and mgr.saved == []


def test_autofill_ties_read_and_save_errors(named, caplog):
    mgr = FakeManager({"r1": {"title": "Boo Game"}})
    mgr.fail_read = True
    with caplog.at_level("WARNING", logger=ties.logger.name):
        assert ties.autofill_ties(mgr) == 0
        mgr.fail_read, mgr.fail_save = False, True
        assert ties.autofill_ties(mgr) == 1
    assert "Could not read point alerts" in caplog.text
    assert "Could not save the template tie for reward 'Boo Game': write failed" in caplog.text


def test_autofill_ties_default_manager(named, monkeypatch):
    from modules import alertutils

    mgr = FakeManager({"r1": {"title": "Boo Game"}})
    monkeypatch.setattr(alertutils, "alert_state_manager", mgr)
    assert ties.autofill_ties() == 1


def test_autofill_entry_for_queued_template(named, monkeypatch, caplog):
    monkeypatch.setattr(ties.time, "time", lambda: 123.0)
    mgr = FakeManager()
    with caplog.at_level("WARNING", logger=ties.logger.name):
        assert ties.autofill_entry_for_reward("rw1", "Boo Game", 300, manager=mgr) is True
    ((alert_type, rid, data),) = mgr.saved
    assert (alert_type, rid) == ("points", "rw1")
    assert data == {
        "alert_type": "points", "enable_alert": True, "complete_redemption": False,
        "duration": 3.0, "volume": 100, "tied_template": "boo game", "twitch_reward_id": "rw1",
        "point_cost": 300, "title": "Boo Game", "timestamp": 123.0, "alert_name": "Points: Boo Game",
    }
    assert "created an alert for the 'Boo Game' reward, tied to the 'boo game' overlay" in caplog.text


@pytest.mark.parametrize("reward_id,title", [
    ("", "Boo Game"),          # no reward id
    ("rw1", "Hydrate"),        # no template named after it
    ("rw1", "Wheel"),          # template not marked Queued
    ("rw1", "Deleted"),        # template file gone
])
def test_autofill_entry_skips(named, reward_id, title):
    mgr = FakeManager()
    assert ties.autofill_entry_for_reward(reward_id, title, manager=mgr) is False
    assert mgr.saved == []


def test_autofill_entry_save_error(named, caplog):
    mgr = FakeManager()
    mgr.fail_save = True
    with caplog.at_level("WARNING", logger=ties.logger.name):
        assert ties.autofill_entry_for_reward("rw1", "Boo Game", manager=mgr) is False
    assert "Could not create an alert for the 'Boo Game' reward" in caplog.text


def test_autofill_entry_save_refused(named):
    mgr = SimpleNamespace(save_alert=lambda *a, **kw: False, get_display_name=lambda *a: "x")
    assert ties.autofill_entry_for_reward("rw1", "Boo Game", manager=mgr) is False
