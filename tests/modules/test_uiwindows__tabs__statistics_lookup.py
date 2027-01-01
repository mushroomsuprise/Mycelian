# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Statistics > Viewer lookup: finding a viewer, their profile, and combining two viewers."""

# Fixtures come from the shared file, so each test that takes one "redefines" an import.
# ruff: noqa: F811

from __future__ import annotations

import sys
import time
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import Mock

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import pytest  # noqa: E402
from nicegui import ui  # noqa: E402
from nicegui.testing.user_interaction import UserInteraction  # noqa: E402
from ui_sim import until  # noqa: E402

import modules.uiwindows.tabs.statistics_lookup as lookup  # noqa: E402
import modules.uiwindows.tabs.statistics_tab as tabmod  # noqa: E402
from _statistics_tab_env import (  # noqa: E402, F401  (fixtures are used by name)
    add, click_text, ctx, find_class, html_with, recent, run_tab, seed,
)

PIC = "https://static-cdn.jtvnw.net/jtv_user_pictures/x-profile_image-300x300.png"


def test_time_ago():
    now = time.time()
    assert lookup.time_ago(now - 10) == "just now"
    assert lookup.time_ago(now - 150) == "2m ago"
    assert lookup.time_ago(now - 2 * 3600 - 5) == "2h ago"
    assert lookup.time_ago(now - 3 * 86400 - 5) == "3d ago"
    old = now - 30 * 86400
    assert lookup.time_ago(old) == datetime.fromtimestamp(old).strftime("%b %d, %Y")


def test_event_sentence():
    assert lookup.event_sentence({"event_type": "bit", "amount": 500, "alert_name": "Cheer"}) == ("Bits · 500 bits", "Cheer")
    assert lookup.event_sentence({"event_type": "bit", "amount": 0}) == ("Bits", "")
    assert lookup.event_sentence({"event_type": "follow", "amount": 3, "alert_name": None}) == ("Follows", "")
    assert lookup.event_sentence({"event_type": "mystery", "amount": 9}) == ("mystery", "")


def test_viewer_profile_shows_the_picture(ctx, monkeypatch):
    from modules import twitch_avatars

    seed(ctx.mgr)
    monkeypatch.setattr(twitch_avatars, "cached_avatars", lambda names: {n: PIC for n in names})
    monkeypatch.setattr(twitch_avatars, "request_avatars", lambda *a, **k: pytest.fail("all known"))
    tab = tabmod.StatisticsTab()

    async def check(user):
        await user.should_see("Spotlight")
        click_text(user, "Dan")
        await user.should_see("Recent activity")
        assert any("is-lg has-photo" in a for a in html_with(user, "mst-avatar"))

    run_tab(tab, check)


def test_lookup_starts_with_a_prompt_and_known_names(ctx):
    ctx.mgr.increment_twitch_messages("Ann")
    ctx.mgr._spill_raw_user_map("chat.user_stats", {"Stored": {"total_messages": 1}})
    tab = tabmod.StatisticsTab()
    tab.section = "lookup"

    async def check(user):
        await user.should_see("Search for a viewer, or click a name on Overview or Leaderboards.")
        await user.should_see("2 viewers have recorded activity.")
        search = tab.lookup.search
        assert search.props["_autocomplete"] == ["Ann", "Stored"]

    run_tab(tab, check)


def test_lookup_survives_a_failing_name_list(ctx, monkeypatch):
    monkeypatch.setattr(ctx.mgr, "get_all_tracked_usernames", Mock(side_effect=RuntimeError("db")))
    tab = tabmod.StatisticsTab()
    tab.section = "lookup"

    async def check(user):
        await user.should_see("0 viewers have recorded activity.")

    run_tab(tab, check)


