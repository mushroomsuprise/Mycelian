# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""
Central connection monitor: Tier 1 external internet probes, Tier 2 per-service
reachability, and coordinated auto-reconnect for remote integrations.
"""

from __future__ import annotations

import asyncio
import logging
import socket
import sys
import threading
import time
from dataclasses import dataclass
from typing import Callable, Dict, List, Optional, Set
from urllib.parse import urlparse

import requests

from .hub_safe_lock import HubSafeLock
from .reconnect import StopSignal, notify_network_restored
from .shutdown import is_shutdown_in_progress

logger = logging.getLogger(__name__)

# --- Tier 1: external internet probes ---
_EXTERNAL_PROBE_URLS: List[str] = [
    "https://connectivitycheck.gstatic.com/generate_204",
    "https://www.cloudflare.com/cdn-cgi/trace",
]
_EXTERNAL_OFFLINE_STREAK_REQUIRED = 3
_PROBE_TIMEOUT_SEC = 3.0
_INTERNET_ONLINE_CACHE_SEC = 15.0
_INTERNET_OFFLINE_CACHE_SEC = 10.0

# --- Tier 2: per-service probe cache ---
_SERVICE_PROBE_CACHE_SEC = 30.0

# --- Monitor loop ---
_MONITOR_INTERVAL_SEC = 25.0
# While the internet looks down, look again this often so services come back quickly.
_MONITOR_OFFLINE_INTERVAL_SEC = 10.0
# Wait between attempts for one service: doubles after each attempt that didn't help.
_RECONNECT_COOLDOWN_SEC = 60.0
_RECONNECT_COOLDOWN_MAX_SEC = 300.0
# The wall clock moving on this much more than we waited means the computer slept.
_SLEEP_GAP_SEC = 30.0

_external_fail_streak = 0
_internet_online = True
_internet_status_label = "Online"
# Label as of the last *completed* probe round. The NiceGUI loop reads this one so a
# background refresh's transient "Checking" never shows (a UI-thread probe never
# exposed it either: the loop was blocked until the round finished).
_internet_settled_label = "Online"
_last_external_probe_mono = 0.0
_last_external_result_online = True
_connectivity_lock = HubSafeLock()

_service_probe_cache: Dict[str, tuple[bool, float]] = {}
_last_reconnect_mono: Dict[str, float] = {}
_reconnect_attempts: Dict[str, int] = {}
_unreachable_services: Set[str] = set()
# A round failed (or the computer slept) and no round has succeeded since.
_network_suspect = False

_monitor_thread: Optional[threading.Thread] = None
# Ends its wait early when the internet comes back (see modules/reconnect.py).
_monitor_stop = StopSignal()
_service_workers: Dict[str, threading.Thread] = {}

# Background refresh for UI-loop readers: probes queued in request order and run
# serially on one worker thread (the same order the UI loop used to run them inline).
_bg_refresh_lock = HubSafeLock()
_bg_refresh_pending: List[str] = []
_bg_refresh_thread: Optional[threading.Thread] = None
_bg_refresh_active: Optional[str] = None
_bg_refresh_listeners: List[Callable[[], None]] = []


def _on_ui_loop_thread() -> bool:
    """True when called on NiceGUI's asyncio loop, where probes must never block."""
    core = sys.modules.get("nicegui.core")
    loop = getattr(core, "loop", None) if core is not None else None
    if loop is None:
        return False
    try:
        return asyncio.get_running_loop() is loop
    except RuntimeError:
        return False


def add_background_refresh_listener(callback: Callable[[], None]) -> None:
    """Call ``callback`` (from the worker thread) after queued background probes finish."""
    if callback not in _bg_refresh_listeners:
        _bg_refresh_listeners.append(callback)


