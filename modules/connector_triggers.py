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
from dataclasses import dataclass, field, fields
from typing import Any, Dict, List, Optional, Tuple

from .coerce import float_or as _number
from .connector_core import BaseTrigger, TriggerType
from .hotkey_listener import normalize_hotkey_combo

logger = logging.getLogger(__name__)


@dataclass
class TwitchBitsTrigger(BaseTrigger):
    """Trigger for Twitch bits/cheers events"""

    def __post_init__(self):
        self.trigger_type = TriggerType.TWITCH_BITS

    def should_trigger(self, event_data: Dict[str, Any]) -> bool:
        """Check if this bits trigger should fire"""
        if event_data.get("event_type") != "twitch_bits":
            return False

        return self.evaluate_conditions(event_data)


@dataclass
class TwitchSubTrigger(BaseTrigger):
    """Trigger for Twitch subscription events"""

    def __post_init__(self):
        self.trigger_type = TriggerType.TWITCH_SUB

    def should_trigger(self, event_data: Dict[str, Any]) -> bool:
        """Check if this subscription trigger should fire"""
        if event_data.get("event_type") != "twitch_sub":
            return False

        return self.evaluate_conditions(event_data)


@dataclass
class TwitchResubTrigger(BaseTrigger):
    """Trigger for Twitch resubscription events"""

    def __post_init__(self):
        self.trigger_type = TriggerType.TWITCH_RESUB

    def should_trigger(self, event_data: Dict[str, Any]) -> bool:
        """Check if this resubscription trigger should fire"""
        if event_data.get("event_type") != "twitch_resub":
            return False

        return self.evaluate_conditions(event_data)


@dataclass
class TwitchGiftSubTrigger(BaseTrigger):
    """Trigger for Twitch gift subscription events"""

    def __post_init__(self):
        self.trigger_type = TriggerType.TWITCH_GIFTSUB

    def should_trigger(self, event_data: Dict[str, Any]) -> bool:
        """Check if this gift subscription trigger should fire"""
        if event_data.get("event_type") != "twitch_giftsub":
            return False

        return self.evaluate_conditions(event_data)


@dataclass
class TwitchFollowTrigger(BaseTrigger):
    """Trigger for Twitch follow events"""

    def __post_init__(self):
        self.trigger_type = TriggerType.TWITCH_FOLLOW

    def should_trigger(self, event_data: Dict[str, Any]) -> bool:
        """Check if this follow trigger should fire"""
        if event_data.get("event_type") != "twitch_follow":
            return False

        return self.evaluate_conditions(event_data)


@dataclass
class TwitchRaidTrigger(BaseTrigger):
    """Trigger for Twitch raid events"""

    def __post_init__(self):
        self.trigger_type = TriggerType.TWITCH_RAID

    def should_trigger(self, event_data: Dict[str, Any]) -> bool:
        """Check if this raid trigger should fire"""
        if event_data.get("event_type") != "twitch_raid":
            return False

        return self.evaluate_conditions(event_data)


@dataclass
class TwitchPointsTrigger(BaseTrigger):
    """Trigger for Twitch channel points redemption events"""

    def __post_init__(self):
        self.trigger_type = TriggerType.TWITCH_POINTS

    def should_trigger(self, event_data: Dict[str, Any]) -> bool:
        """Check if this points trigger should fire"""
        if event_data.get("event_type") != "twitch_points":
            return False

        return self.evaluate_conditions(event_data)


@dataclass
class TwitchChatMessageTrigger(BaseTrigger):
    """Trigger for Twitch chat message events"""

    def __post_init__(self):
        self.trigger_type = TriggerType.TWITCH_CHAT_MESSAGE

    def should_trigger(self, event_data: Dict[str, Any]) -> bool:
        """Check if this chat message trigger should fire"""
        if event_data.get("event_type") != "twitch_chat_message":
            return False

        return self.evaluate_conditions(event_data)


@dataclass
class YouTubeChatMessageTrigger(BaseTrigger):
    def __post_init__(self):
        self.trigger_type = TriggerType.YOUTUBE_CHAT_MESSAGE

    def should_trigger(self, event_data: Dict[str, Any]) -> bool:
        if event_data.get("event_type") != "youtube_chat_message":
            return False
        return self.evaluate_conditions(event_data)


@dataclass
class YouTubeMemberTrigger(BaseTrigger):
    def __post_init__(self):
        self.trigger_type = TriggerType.YOUTUBE_MEMBER

    def should_trigger(self, event_data: Dict[str, Any]) -> bool:
        if event_data.get("event_type") != "youtube_member":
            return False
        return self.evaluate_conditions(event_data)


@dataclass
class YouTubeMemberMilestoneTrigger(BaseTrigger):
    def __post_init__(self):
        self.trigger_type = TriggerType.YOUTUBE_MEMBER_MILESTONE

    def should_trigger(self, event_data: Dict[str, Any]) -> bool:
        if event_data.get("event_type") != "youtube_member_milestone":
            return False
        return self.evaluate_conditions(event_data)


@dataclass
class YouTubeGiftMembershipTrigger(BaseTrigger):
    def __post_init__(self):
        self.trigger_type = TriggerType.YOUTUBE_GIFT_MEMBERSHIP

    def should_trigger(self, event_data: Dict[str, Any]) -> bool:
        if event_data.get("event_type") != "youtube_gift_membership":
            return False
        return self.evaluate_conditions(event_data)


@dataclass
class YouTubeSuperChatTrigger(BaseTrigger):
    def __post_init__(self):
        self.trigger_type = TriggerType.YOUTUBE_SUPERCHAT

    def should_trigger(self, event_data: Dict[str, Any]) -> bool:
        if event_data.get("event_type") != "youtube_superchat":
            return False
        return self.evaluate_conditions(event_data)


@dataclass
class YouTubeSuperStickerTrigger(BaseTrigger):
    def __post_init__(self):
        self.trigger_type = TriggerType.YOUTUBE_SUPERSTICKER

    def should_trigger(self, event_data: Dict[str, Any]) -> bool:
        if event_data.get("event_type") != "youtube_supersticker":
            return False
        return self.evaluate_conditions(event_data)