def test_lookup_search_shows_a_full_profile(ctx):
    seed(ctx.mgr)
    ctx.mgr.increment_bit_alerts(500, "Bob", "Cheer")
    ctx.mgr.increment_twitch_messages("Bob")
    ctx.mgr._flush_pending_events()
    tab = tabmod.StatisticsTab()
    tab.section = "lookup"

    async def check(user):
        search = tab.lookup.search
        search.value = "  BOB "
        user.find("Look up").click()
        assert tab.lookup_username == "BOB"
        for text in ("First seen", "Last seen just now", "4 events all time", "Activity over time", "All events per day",
                     "Lifetime totals", "Bit alerts", "Recent activity", "Bits · 500 bits", "Cheer"):
            await user.should_see(text)
        profile = [e for e in user.find(kind=ui.label).elements if "mst-profile-name" in e.classes]
        assert profile[0].text == "Bob"
        tiles = [e for e in user.find(kind=ui.element).elements if "mst-tile" in e.classes and "is-static" in e.classes]
        assert len(tiles) == 2  # chat messages and bits
        # Filter the timeline by type, then clear the filter.
        click_text(user, "Chat messages", index=0)
        assert tab.lookup.types == {"chat_message"}
        assert await until(lambda: len(html_with(user, "mst-tl-row")) == 2)
        await user.should_not_see("Bits · 500 bits")
        chip = [e for e in user.find(kind=ui.element).elements if "mst-chip" in e.classes and "is-active" in e.classes]
        assert chip and chip[0].props["aria-pressed"] == "true"
        click_text(user, "Chat messages", index=0)
        assert tab.lookup.types == set()
        assert await until(lambda: len(html_with(user, "mst-tl-row")) == 4)
        await user.should_see("Bits · 500 bits")
        # Enter in the search box looks up too.
        search = tab.lookup.search
        search.value = "nobody here"
        UserInteraction(user, {search}, None).trigger("keydown.enter")
        await user.should_see("No statistics recorded for “nobody here”.")

    run_tab(tab, check)


def test_lookup_of_a_viewer_with_only_lifetime_totals(ctx):
    ctx.mgr._spill_raw_user_map("alerts.user_stats", {"Legacy": {"raids": 2, "total_alerts": 2}})
    tab = tabmod.StatisticsTab()
    tab.section = "lookup"
    tab.lookup_username = "legacy"

    async def check(user):
        await user.should_see("0 events all time")
        await user.should_see("No activity in this range.")
        await user.should_see("No events in this range.")
        await user.should_see("Raids")
        await user.should_not_see("First seen")

    run_tab(tab, check)


def test_lookup_of_a_viewer_with_only_events(ctx):
    add(ctx.mgr, [("Ghost", "mystery_event", 0, "", recent()), ("Ghost", "follow", 0, "", time.time() - 45 * 86400)])
    tab = tabmod.StatisticsTab()
    tab.section = "lookup"
    tab.lookup_username = "ghost"
    tab.range_key = "custom"
    tab.custom_start = (datetime.now() - timedelta(days=2)).strftime("%Y-%m-%d")
    tab.custom_end = datetime.now().strftime("%Y-%m-%d")

    async def check(user):
        await user.should_see("No lifetime totals saved.")
        await user.should_see("mystery_event")
        await user.should_see(f"events · {tab.date_range().label}")

    run_tab(tab, check)


def test_lifetime_facts_list_only_what_a_viewer_has():
    facts = lookup.lifetime_facts({"chat": {"twitch_messages_received": 1200}, "giveaways": {"giveaway_wins": 2},
                                   "alerts": {"raids": 0}, "quotes": None})
    assert facts == [("Chat messages", "1,200", ""), ("Giveaway wins", "2", "")]


def test_viewers_of_services_that_are_not_connected_are_not_suggested():
    names = ["Ann", "Bob (Kick)", "Cy (YouTube)"]
    assert lookup.shown_names(names, {"twitch", "kick"}) == ["Ann", "Bob (Kick)"]
    assert lookup.shown_names(names, {"twitch", "kick", "youtube"}) == names