def _background_refresh_worker() -> None:
    global _bg_refresh_thread, _bg_refresh_active
    while True:
        with _bg_refresh_lock:
            _bg_refresh_active = None
            if not _bg_refresh_pending or is_shutdown_in_progress():
                _bg_refresh_pending.clear()
                _bg_refresh_thread = None
                break
            key = _bg_refresh_pending.pop(0)
            _bg_refresh_active = key
        try:
            if key == "internet":
                _update_internet_state()
            else:
                is_service_reachable(key, blocking=True)
        except Exception:
            logger.debug("background connectivity refresh failed for %s", key, exc_info=True)
    for callback in list(_bg_refresh_listeners):
        try:
            callback()
        except Exception:
            logger.debug("background refresh listener failed", exc_info=True)


def request_background_refresh(key: str) -> None:
    """Queue one deduped background probe for ``key`` ("internet" or a service key)."""
    global _bg_refresh_thread
    if is_shutdown_in_progress():
        return
    with _bg_refresh_lock:
        if key not in _bg_refresh_pending and key != _bg_refresh_active:
            _bg_refresh_pending.append(key)
        if _bg_refresh_thread is not None:
            return
        thread = threading.Thread(
            target=_background_refresh_worker,
            name="ConnectivityRefresh",
            daemon=True,
        )
        _bg_refresh_thread = thread
    thread.start()


def is_background_refresh_pending(key: str) -> bool:
    """True while a background probe for ``key`` is queued or running."""
    with _bg_refresh_lock:
        return key in _bg_refresh_pending or _bg_refresh_active == key


def _internet_cache_stale(now: float) -> bool:
    cache_ttl = (
        _INTERNET_ONLINE_CACHE_SEC
        if _internet_online and not _network_suspect
        else _INTERNET_OFFLINE_CACHE_SEC
    )
    return now - _last_external_probe_mono >= cache_ttl


def _http_probe(url: str) -> bool:
    """Return True if the host responds (any HTTP status counts as reachable)."""
    try:
        resp = requests.head(
            url,
            timeout=_PROBE_TIMEOUT_SEC,
            allow_redirects=True,
        )
        return resp.status_code < 500
    except requests.RequestException:
        try:
            resp = requests.get(
                url,
                timeout=_PROBE_TIMEOUT_SEC,
                allow_redirects=True,
                stream=True,
            )
            resp.close()
            return resp.status_code < 500
        except requests.RequestException:
            return False


def _tcp_probe(host: str, port: int) -> bool:
    try:
        with socket.create_connection((host, port), timeout=_PROBE_TIMEOUT_SEC):
            return True
    except OSError:
        return False


def _run_external_probe_round() -> bool:
    """Probe all external sources. Round succeeds if any source responds."""
    for url in _EXTERNAL_PROBE_URLS:
        if _http_probe(url):
            return True
    return False


def _update_internet_state(*, force: bool = False) -> bool:
    """Run Tier 1 probes and update streak / online flag. Returns internet online."""
    global _external_fail_streak, _internet_online, _internet_status_label
    global _last_external_probe_mono, _last_external_result_online
    global _internet_settled_label, _network_suspect

    became_online = recovered = False
    now = time.monotonic()
    with _connectivity_lock:
        if not force and not _internet_cache_stale(now):
            return _internet_online
        _internet_status_label = "Checking"

    round_ok = _run_external_probe_round()
    now = time.monotonic()

    with _connectivity_lock:
        _last_external_probe_mono = now
        _last_external_result_online = round_ok

        if round_ok:
            became_online = not _internet_online
            recovered, _network_suspect = _network_suspect or became_online, False
            _external_fail_streak = 0
            _internet_online = True
            _internet_status_label = "Online"
        else:
            _network_suspect = True
            _external_fail_streak += 1
            if _external_fail_streak >= _EXTERNAL_OFFLINE_STREAK_REQUIRED:
                _internet_online = False
                _internet_status_label = "Offline"
                _service_probe_cache.clear()
                logger.info(
                    "Internet flagged offline after %d consecutive all-fail external probe rounds",
                    _external_fail_streak,
                )
            else:
                # Streak building — keep previous online state until threshold hit
                _internet_status_label = "Checking"
                logger.debug(
                    "External probe round failed (%d/%d toward offline)",
                    _external_fail_streak,
                    _EXTERNAL_OFFLINE_STREAK_REQUIRED,
                )

        _internet_settled_label = _internet_status_label
        online = _internet_online

    if became_online:
        logger.info("Internet connectivity restored")
        try:
            from . import web_engine

            web_engine.broadcast_overlay_recovery("internet", "restored")
        except Exception:
            logger.debug(
                "overlay recovery broadcast failed after internet restore",
                exc_info=True,
            )
    if recovered:
        _on_network_recovered()
    return online


