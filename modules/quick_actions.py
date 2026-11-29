# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Built-in quick actions shared by the tray menu, app hotkeys and the phone remote.

Each action is a plain function that runs on any thread and returns ``(ok, message)``.
Actions that talk to Spotify or OBS block for a moment, so callers run them off the
UI thread (:func:`run_in_background`).
"""

from __future__ import annotations

import logging
import threading
from dataclasses import dataclass
from typing import Callable, Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)

Result = Tuple[bool, str]


@dataclass(frozen=True)
class QuickAction:
    id: str
    label: str
    group: str
    icon: str
    run: Callable[[], Result]


def _engine():
    from . import web_engine

    return web_engine


def alerts_paused() -> bool:
    return bool(getattr(_engine(), "ALERTS_PAUSED", False))


def alerts_muted() -> bool:
    return bool(getattr(_engine(), "ALERTS_MUTED", False))


def _set_paused(value: bool) -> Result:
    we = _engine()
    if bool(we.ALERTS_PAUSED) != value:
        we.set_alerts_paused(value)
        engine = we.web_engine_instance
        if engine is not None:
            engine.pause_status_update()
    return True, "Alerts paused" if value else "Alerts resumed"


def _toggle_pause() -> Result:
    return _set_paused(not alerts_paused())


def _set_muted(value: bool) -> Result:
    _engine().set_alerts_muted(value)
    return True, "Alert sounds muted" if value else "Alert sounds on"


def _skip() -> Result:
    result = _engine().skip_alert_from_payload({"type": "current"}, source="quick_action")
    if result.get("ok"):
        return True, "Skipped the alert"
    return False, "No alert is playing" if result.get("reason") == "not_playing" else "Couldn't skip the alert"


def _clear_queue() -> Result:
    from .alert_processor import clear_alert_queue

    n = clear_alert_queue()
    return True, f"Removed {n} queued alert{'s' if n != 1 else ''}"


def _refresh_overlays() -> Result:
    engine = _engine().web_engine_instance
    if engine is None:
        return False, "The overlay server isn't running"
    engine.safe_emit("refresh-alerts", {})
    return True, "Overlays refreshed"


def _instant_replay() -> Result:
    from . import instant_replay

    return instant_replay.trigger("save")


def _spotify(op: str) -> Callable[[], Result]:
    def run() -> Result:
        from .spotify import spotify_control

        ok, message, _ = spotify_control(op)
        return ok, message

    return run


def _qa_next() -> Result:
    from .qa_queue import get_qa_queue

    get_qa_queue().next()
    return True, "Next question"


def _song_skip() -> Result:
    from .song_requests import get_song_requests

    return get_song_requests().skip()


ACTIONS: Tuple[QuickAction, ...] = (
    QuickAction("toggle_pause", "Pause / resume alerts", "Alerts", "pause_circle", _toggle_pause),
    QuickAction("pause_alerts", "Pause alerts", "Alerts", "pause", lambda: _set_paused(True)),
    QuickAction("resume_alerts", "Resume alerts", "Alerts", "play_arrow", lambda: _set_paused(False)),
    QuickAction("skip_alert", "Skip the current alert", "Alerts", "skip_next", _skip),
    QuickAction("clear_queue", "Clear the alert queue", "Alerts", "clear_all", _clear_queue),
    QuickAction("toggle_mute", "Mute / unmute alert sounds", "Alerts", "volume_off", lambda: _set_muted(not alerts_muted())),
    QuickAction("refresh_overlays", "Refresh overlays", "Alerts", "refresh", _refresh_overlays),
    QuickAction("instant_replay", "Instant replay", "OBS", "replay", _instant_replay),
    QuickAction("spotify_toggle", "Spotify: play / pause", "Spotify", "play_circle", _spotify("toggle")),
    QuickAction("spotify_next", "Spotify: next song", "Spotify", "skip_next", _spotify("next")),
    QuickAction("song_skip", "Song requests: skip", "Spotify", "queue_music", _song_skip),
    QuickAction("qa_next", "Q&A: next question", "Chat", "forum", _qa_next),
)
BY_ID: Dict[str, QuickAction] = {a.id: a for a in ACTIONS}


def options() -> Dict[str, str]:
    return {a.id: a.label for a in ACTIONS}


def run(action_id: str) -> Result:
    action = BY_ID.get(str(action_id or ""))
    if action is None:
        return False, f"Unknown action “{action_id}”"
    try:
        ok, message = action.run()
    except Exception as exc:
        logger.error("Quick action %s failed", action_id, exc_info=True)
        return False, f"{action.label} failed: {exc}"
    logger.info("Quick action %s: %s", action_id, message)
    return ok, message


def run_in_background(action_id: str, on_done: Optional[Callable[[bool, str], None]] = None) -> None:
    def work() -> None:
        ok, message = run(action_id)
        if on_done is not None:
            try:
                on_done(ok, message)
            except Exception:
                logger.debug("quick action callback failed", exc_info=True)

    threading.Thread(target=work, name=f"QuickAction-{action_id}", daemon=True).start()


def grouped() -> List[Tuple[str, List[QuickAction]]]:
    groups: Dict[str, List[QuickAction]] = {}
    for action in ACTIONS:
        groups.setdefault(action.group, []).append(action)
    return list(groups.items())
