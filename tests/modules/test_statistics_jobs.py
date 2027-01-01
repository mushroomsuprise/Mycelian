# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""statistics_jobs: jobs run when due, a failing one doesn't stop the others, and closing is quick."""

from __future__ import annotations

import time

import pytest

from modules import chatbot_lookups as cl
from modules import statistics_jobs as sj
from modules.statistics_jobs import Job, StatisticsJobs


class Clock:
    now = 0.0

    def __call__(self):
        return self.now


def test_jobs_run_when_due_and_a_failure_stops_nobody():
    clock, ran = Clock(), []

    def broken(ctx):
        ran.append("broken")
        raise ValueError("no")

    jobs = StatisticsJobs("mgr", [Job("broken", 60, broken), Job("fine", 60, lambda ctx: ran.append(ctx.manager)),
                                  Job("own pace", 60, lambda ctx: ran.append("pace") or 10.0)], clock)
    jobs.tick()
    assert ran == ["broken", "mgr", "pace"]
    clock.now = 11
    jobs.tick()
    assert ran[3:] == ["pace"]
    jobs.soon("fine")
    jobs.tick()
    assert ran[4:] == ["mgr"]
    clock.now = sj.RETRY_S + 1
    ran.clear()
    jobs.tick()
    assert "broken" in ran


def test_a_job_asked_for_while_it_runs_runs_again():
    clock, ran = Clock(), []
    jobs = StatisticsJobs(None, [], clock)

    def job(ctx):
        ran.append(1)
        if len(ran) == 1:
            jobs.soon("again")

    jobs.jobs.append(Job("again", 999, job))
    jobs.tick()
    jobs.tick()
    jobs.tick()
    assert len(ran) == 2


def test_stop_ends_a_waiting_job_at_once():
    started = []
    jobs = StatisticsJobs(None, [Job("slow", 1, lambda ctx: started.append(1) or ctx.pause(30))])
    jobs.start()
    until = time.time() + 5
    while not started and time.time() < until:
        time.sleep(0.01)
    before = time.time()
    jobs.stop()
    assert started and time.time() - before < 2 and not jobs._thread.is_alive()


@pytest.fixture
def twitch(monkeypatch):
    calls = []

    class Api:
        is_connected = True
        user_id = "42"

        async def generic_api_call(self, url, method, params=None, json_data=None):
            calls.append(url)
            return {"data": [{"id": "1"}, "junk"]}

    monkeypatch.setattr(cl, "_api", lambda: Api())
    return calls


def test_helix_repeats_keys_and_returns_rows(twitch):
    assert sj.twitch_ready()
    assert sj.rows(sj.helix("/users", [("id", "1"), ("id", "2")])) == [{"id": "1"}]
    assert twitch == ["https://api.twitch.tv/helix/users?id=1&id=2"]


def test_helix_without_twitch_is_none(monkeypatch):
    monkeypatch.setattr(cl, "_api", lambda: None)
    assert not sj.twitch_ready() and sj.helix("/users", {"id": "1"}) is None and sj.rows(None) == []


def test_the_service_starts_once_and_counts_the_last_messages_when_it_stops(monkeypatch):
    from modules import chat_stats, statistics_manager

    counted, manager = [], type("M", (), {"_stats_db_initialized": False})()
    monkeypatch.setattr(statistics_manager, "get_statistics_manager", lambda: manager)
    monkeypatch.setattr(sj, "_all_jobs", lambda: [Job("names", 999, lambda ctx: None)])
    monkeypatch.setattr(chat_stats, "run", lambda ctx: None)
    monkeypatch.setattr(chat_stats, "count", counted.append)
    sj.start_statistics_jobs()
    assert sj._services == []  # statistics have no database
    manager._stats_db_initialized = True
    sj.start_statistics_jobs()
    sj.start_statistics_jobs()
    running = list(sj._services)
    sj.run_soon("names")
    sj.stop_statistics_jobs()
    sj.stop_statistics_jobs()
    assert len(running) == 2 and not any(s._thread.is_alive() for s in running) and counted == [manager]
    sj.run_soon("names")  # nothing runs: no error


def test_busy_until_a_job_finished_or_failed(monkeypatch):
    now, seen = [10.0], []

    def work(_context):
        seen.append(sj.busy("clips"))
        if len(seen) == 2:
            raise RuntimeError("no answer")

    jobs = StatisticsJobs(None, [Job("clips", 100, work)], clock=lambda: now[0])
    monkeypatch.setattr(sj, "_services", [jobs])
    assert sj.busy("clips") and not sj.busy("other")
    for _ in range(2):
        jobs.tick()
        assert not sj.busy("clips")
        jobs.soon("clips")
        assert sj.busy("clips")
    assert seen == [True, True]
    monkeypatch.setattr(sj, "_services", [])
    assert not sj.busy("clips")


def test_every_job_has_its_own_name():
    names = [job.name for job in sj._all_jobs() + sj._chat_jobs()]
    assert len(names) == len(set(names)) and {"viewers", "emote_lists", "chat"} <= set(names)
