#!/usr/bin/env python3
"""
MIT License

Copyright (c) 2024-2026 Mycelian

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
"""

# Server-side alert queue playback handshake (holders vs spectators).

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from typing import Any, Iterable, Optional, Sequence
from urllib.parse import unquote

from .hub_safe_lock import HubSafeLock

logger = logging.getLogger(__name__)

REGISTRATION_WINDOW_SEC = 1.5
HEARTBEAT_SILENCE_SEC = 3.0
ABSOLUTE_CAP_SEC = 600.0
NO_ACK_GRACE_SEC = 1.0
# How long a playing alert waits for its overlay to come back after a refresh in OBS.
RETURN_GRACE_SEC = 5.0
# An overlay that keeps reloading gets the interrupted alert this many times at most.
MAX_RESENDS = 3
DEFAULT_DURATION_SEC = 5.0
DEFAULT_DELAY_BETWEEN_SEC = 0.5
ALERTS_ROUTE = "alerts"


def normalize_holder_route(value: Any) -> str:
    """Lowercase alnum-only key for comparing overlay routes to queue_holders."""
    return "".join(c for c in str(value or "").strip().lower() if c.isalnum())


def holder_route_allowed(route: Any, holders: Iterable[Any]) -> bool:
    """True if *route* is in the allow-list (exact or alnum-normalized)."""
    raw = unquote(str(route or "").strip()).lstrip("/")
    if not raw:
        return False
    holder_list = [str(h).strip().lstrip("/") for h in holders if str(h).strip()]
    if raw in holder_list:
        return True
    norm = normalize_holder_route(raw)
    if not norm:
        return False
    return any(normalize_holder_route(h) == norm for h in holder_list)


def coerce_duration_seconds(value: Any, default: float = DEFAULT_DURATION_SEC) -> float:
    try:
        duration = float(value)
    except (TypeError, ValueError):
        return default
    if duration <= 0:
        return default
    return duration


def queue_holder_routes_for_alert(alert: Any) -> list[str]:
    """Routes allowed to join the handshake for this queued alert."""
    holders = [ALERTS_ROUTE]
    if isinstance(alert, dict):
        hold_only = bool(alert.get("hold_queue_only"))
        route = str(alert.get("tied_template") or "").strip()
    else:
        hold_only = bool(getattr(alert, "hold_queue_only", False))
        route = str(getattr(alert, "tied_template", "") or "").strip()
    # A tied template overlay shows the alert, so it holds the queue alongside /alerts.
    if hold_only and route and route not in holders:
        holders.append(route)
    return holders


def delay_between_alerts_seconds() -> float:
    try:
        from .template_config_parser import delay_between_alerts_seconds as _delay

        return _delay()
    except Exception:
        return DEFAULT_DELAY_BETWEEN_SEC


@dataclass
class _AwayPage:
    """A holder route whose last page went away while the alert was playing."""

    until: float
    resend: bool  # False when the alert was over, so only the next one needs the page


