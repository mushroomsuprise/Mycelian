# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Remembers each stream: when it ran, where, title changes, viewers, clips and markers.

One stream can be live on several platforms; it starts with the first and ends with the last.
Going offline for less than :data:`RESUME_S` continues the same stream, so a connection drop
doesn't split it. The running stream is kept at ``Streams/Current`` and survives a restart;
finished ones go to ``Streams/History``.

Live events come from the event bus (:class:`StreamSessionSink`). While Twitch is connected it
is also asked once in a while, which covers starting Mycelian mid-stream and missed events.
"""

from __future__ import annotations

import copy
import logging
import threading
import time
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Optional, Tuple

from . import statistics_jobs
from .events.bus import STAGE_STATS, Sink
from .events.model import Event
from .hub_safe_lock import HubSafeRLock
from .saved_items import SavedItems

logger = logging.getLogger(__name__)

CURRENT_PATH = "Streams/Current"
HISTORY_PATH = "Streams/History"
PLATFORMS = ("twitch", "youtube", "kick")

RESUME_S = 600.0          # offline for less than this is the same stream
REPORT_AFTER_S = 60.0     # offline this long: the report is ready
MIN_STREAM_S = 300.0      # shorter ones are tests and aren't kept
TICK_S = 60.0
IDLE_POLL_S = 300.0       # how often Twitch is asked while no stream is running
SETTLE_S = 180.0          # after a restart, wait this long for a platform to say it is still live
SAMPLE_S = 300.0          # spacing of the viewer chart's points
SAVE_S = 300.0
MAX_HISTORY = 300
MAX_ITEMS = 200           # changes, clips and markers per stream
START_NEWS_S = 600.0      # a stream that began longer ago was already running: no "stream started"


def _clean_history(raw: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    try:
        started, ended = float(raw.get("started") or 0), float(raw.get("ended") or 0)
    except (TypeError, ValueError):
        return None
    if started <= 0 or ended <= started:
        return None
    out = {k: copy.deepcopy(v) for k, v in raw.items() if k != "live"}
    out.update(started=started, ended=ended,
               name=str(raw.get("name") or datetime.fromtimestamp(started).strftime("%Y-%m-%d %H:%M")))
    for key in ("platforms", "changes", "clips", "markers"):
        out[key] = list(out.get(key) or []) if isinstance(out.get(key) or [], list) else []
    for key in ("viewers", "totals"):
        out[key] = dict(out.get(key) or {}) if isinstance(out.get(key) or {}, dict) else {}
    return out


_history = SavedItems(HISTORY_PATH, _clean_history, limit=MAX_HISTORY)


def history() -> List[Dict[str, Any]]:
    """Finished streams, newest first."""
    return sorted(_history.all(), key=lambda s: s["started"], reverse=True)


def find(session_id: str) -> Optional[Dict[str, Any]]:
    return next((s for s in _history.all() if s["id"] == session_id), None)


def previous(session: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """The stream before *session*."""
    return next((s for s in history() if s["started"] < session["started"] and s["id"] != session.get("id")), None)


def delete(session_id: str) -> bool:
    return _history.delete(session_id)


def _store_history(session: Dict[str, Any]) -> bool:
    items = _history.all()
    if len(items) >= MAX_HISTORY and not any(i["id"] == session["id"] for i in items):
        _history.delete(min(items, key=lambda s: s["started"])["id"])
    return _history.save(session) is not None


def _iso(ts: float) -> str:
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _from_iso(text: Any) -> float:
    try:
        return datetime.fromisoformat(str(text or "").replace("Z", "+00:00")).timestamp()
    except ValueError:
        return 0.0


def _continued(older: Dict[str, Any], newer: Dict[str, Any]) -> Dict[str, Any]:
    """*newer* turned out to be the same stream as *older*: both as one, which keeps the older id."""
    out = {**copy.deepcopy(older), **{key: newer[key] for key in ("ended", "live", "last_seen", "reported")}}
    out["started"] = min(older["started"], newer["started"])
    out["platforms"] = list(dict.fromkeys([*older["platforms"], *newer["platforms"]]))
    for key, same in (("changes", ("title", "category")), ("categories", ("platform", "name"))):
        noted = list(out.get(key) or [])
        for item in newer.get(key) or []:
            # Said again after the restart, not changed.
            last = next((n for n in reversed(noted) if n.get("platform") == item.get("platform")), {})
            if any(last.get(k) != item.get(k) for k in same):
                noted.append(item)
            elif item.get("id") and not last.get("id"):
                last["id"] = item["id"]
        out[key] = noted[:MAX_ITEMS]
    known = {clip.get("id") for clip in out["clips"]}
    out["clips"] = [*out["clips"], *(clip for clip in newer["clips"] if clip["id"] not in known)][:MAX_ITEMS]
    out["markers"] = [*out["markers"], *newer["markers"]][:MAX_ITEMS]
    out["viewers"] = _viewers_together(out.get("viewers") or {}, newer["viewers"])
    others, more = out.get("other_viewers") or {}, newer.get("other_viewers") or {}
    if others or more:
        out["other_viewers"] = {p: _viewers_together(others.get(p) or {}, more.get(p) or {}) for p in [*others, *(p for p in more if p not in others)]}
    return out


def _viewers_together(older: Dict[str, Any], newer: Dict[str, Any]) -> Dict[str, Any]:
    if not older or not newer:
        return dict(older or newer)
    return {"peak": max(int(older.get("peak") or 0), int(newer.get("peak") or 0)),
            "sum": int(older.get("sum") or 0) + int(newer.get("sum") or 0),
            "n": int(older.get("n") or 0) + int(newer.get("n") or 0),
            "points": [*(older.get("points") or []), *(newer.get("points") or [])]}


class StreamSessions:
    def __init__(self, clock: Callable[[], float] = time.time) -> None:
        self._clock = clock
        self._lock = HubSafeRLock()
        self.current: Optional[Dict[str, Any]] = None
        self._loaded = False
        self._created = 0.0          # when the running stream was first heard of
        self._compared = 0.0         # the start time that was last compared with the kept streams
        self._dirty = False
        self._last_save = 0.0
        self._last_poll = 0.0
        self._hold_until = 0.0
        self._twitch_misses = 0
        self._to_keep: List[Tuple[Dict[str, Any], bool]] = []  # ended streams, and whether to announce them
        self.wake = threading.Event()
        # Called on the service thread with a finished stream when its report is ready.
        self.on_finished: List[Callable[[Dict[str, Any]], None]] = []
        # Called when a platform goes live or offline: {"platform", "live"}, and "first" (a new
        # stream began) or "last" (nothing is live any more) with its "seconds".
        self.on_live: List[Callable[[Dict[str, Any]], None]] = []
        self._maybe_new = ""         # a stream that looks new, until the running one was read
        # platform -> (when, viewers): the newest count, for overlays.
        self.viewers_now: Dict[str, Tuple[float, int]] = {}

    # ----- live state ---------------------------------------------------------------------

    def is_live(self) -> bool:
        with self._lock:
            return bool(self.current and self.current["live"])

    def snapshot(self) -> Optional[Dict[str, Any]]:
        with self._lock:
            return copy.deepcopy(self.current)

    def _changed(self) -> None:
        self._dirty = True
        self.wake.set()

    def _tell(self, change: Dict[str, Any]) -> None:
        for callback in list(self.on_live):
            try:
                callback(change)
            except Exception:
                logger.warning("Live change: a listener failed", exc_info=True)

    def platform_live(self, platform: str, started: float = 0.0, *, known: bool = False) -> None:
        """*started* is the platform's own start time when it is known. *known*: the stream was
        already running when Mycelian started."""
        if platform not in PLATFORMS:
            return
        with self._lock:
            before = self.current
            was_live = bool(before and platform in before["live"])
        self._platform_live(platform, started)
        if was_live:
            return
        with self._lock:
            cur, first = self.current, False
            if cur is not None and cur is not before and not known and self._clock() - cur["started"] < START_NEWS_S:
                if self._loaded:
                    first = True
                else:
                    self._maybe_new = platform  # it can turn out to be the one from before a restart
        self._tell({"platform": platform, "live": True, "first": first})

    def _settle_new(self) -> None:
        """The running stream was read, or can't be: what looked new is new."""
        with self._lock:
            platform, self._maybe_new = self._maybe_new, ""
            live = bool(self.current and self.current["live"])
        if platform and live:
            self._tell({"platform": platform, "live": True, "first": True, "again": True})

    def _platform_live(self, platform: str, started: float) -> None:
        with self._lock:
            now = self._clock()
            started = min(started, now) if started > 0 else now
            cur = self.current
            if cur is not None and cur["ended"]:
                # The platform's start time settles it even after a long time with the app closed.
                if now - cur["ended"] < RESUME_S or started < cur["ended"]:
                    cur["ended"] = 0.0
                else:
                    # The service thread wraps it up: that reads statistics and asks Twitch for clips.
                    self._to_keep.append((copy.deepcopy(cur), not cur.get("reported")))
                    cur = None
            if cur is None:
                statistics_jobs.run_soon("emote_lists")  # for emotes added since the last stream
                cur = self.current = {
                    "id": f"s{int(started)}", "started": started, "ended": 0.0, "live": [], "platforms": [],
                    "changes": [], "clips": [], "markers": [], "viewers": {}, "last_seen": now, "reported": False}
                self._created = now
                logger.info("Stream started on %s", platform)
            if platform not in cur["live"]:
                statistics_jobs.run_soon("channel", 30.0)
            cur["started"] = min(cur["started"], started)
            if platform not in cur["live"]:
                cur["live"].append(platform)
            if platform not in cur["platforms"]:
                cur["platforms"].append(platform)
            cur["last_seen"] = now
            if platform == "twitch":
                self._twitch_misses = 0
            self._changed()

    def platform_offline(self, platform: str) -> None:
        with self._lock:
            cur = self.current
            if cur is None or platform not in cur["live"]:
                return
            cur["live"].remove(platform)
            self.viewers_now.pop(platform, None)
            change = {"platform": platform, "live": False, "last": not cur["live"],
                      "seconds": self._clock() - cur["started"]}
            if not cur["live"]:
                cur["ended"] = cur["last_seen"] = self._clock()
                cur["reported"] = False
                logger.info("Stream ended")
            self._changed()
        self._tell(change)

    # ----- things that happen during a stream -----------------------------------------------

    def _add(self, key: str, item: Dict[str, Any]) -> None:
        with self._lock:
            cur = self.current
            if cur is None or cur["ended"] or len(cur[key]) >= MAX_ITEMS:
                return
            cur[key].append({"t": self._clock(), **item})
            self._changed()

    def note_category(self, platform: str, category_id: str, name: str) -> None:
        """What is streamed on a platform now. Twitch's events name it first, the ID follows with the next check."""
        with self._lock:
            cur = self.current
            if cur is None or cur["ended"] or not name:
                return
            noted = cur.setdefault("categories", [])
            last = next((c for c in reversed(noted) if c["platform"] == platform), None)
            if last is None or last["name"] != name:
                if len(noted) < MAX_ITEMS:
                    noted.append({"t": self._clock(), "platform": platform, "id": str(category_id or ""), "name": name})
                    self._changed()
            elif category_id and not last["id"]:
                last["id"] = str(category_id)
                self._dirty = True

    def note_channel(self, title: str, category: str, category_id: str = "") -> None:
        self.note_category("twitch", category_id, category)
        with self._lock:
            last = (self.current or {}).get("changes") or [{}]
            if (last[-1].get("title"), last[-1].get("category")) == (title, category) or not (title or category):
                return
        self._add("changes", {"title": title, "category": category})

    def note_clip(self, clip_id: str, url: str = "") -> None:
        self._add("clips", {"id": clip_id, "url": url or f"https://clips.twitch.tv/{clip_id}", "title": ""})

    def note_marker(self, position: int, text: str = "") -> None:
        self._add("markers", {"position": int(position), "text": text})

    def note_viewers(self, count: int, platform: str = "twitch") -> None:
        with self._lock:
            self.viewers_now[platform] = (self._clock(), count)
            cur = self.current
            if cur is None or cur["ended"]:
                return
            # The report's viewers are Twitch's; the others are only for the statistics.
            now, v = self._clock(), cur["viewers"]
            if platform != "twitch":
                v = cur.setdefault("other_viewers", {}).setdefault(platform, {})
            v["peak"] = max(int(v.get("peak") or 0), count)
            v["sum"] = int(v.get("sum") or 0) + count
            v["n"] = int(v.get("n") or 0) + 1
            points = v.setdefault("points", [])
            if not points or now - points[-1][0] >= SAMPLE_S:
                points.append([int(now), count])

    # ----- saving -------------------------------------------------------------------------

    def load(self) -> None:
        """Pick up the stream that was running when Mycelian last closed."""
        from . import database_manager

        with self._lock:
            if self._loaded:
                return
        data, ok = database_manager.get_data_checked(CURRENT_PATH)
        if ok:
            self._take_up(data)
        self._settle_new()

    def _take_up(self, data: Any) -> None:
        with self._lock:
            self._loaded = True
            if not isinstance(data, dict) or not data.get("started"):
                return
            cur = copy.deepcopy(data)
            for key in ("platforms", "changes", "clips", "markers"):
                cur[key] = list(cur.get(key) or [])
            cur["viewers"] = dict(cur.get("viewers") or {})
            if not cur.get("ended"):
                # Not known to be live any more, until a platform says so.
                cur["ended"] = float(cur.get("last_seen") or cur["started"])
                self._hold_until = self._clock() + SETTLE_S
            cur["live"] = []
            new = self.current
            if new is None:
                self.current = cur
                return
            # A platform said it is live before this was read. The same rule as in platform_live.
            if self._created - cur["ended"] < RESUME_S or new["started"] < cur["ended"]:
                self.current = _continued(cur, new)
                self._maybe_new = ""
            else:
                self._to_keep.append((cur, not cur.get("reported")))
            self._dirty = True

    def _continue_kept(self) -> None:
        """Go on with a stream that was kept as finished while nobody could say it was still live."""
        with self._lock:
            cur = self.current
            if cur is None or not cur["live"] or cur["started"] == self._compared:
                return
            started, session_id = cur["started"], cur["id"]
        kept = history()
        found = next((s for s in kept if s["id"] != session_id and s["ended"] > started), None)
        with self._lock:
            if self.current is not cur or cur["started"] != started:
                return
            if kept:  # an empty list may be one that couldn't be read
                self._compared = started
            if found is not None:
                self.current = _continued(found, cur)
                self._compared = self.current["started"]
                self._dirty = True

    def _persist(self, force: bool = False) -> None:
        from . import database_manager

        with self._lock:
            now = self._clock()
            if not self._loaded or not (self._dirty or force or (self.is_live() and now - self._last_save >= SAVE_S)):
                return
            if self.is_live():
                self.current["last_seen"] = now
            data = copy.deepcopy(self.current) or {}
            self._dirty = False
            self._last_save = now
        try:
            if not database_manager.set_data(CURRENT_PATH, data):
                raise OSError("not saved")
        except Exception:
            logger.debug("The running stream could not be saved", exc_info=True)
            self._dirty = True

    # ----- the end ------------------------------------------------------------------------

    def _finish(self, *, final: bool) -> None:
        """Keep the ended stream in the history; *final* also stops waiting for it to resume."""
        with self._lock:
            cur = self.current
            if cur is None or not cur["ended"]:
                return
            announce = not cur.get("reported")
            cur["reported"] = True
            done = copy.deepcopy(cur)
            if final:
                self.current = None
            self._dirty = True
        self._keep(done, announce)

    def _keep(self, done: Dict[str, Any], announce: bool) -> None:
        """Complete an ended stream and store it."""
        if done["ended"] - done["started"] < MIN_STREAM_S:
            return
        for key in ("live", "last_seen", "reported"):
            done.pop(key, None)
        saved = find(done["id"])
        done["totals"] = (saved or {}).get("totals") or {}
        self._complete(done)
        if not _store_history(done):
            logger.warning("The finished stream could not be saved")
        statistics_jobs.run_soon("streams")
        statistics_jobs.run_soon("channel")
        statistics_jobs.run_soon("clips", 120.0)  # Twitch lists the last ones a little later
        if announce:
            for callback in list(self.on_finished):
                try:
                    callback(copy.deepcopy(done))
                except Exception:
                    logger.warning("Stream finished: a listener failed", exc_info=True)

    def _complete(self, session: Dict[str, Any]) -> None:
        """Fill in what is only known afterwards: totals, and every clip and marker on Twitch."""
        from . import stream_report

        try:
            session["totals"] = stream_report.totals(session["started"], session["ended"])
        except Exception:
            logger.warning("The stream's totals could not be read", exc_info=True)
        if "twitch" in session["platforms"]:
            try:
                fetch_twitch_items(session)
            except Exception:
                logger.debug("Clips and markers could not be read from Twitch", exc_info=True)

    # ----- the service's tick ---------------------------------------------------------------

    def tick(self) -> None:
        self.load()
        while self._to_keep:
            self._keep(*self._to_keep.pop(0))
        now = self._clock()
        if now - self._last_poll >= (TICK_S - 5 if self.is_live() or now < self._hold_until else IDLE_POLL_S):
            self._last_poll = now
            self._poll_twitch()
        self._continue_kept()
        with self._lock:
            cur = self.current
            offline = now - cur["ended"] if cur is not None and cur["ended"] else 0.0
            reported = bool(cur and cur.get("reported"))
        if offline and now >= self._hold_until:
            if offline >= RESUME_S:
                self._finish(final=True)
            elif offline >= REPORT_AFTER_S and not reported:
                self._finish(final=False)
        self._persist()

    def _poll_twitch(self) -> None:
        from . import chatbot_lookups as cl

        try:
            rows = cl._rows(cl.run_blocking(
                lambda: cl._get("/streams", {"user_id": cl.broadcaster_id()}), 12.0)) if cl.broadcaster_id() else None
        except Exception:
            logger.debug("Twitch could not be asked about the stream", exc_info=True)
            return
        if rows is None:
            return
        if rows:
            row = rows[0]
            self.platform_live("twitch", _from_iso(row.get("started_at")))
            self.note_channel(str(row.get("title") or ""), str(row.get("game_name") or ""), str(row.get("game_id") or ""))
            self.note_viewers(int(row.get("viewer_count") or 0))
            return
        with self._lock:
            cur = self.current
            if cur is None or "twitch" not in cur["live"]:
                if cur is not None and cur["platforms"] == ["twitch"]:
                    self._hold_until = 0.0  # no other platform left to wait for
                return
            # Twitch's stream list runs a minute or two behind its own "live" event.
            self._twitch_misses += 1
            missed = self._twitch_misses
        if missed >= 4:
            self.platform_offline("twitch")

    def save_now(self) -> None:
        self._persist(force=self.current is not None)


