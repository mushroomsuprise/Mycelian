# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Words, mentions and replies from chat."""

from __future__ import annotations

import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import pytest  # noqa: E402

from datetime import date, timedelta  # noqa: E402

from _statistics_env import make_env  # noqa: E402
from modules import chat_stats, chat_words as cw, chatbot_lookups, emote_stats, statistics_store as store  # noqa: E402
from modules.emote_catalog import EmoteCatalog  # noqa: E402
from modules.statistics_insights import preset_range  # noqa: E402

WEEK = preset_range("7d")


@pytest.fixture(autouse=True)
def catalog(tmp_path, monkeypatch):
    c = EmoteCatalog(tmp_path / "lists.json")
    c.set_list("7tv_channel", [("7A", "peepoHey")])
    monkeypatch.setattr(emote_stats, "get_catalog", lambda: c)
    monkeypatch.setattr(cw, "counting_words", lambda: True)
    monkeypatch.setattr(chatbot_lookups, "broadcaster_id", lambda: "1")
    chat_stats.take()
    return c


@pytest.fixture
def mgr(tmp_path, monkeypatch):
    env = make_env(tmp_path, monkeypatch)
    m = env.make()
    yield m
    env.close()


def say(mgr, name, text, platform="twitch", **more):
    mgr.note_chat_message(name, text, platform=platform, user_id=more.pop("user_id", name), **more)
    mgr._flush_pending_events()
    cw.count(mgr, chat_stats.take())


def test_only_words_that_mean_something(catalog):
    def words(text):
        return cw.words(text, "twitch", catalog)

    assert words("The celeste speedrun was AMAZING, celeste!!") == ["celeste", "speedrun", "amazing", "celeste"]
    assert words("peepoHey @Somebody look at https://example.com/secret or clips.twitch.tv/abc") == []
    assert words("!so somebody nice") == [] and words("hahaha aaaaaa 12345 gg x") == ["hahaha"]
    assert words("caf\u00e9 don\u2019t ich nicht stra\u00dfe") == ["caf\u00e9", "stra\u00dfe"]
    assert words("x" * 40) == []


def test_words_add_up_per_day_without_names(mgr):
    say(mgr, "Ann", "speedrun time")
    say(mgr, "Bo", "speedrun")
    say(mgr, "Kim", "speedrun chess", platform="kick")
    assert cw.top_words(mgr, WEEK, 5) == [("speedrun", 3), ("chess", 1)] or cw.top_words(mgr, WEEK, 1) == [("speedrun", 3)]
    assert cw.top_words(mgr, WEEK, 1, without=("twitch",)) in ([("chess", 1)], [("speedrun", 1)])
    columns = [r[1] for r in store.read(mgr, "PRAGMA table_info(chat_words)")]
    assert columns == ["day", "platform", "word", "uses"]


def test_the_switch_stops_words_but_not_replies(mgr, monkeypatch):
    say(mgr, "Bo", "hello")
    monkeypatch.setattr(cw, "counting_words", lambda: False)
    say(mgr, "Ann", "speedrun", reply_to=("Bo", "Bo"))
    assert ("speedrun", 1) not in cw.top_words(mgr, WEEK, 9)
    assert cw.top_ties(mgr, WEEK, "reply", 5) == [{"username": "Bo", "value": 1}]
    cw.forget(mgr)
    assert cw.top_words(mgr, WEEK, 9) == []


def test_mentions_and_replies_find_the_viewer(mgr):
    say(mgr, "Me", "welcome", user_id="1")
    say(mgr, "Bo", "hello", user_id="2")
    say(mgr, "Cy", "hello", user_id="3")
    # By ID on Twitch: the name in the text may be an old one. The reply's own "@Bo" is no mention.
    parts = [{"type": "mention", "text": "@Bo", "user_id": "2"}, {"type": "text", "text": " and "}, {"type": "mention", "text": "@cyold", "user_id": "3"}]
    say(mgr, "Ann", "@Bo and @cyold", fragments=parts, reply_to=("2", "Bo"))
    say(mgr, "Ann", "hey @cy @CY @nobody @Ann")          # by name: once each, never yourself
    say(mgr, "Ann", "@Me hi", fragments=[{"type": "mention", "text": "@Me", "user_id": "1"}])  # the streamer
    assert cw.top_ties(mgr, WEEK, "mention", 5) == [{"username": "Cy", "value": 2}]
    assert cw.top_ties(mgr, WEEK, "reply", 5) == [{"username": "Bo", "value": 1}]
    assert cw.top_ties(mgr, WEEK, "mention", 5, hidden=["cy"]) == [] == cw.top_ties(mgr, WEEK, "reply", 5, without=("twitch",))


def test_rare_old_words_are_dropped_once_a_day(mgr, monkeypatch):
    old = (date.today() - timedelta(days=90)).isoformat()
    store.write(mgr, lambda c: c.executemany("INSERT INTO chat_words VALUES (?, 'twitch', ?, ?)", [(old, "rare", 1), (old, "often", 4)]))
    monkeypatch.setattr(cw, "_tidied", float("-inf"))
    assert cw.tidy_daily(mgr) is None
    assert store.read(mgr, "SELECT word FROM chat_words") == [("often",)]
    monkeypatch.setattr(cw, "tidy", lambda m: pytest.fail("only once a day"))
    cw.tidy_daily(mgr)


def test_the_switch_is_on_until_the_user_turns_it_off(monkeypatch):
    from modules import dataobjects

    monkeypatch.undo()
    settings = type("S", (), {})()
    monkeypatch.setattr(dataobjects.state_manager, "get_app_settings", lambda: settings)
    assert cw.counting_words()
    settings.statistics_chat_words = False
    assert not cw.counting_words() and time.time()
