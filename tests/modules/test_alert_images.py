# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Picture links on alerts: what each service shows for an event."""

from __future__ import annotations

import threading
from types import SimpleNamespace

import pytest

from modules import alert_images as ai
from modules import twitch, twitch_avatars

CDN = "https://cdn.example/"


def sizes(name):
    return {"dark": {"static": {"1": CDN + name, "4": CDN + name + "4"}, "animated": {"4": CDN + name + "m"}}}


ANSWERS = {
    "bits/cheermotes?broadcaster_id=7": [
        {"prefix": "Cheer", "tiers": [{"min_bits": 1, "images": sizes("c1")}, {"min_bits": 100, "images": sizes("c100")}]},
        {"prefix": "MyCheer", "tiers": [{"min_bits": 1, "images": sizes("my1")}, {"min_bits": 100, "images": sizes("my100")}]}],
    "chat/badges/global": [
        {"set_id": "subscriber", "versions": [{"id": "0", "image_url_4x": CDN + "star"}]},
        {"set_id": "premium", "versions": [{"id": "1", "image_url_1x": CDN + "prime"}]},
        {"set_id": "hype-train", "versions": [{"id": "1", "image_url_4x": CDN + "train"}]},
        {"set_id": "sub-gifter", "versions": [{"id": i, "image_url_4x": CDN + "g" + i} for i in ("1", "5", "10")]}],
    "chat/badges?broadcaster_id=7": [
        {"set_id": "subscriber", "versions": [{"id": i, "image_url_4x": CDN + "b" + i}
                                              for i in ("0", "3", "12", "2000", "2003", "3000")]}],
}


@pytest.fixture(autouse=True)
def services(monkeypatch):
    ai._reset_for_tests()
    calls = []

    async def call(url, method="GET"):
        calls.append(url)
        return {"data": ANSWERS[url[len(ai.HELIX):]]}

    async def rewards():
        return [{"id": "r1", "image": {"url_4x": CDN + "r1"}}, {"id": "r2", "image": None}], "ok"

    api = SimpleNamespace(is_connected=True, user_id="7", generic_api_call=call)
    monkeypatch.setattr(twitch, "get_twitch_api", lambda: api)
    monkeypatch.setattr(twitch, "_fetch_channel_point_rewards_async", rewards)
    monkeypatch.setattr(twitch, "fetch_channel_points_currency_icon", lambda owner: {"url_4x": CDN + "points"})
    known = {"ann": CDN + "ann"}
    monkeypatch.setattr(twitch_avatars, "cached_avatar", lambda name: known.get(name.lower()))
    monkeypatch.setattr(twitch_avatars, "fetch_avatar", lambda name: known.setdefault(name.lower(), CDN + name.lower()))
    yield SimpleNamespace(api=api, calls=calls, known=known)
    ai._reset_for_tests()


def load():
    for name in ("cheermotes", "badges", "rewards"):
        ai._sources[name].load()


def images(alert, **kw):
    return ai.attach(dict({"username": "Ann", "alert_id": "a"}, **alert), **kw).get("images", {})


def test_cheermote_is_the_one_used_at_the_tier_of_the_amount():
    load()
    cheer = {"type": "cheer", "amt_cheered": 150}
    assert images(cheer) == {"cheermote": CDN + "c1004", "cheermote_moving": CDN + "c100m", "avatar": CDN + "ann"}
    used = [{"type": "text", "text": "hi"}, {"type": "cheermote", "prefix": "MyCheer", "bits": 50, "tier": 1}]
    assert images(dict(cheer, amt_cheered=50, fragments=used))["cheermote"] == CDN + "my14"
    used[1]["prefix"] = "Unknown"
    assert images(dict(cheer, fragments=used))["cheermote"] == CDN + "c1004"


def test_gigantified_emote():
    assert images({"type": "bits_use", "amt_cheered": 30, "gigantified_emote_id": "55"})["emote"] == ai.EMOTE_URL.format(id="55")


@pytest.mark.parametrize("alert, badge", [
    ({"type": "sub", "tier": 1}, "b0"),
    ({"type": "sub", "tier": 1, "is_prime": True}, "prime"),
    ({"type": "sub", "tier": "3000"}, "b3000"),
    ({"type": "resub", "tier": 1, "cumulative_months": 7}, "b3"),
    ({"type": "resub", "tier": 1, "cumulative_months": 400}, "b12"),
    ({"type": "resub", "tier": 2, "cumulative_months": 4}, "b2003"),
    ({"type": "resub", "tier": 3, "cumulative_months": 40}, "b3000"),
    ({"type": "giftsub", "gift_qty": 7, "tier": 1}, "g5"),
    ({"type": "hype_train_start", "level": 2}, "train"),
])
def test_badges(alert, badge):
    load()
    assert images(alert)["badge"] == CDN + badge


