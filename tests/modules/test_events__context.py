# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""The current-event context Twitch handlers use to stamp ids on what they send."""

from __future__ import annotations

import asyncio

from modules.events import Event, current_event, event_scope, stamp_current


def test_stamp_current_outside_an_event_changes_nothing():
    payload = {"a": 1}
    assert stamp_current(payload) is payload and payload == {"a": 1}
    assert current_event() is None


def test_stamp_current_inside_an_event_keeps_existing_keys():
    ev = Event(platform="twitch", kind="follow")
    with event_scope(ev):
        assert current_event() is ev
        assert stamp_current({"a": 1}) == {"a": 1, "event_id": ev.event_id}
        assert stamp_current({"event_id": "mine"}, platform=True) == {"event_id": "mine", "platform": "twitch"}
        assert stamp_current("not a dict") == "not a dict"
    assert current_event() is None


def test_concurrent_handlers_and_their_tasks_keep_their_own_event():
    seen = {}

    async def handler(name):
        ev = Event(platform="twitch", kind=name)
        with event_scope(ev):
            await asyncio.sleep(0)

            async def later():
                await asyncio.sleep(0.01)
                seen[name + "_task"] = current_event()

            task = asyncio.create_task(later())
            await asyncio.sleep(0)
            seen[name] = current_event()
        await task
        return ev

    async def main():
        return await asyncio.gather(handler("a"), handler("b"))

    a, b = asyncio.run(main())
    assert seen["a"] is a and seen["b"] is b
    assert seen["a_task"] is a and seen["b_task"] is b  # tasks started in the scope keep it