@dataclass
class TwitchHypeTrainStartTrigger(BaseTrigger):
    """Trigger for Twitch hype train start events"""

    def __post_init__(self):
        self.trigger_type = TriggerType.TWITCH_HYPE_TRAIN_START

    def should_trigger(self, event_data: Dict[str, Any]) -> bool:
        """Check if this hype train start trigger should fire"""
        if event_data.get("event_type") != "twitch_hype_train_start":
            return False

        return self.evaluate_conditions(event_data)


@dataclass
class TwitchHypeTrainEndTrigger(BaseTrigger):
    """Trigger for Twitch hype train end events"""

    def __post_init__(self):
        self.trigger_type = TriggerType.TWITCH_HYPE_TRAIN_END

    def should_trigger(self, event_data: Dict[str, Any]) -> bool:
        """Check if this hype train end trigger should fire"""
        if event_data.get("event_type") != "twitch_hype_train_end":
            return False

        return self.evaluate_conditions(event_data)


@dataclass
class TwitchStreamOnlineTrigger(BaseTrigger):
    """Trigger for Twitch stream.online events"""

    def __post_init__(self):
        self.trigger_type = TriggerType.TWITCH_STREAM_ONLINE

    def should_trigger(self, event_data: Dict[str, Any]) -> bool:
        if event_data.get("event_type") != "twitch_stream_online":
            return False
        return self.evaluate_conditions(event_data)


@dataclass
class TwitchStreamOfflineTrigger(BaseTrigger):
    """Trigger for Twitch stream.offline events"""

    def __post_init__(self):
        self.trigger_type = TriggerType.TWITCH_STREAM_OFFLINE

    def should_trigger(self, event_data: Dict[str, Any]) -> bool:
        if event_data.get("event_type") != "twitch_stream_offline":
            return False
        return self.evaluate_conditions(event_data)


@dataclass
class TwitchHypeTrainProgressTrigger(BaseTrigger):
    """Trigger for Hype Train progress (every contribution)"""

    def __post_init__(self):
        self.trigger_type = TriggerType.TWITCH_HYPE_TRAIN_PROGRESS

    def should_trigger(self, event_data: Dict[str, Any]) -> bool:
        if event_data.get("event_type") != "twitch_hype_train_progress":
            return False
        return self.evaluate_conditions(event_data)


@dataclass
class TwitchPollBeginTrigger(BaseTrigger):
    """Trigger for a Twitch poll starting"""

    def __post_init__(self):
        self.trigger_type = TriggerType.TWITCH_POLL_BEGIN

    def should_trigger(self, event_data: Dict[str, Any]) -> bool:
        if event_data.get("event_type") != "twitch_poll_begin":
            return False
        return self.evaluate_conditions(event_data)


@dataclass
class TwitchPollEndTrigger(BaseTrigger):
    """Trigger for a Twitch poll ending"""

    def __post_init__(self):
        self.trigger_type = TriggerType.TWITCH_POLL_END

    def should_trigger(self, event_data: Dict[str, Any]) -> bool:
        if event_data.get("event_type") != "twitch_poll_end":
            return False
        return self.evaluate_conditions(event_data)


@dataclass
class TwitchPredictionBeginTrigger(BaseTrigger):
    """Trigger for a Twitch prediction starting"""

    def __post_init__(self):
        self.trigger_type = TriggerType.TWITCH_PREDICTION_BEGIN

    def should_trigger(self, event_data: Dict[str, Any]) -> bool:
        if event_data.get("event_type") != "twitch_prediction_begin":
            return False
        return self.evaluate_conditions(event_data)


@dataclass
class TwitchPredictionLockTrigger(BaseTrigger):
    """Trigger for a Twitch prediction locking (bets closed)"""

    def __post_init__(self):
        self.trigger_type = TriggerType.TWITCH_PREDICTION_LOCK

    def should_trigger(self, event_data: Dict[str, Any]) -> bool:
        if event_data.get("event_type") != "twitch_prediction_lock":
            return False
        return self.evaluate_conditions(event_data)


@dataclass
class TwitchPredictionEndTrigger(BaseTrigger):
    """Trigger for a Twitch prediction resolving or being canceled"""

    def __post_init__(self):
        self.trigger_type = TriggerType.TWITCH_PREDICTION_END

    def should_trigger(self, event_data: Dict[str, Any]) -> bool:
        if event_data.get("event_type") != "twitch_prediction_end":
            return False
        return self.evaluate_conditions(event_data)


@dataclass
class TwitchAdBreakBeginTrigger(BaseTrigger):
    """Trigger for an ad break starting"""

    def __post_init__(self):
        self.trigger_type = TriggerType.TWITCH_AD_BREAK_BEGIN

    def should_trigger(self, event_data: Dict[str, Any]) -> bool:
        if event_data.get("event_type") != "twitch_ad_break_begin":
            return False
        return self.evaluate_conditions(event_data)


@dataclass
class TwitchChannelUpdateTrigger(BaseTrigger):
    """Trigger for the stream title or category changing"""

    def __post_init__(self):
        self.trigger_type = TriggerType.TWITCH_CHANNEL_UPDATE

    def should_trigger(self, event_data: Dict[str, Any]) -> bool:
        if event_data.get("event_type") != "twitch_channel_update":
            return False
        return self.evaluate_conditions(event_data)


@dataclass
class TwitchShoutoutReceivedTrigger(BaseTrigger):
    """Trigger for another channel shouting you out"""

    def __post_init__(self):
        self.trigger_type = TriggerType.TWITCH_SHOUTOUT_RECEIVED

    def should_trigger(self, event_data: Dict[str, Any]) -> bool:
        if event_data.get("event_type") != "twitch_shoutout_received":
            return False
        return self.evaluate_conditions(event_data)


@dataclass
class TwitchCharityDonationTrigger(BaseTrigger):
    """Someone donates to the channel's Twitch charity campaign."""

    def __post_init__(self):
        self.trigger_type = TriggerType.TWITCH_CHARITY_DONATION

    def should_trigger(self, event_data: Dict[str, Any]) -> bool:
        if event_data.get("event_type") != "twitch_charity_donation":
            return False
        return self.evaluate_conditions(event_data)


@dataclass
class TwitchCharityProgressTrigger(BaseTrigger):
    """The Twitch charity campaign total changes."""

    def __post_init__(self):
        self.trigger_type = TriggerType.TWITCH_CHARITY_PROGRESS

    def should_trigger(self, event_data: Dict[str, Any]) -> bool:
        if event_data.get("event_type") != "twitch_charity_progress":
            return False
        return self.evaluate_conditions(event_data)


