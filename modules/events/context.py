# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""The event being handled right now, for producers that fan out over many helper calls.

Twitch handlers reach their destinations through many small helpers (some after an await,
some from a task the handler starts). Rather than threading the :class:`Event` through every
call, the handler opens :func:`event_scope` and the helpers call :func:`stamp_current` /
:func:`current_event`. A :class:`contextvars.ContextVar` is used, so concurrent handlers on
one asyncio loop never see each other's event, and tasks started inside the scope keep it.
"""

from __future__ import annotations

import contextlib
import contextvars
from typing import Any, Dict, Iterator, Optional

from .model import Event

_current: "contextvars.ContextVar[Optional[Event]]" = contextvars.ContextVar("mycelian_current_event",
                                                                              default=None)


def current_event() -> Optional[Event]:
    return _current.get()


@contextlib.contextmanager
def event_scope(ev: Event) -> Iterator[Event]:
    token = _current.set(ev)
    try:
        yield ev
    finally:
        _current.reset(token)


def stamp_current(payload: Dict[str, Any], *, platform: bool = False) -> Dict[str, Any]:
    """Add the current event's ``event_id`` (and ``platform``) to *payload*, in place.

    Keys already present are kept. Outside an event *payload* is returned unchanged.
    """
    ev = _current.get()
    if ev is not None and isinstance(payload, dict):
        ev.stamp(payload, platform=platform)
    return payload
