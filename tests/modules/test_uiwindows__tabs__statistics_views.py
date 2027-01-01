# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""How a statistics card draws its numbers."""

# Fixtures come from the shared file, so each test that takes one "redefines" an import.
# ruff: noqa: F811

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from nicegui import ui  # noqa: E402
from ui_sim import run_ui  # noqa: E402

import modules.uiwindows.tabs.statistics_views as views  # noqa: E402
from modules.statistics_card_types import CardData  # noqa: E402
from modules.uiwindows.tabs.statistics_charts import ChartColors  # noqa: E402
from _statistics_tab_env import click_text, clickable, find_class  # noqa: E402

COLORS = ChartColors.from_theme(None)
PIC = "https://static-cdn.jtvnw.net/jtv_user_pictures/x-profile_image-300x300.png"


def test_icon_and_initial_escape_html():
    assert views.icon_html("chat") == '<span class="material-icons " aria-hidden="true">chat</span>'
    assert 'class="material-icons big"' in views.icon_html("x", "big")
    assert "&lt;b&gt;" in views.icon_html("<b>")
    assert views.initial("  bob") == "B"
    assert views.initial("") == "?" and views.initial(None) == "?" and views.initial("   ") == "?"
    assert views.initial("<x") == "&lt;"


def test_sparkline_empty_cases():
    for values in ([], [5], [0, 0, 0]):
        svg = views.sparkline(values)
        assert svg == '<svg class="mst-spark" width="74" height="24"></svg>'


def test_sparkline_draws_the_trend_and_marks_the_latest_point():
    svg = views.sparkline([0, 5, 10], width=46, height=16)
    assert 'viewBox="0 0 46 16"' in svg
    assert 'points="3.0,13.0 23.0,8.0 43.0,3.0"' in svg
    assert '<circle cx="43.0" cy="3.0"' in svg


def test_sparkline_bins_long_series_into_twelve_points():
    svg = views.sparkline([1] * 30 + [None] * 6)
    points = svg.split('points="')[1].split('"')[0].split()
    assert len(points) == 12


def test_delta_html_variants():
    assert views.delta_html(5, 3, False) == ""
    assert views.delta_html(5, None, True) == ""
    assert "is-new" in views.delta_html(5, 0, True) and "New" in views.delta_html(5, 0, True)
    assert views.delta_html(0, 0, True) == '<span class="mst-delta is-none">—</span>'
    flat = views.delta_html(100.2, 100, True)
    assert "is-flat" in flat and "0%" in flat and 'title="Previous period: 100"' in flat
    up = views.delta_html(150, 100, True)
    assert "is-up" in up and "trending_up" in up and "50%" in up
    down = views.delta_html(25, 100, True)
    assert "is-down" in down and "trending_down" in down and "75%" in down
    assert "999%+" in views.delta_html(5000, 1, True)


def test_avatar_html_variants():
    assert views.avatar_html("bob") == '<div class="mst-avatar">B</div>'
    with_pic = views.avatar_html("bob", PIC, "is-lg")
    assert with_pic.startswith('<div class="mst-avatar is-lg has-photo">B<img src="https://static-cdn')
    assert 'onerror="this.remove()"' in with_pic and 'referrerpolicy="no-referrer"' in with_pic
    assert "loading=" not in with_pic  # lazy images may never load once the page is open
    assert "<img" not in views.avatar_html("bob", "http://plain/x.png")
    assert "&lt;" in views.avatar_html("<x>")


# --------------------------------------------------------------------------- drawing


def on_page(data, view, check):
    """Draw *data* as *view* and run ``check(user, drawn, opened)``; *opened* collects clicked viewers."""
    opened, drawn = [], []

    async def run(user):
        await check(user, drawn[0], opened)

    run_ui(lambda: drawn.append(views.draw(view, data, lambda: COLORS, opened.append)), run)


ROWS = [{"username": "<b>Ann</b>", "value": 1200, "detail": "since 2020"}, {"username": "Bob", "value": 3, "open": "Bob (Kick)"},
        {"username": "Kappa", "value": 1, "viewer": False, "picture": "https://cdn.example/k.png"}]


