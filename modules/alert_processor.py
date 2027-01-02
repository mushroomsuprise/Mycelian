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

import logging
import threading
import time
from collections import deque
from types import SimpleNamespace

from . import alert_template_ties, audio_ducking
from .alert_payloads import with_common_names
from .alertutils import NO_ALERT_TYPES, AlertObj, initialize_alert_state
from .hub_safe_lock import HubSafeLock
from .notification_engine import nav_actions_main_tab, nav_actions_settings, notify, notify_critical
from .shutdown import is_shutdown_in_progress

ALERT_QUEUE: deque[AlertObj] = deque()
_ALERT_QUEUE_LOCK = HubSafeLock()
_ALERT_WAKE = threading.Event()
_ALERT_COMPLETE = threading.Event()
web_engine_instance = None  # Initialize to None; prefer web_engine.web_engine_instance
logger = logging.getLogger(__name__)


class _LazyWebEngine:
    """Load Flask/SocketIO overlay module on first attribute access."""

    def __init__(self):
        object.__setattr__(self, "_mod", None)

    def _load(self):
        mod = object.__getattribute__(self, "_mod")
        if mod is None:
            from . import web_engine as web_engine_module

            object.__setattr__(self, "_mod", web_engine_module)
            mod = web_engine_module
        return mod

    def __getattr__(self, name):
        return getattr(self._load(), name)

    def __setattr__(self, name, value):
        setattr(self._load(), name, value)


web_engine = _LazyWebEngine()

# Global thread references
web_thread = None
alert_thread = None

# Global flag to track Alert Queue status
alert_queue_active = False

# Global flag to track initialization status
_initialized = False


def wake_alert_queue() -> None:
    """Wake the alert-queue thread (enqueue, pause/resume, shutdown)."""
    _ALERT_WAKE.set()


def wait_for_alert_queue(*, playing: bool, paused: bool) -> None:
    """Block until the next alert event. Idle waits with no timeout."""
    if paused:
        _ALERT_WAKE.wait(timeout=0.5)
    elif playing:
        _ALERT_WAKE.wait(timeout=0.2)
    else:
        _ALERT_WAKE.wait()
    _ALERT_WAKE.clear()


def notify_alert_playing(playing: bool) -> None:
    """Signal alert_complete / skip so process_alert can stop waiting."""
    if playing:
        _ALERT_COMPLETE.clear()
    else:
        _ALERT_COMPLETE.set()
    _ALERT_WAKE.set()


# The alert process_alert is handling right now (None between alerts). Read by
# the queue-state broadcast and skip_current_alert.
_CURRENT_ALERT_LOCK = HubSafeLock()
_current_alert: dict | None = None


def _broadcast_queue_state() -> None:
    try:
        web_engine.broadcast_alert_queue_state()
    except Exception as exc:
        logger.debug("Alert queue state broadcast failed: %s", exc)


def enqueue_alert(obj: AlertObj) -> None:
    """Append an alert under the queue lock (safe from any thread).

    Alert rules (Alerts → Rules) may drop it first (below a minimum, ignored user…);
    an alert set to interrupt cuts short a lower-priority one that is playing.
    """
    from . import alert_rules

    if str(getattr(obj, "alert_type", "") or "").lower() in NO_ALERT_TYPES:
        logger.debug("Not queued: %s events have no on-screen alert", obj.alert_type)
        return
    try:
        rules = alert_rules.get_rules()
        reason = alert_rules.filter_reason(obj, rules)
    except Exception:
        logger.debug("Alert rules check failed; queuing anyway", exc_info=True)
        rules, reason = None, ""
    if reason:
        logger.info("Alert not queued (%s): %s", getattr(obj, "alert_type", ""), reason)
        return
    with _ALERT_QUEUE_LOCK:
        ALERT_QUEUE.append(obj)
    wake_alert_queue()
    _broadcast_queue_state()
    if rules is not None:
        _maybe_interrupt_for(obj, rules)