def _on_network_recovered() -> None:
    """Retry everything now instead of sitting out delays that grew during the outage."""
    with _connectivity_lock:
        _service_probe_cache.clear()
        _last_reconnect_mono.clear()
        _reconnect_attempts.clear()
    notify_network_restored()
    if not _auto_reconnect_enabled():
        return
    try:
        from . import twitch

        twitch.on_network_restored()
    except Exception:
        logger.debug("Twitch network-restored hook failed", exc_info=True)


def _note_computer_woke() -> None:
    """Connections made before sleep are usually dead: check the internet again, then retry."""
    global _network_suspect
    logger.info("The computer was asleep; checking connections")
    with _connectivity_lock:
        _network_suspect = True
    _update_internet_state(force=True)


def is_internet_available(
    *, force: bool = False, blocking: Optional[bool] = None
) -> bool:
    """Tier 1: True when external connectivity probes report online.

    On the NiceGUI loop (``blocking`` unset) a stale cache is never probed inline: the
    cached value is returned and one background refresh is queued; listeners registered
    with :func:`add_background_refresh_listener` repaint when it finishes.
    """
    if is_shutdown_in_progress():
        return False
    if blocking is None:
        blocking = not _on_ui_loop_thread()
    if blocking:
        return _update_internet_state(force=force)
    if force or _internet_cache_stale(time.monotonic()):
        request_background_refresh("internet")
    return _internet_online


def get_internet_status() -> str:
    """Human-readable Tier 1 status: Online / Offline / Checking."""
    if _on_ui_loop_thread():
        return _internet_settled_label
    return _internet_status_label


def _probe_service_url(url: str) -> bool:
    return _http_probe(url)


def _probe_database() -> bool:
    try:
        from . import database_manager

        cfg = database_manager.database_manager.get_config()
        if cfg.database_type == "sql":
            return True
        if cfg.database_type == "firebase":
            db_url = (cfg.firebase_database_url or "").strip()
            if not db_url:
                return False
            if not db_url.endswith(".json"):
                db_url = db_url.rstrip("/") + "/.json"
            return _http_probe(db_url + "?shallow=true")
        if cfg.database_type == "mongodb":
            conn = (cfg.mongodb_connection_string or "mongodb://localhost:27017/").strip()
            parsed = urlparse(conn)
            host = parsed.hostname or "localhost"
            port = parsed.port or 27017
            return _tcp_probe(host, port)
    except Exception:
        logger.debug("database service probe failed", exc_info=True)
    return False


_SERVICE_PROBE_URLS: Dict[str, str] = {
    "twitch": "https://api.twitch.tv/helix/users",
    "spotify": "https://api.spotify.com/v1/me",
    "youtube": "https://www.googleapis.com/youtube/v3/",
    "psn": "https://ca.account.sony.com/",
    "steam": "https://api.steampowered.com/",
    "chatbot": "https://api.twitch.tv/helix/users",
}


def peek_service_reachable(key: str) -> Optional[bool]:
    """Non-blocking Tier 2 read for the UI loop.

    Returns the last probe result (``None`` when there is none yet) and queues one
    background refresh when it is missing or older than the cache TTL.
    """
    if is_shutdown_in_progress():
        return False
    if not _internet_online:
        return False
    now = time.monotonic()
    with _connectivity_lock:
        cached = _service_probe_cache.get(key)
    if cached is None or now - cached[1] >= _SERVICE_PROBE_CACHE_SEC:
        request_background_refresh(key)
    return cached[0] if cached is not None else None


