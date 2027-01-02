# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Tests for modules/alert_playback_session.py: route matching, holders, session handshake branches."""

from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from modules import alert_playback_session as aps  # noqa: E402
from modules import template_config_parser as tcp  # noqa: E402


@pytest.fixture(autouse=True)
def reset_session(monkeypatch):
    monkeypatch.setattr(aps, "_current_session", None)
    yield


def _session(**kw):
    defaults = dict(seq=1, holders=("alerts",), duration_sec=5.0, delay_between_sec=0.5,
                    started_at=100.0, registration_deadline=101.5)
    defaults.update(kw)
    return aps.AlertPlaybackSession(**defaults)


# ---------------------------------------------------------------- pure helpers

@pytest.mark.parametrize("value,expected", [
    ("Alerts", "alerts"), (" My-Route_1 ", "myroute1"), (None, ""), ("", ""), ("!!", ""), (12, "12"),
])
def test_normalize_holder_route(value, expected):
    assert aps.normalize_holder_route(value) == expected


@pytest.mark.parametrize("route,holders,expected", [
    ("", ["alerts"], False),
    (None, ["alerts"], False),
    ("/alerts", ["alerts"], True),
    ("alerts", ["/alerts"], True),
    ("My%20Route", ["My Route"], True),
    ("my-route", ["MyRoute"], True),
    ("---", ["---"], True),           # exact match before normalization
    ("---", ["alerts"], False),       # normalizes to empty
    ("other", ["alerts", " ", ""], False),
])
def test_holder_route_allowed(route, holders, expected):
    assert aps.holder_route_allowed(route, holders) is expected


@pytest.mark.parametrize("value,expected", [
    (3, 3.0), ("2.5", 2.5), (0, 5.0), (-1, 5.0), ("x", 5.0), (None, 5.0),
])
def test_coerce_duration_seconds(value, expected):
    assert aps.coerce_duration_seconds(value) == expected


def test_coerce_duration_custom_default():
    assert aps.coerce_duration_seconds(None, default=9.0) == 9.0


def test_queue_holder_routes_dict_without_hold():
    assert aps.queue_holder_routes_for_alert({"alert_name": "x"}) == ["alerts"]


def test_queue_holder_routes_dict_tied():
    alert = {"hold_queue_only": True, "tied_template": " boo game ", "alert_name": "Spin"}
    assert aps.queue_holder_routes_for_alert(alert) == ["alerts", "boo game"]


def test_queue_holder_routes_object_tied():
    alert = SimpleNamespace(hold_queue_only=True, tied_template="wheel", alert_name="Reward")
    assert aps.queue_holder_routes_for_alert(alert) == ["alerts", "wheel"]


def test_queue_holder_routes_tie_needs_hold_only():
    # apply_tie sets hold_queue_only; a tie the processor dropped (missing template) doesn't hold.
    assert aps.queue_holder_routes_for_alert({"tied_template": "wheel"}) == ["alerts"]


def test_queue_holder_routes_hold_only_without_tie():
    assert aps.queue_holder_routes_for_alert(SimpleNamespace(hold_queue_only=True, alert_name="x")) == ["alerts"]
    assert aps.queue_holder_routes_for_alert({"hold_queue_only": True, "tied_template": "alerts"}) == ["alerts"]
    assert aps.queue_holder_routes_for_alert(object()) == ["alerts"]


def test_delay_between_alerts(monkeypatch):
    monkeypatch.setattr(tcp, "delay_between_alerts_seconds", lambda: 2.25)
    assert aps.delay_between_alerts_seconds() == 2.25

    def boom():
        raise RuntimeError("x")

    monkeypatch.setattr(tcp, "delay_between_alerts_seconds", boom)
    assert aps.delay_between_alerts_seconds() == aps.DEFAULT_DELAY_BETWEEN_SEC


# ---------------------------------------------------------------- session internals

def test_mark_finished_only_once():
    s = _session()
    assert s._mark_finished_unlocked("a") is True
    assert s._mark_finished_unlocked("b") is False
    assert s.finish_reason == "a"


def test_drop_silent_uses_started_at_and_skips_completed():
    s = _session(required_sids={"a", "b", "c"}, completed_sids={"c"}, last_progress_at={"b": 102.5})
    s._drop_silent_unlocked(103.0)  # cutoff 100.0: a (started_at=100) dropped, b kept
    assert s.completed_sids == {"a", "c"}


def test_maybe_finish_already_finished():
    s = _session(finished=True)
    assert s._maybe_finish_unlocked(1e9) is False


def test_maybe_finish_all_holders_done():
    s = _session(required_sids={"a"}, completed_sids={"a"})
    assert s.tick(now=100.1) is True and s.finish_reason == "all_holders_done"