@dataclass
class AlertPlaybackSession:
    """One queued next_alert handshake."""

    seq: int
    holders: tuple[str, ...]
    duration_sec: float
    delay_between_sec: float
    started_at: float
    registration_deadline: float
    required_sids: set[str] = field(default_factory=set)
    completed_sids: set[str] = field(default_factory=set)
    last_progress_at: dict[str, float] = field(default_factory=dict)
    finished: bool = False
    finish_reason: str = ""
    payload: Any = None  # what next_alert sent, for a page that comes back
    resends: int = 0
    sid_routes: dict[str, str] = field(default_factory=dict)
    play_started: dict[str, float] = field(default_factory=dict)
    away: dict[str, _AwayPage] = field(default_factory=dict)
    _lock: HubSafeLock = field(default_factory=HubSafeLock, repr=False)

    def _mark_finished_unlocked(self, reason: str) -> bool:
        if self.finished:
            return False
        self.finished = True
        self.finish_reason = reason
        logger.debug(
            "Alert playback session seq=%s finished (%s) required=%s completed=%s",
            self.seq,
            reason,
            sorted(self.required_sids),
            sorted(self.completed_sids),
        )
        return True

    def _drop_silent_unlocked(self, now: float) -> None:
        cutoff = now - HEARTBEAT_SILENCE_SEC
        for sid in list(self.required_sids):
            if sid in self.completed_sids:
                continue
            last = self.last_progress_at.get(sid)
            if last is None:
                last = self.started_at
            if last <= cutoff:
                logger.debug(
                    "Alert playback seq=%s dropping silent holder sid=%s",
                    self.seq,
                    sid,
                )
                self.completed_sids.add(sid)

    @staticmethod
    def _route_key(route: Any) -> str:
        raw = unquote(str(route or "").strip()).lstrip("/")
        return normalize_holder_route(raw) or raw

    def _register_unlocked(self, sid: str, route: Any, now: float) -> None:
        """*sid* shows this alert: its route is no longer awaited."""
        key = self._route_key(route)
        self.required_sids.add(sid)
        self.last_progress_at[sid] = now
        self.sid_routes[sid] = key
        self.play_started.setdefault(key, now)
        self.away.pop(key, None)

    def _tied_routes_unlocked(self) -> set[str]:
        return {self._route_key(h) for h in self.holders} - {ALERTS_ROUTE}

    def _awaited_unlocked(self, now: float) -> bool:
        """True while a page that should hold this alert may still turn up. Always bounded."""
        for key in [k for k, page in self.away.items() if now >= page.until]:
            del self.away[key]
        if self.away:
            return True
        if now >= self.registration_deadline:
            return False
        return bool(self._tied_routes_unlocked() - set(self.sid_routes.values()))

    def _maybe_finish_unlocked(self, now: float) -> bool:
        if self.finished:
            return False
        self._drop_silent_unlocked(now)
        pending = self.required_sids - self.completed_sids
        if self.required_sids and not pending and not self._awaited_unlocked(now):
            return self._mark_finished_unlocked("all_holders_done")
        if (now - self.started_at) >= ABSOLUTE_CAP_SEC:
            return self._mark_finished_unlocked("absolute_timeout")
        if now >= self.registration_deadline and not self.required_sids:
            fallback_at = (
                self.started_at
                + max(0.0, self.duration_sec)
                + max(0.0, self.delay_between_sec)
                + NO_ACK_GRACE_SEC
            )
            if now >= fallback_at:
                return self._mark_finished_unlocked("no_ack_fallback")
        return False

    def tick(self, now: Optional[float] = None) -> bool:
        """Drop silent holders and apply fallbacks. True if newly finished."""
        if now is None:
            now = time.monotonic()
        with self._lock:
            return self._maybe_finish_unlocked(now)

    def force_finish(self, reason: str) -> bool:
        with self._lock:
            return self._mark_finished_unlocked(reason)

    def _route_allowed(self, route: Any) -> bool:
        return holder_route_allowed(route, self.holders)

    def note_playing(
        self,
        sid: str,
        route: Any,
        *,
        is_preview: bool = False,
        now: Optional[float] = None,
    ) -> bool:
        """Register a live holder. Returns True if this sid is now required."""
        if now is None:
            now = time.monotonic()
        if is_preview or self.finished or not sid:
            return False
        if not self._route_allowed(route):
            logger.debug(
                "alert_playing ignored (spectator route=%s seq=%s sid=%s)",
                route,
                self.seq,
                sid,
            )
            return False
        with self._lock:
            if self.finished:
                return False
            self._register_unlocked(sid, route, now)
            logger.debug(
                "alert_playing accepted seq=%s sid=%s route=%s",
                self.seq,
                sid,
                route,
            )
            return True

    def note_progress(
        self,
        sid: str,
        route: Any = None,
        *,
        is_preview: bool = False,
        now: Optional[float] = None,
    ) -> bool:
        """A page is still showing the alert.

        A page that lost its connection for a moment keeps playing and comes back with a new
        sid; its *route* lets it hold the queue again.
        """
        if now is None:
            now = time.monotonic()
        if is_preview or self.finished or not sid:
            return False
        adopt = bool(route) and self._route_allowed(route)
        with self._lock:
            if self.finished:
                return False
            if sid not in self.required_sids:
                if not adopt:
                    return False
                self._register_unlocked(sid, route, now)
            self.last_progress_at[sid] = now
            return True

    def note_complete(
        self,
        sid: str,
        route: Any,
        *,
        is_preview: bool = False,
        now: Optional[float] = None,
    ) -> tuple[bool, bool]:
        """Return (accepted, newly_finished).

        Allowed holders may complete without a prior playing ack (skip / legacy
        templates). Spectators are rejected.
        """
        if now is None:
            now = time.monotonic()
        if is_preview or not sid:
            return False, False
        if not self._route_allowed(route):
            logger.debug(
                "alert_complete ignored (spectator route=%s seq=%s sid=%s)",
                route,
                self.seq,
                sid,
            )
            return False, False
        with self._lock:
            if self.finished:
                return False, False
            self._register_unlocked(sid, route, now)
            self.completed_sids.add(sid)
            newly = self._maybe_finish_unlocked(now)
            logger.debug(
                "alert_complete accepted seq=%s sid=%s route=%s newly_finished=%s",
                self.seq,
                sid,
                route,
                newly,
            )
            return True, newly

    def note_disconnect(self, sid: str, now: Optional[float] = None) -> bool:
        if now is None:
            now = time.monotonic()
        if not sid:
            return False
        with self._lock:
            if self.finished:
                return False
            if sid not in self.required_sids:
                return False
            if sid not in self.completed_sids:
                self.completed_sids.add(sid)
                self._note_away_unlocked(sid, now)
            return self._maybe_finish_unlocked(now)

    def _note_away_unlocked(self, sid: str, now: float) -> None:
        """The page behind *sid* is gone: wait for it when no other copy shows the alert."""
        key = self.sid_routes.get(sid)
        if not key:
            return
        pending = self.required_sids - self.completed_sids
        if any(self.sid_routes.get(other) == key for other in pending):
            return
        shown_for = now - self.play_started.pop(key, self.started_at)
        # The main overlay only holds the queue while a tied overlay shows the alert.
        only_holds = key == ALERTS_ROUTE and bool(self._tied_routes_unlocked() & set(self.sid_routes.values()))
        self.away[key] = _AwayPage(
            until=now + RETURN_GRACE_SEC,
            resend=not only_holds and shown_for < self.duration_sec,
        )
        logger.debug("Alert playback seq=%s waits for '%s' to come back", self.seq, key)

    def note_returned(self, sid: str, route: Any, now: Optional[float] = None) -> tuple[Any, bool]:
        """A page (re)connected. Returns (payload to send it again or None, newly_finished).

        Only a page whose route is awaited gets the alert again: never while another copy
        still shows it, and not when this page kept playing and already said so.
        """
        if now is None:
            now = time.monotonic()
        if self.finished or not sid or not self._route_allowed(route):
            return None, False
        key = self._route_key(route)
        with self._lock:
            page = self.away.get(key)
            if self.finished or page is None or sid in self.required_sids:
                return None, False
            if page.resend and self.payload is not None and self.resends < MAX_RESENDS:
                self.resends += 1
                page.until = now + RETURN_GRACE_SEC  # until it reports alert_playing
                return self.payload, False
            del self.away[key]
            return None, self._maybe_finish_unlocked(now)


