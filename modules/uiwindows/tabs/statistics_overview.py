# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""The statistics cards that draw themselves: headline tiles, activity over time, Spotlight,
what happened, the weekly heatmap and the past streams.

Each is a :class:`~.statistics_views.Drawn` made with ``(board, frame, data)``.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Optional, Sequence, Tuple

from nicegui import ui

from ...statistics_card_types import CardData
from ...statistics_cards import HEATMAP_SCOPES, METRIC_NEEDS, MOST_ACTIVE_TYPES, SPOTLIGHT_PICKS, metrics_for
from ...statistics_insights import EVENT_TYPES, METRICS, METRICS_BY_KEY, Insights, Metric, compact
from ...ui_kit import esc, gone
from ...ui_tooltip import clickable as make_clickable
from .statistics_charts import time_columns, weekly_heatmap
from .statistics_views import Drawn, delta_html, empty, icon_html, sparkline

WEEKDAYS = ("Mondays", "Tuesdays", "Wednesdays", "Thursdays", "Fridays", "Saturdays", "Sundays")
_PER = {"hour": "per hour", "day": "per day", "week": "per week"}


class Tiles(Drawn):
    """One tile per headline number. Clicking a tile charts it in "Activity over time"."""

    def __init__(self, board: Any, frame: Any, data: CardData) -> None:
        self.board, self.frame = board, frame
        self.metrics = metrics_for(board.page.have)
        self.log = data.special["log"]
        if self.log is not None:
            self._nothing_here(self.log)
        self.tiles: Dict[str, Dict[str, Any]] = {}
        with ui.element("div").classes("mst-kpis"):
            for metric in self.metrics:
                self.tiles[metric.key] = self._tile(metric, data.special)

    def _nothing_here(self, log: Dict[str, Any]) -> None:
        with ui.element("div").classes("mst-card mb-3"):
            with ui.row().classes("items-center gap-3 no-wrap"):
                ui.icon("info").classes("text-theme-info")
                with ui.column().classes("gap-0"):
                    ui.label("No activity recorded in this range").classes("font-semibold")
                    if log.get("total_rows"):
                        first, last = (datetime.fromtimestamp(log[k]).strftime("%b %d, %Y") for k in ("min_timestamp", "max_timestamp"))
                        ui.label(f"The event log covers {first} to {last} ({log['total_rows']:,} events). Try All time.").classes("mst-muted")
                    else:
                        ui.label("Mycelian records events while it runs: chat, alerts, commands, giveaways and more.").classes("mst-muted")
            if log.get("total_rows") and self.board.page.range_key != "all":
                ui.button("Show all time", on_click=lambda: self.board.page.set_range("all")).props(
                    "flat no-caps dense color=primary").classes("mt-2")

    def _numbers(self, metric: Metric, special: Dict[str, Any]) -> Tuple[str, str]:
        value = Insights.metric_value(special["summary"], metric)
        previous = Insights.metric_value(special["prev"], metric) if special["prev"] else None
        delta = delta_html(value, previous, special["prev"] is not None) or '<span class="mst-tile-note">in range</span>'
        return compact(value), delta + sparkline(Insights.metric_series(special["series"], metric))

    def _tile(self, metric: Metric, special: Dict[str, Any]) -> Dict[str, Any]:
        value, foot = self._numbers(metric, special)
        tile = ui.element("button").classes("mst-tile" + (" is-active" if metric.key == self.board.metric() else "")).props("type=button")
        tile.props["title"] = f"Show {metric.label.lower()} over time"
        with tile:
            ui.html(f'<div class="mst-tile-label">{icon_html(metric.icon)}{esc(metric.label)}</div>', sanitize=False)
            value_label = ui.label(value).classes("mst-tile-value")
            foot_html = ui.html(foot, sanitize=False).classes("mst-tile-foot")
        tile.on("click", lambda _e, key=metric.key: self.board.select_metric(key))
        return {"el": tile, "value": value_label, "foot": foot_html}

    def update(self, data: CardData) -> bool:
        if data.special["log"] != self.log or metrics_for(self.board.page.have) != self.metrics:
            return False
        active = self.board.metric()
        for metric in self.metrics:
            ref = self.tiles[metric.key]
            value, foot = self._numbers(metric, data.special)
            ref["value"].set_text(value)
            ref["foot"].set_content(foot)
            ref["el"].classes(add="is-active") if metric.key == active else ref["el"].classes(remove="is-active")
        return True


