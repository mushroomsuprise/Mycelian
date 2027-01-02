# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Chat pulse: notices when chat speeds up, and when many viewers send the same thing.

A sink on the event bus sees every Twitch, YouTube and Kick chat message that got past the
moderation filters. The app's own messages carry no connector payload, so they are left out.

Two connector events come from it:

* ``chat_speed_up``: messages per minute over the last :data:`FAST_WINDOW_S` seconds against
  the normal rate of the minutes before. Each event holds the values of the previous check
  too, so a trigger fires once when its own limit is crossed.
* ``chat_combo``: how many different viewers sent the same word, phrase or emote lately.
  ``recent_ages`` (seconds since each other viewer's message) lets every trigger use its own
  number of viewers and seconds.

Everything is in memory and trimmed as it goes.
"""

from __future__ import annotations

import logging
import re
import time
from collections import Counter, deque
from typing import Any, Callable, Deque, Dict, List, Optional, Set, Tuple

from .broadcast import send_to_overlays
from .events.bus import STAGE_STATS, Sink
from .events.model import Event
from .hub_safe_lock import HubSafeLock

logger = logging.getLogger(__name__)

FAST_WINDOW_S = 15.0
NORMAL_WINDOW_S = 300.0
# Without this much quiet-or-busy history there is no "normal" to compare with.
MIN_HISTORY_S = 60.0
# A new check at most this often, however fast chat is.
CHECK_EVERY_S = 1.0
# The lowest settings a trigger can use: anything slower is never sent to connectors.
MIN_RATIO = 1.5
MIN_RATE = 12

COMBO_WINDOW_S = 60.0
MIN_COMBO_VIEWERS = 2
_MAX_TEXT = 40
_MAX_COMBO_KEYS = 500
# Viewers remembered per text after their minute is over, while others keep the text going.
_MAX_BEFORE = 2000

_SPACES = re.compile(r"\s+")


def _emote_names(emotes: str) -> Set[str]:
    return {name.strip().casefold() for name in str(emotes or "").split(",") if name.strip()}


def combo_texts(message: str, emotes: str = "") -> List[str]:
    """What *message* counts toward: its emotes, and the message itself when it is short.

    ``KEKW KEKW KEKW`` counts as ``KEKW``. Words inside a normal sentence don't count (every
    chat would "combo" on *the*), and neither do commands.
    """
    text = _SPACES.sub(" ", str(message or "")).strip()
    if text.startswith("!"):
        return []
    found: List[str] = []
    seen: Set[str] = set()

    def add(item: str) -> None:
        item = item.strip()
        key = item.casefold()
        if item and key not in seen:
            seen.add(key)
            found.append(item)

    for name in str(emotes or "").split(","):
        add(name)
    words = text.split(" ")
    if text and len({w.casefold() for w in words}) == 1:
        text = words[0]
    if len(text) <= _MAX_TEXT:
        add(text)
    return found


class ChatPulse:
    def __init__(self, clock: Callable[[], float] = time.monotonic,
                 emit: Optional[Callable[[str, str, Dict[str, Any]], None]] = None,
                 show: Optional[Callable[[Dict[str, Any]], None]] = None) -> None:
        self._clock = clock
        self._emit = emit or _emit_connector
        self._show = show or show_combo
        self._lock = HubSafeLock()
        self.reset()

    def reset(self) -> None:
        with self._lock:
            self._started = self._clock()
            self._recent: Deque[Tuple[float, str]] = deque()  # inside the fast window
            self._older: Deque[float] = deque()  # before it, inside the normal window
            self._last_check: Optional[float] = None
            self._previous = (0.0, 0.0)  # rate and ratio at the last check
            # key -> {"text": as first written, "users": {viewer: time of last message},
            #         "before": the same for viewers whose message is over a minute ago}
            self._combos: Dict[str, Dict[str, Any]] = {}

    # -- input ----------------------------------------------------------------------------

    def note(self, platform: str, user: str, message: str, emotes: str = "", username: str = "") -> None:
        """Count one chat message. *user* identifies the viewer (an id, or a name)."""
        texts = combo_texts(message, emotes)
        events: List[Tuple[str, Dict[str, Any]]] = []
        unseen: List[Dict[str, Any]] = []
        with self._lock:
            now = self._clock()
            speed = self._speed(now, texts[0] if texts else "")
            if speed is not None:
                events.append(("chat_speed_up", speed))
            viewer = f"{platform}:{user or username}".casefold()
            for text in texts:
                combo = self._combo(now, viewer, text)
                if combo is not None:
                    names = _emote_names(emotes)
                    combo["username"] = username
                    combo["emote"] = text.casefold() in names
                    events.append(("chat_combo", combo))
                    # "KEKW LUL": overlays show the emotes, not their names as one text.
                    if not combo["emote"] and names.issuperset(text.casefold().split(" ")):
                        unseen.append(combo)
        for event_type, fields in events:
            fields["platform"] = platform
            self._emit(platform, event_type, fields)
            if event_type == "chat_combo" and not any(fields is combo for combo in unseen):
                self._show(fields)

    # -- speed ----------------------------------------------------------------------------

    def _speed(self, now: float, text: str) -> Optional[Dict[str, Any]]:
        self._recent.append((now, text))
        while self._recent and now - self._recent[0][0] > FAST_WINDOW_S:
            self._older.append(self._recent.popleft()[0])
        while self._older and now - self._older[0] > FAST_WINDOW_S + NORMAL_WINDOW_S:
            self._older.popleft()
        if self._last_check is not None and now - self._last_check < CHECK_EVERY_S:
            return None

        history = min(NORMAL_WINDOW_S, now - self._started - FAST_WINDOW_S)
        rate = len(self._recent) * 60.0 / FAST_WINDOW_S
        ratio = 0.0
        normal = 0.0
        if history >= MIN_HISTORY_S:
            normal = len(self._older) * 60.0 / history
            # A silent chat has no rate to multiply: treat it as one message a minute.
            ratio = rate / max(1.0, normal)
        # After a silence longer than the fast window, the last check says nothing about now.
        stale = self._last_check is None or now - self._last_check > FAST_WINDOW_S
        previous_rate, previous_ratio = (0.0, 0.0) if stale else self._previous
        self._last_check = now
        self._previous = (rate, ratio)
        if ratio < MIN_RATIO or rate < MIN_RATE:
            return None
        words = Counter(t for _at, t in self._recent if t)
        return {
            "messages_per_minute": round(rate),
            "normal_per_minute": round(normal, 1),
            "times_faster": round(ratio, 1),
            "top_message": words.most_common(1)[0][0] if words else "",
            "previous_per_minute": round(previous_rate),
            "previous_times_faster": round(previous_ratio, 1),
        }

    # -- combos ---------------------------------------------------------------------------

    def _combo(self, now: float, viewer: str, text: str) -> Optional[Dict[str, Any]]:
        key = text.casefold()
        entry = self._combos.get(key)
        if entry is None:
            if len(self._combos) >= _MAX_COMBO_KEYS:
                self._trim_combos(now)
            entry = self._combos[key] = {"text": text, "users": {}, "before": {}}
        users: Dict[str, float] = entry["users"]
        # A combo on screen can go on for longer: whoever joined in before still counts once.
        before: Dict[str, float] = entry["before"]
        for name in [n for n, at in users.items() if now - at > COMBO_WINDOW_S]:
            before[name] = users.pop(name)
        if not users:  # quiet for a minute: what comes now is a new combo
            before.clear()
        for name in list(before)[:max(0, len(before) - _MAX_BEFORE)]:
            del before[name]
        joined = before.pop(viewer, None)
        own_before = users.pop(viewer, joined)
        others = sorted(round(now - at, 2) for at in users.values())
        users[viewer] = now
        if len(users) < MIN_COMBO_VIEWERS:
            return None
        return {
            "text": entry["text"],
            "viewers": len(users),
            "recent_ages": others,
            "own_age": None if own_before is None else round(now - own_before, 2),
        }

    def _trim_combos(self, now: float) -> None:
        latest = {k: max(e["users"].values(), default=0.0) for k, e in self._combos.items()}
        for key in [k for k, at in latest.items() if now - at > COMBO_WINDOW_S]:
            del self._combos[key]
        # Still full (a very busy chat): drop the half that has been quiet longest.
        if len(self._combos) >= _MAX_COMBO_KEYS:
            for key in sorted(self._combos, key=lambda k: latest[k])[:_MAX_COMBO_KEYS // 2]:
                del self._combos[key]


def show_combo(fields: Dict[str, Any]) -> None:
    """Tell overlays (the Emote combo block) about a combo."""
    send_to_overlays("chat_combo", lambda: dict(fields))


def _emit_connector(platform: str, event_type: str, fields: Dict[str, Any]) -> None:
    from .connector_integration import emit_event

    emit_event(platform, event_type, fields)


_pulse: Optional[ChatPulse] = None
_pulse_lock = HubSafeLock()


def get_chat_pulse() -> ChatPulse:
    global _pulse
    with _pulse_lock:
        if _pulse is None:
            _pulse = ChatPulse()
        return _pulse


class ChatPulseSink(Sink):
    """Feeds :class:`ChatPulse` from the event bus."""

    name = "chat_pulse"
    stage = STAGE_STATS

    def accepts(self, ev: Event) -> bool:
        # The app's own messages have no connector payload on any platform. Connector events sent while
        # a message is handled (a chat combo, for one) are delivered with that message's event again:
        # only the chat message itself counts.
        if ev.kind != "chat":
            return False
        events = (ev.payloads.get("connector") or {}).get("events") or [{}]
        first = events[0].get("event_type") if isinstance(events[0], dict) else ""
        return str(first or "").endswith("_chat_message")

    def deliver(self, ev: Event, payload: Any) -> None:
        events = (ev.payloads.get("connector") or {}).get("events") or [{}]
        emotes = events[0].get("emotes") if isinstance(events[0], dict) else ""
        get_chat_pulse().note(ev.platform, ev.user_id or ev.username, ev.message,
                              emotes if isinstance(emotes, str) else "", ev.username)
