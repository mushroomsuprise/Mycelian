# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Replies with a custom variable that asks Twitch: the wait never holds the chatbot lock or Twitch's event loop,
and replies still come in order."""

from __future__ import annotations

import asyncio
import sys
import threading
import time
from pathlib import Path

import pytest

for _path in (str(Path(__file__).resolve().parents[2]), str(Path(__file__).resolve().parent)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

from _chatbot_manager_fakes import _cmd, _evt, env  # noqa: E402,F401
from modules import chatbot, chatbot_custom_variables as cv, chatbot_lookups as cl, song_requests, twitch  # noqa: E402
from modules.chatbot_core import EventType  # noqa: E402

VIEWERS = {"kind": "twitch", "params": {"source": "lookup", "lookup": "uptime", "field": "viewer_count"}}
BUSY = {"kind": "if", "params": {"left": "{custom_viewers}", "op": "greater", "right": "3", "then": "busy", "else": "quiet"}}


@pytest.fixture
def slow(env, monkeypatch):  # noqa: F811
    """A manager whose Twitch answers take 0.3 s. ``asked`` holds (thread, was the lock free) per request."""
    env.m = env.make()
    env.m.commands.clear()
    env.m.events.clear()
    env.asked, env.sent = [], []
    monkeypatch.setattr(cv, "_cache", {"custom_viewers": VIEWERS, "custom_busy": BUSY, "custom_plain": {
        "kind": "text", "params": {"template": "hello"}}})
    monkeypatch.setattr(cv, "_twitch_cache", {})

    def lookup(config, context=None, **kw):
        free = []
        other = threading.Thread(target=lambda: free.append(env.m._lock.acquire(timeout=0.2) and (env.m._lock.release() or True)))
        other.start()
        other.join()
        env.asked.append((threading.current_thread().name, free[0]))
        time.sleep(0.3)
        return {"lookup_ok": True, "viewer_count": "5"}

    monkeypatch.setattr(cl, "run_lookup_blocking", lookup)
    monkeypatch.setattr(chatbot, "deliver_chatbot_output", lambda text, *a, **k: env.sent.append(text) or True)
    monkeypatch.setattr(twitch, "get_chatbot_manager", lambda: env.m)
    monkeypatch.setattr(song_requests, "_instance", song_requests.SongRequests(spotify=lambda: None))
    song_requests.get_song_requests().load()
    return env


async def longest_pause(work):
    """Run *work* and return the longest time this loop stood still."""
    ticks = []

    async def beat():
        while True:
            ticks.append(time.monotonic())
            await asyncio.sleep(0.01)

    beating = asyncio.create_task(beat())
    await asyncio.sleep(0.03)
    await work()
    await asyncio.sleep(0.03)
    beating.cancel()
    return max(b - a for a, b in zip(ticks, ticks[1:]))


def test_which_replies_ask_twitch(slow):
    assert cv.uses_twitch_data("{custom_viewers} watching") and cv.uses_twitch_data("", "It is {custom_busy}")
    assert not cv.uses_twitch_data("{custom_plain} {username}", None) and not cv.uses_twitch_data("{custom_gone}")


def test_messages_that_ask_twitch_go_to_the_lane(slow):
    slow.m.commands.update(v=_cmd("v", "viewers", response_text="{custom_viewers}"), p=_cmd("p", "plain", response_text="{custom_plain}"))
    assert slow.m.message_may_call_api({"message": "!viewers"})
    assert not slow.m.message_may_call_api({"message": "!plain"}) and not slow.m.message_may_call_api({"message": "hi"})
    slow.m.events["c"] = _evt("c", "chat_message", response_text="{custom_busy}", chat_message_text="hi")
    assert slow.m.message_may_call_api({"message": "hi"})
    slow.m.events["c"].enabled = False
    assert not slow.m.message_may_call_api({"message": "hi"})


def test_a_command_waits_for_twitch_without_the_lock(slow):
    slow.m.commands["v"] = _cmd("v", "viewers", command_type="counter", response_text="{count}: {custom_viewers} watching")
    result = slow.m.process_chat_message({"username": "Al", "user_id": "1", "message": "!viewers"})
    assert result[0] == "1: 5 watching" and [free for _thread, free in slow.asked] == [True]


def test_a_follow_reply_does_not_stop_the_twitch_loop_and_keeps_its_place(slow):
    slow.m.events.update(
        a=_evt("a", "follow", response_text="first"), b=_evt("b", "follow", response_text="{custom_viewers} watching"),
        c=_evt("c", "follow", response_text="third"), d=_evt("d", "raid", response_text="raid"))

    async def work():
        twitch._notify_chatbot_event(EventType.FOLLOW, {"username": "Al", "source": "twitch"})
        twitch._notify_chatbot_event(EventType.RAID, {"username": "Bo", "source": "twitch"})
        await twitch.wait_for_chatbot_lane()

    assert asyncio.run(longest_pause(work)) < 0.2
    assert slow.sent == ["first", "5 watching", "third", "raid"]
    assert slow.asked == [("ChatbotLane", True)]


def test_elsewhere_the_caller_gets_the_replies_as_before(slow):
    slow.m.events["b"] = _evt("b", "follow", response_text="{custom_viewers} watching")
    assert slow.m.process_event(EventType.FOLLOW, {"username": "Al"})[0] == "5 watching"
    assert slow.asked[0][1] is True


def test_a_timer_waits_for_twitch_without_the_lock(slow, monkeypatch):
    monkeypatch.setattr(chatbot, "is_chatbot_connected", lambda: True)
    event = _evt("t", "interval", interval=60, response_text="{custom_viewers} watching")
    assert slow.m._fire_timer_event(event, {"username": "System"})
    assert slow.sent == ["5 watching"] and slow.asked[0][1] is True
