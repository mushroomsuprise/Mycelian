# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Tests for modules/alert_processor.py: queue helpers, process_alert handshake, queue loop, init/cleanup.

The overlay server (web_engine) is replaced by a fake; no threads or sockets are started.
"""

from __future__ import annotations

import sys
from collections import deque
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from modules import alert_playback_session as aps  # noqa: E402
from modules import alert_processor as ap  # noqa: E402
from modules import alertutils, template_config_parser as tcp  # noqa: E402
from modules.alertutils import AlertObj  # noqa: E402


class FakeEngine:
    """Stands in for the web_engine module (module-level functions + flags)."""

    def __init__(self):
        self.ALERTS_PAUSED = False
        self.ALERT_PLAYING = False
        self.web_engine_instance = None
        self.calls = []
        self.seq = 0
        self.broadcast_error = None

    def broadcast_alert_queue_state(self):
        self.calls.append(("broadcast",))
        if self.broadcast_error:
            raise self.broadcast_error

    def assign_next_alert_queue_seq(self):
        self.seq += 1
        return self.seq

    def begin_alert_playback_session(self, seq, holders, duration, delay):
        self.calls.append(("begin", seq, tuple(holders), duration, delay))
        aps.begin_session(seq, holders, duration, delay)

    def set_alert_playing(self, value):
        self.calls.append(("playing", value))
        self.ALERT_PLAYING = value

    def abort_alert_playback(self, reason):
        self.calls.append(("abort", reason))
        aps.abort_session(reason)
        self.ALERT_PLAYING = False

    def emit_alert_skip(self, seq, alert_id, why):
        self.calls.append(("skip", seq, alert_id, why))

    def _apply_playback_session_finished(self, flag):
        self.calls.append(("finished", flag))
        self.ALERT_PLAYING = False

    def set_alerts_paused(self, value):
        self.calls.append(("paused", value))
        self.ALERTS_PAUSED = value

    def names(self):
        return [c[0] for c in self.calls]


class FakeOverlay:
    def __init__(self, ok=True, on_emit=None):
        self.ok = ok
        self.on_emit = on_emit
        self.emitted = []

    def next_alert(self, data):
        self.emitted.append(data)
        if self.on_emit:
            self.on_emit(data)
        return self.ok


@pytest.fixture
def eng(monkeypatch):
    fake = FakeEngine()
    monkeypatch.setattr(ap, "web_engine", fake)
    monkeypatch.setattr(ap, "web_engine_instance", None)
    monkeypatch.setattr(ap, "ALERT_QUEUE", deque())
    monkeypatch.setattr(ap, "_current_alert", None)
    monkeypatch.setattr(ap, "_queue_error_state", {"streak": 0, "last_notified": None, "escalated": False})
    monkeypatch.setattr(ap, "is_shutdown_in_progress", lambda: False)
    monkeypatch.setattr(aps, "_current_session", None)
    monkeypatch.setattr(tcp, "delay_between_alerts_seconds", lambda: 0.0)
    # Default alert rules (no filters, equal priority) unless a test sets some.
    from modules import alert_rules

    fake.rules = alert_rules.AlertRules()
    monkeypatch.setattr(alert_rules, "get_rules", lambda: fake.rules)
    notices = []
    monkeypatch.setattr(ap, "notify", lambda *a, **k: notices.append(("notify", a, k)))
    monkeypatch.setattr(ap, "notify_critical", lambda *a, **k: notices.append(("critical", a, k)))
    fake.notices = notices
    wake, complete = ap._ALERT_WAKE, ap._ALERT_COMPLETE
    wake.clear()
    complete.clear()
    yield fake
    wake.clear()
    complete.clear()


def _alert(aid="A1", **kw):
    a = AlertObj(alert_id=aid, alert_type=kw.pop("alert_type", "follow"), username=kw.pop("username", "Ann"))
    for k, v in kw.items():
        setattr(a, k, v)
    return a


# ------------------------------------------------------------------ _LazyWebEngine

def test_lazy_web_engine_loads_real_module_once():
    from modules import web_engine as real

    lazy = ap._LazyWebEngine()
    assert object.__getattribute__(lazy, "_mod") is None
    assert lazy._load() is real
    assert object.__getattribute__(lazy, "_mod") is real
    assert lazy.set_alerts_paused is real.set_alerts_paused


def test_lazy_web_engine_get_and_set_forward():
    target = SimpleNamespace(x=1)
    lazy = ap._LazyWebEngine()
    object.__setattr__(lazy, "_mod", target)
    assert lazy.x == 1
    lazy.y = 5
    assert target.y == 5


# ------------------------------------------------------------------ wake / wait / notify

def test_wake_and_wait_idle():
    ap._ALERT_WAKE.clear()
    ap.wake_alert_queue()
    ap.wait_for_alert_queue(playing=False, paused=False)  # returns immediately (set)
    assert not ap._ALERT_WAKE.is_set()


@pytest.mark.parametrize("playing,paused,timeout", [(False, True, 0.5), (True, False, 0.2)])
def test_wait_uses_timeouts(monkeypatch, playing, paused, timeout):
    seen = []
    fake = SimpleNamespace(wait=lambda timeout=None: seen.append(timeout), clear=lambda: seen.append("clear"))
    monkeypatch.setattr(ap, "_ALERT_WAKE", fake)
    ap.wait_for_alert_queue(playing=playing, paused=paused)
    assert seen == [timeout, "clear"]


def test_notify_alert_playing():
    ap._ALERT_COMPLETE.set()
    ap.notify_alert_playing(True)
    assert not ap._ALERT_COMPLETE.is_set() and ap._ALERT_WAKE.is_set()
    ap._ALERT_WAKE.clear()
    ap.notify_alert_playing(False)
    assert ap._ALERT_COMPLETE.is_set() and ap._ALERT_WAKE.is_set()


# ------------------------------------------------------------------ queue helpers

def test_broadcast_swallows_errors(eng):
    eng.broadcast_error = RuntimeError("socket")
    ap._broadcast_queue_state()
    assert eng.names() == ["broadcast"]


def test_enqueue_snapshot_and_remove(eng):
    a, b = _alert("A"), _alert("B")
    ap.enqueue_alert(a)
    ap.enqueue_alert(b)
    assert ap._ALERT_WAKE.is_set()
    snap = ap.snapshot_alert_queue()
    assert snap == [a, b] and snap is not ap.ALERT_QUEUE
    assert ap.remove_queued_alert(a) is True
    assert ap.remove_queued_alert(a) is False
    assert ap.snapshot_alert_queue() == [b]
    assert eng.names().count("broadcast") == 3


@pytest.mark.parametrize("kind", ["sub_upgrade", "pay_it_forward", "bits_badge", "charity_donation", "modiversary"])
def test_events_without_an_alert_never_enter_the_queue(eng, kind):
    ap.enqueue_alert(_alert("A", alert_type=kind))
    assert ap.snapshot_alert_queue() == [] and eng.calls == []


def test_the_timer_starts_over_with_an_alert_that_was_sent_again(eng, monkeypatch):
    monkeypatch.setattr(ap, "_current_alert", {"queue_seq": 4, "started_at_ms": 1})
    ap.note_current_alert_restarted(3)
    assert ap._current_alert["started_at_ms"] == 1 and eng.calls == []
    ap.note_current_alert_restarted(4)
    assert ap._current_alert["started_at_ms"] > 1 and eng.names() == ["broadcast"]


def test_play_order_snapshot(eng):
    a = _alert("A")
    s = _alert("S", stackable=True)
    k = _alert("K", skip_alert=True)
    b = _alert("B")
    for x in (a, s, k, b):
        ap.ALERT_QUEUE.append(x)
    assert ap.play_order_snapshot() == [s, a, b]


def test_remove_queued_alert_by_id(eng):
    a, b = _alert("A"), _alert("B")
    ap.ALERT_QUEUE.extend([a, b])
    assert ap.remove_queued_alert_by_id("") is None
    assert ap.remove_queued_alert_by_id(None) is None
    assert ap.remove_queued_alert_by_id("zzz") is None
    assert eng.calls == []
    assert ap.remove_queued_alert_by_id(" B ") is b
    assert list(ap.ALERT_QUEUE) == [a]
    assert eng.names() == ["broadcast"]


def test_current_alert_info_copy(eng):
    assert ap.current_alert_info() is None
    ap._set_current_alert({"a": 1})
    info = ap.current_alert_info()
    info["a"] = 2
    assert ap.current_alert_info() == {"a": 1}
    ap._set_current_alert({})
    assert ap.current_alert_info() is None


def test_note_current_alert_duration(eng):
    assert ap.note_current_alert_duration(1, "abc") is False
    assert ap.note_current_alert_duration(1, 0) is False
    assert ap.note_current_alert_duration(1, 3_600_001) is False
    assert ap.note_current_alert_duration(1, 1000) is False  # nothing playing
    ap._set_current_alert({"queue_seq": 1, "duration_ms": None})
    assert ap.note_current_alert_duration(2, 1000) is False  # other seq
    assert ap.note_current_alert_duration(1, 1500.4) is True
    assert ap.current_alert_info()["duration_ms"] == 1500
    assert ap.note_current_alert_duration(1, 1200) is False  # keeps the longest
    assert ap.note_current_alert_duration(1, 2000) is True
    assert ap.current_alert_info()["overlay_duration_ms"] == 2000
    assert eng.names().count("broadcast") == 2


@pytest.mark.parametrize("duration,expected", [(0, None), (None, None), ("x", None), (-1, None),
                                               (2.5, 2500), ("1.0004", 1000)])
def test_alert_duration_ms(duration, expected):
    assert ap._alert_duration_ms(SimpleNamespace(duration=duration)) == expected


def test_overlay_engine_prefers_module_singleton(eng, monkeypatch):
    assert ap._overlay_engine() is None
    local = object()
    monkeypatch.setattr(ap, "web_engine_instance", local)
    assert ap._overlay_engine() is local
    canonical = object()
    eng.web_engine_instance = canonical
    assert ap._overlay_engine() is canonical


@pytest.mark.parametrize("alert,label", [
    (SimpleNamespace(alert_type="gift_sub", username="Bo"), "gift sub alert from Bo"),
    (SimpleNamespace(alert_type="", username=""), "an alert"),
    (SimpleNamespace(), "an alert"),
    (SimpleNamespace(alert_type="raid", username="  "), "raid alert"),
])
def test_alert_label(alert, label):
    assert ap._alert_label(alert) == label


def test_notify_alert_dropped(eng):
    ap._notify_alert_dropped(_alert("X", alert_type="raid", username="Cy"), "no_engine")
    kind, args, kwargs = eng.notices[0]
    assert kind == "notify"
    assert "raid alert from Cy was skipped" in args[0]
    assert kwargs["details"] == "reason=no_engine alert_id=X"
    assert kwargs["dedupe_key"] == "alert:dropped"


# ------------------------------------------------------------------ missing alert audio

def _audio_env(monkeypatch, existing):
    notes = []
    monkeypatch.setattr(ap, "web_engine", SimpleNamespace(
        _resolved_assets_file=lambda rel: f"/assets/{rel}" if rel in existing else None))
    monkeypatch.setattr(ap, "notify", lambda message, **kw: notes.append(dict(kw, message=message)))
    return notes


def test_drop_missing_alert_audio(monkeypatch):
    notes = _audio_env(monkeypatch, existing=set())
    data = {"alert_name": "Donation", "single_audio_dir": "donations\\", "single_audio_name": "donation.mp3"}
    ap._drop_missing_alert_audio(data)
    assert data["single_audio_dir"] == "" and data["single_audio_name"] == ""
    assert notes[0]["dedupe_key"] == "alerts:audio_missing:donations/donation.mp3"
    assert "Donation" in notes[0]["message"]


def test_drop_missing_alert_audio_saved_assets_prefix(monkeypatch):
    # Alert Settings saves folders as "assets/alerts/...": the overlay plays them through
    # the /assets route, so the file lives at alerts/... inside the assets folder.
    notes = _audio_env(monkeypatch, existing={"alerts/points/TidusLaugh.mp3"})
    for audio_dir in ("assets/alerts/points", "assets\\alerts\\points\\", "Assets/alerts/points"):
        data = {"single_audio_dir": audio_dir, "single_audio_name": "TidusLaugh.mp3"}
        ap._drop_missing_alert_audio(data)
        assert data == {"single_audio_dir": audio_dir, "single_audio_name": "TidusLaugh.mp3"}
    assert notes == []
    # Really missing: still cleared and reported, with the path as the user saved it.
    data = {"alert_name": "Points", "single_audio_dir": "assets/alerts/points", "single_audio_name": "gone.mp3"}
    ap._drop_missing_alert_audio(data)
    assert data["single_audio_dir"] == "" and data["single_audio_name"] == ""
    assert notes[0]["dedupe_key"] == "alerts:audio_missing:assets/alerts/points/gone.mp3"


@pytest.mark.parametrize("audio_dir,audio_name", [
    ("donations", "donation.mp3"),           # present
    ("", "donation.mp3"),                     # no audio configured
    ("https://cdn.example", "a.mp3"),         # URL, not an asset
    ("C:/sounds", "a.mp3"),                   # absolute path, not an asset
])
def test_drop_missing_alert_audio_leaves_others_alone(monkeypatch, audio_dir, audio_name):
    notes = _audio_env(monkeypatch, existing={"donations/donation.mp3"})
    data = {"single_audio_dir": audio_dir, "single_audio_name": audio_name}
    ap._drop_missing_alert_audio(data)
    assert data == {"single_audio_dir": audio_dir, "single_audio_name": audio_name} and notes == []


# ------------------------------------------------------------------ process_alert

def test_process_alert_no_engine(eng):
    ap.process_alert(_alert("N"))
    assert ("abort", "no_engine") in eng.calls
    assert eng.notices[0][2]["dedupe_key"] == "alert:dropped"
    assert ap.current_alert_info() is None
    assert eng.calls[-1] == ("broadcast",)


def test_process_alert_emit_failed(eng):
    eng.web_engine_instance = FakeOverlay(ok=False)
    ap.process_alert(_alert("E"))
    assert ("playing", True) in eng.calls and ("abort", "emit_failed") in eng.calls
    assert "reason=emit_failed" in eng.notices[0][2]["details"]


def test_process_alert_hype_train_level_carries_level_and_total(eng):
    overlay = eng.web_engine_instance = FakeOverlay(ok=False)
    ap.process_alert(_alert("H", alert_type="hype_train_level", hype_train_level=3, hype_train_total=4200))
    assert (overlay.emitted[0]["level"], overlay.emitted[0]["total"]) == (3, 4200)
    ap.process_alert(_alert("F"))
    assert "level" not in overlay.emitted[1]


def test_process_alert_sends_the_names_rules_use(eng):
    overlay = eng.web_engine_instance = FakeOverlay(ok=False)
    ap.process_alert(_alert("T", alert_type="donation", donation_amount=5.0, currency="USD"))
    ap.process_alert(_alert("R", alert_type="resub", resub_month=12))
    assert overlay.emitted[0]["amount"] == 5.0 and overlay.emitted[1]["cumulative_months"] == 12


def test_process_alert_all_holders_complete(eng, monkeypatch):
    infos = []

    def on_emit(data):
        infos.append(ap.current_alert_info())
        s = aps.get_session()
        s.note_complete("sid1", "alerts")

    overlay = FakeOverlay(on_emit=on_emit)
    eng.web_engine_instance = overlay
    monkeypatch.setattr(ap.time, "time", lambda: 10.0)
    a = _alert("OK", duration=2, is_replay=True)
    ap.process_alert(a)
    data = overlay.emitted[0]
    assert data["queue_seq"] == 1 and data["queue_holders"] == ["alerts"]
    assert data["alert_id"] == "OK"
    assert not hasattr(a, "queue_seq")  # the AlertObj itself is unchanged
    begin = [c for c in eng.calls if c[0] == "begin"][0]
    assert begin == ("begin", 1, ("alerts",), 2.0, 0.0)
    info = infos[0]
    assert info == {"alert_id": "OK", "type": "follow", "username": "Ann", "started_at_ms": 10000,
                    "duration_ms": 2000, "queue_seq": 1, "is_replay": True}
    # session finished during emit -> set_alert_playing(False), no wait loop
    assert eng.calls.count(("playing", False)) == 1
    assert ("finished", True) not in eng.calls
    assert ap.current_alert_info() is None


def test_process_alert_skip_before_emit_resends_skip(eng):
    def on_emit(data):
        aps.get_session().force_finish("skip")

    eng.web_engine_instance = FakeOverlay(on_emit=on_emit)
    ap.process_alert(_alert("SK"))
    assert ("skip", 1, "SK", "late") in eng.calls


def test_process_alert_session_replaced_during_emit(eng):
    def on_emit(data):
        aps.begin_session(99, ["alerts"], 1)

    eng.web_engine_instance = FakeOverlay(on_emit=on_emit)
    ap.process_alert(_alert("R"))
    assert ("playing", False) in eng.calls
    assert not any(c[0] == "skip" for c in eng.calls)


def test_process_alert_waits_until_tick_finishes(eng, monkeypatch):
    eng.web_engine_instance = FakeOverlay()
    waits = []

    def fake_wait(timeout=None):
        waits.append(timeout)
        if len(waits) == 2:
            # The holder reports done; the next tick() notices and finishes the session.
            session = aps.get_session()
            session.required_sids.add("sid")
            session.completed_sids.add("sid")
        return False

    monkeypatch.setattr(ap, "_ALERT_COMPLETE", SimpleNamespace(wait=fake_wait, set=lambda: None,
                                                               clear=lambda: None))
    ap.process_alert(_alert("W"))
    assert waits == [0.2, 0.2]
    assert ("finished", True) in eng.calls


@pytest.mark.parametrize("reason", ["absolute_timeout", "no_ack_fallback"])
def test_process_alert_fallback_reasons_logged(eng, monkeypatch, caplog, reason):
    eng.web_engine_instance = FakeOverlay()

    def fake_tick(self, now=None):
        self.finished = True
        self.finish_reason = reason
        return True

    monkeypatch.setattr(aps.AlertPlaybackSession, "tick", fake_tick)
    with caplog.at_level("WARNING", logger=ap.logger.name):
        ap.process_alert(_alert("T"))
    assert f"finished via {reason}" in caplog.text
    assert ("finished", True) in eng.calls


def test_process_alert_shutdown_aborts_wait(eng, monkeypatch):
    eng.web_engine_instance = FakeOverlay()
    monkeypatch.setattr(ap, "is_shutdown_in_progress", lambda: True)
    ap.process_alert(_alert("S"))
    assert ("abort", "shutdown") in eng.calls


def test_process_alert_session_superseded_while_waiting(eng, monkeypatch):
    eng.web_engine_instance = FakeOverlay()

    def fake_wait(timeout=None):
        aps.reset_session_for_tests()

    monkeypatch.setattr(ap, "_ALERT_COMPLETE", SimpleNamespace(wait=fake_wait))
    ap.process_alert(_alert("S2"))
    assert eng.calls.count(("playing", False)) == 1
    assert eng.ALERT_PLAYING is False


def test_process_alert_exception_notifies(eng):
    def boom():
        raise RuntimeError("seq fail")

    eng.assign_next_alert_queue_seq = boom
    ap.process_alert(_alert("X", alert_type="sub"))
    assert ("abort", "process_failed") in eng.calls
    kind, args, kwargs = eng.notices[0]
    assert "sub alert from Ann couldn't play" in args[0]
    assert kwargs["details"] == "RuntimeError: seq fail"
    assert kwargs["dedupe_key"] == "alert:process_failed"


# ------------------------------------------------------------------ tied template overlays

@pytest.fixture
def tied(monkeypatch):
    from modules import alert_template_ties as ties

    monkeypatch.setattr(ties, "template_exists", lambda route: route == "wheel")
    monkeypatch.setattr(ties, "_warned_missing", set())
    return ties


def _run_point(eng, alert, before_finish=None, reason="done"):
    def on_emit(_data):
        session = aps.get_session()
        if before_finish is not None:
            before_finish(session)
        session.force_finish(reason)

    overlay = FakeOverlay(on_emit=on_emit)
    eng.web_engine_instance = overlay
    ap.process_alert(alert)
    return overlay.emitted[0]


def test_tied_alert_holds_for_its_own_duration(eng, tied):
    data = _run_point(eng, _alert("P", alert_type="point", alert_name="Spin", duration=4,
                                  tied_template="wheel", single_audio_dir="d", single_audio_name="a.mp3"))
    assert data["hold_queue_only"] is True and data["duration"] == 4
    assert data["tied_template"] == "wheel"
    assert data["queue_holders"] == ["alerts", "wheel"]


def test_tie_works_for_any_alert_type(eng, tied):
    data = _run_point(eng, _alert("S", alert_type="sub", duration=2, tied_template="wheel"))
    assert data["hold_queue_only"] is True and data["queue_holders"] == ["alerts", "wheel"]


def test_untied_point_alert_plays_in_main_overlay(eng, tied):
    data = _run_point(eng, _alert("P", alert_type="point", alert_name="wheel", duration=3))
    assert data["hold_queue_only"] is False and data["duration"] == 3
    assert data["queue_holders"] == ["alerts"]


def test_tie_to_missing_template_plays_in_main_overlay(eng, tied, caplog):
    with caplog.at_level("WARNING", logger=tied.logger.name):
        data = _run_point(eng, _alert("P", alert_type="point", alert_name="Spin", duration=3,
                                      tied_template="gone"))
        _run_point(eng, _alert("P2", alert_type="point", alert_name="Spin", duration=3,
                               tied_template="gone"))
    assert data["hold_queue_only"] is False and data["queue_holders"] == ["alerts"]
    assert caplog.text.count("tied to the 'gone' overlay, which no longer exists") == 1


def _age(seconds):
    def shift(session):
        session.started_at -= seconds
    return shift


def test_quick_alert_logs_nothing(eng, tied, caplog):
    with caplog.at_level("INFO", logger=ap.logger.name):
        _run_point(eng, _alert("P", alert_type="point", alert_name="Spin", duration=3,
                               tied_template="wheel"), before_finish=_age(2.0))
    assert "held the queue" not in caplog.text


def test_slow_alert_warns(eng, tied, caplog):
    with caplog.at_level("WARNING", logger=ap.logger.name):
        _run_point(eng, _alert("P", alert_type="point", alert_name="Spin", duration=3,
                               tied_template="wheel"), before_finish=_age(12.0))
    assert "held the queue 12." in caplog.text
    assert "expected about 3." in caplog.text
    assert "(done, tied to 'wheel')" in caplog.text


def test_an_alert_that_started_over_is_not_reported_as_slow(eng, caplog):
    session = aps.begin_session(1, ["alerts"], 3.0, 0.0)
    session.started_at -= 30
    with caplog.at_level("WARNING", logger=ap.logger.name):
        session.resends = 1
        ap._log_queue_hold(_alert("P"), session, 1)
        assert "held the queue" not in caplog.text
        session.resends = 0
        ap._log_queue_hold(_alert("P"), session, 1)
    assert "held the queue" in caplog.text


def test_skipped_slow_alert_is_not_reported(eng, tied, caplog):
    with caplog.at_level("WARNING", logger=ap.logger.name):
        _run_point(eng, _alert("P", alert_type="point", duration=3), before_finish=_age(30.0),
                   reason="skip")
    assert "held the queue" not in caplog.text


# ------------------------------------------------------------------ queue error notices

def test_note_queue_error_cooldown_blocks_second_streak(eng, monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(ap.time, "monotonic", lambda: now[0])
    ap._note_queue_error(RuntimeError("a"))
    ap._note_queue_ok()
    now[0] += 10
    ap._note_queue_error(RuntimeError("b"))
    assert len(eng.notices) == 1
    ap._note_queue_ok()
    now[0] += ap._QUEUE_ERROR_NOTIFY_COOLDOWN_SEC
    ap._note_queue_error(RuntimeError("c"))
    assert len(eng.notices) == 2
    assert eng.notices[-1][2]["details"] == "RuntimeError: c"


def test_note_queue_error_escalates_once(eng, monkeypatch):
    monkeypatch.setattr(ap, "_QUEUE_ERROR_ESCALATE_AFTER", 3)
    for _ in range(5):
        ap._note_queue_error(ValueError("stuck"))
    kinds = [n[0] for n in eng.notices]
    assert kinds == ["notify", "critical"]
    assert eng.notices[1][2]["dedupe_key"] == "alert:queue_stuck"
    assert ap._queue_error_state["escalated"] is True


def test_note_queue_ok_noop_without_streak(eng):
    ap._queue_error_state["escalated"] = True
    ap._note_queue_ok()
    assert ap._queue_error_state["escalated"] is True


# ------------------------------------------------------------------ alert_queue loop

class LoopDriver:
    """Lets alert_queue run a fixed number of passes, then reports shutdown."""

    def __init__(self, monkeypatch, passes, on_wait=None):
        self.passes = passes
        self.checks = 0
        self.waits = []
        self.on_wait = on_wait
        monkeypatch.setattr(ap, "is_shutdown_in_progress", self.shutdown)
        monkeypatch.setattr(ap, "wait_for_alert_queue", self.wait)
        self.sleeps = []
        monkeypatch.setattr(ap.time, "sleep", lambda s: self.sleeps.append(s))

    def shutdown(self):
        self.checks += 1
        return self.checks > self.passes

    def wait(self, *, playing, paused):
        self.waits.append((playing, paused))
        if self.on_wait:
            self.on_wait(len(self.waits))


def test_alert_queue_stops_on_shutdown(eng, monkeypatch):
    LoopDriver(monkeypatch, 0)
    ap.alert_queue()
    assert ap.alert_queue_active is False


def test_alert_queue_paused_then_resumed(eng, monkeypatch):
    def on_wait(n):
        if n == 2:
            eng.ALERTS_PAUSED = False

    eng.ALERTS_PAUSED = True
    drv = LoopDriver(monkeypatch, 3, on_wait)
    ap.alert_queue()
    assert drv.waits == [(False, True), (False, True), (False, False)]


def test_alert_queue_plays_skips_and_stackables(eng, monkeypatch):
    played = []
    monkeypatch.setattr(ap, "process_alert", lambda a: played.append(a.alert_id))
    skip = _alert("SKIP", skip_alert=True)
    normal = _alert("N1")
    stack = _alert("ST", stackable=True)
    normal2 = _alert("N2")
    ap.ALERT_QUEUE.extend([skip, normal, stack, normal2])
    drv = LoopDriver(monkeypatch, 3)
    ap.alert_queue()
    assert played == ["ST", "N1", "N2"]
    assert list(ap.ALERT_QUEUE) == []
    # pass 3: empty, nothing stacked/playing -> idle wait
    assert drv.waits == [(False, False)]


@pytest.mark.parametrize("stackable", [True, False])
def test_pausing_during_an_alert_holds_back_everything_after_it(eng, monkeypatch, stackable):
    played = []

    def play(alert):
        played.append(alert.alert_id)
        eng.ALERTS_PAUSED = True

    monkeypatch.setattr(ap, "process_alert", play)
    second = _alert("SECOND", stackable=stackable)
    ap.ALERT_QUEUE.extend([_alert("FIRST", stackable=True), second])
    drv = LoopDriver(monkeypatch, 3)
    ap.alert_queue()
    assert played == ["FIRST"]
    assert list(ap.ALERT_QUEUE) == [second]
    assert drv.waits == [(False, True), (False, True)]


def test_alert_queue_stackable_already_removed(eng, monkeypatch):
    played = []
    monkeypatch.setattr(ap, "process_alert", lambda a: played.append(a.alert_id))
    stack = _alert("ST", stackable=True)
    ap.ALERT_QUEUE.append(stack)
    monkeypatch.setattr(ap, "remove_queued_alert", lambda a: False)
    LoopDriver(monkeypatch, 1)
    ap.alert_queue()
    # The removal "failed" (someone else took it) so it isn't processed as stackable,
    # but popleft still takes it as a normal alert.
    assert played == ["ST"]


def test_alert_queue_waits_while_playing(eng, monkeypatch):
    eng.ALERT_PLAYING = True
    ap.ALERT_QUEUE.append(_alert("Q"))
    drv = LoopDriver(monkeypatch, 2)
    ap.alert_queue()
    assert drv.waits == [(True, False), (True, False)]
    assert ap.alert_queue_active is False  # set False at shutdown


def test_alert_queue_skip_only_pass_waits_with_playing_flag(eng, monkeypatch):
    ap.ALERT_QUEUE.append(_alert("K", skip_alert=True))
    drv = LoopDriver(monkeypatch, 1)
    ap.alert_queue()
    assert drv.waits == [(False, False)]
    assert list(ap.ALERT_QUEUE) == []


def test_alert_queue_error_sleeps_and_notifies(eng, monkeypatch):
    calls = {"n": 0}

    def bad_snapshot():
        calls["n"] += 1
        raise RuntimeError("broken")

    monkeypatch.setattr(ap, "snapshot_alert_queue", bad_snapshot)
    drv = LoopDriver(monkeypatch, 2)
    ap.alert_queue()
    assert drv.sleeps == [1.0, 1.0]
    assert ap._queue_error_state["streak"] == 2
    assert len(eng.notices) == 1


def test_alert_queue_success_resets_error_streak(eng, monkeypatch):
    ap._queue_error_state.update(streak=5, escalated=True)
    LoopDriver(monkeypatch, 1)
    ap.alert_queue()
    assert ap._queue_error_state["streak"] == 0 and ap._queue_error_state["escalated"] is False


# ------------------------------------------------------------------ initialize / cleanup

class FakeThread:
    started = []

    def __init__(self, target=None, daemon=None, name=None):
        self.target = target
        self.name = name
        self.alive = True
        self.joined = []

    def start(self):
        FakeThread.started.append(self.name)
        if self.name == "SporeSidecarMigrate":
            self.target()

    def is_alive(self):
        return self.alive

    def join(self, timeout=None):
        self.joined.append(timeout)


class FakeWebEngineInstance:
    def __init__(self, template_dir):
        self.template_dir = template_dir
        self.calls = []
        self.port = 5000
        self.port_open = False
        self.fail = set()

    def prepare_port_for_startup(self):
        self.calls.append("prepare")
        if "prepare" in FakeWebEngineInstance.fail_all:
            raise RuntimeError("port busy")

    def run(self):
        pass

    def start_supervisor(self):
        self.calls.append("supervisor")
        if "supervisor" in FakeWebEngineInstance.fail_all:
            raise RuntimeError("no supervisor")

    def force_stop(self):
        self.calls.append("force_stop")

    def _port_is_open(self):
        return self.port_open


FakeWebEngineInstance.fail_all = set()


@pytest.fixture
def init_env(eng, monkeypatch, tmp_path):
    from modules import game_hooks_service as ghs, path_utils, spore_studio

    FakeThread.started = []
    FakeWebEngineInstance.fail_all = set()
    monkeypatch.setattr(ap, "threading", SimpleNamespace(Thread=FakeThread))
    monkeypatch.setattr(ap, "_initialized", False)
    monkeypatch.setattr(ap, "alert_thread", None)
    monkeypatch.setattr(ap, "web_thread", None)
    monkeypatch.setattr(ap, "alert_queue_active", False)
    eng.WebEngine = FakeWebEngineInstance
    monkeypatch.setattr(path_utils, "get_template_path", lambda: str(tmp_path))
    state = {"init_calls": 0, "loaded_missing": 0, "prefetch": 0, "hooks": [], "migrated": 0}

    def init_state():
        state["init_calls"] += 1

    monkeypatch.setattr(ap, "initialize_alert_state", init_state)
    manager = SimpleNamespace(
        _initialized=True,
        load_missing_alert_paths=lambda: state.__setitem__("loaded_missing", state["loaded_missing"] + 1),
        prefetch_alert_storage=lambda: state.__setitem__("prefetch", state["prefetch"] + 1),
    )
    monkeypatch.setattr(alertutils, "alert_state_manager", manager)
    hooks = SimpleNamespace(start=lambda: state["hooks"].append("start"),
                            stop=lambda: state["hooks"].append("stop"))
    monkeypatch.setattr(ghs, "game_hooks_service", hooks)
    monkeypatch.setattr(spore_studio, "ensure_sidecar_migration",
                        lambda: state.__setitem__("migrated", state["migrated"] + 1))
    state["manager"] = manager
    state["hooks_obj"] = hooks
    return state


def test_initialize_full(eng, init_env, tmp_path):
    ap.initialize()
    inst = eng.web_engine_instance
    assert isinstance(inst, FakeWebEngineInstance) and ap.web_engine_instance is inst
    assert inst.template_dir == str(tmp_path)
    assert inst.calls == ["prepare", "supervisor"]
    assert inst.server_thread is ap.web_thread
    assert FakeThread.started == ["WebEngine", "AlertTemplateTies", "AlertProcessor", "SporeSidecarMigrate"]
    assert ap.alert_thread.target is ap.alert_queue
    assert init_env["loaded_missing"] == 1 and init_env["init_calls"] == 0
    assert init_env["prefetch"] == 1 and init_env["hooks"] == ["start"] and init_env["migrated"] == 1
    assert ap._initialized is True and ap.alert_queue_active is True
    # second call is a no-op
    ap.initialize()
    assert FakeThread.started.count("WebEngine") == 1


def test_autofill_template_ties_runs_and_swallows_errors(monkeypatch, caplog):
    from modules import alert_template_ties as ties

    calls = []
    monkeypatch.setattr(ties, "autofill_ties", lambda: calls.append(1) or 0)
    ap._autofill_template_ties()
    assert calls == [1]

    def boom():
        raise RuntimeError("db gone")

    monkeypatch.setattr(ties, "autofill_ties", boom)
    with caplog.at_level("WARNING", logger=ap.logger.name):
        ap._autofill_template_ties()
    assert "Could not carry over template pairings: db gone" in caplog.text


@pytest.mark.parametrize("manager", [None, SimpleNamespace(_initialized=False, prefetch_alert_storage=lambda: None)])
def test_initialize_inits_state_when_needed(eng, init_env, monkeypatch, manager):
    monkeypatch.setattr(alertutils, "alert_state_manager", manager)
    ap.initialize()
    assert init_env["init_calls"] == 1 and init_env["loaded_missing"] == 0


def test_initialize_tolerates_failures(eng, init_env, monkeypatch):
    from modules import game_hooks_service as ghs, spore_studio

    FakeWebEngineInstance.fail_all = {"prepare", "supervisor"}
    monkeypatch.setattr(alertutils, "alert_state_manager", None)  # prefetch -> AttributeError
    monkeypatch.setattr(ghs, "game_hooks_service",
                        SimpleNamespace(start=lambda: (_ for _ in ()).throw(RuntimeError("hook"))))
    monkeypatch.setattr(spore_studio, "ensure_sidecar_migration",
                        lambda: (_ for _ in ()).throw(RuntimeError("spore")))

    class DeadThread(FakeThread):
        def is_alive(self):
            return False

    monkeypatch.setattr(ap, "threading", SimpleNamespace(Thread=DeadThread))
    ap.initialize()
    assert ap._initialized is True
    crit = [n for n in eng.notices if n[0] == "critical"]
    assert crit and crit[0][2]["dedupe_key"] == "game_hooks:start_failed"
    assert "RuntimeError: hook" in crit[0][2]["details"]


def test_cleanup_full(eng, init_env, monkeypatch):
    ap.initialize()
    inst = eng.web_engine_instance
    inst.port_open = True
    web_thread, alert_thread = ap.web_thread, ap.alert_thread
    ap._ALERT_WAKE.clear()
    ap.cleanup()
    assert ("paused", True) in eng.calls
    assert ap._ALERT_WAKE.is_set()
    assert init_env["hooks"] == ["start", "stop"]
    assert inst.calls[-1] == "force_stop"
    assert web_thread.joined == [15.0] and alert_thread.joined == [1]
    assert ap._initialized is False and ap.alert_queue_active is False


def test_cleanup_without_engine_or_threads(eng, init_env, monkeypatch):
    from modules import game_hooks_service as ghs

    monkeypatch.setattr(ghs, "game_hooks_service",
                        SimpleNamespace(stop=lambda: (_ for _ in ()).throw(RuntimeError("x"))))
    monkeypatch.setattr(ap, "_initialized", True)
    ap.cleanup()
    assert ap._initialized is False


def test_cleanup_error_is_logged(eng, monkeypatch, caplog):
    def boom(v):
        raise RuntimeError("pause fail")

    eng.set_alerts_paused = boom
    monkeypatch.setattr(ap, "_initialized", True)
    with caplog.at_level("ERROR", logger=ap.logger.name):
        ap.cleanup()
    assert "Error during alert processor cleanup" in caplog.text
    assert ap._initialized is True



# ------------------------------------------------------------------ alert rules in the queue

def test_rules_filter_events_but_never_tests_or_replays(eng):
    from modules import alert_rules

    eng.rules.types["bit"] = alert_rules.TypeRules(min_amount=100, ignore_users=["NightBot"])
    ap.enqueue_alert(_alert("small", alert_type="bit", amt_cheered=50))
    ap.enqueue_alert(_alert("bot", alert_type="bit", amt_cheered=500, username="nightbot"))
    ap.enqueue_alert(_alert("test", alert_type="bit", amt_cheered=1, is_test=True))
    ap.enqueue_alert(_alert("big", alert_type="bit", amt_cheered=500))
    assert [a.alert_id for a in ap.snapshot_alert_queue()] == ["test", "big"]


def test_highest_priority_plays_first_then_arrival_order(eng):
    from modules import alert_rules

    eng.rules.types["raid"] = alert_rules.TypeRules(priority=5)
    f1, r, f2 = _alert("f1"), _alert("r", alert_type="raid"), _alert("f2")
    for a in (f1, r, f2):
        ap.ALERT_QUEUE.append(a)
    assert ap.play_order_snapshot() == [r, f1, f2]
    with ap._ALERT_QUEUE_LOCK:
        assert [ap._pop_next_locked() for _ in range(3)] == [r, f1, f2]
        assert ap._pop_next_locked() is None


def test_interrupt_skips_a_lower_priority_alert(eng, monkeypatch):
    from modules import alert_rules

    skips = []
    eng.skip_current_alert = lambda source="": skips.append(source)
    eng.rules.types["raid"] = alert_rules.TypeRules(priority=5, interrupt=True)
    monkeypatch.setattr(ap, "_current_alert", {"type": "follow"})
    ap.enqueue_alert(_alert("r", alert_type="raid"))
    assert skips == ["priority_interrupt"]
    monkeypatch.setattr(ap, "_current_alert", {"type": "raid"})  # same priority: no interrupt
    ap.enqueue_alert(_alert("r2", alert_type="raid"))
    assert skips == ["priority_interrupt"]


def test_process_alert_fires_started_and_finished_triggers(eng, monkeypatch):
    from modules import connector_integration

    seen = []
    monkeypatch.setattr(connector_integration, "emit_event", lambda source, et, fields=None: seen.append((et, fields)))

    def on_emit(data):
        aps.get_session().note_complete("sid1", "alerts")

    eng.web_engine_instance = FakeOverlay(on_emit=on_emit)
    ap.process_alert(_alert("BITS", alert_type="bit", amt_cheered=250, message="hi"))
    assert [et for et, _ in seen] == ["alert_started", "alert_finished"]
    started = seen[0][1]
    assert started["alert_type"] == "bit" and started["amount"] == 250 and started["username"] == "Ann"
    assert seen[1][1]["skipped"] is False


def test_skipped_alert_reports_skipped(eng, monkeypatch):
    from modules import connector_integration

    seen = []
    monkeypatch.setattr(connector_integration, "emit_event", lambda source, et, fields=None: seen.append((et, fields)))
    eng.web_engine_instance = FakeOverlay(on_emit=lambda data: aps.get_session().force_finish("skip"))
    ap.process_alert(_alert("SK"))
    assert seen[-1][0] == "alert_finished" and seen[-1][1]["skipped"] is True


def test_simulated_alerts_are_tracked_dropped_and_not_announced(eng, monkeypatch):
    from modules import connector_integration

    told, seen = [], []
    monkeypatch.setattr(connector_integration, "emit_event", lambda _s, event, _d: told.append(event))
    real, fake = _alert("real"), _alert("fake", is_simulation=True)
    ap.enqueue_alert(real)
    assert not ap.simulated_alerts()
    ap.enqueue_alert(fake)
    assert ap.simulated_alerts()
    assert ap.drop_simulated_alerts() is False
    assert ap.snapshot_alert_queue() == [real] and not ap.simulated_alerts()
    monkeypatch.setattr(ap, "_process_alert", lambda a: seen.append((ap.simulated_alerts(), ap.drop_simulated_alerts())))
    ap.process_alert(fake)
    ap.process_alert(real)
    assert seen == [(True, True), (False, False)] and not ap.simulated_alerts()
    ap._emit_alert_connector("alert_started", fake)
    assert told == []
    ap._emit_alert_connector("alert_started", real)
    assert told == ["alert_started"]
