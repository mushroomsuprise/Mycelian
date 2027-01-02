# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Finding emotes in messages, and who used which."""

from __future__ import annotations

import sys
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import pytest  # noqa: E402

from _statistics_env import make_env  # noqa: E402
from modules import chat_stats, emote_stats as es  # noqa: E402
from modules import statistics_store as store  # noqa: E402
from modules.emote_catalog import Emote, EmoteCatalog  # noqa: E402
from modules.statistics_insights import custom_range, preset_range  # noqa: E402


@pytest.fixture(autouse=True)
def catalog(tmp_path, monkeypatch):
    c = EmoteCatalog(tmp_path / "lists.json")
    c.set_list("7tv_channel", [("7A", "peepoHey"), ("7B", "Unseen")])
    c.set_list("bttv_global", [("B1", "FeelsGood")])
    c.set_list("twitch_channel", [("301", "meLove")])
    monkeypatch.setattr(es, "get_catalog", lambda: c)
    chat_stats.take()
    return c


@pytest.fixture
def mgr(tmp_path, monkeypatch):
    env = make_env(tmp_path, monkeypatch)
    m = env.make()
    yield m
    env.close()


def say(mgr, name, text, platform="twitch", when=None, fragments=None, user_id=None):
    mgr.note_chat_message(name, text, fragments=fragments, platform=platform, user_id=user_id or name)
    message = chat_stats.take()[-1]
    if when:
        message = chat_stats.ChatMessage(message.viewer, platform, when, text, message.fragments)
    mgr._flush_pending_events()
    es.count(mgr, [message])


def found(platform, text, catalog, fragments=()):
    return {(e.service, e.name): n for e, n in es.find(platform, text, fragments, catalog).items()}


def test_twitch_marks_its_emotes_and_words_are_looked_up(catalog):
    parts = [{"type": "emote", "text": "Kappa", "emote_id": "25"}, {"type": "text", "text": " peepoHey FeelsGood "},
             {"type": "emote", "text": "Kappa", "emote_id": "25"}, {"type": "mention", "text": "@peepoHey"}, {"type": "text", "text": " peepohey"}]
    assert found("twitch", "Kappa peepoHey FeelsGood Kappa @peepoHey peepohey", catalog, parts) == {
        ("twitch", "Kappa"): 2, ("7tv", "peepoHey"): 1, ("bttv", "FeelsGood"): 1}


def test_kick_and_youtube_emotes(catalog):
    assert found("kick", "[emote:37230:POLICE][emote:37230:POLICE] peepoHey FeelsGood", catalog) == {("kick", "POLICE"): 2, ("7tv", "peepoHey"): 1}
    assert found("youtube", "nice :hand-pink-waving: at 10:30:45 :_club:", catalog) == {
        ("youtube", "hand-pink-waving"): 1, ("youtube", "_club"): 1}


def test_emoji_are_one_each_whatever_they_are_made_of(catalog):
    text = "\U0001F600\U0001F600 \u2764\uFE0F \u2764 \U0001F44D\U0001F3FD \U0001F468\u200D\U0001F469\u200D\U0001F467 \U0001F1F3\U0001F1F1 caf\u00e9 \u00a9 1"
    counted = found("kick", text, catalog)
    assert counted == {("emoji", "\U0001F600"): 2, ("emoji", "\u2764"): 2, ("emoji", "\U0001F44D\U0001F3FD"): 1,
                       ("emoji", "\U0001F468\u200D\U0001F469\u200D\U0001F467"): 1, ("emoji", "\U0001F1F3\U0001F1F1"): 1}


