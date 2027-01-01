# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""The Emotes cards."""

from __future__ import annotations

import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import pytest  # noqa: E402

from _statistics_env import add_events, make_env  # noqa: E402
from modules import chat_stats, emote_stats as es  # noqa: E402
from modules import statistics_services as services  # noqa: E402
from modules.emote_catalog import EmoteCatalog  # noqa: E402
from modules.statistics_card_types import Item, Query  # noqa: E402
from modules.statistics_cards_emotes import EMOTE_CARDS  # noqa: E402
from modules.statistics_insights import preset_range  # noqa: E402

BY_KEY = {spec.key: spec for spec in EMOTE_CARDS}


@pytest.fixture
def mgr(tmp_path, monkeypatch):
    env = make_env(tmp_path, monkeypatch)
    m = env.make()
    catalog = EmoteCatalog(tmp_path / "lists.json")
    monkeypatch.setattr(es, "get_catalog", lambda: catalog)
    m.catalog = catalog
    chat_stats.take()
    yield m
    env.close()


def read(mgr, key, have=services.CHAT, hidden=(), rng="30d", **item):
    spec = BY_KEY[key]
    return spec.query(Query(mgr, spec, Item(key, **item), preset_range(rng), True, have, hidden=hidden))


def seed(mgr):
    mgr.catalog.set_list("7tv_channel", [("7A", "peepoHey"), ("7B", "Unseen")])
    for name, text, platform in (("Ann", "peepoHey peepoHey", "twitch"), ("Kim", "[emote:1:Cat] \U0001F600 \U0001F600 \U0001F600", "kick")):
        mgr.note_chat_message(name, text, platform=platform, user_id=name)
    chat_stats.count(mgr)


def values(data):
    return [(r["username"], r["value"]) for r in data.rows]


def test_cards_without_data_say_so(mgr):
    for key in BY_KEY:
        data = read(mgr, key)
        assert not data.has_content and data.empty and not data.note, key
    assert "aren't known yet" in read(mgr, "emote_unused").empty


def test_most_used_and_its_settings(mgr):
    seed(mgr)
    data = read(mgr, "emote_top", view="donut")
    assert values(data) == [("peepoHey", 2), ("Cat", 1)] and data.total == 3 and data.rows[0]["detail"] == "7TV" and not data.rows[0]["viewer"]
    assert values(read(mgr, "emote_top", options=(("service", "emoji"),))) == [("\U0001F600", 3)]
    assert values(read(mgr, "emote_top", options=(("count", "messages"),))) == [("Cat", 1), ("peepoHey", 1)]


def test_a_service_that_is_gone_is_no_choice_any_more(mgr):
    seed(mgr)
    kick = (("service", "kick"),)
    assert values(read(mgr, "emote_top", options=kick)) == [("Cat", 1)]
    assert values(read(mgr, "emote_top", have=("twitch",), options=kick)) == [("peepoHey", 2)]
    choice = BY_KEY["emote_top"].choices[0]
    assert [k for k, _label in choice.offered(("kick",))] == ["all", "7tv", "kick", "emoji"]


def test_per_service_people_and_numbers(mgr):
    seed(mgr)
    assert [(r["username"], r["detail"]) for r in read(mgr, "emote_services").rows] == [("peepoHey", "7TV"), ("Cat", "Kick")]
    assert read(mgr, "emote_services", options=(("emoji", "on"),)).rows[0]["detail"] == "Emoji"
    assert values(read(mgr, "emote_people")) == [("Ann", 2), ("Kim", 1)] and values(read(mgr, "emote_people", hidden=("Ann",))) == [("Kim", 1)]
    assert values(read(mgr, "emote_variety")) == [("Ann", 1), ("Kim", 1)]
    share = read(mgr, "emote_share", options=(("emoji", "on"),))
    assert values(share) == [("Emoji", 3), ("7TV", 2), ("Kick", 1)] and share.total == 6
    assert dict((f[0], f[1]) for f in read(mgr, "emote_numbers").facts) == {
        "Emotes used": "3", "Different emotes": "2", "Viewers who used one": "2", "Per viewer": "1.5", "Emoji used": "3"}
    assert sum(read(mgr, "emote_time").values) == 3


def test_unused_emotes_and_how_many_more(mgr):
    seed(mgr)
    mgr.catalog.set_list("bttv_channel", [(str(i), f"b{i}") for i in range(4)])
    data = read(mgr, "emote_unused", rows=3)
    assert len(data.rows) == 3 and data.rows[0]["text"] == "Not seen yet" and data.note == "And 2 more."


def test_a_range_from_before_emotes_were_counted_has_a_note(mgr):
    seed(mgr)
    add_events(mgr, ("Ann", "chat_message", 1, time.time() - 20 * 86400, "twitch"))
    assert read(mgr, "emote_top").note.startswith("Emotes are counted since ")
    assert read(mgr, "emote_top", rng="today").note == ""