def test_lists_bars_and_tables_open_a_viewer_and_escape_names():
    async def check(user, _drawn, opened):
        await user.should_see("&lt;b&gt;Ann&lt;/b&gt;")
        await user.should_not_see("<b>Ann</b>")
        click_text(user, "Bob")
        assert opened == ["Bob (Kick)"]

    for view in ("list", "bars", "table"):
        on_page(CardData(rows=ROWS, unit="uses"), view, check)


def test_rows_that_are_not_viewers_cannot_be_clicked():
    async def check(user, _drawn, _opened):
        rows = find_class(user, "mst-rank-row")
        assert ["is-static" in r.classes for r in rows] == [False, False, True] and clickable(rows[2]) is None
        assert rows[0].props["title"] == "<b>Ann</b>: 1,200 uses (since 2020)"
        await user.should_see("https://cdn.example/k.png")

    on_page(CardData(rows=ROWS, unit="uses"), "list", check)


def test_rows_without_numbers_are_a_plain_list():
    rows = [{"username": "Longest stream", "value": 0, "text": "5 h 44 min", "viewer": False}]

    async def check(user):
        assert "is-plain" in next(iter(find_class(user, "mst-rank"))).classes and not list(find_class(user, "mst-rank-pos"))
        await user.should_see("5 h 44 min")
        await user.should_not_see("mst-rank-bar")

    run_ui(lambda: views.ranked_list(rows, ""), check)


def test_a_row_can_open_a_web_page(monkeypatch):
    pages = []
    monkeypatch.setattr(views.webbrowser, "open", lambda url, new=0: pages.append(url))

    async def check(user, _drawn, opened):
        click_text(user, "Clip")
        assert pages == ["https://clips.example/1"] and opened == []

    on_page(CardData(rows=[{"username": "Clip", "value": 1, "url": "https://clips.example/1"},
                           {"username": "Bad", "value": 1, "url": "javascript:alert(1)", "viewer": False}]), "list", check)


def test_a_table_over_time_shows_the_period_before():
    async def check(user, _drawn, _opened):
        for text in ("Uses", "Period before", "<td>Jan 02</td>", "2,000", "7"):
            await user.should_see(text)

    on_page(CardData(labels=["Jan 01", "Jan 02"], values=[1, 2000], previous=[7, 8], unit="uses"), "table", check)


def test_numbers_update_in_place_until_the_labels_change():
    async def check(user, drawn, _opened):
        first = find_class(user, "mst-kv-value")
        assert drawn.update(CardData(facts=[("Uses", "2", "")]))
        assert find_class(user, "mst-kv-value") == first and first[0].text == "2"
        assert not drawn.update(CardData(facts=[("Runs", "2", "")]))

    on_page(CardData(facts=[("Uses", "1", "")]), "facts", check)


def test_numbers_can_have_a_list_below():
    async def check(user, drawn, _opened):
        await user.should_see("Most used")
        await user.should_see("Overlay A")
        assert not drawn.update(CardData(facts=[("Uses", "1", "Overlay A")], rows=[]))

    on_page(CardData(facts=[("Uses", "1", "Overlay A")], rows=ROWS, rows_title="Most used", unit="uses"), "facts", check)


def test_charts_update_in_place():
    over_time = CardData(labels=["a", "b"], values=[1, 2], unit="uses", previous=[4, 4])
    steps = CardData(labels=["Level 1"], values=[3], unit="completed", dated=False)
    parts = CardData(rows=ROWS, unit="uses", total=2000)

    def expect(kind, extra):
        async def check(user, drawn, _opened):
            (chart,) = user.find(kind=ui.echart).elements
            assert chart.options["series"][0]["type"] == kind and extra(chart.options)
            assert drawn.update(CardData(labels=["c"], values=[9], rows=ROWS[:1], unit="uses"))
            assert list(user.find(kind=ui.echart).elements) == [chart]

        return check

    on_page(over_time, "columns", expect("bar", lambda o: "markLine" in o["series"][0]))
    on_page(over_time, "line", expect("line", lambda o: o["series"][0]["name"] == "Uses"))
    on_page(steps, "columns", expect("bar", lambda o: o["yAxis"]["show"] is False))
    on_page(parts, "donut", expect("pie", lambda o: o["series"][0]["data"][-1]["name"] == "Other"))
