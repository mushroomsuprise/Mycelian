# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Tests for modules/event_simulator.py: pretend events that leave no trace."""

from __future__ import annotations

import sys
import time
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pytest  # noqa: E402

from modules import (  # noqa: E402
    alert_processor,
    alert_rules,
    alertutils,
    connector_integration,
    database_manager,
    event_simulator as sim,
    notification_engine,
    statistics_manager,
    stream_sessions,
    web_engine,
)
from modules.obs_service import obs_service  # noqa: E402


class Engine:
    """Records what overlays would get. Pages in ``stuck`` never reload."""

    def __init__(self, simulator):
        self.simulator = simulator
        self.sent, self.chat, self.trains, self.reloads = [], [], [], []
        self.pages = {"a": {"route": "bitcounter", "embed": False, "reloads": True},
                      "p": {"route": "chat", "embed": True, "reloads": False}}
        self.stuck = set()

    def instant_alert(self, payload):
        self.sent.append(payload)

    def new_message(self, payload):
        self.chat.append(payload)

    def hype_train_status_update(self, active, data):
        self.trains.append((active, data))

    def open_overlay_pages(self):
        return dict(self.pages)

    def reload_overlay_pages(self, reason):
        self.reloads.append(reason)
        for sid, page in self.pages.items():
            if page["reloads"] and sid not in self.stuck:
                self.simulator.page_gone(sid)


@pytest.fixture
def env(monkeypatch):
    s = sim.Simulator()
    engine = Engine(s)
    e = SimpleNamespace(sim=s, engine=engine, live=False, obs=False, queued=[], notes=[], trace=[], has_alerts=True)

    def fetch(*_a, **_k):
        return alertutils.AlertObj(alert_name="Mine") if e.has_alerts else None

    for name in ("cheer", "sub", "resub", "giftsub", "donation", "raid", "streak", "follow", "hype_train"):
        monkeypatch.setattr(alertutils, f"fetch_{name}_alert", fetch)
    monkeypatch.setattr(web_engine, "web_engine_instance", engine)
    monkeypatch.setattr(stream_sessions, "get_stream_sessions", lambda: SimpleNamespace(is_live=lambda: e.live))
    monkeypatch.setattr(obs_service, "is_connected", lambda: e.obs)
    monkeypatch.setattr(obs_service, "get_connector_snapshot", lambda: {"stream_output_active": e.obs})
    monkeypatch.setattr(alert_processor, "enqueue_alert", e.queued.append)
    monkeypatch.setattr(alert_processor, "simulated_alerts", lambda: False)
    monkeypatch.setattr(alert_rules, "get_rules", lambda: alert_rules.AlertRules())
    monkeypatch.setattr(notification_engine, "notify", lambda *a, **k: e.notes.append((a[0], k.get("title"))))
    monkeypatch.setattr(sim, "RELOAD_WAIT_S", 0.3)
    # Anything that would leave a trace.
    monkeypatch.setattr(statistics_manager, "get_statistics_manager", lambda: e.trace.append("statistics"))
    monkeypatch.setattr(connector_integration, "emit_event", lambda *a, **k: e.trace.append("connector"))
    monkeypatch.setattr(database_manager, "set_data", lambda *a: e.trace.append("saved") or True)
    monkeypatch.setattr(database_manager, "update_data", lambda *a: e.trace.append("saved") or True)
    yield e
    s.stop(wait=5)


def script(*steps, name="Mine"):
    return {"name": name, "steps": [{"wait": 0, **s} for s in steps]}


def finish(s, timeout=8.0):
    s._thread.join(timeout)
    assert not s.running


def test_every_kind_reaches_overlays_and_leaves_no_trace(env):
    everything = next(x for x in sim.EXAMPLES if x["id"] == "example:everything")
    assert {s["kind"] for s in everything["steps"]} == set(sim.KINDS)
    assert env.sim.start(everything, speed=100) == (True, "")
    assert env.sim.start(everything) == (False, "A script is already running.")
    finish(env.sim)
    kinds = [p["type"] for p in env.engine.sent]
    assert kinds[:8] == ["follow", "sub", "resub", "giftsub", "cheer", "donation", "raid", "streak"]
    assert kinds[8] == "hype_train_start" and kinds[-1] == "hype_train_end"
    assert all(p["simulated"] for p in env.engine.sent)
    by = {p["type"]: p for p in env.engine.sent}
    assert (by["resub"]["cumulative_months"], by["giftsub"]["gift_qty"], by["cheer"]["amt_cheered"]) == (12, 5, 500)
    assert (by["raid"]["raider_count"], by["streak"]["streak_count"], by["donation"]["donation_amount"]) == (25, 5, 10)
    assert env.engine.trains[0][0] is True and env.engine.trains[-1][0] is False
    assert len(env.engine.chat) == 5 and all(m["username"] in sim.NAMES for m in env.engine.chat)
    # 8 alerts and one per hype train level, all marked.
    assert len(env.queued) == 10 and all(a.is_test and a.is_simulation for a in env.queued)
    assert env.queued[-1].hype_train_level == 2
    assert env.trace == [] and env.notes == [] and not any(env.sim.notes.values())
    assert len(env.engine.reloads) == 1 and env.sim.phase == ""


