# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Chat mini-games: Trivia, Marble race, Bits race and Plinko, one at a time.

Every game follows the same shape: an optional join phase, the game itself, then results
(announced in chat and/or on the chat banner) before going back to idle.

* **Trivia**: questions from an editable set. Viewers answer in chat with the letter (A-D)
  or the answer text. The first right answer scores more than the others.
* **Marble race**: viewers ``!join`` during the join phase; bits and channel points boost
  their marble. The race is decided here (each marble gets checkpoint times) and overlays
  animate it on a track drawn from ``track_seed``.
* **Bits race**: bars fill from bits, channel points, subs and donations for a set time,
  per team (viewers pick with ``!team <name>``) or per viewer. As a **tug of war** two teams
  share one rope: ``!pull`` tugs it too, and a big enough lead ends the game early.
* **Plinko**: viewers ``!drop`` balls down a board of pegs into point slots (a few each, with a
  cooldown); bits and channel points drop bonus balls. Each ball's path is decided here, so every
  overlay shows the same bounces, and points count once the ball lands.

Overlays get ``minigame_update`` (see :meth:`MiniGames.overlay_state`) whenever something
changes and can ask for it with ``minigame_request_state``. Source Controls / Stream Deck
use ``minigame_control`` (:meth:`MiniGames.control`).

Settings and trivia sets are saved under ``Chatbot/MiniGames/...``.
"""

from __future__ import annotations

import logging
import random
import re
import threading
import time
from dataclasses import asdict, dataclass, field
from typing import Any, Callable, Dict, List, Optional, Tuple

from .broadcast import chat_of, fire_connector, live_chats, say_in_chat, send_to_overlays, viewer_key
from .coerce import dataclass_from
from .hub_safe_lock import HubSafeLock, HubSafeRLock
from .stored_state import StoredState

logger = logging.getLogger(__name__)

_SETTINGS_PATH = "Chatbot/MiniGames/settings"
_TRIVIA_PATH = "Chatbot/MiniGames/trivia"

GAMES = ("trivia", "marble_race", "bar_race", "plinko")
GAME_LABELS = {"trivia": "Trivia", "marble_race": "Marble race", "bar_race": "Bits race", "plinko": "Plinko"}


# Kick connector event -> (the chatbot event it counts as, the field with its amount).
KICK_EVENTS = {
    "kick_kicks_gifted": ("bits", "amount"),
    "kick_subscription": ("subscription", ""),
    "kick_gift_subscription": ("gift_subscription", "count"),
    "kick_reward": ("channel_point_redemption", "cost"),
}

IDLE, JOINING, QUESTION, REVEAL, RACING, RUNNING, LANDING, RESULTS = (
    "idle", "joining", "question", "reveal", "racing", "running", "landing", "results")
PLINKO_ROWS = (6, 16)
PLINKO_RECENT_DROPS = 40       # drops sent to overlays (older balls have long landed)
PLINKO_MAX_BONUS_AT_ONCE = 10  # bonus balls from one cheer or redemption
_PLINKO_LADDER = (1, 2, 5, 10, 25, 50, 100)
LETTERS = "ABCD"
CHECKPOINTS = 8
RESULTS_SECONDS = 15.0
# A team called "Blue" is drawn blue.
COLOR_NAMES = {"red": "#f43f5e", "orange": "#f97316", "yellow": "#eab308", "green": "#22c55e", "blue": "#3b82f6",
               "purple": "#a855f7", "pink": "#ec4899", "white": "#e2e8f0", "black": "#334155"}
COLORS = ("#f43f5e", "#22c55e", "#3b82f6", "#eab308", "#a855f7", "#f97316", "#14b8a6", "#ec4899",
          "#84cc16", "#06b6d4", "#ef4444", "#8b5cf6")

DEFAULT_TRIVIA_SET = {
    "name": "General",
    "questions": [
        {"q": "How many sides does a hexagon have?", "choices": ["5", "6", "7", "8"], "answer": 1},
        {"q": "Which planet is known as the Red Planet?", "choices": ["Venus", "Jupiter", "Mars", "Saturn"], "answer": 2},
        {"q": "What gas do plants take in from the air?", "choices": ["Oxygen", "Nitrogen", "Carbon dioxide", "Helium"], "answer": 2},
        {"q": "How many minutes are in a day?", "choices": ["1,440", "1,200", "3,600", "960"], "answer": 0},
        {"q": "Which ocean is the largest?", "choices": ["Atlantic", "Indian", "Arctic", "Pacific"], "answer": 3},
        {"q": "What is the hardest natural material?", "choices": ["Gold", "Diamond", "Iron", "Quartz"], "answer": 1},
        {"q": "Which animal is the largest mammal?", "choices": ["Elephant", "Blue whale", "Giraffe", "Orca"], "answer": 1},
        {"q": "What is the freezing point of water in Fahrenheit?", "choices": ["0", "16", "32", "100"], "answer": 2},
        {"q": "How many players are on a soccer team on the field?", "choices": ["9", "10", "11", "12"], "answer": 2},
        {"q": "Which fungus kingdom part spreads underground as threads?", "choices": ["Spores", "Mycelium", "Caps", "Gills"], "answer": 1},
    ],
}


@dataclass
class TriviaSettings:
    set_name: str = "General"
    questions_per_game: int = 5
    seconds_per_question: int = 20
    reveal_seconds: int = 6
    points_first: int = 3
    points_correct: int = 1
    post_in_chat: bool = True


@dataclass
class MarbleSettings:
    join_command: str = "join"
    join_seconds: int = 60
    max_players: int = 40
    race_seconds: int = 20
    bits_per_boost: int = 100
    points_per_boost: int = 1000
    boost_percent: int = 10
    max_boosts: int = 5


@dataclass
class BarRaceSettings:
    mode: str = "teams"          # teams | viewers | tug
    teams: List[str] = field(default_factory=lambda: ["Red", "Blue"])
    team_command: str = "team"
    duration_seconds: int = 180
    bits_weight: float = 1.0      # per bit
    points_weight: float = 0.01   # per channel point
    sub_weight: float = 500.0     # per sub (gifts count each)
    donation_weight: float = 100.0  # per currency unit
    top_n: int = 5
    # Tug of war
    pull_command: str = "pull"
    pull_value: float = 10.0      # what one !pull adds
    pull_cooldown_seconds: int = 3  # per viewer
    win_lead: float = 2000.0      # a lead this big wins at once (0 = only the clock decides)


@dataclass
class PlinkoSettings:
    drop_command: str = "drop"
    duration_seconds: int = 90
    rows: int = 10
    slot_values: str = "100, 40, 15, 5, 2, 1, 2, 5, 15, 40, 100"
    drops_per_viewer: int = 3     # 0 = no limit
    cooldown_seconds: int = 5
    bits_per_drop: int = 100      # bonus ball per this many bits (0 = off)
    points_per_drop: int = 1000   # bonus ball per this many channel points (0 = off)
    ball_seconds: float = 3.5     # how long a ball takes to fall
    announce_big_hits: bool = True


def default_slot_values(rows: int) -> List[int]:
    """Symmetric slot values for a board: the edges (rare) pay the most."""
    half = rows / 2.0
    out = []
    for i in range(rows + 1):
        d = abs(i - half) / half if half else 0.0
        out.append(_PLINKO_LADDER[round(d * (len(_PLINKO_LADDER) - 1))])
    return out


def plinko_slots(settings: "PlinkoSettings") -> List[int]:
    """Slot values from the settings text; the default ladder when it doesn't fit the board."""
    rows = max(PLINKO_ROWS[0], min(PLINKO_ROWS[1], int(settings.rows or 10)))
    try:
        values = [int(float(v)) for v in re.split(r"[,\s]+", str(settings.slot_values or "").strip()) if v]
    except (ValueError, OverflowError):
        values = []
    return values if len(values) == rows + 1 else default_slot_values(rows)


