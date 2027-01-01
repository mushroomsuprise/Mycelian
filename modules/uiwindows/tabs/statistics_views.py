# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""How a statistics card draws its numbers: ranked list, bars, columns, line, donut, table or numbers.

:func:`draw` fills the current element and returns a :class:`Drawn`. Its ``update`` shows newer
numbers in the same elements when it can, so charts don't flash and the page doesn't jump.
"""

from __future__ import annotations

import webbrowser
from typing import Any, Callable, Dict, List, Optional, Sequence

from nicegui import ui

from ...statistics_card_types import CardData
from ...statistics_insights import compact, pct_change
from ...ui_kit import esc
from ...ui_tooltip import clickable as make_clickable
from .statistics_charts import ChartColors, category_columns, donut, time_columns

OpenViewer = Callable[[str], None]


def icon_html(name: str, extra: str = "") -> str:
    return f'<span class="material-icons {extra}" aria-hidden="true">{esc(name)}</span>'


def initial(name: str) -> str:
    name = (name or "?").strip()
    return esc(name[:1].upper() or "?")


def avatar_html(name: str, picture: str = "", extra: str = "") -> str:
    """Viewer avatar: the initial, covered by the Twitch profile picture when there is one."""
    classes = "mst-avatar" + (f" {extra}" if extra else "")
    img = ""
    if picture.startswith("https://"):
        classes += " has-photo"
        # Not loading="lazy": WebKit may never start a lazy image added to an open page.
        img = f'<img src="{esc(picture)}" alt="" referrerpolicy="no-referrer" onerror="this.remove()">'
    return f'<div class="{classes}">{initial(name)}{img}</div>'


def sparkline(values: Sequence[float], width: int = 74, height: int = 24) -> str:
    """Tiny trend line in the de-emphasis ink with the latest point in the accent."""
    vals = [float(v or 0) for v in values]
    if len(vals) > 12:
        # About 12 points: sum into equal bins so daily on/off-stream gaps don't read as noise.
        size = len(vals) / 12
        vals = [sum(vals[int(i * size):int((i + 1) * size)]) for i in range(12)]
    if len(vals) < 2 or max(vals) <= 0:
        return f'<svg class="mst-spark" width="{width}" height="{height}"></svg>'
    lo, hi = 0.0, max(vals)
    step = (width - 6) / (len(vals) - 1)

    def y(v: float) -> float:
        return height - 3 - (v - lo) / (hi - lo or 1) * (height - 6)

    pts = " ".join(f"{3 + i * step:.1f},{y(v):.1f}" for i, v in enumerate(vals))
    lx, ly = 3 + (len(vals) - 1) * step, y(vals[-1])
    return (
        f'<svg class="mst-spark" width="{width}" height="{height}" viewBox="0 0 {width} {height}" aria-hidden="true">'
        f'<polyline points="{pts}" fill="none" stroke="var(--color-text-muted)" stroke-width="1.5" '
        'stroke-linejoin="round" stroke-linecap="round" opacity=".7"/>'
        f'<circle cx="{lx:.1f}" cy="{ly:.1f}" r="3" fill="var(--color-primary)" stroke="var(--color-bg-surface)" stroke-width="1.5"/>'
        "</svg>"
    )


def delta_html(current: float, previous: Optional[float], comparing: bool) -> str:
    """Signed change vs the previous period, with an arrow so it never relies on color."""
    if not comparing or previous is None:
        return ""
    change = pct_change(current, previous)
    if change is None:
        if current > 0:
            return f'<span class="mst-delta is-new" title="Nothing in the previous period">{icon_html("fiber_new")}New</span>'
        return '<span class="mst-delta is-none">—</span>'
    if abs(change) < 0.5:
        return f'<span class="mst-delta is-flat" title="Previous period: {compact(previous)}">{icon_html("trending_flat")}0%</span>'
    up = change > 0
    text = f"{abs(change):.0f}%" if abs(change) < 1000 else "999%+"
    return (
        f'<span class="mst-delta {"is-up" if up else "is-down"}" title="Previous period: {compact(previous)}">'
        f'{icon_html("trending_up" if up else "trending_down")}{text}</span>'
    )


def empty(text: str, icon: str = "hourglass_empty") -> Any:
    return ui.html(f'<div class="mst-empty">{icon_html(icon)}{esc(text)}</div>', sanitize=False)


def fact_grid(facts: Sequence[Any]) -> List[Any]:
    """Small labeled numbers from (label, value, more). Returns the value labels."""
    values = []
    with ui.element("div").classes("mst-kv"):
        for label, value, more in facts:
            with ui.element("div").classes("mst-kv-item"):
                ui.label(label).classes("mst-kv-label")
                values.append(ui.label(value).classes("mst-kv-value"))
                if more:
                    ui.label(more).classes("mst-kv-more")
    return values


# ----- rows -------------------------------------------------------------------------------------


def _shown(row: Dict[str, Any]) -> str:
    return str(row.get("text") or compact(row["value"]))


def _title(row: Dict[str, Any], unit: str) -> str:
    said = row.get("text") or f"{row['value']:,.0f} {unit}".strip()
    return f'{row["username"]}: {said}' + (f' ({row["detail"]})' if row.get("detail") else "")


def _name_html(row: Dict[str, Any]) -> str:
    picture = str(row.get("picture") or "")
    img = (f'<img class="mst-pic" src="{esc(picture)}" alt="" referrerpolicy="no-referrer" onerror="this.remove()">'
           if picture.startswith("https://") else "")
    detail = f'<div class="mst-rank-detail">{esc(row["detail"])}</div>' if row.get("detail") else ""
    return f'{img}<div class="min-w-0"><div class="mst-rank-name">{esc(row["username"])}</div>{detail}</div>'


def _opens(element: Any, row: Dict[str, Any], open_viewer: Optional[OpenViewer]) -> bool:
    """Make a row open its web page or its viewer. False when there is nothing to open."""
    url = str(row.get("url") or "")
    if url.startswith("https://"):
        make_clickable(element).on("click", lambda _e: webbrowser.open(url, new=2))
    elif open_viewer is not None and row.get("viewer", True):
        make_clickable(element).on("click", lambda _e, name=row.get("open") or row["username"]: open_viewer(name))
    else:
        return False
    return True


def ranked_list(rows: Sequence[Dict[str, Any]], unit: str, open_viewer: Optional[OpenViewer] = None) -> None:
    peak = max((r["value"] for r in rows), default=0)
    # Without numbers to compare (records, dates) it is a plain list, not a ranking.
    with ui.element("div").classes("mst-rank" if peak else "mst-rank is-plain"):
        for i, r in enumerate(rows, start=1):
            row = ui.element("div").classes("mst-rank-row")
            row.props["title"] = _title(r, unit)
            with row:
                if peak:
                    ui.label(str(i)).classes("mst-rank-pos")
                bar = f'<div class="mst-rank-bar" style="width:{max(r["value"] / peak * 100, 2):.1f}%"></div>' if peak else ""
                ui.html(f'<div class="mst-rank-what">{_name_html(r)}</div>{bar}', sanitize=False).classes("min-w-0")
                ui.label(_shown(r)).classes("mst-rank-value")
            if not _opens(row, r, open_viewer):
                row.classes("is-static")


def _bars(rows: Sequence[Dict[str, Any]], unit: str, open_viewer: Optional[OpenViewer]) -> None:
    peak = max((r["value"] for r in rows), default=0) or 1
    with ui.element("div").classes("mst-bars"):
        for r in rows:
            row = ui.element("div").classes("mst-bar-row")
            row.props["title"] = _title(r, unit)
            with row:
                ui.html(f'<div class="mst-bar-label"><span class="mst-bar-name">{esc(r["username"])}</span></div>', sanitize=False)
                ui.html(f'<div class="mst-bar-track"><div class="mst-bar-fill" style="width:{max(r["value"] / peak * 100, 1):.1f}%">'
                        "</div></div>", sanitize=False)
                ui.label(_shown(r)).classes("mst-bar-value")
            if _opens(row, r, open_viewer):
                row.classes("is-link")


def _row_table(rows: Sequence[Dict[str, Any]], unit: str, open_viewer: Optional[OpenViewer]) -> None:
    more = any(r.get("detail") for r in rows)
    with ui.element("div").classes("mst-table-box"), ui.element("table").classes("mst-table"), ui.element("tbody"):
        ui.html(f'<th>#</th><th>Name</th><th class="is-number">{esc(unit[:1].upper() + unit[1:] or "Value")}</th>'
                + ("<th>Details</th>" if more else ""), sanitize=False, tag="tr")
        for i, r in enumerate(rows, start=1):
            value = r.get("text") or f"{r['value']:,.0f}"
            row = ui.html(f'<td>{i}</td><td>{esc(r["username"])}</td><td class="is-number">{esc(value)}</td>'
                          + (f'<td>{esc(r.get("detail") or "")}</td>' if more else ""), sanitize=False, tag="tr")
            if _opens(row, r, open_viewer):
                row.classes("is-link")


def _time_table(data: CardData) -> None:
    before = data.previous
    head = f'<th>When</th><th class="is-number">{esc(data.unit[:1].upper() + data.unit[1:] or "Value")}</th>'
    with ui.element("div").classes("mst-table-box"), ui.element("table").classes("mst-table"), ui.element("tbody"):
        ui.html(head + ('<th class="is-number">Period before</th>' if before else ""), sanitize=False, tag="tr")
        for i, (label, value) in enumerate(zip(data.labels, data.values)):
            old = f'<td class="is-number">{before[i]:,.0f}</td>' if before and i < len(before) else ""
            ui.html(f'<td>{esc(label)}</td><td class="is-number">{value:,.0f}</td>{old}', sanitize=False, tag="tr")


# ----- drawing a card ---------------------------------------------------------------------------


class Drawn:
    """A card's content on screen."""

    def update(self, data: CardData) -> bool:
        """Show newer numbers in place. False: draw it again."""
        return False


