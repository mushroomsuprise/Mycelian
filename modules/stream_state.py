# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""What the stream and OBS are doing, for overlays.

Overlays get two kinds of messages:

* **Events**, once, when something happens: ``stream_started``, ``stream_ended``,
  ``stream_platform_change``, ``obs_scene_changed``, ``obs_recording_started``,
  ``obs_recording_stopped`` and ``obs_mute_changed``.
* **The state**, ``stream_state``: after every change, and as the answer to
  ``stream_state_request``. A reloaded overlay is right again without hearing an event twice.

Live and offline come from :mod:`stream_sessions`, OBS's side from ``obs_service``. The last
known scene stays when the connection to OBS drops: nothing says it changed.
"""

from __future__ import annotations

import logging
import time
from typing import Any, Dict, Iterable, List

from .broadcast import send_to_overlays
from .hub_safe_lock import HubSafeLock

logger = logging.getLogger(__name__)

NAMES = {"twitch": "Twitch", "youtube": "YouTube", "kick": "Kick"}
MAX_INPUTS = 50  # audio sources overlays can ask about


def _emit(event: str, payload: Any) -> None:
    send_to_overlays(event, payload)


class ObsSide:
    """The last known scene, recording and mutes."""

    def __init__(self) -> None:
        self._lock = HubSafeLock()
        self.connected = False
        self.scene = ""
        self.recording = False
        self.muted: Dict[str, bool] = {}
        self.wanted: List[str] = []  # audio sources an overlay asked about

    def copy(self) -> Dict[str, Any]:
        with self._lock:
            return {"connected": self.connected, "scene": self.scene, "recording": self.recording, "muted": dict(self.muted)}

    def set(self, **values: Any) -> bool:
        """True when something changed."""
        with self._lock:
            changed = {k: v for k, v in values.items() if getattr(self, k) != v}
            for key, value in changed.items():
                setattr(self, key, value)
            return bool(changed)

    def note_mute(self, name: str, muted: bool) -> bool:
        with self._lock:
            if self.muted.get(name) is muted:
                return False
            if name not in self.muted and len(self.muted) >= MAX_INPUTS:
                return False
            self.muted[name] = muted
            return True

    def want(self, names: Iterable[Any]) -> List[str]:
        """Remember audio sources an overlay asks about; returns the ones whose mute isn't known."""
        with self._lock:
            for name in names:
                if isinstance(name, str) and name.strip() and name not in self.wanted and len(self.wanted) < MAX_INPUTS:
                    self.wanted.append(name[:200])
            return [n for n in self.wanted if n not in self.muted]


_obs = ObsSide()


def snapshot() -> Dict[str, Any]:
    """The ``stream_state`` message."""
    from .stream_sessions import get_stream_sessions

    current = get_stream_sessions().snapshot() or {}
    live = [p for p in current.get("live") or [] if p in NAMES]
    return {"live": bool(live), "platforms": live,
            "started_at": float(current.get("started") or 0) if live else 0, "now": time.time(), "obs": _obs.copy()}


def _send_state() -> None:
    _emit("stream_state", snapshot)


# ----- the stream --------------------------------------------------------------------------


def live_changed(change: Dict[str, Any]) -> None:
    """A platform went live or offline (:attr:`StreamSessions.on_live`)."""
    platform, live = change["platform"], bool(change["live"])
    about = {"platform": platform, "platform_name": NAMES.get(platform, platform)}
    _send_state()
    if not change.get("again"):  # told before, when it wasn't clear yet that the stream is new
        _emit("stream_platform_change", {**about, "live": live})
    if live and change.get("first"):
        _emit("stream_started", about)
    elif not live and change.get("last"):
        _emit("stream_ended", {**about, "minutes": int(max(0.0, change.get("seconds") or 0.0) // 60)})


# ----- OBS ---------------------------------------------------------------------------------


def obs_event(event: Dict[str, Any]) -> None:
    """Something happened in OBS (the connector event ``obs_service`` made of it)."""
    kind = event.get("event_type")
    if kind == "obs_scene_changed":
        scene = str(event.get("scene_name") or "")
        if not scene:
            return
        _obs.set(connected=True, scene=scene)
        _send_state()
        _emit("obs_scene_changed", {"scene": scene, "previous_scene": str(event.get("previous_scene_name") or "")})
    elif kind == "obs_record_state":
        state = str(event.get("state") or "")
        if state not in ("started", "stopped"):
            return  # starting, stopping, paused: still the same recording
        _obs.set(connected=True, recording=state == "started")
        _send_state()
        _emit(f"obs_recording_{state}", {"recording": state == "started"})
    elif kind == "obs_input_mute":
        name, muted = str(event.get("input_name") or ""), bool(event.get("input_muted"))
        if not name:
            return
        _obs.note_mute(name, muted)
        _send_state()
        _emit("obs_mute_changed", {"input": name, "muted": muted})


def obs_snapshot(snap: Dict[str, Any], mutes: Dict[str, bool]) -> None:
    """What OBS answered when asked (after connecting). Only the state goes out: nothing just happened."""
    changed = _obs.set(connected=True, scene=str(snap.get("current_program_scene_name") or "") or _obs.scene,
                       recording=bool(snap.get("record_output_active")))
    for name, muted in mutes.items():
        changed = _obs.note_mute(name, bool(muted)) or changed
    if changed:
        _send_state()


def obs_disconnected() -> None:
    if _obs.set(connected=False):
        _send_state()


def wanted_inputs() -> List[str]:
    """The audio sources overlays read, for ``obs_service`` to ask OBS about."""
    return list(_obs.wanted)


def answer(data: Any) -> Dict[str, Any]:
    """The answer to an overlay's ``stream_state_request`` (``inputs``: audio sources it reads)."""
    names = data.get("inputs") if isinstance(data, dict) else None
    if isinstance(names, list) and _obs.want(names[:MAX_INPUTS]) and _obs.connected:
        try:
            from .obs_service import obs_service

            obs_service.enqueue_obs_request("__read_mutes__", {})  # the state follows when OBS has answered
        except Exception:
            logger.debug("OBS could not be asked about its audio sources", exc_info=True)
    return snapshot()