def fetch_twitch_items(session: Dict[str, Any]) -> None:
    """Replace the noted clips and markers with Twitch's own lists, when it has them."""
    from . import chatbot_lookups as cl

    async def work() -> Tuple[Any, Any]:
        clips = await cl._get("/clips", {"broadcaster_id": cl.broadcaster_id(), "started_at": _iso(session["started"]),
                                         "ended_at": _iso(session["ended"] + 600), "first": "100"})
        try:
            markers = await cl._get("/streams/markers", {"user_id": cl.broadcaster_id(), "first": "100"})
        except cl.LookupFailure:
            markers = None  # no saved broadcast (VOD) to hold them
        return clips, markers

    clips, markers = cl.run_blocking(work, 20.0)
    found = {str(r.get("id")): r for r in cl._rows(clips)}
    items = []
    for noted in session["clips"]:
        row = found.pop(noted["id"], None)
        items.append({**noted, **_clip(row)} if row else noted)
    items += [{"id": key, **_clip(row)} for key, row in found.items()]
    session["clips"] = sorted(items, key=lambda c: c["t"])[:MAX_ITEMS]

    rows = [m for user in cl._rows(markers) for video in user.get("videos") or [] for m in video.get("markers") or []]
    rows = [m for m in rows if session["started"] - 60 <= _from_iso(m.get("created_at")) <= session["ended"] + 60]
    if rows:
        session["markers"] = sorted(({"t": _from_iso(m.get("created_at")), "position": int(m.get("position_seconds") or 0),
                                      "text": str(m.get("description") or "")} for m in rows), key=lambda m: m["t"])[:MAX_ITEMS]