@dataclass
class TwitchShieldModeTrigger(BaseTrigger):
    """Shield Mode is turned on or off."""

    def __post_init__(self):
        self.trigger_type = TriggerType.TWITCH_SHIELD_MODE

    def should_trigger(self, event_data: Dict[str, Any]) -> bool:
        if event_data.get("event_type") != "twitch_shield_mode":
            return False
        return self.evaluate_conditions(event_data)


@dataclass
class TwitchBanTrigger(BaseTrigger):
    """A viewer is banned or timed out."""

    def __post_init__(self):
        self.trigger_type = TriggerType.TWITCH_BAN

    def should_trigger(self, event_data: Dict[str, Any]) -> bool:
        if event_data.get("event_type") != "twitch_ban":
            return False
        return self.evaluate_conditions(event_data)


@dataclass
class TwitchUnbanTrigger(BaseTrigger):
    """A viewer is unbanned."""

    def __post_init__(self):
        self.trigger_type = TriggerType.TWITCH_UNBAN

    def should_trigger(self, event_data: Dict[str, Any]) -> bool:
        if event_data.get("event_type") != "twitch_unban":
            return False
        return self.evaluate_conditions(event_data)


@dataclass
class TwitchVipChangeTrigger(BaseTrigger):
    """A viewer gets or loses VIP."""

    def __post_init__(self):
        self.trigger_type = TriggerType.TWITCH_VIP_CHANGE

    def should_trigger(self, event_data: Dict[str, Any]) -> bool:
        if event_data.get("event_type") != "twitch_vip_change":
            return False
        return self.evaluate_conditions(event_data)


@dataclass
class TwitchModChangeTrigger(BaseTrigger):
    """A viewer is made a moderator or loses moderator."""

    def __post_init__(self):
        self.trigger_type = TriggerType.TWITCH_MOD_CHANGE

    def should_trigger(self, event_data: Dict[str, Any]) -> bool:
        if event_data.get("event_type") != "twitch_mod_change":
            return False
        return self.evaluate_conditions(event_data)

@dataclass
class DonationTrigger(BaseTrigger):
    """Trigger for donation events from the connector system"""

    def __post_init__(self):
        self.trigger_type = TriggerType.DONATION

    def should_trigger(self, event_data: Dict[str, Any]) -> bool:
        """Check if this donation trigger should fire"""
        if event_data.get("event_type") != "donation":
            return False

        return self.evaluate_conditions(event_data)


@dataclass
class TimerTrigger(BaseTrigger):
    """Trigger for timer-based events.

    The connector scheduler (``ConnectorManager._connector_scheduler_loop``) owns
    the clock: it sends one ``timer`` event per elapsed interval, addressed to
    this connector only (``target_connector_id``), carrying ``timer_id`` (this
    trigger's id) and ``interval_seconds`` (this trigger's interval). The first
    event comes one interval after the connector is enabled / the app starts.
    """

    interval_seconds: int = 60  # How often to trigger (in seconds)

    def __post_init__(self):
        self.trigger_type = TriggerType.TIMER
        try:
            self.interval_seconds = max(1, int(float(self.interval_seconds)))
        except (TypeError, ValueError, OverflowError):
            self.interval_seconds = 60

    def should_trigger(self, event_data: Dict[str, Any]) -> bool:
        """Check if this timer trigger should fire"""
        if event_data.get("event_type") != "timer":
            return False
        tid = event_data.get("timer_id")
        # "test" only stands in for this timer in a test run (sample events).
        allowed = (self.trigger_id, "test") if event_data.get("source") == "test" else (self.trigger_id,)
        if tid and self.trigger_id and tid not in allowed:
            return False
        return self.evaluate_conditions(event_data)


@dataclass
class ScheduleTrigger(BaseTrigger):
    """Trigger for scheduled events (cron-like)"""

    schedule_pattern: str = (
        ""  # Legacy: "M H * * *" daily cron (only minute/hour are read)
    )
    timezone: str = "UTC"  # Legacy, unused: schedules run in local time
    specific_time: str = ""  # Daily "HH:MM" (24-hour, local time)
    # 0=Mon .. 6=Sun; empty = every day
    days_of_week: List[int] = field(default_factory=list)

    def __post_init__(self):
        self.trigger_type = TriggerType.SCHEDULE
        self.days_of_week = normalize_days_of_week(self.days_of_week)

    def should_trigger(self, event_data: Dict[str, Any]) -> bool:
        """Check if this scheduled trigger should fire"""
        if event_data.get("event_type") != "schedule":
            return False

        tid = event_data.get("trigger_id")
        if tid and self.trigger_id and tid != self.trigger_id:
            return False

        return self.evaluate_conditions(event_data)


_DAY_NAMES = {
    "mon": 0, "monday": 0,
    "tue": 1, "tues": 1, "tuesday": 1,
    "wed": 2, "wednesday": 2,
    "thu": 3, "thur": 3, "thurs": 3, "thursday": 3,
    "fri": 4, "friday": 4,
    "sat": 5, "saturday": 5,
    "sun": 6, "sunday": 6,
}


def normalize_days_of_week(days: Any) -> List[int]:
    """Sorted unique weekday numbers (0=Mon..6=Sun) from ints, numeric text or names."""
    if days is None or days == "":
        return []
    if isinstance(days, (str, int)):
        days = [days]
    out = set()
    try:
        items = list(days)
    except TypeError:
        return []
    for item in items:
        if isinstance(item, bool):
            continue
        if isinstance(item, (int, float)):
            value = int(item)
        else:
            text = str(item).strip().lower()
            if text in _DAY_NAMES:
                value = _DAY_NAMES[text]
            else:
                try:
                    value = int(text)
                except ValueError:
                    continue
        if 0 <= value <= 6:
            out.add(value)
    return sorted(out)


def schedule_is_due(trigger: Any, now: Any) -> bool:
    """True when *now* (a local ``datetime``) is the trigger's scheduled minute and day."""
    hhmm = parse_schedule_hhmm(trigger)
    if hhmm is None:
        return False
    hour, minute = hhmm
    if now.hour != hour or now.minute != minute:
        return False
    days = normalize_days_of_week(getattr(trigger, "days_of_week", None))
    return not days or now.weekday() in days