def _maybe_interrupt_for(obj: AlertObj, rules) -> None:
    """Skip the playing alert when ``obj`` may interrupt and outranks it."""
    from . import alert_rules

    try:
        if not alert_rules.interrupts(obj, rules):
            return
        current = current_alert_info()
        if not current:
            return
        playing_priority = alert_rules.priority_of(SimpleNamespace(alert_type=current.get("type")), rules)
        if alert_rules.priority_of(obj, rules) <= playing_priority:
            return
        logger.info("Interrupting %s for higher-priority %s", current.get("type"), getattr(obj, "alert_type", ""))
        web_engine.skip_current_alert(source="priority_interrupt")
    except Exception:
        logger.debug("Priority interrupt failed", exc_info=True)


def _pop_next_locked() -> AlertObj | None:
    """The queued alert to play next: highest priority, first come within a priority.

    Call with ``_ALERT_QUEUE_LOCK`` held.
    """
    if not ALERT_QUEUE:
        return None
    from . import alert_rules

    try:
        rules = alert_rules.get_rules()
        best_index, best = 0, None
        for index, obj in enumerate(ALERT_QUEUE):
            priority = alert_rules.priority_of(obj, rules)
            if best is None or priority > best:
                best_index, best = index, priority
    except Exception:
        best_index = 0
    obj = ALERT_QUEUE[best_index]
    del ALERT_QUEUE[best_index]
    return obj


def snapshot_alert_queue() -> list[AlertObj]:
    """Return a copy of the current queue."""
    with _ALERT_QUEUE_LOCK:
        return list(ALERT_QUEUE)


def play_order_snapshot() -> list[AlertObj]:
    """Queued alerts in the order alert_queue() will play them (stackable first, then by priority)."""
    queued = [a for a in snapshot_alert_queue() if not getattr(a, "skip_alert", False)]
    stackable = [a for a in queued if getattr(a, "stackable", False)]
    rest = [a for a in queued if not getattr(a, "stackable", False)]
    try:
        from . import alert_rules

        rules = alert_rules.get_rules()
        rest.sort(key=lambda a: -alert_rules.priority_of(a, rules))  # stable: arrival order within a priority
    except Exception:
        pass
    return stackable + rest


def remove_queued_alert(obj: AlertObj) -> bool:
    """Remove one queued alert. Returns False if it was already gone."""
    with _ALERT_QUEUE_LOCK:
        try:
            ALERT_QUEUE.remove(obj)
            removed = True
        except ValueError:
            removed = False
    if removed:
        _broadcast_queue_state()
    return removed


def remove_queued_alert_by_id(alert_id: str) -> AlertObj | None:
    """Remove the queued (not yet playing) alert with this id. None if not queued."""
    aid = str(alert_id or "").strip()
    if not aid:
        return None
    found = None
    with _ALERT_QUEUE_LOCK:
        for obj in ALERT_QUEUE:
            if str(getattr(obj, "alert_id", "") or "") == aid:
                found = obj
                break
        if found is not None:
            ALERT_QUEUE.remove(found)
    if found is not None:
        _broadcast_queue_state()
    return found


def clear_alert_queue() -> int:
    """Drop every queued alert (the one playing keeps playing). Returns how many were dropped."""
    with _ALERT_QUEUE_LOCK:
        count = len(ALERT_QUEUE)
        ALERT_QUEUE.clear()
    if count:
        logger.info("Cleared %d queued alert(s)", count)
        _broadcast_queue_state()
    return count


# From the moment a simulated alert leaves the queue (its speech may still have to be made).
_simulation_playing = False


def simulated_alerts() -> bool:
    """True while an alert from the event simulator is queued or playing."""
    if _simulation_playing:
        return True
    with _ALERT_QUEUE_LOCK:
        return any(getattr(a, "is_simulation", False) for a in ALERT_QUEUE)


def drop_simulated_alerts() -> bool:
    """Take the simulator's alerts off the queue. True when one of them is playing now."""
    with _ALERT_QUEUE_LOCK:
        keep = [a for a in ALERT_QUEUE if not getattr(a, "is_simulation", False)]
        dropped = len(ALERT_QUEUE) - len(keep)
        ALERT_QUEUE.clear()
        ALERT_QUEUE.extend(keep)
    if dropped:
        _broadcast_queue_state()
    return _simulation_playing


def current_alert_info() -> dict | None:
    """Copy of the alert process_alert is handling, or None."""
    with _CURRENT_ALERT_LOCK:
        return dict(_current_alert) if _current_alert else None


