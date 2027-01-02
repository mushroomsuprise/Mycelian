# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Tie an alert to a template overlay.

An Alert Settings entry can name a template overlay (``tied_template``, the template's route,
e.g. ``"boo game"``). When it does, the main alerts overlay plays nothing for that alert: it only
holds the alert queue for the entry's duration, and the tied overlay shows the alert. The entry's
duration is the alert's length; the template's own Duration no longer sets it.

Older versions paired channel point rewards with templates by name instead: a template named
after the reward ("Boo Game" -> ``boo game.html``) held the queue for its own Duration. Two
carry-overs keep those setups working after an update:

- :func:`autofill_ties` (once per Alert Settings entry, at startup): an entry with no sound, GIF
  or text to speech of its own whose reward title names a template is tied to it, with the
  template's Duration as the entry's duration (how long it already lasted).
- :func:`autofill_entry_for_reward` (at a redemption): a reward with no Alert Settings entry whose
  title names a template marked "Queued" gets an entry tied to it, so it keeps holding the queue.
"""

from __future__ import annotations

import logging
import os
import time
from typing import Any, Dict, List, Optional, Tuple

from .hub_safe_lock import HubSafeLock

logger = logging.getLogger(__name__)

# Built-in pages that can't show an alert, so they're never offered as a tie.
_NOT_TIEABLE = frozenset({
    "alerts", "pausedalerts", "source_controls", "activity_feed", "stream_health",
    "queue_dock", "ads_dock",
})

_warned_missing: set = set()
_warned_lock = HubSafeLock()


def _field(alert: Any, name: str) -> Any:
    if isinstance(alert, dict):
        return alert.get(name)
    return getattr(alert, name, None)


def _has_text(value: Any) -> bool:
    return bool(value and str(value).strip())


def _templates_dir() -> str:
    from .path_utils import get_template_path

    return get_template_path()


def template_exists(route: Any) -> bool:
    """True when ``route`` names a template overlay that can show an alert."""
    route = str(route or "").strip()
    if not route or route in _NOT_TIEABLE or route.startswith("_"):
        return False
    return os.path.isfile(os.path.join(_templates_dir(), f"{route}.html"))


def template_choices() -> List[str]:
    """Template overlays an alert can be tied to, sorted by name."""
    try:
        names = os.listdir(_templates_dir())
    except OSError:
        return []
    out = []
    for name in names:
        stem, ext = os.path.splitext(name)
        if ext.lower() == ".html" and stem and not stem.startswith("_") and stem not in _NOT_TIEABLE:
            out.append(stem)
    return sorted(out, key=str.lower)


def tied_template(alert: Any) -> str:
    """The template route this alert is tied to; "" when none, or when that template is gone."""
    route = str(_field(alert, "tied_template") or "").strip()
    if not route:
        return ""
    if template_exists(route):
        return route
    with _warned_lock:
        first = route not in _warned_missing
        _warned_missing.add(route)
    if first:
        logger.warning(
            "Alert '%s' is tied to the '%s' overlay, which no longer exists; "
            "the main alerts overlay plays it instead",
            _field(alert, "alert_name") or _field(alert, "alert_type") or "?", route,
        )
    return ""


def apply_tie(alert: Any) -> str:
    """Mark a tied alert so the main overlay only holds the queue. Returns the tied route."""
    route = tied_template(alert)
    if route:
        alert.hold_queue_only = True
    return route


_TIED_TYPES = ("bits", "subs", "giftsubs", "donations", "raids", "streaks", "hypetrain", "follows", "points")


def rename_ties(old: str, new: str, manager: Any = None) -> bool:
    """Alerts tied to a renamed overlay stay tied to it. False when some couldn't be read or saved."""
    manager = _manager(manager)
    done = True
    for alert_type in _TIED_TYPES:
        for alert_id, entry in list((manager.get_alerts_by_type(alert_type) or {}).items()):
            if not isinstance(entry, dict) or str(entry.get("tied_template") or "").strip() != old:
                continue
            saved = manager.save_alert(alert_type, alert_id, {**entry, "tied_template": new}, quiet_db_notices=True)
            done = bool(saved) and done
    return done and not getattr(manager, "_unreadable_state_keys", None)


# ----- carry-over from name pairing -------------------------------------------------------


