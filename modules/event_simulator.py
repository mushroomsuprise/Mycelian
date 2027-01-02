# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Event simulator: plays a script of pretend events (raid, gift bomb, hype train...) on the overlays.

Overlays and configured alerts react like they do on stream, but nothing goes through the event
bus, so statistics, the activity feed, chat and connectors never hear about it.

Overlays that keep a score save it themselves. While a script runs those saves (and results they
send to statistics or connectors) are ignored, and
afterwards every open overlay is told to reload, which brings back the real numbers. A page that
saw pretend events stays ignored until it has reloaded, so its made-up score can't be saved late.
"""

from __future__ import annotations

import asyncio
import logging
import random
import threading
import time
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Dict, List, Optional, Tuple

from .hub_safe_lock import HubSafeLock
from .saved_items import SavedItems

logger = logging.getLogger(__name__)

Step = Dict[str, Any]
Script = Dict[str, Any]


class Kind:
    def __init__(self, label: str, icon: str, amount: str = "", default: float = 1, highest: float = 100_000,
                 message: bool = False, text: str = "") -> None:
        self.label = label
        self.icon = icon
        self.amount = amount  # what the number means; "" when the event has none
        self.default = default
        self.highest = highest
        self.message = message
        self.text = text or label  # how a step reads in a summary; {n} is the amount


KINDS: Dict[str, Kind] = {
    "follow": Kind("Follow", "favorite"),
    "sub": Kind("New sub", "star", message=True),
    "resub": Kind("Resub", "autorenew", "Months", 6, 999, True, "Resub, {n} months"),
    "giftsub": Kind("Gift subs", "card_giftcard", "How many", 5, 1000, text="{n} gift subs"),
    "bit": Kind("Bits", "diamond", "Bits", 100, message=True, text="{n} bits"),
    "donation": Kind("Donation", "payments", "Amount", 5, message=True, text="Donation of {n}"),
    "raid": Kind("Raid", "groups", "Raiders", 25, text="Raid with {n}"),
    "streak": Kind("Watch streak", "local_fire_department", "Streams in a row", 5, 9999, True, "Watch streak of {n}"),
    "hypetrain": Kind("Hype train", "train", "Level it reaches", 3, 20, text="Hype train to level {n}"),
    "chat": Kind("Chat messages", "chat", "How many", 5, 100, True, "{n} chat messages"),
}

# Made-up names. None of them match the "test user" names some overlays skip.
NAMES = ("MossyCap", "SporeSprout", "LilTruffle", "PuffballPete", "ChanterElla", "MorelSupport", "EnokiEcho", "ButtonBud")
CHAT_LINES = ("Hello chat!", "LET'S GO", "GG", "That was amazing", "Love this stream", "What a play!", "First time here, hi!", "LUL")
CHAT_COLORS = ("#1E90FF", "#FF69B4", "#9ACD32", "#FF7F50", "#8A2BE2", "#00B3A4")

SPEEDS = {0.5: "Half speed", 1.0: "Normal speed", 2.0: "2× faster", 5.0: "5× faster", 20.0: "All at once"}
MAX_STEPS = 50
MAX_WAIT_S = 600.0
RELOAD_WAIT_S = 15.0  # how long overlays get to reload before the user is told about the rest


def _number(value: Any, default: float, low: float, high: float) -> float:
    try:
        number = float(str(value).replace(",", ""))
    except (TypeError, ValueError):
        number = default
    if number != number:  # NaN
        number = default
    return min(high, max(low, number))


def clean_step(raw: Any) -> Optional[Step]:
    kind = KINDS.get(str((raw or {}).get("kind") or "")) if isinstance(raw, dict) else None
    if kind is None:
        return None
    amount = _number(raw.get("amount"), kind.default, 0.01 if raw["kind"] == "donation" else 1, kind.highest)
    return {
        "kind": raw["kind"],
        "amount": round(amount, 2) if raw["kind"] == "donation" else int(amount),
        "name": str(raw.get("name") or "").strip()[:40],
        "message": str(raw.get("message") or "").strip()[:500] if kind.message else "",
        "wait": round(_number(raw.get("wait"), 5.0, 0.0, MAX_WAIT_S), 1),
    }


def _clean(raw: Script) -> Optional[Script]:
    name = str(raw.get("name") or "").strip()[:60]
    steps = [s for s in map(clean_step, raw.get("steps") or []) if s][:MAX_STEPS]
    return {"name": name, "steps": steps} if name and steps else None


_store = SavedItems("Alerts/SimulatorScripts", _clean, limit=100)


def store() -> SavedItems:
    return _store


def _example(key: str, name: str, *steps: Tuple[str, float, float]) -> Script:
    return {"id": f"example:{key}", "name": name,
            "steps": [clean_step({"kind": k, "amount": n, "wait": w}) for k, n, w in steps]}


EXAMPLES: Tuple[Script, ...] = (
    _example("moment", "Big moment", ("raid", 50, 8), ("giftsub", 20, 6), ("hypetrain", 3, 0)),
    _example("everything", "One of everything", ("follow", 1, 6), ("sub", 1, 6), ("resub", 12, 6), ("giftsub", 5, 6),
             ("bit", 500, 6), ("donation", 10, 6), ("raid", 25, 6), ("streak", 5, 6), ("hypetrain", 2, 3), ("chat", 5, 0)),
    _example("busy", "Busy chat", ("chat", 15, 1), ("bit", 100, 2), ("chat", 20, 1), ("follow", 1, 2), ("chat", 15, 0)),
)


def step_text(step: Step) -> str:
    kind = KINDS[step["kind"]]
    text = kind.text.replace("{n}", f"{step['amount']:,.2f}".removesuffix(".00") if step["kind"] == "donation" else f"{step['amount']:,}")
    if step["amount"] == 1:
        text = {"giftsub": "1 gift sub", "resub": "Resub, 1 month", "bit": "1 bit", "chat": "1 chat message"}.get(step["kind"], text)
    return text


def summary(script: Script) -> str:
    return " → ".join(step_text(s) for s in script["steps"])


def why_not() -> str:
    """Why a script can't run now ("" when it can)."""
    from . import web_engine
    from .obs_service import obs_service
    from .stream_sessions import get_stream_sessions

    if web_engine.web_engine_instance is None:
        return "The overlay server isn't running."
    if get_stream_sessions().is_live():
        return "You're live. Viewers would see the pretend events, so the simulator waits until your stream ends."
    if obs_service.is_connected() and obs_service.get_connector_snapshot().get("stream_output_active"):
        return "OBS is streaming. Viewers would see the pretend events, so the simulator waits until it stops."
    return ""


