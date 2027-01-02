# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Live numbers about the channel, and the user's own variables, for overlays.

One set of numbers for every overlay. An overlay asks (``channel_numbers_request``), gets what is
known at once, and asks again every minute while it is open. Only then a background thread reads
the numbers it named, each at its own pace, and sends ``channel_numbers`` to all overlays when one
changed. A question that fails is asked less and less often, and the last answer stays.

What each platform has (``OFFERS``):

* Twitch: followers, subscribers, sub points, viewers, title, category.
* YouTube: subscribers (as followers) and viewers. Its own thread reads them (``youtube.py``).
* Kick: subscribers, viewers, title, category. Kick gives no follower count.

Viewers on Twitch come from ``stream_sessions``, which already asks once a minute while live.

Variables (``global_variables.py``): ``overlay_variables_request`` names the ones a page shows;
after that each change of one of those goes out as ``overlay_variable``.
"""

from __future__ import annotations

import logging
import threading
import time
from typing import Any, Callable, Dict, Iterable, List, Optional, Set

from .broadcast import send_to_overlays
from .events.bus import STAGE_STATS, Sink
from .events.model import Event
from .hub_safe_lock import HubSafeLock

logger = logging.getLogger(__name__)

OFFERS: Dict[str, tuple] = {
    "followers": ("twitch", "youtube"),
    "subs": ("twitch", "kick"),
    "sub_points": ("twitch",),
    "viewers": ("twitch", "youtube", "kick"),
    "title": ("twitch", "kick"),
    "category": ("twitch", "kick"),
    "chat_messages": (),  # counted here, from every chat together
}

KEEP_S = 150.0        # an overlay that is still open asks every 60 s
SOON_S = 5.0          # after a follow or a sub: Twitch's total needs a moment
GAP_S = 20.0          # but one question never more often than this
RETRY_S = 60.0        # after a failure, doubled each time up to
MAX_RETRY_S = 900.0
SIGN_IN_S = 15.0      # nobody is signed in there: look again (this asks no service)
MAX_NAMES = 100


class Question:
    """One question to a platform, with its own pace."""

    def __init__(self, needs: Iterable[str], every: float, ask: Callable[[], Optional[Dict[str, Dict[str, Any]]]],
                 ready: Callable[[], str]) -> None:
        self.needs = frozenset(needs)
        self.every = every
        self.ask = ask            # {platform: {name: value}}, or None when it failed
        self.ready = ready        # which account it is about, "" when nobody is signed in
        self.account = ""
        self.next_at = 0.0
        self.asked_at = float("-inf")
        self.failures = 0
        self.about: Set[str] = set()  # the platforms the last answer was about

    def done(self, now: float, ok: bool) -> None:
        if not self.account:
            self.failures, self.next_at = 0, now + SIGN_IN_S
            return
        self.asked_at = now
        self.failures = 0 if ok else self.failures + 1
        self.next_at = now + (self.every if ok else min(MAX_RETRY_S, RETRY_S * 2 ** (self.failures - 1)))

    def hurry(self, now: float) -> None:
        """Something changed: ask soon, unless the last answer was a failure."""
        if not self.failures:
            self.next_at = min(self.next_at, max(now + SOON_S, self.asked_at + GAP_S))


# ----- the questions -----------------------------------------------------------------------


def _twitch_account() -> str:
    from . import chatbot_lookups, statistics_jobs

    return chatbot_lookups.broadcaster_id() if statistics_jobs.twitch_ready() else ""


def _twitch(path: str, key: str = "broadcaster_id") -> Optional[Dict[str, Any]]:
    from . import chatbot_lookups, statistics_jobs

    params = {key: chatbot_lookups.broadcaster_id()}
    if path != "/channels":
        params["first"] = "1"
    return statistics_jobs.helix(path, params)


def _twitch_followers() -> Optional[Dict[str, Dict[str, Any]]]:
    found = _twitch("/channels/followers")
    return {"twitch": {"followers": int(found["total"])}} if found and "total" in found else None


def _twitch_subs() -> Optional[Dict[str, Dict[str, Any]]]:
    found = _twitch("/subscriptions")  # refused for channels that can't have subscribers
    if not found or "total" not in found:
        return None
    return {"twitch": {"subs": int(found["total"]), "sub_points": int(found.get("points") or 0)}}


def _twitch_channel() -> Optional[Dict[str, Dict[str, Any]]]:
    from . import statistics_jobs

    found = _twitch("/channels")
    if found is None:
        return None
    row = next(iter(statistics_jobs.rows(found)), {})
    return {"twitch": {"title": str(row.get("title") or ""), "category": str(row.get("game_name") or "")}}


def _kick_account() -> str:
    from .kick_service import get_kick_service

    settings = get_kick_service().settings
    return str(getattr(settings, "channel_slug", "") or "kick") if settings.enabled and settings.signed_in() else ""


def _kick_channel() -> Optional[Dict[str, Dict[str, Any]]]:
    from .kick_service import get_kick_service

    state = get_kick_service().channel_state()
    if state is None:
        return None
    out = {"title": state.get("title") or "", "category": state["category"]}
    out["viewers"] = state["viewers"] if state["live"] else 0
    if state["subs"] is not None:
        out["subs"] = int(state["subs"])
    return {"kick": out}


def _youtube_account() -> str:
    from . import statistics_services

    return "youtube" if "youtube" in statistics_services.connected() else ""


def _youtube() -> Optional[Dict[str, Dict[str, Any]]]:
    """YouTube's own thread reads the count; this only says that an overlay shows it."""
    from .youtube import get_youtube_client

    client = get_youtube_client()
    if client is None:
        return None
    client.overlay_wants_until = time.time() + KEEP_S
    return {"youtube": {} if client.subscribers_now is None else {"followers": client.subscribers_now}}


