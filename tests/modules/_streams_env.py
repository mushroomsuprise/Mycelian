# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Finished streams as ``stream_sessions`` keeps them, copied into a scratch statistics database."""

from __future__ import annotations

import threading

from modules import channel_history, stream_sessions, viewer_conversion
from modules.statistics_jobs import Context

HOUR = 3600.0


def session(started, hours=2.0, categories=(), platforms=("twitch",), viewers=(), other=None, **more):
    """*categories*: (hours in, platform, ID, name). *viewers*: (hours in, count) of Twitch."""
    counts = [n for _h, n in viewers]
    out = {"id": f"s{int(started)}", "started": started, "ended": started + hours * HOUR, "platforms": list(platforms), "changes": [],
           "clips": [], "markers": [], "totals": {},
           "viewers": {"peak": max(counts), "sum": sum(counts), "n": len(counts),
                       "points": [[int(started + h * HOUR), n] for h, n in viewers]} if counts else {},
           "categories": [{"t": started + h * HOUR, "platform": p, "id": i, "name": name} for h, p, i, name in categories], **more}
    if other:
        out["other_viewers"] = {p: {"points": [[int(started + h * HOUR), n] for h, n in points]} for p, points in other.items()}
    return out


def importer(monkeypatch, manager):
    """A function that copies the given sessions."""
    context = Context(manager, threading.Event())
    monkeypatch.setattr(viewer_conversion, "is_done", lambda mgr: True)

    def run(*sessions):
        monkeypatch.setattr(stream_sessions, "history", lambda: list(sessions))
        return channel_history.import_streams(context)

    return run
