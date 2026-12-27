# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""A live speedrun from LiveSplit, read over its TCP server.

In LiveSplit the user starts the server (right click → Control → Start TCP Server; it can also
start by itself). The server only answers questions, so a worker asks a few times a second for the
phase, the split and the time, and works out what happened. It never sends a command that changes
anything in LiveSplit.

The server gives split names but no per-split times to compare with. Those come from the split
file LiveSplit has open, when it runs on this computer (``getsplitspath``); the file is only ever
read, through ``speedrun.read_shared``.

Changes go to overlays (``livesplit_update`` with the whole run, ``livesplit_event`` for one
change) and to connectors (``speedrun_*``). Settings live in the database at ``LiveSplit/settings``.
"""

from __future__ import annotations

import logging
import os
import socket
import threading
import time
from dataclasses import asdict, dataclass, field, fields
from typing import Any, Callable, Dict, List, Optional, Tuple

from .game_tracker.speedrun import (LSS_EXTENSIONS, LssError, Segment, format_time, parse_segments, parse_timespan,
                                    read_shared, split_name)
from .hub_safe_lock import HubSafeLock, HubSafeRLock
from .reconnect import Backoff, StopSignal

logger = logging.getLogger(__name__)

DB_PATH = "LiveSplit/settings"
DEFAULT_PORT = 16834
CONNECT_TIMEOUT_S = 3.0
REPLY_TIMEOUT_S = 3.0
POLL_RUNNING_S = 0.1
POLL_IDLE_S = 0.5
RESTART_WAIT_S = 0.3  # saving settings must not hold up the window; an old connection ends by itself
RESYNC_S = 5.0  # overlays count the time themselves; this corrects them now and then
INFO_EVERY_S = 5.0  # between runs: did another split file get opened?
MAX_SPLITS = 500
MAX_LINE = 64 * 1024
_LOCAL_HOSTS = ("127.0.0.1", "localhost", "::1")

NOT_RUNNING, RUNNING, PAUSED, ENDED = "NotRunning", "Running", "Paused", "Ended"
PHASES = (NOT_RUNNING, RUNNING, PAUSED, ENDED)


class LiveSplitError(Exception):
    """LiveSplit gave no usable answer."""


@dataclass
class LiveSplitSettings:
    enabled: bool = False
    host: str = "127.0.0.1"
    port: int = DEFAULT_PORT


class LiveSplitClient:
    """Questions and answers over one connection. ``ping`` marks where an answer ends, because the
    server says nothing at all to a command it doesn't know or has an empty answer for."""

    def __init__(self, host: str, port: int):
        self._sock = socket.create_connection((host, port), timeout=CONNECT_TIMEOUT_S)
        self._sock.settimeout(REPLY_TIMEOUT_S)
        self._buffer = b""

    def close(self) -> None:
        try:
            self._sock.close()
        except OSError:
            pass

    def _line(self) -> str:
        while b"\n" not in self._buffer:
            if len(self._buffer) > MAX_LINE:
                raise LiveSplitError("LiveSplit sent an answer that is far too long")
            try:
                data = self._sock.recv(65536)
            except socket.timeout:
                raise LiveSplitError("LiveSplit doesn't answer. Update it to the newest version") from None
            if not data:
                raise ConnectionError("LiveSplit closed the connection")
            self._buffer += data
        line, _, self._buffer = self._buffer.partition(b"\n")
        return line.decode("utf-8", "replace").rstrip("\r")

    def ask(self, *commands: str) -> List[str]:
        """The answers, in order ("" for a command that got none)."""
        self._sock.sendall("".join(f"{c}\nping\n" for c in commands).encode("utf-8"))
        out = []
        for _ in commands:
            answer = ""
            while True:
                line = self._line()
                if line == "pong":
                    break
                answer = line
            out.append("" if answer == "-" else answer)
        return out


@dataclass
class Split:
    name: str = ""
    pb_ms: Optional[int] = None  # when the personal best reached this split
    best_ms: Optional[int] = None  # best segment
    time_ms: Optional[int] = None  # this run
    delta_ms: Optional[int] = None
    gold: bool = False


