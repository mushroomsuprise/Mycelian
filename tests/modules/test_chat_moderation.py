# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Chat filters: links (with !permit), caps, spam, banned words, exemptions, warn-first, enforcement."""

from __future__ import annotations

import asyncio

import pytest

from modules import chat_moderation as cm
from modules import chatbot_lookups as cl
from modules import database_manager


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


@pytest.fixture
def mod(monkeypatch):
    store = {}
    monkeypatch.setattr(database_manager, "set_data", lambda path, data: store.update({path: data}) or True)
    monkeypatch.setattr(database_manager, "get_data_checked", lambda path: (store.get(path), True))
    m = cm.ChatModeration(clock=Clock())
    m.said = []
    monkeypatch.setattr(m, "_say", lambda text: m.said.append(text) if text else None)
    monkeypatch.setattr(cm, "_chatbot_user_id", lambda: "bot1")
    m.load()
    m.settings.enabled = True
    m.store = store
    return m


def msg(text, user="Viewer", badges=None, user_id="u1", **extra):
    return {"message": text, "username": user, "user_login": user.lower(), "user_id": user_id, "id": "m1",
            "badges": badges, **extra}


def test_helpers():
    assert cm.disallowed_links("see clips.twitch.tv/abc and www.evil.com/x", "twitch.tv") == ["www.evil.com/x"]
    assert cm.disallowed_links("go to https://Sub.YouTube.com/watch", "youtube.com") == []
    assert cm.disallowed_links("this is fine. ok", "") == []
    assert cm.caps_percent("HELLO there") == (10, 50)
    pats = cm.word_patterns("bad*\n\nnope phrase")
    assert pats[0].search("so BADLY done") and not pats[0].search("abad")
    assert pats[1].search("a NOPE PHRASE here")
    s = cm.settings_from_dict({"enabled": True, "links": {"enabled": True, "action": "explode"}, "caps": "x"})
    assert s.enabled and s.links.enabled and s.links.action == "delete" and s.caps.min_letters == 15


def test_off_by_default_and_exemptions(mod):
    mod.settings.links.enabled = True
    assert mod.check(msg("www.evil.com", badges="moderator/1")) is None
    assert mod.check(msg("www.evil.com", badges="broadcaster/1")) is None
    assert mod.check(msg("www.evil.com", user_id="bot1")) is None
    assert mod.check(msg("www.evil.com", badges="vip/1")) is None
    mod.settings.exempt_vips = False
    assert mod.check(msg("www.evil.com", badges="vip/1")).filter == "links"
    assert mod.check(msg("www.evil.com", badges="subscriber/3")).filter == "links"
    mod.settings.exempt_subs = True
    assert mod.check(msg("www.evil.com", badges="subscriber/3")) is None
    mod.settings.enabled = False
    assert mod.check(msg("www.evil.com")) is None


def test_links_permit_is_one_link(mod):
    mod.settings.links.enabled = True
    assert mod.check(msg("!permit @Viewer", user="Mod", badges="moderator/1")) is None
    assert mod.said == ["Viewer can post a link in the next 60 seconds."]
    assert mod.check(msg("evil.com/x")) is None          # the permitted link
    assert mod.check(msg("evil.com/y")).filter == "links"  # used up
    said = len(mod.said)
    assert mod.check(msg("!permit Viewer", user="Nobody")) is None  # not a mod: no permit given
    assert len(mod.said) == said
    assert mod.check(msg("evil.com/z")).filter == "links"


def test_caps_spam_and_words(mod):
    mod.settings.caps.enabled = True
    assert mod.check(msg("SHORT CAPS")) is None  # under 15 letters
    v = mod.check(msg("THIS IS WAY TOO LOUD FOR CHAT"))
    assert v.filter == "caps" and v.reason.endswith("% capitals")
    mod.settings.caps.enabled = False
    mod.settings.spam.enabled = True
    assert mod.check(msg("x" * 401)).reason == "very long message"
    assert mod.check(msg("$$$$ !!!! #### @@@@")).reason == "too many symbols"
    assert mod.check(msg("hi", emotes="25:0-4,6-10/88:12-16" + ",1-2" * 14)).reason == "too many emotes"
    assert mod.check(msg("buy followers", user="A", user_id="a")) is None
    assert mod.check(msg("Buy  followers", user="A", user_id="a")) is None
    assert mod.check(msg("buy followers", user="A", user_id="a")).reason == "repeated message"
    mod._clock.t += 31
    assert mod.check(msg("buy followers", user="A", user_id="a")) is None  # older ones left the window
    mod.settings.spam.enabled = False
    mod.settings.words.enabled = True
    mod.settings.words.words = "slur*"
    v = mod.check(msg("you SLURRY"))
    assert v.filter == "words" and v.action == "delete"  # timeout, but warn first
    assert v.warned_only


def test_warn_first_then_action_and_reply(mod):
    mod.settings.links.enabled = True
    mod.settings.links.action = "timeout"
    mod.settings.links.timeout_seconds = 120
    first = mod.check(msg("evil.com"))
    assert first.action == "delete" and first.warned_only and first.reply == "Viewer, please ask before posting links."
    second = mod.check(msg("evil.com"))
    assert second.action == "timeout" and second.timeout_seconds == 120 and not second.warned_only
    mod._clock.t += cm.WARN_WINDOW_S + 1
    assert mod.check(msg("evil.com")).warned_only
    mod.settings.warn_first = False
    assert mod.check(msg("evil.com", user="B", user_id="b")).action == "timeout"
    assert list(mod.recent)[0]["user"] == "B"


