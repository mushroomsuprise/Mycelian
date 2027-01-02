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

import asyncio
import contextvars
import json
import logging
import threading
import time
from collections import deque
from typing import Any, Deque, Dict, List, Mapping, Optional, Sequence, Tuple

from . import database_manager
from .connector_actions import create_action
from .connector_core import ActionType, Connector, EventData, TriggerType
from .connector_triggers import create_trigger, trigger_class_events
from .hotkey_listener import get_listener
from .hub_safe_lock import HubSafeRLock
from .statistics_manager import get_statistics_manager
from .notification_engine import nav_actions_main_tab, notify, notify_critical

logger = logging.getLogger(__name__)


# Actions that can take seconds or minutes (waiting, web requests, programs).
_LONG_ACTION_TYPES = frozenset({ActionType.WAIT_UNTIL, ActionType.API_CALL, ActionType.EXECUTE_COMMAND})
# Pressing keys for longer than this (a hold, a repeat, a macro with waits) doesn't hold up the queue either.
LONG_KEYS_S = 1.0
# The run beside the queue this code belongs to, also in threads it waits for.
_current_run: "contextvars.ContextVar[Optional[asyncio.Task]]" = contextvars.ContextVar("connector_current_run", default=None)
# Most events a backed-up queue holds before the oldest are dropped.
MAX_QUEUED_EVENTS = 1000
# Events that come in while the connectors are still starting wait here and run once they are up.
MAX_HELD_EVENTS = 200
HELD_EVENT_SECONDS = 120.0


def _runs_long(connector: Connector) -> bool:
    """True when the connector may take a while: a delay, Wait until, web request, command or long key press.

    Such connectors run beside the event queue so other connectors (and later
    events) don't wait for them.
    """
    return _waits(connector) or _key_seconds(connector) > LONG_KEYS_S


def _waits(connector: Connector) -> bool:
    for a in getattr(connector, "actions", None) or []:
        if not getattr(a, "enabled", False):
            continue
        if getattr(a, "action_type", None) in _LONG_ACTION_TYPES:
            return True
        try:
            if float(getattr(a, "delay_seconds", 0) or 0) > 0:
                return True
        except (TypeError, ValueError):
            pass
    return False


def _key_presses(connector: Connector) -> List[Any]:
    return [a for a in getattr(connector, "actions", None) or []
            if getattr(a, "enabled", False) and getattr(a, "action_type", None) == ActionType.KEY_PRESS]


def _key_seconds(connector: Connector) -> float:
    return sum(a.seconds() for a in _key_presses(connector))


def _key_lane(connector: Connector) -> Optional[str]:
    """Runs in the same lane go one after the other, so their keys don't mix: the runs of one connector with
    long key presses, and all macros. None: this connector's runs don't wait for each other."""
    if _waits(connector) or _key_seconds(connector) <= LONG_KEYS_S:
        return None
    macro = any(a.input_type == "macro" for a in _key_presses(connector))
    return "macros" if macro else f"connector:{connector.connector_id}"


_TEST_REASON_TEXT = {
    "conditions": "The sample event didn't pass the conditions, so nothing ran.",
    "game_hook": "The game hook this connector uses isn't ready (game closed or hook off), so nothing ran.",
    "no_trigger": "This connector has no trigger.",
}


def _record_run(
    connector_id: str, info: Dict[str, Any], *, triggered: bool, test: bool, error: str = ""
) -> None:
    """Add a run to the connector's History (see connector_run_history). Never raises."""
    try:
        from .connector_run_history import get_run_history

        get_run_history().record(
            connector_id,
            test=test,
            triggered=triggered,
            reason=str(info.get("reason") or ""),
            failures=list(info.get("failures") or []),
            actions_run=int(info.get("actions_run", 0) or 0),
            error=error,
        )
    except Exception:
        logger.debug("Couldn't record connector run", exc_info=True)


# Class name -> event_type. None means the trigger sees every event (AnyTrigger).
_TRIGGER_EVENT_BY_CLASS = {
    "TwitchBitsTrigger": "twitch_bits",
    "TwitchSubTrigger": "twitch_sub",
    "TwitchResubTrigger": "twitch_resub",
    "TwitchGiftSubTrigger": "twitch_giftsub",
    "TwitchFollowTrigger": "twitch_follow",
    "TwitchRaidTrigger": "twitch_raid",
    "TwitchPointsTrigger": "twitch_points",
    "TwitchChatMessageTrigger": "twitch_chat_message",
    "YouTubeChatMessageTrigger": "youtube_chat_message",
    "YouTubeMemberTrigger": "youtube_member",
    "YouTubeMemberMilestoneTrigger": "youtube_member_milestone",
    "YouTubeGiftMembershipTrigger": "youtube_gift_membership",
    "YouTubeSuperChatTrigger": "youtube_superchat",
    "YouTubeSuperStickerTrigger": "youtube_supersticker",
    "TwitchHypeTrainStartTrigger": "twitch_hype_train_start",
    "TwitchHypeTrainEndTrigger": "twitch_hype_train_end",
    "TwitchStreamOnlineTrigger": "twitch_stream_online",
    "TwitchStreamOfflineTrigger": "twitch_stream_offline",
    "TwitchHypeTrainProgressTrigger": "twitch_hype_train_progress",
    "TwitchPollBeginTrigger": "twitch_poll_begin",
    "TwitchPollEndTrigger": "twitch_poll_end",
    "TwitchPredictionBeginTrigger": "twitch_prediction_begin",
    "TwitchPredictionLockTrigger": "twitch_prediction_lock",
    "TwitchPredictionEndTrigger": "twitch_prediction_end",
    "TwitchAdBreakBeginTrigger": "twitch_ad_break_begin",
    "TwitchChannelUpdateTrigger": "twitch_channel_update",
    "TwitchShoutoutReceivedTrigger": "twitch_shoutout_received",
    "TwitchCharityDonationTrigger": "twitch_charity_donation",
    "TwitchCharityProgressTrigger": "twitch_charity_progress",
    "TwitchShieldModeTrigger": "twitch_shield_mode",
    "TwitchBanTrigger": "twitch_ban",
    "TwitchUnbanTrigger": "twitch_unban",
    "TwitchVipChangeTrigger": "twitch_vip_change",
    "TwitchModChangeTrigger": "twitch_mod_change",
    "DonationTrigger": "donation",
    "TimerTrigger": "timer",
    "ScheduleTrigger": "schedule",
    "HotkeyTrigger": "hotkey",
    "StreamdeckTrigger": "streamdeck",
    "WebhookTrigger": "webhook",
    "ObsSceneChangedTrigger": "obs_scene_changed",
    "ObsStreamStateTrigger": "obs_stream_state",
    "ObsRecordStateTrigger": "obs_record_state",
    "ObsInputMuteTrigger": "obs_input_mute",
    "ObsReplaySavedTrigger": "obs_replay_saved",
    "HeartRateTrigger": "heart_rate",
    "DiscordMessageTrigger": "discord_message",
    "DiscordMemberJoinTrigger": "discord_member_join",
    "KickChatMessageTrigger": "kick_chat_message",
    "KickFollowTrigger": "kick_follow",
    "KickSubscriptionTrigger": "kick_subscription",
    "KickGiftSubscriptionTrigger": "kick_gift_subscription",
    "KickHostTrigger": "kick_host",
    "KickKicksGiftedTrigger": "kick_kicks_gifted",
    "KickStreamOnlineTrigger": "kick_stream_online",
    "KickStreamOfflineTrigger": "kick_stream_offline",
    "GameUnlockTrigger": "game_unlock",
    "GameCompletedTrigger": "game_completed",
    "GameStartedTrigger": "game_started",
    "GameMilestoneTrigger": "game_milestone",
    "GameGoalProgressTrigger": "game_goal_progress",
    "GameGoalCompletedTrigger": "game_goal_completed",
    "AnyTrigger": None,
}
# Generated single-event triggers (Kick, chatbot features, …) and the filtered
# template-result / variable triggers.
_TRIGGER_EVENT_BY_CLASS.update(trigger_class_events())


