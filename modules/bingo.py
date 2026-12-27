# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Stream bingo: one board on stream that everyone plays together.

The streamer keeps a list of squares ("Dies to fall damage", "Raid!"). A round puts a random
pick of them on the board. ``!bingo`` in chat (Twitch, YouTube or Kick) gives a viewer their own few
squares of that board as numbers. Squares are ticked by hand, by a connector, or by themselves
when their stream event happens, and the first viewer whose squares are all ticked wins.

Viewers can't open pages on the streamer's PC, so their squares are always told in chat.

A sink on the event bus brings chat and stream events in; simulated events never reach the bus.
Overlays get ``bingo_update`` (see :meth:`Bingo.state`). Settings and the running round are saved,
so a restart doesn't end the game.
"""

from __future__ import annotations

import logging
import random
import re
import time
import uuid
from collections import OrderedDict
from typing import Any, Callable, Dict, List, NamedTuple, Optional, Tuple

from .events.bus import STAGE_STATS, Sink
from .events.model import Event
from .hub_safe_lock import HubSafeLock, HubSafeRLock

logger = logging.getLogger(__name__)

SETTINGS_PATH = "Bingo/Settings"
ROUND_PATH = "Bingo/Round"

IDLE, OPEN, OVER = "idle", "open", "over"
SIZES = (3, 4, 5)
MAX_SQUARES = 200
MAX_TEXT = 60
MAX_PLAYERS = 5000
REPLY_AGAIN_S = 15.0  # a viewer who asks again sooner gets no second answer


class When(NamedTuple):
    label: str
    events: Dict[str, str]  # connector event -> the field with its amount ("" counts as 1)
    amount: str = ""        # label of the smallest amount, "" when it has none


# What can tick a square by itself.
WHENS: "OrderedDict[str, When]" = OrderedDict((
    ("", When("I tick it myself", {})),
    ("follow", When("Someone follows", {"twitch_follow": "", "kick_follow": ""})),
    ("sub", When("Someone subscribes or resubs", {
        "twitch_sub": "", "twitch_resub": "", "youtube_member": "", "youtube_member_milestone": "", "kick_subscription": ""})),
    ("gift", When("Someone gifts subs", {
        "twitch_giftsub": "gift_count", "youtube_gift_membership": "gift_count", "kick_gift_subscription": "count"}, "At least this many")),
    ("bits", When("Someone cheers bits", {"twitch_bits": "amount", "kick_kicks_gifted": "amount"}, "At least this many")),
    ("tip", When("Someone tips", {"donation": "amount"}, "At least this much")),
    ("raid", When("A raid arrives", {"twitch_raid": "viewer_count", "kick_host": "viewers"}, "At least this many viewers")),
    ("train", When("A hype train starts", {"twitch_hype_train_start": ""})),
    ("trophy", When("I unlock a trophy or achievement", {"game_unlock": ""})),
    ("chat", When("Someone says in chat…", {})),
))

DEFAULT_SQUARES: Tuple[Tuple[str, str], ...] = (
    ("Someone follows", "follow"), ("New sub or resub", "sub"), ("Gifted subs", "gift"), ("Bits!", "bits"),
    ("Raid!", "raid"), ("Hype train", "train"), ("Trophy or achievement", "trophy"),
    ("Laughs until it hurts", ""), ("Says “one more”", ""), ("Forgets to unmute", ""), ("Technical problems", ""),
    ("Takes a drink", ""), ("Dies in a silly way", ""), ("Blames the lag", ""), ("Gets lost", ""),
    ("Reads chat, misses something", ""), ("Sings", ""), ("Gets jump scared", ""), ("Pet on camera", ""),
    ("Tells an old story", ""), ("Loses track of time", ""), ("Clutch moment", ""), ("Rage laugh", ""),
    ("Mispronounces a name", ""), ("Phone rings", ""), ("Asks chat for help", ""),
)


def _int(value: Any, default: int, low: int, high: int) -> int:
    try:
        return max(low, min(high, int(float(value))))
    except (TypeError, ValueError, OverflowError):
        return default


def _number(value: Any) -> float:
    try:
        return max(0.0, float(value))
    except (TypeError, ValueError):
        return 0.0


def clean_square(raw: Any) -> Optional[Dict[str, Any]]:
    """``{id, text, when, amount, words}``, or None without text."""
    raw = raw if isinstance(raw, dict) else {}
    text = " ".join(str(raw.get("text") or "").split())[:MAX_TEXT]
    if not text:
        return None
    when = raw.get("when") if raw.get("when") in WHENS else ""
    return {
        "id": str(raw.get("id") or uuid.uuid4().hex[:10]), "text": text, "when": when,
        "amount": _number(raw.get("amount")) if WHENS[when].amount else 0.0,
        "words": " ".join(str(raw.get("words") or "").split())[:100] if when == "chat" else "",
    }


def clean_settings(raw: Any) -> Dict[str, Any]:
    raw = raw if isinstance(raw, dict) else {}
    rows = raw.get("squares")
    if not isinstance(rows, list):
        rows = [{"id": f"example{i}", "text": text, "when": when} for i, (text, when) in enumerate(DEFAULT_SQUARES)]
    size = _int(raw.get("size"), 4, SIZES[0], SIZES[-1])
    command = str(raw.get("command") or "").strip().lstrip("!").split()
    return {
        "title": " ".join(str(raw.get("title") or "Stream bingo").split())[:60],
        "size": size,
        "card": _int(raw.get("card"), min(5, size * size // 2), 2, size * size // 2),
        "winners": _int(raw.get("winners"), 1, 1, 10),
        "command": command[0].lower() if command else "bingo",
        "reply": bool(raw.get("reply", True)),
        "squares": [s for s in map(clean_square, rows) if s][:MAX_SQUARES],
    }


def _heard(words: str, message: str) -> bool:
    """*words* (a word or phrase; several with commas) as whole words in a chat message."""
    for phrase in words.split(","):
        phrase = phrase.strip()
        if phrase and re.search(rf"(?<!\w){re.escape(phrase)}(?!\w)", message, re.I):
            return True
    return False


def _emit_connector(event_type: str, fields: Dict[str, Any]) -> None:
    from .connector_integration import emit_event

    emit_event("bingo", event_type, fields)


def _empty_round() -> Dict[str, Any]:
    return {"state": IDLE, "title": "", "size": 0, "card": 0, "need": 1, "command": "bingo", "squares": [], "players": {},
            "winners": [], "last": ""}


class Bingo:
    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._lock = HubSafeRLock()
        self._loaded = False
        self._settings = clean_settings(None)
        self._round = _empty_round()
        self._answered: Dict[str, float] = {}
        self.rng = random.Random()
        self.version = 0  # goes up with every change; the app's window watches it

    # -- storage ----------------------------------------------------------------------------

    def _load(self) -> None:
        if self._loaded:
            return
        try:
            from . import database_manager

            settings, ok = database_manager.get_data_checked(SETTINGS_PATH)
            saved, ok2 = database_manager.get_data_checked(ROUND_PATH)
        except Exception:
            logger.debug("Bingo could not be read", exc_info=True)
            return
        if not (ok and ok2):
            return  # try again next time, and write nothing over it until then
        self._loaded = True
        self._settings = clean_settings(settings)
        if isinstance(saved, dict) and saved.get("state") in (OPEN, OVER) and isinstance(saved.get("squares"), list):
            self._round = {**_empty_round(), **{k: v for k, v in saved.items() if k in _empty_round() and v is not None}}

    def _write(self, path: str, data: Dict[str, Any]) -> bool:
        if not self._loaded:
            return False
        try:
            from . import database_manager

            return bool(database_manager.set_data(path, data))
        except Exception:
            logger.warning("%s could not be saved", path, exc_info=True)
            return False

    def settings(self) -> Dict[str, Any]:
        with self._lock:
            self._load()
            return {**self._settings, "squares": [dict(s) for s in self._settings["squares"]]}

    def save_settings(self, raw: Dict[str, Any]) -> bool:
        """Saved for the next round; a running one keeps its board."""
        with self._lock:
            self._load()
            clean = clean_settings(raw)
            if not self._write(SETTINGS_PATH, clean):
                return False
            self._settings = clean
            self.version += 1
        return True

    # -- the round --------------------------------------------------------------------------

    def state(self) -> Dict[str, Any]:
        """What overlays draw. Viewers' own squares are left out."""
        with self._lock:
            self._load()
            r = self._round
            return {
                "state": r["state"], "title": r["title"], "size": r["size"], "command": "!" + r["command"],
                "card": r["card"], "players": len(r["players"]), "done": sum(1 for s in r["squares"] if s["done"]),
                "last_square": r["last"], "winners": [{"name": w["name"], "place": w["place"]} for w in r["winners"]],
                "winner": r["winners"][-1]["name"] if r["winners"] else "",
                "squares": [{"n": s["n"], "text": s["text"], "done": s["done"]} for s in r["squares"]],
            }

    @property
    def is_open(self) -> bool:
        with self._lock:
            self._load()
            return self._round["state"] == OPEN

    def _changed(self) -> None:
        self.version += 1
        self._write(ROUND_PATH, self._round)
        try:
            from . import web_engine

            engine = web_engine.web_engine_instance
            if engine is not None:
                engine.safe_emit("bingo_update", self.state())
        except Exception:
            logger.debug("bingo_update could not be sent", exc_info=True)

    def _say(self, text: str, platform: str = "") -> None:
        """Answer in one chat, or tell every chat the stream is live in."""
        if not text or not self.settings()["reply"]:
            return
        try:
            from .chatbot import dispatch_chatbot_response

            dispatch_chatbot_response(text, [platform] if platform else self._live_chats())
        except Exception:
            logger.debug("Bingo chat message failed", exc_info=True)

    @staticmethod
    def _live_chats() -> List[str]:
        from .stream_sessions import get_stream_sessions

        return list((get_stream_sessions().snapshot() or {}).get("live") or []) or ["twitch"]

    def start(self) -> Tuple[bool, str]:
        """A new board. Returns (started, why not)."""
        with self._lock:
            self._load()
            if not self._loaded:
                return False, "The database can't be read right now."
            if self._round["state"] == OPEN:
                return False, "A round is still running. End it first."
            s = self._settings
            need = s["size"] ** 2
            if len(s["squares"]) < need:
                return False, f"A {s['size']} by {s['size']} board needs {need} squares. You have {len(s['squares'])}."
            picked = self.rng.sample(s["squares"], need)
            self._round = {**_empty_round(), "state": OPEN, "title": s["title"], "size": s["size"], "card": s["card"],
                           "need": s["winners"], "command": s["command"],
                           "squares": [{**sq, "n": i + 1, "done": False} for i, sq in enumerate(picked)]}
            self._answered.clear()
            text = (f"{s['title']} starts! Type !{s['command']} to get your {s['card']} squares. "
                    "First to have them all ticked wins.")
            self._changed()
        _emit_connector("bingo_started", {"title": s["title"], "squares": need})
        self._say(text)
        return True, ""

    def end(self) -> bool:
        """Stop the round and take the board off screen."""
        with self._lock:
            self._load()
            if self._round["state"] == IDLE:
                return False
            self._round = _empty_round()
            self._changed()
        return True

    def find_square(self, ref: Any) -> Optional[Dict[str, Any]]:
        """A square of the running board by number, or by its text ignoring case."""
        text = str(ref if ref is not None else "").strip().lstrip("#")
        with self._lock:
            self._load()
            for s in self._round["squares"]:
                if str(s["n"]) == text or s["text"].casefold() == text.casefold():
                    return dict(s)
        return None

    def tick(self, ref: Any, on: bool = True) -> bool:
        """Tick (or untick) a square. False when nothing changed."""
        found = self.find_square(ref)
        return self._tick([found["n"]], on) if found else False

    def _tick(self, numbers: List[int], on: bool = True) -> bool:
        with self._lock:
            r = self._round
            if r["state"] == IDLE or (on and r["state"] == OVER):
                return False
            hit = [s for s in r["squares"] if s["n"] in numbers and s["done"] != on]
            if not hit:
                return False
            for s in hit:
                s["done"] = on
            r["last"] = hit[-1]["text"] if on else ""
            fresh = self._judge()
            done = sum(1 for s in r["squares"] if s["done"])
            events = [("bingo_square", {"square": s["text"], "number": s["n"], "done": done, "left": len(r["squares"]) - done})
                      for s in hit if on]
            events += [("bingo_won", {"winner": w["name"], "username": w["name"], "place": w["place"], "title": r["title"]}) for w in fresh]
            over = r["state"] == OVER and on
            self._changed()
        for event_type, fields in events:
            _emit_connector(event_type, fields)
        if fresh:
            self._say(f"BINGO! {', '.join(w['name'] for w in fresh)} {'has' if len(fresh) == 1 else 'have'} every square ticked."
                      + (" The round is over." if over else ""))
        elif over:
            self._say("Every square is ticked. The round is over.")
        return True

    def _judge(self) -> List[Dict[str, Any]]:
        """Bring the winners in line with the board. Returns the new ones; viewers who finish together share a place."""
        r = self._round
        done = {s["n"] for s in r["squares"] if s["done"]}
        full = [key for key, p in r["players"].items() if done.issuperset(p["squares"])]
        # Unticking a square by mistake takes the win back too.
        r["winners"] = [w for w in r["winners"] if w["key"] in full]
        fresh: List[Dict[str, Any]] = []
        if len(r["winners"]) < r["need"]:
            had, place = {w["key"] for w in r["winners"]}, len(r["winners"]) + 1
            fresh = [{"key": k, "name": r["players"][k]["name"], "place": place} for k in full if k not in had]
            r["winners"].extend(fresh)
        r["state"] = OVER if len(r["winners"]) >= r["need"] or len(done) == len(r["squares"]) else OPEN
        return fresh

    # -- viewers ----------------------------------------------------------------------------

    def join(self, key: str, name: str) -> str:
        """The answer to ``!bingo``: the viewer's squares, given out the first time they ask."""
        with self._lock:
            r = self._round
            if r["state"] != OPEN:
                return ""
            done = {s["n"] for s in r["squares"] if s["done"]}
            player = r["players"].get(key)
            if player:
                left = [n for n in player["squares"] if n not in done]
                got = [n for n in player["squares"] if n in done]
                return (f"@{name} still to go: {', '.join(map(str, left))}."
                        + (f" Ticked: {', '.join(map(str, got))}." if got else "")) if left else f"@{name} you have them all!"
            # Everyone gets squares that haven't happened yet, so joining late is no shortcut.
            free = [s["n"] for s in r["squares"] if s["n"] not in done]
            if len(free) < r["card"] or len(r["players"]) >= MAX_PLAYERS:
                return f"@{name} this round is almost over. Join the next one!"
            squares = sorted(self.rng.sample(free, r["card"]))
            r["players"][key] = {"name": name, "squares": squares}
            self._changed()
            return f"@{name} your squares: {', '.join(map(str, squares))}. Good luck!"

    def on_chat(self, platform: str, user: str, name: str, message: str) -> None:
        if not self.is_open:
            return
        text = str(message or "").strip()
        words = text.split()
        if words and words[0].lower() == "!" + self._round["command"]:
            key = f"{platform}:{user or name}".casefold()
            now = self._clock()
            if now - self._answered.get(key, -REPLY_AGAIN_S) < REPLY_AGAIN_S:
                return
            self._answered[key] = now
            self._say(self.join(key, name), platform)
            return
        with self._lock:
            hit = [s["n"] for s in self._round["squares"]
                   if not s["done"] and s.get("when") == "chat" and _heard(s.get("words", ""), text)]
        if hit:
            self._tick(hit)

    def on_event(self, event_type: str, fields: Dict[str, Any]) -> None:
        """Tick one square for a stream event: the one that asks for the most and still fits.

        One raid shouldn't tick "a raid" and "a raid with 50 viewers" at the same time, so the
        bigger square goes first and the smaller one waits for the next raid.
        """
        if not self.is_open:
            return
        with self._lock:
            fits = []
            for s in self._round["squares"]:
                when = WHENS.get(s.get("when") or "")
                if s["done"] or when is None or event_type not in when.events:
                    continue
                field = when.events[event_type]
                amount = _number(fields.get(field)) if field else 1.0
                if amount >= (s.get("amount") or 0.0):
                    fits.append(s)
            best = max(fits, key=lambda s: s.get("amount") or 0.0, default=None)
            number = best["n"] if best else None
        if number is not None:
            self._tick([number])