class Simulator:
    """Runs one script at a time on its own thread."""

    def __init__(self) -> None:
        self._start_lock = HubSafeLock()
        self._halt = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._speed = 1.0
        # Read on the overlay server's thread: only whole-value swaps and single set operations.
        self._ignoring = False
        self._held: set = set()
        self.script: Optional[Script] = None
        self.step = -1
        self.phase = ""  # "" idle, "playing", "alerts" (waiting for them to finish), "reloading"
        self.notes: Dict[int, str] = {}  # step number -> why its alert didn't play
        self.ended = ""  # why it ended early

    # ----- saves from overlays --------------------------------------------------------

    def ignores_save(self, sid: str) -> bool:
        """True when what this overlay page saves, counts or reports must not leave the overlays."""
        if self._ignoring:
            self._held.add(sid)
            return True
        return sid in self._held

    def pretend_pages(self) -> Optional[set]:
        """The pages ignores_save is true for; None when that is every page."""
        return None if self._ignoring else set(self._held)

    def page_gone(self, sid: str) -> None:
        self._held.discard(sid)

    # ----- control ----------------------------------------------------------------------

    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start(self, script: Script, speed: float = 1.0) -> Tuple[bool, str]:
        script = _clean(script)
        if script is None:
            return False, "This script has no steps."
        with self._start_lock:
            if self.running:
                return False, "A script is already running."
            reason = why_not()
            if reason:
                return False, reason
            self._halt.clear()
            self.script, self.step, self.phase, self.notes, self.ended = script, -1, "playing", {}, ""
            self._speed = _number(speed, 1.0, 0.1, 100.0)
            self._ignoring = True
            self._thread = threading.Thread(target=self._run, name="EventSimulator", daemon=True)
            self._thread.start()
        return True, ""

    def stop(self, wait: float = 0.0) -> None:
        self._halt.set()
        thread = self._thread
        if wait and thread is not None and thread is not threading.current_thread():
            thread.join(wait)

    def _pause(self, seconds: float) -> bool:
        """Wait (at the chosen speed). False when the script was stopped."""
        end = time.monotonic() + seconds / self._speed
        while not self._halt.is_set():
            left = end - time.monotonic()
            if left <= 0:
                return True
            self._halt.wait(min(left, 1.0))
            self._check_live()
        return False

    def _check_live(self) -> None:
        if not self._halt.is_set():
            self.ended = why_not()
            if self.ended:
                self._halt.set()

    # ----- the run ----------------------------------------------------------------------

    def _run(self) -> None:
        try:
            for index, step in enumerate(self.script["steps"]):
                self._check_live()
                if self._halt.is_set():
                    break
                self.step = index
                try:
                    self.notes[index] = self._play(step)
                except Exception:
                    logger.warning("Simulated %s failed", step["kind"], exc_info=True)
                    self.notes[index] = "This step couldn't be played."
                last = index == len(self.script["steps"]) - 1
                if not last and not self._pause(step["wait"]):
                    break
            self.phase = "alerts"
            self._wait_for_alerts()
        finally:
            self.phase = "reloading"
            try:
                self._reload_overlays()
            except Exception:
                logger.warning("Overlays could not be reloaded after the simulation", exc_info=True)
            finally:
                self._ignoring = False
                self.phase = ""

    def _wait_for_alerts(self) -> None:
        from . import alert_processor, web_engine

        quiet = 0  # looked at twice: an alert is in neither place while it leaves the queue
        while quiet < 2 and not self._halt.is_set():
            quiet = 0 if alert_processor.simulated_alerts() else quiet + 1
            self._halt.wait(0.25)
            self._check_live()
        end = time.monotonic() + 10
        while self._halt.is_set() and alert_processor.simulated_alerts() and time.monotonic() < end:
            if alert_processor.drop_simulated_alerts():
                web_engine.skip_current_alert(source="event_simulator")
            time.sleep(0.25)

    def _reload_overlays(self) -> None:
        from . import web_engine

        engine = web_engine.web_engine_instance
        if engine is None:
            return
        pages = engine.open_overlay_pages()
        # Hold them first: a page may still save between now and its reload.
        self._held.update(sid for sid, page in pages.items() if page["reloads"])
        engine.reload_overlay_pages(f"simulation-{uuid.uuid4().hex[:8]}")
        self._ignoring = False
        end = time.monotonic() + RELOAD_WAIT_S

        def waiting() -> List[str]:
            return [sid for sid in list(self._held) if not pages.get(sid, {}).get("embed")]

        while waiting() and time.monotonic() < end:
            time.sleep(0.1)
        left = {pages[sid]["route"] if sid in pages else "overlays you made yourself" for sid in waiting()}
        if left:
            from .notification_engine import notify

            notify("Refresh these in OBS. Until then they show pretend numbers and can't save: " + ", ".join(sorted(left)),
                   type="warning", source="alerts", title="Some overlays didn't reload after the simulation")

    # ----- one step ---------------------------------------------------------------------

    def _play(self, step: Step) -> str:
        """Send one event. Returns why its alert doesn't play ("" when it does)."""
        name = step["name"] or random.choice(NAMES)
        if step["kind"] == "chat":
            return self._chat(step)
        if step["kind"] == "hypetrain":
            return self._hype_train(step, name)
        return self._alert(step, name)

    def _alert(self, step: Step, name: str) -> str:
        from .connector_actions import ActionType, create_action

        kind, amount = step["kind"], step["amount"]
        action = create_action(ActionType.TRIGGER_ALERT, "simulator", "Event simulator", alert_type=kind,
                               alert_id=f"simulated_{uuid.uuid4().hex}",
                               alert_data={"amount": amount, "username": name, "message": step["message"],
                                           **({"tier": 1} if kind in ("sub", "resub") else {})})
        action.is_test = action.is_simulation = True
        played = asyncio.run(action.execute({}, {"username": name, "message": step["message"]}))
        self._send(instant_payload(step, name, action.alert_id))
        if not played:
            return "No alert is set up for this. Overlays still got the event."
        return self._blocked_by_rules(action.queued_alert)

    @staticmethod
    def _blocked_by_rules(alert: Any) -> str:
        from . import alert_rules

        reason = alert_rules.filter_reason(alert)
        return f"The alert didn't play: {reason}. Overlays still got the event." if reason else ""

    @staticmethod
    def _send(payload: Dict[str, Any]) -> None:
        from . import web_engine

        engine = web_engine.web_engine_instance
        if engine is not None:
            engine.instant_alert(payload)

    def _chat(self, step: Step) -> str:
        from . import web_engine
        from .chat_pulse import ChatPulse

        # Its own combo counter: overlays show the combo, connectors and the real counter don't hear about it.
        pulse = ChatPulse(emit=lambda *_args: None)
        for number in range(step["amount"]):
            if number and not self._pause(random.uniform(0.3, 1.0)):
                break
            engine = web_engine.web_engine_instance
            if engine is not None:
                name, message = step["name"] or random.choice(NAMES), step["message"] or random.choice(CHAT_LINES)
                engine.new_message(chat_payload(name, message))
                pulse.note("twitch", name, message, username=name)
        return ""

    def _hype_train(self, step: Step, name: str) -> str:
        from . import alert_processor, alertutils, web_engine

        engine = web_engine.web_engine_instance
        if engine is None:
            return ""
        top = step["amount"]
        played = blocked = ""
        try:
            for level in range(1, top + 1):
                goal = 1000 + 600 * level
                expires = (datetime.now(timezone.utc) + timedelta(minutes=5)).isoformat()
                if level == 1:
                    self._send({"type": "hype_train_start", "conductor_name": name, "level": 1,
                                "alert_id": f"simulated_{uuid.uuid4().hex}", "timestamp": time.time(), "simulated": True})
                    engine.hype_train_status_update(True, {"level": 1, "conductor_name": name, "event_type": "start",
                                                           "progress": 0, "goal": goal, "expires_at": expires})
                alert = alertutils.fetch_hype_train_alert(level)
                if alert is not None:
                    alert.alert_type = "hype_train_level"
                    alert.hype_train_level = level
                    alert.hype_train_in_progress = True
                    alert.username = ""
                    alert.alert_id = f"simulated_{uuid.uuid4().hex}"
                    alert.timestamp = time.time()
                    alert.is_test = alert.is_simulation = True
                    reason = self._blocked_by_rules(alert)
                    played, blocked = played or ("" if reason else "yes"), blocked or reason
                    alert_processor.enqueue_alert(alert)
                for share in (0.35, 0.8):
                    if not self._pause(1.5):
                        return ""
                    progress = int(goal * share)
                    self._send({"type": "hype_train_progress", "level": level, "progress": progress, "goal": goal,
                                "total": progress, "timestamp": time.time(), "simulated": True})
                    engine.hype_train_status_update(True, {"level": level, "progress": progress, "goal": goal,
                                                           "event_type": "progress", "expires_at": expires})
        finally:
            # Always end it, or a stopped script leaves a train running on the overlays.
            self._send({"type": "hype_train_end", "level": top, "total_contributions": 1600 * top, "top_contributions": [],
                        "alert_id": f"simulated_{uuid.uuid4().hex}", "timestamp": time.time(), "simulated": True})
            engine.hype_train_status_update(False, {"level": top, "total_contributions": 1600 * top,
                                                    "top_contributions": [], "event_type": "end"})
        return "" if played else blocked or "No alert is set up for this. Overlays still got the event."