def test_maybe_finish_absolute_timeout():
    s = _session(required_sids={"a"})
    s.last_progress_at["a"] = 100 + aps.ABSOLUTE_CAP_SEC
    assert s.tick(now=100 + aps.ABSOLUTE_CAP_SEC) is True
    assert s.finish_reason == "absolute_timeout"


def test_maybe_finish_no_ack_fallback_timing():
    s = _session()
    assert s.tick(now=101.0) is False  # within registration window
    fallback = 100.0 + 5.0 + 0.5 + aps.NO_ACK_GRACE_SEC
    assert s.tick(now=fallback - 0.01) is False
    assert s.tick(now=fallback) is True and s.finish_reason == "no_ack_fallback"


def test_maybe_finish_pending_holder_keeps_open():
    s = _session(required_sids={"a"}, last_progress_at={"a": 105.0})
    assert s.tick(now=106.0) is False


def test_tick_default_now(monkeypatch):
    monkeypatch.setattr(aps.time, "monotonic", lambda: 100.2)
    s = _session()
    assert s.tick() is False


def test_force_finish():
    s = _session()
    assert s.force_finish("x") is True
    assert s.force_finish("y") is False


# ---------------------------------------------------------------- note_* methods

def test_note_playing_rejections(monkeypatch):
    monkeypatch.setattr(aps.time, "monotonic", lambda: 100.0)
    s = _session()
    assert s.note_playing("sid", "alerts", is_preview=True) is False
    assert s.note_playing("", "alerts") is False
    assert s.note_playing("sid", "spectator") is False
    s.finished = True
    assert s.note_playing("sid", "alerts") is False
    assert s.required_sids == set()


def test_note_playing_accepts():
    s = _session()
    assert s.note_playing("sid", "/Alerts", now=100.3) is True
    assert s.required_sids == {"sid"} and s.last_progress_at["sid"] == 100.3


def test_note_playing_finished_inside_lock(monkeypatch):
    s = _session()

    def allowed(route):
        s.finished = True  # finishes between the fast check and the lock
        return True

    monkeypatch.setattr(s, "_route_allowed", allowed)
    assert s.note_playing("sid", "alerts", now=1.0) is False


def test_note_progress_paths(monkeypatch):
    monkeypatch.setattr(aps.time, "monotonic", lambda: 104.0)
    s = _session()
    assert s.note_progress("sid", is_preview=True) is False
    assert s.note_progress("") is False
    assert s.note_progress("unknown") is False
    s.note_playing("sid", "alerts", now=100.5)
    assert s.note_progress("sid") is True
    assert s.last_progress_at["sid"] == 104.0
    s.finished = True
    assert s.note_progress("sid") is False


def test_note_progress_finished_inside_lock():
    s = _session(required_sids={"sid"})

    class FlipLock:
        def __enter__(self):
            s.finished = True

        def __exit__(self, *a):
            return False

    s._lock = FlipLock()
    assert s.note_progress("sid", now=1.0) is False


def test_note_complete_paths(monkeypatch):
    monkeypatch.setattr(aps.time, "monotonic", lambda: 100.4)
    s = _session()
    assert s.note_complete("sid", "alerts", is_preview=True) == (False, False)
    assert s.note_complete("", "alerts") == (False, False)
    assert s.note_complete("sid", "spectator") == (False, False)
    s.note_playing("other", "alerts")
    assert s.note_complete("sid", "alerts") == (True, False)  # "other" still pending
    assert s.note_complete("other", "alerts") == (True, True)
    assert s.note_complete("late", "alerts") == (False, False)


def test_note_disconnect_paths(monkeypatch):
    monkeypatch.setattr(aps.time, "monotonic", lambda: 100.5)
    s = _session()
    assert s.note_disconnect("") is False
    assert s.note_disconnect("stranger") is False
    s.note_playing("a", "alerts")
    s.note_playing("b", "alerts")
    assert s.note_disconnect("a") is False and not s.away  # "b" still shows it
    assert s.note_disconnect("b") is False and s.away  # it may come back
    assert s.tick(now=100.5 + aps.RETURN_GRACE_SEC) is True
    assert s.note_disconnect("b") is False  # finished


# ---------------------------------------------------------------- tied overlays and refreshed pages

def test_a_page_that_is_done_at_once_waits_for_the_tied_overlay():
    s = _session(holders=("alerts", "boo game"))
    assert s.note_complete("a", "alerts", now=100.0) == (True, False)
    assert s.note_playing("b", "boo%20game", now=100.3)
    assert s.tick(now=102.0) is False
    assert s.note_complete("b", "boo game", now=105.0) == (True, True)


def test_a_tied_overlay_that_never_comes_does_not_hold_the_queue():
    s = _session(holders=("alerts", "boo game"))
    s.note_complete("a", "alerts", now=100.0)
    assert s.tick(now=s.registration_deadline - 0.1) is False
    assert s.tick(now=s.registration_deadline) is True


