# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""The bus: dedup, stage order, isolation of failing sinks, blocked events, payload copies."""

from __future__ import annotations

import asyncio
import threading

from modules.events.bus import (
    STAGE_ALERT,
    STAGE_CHATBOT,
    STAGE_CONNECTOR,
    STAGE_GATE,
    STAGE_OVERLAY,
    Deduper,
    EventBus,
    Sink,
)
from modules.events.model import Event


class Recorder(Sink):
    def __init__(self, name, stage, log, *, blocked_ok=False, boom=False, block=False):
        self.name, self.stage, self.log = name, stage, log
        self.blocked_ok, self.boom, self.block = blocked_ok, boom, block

    def receives_blocked(self, ev):
        return self.blocked_ok

    def deliver(self, ev, payload):
        self.log.append((self.name, payload))
        if self.block:
            ev.blocked = True
        if self.boom:
            raise RuntimeError("sink down")


def bus_with(*sinks):
    bus = EventBus()
    for sink in sinks:
        bus.register(sink)
    return bus


def ev(source_id="", **payloads):
    return Event("kick", "chat", source_id=source_id, payloads=payloads)


def test_sinks_run_in_stage_order_and_only_with_a_payload():
    log = []
    bus = bus_with(Recorder("connector", STAGE_CONNECTOR, log), Recorder("overlay_chat", STAGE_OVERLAY, log),
                   Recorder("alert", STAGE_ALERT, log))
    report = bus.publish(ev(connector={"c": 1}, overlay_chat={"o": 1}))
    assert [name for name, _ in log] == ["overlay_chat", "connector"]
    assert report.delivered == ["overlay_chat", "connector"] and not report.duplicate


def test_register_replaces_a_sink_with_the_same_name():
    log = []
    bus = bus_with(Recorder("alert", STAGE_ALERT, log), Recorder("alert", STAGE_ALERT, log, boom=True))
    assert len(bus.sinks()) == 1
    bus.unregister("alert")
    assert bus.sinks() == []


def test_duplicates_are_dropped_and_empty_ids_never_are():
    log = []
    bus = bus_with(Recorder("alert", STAGE_ALERT, log))
    assert not bus.publish(ev("a", alert={})).duplicate
    assert bus.publish(ev("a", alert={})).duplicate
    bus.publish(ev("", alert={}))
    bus.publish(ev("", alert={}))
    assert len(log) == 3


def test_deduper_forgets_after_the_time_limit_and_past_the_size_limit():
    now = [0.0]
    d = Deduper(max_keys=3, ttl_seconds=10, clock=lambda: now[0])
    assert d.first_time("a") and not d.first_time("a")
    now[0] = 11
    assert d.first_time("a")
    for key in "bcd":
        assert d.first_time(key)
    assert d.first_time("a")  # evicted by size (a, b, c, d -> b, c, d)
    d.forget("d")
    assert d.first_time("d")


