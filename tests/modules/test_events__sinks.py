# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Standard sinks deliver the producer's payloads unchanged, plus event_id."""

from __future__ import annotations

import threading
from types import SimpleNamespace

import pytest

from modules.events import lanes, sinks
from modules.events.bus import EventBus
from modules.events.model import Event


@pytest.fixture
def bus():
    b = EventBus()
    sinks.install_default_sinks(b)
    return b


def test_default_sinks_are_installed_in_stage_order(bus):
    assert [s.name for s in bus.sinks()] == [
        "gate", "overlay_chat", "socket", "alert", "stats", "chat_pulse", "stream_sessions", "bingo", "overlay_numbers", "chat_command", "chat_entries", "minigames", "chatbot_events", "chatbot_run", "connector",
    ]


def test_overlay_chat_adds_event_id_and_platform_and_respects_the_toggle(bus, monkeypatch):
    from modules import live_platforms, web_engine

    shown = []
    monkeypatch.setattr(web_engine, "web_engine_instance", SimpleNamespace(new_message=shown.append))
    monkeypatch.setattr(live_platforms, "chat_overlay_enabled", lambda flag: flag == "On")
    msg = {"id": "m1", "message": "hi"}
    ev = Event("kick", "chat", payloads={"overlay_chat": {"msg": msg, "flag": "On"}})
    bus.publish(ev)
    assert shown == [{"id": "m1", "message": "hi", "event_id": ev.event_id, "platform": "kick"}]
    assert msg == {"id": "m1", "message": "hi"}  # the producer's dict is untouched
    bus.publish(Event("kick", "chat", payloads={"overlay_chat": {"msg": msg, "flag": "Off"}}))
    assert len(shown) == 1


def test_gate_check_blocks_overlay_and_commands(bus, monkeypatch):
    from modules import chat_moderation, web_engine

    shown, ran = [], []
    monkeypatch.setattr(web_engine, "web_engine_instance", SimpleNamespace(new_message=shown.append))
    fake = SimpleNamespace(check=lambda m: "caught" if "bad" in m["message"] else None,
                           handle=lambda m: pytest.fail("check mode must not enforce"))
    monkeypatch.setattr(chat_moderation, "get_moderation", lambda: fake)
    monkeypatch.setattr(sinks, "run_chat_command", lambda msg, origin: ran.append(msg["message"]))
    for text in ("bad word", "fine"):
        msg = {"message": text}
        bus.publish(Event("kick", "chat", payloads={
            "gate": {"msg": msg, "mode": "check"}, "overlay_chat": {"msg": msg}, "chat_command": {"msg": msg}}))
    assert [m["message"] for m in shown] == ["fine"] and ran == ["fine"]


def test_alert_sink_stores_queues_and_feeds_with_event_id(bus, monkeypatch):
    from modules import alert_processor, alertutils, web_engine
    from modules.uiwindows import activity_feed

    stored, queued, instant, feed = [], [], [], []
    monkeypatch.setattr(alertutils.alert_state_manager, "store_completed_alert", lambda aid, d: stored.append((aid, d)))
    monkeypatch.setattr(alert_processor, "enqueue_alert", queued.append)
    monkeypatch.setattr(web_engine, "web_engine_instance", SimpleNamespace(instant_alert=instant.append))
    monkeypatch.setattr(activity_feed, "add_alert_to_feed", lambda **kw: feed.append(kw))
    obj = alertutils.AlertObj()
    obj.alert_id = "A1"
    ev = Event("kick", "follow", payloads={"alert": {
        "obj": obj, "stored": {"source": "kick"}, "instant": {"type": "follow"},
        "feed": {"alert_type": "Follow", "message": "x"}}})
    bus.publish(ev)
    assert queued == [obj] and obj.event_id == ev.event_id
    assert vars(obj)["event_id"] == ev.event_id  # reaches the next_alert payload
    assert stored == [("A1", {"source": "kick", "event_id": ev.event_id})]
    assert instant == [{"type": "follow", "event_id": ev.event_id, "platform": "kick"}]
    assert feed == [{"alert_type": "Follow", "message": "x", "event_id": ev.event_id}]