def parse_schedule_hhmm(trigger: Any) -> Optional[Tuple[int, int]]:
    """Parse daily (hour, minute) from schedule_pattern or specific_time.

    Accepts ``HH:MM`` or a 5-field cron ``M H * * *``. Returns None if unparseable.
    """
    specific = str(getattr(trigger, "specific_time", "") or "").strip()
    pattern = str(getattr(trigger, "schedule_pattern", "") or "").strip()
    for text in (specific, pattern):
        if not text:
            continue
        parts = text.split()
        if len(parts) >= 5:
            try:
                minute = int(parts[0])
                hour = int(parts[1])
                if 0 <= hour <= 23 and 0 <= minute <= 59:
                    return hour, minute
            except ValueError:
                pass
        if ":" in text:
            try:
                hour_s, rest = text.strip().split(":", 1)
                hour = int(hour_s)
                minute = int(rest.split()[0])
                if 0 <= hour <= 23 and 0 <= minute <= 59:
                    return hour, minute
            except ValueError:
                pass
    return None


@dataclass
class HotkeyTrigger(BaseTrigger):
    """Trigger for hotkey/key press activation"""

    key_combination: str = ""  # e.g., "ctrl+shift+f", "f5", "alt+tab"
    modifiers: List[str] = (
        None  # List of modifier keys: ["ctrl", "alt", "shift", "cmd"]
    )
    key_code: str = ""  # The main key (e.g., "f", "enter", "space")
    is_global: bool = (
        True  # Whether the hotkey works globally or only when app is focused
    )

    def __post_init__(self):
        self.trigger_type = TriggerType.HOTKEY
        if self.modifiers is None:
            self.modifiers = []

        # Parse key_combination if provided
        if self.key_combination and not self.key_code:
            self._parse_key_combination()

    def _parse_key_combination(self):
        """Parse key combination string into components (normalized)."""
        parts = normalize_hotkey_combo(self.key_combination).split("+")
        parts = [p for p in parts if p]
        if not parts:
            self.modifiers, self.key_code = [], ""
            return
        self.modifiers = parts[:-1]
        self.key_code = parts[-1]

    def combo(self) -> str:
        """Normalized combination this trigger listens for."""
        if self.key_combination:
            return normalize_hotkey_combo(self.key_combination)
        return normalize_hotkey_combo(
            "+".join([*(self.modifiers or []), self.key_code or ""])
        )

    def should_trigger(self, event_data: Dict[str, Any]) -> bool:
        """Check if this hotkey trigger should fire.

        Both sides go through :func:`normalize_hotkey_combo`, so ``"Ctrl + Shift + F"``
        matches a press of ``ctrl+shift+f``. ``is_global`` is kept for stored data
        but not compared (hotkeys are always global).
        """
        if event_data.get("event_type") != "hotkey":
            return False

        pressed = event_data.get("combo")
        if not pressed:
            pressed = "+".join(
                [*(event_data.get("modifiers") or []), str(event_data.get("key_code") or "")]
            )
        expected = self.combo()
        if not expected or normalize_hotkey_combo(pressed) != expected:
            return False

        return self.evaluate_conditions(event_data)


@dataclass
class StreamdeckTrigger(BaseTrigger):
    """Trigger for Stream Deck button activation via the Mycelian plugin."""

    connector_id: str = ""

    def __post_init__(self):
        self.trigger_type = TriggerType.STREAMDECK

    def should_trigger(self, event_data: Dict[str, Any]) -> bool:
        if event_data.get("event_type") != "streamdeck":
            return False
        if not self.connector_id:
            return False
        if event_data.get("connector_id") != self.connector_id:
            return False
        return self.evaluate_conditions(event_data)


@dataclass
class WebhookTrigger(BaseTrigger):
    """Trigger for webhook events"""

    webhook_url: str = ""  # Legacy, unused (see connector_variables.webhook_url)
    secret_key: str = ""  # Required by POST /api/connectors/webhook/<connector_id>

    def __post_init__(self):
        self.trigger_type = TriggerType.WEBHOOK

    def should_trigger(self, event_data: Dict[str, Any]) -> bool:
        """Check if this webhook trigger should fire"""
        if event_data.get("event_type") != "webhook":
            return False

        # Could add webhook signature validation here
        return self.evaluate_conditions(event_data)


@dataclass
class ObsSceneChangedTrigger(BaseTrigger):
    """Fires when OBS program scene changes (WebSocket)."""

    def __post_init__(self):
        self.trigger_type = TriggerType.OBS_SCENE_CHANGED

    def should_trigger(self, event_data: Dict[str, Any]) -> bool:
        if event_data.get("event_type") != "obs_scene_changed":
            return False
        return self.evaluate_conditions(event_data)


@dataclass
class ObsStreamStateTrigger(BaseTrigger):
    """OBS streaming started or stopped.

    OBS reports every step (starting, started, stopping, stopped, reconnecting…).
    Only the finished steps fire unless ``include_transitions`` is on.
    """

    include_transitions: bool = False

    def __post_init__(self):
        self.trigger_type = TriggerType.OBS_STREAM_STATE

    def should_trigger(self, event_data: Dict[str, Any]) -> bool:
        if event_data.get("event_type") != "obs_stream_state":
            return False
        if not self.include_transitions and obs_output_is_transition(event_data):
            return False
        return self.evaluate_conditions(event_data)


@dataclass
class ObsRecordStateTrigger(BaseTrigger):
    """OBS recording started, stopped, paused or resumed.

    Starting/stopping steps only fire when ``include_transitions`` is on.
    """

    include_transitions: bool = False

    def __post_init__(self):
        self.trigger_type = TriggerType.OBS_RECORD_STATE

    def should_trigger(self, event_data: Dict[str, Any]) -> bool:
        if event_data.get("event_type") != "obs_record_state":
            return False
        if not self.include_transitions and obs_output_is_transition(event_data):
            return False
        return self.evaluate_conditions(event_data)


# OBS output steps on the way to a final state (they used to fire the trigger 2-4 times).
_OBS_TRANSITION_STATES = frozenset({"starting", "stopping", "reconnecting", "reconnected"})


def obs_output_is_transition(event_data: Dict[str, Any]) -> bool:
    """True for OBS "…STARTING/STOPPING/RECONNECTING/RECONNECTED" output states."""
    state = str(event_data.get("output_state") or "").strip().lower()
    return state.rsplit("_", 1)[-1] in _OBS_TRANSITION_STATES