@dataclass
class GameSettings:
    announce_chat: bool = True
    announce_banner: bool = False
    trivia: TriviaSettings = field(default_factory=TriviaSettings)
    marble_race: MarbleSettings = field(default_factory=MarbleSettings)
    bar_race: BarRaceSettings = field(default_factory=BarRaceSettings)
    plinko: PlinkoSettings = field(default_factory=PlinkoSettings)


def settings_from_dict(raw: Any) -> GameSettings:
    s = GameSettings()
    if not isinstance(raw, dict):
        return s
    s.announce_chat = bool(raw.get("announce_chat", s.announce_chat))
    s.announce_banner = bool(raw.get("announce_banner", s.announce_banner))
    s.trivia = dataclass_from(TriviaSettings, raw.get("trivia"))
    s.marble_race = dataclass_from(MarbleSettings, raw.get("marble_race"))
    s.bar_race = dataclass_from(BarRaceSettings, raw.get("bar_race"))
    s.plinko = dataclass_from(PlinkoSettings, raw.get("plinko"))
    try:
        s.plinko.rows = max(PLINKO_ROWS[0], min(PLINKO_ROWS[1], int(s.plinko.rows or 10)))
    except (TypeError, ValueError):
        s.plinko.rows = 10
    if s.bar_race.mode not in ("teams", "viewers", "tug"):
        s.bar_race.mode = "teams"
    teams = _team_names(s.bar_race.teams)[:6]
    s.bar_race.teams = teams if len(teams) >= 2 else ["Red", "Blue"]
    return s


# ----- trivia text format ------------------------------------------------------------------
# One question per block, blank line between:
#   Q: What is 2 + 2?
#   - 3
#   * 4        <- the right answer
#   - 5


def parse_trivia_text(text: str) -> Tuple[List[Dict[str, Any]], List[str]]:
    """Questions from the editor text, plus a list of problems (with the question number)."""
    questions: List[Dict[str, Any]] = []
    problems: List[str] = []
    blocks = re.split(r"\n\s*\n", str(text or "").replace("\r\n", "\n").strip())
    for n, block in enumerate([b for b in blocks if b.strip()], start=1):
        q, choices, answer = "", [], -1
        for line in block.split("\n"):
            line = line.strip()
            if not line:
                continue
            if line[:2].lower() == "q:":
                q = line[2:].strip()
            elif line[:1] in "*-":
                if line[:1] == "*":
                    answer = len(choices)
                choices.append(line[1:].strip())
            elif not q:
                q = line
        if not q:
            problems.append(f"Question {n}: no question line (start it with Q:)")
        elif not 2 <= len(choices) <= 4:
            problems.append(f"Question {n}: needs 2 to 4 answers (lines starting with - or *)")
        elif answer < 0:
            problems.append(f"Question {n}: mark the right answer with *")
        else:
            questions.append({"q": q, "choices": choices, "answer": answer})
    return questions, problems


