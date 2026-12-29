# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Ordered chatbot lanes: failing jobs, nested work, the job's event loop and the lane registry."""

from __future__ import annotations

import asyncio
import threading
import time

import pytest

from modules.events import lanes


def _wait_idle(lane, timeout=5.0):
    # A job's future resolves just before the lane counts it as finished.
    deadline = time.monotonic() + timeout
    while lane.busy() and time.monotonic() < deadline:
        time.sleep(0.005)
    return not lane.busy()


def test_failing_job_reports_its_error_and_the_lane_keeps_working():
    lane = lanes.OrderedLane("fail-test")

    def boom():
        raise ValueError("nope")

    failed, after = lane.submit(boom), lane.submit(lambda: "still here")
    with pytest.raises(ValueError, match="nope"):
        failed.result(timeout=5)
    assert after.result(timeout=5) == "still here"
    assert _wait_idle(lane)


def test_lane_is_busy_until_its_job_finishes():
    lane = lanes.OrderedLane("busy-test")
    assert not lane.busy()
    release = threading.Event()
    future = lane.submit(lambda: release.wait(5))
    try:
        assert lane.busy()
    finally:
        release.set()
    assert future.result(timeout=5) is True
    assert _wait_idle(lane)


def test_nested_work_runs_inline_instead_of_deadlocking():
    lane = lanes.OrderedLane("nested-test")
    order = []

    def outer():
        order.append("start")
        lane.run(lambda: order.append(("nested", lane.on_lane_thread())))
        order.append("end")

    lane.submit(outer).result(timeout=5)
    assert order == ["start", ("nested", True), "end"]
    assert not lane.on_lane_thread()


def test_jobs_share_one_thread_and_one_running_loop():
    lane = lanes.OrderedLane("loop-test")

    def job():
        return threading.current_thread(), asyncio.get_running_loop()

    first, second = lane.submit(job).result(timeout=5), lane.submit(job).result(timeout=5)
    assert first == second
    assert first[0] is not threading.current_thread() and first[0].daemon


def test_get_lane_returns_one_lane_per_name(monkeypatch):
    monkeypatch.setattr(lanes, "_lanes", {})
    a = lanes.get_lane("a")
    assert lanes.get_lane("a") is a and a.name == "a"
    assert lanes.get_lane("b") is not a


@pytest.mark.parametrize("name", [None, "", lanes.INLINE])
def test_no_lane_name_runs_on_the_callers_thread(monkeypatch, name):
    monkeypatch.setattr(lanes, "_lanes", {})
    ran_on = []
    lanes.run_on_lane(name, lambda: ran_on.append(threading.current_thread()))
    assert ran_on == [threading.current_thread()]
    assert lanes._lanes == {}  # no worker was started for it


@pytest.mark.parametrize("lane_class", ["OrderedLane", "_ChatbotLane"])
def test_a_waiter_that_gave_up_does_not_stop_the_lane(lane_class):
    from modules import twitch

    lane = lanes.OrderedLane("cancel-test") if lane_class == "OrderedLane" else twitch._ChatbotLane()
    release = threading.Event()
    ran = []
    lane.submit(lambda: release.wait(5))
    given_up = lane.submit(lambda: ran.append("given up"))
    after = lane.submit(lambda: ran.append("after"))
    assert given_up.cancel()
    release.set()
    after.result(timeout=5)
    assert ran == ["after"]
    assert _wait_idle(lane)