def is_service_reachable(
    key: str, *, force: bool = False, blocking: Optional[bool] = None
) -> bool:
    """Tier 2: True when the service host responds (only meaningful if internet is online)."""
    if key == "database":
        return _probe_database()

    if blocking is None:
        blocking = not _on_ui_loop_thread()
    if not blocking:
        if not is_internet_available(blocking=False):
            return False
        if force:
            request_background_refresh(key)
        result = peek_service_reachable(key)
        # No result yet: the refresh is queued; report reachable until it lands.
        return True if result is None else result

    if not is_internet_available(blocking=True):
        return False

    now = time.monotonic()
    with _connectivity_lock:
        if not force:
            cached = _service_probe_cache.get(key)
            if cached is not None:
                result, ts = cached
                if now - ts < _SERVICE_PROBE_CACHE_SEC:
                    return result

    url = _SERVICE_PROBE_URLS.get(key)
    if not url:
        result = True
    else:
        result = _probe_service_url(url)

    with _connectivity_lock:
        _service_probe_cache[key] = (result, now)
    if not result:
        logger.debug("Tier 2 probe failed for service %s", key)
    return result


def _auto_reconnect_enabled() -> bool:
    try:
        from .dataobjects import state_manager

        return bool(state_manager.get_app_settings().auto_reconnect)
    except Exception:
        return True


def _reconnect_cooldown_elapsed(key: str) -> bool:
    last = _last_reconnect_mono.get(key)
    if last is None:
        return True
    attempts = max(1, _reconnect_attempts.get(key, 1))
    cooldown = min(
        _RECONNECT_COOLDOWN_SEC * 2 ** min(attempts - 1, 10), _RECONNECT_COOLDOWN_MAX_SEC
    )
    return time.monotonic() - last >= cooldown


def _mark_reconnect_attempt(key: str) -> None:
    _last_reconnect_mono[key] = time.monotonic()
    _reconnect_attempts[key] = _reconnect_attempts.get(key, 0) + 1


def _clear_reconnect_cooldown(key: str) -> None:
    _last_reconnect_mono.pop(key, None)
    _reconnect_attempts.pop(key, None)


@dataclass
class _ServiceEntry:
    key: str
    is_configured: Callable[[], bool]
    is_disconnected: Callable[[], bool]
    attempt_reconnect: Callable[[], bool]


def _build_registry() -> List[_ServiceEntry]:
    from . import chatbot, discord_service, spotify, twitch, youtube
    from . import database_manager
    from . import psn_service, steam_service
    from .connection_status_tracker import is_remote_service_disconnected

    entries: List[_ServiceEntry] = [
        _ServiceEntry(
            key="twitch",
            is_configured=lambda: twitch.twitch_has_tokens_configured(),
            is_disconnected=lambda: is_remote_service_disconnected("twitch"),
            attempt_reconnect=lambda: twitch.attempt_auto_reconnect(),
        ),
        _ServiceEntry(
            key="spotify",
            is_configured=spotify.spotify_configured_for_monitor,
            is_disconnected=lambda: is_remote_service_disconnected("spotify"),
            attempt_reconnect=lambda: spotify.attempt_auto_reconnect(),
        ),
        _ServiceEntry(
            key="youtube",
            is_configured=youtube.youtube_configured_for_monitor,
            is_disconnected=lambda: is_remote_service_disconnected("youtube"),
            attempt_reconnect=lambda: youtube.attempt_auto_reconnect(),
        ),
        _ServiceEntry(
            key="psn",
            is_configured=psn_service.psn_configured_for_monitor,
            is_disconnected=lambda: is_remote_service_disconnected("psn"),
            attempt_reconnect=lambda: psn_service.attempt_auto_reconnect(),
        ),
        _ServiceEntry(
            key="steam",
            is_configured=steam_service.steam_configured_for_monitor,
            is_disconnected=lambda: is_remote_service_disconnected("steam"),
            attempt_reconnect=lambda: steam_service.attempt_auto_reconnect(),
        ),
        _ServiceEntry(
            key="discord",
            is_configured=discord_service.discord_configured_for_monitor,
            is_disconnected=lambda: is_remote_service_disconnected("discord"),
            attempt_reconnect=lambda: discord_service.attempt_auto_reconnect(),
        ),
        _ServiceEntry(
            key="chatbot",
            is_configured=chatbot.chatbot_has_dedicated_credentials,
            is_disconnected=lambda: is_remote_service_disconnected("chatbot"),
            attempt_reconnect=lambda: chatbot.attempt_auto_reconnect(),
        ),
        _ServiceEntry(
            key="database",
            is_configured=database_manager.database_needs_remote_monitor,
            is_disconnected=lambda: is_remote_service_disconnected("database"),
            attempt_reconnect=lambda: database_manager.attempt_auto_reconnect(),
        ),
    ]
    return entries