@dataclass
class RunState:
    phase: str = NOT_RUNNING
    index: int = -1
    time_ms: int = 0
    game: str = ""
    category: str = ""
    attempts: int = 0
    timing: str = "real"  # real | game
    splits: List[Split] = field(default_factory=list)

    def reset(self) -> None:
        self.index = -1
        for s in self.splits:
            s.time_ms, s.delta_ms, s.gold = None, None, False


def segment_ms(splits: List[Split], i: int) -> Optional[int]:
    """How long split ``i`` took in this run (None after a skipped split)."""
    if not 0 <= i < len(splits) or splits[i].time_ms is None:
        return None
    if i == 0:
        return splits[0].time_ms
    before = splits[i - 1].time_ms
    return None if before is None else splits[i].time_ms - before


def _index(text: str) -> int:
    try:
        return int(text)
    except ValueError:
        return -1


def _seconds(ms: Optional[int]) -> Any:
    return "" if ms is None else round(ms / 1000, 3)


def delta_text(ms: Optional[int]) -> str:
    """"+1.23" behind, "-0.45" ahead ("" when unknown)."""
    return "" if ms is None else ("-" if ms < 0 else "+") + format_time(abs(ms))


class RunTracker:
    """Turns LiveSplit's answers into a :class:`RunState` and the list of what happened."""

    def __init__(self) -> None:
        self.run = RunState()
        self._golds: Dict[str, int] = {}  # best segments beaten since the split file was last read
        self._undo: Dict[int, Tuple[Optional[int], Optional[int]]] = {}  # split -> its gold and best segment before this run's
        self._live_pb: Optional[int] = None  # the record as LiveSplit has it now; the file only gets it when saved
        self._pb_ms: Optional[int] = None  # the record this run is up against
        self._pb_known = False  # whether there is a record at all could be read
        self._next_pb: Optional[int] = None  # the record as last read; a run keeps the one it started with
        self._next_known = False
        self._known = False

    def load(self, info: Dict[str, Any], segments: Optional[List[Segment]]) -> None:
        """New names and times to compare with (another split file, or the same one saved again)."""
        old = self.run
        run = RunState(phase=old.phase, game=info["game"], category=info["category"], attempts=info["attempts"],
                       timing=info["timing"], time_ms=old.time_ms, index=old.index)
        other = (old.game, old.category) != (run.game, run.category) or [s.name for s in old.splits] != info["names"]
        if other:
            self._golds, self._undo = {}, {}
        if other or old.timing != run.timing:
            self._live_pb = None
        if "pb_ms" in info:
            self._live_pb = info["pb_ms"]
        use = segments if segments and len(segments) == len(info["names"]) else [Segment() for _ in info["names"]]
        for i, (name, seg) in enumerate(zip(info["names"], use)):
            game = run.timing == "game"
            best = seg.best_game_ms if game else seg.best_real_ms
            beaten = self._golds.get(f"{run.timing}:{i}")
            if beaten is not None and (best is None or beaten < best):
                best = beaten
            split = Split(name=name, pb_ms=seg.pb_game_ms if game else seg.pb_real_ms, best_ms=best)
            if i < len(old.splits) and old.splits[i].name == name:
                split.time_ms, split.delta_ms, split.gold = old.splits[i].time_ms, old.splits[i].delta_ms, old.splits[i].gold
            run.splits.append(split)
        if use is segments:
            self._next_pb, self._next_known = (run.splits[-1].pb_ms if run.splits else None), True
        elif "pb_ms" in info:
            # No split file on this computer: LiveSplit still tells the record's final time.
            self._next_pb, self._next_known = info["pb_ms"], True
        if self._live_pb is not None:
            self._next_pb, self._next_known = self._live_pb, True
            if run.splits:
                run.splits[-1].pb_ms = self._live_pb
        elif run.splits and run.splits[-1].pb_ms is None:
            run.splits[-1].pb_ms = self._next_pb
        self.run = run

    def _split_done(self, i: int, time_ms: Optional[int], delta_ms: Optional[int]) -> List[str]:
        s = self.run.splits[i]
        s.time_ms = time_ms
        if time_ms is None:
            delta_ms = None  # skipped: LiveSplit then answers with the split before it
        s.delta_ms = delta_ms if delta_ms is not None else (time_ms - s.pb_ms if None not in (time_ms, s.pb_ms) else None)
        took = segment_ms(self.run.splits, i)
        s.gold = took is not None and s.best_ms is not None and took < s.best_ms
        if s.gold:
            key = f"{self.run.timing}:{i}"
            self._undo[i] = (self._golds.get(key), s.best_ms)
            self._golds[key] = took
        return ["split", "gold"] if s.gold else ["split"]

    def _undo_split(self, i: int) -> None:
        s = self.run.splits[i]
        s.time_ms, s.delta_ms, s.gold = None, None, False
        if i in self._undo:  # its gold didn't count
            gold, s.best_ms = self._undo.pop(i)
            key = f"{self.run.timing}:{i}"
            if gold is None:
                self._golds.pop(key, None)
            else:
                self._golds[key] = gold

    def update(self, phase: str, index: int, time_ms: Optional[int], last_split_ms: Optional[int],
               delta_ms: Optional[int]) -> List[Dict[str, Any]]:
        """One poll. Returns the changes as ``{"kind", "index"}``, oldest first."""
        run = self.run
        before_phase, before = run.phase, run.index
        run.phase = phase
        if time_ms is not None:
            run.time_ms = time_ms
        first_look, self._known = not self._known, True
        out: List[Dict[str, Any]] = []
        if phase == NOT_RUNNING:
            if before_phase != NOT_RUNNING:
                run.reset()
                run.time_ms = time_ms or 0
                if not first_look:
                    out.append({"kind": "reset", "index": before, "finished": before_phase == ENDED})
            run.index = -1
            return out
        # Reset and started again between two polls: the split went back to the first one with less time on it.
        if before_phase == NOT_RUNNING or (before_phase == ENDED and phase != ENDED and index == 0):
            run.reset()
            self._undo = {}
            self._pb_ms, self._pb_known = self._next_pb, self._next_known
            before = 0
            if not first_look:
                run.attempts += 1
                out.append({"kind": "started", "index": 0})
        run.index = index
        if index < before:  # an undone split
            for i in range(max(0, index), len(run.splits)):
                self._undo_split(i)
        elif index > before:
            last = min(index, len(run.splits)) - 1
            for i in range(before, last):  # split faster than we looked, or skipped: no time for these
                run.splits[i].time_ms = None
            if last >= before:
                kinds = self._split_done(last, last_split_ms, delta_ms)
                # Joining a run that is already under way, or a skipped split: nothing to celebrate.
                if not first_look and last_split_ms is not None:
                    out.extend({"kind": k, "index": last} for k in kinds)
        if phase == ENDED and before_phase != ENDED and not first_look:
            final = run.splits[-1].time_ms if run.splits else run.time_ms
            pb = final is not None and self._pb_known and (self._pb_ms is None or final < self._pb_ms)
            out.append({"kind": "finished", "index": len(run.splits) - 1, "pb": pb})
            if pb:
                out.append({"kind": "pb", "index": len(run.splits) - 1, "pb": True})
        return out

    def event_fields(self, change: Dict[str, Any]) -> Dict[str, Any]:
        """Flat fields of one change for connectors and overlay rules."""
        run, i = self.run, change["index"]
        s = run.splits[i] if 0 <= i < len(run.splits) else Split()
        kind = change["kind"]
        about_split = kind in ("split", "gold")
        pb = run.splits[-1].pb_ms if run.splits else None
        return {
            "kind": kind, "username": "", "game": run.game, "category": run.category, "attempts": run.attempts,
            "split_name": s.name if about_split or kind == "reset" else "",
            "split_number": i + 1 if about_split or (kind == "reset" and 0 <= i < len(run.splits)) else "", "split_count": len(run.splits),
            "time": format_time(s.time_ms if about_split or kind in ("finished", "pb") else 0 if kind == "started" else None),
            "time_seconds": _seconds(s.time_ms if about_split or kind in ("finished", "pb") else None),
            "delta": delta_text(s.delta_ms) if kind != "started" and kind != "reset" else "",
            "delta_seconds": _seconds(s.delta_ms) if kind != "started" and kind != "reset" else "",
            "ahead": kind not in ("started", "reset") and s.delta_ms is not None and s.delta_ms < 0,
            "segment_time": format_time(segment_ms(run.splits, i)) if about_split else "",
            "gold": about_split and s.gold,
            "personal_best": bool(change.get("pb")), "best_time": format_time(pb),
            "finished": bool(change.get("finished")) or kind in ("finished", "pb"),
        }


