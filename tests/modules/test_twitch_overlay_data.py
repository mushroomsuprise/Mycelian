# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Twitch schedule and clips for overlays (modules/twitch_overlay_data.py)."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from modules import chatbot_lookups as cl, twitch_goals, twitch_overlay_data as tod  # noqa: E402


@pytest.fixture
def twitch(monkeypatch):
    """Answers per path; a HelixError is raised. Every request is recorded."""
    answers, asked = {}, []

    async def helix_request(method, url, params=None, json_data=None, headers=None):
        path = url[len(cl.HELIX):]
        asked.append((method, path, dict(params or {})))
        answer = answers.get(path, {"data": []})
        if isinstance(answer, Exception):
            raise answer
        return 200, answer

    monkeypatch.setattr(cl, "helix_request", helix_request)
    monkeypatch.setattr(cl, "broadcaster_id", lambda: "42")
    monkeypatch.setattr(twitch_goals, "scope_status", lambda scope="": "ok")
    tod.clear_cache()
    yield answers, asked
    tod.clear_cache()


def clip(n, **extra):
    return {"id": f"Clip{n}", "title": f"T{n}", "creator_name": "Mika", "game_id": "9", "view_count": 100 - n, "duration": 20.5,
            "created_at": f"2026-01-{n:02d}T00:00:00Z", "url": f"https://clips.twitch.tv/Clip{n}",
            "embed_url": f"https://clips.twitch.tv/embed?clip=Clip{n}", "broadcaster_id": "42", **extra}


def test_schedule_is_read_once_and_kept(twitch):
    answers, asked = twitch
    answers["/schedule"] = {"data": {"segments": [
        {"start_time": "2026-01-05T19:00:00Z", "end_time": None, "title": "Farm", "category": None, "canceled_until": None},
        {"start_time": "2026-01-06T19:00:00Z", "end_time": "2026-01-06T21:00:00Z", "title": "", "category": {"id": "1", "name": "Art"},
         "canceled_until": "2026-01-06T21:00:00Z"}, {"title": "no start"}],
        "vacation": {"start_time": "2026-02-01T00:00:00Z", "end_time": "2026-02-08T00:00:00Z"}}}
    got = tod.schedule()
    assert got["ok"] and tod.schedule() == got and len(asked) == 1
    assert got["segments"] == [
        {"start": "2026-01-05T19:00:00Z", "end": "", "title": "Farm", "category": "", "cancelled": False},
        {"start": "2026-01-06T19:00:00Z", "end": "2026-01-06T21:00:00Z", "title": "", "category": "Art", "cancelled": True}]
    assert got["vacation"]["end"] == "2026-02-08T00:00:00Z"


def test_no_schedule_is_an_empty_one_but_a_failure_is_asked_again(twitch, monkeypatch):
    answers, asked = twitch
    answers["/schedule"] = cl.HelixError(500, "oops")
    assert tod.schedule() == {"ok": False, "reason": "error"}
    answers["/schedule"] = cl.HelixError(404, "segments were not found")
    assert tod.schedule() == {"ok": True, "segments": [], "vacation": None} and len(asked) == 2
    monkeypatch.setattr(cl, "broadcaster_id", lambda: "")
    assert tod.schedule() == {"ok": False, "reason": "not_connected"}


def test_own_clips_with_period_order_and_count(twitch):
    answers, asked = twitch
    answers["/clips"] = {"data": [clip(1), clip(2), clip(3)]}
    answers["/games"] = {"data": [{"id": "9", "name": "Stardew"}]}
    top = tod.clips({"order": "top", "period": "7", "count": 2})
    assert [c["id"] for c in top["clips"]] == ["Clip1", "Clip2"]
    assert top["clips"][0]["own"] and top["clips"][0]["category"] == "Stardew" and top["clips"][0]["duration"] == 20.5
    params = asked[0][2]
    assert params["broadcaster_id"] == "42" and params["first"] == "2" and params["started_at"] < params["ended_at"]
    assert [c["id"] for c in tod.clips({"order": "new", "period": "all", "count": 2})["clips"]] == ["Clip3", "Clip2"]
    assert asked[2][2] == {"broadcaster_id": "42", "first": "100"}, "any time has no dates"
    before = len(asked)
    assert len(tod.clips({"order": "random", "period": "all", "count": "junk"})["clips"]) == 3
    assert len(asked) == before, "the same list is used again"


