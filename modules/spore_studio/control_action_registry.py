#!/usr/bin/env python3
# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""
Curated control actions for Spore Studio template dynamic_controls.

Each action defines how Source Controls / in-template controls dispatch
at runtime (handler kind + optional parameter schema).
"""

from __future__ import annotations

from typing import Any, Dict, List


def _act(
    action: str,
    label: str,
    *,
    handler: str,
    description: str = "",
    params: List[Dict[str, Any]] | None = None,
) -> Dict[str, Any]:
    return {
        "action": action,
        "label": label,
        "handler": handler,
        "description": description,
        "params": params or [],
    }


_CONTROL_ACTIONS: List[Dict[str, Any]] = [
    _act("pause_alerts", "Pause alerts", handler="global_socket"),
    _act("resume_alerts", "Resume alerts", handler="global_socket"),
    _act("toggle_alerts", "Toggle alerts pause", handler="global_socket"),
    _act("skip_alert", "Skip current alert", handler="global_socket"),
    _act("clear_alert_queue", "Clear alert queue", handler="global_socket"),
    _act("refresh_alerts", "Refresh alerts", handler="global_socket"),
    _act("qa_next", "Q&A: show next question", handler="global_socket",
         description="Answers the question on screen and shows the next one in the Q&A queue."),
    _act("qa_hide", "Q&A: hide question", handler="global_socket",
         description="Takes the Q&A question off screen."),
    _act("qa_approve_next", "Q&A: approve oldest", handler="global_socket",
         description="Approves the oldest question waiting for a mod."),
    _act("instant_replay", "Instant replay", handler="global_socket",
         description="Saves the OBS replay buffer and plays it on Instant replay blocks."),
    _act("instant_replay_last", "Instant replay: play last again", handler="global_socket",
         description="Plays the last saved replay again."),
    _act("spotify_toggle", "Spotify: play / pause", handler="global_socket",
         description="Needs Spotify Premium and a Spotify sign-in that allows control."),
    _act("spotify_next", "Spotify: next song", handler="global_socket"),
    _act("spotify_previous", "Spotify: previous song", handler="global_socket"),
    _act("sr_skip", "Song requests: skip", handler="global_socket",
         description="Skips the song playing (and marks a request as skipped)."),
    _act("sr_clear", "Song requests: clear the list", handler="global_socket",
         description="Removes the waiting requests from Mycelian's list (Spotify's own queue keeps them)."),
    _act("queue_next", "Queue: pick next", handler="global_socket",
         description="Moves the next viewers in the queue to Playing (Chatbot → Queue)."),
    _act("queue_random", "Queue: pick at random", handler="global_socket"),
    _act("queue_open", "Queue: open", handler="global_socket"),
    _act("queue_close", "Queue: close", handler="global_socket"),
    _act("queue_clear", "Queue: clear", handler="global_socket", description="Empties the queue."),
    _act("ad_snooze", "Ads: snooze the next ad", handler="global_socket",
         description="Pushes the next scheduled Twitch ad back 5 minutes (Twitch allows a few snoozes)."),
    _act("ad_run_60", "Ads: run a 60-second ad", handler="global_socket"),
    _act("ad_run_90", "Ads: run a 90-second ad", handler="global_socket"),
    _act("ad_run_180", "Ads: run a 3-minute ad", handler="global_socket"),
    _act("minigame_trivia", "Games: start trivia", handler="global_socket"),
    _act("minigame_marble_race", "Games: start marble race", handler="global_socket"),
    _act("minigame_bar_race", "Games: start bits race", handler="global_socket"),
    _act("minigame_skip", "Games: skip ahead", handler="global_socket",
         description="Ends the join phase, the current question or the bits race now."),
    _act("minigame_plinko", "Games: start Plinko", handler="global_socket"),
    _act("minigame_stop", "Games: stop", handler="global_socket"),
    _act(
        "counter_adjust",
        "Adjust counter",
        handler="counter_adjust",
        description="Increment, decrement, set, or reset a template counter.",
        params=[
            {"key": "target_counter_id", "label": "Counter id", "type": "string"},
            {
                "key": "operation",
                "label": "Operation",
                "type": "select",
                "options": ["increment", "decrement", "set", "reset"],
            },
        ],
    ),
    _act(
        "element_show",
        "Show element",
        handler="element_binding",
        params=[{"key": "element_id", "label": "Element id", "type": "string"}],
    ),
    _act(
        "element_hide",
        "Hide element",
        handler="element_binding",
        params=[{"key": "element_id", "label": "Element id", "type": "string"}],
    ),
    _act(
        "element_toggle",
        "Toggle element",
        handler="element_binding",
        params=[{"key": "element_id", "label": "Element id", "type": "string"}],
    ),
    _act(
        "set_config_value",
        "Set Source Settings value",
        handler="set_config_value",
        params=[
            {"key": "field_id", "label": "Config field id", "type": "string"},
            {"key": "value_key", "label": "Payload value key", "type": "string",
             "default": "value"},
        ],
    ),
    _act(
        "twitch_api_request",
        "Twitch API request",
        handler="twitch_api",
        params=[
            {"key": "endpoint", "label": "Endpoint URL", "type": "string"},
            {"key": "method", "label": "HTTP method", "type": "select",
             "options": ["GET", "POST", "PATCH", "PUT", "DELETE"]},
        ],
    ),
    _act(
        "websocket_emit",
        "Emit custom WebSocket event",
        handler="websocket_emit",
        params=[
            {"key": "event_name", "label": "Event name", "type": "string"},
            {"key": "payload", "label": "Payload JSON", "type": "json"},
        ],
    ),
    _act(
        "streamdeck_forward",
        "Forward Stream Deck action",
        handler="streamdeck_forward",
        params=[
            {"key": "action_name", "label": "Stream Deck key", "type": "string"},
        ],
    ),
    _act(
        "custom_template_action",
        "Custom template socket event",
        handler="template_socket",
        description="Sends <template>_custom_template_action to the overlay; listen for it in Advanced JS.",
        params=[
            # Sent as the event's payload by Source Controls (the control's "data").
            {"key": "data", "label": "Payload JSON", "type": "json"},
        ],
    ),
]

_CONTROL_TYPES: List[Dict[str, Any]] = [
    {"type": "button", "label": "Button"},
    {"type": "toggle", "label": "Toggle"},
    {"type": "text_input", "label": "Text input"},
    {"type": "number_input", "label": "Number input"},
    {"type": "slider", "label": "Slider"},
    {"type": "counter_control", "label": "Counter control"},
    {"type": "timer_control", "label": "Timer control"},
]


# Known (old controls still load) but not offered: nothing runs them yet.
_UNOFFERED_ACTIONS = {"set_config_value"}


def get_control_action_registry() -> Dict[str, Any]:
    return {
        "actions": [dict(a) for a in _CONTROL_ACTIONS if a["action"] not in _UNOFFERED_ACTIONS],
        "control_types": [dict(t) for t in _CONTROL_TYPES],
    }


def get_control_action(action_name: str) -> Dict[str, Any]:
    for row in _CONTROL_ACTIONS:
        if row.get("action") == action_name:
            return dict(row)
    return {}
