#!/usr/bin/env python3
# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""
Curated registry of websocket events that Spore Studio templates can bind to.

The "binding picker" in the editor needs a stable, human-readable list of
events, the payload fields each event exposes, and the actions a bound
element can perform when the event fires. We intentionally do NOT
auto-discover events from ``modules/web_engine.py`` at runtime: most of the
events listed there are internal plumbing (chat backfill, statistics
ingest, Stream Deck control plane, etc.) and would only confuse a user
who is trying to drag-drop an alert overlay.

Add a new entry here when an event is genuinely useful to expose to
overlay authors. The shape is:

::

    {
        "event": "next_alert",
        "label": "Alert (queue)",
        "alert_system": "queue",
        "description": "Fired by the alert processor for queued alerts...",
        "payload": [
            {"key": "alert_type", "label": "Alert type", "type": "string",
             "examples": ["follow", "sub", "raid"]},
            ...
        ],
    }

A field with ``examples`` is offered as a list to pick from in a rule's Filter step. Examples
that are only samples of a name or text (a player, an item, an emote) are marked
``"open_values": True``: there the user types what to look for.

The "actions" list is shared across events (everything an overlay can do
in response is the same — show, hide, set text, animate, etc.).
"""

from __future__ import annotations

from typing import Any, Dict, List


_EVENTS: List[Dict[str, Any]] = [
    {
        "event": "next_alert",
        "label": "Alert (queue)",
        "alert_system": "queue",
        # Alert queue: only overlays named in the alert's queue_holders may answer with
        # alert_playing / alert_complete (the main alerts overlay plus the template overlay
        # the alert is tied to in Alert Settings); bars and counters only watch.
        "description": (
            "Every alert (follows, subs, raids, tips and more) when its turn comes in the "
            "alert queue, one after another. Use it for alerts that show on screen."
        ),
        "payload": [
            {"key": "queue_seq", "label": "Queue completion id", "type": "number",
             "examples": ["1", "2", "3"]},
            {"key": "queue_holders", "label": "Overlay routes allowed to hold the queue",
             "type": "array",
             "examples": ["alerts", "boo game"]},
            {"key": "alert_type", "label": "Alert type", "type": "string",
             "examples": ["follow", "sub", "resub", "giftsub", "bit",
                          "donation", "raid", "hype_train", "point", "streak"]},
            {"key": "username", "label": "Username", "type": "string"},
            {"key": "message", "label": "Message", "type": "string"},
            {"key": "amount", "label": "Amount", "type": "number"},
            {"key": "currency", "label": "Currency", "type": "string"},
            {"key": "tier", "label": "Sub tier", "type": "string",
             "examples": ["1", "2", "3"]},
            {"key": "is_prime", "label": "Subscribed with Prime", "type": "boolean",
             "examples": ["true", "false"]},
            {"key": "cumulative_months", "label": "Cumulative months",
             "type": "number"},
            {"key": "duration_months", "label": "Months paid for at once", "type": "number"},
            {"key": "raider_count", "label": "Raider count", "type": "number"},
            {"key": "amt_cheered", "label": "Bits cheered", "type": "number"},
            {"key": "quantity", "label": "Quantity", "type": "number"},
            {"key": "gift_qty", "label": "Gift sub quantity", "type": "number"},
            {"key": "recipient", "label": "Gift recipient", "type": "string"},
            {"key": "alert_name", "label": "Point reward name", "type": "string"},
            {"key": "point_cost", "label": "Point reward cost", "type": "number"},
            {"key": "streak_count", "label": "Watch streak", "type": "number"},
            {"key": "channel_points_awarded", "label": "Channel points awarded",
             "type": "number"},
            {"key": "level", "label": "Hype train level", "type": "number"},
            {"key": "total", "label": "Hype train total", "type": "number"},
            {"key": "platform", "label": "Platform", "type": "string",
             "examples": ["twitch", "kick", "youtube", "streamlabs", "streamelements"]},
            {"key": "images.avatar", "label": "Viewer's picture", "type": "string", "picture": True},
            {"key": "images.cheermote", "label": "Cheermote picture", "type": "string", "picture": True},
            {"key": "images.cheermote_moving", "label": "Cheermote picture (moving)", "type": "string", "picture": True},
            {"key": "images.badge", "label": "Sub badge picture", "type": "string", "picture": True},
            {"key": "images.reward", "label": "Point reward's picture", "type": "string", "picture": True},
            {"key": "timestamp", "label": "Timestamp", "type": "number"},
            {"key": "event_id", "label": "Event id (unique for each incoming event)", "type": "string"},
            {"key": "gif_dir", "label": "GIF directory", "type": "string"},
            {"key": "gif_name", "label": "GIF file name", "type": "string"},
            {"key": "hold_queue_only", "label": "Main overlay holds timing only",
             "type": "boolean"},
            {"key": "duration", "label": "Hold duration (seconds)",
             "type": "number"},
        ],
    },
    {
        "event": "instant_alert",
        "label": "Alert (instant)",
        "alert_system": "instant",
        "description": (
            "Every alert the moment it arrives, without waiting for its turn in the alert "
            "queue. Use it for sub bars, counters and anything that just updates."
        ),
        "payload": [
            {"key": "alert_type", "label": "Alert type", "type": "string",
             "examples": ["follow", "sub", "resub", "giftsub", "bit",
                          "donation", "raid", "hype_train", "point", "streak"]},
            {"key": "username", "label": "Username", "type": "string"},
            {"key": "message", "label": "Message", "type": "string"},
            {"key": "amount", "label": "Amount", "type": "number"},
            {"key": "currency", "label": "Currency", "type": "string"},
            {"key": "tier", "label": "Sub tier", "type": "string",
             "examples": ["1", "2", "3"]},
            {"key": "is_prime", "label": "Subscribed with Prime", "type": "boolean",
             "examples": ["true", "false"]},
            {"key": "quantity", "label": "Quantity", "type": "number"},
            {"key": "gift_qty", "label": "Gift sub quantity", "type": "number"},
            {"key": "cumulative_months", "label": "Cumulative months",
             "type": "number"},
            {"key": "duration_months", "label": "Months paid for at once", "type": "number"},
            {"key": "raider_count", "label": "Raider count", "type": "number"},
            {"key": "amt_cheered", "label": "Bits cheered", "type": "number"},
            {"key": "recipient", "label": "Gift recipient", "type": "string"},
            {"key": "alert_name", "label": "Point reward name", "type": "string"},
            {"key": "point_cost", "label": "Point reward cost", "type": "number"},
            {"key": "streak_count", "label": "Watch streak", "type": "number"},
            {"key": "channel_points_awarded", "label": "Channel points awarded",
             "type": "number"},
            {"key": "level", "label": "Hype train level", "type": "number"},
            {"key": "total", "label": "Hype train total", "type": "number"},
            {"key": "platform", "label": "Platform", "type": "string",
             "examples": ["twitch", "kick", "youtube", "streamlabs", "streamelements"]},
            {"key": "images.avatar", "label": "Viewer's picture", "type": "string", "picture": True},
            {"key": "images.cheermote", "label": "Cheermote picture", "type": "string", "picture": True},
            {"key": "images.cheermote_moving", "label": "Cheermote picture (moving)", "type": "string", "picture": True},
            {"key": "images.badge", "label": "Sub badge picture", "type": "string", "picture": True},
            {"key": "images.reward", "label": "Point reward's picture", "type": "string", "picture": True},
            {"key": "timestamp", "label": "Timestamp", "type": "number"},
            {"key": "event_id", "label": "Event id (unique for each incoming event)", "type": "string"},
        ],
    },
    {
        "event": "stream_started",
        "label": "Stream starts",
        "alert_system": "either",
        "description": (
            "You go live on Twitch, YouTube or Kick. With more than one platform it counts once, and coming back "
            "within 10 minutes of a drop isn't a new stream."
        ),
        "payload": [
            {"key": "platform", "label": "Platform", "type": "string", "examples": ["twitch", "youtube", "kick"]},
            {"key": "platform_name", "label": "Platform name", "type": "string", "examples": ["Twitch", "YouTube", "Kick"]},
        ],
    },
    {
        "event": "stream_ended",
        "label": "Stream ends",
        "alert_system": "either",
        "description": "You are no longer live on any platform. Minutes live is how long the stream lasted.",
        "payload": [
            {"key": "platform", "label": "Platform", "type": "string", "examples": ["twitch", "youtube", "kick"]},
            {"key": "platform_name", "label": "Platform name", "type": "string", "examples": ["Twitch", "YouTube", "Kick"]},
            {"key": "minutes", "label": "Minutes live", "type": "number", "examples": ["185"]},
        ],
    },
    {
        "event": "stream_platform_change",
        "label": "Live or offline on one platform",
        "alert_system": "either",
        "description": "Each time Twitch, YouTube or Kick goes live or offline. Live is yes or no.",
        "payload": [
            {"key": "platform", "label": "Platform", "type": "string", "examples": ["twitch", "youtube", "kick"]},
            {"key": "platform_name", "label": "Platform name", "type": "string", "examples": ["Twitch", "YouTube", "Kick"]},
            {"key": "live", "label": "Live", "type": "boolean"},
        ],
    },
    {
        "event": "obs_scene_changed",
        "label": "OBS scene changes",
        "alert_system": "either",
        "description": "OBS switches to another scene. To run only for one scene, pick it under “Only for this scene”.",
        "payload": [
            {"key": "scene", "label": "Scene", "type": "string", "examples": ["Gameplay"], "open_values": True},
            {"key": "previous_scene", "label": "Scene before", "type": "string", "examples": ["Starting soon"], "open_values": True},
        ],
    },
    {
        "event": "obs_recording_started",
        "label": "OBS starts recording",
        "alert_system": "either",
        "description": "A recording starts in OBS.",
        "payload": [{"key": "recording", "label": "Recording", "type": "boolean"}],
    },
    {
        "event": "obs_recording_stopped",
        "label": "OBS stops recording",
        "alert_system": "either",
        "description": "A recording stops in OBS.",
        "payload": [{"key": "recording", "label": "Recording", "type": "boolean", "examples": ["false"]}],
    },
    {
        "event": "obs_mute_changed",
        "label": "Microphone muted or unmuted in OBS",
        "alert_system": "either",
        "description": "An audio source is muted or unmuted in OBS. Muted is yes or no.",
        "payload": [
            {"key": "input", "label": "Audio source", "type": "string", "examples": ["Mic/Aux"], "open_values": True},
            {"key": "muted", "label": "Muted", "type": "boolean"},
        ],
    },
    {
        "event": "timer_tick",
        "label": "Every few minutes",
        "alert_system": "either",
        "description": "Again and again, as often as you set below. The overlay keeps the time itself.",
        "payload": [
            {"key": "count", "label": "How many times so far", "type": "number", "examples": ["3"]},
            {"key": "live", "label": "You are live", "type": "boolean"},
        ],
    },
    {
        "event": "giveaway_start",
        "label": "Giveaway started",
        "alert_system": "either",
        "description": "Fired when entries open (Start giveaway or Reopen entries). Keyword is what viewers type to enter.",
        "payload": [
            {"key": "keyword", "label": "Keyword", "type": "string"},
        ],
    },
    {
        "event": "giveaway_entry",
        "label": "Giveaway entry",
        "alert_system": "either",
        "description": "Fired when a chat user is added to the giveaway pool.",
        "payload": [
            {"key": "username", "label": "Username", "type": "string"},
            {"key": "pool_size", "label": "Pool size", "type": "number"},
            {"key": "pool_entries", "label": "Pool entries (newest first)", "type": "array"},
        ],
    },
    {
        "event": "giveaway_stop",
        "label": "Giveaway entries closed",
        "alert_system": "either",
        "description": "Fired when entries close. The pool stays until a new giveaway.",
        "payload": [],
    },
    {
        "event": "giveaway_clear",
        "label": "Giveaway cleared",
        "alert_system": "either",
        "description": "Fired by New giveaway: the pool and keyword are cleared.",
        "payload": [],
    },
    {
        "event": "giveaway_sync",
        "label": "Giveaway state",
        "alert_system": "either",
        "description": (
            "The whole giveaway at once: sent when an overlay loads or refreshes, and when an "
            "entrant is removed in Mycelian. Use it to rebuild lists and labels."
        ),
        "payload": [
            {"key": "keyword", "label": "Keyword", "type": "string"},
            {"key": "accepting", "label": "Accepting entries", "type": "boolean"},
            {"key": "pool_size", "label": "Pool size", "type": "number"},
            {"key": "pool_entries", "label": "Pool entries (newest first)", "type": "array"},
        ],
    },
    {
        "event": "hype_train_active",
        "label": "Hype train update",
        "alert_system": "either",
        "description": (
            "Fired when a Twitch hype train starts, progresses and ends. Stage is start, "
            "progress or end; Running is no once it ends. Runs out at is when the train ends "
            "unless it gets more contributions."
        ),
        "payload": [
            {"key": "event_type", "label": "Stage", "type": "string", "examples": ["start", "progress", "end"]},
            {"key": "active", "label": "Running", "type": "boolean"},
            {"key": "level", "label": "Level", "type": "number"},
            {"key": "progress", "label": "Progress toward the next level", "type": "number"},
            {"key": "goal", "label": "Points needed for the next level", "type": "number"},
            {"key": "expires_at", "label": "Runs out at", "type": "string"},
            {"key": "conductor_name", "label": "Conductor", "type": "string"},
            {"key": "total_contributions", "label": "Total contributions (end)", "type": "number"},
        ],
    },
    {
        "event": "giveaway_winner",
        "label": "Giveaway winner",
        "alert_system": "either",
        "description": (
            "Fired when winners are drawn. Winners is a list of names; "
            "Pool entries is every name that was in the pool."
        ),
        "payload": [
            {"key": "winners", "label": "Winners", "type": "array"},
            {"key": "pool_size", "label": "Pool size", "type": "number"},
            {"key": "pool_entries", "label": "Pool entries", "type": "array"},
        ],
    },
    {
        "event": "poll_state",
        "label": "Poll update",
        "alert_system": "either",
        "description": (
            "Fired when a chat poll starts, receives a vote, or changes. "
            "Options are ordered by votes, highest first."
        ),
        "payload": [
            {"key": "template", "label": "Template", "type": "string"},
            {"key": "status", "label": "Status", "type": "string",
             "examples": ["idle", "open", "ended"]},
            {"key": "total_votes", "label": "Total votes", "type": "number"},
            {"key": "options", "label": "Options", "type": "array"},
            {"key": "winners", "label": "Winners", "type": "array"},
            {"key": "remaining_seconds", "label": "Seconds remaining", "type": "number"},
        ],
    },
    {
        "event": "poll_ended",
        "label": "Poll ended",
        "alert_system": "either",
        "description": (
            "Fired when a poll is stopped or its timer runs out. "
            "Winners lists every option tied for the most votes."
        ),
        "payload": [
            {"key": "template", "label": "Template", "type": "string"},
            {"key": "status", "label": "Status", "type": "string"},
            {"key": "total_votes", "label": "Total votes", "type": "number"},
            {"key": "options", "label": "Options", "type": "array"},
            {"key": "winners", "label": "Winners", "type": "array"},
        ],
    },
    {
        "event": "minigame_update",
        "label": "Mini-game update",
        "alert_system": "either",
        "description": (
            "Fired whenever a chat mini-game (trivia, marble race, bar race, Plinko) changes: joins, answers, "
            "the next stage, results. Game is empty and Stage is idle when no game runs."
        ),
        "payload": [
            {"key": "kind", "label": "Game", "type": "string", "examples": ["trivia", "marble_race", "bar_race", "plinko"]},
            {"key": "phase", "label": "Stage", "type": "string",
             "examples": ["idle", "joining", "question", "reveal", "racing", "running", "landing", "results"]},
            {"key": "title", "label": "Game name", "type": "string"},
            {"key": "remaining", "label": "Seconds left in this stage", "type": "number"},
            {"key": "players", "label": "Players", "type": "number"},
            {"key": "winners", "label": "Winners", "type": "array"},
            {"key": "message", "label": "Result message", "type": "string"},
        ],
    },
    {
        "event": "viewer_queue_update",
        "label": "Viewer queue update",
        "alert_system": "either",
        "description": (
            "Fired when someone joins or leaves the viewer queue, viewers are picked, or the queue opens or "
            "closes (Chatbot → Queue), and when an overlay loads."
        ),
        "payload": [
            {"key": "open", "label": "Queue open", "type": "boolean"},
            {"key": "size", "label": "People waiting", "type": "number"},
            {"key": "command", "label": "Join command", "type": "string"},
            {"key": "entries", "label": "Waiting (in order)", "type": "array"},
            {"key": "playing", "label": "Playing now", "type": "array"},
        ],
    },
    {
        "event": "ad_schedule_update",
        "label": "Ad schedule update",
        "alert_system": "either",
        "description": (
            "The next Twitch ad and the break in progress, from the ad manager (Chatbot → Ads): every few "
            "seconds while it is on. State is idle, warning (an ad is coming soon) or break."
        ),
        "payload": [
            {"key": "state", "label": "State", "type": "string", "examples": ["idle", "warning", "break"]},
            {"key": "seconds_left", "label": "Seconds to the next ad", "type": "number"},
            {"key": "ad_seconds", "label": "Ad length (seconds)", "type": "number"},
            {"key": "break_left", "label": "Seconds left in the break", "type": "number"},
            {"key": "snoozes", "label": "Snoozes left", "type": "number"},
            {"key": "live", "label": "Live", "type": "boolean"},
        ],
    },
    {
        "event": "song_requests_update",
        "label": "Song requests update",
        "alert_system": "either",
        "description": (
            "Fired when a Spotify song request is added, starts playing, is skipped or removed (Chatbot → Songs), "
            "and when an overlay loads. “A request is playing” is yes while a requested song plays."
        ),
        "payload": [
            {"key": "playing", "label": "A request is playing", "type": "boolean"},
            {"key": "title", "label": "Song", "type": "string"},
            {"key": "artist", "label": "Artist", "type": "string"},
            {"key": "username", "label": "Requested by", "type": "string"},
            {"key": "queued", "label": "Requests waiting", "type": "number"},
            {"key": "upcoming", "label": "Next requests", "type": "array"},
        ],
    },
    {
        "event": "heart_rate_update",
        "label": "Heart rate update",
        "alert_system": "either",
        "description": (
            "Your live heart rate from Pulsoid or HypeRate (Settings → Heart Rate), about once a second. "
            "Heart rate (BPM) is empty when there is no fresh reading."
        ),
        "payload": [
            {"key": "bpm", "label": "Heart rate (BPM)", "type": "number"},
            {"key": "min", "label": "Lowest this session", "type": "number"},
            {"key": "max", "label": "Highest this session", "type": "number"},
            {"key": "avg", "label": "Average this session", "type": "number"},
            {"key": "connected", "label": "Monitor connected", "type": "boolean"},
        ],
    },
    {
        "event": "archipelago_message",
        "label": "Archipelago message",
        "alert_system": "either",
        "description": (
            "Each line of your Archipelago multiworld room's console (Settings → Archipelago): items "
            "found and sent, hints, goals, chat and more. Item fields are empty for other kinds of messages."
        ),
        "payload": [
            {"key": "text", "label": "Whole line", "type": "string",
             "examples": ["Mossling sent Glowberry Tonic to Brightcap (Mossy Hollow Chest)"], "open_values": True},
            {"key": "category", "label": "Kind of message", "type": "string",
             "examples": ["item", "self_item", "hint", "goal", "chat", "join", "countdown", "server", "cheat"]},
            {"key": "sender", "label": "Player who found it (or who spoke)", "type": "string", "examples": ["Mossling"], "open_values": True},
            {"key": "receiver", "label": "Player who gets the item", "type": "string", "examples": ["Brightcap"], "open_values": True},
            {"key": "item", "label": "Item", "type": "string", "examples": ["Glowberry Tonic"], "open_values": True},
            {"key": "item_class", "label": "Item class", "type": "string",
             "examples": ["progression", "useful", "filler", "trap"]},
            {"key": "location", "label": "Location", "type": "string", "examples": ["Mossy Hollow Chest"], "open_values": True},
            {"key": "involves_self", "label": "Involves my slot", "type": "boolean"},
            {"key": "receiver_self", "label": "I get the item", "type": "boolean"},
            {"key": "message", "label": "Chat message", "type": "string"},
            {"key": "event_id", "label": "Event id (unique for each incoming event)", "type": "string"},
        ],
    },
    {
        "event": "instant_replay",
        "label": "Instant replay",
        "alert_system": "either",
        "description": (
            "Fired when Instant replay saves the OBS replay buffer (or replays the last save). "
            "Video address plays the saved clip from Mycelian's overlay server."
        ),
        "payload": [
            {"key": "url", "label": "Video address", "type": "string"},
            {"key": "file_name", "label": "File name", "type": "string"},
            {"key": "id", "label": "Replay id", "type": "string"},
        ],
    },
    {
        "event": "qa_update",
        "label": "Q&A update",
        "alert_system": "either",
        "description": (
            "Fired when the Q&A queue changes (a question asked, approved, shown or hidden) and "
            "when an overlay loads. “A question is on screen” is no when none is showing."
        ),
        "payload": [
            {"key": "showing", "label": "A question is on screen", "type": "boolean"},
            {"key": "username", "label": "Asked by", "type": "string"},
            {"key": "question", "label": "Question", "type": "string"},
            {"key": "queued", "label": "Questions waiting", "type": "number"},
            {"key": "pending", "label": "Questions waiting for approval", "type": "number"},
            {"key": "upcoming", "label": "Next questions", "type": "array"},
        ],
    },
    {
        "event": "prediction_state",
        "label": "Prediction update",
        "alert_system": "either",
        "description": (
            "Fired when a Twitch prediction starts, gets channel points, locks or ends. "
            "Outcomes keep Twitch's order (blue first)."
        ),
        "payload": [
            {"key": "template", "label": "Template", "type": "string"},
            {"key": "status", "label": "Status", "type": "string",
             "examples": ["idle", "active", "locked", "resolved", "canceled"]},
            {"key": "title", "label": "Question", "type": "string"},
            {"key": "outcomes", "label": "Outcomes", "type": "array"},
            {"key": "total_points", "label": "Total points", "type": "number"},
            {"key": "total_users", "label": "Total predictors", "type": "number"},
            {"key": "remaining_seconds", "label": "Seconds until it locks", "type": "number"},
            {"key": "winning_outcome_id", "label": "Winning outcome id", "type": "string"},
        ],
    },
    {
        "event": "prediction_ended",
        "label": "Prediction ended",
        "alert_system": "either",
        "description": (
            "Fired when a Twitch prediction is resolved (Status is resolved, with a winner) "
            "or refunded (Status is canceled)."
        ),
        "payload": [
            {"key": "template", "label": "Template", "type": "string"},
            {"key": "status", "label": "Status", "type": "string", "examples": ["resolved", "canceled"]},
            {"key": "title", "label": "Question", "type": "string"},
            {"key": "outcomes", "label": "Outcomes", "type": "array"},
            {"key": "total_points", "label": "Total points", "type": "number"},
            {"key": "winning_outcome_id", "label": "Winning outcome id", "type": "string"},
        ],
    },
    {
        "event": "twitch_goal_begin",
        "label": "Twitch goal started",
        "alert_system": "either",
        "description": "Fired when a Creator Goal starts on your Twitch channel.",
        "payload": [
            {"key": "id", "label": "Goal id", "type": "string"},
            {"key": "type", "label": "Goal type", "type": "string",
             "examples": ["follower", "subscription", "subscription_count", "new_subscription", "new_subscription_count"]},
            {"key": "description", "label": "Description", "type": "string"},
            {"key": "current_amount", "label": "Current amount", "type": "number"},
            {"key": "target_amount", "label": "Target amount", "type": "number"},
            {"key": "percent", "label": "Percent of target", "type": "number"},
            {"key": "is_achieved", "label": "Achieved", "type": "boolean"},
            {"key": "status", "label": "Status", "type": "string", "examples": ["active", "ended"]},
            {"key": "started_at", "label": "Started (unix time)", "type": "number"},
            {"key": "ended_at", "label": "Ended (unix time)", "type": "number"},
        ],
    },
    {
        "event": "twitch_goal_progress",
        "label": "Twitch goal progress",
        "alert_system": "either",
        "description": "Fired when a Twitch Creator Goal's current amount changes.",
        "payload": [
            {"key": "id", "label": "Goal id", "type": "string"},
            {"key": "type", "label": "Goal type", "type": "string",
             "examples": ["follower", "subscription", "subscription_count", "new_subscription", "new_subscription_count"]},
            {"key": "description", "label": "Description", "type": "string"},
            {"key": "current_amount", "label": "Current amount", "type": "number"},
            {"key": "target_amount", "label": "Target amount", "type": "number"},
            {"key": "percent", "label": "Percent of target", "type": "number"},
            {"key": "is_achieved", "label": "Achieved", "type": "boolean"},
            {"key": "status", "label": "Status", "type": "string", "examples": ["active", "ended"]},
            {"key": "started_at", "label": "Started (unix time)", "type": "number"},
            {"key": "ended_at", "label": "Ended (unix time)", "type": "number"},
        ],
    },
    {
        "event": "twitch_goal_end",
        "label": "Twitch goal ended",
        "alert_system": "either",
        "description": "Fired when a Twitch Creator Goal ends (achieved or not).",
        "payload": [
            {"key": "id", "label": "Goal id", "type": "string"},
            {"key": "type", "label": "Goal type", "type": "string",
             "examples": ["follower", "subscription", "subscription_count", "new_subscription", "new_subscription_count"]},
            {"key": "description", "label": "Description", "type": "string"},
            {"key": "current_amount", "label": "Current amount", "type": "number"},
            {"key": "target_amount", "label": "Target amount", "type": "number"},
            {"key": "percent", "label": "Percent of target", "type": "number"},
            {"key": "is_achieved", "label": "Achieved", "type": "boolean"},
            {"key": "status", "label": "Status", "type": "string", "examples": ["active", "ended"]},
            {"key": "started_at", "label": "Started (unix time)", "type": "number"},
            {"key": "ended_at", "label": "Ended (unix time)", "type": "number"},
        ],
    },
    {
        "event": "twitch_goal_sync",
        "label": "Twitch goal (current state)",
        "alert_system": "either",
        "description": "Sent to an overlay that asks for the current goals: one per active Twitch Creator Goal.",
        "payload": [
            {"key": "id", "label": "Goal id", "type": "string"},
            {"key": "type", "label": "Goal type", "type": "string",
             "examples": ["follower", "subscription", "subscription_count", "new_subscription", "new_subscription_count"]},
            {"key": "description", "label": "Description", "type": "string"},
            {"key": "current_amount", "label": "Current amount", "type": "number"},
            {"key": "target_amount", "label": "Target amount", "type": "number"},
            {"key": "percent", "label": "Percent of target", "type": "number"},
            {"key": "is_achieved", "label": "Achieved", "type": "boolean"},
            {"key": "status", "label": "Status", "type": "string", "examples": ["active", "ended"]},
            {"key": "started_at", "label": "Started (unix time)", "type": "number"},
            {"key": "ended_at", "label": "Ended (unix time)", "type": "number"},
        ],
    },
    {
        "event": "spotify_data_update",
        "label": "Now playing (Spotify)",
        "alert_system": "either",
        "description": "Fired when the Spotify track or playback position changes.",
        "payload": [
            {"key": "track_name", "label": "Track name", "type": "string"},
            {"key": "artist_name", "label": "Artist", "type": "string"},
            {"key": "album_image_url", "label": "Album art URL", "type": "string"},
            {"key": "progress_percentage", "label": "Progress (percent)", "type": "number"},
        ],
    },
    {
        "event": "steam_data_update",
        "label": "Steam game & achievements",
        "alert_system": "either",
        "description": (
            "Fired about every 15 seconds with the tracked Steam profile, the game it is playing "
            "and that game's achievements."
        ),
        "payload": [
            {"key": "persona_name", "label": "Profile name", "type": "string"},
            {"key": "avatar_url", "label": "Profile picture URL", "type": "string"},
            {"key": "persona_state", "label": "Status (Online, Away...)", "type": "string"},
            {"key": "current_game_name", "label": "Game name", "type": "string"},
            {"key": "current_game_art_url", "label": "Game art URL", "type": "string"},
            {"key": "achievement_counts.unlocked", "label": "Achievements unlocked", "type": "number"},
            {"key": "achievement_counts.total", "label": "Achievements in the game", "type": "number"},
            {"key": "current_game_progress", "label": "Progress (percent)", "type": "number"},
            {"key": "steam_level", "label": "Steam level", "type": "number"},
            {"key": "last_unlock.name", "label": "Latest achievement", "type": "string"},
        ],
    },
    {
        "event": "steam_achievement_unlocked",
        "label": "Steam achievement unlocked",
        "alert_system": "either",
        "description": "Fired once for each new achievement the tracked Steam profile unlocks.",
        "payload": [
            {"key": "name", "label": "Achievement name", "type": "string"},
            {"key": "description", "label": "Description", "type": "string"},
            {"key": "icon_url", "label": "Icon URL", "type": "string"},
            {"key": "global_percent", "label": "Players who have it (percent)", "type": "number"},
            {"key": "game_name", "label": "Game name", "type": "string"},
        ],
    },
    {
        "event": "game_tracker_event",
        "label": "Games Tracker change",
        "alert_system": "either",
        "description": (
            "Fired for each change the Games Tracker finds after its first import: a trophy or achievement "
            "unlocked, a game completed, a new game, a completion milestone, or a game goal that moved "
            "or got done. What happened says which one."
        ),
        "payload": [
            {"key": "kind", "label": "What happened", "type": "string",
             "examples": ["unlock", "completed", "started", "milestone", "goal_progress", "goal_completed"]},
            {"key": "platform", "label": "Platform key", "type": "string", "examples": ["psn", "steam", "retro"]},
            {"key": "platform_name", "label": "Platform", "type": "string", "examples": ["PlayStation", "Steam", "RetroAchievements"]},
            {"key": "game_title", "label": "Game", "type": "string"},
            {"key": "progress", "label": "Completion (percent)", "type": "number"},
            {"key": "earned", "label": "Trophies / achievements earned", "type": "number"},
            {"key": "total", "label": "Trophies / achievements in the game", "type": "number"},
            {"key": "unlock_name", "label": "Trophy / achievement name", "type": "string"},
            {"key": "unlock_grade", "label": "Grade", "type": "string",
             "examples": ["bronze", "silver", "gold", "platinum", "achievement"]},
            {"key": "unlock_description", "label": "Description", "type": "string"},
            {"key": "unlock_rarity", "label": "Players who have it (percent)", "type": "number"},
            {"key": "unlock_icon", "label": "Icon URL", "type": "string"},
            {"key": "unlock_points", "label": "Points (RetroAchievements)", "type": "number"},
            {"key": "unlock_hardcore", "label": "Earned in hardcore mode (RetroAchievements)", "type": "boolean"},
            {"key": "milestone", "label": "Milestone reached (percent)", "type": "number"},
            {"key": "goal_name", "label": "Goal", "type": "string"},
            {"key": "goal_type", "label": "Goal type", "type": "string",
             "examples": ["manual", "complete", "count", "percent", "unlock"]},
            {"key": "goal_current", "label": "Goal: done so far", "type": "number"},
            {"key": "goal_target", "label": "Goal: target", "type": "number"},
            {"key": "goal_progress", "label": "Goal: percent done", "type": "number"},
            {"key": "goals_done", "label": "Goals done in this game", "type": "number"},
            {"key": "goals_total", "label": "Goals in this game", "type": "number"},
            {"key": "all_goals_done", "label": "Every goal of this game done", "type": "boolean"},
            {"key": "event_id", "label": "Event id (unique for each incoming event)", "type": "string"},
        ],
    },
    {
        "event": "game_tracker_game",
        "label": "Games Tracker game",
        "alert_system": "either",
        "description": (
            "Fired with one game whenever its progress or goals change (and when it's edited). The Game panel "
            "block listens to this to stay live."
        ),
        "payload": [
            {"key": "key", "label": "Game key (psn:<NPWR ID> steam:<app ID> or retro:<game ID>)", "type": "string"},
            {"key": "title", "label": "Game", "type": "string"},
            {"key": "platform", "label": "Platform key", "type": "string", "examples": ["psn", "steam", "retro"]},
            {"key": "platform_label", "label": "System", "type": "string", "examples": ["PS5", "Steam", "SNES"], "open_values": True},
            {"key": "progress", "label": "Completion (percent)", "type": "number"},
            {"key": "earned", "label": "Trophies / achievements earned", "type": "number"},
            {"key": "total", "label": "Trophies / achievements in the game", "type": "number"},
            {"key": "completed", "label": "Platinum / 100%", "type": "boolean"},
            {"key": "cover", "label": "Cover image URL", "type": "string"},
            {"key": "goals_total", "label": "Goals", "type": "number"},
            {"key": "goals_done", "label": "Goals done", "type": "number"},
            {"key": "goals_progress", "label": "Goals: average percent done", "type": "number"},
            {"key": "next_goal.name", "label": "Next goal", "type": "string"},
            {"key": "next_goal.progress", "label": "Next goal: percent done", "type": "number"},
            {"key": "speedruns", "label": "Speedrun info (one row per LiveSplit category: category, pb, attempts, finished)",
             "type": "array"},
        ],
    },
    {
        "event": "game_tracker_games",
        "label": "Games Tracker games (reply)",
        "alert_system": "either",
        "description": (
            "The games a Game panel asks for when it loads: the chosen games, every game "
            "with goals, or the last played game, each with its goals."
        ),
        "payload": [
            {"key": "mode", "label": "Which games", "type": "string", "examples": ["selected", "backlog", "current"]},
            {"key": "games", "label": "Games", "type": "array"},
        ],
    },
    {
        "event": "game_tracker_update",
        "label": "Games Tracker totals",
        "alert_system": "either",
        "description": "Fired after each library sync or change with the tracker's totals and the most recently played game.",
        "payload": [
            {"key": "games", "label": "Games tracked", "type": "number"},
            {"key": "psn_games", "label": "PlayStation games", "type": "number"},
            {"key": "steam_games", "label": "Steam games", "type": "number"},
            {"key": "retro_games", "label": "RetroAchievements games", "type": "number"},
            {"key": "platinums", "label": "Platinum trophies", "type": "number"},
            {"key": "perfect", "label": "Perfect games (Steam, RetroAchievements)", "type": "number"},
            {"key": "completed", "label": "Games completed", "type": "number"},
            {"key": "trophies", "label": "Trophies earned", "type": "number"},
            {"key": "achievements", "label": "Achievements earned", "type": "number"},
            {"key": "avg_completion", "label": "Average completion (percent)", "type": "number"},
            {"key": "current.title", "label": "Latest game", "type": "string"},
            {"key": "current.progress", "label": "Latest game completion (percent)", "type": "number"},
            {"key": "backlog", "label": "Backlog: games with goals", "type": "number"},
            {"key": "backlog_active", "label": "Backlog: games with goals still open", "type": "number"},
            {"key": "goals_total", "label": "Goals set", "type": "number"},
            {"key": "goals_done", "label": "Goals done", "type": "number"},
        ],
    },
    {
        "event": "refresh-alerts",
        "label": "Refresh alerts",
        "alert_system": "either",
        "description": (
            "Sent when alert settings change. Use it when something on the "
            "overlay should start over or load its files again."
        ),
        "payload": [],
    },
    {
        "event": "alerts_paused",
        "label": "Alerts paused",
        "alert_system": "either",
        "description": "Sent when the user pauses the alert system.",
        "payload": [
            {"key": "paused", "label": "Paused", "type": "boolean"},
        ],
    },
    {
        "event": "alerts_resumed",
        "label": "Alerts resumed",
        "alert_system": "either",
        "description": "Sent when the user resumes the alert system.",
        "payload": [
            {"key": "paused", "label": "Paused", "type": "boolean"},
        ],
    },
    {
        "event": "pause_status_update",
        "label": "Pause status update",
        "alert_system": "either",
        "description": "Sent each time alerts are paused or resumed, and when Mycelian starts.",
        "payload": [
            {"key": "paused", "label": "Paused", "type": "boolean"},
        ],
    },
    {
        "event": "new-message",
        "label": "Chat message",
        "alert_system": "either",
        "description": (
            "Every chat message from Twitch, YouTube and Kick: who sent it, the message, their "
            "name color, badges, emotes and the kind of message."
        ),
        "payload": [
            {"key": "username", "label": "Username", "type": "string"},
            {"key": "message", "label": "Message text", "type": "string"},
            {"key": "color", "label": "Username color", "type": "string"},
            {"key": "badges", "label": "Badges (csv)", "type": "string"},
            {"key": "emotes", "label": "Emotes (string)", "type": "string"},
            {"key": "message_type", "label": "Message type", "type": "string",
             "examples": ["text", "action", "highlight"]},
            {"key": "userid", "label": "User ID", "type": "string"},
            {"key": "timestamp", "label": "Timestamp", "type": "number"},
            {"key": "event_id", "label": "Event id (unique for each incoming event)", "type": "string"},
            {"key": "platform", "label": "Platform", "type": "string",
             "examples": ["twitch", "kick", "youtube"]},
        ],
    },
    {
        "event": "chat_combo",
        "label": "Chat combo",
        "alert_system": "either",
        "description": (
            "Several viewers sent the same emote, word or short message. Sent for every message that at "
            "least two viewers have in common in the last minute (Twitch, YouTube and Kick)."
        ),
        "payload": [
            {"key": "text", "label": "Emote or word", "type": "string", "examples": ["LUL", "GG"], "open_values": True},
            {"key": "viewers", "label": "Viewers who sent it in the last minute", "type": "number"},
            {"key": "emote", "label": "It is an emote", "type": "boolean"},
            {"key": "username", "label": "Latest viewer", "type": "string"},
            {"key": "platform", "label": "Platform", "type": "string", "examples": ["twitch", "kick", "youtube"]},
        ],
    },
    {
        "event": "bingo_update",
        "label": "Stream bingo",
        "alert_system": "either",
        "description": (
            "The stream bingo round changes: it starts or ends, a square is ticked, a viewer joins or wins."
        ),
        "payload": [
            {"key": "state", "label": "State", "type": "string", "examples": ["open", "over", "idle"]},
            {"key": "title", "label": "Title", "type": "string"},
            {"key": "done", "label": "Squares ticked", "type": "number"},
            {"key": "players", "label": "Viewers playing", "type": "number"},
            {"key": "last_square", "label": "Square ticked last", "type": "string"},
            {"key": "winner", "label": "Latest winner", "type": "string"},
        ],
    },
    {
        "event": "livesplit_update",
        "label": "Speedrun (LiveSplit)",
        "alert_system": "either",
        "description": (
            "Your whole run in LiveSplit: sent when the timer starts, splits, pauses, ends or resets, and every few "
            "seconds in between. Turn it on in Settings → LiveSplit."
        ),
        "payload": [
            {"key": "game", "label": "Game", "type": "string"},
            {"key": "category", "label": "Category", "type": "string"},
            {"key": "attempts", "label": "Attempts", "type": "number"},
            {"key": "phase", "label": "State", "type": "string", "examples": ["NotRunning", "Running", "Paused", "Ended"]},
            {"key": "running", "label": "The timer is running", "type": "boolean"},
            {"key": "current_split", "label": "Current split", "type": "string"},
            {"key": "delta", "label": "Ahead or behind at the last split", "type": "string"},
            {"key": "best_time", "label": "Personal best", "type": "string"},
            {"key": "progress", "label": "Splits done (percent)", "type": "number"},
            {"key": "time_ms", "label": "Timer (milliseconds)", "type": "number"},
            {"key": "connected", "label": "LiveSplit is connected", "type": "boolean"},
        ],
    },
    {
        "event": "livesplit_event",
        "label": "Speedrun moment (LiveSplit)",
        "alert_system": "either",
        "description": "One thing that happened in your run: it starts, you split, a split is a gold, you finish, a new record, a reset.",
        "payload": [
            {"key": "kind", "label": "What happened", "type": "string", "examples": ["started", "split", "gold", "finished", "pb", "reset"]},
            {"key": "game", "label": "Game", "type": "string"},
            {"key": "category", "label": "Category", "type": "string"},
            {"key": "attempts", "label": "Attempts", "type": "number"},
            {"key": "split_name", "label": "Split", "type": "string"},
            {"key": "split_number", "label": "Split number", "type": "number"},
            {"key": "split_count", "label": "Splits in the run", "type": "number"},
            {"key": "time", "label": "Time on the clock", "type": "string"},
            {"key": "time_seconds", "label": "Time in seconds", "type": "number"},
            {"key": "delta", "label": "Ahead or behind", "type": "string"},
            {"key": "delta_seconds", "label": "Ahead or behind in seconds", "type": "number"},
            {"key": "ahead", "label": "Ahead of the personal best", "type": "boolean"},
            {"key": "segment_time", "label": "Time of this split alone", "type": "string"},
            {"key": "gold", "label": "Gold split", "type": "boolean"},
            {"key": "personal_best", "label": "New personal best", "type": "boolean"},
            {"key": "best_time", "label": "Personal best", "type": "string"},
        ],
    },
    {
        "event": "chat_display_banner",
        "label": "Chat banner",
        "alert_system": "either",
        "description": (
            "A banner on the chat overlay, from Twitch announcements, "
            "connectors, the chatbot, giveaways, Source Controls or other "
            "templates. Its style settings win over the chat's Banner Options."
        ),
        "payload": [
            {"key": "message", "label": "Message", "type": "string"},
            {"key": "duration", "label": "Duration (seconds, 0 = permanent)", "type": "number"},
            {"key": "permanent", "label": "Permanent", "type": "boolean"},
            {"key": "source", "label": "Source", "type": "string"},
            {"key": "style.background", "label": "Background override", "type": "string"},
            {"key": "style.background_image", "label": "Background image override", "type": "string"},
            {"key": "style.font", "label": "Font file override", "type": "string"},
            {"key": "style.font_size", "label": "Font size override", "type": "number"},
            {"key": "style.color", "label": "Text color override", "type": "string"},
            {"key": "style.animation", "label": "Animation override", "type": "string"},
        ],
    },
    {
        "event": "chat_add_message",
        "label": "Chat message (connector)",
        "alert_system": "either",
        "description": (
            "A chat message added by the chat template's “Add message” "
            "connector action (handy for bot replies, Stream Deck "
            "shoutouts and so on)."
        ),
        "payload": [
            {"key": "username", "label": "Username", "type": "string"},
            {"key": "message_text", "label": "Message text", "type": "string"},
            {"key": "is_moderator", "label": "Moderator", "type": "boolean"},
        ],
    },
    {
        "event": "message_moderation",
        "label": "Chat moderation event",
        "alert_system": "either",
        "description": (
            "Sent when a moderator deletes a chat message or times out "
            "a user; chat overlays use this to fade or strikethrough "
            "the affected messages."
        ),
        "payload": [
            {"key": "action", "label": "Action", "type": "string",
             "examples": ["delete", "timeout", "ban"]},
            {"key": "user_id", "label": "User ID", "type": "string"},
            {"key": "message_id", "label": "Message ID", "type": "string"},
        ],
    },
    {
        "event": "twitch-api-response",
        "label": "Twitch API call (response)",
        "alert_system": "either",
        "description": (
            "Twitch's answer to a request this overlay sends when it loads. Set the "
            "request on the rule's Source step (Twitch API), then add checks on the "
            "answer, for example Worked is yes."
        ),
        "payload": [],
    },
]


_ACTIONS: List[Dict[str, Any]] = [
    {
        "action": "show",
        "label": "Show element",
        "description": "Make the element visible.",
        "args": [],
    },
    {
        "action": "hide",
        "label": "Hide element",
        "description": "Hide the element.",
        "args": [],
    },
    {
        "action": "toggle",
        "label": "Toggle visibility",
        "description": (
            "Show the element if it is hidden, or hide it if it is visible."
        ),
        "args": [],
    },
    {
        "action": "show_for",
        "label": "Show for N seconds",
        "description": "Make the element visible, then hide it after N seconds.",
        "args": [
            {"key": "seconds", "label": "Seconds", "type": "number",
             "default": 5, "min": 0.1, "max": 600},
            # "motion" (the default) plays the element's own Motion tab entrance / exit.
            {"key": "anim_in", "label": "Entrance animation", "type": "select",
             "options": ["motion", "none", "fade", "slideIn", "scaleIn", "bounce", "typewriter", "flip", "zoom",
                         "spring", "blur"],
             "default": "motion",
             "description": "motion = the element's Motion tab entrance; none = no animation."},
            {"key": "anim_out", "label": "Exit animation", "type": "select",
             "options": ["motion", "none", "fade", "slideOut", "scaleOut", "bounce", "typewriter", "flip", "zoom",
                         "spring", "blur"],
             "default": "motion",
             "description": "motion = the element's Motion tab exit; none = no animation."},
        ],
    },
    {
        "action": "set_text",
        "label": "Set text content",
        "description": (
            "Write a value from the event payload (or a literal string) into "
            "the element's text."
        ),
        "args": [
            {"key": "from_payload", "label": "Payload field", "type": "string",
             "default": "", "description":
             "Payload key whose value is used (e.g. 'username'). "
             "Leave blank to use a literal."},
            {"key": "literal", "label": "Literal text", "type": "string",
             "default": "", "description":
             "Used when 'Payload field' is blank."},
        ],
    },
    {
        "action": "set_image",
        "label": "Set image source",
        "description": "Update an <img> element's src attribute.",
        "args": [
            {"key": "from_payload", "label": "Payload field", "type": "string",
             "default": ""},
            {"key": "literal", "label": "Literal URL", "type": "string",
             "default": ""},
        ],
    },
    {
        "action": "play_audio",
        "label": "Play audio element",
        "description": (
            "Start playback on this element's audio (or nested <audio> "
            "inside a video bundle). Honors Spore Studio volume / fade-in."
        ),
        "args": [
            {"key": "volume", "label": "Volume override (0–1)", "type": "number",
             "default": "", "min": 0, "max": 1, "step": 0.05,
             "description": "Blank = element default"},
            {"key": "fade_in_ms", "label": "Fade-in override (ms)", "type": "number",
             "default": "", "min": 0, "max": 120000,
             "description": "Blank = element default"},
        ],
    },
    {
        "action": "set_visual_src",
        "label": "Set visual source (GIF/video)",
        "description": (
            "Update nested <img> or <video> source URL for a bundled video "
            "element (GIF swaps, etc.). Payload or literal."
        ),
        "args": [
            {"key": "from_payload", "label": "Payload field", "type": "string",
             "default": ""},
            {"key": "literal", "label": "Literal URL", "type": "string",
             "default": ""},
        ],
    },
    {
        "action": "randomize_position",
        "label": "Randomize position within bounds",
        "description": (
            "Set left/top to random integers in pixel bounds. Omit x_max/y_max "
            "(or pass -1) to align with canvas edge minus element width/height."
        ),
        "args": [
            {"key": "x_min", "label": "X min (px)", "type": "number",
             "default": 0},
            {"key": "x_max", "label": "X max (px, -1=canvas)", "type": "number",
             "default": -1},
            {"key": "y_min", "label": "Y min (px)", "type": "number",
             "default": 0},
            {"key": "y_max", "label": "Y max (px, -1=canvas)", "type": "number",
             "default": -1},
        ],
    },
    {
        "action": "set_transform",
        "label": "Set CSS transform",
        "description": "Replace transform with translate / rotate / scale (blank args skipped).",
        "args": [
            {"key": "translate_x", "label": "Translate X (px)", "type": "number"},
            {"key": "translate_y", "label": "Translate Y (px)", "type": "number"},
            {"key": "rotate_deg", "label": "Rotate (degrees)", "type": "number"},
            {"key": "scale", "label": "Scale (uniform)", "type": "number"},
        ],
    },
    {
        "action": "transform_jitter",
        "label": "Random transform jitter",
        "description": (
            "Random translate ±range, rotate ±rotate_range°, and/or "
            "uniform scale in [scale_min, scale_max]."
        ),
        "args": [
            {"key": "rotate_range", "label": "Rotate range (degrees)", "type": "number",
             "default": 0},
            {"key": "translate_range", "label": "Translate range (px)", "type": "number",
             "default": 0},
            {"key": "scale_min", "label": "Scale min", "type": "number"},
            {"key": "scale_max", "label": "Scale max", "type": "number"},
        ],
    },
    {
        "action": "flash_class",
        "label": "Play CSS class animation",
        "description": (
            "Add a class briefly (restart if re-triggered). Try sporeShake or sporePop."
        ),
        "args": [
            {"key": "class_name", "label": "Class name", "type": "string",
             "default": "sporeShake"},
            {"key": "duration_ms", "label": "Hold (ms)", "type": "number",
             "default": 420, "min": 0, "max": 60000},
        ],
    },
    {
        "action": "counter_adjust",
        "label": "Adjust counter",
        "description": (
            "Increment, decrement, set, or reset a Counter block on this "
            "template, picked by its counter id."
        ),
        "args": [
            {"key": "counter_id", "label": "Counter id", "type": "string",
             "default": "", "description": "The Counter block's counter id (Design tab → Content → Counter)."},
            {"key": "operation", "label": "Operation", "type": "select",
             "options": ["increment", "decrement", "set", "reset"],
             "default": "increment"},
            {"key": "delta_kind", "label": "Delta kind", "type": "select",
             "options": ["fixed", "random_int", "random_float", "data_source"],
             "default": "fixed"},
            {"key": "delta_value", "label": "Fixed delta / fallback", "type": "number",
             "default": 1},
            {"key": "delta_source", "label": "Data source id", "type": "string",
             "default": "", "description": "When delta kind is data_source."},
            {"key": "delta_source_id", "label": "Data source detail", "type": "string",
             "default": "", "description": (
                 "Which counter or session statistic, when the data source is "
                 "'counter' or 'stats'.")},
            {"key": "delta_min", "label": "Random min", "type": "number", "default": 1},
            {"key": "delta_max", "label": "Random max", "type": "number", "default": 5},
        ],
    },
    {
        "action": "timer_start",
        "label": "Start timer",
        "description": "Start or resume a timer element's count up/down.",
        "args": [],
    },
    {
        "action": "timer_pause",
        "label": "Pause timer",
        "description": "Pause a timer element.",
        "args": [],
    },
    {
        "action": "timer_reset",
        "label": "Reset timer",
        "description": "Reset a timer element to zero and apply auto-start setting.",
        "args": [],
    },
    {
        "action": "list_add",
        "label": "Add list row",
        "description": (
            "Append a row to this List widget. Uses the event payload, or the "
            "literal text when the payload has no matching fields."
        ),
        "args": [
            {"key": "text", "label": "Literal text", "type": "string",
             "default": "", "description": "Used when the payload has no row text."},
        ],
    },
    {
        "action": "list_clear",
        "label": "Clear list",
        "description": "Remove every row from this List widget.",
        "args": [],
    },
    {
        "action": "wheel_spin",
        "label": "Spin wheel",
        "description": (
            "Spin this Wheel widget. When it stops, the winning label is stored "
            "on window.__sporeLastPayload.wheel and emitted as wheel_result."
        ),
        "args": [],
    },
    {
        "action": "confetti_burst",
        "label": "Burst confetti",
        "description": (
            "Fire one burst from this Confetti block, using its own count, "
            "duration, spread and colors (sporeConfetti). Bursts can overlap."
        ),
        "args": [],
    },
]


def _annotate_alert_fields() -> None:
    """Tag alert payload fields with the alert types that carry them."""
    from .data_source_registry import ALERT_FIELD_TYPES

    for ev in _EVENTS:
        if ev.get("event") not in ("next_alert", "instant_alert"):
            continue
        for field in ev.get("payload", []):
            types = ALERT_FIELD_TYPES.get(field.get("key"))
            if types:
                field["alert_types"] = list(types)


_annotate_alert_fields()

# Alert fields that only steer the alert queue (which overlay may hold it, the completion id,
# the GIF folder): never useful in a rule's checks, text or test event. Field pickers hide
# them (catalog ``plumbing_fields``; each payload row is also tagged ``plumbing``).
PLUMBING_FIELDS = frozenset({"queue_seq", "queue_holders", "gif_dir", "hold_queue_only"})


def _tag_plumbing_fields() -> None:
    for ev in _EVENTS:
        for field in ev.get("payload", []):
            if field.get("key") in PLUMBING_FIELDS:
                field["plumbing"] = True


_tag_plumbing_fields()


def get_event_registry() -> Dict[str, Any]:
    """
    Return the full event + action registry as a JSON-serializable dict.

    Returns:
        A dict with two top-level keys: ``events`` (list of event
        descriptors) and ``actions`` (list of action descriptors).
    """
    events = [dict(event) for event in _EVENTS]
    try:
        from .template_outputs import merge_into_events

        events = merge_into_events(events)
    except Exception:  # pragma: no cover - discovery must never break the picker
        pass
    return {
        "events": events,
        "actions": [dict(action) for action in _ACTIONS],
    }


def get_event(event_name: str) -> Dict[str, Any]:
    """Return a single event descriptor by name, or an empty dict if unknown."""
    for ev in _EVENTS:
        if ev.get("event") == event_name:
            return dict(ev)
    return {}


def get_action(action_name: str) -> Dict[str, Any]:
    """Return a single action descriptor by name, or an empty dict if unknown."""
    for act in _ACTIONS:
        if act.get("action") == action_name:
            return dict(act)
    return {}