def _set_current_alert(info: dict | None) -> None:
    global _current_alert
    with _CURRENT_ALERT_LOCK:
        _current_alert = dict(info) if info else None


def note_current_alert_duration(queue_seq: int, duration_ms: float) -> bool:
    """Overlay-reported run time for the playing alert (keeps the longest report)."""
    try:
        ms = int(round(float(duration_ms)))
    except (TypeError, ValueError, OverflowError):
        return False
    if ms <= 0 or ms > 3_600_000:
        return False
    global _current_alert
    with _CURRENT_ALERT_LOCK:
        cur = _current_alert
        if not cur or cur.get("queue_seq") != queue_seq:
            return False
        if cur.get("overlay_duration_ms") and cur["overlay_duration_ms"] >= ms:
            return False
        cur["overlay_duration_ms"] = ms
        cur["duration_ms"] = ms
    _broadcast_queue_state()
    return True


def note_current_alert_restarted(queue_seq: int) -> None:
    """The playing alert starts over on a refreshed overlay, so its timer does too."""
    with _CURRENT_ALERT_LOCK:
        cur = _current_alert
        if not cur or cur.get("queue_seq") != queue_seq:
            return
        cur["started_at_ms"] = int(time.time() * 1000)
    _broadcast_queue_state()


def _alert_duration_ms(alert) -> int | None:
    try:
        seconds = float(getattr(alert, "duration", 0) or 0)
    except (TypeError, ValueError):
        return None
    if seconds <= 0:
        return None
    return int(round(seconds * 1000))


def _overlay_engine():
    """Prefer the canonical web_engine singleton."""
    return web_engine.web_engine_instance or web_engine_instance


_ALERT_AMOUNT_FIELDS = ("amt_cheered", "gift_qty", "resub_month", "raider_count", "donation_amount", "point_cost",
                        "streak_count", "hype_train_level")


def _alert_connector_fields(alert) -> dict:
    """Fields for the "Alert started" / "Alert finished" connector triggers."""
    amount = 0
    for name in _ALERT_AMOUNT_FIELDS:
        value = getattr(alert, name, 0) or 0
        if isinstance(value, (int, float)) and not isinstance(value, bool) and value:
            amount = value
            break
    return {
        "alert_type": str(getattr(alert, "alert_type", "") or ""),
        "alert_name": str(getattr(alert, "alert_name", "") or ""),
        "username": str(getattr(alert, "username", "") or ""),
        "amount": amount,
        "message": str(getattr(alert, "message", "") or ""),
        "is_replay": bool(getattr(alert, "is_replay", False)),
        "is_test": bool(getattr(alert, "is_test", False)),
    }


def _emit_alert_connector(event_type: str, alert, **extra) -> None:
    if getattr(alert, "is_simulation", False):
        return
    try:
        from .connector_integration import emit_event

        emit_event("alerts", event_type, {**_alert_connector_fields(alert), **extra})
    except Exception:
        logger.debug("alert connector event %s skipped", event_type, exc_info=True)


def _alert_label(alert) -> str:
    """Short plain name for an alert in notifications ("follow alert from TestUser")."""
    kind = str(getattr(alert, "alert_type", "") or "").replace("_", " ").strip() or "an"
    user = str(getattr(alert, "username", "") or "").strip()
    return f"{kind} alert from {user}" if user else f"{kind} alert"


def _notify_alert_dropped(alert, reason: str) -> None:
    """The overlay never got this alert, so it was skipped."""
    notify(
        f"The {_alert_label(alert)} was skipped because the overlay server isn't running.",
        type="warning",
        source="alerts",
        title="An alert couldn't be shown",
        hint="Check the overlay server in the footer. New alerts will play once it is running again.",
        details=f"reason={reason} alert_id={getattr(alert, 'alert_id', '')}",
        actions=nav_actions_main_tab("Activity Feed"),
        dedupe_key="alert:dropped",
        dedupe_cooldown_sec=300.0,
    )


def process_alert(alert: AlertObj):
    """
    Process an alert by emitting it over the next_alert websocket

    Args:
        alert (AlertObj): The alert object to process
    """
    global _simulation_playing
    _simulation_playing = bool(getattr(alert, "is_simulation", False))
    try:
        _process_alert(alert)
        _after_alert_finished(alert)
    finally:
        _simulation_playing = False
        audio_ducking.alert_finished()
        _set_current_alert(None)
        _broadcast_queue_state()