def _viewers() -> Optional[Dict[str, Dict[str, Any]]]:
    """Twitch and YouTube viewers, from what the app reads anyway. Nothing for a live stream that hides them."""
    from . import statistics_services
    from .stream_sessions import get_stream_sessions

    sessions = get_stream_sessions()
    live = (sessions.snapshot() or {}).get("live") or []
    now, out = dict(sessions.viewers_now), {}
    for platform in ("twitch", "youtube"):
        if platform not in statistics_services.connected():
            continue
        if platform not in live:
            out[platform] = {"viewers": 0}
        elif platform in now:
            out[platform] = {"viewers": now[platform][1]}
    return out


def _chat_count() -> Optional[Dict[str, Dict[str, Any]]]:
    """Chat messages since the stream began."""
    from . import statistics_store
    from .statistics_manager import get_statistics_manager
    from .stream_sessions import get_stream_sessions

    current = get_stream_sessions().snapshot()
    if not current:
        return {"": {"chat_messages": 0}}
    manager = get_statistics_manager()
    manager._flush_pending_events()
    found = statistics_store.read(
        manager, "SELECT COUNT(*) FROM user_events WHERE event_type = 'chat_message' AND timestamp >= ?", (current["started"],))
    return {"": {"chat_messages": int(found[0][0])}} if found else None


def _questions() -> List[Question]:
    return [
        Question(("followers",), 120.0, _twitch_followers, _twitch_account),
        Question(("subs", "sub_points"), 120.0, _twitch_subs, _twitch_account),
        Question(("title", "category"), 120.0, _twitch_channel, _twitch_account),
        Question(("subs", "viewers", "title", "category"), 60.0, _kick_channel, _kick_account),
        Question(("followers",), 30.0, _youtube, _youtube_account),
        Question(("chat_messages",), 10.0, _chat_count, lambda: "chat"),
        Question(("viewers",), 15.0, _viewers, lambda: "viewers"),
    ]