def test_exactly_once_across_threads():
    log = []
    bus = bus_with(Recorder("alert", STAGE_ALERT, log))
    start = threading.Barrier(8)

    def go():
        start.wait()
        bus.publish(ev("same", alert={}))

    threads = [threading.Thread(target=go) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(log) == 1


def test_a_failing_sink_does_not_stop_the_others():
    log = []
    bus = bus_with(Recorder("alert", STAGE_ALERT, log, boom=True), Recorder("connector", STAGE_CONNECTOR, log))
    report = bus.publish(ev(alert={}, connector={}))
    assert [n for n, _ in log] == ["alert", "connector"]
    assert report.failed == ["alert"] and report.delivered == ["connector"]


def test_blocked_events_reach_only_sinks_that_take_them():
    log = []
    bus = bus_with(Recorder("gate", STAGE_GATE, log, block=True), Recorder("overlay_chat", STAGE_OVERLAY, log),
                   Recorder("chat_command", STAGE_CHATBOT, log),
                   Recorder("connector", STAGE_CONNECTOR, log, blocked_ok=True))
    report = bus.publish(ev(gate={}, overlay_chat={}, chat_command={}, connector={}))
    assert [n for n, _ in log] == ["gate", "connector"]
    assert report.blocked and report.skipped == ["overlay_chat", "chat_command"]


def test_each_sink_gets_its_own_copy_of_the_payload():
    seen = []

    class Mutator(Sink):
        name, stage = "chat_command", STAGE_CHATBOT

        def deliver(self, ev, payload):
            payload["command_args"] = ["x"]
            payload["items"][0]["changed"] = True

    class Reader(Sink):
        name, stage = "connector", STAGE_CONNECTOR

        def deliver(self, ev, payload):
            seen.append(payload)

    bus = bus_with(Mutator(), Reader())
    shared = {"message": "!hi", "items": [{"a": 1}]}
    e = ev(chat_command=shared, connector=[{"message": "!hi"}])
    bus.publish(e)
    assert "command_args" not in shared and "command_args" not in seen[0][0]
    assert e.payloads["connector"] == [{"message": "!hi"}]


def test_publish_async_awaits_the_platform_hook_before_connectors():
    log = []
    bus = bus_with(Recorder("chatbot_run", STAGE_CHATBOT, log), Recorder("connector", STAGE_CONNECTOR, log))

    async def hook():
        log.append(("hook", None))

    bus.register_order_hook("kick", hook)
    asyncio.run(bus.publish_async(ev(chatbot_run={}, connector={})))
    assert [n for n, _ in log] == ["chatbot_run", "hook", "connector"]


def test_publish_async_skips_the_hook_without_connector_work_and_survives_a_failing_hook():
    log = []
    bus = bus_with(Recorder("connector", STAGE_CONNECTOR, log))

    async def boom():
        log.append(("hook", None))
        raise RuntimeError("lane gone")

    bus.register_order_hook("kick", boom)
    asyncio.run(bus.publish_async(ev(alert={})))
    assert log == []
    report = asyncio.run(bus.publish_async(ev(connector={})))
    assert [n for n, _ in log] == ["hook", "connector"] and report.delivered == ["connector"]
    assert asyncio.run(bus.publish_async(ev("dup", connector={}))).duplicate is False
    assert asyncio.run(bus.publish_async(ev("dup", connector={}))).duplicate is True


def test_claim_then_dispatch_runs_once_without_a_second_dedup_check():
    log = []
    bus = bus_with(Recorder("alert", STAGE_ALERT, log))
    ev = Event(platform="twitch", kind="follow", source_id="m1", payloads={"alert": {"n": 1}})
    assert bus.claim(ev) is True
    assert bus.claim(Event(platform="twitch", kind="follow", source_id="m1")) is False
    report = bus.dispatch(ev)
    assert report.delivered == ["alert"] and log == [("alert", {"n": 1})]
    assert bus.publish(Event(platform="twitch", kind="follow", source_id="m1")).duplicate


def test_deliver_sends_extra_payloads_with_the_same_id_and_blocked_state():
    log = []
    bus = bus_with(Recorder("alert", STAGE_ALERT, log),
                   Recorder("connector", STAGE_CONNECTOR, log, blocked_ok=True))
    ev = Event(platform="twitch", kind="chat", source_id="m1", payloads={"alert": {"a": 1}})
    bus.claim(ev)
    report = bus.deliver(ev, {"connector": {"c": 1}})
    assert report.event_id == ev.event_id and log == [("connector", {"c": 1})]
    assert ev.payloads == {"alert": {"a": 1}}  # the event itself is unchanged
    ev.blocked = True
    log.clear()
    bus.deliver(ev, {"alert": {"a": 2}, "connector": {"c": 2}})
    assert log == [("connector", {"c": 2})]
    assert bus.publish(Event(platform="twitch", kind="chat", source_id="m1")).duplicate  # deliver never claims


def test_dispatch_async_awaits_the_hook_like_publish_async():
    log = []
    bus = bus_with(Recorder("chatbot_run", STAGE_CHATBOT, log), Recorder("connector", STAGE_CONNECTOR, log))

    async def hook():
        log.append(("hook", None))

    bus.register_order_hook("twitch", hook)
    ev = Event(platform="twitch", kind="chat", payloads={"chatbot_run": 1, "connector": 2})
    asyncio.run(bus.dispatch_async(ev))
    assert [name for name, _ in log] == ["chatbot_run", "hook", "connector"]


def test_a_message_from_the_other_shared_chat_channel_is_shown_but_never_counted():
    seen = []

    class Any_(Sink):
        def __init__(self, name):
            self.name = name

        def accepts(self, ev):
            return True

        def deliver(self, ev, payload):
            seen.append(self.name)

    bus = EventBus()
    names = ["gate", "overlay_chat", "socket", "alert", "stats", "chat_pulse", "stream_sessions", "bingo", "chat_command",
             "chat_entries", "minigames", "chatbot_events", "chatbot_run", "connector"]
    for name in names:
        bus.register(Any_(name))
    bus.publish(Event("twitch", "chat", fields={"from_shared_chat": True}))
    assert sorted(seen) == ["alert", "gate", "overlay_chat", "socket"]
    seen.clear()
    shared = Event("twitch", "chat", fields={"from_shared_chat": True})
    bus.deliver(shared, {"connector": {"events": []}})  # fired while it is handled
    assert "connector" not in seen
    seen.clear()
    bus.publish(Event("twitch", "chat"))
    assert sorted(seen) == sorted(names)