# Finish reasons that mean the alert really played (not skipped, aborted or superseded).
_PLAYED_REASONS = frozenset({"all_holders_done", "no_ack_fallback"})


def _finish_reason_of_current() -> str:
    """How the alert process_alert just handled finished ("" when unknown)."""
    info = current_alert_info()
    if not info:
        return ""
    try:
        from .alert_playback_session import get_session

        session = get_session()
    except Exception:
        return ""
    if session is None or session.seq != info.get("queue_seq") or not session.finished:
        return ""
    return str(session.finish_reason or "")


def _after_alert_finished(alert: AlertObj) -> None:
    """After a live channel-point alert played, mark its Twitch redemption FULFILLED.

    Only for redemptions that arrived unfulfilled (rewards that skip the request queue are
    fulfilled by Twitch already) and rewards with "Complete the redemption after its alert
    plays" on. Runs on its own thread so a slow Twitch call never holds up the next alert.
    """
    try:
        if str(getattr(alert, "alert_type", "") or "") != "point":
            return
        if getattr(alert, "is_test", False) or getattr(alert, "is_replay", False):
            return
        redemption_id = str(getattr(alert, "redemption_id", "") or "")
        reward_id = str(getattr(alert, "twitch_reward_id", "") or "")
        if not redemption_id or not reward_id:
            return
        if str(getattr(alert, "redemption_status", "") or "").lower() != "unfulfilled":
            return
        if not getattr(alert, "complete_redemption", True):
            return
        if _finish_reason_of_current() not in _PLAYED_REASONS:
            return
    except Exception:
        logger.debug("Redemption completion check failed", exc_info=True)
        return

    def worker() -> None:
        try:
            from . import twitch

            twitch.complete_point_redemption(reward_id, redemption_id)
        except Exception:
            logger.debug("Completing the redemption failed", exc_info=True)

    threading.Thread(target=worker, name="CompleteRedemption", daemon=True).start()


def _alert_audio_relpath(audio_dir, audio_name) -> str:
    """The assets-relative path the alerts overlay builds from dir + name."""
    parts = []
    for part in (audio_dir, audio_name):
        text = str(part or "").replace("\\", "/").strip().strip("/")
        if text:
            parts.append(text)
    return "/".join(parts)


def _drop_missing_alert_audio(alert_data: dict) -> None:
    """Clear a single-audio file that isn't in the assets folder, and say so once.

    The overlay would otherwise request it, get a 404 and log a media error on
    every alert of that type. Randomized audio (picked from a folder) still plays.
    """
    audio_dir = alert_data.get("single_audio_dir")
    audio_name = alert_data.get("single_audio_name")
    if not audio_dir or not audio_name:
        return
    rel = _alert_audio_relpath(audio_dir, audio_name)
    if not rel or "://" in rel or rel.startswith("/") or ":" in rel.split("/", 1)[0]:
        return  # URL or absolute path: not served from assets, leave it alone
    # Saved folders look like "assets/alerts/points": the overlay requests that path
    # relative to its page, i.e. the /assets/<file> route, which resolves <file> inside
    # the assets folder. Look the file up the same way, without the "assets/" prefix.
    lookup = rel[len("assets/"):] if rel.lower().startswith("assets/") else rel
    try:
        if web_engine._resolved_assets_file(lookup):
            return
    except Exception:
        return
    logger.warning("Alert audio file not found in assets: %s", rel)
    alert_data["single_audio_dir"] = ""
    alert_data["single_audio_name"] = ""
    try:
        name = alert_data.get("alert_name") or alert_data.get("alert_type") or "an alert"
        notify(
            f"The sound for {name} ({rel}) isn't in your Mycelian assets folder, so it plays without sound.",
            type="warning",
            source="alerts",
            title="Alert sound file missing",
            hint="Pick the sound again in Alert Settings, or put the file back in the assets folder.",
            details=rel,
            dedupe_key=f"alerts:audio_missing:{rel}",
            dedupe_cooldown_sec=6 * 3600.0,
        )
    except Exception:
        logger.debug("Missing alert audio notice failed", exc_info=True)


# Extra seconds an alert may hold the queue past its duration and the delay between alerts
# (overlay exit animations, network) before the log calls it out.
_HOLD_SLACK_SEC = 3.0