def test_alert_sink_can_stop_after_a_queue_failure(bus, monkeypatch):
    from modules import alert_processor, alertutils, web_engine

    failures, instant = [], []
    monkeypatch.setattr(alertutils.alert_state_manager, "store_completed_alert", lambda aid, d: None)

    def boom(alert):
        raise RuntimeError("queue full")

    monkeypatch.setattr(alert_processor, "enqueue_alert", boom)
    monkeypatch.setattr(web_engine, "web_engine_instance", SimpleNamespace(instant_alert=instant.append))
    for abort in (True, False):
        bus.publish(Event("x", "donation", payloads={"alert": {
            "obj": alertutils.AlertObj(), "instant": {"type": "donation"}, "abort_on_enqueue_failure": abort,
            "on_enqueue_failure": failures.append}}))
    assert len(failures) == 2 and len(instant) == 1


def test_stats_sink_calls_the_named_methods(bus, monkeypatch):
    from modules import statistics_manager

    calls = []
    fake = SimpleNamespace(record_event=lambda **kw: calls.append(kw))
    monkeypatch.setattr(statistics_manager, "get_statistics_manager", lambda: fake)
    bus.publish(Event("kick", "follow", payloads={"stats": [
        ("record_event", {"event_type": "follow", "username": "Mika"}), ("missing", {})]}))
    assert calls == [{"event_type": "follow", "username": "Mika"}]


def test_record_event_logs_without_touching_twitch_totals(monkeypatch):
    from contextlib import nullcontext

    from modules.statistics_manager import StatisticsManager
    from modules.viewer_directory import ViewerDirectory

    rows = []
    fake = SimpleNamespace(_record_event=lambda *a: rows.append(a), _data_lock=nullcontext(), _acting=None,
                           viewers=ViewerDirectory())
    StatisticsManager.record_event(fake, "follow", username="Mika", amount="3")
    StatisticsManager.record_event(fake, "kicks", username="Bo", amount="lots")
    assert rows == [("Mika", "follow", 3.0, "", ""), ("Bo", "kicks", 0.0, "", "")]


def test_chat_command_replies_to_its_targets_plus_the_origin(monkeypatch):
    from modules import chatbot, chatbot_manager

    sent = []
    results = iter([("Hello!", "hi", ["twitch"], None, "chat"), ("Both", "x", [], None),
                    ("Kick", "x", ["kick", "twitch"]), ("", "blocked", ["kick"]), None])
    monkeypatch.setattr(chatbot_manager, "get_manager",
                        lambda: SimpleNamespace(process_chat_message=lambda m: next(results)))
    monkeypatch.setattr(chatbot, "deliver_chatbot_output",
                        lambda r, t, **kw: sent.append((r, list(t), kw["output_mode"])))
    for _ in range(5):
        sinks.run_chat_command({"message": "!hi"}, "kick")
    assert sent == [("Hello!", ["twitch", "kick"], "chat"), ("Both", ["kick"], "chat"),
                    ("Kick", ["kick", "twitch"], "chat")]


