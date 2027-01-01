# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""The Overview cards: headline tiles, activity over time, Spotlight, what happened and the heatmap."""

# Fixtures come from the shared file, so each test that takes one "redefines" an import.
# ruff: noqa: F811

from __future__ import annotations

import sys
import json
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from nicegui import ui  # noqa: E402
from nicegui.testing.user_interaction import UserInteraction  # noqa: E402
from ui_sim import until  # noqa: E402

import modules.uiwindows.tabs.statistics_overview as overview  # noqa: E402
import modules.uiwindows.tabs.statistics_tab as tabmod  # noqa: E402
from modules.statistics_cards import MOST_ACTIVE_TYPES, SPOTLIGHT_PICKS  # noqa: E402
from modules.statistics_insights import EVENT_TYPES, METRICS  # noqa: E402
from _statistics_tab_env import (  # noqa: E402, F401  (fixtures are used by name)
    add, click_text, ctx, find_class, frame, recent, run_tab, seed, settled,
)


def tiles(tab):
    return frame(tab, "tiles").drawn.tiles


def chart(tab, key="trend"):
    return frame(tab, key).drawn.chart


def sub(tab, key="trend"):
    return frame(tab, key).sub.text


def picks(tab):
    return {kicker: rows for kicker, _icon, rows, _unit in frame(tab, "spotlight").data.special}


def test_tiles_show_every_headline_number(ctx):
    seed(ctx.mgr)
    tab = tabmod.StatisticsTab()

    async def check(user):
        assert set(tiles(tab)) == {m.key for m in METRICS}
        assert tiles(tab)["chat"]["value"].text == "4" and tiles(tab)["bits"]["value"].text == "500"
        assert "is-active" in tiles(tab)["chat"]["el"].classes

    run_tab(tab, check)


def test_empty_statistics_show_helpful_notices(ctx):
    tab = tabmod.StatisticsTab()

    async def check(user):
        for text in ("No activity recorded in this range", "Mycelian records events while it runs",
                     "No viewer activity in this range yet.", "Nothing recorded in this range.", "No messages in this range."):
            await user.should_see(text)
        await user.should_not_see("Show all time")
        assert sub(tab) == "per day · total 0"

    run_tab(tab, check)


def test_old_events_offer_the_all_time_range(ctx):
    add(ctx.mgr, [("Old", "follow", 0, "", datetime(2024, 2, 3, 12).timestamp()),
                  ("Old", "follow", 0, "", datetime(2024, 2, 5, 12).timestamp())])
    tab = tabmod.StatisticsTab()

    async def check(user):
        await user.should_see("The event log covers Feb 03, 2024 to Feb 05, 2024 (2 events). Try All time.")
        user.find("Show all time").click()
        assert tab.range_key == "all"
        await settled(tab)
        await user.should_not_see("No activity recorded in this range")
        await user.should_not_see("compared with the previous")

    run_tab(tab, check)


def test_a_tile_charts_its_number_and_is_remembered(ctx):
    seed(ctx.mgr)
    tab = tabmod.StatisticsTab()

    async def check(user):
        click_text(user, "Bits cheered")
        assert "is-active" in tiles(tab)["bits"]["el"].classes and "is-active" not in tiles(tab)["chat"]["el"].classes
        assert frame(tab, "trend").title.text == "Bits cheered over time"
        assert "total 500 · peak 500 on" in sub(tab)
        tab.board.select_metric("viewers")
        assert sub(tab) == "per day · distinct viewers in each day"
        assert chart(tab).options["series"][0]["name"] == "Active viewers"

    run_tab(tab, check)
    again = tabmod.StatisticsTab()

    async def check_again(user):
        assert frame(again, "trend").title.text == "Active viewers over time"

    tabmod._layout_writer.flush()
    run_tab(again, check_again)


def test_a_remembered_number_of_a_service_that_is_gone_falls_back(ctx):
    ctx.settings.statistics_layout = {"overview": [{"card": "trend", "options": {"metric": "bits"}}]}
    ctx.have = frozenset({"kick"})
    tab = tabmod.StatisticsTab()

    async def check(user):
        assert frame(tab, "trend").title.text == "Chat messages over time"

    run_tab(tab, check)


def test_the_trend_can_be_a_line_and_leave_out_the_previous_period(ctx):
    seed(ctx.mgr)
    tab = tabmod.StatisticsTab()

    async def check(user):
        trend, first = frame(tab, "trend"), chart(tab)
        assert first.options["series"][0]["type"] == "bar" and "markLine" in first.options["series"][0]
        tab.board.set_option(trend, next(c for c in trend.spec.choices if c.key == "compare"), "off")
        assert "markLine" not in chart(tab).options["series"][0]
        tab.board.change(trend, view="line")
        # Drawn in place: a rebuilt page lost the scroll position on Windows.
        assert chart(tab) is first and first.options["series"][0]["type"] == "line"

    run_tab(tab, check)


def test_trend_texts_follow_the_length_of_the_range(ctx):
    seed(ctx.mgr)
    tab = tabmod.StatisticsTab()
    tab.range_key = "today"

    async def check(user):
        assert sub(tab).startswith("per hour · total 4") and " at " in sub(tab)
        today = datetime.now()
        tab.custom_start, tab.custom_end = (today - timedelta(days=300)).strftime("%Y-%m-%d"), today.strftime("%Y-%m-%d")
        tab.range_key = "custom"
        tab.rebuild()
        await settled(tab)
        assert sub(tab).startswith("per week · total 5 · peak") and "week of" in sub(tab)
        tab.set_range("all")
        await settled(tab)
        await user.should_see("in range")
        assert "markLine" not in chart(tab).options["series"][0]

    run_tab(tab, check)