def test_top_people_and_totals(mgr):
    say(mgr, "Ann", "peepoHey peepoHey peepoHey FeelsGood")
    say(mgr, "Bo", "FeelsGood")
    say(mgr, "Bo", "FeelsGood \U0001F600", "kick")  # BetterTTV doesn't exist on Kick
    r = es.EmoteReader(mgr, preset_range("7d"))
    assert [(e.name, n) for e, n in r.top(5)] == [("peepoHey", 3), ("FeelsGood", 2)] and r.top(1)[0][0].picture.startswith("https://cdn.7tv.app/")
    assert r.totals() == (5, 2, 2) and r.by_service() == [("7tv", 3), ("bttv", 2)]
    assert [(p["username"], p["value"]) for p in r.people(5)] == [("Ann", 4), ("Bo", 1)]
    assert [p["username"] for p in r.people(5, hidden=["ann"])] == ["Bo"]
    assert [(p["username"], p["value"]) for p in r.people(5, different=True)] == [("Ann", 2), ("Bo", 1)]
    once = es.EmoteReader(mgr, preset_range("7d"), once_per_message=True)
    assert dict((e.name, n) for e, n in once.top(5)) == {"peepoHey": 1, "FeelsGood": 2}
    assert es.EmoteReader(mgr, preset_range("7d"), service="emoji").totals() == (1, 1, 1)
    assert es.EmoteReader(mgr, preset_range("7d"), without=("twitch",)).totals() == (0, 0, 0)


def test_combined_viewers_count_as_one(mgr):
    say(mgr, "Ann", "peepoHey")
    say(mgr, "AnnAlt", "peepoHey peepoHey")
    name = mgr.combine_viewers("Ann", "AnnAlt")
    r = es.EmoteReader(mgr, preset_range("7d"))
    assert [(p["username"], p["value"]) for p in r.people(5)] == [(name, 3)]
    assert r.people(5, different=True)[0]["value"] == 1 and r.totals()[2] == 1


def test_only_the_chosen_dates_count_and_time_has_every_step(mgr):
    now = time.time()
    say(mgr, "Ann", "peepoHey", when=now - 40 * 86400)
    say(mgr, "Ann", "FeelsGood", when=now)
    labels, values = es.EmoteReader(mgr, preset_range("7d")).over_time()
    assert len(labels) == len(values) == 7 and values == [0] * 6 + [1]


def test_favorite_of_a_viewer(mgr):
    say(mgr, "Ann", "FeelsGood peepoHey peepoHey \U0001F600 \U0001F600 \U0001F600")
    key = mgr.viewers.find("ann").key
    emote, uses = es.favorite(mgr, [key])
    assert (emote.name, uses) == ("peepoHey", 2) and es.favorite(mgr, [key], preset_range("7d"))[1] == 2
    assert es.favorite(mgr, []) is None and es.favorite(mgr, [999]) is None


def test_unused_emotes_are_the_channels_own(mgr):
    old = time.time() - 40 * 86400
    say(mgr, "Ann", "meLove", fragments=[{"type": "emote", "text": "meLove", "emote_id": "301"}], when=old)
    say(mgr, "Ann", "peepoHey")
    assert es.unused(mgr, preset_range("7d")) == [(Emote("7tv", "7B", "Unseen", "https://cdn.7tv.app/emote/7B/2x.webp"), None),
                                                  (Emote("twitch", "301", "meLove", es.picture("twitch", "301")), old)]


def test_unused_emotes_in_a_past_range_may_have_been_used_later(mgr):
    now = time.time()
    say(mgr, "Ann", "meLove", fragments=[{"type": "emote", "text": "meLove", "emote_id": "301"}], when=now - 35 * 86400)
    say(mgr, "Ann", "peepoHey", when=now - 86400)
    past = custom_range(datetime.fromtimestamp(now - 40 * 86400), datetime.fromtimestamp(now - 30 * 86400))
    assert [(e.name, last) for e, last in es.unused(mgr, past)] == [("Unseen", None), ("peepoHey", now - 86400)]


def test_an_emote_that_was_renamed_keeps_its_count(mgr, catalog):
    say(mgr, "Ann", "peepoHey")
    catalog.set_list("7tv_channel", [("7A", "peepoHello")])
    say(mgr, "Ann", "peepoHello")
    assert [(e.name, n) for e, n in es.EmoteReader(mgr, preset_range("7d")).top(5)] == [("peepoHello", 2)]
    assert store.read(mgr, "SELECT COUNT(*) FROM emotes") == [(1,)]