@dataclass
class ObsInputMuteTrigger(BaseTrigger):
    """Fires when an OBS audio input mute state toggles."""

    def __post_init__(self):
        self.trigger_type = TriggerType.OBS_INPUT_MUTE

    def should_trigger(self, event_data: Dict[str, Any]) -> bool:
        if event_data.get("event_type") != "obs_input_mute":
            return False
        return self.evaluate_conditions(event_data)


@dataclass
class ObsReplaySavedTrigger(BaseTrigger):
    """Fires when OBS saves the replay buffer to a file."""

    def __post_init__(self):
        self.trigger_type = TriggerType.OBS_REPLAY_SAVED

    def should_trigger(self, event_data: Dict[str, Any]) -> bool:
        if event_data.get("event_type") != "obs_replay_saved":
            return False
        return self.evaluate_conditions(event_data)


@dataclass
class HeartRateTrigger(BaseTrigger):
    """Your heart rate goes above, or drops below, a value (Settings → Heart Rate).

    Fires once per crossing: the previous reading was on the other side of the value."""

    threshold: int = 120
    direction: str = "above"  # above | below

    def __post_init__(self):
        self.trigger_type = TriggerType.HEART_RATE
        try:
            self.threshold = max(1, int(float(self.threshold)))
        except (TypeError, ValueError, OverflowError):
            self.threshold = 120
        if self.direction not in ("above", "below"):
            self.direction = "above"

    def crossed(self, previous: Any, bpm: Any) -> bool:
        try:
            prev, now = float(previous), float(bpm)
        except (TypeError, ValueError):
            return False
        if self.direction == "below":
            return prev > self.threshold >= now
        return prev < self.threshold <= now

    def should_trigger(self, event_data: Dict[str, Any]) -> bool:
        if event_data.get("event_type") != "heart_rate":
            return False
        if not self.crossed(event_data.get("previous_bpm"), event_data.get("bpm")):
            return False
        return self.evaluate_conditions(event_data)


@dataclass
class DiscordMessageTrigger(BaseTrigger):
    """Someone posts in a Discord channel the bot can read (Settings → Discord)."""

    channel: str = ""    # channel ID or name; empty = any channel
    contains: str = ""   # only messages containing this text (case-insensitive); empty = any

    def __post_init__(self):
        self.trigger_type = TriggerType.DISCORD_MESSAGE

    def matches(self, event_data: Dict[str, Any]) -> bool:
        wanted = str(self.channel or "").strip().lstrip("#").lower()
        if wanted and wanted not in (str(event_data.get("channel_id") or "").lower(),
                                     str(event_data.get("channel_name") or "").lower()):
            return False
        needle = str(self.contains or "").strip().casefold()
        return not needle or needle in str(event_data.get("message") or "").casefold()

    def should_trigger(self, event_data: Dict[str, Any]) -> bool:
        if event_data.get("event_type") != "discord_message" or not self.matches(event_data):
            return False
        return self.evaluate_conditions(event_data)


@dataclass
class DiscordMemberJoinTrigger(BaseTrigger):
    """Someone joins a Discord server the bot is in."""

    def __post_init__(self):
        self.trigger_type = TriggerType.DISCORD_MEMBER_JOIN

    def should_trigger(self, event_data: Dict[str, Any]) -> bool:
        if event_data.get("event_type") != "discord_member_join":
            return False
        return self.evaluate_conditions(event_data)


def _platform_trigger_class(event_type: str, doc: str):
    """A trigger that fires for one event type (filters go in its conditions)."""

    def __post_init__(self):
        self.trigger_type = TriggerType(event_type)

    def should_trigger(self, event_data: Dict[str, Any]) -> bool:
        if event_data.get("event_type") != event_type:
            return False
        return self.evaluate_conditions(event_data)

    name = "".join(p.capitalize() for p in event_type.split("_")) + "Trigger"
    cls = type(name, (BaseTrigger,), {"__doc__": doc, "__post_init__": __post_init__,
                                       "should_trigger": should_trigger, "__module__": __name__})
    return dataclass(cls)


# Triggers with no settings of their own: they fire for one event type and are
# narrowed with conditions. Each gets a generated class (e.g. KickFollowTrigger).
SIMPLE_TRIGGER_TYPES = (
    "kick_chat_message",
    "kick_follow",
    "kick_subscription",
    "kick_gift_subscription",
    "kick_host",
    "kick_kicks_gifted",
    "kick_stream_online",
    "kick_stream_offline",
    # Chatbot features
    "giveaway_started",
    "giveaway_entry",
    "giveaway_closed",
    "giveaway_winner",
    "viewer_queue_joined",
    "viewer_queue_picked",
    "qa_question_asked",
    "qa_question_shown",
    "minigame_started",
    "minigame_finished",
    "bingo_started",
    "bingo_square",
    "bingo_won",
    "speedrun_started",
    "speedrun_split",
    "speedrun_gold",
    "speedrun_finished",
    "speedrun_pb",
    "speedrun_reset",
    "song_request_added",
    "song_request_skipped",
    "chatbot_poll_started",
    "chatbot_poll_ended",
    # More platform events
    "twitch_watch_streak",
    "twitch_goal_progress",
    "twitch_goal_end",
    "twitch_sub_ended",
    "twitch_ad_warning",
    "twitch_ad_break_end",
    "youtube_stream_online",
    "youtube_stream_offline",
    "twitch_sub_upgrade",
    "twitch_pay_it_forward",
    "twitch_bits_badge",
    "kick_reward",
    "youtube_gift",
    "spotify_song_changed",
    "alert_started",
    "alert_finished",
    "obs_virtualcam_state",
    "obs_studio_mode",
    "obs_replay_buffer_state",
)
SIMPLE_TRIGGERS = {et: _platform_trigger_class(et, f"Fires for {et} events.") for et in SIMPLE_TRIGGER_TYPES}
globals().update({cls.__name__: cls for cls in SIMPLE_TRIGGERS.values()})
# Older names (Kick was the first user of the generated classes).
PLATFORM_TRIGGER_TYPES = SIMPLE_TRIGGER_TYPES
PLATFORM_TRIGGERS = SIMPLE_TRIGGERS