def test_spotlight_names_open_the_viewer(ctx):
    seed(ctx.mgr)
    tab = tabmod.StatisticsTab()

    async def check(user):
        for text in ("Top gifter", "Longest watch streak", "500 bits"):
            await user.should_see(text)
        click_text(user, "Cara")
        assert tab.section == "lookup" and tab.lookup_username == "Cara"
        await user.should_see("Recent activity")

    run_tab(tab, check)


def test_what_happened_rows_chart_their_number(ctx):
    seed(ctx.mgr)
    add(ctx.mgr, [("Kim", "connector", 1, "", recent())])
    tab = tabmod.StatisticsTab()

    async def check(user):
        assert sub(tab, "mix") == "11 events from 6 viewers"
        click_text(user, "Gift subs")
        assert frame(tab, "trend").title.text == "Gifted subs over time"
        rows = find_class(user, "mst-bar-row")
        assert {"is-link" in r.classes for r in rows} == {True, False}  # connector runs have no number to chart
        assert all("giveaway_draw_complete" not in str(r.props) for r in rows)

    run_tab(tab, check)


def test_the_heatmap_counts_chat_or_everything(ctx):
    seed(ctx.mgr)
    tab = tabmod.StatisticsTab()

    def counted():
        return sum(v[2] for v in chart(tab, "heatmap").options["series"][0]["data"])

    async def check(user):
        assert "busiest" in sub(tab, "heatmap") and counted() == 4
        first = chart(tab, "heatmap")
        click_text(user, "All events")
        assert await until(lambda: counted() == 10)
        assert chart(tab, "heatmap") is first
        buttons = frame(tab, "heatmap").inline["scope"]
        assert "is-active" in buttons["all"].classes and "is-active" not in buttons["chat"].classes

    run_tab(tab, check)


def test_cards_update_live_and_only_when_their_numbers_changed(ctx):
    seed(ctx.mgr)
    tab = tabmod.StatisticsTab()

    async def check(user):
        spotlight, mix, heat = frame(tab, "spotlight"), frame(tab, "mix"), chart(tab, "heatmap")

        def state():
            return list(spotlight.body.descendants()), list(mix.body.descendants()), json.dumps(heat.options)

        before = state()
        await tab.board.refresh()
        assert state() == before
        tab.board._rest_until = 0.0
        add(ctx.mgr, [("Zed", "bit", 2000, "Cheer", recent()), ("Kim", "chat_message", 1, "", recent())])
        await tab.board.refresh()
        assert all(a != b for a, b in zip(state(), before))
        await user.should_see("2,000 bits")
        assert sub(tab, "mix") == "12 events from 7 viewers" and tiles(tab)["bits"]["value"].text == "2,500"

    run_tab(tab, check)


def test_spotlight_menu_chooses_picks_and_what_counts_as_active(ctx):
    seed(ctx.mgr)
    tab = tabmod.StatisticsTab()

    async def check(user):
        tool = frame(tab, "spotlight").tool
        boxes = {b.text: b for b in user.find(kind=ui.checkbox).elements}
        assert len(picks(tab)) == 5 and tool.button.props.get("color") is None
        boxes["Top chatter"].value = False
        assert tab.filters["spotlight_hidden"] == ["chat"] and tool.button.props.get("color") == "primary"
        assert await until(lambda: "Top chatter" not in picks(tab))
        boxes["Top chatter"].value = True
        assert tab.filters["spotlight_hidden"] == []
        for event_type in MOST_ACTIVE_TYPES:
            boxes[EVENT_TYPES[event_type].label].value = event_type == "bit"
        assert tab.active_types() == ("bit",)
        assert await until(lambda: picks(tab)["Most active viewer"][0]["username"] == "Bob")
        boxes["Bits"].value = False  # the last type can't be unticked
        assert boxes["Bits"].value is True and tab.active_types() == ("bit",)
        (everything,) = [b for b in user.find(kind=ui.button).elements if b.text == "All"]
        UserInteraction(user, {everything}, None).click()
        assert tab.filters["spotlight_active_types"] == [] and boxes["Chat messages"].value is True

    run_tab(tab, check)


def test_hidden_viewers_drop_out_of_the_spotlight(ctx):
    seed(ctx.mgr)
    ctx.settings.statistics_filters = {"hidden_viewers": ["BOB"]}
    tab = tabmod.StatisticsTab()

    async def check(user):
        assert picks(tab)["Biggest supporter (bits)"] == [] and picks(tab)["Top chatter"][0]["username"] == "Alice"
        assert frame(tab, "spotlight").tool.hidden_button.text == "Hidden viewers (1)"
        tab.set_filter("spotlight_hidden", [k for k, *_r in SPOTLIGHT_PICKS])
        tab.board.reload(frame(tab, "spotlight"))
        await user.should_see("All Spotlight picks are hidden", retries=20)

    run_tab(tab, check)


def test_spotlight_offers_only_picks_of_connected_services():
    assert [key for key, _label in overview.spotlight_picks_for({"kick"})] == ["active", "chat", "gifts"]
    assert len(overview.spotlight_picks_for({"twitch"})) == 5


def test_past_streams_have_their_own_section(ctx, monkeypatch):
    from modules import stream_sessions

    monkeypatch.setattr(stream_sessions, "history", lambda: [])
    tab = tabmod.StatisticsTab()
    tab.section = "streams"

    async def check(user):
        await user.should_see("No streams yet.")
        first = frame(tab, "stream_reports").drawn
        await tab.board.refresh()
        assert frame(tab, "stream_reports").drawn is first  # the open report isn't closed by a live update

    run_tab(tab, check)
