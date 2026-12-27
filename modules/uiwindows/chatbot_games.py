# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Games tab of the Chatbot window: start and run Trivia, Marble race, Bits race and Plinko
(see :mod:`modules.minigames`), their settings, and the trivia question sets.

Settings save as you change them. The status card refreshes on a light timer while a game
runs (skipped while the tab is hidden).
"""

from __future__ import annotations

import logging
from typing import Any, Callable, Optional

from nicegui import ui

from ..minigames import GAME_LABELS, GAMES, get_minigames, parse_trivia_text, trivia_to_text
from ..notification_engine import notify
from ..ui_buttons import outline_button, primary_button
from ..ui_dialog_layout import dialog_width
from ..ui_timer import layout_schedule
from .chatbot_gp_styles import card, esc, inject_styles, open_in_spore_studio, seg, toggle
from .editor_variables import raw_html
from .tab_visibility import chatbot_subtab_hidden, on_chatbot_subtab_shown

logger = logging.getLogger(__name__)

TAB = "Games"
GAME_ICONS = {"trivia": "quiz", "marble_race": "sports_baseball", "bar_race": "leaderboard", "plinko": "scatter_plot"}
PHASE_TEXT = {"joining": "Joining", "question": "Question", "reveal": "Answer", "racing": "Racing",
              "running": "Running", "landing": "Landing", "results": "Results"}

GAMES_CSS = """
.mg-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 8px; }
.mg-status { display: flex; align-items: center; gap: 12px; }
.mg-status .mg-big { font-size: 1.05rem; font-weight: 650; color: var(--color-text-primary); }
.mg-status .mg-small { font-size: .78rem; color: var(--color-text-secondary); }
"""


def _inject_games_styles() -> None:
    from ..help_system.help_render import inject_page_stylesheet, promote_color_importance, scope_selectors

    inject_page_stylesheet("mycelian-chatbot-games", promote_color_importance(scope_selectors(GAMES_CSS, ".cnx")))


class GamesPanel:
    def __init__(self) -> None:
        self.root: Optional[ui.element] = None
        self.status: Optional[ui.element] = None
        self._timer = None
        self._signature: Any = None

    def build(self, container: ui.element) -> None:
        inject_styles()
        _inject_games_styles()
        self._stop_timer()
        container.clear()
        with container:
            with ui.scroll_area().classes("w-full grow"), ui.element("div").classes("cnx w-full"):
                self.root = ui.element("div").classes("gp-wrap w-full")
        self.refresh()
        on_chatbot_subtab_shown(TAB, self._tick)
        self._timer = layout_schedule(0.5, self._tick)

    def _stop_timer(self) -> None:
        if self._timer is not None:
            try:
                self._timer.cancel()
            except Exception:
                pass
            self._timer = None

    def refresh(self) -> None:
        if self.root is None or self.root.is_deleted:
            return
        games = get_minigames()
        games.load()
        s = games.settings
        self.root.clear()
        with self.root:
            self.status = ui.element("div").classes("w-full")
            with ui.element("div").classes("gp-cols"):
                with ui.element("div").classes("gp-col"):
                    self._trivia_card(s)
                    self._bar_card(s)
                with ui.element("div").classes("gp-col"):
                    self._marble_card(s)
                    self._plinko_card(s)
                    self._announce_card(s)
        self._signature = None
        self._render_status()

    def _tick(self) -> None:
        if self.root is None or self.root.is_deleted:
            self._stop_timer()
            return
        if chatbot_subtab_hidden(TAB):
            return
        self._render_status()

    # -- status -------------------------------------------------------------------

    def _render_status(self) -> None:
        if self.status is None or self.status.is_deleted:
            return
        st = get_minigames().overlay_state()
        signature = (st["kind"], st["phase"], int(st["remaining"]), st["players"], tuple(st["winners"]),
                     (st.get("trivia") or {}).get("answered"), (st.get("plinko") or {}).get("drops_total"))
        if signature == self._signature:
            return
        self._signature = signature
        self.status.clear()
        with self.status:
            head, body = card("Now playing", "sports_esports", PHASE_TEXT.get(st["phase"], "Idle"),
                              badge_live=st["phase"] not in ("idle", "results"))
            with body:
                if st["phase"] == "idle":
                    ui.label("No game is running. Start one below, or from Source Controls and the Stream Deck.").classes("gp-hint")
                    with ui.element("div").classes("gp-btns"):
                        for kind in GAMES:
                            primary_button(f"Start {GAME_LABELS[kind].lower()}", lambda k=kind: self._start(k),
                                           icon=GAME_ICONS[kind])
                    return
                detail = self._status_detail(st)
                raw_html(f'<div class="mg-status"><div><div class="mg-big">{esc(st["title"])}</div>'
                         f'<div class="mg-small">{esc(detail)}</div></div></div>', "")
                with ui.element("div").classes("gp-btns"):
                    if st["phase"] != "results":
                        outline_button(self._skip_label(st), self._skip, icon="fast_forward")
                    outline_button("Stop", self._stop, icon="stop_circle")

    @staticmethod
    def _status_detail(st: dict) -> str:
        left = f"{int(st['remaining'])}s left"
        if st["phase"] == "results":
            return st.get("message") or "Finished"
        if st["kind"] == "trivia":
            t = st.get("trivia") or {}
            return f"Question {t.get('index')} of {t.get('total')} · {t.get('answered', 0)} answered · {left}"
        if st["kind"] == "marble_race":
            return f"{st['players']} marbles · {left}"
        if st["kind"] == "plinko":
            balls = (st.get("plinko") or {}).get("drops_total", 0)
            if st["phase"] == "landing":
                return f"{balls} balls · the last ones are landing"
            return f"{st['players']} players · {balls} balls · {left}"
        return f"{st['players']} viewers in · {left}"

    @staticmethod
    def _skip_label(st: dict) -> str:
        if st["kind"] == "plinko" and st["phase"] == "running":
            return "Stop dropping now"
        return {"joining": "Start the race now", "question": "Reveal the answer", "reveal": "Next question",
                "running": "End the race now"}.get(st["phase"], "Skip ahead")

    def _start(self, kind: str) -> None:
        ok, message = get_minigames().start(kind)
        if not ok:
            notify("", type="warning", source="chatbot", title=f"Couldn't start {GAME_LABELS[kind].lower()}", hint=message)
        self._signature = None
        self._render_status()

    def _skip(self) -> None:
        get_minigames().skip()
        self._render_status()

    def _stop(self) -> None:
        get_minigames().stop()
        self._render_status()

    # -- settings -------------------------------------------------------------------

    def _save(self, apply: Callable[[Any], None], rebuild: bool = False) -> None:
        games = get_minigames()
        settings = games.settings
        apply(settings)
        if not games.save_settings(settings):
            notify("", type="error", source="chatbot", title="Couldn't save the game settings", hint="Try again.")
        elif rebuild:
            self.refresh()

    def _number(self, label: str, value: Any, apply: Callable[[Any, float], None], *, minimum: float = 0,
                step: float = 1, hint: str = "", fmt: str = "%d") -> None:
        box = ui.number(label, value=value, min=minimum, step=step, format=fmt).props("outlined dense debounce=500")
        box.on_value_change(lambda e: self._save(lambda s: apply(s, float(e.value or 0))))
        if hint:
            box.tooltip(hint)

    def _trivia_card(self, s: Any) -> None:
        games = get_minigames()
        head, body = card("Trivia", GAME_ICONS["trivia"])
        with head:
            ui.button("Edit questions", icon="edit_note", on_click=self._open_sets_dialog).props("flat dense no-caps")
        with body:
            names = [str(x.get("name")) for x in games.trivia_sets]
            ui.select(names, value=s.trivia.set_name if s.trivia.set_name in names else names[0], label="Question set",
                      on_change=lambda e: self._save(lambda st: setattr(st.trivia, "set_name", e.value))).props("outlined dense")
            with ui.element("div").classes("mg-grid"):
                self._number("Questions per game", s.trivia.questions_per_game,
                             lambda st, v: setattr(st.trivia, "questions_per_game", max(1, int(v))), minimum=1)
                self._number("Seconds per question", s.trivia.seconds_per_question,
                             lambda st, v: setattr(st.trivia, "seconds_per_question", max(5, int(v))), minimum=5,
                             hint="Allow for stream delay: viewers see the question a few seconds late")
                self._number("Points for first right", s.trivia.points_first,
                             lambda st, v: setattr(st.trivia, "points_first", int(v)))
                self._number("Points for other right", s.trivia.points_correct,
                             lambda st, v: setattr(st.trivia, "points_correct", int(v)))
            toggle("Post each question in chat", "With A) B) C) D) answers", s.trivia.post_in_chat,
                   lambda v: self._save(lambda st: setattr(st.trivia, "post_in_chat", v)))
            ui.label("Viewers answer with the letter or the answer text. One answer each per question.").classes("gp-hint")

    def _marble_card(self, s: Any) -> None:
        m = s.marble_race
        _head, body = card("Marble race", GAME_ICONS["marble_race"])
        with body:
            with ui.element("div").classes("mg-grid"):
                cmd = ui.input("Join command", value=m.join_command).props("outlined dense prefix=!").classes("gp-mono")
                cmd.on("blur", lambda: self._save(lambda st: setattr(st.marble_race, "join_command", cmd.value or "join")))
                self._number("Join time (s)", m.join_seconds, lambda st, v: setattr(st.marble_race, "join_seconds", max(5, int(v))), minimum=5)
                self._number("Race length (s)", m.race_seconds, lambda st, v: setattr(st.marble_race, "race_seconds", max(5, int(v))), minimum=5)
                self._number("Most marbles", m.max_players, lambda st, v: setattr(st.marble_race, "max_players", max(1, int(v))), minimum=1)
                self._number("Bits per boost", m.bits_per_boost, lambda st, v: setattr(st.marble_race, "bits_per_boost", int(v)),
                             hint="0 = bits don't boost. Cheering also joins the race.")
                self._number("Channel points per boost", m.points_per_boost,
                             lambda st, v: setattr(st.marble_race, "points_per_boost", int(v)), hint="0 = redemptions don't boost")
                self._number("Speed per boost (%)", m.boost_percent, lambda st, v: setattr(st.marble_race, "boost_percent", int(v)))
                self._number("Most boosts per marble", m.max_boosts, lambda st, v: setattr(st.marble_race, "max_boosts", int(v)))
            ui.label("Boosts count while the race is open to join.").classes("gp-hint")

    def _bar_card(self, s: Any) -> None:
        b = s.bar_race
        _head, body = card("Bits race", GAME_ICONS["bar_race"])
        with body:
            seg({"teams": "Teams", "viewers": "Viewers", "tug": "Tug of war"}, b.mode,
                lambda v: self._save(lambda st: setattr(st.bar_race, "mode", v), rebuild=True))
            if b.mode in ("teams", "tug"):
                teams = ui.input("Teams", value=", ".join(b.teams)).props("outlined dense").classes("w-full")
                teams.tooltip("Team names, separated by commas. The first two play."
                              if b.mode == "tug" else "2 to 6 team names, separated by commas")
                teams.on("blur", lambda: self._save(lambda st: setattr(
                    st.bar_race, "teams", [t.strip() for t in str(teams.value or "").split(",") if t.strip()]), rebuild=True))
                attr, title, usual = (("pull_command", "Pull command", "pull") if b.mode == "tug"
                                      else ("team_command", "Team command", "team"))
                cmd = ui.input(title, value=getattr(b, attr)).props("outlined dense prefix=!").classes("gp-mono")
                cmd.on("blur", lambda: self._save(lambda st: setattr(st.bar_race, attr, cmd.value or usual)))
            with ui.element("div").classes("mg-grid"):
                self._number("Length (s)", b.duration_seconds, lambda st, v: setattr(st.bar_race, "duration_seconds", max(10, int(v))), minimum=10)
                if b.mode == "viewers":
                    self._number("Bars shown", b.top_n, lambda st, v: setattr(st.bar_race, "top_n", max(1, int(v))), minimum=1)
                if b.mode == "tug":
                    self._number("Per !pull", b.pull_value, lambda st, v: setattr(st.bar_race, "pull_value", v), fmt="%.0f")
                    self._number("Seconds between pulls", b.pull_cooldown_seconds,
                                 lambda st, v: setattr(st.bar_race, "pull_cooldown_seconds", max(0, int(v))), hint="For each viewer")
                    self._number("Lead that wins", b.win_lead, lambda st, v: setattr(st.bar_race, "win_lead", v), fmt="%.0f",
                                 hint="0 = play until time is up")
                self._number("Per bit", b.bits_weight, lambda st, v: setattr(st.bar_race, "bits_weight", v), step=0.1, fmt="%.2f")
                self._number("Per channel point", b.points_weight, lambda st, v: setattr(st.bar_race, "points_weight", v),
                             step=0.01, fmt="%.3f")
                self._number("Per sub", b.sub_weight, lambda st, v: setattr(st.bar_race, "sub_weight", v), fmt="%.0f")
                self._number("Per donation unit", b.donation_weight, lambda st, v: setattr(st.bar_race, "donation_weight", v),
                             fmt="%.0f", hint="Per dollar, euro…")
            ui.label("Viewers who never picked a team join the smaller one when they pull or cheer." if b.mode == "tug"
                     else "Team viewers who never picked a team join the smallest one when they cheer.").classes("gp-hint")

    def _plinko_card(self, s: Any) -> None:
        from ..minigames import plinko_slots

        p = s.plinko
        _head, body = card("Plinko", GAME_ICONS["plinko"])
        with body:
            with ui.element("div").classes("mg-grid"):
                cmd = ui.input("Drop command", value=p.drop_command).props("outlined dense prefix=!").classes("gp-mono")
                cmd.on("blur", lambda: self._save(lambda st: setattr(st.plinko, "drop_command", cmd.value or "drop")))
                self._number("Length (s)", p.duration_seconds,
                             lambda st, v: setattr(st.plinko, "duration_seconds", max(10, int(v))), minimum=10)
                self._number("Balls per viewer", p.drops_per_viewer,
                             lambda st, v: setattr(st.plinko, "drops_per_viewer", int(v)), hint="0 = no limit")
                self._number("Seconds between drops", p.cooldown_seconds,
                             lambda st, v: setattr(st.plinko, "cooldown_seconds", int(v)), hint="Per viewer")
                self._number("Bits per bonus ball", p.bits_per_drop,
                             lambda st, v: setattr(st.plinko, "bits_per_drop", int(v)), hint="0 = bits don't drop balls")
                self._number("Channel points per bonus ball", p.points_per_drop,
                             lambda st, v: setattr(st.plinko, "points_per_drop", int(v)),
                             hint="0 = redemptions don't drop balls")
                self._number("Rows of pegs", p.rows, lambda st, v: setattr(st.plinko, "rows", int(v)),
                             minimum=6, hint="6 to 16. Slots = rows + 1", )
                self._number("Fall time (s)", p.ball_seconds, lambda st, v: setattr(st.plinko, "ball_seconds", max(1.0, v)),
                             minimum=1, step=0.5, fmt="%.1f")
            slots = ui.input("Slot points (left to right)", value=p.slot_values).props("outlined dense").classes("w-full gp-mono")
            slots.tooltip("One number per slot, separated by commas. If the count doesn't match rows + 1, "
                          "Mycelian uses a standard set (edges pay the most).")
            slots.on("blur", lambda: self._save(lambda st: setattr(st.plinko, "slot_values", slots.value or ""), rebuild=True))
            used = ", ".join(str(v) for v in plinko_slots(p))
            ui.label(f"In use: {used}").classes("gp-hint gp-mono")
            toggle("Shout out top-slot hits in chat", "When a ball lands in the highest-paying slot", p.announce_big_hits,
                   lambda v: self._save(lambda st: setattr(st.plinko, "announce_big_hits", v)))
            ui.label("Bonus balls don't count against a viewer's own balls. Points count when a ball lands.").classes("gp-hint")

    def _announce_card(self, s: Any) -> None:
        _head, body = card("Announce and show", "campaign")
        with body:
            toggle("Announce in chat", "Start, questions and winners", s.announce_chat,
                   lambda v: self._save(lambda st: setattr(st, "announce_chat", v)))
            toggle("Show winners on the chat banner", "", s.announce_banner,
                   lambda v: self._save(lambda st: setattr(st, "announce_banner", v)))
            ui.label("Add a Trivia, Marble race, Bits race or Plinko block to an overlay in Spore Studio to show the game on stream.").classes("gp-hint")
            with ui.element("div").classes("gp-btns"):
                ui.button("Open Spore Studio", icon="auto_awesome", on_click=lambda: open_in_spore_studio("")).props(
                    "outline no-caps dense color=primary")

    # -- trivia sets dialog ----------------------------------------------------------

    def _open_sets_dialog(self) -> None:
        games = get_minigames()
        names = [str(x.get("name")) for x in games.trivia_sets]
        current = {"name": games.settings.trivia.set_name if games.settings.trivia.set_name in names else names[0]}

        with ui.dialog().props("persistent") as dialog, ui.card().classes(f"{dialog_width('lg')} p-4 gap-3"):
            ui.label("Trivia questions").classes("text-lg font-semibold")
            picker = ui.select(names + ["+ New set"], value=current["name"], label="Set").props("outlined dense").classes("w-full")
            name = ui.input("Set name", value=current["name"]).props("outlined dense").classes("w-full")
            ui.label("One question per block, a blank line between. Start with Q:, then 2 to 4 answers "
                     "starting with - ; mark the right one with *.").classes("secondary-text text-xs")
            text = ui.textarea(value=trivia_to_text(games.trivia_set(current["name"]).get("questions") or [])).props(
                "outlined autogrow input-style='min-height:18rem;font-family:monospace'").classes("w-full")
            problems = ui.label("").classes("text-xs text-negative")

            def pick(e) -> None:
                if e.value == "+ New set":
                    current["name"] = ""
                    name.value = ""
                    text.value = "Q: Your first question?\n- Wrong\n* Right\n- Wrong"
                else:
                    current["name"] = e.value
                    name.value = e.value
                    text.value = trivia_to_text(games.trivia_set(e.value).get("questions") or [])
                problems.set_text("")

            picker.on_value_change(pick)

            def save() -> None:
                questions, issues = parse_trivia_text(text.value or "")
                if issues or not questions:
                    problems.set_text(" · ".join(issues) or "Add at least one question.")
                    return
                if games.save_trivia_set(name.value, questions, old_name=current["name"]):
                    dialog.close()
                    notify(f"Saved {len(questions)} trivia questions", type="success", source="chatbot")
                    self.refresh()
                else:
                    problems.set_text("Couldn't save. Try again.")

            def delete() -> None:
                if current["name"] and games.delete_trivia_set(current["name"]):
                    dialog.close()
                    notify(f"Deleted the {current['name']} set", type="success", source="chatbot")
                    self.refresh()
                else:
                    problems.set_text("Keep at least one set.")

            with ui.row().classes("w-full items-center gap-2 mt-2"):
                ui.button("Delete set", icon="delete", on_click=delete).props("flat no-caps color=negative")
                ui.element("div").classes("grow")
                ui.button("Cancel", on_click=dialog.close).props("flat")
                primary_button("Save", save, icon="check")
        dialog.open()