def test_another_channels_clips_and_an_unknown_channel(twitch):
    answers, asked = twitch
    answers["/users"] = {"data": [{"id": "77"}]}
    answers["/clips"] = {"data": [clip(1, broadcaster_id="77")]}
    assert tod.clips({"channel": "https://twitch.tv/Someone"})["clips"][0]["own"] is False
    assert asked[0][2] == {"login": "someone"} and asked[1][2]["broadcaster_id"] == "77"
    answers["/users"] = {"data": []}
    assert tod.clips({"channel": "nobody"}) == {"ok": False, "reason": "not_found", "clips": []}


@pytest.mark.parametrize("text, wanted", [
    ("https://clips.twitch.tv/BraveSwan-Ab_1", "BraveSwan-Ab_1"), ("https://www.twitch.tv/mika/clip/BraveSwan?x=1", "BraveSwan"),
    ("https://clips.twitch.tv/embed?clip=BraveSwan", "BraveSwan"), ("BraveSwan", "BraveSwan"), ("", ""), ("https://example.com/x", ""), (None, "")])
def test_clip_links(text, wanted):
    assert tod.clip_id(text) == wanted


def test_one_clip_by_its_link(twitch):
    answers, asked = twitch
    answers["/clips"] = {"data": [clip(1)]}
    assert tod.clips({"clip": "https://clips.twitch.tv/Clip1"})["clips"][0]["title"] == "T1"
    assert asked[0][2] == {"id": "Clip1"}
    assert tod.clips({"clip": "not a clip!"})["reason"] == "not_found"


def test_a_clip_without_a_video_link_yet_is_asked_again(twitch):
    answers, asked = twitch
    answers["/clips/downloads"] = {"data": [{"clip_id": "Clip1", "landscape_download_url": None, "portrait_download_url": None}]}
    assert tod.video_url("Clip1") == ""
    answers["/clips/downloads"] = {"data": [{"clip_id": "Clip1", "landscape_download_url": "https://v/1.mp4"}]}
    assert tod.video_url("Clip1") == "https://v/1.mp4" and len(asked) == 2


def test_video_links_need_the_permission(twitch, monkeypatch):
    answers, asked = twitch
    answers["/clips/downloads"] = {"data": [{"clip_id": "Clip1", "landscape_download_url": None, "portrait_download_url": "https://v/1.mp4"}]}
    assert tod.video_url("Clip1") == "https://v/1.mp4" == tod.video_url("Clip1") and len(asked) == 1
    assert asked[0][2] == {"editor_id": "42", "broadcaster_id": "42", "clip_id": "Clip1"}
    answers["/clips/downloads"] = cl.HelixError(403, "no")
    assert tod.video_url("Clip2") == ""
    monkeypatch.setattr(twitch_goals, "scope_status", lambda scope="": "missing")
    before = len(asked)
    assert tod.video_url("Clip3") == "" and len(asked) == before


def test_reading_the_schedule_again_asks_twitch(twitch, monkeypatch):
    """KITCUP-10: a fresh read skips the five minute answer, but not one of a few seconds ago."""
    answers, asked = twitch
    now = [1000.0]
    monkeypatch.setattr(tod.time, "monotonic", lambda: now[0])
    answers["/schedule"] = {"data": {"segments": []}}
    tod.schedule()
    now[0] += 60
    answers["/schedule"] = {"data": {"segments": [{"start_time": "2026-01-05T19:00:00Z", "title": "New"}]}}
    assert tod.schedule()["segments"] == []
    assert tod.schedule(fresh=True)["segments"][0]["title"] == "New"
    now[0] += 5
    tod.schedule(fresh=True)
    assert len(asked) == 2
    assert tod.schedule()["segments"][0]["title"] == "New"