def test_chatbot_events_coerce_strings_and_add_the_origin(bus, monkeypatch):
    from modules import chatbot, chatbot_manager
    from modules.chatbot_core import EventType

    seen, dispatched = [], []

    def process_event(etype, data):
        seen.append((etype, data))
        return [("Thanks {username}", ["twitch"]), ("Hi", ["kick"], None, "banner")]

    monkeypatch.setattr(chatbot_manager, "get_manager", lambda: SimpleNamespace(process_event=process_event))
    monkeypatch.setattr(chatbot, "dispatch_process_event_result",
                        lambda r, default_targets: dispatched.append((r, default_targets)))
    ev = Event("kick", "follow", payloads={"chatbot_events": {
        "events": [("kick_follow", {"username": "Mika"}), ("not_a_type", {})]}})
    bus.publish(ev)
    (etype, data), = seen
    assert etype is EventType.KICK_FOLLOW
    assert data["platform"] == data["source"] == "kick" and data["event_id"] == ev.event_id
    (result, targets), = dispatched
    assert result == [("Thanks {username}", ["twitch", "kick"]), ("Hi", ["kick"], None, "banner")]
    assert targets == ["kick"]


def test_chatbot_work_runs_on_its_lane_thread():
    names, done = [], threading.Event()

    def job():
        names.append(threading.current_thread().name)
        done.set()

    lanes.run_on_lane("discord", job)
    assert done.wait(5)
    assert names == ["EventLane-discord"]
    lanes.run_on_lane("inline", lambda: names.append(threading.current_thread().name))
    assert names[-1] == threading.current_thread().name


def test_lane_keeps_order():
    lane = lanes.OrderedLane("order-test")
    out = []
    futures = [lane.submit(lambda i=i: out.append(i)) for i in range(20)]
    for f in futures:
        f.result(timeout=5)
    assert out == list(range(20)) and not lane.busy()


def test_chatbot_run_uses_the_producer_runner(bus):
    ran = []
    bus.publish(Event("twitch", "chat", payloads={"chatbot_run": {
        "fn": lambda: ran.append("fn"), "runner": lambda fn: (ran.append("runner"), fn())}}))
    assert ran == ["runner", "fn"]


def test_connector_sink_stamps_and_marks_blocked_events(bus, monkeypatch):
    from modules import chat_moderation, connector_manager

    queued = []
    manager = SimpleNamespace(is_running=True, _schedule_event_on_connector_loop=lambda d: queued.append(d) or True)
    monkeypatch.setattr(connector_manager, "get_manager", lambda: manager)
    monkeypatch.setattr(chat_moderation, "get_moderation", lambda: SimpleNamespace(check=lambda m: "caught"))
    event = sinks.connector_event("kick", "kick_chat_message", {"message": "x", "event_id": "user-key"})
    ev = Event("kick", "chat", payloads={"connector": {"events": [event]}})
    bus.publish(ev)
    assert queued[0]["event_type"] == "kick_chat_message" and queued[0]["source"] == "kick"
    assert queued[0]["event_id"] == "user-key"  # a key the producer set is kept
    gate = {"msg": {"message": "bad"}, "mode": "check"}
    bus.publish(Event("kick", "chat", payloads={"gate": gate, "connector": {"events": [{"event_type": "a"}]}}))
    assert len(queued) == 1  # blocked, and this connector payload doesn't take blocked events
    blocked = Event("twitch", "chat", payloads={
        "gate": gate, "connector": {"events": [{"event_type": "b"}], "fire_when_blocked": True}})
    bus.publish(blocked)
    assert queued[-1]["blocked"] is True and queued[-1]["event_id"] == blocked.event_id
    manager.is_running = False
    bus.publish(Event("kick", "chat", payloads={"connector": {"events": [{"event_type": "c"}]}}))
    assert len(queued) == 2


def test_get_bus_is_a_singleton_with_default_sinks(monkeypatch):
    from modules.events import bus as bus_mod

    monkeypatch.setattr(bus_mod, "_bus", None)
    first = bus_mod.get_bus()
    assert first is bus_mod.get_bus() and len(first.sinks()) == len(sinks.DEFAULT_SINKS) + 4  # + chat_pulse, stream_sessions, bingo, overlay_numbers