def test_saves_are_ignored_until_the_page_reloaded(env):
    env.engine.stuck = {"a"}
    assert not env.sim.ignores_save("a")
    env.sim.start(script({"kind": "raid", "wait": 60}, {"kind": "follow"}))
    assert env.sim.ignores_save("a") and env.sim.ignores_save("mine")
    env.sim.stop()
    finish(env.sim)
    # Neither reloaded: still held, and the user is told. A page opened later saves again.
    assert env.sim.ignores_save("a") and env.sim.ignores_save("mine") and not env.sim.ignores_save("new")
    assert env.sim.pretend_pages() == {"a", "mine"}
    text, title = env.notes[0]
    assert "bitcounter" in text and "overlays you made yourself" in text and "reload" in title
    env.sim.page_gone("a")
    env.sim.page_gone("mine")
    assert not env.sim.ignores_save("a") and not env.sim.ignores_save("mine")


def test_not_while_live(env, monkeypatch):
    env.live = True
    ok, why = env.sim.start(script({"kind": "raid"}))
    assert not ok and "You're live" in why and not env.sim.ignores_save("a")
    env.live, env.obs = False, True
    assert "OBS is streaming" in env.sim.start(script({"kind": "raid"}))[1]
    env.obs = False
    monkeypatch.setattr(web_engine, "web_engine_instance", None)
    assert "overlay server" in env.sim.start(script({"kind": "raid"}))[1]
    assert env.sim.start({"name": "Empty", "steps": []})[0] is False
    assert env.engine.sent == []


def test_going_live_stops_it(env):
    env.sim.start(script({"kind": "raid", "wait": 60}, {"kind": "follow"}))
    end = time.monotonic() + 3
    while not env.engine.sent and time.monotonic() < end:
        time.sleep(0.02)
    env.live = True
    finish(env.sim)
    assert "You're live" in env.sim.ended and [p["type"] for p in env.engine.sent] == ["raid"]
    assert env.engine.reloads


def test_notes_say_why_an_alert_did_not_play(env, monkeypatch):
    env.has_alerts = False
    env.sim.start(script({"kind": "raid"}, {"kind": "hypetrain", "amount": 1}), speed=100)
    finish(env.sim)
    assert all("No alert is set up" in env.sim.notes[i] for i in (0, 1))
    assert "raid" in [p["type"] for p in env.engine.sent]
    env.has_alerts = True
    monkeypatch.setattr(alert_rules, "filter_reason", lambda alert, rules=None: "this alert type is turned off")
    env.sim.start(script({"kind": "raid"}, {"kind": "hypetrain", "amount": 1}), speed=100)
    finish(env.sim)
    assert all("turned off" in env.sim.notes[i] for i in (0, 1))


def test_a_failing_step_does_not_leave_overlays_behind(env, monkeypatch):
    monkeypatch.setattr(env.sim, "_alert", lambda *a: 1 / 0)
    env.sim.start(script({"kind": "raid"}, {"kind": "chat", "amount": 1}))
    finish(env.sim)
    assert env.sim.notes[0] == "This step couldn't be played." and len(env.engine.chat) == 1 and env.engine.reloads


def test_stopping_a_hype_train_ends_it_on_overlays(env):
    env.sim.start(script({"kind": "hypetrain", "amount": 5}))
    end = time.monotonic() + 3
    while not env.engine.trains and time.monotonic() < end:
        time.sleep(0.02)
    env.sim.stop()
    finish(env.sim)
    assert env.engine.trains[-1][0] is False


def test_stop_takes_its_alerts_off_the_queue(env, monkeypatch):
    left, skips = [True], []
    monkeypatch.setattr(alert_processor, "simulated_alerts", lambda: left[0])
    monkeypatch.setattr(alert_processor, "drop_simulated_alerts", lambda: True)
    monkeypatch.setattr(web_engine, "skip_current_alert", lambda source="": skips.append(source) or left.__setitem__(0, False))
    env.sim.start(script({"kind": "raid"}))
    time.sleep(0.6)
    assert env.sim.phase == "alerts" and env.sim.ignores_save("a") and env.sim.pretend_pages() is None
    env.sim.stop()
    finish(env.sim)
    assert skips == ["event_simulator"]


def test_steps_are_tidied():
    assert sim.clean_step({"kind": "nope"}) is None and sim.clean_step("x") is None
    step = sim.clean_step({"kind": "bit", "amount": "1,500", "name": " Bee ", "message": "hi", "wait": "9999"})
    assert step == {"kind": "bit", "amount": 1500, "name": "Bee", "message": "hi", "wait": 600.0}
    assert sim.clean_step({"kind": "donation", "amount": "4.999"})["amount"] == 5.0
    assert sim.clean_step({"kind": "raid", "amount": "nan", "message": "x"}) == {
        "kind": "raid", "amount": 25, "name": "", "message": "", "wait": 5.0}
    assert sim._clean({"name": "", "steps": [step]}) is None and sim._clean({"name": "A", "steps": []}) is None
    assert sim.summary(sim.EXAMPLES[0]) == "Raid with 50 → 20 gift subs → Hype train to level 3"
    assert sim.step_text(sim.clean_step({"kind": "giftsub", "amount": 1})) == "1 gift sub"
    assert [sim.step_text(sim.clean_step({"kind": "donation", "amount": n})) for n in (1000, 4.5)] == [
        "Donation of 1,000", "Donation of 4.50"]


def test_shutdown_stops_a_running_script(env, monkeypatch):
    monkeypatch.setattr(sim, "_simulator", env.sim)
    sim.stop_simulator()
    env.sim.start(script({"kind": "raid", "wait": 60}, {"kind": "follow"}))
    sim.stop_simulator()
    assert sim.get_simulator() is env.sim and not env.sim.running and env.engine.reloads