def test_save_round_trip(mod):
    mod.settings.words.words = "a\nb"
    assert mod.save(mod.settings)
    other = cm.ChatModeration()
    other.load()
    assert other.settings.words.words == "a\nb" and other.settings.enabled


def test_enforce_calls_twitch(mod, monkeypatch):
    calls = []

    async def fake(method, url, params=None, json_data=None, headers=None):
        calls.append((method, url.rsplit("/helix", 1)[1], params, json_data))
        return 200, {}

    monkeypatch.setattr(cl, "helix_request", fake)
    monkeypatch.setattr(cl, "broadcaster_id", lambda: "b1")
    delete = cm.Verdict("links", "delete", 60, "link", "no links", warned_only=False)
    asyncio.run(mod.enforce(delete, msg("x")))
    assert calls[-1][:3] == ("DELETE", "/moderation/chat", {"broadcaster_id": "b1", "moderator_id": "b1", "message_id": "m1"})
    assert mod.said[-1] == "no links"
    timeout = cm.Verdict("caps", "timeout", 90, "caps", "")
    asyncio.run(mod.enforce(timeout, msg("x")))
    assert calls[-1][1] == "/moderation/bans" and calls[-1][3]["data"]["duration"] == 90
    ban = cm.Verdict("words", "ban", 90, "banned word", "")
    asyncio.run(mod.enforce(ban, msg("x")))
    assert "duration" not in calls[-1][3]["data"]
    n = len(calls)
    asyncio.run(mod.enforce(cm.Verdict("caps", "warn", 1, "caps", "calm down"), msg("x")))
    assert len(calls) == n and mod.said[-1] == "calm down"


def test_handle_schedules_on_the_running_loop(mod, monkeypatch):
    mod.settings.caps.enabled = True
    seen = []

    async def fake_enforce(verdict, data):
        seen.append(verdict.filter)
        return True

    monkeypatch.setattr(mod, "enforce", fake_enforce)

    async def run():
        v = mod.handle(msg("THIS IS WAY TOO LOUD FOR CHAT"))
        await asyncio.sleep(0)
        return v

    assert asyncio.run(run()).filter == "caps"
    assert seen == ["caps"]
    assert mod.handle(msg("quiet")) is None


# --------------------------------------------------------------------------- links people try


ALLOWED = "clips.twitch.tv, twitch.tv, youtube.com"


@pytest.mark.parametrize("text", [
    "https://twitch.tv:x@evil.com/free", "https://twitch.tv@evil.com", "http://www.twitch.tv:80@evil.com",
    "https://evil.com\\.twitch.tv", "https://evil.com/https://twitch.tv", "https://evil.com?x=.twitch.tv",
    "https://evil.com#.twitch.tv", "https://twitch.tv,https://evil.com", "https://twitch.tv)evil.com",
    "https://twitch.tv.evil.com", "nottwitch.tv", "https:///evil.com", "https://eviI.com/twitch.tv",
])
def test_a_link_cant_pretend_to_be_an_allowed_site(text):
    assert cm.disallowed_links(text, ALLOWED)


@pytest.mark.parametrize("text", [
    "https://twitch.tv,", "(https://twitch.tv)", "look: https://twitch.tv!", "\"https://twitch.tv/name\"",
    "https://www.twitch.tv/name?x=1", "https://m.youtube.com:443/watch?v=1", "TWITCH.TV/Name", "https://twitch.tv.",
    "https://twitch.tv,https://youtube.com/x",
])
def test_an_allowed_site_passes_with_punctuation_around_it(text):
    assert cm.disallowed_links(text, ALLOWED) == []


@pytest.mark.parametrize("entry", ["https://twitch.tv/", "www.twitch.tv", "http://www.twitch.tv/name", "*.twitch.tv", ".Twitch.TV"])
def test_allowed_sites_can_be_typed_as_links(entry):
    assert cm.disallowed_links("https://clips.twitch.tv/abc", f"example.com, {entry}") == []
    assert cm.disallowed_links("https://evil.com", entry) == ["https://evil.com"]


def test_a_line_with_only_a_star_bans_nothing(mod):
    mod.settings.words.enabled = True
    mod.settings.words.words = "*\n* *\nbad*"
    assert mod.check(msg("hello there")) is None
    assert mod.check(msg("so badly")).filter == "words"


def test_old_viewers_are_forgotten(mod):
    mod.settings.spam.enabled = True
    for i in range(1100):
        mod.check(msg(f"hello {i}", user=f"viewer{i}", user_id=str(i)))
    mod._clock.t += 3600
    mod.check(msg("later", user="new", user_id="new"))
    assert set(mod._history) == {"new"}


def test_a_running_action_is_held_until_it_is_done(mod, monkeypatch):
    async def run():
        go = asyncio.Event()

        async def enforce(verdict, data):
            await go.wait()

        monkeypatch.setattr(mod, "enforce", enforce)
        mod.settings.links.enabled = True
        assert mod.handle(msg("https://evil.com")) is not None
        assert len(mod._tasks) == 1
        go.set()
        await asyncio.gather(*mod._tasks)
        await asyncio.sleep(0)
        assert mod._tasks == set()

    asyncio.run(run())
