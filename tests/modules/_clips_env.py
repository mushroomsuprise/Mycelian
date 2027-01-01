# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""A stand-in for Twitch's clip search with its limits: 100 per page, the most viewed first, 1,000 per search."""

from __future__ import annotations

import threading
from datetime import datetime, timezone

from modules import chatbot_lookups, statistics_jobs
from modules.statistics_jobs import Context


def iso(ts):
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class ClipTwitch:
    def __init__(self, monkeypatch, manager):
        self.clips, self.calls, self.down, self.channel, self.created = [], [], False, "42", "2020-01-01T00:00:00Z"
        self.stop = threading.Event()
        self.fail_after = None
        self.context = Context(manager, self.stop)
        self.context.pause = lambda seconds: self.stop.is_set()
        monkeypatch.setattr(statistics_jobs, "helix", self.helix)
        monkeypatch.setattr(statistics_jobs, "twitch_ready", lambda: bool(self.channel))
        monkeypatch.setattr(chatbot_lookups, "broadcaster_id", lambda: self.channel)

    def add(self, when, creator="7", name="Ann", views=1, game="33", title="A clip", duration=30.0):
        self.clips.append({
            "id": f"Clip{len(self.clips)}", "url": f"https://clips.twitch.tv/Clip{len(self.clips)}", "broadcaster_id": "42",
            "creator_id": creator, "creator_name": name, "game_id": game, "title": title, "view_count": views, "created_at": iso(when),
            "thumbnail_url": "https://clips-media-assets2.twitch.tv/x.jpg", "duration": duration, "video_id": "", "is_featured": False})

    def helix(self, path, params):
        pairs = list(params.items()) if isinstance(params, dict) else list(params)
        self.calls.append((path, pairs))
        if self.down or (self.fail_after is not None and len(self.calls) > self.fail_after):
            return None
        if path == "/users":
            return {"data": [{"id": "42", "login": "me", "created_at": self.created}]}
        if path == "/games":
            return {"data": [{"id": i, "name": f"Game {i}", "box_art_url": f"https://static-cdn.jtvnw.net/ttv-boxart/{i}-{{width}}x{{height}}.jpg"}
                             for _k, i in pairs if i != "404"]}
        query = dict(pairs)
        assert path == "/clips" and query["first"] == "100"
        found = [c for c in self.clips if query["started_at"] <= c["created_at"] <= query["ended_at"]]
        found = sorted(found, key=lambda c: -c["view_count"])[:1000]
        at = int(query.get("after") or 0)
        more = at + 100 < len(found)
        return {"data": found[at:at + 100], "pagination": {"cursor": str(at + 100)} if more else {}}