def overlay_model(name: str) -> Dict[str, Any]:
    """A Spore Studio model with one Stream bingo block. The block follows the round without a rule."""
    from .spore_studio.kit_blocks import KIT_FIELDS

    props = {row[0]: row[2] for row in KIT_FIELDS["bingo_card"]}
    look = {"color": "#ffffff", "font_family": "Arial", "font_size": 22, "background_color": "rgba(15,15,25,0.86)", "border_radius": 16}
    return {
        "template_name": name, "alert_system": "instant", "design": {"width": 660, "height": 660}, "duration_seconds": 5.0,
        "queued": False, "advanced_js": "", "streamdeck_options": {"description": "", "actions": {}}, "dynamic_controls": {"elements": []},
        "elements": [{
            "id": "bingo", "type": "bingo_card", "category": "Stream bingo", "position": {"x": 10, "y": 10}, "size": {"w": 640, "h": 640},
            "props": {**look, **props}, "source_settings_expose": {key: True for key in (*look, *props)}, "bindings": [], "data_feed": [],
            "animations": {"anim_delay_ms": 0, "anim_easing": "ease-out", "anim_in": "none", "anim_in_ms": 300, "anim_out": "none", "anim_out_ms": 300},
        }],
    }


def create_overlay() -> Tuple[bool, str]:
    """Save a new bingo overlay. (True, its name) or (False, a readable error)."""
    try:
        from .spore_studio.save_pipeline import save_template
        from .twitch_goals import free_template_name

        name = free_template_name("stream_bingo")
        save_template(overlay_model(name))
    except Exception as exc:
        logger.warning("Creating the bingo overlay failed: %s", exc)
        return False, str(exc) or type(exc).__name__
    return True, name


_bingo: Optional[Bingo] = None
_bingo_lock = HubSafeLock()


def get_bingo() -> Bingo:
    global _bingo
    with _bingo_lock:
        if _bingo is None:
            _bingo = Bingo()
        return _bingo


class BingoSink(Sink):
    """Brings chat and stream events from the event bus to the running round."""

    name = "bingo"
    stage = STAGE_STATS

    def accepts(self, ev: Event) -> bool:
        return "connector" in ev.payloads

    def deliver(self, ev: Event, payload: Any) -> None:
        game = get_bingo()
        if not game.is_open:
            return
        for event in (ev.payloads.get("connector") or {}).get("events") or ():
            if not isinstance(event, dict):
                continue
            name = str(event.get("event_type") or "")
            if name.endswith("_chat_message"):
                # The app's own messages have no connector payload, so the bot never plays.
                game.on_chat(ev.platform, ev.user_id or ev.username, ev.username, ev.message)
            else:
                game.on_event(name, event)