def _clip(row: Dict[str, Any]) -> Dict[str, Any]:
    return {"t": _from_iso(row.get("created_at")), "url": str(row.get("url") or ""), "title": str(row.get("title") or ""),
            "by": str(row.get("creator_name") or ""), "views": int(row.get("view_count") or 0)}


# ----- event bus ---------------------------------------------------------------------------


class StreamSessionSink(Sink):
    """Live, offline and title events from every platform, read from their connector events.

    A new Twitch category also goes to the stream profiles, which can switch by category.
    """

    name = "stream_sessions"
    stage = STAGE_STATS

    def accepts(self, ev: Event) -> bool:
        return any(self._kind(e) for e in self._events(ev))

    def receives_blocked(self, ev: Event) -> bool:
        return True

    @staticmethod
    def _events(ev: Event) -> List[Dict[str, Any]]:
        payload = ev.payloads.get("connector")
        events = payload.get("events") if isinstance(payload, dict) else None
        return [e for e in events or [] if isinstance(e, dict)]

    @staticmethod
    def _kind(event: Dict[str, Any]) -> Tuple[str, str]:
        """(platform, "online" | "offline" | "channel"), or () for anything else."""
        name = str(event.get("event_type") or "")
        for platform in PLATFORMS:
            for state in ("online", "offline"):
                if name == f"{platform}_stream_{state}":
                    return platform, state
        return ("twitch", "channel") if name == "twitch_channel_update" else ()

    def deliver(self, ev: Event, payload: Any) -> None:
        sessions = get_stream_sessions()
        for event in self._events(ev):
            kind = self._kind(event)
            if not kind:
                continue
            platform, what = kind
            if what == "online":
                sessions.platform_live(platform)
            elif what == "offline":
                sessions.platform_offline(platform)
            else:
                sessions.note_channel(str(event.get("title") or ""), str(event.get("category") or ""))
                if event.get("category_changed"):
                    from .stream_profiles import category_changed

                    category_changed(str(event.get("category") or ""))