class LiveSplitService:
    def __init__(self, client_factory: Callable[[str, int], Any] = LiveSplitClient) -> None:
        self._client_factory = client_factory
        self._lock = HubSafeRLock()
        self.settings = LiveSplitSettings()
        self._loaded = False
        self._stop = StopSignal()
        self._thread: Optional[threading.Thread] = None
        self._client: Any = None
        self.tracker = RunTracker()
        self.status = "off"  # off | connecting | connected | error
        self.status_detail = ""
        self.compares = False  # the split file could be read
        self._sent_at = 0.0
        self._time_at = 0.0  # when the timer last read time_ms

    # -- settings -----------------------------------------------------------------------

    def load(self) -> LiveSplitSettings:
        with self._lock:
            if self._loaded:
                return self.settings
            try:
                from . import database_manager

                data, found = database_manager.get_data_checked(DB_PATH)
            except Exception:
                logger.debug("LiveSplit settings load failed", exc_info=True)
                return self.settings
            self._loaded = True
            if found and isinstance(data, dict):
                known = {f.name for f in fields(LiveSplitSettings)}
                self.settings = LiveSplitSettings(**{k: v for k, v in data.items() if k in known})
            return self.settings

    def save_settings(self, settings: LiveSplitSettings) -> bool:
        settings.host = settings.host.strip() or "127.0.0.1"
        try:
            from . import database_manager

            ok = bool(database_manager.set_data(DB_PATH, asdict(settings)))
        except Exception:
            logger.warning("Couldn't save the LiveSplit settings", exc_info=True)
            ok = False
        if ok:
            with self._lock:
                self.settings, self._loaded = settings, True
            self.restart()
        return ok

    # -- lifecycle ------------------------------------------------------------------------

    def start(self) -> None:
        if not self.load().enabled:
            self._set_status("off", "")
            return
        if self._thread is not None and self._thread.is_alive() and not self._stop.is_set():
            return
        self._stop = StopSignal()
        self._thread = threading.Thread(target=self._run, name="LiveSplit", daemon=True)
        self._thread.start()

    def stop(self, join_timeout: float = 3.0) -> None:
        self._stop.set()
        client = self._client
        if client is not None:
            client.close()
        thread = self._thread
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=join_timeout)
        self._thread = None
        self._set_status("off", "")

    def restart(self) -> None:
        self.stop(join_timeout=RESTART_WAIT_S)
        self.start()

    def _set_status(self, status: str, detail: str) -> None:
        self.status, self.status_detail = status, detail

    # -- state ----------------------------------------------------------------------------

    def state(self) -> Dict[str, Any]:
        """The whole run for overlays. Times are milliseconds; ``time_ms`` is the timer at this moment."""
        run = self.tracker.run
        connected = self.status == "connected"
        now = run.time_ms
        if connected and run.phase == RUNNING:
            now += int((time.monotonic() - self._time_at) * 1000)
        done = [s for s in run.splits if s.time_ms is not None]
        return {
            "connected": connected, "phase": run.phase if connected else NOT_RUNNING, "running": connected and run.phase == RUNNING,
            "index": run.index, "time_ms": now, "game": run.game, "category": run.category, "attempts": run.attempts,
            "timing": run.timing, "splits": [asdict(s) for s in run.splits],
            "current_split": run.splits[run.index].name if 0 <= run.index < len(run.splits) else "",
            "delta": delta_text(done[-1].delta_ms) if done else "",
            "best_time": format_time(run.splits[-1].pb_ms) if run.splits else "",
            "progress": round(len(done) * 100 / len(run.splits)) if run.splits else 0,
        }

    # -- worker ---------------------------------------------------------------------------

    def _run(self) -> None:
        stop, backoff = self._stop, Backoff(1.0, 15.0)
        while not stop.is_set():
            settings = self.settings
            if self.status != "error":
                self._set_status("connecting", "Start the TCP server in LiveSplit")
            client = None
            try:
                client = self._client_factory(settings.host, int(settings.port))
                if stop.is_set():  # it took so long that the settings have changed since
                    break
                self._client = client
                client.ask("getcurrenttimerphase")
                backoff.connected()
                self._follow(client, stop)
            except LiveSplitError as e:
                if not stop.is_set():
                    self._set_status("error", f"{e}.")
            except OSError:
                if not stop.is_set():
                    self._set_status("connecting", "Start the TCP server in LiveSplit")
            except Exception:
                logger.warning("LiveSplit connection problem", exc_info=True)
                self._set_status("error", "Something went wrong. The details are in the log.")
            finally:
                if self._client is client:
                    self._client = None
                if client is not None:
                    client.close()
            if not stop.is_set():
                self._send_state()
                stop.wait(backoff.next())

    def _follow(self, client: Any, stop: StopSignal) -> None:
        self.tracker = RunTracker()
        self._read_info(client)
        info_at = time.monotonic()
        self._set_status("connected", "")
        first = True
        while not stop.is_set():
            changes = self._poll(client)
            now = time.monotonic()
            running = self.tracker.run.phase == RUNNING
            if changes and changes[-1]["kind"] in ("reset", "started") or (
                    not running and now - info_at >= INFO_EVERY_S):
                # Names and times only change between runs; a saved file has the new best segments.
                if self._read_info(client) and not changes:
                    changes = [{"kind": "changed", "index": -1}]
                info_at = time.monotonic()
            if first or changes or (running and now - self._sent_at >= RESYNC_S):
                self._send_state()
                first = False
            for change in changes:
                self._announce(change)
            stop.wait(POLL_RUNNING_S if running else POLL_IDLE_S)

    def _poll(self, client: Any) -> List[Dict[str, Any]]:
        phase, index, now, last, delta = client.ask("getcurrenttimerphase", "getsplitindex", "getcurrenttime",
                                                    "getlastsplittime", "getdelta")
        if phase not in PHASES:
            raise LiveSplitError("LiveSplit sent an answer Mycelian doesn't know")
        with self._lock:
            before = (self.tracker.run.phase, self.tracker.run.index)
            changes = self.tracker.update(phase, _index(index), parse_timespan(now), parse_timespan(last), parse_timespan(delta))
            self._time_at = time.monotonic()
            if not changes and (self.tracker.run.phase, self.tracker.run.index) != before:
                changes = [{"kind": "changed", "index": index}]  # paused, resumed, undone or skipped
        return changes

    def _read_info(self, client: Any) -> bool:
        """Names, category and the split file's times. True when something is different."""
        game, category, attempts, method, count, path = client.ask(
            "getgamename", "getcategoryname", "getattemptcount", "gettimingmethod", "getsplitcount", "getsplitspath")
        n = max(0, min(MAX_SPLITS, _index(count)))
        names = [split_name(x) for x in client.ask(*(f"getsplitname {i}" for i in range(n)))] if n else []
        info = {"game": game, "category": category, "attempts": max(0, _index(attempts)),
                "timing": "game" if method.lower().replace(" ", "") == "gametime" else "real", "names": names}
        if self.tracker.run.phase == NOT_RUNNING:
            info["pb_ms"] = parse_timespan(client.ask("getfinaltime Personal Best")[0])
        segments = self._segments(path)
        old = self.tracker.run
        with self._lock:
            before = (old.game, old.category, old.attempts, old.timing, [(s.name, s.pb_ms, s.best_ms) for s in old.splits])
            self.tracker.load(info, segments)
            new = self.tracker.run
            return before != (new.game, new.category, new.attempts, new.timing, [(s.name, s.pb_ms, s.best_ms) for s in new.splits])

    def _segments(self, path: str) -> Optional[List[Segment]]:
        """The open split file's times. Only a file on this computer can be read."""
        self.compares = False
        if self.settings.host.lower() not in _LOCAL_HOSTS or not path.lower().endswith(LSS_EXTENSIONS):
            return None
        if not os.path.isfile(path):
            return None
        try:
            segments = parse_segments(read_shared(path))
        except (OSError, LssError) as e:
            logger.debug("LiveSplit's split file couldn't be read: %s", e)
            return None
        self.compares = True
        return segments

    # -- output ---------------------------------------------------------------------------

    def _send_state(self) -> None:
        self._sent_at = time.monotonic()
        _emit_overlay("livesplit_update", self.state())

    def _announce(self, change: Dict[str, Any]) -> None:
        if change["kind"] == "changed":
            return
        event = self.tracker.event_fields(change)
        _emit_overlay("livesplit_event", event)
        from .connector_integration import emit_event

        emit_event("livesplit", f"speedrun_{change['kind']}", event)


