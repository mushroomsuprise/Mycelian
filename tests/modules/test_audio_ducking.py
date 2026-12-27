# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""audio_ducking: Spotify gets quieter during alerts and always comes back."""

from __future__ import annotations

import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pytest

from modules import audio_ducking as ad
from modules import database_manager


class FakeSpotify:
    def __init__(self, volume=60, playing=True):
        self.volume = volume
        self.reported = None  # an out-of-date volume, like the real API right after a change
        self.playing = playing
        self.device = True
        self.fail = False
        self.sets = []

    def get_current_playback(self):
        if not self.device:
            return None
        volume = self.volume if self.reported is None else self.reported
        return {"is_playing": self.playing, "device": {"volume_percent": volume, "supports_volume": True}}

    def control(self, op, value):
        assert op == "volume"
        if self.fail:
            return False, "no", {}
        self.volume = value
        self.sets.append(value)
        return True, "", {}


@pytest.fixture
def db(monkeypatch):
    docs = {}
    monkeypatch.setattr(database_manager, "get_data_checked", lambda path: (docs.get(path), True))

    def set_data(path, data):
        docs[path] = data
        return True

    monkeypatch.setattr(database_manager, "set_data", set_data)
    return docs


@pytest.fixture
def spotify():
    return FakeSpotify()


@pytest.fixture
def ducker(db, spotify, monkeypatch):
    monkeypatch.setattr(ad, "_SETTLE_S", 0.01)
    monkeypatch.setattr(ad, "_NEXT_ALERT_WAIT_S", 0.05)
    monkeypatch.setattr(ad, "_RECOVER_WAIT_S", 0.01)
    db[ad.DB_PATH] = {"enabled": True, "level": 30}
    d = ad.AudioDucker(client=lambda: spotify, waiting=lambda: False, muted=lambda: False)
    d.load()
    yield d
    d.close()


def wait_for(check, timeout=3.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if check():
            return True
        time.sleep(0.005)
    return False


def test_lowers_then_restores(ducker, spotify, db):
    ducker.alert_started()
    assert wait_for(lambda: spotify.volume == 18)
    assert db[ad.DB_PATH]["restore"] == {"original": 60, "ducked": 18}
    ducker.alert_finished()
    assert wait_for(lambda: db[ad.DB_PATH]["restore"] == {})
    assert spotify.volume == 60


def test_off_or_muted_alerts_change_nothing(db, spotify):
    off = ad.AudioDucker(client=lambda: spotify, waiting=lambda: False, muted=lambda: False)
    off.alert_started()
    off.alert_finished()
    db[ad.DB_PATH] = {"enabled": True}
    muted = ad.AudioDucker(client=lambda: spotify, waiting=lambda: False, muted=lambda: True)
    muted.alert_started()
    assert off._thread is None and muted._thread is None and spotify.sets == []


def test_your_own_volume_change_is_kept(ducker, spotify):
    ducker.duck()
    spotify.volume = 45
    assert ducker.restore() and spotify.volume == 45 and ducker._saved == {}


def test_short_alert_restores_even_when_spotify_reports_the_old_volume(ducker, spotify):
    ducker.duck()
    spotify.reported = 60
    assert ducker.restore() and spotify.volume == 60


def test_next_alert_right_after_a_restore_keeps_the_real_volume(ducker, spotify):
    ducker.duck()
    ducker.restore()
    spotify.reported = 18
    ducker.duck()
    assert ducker._saved == {"original": 60, "ducked": 18}


@pytest.mark.parametrize("change", [{"playing": False}, {"device": False}, {"volume": 0}, {"volume": 2}])
def test_nothing_to_lower(ducker, spotify, change):
    vars(spotify).update(change)
    assert not ducker.duck() and ducker._saved == {} and spotify.sets == []


def test_refused_volume_change_is_not_remembered(ducker, spotify, db):
    spotify.fail = True
    assert not ducker.duck() and db[ad.DB_PATH]["restore"] == {}


def test_stays_low_between_queued_alerts(ducker, spotify):
    ducker._waiting = lambda: True
    ducker.duck()
    ducker._queue.put("duck")
    assert ducker._next_alert_soon()
    ducker._queue.get_nowait()
    assert not ducker._next_alert_soon()  # it never came


def test_failed_restore_is_tried_again(ducker, spotify, db):
    ducker.alert_started()
    assert wait_for(lambda: spotify.volume == 18)
    spotify.device = False
    ducker.alert_finished()
    time.sleep(0.05)
    assert db[ad.DB_PATH]["restore"]
    spotify.device = True
    assert wait_for(lambda: spotify.volume == 60)


def test_recover_after_a_crash(db, spotify, monkeypatch):
    spotify.volume = 18
    db[ad.DB_PATH] = {"enabled": True, "level": 30, "restore": {"original": 60, "ducked": 18}}
    d = ad.AudioDucker(client=lambda: spotify, waiting=lambda: False, muted=lambda: False)
    d.recover()
    assert wait_for(lambda: spotify.volume == 60)
    d.close()


def test_close_restores_at_once_and_stops(ducker, spotify):
    ducker.duck()
    ducker.close()
    assert spotify.volume == 60
    ducker.alert_started()
    assert ducker._queue.qsize() <= 1


def test_turning_it_off_mid_alert_restores(ducker, spotify, db):
    ducker.alert_started()
    assert wait_for(lambda: spotify.volume == 18)
    assert ducker.save_settings(ad.DuckingSettings(False, 30))
    assert wait_for(lambda: spotify.volume == 60)
    assert db[ad.DB_PATH]["enabled"] is False


def test_settings_are_kept_in_range():
    make = ad.DuckingSettings.from_dict
    assert make(None) == ad.DuckingSettings(False, 30)
    assert make({"enabled": 1, "level": 500}).level == ad.MAX_LEVEL
    assert make({"level": "junk"}).level == 30


def test_alert_hooks_never_raise(monkeypatch):
    monkeypatch.setattr(ad, "get_audio_ducker", lambda: 1 / 0)
    ad.alert_started()
    ad.alert_finished()
