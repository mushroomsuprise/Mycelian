# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Background work for the statistics: one thread that runs small jobs when they are due.

Jobs look up viewer names, read clips and emote lists, and take samples of the channel. Each one is
a function that gets a :class:`Context` and may return how many seconds to wait until its next turn.
A job that fails is tried again later and never stops the others.
"""

from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple, Union
from urllib.parse import urlencode

logger = logging.getLogger(__name__)

RETRY_S = 300.0      # after a failure
LONGEST_WAIT_S = 30.0
HELIX_TIMEOUT_S = 15.0

Params = Union[Mapping[str, Any], Sequence[Tuple[str, Any]]]


@dataclass
class Context:
    """What a job may need: the statistics, and a way to notice that Mycelian is closing."""

    manager: Any
    stop: threading.Event

    def pause(self, seconds: float) -> bool:
        """Wait a little between two requests. True when it's time to stop."""
        return self.stop.wait(seconds)


@dataclass
class Job:
    name: str
    every: float
    run: Callable[[Context], Optional[float]]
    due: float = 0.0
    running: bool = False


class StatisticsJobs:
    def __init__(self, manager: Any, jobs: Sequence[Job], clock: Callable[[], float] = time.monotonic,
                 name: str = "StatisticsJobs") -> None:
        self.name = name
        self.jobs = list(jobs)
        self.stop_event = threading.Event()
        self._wake = threading.Event()
        self._clock = clock
        self.manager = manager
        self._context = Context(manager, self.stop_event)
        self._thread: Optional[threading.Thread] = None

    def tick(self) -> None:
        """Run every job that is due."""
        for job in self.jobs:
            if self.stop_event.is_set():
                return
            if self._clock() < job.due:
                continue
            job.running = True
            job.due = float("inf")  # soon() during the run moves it forward again
            try:
                wait = job.run(self._context)
            except Exception:
                logger.warning("Statistics: %s failed", job.name, exc_info=True)
                wait = RETRY_S
            job.due = min(job.due, self._clock() + (job.every if wait is None else wait))
            job.running = False

    def busy(self, name: str) -> bool:
        """Whether a job runs now or is next in line."""
        return any(job.name == name and (job.running or job.due <= self._clock()) for job in self.jobs)

    def soon(self, name: str, after: float = 0.0) -> None:
        """Run a job now, or *after* some seconds."""
        for job in self.jobs:
            if job.name == name:
                job.due = min(job.due, self._clock() + after)
        self._wake.set()

    def _loop(self) -> None:
        while not self.stop_event.is_set():
            self._wake.clear()
            self.tick()
            wait = min([job.due for job in self.jobs], default=0.0) - self._clock()
            self._wake.wait(max(0.5, min(LONGEST_WAIT_S, wait)))

    def start(self) -> None:
        if self._thread is None:
            self._thread = threading.Thread(target=self._loop, name=self.name, daemon=True)
            self._thread.start()

    def stop(self, timeout: float = 3.0) -> None:
        self.stop_event.set()
        self._wake.set()
        if self._thread is not None and self._thread is not threading.current_thread():
            self._thread.join(timeout)


# ----- Twitch ---------------------------------------------------------------------------------


def twitch_ready() -> bool:
    from . import chatbot_lookups as cl

    return bool(getattr(cl._api(), "is_connected", False) and cl.broadcaster_id())


def helix(path: str, params: Params) -> Optional[Dict[str, Any]]:
    """Twitch's answer, or None when it can't be asked right now. A list of pairs may repeat a key."""
    from . import chatbot_lookups as cl

    pairs = list(params.items()) if isinstance(params, Mapping) else list(params)
    try:
        data = cl.run_blocking(lambda: cl._get(f"{path}?{urlencode(pairs)}", {}), HELIX_TIMEOUT_S)
    except Exception as exc:
        logger.debug("Twitch %s could not be read: %s", path, exc)
        return None
    return data if isinstance(data, dict) else None


def rows(data: Optional[Dict[str, Any]]) -> List[Dict[str, Any]]:
    return [r for r in (data or {}).get("data") or [] if isinstance(r, dict)]


# ----- service --------------------------------------------------------------------------------

_services: List[StatisticsJobs] = []


def _all_jobs() -> List[Job]:
    from . import channel_history, clip_stats, emote_catalog, viewer_conversion

    return [
        Job("viewers", viewer_conversion.EVERY_S, viewer_conversion.run),
        Job("emote_lists", emote_catalog.IDLE_S, emote_catalog.run),
        Job("clips", clip_stats.EVERY_S, clip_stats.run),
        Job("channel", channel_history.IDLE_S, channel_history.sample),
        Job("streams", channel_history.IMPORT_S, channel_history.import_streams),
    ]


def _chat_jobs() -> List[Job]:
    """On a thread of their own, so a slow lookup never holds them up."""
    from . import chat_stats

    return [Job("chat", chat_stats.EVERY_S, chat_stats.run)]


def start_statistics_jobs() -> None:
    if _services:
        return
    from .statistics_manager import get_statistics_manager

    manager = get_statistics_manager()
    if not manager._stats_db_initialized:
        return
    _services.extend((StatisticsJobs(manager, _all_jobs()), StatisticsJobs(manager, _chat_jobs(), name="StatisticsChat")))
    for service in _services:
        service.start()


def stop_statistics_jobs() -> None:
    services, _services[:] = list(_services), []
    for service in services:
        service.stop()
    if services:
        from . import chat_stats

        chat_stats.count(services[0].manager)  # what was said in the last moments


def run_soon(name: str, after: float = 0.0) -> None:
    for service in list(_services):
        service.soon(name, after)


def busy(name: str) -> bool:
    """Whether a job runs now or is about to. False once it finished, also when it failed."""
    return any(service.busy(name) for service in list(_services))