def test_discord_replies_also_go_to_the_source_channel():
    here = [{"guild_id": "1", "channel_id": "10"}]
    assert sinks._result_with_origin(("Hi", ["twitch"]), "discord", here) == ("Hi", ["twitch"], here)
    assert sinks._result_with_origin(("Hi", [], [{"guild_id": "1", "channel_id": "10"}], "chat"), "discord", here) == (
        "Hi", [], here, "chat")
    merged = sinks._result_with_origin(("Hi", None, [{"guild_id": "2", "channel_id": "20"}]), "discord", here)
    assert merged == ("Hi", [], [{"guild_id": "2", "channel_id": "20"}, {"guild_id": "1", "channel_id": "10"}])
    assert sinks._result_with_origin("Hi", "kick") == ("Hi", ["kick"])


def test_discord_event_payloads_follow_the_setting():
    from modules import discord_service as ds
    from modules.chatbot_core import EventType

    fields = {"username": "mika", "message": "hi", "message_id": "300", "channel_id": "100", "guild_id": "200"}
    off = ds.build_discord_event("discord_message", fields)
    assert set(off.payloads) == {"connector"} and off.dedup_key == "discord:300"
    on = ds.build_discord_event("discord_message", fields, chatbot_events=True)
    chatbot = on.payloads["chatbot_events"]
    assert chatbot["events"][0][0] is EventType.DISCORD_MESSAGE and chatbot["lane"] == "discord"
    assert chatbot["origin_channels"][0]["channel_id"] == "100"
    join = ds.build_discord_event("discord_member_join", {"username": "bo", "guild_id": "200"}, chatbot_events=True)
    assert join.dedup_key == "" and join.payloads["chatbot_events"]["events"][0][0] is EventType.DISCORD_MEMBER_JOIN
    assert "origin_channels" not in join.payloads["chatbot_events"]


def test_discord_chatbot_events_run_off_the_callers_thread(monkeypatch):
    from modules import chatbot, chatbot_manager, discord_service as ds
    from modules.events.bus import EventBus

    threads, done = [], threading.Event()

    def process_event(etype, data):
        threads.append(threading.current_thread().name)
        done.set()

    monkeypatch.setattr(chatbot_manager, "get_manager", lambda: SimpleNamespace(process_event=process_event))
    monkeypatch.setattr(chatbot, "dispatch_process_event_result", lambda r, default_targets: None)
    b = EventBus()
    sinks.install_default_sinks(b)
    b.unregister("connector")
    b.publish(ds.build_discord_event("discord_member_join", {"username": "bo"}, chatbot_events=True))
    assert done.wait(5) and threads == ["EventLane-discord"]


def test_socket_sink_stamps_a_copy_and_keeps_the_producers_platform(bus, monkeypatch):
    from modules import web_engine

    sent = []
    monkeypatch.setattr(web_engine, "web_engine_instance", SimpleNamespace(safe_emit=lambda n, d: sent.append((n, d))))
    data = {"kind": "unlock", "platform": "steam"}
    ev = Event("game_tracker", "unlock", payloads={"socket": [("game_tracker_event", data), ("raw", "text")]})
    bus.publish(ev)
    assert sent == [("game_tracker_event", {"kind": "unlock", "platform": "steam", "event_id": ev.event_id}),
                    ("raw", "text")]
    assert data == {"kind": "unlock", "platform": "steam"}
    monkeypatch.setattr(web_engine, "web_engine_instance", None)
    bus.publish(Event("game_tracker", "unlock", payloads={"socket": [("x", {})]}))  # no overlay server: nothing
    assert len(sent) == 2


# ---------------------------------------------------------------------- Kick and YouTube viewers