class Trend(Drawn):
    """Activity over time for the chosen headline number."""

    def __init__(self, board: Any, frame: Any, data: CardData) -> None:
        self.board, self.frame = board, frame
        self.chart = ui.echart({}).classes("mst-chart").style("min-height: 280px")
        self.update(data)

    def update(self, data: CardData) -> bool:
        metric = METRICS_BY_KEY[self.board.metric()]
        series, before = data.special["series"], data.special["prev_series"]
        values = Insights.metric_series(series, metric)
        previous = None
        if before and self.board.option(self.frame, "compare") == "on":
            previous = Insights.metric_series(before, metric)[: len(values)]
        self.chart.options.clear()
        self.chart.options.update(time_columns(series["labels"], values, self.board.page.colors(), series_name=metric.label,
                                               previous=previous, as_line=self.frame.item.view == "line"))
        self.chart.update()
        self.frame.title.set_text(f"{metric.label} over time")
        self.frame.sub.set_text(self._sub(metric, series, values))
        return True

    @staticmethod
    def _sub(metric: Metric, series: Dict[str, Any], values: Sequence[float]) -> str:
        per = _PER[series["bucket"]]
        if metric.distinct_users:
            return f"{per} · distinct viewers in each {per.split()[-1]}"
        total = sum(values)
        sub = f"{per} · total {compact(total)}"
        if total:
            i = max(range(len(values)), key=lambda j: values[j])
            when = {"hour": " at ", "day": " on ", "week": ", "}[series["bucket"]]
            sub += f" · peak {compact(values[i])}{when}{series['labels'][i].replace('Week of', 'week of')}"
        return sub


class Spotlight(Drawn):
    """The top viewer of a few boards."""

    def __init__(self, board: Any, frame: Any, data: CardData) -> None:
        page, picks = board.page, data.special
        pictures = page.profile_pictures([rows[0]["username"] for _k, _i, rows, _u in picks if rows])
        with ui.element("div").classes("mst-grid").style("gap:8px"):
            for kicker, icon, rows, unit in picks:
                if rows:
                    self._pick(page, kicker, icon, rows[0], unit, pictures)
            if not picks:
                empty("All Spotlight picks are hidden. Use the filter button to show some.", "filter_list_off")
            elif not any(rows for _k, _i, rows, _u in picks):
                empty("No viewer activity in this range yet.", "emoji_events")

    @staticmethod
    def _pick(page: Any, kicker: str, icon: str, row: Dict[str, Any], unit: str, pictures: Dict[str, str]) -> None:
        spot = ui.element("div").classes("mst-spot")
        with spot:
            page.avatar(row["username"], pictures)
            with ui.column().classes("gap-0 min-w-0 grow"):
                ui.html(f'<div class="mst-spot-kicker">{icon_html(icon, "text-sm align-middle")} {esc(kicker)}</div>', sanitize=False)
                ui.label(row["username"]).classes("mst-spot-name")
                ui.label(f"{compact(row['value'])} {unit}").classes("mst-spot-value")
        make_clickable(spot).on("click", lambda _e, name=row["username"]: page.open_viewer(name))


def spotlight_picks_for(have: Any) -> List[Tuple[str, str]]:
    """(key, label) of the Spotlight picks that make sense with these services."""
    needs = {"bits": METRIC_NEEDS["bits"], "streak": METRIC_NEEDS["points"]}
    return [(key, kicker) for key, kicker, *_rest in SPOTLIGHT_PICKS if key not in needs or set(needs[key]) & set(have)]


class SpotlightFilter:
    """The Spotlight's filter button: which picks show, what "Most active" counts, hidden viewers."""

    def __init__(self, board: Any, frame: Any) -> None:
        self.board, self.page, self.frame = board, board.page, frame
        self.busy = False
        self.type_boxes: Dict[str, Any] = {}
        self.button = ui.button(icon="filter_list").props("flat round dense").tooltip("Choose what Spotlight shows")
        with self.button, ui.menu().props("anchor='bottom right' self='top right'"), ui.column().classes("mst mst-menu"):
            self._menu()
        self.mark()

    def _menu(self) -> None:
        ui.label("Show").classes("mst-option-label")
        hidden = set(self.page.filters.get("spotlight_hidden") or [])
        for key, kicker in spotlight_picks_for(self.page.have):
            ui.checkbox(kicker, value=key not in hidden, on_change=lambda _e, k=key: self._toggle_pick(k)).props("dense")
        with ui.row().classes("w-full items-center justify-between no-wrap mt-3"):
            ui.label("Most active viewer counts").classes("mst-option-label")
            ui.button("All", on_click=self._count_everything).props("flat dense no-caps size=sm color=primary")
        active = set(self.page.active_types())
        with ui.column().classes("gap-0").style("max-height: 220px; overflow-y: auto"):
            for key in MOST_ACTIVE_TYPES:
                self.type_boxes[key] = ui.checkbox(EVENT_TYPES[key].label, value=key in active,
                                                   on_change=lambda _e, k=key: self._types_changed(k)).props("dense")
        ui.separator().classes("my-2")
        self.hidden_button = ui.button(self.page.hidden_viewers_text(), icon="person_off", on_click=self.page.edit_hidden_viewers).props(
            "flat dense no-caps align=left").classes("w-full")

    def _toggle_pick(self, key: str) -> None:
        self.page.toggle_filter("spotlight_hidden", key)
        self._changed()

    def _types_changed(self, key: str) -> None:
        if self.busy:
            return
        chosen = [t for t, box in self.type_boxes.items() if box.value]
        if not chosen:  # keep at least one type
            self._set_boxes([key])
            return
        self._save_types([] if len(chosen) == len(MOST_ACTIVE_TYPES) else chosen)

    def _count_everything(self) -> None:
        self._set_boxes(self.type_boxes)
        self._save_types([])

    def _set_boxes(self, keys: Any) -> None:
        self.busy = True
        for key in keys:
            self.type_boxes[key].value = True
        self.busy = False

    def _save_types(self, types: List[str]) -> None:
        self.page.set_filter("spotlight_active_types", types)
        self._changed()

    def _changed(self) -> None:
        self.mark()
        self.board.reload(self.frame)

    def mark(self) -> None:
        """Color the button while a filter is on."""
        if gone(self.button):
            return
        self.button.props("color=primary") if self.page.spotlight_filtered() else self.button.props(remove="color")
        self.hidden_button.set_text(self.page.hidden_viewers_text())


