# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Statistics > Viewer lookup: everything about one viewer.

A viewer is found by any name they have had. Someone whose old name can't be matched to their
account any more can be combined with it by hand, and separated again.
"""

from __future__ import annotations

import logging
import time
from datetime import datetime
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

from nicegui import background_tasks, run, ui

from ... import clip_stats, community_stats, emote_stats, statistics_services as services
from ...notification_engine import notify
from ...statistics_cards import metrics_for
from ...statistics_insights import EVENT_TYPES, Insights, compact, preset_range
from ...ui_buttons import primary_button
from ...ui_form_controls import form_input
from ...ui_kit import esc, gone
from ...viewer_directory import viewer_clause
from .statistics_charts import time_columns
from .statistics_views import delta_html, empty, fact_grid, icon_html, ranked_list

logger = logging.getLogger(__name__)

TOTAL_GROUPS = ("alerts", "chat", "chatbot", "connectors", "quotes", "giveaways")
MAX_EVENTS = 200
MAX_PAST_NAMES = 12


def time_ago(ts: float) -> str:
    delta = time.time() - ts
    if delta < 60:
        return "just now"
    if delta < 3600:
        return f"{int(delta // 60)}m ago"
    if delta < 86400:
        return f"{int(delta // 3600)}h ago"
    if delta < 86400 * 7:
        return f"{int(delta // 86400)}d ago"
    return datetime.fromtimestamp(ts).strftime("%b %d, %Y")


def event_sentence(ev: Dict[str, Any]) -> Tuple[str, str]:
    """(main text, detail) for a timeline row."""
    et = EVENT_TYPES.get(ev["event_type"])
    label = et.label if et else ev["event_type"]
    amount = ev.get("amount") or 0
    detail = ev.get("alert_name") or ""
    if et and et.amount_label and amount:
        label = f"{label} · {compact(amount)} {et.amount_label}"
    return label, detail


def lifetime_facts(stats: Dict[str, Any]) -> List[Tuple[str, str, str]]:
    """A viewer's saved totals, only what they have."""
    def of(group: str, key: str) -> Any:
        return (stats.get(group) or {}).get(key)

    items = (
        ("Chat messages", of("chat", "twitch_messages_received")), ("Bit alerts", of("alerts", "bit_alerts_played")),
        ("New subs", of("alerts", "new_subs_played")), ("Resubs", of("alerts", "resubs_played")),
        ("Gift sub alerts", of("alerts", "gift_subs_played")), ("Donations", of("alerts", "donations")),
        ("Follows", of("alerts", "follow_alerts_played")), ("Raids", of("alerts", "raids")),
        ("Point redeems", of("alerts", "point_alerts_redeemed")), ("Longest watch streak", of("alerts", "highest_watch_streak")),
        ("Bot commands", of("chatbot", "commands_triggered")), ("Bot events", of("chatbot", "events_triggered")),
        ("Connector runs", of("connectors", "total_triggers")), ("Quotes requested", of("quotes", "total_quotes_redeemed")),
        ("Giveaway wins", of("giveaways", "giveaway_wins")),
    )
    return [(label, f"{int(value):,}", "") for label, value in items if value]


def shown_names(names: Sequence[str], have: Any) -> List[str]:
    """Without viewers of services that aren't connected ("Bob (Kick)")."""
    endings = tuple(f" ({services.NAMES[p]})" for p in services.CHAT if p not in have)
    return [n for n in names if not (endings and n.endswith(endings))]


def read_viewer(page: Any, username: str, types: Sequence[str]) -> Dict[str, Any]:
    """Everything the page shows about one viewer. Runs on a worker thread."""
    rng, ins, directory = page.date_range(), page.insights, page.mgr.viewers
    first, last, events = ins.user_span(username)
    stats = page.mgr.get_user_statistics(username) or {}
    viewer = directory.find(username)
    return {
        "username": username, "name": stats.get("username") or username, "rng": rng, "first": first, "last": last, "events": events,
        "stats": stats, "summary": ins.summary(rng, username),
        "previous": ins.summary(rng.previous(), username) if page.comparing else None,
        "series": ins.timeseries(rng, username=username),
        "recent": ins.recent_events(rng, username, sorted(types) or None, MAX_EVENTS),
        "past_names": directory.past_names(viewer) if viewer else [],
        "combined": [(v.key, v.label) for v in directory.group(viewer)[1:]] if viewer else [],
        "known": viewer is not None,
        "more": read_more(page, username),
    }