class _Numbers(Drawn):
    def __init__(self, data: CardData, open_viewer: OpenViewer) -> None:
        self.data = data
        self.values = fact_grid(data.facts)
        if data.rows:
            if data.rows_title:
                ui.label(data.rows_title).classes("mst-section-title mt-3 mb-1")
            ranked_list(data.rows, data.unit, open_viewer)

    def update(self, data: CardData) -> bool:
        old, self.data = self.data, data
        if [(f[0], f[2]) for f in data.facts] != [(f[0], f[2]) for f in old.facts] or data.rows != old.rows:
            return False
        for label, before, now in zip(self.values, old.facts, data.facts):
            if before[1] != now[1]:
                label.set_text(now[1])
        return True


class Chart(Drawn):
    """An ECharts card. *options* turns the numbers into chart options."""

    def __init__(self, data: CardData, options: Callable[[CardData], Dict[str, Any]], height: int = 240) -> None:
        self.options = options
        self.chart = ui.echart(options(data)).classes("mst-chart").style(f"min-height: {height}px")

    def update(self, data: CardData) -> bool:
        if self.chart.is_deleted:
            return False
        self.chart.options.clear()
        self.chart.options.update(self.options(data))
        self.chart.update()
        return True


def _chart_options(view: str, colors: Callable[[], ChartColors]) -> Callable[[CardData], Dict[str, Any]]:
    def options(data: CardData) -> Dict[str, Any]:
        name = data.unit[:1].upper() + data.unit[1:]
        if view == "donut":
            return donut([r["username"] for r in data.rows], [r["value"] for r in data.rows], colors(), series_name=name,
                         total=data.total)
        if not data.dated:
            return category_columns(data.labels, data.values, colors(), series_name=name)
        return time_columns(data.labels, data.values, colors(), series_name=name, previous=data.previous, as_line=view == "line",
                            from_zero=data.from_zero)

    return options


def draw(view: str, data: CardData, colors: Callable[[], ChartColors], open_viewer: OpenViewer) -> Drawn:
    """Draw *data* the way the user chose."""
    if view in ("columns", "line", "donut"):
        return Chart(data, _chart_options(view, colors))
    if view == "facts":
        return _Numbers(data, open_viewer)
    if view == "table" and data.labels:
        _time_table(data)
    elif view == "table":
        _row_table(data.rows, data.unit, open_viewer)
    elif view == "bars":
        _bars(data.rows, data.unit, open_viewer)
    else:
        ranked_list(data.rows, data.unit, open_viewer)
    return Drawn()
