# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Emotes, clips and categories for the highlights image."""

from __future__ import annotations

import sys
from types import SimpleNamespace
import io
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import pytest  # noqa: E402

from PIL import Image  # noqa: E402

from _clips_env import ClipTwitch  # noqa: E402
from _statistics_env import make_env  # noqa: E402
from _streams_env import importer, session  # noqa: E402
from modules import chat_stats, chat_words, clip_stats, emote_stats, statistics_highlights as sh  # noqa: E402
from modules.emote_catalog import EmoteCatalog  # noqa: E402
from modules.statistics_insights import preset_range  # noqa: E402

WEEK = preset_range("7d")


@pytest.fixture
def mgr(tmp_path, monkeypatch):
    env = make_env(tmp_path, monkeypatch)
    m = env.make()
    monkeypatch.setattr(emote_stats, "get_catalog", lambda: EmoteCatalog(tmp_path / "lists.json"))
    monkeypatch.setattr(chat_words, "counting_words", lambda: False)
    chat_stats.take()
    yield m
    env.close()


def seed(mgr, monkeypatch):
    now = time.time()
    mgr.note_chat_message("Kim", "[emote:1:Cat] [emote:1:Cat]", platform="kick", user_id="k")
    chat_stats.count(mgr)
    importer(monkeypatch, mgr)(session(now - 7200, 1, [(0, "twitch", "1", "Celeste")]))
    twitch = ClipTwitch(monkeypatch, mgr)
    twitch.add(now - 60, "7", "Ann", views=50, title="wow")
    twitch.add(now - 60, "8", "Bo", views=5)
    twitch.add(now - 60, "8", "Bo", views=4)
    clip_stats.run(twitch.context)


def test_what_the_image_gets(mgr, monkeypatch):
    assert sh.clips(mgr, WEEK, ("twitch",)) == {}
    seed(mgr, monkeypatch)
    assert [(e["username"], e["count"]) for e in sh.top_emotes(mgr, WEEK, ("twitch", "kick"))] == [("Cat", 2)]
    assert sh.top_emotes(mgr, WEEK, ("twitch",)) == []
    found = sh.clips(mgr, WEEK, ("twitch", "kick"))
    assert found["top_clip"] == {"title": "wow", "username": "Ann", "views": 50} and found["top_clipper"] == {"username": "Bo", "clips": 2}
    assert sh.clips(mgr, WEEK, ("twitch", "kick"), hidden=["Ann"])["top_clip"]["username"] == "Bo"
    assert sh.clips(mgr, WEEK, ("kick",)) == {}  # nothing of Twitch when only Kick is connected


def test_pictures_are_loaded_once_and_may_fail(monkeypatch):
    buffer = io.BytesIO()
    Image.new("RGB", (4, 2), (255, 0, 0)).save(buffer, "WEBP")
    asked = []
    answers = {"https://x/good": buffer.getvalue(), "https://x/broken": b"no picture", "https://x/huge": b"0" * (sh.MAX_PICTURE_BYTES + 1)}

    def get(url, timeout):
        asked.append(url)
        if url not in answers:
            raise OSError("down")
        return type("A", (), {"content": answers[url], "raise_for_status": lambda self: None})()

    monkeypatch.setattr(sh.requests, "get", get)
    monkeypatch.setattr(sh, "_pictures", type(sh._pictures)())
    rows = sh.with_pictures([{"username": n, "count": 1, "picture": url} for n, url in
                             (("a", "https://x/good"), ("b", "https://x/good"), ("c", "https://x/broken"), ("d", "https://x/huge"),
                              ("e", "https://x/gone"), ("f", ""), ("g", "http://x/plain"))])
    assert [r["image"].size if r["image"] else None for r in rows] == [(4, 2), (4, 2), None, None, None, None, None]
    assert asked == ["https://x/good", "https://x/broken", "https://x/huge", "https://x/gone"]


def test_long_times_also_come_in_whole_hours():
    found = sh.categories([SimpleNamespace(name="Celeste", seconds=57.75 * 3600), SimpleNamespace(name="Chess", seconds=5400)])
    assert [(c["text"], c["short"]) for c in found] == [("57 h 45 min", "58 h"), ("1 h 30 min", "1 h 30 min")]