def _log_queue_hold(alert: AlertObj, session, queue_seq: int) -> None:
    """Warn when an alert held the queue much longer than its duration and the delay after it."""
    if session is None or session.seq != queue_seq:
        return
    reason = session.finish_reason or "unknown"
    if reason == "skip" or session.resends:
        return  # skipped, or it started over on a refreshed overlay
    elapsed = time.monotonic() - session.started_at
    expected = float(session.duration_sec or 0) + float(session.delay_between_sec or 0)
    if elapsed <= expected + _HOLD_SLACK_SEC:
        return
    tied = str(getattr(alert, "tied_template", "") or "")
    logger.warning(
        "Alert seq=%s (%s '%s') held the queue %.1fs, expected about %.1fs (%s%s)",
        queue_seq,
        getattr(alert, "alert_type", ""),
        getattr(alert, "alert_name", "") or getattr(alert, "username", ""),
        elapsed,
        expected,
        reason,
        f", tied to '{tied}'" if tied and getattr(alert, "hold_queue_only", False) else "",
    )


def _process_alert(alert: AlertObj):
    try:
        # Tied to a template overlay: that overlay shows it, the main one only holds the queue.
        alert_template_ties.apply_tie(alert)

        # Copy for JSON serialization; the AlertObj itself stays unchanged.
        alert_data = dict(vars(alert))
        _drop_missing_alert_audio(alert_data)
        # The names overlay rules use, the same as instant alerts.
        alert_data = with_common_names(alert_data)
        try:
            from . import alert_rules

            alert_rules.pick_random_visual(alert_data)
            alert_rules.prepare_tts(alert_data)
        except Exception:
            logger.debug("Alert visual/TTS preparation failed", exc_info=True)
        queue_seq = web_engine.assign_next_alert_queue_seq()
        alert_data["queue_seq"] = queue_seq

        from .alert_playback_session import (
            coerce_duration_seconds,
            delay_between_alerts_seconds,
            get_session,
            queue_holder_routes_for_alert,
        )

        holders = queue_holder_routes_for_alert(alert)
        alert_data["queue_holders"] = holders
        alert_duration = coerce_duration_seconds(alert_data.get("duration"))
        delay_between = delay_between_alerts_seconds()

        web_engine.begin_alert_playback_session(
            queue_seq, holders, alert_duration, delay_between
        )
        _set_current_alert(
            {
                "alert_id": str(getattr(alert, "alert_id", "") or ""),
                "type": str(getattr(alert, "alert_type", "") or ""),
                "username": str(getattr(alert, "username", "") or ""),
                "started_at_ms": int(time.time() * 1000),
                "duration_ms": _alert_duration_ms(alert),
                "queue_seq": queue_seq,
                "is_replay": bool(getattr(alert, "is_replay", False)),
            }
        )

        # Emit the alert data over the websocket
        engine = _overlay_engine()
        if engine is None:
            logger.error("No web engine instance; cannot process alert")
            web_engine.abort_alert_playback("no_engine")
            _notify_alert_dropped(alert, "no_engine")
            return
        web_engine.set_alert_playing(True)
        if not engine.next_alert(alert_data):
            logger.error("Failed to emit next_alert; not marking ALERT_PLAYING")
            web_engine.abort_alert_playback("emit_failed")
            _notify_alert_dropped(alert, "emit_failed")
            return
        audio_ducking.alert_started()
        _emit_alert_connector("alert_started", alert)
        session = get_session()
        if session is None or session.seq != queue_seq or session.finished:
            _log_queue_hold(alert, session, queue_seq)
            _emit_alert_connector("alert_finished", alert,
                                  skipped=bool(session is not None and session.finish_reason == "skip"))
            web_engine.set_alert_playing(False)
            if session is not None and session.seq == queue_seq and session.finish_reason == "skip":
                # Skipped between begin_session and the emit: the overlays got
                # next_alert after the skip, so tell them again.
                web_engine.emit_alert_skip(queue_seq, alert_data.get("alert_id"), "late")
            return

        # Wait until holders complete (or watchdog/fallback/skip)
        while web_engine.ALERT_PLAYING:
            if is_shutdown_in_progress():
                web_engine.abort_alert_playback("shutdown")
                break
            session = get_session()
            if session is None or session.seq != queue_seq:
                web_engine.set_alert_playing(False)
                break
            if session.tick():
                reason = session.finish_reason
                if reason in ("absolute_timeout", "no_ack_fallback"):
                    logger.warning(
                        "Alert handshake seq=%s finished via %s (type=%s holders=%s)",
                        queue_seq,
                        reason,
                        alert.alert_type,
                        holders,
                    )
                web_engine._apply_playback_session_finished(True)
                break
            _ALERT_COMPLETE.wait(timeout=0.2)
        final = get_session()
        _log_queue_hold(alert, final, queue_seq)
        _emit_alert_connector("alert_finished", alert,
                              skipped=bool(final is not None and final.seq == queue_seq
                                           and final.finish_reason == "skip"))

        logger.debug(f"Processed alert: {alert_data}")
    except Exception as e:
        logger.error(f"Error processing alert: {str(e)}", exc_info=True)
        web_engine.abort_alert_playback("process_failed")
        notify(
            f"The {_alert_label(alert)} couldn't play and was skipped.",
            type="error",
            source="alerts",
            title="An alert couldn't play",
            hint="Check the alert's media files in the Alerts tab. If this keeps happening, copy the details for support.",
            details=f"{type(e).__name__}: {e}",
            actions=nav_actions_main_tab("Alerts"),
            dedupe_key="alert:process_failed",
            dedupe_cooldown_sec=300.0,
        )