_SUB_TIER_TRIGGERS = frozenset({"twitch_sub", "twitch_resub", "twitch_giftsub", "any"})


def _migrate_condition_value(trigger_type_value: str, field_name: str, value: Any) -> Any:
    """Old sub-tier conditions compared against plan codes 1000/2000/3000; tier is now 1/2/3."""
    if field_name != "tier" or trigger_type_value not in _SUB_TIER_TRIGGERS:
        return value
    if isinstance(value, bool):
        return value
    try:
        number = int(float(str(value).strip()))
    except (TypeError, ValueError, OverflowError):
        return value
    if number in (1000, 2000, 3000):
        return number // 1000 if isinstance(value, (int, float)) else str(number // 1000)
    return value


def _normalize_join(value: Any) -> str:
    return "or" if str(value or "").strip().lower() == "or" else "and"


def _connector_listens_for(connector: Any, event_type: str) -> bool:
    """Skip triggers that cannot match this event. Unknown triggers still run."""
    trigger = getattr(connector, "trigger", None)
    if trigger is None:
        return False
    expected = _TRIGGER_EVENT_BY_CLASS.get(type(trigger).__name__, "")
    if expected is None or expected == "":
        return True
    return expected == event_type


class ConnectorManager:
    """Manages connectors and processes events through the trigger-action system"""

    def __init__(self):
        self.connectors: Dict[str, Connector] = {}
        self.event_queue: Optional[asyncio.Queue] = None
        self.processing_task = None
        self._scheduler_task = None
        self.connector_thread = None
        self.connector_loop: Optional[asyncio.AbstractEventLoop] = None
        self.is_running = False
        self._stopped = False  # by stop(); before the first start, events are held for it
        self._starting = False  # start() is still reading the connectors
        self._held_events: Deque[Tuple[float, Dict[str, Any]]] = deque(maxlen=MAX_HELD_EVENTS)
        self._lock = HubSafeRLock()
        self.hotkey_listener = get_listener()
        self._loop_mismatch_errors = 0
        self._loop_mismatch_rebuild_at = 0.0
        # True until the stored connectors have been read (a failed read looks
        # like no connectors). They are re-read before the next save.
        self._load_failed = True
        self._save_blocked = False
        self.last_save_ok = True  # result of the last save_connectors()
        # Stored connectors that couldn't be read (unknown trigger, damaged data,
        # newer version). They are written back unchanged on every save so a
        # later edit to another connector never deletes them.
        self._unreadable_raw: Dict[str, Any] = {}
        self._last_deserialize_error = ""
        # Runs going on beside the queue, per connector (cancelled on stop,
        # turn-off, edit and delete), and how many runs of each connector are
        # in progress (a timer doesn't start a new run while one is going).
        self._detached_runs: Dict[str, set] = {}
        self._running: Dict[str, int] = {}
        self._key_lanes: Dict[str, "asyncio.Task[None]"] = {}  # the last run of each _key_lane
        # Scheduler memory survives a pipeline rebuild, so a schedule doesn't
        # fire twice in one minute and timers keep their rhythm.
        self._last_schedule_fire: Dict[str, str] = {}
        self._timer_next: Dict[str, Any] = {}

        # Statistics
        self.stats = {
            "events_processed": 0,
            "triggers_fired": 0,
            "actions_executed": 0,
            "errors": 0,
            "started_at": time.time(),
        }

    def start(self):
        """Start the connector manager"""
        if self.is_running:
            logger.warning("Connector manager is already running")
            return

        self._starting = True
        self.is_running = True
        self._stopped = False
        logger.info("Starting connector manager")

        # Load connectors from database
        try:
            self.load_connectors()
        finally:
            self._starting = False
        # Event processing runs only on the dedicated connector thread
        # (see start_connector_thread); do not attach tasks to NiceGUI's loop.
        self.processing_task = None
        # The loop can be up already: its thread started first, or this is a start after
        # stop(), which dropped the queue. Get events going there (thread-safe).
        loop = self.connector_loop
        if loop is not None and loop.is_running():
            loop.call_soon_threadsafe(self._begin_processing)

    def _begin_processing(self) -> None:
        self.ensure_processing_task()
        self._replay_held_events()

    def _reset_event_pipeline(self, loop: asyncio.AbstractEventLoop) -> None:
        """Bind a fresh queue + single processing task to the connector loop."""
        old_task = self.processing_task
        if old_task is not None and not old_task.done():
            old_task.cancel()
        old_sched = self._scheduler_task
        if old_sched is not None and not old_sched.done():
            old_sched.cancel()
        self.event_queue = asyncio.Queue(maxsize=MAX_QUEUED_EVENTS)
        self.processing_task = loop.create_task(self._process_events())
        self._scheduler_task = loop.create_task(self._connector_scheduler_loop())
        self._loop_mismatch_errors = 0
        loop.call_soon(self._replay_held_events)

    def hold_event(self, event_data: Dict[str, Any]) -> bool:
        """Keep an event that came in before the connector loop runs (app start, or a loop restart).

        Held events run in order once the loop is up; ones that waited too long are dropped. False
        when connectors were stopped. Safe from any thread and never waits.
        """
        if self._stopped:
            return False
        self._held_events.append((time.monotonic(), event_data))
        loop = self.connector_loop
        if self.is_running and loop is not None and loop.is_running() and self.event_queue is not None:
            # The loop came up in the meantime: its own replay may have been just before this one.
            try:
                loop.call_soon_threadsafe(self._replay_held_events)
            except RuntimeError:
                pass  # the loop closed again; its next start replays
        return True

    def _replay_held_events(self) -> None:
        """Queue the held events, oldest first (on the connector loop)."""
        if not self.is_running or self._starting or self.event_queue is None:
            return  # start() replays them
        stale = 0
        while self._held_events:
            held_at, event_data = self._held_events.popleft()
            if time.monotonic() - held_at > HELD_EVENT_SECONDS:
                stale += 1
                continue
            self._put_event_nowait(event_data)
        if stale:
            logger.info("Dropped %d connector events that waited too long for the start", stale)

    def start_connector_thread(self):
        """Start connector processing in a separate thread with its own event loop.

        The loop is supervised: if it stops because of an unexpected error (not a
        normal shutdown), it is restarted with backoff so connectors, Stream Deck
        connector buttons, and OBS-driven triggers come back without the user
        having to restart the whole app.
        """
        def run_connector_loop():
            """Run the connector event processing, restarting on unexpected exit."""
            from .shutdown import is_shutdown_in_progress

            backoff = 1.0
            max_backoff = 30.0
            crashed_once = False

            while not is_shutdown_in_progress():
                loop = None
                try:
                    # Create a fresh event loop for this run
                    loop = asyncio.new_event_loop()
                    asyncio.set_event_loop(loop)
                    self.connector_loop = loop

                    try:
                        from .obs_service import obs_service as _obs_svc

                        _obs_svc.set_connector_loop(loop)
                    except Exception:
                        pass

                    self._reset_event_pipeline(loop)
                    backoff = 1.0  # healthy start resets backoff
                    loop.run_forever()
                except Exception as e:
                    logger.error(f"Error in connector thread: {e}", exc_info=True)
                finally:
                    if self.processing_task is not None and not self.processing_task.done():
                        self.processing_task.cancel()
                    self.processing_task = None
                    if self._scheduler_task is not None and not self._scheduler_task.done():
                        self._scheduler_task.cancel()
                    self._scheduler_task = None
                    self.event_queue = None
                    self.connector_loop = None
                    try:
                        from .obs_service import obs_service as _obs_svc

                        _obs_svc.set_connector_loop(None)
                    except Exception:
                        pass
                    if loop is not None:
                        try:
                            loop.close()
                        except Exception:
                            pass

                # Clean shutdown: stop without restarting.
                if is_shutdown_in_progress():
                    break

                crashed_once = True
                logger.warning(
                    "Connector processing loop stopped unexpectedly; "
                    "restarting in %.0fs",
                    backoff,
                )
                notify_critical(
                    "Connectors are paused while Mycelian restarts them automatically.",
                    source="connectors",
                    title="Connectors stopped unexpectedly",
                    hint="If connectors keep failing to run, restart Mycelian.",
                    dedupe_key="connector:thread_restart",
                    dedupe_cooldown_sec=900.0,
                    actions=nav_actions_main_tab("Connectors"),
                )
                time.sleep(backoff)
                backoff = min(backoff * 2, max_backoff)

            if crashed_once:
                logger.info("Connector processing thread exiting after shutdown")

        # Start the connector processing in a background thread
        self.connector_thread = threading.Thread(
            target=run_connector_loop, daemon=True, name="ConnectorProcessor"
        )
        self.connector_thread.start()
        logger.info("Started connector processing thread")

    def ensure_processing_task(self):
        """Ensure the processing task is running on the connector loop only."""
        if not self.is_running:
            return
        loop = self.connector_loop
        if loop is None or not loop.is_running():
            return
        if (
            self.processing_task is not None
            and not self.processing_task.done()
            and self.event_queue is not None
        ):
            return
        try:
            self._reset_event_pipeline(loop)
            logger.info("Started connector event processing task on connector loop")
        except Exception:
            logger.debug("ensure_processing_task failed", exc_info=True)

    def _schedule_event_on_connector_loop(self, event_data: Dict[str, Any]) -> bool:
        """Enqueue an event on the connector thread's loop (thread-safe)."""
        loop = self.connector_loop
        if loop is None or not loop.is_running() or self.event_queue is None or self._starting:
            return False

        def _put() -> None:
            self._put_event_nowait(event_data)

        loop.call_soon_threadsafe(_put)
        return True

    def _put_event_nowait(self, event_data: Dict[str, Any]) -> None:
        """Queue an event; when the queue is full the oldest event is dropped."""
        queue = self.event_queue
        if queue is None:
            return
        try:
            queue.put_nowait(event_data)
            return
        except asyncio.QueueFull:
            pass
        try:
            dropped = queue.get_nowait()
            queue.task_done()
            logger.warning(
                "Connector event queue is full; dropped the oldest event (%s)",
                (dropped or {}).get("event_type", "unknown") if isinstance(dropped, dict) else "unknown",
            )
        except asyncio.QueueEmpty:
            pass
        try:
            queue.put_nowait(event_data)
        except asyncio.QueueFull:
            logger.warning("Connector event queue is full; dropped %s", event_data.get("event_type", "unknown"))

    async def process_event(self, event_data: Dict[str, Any]) -> bool:
        """Process an event through all enabled connectors"""
        if not self.is_running:
            return False

        loop = self.connector_loop
        if loop is not None and asyncio.get_running_loop() is loop:
            self.ensure_processing_task()
            if self.event_queue is None:
                return False
            self._put_event_nowait(event_data)
            return True
        return self._schedule_event_on_connector_loop(event_data)

    async def stop(self):
        """Stop the connector manager"""
        if not self.is_running:
            return

        self.is_running = False
        self._stopped = True
        self._held_events.clear()
        logger.info("Stopping connector manager")

        if self.processing_task:
            self.processing_task.cancel()
            try:
                await self.processing_task
            except asyncio.CancelledError:
                pass
        self.processing_task = None
        if self._scheduler_task:
            self._scheduler_task.cancel()
            try:
                await self._scheduler_task
            except asyncio.CancelledError:
                pass
        self._scheduler_task = None
        self.event_queue = None
        self.cancel_detached_runs()
        # The loop stops after this: give the runs the moment they need to let go of held keys.
        here = asyncio.get_running_loop()
        ending = [t for group in self._detached_runs.values() for t in group if not t.done() and t.get_loop() is here]
        if ending:
            await asyncio.wait(ending, timeout=1.0)

        # Cancel any active audio restoration tasks and clean up registry
        try:
            from .connector_actions import AudioControlAction

            AudioControlAction.cancel_all_restoration_tasks()
            AudioControlAction.cleanup_audio_change_registry()
        except Exception as e:
            logger.error(f"Error cancelling audio restoration tasks: {e}")

    async def add_event(self, event_data: Dict[str, Any]):
        """Add an event to the processing queue"""
        if not self.is_running:
            logger.warning("Connector manager not running, dropping event")
            return

        loop = self.connector_loop
        if loop is not None and asyncio.get_running_loop() is loop:
            self.ensure_processing_task()
            if self.event_queue is None:
                return
            self._put_event_nowait(event_data)
            logger.debug(
                f"Added event to queue: {event_data.get('event_type', 'unknown')}"
            )
            return
        if self._schedule_event_on_connector_loop(event_data):
            logger.debug(
                f"Scheduled event on connector loop: {event_data.get('event_type', 'unknown')}"
            )
        else:
            logger.warning(
                "Connector loop not ready, dropping event: %s",
                event_data.get("event_type", "unknown"),
            )

    async def _process_events(self):
        """Process events from the queue"""
        logger.info("Event processing started")
        loop = asyncio.get_running_loop()

        while self.is_running:
            try:
                if self.event_queue is None:
                    break
                # Wait for an event with timeout
                try:
                    event_data = await asyncio.wait_for(
                        self.event_queue.get(), timeout=1.0
                    )
                except asyncio.TimeoutError:
                    continue

                # Process the event
                await self._process_single_event(event_data)
                self.stats["events_processed"] += 1
                self._loop_mismatch_errors = 0

            except asyncio.CancelledError:
                break
            except RuntimeError as e:
                if "bound to a different event loop" in str(e):
                    self._loop_mismatch_errors += 1
                    now = time.monotonic()
                    if (
                        self._loop_mismatch_errors == 1
                        or now - self._loop_mismatch_rebuild_at > 30.0
                    ):
                        self._loop_mismatch_rebuild_at = now
                        logger.error(
                            "Connector event queue loop mismatch (%s); rebuilding pipeline",
                            self._loop_mismatch_errors,
                        )
                        try:
                            self._reset_event_pipeline(loop)
                        except Exception:
                            logger.error(
                                "Connector pipeline rebuild failed", exc_info=True
                            )
                    if self._loop_mismatch_errors >= 50:
                        await asyncio.sleep(1.0)
                    continue
                logger.error(f"Error processing event: {e}", exc_info=True)
                self.stats["errors"] += 1
            except Exception as e:
                logger.error(f"Error processing event: {e}", exc_info=True)
                self.stats["errors"] += 1

        logger.info("Event processing stopped")

    def is_connector_running(self, connector_id: str) -> bool:
        """True while a run of this connector is in progress."""
        return self._running.get(connector_id, 0) > 0

    async def _run_connector(self, connector: Connector, event_data: Dict[str, Any]) -> bool:
        """One live run of *connector*; counts it while running and in statistics when it fires."""
        cid = str(getattr(connector, "connector_id", "") or id(connector))
        self._running[cid] = self._running.get(cid, 0) + 1
        info: Dict[str, Any] = {}
        try:
            if isinstance(connector, Connector):
                triggered = await connector.process_event(event_data, run_info=info)
            else:  # stand-ins (tests, plugins) with the plain signature
                triggered = await connector.process_event(event_data)
        except Exception as e:
            _record_run(cid, info, triggered=False, test=False, error=f"It stopped with an error: {e}")
            raise
        finally:
            left = self._running.get(cid, 1) - 1
            if left > 0:
                self._running[cid] = left
            else:
                self._running.pop(cid, None)
        self.stats["actions_executed"] += int(info.get("actions_run", 0) or 0)
        if triggered:
            self.stats["triggers_fired"] += 1
        _record_run(cid, info, triggered=bool(triggered), test=False)
        return triggered

    def _track_connector_trigger(self, connector_name: str, event_data: Dict[str, Any]) -> None:
        from .viewer_directory import who

        try:
            get_statistics_manager().increment_connector_triggers(
                1, username=event_data.get("username"), connector_name=connector_name, **who(event_data)
            )
        except Exception as e:
            logger.error(f"Error tracking connector trigger statistics: {e}")

    def _run_detached(self, connector: Connector, event_data: Dict[str, Any]) -> None:
        loop = asyncio.get_running_loop()
        lane = _key_lane(connector)
        earlier = self._key_lanes.get(lane) if lane else None
        if earlier is not None and (earlier.done() or earlier.get_loop() is not loop):
            earlier = None
        if earlier is not None and len(self._detached_runs.get(connector.connector_id, ())) >= MAX_QUEUED_EVENTS:
            logger.warning("Connector '%s' is too far behind; dropped %s", connector.name, event_data.get("event_type", "unknown"))
            return

        async def run() -> None:
            _current_run.set(asyncio.current_task())
            try:
                if earlier is not None:
                    await asyncio.wait([earlier])
                if await self._run_connector(connector, event_data):
                    self._track_connector_trigger(connector.name, event_data)
            except asyncio.CancelledError:
                logger.info("Stopped a running connector '%s'", connector.name)
            except Exception as e:
                logger.error("Error processing event in connector '%s': %s", connector.name, e, exc_info=True)
                self.stats["errors"] += 1

        tasks = self._detached_runs.setdefault(connector.connector_id, set())
        task = loop.create_task(run())
        tasks.add(task)
        if lane:
            self._key_lanes[lane] = task

        def _done(t: "asyncio.Task[None]", cid: str = connector.connector_id) -> None:
            if lane and self._key_lanes.get(lane) is t:
                self._key_lanes.pop(lane, None)
            group = self._detached_runs.get(cid)
            if group is not None:
                group.discard(t)
                if not group:
                    self._detached_runs.pop(cid, None)

        task.add_done_callback(_done)

    def cancel_detached_runs(self, connector_id: Optional[str] = None) -> int:
        """Stop runs going on beside the queue (all, or one connector's). Thread-safe.

        The run that asks for it goes on: a connector that turns itself off finishes its actions.
        """
        groups = (
            [self._detached_runs.get(connector_id, set())]
            if connector_id is not None
            else list(self._detached_runs.values())
        )
        own = _current_run.get()
        tasks = [t for group in groups for t in list(group) if not t.done() and t is not own]
        if not tasks:
            return 0
        loop = self.connector_loop
        for task in tasks:
            try:
                task_loop = task.get_loop()
            except Exception:
                task_loop = loop
            if task_loop is not None and task_loop.is_running():
                try:
                    if asyncio.get_running_loop() is task_loop:
                        task.cancel()
                        continue
                except RuntimeError:
                    pass
                task_loop.call_soon_threadsafe(task.cancel)
            else:
                task.cancel()
        return len(tasks)

    async def _process_single_event(self, event_data: Dict[str, Any]):
        """Process a single event through all connectors"""
        event_type = event_data.get("event_type", "unknown")
        logger.debug(f"Processing event: {event_type}")

        triggered_connectors = 0
        triggered_connector_names = []

        # Snapshot under lock: UI add/remove mutates this dict from NiceGUI.
        with self._lock:
            connectors = list(self.connectors.items())

        # Events addressed to one connector (timer, schedule, webhook) go only there.
        target = event_data.get("target_connector_id")
        if target:
            connectors = [(cid, c) for cid, c in connectors if cid == target]

        # Process enabled connectors for this event, in the same order.
        for connector_id, connector in connectors:
            # Check if connector is enabled
            if not connector.enabled:
                continue
            if not _connector_listens_for(connector, event_type):
                continue
            if _runs_long(connector):
                # A delay, "Wait until", web request or command can take a while:
                # run it beside the queue so other connectors (and later events)
                # don't wait for it.
                self._run_detached(connector, event_data)
                continue

            try:
                triggered = await self._run_connector(connector, event_data)
                if triggered:
                    triggered_connectors += 1
                    triggered_connector_names.append(connector.name)
                    # Note: action execution count is tracked in the connector

            except Exception as e:
                logger.error(
                    f"Error processing event in connector '{connector.name}': {e}",
                    exc_info=True,
                )
                self.stats["errors"] += 1

        # Track statistics for triggered connectors
        if triggered_connectors > 0:
            # Track each individual connector that was triggered
            for connector_name in triggered_connector_names:
                self._track_connector_trigger(connector_name, event_data)
            logger.debug(
                f"Tracked {triggered_connectors} connector trigger(s) for event: {event_type}"
            )

    def load_connectors(self):
        """Load connectors from database"""
        try:
            with self._lock:
                # Get connectors from database
                connectors_data, ok = database_manager.get_data_checked("connectors")
                self._load_failed = not ok
                if not ok:
                    logger.warning(
                        "connectors could not be read; they will be re-read before they are saved"
                    )

                self.connectors.clear()
                if ok:
                    self._unreadable_raw = {}

                skipped = []
                partial = []
                for connector_id, connector_data in connectors_data.items():
                    error = ""
                    connector = None
                    self._last_deserialize_error = ""
                    try:
                        connector = self._deserialize_connector(connector_data)
                        if connector is None:
                            error = self._last_deserialize_error or "the stored data couldn't be read"
                    except Exception as e:
                        logger.error(
                            f"Error loading connector {connector_id}: {e}",
                            exc_info=True,
                        )
                        error = f"{type(e).__name__}: {e}"
                    if connector is not None:
                        self.connectors[connector_id] = connector
                        if (connector.metadata or {}).get("_unreadable_actions"):
                            partial.append(connector.name)

                        # Register hotkey if it's a hotkey trigger and enabled
                        if connector.enabled:
                            self._register_connector_hotkey(connector)

                        logger.debug(f"Loaded connector: {connector.name}")
                        continue
                    # Kept as stored so saving other connectors doesn't erase it.
                    self._unreadable_raw[connector_id] = connector_data
                    name = (
                        connector_data.get("name") if isinstance(connector_data, dict) else None
                    ) or connector_id
                    skipped.append((str(name), f"{connector_id}: {error}"))

                if partial:
                    names = ", ".join(f"“{name}”" for name in partial[:3])
                    more = f" and {len(partial) - 3} more" if len(partial) > 3 else ""
                    notify(
                        f"{names}{more} have actions this version can't read. Those actions are "
                        "skipped but kept, so they come back if you update Mycelian.",
                        type="warning",
                        source="connectors",
                        title="Some connector actions were skipped",
                        actions=nav_actions_main_tab("Connectors"),
                        dedupe_key="connector:actions_skipped",
                        dedupe_cooldown_sec=3600,
                    )

                if skipped:
                    names = ", ".join(f"“{name}”" for name, _ in skipped[:3])
                    more = f" and {len(skipped) - 3} more" if len(skipped) > 3 else ""
                    notify(
                        f"{names}{more} couldn't be read and won't run. "
                        "They are kept as they are, so nothing is lost.",
                        type="warning",
                        source="connectors",
                        title="Some connectors couldn't be loaded",
                        hint="Update Mycelian, or recreate them in the Connectors tab. Copy the details to see what failed.",
                        details="\n".join(detail for _, detail in skipped),
                        actions=nav_actions_main_tab("Connectors"),
                        dedupe_key="connector:load_skipped",
                        dedupe_cooldown_sec=3600,
                    )

                logger.info(
                    f"🔌 Loaded {len(self.connectors)} connectors from database"
                )
                # Log connector names for debugging
                if self.connectors:
                    connector_names = list(self.connectors.keys())
                    logger.debug(f" Connector names: {connector_names}")

        except Exception as e:
            logger.error(f"Error loading connectors: {e}", exc_info=True)
            notify_critical(
                "Your connectors won't run until they can be loaded.",
                source="connectors",
                title="Couldn't load connectors from the database",
                hint="Check Settings → Database, then restart Mycelian.",
                details=f"{type(e).__name__}: {e}",
                dedupe_key="connector:load_failed",
                actions=nav_actions_main_tab("Connectors"),
            )

    def _recover_after_failed_load(self) -> bool:
        """Re-read stored connectors after a failed load and merge them in.

        Nothing was loaded, so every in-memory connector is a later change and
        wins over a stored one with the same id. Returns False while the path
        still cannot be read; the save must then be skipped.
        """
        stored, ok = database_manager.get_data_checked("connectors")
        if not ok:
            logger.warning("Not saving connectors: they could not be read from the database")
            return False
        with self._lock:
            if not self._load_failed:
                return True
            merged: Dict[str, Connector] = {}
            for connector_id, connector_data in (stored or {}).items():
                if connector_id in self.connectors:
                    merged[connector_id] = self.connectors[connector_id]
                    continue
                try:
                    connector = self._deserialize_connector(connector_data)
                except Exception as e:
                    logger.error(
                        f"Error loading connector {connector_id}: {e}", exc_info=True
                    )
                    connector = None
                if connector:
                    merged[connector_id] = connector
                    if connector.enabled:
                        self._register_connector_hotkey(connector)
                else:
                    self._unreadable_raw[connector_id] = connector_data
            for connector_id, connector in self.connectors.items():
                merged.setdefault(connector_id, connector)
            self.connectors.clear()
            self.connectors.update(merged)
            self._load_failed = False
        logger.info("Re-read connectors after a failed load; local changes kept")
        return True

    def flush_blocked_save(self) -> None:
        """Retry a save that was held back because the load had failed."""
        if self._save_blocked:
            self.save_connectors()

    def save_connectors(self) -> bool:
        """Save connectors to database. False (and a notification) when it failed.

        ``last_save_ok`` keeps the result so the UI can skip its "Saved" pop-up.
        """
        self.last_save_ok = False
        try:
            if self._load_failed:
                self._save_blocked = not self._recover_after_failed_load()
                if self._save_blocked:
                    notify(
                        "Your connector changes are kept and saved once the database can be read.",
                        type="warning",
                        source="connectors",
                        title="Connector changes not saved yet",
                        hint="Check Settings → Database. Don't close Mycelian until this clears.",
                        details="Not saving connectors: they could not be read from the database",
                        actions=nav_actions_main_tab("Connectors"),
                        dedupe_key="connector:save_blocked",
                        dedupe_cooldown_sec=600,
                    )
                    return False
            with self._lock:
                # Serialize all connectors
                connectors_data = {}
                for connector_id, connector in self.connectors.items():
                    try:
                        connectors_data[connector_id] = self._serialize_connector(
                            connector
                        )
                    except Exception as e:
                        logger.error(
                            f"Error serializing connector {connector_id}: {e}",
                            exc_info=True,
                        )
                # Connectors this version couldn't read go back exactly as stored.
                for connector_id, raw in self._unreadable_raw.items():
                    connectors_data.setdefault(connector_id, raw)

                # Save to database
                # Reported here with connector context, not by the database layer.
                with database_manager.quiet_notifications():
                    ok = database_manager.set_data("connectors", connectors_data)
                    problem = database_manager.last_write_problem()
                if ok is False:
                    logger.error("Saving connectors failed: the database write returned False")
                    reason = ": ".join(str(p) for p in problem if p) if problem else ""
                    self._notify_save_failed(
                        "Database write returned no success for 'connectors'" + (f" ({reason})" if reason else "")
                    )
                    return False
                logger.info(f"Saved {len(connectors_data)} connectors")
                self.last_save_ok = True
                return True

        except Exception as e:
            logger.error(f"Error saving connectors: {e}", exc_info=True)
            self._notify_save_failed(f"{type(e).__name__}: {e}")
            return False

    @staticmethod
    def _notify_save_failed(details: str) -> None:
        notify_critical(
            "Your latest connector changes work for now but may be lost when Mycelian closes.",
            source="connectors",
            title="Couldn't save connectors",
            hint="Check Settings → Database, then save the connector again.",
            details=details,
            dedupe_key="connector:save_failed",
            actions=nav_actions_main_tab("Connectors"),
        )

    def add_connector(self, connector: Connector) -> bool:
        """Add a new connector"""
        try:
            with self._lock:
                if connector.connector_id in self.connectors:
                    logger.warning(f"Connector {connector.connector_id} already exists")
                    return False

                # Validate connector
                if not self._validate_connector(connector):
                    return False

                self.connectors[connector.connector_id] = connector

                # Register hotkey if it's a hotkey trigger and enabled
                if connector.enabled:
                    self._register_connector_hotkey(connector)

                logger.info(f"Added connector: {connector.name}")

                # Note: We don't track connector creation count in statistics anymore
                # since we get it dynamically from the connector_manager itself

                # Save to database
                self.save_connectors()
                return True

        except Exception as e:
            logger.error(f"Error adding connector: {e}", exc_info=True)
            return False

    def update_connector(
        self, connector_id: str, connector: Connector, keep_stats: bool = False
    ) -> bool:
        """Replace an existing connector with *connector*, stored exactly as given.

        Every field on the passed object is kept and saved: ``created_at``,
        ``metadata``, trigger ``cooldown_seconds``/``metadata``, condition
        ``case_sensitive``/``join``, action ``action_id``/``enabled``/
        ``description``/``delay_seconds``. Nothing is reset.

        ``keep_stats=True`` copies the runtime fields from the stored connector
        instead of the passed ones: ``created_at``, ``last_triggered``,
        ``trigger_count`` and (when the trigger type is unchanged) the trigger's
        ``last_triggered`` so a cooldown in progress keeps running.
        """
        try:
            with self._lock:
                if connector_id not in self.connectors:
                    logger.warning(f"Connector {connector_id} does not exist")
                    return False

                # Validate connector
                if not self._validate_connector(connector):
                    return False

                old_connector = self.connectors[connector_id]
                if keep_stats:
                    connector.created_at = old_connector.created_at
                    connector.last_triggered = old_connector.last_triggered
                    connector.trigger_count = old_connector.trigger_count
                    old_trigger = old_connector.trigger
                    if (
                        old_trigger is not None
                        and connector.trigger is not None
                        and old_trigger.trigger_type == connector.trigger.trigger_type
                    ):
                        connector.trigger.last_triggered = old_trigger.last_triggered
                self._unregister_connector_hotkey(old_connector)
                self.cancel_detached_runs(connector_id)
                self.connectors[connector_id] = connector
                if connector.enabled:
                    self._register_connector_hotkey(connector)
                logger.info(f"Updated connector: {connector.name}")

                # Save to database
                self.save_connectors()
                return True

        except Exception as e:
            logger.error(f"Error updating connector: {e}", exc_info=True)
            return False

    def rename_overlay(self, old: str, new: str, events: Mapping[str, str]) -> bool:
        """Point triggers, conditions and actions at an overlay's new name (``events``: old event -> new).

        False when the connectors couldn't be read or saved.
        """
        def is_old(value: Any) -> bool:  # names are compared like this when an event comes in
            return isinstance(value, str) and value.strip().casefold() == old.strip().casefold()

        if self._load_failed and not self._recover_after_failed_load():
            return False
        with self._lock:
            changed = False
            for connector in self.connectors.values():
                for item in (connector.trigger, *(connector.actions or [])):
                    for key in ("template", "template_name"):
                        if is_old(getattr(item, key, None)):
                            setattr(item, key, new)
                            changed = True
                    event = getattr(item, "event_name", None)
                    if isinstance(event, str) and event in events:
                        item.event_name = events[event]
                        changed = True
                for condition in getattr(connector.trigger, "conditions", None) or []:
                    if condition.field == "template" and is_old(condition.value):
                        condition.value = new
                        changed = True
            return self.save_connectors() if changed else True

    def rename_scene(self, old: str, new: str) -> bool:
        """Actions that show or hide a box follow their scene's new address. False when that couldn't be saved."""
        if self._load_failed and not self._recover_after_failed_load():
            return False
        with self._lock:
            changed = False
            for connector in self.connectors.values():
                for action in connector.actions or []:
                    if action.action_type == ActionType.SCENE_BOX and action.scene == old:
                        action.scene = new
                        changed = True
            return self.save_connectors() if changed else True

    def remove_connector(self, connector_id: str) -> bool:
        """Remove a connector"""
        try:
            with self._lock:
                if connector_id not in self.connectors:
                    logger.warning(f"Connector {connector_id} does not exist")
                    return False

                connector = self.connectors.pop(connector_id)

                # Unregister hotkey if it's a hotkey trigger
                self._unregister_connector_hotkey(connector)
                self.cancel_detached_runs(connector_id)
                try:
                    from .connector_run_history import get_run_history

                    get_run_history().forget(connector_id)
                except Exception:
                    logger.debug("Couldn't clear run history", exc_info=True)

                logger.info(f"Removed connector: {connector.name}")

                # Save to database
                self.save_connectors()
                return True

        except Exception as e:
            logger.error(f"Error removing connector: {e}", exc_info=True)
            return False

    def get_connector(self, connector_id: str) -> Optional[Connector]:
        """Get a connector by ID"""
        with self._lock:
            return self.connectors.get(connector_id)

    @property
    def connectors_loaded(self) -> bool:
        """False before the stored connectors were read, and after a failed read."""
        return not self._load_failed

    def stored_connector_ids(self) -> set:
        """Ids of all connectors, also the ones this version can't read."""
        with self._lock:
            return set(self.connectors) | set(self._unreadable_raw)

    def get_all_connectors(self) -> Dict[str, Connector]:
        """Get all connectors"""
        with self._lock:
            return self.connectors.copy()

    def get_connectors_by_trigger_type(
        self, trigger_type: TriggerType
    ) -> List[Connector]:
        """Get connectors with a specific trigger type"""
        with self._lock:
            return [
                connector
                for connector in self.connectors.values()
                if connector.trigger and connector.trigger.trigger_type == trigger_type
            ]

    def toggle_connector(self, connector_id: str) -> bool:
        """Toggle a connector's enabled state"""
        try:
            with self._lock:
                if connector_id not in self.connectors:
                    return False

                connector = self.connectors[connector_id]
                connector.enabled = not connector.enabled
                self._sync_hotkey_for_connector_enabled(connector)

                logger.info(
                    f"Connector '{connector.name}' {'enabled' if connector.enabled else 'disabled'}"
                )
                self.save_connectors()
                return True

        except Exception as e:
            logger.error(f"Error toggling connector: {e}", exc_info=True)
            return False

    def get_statistics(self) -> Dict[str, Any]:
        """Get connector manager statistics"""
        uptime = time.time() - self.stats["started_at"]
        with self._lock:
            connectors = list(self.connectors.values())
        return {
            **self.stats,
            "uptime_seconds": uptime,
            "connector_count": len(connectors),
            "enabled_connectors": sum(1 for c in connectors if c.enabled),
        }

    def _validate_connector(self, connector: Connector) -> bool:
        """Validate a connector configuration"""
        if not connector.trigger:
            logger.error("Connector missing trigger")
            return False

        if not connector.actions:
            logger.error("Connector missing actions")
            return False

        # Validate trigger
        if not hasattr(connector.trigger, "should_trigger"):
            logger.error("Invalid trigger type")
            return False

        # Validate actions
        for action in connector.actions:
            if not hasattr(action, "execute"):
                logger.error("Invalid action type")
                return False

            if not action.validate_parameters():
                logger.error(f"Action '{action.name}' has invalid parameters")
                return False

        return True

    def connector_to_dict(self, connector: Connector) -> Dict[str, Any]:
        """Public: the stored (JSON-safe) form of *connector*."""
        return self._serialize_connector(connector)

    def connector_from_dict(self, data: Dict[str, Any]) -> Optional[Connector]:
        """Public: build a Connector from its stored form (runs data migrations)."""
        return self._deserialize_connector(data)

    def _serialize_connector(self, connector: Connector) -> Dict[str, Any]:
        """Serialize a connector to dictionary.

        Actions this version couldn't read (kept in ``metadata["_unreadable_actions"]``)
        are written back at their old positions, unchanged.
        """
        metadata = dict(connector.metadata or {})
        unreadable = metadata.pop("_unreadable_actions", None) or []
        actions = [self._serialize_action(action) for action in connector.actions]
        for item in sorted(
            (i for i in unreadable if isinstance(i, dict) and "data" in i),
            key=lambda i: int(i.get("index", 0) or 0),
        ):
            pos = max(0, min(int(item.get("index", len(actions)) or 0), len(actions)))
            actions.insert(pos, item["data"])
        return {
            "connector_id": connector.connector_id,
            "name": connector.name,
            "description": connector.description,
            "enabled": connector.enabled,
            "created_at": connector.created_at,
            "last_triggered": connector.last_triggered,
            "trigger_count": connector.trigger_count,
            "metadata": metadata,
            "trigger": self._serialize_trigger(connector.trigger)
            if connector.trigger
            else None,
            "actions": actions,
        }

    def _deserialize_connector(self, data: Dict[str, Any]) -> Optional[Connector]:
        """Deserialize a connector from dictionary.

        Returns None when the connector can't be used (no id/name, or a stored
        trigger this version can't read); ``_last_deserialize_error`` says why.
        Unreadable actions are skipped but kept in metadata so a save writes
        them back unchanged.
        """
        try:
            # Deserialize trigger
            trigger = None
            if data.get("trigger"):
                trigger = self._deserialize_trigger(data["trigger"])
                if trigger is None:
                    raw_type = data["trigger"].get("trigger_type") if isinstance(data["trigger"], dict) else None
                    raise ValueError(f"trigger {raw_type!r} couldn't be read")

            # Deserialize actions
            actions = []
            unreadable = []
            for index, action_data in enumerate(data.get("actions", []) or []):
                action = self._deserialize_action(action_data)
                if action:
                    actions.append(action)
                else:
                    unreadable.append({"index": index, "data": action_data})
            metadata = dict(data.get("metadata", {}) or {})
            metadata.pop("_unreadable_actions", None)
            if unreadable:
                metadata["_unreadable_actions"] = unreadable

            return Connector(
                connector_id=data["connector_id"],
                name=data["name"],
                description=data.get("description", ""),
                enabled=data.get("enabled", True),
                trigger=trigger,
                actions=actions,
                created_at=data.get("created_at", time.time()),
                last_triggered=data.get("last_triggered", 0),
                trigger_count=data.get("trigger_count", 0),
                metadata=metadata,
            )
        except Exception as e:
            logger.error(f"Error deserializing connector: {e}", exc_info=True)
            self._last_deserialize_error = f"{type(e).__name__}: {e}"
            return None

    def _serialize_trigger(self, trigger) -> Dict[str, Any]:
        """Serialize a trigger to dictionary"""
        return {
            "trigger_id": trigger.trigger_id,
            "trigger_type": trigger.trigger_type.value,
            "name": trigger.name,
            "description": trigger.description,
            "enabled": trigger.enabled,
            "conditions": [
                {
                    "field": cond.field,
                    "operator": cond.operator.value,
                    "value": cond.value,
                    "case_sensitive": cond.case_sensitive,
                    "join": _normalize_join(getattr(cond, "join", "and")),
                }
                for cond in trigger.conditions
            ],
            "cooldown_seconds": trigger.cooldown_seconds,
            "last_triggered": trigger.last_triggered,
            "metadata": trigger.metadata,
            # Add trigger-specific fields
            **{
                key: value
                for key, value in trigger.__dict__.items()
                if key
                not in [
                    "trigger_id",
                    "trigger_type",
                    "name",
                    "description",
                    "enabled",
                    "conditions",
                    "cooldown_seconds",
                    "last_triggered",
                    "metadata",
                ]
            },
        }

    def _deserialize_trigger(self, data: Dict[str, Any]):
        """Deserialize a trigger from dictionary"""
        try:
            from .connector_core import ComparisonOperator, TriggerCondition

            trigger_type = TriggerType(data["trigger_type"])

            # Deserialize conditions (missing join -> "and", missing case_sensitive
            # -> True, old sub-tier plan codes 1000/2000/3000 -> 1/2/3)
            conditions = []
            for cond_data in data.get("conditions", []):
                condition = TriggerCondition(
                    field=cond_data["field"],
                    operator=ComparisonOperator(cond_data["operator"]),
                    value=_migrate_condition_value(
                        trigger_type.value,
                        cond_data["field"],
                        cond_data.get("value"),
                    ),
                    case_sensitive=cond_data.get("case_sensitive", True),
                    join=_normalize_join(cond_data.get("join", "and")),
                )
                conditions.append(condition)

            # Extract trigger-specific parameters
            trigger_params = {
                key: value
                for key, value in data.items()
                if key
                not in [
                    "trigger_id",
                    "trigger_type",
                    "name",
                    "description",
                    "enabled",
                    "conditions",
                    "cooldown_seconds",
                    "last_triggered",
                    "metadata",
                ]
            }

            # Create trigger
            trigger = create_trigger(
                trigger_type=trigger_type,
                trigger_id=data["trigger_id"],
                name=data["name"],
                description=data.get("description", ""),
                enabled=data.get("enabled", True),
                conditions=conditions,
                cooldown_seconds=data.get("cooldown_seconds", 0),
                metadata=data.get("metadata", {}),
                **trigger_params,
            )

            trigger.last_triggered = data.get("last_triggered", 0)
            return trigger

        except Exception as e:
            logger.error(f"Error deserializing trigger: {e}", exc_info=True)
            return None

    def _serialize_action(self, action) -> Dict[str, Any]:
        """Serialize an action to dictionary"""
        return {
            "action_id": action.action_id,
            "action_type": action.action_type.value,
            "name": action.name,
            "description": action.description,
            "enabled": action.enabled,
            "parameters": action.parameters,
            "metadata": action.metadata,
            # Add action-specific fields
            **{
                key: value
                for key, value in action.__dict__.items()
                if key
                not in [
                    "action_id",
                    "action_type",
                    "name",
                    "description",
                    "enabled",
                    "parameters",
                    "metadata",
                ]
            },
        }

    def _deserialize_action(self, data: Dict[str, Any]):
        """Deserialize an action from dictionary"""
        try:
            action_type = ActionType(data["action_type"])

            # Extract action-specific parameters
            action_params = {
                key: value
                for key, value in data.items()
                if key
                not in [
                    "action_id",
                    "action_type",
                    "name",
                    "description",
                    "enabled",
                    "parameters",
                    "metadata",
                ]
            }

            # Create action
            action = create_action(
                action_type=action_type,
                action_id=data["action_id"],
                name=data["name"],
                description=data.get("description", ""),
                enabled=data.get("enabled", True),
                parameters=data.get("parameters", {}),
                metadata=data.get("metadata", {}),
                **action_params,
            )

            return action

        except Exception as e:
            logger.error(f"Error deserializing action: {e}", exc_info=True)
            return None

    def _register_connector_hotkey(self, connector: Connector):
        """Register hotkey for a connector"""
        try:
            if (
                not connector.trigger
                or connector.trigger.trigger_type != TriggerType.HOTKEY
            ):
                return

            combo = getattr(connector.trigger, "combo", None)
            key_combination = (
                combo() if callable(combo) else ""
            ) or getattr(connector.trigger, "key_combination", "")
            if not key_combination:
                return

            is_global = getattr(connector.trigger, "is_global", True)
            self.hotkey_listener.register_hotkey(
                connector.connector_id, key_combination, is_global
            )

        except Exception as e:
            logger.error(
                f"Error registering hotkey for connector {connector.connector_id}: {e}",
                exc_info=True,
            )

    def _unregister_connector_hotkey(self, connector: Connector):
        """Unregister hotkey for a connector"""
        try:
            if (
                not connector.trigger
                or connector.trigger.trigger_type != TriggerType.HOTKEY
            ):
                return

            self.hotkey_listener.unregister_hotkey(connector.connector_id)

        except Exception as e:
            logger.error(
                f"Error unregistering hotkey for connector {connector.connector_id}: {e}",
                exc_info=True,
            )

    def _sync_hotkey_for_connector_enabled(self, connector: Connector) -> None:
        if not connector.enabled:
            self.cancel_detached_runs(connector.connector_id)
        if (
            connector.trigger
            and connector.trigger.trigger_type == TriggerType.HOTKEY
        ):
            if connector.enabled:
                self._register_connector_hotkey(connector)
            else:
                self._unregister_connector_hotkey(connector)

    def set_connector_enabled(self, connector_id: str, enabled: bool) -> bool:
        """Set a connector's enabled state explicitly."""
        try:
            with self._lock:
                if connector_id not in self.connectors:
                    return False

                connector = self.connectors[connector_id]
                if connector.enabled == enabled:
                    return True

                connector.enabled = enabled
                self._sync_hotkey_for_connector_enabled(connector)

                logger.info(
                    f"Connector '{connector.name}' {'enabled' if enabled else 'disabled'}"
                )
                self.save_connectors()
                return True

        except Exception as e:
            logger.error(f"Error setting connector enabled state: {e}", exc_info=True)
            return False

    def set_connectors_enabled(
        self, connector_ids: Sequence[str], enabled: bool
    ) -> int:
        """Set enabled state for many connectors. Returns how many were changed."""
        changed = 0
        try:
            with self._lock:
                for connector_id in connector_ids:
                    if connector_id not in self.connectors:
                        continue
                    connector = self.connectors[connector_id]
                    if connector.enabled == enabled:
                        continue
                    connector.enabled = enabled
                    self._sync_hotkey_for_connector_enabled(connector)
                    changed += 1
                    logger.info(
                        f"Connector '{connector.name}' "
                        f"{'enabled' if enabled else 'disabled'} (bulk)"
                    )
                if changed:
                    self.save_connectors()
            return changed
        except Exception as e:
            logger.error(
                f"Error bulk-setting connector enabled state: {e}", exc_info=True
            )
            return changed

    async def test_connector(
        self, connector_id: str, test_event_data: Optional[Dict[str, Any]] = None
    ) -> Dict[str, Any]:
        """Test a connector with provided event data.

        Without *test_event_data* a sample event for the connector's trigger is
        used (``connector_variables.sample_event(trigger_type, trigger)``), which
        fires every trigger type unless its conditions reject the sample.

        Actions (sleep, aiohttp, subprocess, audio restore) must run on
        ``connector_loop``, not the NiceGUI loop that ``background_tasks.create`` uses.
        """
        connector = self.get_connector(connector_id)
        if not connector:
            return {"success": False, "error": "Connector not found"}
        if test_event_data is None:
            if connector.trigger is None:
                return {"success": False, "error": "Connector has no trigger"}
            from .connector_variables import sample_event

            test_event_data = sample_event(
                connector.trigger.trigger_type, connector.trigger
            )

        async def _run_test() -> Dict[str, Any]:
            # The editor shows the outcome; no per-action pop-ups for a test.
            # A test ignores the on/off switch and the cooldown and leaves the
            # cooldown, run count and last-run time as they were.
            info: Dict[str, Any] = {}
            try:
                result = await connector.process_event(
                    test_event_data, report_failures=False, test=True, run_info=info
                )
            except Exception as e:
                _record_run(connector_id, info, triggered=False, test=True,
                            error=f"It stopped with an error: {e}")
                raise
            _record_run(connector_id, info, triggered=bool(result), test=True)
            reason = str(info.get("reason") or "")
            return {
                "success": True,
                "triggered": result,
                "failures": list(info.get("failures") or []),
                "connector_name": connector.name,
                "trigger_type": connector.trigger.trigger_type.value
                if connector.trigger
                else None,
                # Actions that actually ran (skipped and switched-off ones aren't counted).
                "action_count": int(info.get("actions_run", 0) or 0),
                "reason": reason,
                "reason_text": _TEST_REASON_TEXT.get(reason, ""),
            }

        try:
            loop = self.connector_loop
            try:
                current = asyncio.get_running_loop()
            except RuntimeError:
                current = None

            if loop is None or not loop.is_running():
                return {"success": False, "error": "Connector loop not running"}

            if current is not loop:
                fut = asyncio.run_coroutine_threadsafe(_run_test(), loop)
                return await asyncio.wrap_future(fut)
            return await _run_test()

        except Exception as e:
            logger.error(f"Error testing connector: {e}", exc_info=True)
            return {"success": False, "error": str(e)}

    async def _connector_scheduler_loop(self):
        """Fire timer/schedule events for enabled connectors (1s tick on connector_loop).

        Timers: each enabled timer connector fires every ``interval_seconds``,
        first one interval after it is seen enabled (app start, enable, edit).
        Schedules: once per matching local minute, on ``days_of_week`` (empty =
        every day). Both events are addressed to their connector only
        (``target_connector_id``), so Any-event connectors never see them.
        """
        from datetime import datetime

        while True:
            await asyncio.sleep(1.0)
            if not self.is_running:
                continue
            try:
                with self._lock:
                    connectors = list(self.connectors.items())
                for event_data in self._scheduler_due_events(
                    connectors, datetime.now(), time.monotonic(),
                    self._last_schedule_fire, self._timer_next,
                ):
                    # A timer doesn't start another run while the last one is going.
                    if event_data.get("event_type") == "timer" and self.is_connector_running(
                        str(event_data.get("target_connector_id") or "")
                    ):
                        continue
                    await self.add_event(event_data)
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.debug("connector scheduler tick failed", exc_info=True)

    @staticmethod
    def _scheduler_due_events(
        connectors: Sequence[Any],
        now: Any,
        mono: float,
        last_schedule_fire: Dict[str, str],
        timer_next: Dict[str, Any],
    ) -> List[Dict[str, Any]]:
        """Events due at *now* (local datetime) / *mono* (monotonic seconds).

        ``last_schedule_fire`` and ``timer_next`` carry state between ticks.
        """
        from .connector_triggers import schedule_is_due

        events: List[Dict[str, Any]] = []
        now_key = now.strftime("%Y-%m-%dT%H:%M")
        seen_timers = set()
        for connector_id, connector in connectors:
            if not connector.enabled or not connector.trigger:
                continue
            trigger = connector.trigger
            ttype = getattr(trigger, "trigger_type", None)
            if ttype == TriggerType.TIMER:
                try:
                    interval = max(1, int(float(getattr(trigger, "interval_seconds", 60))))
                except (TypeError, ValueError, OverflowError):
                    interval = 60
                seen_timers.add(connector_id)
                state = timer_next.get(connector_id)
                if state is None or state[0] != interval:
                    timer_next[connector_id] = (interval, mono + interval)
                    continue
                if mono >= state[1]:
                    timer_next[connector_id] = (interval, mono + interval)
                    events.append(
                        {
                            "event_type": "timer",
                            "target_connector_id": connector_id,
                            "timer_id": getattr(trigger, "trigger_id", ""),
                            "interval_seconds": interval,
                            "timestamp": time.time(),
                            "source": "timer",
                        }
                    )
            elif ttype == TriggerType.SCHEDULE:
                if not schedule_is_due(trigger, now):
                    continue
                if last_schedule_fire.get(connector_id) == now_key:
                    continue
                last_schedule_fire[connector_id] = now_key
                events.append(
                    {
                        "event_type": "schedule",
                        "target_connector_id": connector_id,
                        "trigger_id": getattr(trigger, "trigger_id", ""),
                        "schedule_pattern": getattr(trigger, "schedule_pattern", ""),
                        "specific_time": getattr(trigger, "specific_time", "") or "",
                        "days_of_week": list(getattr(trigger, "days_of_week", []) or []),
                        "timestamp": time.time(),
                        "source": "schedule",
                    }
                )
        for stale in set(timer_next) - seen_timers:
            timer_next.pop(stale, None)
        return events