class ChannelNumbers:
    """The numbers, and the thread that keeps them fresh while an overlay asks."""

    def __init__(self, questions: Optional[List[Question]] = None, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._lock = HubSafeLock()
        self._questions = _questions() if questions is None else questions
        self._values: Dict[str, Dict[str, Any]] = {}
        self._wanted: Dict[str, float] = {}
        self._sent: Optional[Dict[str, Any]] = None
        self._wake = threading.Event()
        self._thread: Optional[threading.Thread] = None

    # ----- asking ---------------------------------------------------------------------------

    def request(self, names: Any) -> Dict[str, Any]:
        """An overlay shows *names*. Returns what is known now; never waits."""
        now = self._clock()
        wanted = [n for n in names if isinstance(n, str) and n in OFFERS] if isinstance(names, (list, tuple)) else []
        with self._lock:
            new = [n for n in wanted if now - self._wanted.get(n, float("-inf")) >= KEEP_S]
            for name in wanted:
                self._wanted[name] = now
            if wanted and (self._thread is None or not self._thread.is_alive()):
                self._thread = threading.Thread(target=self._run, name="OverlayNumbers", daemon=True)
                self._thread.start()
        if new:
            self._wake.set()
        return self.message()

    def message(self) -> Dict[str, Any]:
        """The ``channel_numbers`` message: {"platforms": {platform: {name: value}}, "chat_messages"}."""
        with self._lock:
            platforms = {p: dict(v) for p, v in self._values.items() if p and v}
            chat = self._values.get("", {}).get("chat_messages")
        return {"platforms": platforms, "chat_messages": chat}

    def hurry(self, *names: str) -> None:
        """Something happened that changes *names*."""
        now = self._clock()
        with self._lock:
            for question in self._questions:
                if question.needs.intersection(names):
                    question.hurry(now)
        self._wake.set()

    # ----- the thread -----------------------------------------------------------------------

    def _due(self) -> "tuple[List[Question], float]":
        """(questions to ask now, seconds until the next one); -1 when nobody shows a number."""
        now = self._clock()
        with self._lock:
            wanted: Set[str] = {n for n, at in self._wanted.items() if now - at < KEEP_S}
            if not wanted:
                self._thread = None
                return [], -1.0
            mine = [q for q in self._questions if q.needs & wanted]
        due = [q for q in mine if q.next_at <= now]
        return due, max(0.5, min((q.next_at for q in mine), default=now + 30.0) - now)

    def step(self) -> float:
        """Ask what is due and tell overlays what changed. Returns how long to wait, -1 to stop."""
        due, wait = self._due()
        for question in due:
            ok = self._ask(question)
            question.done(self._clock(), ok)
        if due:
            message = self.message()
            if message != self._sent:
                self._sent = message
                send_to_overlays("channel_numbers", message)
            wait = self._due()[1]
        return wait

    def _ask(self, question: Question) -> bool:
        try:
            account = question.ready()
            if account != question.account:  # another account, or signed out: its numbers go
                question.account = account
                self._forget(question)
            if not account:
                return True
            found = question.ask()
        except Exception:
            logger.debug("A number for overlays could not be read", exc_info=True)
            return False
        if found is None:
            return False
        self._forget(question)
        with self._lock:
            for platform, values in found.items():
                self._values.setdefault(platform, {}).update(values)
            question.about = set(found)
        return True

    def _forget(self, question: Question) -> None:
        with self._lock:
            for platform in question.about:
                for name in question.needs:
                    self._values.get(platform, {}).pop(name, None)
            question.about = set()

    def _run(self) -> None:
        while True:
            self._wake.clear()
            try:
                wait = self.step()
            except Exception:
                logger.warning("Numbers for overlays failed", exc_info=True)
                wait = RETRY_S
            if wait < 0:
                return
            self._wake.wait(min(wait, 30.0))


_numbers = ChannelNumbers()


def get_channel_numbers() -> ChannelNumbers:
    return _numbers


class OverlayNumbersSink(Sink):
    """A follow, a sub or a new title: read that number again soon."""

    name = "overlay_numbers"
    stage = STAGE_STATS

    WHAT = {
        "follow": ("followers",), "channel_update": ("title", "category"),
        **dict.fromkeys(("sub", "new_sub", "resub", "giftsub", "gift_sub", "gift", "subscription_end"), ("subs", "sub_points")),
    }

    def accepts(self, ev: Event) -> bool:
        return ev.kind in self.WHAT

    def receives_blocked(self, ev: Event) -> bool:
        return True

    def deliver(self, ev: Event, payload: Any) -> None:
        get_channel_numbers().hurry(*self.WHAT[ev.kind])


# ----- variables ---------------------------------------------------------------------------

_shown: Set[str] = set()
_shown_lock = HubSafeLock()


def variables(data: Any) -> Dict[str, Any]:
    """The values an overlay asks for (``names``): {"values": {name: value}}. May read the database."""
    from .global_variables import clean_name, get_global_variables

    names = data.get("names") if isinstance(data, dict) else None
    asked = [clean_name(n) for n in names[:MAX_NAMES]] if isinstance(names, list) else []
    asked = [n for n in asked if n]
    with _shown_lock:
        for name in asked:
            if len(_shown) < 1000:
                _shown.add(name)
    known = get_global_variables().all() if asked else {}
    return {"values": {n: known.get(n) for n in asked}}


def variable_changed(name: str, value: Any, deleted: bool = False) -> None:
    """Called by ``global_variables`` for every change."""
    with _shown_lock:
        if name not in _shown:
            return
    send_to_overlays("overlay_variable", {"name": name, "value": None if deleted else value})


# ----- for the editor ----------------------------------------------------------------------


def about() -> Dict[str, Any]:
    """What the rule window needs to offer choices and say what is missing. Blocking."""
    from . import statistics_services
    from .global_variables import get_global_variables

    out: Dict[str, Any] = {"accounts": [], "obs": {"enabled": False, "connected": False, "scenes": [], "inputs": []},
                           "variables": [], "offers": {k: list(v) for k, v in OFFERS.items()}}
    try:
        have = statistics_services.connected()
        out["accounts"] = [p for p in statistics_services.CHAT if p in have]
    except Exception:
        logger.debug("The connected accounts could not be read", exc_info=True)
    try:
        from .obs_service import obs_service

        snap = obs_service.get_connector_snapshot()
        out["obs"] = {"enabled": bool(obs_service.is_enabled()), "connected": bool(obs_service.is_connected()),
                      "scenes": snap["scene_names"], "inputs": snap["input_names"]}
    except Exception:
        logger.debug("OBS could not be read", exc_info=True)
    try:
        out["variables"] = [{"name": n, "value": v} for n, v in get_global_variables().all().items()]
    except Exception:
        logger.debug("The variables could not be read", exc_info=True)
    return out