def trivia_to_text(questions: List[Dict[str, Any]]) -> str:
    out = []
    for item in questions:
        lines = [f"Q: {item.get('q', '')}"]
        for i, choice in enumerate(item.get("choices") or []):
            lines.append(("* " if i == item.get("answer") else "- ") + str(choice))
        out.append("\n".join(lines))
    return "\n\n".join(out)


def _team_key(name: Any) -> str:
    """A team's name the way chat may type it: any capitals, any spaces."""
    return " ".join(str(name or "").split()).lower()


def _team_names(names: Any) -> List[str]:
    """The names without empty ones and repeats ("Red" and "red" are one team)."""
    unique: Dict[str, str] = {}
    for name in names or []:
        if _team_key(name):
            unique.setdefault(_team_key(name), " ".join(str(name).split()))
    return list(unique.values())


def _bare(text: Any) -> str:
    """An answer without capitals and the punctuation around it, so "42." and "42!" are the same."""
    return " ".join(str(text or "").casefold().split()).strip(" .,!?()'\"")


def _clean_command(value: Any, default: str) -> str:
    parts = str(value or "").strip().lstrip("!").split()
    return parts[0].lower() if parts else default


class MiniGames(StoredState):
    stored_name = "Mini-games"
    stored_paths = (_SETTINGS_PATH, _TRIVIA_PATH)

    def __init__(self, clock: Callable[[], float] = time.time) -> None:
        self._lock = HubSafeRLock()
        self._clock = clock
        self.settings = GameSettings()
        self.trivia_sets: List[Dict[str, Any]] = [dict(DEFAULT_TRIVIA_SET)]
        self.version = 0
        self._dirty = False
        self._thread: Optional[threading.Thread] = None
        self._stop = threading.Event()
        self.rng = random.Random()
        self._reset()

    # -- storage ---------------------------------------------------------------

    def load(self) -> None:
        self._read_stored()

    def _apply_stored(self, settings: Any, trivia: Any) -> None:
        self.settings = settings_from_dict(settings)
        if isinstance(trivia, dict) and isinstance(trivia.get("sets"), list):
            sets = [s for s in trivia["sets"] if isinstance(s, dict) and s.get("name") and s.get("questions")]
            if sets:
                self.trivia_sets = sets

    def _recovered(self) -> None:
        self.version += 1  # the Chatbot tab draws itself again

    def save_settings(self, settings: GameSettings) -> bool:
        if not self._may_save():
            return False
        with self._lock:
            self.settings = settings_from_dict(asdict(settings))
            self.version += 1
        try:
            from . import database_manager

            return bool(database_manager.set_data(_SETTINGS_PATH, asdict(self.settings)))
        except Exception:
            logger.error("Could not save mini-game settings", exc_info=True)
            return False

    def save_trivia_set(self, name: str, questions: List[Dict[str, Any]], old_name: str = "") -> bool:
        name = str(name or "").strip() or "Untitled"
        with self._lock:
            self.load()
            if not self._may_save():
                return False
            sets = [s for s in self.trivia_sets if s.get("name") not in (name, old_name)]
            sets.append({"name": name, "questions": list(questions)})
            self.trivia_sets = sorted(sets, key=lambda s: str(s.get("name")).lower())
            self.version += 1
            payload = {"sets": self.trivia_sets}
        try:
            from . import database_manager

            return bool(database_manager.set_data(_TRIVIA_PATH, payload))
        except Exception:
            logger.error("Could not save the trivia set", exc_info=True)
            return False

    def delete_trivia_set(self, name: str) -> bool:
        with self._lock:
            self.load()
            if not self._may_save():
                return False
            sets = [s for s in self.trivia_sets if s.get("name") != name]
            if not sets or len(sets) == len(self.trivia_sets):
                return False
            self.trivia_sets = sets
            self.version += 1
            payload = {"sets": sets}
        try:
            from . import database_manager

            return bool(database_manager.set_data(_TRIVIA_PATH, payload))
        except Exception:
            return False

    def trivia_set(self, name: str) -> Dict[str, Any]:
        self.load()
        return next((s for s in self.trivia_sets if s.get("name") == name), self.trivia_sets[0])

    # -- state -----------------------------------------------------------------

    def _by_team(self) -> bool:
        return self.settings.bar_race.mode in ("teams", "tug")

    def _tug(self) -> bool:
        return self.kind == "bar_race" and self.settings.bar_race.mode == "tug"

    def _label(self) -> str:
        return "Tug of war" if self._tug() else GAME_LABELS.get(self.kind, "")

    def _reset(self) -> None:
        self.kind = ""
        self.phase = IDLE
        self.started_at = 0.0
        self.phase_started_at = 0.0
        self.ends_at = 0.0
        self.players: Dict[str, Dict[str, Any]] = {}   # key -> {name, color, score/boosts/value, team}
        self.winners: List[str] = []
        self.message = ""
        # trivia
        self.questions: List[Dict[str, Any]] = []
        self.q_index = -1
        self.answered: Dict[str, int] = {}
        self.correct_names: List[str] = []
        # marble race
        self.track_seed = 0
        self.race: List[Dict[str, Any]] = []
        # bar race
        self.teams: Dict[str, Dict[str, Any]] = {}
        # plinko
        self.drops: List[Dict[str, Any]] = []
        self.slots: List[int] = []

    @property
    def active(self) -> bool:
        return self.phase != IDLE

    def _changed(self, now_emit: bool = True) -> None:
        self.version += 1
        if now_emit:
            self._dirty = False
            self._emit()
        else:
            self._dirty = True

    def _emit(self) -> None:
        send_to_overlays("minigame_update", self.overlay_state)

    def _say(self, text: str) -> None:
        """Tell every chat that plays along (viewers join by typing, so its chat must run commands)."""
        if self.settings.announce_chat:
            say_in_chat(text, "Mini-game", live_chats(commands=True))

    def _banner(self, text: str) -> None:
        if text and self.settings.announce_banner:
            try:
                from .chat_banner import emit_chat_banner

                emit_chat_banner(text, source="minigames")
            except Exception:
                logger.debug("mini-game banner failed", exc_info=True)

    # -- start / stop ------------------------------------------------------------

    def start(self, kind: str) -> Tuple[bool, str]:
        kind = str(kind or "")
        if kind not in GAMES:
            return False, "Unknown game."
        now = self._clock()
        with self._lock:
            self.load()
            if self.active and self.phase != RESULTS:
                return False, f"{self._label()} is still running. Stop it first."
            self._reset()
            self.kind, self.started_at, self.phase_started_at = kind, now, now
            s = self.settings
            if kind == "trivia":
                pool = list(self.trivia_set(s.trivia.set_name).get("questions") or [])
                if not pool:
                    self._reset()
                    return False, "That trivia set has no questions."
                self.rng.shuffle(pool)
                self.questions = pool[: max(1, int(s.trivia.questions_per_game or 5))]
                self._next_question(now)
                say = f"Trivia time! {len(self.questions)} questions. Answer in chat with the letter."
            elif kind == "marble_race":
                self.phase, self.ends_at = JOINING, now + max(5, int(s.marble_race.join_seconds or 60))
                self.track_seed = self.rng.randint(1, 2**31 - 1)
                say = (f"Marble race! Type !{_clean_command(s.marble_race.join_command, 'join')} in the next "
                       f"{int(self.ends_at - now)} seconds to join. Cheer bits to boost your marble.")
            elif kind == "plinko":
                p = s.plinko
                self.slots = plinko_slots(p)
                self.phase, self.ends_at = RUNNING, now + max(10, int(p.duration_seconds or 90))
                each = f" ({int(p.drops_per_viewer)} each)" if p.drops_per_viewer else ""
                bonus = f" Cheer {int(p.bits_per_drop)} bits for a bonus ball." if p.bits_per_drop else ""
                say = (f"Plinko! Type !{_clean_command(p.drop_command, 'drop')} to drop a ball{each}. "
                       f"Top score in {int(self.ends_at - now)} seconds wins.{bonus}")
            else:
                br = s.bar_race
                self.phase, self.ends_at = RUNNING, now + max(10, int(br.duration_seconds or 180))
                if self._by_team():
                    names_used = br.teams[:2] if br.mode == "tug" else br.teams
                    self.teams = {_team_key(t): {"name": t, "color": COLOR_NAMES.get(t.lower(), COLORS[i % len(COLORS)]), "value": 0.0, "members": 0}
                                  for i, t in enumerate(names_used)}
                    names = " or ".join(names_used)
                    if br.mode == "tug":
                        pull = _clean_command(br.pull_command, "pull")
                        say = (f"Tug of war! Type !{pull} {names} to join a team, then keep typing !{pull}. "
                               "Cheer, redeem and sub to pull harder.")
                    else:
                        say = (f"Bits race! Pick a team with !{_clean_command(br.team_command, 'team')} {names}, "
                               "then cheer, redeem and sub to push your bar.")
                else:
                    say = "Bits race! Every bit, channel point and sub pushes your bar. Top of the board wins."
            label = self._label()
        self._changed()
        fire_connector("minigames", "minigame_started", {"game": kind, "game_name": label})
        self._say(say)
        if kind == "trivia" and self.settings.trivia.post_in_chat:
            self._say(self._question_chat_text())
        self._ensure_thread()
        return True, say

    def stop(self) -> None:
        with self._lock:
            self._reset()
        self._changed()

    def skip(self) -> None:
        """End the current phase now (join phase, question, reveal, or the bits race)."""
        with self._lock:
            if self.active:
                self.ends_at = self._clock()
        self.tick()

    def control(self, op: str) -> Dict[str, Any]:
        op = str(op or "").strip().lower()
        if op in GAMES:
            ok, msg = self.start(op)
            return {"ok": ok, "message": msg}
        if op == "stop":
            self.stop()
        elif op == "skip":
            self.skip()
        else:
            return {"ok": False, "message": "unknown operation"}
        return {"ok": True}

    # -- ticking ---------------------------------------------------------------

    def _ensure_thread(self) -> None:
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return
            self._stop.clear()
            self._thread = threading.Thread(target=self._run, name="minigames", daemon=True)
            self._thread.start()

    def _run(self) -> None:
        while not self._stop.wait(0.25):
            try:
                self.tick()
            except Exception:
                logger.error("Mini-game tick failed", exc_info=True)
            with self._lock:
                if not self.active:
                    # Said under the lock: a game that starts right now must see it needs a new thread.
                    if self._thread is threading.current_thread():
                        self._thread = None
                    return

    def tick(self, now: Optional[float] = None) -> None:
        now = self._clock() if now is None else now
        messages: List[str] = []
        banner = ""
        changed = False
        with self._lock:
            if self._tug() and self.phase == RUNNING and self._tug_won():
                self.ends_at = now
            if self.phase != IDLE and now >= self.ends_at:
                changed = True
                if self.phase == QUESTION:
                    messages.append(self._reveal(now))
                elif self.phase == REVEAL:
                    if self.q_index + 1 < len(self.questions):
                        self._next_question(now)
                        if self.settings.trivia.post_in_chat:
                            messages.append(self._question_chat_text())
                    else:
                        banner = self._finish(now, self._trivia_winners())
                        messages.append(banner)
                elif self.phase == JOINING:
                    if not self.players:
                        self._reset()
                        messages.append("Nobody joined the marble race. Maybe next time!")
                    else:
                        self._start_race(now)
                elif self.phase == RACING:
                    banner = self._finish(now, [r["name"] for r in self.race[:3]])
                    messages.append(banner)
                elif self.phase == RUNNING and self.kind == "plinko":
                    last = max([d["lands_at"] for d in self.drops] + [now])
                    if last > now:
                        self.phase, self.ends_at, self.phase_started_at = LANDING, last + 0.5, now
                    else:
                        banner = self._finish(now, self._plinko_winners())
                        messages.append(banner)
                elif self.phase == LANDING:
                    banner = self._finish(now, self._plinko_winners())
                    messages.append(banner)
                elif self.phase == RUNNING:
                    banner = self._finish(now, self._bar_winners())
                    messages.append(banner)
                elif self.phase == RESULTS:
                    self._reset()
            if self.kind == "plinko" and self.phase in (RUNNING, LANDING):
                messages.extend(self._plinko_land(now))
            dirty = self._dirty
        if changed or dirty:
            self._changed()
        for text in messages:
            self._say(text)
        self._banner(banner)

    # -- trivia ------------------------------------------------------------------

    def _next_question(self, now: float) -> None:
        self.q_index += 1
        self.phase, self.phase_started_at = QUESTION, now
        self.ends_at = now + max(5, int(self.settings.trivia.seconds_per_question or 20))
        self.answered = {}
        self.correct_names = []

    def _question_chat_text(self) -> str:
        q = self.questions[self.q_index]
        options = "  ".join(f"{LETTERS[i]}) {c}" for i, c in enumerate(q.get("choices") or []))
        return f"Q{self.q_index + 1}: {q.get('q', '')}  {options}"

    def _reveal(self, now: float) -> str:
        q = self.questions[self.q_index]
        self.phase_started_at = now
        self.phase, self.ends_at = REVEAL, now + max(2, int(self.settings.trivia.reveal_seconds or 6))
        right = q.get("choices", [""])[int(q.get("answer") or 0)]
        who = ", ".join(self.correct_names[:5]) if self.correct_names else "nobody"
        return f"The answer was {LETTERS[int(q.get('answer') or 0)]}) {right}. First right: {who}."

    def _answer(self, key: str, name: str, text: str) -> None:
        q = self.questions[self.q_index]
        if key in self.answered:
            return
        choices = [str(c) for c in q.get("choices") or []]
        t = text.strip()
        pick = -1
        if len(t) == 1 and t.upper() in LETTERS[: len(choices)]:
            pick = LETTERS.index(t.upper())
        else:
            folded = _bare(t)
            if len(folded) == 1 and folded.upper() in LETTERS[: len(choices)]:
                pick = LETTERS.index(folded.upper())  # "b)" or "B!"
            else:
                pick = next((i for i, c in enumerate(choices) if _bare(c) == folded), -1)
        if pick < 0:
            return
        self.answered[key] = pick
        player = self.players.setdefault(key, {"name": name, "score": 0, "color": COLORS[len(self.players) % len(COLORS)]})
        if pick == int(q.get("answer") or 0):
            first = not self.correct_names
            player["score"] += int(self.settings.trivia.points_first if first else self.settings.trivia.points_correct)
            self.correct_names.append(name)
        self._changed(now_emit=False)

    def _trivia_winners(self) -> List[str]:
        ranked = sorted(self.players.values(), key=lambda p: -p.get("score", 0))
        if not ranked or ranked[0].get("score", 0) <= 0:
            return []
        top = ranked[0]["score"]
        return [p["name"] for p in ranked if p.get("score") == top]

    # -- marble race ---------------------------------------------------------------

    def _join(self, key: str, name: str) -> bool:
        if key in self.players or len(self.players) >= max(1, int(self.settings.marble_race.max_players or 40)):
            return False
        self.players[key] = {"name": name, "color": COLORS[len(self.players) % len(COLORS)], "boosts": 0}
        self._changed(now_emit=False)
        return True

    def _start_race(self, now: float) -> None:
        s = self.settings.marble_race
        total = max(5.0, float(s.race_seconds or 20))
        race = []
        for player in self.players.values():
            boost = 1 + min(int(player.get("boosts", 0)), int(s.max_boosts or 5)) * float(s.boost_percent or 10) / 100.0
            # Each leg takes a random share of the race; boosts make every leg quicker.
            legs = [self.rng.uniform(0.7, 1.3) for _ in range(CHECKPOINTS)]
            if self.rng.random() < 0.3:  # an occasional stumble keeps it interesting
                legs[self.rng.randrange(CHECKPOINTS)] *= 1.8
            scale = total / (sum(legs) * boost) * self.rng.uniform(0.85, 1.0)
            times, t = [], 0.0
            for leg in legs:
                t += leg * scale
                times.append(round(t, 3))
            race.append({"name": player["name"], "color": player["color"], "boosts": player.get("boosts", 0),
                         "times": times, "finish": times[-1]})
        race.sort(key=lambda r: r["finish"])
        for place, r in enumerate(race, start=1):
            r["place"] = place
        self.race = race
        self.phase = RACING
        self.started_at = self.phase_started_at = now
        self.ends_at = now + max(r["finish"] for r in race) + 1.0

    # -- bar race --------------------------------------------------------------------

    def _team_pick(self, key: str, name: str, team: str) -> bool:
        # Team names can have spaces, and people add words ("!team red please"): longest match wins.
        words = _team_key(team).split()
        wanted = next((t for t in (" ".join(words[:n]) for n in range(len(words), 0, -1)) if t in self.teams), "")
        if not wanted:
            return False
        previous = self.players.get(key, {}).get("team")
        if previous == wanted:
            return False
        if previous in self.teams:
            self.teams[previous]["members"] -= 1
        self.players.setdefault(key, {"name": name, "value": 0.0})["team"] = wanted
        self.teams[wanted]["members"] += 1
        self._changed(now_emit=False)
        return True

    def _contribute(self, key: str, name: str, value: float) -> None:
        if value <= 0:
            return
        if self._by_team():
            player = self.players.get(key)
            if player is None or player.get("team") not in self.teams:
                smallest = min(self.teams, key=lambda t: (self.teams[t]["members"], self.teams[t]["value"]))
                self._team_pick(key, name, smallest)
                player = self.players[key]
            player["value"] = player.get("value", 0.0) + value
            self.teams[player["team"]]["value"] += value
        else:
            player = self.players.setdefault(key, {"name": name, "value": 0.0,
                                                   "color": COLORS[len(self.players) % len(COLORS)]})
            player["value"] += value
        self._changed(now_emit=False)

    def _bars(self) -> List[Dict[str, Any]]:
        br = self.settings.bar_race
        if self._by_team():
            return [{"name": t["name"], "color": t["color"], "value": round(t["value"], 2), "members": t["members"]}
                    for t in self.teams.values()]
        ranked = sorted(self.players.values(), key=lambda p: -p.get("value", 0))[: max(1, int(br.top_n or 5))]
        return [{"name": p["name"], "color": p.get("color", COLORS[0]), "value": round(p.get("value", 0), 2)}
                for p in ranked]

    def _pull(self, key: str, name: str, team: str, now: float) -> None:
        """One ``!pull``, with an optional team name. Without a team the smaller one gets the viewer."""
        if team:
            self._team_pick(key, name, team)
        br = self.settings.bar_race
        player = self.players.get(key) or {}
        if now - player.get("pulled_at", -1e9) < max(0, float(br.pull_cooldown_seconds or 0)):
            return
        self._contribute(key, name, float(br.pull_value or 0))
        if key in self.players:
            self.players[key]["pulled_at"] = now

    def _tug_won(self) -> bool:
        lead = float(self.settings.bar_race.win_lead or 0)
        values = [t["value"] for t in self.teams.values()]
        return lead > 0 and len(values) == 2 and abs(values[0] - values[1]) >= lead

    def _bar_winners(self) -> List[str]:
        bars = [b for b in self._bars() if b["value"] > 0]
        if not bars:
            return []
        top = max(b["value"] for b in bars)
        return [b["name"] for b in bars if b["value"] == top]

    # -- plinko -----------------------------------------------------------------------

    def _drop(self, key: str, name: str, now: float, bonus: bool = False) -> bool:
        p = self.settings.plinko
        player = self.players.setdefault(key, {"name": name, "color": COLORS[len(self.players) % len(COLORS)],
                                               "score": 0, "drops": 0, "last_drop": None})
        if not bonus:
            if p.drops_per_viewer and player["drops"] >= int(p.drops_per_viewer):
                return False
            last = player.get("last_drop")
            if last is not None and now - last < max(0, int(p.cooldown_seconds or 0)):
                return False
            player["drops"] += 1
            player["last_drop"] = now
        rows = len(self.slots) - 1
        path = [1 if self.rng.random() < 0.5 else 0 for _ in range(rows)]
        slot = sum(path)
        self.drops.append({
            "id": len(self.drops) + 1, "key": key, "name": name, "color": player["color"], "path": path,
            "slot": slot, "points": int(self.slots[slot]), "at": round(now, 3),
            "lands_at": round(now + max(1.0, float(p.ball_seconds or 3.5)), 3), "landed": False, "bonus": bonus,
        })
        self._changed(now_emit=False)
        return True

    def _plinko_land(self, now: float) -> List[str]:
        """Count balls that have landed; big hits get a chat shout-out."""
        out = []
        top = max(self.slots) if self.slots else 0
        for d in self.drops:
            if d["landed"] or d["lands_at"] > now:
                continue
            d["landed"] = True
            player = self.players.get(d["key"])
            if player is not None:
                player["score"] = player.get("score", 0) + d["points"]
            if self.settings.plinko.announce_big_hits and top > 0 and d["points"] >= top:
                out.append(f"{d['name']} hit the {d['points']} slot!")
            self._changed(now_emit=False)
        return out

    def _plinko_board(self) -> List[Dict[str, Any]]:
        ranked = sorted(self.players.values(), key=lambda pl: -pl.get("score", 0))
        return [{"name": pl["name"], "score": pl.get("score", 0), "color": pl.get("color")}
                for pl in ranked[:5] if pl.get("score", 0) > 0]

    def _plinko_winners(self) -> List[str]:
        self._plinko_land(float("inf"))
        ranked = sorted(self.players.values(), key=lambda pl: -pl.get("score", 0))
        if not ranked or ranked[0].get("score", 0) <= 0:
            return []
        top = ranked[0]["score"]
        return [pl["name"] for pl in ranked if pl.get("score") == top]

    # -- results -------------------------------------------------------------------

    def _finish(self, now: float, winners: List[str]) -> str:
        label = self._label() or "Game"
        self.winners = winners
        self.phase_started_at = now
        self.phase, self.ends_at = RESULTS, now + RESULTS_SECONDS
        if not winners:
            self.message = f"{label} is over. No winner this time!"
        elif self.kind == "marble_race":
            self.message = f"{winners[0]} wins the marble race!"
        elif self.kind == "plinko":
            top = max((pl.get("score", 0) for pl in self.players.values()), default=0)
            self.message = f"{' and '.join(winners)} {'wins' if len(winners) == 1 else 'win'} Plinko with {top} points!"
        elif self._tug():
            self.message = f"Team {winners[0]} wins the tug of war!" if len(winners) == 1 else "The tug of war is a draw!"
        elif self.kind == "bar_race" and self._by_team():
            self.message = f"Team {' and '.join(winners)} wins the bits race!"
        else:
            self.message = f"{' and '.join(winners)} {'wins' if len(winners) == 1 else 'win'} {label.lower()}!"
        try:
            from .statistics_manager import get_statistics_manager

            recorder = getattr(get_statistics_manager(), "record_minigame_result", None)
            if callable(recorder):
                recorder(self.kind, winners)
        except Exception:
            logger.debug("mini-game stats skipped", exc_info=True)
        fire_connector("minigames", "minigame_finished", {"game": self.kind, "game_name": label,
                                                          "winner": winners[0] if winners else "",
                                                          "winners": ", ".join(winners), "result": self.message})
        return self.message

    # -- chat and events -------------------------------------------------------------

    def on_chat(self, message_data: Dict[str, Any]) -> Optional[str]:
        """A chat message: joins, team picks and trivia answers. Returns a reply or None."""
        if not self.active:
            return None
        text = str(message_data.get("message") or "").strip()
        if not text:
            return None
        name = str(message_data.get("username") or message_data.get("display_name") or "someone")
        key = viewer_key(message_data) or "someone"
        with self._lock:
            if self.phase == QUESTION:
                self._answer(key, name, text)
                return None
            if not text.startswith("!"):
                return None
            parts = text[1:].split()
            cmd = parts[0].lower() if parts else ""
            if self.phase == JOINING and cmd == _clean_command(self.settings.marble_race.join_command, "join"):
                self._join(key, name)
                return None
            if self.kind == "plinko" and self.phase == RUNNING \
                    and cmd == _clean_command(self.settings.plinko.drop_command, "drop"):
                self._drop(key, name, self._clock())
                return None
            if self._tug() and self.phase == RUNNING \
                    and cmd == _clean_command(self.settings.bar_race.pull_command, "pull"):
                self._pull(key, name, " ".join(parts[1:]), self._clock())
                return None
            if self.phase == RUNNING and self._by_team() and len(parts) > 1 \
                    and cmd == _clean_command(self.settings.bar_race.team_command, "team"):
                self._team_pick(key, name, " ".join(parts[1:]))
        return None

    def _player_key(self, data: Dict[str, Any], name: str) -> str:
        """The key of the viewer behind an event. Without an ID, someone of that name who already plays."""
        key = viewer_key(data)
        if data.get("user_id") or data.get("userid") or chat_of(data) == "twitch":
            return key
        start = chat_of(data) + ":"
        return next((k for k, p in self.players.items()
                     if k.startswith(start) and str(p.get("name")).casefold() == name.casefold()), key)

    def on_event(self, event_type: str, data: Dict[str, Any]) -> None:
        """Bits, channel points, subs and donations: marble boosts and bits-race value.

        Kick's events (see ``KICK_EVENTS``) count like the Twitch event they match.
        """
        if not self.active or self.kind not in ("marble_race", "bar_race", "plinko"):
            return
        data = data or {}
        if event_type in KICK_EVENTS:
            if str(data.get("status") or "").lower() == "rejected":
                return  # a reward that was turned down gives the points back
            event_type, field_name = KICK_EVENTS[event_type]
            data = {**data, "platform": "kick", "amount": data.get(field_name) if field_name else 1}
        name = str(data.get("username") or data.get("display_name") or "").strip()
        if not name:
            return
        key = self._player_key(data, name)
        try:
            amount = float(data.get("amount") or data.get("quantity") or data.get("gift_qty") or 0)
        except (TypeError, ValueError):
            amount = 0.0
        with self._lock:
            if self.kind == "marble_race" and self.phase == JOINING:
                s = self.settings.marble_race
                boosts = 0
                if event_type == "bits" and s.bits_per_boost:
                    boosts = int(amount // max(1, int(s.bits_per_boost)))
                elif event_type == "channel_point_redemption" and s.points_per_boost:
                    boosts = int(amount // max(1, int(s.points_per_boost)))
                if boosts > 0:
                    self._join(key, name)
                    if key in self.players:
                        self.players[key]["boosts"] = min(int(s.max_boosts or 5), self.players[key].get("boosts", 0) + boosts)
                        self._changed(now_emit=False)
            elif self.kind == "plinko" and self.phase == RUNNING:
                p = self.settings.plinko
                balls = 0
                if event_type == "bits" and p.bits_per_drop:
                    balls = int(amount // max(1, int(p.bits_per_drop)))
                elif event_type == "channel_point_redemption" and p.points_per_drop:
                    balls = int(amount // max(1, int(p.points_per_drop)))
                now = self._clock()
                for _ in range(min(balls, PLINKO_MAX_BONUS_AT_ONCE)):
                    self._drop(key, name, now, bonus=True)
            elif self.kind == "bar_race" and self.phase == RUNNING:
                br = self.settings.bar_race
                value = 0.0
                if event_type == "bits":
                    value = amount * br.bits_weight
                elif event_type == "channel_point_redemption":
                    value = amount * br.points_weight
                elif event_type in ("subscription", "resubscription"):
                    value = br.sub_weight
                elif event_type == "gift_subscription":
                    value = max(1.0, amount) * br.sub_weight
                elif event_type == "donation":  # a Super Chat sends this one too, next to youtube_superchat
                    value = amount * br.donation_weight
                self._contribute(key, name, value)

    # -- views -----------------------------------------------------------------------

    def overlay_state(self) -> Dict[str, Any]:
        with self._lock:
            now = self._clock()
            state: Dict[str, Any] = {
                "kind": self.kind, "phase": self.phase, "title": self._label(),
                "server_now": now, "ends_at": self.ends_at, "phase_started_at": self.phase_started_at,
                "remaining": max(0.0, round(self.ends_at - now, 2)) if self.active else 0,
                "winners": list(self.winners), "message": self.message,
                "players": len(self.players),
            }
            if self.kind == "trivia" and self.questions:
                q = self.questions[self.q_index]
                ranked = sorted(self.players.values(), key=lambda p: -p.get("score", 0))
                state["trivia"] = {
                    "index": self.q_index + 1, "total": len(self.questions), "question": q.get("q", ""),
                    "choices": list(q.get("choices") or []),
                    "answer": int(q.get("answer") or 0) if self.phase in (REVEAL, RESULTS) else -1,
                    "answered": len(self.answered),
                    "correct": list(self.correct_names[:5]) if self.phase in (REVEAL, RESULTS) else [],
                    "leaderboard": [{"name": p["name"], "score": p.get("score", 0)} for p in ranked[:5] if p.get("score", 0) > 0],
                }
            elif self.kind == "marble_race":
                state["marble"] = {
                    "command": "!" + _clean_command(self.settings.marble_race.join_command, "join"),
                    "track_seed": self.track_seed,
                    "players": [{"name": p["name"], "color": p["color"], "boosts": p.get("boosts", 0)}
                                for p in self.players.values()],
                    "race": [dict(r) for r in self.race],
                    "race_started_at": self.started_at if self.phase in (RACING, RESULTS) else 0,
                    "checkpoints": CHECKPOINTS,
                }
            elif self.kind == "plinko":
                p = self.settings.plinko
                recent = self.drops[-PLINKO_RECENT_DROPS:]
                state["plinko"] = {
                    "rows": len(self.slots) - 1, "slots": list(self.slots),
                    "ball_seconds": max(1.0, float(p.ball_seconds or 3.5)),
                    "command": "!" + _clean_command(p.drop_command, "drop"),
                    "drops": [{k: d[k] for k in ("id", "name", "color", "path", "slot", "points", "at", "bonus")}
                              for d in recent],
                    "drops_total": len(self.drops),
                    "leaderboard": self._plinko_board(),
                }
            elif self.kind == "bar_race":
                bars = self._bars()
                state["bar"] = {"mode": self.settings.bar_race.mode, "bars": bars,
                                "max": max([b["value"] for b in bars] + [0])}
                if self._tug():
                    br = self.settings.bar_race
                    state["bar"].update(command="!" + _clean_command(br.pull_command, "pull"),
                                        win_lead=float(br.win_lead or 0))
                elif self._by_team():
                    state["bar"]["command"] = "!" + _clean_command(self.settings.bar_race.team_command, "team")
            return state


_instance: Optional[MiniGames] = None
_instance_lock = HubSafeLock()


def get_minigames() -> MiniGames:
    global _instance
    with _instance_lock:
        if _instance is None:
            _instance = MiniGames()
        return _instance