# Global connector manager instance
connector_manager = ConnectorManager()


def initialize():
    """Initialize the connector system"""
    global connector_manager

    try:
        logger.info("Initializing connector system")

        # Initialize hotkey listener
        from .hotkey_listener import initialize as init_hotkey_listener

        init_hotkey_listener()
        try:
            from .quick_hotkeys import apply as apply_quick_hotkeys

            apply_quick_hotkeys()
        except Exception:
            logger.warning("Couldn't register quick-action hotkeys", exc_info=True)

        connector_manager.start()
        logger.info("Connector system initialized successfully")
    except Exception as e:
        logger.error(f"Error initializing connector system: {e}", exc_info=True)
        notify_critical(
            "Connectors and hotkeys may not run this session.",
            source="connectors",
            title="Connectors couldn't start",
            hint="Restart Mycelian. If it keeps happening, copy the details and report it.",
            details=f"{type(e).__name__}: {e}",
            dedupe_key="connector:init_failed",
            actions=nav_actions_main_tab("Connectors"),
        )


async def cleanup():
    """Cleanup the connector system"""
    global connector_manager

    try:
        logger.info("Cleaning up connector system")
        await connector_manager.stop()

        # Cleanup hotkey listener
        from .hotkey_listener import cleanup as cleanup_hotkey_listener

        cleanup_hotkey_listener()

        logger.info("Connector system cleaned up successfully")
    except Exception as e:
        logger.error(f"Error cleaning up connector system: {e}", exc_info=True)


def get_manager() -> ConnectorManager:
    """Get the global connector manager instance"""
    return connector_manager


def _register_connector_flush() -> None:
    try:
        from .shutdown import register_shutdown_flush
    except ImportError:
        return
    register_shutdown_flush("connectors", connector_manager.flush_blocked_save)


_register_connector_flush()


def get_connector_loop() -> Optional[asyncio.AbstractEventLoop]:
    """Asyncio loop used by ConnectorProcessor (None until thread starts)."""
    return connector_manager.connector_loop