# ----- service ----------------------------------------------------------------------------

_sessions = StreamSessions()
_stop = threading.Event()
_thread: Optional[threading.Thread] = None


def get_stream_sessions() -> StreamSessions:
    return _sessions


def _loop() -> None:
    while not _stop.is_set():
        try:
            _sessions.wake.clear()
            _sessions.tick()
        except Exception:
            logger.warning("Stream tracking failed", exc_info=True)
        # Wakes early for a change, but a burst of changes is one save.
        if _sessions.wake.wait(TICK_S) and not _stop.is_set():
            _stop.wait(2.0)


def start_stream_sessions() -> None:
    global _thread
    if _thread is not None and _thread.is_alive():
        return
    from . import stream_report, stream_state

    if stream_report.announce not in _sessions.on_finished:
        _sessions.on_finished.append(stream_report.announce)
    if stream_state.live_changed not in _sessions.on_live:
        _sessions.on_live.append(stream_state.live_changed)
    _stop.clear()
    _thread = threading.Thread(target=_loop, name="StreamSessions", daemon=True)
    _thread.start()


def stop_stream_sessions() -> None:
    _stop.set()
    _sessions.wake.set()
    thread = _thread
    if thread is not None and thread.is_alive():
        thread.join(3.0)
    _sessions.save_now()