def test_a_viewer_is_found_by_an_old_name(ctx):
    for name in ("OldName", "NewName"):
        ctx.mgr.increment_twitch_messages(name, user_id="77", login=name.lower(), platform="twitch")
    ctx.mgr._flush_pending_events()
    tab = tabmod.StatisticsTab()
    tab.section, tab.lookup_username = "lookup", "oldname"

    async def check(user):
        assert find_class(user, "mst-profile-name")[0].text == "NewName"
        await user.should_see("Also known as OldName")
        await user.should_see("2 events all time")

    run_tab(tab, check)


def test_two_viewers_can_be_combined_and_separated(ctx):
    ctx.mgr.increment_twitch_messages("NewName", user_id="77", login="newname", platform="twitch")
    ctx.mgr.increment_twitch_messages("Before")
    ctx.mgr._flush_pending_events()
    tab = tabmod.StatisticsTab()
    tab.section, tab.lookup_username = "lookup", "Before"

    async def combine(user, other):
        next(e for e in user.find("Other name").elements if isinstance(e, ui.input)).value = other
        (button,) = [b for b in user.find(kind=ui.button).elements if b.text == "Combine"]
        UserInteraction(user, {button}, None).click()

    async def check(user):
        await user.should_see("1 events all time")
        await combine(user, "")
        await combine(user, "nobody")
        assert await until(lambda: ctx.notes and ctx.notes[-1]["title"] == "Couldn't combine these viewers")
        await combine(user, "newname")
        await user.should_see("Combined with Before", retries=20)
        # The viewer with an account leads, so later name changes are still noticed.
        assert tab.lookup_username == "NewName" and tab.lookup.search.value == "NewName"
        await user.should_see("2 events all time")
        user.find("Separate").click()
        assert await until(lambda: not find_class(user, "mst-profile") or not user_sees(user, "Combined with"))
        await user.should_see("1 events all time")

    def user_sees(user, text):
        return any(text in (e.text or "") for e in user.find(kind=ui.label).elements)

    run_tab(tab, check)


def test_a_viewer_that_cannot_be_read_says_so(ctx, monkeypatch):
    monkeypatch.setattr(lookup, "read_viewer", Mock(side_effect=RuntimeError("db")))
    tab = tabmod.StatisticsTab()
    tab.section, tab.lookup_username = "lookup", "Ann"

    async def check(user):
        await user.should_see("This viewer could not be loaded. Details are in the log.")

    run_tab(tab, check)


def test_favorite_emote_streams_and_clips(ctx, monkeypatch):
    from _streams_env import importer, session
    from modules import clip_stats, emote_stats, statistics_store
    from modules.emote_catalog import Emote

    now = time.time()
    ctx.mgr.increment_twitch_messages("Ann", user_id="7", login="ann", platform="twitch")
    ctx.mgr._flush_pending_events()
    importer(monkeypatch, ctx.mgr)(session(now - 600, 1), session(now - 90000, 1))
    statistics_store.save_state(ctx.mgr, clip_stats.STATE, {"channel": "42", "complete": now})
    clip_stats._save(ctx.mgr, "42", [{"id": "c", "creator_id": "7", "creator_name": "Ann", "title": "<b>wow</b>", "view_count": 12,
                                      "created_at": "2026-01-01T00:00:00Z", "url": "https://clips.twitch.tv/c"}])
    monkeypatch.setattr(emote_stats, "favorite", lambda mgr, keys, rng=None: (Emote("twitch", "25", "Kappa"), 3))
    tab = tabmod.StatisticsTab()
    tab.section, tab.lookup_username = "lookup", "Ann"

    async def check(user):
        await user.should_see("Good to know")
        await user.should_see("Kappa")
        await user.should_see("Streams attended")
        assert html_with(user, "&lt;b&gt;wow") and not html_with(user, "<b>wow")

    run_tab(tab, check)
    found = lookup.read_more(tab, "Ann")
    assert [(f[0], f[1]) for f in found["facts"] if f[0] != "Chats most around"] == [
        ("Favorite emote", "Kappa"), ("Streams attended", "1"), ("Clips made", "1")]
    tab.have = frozenset({"kick"})
    assert lookup.read_more(tab, "Ann")["clips"] == [] and lookup.read_more(tab, "nobody") == {"facts": [], "clips": []}