# The queue loop retries every second, so a lasting fault must not toast each pass.
_QUEUE_ERROR_NOTIFY_COOLDOWN_SEC = 900.0
_QUEUE_ERROR_ESCALATE_AFTER = 30  # consecutive failed passes (about 30 s)
_queue_error_state = {"streak": 0, "last_notified": None, "escalated": False}


def _note_queue_error(exc: Exception) -> None:
    """Tell the user once per fault streak, and once more if alerts stay stuck."""
    state = _queue_error_state
    state["streak"] += 1
    now = time.monotonic()
    details = f"{type(exc).__name__}: {exc}"
    last = state["last_notified"]
    if state["streak"] == 1 and (last is None or now - last >= _QUEUE_ERROR_NOTIFY_COOLDOWN_SEC):
        state["last_notified"] = now
        notify(
            "Alerts may be delayed while Mycelian retries.",
            type="warning",
            source="alerts",
            title="The alert queue hit an error",
            hint="Nothing to do yet. If alerts stop playing, restart Mycelian.",
            details=details,
            actions=nav_actions_main_tab("Activity Feed"),
            dedupe_key="alert:queue_error",
            dedupe_cooldown_sec=_QUEUE_ERROR_NOTIFY_COOLDOWN_SEC,
        )
    elif state["streak"] >= _QUEUE_ERROR_ESCALATE_AFTER and not state["escalated"]:
        state["escalated"] = True
        notify_critical(
            "New alerts won't play until this is fixed.",
            source="alerts",
            title="Alerts are stuck",
            hint="Restart Mycelian. If it happens again, copy the details for support.",
            details=details,
            actions=nav_actions_main_tab("Activity Feed"),
            dedupe_key="alert:queue_stuck",
            dedupe_cooldown_sec=_QUEUE_ERROR_NOTIFY_COOLDOWN_SEC,
        )


def _note_queue_ok() -> None:
    state = _queue_error_state
    if state["streak"]:
        state["streak"] = 0
        state["escalated"] = False


def _wait_for_overlay_server() -> bool:
    """Hold queued alerts while the overlay server is down or just restarted; nothing would show them."""
    engine = _overlay_engine()
    ready = getattr(engine, "ready_for_alerts", None)
    if ready is None or ready():
        return False
    with _ALERT_QUEUE_LOCK:
        if not ALERT_QUEUE:
            return False
    time.sleep(0.25)
    return True