@pytest.fixture
def entries(monkeypatch):
    """Giveaway entries and poll votes each message made; the chatbot answers commands."""
    from modules import chat_moderation, chatbot, chatbot_manager, giveaway_manager, poll_manager

    got = SimpleNamespace(giveaway=[], votes=[], starts=[], commands=[])
    monkeypatch.setattr(giveaway_manager, "get_giveaway_manager", lambda: SimpleNamespace(
        try_register_entry=lambda m: got.giveaway.append((m["platform"], m["message"]))))
    monkeypatch.setattr(poll_manager, "get_poll_manager", lambda: SimpleNamespace(
        try_register_vote=lambda m: got.votes.append((m["platform"], m["message"])),
        try_moderator_start=lambda m: got.starts.append(m["message"])))
    monkeypatch.setattr(chatbot, "deliver_chatbot_output", lambda *a, **kw: True)

    def command(msg):
        got.commands.append(msg["message"])
        return ("", "cmd", []) if msg["message"] == "!cmd" else None

    monkeypatch.setattr(chatbot_manager, "get_manager", lambda: SimpleNamespace(process_chat_message=command))
    moderation = SimpleNamespace(check=lambda m: "caught" if "bad" in m["message"] else None, act_on_youtube=lambda v, m: None)
    monkeypatch.setattr(chat_moderation, "get_moderation", lambda: moderation)
    return got


def _chat(platform, text, *, commands=True, own=False):
    msg = {"message": text, "username": "Ann", "user_id": "5", "platform": platform}
    payloads = {"gate": {"msg": msg, "mode": "check"}}
    if commands:
        payloads["chat_command"] = {"msg": msg, "origin": platform}
    if not own:
        payloads["connector"] = {"events": [], "fire_when_blocked": True}
    return Event(platform, "chat", payloads=payloads)


@pytest.mark.parametrize("commands", [True, False])
@pytest.mark.parametrize("platform,votes", [("kick", True), ("youtube", False)])
def test_viewers_enter_and_vote_with_and_without_chat_commands(bus, entries, platform, votes, commands):
    for text in ("!enter", "bad !enter"):
        bus.publish(_chat(platform, text, commands=commands))
    bus.publish(_chat(platform, "own words", commands=commands, own=True))
    assert entries.giveaway == [(platform, "!enter")]
    assert entries.votes == ([(platform, "!enter")] if votes else [])  # youtube.py counts its own votes


def test_a_command_is_no_giveaway_entry_but_can_vote(bus, entries):
    bus.publish(_chat("kick", "!cmd"))
    assert entries.commands == ["!cmd"] and entries.giveaway == [] and entries.votes == [("kick", "!cmd")]


def test_twitch_and_discord_messages_are_not_entered_here(bus, entries):
    for platform in ("twitch", "discord"):
        bus.publish(_chat(platform, "!enter"))
        bus.publish(_chat(platform, "!enter", commands=False))
    assert entries.giveaway == [] and entries.votes == []


def test_the_gate_blocks_a_youtube_message_and_passes_it_on_for_action(bus, monkeypatch):
    from modules import chat_moderation

    acted = []
    monkeypatch.setattr(chat_moderation, "get_moderation", lambda: SimpleNamespace(
        check=lambda m: "caught", act_on_youtube=lambda verdict, m: acted.append((verdict, m["message"]))))
    for platform in ("kick", "youtube"):
        ev = _chat(platform, "x")
        assert bus.publish(ev).blocked
    assert acted == [("caught", "x")]


def test_kick_gifts_reach_a_running_game_with_the_chatbot_events_off(bus, monkeypatch):
    from modules import minigames

    seen = []
    monkeypatch.setattr(minigames, "get_minigames", lambda: SimpleNamespace(on_event=lambda et, d: seen.append((et, d["user_id"]))))
    bus.publish(Event("kick", "gift", user_id="5", payloads={"connector": {"events": [
        {"event_type": "kick_gift_subscription", "username": "Ann", "count": 2}, {"event_type": "kick_follow"}]}}))
    bus.publish(Event("kick", "follow", payloads={"connector": {"events": [{"event_type": "kick_follow"}]}}))
    assert seen == [("kick_gift_subscription", "5")]