def entry_media_reason(entry: Any) -> str:
    """What an Alert Settings entry plays itself ("" = nothing): a gif, audio or TTS."""
    if _has_text(_field(entry, "gif_dir")) and _has_text(_field(entry, "gif_name")):
        return "has gif"
    if _field(entry, "gif_random") and _has_text(_field(entry, "gif_random_dir")):
        return "has random gif"
    if _has_text(_field(entry, "single_audio_dir")) and _has_text(_field(entry, "single_audio_name")):
        return "has audio"
    if _field(entry, "randomized"):
        return "randomized audio"
    if _field(entry, "tts_enabled"):
        return "tts"
    return ""


def _template_named_after(title: str) -> Optional[Tuple[str, Dict[str, Any]]]:
    """(route, config) of the template a reward title used to pair with by name."""
    from .template_config_parser import _match_template_for_reward_title

    match = _match_template_for_reward_title(title or "")
    if match is None:
        return None
    stem, cfg = match
    if not template_exists(stem) or not isinstance(cfg, dict):
        return None
    return stem, cfg


def _template_seconds(cfg: Dict[str, Any]) -> float:
    from .template_config_parser import point_reward_template_duration_seconds

    return point_reward_template_duration_seconds(cfg)


def _manager(manager: Any = None) -> Any:
    if manager is not None:
        return manager
    from . import alertutils

    return alertutils.alert_state_manager


def autofill_ties(manager: Any = None) -> int:
    """Tie Alert Settings point entries that used to pair with a template by name.

    Runs once per entry: every entry it looks at is saved with a ``tied_template`` value ("" when
    nothing matched), so later starts skip it and a template made later never ties itself.
    Returns how many entries were tied.
    """
    manager = _manager(manager)
    try:
        entries = manager.get_alerts_by_type("points", include_ranges=False) or {}
    except Exception as e:
        logger.warning("Could not read point alerts to carry over template pairings: %s", e)
        return 0
    tied = 0
    for reward_id, entry in list(entries.items()):
        if not isinstance(entry, dict) or "tied_template" in entry:
            continue
        updated = dict(entry)
        updated["tied_template"] = ""
        title = str(entry.get("title") or entry.get("alert_name") or "")
        match = _template_named_after(title)
        if match is not None and not entry_media_reason(entry):
            stem, cfg = match
            seconds = _template_seconds(cfg)
            updated["tied_template"] = stem
            updated["duration"] = seconds
            tied += 1
            logger.warning(
                "Alert Settings: the '%s' reward is now tied to the '%s' overlay "
                "(they were paired by name before); it lasts %gs",
                title, stem, seconds,
            )
        try:
            manager.save_alert("points", reward_id, updated, quiet_db_notices=True)
        except Exception as e:
            logger.warning("Could not save the template tie for reward '%s': %s", title, e)
    return tied


def autofill_entry_for_reward(reward_id: str, title: str, point_cost: int = 0,
                              manager: Any = None) -> bool:
    """Give a reward with no Alert Settings entry one tied to its "Queued" template, if any.

    Such rewards used to hold the alert queue for that template's Duration. Unticking "Queued"
    in the template's settings stops this. Returns True when an entry was saved.
    """
    if not reward_id:
        return False
    match = _template_named_after(title)
    if match is None:
        return False
    stem, cfg = match
    from .template_config_parser import _config_element_value

    if not _config_element_value(cfg, "Queued"):
        return False
    manager = _manager(manager)
    seconds = _template_seconds(cfg)
    data = {
        "alert_type": "points",
        "enable_alert": True,
        # The redemption wasn't completed when this was a name pairing; keep it that way.
        "complete_redemption": False,
        "duration": seconds,
        "volume": 100,
        "tied_template": stem,
        "twitch_reward_id": str(reward_id),
        "point_cost": int(point_cost or 0),
        "title": title,
        "timestamp": time.time(),
    }
    try:
        data["alert_name"] = manager.get_display_name("points", str(reward_id), {"title": title})
        ok = bool(manager.save_alert("points", str(reward_id), data, quiet_db_notices=True))
    except Exception as e:
        logger.warning("Could not create an alert for the '%s' reward: %s", title, e)
        return False
    if ok:
        logger.warning(
            "Alert Settings: created an alert for the '%s' reward, tied to the '%s' overlay "
            "(it was paired by name before); it lasts %gs",
            title, stem, seconds,
        )
    return ok