def _emit_overlay(name: str, payload: Dict[str, Any]) -> None:
    try:
        from . import web_engine

        engine = web_engine.web_engine_instance
        if engine is not None:
            engine.safe_emit(name, payload)
    except Exception:
        logger.debug("%s emit failed", name, exc_info=True)


def overlay_model(name: str) -> Dict[str, Any]:
    """A Spore Studio model with one Splits block. The block follows the run without a rule."""
    from .spore_studio.kit_blocks import KIT_FIELDS

    props = {row[0]: row[2] for row in KIT_FIELDS["splits"]}
    look = {"color": "#ffffff", "font_family": "Arial", "font_size": 22, "background_color": "rgba(15,15,25,0.86)", "border_radius": 14}
    return {
        "template_name": name, "alert_system": "instant", "design": {"width": 440, "height": 540}, "duration_seconds": 5.0,
        "queued": False, "advanced_js": "", "streamdeck_options": {"description": "", "actions": {}}, "dynamic_controls": {"elements": []},
        "elements": [{
            "id": "splits", "type": "splits", "category": "Splits", "position": {"x": 10, "y": 10}, "size": {"w": 420, "h": 520},
            "props": {**look, **props}, "source_settings_expose": {key: True for key in (*look, *props)}, "bindings": [], "data_feed": [],
            "animations": {"anim_delay_ms": 0, "anim_easing": "ease-out", "anim_in": "none", "anim_in_ms": 300, "anim_out": "none", "anim_out_ms": 300},
        }],
    }


def create_overlay() -> Tuple[bool, str]:
    """Save a new Splits overlay. (True, its name) or (False, a readable error)."""
    try:
        from .spore_studio.save_pipeline import save_template
        from .twitch_goals import free_template_name

        name = free_template_name("speedrun_splits")
        save_template(overlay_model(name))
    except Exception as exc:
        logger.warning("Creating the Splits overlay failed: %s", exc)
        return False, str(exc) or type(exc).__name__
    return True, name


_instance: Optional[LiveSplitService] = None
_instance_lock = HubSafeLock()


def get_livesplit_service() -> LiveSplitService:
    global _instance
    with _instance_lock:
        if _instance is None:
            _instance = LiveSplitService()
        return _instance


def start_livesplit_service() -> None:
    get_livesplit_service().start()


def stop_livesplit_service(join_timeout: float = 3.0) -> None:
    if _instance is not None:
        _instance.stop(join_timeout=join_timeout)
