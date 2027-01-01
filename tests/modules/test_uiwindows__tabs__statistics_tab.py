# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Settings → Statistics dashboard, part 1: HTML helpers, tab state and date ranges, the
toolbar, section navigation, live updates, viewers' pictures and the saved filters.

Uses a real StatisticsManager on a temp statistics.db; the UI runs in NiceGUI's user
simulation (tests/ui_sim.py)."""

# Fixtures come from the shared file, so each test that takes one "redefines" an import.
# ruff: noqa: F811

from __future__ import annotations

import sys
import time
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))
TESTS = ROOT / "tests"
if str(TESTS) not in sys.path:
    sys.path.insert(0, str(TESTS))

import pytest  # noqa: E402
from nicegui import ui  # noqa: E402
from nicegui.testing.user_interaction import UserInteraction  # noqa: E402

import modules.uiwindows.tabs.statistics_tab as tabmod  # noqa: E402
from modules.statistics_insights import Insights  # noqa: E402
from _statistics_tab_env import (  # noqa: F401  (fixtures are used by name)
    FakeTimer, add, click_text, clickable, ctx, find_class, frame, html_with, icon_button, run_tab, seed, settled,
)


# --------------------------------------------------------------------------- module helpers


def test_constants_are_consistent():
    assert [s[0] for s in tabmod.SECTIONS] == ["overview", "streams", "categories", "community", "leaders", "emotes", "clips", "lifetime", "lookup", "export"]
    assert tabmod.LIVE_INTERVAL_SEC * tabmod.LIVE_REQUERY_EVERY == 30


# --------------------------------------------------------------------------- tab state


def test_new_tab_defaults(ctx):
    tab = tabmod.StatisticsTab()
    assert tab.name == "Statistics" and tab.dirty is False
    assert (tab.section, tab.range_key, tab.export_layout) == ("overview", "30d", "wide")
    assert tab.live_enabled and tab.have is None and tab.board is None
    assert tab.save() is None and tab.discard() is None
    assert tab.mgr is ctx.mgr
    assert isinstance(tab.insights, Insights) and tab.insights.mgr is ctx.mgr


def test_colors_follow_the_theme_and_survive_errors(ctx, monkeypatch):
    tab = tabmod.StatisticsTab()
    assert tab.colors().primary == ctx.theme.primary
    import modules.theme_manager as tm

    monkeypatch.setattr(tm, "get_theme_manager", Mock(side_effect=RuntimeError("no themes")))
    assert tab.colors().primary == "rgb(115,0,255)"


def test_range_selection(ctx):
    tab = tabmod.StatisticsTab()
    assert tab.date_range().label == "Last 30 days" and tab.comparing
    tab.range_key = "7d"
    assert tab.date_range().days == 7
    tab.range_key = "custom"
    assert tab.date_range().label == "Last 30 days"  # no dates yet
    tab.custom_start, tab.custom_end = "2026-03-10T00:00", "2026-03-01"
    rng = tab.date_range()
    assert rng.start == datetime(2026, 3, 1) and rng.days == 10
    tab.custom_start = "not a date"
    assert tab.date_range().label == "Last 30 days"
    tab.range_key = "all"
    assert not tab.comparing
    add(ctx.mgr, [("Old", "follow", 0, "", datetime(2025, 5, 5, 12).timestamp())])
    rng = tab.date_range()
    assert rng.label == "All time" and rng.start == datetime(2025, 5, 5)


def test_session_and_save_text(ctx, monkeypatch):
    tab = tabmod.StatisticsTab()
    ctx.mgr.data.session.start_time = time.time() - 3725
    assert tab._session_text() == "session 1:02:05"
    ctx.mgr.data.session.last_save_time = datetime(2026, 1, 1, 13, 4, 5).timestamp()
    assert tab._save_text() == "saved 13:04:05"
    ctx.mgr.data.session.last_save_time = 0
    assert tab._save_text() == "not saved yet"
    monkeypatch.setattr(tabmod, "get_statistics_manager", lambda: SimpleNamespace(data=None))
    assert tab._session_text() == "session —"
    assert tab._save_text() == "saved —"


# --------------------------------------------------------------------------- live updates


def test_live_timer_lifecycle(ctx, monkeypatch):
    tab = tabmod.StatisticsTab()
    tab._start_live()
    assert ctx.timers == []  # not built yet
    tab.root = SimpleNamespace(is_deleted=False)
    monkeypatch.setattr(tabmod.background_tasks, "create", lambda coro, name=None: coro.close())
    tab.on_enter()
    assert len(ctx.timers) == 1 and ctx.timers[0].interval == tabmod.LIVE_INTERVAL_SEC
    assert ctx.timers[0].callback == tab._live_tick
    tab._start_live()  # already running
    assert len(ctx.timers) == 1
    timer = tab.live_timer
    tab.on_exit()
    assert timer.active is False and tab.live_timer is None
    tab.live_enabled = False
    tab.on_enter()
    assert len(ctx.timers) == 1
    tab._stop_live()  # nothing to stop


def test_stop_live_tolerates_a_broken_timer(ctx):
    class Broken:
        @property
        def active(self):
            return True

        @active.setter
        def active(self, value):
            raise RuntimeError("deleted")

    tab = tabmod.StatisticsTab()
    tab.live_timer = Broken()
    tab._stop_live()
    assert tab.live_timer is None


def test_live_tick_stops_when_the_page_is_gone(ctx):
    tab = tabmod.StatisticsTab()
    tab.live_timer = FakeTimer(5, None)
    tab._live_tick()
    assert tab.live_timer is None and tab._tick == 0
    tab.root = SimpleNamespace(is_deleted=True)
    tab.live_timer = timer = FakeTimer(5, None)
    tab._live_tick()
    assert timer.active is False and tab._tick == 0


# --------------------------------------------------------------------------- building and the toolbar


def test_build_shows_toolbar_nav_and_overview(ctx, monkeypatch):
    seed(ctx.mgr)
    ensure = Mock()
    monkeypatch.setattr(ctx.mgr, "ensure_periodic_saving", ensure)
    tab = tabmod.StatisticsTab()

    async def check(user):
        for text in ("Today", "7 days", "30 days", "90 days", "All time", "Custom", "Overview", "Leaderboards",
                     "Lifetime", "Viewer lookup", "Export highlights", "Live", "Spotlight", "What happened",
                     "When your community is active", "Chat messages over time", "Most active viewer", "Alice"):
            await user.should_see(text)
        await user.should_see("compared with the previous 30 days")
        await user.should_not_see("No activity recorded in this range")

    run_tab(tab, check)
    ensure.assert_called_once()
    assert ctx.sheets and ctx.sheets[0][0] == "mycelian-statistics" and ".mst" in ctx.sheets[0][1]
    assert len(ctx.timers) == 1 and ctx.timers[0].active
    assert tab._session_label is not None and tab._save_label is not None


def test_build_survives_periodic_saving_errors(ctx, monkeypatch):
    monkeypatch.setattr(ctx.mgr, "ensure_periodic_saving", Mock(side_effect=RuntimeError("x")))
    tab = tabmod.StatisticsTab()

    async def check(user):
        await user.should_see("Spotlight")

    run_tab(tab, check)


def test_range_buttons_switch_presets(ctx):
    seed(ctx.mgr)
    tab = tabmod.StatisticsTab()

    async def check(user):
        click_text(user, "7 days")
        assert tab.range_key == "7d"
        await user.should_see("compared with the previous 7 days")
        click_text(user, "Today")
        assert tab.range_key == "today"
        await user.should_see("Today · compared with the previous 1 day")
        await settled(tab)
        assert frame(tab, "trend").data.special["series"]["bucket"] == "hour"

    run_tab(tab, check)


def test_custom_range_inputs(ctx):
    seed(ctx.mgr)
    tab = tabmod.StatisticsTab()

    async def check(user):
        click_text(user, "Custom")
        assert tab.range_key == "custom" and tab.custom_start and tab.custom_end
        start = next(e for e in user.find("From").elements if isinstance(e, ui.input))
        end = next(e for e in user.find("To").elements if isinstance(e, ui.input))
        assert start.value == tab.custom_start
        start.value = "2026-01-05"
        end.value = "2026-01-01T10:00"
        user.find("Apply").click()
        assert (tab.custom_start, tab.custom_end) == ("2026-01-05", "2026-01-01")
        await user.should_see("Jan 01, 2026 – Jan 05, 2026 · compared with the previous 5 days")
        # Switching back to custom keeps the chosen dates.
        click_text(user, "30 days")
        click_text(user, "Custom")
        assert tab.custom_start == "2026-01-05"

    run_tab(tab, check)


def test_live_switch_and_toolbar_buttons(ctx, monkeypatch):
    seed(ctx.mgr)
    tab = tabmod.StatisticsTab()
    saved = Mock()
    monkeypatch.setattr(tab, "_save_now", saved)

    async def check(user):
        timer = tab.live_timer
        switch = user.find(kind=ui.switch)
        switch.click()
        assert tab.live_enabled is False and timer.active is False and tab.live_timer is None
        await user.should_see("Paused")
        user.find(kind=ui.switch).click()
        assert tab.live_enabled is True and tab.live_timer is not None and tab.live_timer.active
        await user.should_see("Live")
        UserInteraction(user, {icon_button(user, "refresh")}, None).click()
        await user.should_see("Spotlight")
        UserInteraction(user, {icon_button(user, "save")}, None).click()

    run_tab(tab, check)
    saved.assert_called_once()


def test_nav_buttons_switch_sections(ctx):
    seed(ctx.mgr)
    tab = tabmod.StatisticsTab()

    async def check(user):
        click_text(user, "Leaderboards")
        assert tab.section == "leaders"
        await user.should_see("Top cheerers")
        click_text(user, "Lifetime")
        await user.should_see("All-time totals since you started using Mycelian")
        click_text(user, "Viewer lookup")
        await user.should_see("Search for a viewer")
        click_text(user, "Export highlights")
        await user.should_see("Share your stream highlights")
        click_text(user, "Overview")
        await user.should_see("Spotlight")
        nav = find_class(user, "mst-nav-btn")
        assert ["is-active" in c.classes for c in nav] == [True] + [False] * 9

    run_tab(tab, check)


# --------------------------------------------------------------------------- overview interactions


def test_open_viewer_ignores_blank_and_unknown_names(ctx):
    tab = tabmod.StatisticsTab()
    tab.open_viewer("")
    tab.open_viewer("?")
    assert tab.section == "overview" and tab.lookup_username == ""


# --------------------------------------------------------------------------- Twitch profile pictures

PIC = "https://static-cdn.jtvnw.net/jtv_user_pictures/x-profile_image-300x300.png"


def test_spotlight_shows_twitch_pictures_and_fills_late_ones(ctx, monkeypatch):
    from modules import twitch_avatars

    seed(ctx.mgr)
    known = {"Bob": PIC}
    asked = []
    monkeypatch.setattr(twitch_avatars, "cached_avatars", lambda names: {n: known[n] for n in names if n in known})
    monkeypatch.setattr(twitch_avatars, "request_avatars", lambda names, on_update=None: asked.append((list(names), on_update)))
    hops = []
    monkeypatch.setattr(tabmod, "run_on_ui_loop", lambda fn: hops.append(fn))
    tab = tabmod.StatisticsTab()

    async def check(user):
        await user.should_see("Spotlight")
        avatars = html_with(user, "mst-avatar")
        # Bob (bits) has a picture; Dan (watch streak) is a Twitch viewer still being fetched;
        # Alice (chat only, no Twitch counter) and Cara (gift subs) keep their initials.
        assert sum("<img" in a for a in avatars) == 1 and any(PIC in a and ">B<" in a for a in avatars)
        assert asked and sorted(asked[0][0]) == ["Bob", "Dan"]
        known["Dan"] = PIC
        asked[0][1]()  # the lookup thread reports back
        hops[0]()  # runs on the UI loop with no client context, as in the app
        assert sum("<img" in a for a in html_with(user, "mst-avatar")) == 2
        # Alice is both most active and top chatter.
        assert [name for name, _login, _x, _el in tab._pending_avatars] == ["Alice", "Alice", "Cara"]

    run_tab(tab, check)


def test_fill_pending_avatars_drops_deleted_elements(ctx, monkeypatch):
    from modules import twitch_avatars

    monkeypatch.setattr(twitch_avatars, "cached_avatars", lambda names: {})
    tab = tabmod.StatisticsTab()
    gone = SimpleNamespace(is_deleted=True)
    waiting = SimpleNamespace(is_deleted=False, set_content=lambda c: pytest.fail("no picture yet"))
    tab._pending_avatars = [("a", "a", "", gone), ("b", "b", "", waiting)]
    tab._fill_pending_avatars()
    assert tab._pending_avatars == [("b", "b", "", waiting)]


def test_pictures_go_by_login_when_the_name_differs(ctx, monkeypatch):
    from modules import twitch_avatars

    ctx.mgr.increment_twitch_messages("アン", user_id="5", login="ann_jp", platform="twitch")
    asked = []
    monkeypatch.setattr(twitch_avatars, "cached_avatars", lambda names: {n: PIC for n in names if n == "ann_jp" and asked})
    monkeypatch.setattr(twitch_avatars, "request_avatars", lambda names, on_update=None: asked.extend(names))
    tab = tabmod.StatisticsTab()
    assert tab.profile_pictures(["アン"]) == {} and asked == ["ann_jp"]
    assert tab.profile_pictures(["アン"]) == {"アン": PIC}


# --------------------------------------------------------------------------- filters


def set_filters(ctx, filters):
    ctx.settings.statistics_filters = filters


def test_filters_load_from_app_settings_and_ignore_junk(ctx, monkeypatch):
    set_filters(ctx, {"hidden_viewers": ["Bob", ""], "spotlight_hidden": "chat", "bogus": [1]})
    tab = tabmod.StatisticsTab()
    assert tab.hidden_viewers == ["Bob"] and tab.filters["spotlight_hidden"] == []
    assert set(tab.filters) == set(tabmod.StatisticsTab.FILTER_KEYS)
    ctx.settings.statistics_filters = "broken"
    assert tabmod.StatisticsTab().filters["hidden_viewers"] == []
    monkeypatch.setattr(tabmod.dataobjects, "state_manager", None)
    tab = tabmod.StatisticsTab()  # no settings at all: defaults, and saving is a no-op
    tab.set_filter("hidden_viewers", ["x"])
    assert tab.hidden_viewers == ["x"]


def test_hidden_viewers_dialog_saves_and_applies_to_leaderboards(ctx, monkeypatch):
    seed(ctx.mgr)
    tab = tabmod.StatisticsTab()
    tab.section = "leaders"

    async def check(user):
        await user.should_see("Hide viewers…")
        user.find("Hide viewers…").click()
        await user.should_see("Hidden viewers")
        picker = [s for s in user.find(kind=ui.select).elements if s.props.get("label") == "Viewers"][0]
        picker.value = ["Alice", "alice ", "NightBot"]
        (save,) = [b for b in user.find(kind=ui.button).elements if b.text == "Save"]
        UserInteraction(user, {save}, None).click()
        assert tab.hidden_viewers == ["Alice", "NightBot"]
        assert ctx.saved[-1]["statistics_filters"]["hidden_viewers"] == ["Alice", "NightBot"]
        await user.should_see("Hidden viewers (2)")
        await settled(tab)
        assert [r["username"] for r in frame(tab, "top_chatters").data.rows] == ["Bob"]

    run_tab(tab, check)


def test_export_filter_chips_and_layout_update_in_place(ctx, monkeypatch):
    seed(ctx.mgr)
    set_filters(ctx, {"export_hidden_sections": ["boards"], "hidden_viewers": ["Bob"]})
    tab = tabmod.StatisticsTab()
    tab.section = "export"

    async def check(user):
        await user.should_see("Headline tiles")
        await user.should_see("Bob")
        assert ctx.renders[-1]["extra"]["hidden_sections"] == ["boards"]
        body_first = list(tab.body.default_slot.children)
        click_text(user, "Footer totals")
        await settled(tab)
        assert tab.filters["export_hidden_sections"] == ["boards", "footer"]
        assert ctx.renders[-1]["extra"]["hidden_sections"] == ["boards", "footer"]
        click_text(user, "Bits cheered")
        await settled(tab)
        assert ctx.renders[-1]["extra"]["hidden_kpis"] == ["bits"]
        (chip,) = {clickable(e) for e in user.find("Lists").elements} & {
            c for c in user.find(kind=ui.element).elements if "mst-chip" in c.classes
        }
        UserInteraction(user, {chip}, None).click()
        await settled(tab)
        assert tab.filters["export_hidden_sections"] == ["footer"]
        assert ctx.saved[-1]["statistics_filters"]["export_hidden_sections"] == ["footer"]
        n = len(ctx.renders)
        click_text(user, "Portrait 4:5")
        await settled(tab)
        assert tab.export_layout == "portrait" and len(ctx.renders) == n + 1
        assert ctx.renders[-1]["layout"] == "portrait" and "is-portrait" in tab._export_preview.classes
        tab._set_export_layout("portrait")  # no change
        assert len(ctx.renders) == n + 1
        click_text(user, "Wide 16:9")
        await settled(tab)
        assert "is-portrait" not in tab._export_preview.classes
        assert list(tab.body.default_slot.children) == body_first  # nothing rebuilt
        highlights = ctx.renders[-1]["highlights"]
        assert all(e["username"] != "Bob" for e in highlights.get("top_chat_messages") or [])

    run_tab(tab, check)


# --------------------------------------------------------------------------- services and live updates


def test_the_live_tick_refreshes_cards_every_30_seconds_and_lifetime_every_time(ctx, monkeypatch):
    tab = tabmod.StatisticsTab()
    tab.root = SimpleNamespace(is_deleted=False)
    tab._session_label, tab._save_label, tab.board = Mock(), Mock(), Mock()
    refreshed = []
    tab.board.refresh = lambda: refreshed.append(tab._tick)
    monkeypatch.setattr(tabmod.background_tasks, "create", lambda coro, name=None: None)
    for _ in range(tabmod.LIVE_REQUERY_EVERY):
        tab._live_tick()
    assert refreshed == [tabmod.LIVE_REQUERY_EVERY]
    tab._session_label.set_text.assert_called()
    tab.section = "lifetime"
    tab._live_tick()
    assert len(refreshed) == 2
    tab.board = None  # viewer lookup and export have no board
    tab._live_tick()


def test_a_past_range_shows_nothing_new(ctx):
    tab = tabmod.StatisticsTab()
    assert tab.shows_now()
    tab.range_key, tab.custom_start, tab.custom_end = "custom", "2020-01-01", "2020-01-02"
    assert not tab.shows_now()
    tab.custom_end = datetime.now().strftime("%Y-%m-%d")
    assert tab.shows_now()


def test_sections_and_cards_of_services_that_are_not_connected_are_gone(ctx):
    seed(ctx.mgr)
    ctx.have = frozenset({"kick"})
    tab = tabmod.StatisticsTab()

    async def check(user):
        await user.should_not_see("Bits cheered")
        assert frame(tab, "trend").data.special["series"]["types"].get("bit") is not None  # events from before services were kept stay
        tab._set_section("leaders")
        await settled(tab)
        assert "top_cheerers" not in tab.board.frames and "top_chatters" in tab.board.frames
        ctx.have = frozenset({"kick", "twitch"})
        await tab._check_services()
        await settled(tab)
        assert "top_cheerers" in tab.board.frames

    run_tab(tab, check)


def test_without_any_service_the_page_links_to_the_settings(ctx, monkeypatch):
    import modules.help_system.contextual_help as contextual

    went = []
    monkeypatch.setattr(contextual, "navigate_to_settings_subtab", went.append)
    ctx.have = frozenset()
    tab = tabmod.StatisticsTab()

    async def check(user):
        await user.should_see("No service is connected")
        user.find("Set up Kick").click()
        assert went == ["Kick"]

    run_tab(tab, check)


def test_a_section_that_cannot_be_built_shows_a_notice(ctx, monkeypatch):
    monkeypatch.setattr(tabmod, "CardBoard", Mock(side_effect=RuntimeError("bad card")))

    async def check(user):
        await user.should_see("Statistics could not be loaded. Check the log for details.")

    run_tab(tabmod.StatisticsTab(), check)


def test_counting_words_can_be_switched_off(ctx, monkeypatch):
    from modules import chat_words

    monkeypatch.setattr(chat_words, "counting_words", lambda: getattr(ctx.settings, "statistics_chat_words", True))
    asked, forgotten = [], []
    monkeypatch.setattr(tabmod, "confirm_dialog", lambda *a, **k: asked.append(k["on_confirm"]))
    monkeypatch.setattr(chat_words, "forget", forgotten.append)
    tab = tabmod.StatisticsTab()
    tab.section = "community"

    async def check(user):
        await user.should_see("Top words")
        switch = next(s for s in user.find(kind=ui.switch).elements if s.text == "Count words")
        switch.set_value(False)
        assert ctx.saved[-1] == {"statistics_chat_words": False} and len(asked) == 1 and forgotten == []
        await asked[0]()
        assert forgotten == [ctx.mgr]
        await user.should_see("Counting words is switched off.")

    run_tab(tab, check)


def test_the_image_leaves_out_what_is_not_connected(ctx):
    ctx.have = frozenset({"kick"})
    tab = tabmod.StatisticsTab()
    tab.have = ctx.have
    _highlights, _source, extra = tab._export_inputs(tab.date_range())
    assert {"bits"} <= set(extra["hidden_kpis"]) and {"cheerers", "points"} <= set(extra["hidden_boards"]) and "clips" in extra["hidden_sections"]