def test_reward_icon_then_the_channels_points_icon():
    load()
    assert images({"type": "points", "twitch_reward_id": "r1"})["reward"] == CDN + "r1"
    assert images({"type": "points", "twitch_reward_id": "r2"})["reward"] == CDN + "points"


def test_links_the_service_sent_win_and_other_platforms_get_no_twitch_art(services):
    load()
    sub = {"type": "sub", "tier": 1, "source": "youtube", "platform": "youtube", "images": {"avatar": CDN + "yt"}}
    assert images(sub) == {"avatar": CDN + "yt"}
    assert images({"type": "sub", "tier": 1, "platform": "youtube"}) == {}
    assert images({"type": "follow", "images": {"avatar": "http://plain", "junk": CDN, "badge": 5}}) == {"avatar": CDN + "ann"}


def test_super_sticker_comes_from_youtubes_list(monkeypatch):
    import requests

    body = f"cat_love,{CDN}cat\nbroken\nbad,ftp://x\n".encode()
    monkeypatch.setattr(requests, "get", lambda url, timeout: SimpleNamespace(status_code=200, content=body))
    ai._sources["stickers"].load()
    tip = {"type": "donation", "platform": "youtube", "sticker_id": "cat_love", "images": {"avatar": CDN + "yt"}}
    assert images(tip) == {"sticker": CDN + "cat", "avatar": CDN + "yt"}


def test_unknown_pictures_follow_later_and_the_alert_never_waits(services):
    late, done = [], threading.Event()

    def on_late(alert_id, found):
        late.append((alert_id, found))
        if "avatar" in found:
            done.set()

    alert = {"type": "resub", "tier": 1, "cumulative_months": 3, "username": "Bob", "alert_id": "a1"}
    assert ai.attach(alert, on_late) == alert
    assert done.wait(5)
    assert late[-1] == ("a1", {"badge": CDN + "b3", "avatar": CDN + "bob"})
    # The queued alert plays later and no longer says where it came from.
    assert ai.remembered({"alert_id": "a1"})["images"] == late[-1][1]
    assert ai.remembered({"alert_id": "other"}) == {"alert_id": "other"}


def test_lists_are_fetched_once_and_a_failure_is_not_repeated_at_once(services):
    load()
    load()
    assert len(services.calls) == 3
    ai._reset_for_tests()
    services.api.is_connected = False
    load()
    services.api.is_connected = True
    load()
    assert ai._sources["badges"].data is None


def test_chat_badges_for_the_chat_box(services):
    services.api.is_connected = False
    assert ai.chat_badges() == {}
    ai._reset_for_tests()
    services.api.is_connected = True
    found = ai.chat_badges()
    assert found["subscriber"]["3"] == CDN + "b3" and ai.chat_badges() is found


def test_anonymous_viewers_and_made_up_preview_viewers_are_not_looked_up(services):
    assert images({"type": "cheer", "username": "Anonymous", "amt_cheered": 5}) == {}
    assert images({"type": "cheer", "anonymous": True, "amt_cheered": 5}) == {}
    assert images({"type": "follow", "username": "TestUser"}, avatar_name="Ann") == {"avatar": CDN + "ann"}


def test_kick_avatar_is_looked_up_at_kick(monkeypatch):
    from modules import kick_service

    asked = []
    monkeypatch.setattr(kick_service, "get_kick_service",
                        lambda: SimpleNamespace(fetch_avatar=lambda name: asked.append(name) or CDN + "kick"))
    done = threading.Event()
    ai.attach({"type": "follow", "username": "Bob", "platform": "kick", "alert_id": "k"}, lambda *_: done.set())
    assert done.wait(5)
    assert images({"type": "follow", "username": "Bob", "platform": "kick"}) == {"avatar": CDN + "kick"}
    assert asked == ["Bob"]


def test_viewer_pictures(monkeypatch):
    from modules import kick_service

    asked = []

    def kick(name):
        asked.append(name)
        if name == "broken":
            raise OSError("offline")
        return "" if name == "plain" else CDN + name

    monkeypatch.setattr(kick_service, "get_kick_service", lambda: SimpleNamespace(fetch_avatar=kick))
    monkeypatch.setattr(twitch_avatars, "fetch_avatars", lambda names: {n: "" if n == "plain" else CDN + n for n in names})
    assert ai.viewer_pictures("twitch", ["ann", "plain", "ann", 5, "", "x" * 101]) == {"ann": CDN + "ann"}
    assert ai.viewer_pictures("kick", ["bob", "plain", "broken"]) == {"bob": CDN + "bob"}
    assert ai.viewer_pictures("kick", ["bob", "plain"]) == {"bob": CDN + "bob"}
    assert asked == ["bob", "plain", "broken"]  # known answers are not asked for again
    assert ai.viewer_pictures("youtube", ["ann"]) == {} == ai.viewer_pictures("twitch", "ann")


def test_not_a_dict():
    assert ai.attach(None) is None and ai.remembered("x") == "x"