def _name_matches(wanted: Any, *values: Any) -> bool:
    """True when *wanted* is empty or equals one of *values* (ignoring case and spaces)."""
    want = str(wanted or "").strip().casefold()
    return not want or any(want == str(v or "").strip().casefold() for v in values)


@dataclass
class TemplateOutputTrigger(BaseTrigger):
    """A Spore Studio template reports a result (wheel result, timer finished, goal reached…)."""

    template: str = ""  # template name; empty = any template
    output: str = ""    # result name (e.g. wheel_result); empty = any result

    def __post_init__(self):
        self.trigger_type = TriggerType.TEMPLATE_OUTPUT

    def should_trigger(self, event_data: Dict[str, Any]) -> bool:
        if event_data.get("event_type") != "template_output":
            return False
        if not _name_matches(self.template, event_data.get("template")):
            return False
        if not _name_matches(self.output, event_data.get("output")):
            return False
        return self.evaluate_conditions(event_data)


@dataclass
class VariableChangedTrigger(BaseTrigger):
    """A global variable or counter changes (Set a variable / Change a counter)."""

    variable: str = ""  # variable name; empty = any variable

    def __post_init__(self):
        self.trigger_type = TriggerType.VARIABLE_CHANGED

    def should_trigger(self, event_data: Dict[str, Any]) -> bool:
        if event_data.get("event_type") != "variable_changed":
            return False
        wanted = str(self.variable or "").strip().lower().removeprefix("global.")
        if wanted and wanted != str(event_data.get("variable") or "").lower():
            return False
        return self.evaluate_conditions(event_data)


@dataclass
class ChatSpeedUpTrigger(BaseTrigger):
    """Chat gets much faster than normal (modules/chat_pulse.py). Fires once per crossing."""

    times_faster: float = 3.0
    min_per_minute: int = 20

    def __post_init__(self):
        from .chat_pulse import MIN_RATE, MIN_RATIO

        self.trigger_type = TriggerType.CHAT_SPEED_UP
        self.times_faster = max(MIN_RATIO, _number(self.times_faster, 3.0))
        self.min_per_minute = max(MIN_RATE, int(_number(self.min_per_minute, 20)))

    def _reached(self, per_minute: Any, times: Any) -> bool:
        return _number(per_minute, 0) >= self.min_per_minute and _number(times, 0) >= self.times_faster

    def should_trigger(self, event_data: Dict[str, Any]) -> bool:
        if event_data.get("event_type") != "chat_speed_up":
            return False
        if not self._reached(event_data.get("messages_per_minute"), event_data.get("times_faster")):
            return False
        if self._reached(event_data.get("previous_per_minute"), event_data.get("previous_times_faster")):
            return False
        return self.evaluate_conditions(event_data)


@dataclass
class ChatComboTrigger(BaseTrigger):
    """Several different viewers send the same word, phrase or emote within a few seconds."""

    viewers: int = 5
    seconds: int = 15
    text: str = ""  # only this word, phrase or emote; empty = anything

    def __post_init__(self):
        from .chat_pulse import COMBO_WINDOW_S, MIN_COMBO_VIEWERS

        self.trigger_type = TriggerType.CHAT_COMBO
        self.viewers = max(MIN_COMBO_VIEWERS, int(_number(self.viewers, 5)))
        self.seconds = max(1, min(int(COMBO_WINDOW_S), int(_number(self.seconds, 15))))

    def should_trigger(self, event_data: Dict[str, Any]) -> bool:
        if event_data.get("event_type") != "chat_combo" or not _name_matches(self.text, event_data.get("text")):
            return False
        others = sum(1 for age in event_data.get("recent_ages") or () if _number(age, 1e9) <= self.seconds)
        # Only the message that completes the combo counts, not each one after it.
        own_age = event_data.get("own_age")
        already_counted = own_age is not None and _number(own_age, 1e9) <= self.seconds
        if already_counted or others + 1 != self.viewers:
            return False
        return self.evaluate_conditions(event_data)


def trigger_class_events() -> Dict[str, str]:
    """Class name -> event type for the generated and filtered triggers above."""
    table = {cls.__name__: et for et, cls in SIMPLE_TRIGGERS.items()}
    table["TemplateOutputTrigger"] = "template_output"
    table["VariableChangedTrigger"] = "variable_changed"
    table["ChatSpeedUpTrigger"] = "chat_speed_up"
    table["ChatComboTrigger"] = "chat_combo"
    return table


def _platform_matches(wanted: str, event_data: Dict[str, Any]) -> bool:
    wanted = str(wanted or "").strip().lower()
    return wanted in ("", "any") or str(event_data.get("platform") or "").lower() == wanted


@dataclass
class GameUnlockTrigger(BaseTrigger):
    """A trophy or achievement is unlocked (Games Tracker)."""

    platform: str = ""  # "" any, "psn", "steam" or "retro"
    grade: str = ""  # "" any, bronze / silver / gold / platinum, or "achievement" (Steam)

    def __post_init__(self):
        self.trigger_type = TriggerType.GAME_UNLOCK

    def should_trigger(self, event_data: Dict[str, Any]) -> bool:
        if event_data.get("event_type") != "game_unlock":
            return False
        if not _platform_matches(self.platform, event_data):
            return False
        grade = str(self.grade or "").strip().lower()
        if grade not in ("", "any") and str(event_data.get("unlock_grade") or "").lower() != grade:
            return False
        return self.evaluate_conditions(event_data)


@dataclass
class GameCompletedTrigger(BaseTrigger):
    """A game is completed: platinum (PSN) or every achievement (Steam)."""

    platform: str = ""

    def __post_init__(self):
        self.trigger_type = TriggerType.GAME_COMPLETED

    def should_trigger(self, event_data: Dict[str, Any]) -> bool:
        if event_data.get("event_type") != "game_completed":
            return False
        if not _platform_matches(self.platform, event_data):
            return False
        return self.evaluate_conditions(event_data)


@dataclass
class GameStartedTrigger(BaseTrigger):
    """A game shows up in the library for the first time."""

    platform: str = ""

    def __post_init__(self):
        self.trigger_type = TriggerType.GAME_STARTED

    def should_trigger(self, event_data: Dict[str, Any]) -> bool:
        if event_data.get("event_type") != "game_started":
            return False
        if not _platform_matches(self.platform, event_data):
            return False
        return self.evaluate_conditions(event_data)