def read_more(page: Any, username: str) -> Dict[str, Any]:
    """All-time things worth knowing about a viewer: favorite emote, streams attended, clips."""
    mgr, have = page.mgr, page.have or ()
    viewer = mgr.viewers.find(username)
    if viewer is None:
        return {"facts": [], "clips": []}
    keys = [v.key for v in mgr.viewers.group(viewer)]
    facts: List[Tuple[str, str, str]] = []
    favorite = emote_stats.favorite(mgr, keys)
    if favorite is not None:
        facts.append(("Favorite emote", favorite[0].name, f"used {favorite[1]:,} times" if favorite[1] != 1 else "used once"))
    hour = community_stats.active_hour(mgr, *viewer_clause(mgr.viewers, username))
    if hour is not None:
        facts.append(("Chats most around", f"{hour:02d}:00", ""))
    there, since = community_stats.streams_attended(mgr, keys)
    if there:
        facts.append(("Streams attended", f"{there:,}", f"of {since:,} since their first"))
    clips: List[Dict[str, Any]] = []
    if "twitch" in have:
        reader = clip_stats.ClipReader(mgr, preset_range("all"))
        ids = clip_stats.twitch_ids(mgr, username)
        made, views = reader.made_by(ids) if ids else (0, 0)
        if made:
            facts.append(("Clips made", f"{made:,}", f"{views:,} views"))
            clips = reader.top(3, creators=ids)
    return {"facts": facts, "clips": clips}


