# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""The 7TV, BetterTTV and FrankerFaceZ lists: reading, priority, keeping them on disk."""

from __future__ import annotations

import sys
import json
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import pytest  # noqa: E402

from modules import chatbot_lookups, emote_catalog as ec, statistics_jobs, stream_sessions  # noqa: E402
from modules import statistics_services as services  # noqa: E402
from modules.statistics_jobs import Context  # noqa: E402

# The parts of each service's answer that are read, in the shape the services send them.
ANSWERS = {
    "https://api.frankerfacez.com/v1/room/id/42": {
        "room": {"_id": 1, "twitch_id": 42, "set": 77}, "sets": {"77": {"emoticons": [{"id": 1, "name": "Same"}, {"id": 2, "name": "FfzOwn"}]}}},
    "https://api.frankerfacez.com/v1/set/global": {
        "default_sets": [3], "sets": {"3": {"emoticons": [{"id": 3, "name": "ZrehplaR"}]}, "4": {"emoticons": [{"id": 4, "name": "NotDefault"}]}}},
    "https://7tv.io/v3/users/twitch/42": {"id": "u", "emote_set": {"id": "s", "emotes": [{"id": "7A", "name": "Same"}, {"id": "7B", "name": "peepoHey"}]}},
    "https://7tv.io/v3/emote-sets/global": {"id": "g", "emotes": [{"id": "7C", "name": "RainTime"}]},
    "https://api.betterttv.net/3/cached/users/twitch/42": {
        "id": "b", "channelEmotes": [{"id": "B1", "code": "ownB"}], "sharedEmotes": [{"id": "B2", "code": "Same"}]},
    "https://api.betterttv.net/3/cached/emotes/global": [{"id": "B3", "code": ":tf:"}, {"id": "B4", "code": "two words"}],
}


class Answer:
    def __init__(self, data, status=200):
        self.data, self.status_code = data, status

    def raise_for_status(self):
        if self.status_code >= 400:
            raise OSError(self.status_code)

    def json(self):
        return self.data


@pytest.fixture
def world(tmp_path, monkeypatch):
    w = type("World", (), {"have": {"twitch"}, "channel": "42", "live": False, "broken": set(), "asked": [], "missing": set()})()
    w.catalog = ec.EmoteCatalog(tmp_path / "data" / "emote_lists.json")

    def get(url, timeout):
        w.asked.append(url)
        if url in w.broken:
            raise OSError("down")
        return Answer({}, 404) if url in w.missing else Answer(ANSWERS[url])

    monkeypatch.setattr(ec.requests, "get", get)
    monkeypatch.setattr(ec, "_catalog", w.catalog)
    monkeypatch.setattr(services, "connected", lambda: frozenset(w.have))
    monkeypatch.setattr(chatbot_lookups, "broadcaster_id", lambda: w.channel)
    monkeypatch.setattr(statistics_jobs, "twitch_ready", lambda: bool(w.channel))
    monkeypatch.setattr(statistics_jobs, "helix", lambda path, params: {"data": [{"id": "301", "name": "meLove"}]})
    monkeypatch.setattr(stream_sessions, "get_stream_sessions", lambda: type("S", (), {"is_live": lambda self: w.live})())
    stop = threading.Event()
    context = Context(None, stop)
    context.pause = lambda seconds: False
    w.run = lambda: ec.run(context)
    return w


def test_lists_are_read_with_the_priority_of_the_chat_overlay(world):
    assert world.run() == ec.IDLE_S
    find = world.catalog.find
    assert find("Same", "twitch")[:2] == ("bttv", "B2")  # the last list wins, like in chat.html
    assert find("peepoHey", "twitch").picture == "https://cdn.7tv.app/emote/7B/2x.webp"
    assert find("ZrehplaR", "twitch").service == "ffz" and find("NotDefault", "twitch") is None and find(":tf:", "twitch").id == "B3"
    # Other platforms only know 7TV's.
    assert find("Same", "kick")[:2] == ("7tv", "7A") and find("ownB", "kick") is None
    assert ("twitch", "301") in [e[:2] for e in world.catalog.channel_emotes()] and len(world.catalog.channel_emotes()) == 7


def test_lists_stay_on_disk_and_survive_an_outage(world):
    world.run()
    again = ec.EmoteCatalog(world.catalog._path)
    again.load()
    assert again.find("peepoHey", "twitch") == world.catalog.find("peepoHey", "twitch")
    world.broken = set(ANSWERS)
    assert world.run() == 300.0 and world.catalog.find("peepoHey", "twitch")


def test_a_channel_without_an_account_there_is_not_a_failure(world):
    world.missing = {"https://7tv.io/v3/users/twitch/42"}
    world.live = True
    assert world.run() == ec.LIVE_S and world.catalog.find("peepoHey", "twitch") is None


def test_another_channel_forgets_the_old_emotes(world):
    world.run()
    world.catalog.use_channel("43")
    assert world.catalog.find("peepoHey", "twitch") is None and world.catalog.find("RainTime", "twitch")


def test_nothing_is_asked_without_a_connected_service(world):
    world.have = {"steam"}
    assert world.run() is None and world.asked == []


def test_global_lists_work_before_twitch_is_ready(world):
    world.channel = ""
    assert world.run() == 300.0 and world.catalog.find("RainTime", "twitch")
    world.have = {"kick"}
    assert world.run() == ec.IDLE_S
    assert not any("42" in url for url in world.asked)


def test_a_damaged_file_is_ignored(tmp_path):
    for text in ("{", json.dumps({"lists": 3}), json.dumps([])):
        path = tmp_path / "emote_lists.json"
        path.write_text(text, encoding="utf-8")
        catalog = ec.EmoteCatalog(path)
        catalog.load()
        assert catalog.find("x", "twitch") is None


@pytest.mark.parametrize("key,_service,url,read", ec.SOURCES)
def test_an_empty_answer_has_no_emotes(key, _service, url, read):
    assert read([] if key == "bttv_global" else {}) == []


def test_emotes_drawn_over_the_one_before_are_known_after_a_restart(world, tmp_path):
    answer = {"emotes": [{"id": "A", "name": "Hat", "data": {"flags": 256}}, {"id": "B", "name": "Rain", "flags": 256},
                         {"id": "C", "name": "Plain", "flags": 1, "data": {"flags": 0}}]}
    world.catalog.set_list("7tv_global", ec._seventv_set(answer))
    assert [world.catalog.find(n, "kick").over for n in ("Hat", "Rain", "Plain")] == [True, True, False]
    world.catalog.save()
    later = ec.EmoteCatalog(tmp_path / "data" / "emote_lists.json")
    later.load()
    assert later.find("Hat", "twitch").over and not later.find("Plain", "twitch").over


def test_lists_saved_by_an_older_version_still_load(tmp_path):
    path = tmp_path / "lists.json"
    path.write_text(json.dumps({"channel": "42", "lists": {"7tv_global": [["A", "Hat"]]}}), encoding="utf-8")
    catalog = ec.EmoteCatalog(path)
    catalog.load()
    assert catalog.find("Hat", "twitch").id == "A"