@dataclass
class GameMilestoneTrigger(BaseTrigger):
    """A game's completion crosses one of the tracker's milestones (25 / 50 / 75%)."""

    platform: str = ""
    milestone: int = 0  # 0 = any milestone

    def __post_init__(self):
        self.trigger_type = TriggerType.GAME_MILESTONE
        try:
            self.milestone = max(0, int(float(self.milestone or 0)))
        except (TypeError, ValueError, OverflowError):
            self.milestone = 0

    def should_trigger(self, event_data: Dict[str, Any]) -> bool:
        if event_data.get("event_type") != "game_milestone":
            return False
        if not _platform_matches(self.platform, event_data):
            return False
        if self.milestone:
            try:
                if int(float(event_data.get("milestone") or 0)) != self.milestone:
                    return False
            except (TypeError, ValueError, OverflowError):
                return False
        return self.evaluate_conditions(event_data)


@dataclass
class _GameGoalTrigger(BaseTrigger):
    platform: str = ""  # "" any, "psn", "steam" or "retro"
    game: str = ""  # part of the game's name; "" any
    goal: str = ""  # part of the goal's name; "" any
    goal_kind: str = ""  # "" any, "manual", "auto" or a goal kind (complete / count / percent / unlock)

    _EVENT = ""

    def should_trigger(self, event_data: Dict[str, Any]) -> bool:
        from .chatbot_core import game_goal_matches

        if event_data.get("event_type") != self._EVENT:
            return False
        if not _platform_matches(self.platform, event_data):
            return False
        if not game_goal_matches(event_data, self.game, self.goal_kind or "any", self.goal):
            return False
        return self.evaluate_conditions(event_data)


@dataclass
class GameGoalProgressTrigger(_GameGoalTrigger):
    """A game goal moves: a manual count changes, or progress counts toward an automatic goal."""

    _EVENT = "game_goal_progress"

    def __post_init__(self):
        self.trigger_type = TriggerType.GAME_GOAL_PROGRESS


@dataclass
class GameGoalCompletedTrigger(_GameGoalTrigger):
    """A game goal is done."""

    _EVENT = "game_goal_completed"

    def __post_init__(self):
        self.trigger_type = TriggerType.GAME_GOAL_COMPLETED


CONNECTOR_EVENT_TYPES = frozenset(
    {
        "twitch_bits",
        "twitch_sub",
        "twitch_resub",
        "twitch_giftsub",
        "twitch_follow",
        "twitch_raid",
        "twitch_points",
        "twitch_chat_message",
        "twitch_hype_train_start",
        "twitch_hype_train_end",
        "twitch_stream_online",
        "twitch_stream_offline",
        "twitch_hype_train_progress",
        "twitch_poll_begin",
        "twitch_poll_end",
        "twitch_prediction_begin",
        "twitch_prediction_lock",
        "twitch_prediction_end",
        "twitch_ad_break_begin",
        "twitch_channel_update",
        "twitch_shoutout_received",
        "twitch_charity_donation",
        "twitch_charity_progress",
        "twitch_shield_mode",
        "twitch_ban",
        "twitch_unban",
        "twitch_vip_change",
        "twitch_mod_change",
        "youtube_chat_message",
        "youtube_member",
        "youtube_member_milestone",
        "youtube_gift_membership",
        "youtube_superchat",
        "youtube_supersticker",
        "donation",
        # timer, schedule, webhook, hotkey and streamdeck are left out: each one
        # belongs to a single connector (a key, a button, a timer), so "Any event"
        # connectors never run for another connector's key press or timer.
        "obs_scene_changed",
        "obs_stream_state",
        "obs_record_state",
        "obs_input_mute",
        "obs_replay_saved",
        # heart_rate is left out on purpose: a reading arrives about once a second, so
        # "Any event" connectors would run constantly. Its own trigger still gets it.
        "discord_message",
        "discord_member_join",
        "kick_chat_message",
        "kick_follow",
        "kick_subscription",
        "kick_gift_subscription",
        "kick_host",
        "kick_kicks_gifted",
        "kick_stream_online",
        "kick_stream_offline",
        "game_unlock",
        "game_completed",
        "game_started",
        "game_milestone",
        "game_goal_progress",
        "game_goal_completed",
        "giveaway_started",
        "giveaway_entry",
        "giveaway_closed",
        "giveaway_winner",
        "viewer_queue_joined",
        "viewer_queue_picked",
        "qa_question_asked",
        "qa_question_shown",
        "minigame_started",
        "minigame_finished",
        "bingo_started",
        "bingo_square",
        "bingo_won",
        "speedrun_started",
        "speedrun_split",
        "speedrun_gold",
        "speedrun_finished",
        "speedrun_pb",
        "speedrun_reset",
        "song_request_added",
        "song_request_skipped",
        "chatbot_poll_started",
        "chatbot_poll_ended",
        "twitch_watch_streak",
        "twitch_goal_progress",
        "twitch_goal_end",
        "twitch_sub_ended",
        "twitch_ad_warning",
        "twitch_ad_break_end",
        "youtube_stream_online",
        "youtube_stream_offline",
        "twitch_sub_upgrade",
        "twitch_pay_it_forward",
        "twitch_bits_badge",
        "kick_reward",
        "youtube_gift",
        "spotify_song_changed",
        "obs_virtualcam_state",
        "obs_studio_mode",
        "obs_replay_buffer_state",
        # Left out: template_output (some results, like counter changes, can come
        # many times a second), alert_started / alert_finished (every alert is
        # already its own event) and variable_changed (connectors cause it, so
        # "Any event" connectors would answer their own changes). chat_speed_up and
        # chat_combo repeat while chat is busy; only their own triggers can tell which counts.
    }
)


@dataclass
class AnyTrigger(BaseTrigger):
    """Fires on any connector-processed event type."""

    def __post_init__(self):
        self.trigger_type = TriggerType.ANY

    def should_trigger(self, event_data: Dict[str, Any]) -> bool:
        if event_data.get("event_type") not in CONNECTOR_EVENT_TYPES:
            return False
        # Internal clock ticks and events addressed to one connector (timer,
        # schedule, webhook) are not "any event"; the manager also routes
        # addressed events only to their target.
        if event_data.get("internal_tick"):
            return False
        return self.evaluate_conditions(event_data)