_session_lock = HubSafeLock()
_current_session: Optional[AlertPlaybackSession] = None


def begin_session(
    seq: int,
    holders: Sequence[str],
    duration_sec: float,
    delay_between_sec: float = DEFAULT_DELAY_BETWEEN_SEC,
    *,
    now: Optional[float] = None,
) -> AlertPlaybackSession:
    """Start a new handshake; any unfinished session is superseded."""
    global _current_session
    if now is None:
        now = time.monotonic()
    cleaned = tuple(
        dict.fromkeys(str(h).strip() for h in holders if str(h).strip())
    )
    if not cleaned:
        cleaned = (ALERTS_ROUTE,)
    session = AlertPlaybackSession(
        seq=int(seq),
        holders=cleaned,
        duration_sec=coerce_duration_seconds(duration_sec),
        delay_between_sec=max(0.0, float(delay_between_sec or 0.0)),
        started_at=now,
        registration_deadline=now + REGISTRATION_WINDOW_SEC,
    )
    with _session_lock:
        previous = _current_session
        _current_session = session
    if previous is not None and not previous.finished:
        previous.force_finish("superseded")
    logger.debug(
        "Alert playback session started seq=%s holders=%s duration=%s",
        session.seq,
        session.holders,
        session.duration_sec,
    )
    return session


def get_session() -> Optional[AlertPlaybackSession]:
    with _session_lock:
        return _current_session


def keep_payload(alert_data: Any) -> None:
    """Remember what next_alert sent, so a refreshed overlay can get it again."""
    session = get_session()
    if session is not None and isinstance(alert_data, dict) and alert_data.get("queue_seq") == session.seq:
        session.payload = alert_data


def abort_session(reason: str = "abort") -> bool:
    """Force-finish the current session. True if a session was open."""
    session = get_session()
    if session is None:
        return False
    return session.force_finish(reason)


def reset_session_for_tests() -> None:
    global _current_session
    with _session_lock:
        _current_session = None