class ViewerLookup:
    def __init__(self, page: Any) -> None:
        self.page = page
        self.types: Set[str] = set()
        self.names: List[str] = []
        self.search: Any = None
        self.count: Any = None
        self.results: Any = None
        self._token = 0

    def build(self) -> None:
        with ui.element("div").classes("mst-card"):
            with ui.row().classes("w-full items-end gap-3 no-wrap"):
                self.search = form_input(tooltip="The name of a viewer. Names they had before work too.", label="Viewer",
                                         placeholder="Type a username…", value=self.page.lookup_username, classes="grow",
                                         autocomplete=[])
                self.search.props("clearable")
                self.search.on("keydown.enter", lambda _e: self.go())
                primary_button("Look up", self.go, icon="person_search")
            self.count = ui.label("").classes("mst-muted mt-1")
        self.results = ui.element("div").classes("mst").style("gap:12px")
        background_tasks.create(self._load_names(), name="statistics_viewer_names")
        self.show()

    async def _load_names(self) -> None:
        try:
            names = await run.io_bound(self.page.mgr.get_all_tracked_usernames)
        except Exception:
            logger.debug("The viewers' names could not be read", exc_info=True)
            names = []
        if gone(self.search):
            return
        self.names = shown_names(names, self.page.have or ())
        self.search.set_autocomplete(self.names)
        self.count.set_text(f"{len(self.names):,} viewers have recorded activity.")

    def go(self) -> None:
        self.page.lookup_username = str(self.search.value or "").strip()
        self.types = set()
        self.show()

    def show(self) -> None:
        """Read the viewer again and draw them."""
        self._token += 1
        username = self.page.lookup_username
        if not username:
            self.results.clear()
            with self.results, ui.element("div").classes("mst-card"):
                empty("Search for a viewer, or click a name on Overview or Leaderboards.", "person_search")
            return
        if not self.results.default_slot.children:
            with self.results, ui.element("div").classes("mst-card mst-empty"):
                ui.spinner("dots").props("size=2rem")
        background_tasks.create(self._load(username, self._token), name="statistics_viewer")

    async def _load(self, username: str, token: int) -> None:
        data: Optional[Dict[str, Any]] = None
        try:
            data = await run.io_bound(read_viewer, self.page, username, tuple(self.types))
        except Exception:
            logger.error("The viewer could not be read", exc_info=True)
        if token != self._token or gone(self.results):
            return
        self.results.clear()
        with self.results:
            if data is None:
                with ui.element("div").classes("mst-card"):
                    empty("This viewer could not be loaded. Details are in the log.", "error_outline")
            elif not data["events"] and not any(data["stats"].get(k) for k in TOTAL_GROUPS):
                with ui.element("div").classes("mst-card"):
                    empty(f"No statistics recorded for “{username}”.", "person_off")
            else:
                self._draw(data)

    # ----- drawing -----

    def _draw(self, d: Dict[str, Any]) -> None:
        self._profile(d)
        self._tiles(d)
        with ui.element("div").classes("mst-grid mst-grid-main"):
            self._activity(d["series"])
            with ui.element("div").classes("mst-card"):
                ui.label("Lifetime totals").classes("mst-card-title")
                ui.label("Saved totals for this viewer, all time").classes("mst-card-sub mb-2")
                facts = lifetime_facts(d["stats"])
                fact_grid(facts) if facts else empty("No lifetime totals saved.", "inventory_2")
        self._more(d["more"])
        self._timeline(d)

    def _more(self, more: Dict[str, Any]) -> None:
        if not more["facts"]:
            return
        with ui.element("div").classes("mst-card"):
            ui.label("Good to know").classes("mst-card-title")
            ui.label("All time").classes("mst-card-sub mb-2")
            fact_grid(more["facts"])
            if more["clips"]:
                ui.label("Most viewed clips by this viewer").classes("mst-section-title mt-3 mb-1")
                ranked_list([{"username": c["title"] or "Untitled clip", "value": c["views"], "url": c["url"], "picture": c["picture"],
                              "viewer": False} for c in more["clips"]], "views")

    def _profile(self, d: Dict[str, Any]) -> None:
        page, rng, name = self.page, d["rng"], d["name"]
        with ui.element("div").classes("mst-card"):
            with ui.element("div").classes("mst-profile"):
                page.avatar(name, page.profile_pictures([name]), "is-lg")
                with ui.column().classes("gap-0 grow"):
                    ui.label(name).classes("mst-profile-name")
                    meta = []
                    if d["first"]:
                        meta.append(f'{icon_html("history")}First seen {datetime.fromtimestamp(d["first"]):%b %d, %Y}')
                    if d["last"]:
                        meta.append(f'{icon_html("schedule")}Last seen {time_ago(d["last"])}')
                    meta.append(f'{icon_html("bolt")}{d["events"]:,} events all time')
                    ui.html('<div class="mst-profile-meta">' + "".join(f"<span>{m}</span>" for m in meta) + "</div>", sanitize=False)
                    if d["past_names"]:
                        ui.label("Also known as " + ", ".join(d["past_names"][:MAX_PAST_NAMES])).classes("mst-muted")
                with ui.column().classes("items-end gap-0"):
                    ui.label(compact(d["summary"]["total_events"])).classes("mst-hero-value")
                    ui.label(f"events · {rng.label if page.range_key == 'custom' else rng.label.lower()}").classes("mst-muted")
            if d["known"]:
                self._combine(d)

    def _combine(self, d: Dict[str, Any]) -> None:
        for key, label in d["combined"]:
            with ui.row().classes("items-center gap-2 mt-2"):
                ui.label(f"Combined with {label}").classes("mst-muted")
                ui.button("Separate", icon="call_split", on_click=lambda k=key: self._separate(k)).props("flat dense no-caps size=sm color=primary")
        with ui.expansion("Combine with another viewer", icon="merge").props("dense").classes("w-full mt-2"):
            ui.label("For someone who changed their name and shows up twice. Their numbers are added together, and you can "
                     "separate them again.").classes("mst-muted mb-2")
            with ui.row().classes("w-full items-end gap-3 no-wrap"):
                other = form_input(tooltip="Their other name in your statistics", label="Other name", classes="grow", autocomplete=self.names)
                primary_button("Combine", lambda: self._combine_with(str(other.value or "").strip()))

    async def _combine_with(self, other: str) -> None:
        if not other:
            return
        name = await run.io_bound(self.page.mgr.combine_viewers, self.page.lookup_username, other)
        if name is None:
            notify(f"“{other}” isn't in your statistics, or is this same viewer already.", type="warning", source="statistics",
                   title="Couldn't combine these viewers", hint="Pick a name from the list that appears while you type.")
            return
        self.page.lookup_username = name
        if not gone(self.search):
            self.search.set_value(name)
            self.show()

    async def _separate(self, key: int) -> None:
        await run.io_bound(self.page.mgr.separate_viewer, key)
        if not gone(self.results):
            self.show()

    def _tiles(self, d: Dict[str, Any]) -> None:
        """Only what this viewer did."""
        summary, previous = d["summary"], d["previous"]
        metrics = [m for m in metrics_for(self.page.have or ()) if not m.distinct_users and Insights.metric_value(summary, m)]
        if not metrics:
            return
        with ui.element("div").classes("mst-kpis is-auto"):
            for m in metrics:
                value = Insights.metric_value(summary, m)
                before = Insights.metric_value(previous, m) if previous else None
                with ui.element("div").classes("mst-tile is-static"):
                    ui.html(f'<div class="mst-tile-label">{icon_html(m.icon)}{esc(m.label)}</div>', sanitize=False)
                    ui.label(compact(value)).classes("mst-tile-value")
                    ui.html(delta_html(value, before, previous is not None) or '<span class="mst-tile-note">in range</span>',
                            sanitize=False).classes("mst-tile-foot")

    def _activity(self, series: Dict[str, Any]) -> None:
        totals = [sum(row["count"][i] for row in series["types"].values()) for i in range(len(series["keys"]))]
        with ui.element("div").classes("mst-card"):
            ui.label("Activity over time").classes("mst-card-title")
            per = {"hour": "per hour", "day": "per day", "week": "per week"}[series["bucket"]]
            ui.label(f"All events {per}").classes("mst-card-sub mb-2")
            if any(totals):
                ui.echart(time_columns(series["labels"], totals, self.page.colors(), series_name="Events")).classes("mst-chart").style("height: 220px")
            else:
                empty("No activity in this range.", "bar_chart")

    def _timeline(self, d: Dict[str, Any]) -> None:
        counts = {k: v["count"] for k, v in d["summary"]["types"].items() if v["count"]}
        with ui.element("div").classes("mst-card"):
            with ui.element("div").classes("mst-card-head"), ui.column().classes("gap-0 grow"):
                ui.label("Recent activity").classes("mst-card-title")
                ui.label(f"Newest first, up to {MAX_EVENTS} events. Filter by type:").classes("mst-card-sub")
            if not counts:
                empty("No events in this range.", "history")
                return
            with ui.element("div").classes("mst-chips mb-2"):
                for event_type, count in sorted(counts.items(), key=lambda kv: kv[1], reverse=True):
                    self._chip(event_type, count)
            with ui.element("div").classes("mst-timeline"):
                for ev in d["recent"]:
                    self._event(ev)

    def _chip(self, event_type: str, count: int) -> None:
        meta = EVENT_TYPES.get(event_type)
        on = event_type in self.types
        chip = self.page.button(icon_html(meta.icon if meta else "label") + esc(meta.label if meta else event_type)
                                + f' <span class="mst-chip-count">{count:,}</span>',
                                "mst-chip" + (" is-active" if on else ""), lambda: self._toggle(event_type))
        chip.props("aria-pressed=" + ("true" if on else "false"))

    @staticmethod
    def _event(ev: Dict[str, Any]) -> None:
        meta = EVENT_TYPES.get(ev["event_type"])
        main, detail = event_sentence(ev)
        ui.html(f'<div class="mst-tl-row"><div class="mst-tl-icon">{icon_html(meta.icon if meta else "label")}</div>'
                f'<div class="mst-tl-main">{esc(main)}' + (f' <span class="mst-tl-detail">· {esc(detail)}</span>' if detail else "")
                + f'</div><div class="mst-tl-time" title="{datetime.fromtimestamp(ev["timestamp"]):%b %d, %Y %H:%M:%S}">'
                f'{time_ago(ev["timestamp"])}</div></div>', sanitize=False)

    def _toggle(self, event_type: str) -> None:
        self.types ^= {event_type}
        self.show()
