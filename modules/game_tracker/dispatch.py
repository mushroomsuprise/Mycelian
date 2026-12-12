# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Send Games Tracker changes to Statistics, the chatbot, connectors and overlays.

Each change is one event on the event bus, so every destination is isolated: one failing
never stops the others or the sync that found the change. Only changes after the silent
first import ever get here.
"""

from __future__ import annotations

import logging
from typing import Any, Dict, Iterable, List

from .models import GameEvent, TrackerSettings

logger = logging.getLogger(__name__)

# GameEvent.kind -> chatbot / connector event type
EVENT_TYPES = {
    "unlock": "game_unlock",
    "completed": "game_completed",
    "started": "game_started",
    "milestone": "game_milestone",
    "goal_progress": "game_goal_progress",
    "goal_completed": "game_goal_completed",
}
CONNECTOR_SOURCE = "game_tracker"


def build_payloads(event: GameEvent, settings: TrackerSettings) -> Dict[str, Any]:
    """What each destination gets for one change (event-bus payloads, see modules.events.sinks)."""
    from ..events.sinks import connector_event

    event_type = EVENT_TYPES[event.kind]
    payloads: Dict[str, Any] = {"socket": [("game_tracker_event", event.fields_for_events())]}
    if settings.record_stats:
        payloads["stats"] = [("record_game_event", [event], {})]
    if settings.send_events:
        payloads["chatbot_events"] = {
            "events": [(event_type, event.fields_for_events())],
            "lane": "inline",
            "add_origin": False,
            "default_targets": ["twitch"],
        }
        payloads["connector"] = {"events": [connector_event(CONNECTOR_SOURCE, event_type, event.fields_for_events())]}
    return payloads


def dispatch(events: Iterable[GameEvent], settings: TrackerSettings, store=None) -> List[GameEvent]:
    """Fan the changes out and log them in the tracker's history. Returns the events sent."""
    sent = [e for e in events if e.kind in EVENT_TYPES]
    if not sent:
        return []
    if store is not None:
        try:
            store.record_events(sent)
        except Exception:
            logger.warning("Games Tracker: couldn't save change history", exc_info=True)
    from ..events import Event, publish

    for event in sent:
        try:
            publish(Event(platform=CONNECTOR_SOURCE, kind=event.kind, payloads=build_payloads(event, settings)))
        except Exception:
            logger.debug("Games Tracker: couldn't send %s for %s", event.kind, event.game_id, exc_info=True)
    logger.info("Games Tracker: %d change(s) sent", len(sent))
    return sent