class Mix(Drawn):
    """How often each kind of event happened."""

    def __init__(self, board: Any, frame: Any, data: CardData) -> None:
        summary = data.special
        charted: Dict[str, str] = {}
        for metric in METRICS:
            for event_type, _agg in metric.parts:
                charted.setdefault(event_type, metric.key)
        rows = sorted(((k, v["count"]) for k, v in summary["types"].items() if v["count"] and k in EVENT_TYPES),
                      key=lambda kv: kv[1], reverse=True)
        frame.sub.set_text(f"{summary['total_events']:,} events from {summary['unique_users']:,} viewers")
        if not rows:
            empty("Nothing recorded in this range.", "bar_chart")
            return
        with ui.element("div").classes("mst-bars"):
            for event_type, count in rows:
                self._row(board, event_type, count, rows[0][1], charted.get(event_type))

    @staticmethod
    def _row(board: Any, event_type: str, count: int, peak: int, metric: Optional[str]) -> None:
        meta = EVENT_TYPES[event_type]
        row = ui.element("div").classes("mst-bar-row" + (" is-link" if metric else ""))
        row.props["title"] = f"{meta.label}: {count:,}" + (" · click to chart" if metric else "")
        with row:
            ui.html(f'<div class="mst-bar-label">{icon_html(meta.icon)}{esc(meta.label)}</div>', sanitize=False)
            ui.html(f'<div class="mst-bar-track"><div class="mst-bar-fill" style="width:{max(count / peak * 100, 1):.1f}%"></div></div>',
                    sanitize=False)
            ui.label(compact(count)).classes("mst-bar-value")
        if metric:
            make_clickable(row).on("click", lambda _e, key=metric: board.select_metric(key))


class Heatmap(Drawn):
    """Activity by weekday and hour."""

    def __init__(self, board: Any, frame: Any, data: CardData) -> None:
        self.board, self.frame = board, frame
        self.empty = ui.html("", sanitize=False)
        self.chart = ui.echart({}).classes("mst-chart").style("min-height: 250px")
        self.update(data)

    def update(self, data: CardData) -> bool:
        grid: List[List[int]] = data.special
        unit = HEATMAP_SCOPES[self.board.option(self.frame, "scope")][2]
        total = sum(sum(r) for r in grid)
        sub = "Local time, by weekday and hour"
        if total:
            day, hour = max(((d, h) for d in range(7) for h in range(24)), key=lambda dh: grid[dh[0]][dh[1]])
            sub += f" · busiest {WEEKDAYS[day]} at {hour:02d}:00"
        self.frame.sub.set_text(sub)
        self.empty.set_content("" if total else f'<div class="mst-empty">{icon_html("calendar_view_week")}No {unit} in this range.</div>')
        self.empty.set_visibility(not total)
        self.chart.set_visibility(bool(total))
        if total:
            self.chart.options.clear()
            self.chart.options.update(weekly_heatmap(grid, self.board.page.colors(), value_name=unit))
            self.chart.update()
        return True


class StreamReports(Drawn):
    """The past streams with their reports."""

    def __init__(self, board: Any, frame: Any, data: CardData) -> None:
        from ..stream_report_ui import StreamsSection
        from .integration_ui import inject_integration_styles

        inject_integration_styles()
        self.streams = StreamsSection(board.page.open_viewer)
        self.streams.build()

    def update(self, data: CardData) -> bool:
        return True


SPECIALS = {"tiles": Tiles, "trend": Trend, "spotlight": Spotlight, "mix": Mix, "heatmap": Heatmap, "stream_reports": StreamReports}
# Extra buttons in a card's head.
HEAD_TOOLS = {"spotlight": SpotlightFilter}