# Factory function for creating triggers
def create_trigger(
    trigger_type: TriggerType, trigger_id: str, name: str, **kwargs
) -> BaseTrigger:
    """Factory function to create trigger instances"""
    trigger_classes = {
        TriggerType.TWITCH_BITS: TwitchBitsTrigger,
        TriggerType.TWITCH_SUB: TwitchSubTrigger,
        TriggerType.TWITCH_RESUB: TwitchResubTrigger,
        TriggerType.TWITCH_GIFTSUB: TwitchGiftSubTrigger,
        TriggerType.TWITCH_FOLLOW: TwitchFollowTrigger,
        TriggerType.TWITCH_RAID: TwitchRaidTrigger,
        TriggerType.TWITCH_POINTS: TwitchPointsTrigger,
        TriggerType.TWITCH_CHAT_MESSAGE: TwitchChatMessageTrigger,
        TriggerType.TWITCH_HYPE_TRAIN_START: TwitchHypeTrainStartTrigger,
        TriggerType.TWITCH_HYPE_TRAIN_END: TwitchHypeTrainEndTrigger,
        TriggerType.TWITCH_STREAM_ONLINE: TwitchStreamOnlineTrigger,
        TriggerType.TWITCH_STREAM_OFFLINE: TwitchStreamOfflineTrigger,
        TriggerType.TWITCH_HYPE_TRAIN_PROGRESS: TwitchHypeTrainProgressTrigger,
        TriggerType.TWITCH_POLL_BEGIN: TwitchPollBeginTrigger,
        TriggerType.TWITCH_POLL_END: TwitchPollEndTrigger,
        TriggerType.TWITCH_PREDICTION_BEGIN: TwitchPredictionBeginTrigger,
        TriggerType.TWITCH_PREDICTION_LOCK: TwitchPredictionLockTrigger,
        TriggerType.TWITCH_PREDICTION_END: TwitchPredictionEndTrigger,
        TriggerType.TWITCH_AD_BREAK_BEGIN: TwitchAdBreakBeginTrigger,
        TriggerType.TWITCH_CHANNEL_UPDATE: TwitchChannelUpdateTrigger,
        TriggerType.TWITCH_SHOUTOUT_RECEIVED: TwitchShoutoutReceivedTrigger,
        TriggerType.TWITCH_CHARITY_DONATION: TwitchCharityDonationTrigger,
        TriggerType.TWITCH_CHARITY_PROGRESS: TwitchCharityProgressTrigger,
        TriggerType.TWITCH_SHIELD_MODE: TwitchShieldModeTrigger,
        TriggerType.TWITCH_BAN: TwitchBanTrigger,
        TriggerType.TWITCH_UNBAN: TwitchUnbanTrigger,
        TriggerType.TWITCH_VIP_CHANGE: TwitchVipChangeTrigger,
        TriggerType.TWITCH_MOD_CHANGE: TwitchModChangeTrigger,
        TriggerType.YOUTUBE_CHAT_MESSAGE: YouTubeChatMessageTrigger,
        TriggerType.YOUTUBE_MEMBER: YouTubeMemberTrigger,
        TriggerType.YOUTUBE_MEMBER_MILESTONE: YouTubeMemberMilestoneTrigger,
        TriggerType.YOUTUBE_GIFT_MEMBERSHIP: YouTubeGiftMembershipTrigger,
        TriggerType.YOUTUBE_SUPERCHAT: YouTubeSuperChatTrigger,
        TriggerType.YOUTUBE_SUPERSTICKER: YouTubeSuperStickerTrigger,
        TriggerType.DONATION: DonationTrigger,
        TriggerType.TIMER: TimerTrigger,
        TriggerType.SCHEDULE: ScheduleTrigger,
        TriggerType.HOTKEY: HotkeyTrigger,
        TriggerType.STREAMDECK: StreamdeckTrigger,
        TriggerType.WEBHOOK: WebhookTrigger,
        TriggerType.OBS_SCENE_CHANGED: ObsSceneChangedTrigger,
        TriggerType.OBS_STREAM_STATE: ObsStreamStateTrigger,
        TriggerType.OBS_RECORD_STATE: ObsRecordStateTrigger,
        TriggerType.OBS_INPUT_MUTE: ObsInputMuteTrigger,
        TriggerType.OBS_REPLAY_SAVED: ObsReplaySavedTrigger,
        TriggerType.HEART_RATE: HeartRateTrigger,
        TriggerType.DISCORD_MESSAGE: DiscordMessageTrigger,
        TriggerType.DISCORD_MEMBER_JOIN: DiscordMemberJoinTrigger,
        **{TriggerType(et): cls for et, cls in SIMPLE_TRIGGERS.items()},
        TriggerType.TEMPLATE_OUTPUT: TemplateOutputTrigger,
        TriggerType.VARIABLE_CHANGED: VariableChangedTrigger,
        TriggerType.CHAT_SPEED_UP: ChatSpeedUpTrigger,
        TriggerType.CHAT_COMBO: ChatComboTrigger,
        TriggerType.GAME_UNLOCK: GameUnlockTrigger,
        TriggerType.GAME_COMPLETED: GameCompletedTrigger,
        TriggerType.GAME_STARTED: GameStartedTrigger,
        TriggerType.GAME_MILESTONE: GameMilestoneTrigger,
        TriggerType.GAME_GOAL_PROGRESS: GameGoalProgressTrigger,
        TriggerType.GAME_GOAL_COMPLETED: GameGoalCompletedTrigger,
        TriggerType.ANY: AnyTrigger,
    }

    trigger_class = trigger_classes.get(trigger_type)
    if not trigger_class:
        raise ValueError(f"Unknown trigger type: {trigger_type}")

    # Remove trigger_type from kwargs to avoid duplicate parameter
    filtered_kwargs = {k: v for k, v in kwargs.items() if k != "trigger_type"}

    # Drop keys the trigger dataclass does not define (old/foreign stored data)
    allowed = {f.name for f in fields(trigger_class)}
    unexpected = set(filtered_kwargs) - allowed
    if unexpected:
        logger.debug(
            "Ignoring unexpected parameters for %s: %s",
            trigger_type.value,
            sorted(unexpected),
        )
    safe_kwargs = {k: v for k, v in filtered_kwargs.items() if k in allowed}

    return trigger_class(
        trigger_id=trigger_id, name=name, trigger_type=trigger_type, **safe_kwargs
    )