def alert_queue():
    global alert_queue_active
    logger.debug("Starting alert queue processor")
    alert_queue_active = True

    paused_state_logged = False  # Track if we've logged the paused state to avoid spam

    while True:
        try:
            if is_shutdown_in_progress():
                logger.debug("Alert queue stopping due to shutdown")
                alert_queue_active = False
                break
            if web_engine.ALERTS_PAUSED:
                if not paused_state_logged:
                    logger.debug("Alert queue is paused - waiting for resume")
                    paused_state_logged = True
                alert_queue_active = False
                wait_for_alert_queue(playing=False, paused=True)
                continue
            else:
                # Reset paused state logging when we're no longer paused
                if paused_state_logged:
                    logger.debug("Alert queue resumed from pause")
                    paused_state_logged = False
                # Ensure queue is marked as active when not paused and we have alerts
                with _ALERT_QUEUE_LOCK:
                    has_queued = len(ALERT_QUEUE) > 0
                if has_queued:
                    alert_queue_active = True

            # Check for stackable alerts
            processed_stackable = False
            queued = snapshot_alert_queue()
            for alert in queued:
                if alert.skip_alert:
                    logger.debug(f"Skipping alert: {alert.alert_type}")
                    remove_queued_alert(alert)
                    processed_stackable = True
                    continue

            if web_engine.ALERT_PLAYING:
                wait_for_alert_queue(playing=True, paused=False)
                continue
            if _wait_for_overlay_server():
                continue

            queued = snapshot_alert_queue()
            for alert in queued:
                if web_engine.ALERTS_PAUSED:
                    break  # paused while the last one played
                if alert.stackable:
                    logger.debug(f"Processing stackable alert: {alert.alert_type}")
                    if not remove_queued_alert(alert):
                        continue
                    process_alert(alert)
                    processed_stackable = True

            if web_engine.ALERTS_PAUSED:
                continue
            with _ALERT_QUEUE_LOCK:
                alert = _pop_next_locked()
            if alert is not None:
                logger.debug(f"Processing alert from queue: {alert.alert_type}")
                process_alert(alert)
                alert_queue_active = True
            else:
                # No alerts to process; wait until enqueue/pause/complete.
                with _ALERT_QUEUE_LOCK:
                    alert_queue_active = len(ALERT_QUEUE) > 0
                if processed_stackable or web_engine.ALERT_PLAYING:
                    wait_for_alert_queue(
                        playing=bool(web_engine.ALERT_PLAYING),
                        paused=False,
                    )
                else:
                    wait_for_alert_queue(playing=False, paused=False)
            _note_queue_ok()

        except Exception as e:
            logger.error(f"Error in alert queue processor: {str(e)}", exc_info=True)
            _note_queue_error(e)
            time.sleep(1.0)  # Sleep longer on error


def _autofill_template_ties() -> None:
    try:
        alert_template_ties.autofill_ties()
    except Exception as e:
        logger.warning("Could not carry over template pairings: %s", e)