def instant_payload(step: Step, name: str, alert_id: str) -> Dict[str, Any]:
    """What overlays get the moment an event happens, in the shape real events use."""
    kind, amount = step["kind"], step["amount"]
    payload: Dict[str, Any] = {"type": kind, "username": name, "alert_id": alert_id, "timestamp": time.time(), "simulated": True}
    if kind != "donation":
        payload["platform"] = "twitch"
    if kind in ("sub", "resub", "streak", "bit", "donation"):
        payload["message"] = step["message"]
    if kind in ("sub", "resub"):
        payload.update(tier=1, emotes=None, duration_months=1)
        if kind == "sub":
            payload["is_prime"] = False
        else:
            payload["cumulative_months"] = amount
    elif kind == "giftsub":
        payload.update(anonymous=False, tier=1, gift_qty=amount, recipient="", duration_months=1)
    elif kind == "bit":
        payload.update(type="cheer", anonymous=False, amt_cheered=amount, fragments=None, emotes=None)
    elif kind == "raid":
        payload["raider_count"] = amount
    elif kind == "streak":
        payload.update(alert_type="streak", streak_count=amount, channel_points_awarded=0)
    elif kind == "donation":
        from .donation_currency import donation_amount_phrase, normalize_currency
        from .donation_settings import get_settings

        currency = normalize_currency(get_settings().alert_currency)
        payload.update(donation_amount=amount, currency=currency, original_amount=amount, original_currency=currency,
                       donation_text=donation_amount_phrase(amount, currency, amount, currency, show_original=False),
                       source="simulator", is_supersticker=False)
    return payload


def chat_payload(name: str, message: str) -> Dict[str, Any]:
    return {
        "username": name, "user_login": name.lower(), "user_id": "", "message": message, "twmsgid": f"simulated-{uuid.uuid4().hex}",
        "fragments": None, "color": CHAT_COLORS[sum(map(ord, name)) % len(CHAT_COLORS)], "badges": None, "emotes": "",
        "timestamp": time.time(), "type": "chat", "message_type": "text", "gif_url": None, "platform": "twitch", "simulated": True,
    }


_simulator = Simulator()


def get_simulator() -> Simulator:
    return _simulator


def stop_simulator() -> None:
    """On shutdown: overlays are told to reload while the server can still reach them."""
    if _simulator.running:
        _simulator.stop(wait=2.0)


ignores_save: Callable[[str], bool] = _simulator.ignores_save
pretend_pages: Callable[[], Optional[set]] = _simulator.pretend_pages
page_gone: Callable[[str], None] = _simulator.page_gone