def _check_service(entry: _ServiceEntry) -> None:
    """Reconnect one service if it's down, reachable and not cooling off."""
    key = entry.key
    try:
        if not entry.is_disconnected():
            _reconnect_attempts.pop(key, None)  # healthy: the next drop starts at 60 s
            return
        if not is_service_reachable(key):
            _unreachable_services.add(key)
            return
        if key in _unreachable_services:
            # The service itself just came back, so earlier failures don't count.
            _unreachable_services.discard(key)
            _clear_reconnect_cooldown(key)
        if not _reconnect_cooldown_elapsed(key):
            return
        if _monitor_stop.is_set() or is_shutdown_in_progress():
            return
        logger.info("Connection monitor attempting auto-reconnect for %s", key)
        _mark_reconnect_attempt(key)
        entry.attempt_reconnect()
    except Exception:
        logger.debug("monitor reconnect failed for %s", key, exc_info=True)


def _start_service_check(entry: _ServiceEntry) -> None:
    """Check a service on its own thread, so one slow reconnect can't hold up the others."""
    running = _service_workers.get(entry.key)
    if running is not None and running.is_alive():
        return
    worker = threading.Thread(
        target=_check_service,
        args=(entry,),
        name=f"Reconnect-{entry.key}",
        daemon=True,
    )
    _service_workers[entry.key] = worker
    worker.start()


def _monitor_loop() -> None:
    logger.info("Connection monitor started")
    registry = _build_registry()
    while not _monitor_stop.is_set():
        try:
            if is_shutdown_in_progress():
                break

            is_internet_available()

            if _auto_reconnect_enabled() and _internet_online:
                for entry in registry:
                    if _monitor_stop.is_set() or is_shutdown_in_progress():
                        break
                    try:
                        if entry.is_configured():
                            _start_service_check(entry)
                    except Exception:
                        logger.debug(
                            "monitor check failed for %s", entry.key, exc_info=True
                        )
        except Exception:
            logger.error("Connection monitor loop error", exc_info=True)

        interval = (
            _MONITOR_OFFLINE_INTERVAL_SEC if _network_suspect else _MONITOR_INTERVAL_SEC
        )
        before = time.time()
        _monitor_stop.wait(interval)
        if time.time() - before > interval + _SLEEP_GAP_SEC and not _monitor_stop.is_set():
            try:
                _note_computer_woke()
            except Exception:
                logger.debug("connection check after sleep failed", exc_info=True)

    logger.info("Connection monitor stopped")


def start() -> None:
    """Start the background connection monitor thread."""
    global _monitor_thread
    if _monitor_thread is not None and _monitor_thread.is_alive():
        return
    _monitor_stop.clear()
    _monitor_thread = threading.Thread(
        target=_monitor_loop,
        name="ConnectionMonitor",
        daemon=True,
    )
    _monitor_thread.start()
    logger.debug("Connection monitor thread scheduled")


def stop() -> None:
    """Signal the connection monitor to stop."""
    _monitor_stop.set()
    deadline = time.monotonic() + 5.0
    for thread in (_monitor_thread, *list(_service_workers.values())):
        if thread is not None and thread.is_alive():
            thread.join(timeout=max(0.0, deadline - time.monotonic()))