def initialize():
    """Initialize the alert processor and web engine"""
    global \
        alert_thread, \
        web_thread, \
        web_engine_instance, \
        alert_queue_active, \
        _initialized

    # Check if already initialized
    if _initialized:
        logger.info(
            "Alert processor already initialized, skipping duplicate initialization"
        )
        return

    logger.info("Initializing alert processor and web engine")

    from .startup_profiler import StartupTimer
    from .alertutils import alert_state_manager

    if alert_state_manager is None:
        logger.info("Alert state manager not initialized, initializing now...")
        initialize_alert_state()
    elif not getattr(alert_state_manager, "_initialized", False):
        logger.info("Alert state manager not initialized, initializing now...")
        initialize_alert_state()
    else:
        # The startup preload already read most collections; read only the
        # rest here. Stored alerts load in the background once the overlay
        # server is up (SU-03 / DBX-01).
        logger.info(
            "Alert state manager already initialized, loading alert paths the startup preload skipped"
        )
        with StartupTimer("alert_processor.load_missing_alert_paths"):
            alert_state_manager.load_missing_alert_paths()

    # Initialize web engine with correct path for templates
    from .path_utils import get_template_path

    template_dir = get_template_path()
    with StartupTimer("alert_processor.web_engine_start"):
        web_engine_instance = web_engine.WebEngine(template_dir=template_dir)

        # Set the global instance in the web_engine module
        web_engine.web_engine_instance = web_engine_instance

        try:
            web_engine_instance.prepare_port_for_startup()
        except Exception as e:
            logger.warning("WebEngine startup port preparation failed: %s", e)

        # Start web engine in a separate thread
        web_thread = threading.Thread(
            target=web_engine_instance.run, daemon=True, name="WebEngine"
        )
        web_thread.start()
        # Track the thread on the instance so the supervisor can detect a crash
        # and restart it.
        web_engine_instance.server_thread = web_thread
        logger.info("Web engine thread started")

    # Readers that need stored alerts before this finishes wait for it.
    try:
        from . import alertutils as _alertutils

        _alertutils.alert_state_manager.prefetch_alert_storage()
    except Exception as e:
        logger.debug("Stored alert prefetch could not start: %s", e)

    # Verify web thread is running
    if web_thread.is_alive():
        logger.info("Web thread status - alive: True")
    else:
        logger.warning("Web thread failed to start")

    # Start the supervisor that auto-restarts the overlay server if its thread
    # exits or the gevent hub freezes (OBS sources / Stream Deck / alerts dead
    # while the main UI keeps working).
    try:
        web_engine_instance.start_supervisor()
    except Exception as e:
        logger.warning("Could not start WebEngine supervisor: %s", e)

    # Older versions paired point rewards with templates by name; tie those entries once.
    threading.Thread(
        target=_autofill_template_ties, daemon=True, name="AlertTemplateTies"
    ).start()

    # Start alert queue processor
    logger.info("Starting alert queue processor")
    alert_queue_active = True
    alert_thread = threading.Thread(
        target=alert_queue, daemon=True, name="AlertProcessor"
    )
    alert_thread.start()

    # Verify alert thread is running
    if alert_thread.is_alive():
        logger.info("Alert thread status - alive: True")
    else:
        logger.warning("Alert thread failed to start")

    try:
        from .game_hooks_service import game_hooks_service

        game_hooks_service.start()
        logger.info("Game hooks service started")
    except Exception as e:
        logger.error("Failed to start game hooks service: %s", e, exc_info=True)
        notify_critical(
            "In-game overlays may not work until it starts.",
            source="game_hooks",
            title="Game hooks couldn't start",
            hint="Open Settings → Game Hooks and turn the hook off and on again, or restart Mycelian.",
            details=f"{type(e).__name__}: {e}",
            dedupe_key="game_hooks:start_failed",
            actions=nav_actions_settings("Game Hooks"),
        )

    def _spore_sidecar_migrate() -> None:
        try:
            from .spore_studio import ensure_sidecar_migration

            ensure_sidecar_migration()
        except Exception as e:
            logger.debug("Spore Studio sidecar migration skipped: %s", e)

    threading.Thread(
        target=_spore_sidecar_migrate,
        daemon=True,
        name="SporeSidecarMigrate",
    ).start()

    # Mark as initialized
    _initialized = True
    logger.info("Alert processor initialization completed")


def cleanup():
    """Clean up resources when shutting down"""
    global web_thread, alert_thread, alert_queue_active, _initialized

    logger.debug("Cleaning up alert processor resources")

    try:
        # Pause alerts via web_engine module (where ALERTS_PAUSED is actually defined)
        web_engine.set_alerts_paused(True)
        alert_queue_active = False
        wake_alert_queue()
        logger.debug("Alert queue paused")

        try:
            from .game_hooks_service import game_hooks_service

            game_hooks_service.stop()
            logger.debug("Game hooks service stopped")
        except Exception as e:
            logger.debug("Game hooks service stop: %s", e)

        # Stop web engine (aggressive teardown so port 5000 is released on exit)
        engine = _overlay_engine()
        if engine:
            engine.force_stop()
            logger.debug("Web engine force-stopped")

        # Brief join; threads are daemon and exit once the queue/web server stop.
        if web_thread and web_thread.is_alive():
            web_thread.join(timeout=15.0)
            logger.debug("Web thread joined")

        if engine and engine._port_is_open():
            logger.error(
                "WebEngine port %s still open after shutdown cleanup",
                engine.port,
            )

        if alert_thread and alert_thread.is_alive():
            alert_thread.join(timeout=1)
            logger.debug("Alert thread joined")

        # Reset initialization state
        _initialized = False
        logger.debug("Reset initialization state")

        logger.debug("Alert processor cleanup completed")
    except Exception as e:
        logger.error(f"Error during alert processor cleanup: {str(e)}", exc_info=True)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    initialize()

    # Keep the main thread alive
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        logger.debug("Shutting down alert processor...")
        cleanup()
