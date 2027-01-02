# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""What overlays hear about the stream and OBS: each event once, and a state that is always right."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from modules import database_manager, obs_service, stream_state
from modules import stream_sessions as ss

T0 = 1_700_000_000.0


@pytest.fixture
def sent(monkeypatch):
    out = []
    monkeypatch.setattr(stream_state, "_obs", stream_state.ObsSide())
    monkeypatch.setattr(stream_state, "send_to_overlays", lambda e, p: out.append((e, p() if callable(p) else p)))
    return out


@pytest.fixture
def stream(sent, monkeypatch):
    """A StreamSessions wired like the app's, with a clock to turn."""
    saved = {"ok": True, "data": {}}
    monkeypatch.setattr(database_manager, "get_data_checked",
                        lambda path: (saved["data"] if path == ss.CURRENT_PATH else {}, saved["ok"]))
    monkeypatch.setattr(database_manager, "set_data", lambda *a: True)
    clock = SimpleNamespace(now=T0)
    sessions = ss.StreamSessions(lambda: clock.now)
    sessions.on_live.append(stream_state.live_changed)
    monkeypatch.setattr(ss, "_sessions", sessions)
    return SimpleNamespace(it=sessions, clock=clock, saved=saved)


def names(sent):
    return [e for e, _ in sent if e != "stream_state"]


def test_a_stream_starts_and_ends_once_with_two_platforms(stream, sent):
    s, clock = stream.it, stream.clock
    s.load()
    s.platform_live("twitch")
    s.platform_live("twitch")
    s.platform_live("kick")
    assert names(sent) == ["stream_platform_change", "stream_started", "stream_platform_change"]
    assert dict(sent)["stream_started"] == {"platform": "twitch", "platform_name": "Twitch"}
    assert stream_state.snapshot()["platforms"] == ["twitch", "kick"]
    clock.now += 3725
    sent.clear()
    s.platform_offline("twitch")
    assert names(sent) == ["stream_platform_change"] and stream_state.snapshot()["live"] is True
    s.platform_offline("kick")
    assert sent[-1] == ("stream_ended", {"platform": "kick", "platform_name": "Kick", "minutes": 62})
    assert stream_state.snapshot()["live"] is False and stream_state.snapshot()["started_at"] == 0


def test_the_state_is_sent_before_the_event(stream, sent):
    stream.it.load()
    stream.it.platform_live("twitch")
    assert sent[0][0] == "stream_state" and sent[0][1]["live"] is True and sent[0][1]["started_at"] == T0


def test_a_short_drop_is_not_a_new_stream(stream, sent):
    s, clock = stream.it, stream.clock
    s.load()
    s.platform_live("twitch")
    clock.now += 1800
    s.platform_offline("twitch")
    clock.now += 60
    sent.clear()
    s.platform_live("twitch")
    assert names(sent) == ["stream_platform_change"]
    assert stream_state.snapshot()["started_at"] == T0


@pytest.mark.parametrize("started,known,news", [(0, False, True), (T0 - 60, False, True), (T0 - 3600, False, False),
                                                (0, True, False)])
def test_a_stream_that_was_already_running_does_not_start_again(stream, sent, started, known, news):
    stream.it.load()
    stream.it.platform_live("twitch", started, known=known)
    assert ("stream_started" in names(sent)) is news
    assert stream_state.snapshot()["live"] is True


@pytest.mark.parametrize("saved,ok,news", [
    ({}, True, True),
    ({"started": T0 - 7200, "ended": 0, "last_seen": T0 - 30, "live": ["twitch"]}, True, False),
    ({}, False, True),
])
def test_live_before_the_running_stream_was_read(stream, sent, saved, ok, news):
    """Mycelian restarted in the middle of a stream: the saved stream decides, and it is told once."""
    stream.saved.update(data=saved, ok=ok)
    stream.it.platform_live("twitch")
    assert names(sent) == ["stream_platform_change"]
    stream.it.load()
    assert names(sent) == ["stream_platform_change"] + ["stream_started"] * news
    stream.it.load()
    assert names(sent).count("stream_started") == int(news)


def test_obs_events(sent):
    for event in ({"event_type": "obs_scene_changed", "scene_name": "Break", "previous_scene_name": "Game"},
                  {"event_type": "obs_record_state", "state": "starting"},
                  {"event_type": "obs_record_state", "state": "started"},
                  {"event_type": "obs_record_state", "state": "paused"},
                  {"event_type": "obs_record_state", "state": "stopped"},
                  {"event_type": "obs_input_mute", "input_name": "Mic", "input_muted": True},
                  {"event_type": "obs_scene_changed", "scene_name": ""}, {"event_type": "obs_other"}):
        stream_state.obs_event(event)
    assert [(e, p) for e, p in sent if e != "stream_state"] == [
        ("obs_scene_changed", {"scene": "Break", "previous_scene": "Game"}),
        ("obs_recording_started", {"recording": True}), ("obs_recording_stopped", {"recording": False}),
        ("obs_mute_changed", {"input": "Mic", "muted": True})]
    assert stream_state.snapshot()["obs"] == {"connected": True, "scene": "Break", "recording": False, "muted": {"Mic": True}}


def test_connecting_only_sends_the_state_and_only_when_it_changed(sent):
    snap = {"current_program_scene_name": "Game", "record_output_active": True}
    stream_state.obs_snapshot(snap, {"Mic": False})
    stream_state.obs_snapshot(snap, {"Mic": False})
    assert [e for e, _ in sent] == ["stream_state"]
    stream_state.obs_disconnected()
    stream_state.obs_disconnected()
    assert len(sent) == 2 and sent[-1][1]["obs"] == {"connected": False, "scene": "Game", "recording": True, "muted": {"Mic": False}}


def test_asking_reads_only_audio_sources_that_are_not_known(sent, monkeypatch):
    asked = []
    monkeypatch.setattr(obs_service, "obs_service", SimpleNamespace(enqueue_obs_request=lambda op, args: asked.append(op)))
    stream_state.answer({"inputs": ["Mic"]})
    assert asked == [], "without OBS nothing is asked"
    stream_state.obs_snapshot({}, {})
    stream_state.answer({"inputs": ["Mic", "", 5, None]})
    assert asked == ["__read_mutes__"] and stream_state.wanted_inputs() == ["Mic"]
    stream_state.obs_event({"event_type": "obs_input_mute", "input_name": "Mic", "input_muted": True})
    assert stream_state.answer({"inputs": ["Mic"]})["obs"]["muted"] == {"Mic": True} and len(asked) == 1
    for bad in (None, "x", {"inputs": "Mic"}, {"inputs": [f"s{i}" for i in range(500)]}):
        stream_state.answer(bad)
    assert len(stream_state.wanted_inputs()) <= stream_state.MAX_INPUTS