def _gone(now=101.0, **kw):
    s = _session(**kw)
    s.payload = {"queue_seq": 1}
    s.note_playing("a", "alerts", now=100.0)
    assert s.note_disconnect("a", now=now) is False
    return s


def test_a_refreshed_page_gets_the_alert_again_and_then_holds_it():
    s = _gone()
    assert s.note_returned("x", "chat", now=101.5) == (None, False)
    assert s.note_returned("b", "alerts", now=102.0) == ({"queue_seq": 1}, False)
    s.note_playing("b", "alerts", now=102.1)
    assert s.note_returned("c", "alerts", now=102.2) == (None, False)  # "b" shows it
    s.note_progress("b", now=106.5)
    assert s.tick(now=107.0) is False  # past the wait, still playing
    assert s.note_complete("b", "alerts", now=107.5) == (True, True)


def test_a_page_that_comes_back_after_the_alert_only_frees_the_queue():
    s = _gone(now=105.2)  # shown for its whole duration
    assert s.tick(now=106.0) is False
    assert s.note_returned("b", "alerts", now=106.5) == (None, True)


def test_a_page_that_never_reports_playing_does_not_hold_the_queue():
    s = _gone()
    assert s.note_returned("b", "alerts", now=102.0)[0]
    assert s.tick(now=102.0 + aps.RETURN_GRACE_SEC) is True


def test_a_page_that_keeps_reloading_gets_the_alert_a_few_times_only():
    s = _gone()
    for turn in range(aps.MAX_RESENDS):
        assert s.note_returned(f"p{turn}", "alerts", now=102.0 + turn)[0]
        s.note_playing(f"p{turn}", "alerts", now=102.0 + turn)
        s.note_disconnect(f"p{turn}", now=102.5 + turn)
    assert s.note_returned("last", "alerts", now=105.0) == (None, True)


def test_a_page_that_lost_its_connection_keeps_its_place():
    s = _gone()
    assert s.note_progress("b", "chat", now=102.0) is False
    assert s.note_progress("b", "alerts", now=102.0) is True  # new connection, same page
    assert s.note_returned("b", "alerts", now=102.1) == (None, False)
    assert s.note_complete("b", "alerts", now=103.0) == (True, True)


def test_the_page_that_only_holds_a_tied_alert_is_not_sent_it_again():
    s = _session(holders=("alerts", "boo"))
    s.payload = {"queue_seq": 1}
    s.note_playing("a", "alerts", now=100.0)
    s.note_playing("b", "boo", now=100.0)
    s.note_disconnect("a", now=101.0)
    assert s.note_returned("a2", "alerts", now=102.0) == (None, False)
    s.note_disconnect("b", now=102.0)
    assert s.note_returned("b2", "boo", now=102.5)[0]  # the one people see


def test_a_skip_ends_the_wait():
    s = _gone()
    assert s.force_finish("skip") and s.note_returned("b", "alerts", now=102.0) == (None, False)


def test_keep_payload_only_for_the_current_alert():
    s = aps.begin_session(4, ["alerts"], 5.0)
    aps.keep_payload({"queue_seq": 3})
    aps.keep_payload("x")
    assert s.payload is None
    aps.keep_payload({"queue_seq": 4})
    assert s.payload == {"queue_seq": 4}


# ---------------------------------------------------------------- module session API

def test_begin_session_cleans_holders(monkeypatch):
    monkeypatch.setattr(aps.time, "monotonic", lambda: 50.0)
    s = aps.begin_session("7", [" a ", "a", "", "b"], "x", None)
    assert s.seq == 7 and s.holders == ("a", "b")
    assert s.duration_sec == aps.DEFAULT_DURATION_SEC
    assert s.delay_between_sec == 0.0
    assert s.started_at == 50.0 and s.registration_deadline == 50.0 + aps.REGISTRATION_WINDOW_SEC
    assert aps.get_session() is s


def test_begin_session_empty_holders_and_negative_delay():
    s = aps.begin_session(1, [" ", ""], 3, -4, now=1.0)
    assert s.holders == ("alerts",) and s.delay_between_sec == 0.0 and s.duration_sec == 3.0


def test_begin_session_supersedes_unfinished_only():
    first = aps.begin_session(1, ["alerts"], 3, now=1.0)
    second = aps.begin_session(2, ["alerts"], 3, now=2.0)
    assert first.finished and first.finish_reason == "superseded"
    second.force_finish("done")
    third = aps.begin_session(3, ["alerts"], 3, now=3.0)
    assert second.finish_reason == "done"
    assert aps.get_session() is third


def test_abort_session():
    assert aps.abort_session() is False
    s = aps.begin_session(1, ["alerts"], 3, now=1.0)
    assert aps.abort_session("stop") is True
    assert s.finish_reason == "stop"
    assert aps.abort_session() is False


def test_reset_session_for_tests():
    aps.begin_session(1, ["alerts"], 3, now=1.0)
    aps.reset_session_for_tests()
    assert aps.get_session() is None