def test_a_kick_gift_counts_once_when_the_chatbot_gets_it_too(monkeypatch):
    from modules import minigames
    from modules.chatbot_core import EventType
    from modules.chatbot_manager import ChatbotManager

    seen = []
    monkeypatch.setattr(minigames, "get_minigames", lambda: SimpleNamespace(on_event=lambda et, d: seen.append(et)))
    manager = ChatbotManager.__new__(ChatbotManager)
    manager.events, manager._lock = {}, threading.RLock()
    manager.process_event(EventType.KICK_KICKS, {"amount": 5})
    manager.process_event(EventType.BITS, {"amount": 5})
    assert seen == ["bits"]


def test_a_late_reply_goes_to_the_platform_the_event_came_from(bus, monkeypatch):
    """A reply with a lookup is sent from another thread, long after process_event returned."""
    from modules import chatbot, chatbot_lookups, chatbot_manager
    from modules.chatbot_core import ChatEvent
    from modules.chatbot_manager import ChatbotManager

    sent, done = [], threading.Event()
    monkeypatch.setattr(chatbot, "deliver_chatbot_output", lambda text, targets=None, **kw: (
        sent.append((text, list(targets), kw["discord_channels"])), done.set()))
    monkeypatch.setattr(chatbot_lookups, "run_lookup_blocking", lambda lookup, ctx, kind: {"lookup_ok": True, "temp": "20C"})
    manager = ChatbotManager.__new__(ChatbotManager)
    manager._lock, manager._save_data = threading.RLock(), lambda: None
    monkeypatch.setattr(chatbot_manager, "get_manager", lambda: manager)
    channel = {"guild_id": "1", "channel_id": "2"}
    for platform, kind, extra, expected in (
            ("kick", "kick_follow", {}, ("It is 20C", ["twitch", "kick"], [])),
            ("discord", "discord_member_join", {"origin_channels": [channel]}, ("It is 20C", ["twitch"], [channel]))):
        manager.events = {"e": ChatEvent.from_dict({"event_id": "e", "name": "e", "event_type": kind, "enabled": True,
                                                    "response_text": "It is {temp}", "lookup": {"id": "weather"},
                                                    "reply_targets": ["twitch"]})}
        sent.clear()
        done.clear()
        bus.publish(Event(platform, "x", payloads={"chatbot_events": {"events": [(kind, {"username": "Ann"})], **extra}}))
        assert done.wait(5) and sent == [expected]


def test_events_before_the_connectors_run_are_handed_to_them(bus, monkeypatch):
    from modules import connector_manager

    held, queued = [], []
    manager = SimpleNamespace(is_running=False, hold_event=lambda d: held.append(d["event_type"]) or True,
                              _schedule_event_on_connector_loop=lambda d: queued.append(d["event_type"]) or True)
    monkeypatch.setattr(connector_manager, "get_manager", lambda: manager)

    def send(name):
        bus.publish(Event("kick", "x", payloads={"connector": {"events": [{"event_type": name}]}}))

    send("a")
    manager.is_running = True
    send("b")
    manager._schedule_event_on_connector_loop = lambda d: False  # the loop isn't up yet
    send("c")
    assert held == ["a", "c"] and queued == ["b"]


def test_an_alert_with_nothing_to_play_is_only_kept_for_a_replay(bus, monkeypatch):
    from modules import alert_processor, alertutils, web_engine

    stored = []
    monkeypatch.setattr(web_engine, "web_engine_instance", None)
    monkeypatch.setattr(alertutils.alert_state_manager, "store_completed_alert", lambda aid, d: stored.append((aid, d)))
    monkeypatch.setattr(alert_processor, "enqueue_alert", lambda obj: pytest.fail("nothing to play"))
    ev = Event("kick", "reward", payloads={"alert": {"alert_id": "A1", "obj": None, "stored": {"type": "points"}}})
    bus.publish(ev)
    assert stored == [("A1", {"type": "points", "event_id": ev.event_id})]
