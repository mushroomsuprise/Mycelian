# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""OBS Studio WebSocket (v5) integration — ReqClient requests and EventClient subscriptions.

All obsws-python socket I/O runs on this module's daemon thread. Connector actions enqueue
requests; OBS events dispatch to ConnectorManager via ``asyncio.run_coroutine_threadsafe``.
"""

from __future__ import annotations

import asyncio
import concurrent.futures
import itertools
import json
import logging
import queue
from collections.abc import Mapping
import threading
import time
from typing import Any, Callable, Dict, List, Optional, Tuple

from .hub_safe_lock import HubSafeLock

logger = logging.getLogger(__name__)

# When OBS is not running yet, reconnect with exponential backoff between attempts.
_CONNECT_ATTEMPT_FIRST_WAIT_SEC = 5.0
_CONNECT_ATTEMPT_MAX_WAIT_SEC = 45.0
_CONNECT_ATTEMPT_BACKOFF_FACTOR = 1.35
# While waiting, look for OBS starting on this computer this often; when it does, try at once and
# then every _OBS_STARTING_RETRY_SEC for _OBS_STARTING_WINDOW_SEC (its WebSocket server needs a moment).
_OBS_PROCESS_CHECK_SEC = 2.0
_OBS_STARTING_RETRY_SEC = 3.0
_OBS_STARTING_WINDOW_SEC = 60.0
# Worker thread poll while OBS integration disabled in Settings.
_DISABLED_POLL_INTERVAL_SEC = 15.0
# After unexpected thread errors, pause before restarting the outer loop.
_THREAD_ERROR_COOLDOWN_SEC = 10.0
# Consecutive idle health-check failures (~queue_empty interval) → drop stale socket.
_IDLE_HEALTH_DROP_AFTER_FAILS = 4
# Idle worker tick: reconnect-wakeup and EventClient-death checks run every tick.
_IDLE_TICK_SEC = 0.25
# Idle health probe (GetStreamStatus + GetRecordStatus) spacing, measured from the
# previous probe's start. Every second idle tick (was every 0.3 s tick).
_IDLE_HEALTH_INTERVAL_SEC = 0.45
# Socket timeouts (seconds) — keep connect/health probes short so the UI stays responsive.
# Each socket step may take this long; the whole connect (TCP, WebSocket upgrade, Hello, Identify,
# GetVersion) gets _CONNECT_BUDGET_SEC. Windows tries ::1 before 127.0.0.1 for "localhost".
_CONNECT_TIMEOUT_SEC = 5.0
_CONNECT_BUDGET_SEC = 8.0
_RPC_TIMEOUT_SEC = 5.0
_HEALTH_TIMEOUT_SEC = 2.0
_EVENT_DISCONNECT_JOIN_TIMEOUT_SEC = 2.0
_SNAPSHOT_YIELD_EVERY_N_SCENES = 3
# Space PressInputPropertiesButton calls so a one-shot Mycelian overlay refresh
# does not stampede CEF / the overlay config cache.
_BROWSER_REFRESH_STAGGER_SEC = 0.3

_CONNECTOR_OPS = frozenset(
    {
        "set_program_scene",
        "set_preview_scene",
        "set_source_enabled",
        "toggle_source",
        "set_source_transform",
        "set_input_mute",
        "toggle_input_mute",
        "start_stream",
        "stop_stream",
        "toggle_stream",
        "start_record",
        "stop_record",
        "toggle_record",
        "set_filter_enabled",
        "toggle_filter",
        "set_filter_settings",
        "media_action",
        "start_replay_buffer",
        "stop_replay_buffer",
        "toggle_replay_buffer",
        "save_replay_buffer",
        "start_virtual_cam",
        "stop_virtual_cam",
        "toggle_virtual_cam",
        "set_studio_mode",
        "studio_transition",
        "save_screenshot",
        "set_text",
    }
)

# Input kinds that record a microphone or line-in (Windows, macOS, Linux).
_MIC_KINDS = frozenset(
    {"wasapi_input_capture", "coreaudio_input_capture", "pulse_input_capture", "alsa_input_capture",
     "jack_input_capture", "pipewire_audio_input_capture"}
)

# OBS request names for the argument-less output operations.
_SIMPLE_REQUESTS = {
    "start_replay_buffer": "StartReplayBuffer",
    "stop_replay_buffer": "StopReplayBuffer",
    "toggle_replay_buffer": "ToggleReplayBuffer",
    "save_replay_buffer": "SaveReplayBuffer",
    "start_virtual_cam": "StartVirtualCam",
    "stop_virtual_cam": "StopVirtualCam",
    "toggle_virtual_cam": "ToggleVirtualCam",
    "studio_transition": "TriggerStudioModeTransition",
}

MEDIA_ACTIONS = ("play", "pause", "restart", "stop", "next", "previous")
SCREENSHOT_FORMATS = ("png", "jpg", "webp", "bmp")

_TRANSFORM_SNAKE_TO_CAMEL = {
    "position_x": "positionX",
    "position_y": "positionY",
    "rotation": "rotation",
    "scale_x": "scaleX",
    "scale_y": "scaleY",
    "alignment": "alignment",
    "bounds_type": "boundsType",
    "bounds_alignment": "boundsAlignment",
    "bounds_width": "boundsWidth",
    "bounds_height": "boundsHeight",
    "crop_left": "cropLeft",
    "crop_top": "cropTop",
    "crop_right": "cropRight",
    "crop_bottom": "cropBottom",
    "width": "width",
    "height": "height",
}


def _truthy(raw: Any) -> bool:
    if isinstance(raw, bool):
        return raw
    s = str(raw).strip().lower()
    return s in ("1", "true", "yes", "on")


def _coerce_numeric(val: Any) -> Any:
    if val is None or val == "":
        return None
    if isinstance(val, bool):
        return val
    if isinstance(val, (int, float)):
        return val
    try:
        s = str(val).strip()
        if "." in s:
            return float(s)
        return int(s)
    except (ValueError, TypeError):
        return val


def _screenshot_path(raw_path: Any, source: str, fmt: str, now: Optional[float] = None) -> str:
    """Resolve the screenshot target. A path without an image extension is a folder: a
    timestamped file name is added. Either separator works (OBS on Windows accepts "/")."""
    path = str(raw_path or "").strip()
    if not path:
        raise ValueError("file_path is required (a folder or a full file name)")
    stamp = time.strftime("%Y%m%d_%H%M%S", time.localtime(now if now is not None else time.time()))
    path = path.replace("{timestamp}", stamp)
    tail = path.rsplit("/", 1)[-1].rsplit("\\", 1)[-1]
    if "." in tail and tail.rsplit(".", 1)[-1].lower() in SCREENSHOT_FORMATS + ("jpeg",):
        return path
    safe = "".join(c if c.isalnum() or c in "-_ " else "_" for c in source).strip() or "source"
    return f"{path.rstrip('/').rstrip(chr(92))}/{safe}_{stamp}.{fmt}"


def _attr(data: Any, *names: str) -> Any:
    """Read an attribute/snake-case or camel-case key from a dataclass/object or nested dict."""

    if isinstance(data, Mapping) and not isinstance(data, (str, bytes, bytearray)):
        for n in names:
            if n in data:
                return data[n]
        return None
    for n in names:
        # Callers pass None as a "no alternate name" placeholder.
        if isinstance(n, str) and hasattr(data, n):
            return getattr(data, n)
    return None


def unique_obs_input_name(base: str, existing: Any) -> str:
    """Return ``base``, or ``base 2``, ``base 3``, … when that input name is taken.

    OBS input names are global. Creating a source with a name that already
    exists fails, so callers must pass the live input list.
    """
    taken = {str(name) for name in (existing or []) if str(name).strip()}
    name = str(base or "").strip() or "Mycelian"
    if name not in taken:
        return name
    for n in range(2, 10001):
        candidate = f"{name} {n}"
        if candidate not in taken:
            return candidate
    raise RuntimeError(f'OBS already has a source named "{name}"')


def adjusted_obs_input_name(base: str, existing: Any) -> Tuple[str, str]:
    """Return ``(name, explanation)``.

    Explanation is empty when *base* is already free. Otherwise the name has
    `` 2``, `` 3``, … appended and the explanation says why.
    """
    requested = str(base or "").strip()
    chosen = unique_obs_input_name(requested, existing)
    if not requested or chosen == requested:
        return chosen, ""
    return chosen, (
        f'A source named "{requested}" already exists in OBS, '
        f'so the name was changed to "{chosen}".'
    )


def browser_source_input_settings(
    url: str,
    width: int,
    height: int,
    *,
    reroute_audio: bool = False,
    fps_custom: bool = False,
    fps: Optional[int] = None,
    shutdown: bool = True,
    restart_when_active: bool = False,
) -> Dict[str, Any]:
    """OBS browser_source inputSettings. Custom CSS is always empty."""
    settings: Dict[str, Any] = {
        "url": str(url or ""),
        "width": int(width),
        "height": int(height),
        "css": "",
        "reroute_audio": bool(reroute_audio),
        "fps_custom": bool(fps_custom),
        "shutdown": bool(shutdown),
        "restart_when_active": bool(restart_when_active),
    }
    if fps_custom:
        settings["fps"] = int(60 if fps is None else fps)
    return settings


def _gather_transform_overrides(obs_args: Dict[str, Any]) -> Dict[str, Any]:
    """Map catalog snake_case args to OBS sceneItemTransform keys (camelCase)."""
    out: Dict[str, Any] = {}
    for snake, camel in _TRANSFORM_SNAKE_TO_CAMEL.items():
        if snake not in obs_args:
            continue
        raw = obs_args.get(snake)
        if raw is None or raw == "":
            continue
        coerced = _coerce_numeric(raw)
        out[camel] = coerced
    return out


def _size_as_scale(overrides: Dict[str, Any], current: Dict[str, Any]) -> Dict[str, Any]:
    """Turn ``width`` / ``height`` in pixels, which OBS only reports, into fields it can set."""
    out = dict(overrides)
    boxed = str(out.get("boundsType") or current.get("boundsType") or "OBS_BOUNDS_NONE") != "OBS_BOUNDS_NONE"
    for size, scale, bounds, source in (("width", "scaleX", "boundsWidth", "sourceWidth"),
                                        ("height", "scaleY", "boundsHeight", "sourceHeight")):
        if size not in out:
            continue
        wanted = out.pop(size)
        if not isinstance(wanted, (int, float)):
            raise ValueError(f"{size} must be a number")
        if boxed:
            out.setdefault(bounds, wanted)
            continue
        natural = current.get(source)
        if not natural:
            raise RuntimeError(f"OBS can't set the {size}: the source has no size yet")
        out.setdefault(scale, wanted / natural)
    return out


def _is_transient_connect_error(exc: BaseException) -> bool:
    """Typical failures when OBS is off or restarting (avoid noisy logs)."""

    if isinstance(exc, (ConnectionRefusedError, BrokenPipeError, ConnectionResetError, TimeoutError)):
        return True
    if type(exc).__name__ == "OBSSDKError":
        return True
    msg = str(exc).lower()
    if "no password provided" in msg or "authentication enabled" in msg:
        return True
    return type(exc).__name__ in ("WebSocketTimeoutException", "WebSocketBadStatusException")


_LOCAL_HOST_NAMES = frozenset({"", "localhost", "127.0.0.1", "::1", "0.0.0.0"})


def normalize_obs_address(host: Any, port: Any) -> Tuple[str, int]:
    """(host, port) from what the user typed: drops ``ws://`` / ``wss://``, a trailing path, IPv6
    brackets and an embedded ``:port`` (which wins over the port field)."""
    text = str(host or "").strip()
    for scheme in ("ws://", "wss://", "http://", "https://"):
        if text.lower().startswith(scheme):
            text = text[len(scheme):]
    text = text.split("/", 1)[0].strip()
    try:
        number = int(port or 4455)
    except (TypeError, ValueError):
        number = 4455
    if text.startswith("["):  # [::1]:4455
        inner, _, rest = text[1:].partition("]")
        text = inner
        if rest.startswith(":") and rest[1:].isdigit():
            number = int(rest[1:])
    elif text.count(":") == 1:  # host:4455 (a bare IPv6 address has several colons)
        name, _, tail = text.partition(":")
        if tail.isdigit():
            text, number = name, int(tail)
    if not 1 <= number <= 65535:
        number = 4455
    return (text or "localhost"), number


_local_addr_cache: list = [0.0, frozenset()]
_LOCAL_ADDR_TTL_SEC = 60.0


def _local_addresses() -> frozenset:
    """This computer's own IP addresses (OBS's Show Connect Info shows one of them), cached a minute."""
    import socket

    now = time.monotonic()
    if _local_addr_cache[1] and now - _local_addr_cache[0] < _LOCAL_ADDR_TTL_SEC:
        return _local_addr_cache[1]
    # Interface addresses only: a hostname lookup can block for seconds when DNS is down.
    found = set()
    try:
        import psutil

        for addrs in psutil.net_if_addrs().values():
            for a in addrs:
                if a.family in (socket.AF_INET, socket.AF_INET6):
                    found.add(str(a.address).split("%", 1)[0])
    except Exception:
        pass
    _local_addr_cache[0], _local_addr_cache[1] = now, frozenset(a.lower() for a in found)
    return _local_addr_cache[1]


def obs_host_is_this_computer(host: Any) -> bool:
    """True for localhost and for any of this computer's own addresses."""
    name, _port = normalize_obs_address(host, 4455)
    name = name.lower()
    return name in _LOCAL_HOST_NAMES or name in _local_addresses()


def _ensure_no_proxy_for_localhost() -> None:
    """websocket-client honours http_proxy even for localhost unless no_proxy lists it."""
    import os

    wanted = ("localhost", "127.0.0.1", "::1")
    for key in ("no_proxy", "NO_PROXY"):
        current = [x.strip() for x in (os.environ.get(key) or "").split(",") if x.strip()]
        missing = [w for w in wanted if w not in current]
        if missing and (current or any(os.environ.get(k) for k in ("http_proxy", "HTTP_PROXY", "all_proxy", "ALL_PROXY"))):
            os.environ[key] = ",".join(current + missing)


def classify_connect_error(exc: Optional[BaseException], host: str, port: int) -> Dict[str, str]:
    """What went wrong connecting to OBS, in words the user can act on:
    ``{"kind", "title", "message", "hint", "details"}``. ``exc`` None means the connect timed out."""
    address = f"{host}:{port}"
    local = obs_host_is_this_computer(host)
    raw = f"{type(exc).__name__}: {exc}" if exc is not None else "No answer in time"
    name = type(exc).__name__ if exc is not None else ""
    msg = str(exc or "").lower()
    auth = _obs_auth_problem(exc) if exc is not None else None
    settings = "In OBS open Tools → WebSocket Server Settings."
    if auth == "missing":
        return {"kind": "auth_missing", "title": "OBS needs a WebSocket password",
                "message": "OBS has WebSocket authentication turned on, but no password is set in Mycelian.",
                "hint": f"{settings} Click Show Connect Info and copy the Server Password into Settings → OBS.",
                "details": raw}
    if auth == "wrong":
        return {"kind": "auth_wrong", "title": "OBS rejected the WebSocket password",
                "message": "The password in Settings → OBS doesn't match the one in OBS.",
                "hint": f"{settings} Click Show Connect Info, copy the Server Password again and paste it in Settings → OBS.",
                "details": raw}
    if exc is None or name in ("WebSocketTimeoutException", "TimeoutError", "timeout") or "timed out" in msg:
        return {"kind": "timeout", "title": f"OBS didn't answer at {address}",
                "message": "Something is listening there, but it didn't finish the WebSocket handshake in time.",
                "hint": "Check the port matches Tools → WebSocket Server Settings (4455 by default). OBS older than 28 "
                        "uses a different WebSocket plugin on port 4444: update OBS. If OBS is on another computer, "
                        "check its firewall.",
                "details": raw}
    if isinstance(exc, ConnectionRefusedError) or "refused" in msg or "errno 61" in msg or "errno 111" in msg or "10061" in msg:
        if local:
            return {"kind": "refused", "title": "OBS's WebSocket server is off",
                    "message": f"Nothing is accepting connections on port {port} of this computer.",
                    "hint": f"Open OBS, then {settings[3:].lower().rstrip('.')} and tick Enable WebSocket server. "
                            "Check the port there matches Settings → OBS.",
                    "details": raw}
        return {"kind": "refused", "title": f"OBS at {address} refused the connection",
                "message": "That computer is reachable, but nothing accepts connections on that port.",
                "hint": "On that computer, open OBS and turn on its WebSocket server, check the port, and allow it "
                        "through the firewall.",
                "details": raw}
    if name == "WebSocketAddressException" or "getaddrinfo" in msg or "name or service not known" in msg or "nodename nor servname" in msg:
        return {"kind": "host", "title": f"Mycelian can't find the computer “{host}”",
                "message": "The host in Settings → OBS isn't a name or address this computer can look up.",
                "hint": "If OBS runs on this computer, set the host to localhost. Otherwise use that computer's IP address.",
                "details": raw}
    if name == "WebSocketBadStatusException" or "handshake status" in msg:
        return {"kind": "not_websocket", "title": f"Port {port} isn't OBS's WebSocket server",
                "message": "Something answered there, but not as an OBS WebSocket server.",
                "hint": f"{settings} Copy the Server Port into Settings → OBS (4455 by default).",
                "details": raw}
    if isinstance(exc, (ConnectionResetError, BrokenPipeError)) or "connection is already closed" in msg or name == "WebSocketConnectionClosedException":
        return {"kind": "closed", "title": "OBS closed the connection",
                "message": "OBS accepted the connection, then closed it. It may be starting up or shutting down.",
                "hint": "Mycelian tries again on its own. If it keeps happening, restart OBS.",
                "details": raw}
    if isinstance(exc, OSError) and ("unreachable" in msg or "no route" in msg):
        return {"kind": "unreachable", "title": f"Can't reach {host}",
                "message": "The network can't get to that computer.",
                "hint": "Check both computers are on the same network, and that the IP address hasn't changed.",
                "details": raw}
    return {"kind": "other", "title": f"Couldn't connect to OBS at {address}",
            "message": "The connection failed for a reason Mycelian doesn't recognise.",
            "hint": "Check the host, port and password in Settings → OBS, then test again. The details say what OBS or the network reported.",
            "details": raw}


def _is_timeout(exc: BaseException) -> bool:
    return isinstance(exc, TimeoutError) or "Timeout" in type(exc).__name__ or "timed out" in str(exc).lower()


def _obs_auth_problem(exc: BaseException) -> Optional[str]:
    """``missing`` / ``wrong`` when OBS refused the WebSocket password, else None.

    obsws-python raises "authentication enabled but no password provided" when no password
    is set, and "failed to identify client…" when OBS closes the socket after a wrong one.
    """
    msg = str(exc).lower()
    if "no password provided" in msg or "authentication enabled" in msg:
        return "missing"
    if "failed to identify client" in msg:
        return "wrong"
    return None


def _close_late_session(fut: "concurrent.futures.Future[Any]") -> None:
    try:
        session = fut.result()
    except Exception:
        return
    try:
        session[0].disconnect()
        logger.debug("Closed an OBS session that connected after its time ran out")
    except Exception:
        pass


class ObsServiceImpl:
    def __init__(self) -> None:
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._req_queue: queue.Queue[
            Tuple[Optional[concurrent.futures.Future[Any]], str, Dict[str, Any]]
        ] = queue.Queue(maxsize=500)
        self._cache_lock = HubSafeLock()
        self._snapshot: Dict[str, Any] = {
            "scene_names": [],
            "input_names": [],
            "sources_by_scene": {},
            "stream_output_active": False,
            "stream_output_state": "",
            "record_output_active": False,
            "record_output_state": "",
            "current_program_scene_name": "",
            "filters_by_source": {},
        }
        self._req_client: Any = None
        self._ev_client: Any = None
        self._connector_loop: Optional[asyncio.AbstractEventLoop] = None
        self._obs_version: str = ""
        self._websocket_version: str = ""
        self._reconnect_wakeup = threading.Event()
        self._last_connect_attempt: float = 0.0
        self._retry_after_fail_sec = _CONNECT_ATTEMPT_FIRST_WAIT_SEC
        self._idle_health_failures = 0
        self._last_idle_health_mono = 0.0
        self._phase_lock = HubSafeLock()
        self._phase = "disconnected"
        self._connect_executor: Optional[concurrent.futures.ThreadPoolExecutor] = None
        # (host, port, password hash) the user was last told OBS rejected; cleared on connect.
        self._auth_notified_sig: Optional[Tuple[str, int, int]] = None
        # Why the last connect failed (classify_connect_error), None once connected.
        self._last_error: Optional[Dict[str, str]] = None
        self._logged_error_kinds: set = set()  # warned once per kind+address, then DEBUG
        # apply_settings() bumps the sequence; a queued __reconnect__ older than the last one handled is ignored.
        self._reconnect_seq = 0
        self._reconnect_handled = 0
        self._request_timed_out = False  # a reply may still be in flight: reconnect to resync
        self._obs_seen_running: Optional[bool] = None
        self._obs_started_at = 0.0
        self._session = 0  # goes up each time OBS WebSocket connects
        # Replay buffer saves: the last file and the callers waiting for the next one.
        self._replay_lock = HubSafeLock()
        self._replay_waiters: List[concurrent.futures.Future[str]] = []
        self._last_replay_path = ""

    # --- Public API ---
    def set_connector_loop(self, loop: Optional[asyncio.AbstractEventLoop]) -> None:
        """Called from ConnectorProcessor when its asyncio loop is ready."""
        self._connector_loop = loop

    def start(self) -> None:
        th = self._thread
        if th is not None and th.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._thread_main, name="ObsWebSocket", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        try:
            self._req_queue.put_nowait((None, "__shutdown__", {}))
        except queue.Full:
            pass
        self._reconnect_wakeup.set()
        th = self._thread
        if th is not None:
            th.join(timeout=8.0)
            if not th.is_alive():
                self._thread = None
        pool = self._connect_executor
        if pool is not None:
            pool.shutdown(wait=False, cancel_futures=True)
            self._connect_executor = None
        self._set_phase("disconnected")

    def enqueue_obs_request(
        self, operation: str, obs_arguments: Optional[Dict[str, Any]] = None
    ) -> concurrent.futures.Future[Any]:
        fut: concurrent.futures.Future[Any] = concurrent.futures.Future()
        try:
            self._req_queue.put_nowait((fut, operation, dict(obs_arguments or {})))
        except queue.Full:
            fut.set_result((False, "OBS request queue is full", None))
        return fut

    def apply_settings(self) -> None:
        """Ask the worker thread to reconnect using current ``state_manager`` settings."""
        # New settings: the last failure (a wrong password, say) no longer describes them.
        self._auth_notified_sig = None
        self._last_error = None
        self._reconnect_seq += 1
        self._reconnect_wakeup.set()
        try:
            self._req_queue.put_nowait((None, "__reconnect__", {"seq": self._reconnect_seq}))
        except queue.Full:
            logger.warning("OBS reconnect signal dropped — queue full")

    def last_connect_error(self) -> Optional[Dict[str, str]]:
        """Why the last connect attempt failed (``classify_connect_error``), or None."""
        err = self._last_error
        return dict(err) if err else None

    def _consume_wakeup(self) -> None:
        self._reconnect_wakeup.clear()
        self._reconnect_handled = self._reconnect_seq
        self._retry_after_fail_sec = _CONNECT_ATTEMPT_FIRST_WAIT_SEC

    def _stale_reconnect(self, kw: Dict[str, Any]) -> bool:
        """A queued __reconnect__ whose wake-up was already handled."""
        return int((kw or {}).get("seq") or 0) <= self._reconnect_handled

    def _obs_just_started(self) -> bool:
        """True once when an OBS process appears on this computer (for a local host)."""
        try:
            from . import dataobjects
            from .obs_browser_docks import obs_process_is_running

            if not obs_host_is_this_computer(dataobjects.state_manager.get_obs_data().host):
                return False
            running = bool(obs_process_is_running())
        except Exception:
            return False
        before, self._obs_seen_running = self._obs_seen_running, running
        if running and before is False:
            self._obs_started_at = time.monotonic()
            return True
        return False

    def enqueue_refresh_snapshot(self) -> concurrent.futures.Future[Any]:
        """Queue a snapshot rebuild on the OBS worker thread (preferred for UI)."""
        return self.enqueue_obs_request("__refresh_snapshot__", {})

    def refresh_snapshot_blocking(self, timeout_s: float = 12.0) -> Tuple[bool, str]:
        """Wait for a snapshot rebuild. Do not call from the NiceGUI main thread."""
        fut = self.enqueue_refresh_snapshot()
        try:
            raw = fut.result(timeout=timeout_s)
            if isinstance(raw, tuple) and raw[0]:
                return True, ""
            msg = ""
            if isinstance(raw, tuple) and len(raw) > 1 and raw[1]:
                msg = str(raw[1])
            return False, msg or "snapshot failed"
        except Exception as e:
            return False, str(e)

    def get_connector_snapshot(self) -> Dict[str, Any]:
        with self._cache_lock:
            return {
                "scene_names": list(self._snapshot["scene_names"]),
                "input_names": list(self._snapshot["input_names"]),
                "sources_by_scene": {
                    k: dict(v)
                    for k, v in (self._snapshot.get("sources_by_scene") or {}).items()
                    if isinstance(v, dict)
                },
                "stream_output_active": bool(self._snapshot.get("stream_output_active")),
                "stream_output_state": str(self._snapshot.get("stream_output_state") or ""),
                "record_output_active": bool(self._snapshot.get("record_output_active")),
                "record_output_state": str(self._snapshot.get("record_output_state") or ""),
                "current_program_scene_name": str(
                    self._snapshot.get("current_program_scene_name") or ""
                ),
                "filters_by_source": {
                    k: list(v) for k, v in (self._snapshot.get("filters_by_source") or {}).items()
                },
            }

    def expect_replay_save(self) -> concurrent.futures.Future[str]:
        """Future resolved with the path of the next replay buffer save (call before saving)."""
        fut: concurrent.futures.Future[str] = concurrent.futures.Future()
        with self._replay_lock:
            self._replay_waiters = [w for w in self._replay_waiters if not w.done()]
            self._replay_waiters.append(fut)
        return fut

    def last_replay_path(self) -> str:
        with self._replay_lock:
            return self._last_replay_path

    def _replay_saved(self, path: str) -> None:
        with self._replay_lock:
            self._last_replay_path = path
            waiters, self._replay_waiters = self._replay_waiters, []
        for fut in waiters:
            if not fut.done():
                fut.set_result(path)

    def get_connection_phase(self) -> str:
        """``disconnected`` | ``connecting`` | ``connected`` | ``disconnecting``."""
        with self._phase_lock:
            return self._phase

    def auth_failed(self) -> bool:
        """True after OBS refused the WebSocket password, until the next successful connect."""
        return self._auth_notified_sig is not None

    def is_connected(self) -> bool:
        return self.get_connection_phase() == "connected" and self._req_client is not None

    def connection_session(self) -> int:
        """Number of the current (or last) OBS WebSocket connection; 0 before the first."""
        return self._session

    def is_enabled(self) -> bool:
        """True when OBS WebSocket integration is enabled in Settings."""
        return self._load_enabled_settings()

    def get_status_line(self) -> str:
        phase = self.get_connection_phase()
        if phase == "connected":
            return f"{self._obs_version or 'Connected'}"
        if phase == "connecting":
            return "Connecting"
        if phase == "disconnecting":
            return "Disconnecting"
        return "Disconnected"

    def connection_details(self) -> Tuple[bool, str, str]:
        """connected, OBS version/plugin string, WebSocket RPC version."""
        return (
            self.is_connected(),
            self._obs_version or "",
            self._websocket_version or "",
        )

    def _set_phase(self, phase: str) -> None:
        with self._phase_lock:
            self._phase = phase

    def _should_abort_connect(self) -> bool:
        return self._stop.is_set() or self._reconnect_wakeup.is_set()

    def _replace_connect_executor(self) -> None:
        pool = self._connect_executor
        self._connect_executor = None
        if pool is not None:
            pool.shutdown(wait=False, cancel_futures=True)

    def _get_connect_executor(self) -> concurrent.futures.ThreadPoolExecutor:
        pool = self._connect_executor
        if pool is None:
            pool = concurrent.futures.ThreadPoolExecutor(
                max_workers=1, thread_name_prefix="ObsConnect"
            )
            self._connect_executor = pool
        return pool

    # --- Worker loop ---
    def _thread_main(self) -> None:
        while not self._stop.is_set():
            try:
                self._disconnect_clients()
                if not self._load_enabled_settings():
                    self._retry_after_fail_sec = _CONNECT_ATTEMPT_FIRST_WAIT_SEC
                    idle = self._disconnect_idle_wait_or_drain_queue(
                        _DISABLED_POLL_INTERVAL_SEC
                    )
                    if idle == "shutdown":
                        break
                    continue

                self._connect_blocking()
                if self._req_client is None:
                    # Keep draining the queue (settings refresh, queued ops fail fast).
                    idle = self._disconnect_idle_wait_or_drain_queue(
                        self._retry_after_fail_sec
                    )
                    if idle == "shutdown":
                        break
                    if idle == "done":
                        self._retry_after_fail_sec = min(
                            _CONNECT_ATTEMPT_MAX_WAIT_SEC,
                            round(
                                self._retry_after_fail_sec
                                * _CONNECT_ATTEMPT_BACKOFF_FACTOR,
                                3,
                            ),
                        )
                    continue

                self._retry_after_fail_sec = _CONNECT_ATTEMPT_FIRST_WAIT_SEC
                self._idle_health_failures = 0
                self._last_idle_health_mono = 0.0
                self._run_loop_iteration()
            except Exception as e:
                logger.error("OBS service thread error: %s", e, exc_info=True)
                self._disconnect_clients()
                self._retry_after_fail_sec = _CONNECT_ATTEMPT_FIRST_WAIT_SEC
                idle = self._disconnect_idle_wait_or_drain_queue(_THREAD_ERROR_COOLDOWN_SEC)
                if idle == "shutdown":
                    break

    def _disconnect_idle_wait_or_drain_queue(self, wait_seconds: float) -> str:
        """Wait up to ``wait_seconds``, draining queue-safe ops.

        Returns ``shutdown``, ``wake`` (__reconnect__ short-circuit), or ``done`` after the wait."""

        if time.monotonic() - self._obs_started_at < _OBS_STARTING_WINDOW_SEC:
            wait_seconds = min(wait_seconds, _OBS_STARTING_RETRY_SEC)  # OBS just opened: keep trying
        deadline = time.monotonic() + max(0.0, wait_seconds)
        next_process_check = 0.0
        while time.monotonic() < deadline and not self._stop.is_set():
            if self._reconnect_wakeup.is_set():
                self._consume_wakeup()
                return "wake"
            if time.monotonic() >= next_process_check:
                next_process_check = time.monotonic() + _OBS_PROCESS_CHECK_SEC
                if self._obs_just_started():
                    logger.info("OBS started; connecting now")
                    self._retry_after_fail_sec = _CONNECT_ATTEMPT_FIRST_WAIT_SEC
                    return "wake"

            remaining = deadline - time.monotonic()
            slice_s = max(0.01, min(_OBS_PROCESS_CHECK_SEC, remaining))
            try:
                item = self._req_queue.get(timeout=slice_s)
            except queue.Empty:
                continue
            fut, op, kw = item
            if op == "__shutdown__":
                return "shutdown"
            if op == "__reconnect__":
                if self._stale_reconnect(kw):
                    continue
                self._consume_wakeup()
                return "wake"
            if op == "__refresh_snapshot__":
                if fut is not None:
                    fut.set_result((False, "Not connected"))
                continue
            if op == "__browser_source_size__":
                if fut is not None:
                    fut.set_result((False, "OBS is not connected", None))
                continue
            if op == "__refresh_mycelian_browser_sources__":
                if fut is not None:
                    fut.set_result((False, "OBS is not connected", None))
                continue
            if op == "__create_browser_source__":
                if fut is not None:
                    fut.set_result((False, "OBS is not connected", None))
                continue
            if op in ("__scene_browser_urls__", "__repoint_browser_sources__"):
                if fut is not None:
                    fut.set_result((False, "OBS is not connected", None))
                continue
            if fut is not None:
                fut.set_result((False, "OBS is not connected", None))

        return "shutdown" if self._stop.is_set() else "done"

    def _run_loop_iteration(self) -> None:
        """Drain request queue until shutdown or disconnect."""
        while not self._stop.is_set():
            try:
                item = self._req_queue.get(timeout=_IDLE_TICK_SEC)
            except queue.Empty:
                if self._reconnect_wakeup.is_set():
                    self._consume_wakeup()
                    return
                if self._request_timed_out:
                    # A late reply would be read as the answer to the next request: start a fresh session.
                    self._request_timed_out = False
                    logger.info("OBS request timed out; reconnecting so replies stay in step")
                    self._disconnect_clients()
                    return
                # Keep snapshot fresh lightly (stream/record state)
                now = time.monotonic()
                if (
                    self._req_client
                    and now - self._last_idle_health_mono >= _IDLE_HEALTH_INTERVAL_SEC
                ):
                    self._last_idle_health_mono = now
                    try:
                        self._update_output_flags_only(use_health_timeout=True)
                        self._idle_health_failures = 0
                    except Exception:
                        self._idle_health_failures += 1
                        if (
                            self._idle_health_failures >= _IDLE_HEALTH_DROP_AFTER_FAILS
                        ):
                            logger.info(
                                "OBS websocket appeared dead — reconnecting after idle probe failures",
                            )
                            self._disconnect_clients()
                            return
                ev = self._ev_client
                if ev is not None:
                    worker = getattr(ev, "worker", None)
                    if worker is not None and not worker.is_alive():
                        logger.info(
                            "OBS EventClient worker died — reconnecting"
                        )
                        self._disconnect_clients()
                        return
                continue
            fut, op, kw = item
            if op == "__shutdown__":
                break
            if op == "__reconnect__":
                if self._stale_reconnect(kw):
                    continue  # its wake-up already reconnected
                self._consume_wakeup()
                return
            try:
                if op == "__refresh_snapshot__":
                    if self._req_client is None:
                        if fut:
                            fut.set_result((False, "Not connected"))
                    else:
                        self._refresh_snapshot_locked()
                        if fut:
                            fut.set_result((True, None))
                    continue
                if op == "__read_mutes__":
                    if self._req_client is not None:
                        self._tell_overlays()
                    if fut:
                        fut.set_result((self._req_client is not None, None))
                    continue
                if op == "__browser_source_size__":
                    if self._req_client is None:
                        if fut:
                            fut.set_result((False, "Not connected", None))
                    else:
                        try:
                            payload = self._lookup_browser_source_size_locked(
                                str(kw.get("route") or ""),
                                kw.get("port"),
                            )
                            if fut:
                                fut.set_result((True, None, payload))
                        except Exception as e:
                            self._note_request_error(e)
                            if fut:
                                fut.set_result((False, str(e), None))
                    continue
                if op == "__refresh_mycelian_browser_sources__":
                    if self._req_client is None:
                        if fut:
                            fut.set_result((False, "Not connected", None))
                    else:
                        try:
                            payload = self._refresh_mycelian_browser_sources_locked(
                                kw.get("port"),
                                kw.get("template_routes") or [],
                                kw.get("status"),
                                kw.get("pressed"),
                            )
                            if fut:
                                fut.set_result((True, None, payload))
                        except Exception as e:
                            self._note_request_error(e)
                            if fut:
                                fut.set_result((False, str(e), None))
                    continue
                if op == "__create_browser_source__":
                    if self._req_client is None:
                        if fut:
                            fut.set_result((False, "Not connected", None))
                    else:
                        try:
                            payload = self._create_browser_source_locked(kw or {})
                            if fut:
                                fut.set_result((True, None, payload))
                        except Exception as e:
                            self._note_request_error(e)
                            if fut:
                                fut.set_result((False, str(e), None))
                    continue
                if op == "__program_screenshot__":
                    if self._req_client is None:
                        if fut:
                            fut.set_result((False, "Not connected", None))
                    else:
                        try:
                            picture = self._program_screenshot_locked()
                            if fut:
                                fut.set_result((True, None, picture))
                        except Exception as e:
                            self._note_request_error(e)
                            if fut:
                                fut.set_result((False, str(e), None))
                    continue
                if op == "__health_stats__":
                    if self._req_client is None:
                        if fut:
                            fut.set_result((False, "Not connected", None))
                    else:
                        try:
                            payload = self._health_stats_locked()
                            if fut:
                                fut.set_result((True, None, payload))
                        except Exception as e:
                            self._note_request_error(e)
                            if fut:
                                fut.set_result((False, str(e), None))
                    continue
                if op == "__last_replay__":
                    if self._req_client is None:
                        if fut:
                            fut.set_result((False, "Not connected", None))
                    else:
                        try:
                            resp = self._req_client.send("GetLastReplayBufferReplay", {}, raw=True)
                            path = str((resp or {}).get("savedReplayPath") or "") if isinstance(resp, dict) else ""
                            if fut:
                                fut.set_result((True, None, path))
                        except Exception as e:
                            self._note_request_error(e)
                            if fut:
                                fut.set_result((False, str(e), None))
                    continue
                if op == "__scene_browser_urls__":
                    if self._req_client is None:
                        if fut:
                            fut.set_result((False, "Not connected", None))
                    else:
                        try:
                            payload = self._scene_browser_urls_locked()
                            if fut:
                                fut.set_result((True, None, payload))
                        except Exception as e:
                            self._note_request_error(e)
                            if fut:
                                fut.set_result((False, str(e), None))
                    continue
                if op == "__repoint_browser_sources__":
                    if self._req_client is None:
                        if fut:
                            fut.set_result((False, "Not connected", None))
                    else:
                        try:
                            names = self._repoint_browser_sources_locked(**(kw or {}))
                            if fut:
                                fut.set_result((True, None, names))
                        except Exception as e:
                            self._note_request_error(e)
                            if fut:
                                fut.set_result((False, str(e), None))
                    continue
                if op == "__go_live__":
                    if self._req_client is None:
                        if fut:
                            fut.set_result((False, "Not connected", None))
                    else:
                        try:
                            payload = self._go_live_locked()
                            if fut:
                                fut.set_result((True, None, payload))
                        except Exception as e:
                            self._note_request_error(e)
                            if fut:
                                fut.set_result((False, str(e), None))
                    continue
                if op not in _CONNECTOR_OPS:
                    raise ValueError(f"Unknown OBS connector operation '{op}'")
                self._dispatch_connector_operation(op, kw or {})
                if fut:
                    fut.set_result((True, None, None))
            except Exception as e:
                self._note_request_error(e)
                msg = str(e)
                logger.warning("OBS connector op failed %s %s — %s", op, kw, msg)
                if fut:
                    fut.set_result((False, msg, None))

        self._disconnect_clients()

    def _note_request_error(self, exc: BaseException) -> None:
        if _is_timeout(exc):
            self._request_timed_out = True

    def _keep_replies_in_step(self, client: Any) -> None:
        """Make ``client`` ignore an answer that isn't for the request it just sent.

        obsws-python returns whatever message comes next. After one late answer every
        request would get the answer of the one before it, and nothing would fail.
        """
        base = getattr(client, "base_client", None)
        if base is None or not hasattr(base, "ws"):
            return
        from obsws_python.error import OBSSDKTimeoutError
        from websocket import WebSocketTimeoutException

        ids = itertools.count(1)

        def req(req_type: str, req_data: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
            request: Dict[str, Any] = {"requestType": req_type, "requestId": f"mycelian-{next(ids)}"}
            if req_data:
                request["requestData"] = req_data
            try:
                base.ws.send(json.dumps({"op": 6, "d": request}))
                while True:
                    answer = json.loads(base.ws.recv())["d"]
                    if answer.get("requestId") == request["requestId"]:
                        return answer
                    logger.debug("OBS: skipped a late answer to %s", answer.get("requestType"))
            except WebSocketTimeoutException as e:
                # Noted here too: optional requests swallow their errors, and what they
                # asked for is missing until the next connect reads everything again.
                self._request_timed_out = True
                raise OBSSDKTimeoutError("Timeout while trying to send the request") from e

        base.req = req

    def _load_enabled_settings(self) -> bool:
        """Return True when integration should remain active."""
        try:
            from . import dataobjects

            obs = dataobjects.state_manager.get_obs_data()
            if not obs.enabled:
                return False
            return True
        except Exception as e:
            logger.debug("OBS settings load: %s", e)
            return False

    def _connection_kwargs(self, mode: str = "rpc") -> Dict[str, Any]:
        from . import dataobjects

        if mode == "connect":
            timeout = _CONNECT_TIMEOUT_SEC
        elif mode == "health":
            timeout = _HEALTH_TIMEOUT_SEC
        else:
            timeout = _RPC_TIMEOUT_SEC

        obs = dataobjects.state_manager.get_obs_data()
        host, port = normalize_obs_address(obs.host, obs.port)
        # OBS passwords never start or end with spaces; a pasted one often does.
        pwd = str(getattr(obs, "password", "") or "").strip()
        kwargs: Dict[str, Any] = {
            "host": host,
            "port": port,
            "password": pwd,
            "timeout": timeout,
        }
        return kwargs

    @staticmethod
    def _establish_req_session(
        kw: Dict[str, Any],
    ) -> Tuple[Any, str, str]:
        """Run on ObsConnect pool thread — blocking ReqClient connect + identify."""
        from obsws_python import ReqClient

        rc = ReqClient(**kw)
        resp = rc.get_version()
        plug = getattr(resp, "obs_version", getattr(resp, "obsVersion", "") or "") or ""
        ws_v = getattr(
            resp,
            "obs_web_socket_version",
            getattr(resp, "obsWebSocketVersion", "") or "",
        ) or ""
        return rc, str(plug), str(ws_v)

    def _run_connect_with_timeout(
        self, kw: Dict[str, Any]
    ) -> Optional[Tuple[Any, str, str]]:
        _ensure_no_proxy_for_localhost()
        pool = self._get_connect_executor()
        fut = pool.submit(self._establish_req_session, kw)
        try:
            session = fut.result(timeout=_CONNECT_BUDGET_SEC)
            self._last_error = None
            return session
        except concurrent.futures.TimeoutError:
            # The connect may still finish later: close that session instead of leaving it open in OBS.
            fut.add_done_callback(_close_late_session)
            self._replace_connect_executor()
            self._record_connect_error(None, kw)
            return None
        except Exception as e:
            auth = _obs_auth_problem(e)
            self._record_connect_error(e, kw)
            if auth:
                self._notify_auth_failed(auth, kw, e)
            return None

    def _record_connect_error(self, exc: Optional[BaseException], kw: Dict[str, Any]) -> None:
        """Keep why the connect failed (for the tab, Test and pop-ups) and log it once per kind at WARNING."""
        err = classify_connect_error(exc, str(kw.get("host") or ""), int(kw.get("port") or 0))
        self._last_error = err
        key = (err["kind"], kw.get("host"), kw.get("port"))
        if key in self._logged_error_kinds:
            logger.debug("OBS connect failed (%s): %s", err["kind"], err["details"])
        else:
            self._logged_error_kinds.add(key)
            logger.warning("OBS connect failed: %s (%s)", err["title"], err["details"])

    def _notify_auth_failed(self, problem: str, kw: Dict[str, Any], exc: BaseException) -> None:
        """Tell the user once per host/port/password that OBS refused the password."""
        sig = (str(kw.get("host") or ""), int(kw.get("port") or 0), hash(str(kw.get("password") or "")))
        if self._auth_notified_sig == sig:
            return
        self._auth_notified_sig = sig
        try:
            from .notification_engine import nav_actions_settings, notify

            if problem == "missing":
                title = "OBS needs a WebSocket password"
                message = "OBS has WebSocket authentication turned on, but no password is set in Mycelian."
            else:
                title = "OBS rejected the WebSocket password"
                message = "Mycelian can't connect to OBS until the password matches."
            notify(
                message,
                type="error",
                source="obs",
                title=title,
                hint="In OBS open Tools → WebSocket Server Settings, click Show Connect Info, "
                     "and copy the password into Settings → OBS.",
                details=f"{kw.get('host')}:{kw.get('port')}: {type(exc).__name__}: {exc}",
                dedupe_key="obs:auth_failed",
                dedupe_cooldown_sec=1800.0,
                actions=nav_actions_settings("OBS"),
            )
        except Exception:
            logger.debug("OBS auth notice failed", exc_info=True)

    def _connect_event_client(self, base_kw: Dict[str, Any]) -> None:
        from obsws_python import EventClient
        from obsws_python.subs import Subs

        ev_kw = dict(base_kw)
        ev_kw["timeout"] = _CONNECT_TIMEOUT_SEC
        ev_kw["subs"] = Subs.LOW_VOLUME

        def _open_events() -> Any:
            return EventClient(**ev_kw)

        pool = self._get_connect_executor()
        fut = pool.submit(_open_events)
        try:
            ev = fut.result(timeout=_CONNECT_BUDGET_SEC)
            if self._should_abort_connect():
                self._disconnect_event_client_bounded(ev)
                return
            self._ev_client = ev
            self._register_callbacks()
        except concurrent.futures.TimeoutError:
            logger.warning("OBS EventClient connect timed out (triggers disabled)")
            self._replace_connect_executor()
            self._notify_events_unavailable("Timed out opening the OBS event connection.")
        except Exception as e:
            logger.warning("OBS EventClient unavailable (triggers disabled): %s", e)
            self._notify_events_unavailable(f"{type(e).__name__}: {e}")

    @staticmethod
    def _notify_events_unavailable(details: str) -> None:
        try:
            from .notification_engine import nav_actions_main_tab, notify

            notify(
                "Mycelian can send commands to OBS, but OBS events (scene changes, stream start/stop) "
                "won't trigger connectors.",
                type="warning",
                source="obs",
                title="OBS events aren't coming through",
                hint="Restart OBS, or reconnect in Settings → OBS. If it keeps happening, update OBS.",
                details=details,
                dedupe_key="obs:event_client",
                dedupe_cooldown_sec=3600.0,
                actions=nav_actions_main_tab("Connectors"),
            )
        except Exception:
            logger.debug("OBS event-client notice failed", exc_info=True)

    def _connect_blocking(self) -> None:
        if self._should_abort_connect():
            return

        self._set_phase("connecting")
        self._disconnect_clients()
        self._set_phase("connecting")

        if self._should_abort_connect():
            return

        kw = self._connection_kwargs("connect")
        self._last_connect_attempt = time.monotonic()
        session = self._run_connect_with_timeout(kw)
        if session is None:
            self._disconnect_clients()
            return

        req_client, plug, ws_v = session
        if self._should_abort_connect():
            try:
                req_client.disconnect()
            except Exception:
                pass
            self._disconnect_clients()
            return

        self._keep_replies_in_step(req_client)
        self._req_client = req_client
        self._apply_ws_timeout(self._req_client, _RPC_TIMEOUT_SEC)
        self._obs_version = plug
        self._websocket_version = ws_v
        self._auth_notified_sig = None
        self._last_error = None
        self._logged_error_kinds.clear()
        self._request_timed_out = False
        self._session += 1
        self._set_phase("connected")

        logger.info(
            "OBS WebSocket connected (%s)",
            self._obs_version or self._websocket_version or "?",
        )

        try:
            self._update_output_flags_only(use_health_timeout=True)
        except Exception:
            pass

        try:
            self._req_queue.put_nowait((None, "__refresh_snapshot__", {}))
        except queue.Full:
            logger.debug("OBS post-connect snapshot enqueue dropped — queue full")

        if not self._should_abort_connect():
            self._connect_event_client(kw)

    def _disconnect_event_client_bounded(self, ev: Any) -> None:
        try:
            cb = getattr(ev, "callback", None)
            if cb is not None:
                try:
                    cb.clear()
                except Exception:
                    pass
        except Exception:
            pass
        base = getattr(ev, "base_client", None)
        ws = getattr(base, "ws", None) if base is not None else None
        if ws is not None:
            try:
                ws.close()
            except Exception as e:
                logger.debug("OBS EventClient ws close: %s", e)
        worker = getattr(ev, "worker", None)
        if worker is not None and worker.is_alive():
            worker.join(timeout=_EVENT_DISCONNECT_JOIN_TIMEOUT_SEC)

    def _disconnect_clients(self) -> None:
        self._set_phase("disconnecting")
        ev = self._ev_client
        rc = self._req_client
        self._ev_client = None
        self._req_client = None

        if ev is not None:
            try:
                self._disconnect_event_client_bounded(ev)
            except Exception as e:
                logger.debug("OBS EventClient disconnect: %s", e)
        if rc is not None:
            try:
                rc.disconnect()
            except Exception as e:
                logger.debug("OBS ReqClient disconnect: %s", e)
        self._set_phase("disconnected")
        try:
            from . import stream_state

            stream_state.obs_disconnected()
        except Exception:
            logger.debug("Overlays weren't told that OBS is gone", exc_info=True)
        try:
            from .obs_browser_docks import schedule_dock_boot_migrate_if_obs_exits

            schedule_dock_boot_migrate_if_obs_exits()
        except Exception:
            pass

    def _apply_ws_timeout(self, cl: Any, timeout: float) -> None:
        base = getattr(cl, "base_client", None)
        if base is None:
            return
        base.timeout = timeout
        ws = getattr(base, "ws", None)
        if ws is not None:
            try:
                ws.settimeout(timeout)
            except Exception:
                pass

    def _tell_overlays(self) -> None:
        """Give overlays the scene, the recording and the mutes they asked about (on the OBS thread)."""
        try:
            from . import stream_state

            mutes: Dict[str, bool] = {}
            for name in stream_state.wanted_inputs():
                try:
                    mutes[name] = bool(_attr(self._req_client.get_input_mute(name), "input_muted", "inputMuted"))
                except Exception as e:
                    logger.debug("OBS has no mute for %r: %s", name, e)  # renamed, or no sound
            stream_state.obs_snapshot(self.get_connector_snapshot(), mutes)
        except Exception:
            logger.debug("Overlays weren't told about OBS", exc_info=True)

    def _enqueue_connector_event(self, event_data: Dict[str, Any]) -> None:
        try:
            from . import stream_state

            stream_state.obs_event(event_data)
        except Exception:
            logger.debug("OBS event didn't reach overlays", exc_info=True)
        loop = self._connector_loop
        if loop is None or not loop.is_running():
            return
        from .connector_integration import publish_connector_event

        publish_connector_event("obs", event_data)

    def _register_callbacks(self) -> None:
        cb = getattr(self._ev_client, "callback", None)
        if cb is None:
            return

        obs = self

        def on_current_program_scene_changed(data):
            scene = _attr(data, "scene_name", "sceneName") or ""
            ts = time.time()
            with obs._cache_lock:
                prev = str(obs._snapshot.get("current_program_scene_name") or "")  # OBS doesn't send it
                if scene:
                    obs._snapshot["current_program_scene_name"] = str(scene)
            obs._enqueue_connector_event(
                {
                    "event_type": "obs_scene_changed",
                    "source": "obs",
                    "timestamp": ts,
                    "scene_name": scene,
                    "previous_scene_name": prev,
                    "username": "",
                }
            )

        def output_state_changed(kind, data):
            active = bool(_attr(data, "output_active", "outputActive") or False)
            state_str = (
                _attr(data, "output_state", "outputState")
                or _attr(data, "state")
                or ""
            )
            state_str = str(state_str or "")
            # Short form: started, stopped, starting, paused…
            state = state_str.rsplit("_", 1)[-1].lower()
            ts = time.time()
            with obs._cache_lock:
                # OBS says "not active" here while a recording is paused or a stream reconnects,
                # but still counts it as running when asked.
                obs._snapshot[f"{kind}_output_active"] = active or state in ("paused", "reconnecting")
                obs._snapshot[f"{kind}_output_state"] = state_str
            obs._enqueue_connector_event(
                {
                    "event_type": f"obs_{kind}_state",
                    "source": "obs",
                    "timestamp": ts,
                    "output_active": active,
                    "output_state": state_str,
                    "state": state,
                    "username": "",
                }
            )

        def on_stream_state_changed(data):
            output_state_changed("stream", data)

        def on_record_state_changed(data):
            output_state_changed("record", data)

        def on_input_mute_state_changed(data):
            inp = _attr(data, "input_name", "inputName") or ""
            muted = bool(_attr(data, "input_muted", "inputMuted") or False)
            ts = time.time()
            obs._enqueue_connector_event(
                {
                    "event_type": "obs_input_mute",
                    "source": "obs",
                    "timestamp": ts,
                    "input_name": inp,
                    "input_muted": muted,
                    "username": "",
                }
            )

        def on_replay_buffer_saved(data):
            path = str(_attr(data, "saved_replay_path", "savedReplayPath") or "")
            if not path:
                return
            obs._replay_saved(path)
            obs._enqueue_connector_event(
                {
                    "event_type": "obs_replay_saved",
                    "source": "obs",
                    "timestamp": time.time(),
                    "file_path": path,
                    "file_name": path.replace("\\", "/").rsplit("/", 1)[-1],
                    "username": "",
                }
            )

        def _output_toggle(event_type: str, data) -> None:
            # Only the finished states: "starting" / "stopping" would fire twice per toggle.
            active = bool(_attr(data, "output_active", "outputActive") or False)
            state_str = str(_attr(data, "output_state", "outputState") or _attr(data, "state") or "")
            state = state_str.rsplit("_", 1)[-1].lower()
            if state not in ("started", "stopped"):
                return
            obs._enqueue_connector_event(
                {
                    "event_type": event_type,
                    "source": "obs",
                    "timestamp": time.time(),
                    "output_active": active,
                    "output_state": state_str,
                    "state": state,
                    "username": "",
                }
            )

        def on_virtualcam_state_changed(data):
            _output_toggle("obs_virtualcam_state", data)

        def on_replay_buffer_state_changed(data):
            _output_toggle("obs_replay_buffer_state", data)

        def on_studio_mode_state_changed(data):
            enabled = bool(_attr(data, "studio_mode_enabled", "studioModeEnabled") or False)
            obs._enqueue_connector_event(
                {
                    "event_type": "obs_studio_mode",
                    "source": "obs",
                    "timestamp": time.time(),
                    "enabled": enabled,
                    "username": "",
                }
            )

        cb.register(
            [
                on_current_program_scene_changed,
                on_stream_state_changed,
                on_record_state_changed,
                on_input_mute_state_changed,
                on_replay_buffer_saved,
                on_virtualcam_state_changed,
                on_replay_buffer_state_changed,
                on_studio_mode_state_changed,
            ]
        )

    def _update_output_flags_only(self, *, use_health_timeout: bool = False) -> None:
        cl = self._req_client
        if cl is None:
            return
        timeout = _HEALTH_TIMEOUT_SEC if use_health_timeout else _RPC_TIMEOUT_SEC
        self._apply_ws_timeout(cl, timeout)
        try:
            ss = cl.get_stream_status()
            rs = cl.get_record_status()
        except Exception as e:
            self._note_request_error(e)
            raise
        finally:
            if use_health_timeout:
                self._apply_ws_timeout(cl, _RPC_TIMEOUT_SEC)  # snapshots and actions get the full timeout
        sav = bool(_attr(ss, "output_active", "outputActive") or False)
        s_state = _attr(ss, "output_state", "outputState") or ""
        rav = bool(_attr(rs, "output_active", "outputActive") or False)
        r_state = _attr(rs, "output_state", "outputState") or ""
        with self._cache_lock:
            self._snapshot["stream_output_active"] = sav
            self._snapshot["stream_output_state"] = str(s_state or "")
            self._snapshot["record_output_active"] = rav
            self._snapshot["record_output_state"] = str(r_state or "")

    def _scene_names_from_resp(self, scene_list_resp: Any) -> List[str]:
        names: List[str] = []
        scenes = _attr(scene_list_resp, "scenes", None) or getattr(
            scene_list_resp, "__dict__", {}
        ).get("scenes", [])
        if not isinstance(scenes, list):
            return names
        for s in scenes:
            nm = _attr(s, "scene_name", "sceneName")
            if nm:
                names.append(str(nm))
        return names

    def _sources_for_scene(self, scene_name: str) -> Dict[str, str]:
        """Label -> underlying source_name (best-effort uniqueness)."""
        cl = self._req_client
        if cl is None:
            return {}
        try:
            items = cl.get_scene_item_list(scene_name)
            lst = _attr(items, "scene_items", "sceneItems") or []
            if not isinstance(lst, list):
                return {}
            out: Dict[str, str] = {}
            for it in lst:
                src = _attr(it, "source_name", "sourceName") or ""
                sid = _attr(it, "scene_item_id", "sceneItemId")
                if not src:
                    continue
                label = f"{src}"
                key = (
                    label
                    if label not in out
                    else f"{src} (#{sid})"
                )
                out[key] = str(src)
            return out
        except Exception:
            return {}

    def _health_stats_locked(self) -> Dict[str, Any]:
        """Raw OBS numbers for the stream-health dock (one round of requests)."""
        cl = self._req_client

        def ask(request: str, optional: bool = False) -> Any:
            try:
                resp = cl.send(request, {}, raw=True)
            except Exception:
                if not optional:
                    raise
                return None  # e.g. the replay buffer is not enabled in OBS
            return resp if isinstance(resp, dict) else {}

        replay = ask("GetReplayBufferStatus", optional=True)
        vcam = ask("GetVirtualCamStatus", optional=True)
        with self._cache_lock:
            scene = str(self._snapshot.get("current_program_scene_name") or "")
        return {
            "stats": ask("GetStats"),
            "stream": ask("GetStreamStatus"),
            "record": ask("GetRecordStatus"),
            "replay_buffer": None if replay is None else bool(replay.get("outputActive")),
            "virtual_cam": None if vcam is None else bool(vcam.get("outputActive")),
            "scene": scene,
        }

    def _filters_for_source(self, source_name: str) -> List[str]:
        cl = self._req_client
        if cl is None:
            return []
        try:
            resp = cl.send("GetSourceFilterList", {"sourceName": source_name}, raw=True)
        except Exception:
            return []
        rows = resp.get("filters") if isinstance(resp, dict) else None
        if not isinstance(rows, list):
            return []
        return [str(r.get("filterName")) for r in rows if isinstance(r, dict) and r.get("filterName")]

    def _refresh_snapshot_locked(self) -> None:
        cl = self._req_client
        if cl is None:
            return
        sl = cl.get_scene_list()
        inp = cl.get_input_list()
        scene_names = self._scene_names_from_resp(sl)
        input_names: List[str] = []
        inputs_list = _attr(inp, "inputs", None) or []
        if isinstance(inputs_list, list):
            for inp_row in inputs_list:
                nm = _attr(inp_row, "input_name", "inputName")
                if nm:
                    input_names.append(str(nm))
        by_scene: Dict[str, Dict[str, str]] = {}
        for idx, sn in enumerate(scene_names):
            if self._should_abort_connect():
                return
            mapped = self._sources_for_scene(sn)
            if mapped:
                by_scene[sn] = mapped
            if idx % _SNAPSHOT_YIELD_EVERY_N_SCENES == _SNAPSHOT_YIELD_EVERY_N_SCENES - 1:
                time.sleep(0)

        try:
            self._update_output_flags_only(use_health_timeout=True)
        except Exception:
            pass

        current_program_scene_name = self._current_program_scene_name_locked()

        filters: Dict[str, List[str]] = {}
        for idx, name in enumerate(sorted(set(scene_names) | set(input_names))):
            if self._should_abort_connect():
                return
            found = self._filters_for_source(name)
            if found:
                filters[name] = found
            if idx % 8 == 7:
                time.sleep(0)

        with self._cache_lock:
            self._snapshot["scene_names"] = sorted(set(scene_names), key=lambda x: x.lower())
            self._snapshot["input_names"] = sorted(set(input_names), key=lambda x: x.lower())
            self._snapshot["sources_by_scene"] = by_scene
            self._snapshot["current_program_scene_name"] = current_program_scene_name
            self._snapshot["filters_by_source"] = filters
        self._tell_overlays()

    def lookup_browser_source_size(
        self,
        route: str,
        port: Optional[int] = None,
        *,
        timeout_s: float = 8.0,
    ) -> Optional[Dict[str, Any]]:
        """
        Find an OBS browser source whose URL matches ``/{route}`` and return
        ``{width, height, source_name}``, or ``None``.

        Safe to call from a worker / ``run.io_bound`` thread — never from the
        NiceGUI main thread (blocks on the OBS websocket worker queue).
        """
        if not self.is_connected():
            return None
        if not route or not str(route).strip():
            return None
        fut = self.enqueue_obs_request(
            "__browser_source_size__",
            {"route": str(route).strip(), "port": port},
        )
        try:
            raw = fut.result(timeout=timeout_s)
        except Exception as e:
            logger.debug("OBS browser source size lookup failed: %s", e)
            return None
        if not isinstance(raw, tuple) or not raw or not raw[0]:
            return None
        payload = raw[2] if len(raw) > 2 else None
        return payload if isinstance(payload, dict) else None

    def create_browser_source_blocking(
        self,
        *,
        scene_name: str,
        input_name: str,
        url: str,
        width: int,
        height: int,
        reroute_audio: bool = False,
        fps_custom: bool = False,
        fps: Optional[int] = None,
        shutdown: bool = True,
        restart_when_active: bool = False,
        timeout_s: float = 12.0,
    ) -> Tuple[bool, str]:
        """Create a browser source on the OBS worker thread.

        Do not call from the NiceGUI main thread. Returns ``(ok, message)``.
        The message names the input that was created, which may be suffixed
        when ``input_name`` is already in use.
        """
        if not self.is_connected():
            return False, "OBS is not connected"
        fut = self.enqueue_obs_request(
            "__create_browser_source__",
            {
                "scene_name": scene_name,
                "input_name": input_name,
                "url": url,
                "width": width,
                "height": height,
                "reroute_audio": reroute_audio,
                "fps_custom": fps_custom,
                "fps": fps,
                "shutdown": shutdown,
                "restart_when_active": restart_when_active,
            },
        )
        try:
            raw = fut.result(timeout=timeout_s)
        except Exception as e:
            logger.debug("OBS create browser source failed: %s", e)
            return False, str(e) or "Could not add the browser source"
        if isinstance(raw, tuple) and raw and raw[0]:
            payload = raw[2] if len(raw) > 2 and isinstance(raw[2], dict) else {}
            created = str((payload or {}).get("input_name") or input_name)
            scene = str((payload or {}).get("scene_name") or scene_name)
            return True, f'Added "{created}" to "{scene}".'
        msg = ""
        if isinstance(raw, tuple) and len(raw) > 1 and raw[1]:
            msg = str(raw[1])
        return False, msg or "Could not add the browser source"

    def list_scene_browser_urls_blocking(
        self, timeout_s: float = 12.0
    ) -> Tuple[bool, Dict[str, Any]]:
        """Return taken input names and browser-source URLs grouped by scene.

        Do not call from the NiceGUI main thread. The payload is
        ``{"taken_names": [...], "urls_by_scene": {scene: [url, ...]}}``.
        """
        empty: Dict[str, Any] = {"taken_names": [], "urls_by_scene": {}}
        if not self.is_connected():
            return False, empty
        fut = self.enqueue_obs_request("__scene_browser_urls__", {})
        try:
            raw = fut.result(timeout=timeout_s)
        except Exception as e:
            logger.debug("OBS scene browser URL scan failed: %s", e)
            return False, empty
        payload = raw[2] if isinstance(raw, tuple) and len(raw) > 2 else None
        if isinstance(raw, tuple) and raw and raw[0] and isinstance(payload, dict):
            return True, payload
        return False, empty

    def repoint_browser_sources_blocking(
        self, *, port: Any, old_route: str, new_route: str, apply: bool, timeout_s: float = 12.0
    ) -> Tuple[bool, List[str]]:
        """Browser sources that open ``/old_route``; with *apply* they open ``/new_route`` from now on.

        For an overlay page that got another address. Returns ``(ok, source names)``.
        Do not call from the NiceGUI main thread.
        """
        if not self.is_connected():
            return False, []
        fut = self.enqueue_obs_request("__repoint_browser_sources__", {
            "port": port, "old_route": old_route, "new_route": new_route, "apply": bool(apply)})
        try:
            ok, _error, names = fut.result(timeout=timeout_s)
        except Exception as e:
            logger.debug("OBS browser address change failed: %s", e)
            return False, []
        return bool(ok), [str(n) for n in names or []]

    def enqueue_refresh_mycelian_browser_sources(
        self,
        overlay_port: Any,
        template_routes: Any,
        *,
        status: Optional[Callable[[], Dict[str, Dict[str, int]]]] = None,
        pressed: Optional[Dict[str, int]] = None,
    ) -> concurrent.futures.Future[Any]:
        """Refresh OBS browser sources whose URL is a Mycelian template.

        *status* returns ``route -> {open, served}``; with it, only sources whose page
        isn't connected are refreshed. *pressed* keeps ``route -> epoch`` of earlier
        refreshes between calls, so a page that did load afterwards is left alone.

        Does not refresh StreamElements, YouTube, or other localhost pages.
        No-op (failed future) when OBS is disconnected or *template_routes* is empty.
        """
        routes = [
            str(route).strip()
            for route in (template_routes or [])
            if str(route).strip()
        ]
        fut: concurrent.futures.Future[Any] = concurrent.futures.Future()
        if not routes:
            fut.set_result((False, "No template routes", {"refreshed": [], "skipped": []}))
            return fut
        if not self.is_connected():
            fut.set_result((False, "OBS is not connected", None))
            return fut
        return self.enqueue_obs_request(
            "__refresh_mycelian_browser_sources__",
            {"port": overlay_port, "template_routes": routes, "status": status, "pressed": pressed},
        )

    @staticmethod
    def _press_browser_refresh_nocache(cl: Any, input_name: str) -> None:
        """OBS WebSocket PressInputPropertiesButton(refreshnocache)."""
        name = str(input_name)
        press = getattr(cl, "press_input_properties_button", None)
        if callable(press):
            try:
                press(name, "refreshnocache")
                return
            except TypeError:
                try:
                    press(input_name=name, prop_name="refreshnocache")
                    return
                except TypeError:
                    pass
        send = getattr(cl, "send", None)
        if callable(send):
            send(
                "PressInputPropertiesButton",
                {"inputName": name, "propertyName": "refreshnocache"},
            )
            return
        raise RuntimeError("OBS client cannot PressInputPropertiesButton")

    def _list_browser_source_input_rows_locked(self) -> List[Any]:
        """Worker-thread: raw browser_source input rows from ReqClient."""
        from .obs_browser_source_match import is_browser_input_kind

        cl = self._req_client
        if cl is None:
            return []
        inputs_list: List[Any] = []
        try:
            inp = cl.get_input_list(kind="browser_source")
            inputs_list = list(_attr(inp, "inputs", None) or [])
        except Exception as e:
            logger.debug("OBS get_input_list(browser_source) failed: %s", e)
        if not inputs_list:
            try:
                inp = cl.get_input_list()
                raw_list = _attr(inp, "inputs", None) or []
                if isinstance(raw_list, list):
                    for row in raw_list:
                        kind = _attr(
                            row,
                            "input_kind",
                            "inputKind",
                            "unversioned_input_kind",
                            "unversionedInputKind",
                        )
                        if is_browser_input_kind(kind):
                            inputs_list.append(row)
            except Exception as e:
                logger.debug("OBS get_input_list() fallback failed: %s", e)
        return inputs_list if isinstance(inputs_list, list) else []

    def _current_program_scene_name_locked(self) -> str:
        """Worker-thread: current program scene, or empty when OBS has none."""
        cl = self._req_client
        if cl is None:
            return ""
        getter = getattr(cl, "get_current_program_scene", None)
        if not callable(getter):
            return ""
        try:
            prog = getter()
        except Exception:
            logger.debug("OBS current program scene skipped", exc_info=True)
            return ""
        return str(
            _attr(
                prog,
                "current_program_scene_name",
                "currentProgramSceneName",
                "scene_name",
                "sceneName",
            )
            or ""
        )

    def _all_input_names_locked(self) -> List[str]:
        """Worker-thread: every OBS input name, not only browser sources."""
        cl = self._req_client
        if cl is None:
            raise RuntimeError("OBS is not connected")
        inp = cl.get_input_list()
        names: List[str] = []
        inputs_list = _attr(inp, "inputs", None) or []
        if isinstance(inputs_list, list):
            for row in inputs_list:
                nm = _attr(row, "input_name", "inputName")
                if nm:
                    names.append(str(nm))
        return names

    @staticmethod
    def _call_create_input(
        cl: Any, scene_name: str, input_name: str, settings: Dict[str, Any]
    ) -> None:
        """CreateInput for a browser source. Tries ReqClient then raw send."""
        create = getattr(cl, "create_input", None)
        if callable(create):
            try:
                create(scene_name, input_name, "browser_source", settings, True)
                return
            except TypeError:
                try:
                    create(
                        sceneName=scene_name,
                        inputName=input_name,
                        inputKind="browser_source",
                        inputSettings=settings,
                        sceneItemEnabled=True,
                    )
                    return
                except TypeError:
                    pass
        send = getattr(cl, "send", None)
        if callable(send):
            send(
                "CreateInput",
                {
                    "sceneName": scene_name,
                    "inputName": input_name,
                    "inputKind": "browser_source",
                    "inputSettings": settings,
                    "sceneItemEnabled": True,
                },
            )
            return
        raise RuntimeError("OBS client cannot CreateInput")

    def _create_browser_source_locked(self, kw: Dict[str, Any]) -> Dict[str, Any]:
        """Worker-thread: CreateInput after confirming the name is free."""
        cl = self._req_client
        if cl is None:
            raise RuntimeError("OBS is not connected")
        scene_name = str(kw.get("scene_name") or "").strip()
        if not scene_name:
            raise ValueError("scene_name is required")
        url = str(kw.get("url") or "").strip()
        if not url:
            raise ValueError("url is required")
        try:
            width = int(kw.get("width"))
            height = int(kw.get("height"))
        except (TypeError, ValueError) as e:
            raise ValueError("width and height must be positive") from e
        if width < 1 or height < 1:
            raise ValueError("width and height must be positive")
        fps_custom = bool(kw.get("fps_custom"))
        fps_raw = kw.get("fps")
        fps_value: Optional[int] = None
        if fps_custom:
            try:
                if isinstance(fps_raw, float) and not fps_raw.is_integer():
                    raise ValueError
                fps_value = int(60 if fps_raw is None else fps_raw)
            except (TypeError, ValueError) as e:
                raise ValueError("fps must be between 1 and 1000") from e
            if fps_value < 1 or fps_value > 1000:
                raise ValueError("fps must be between 1 and 1000")
        settings = browser_source_input_settings(
            url,
            width,
            height,
            reroute_audio=bool(kw.get("reroute_audio")),
            fps_custom=fps_custom,
            fps=fps_value,
            shutdown=bool(kw.get("shutdown", True)),
            restart_when_active=bool(kw.get("restart_when_active")),
        )
        existing = self._all_input_names_locked()
        scene_list = getattr(cl, "get_scene_list", None)
        if callable(scene_list):
            try:
                existing.extend(self._scene_names_from_resp(scene_list()))
            except Exception as e:
                logger.debug("OBS scene names for create skipped: %s", e)
        input_name = unique_obs_input_name(str(kw.get("input_name") or ""), existing)
        if input_name in set(existing):
            raise RuntimeError(f'OBS already has a source named "{input_name}"')
        self._call_create_input(cl, scene_name, input_name, settings)
        return {"input_name": input_name, "scene_name": scene_name}

    def _go_live_locked(self) -> Dict[str, Any]:
        """Worker-thread: what the go-live checklist needs to know, in one round of requests.

        ``{"scene", "urls", "mics": [{"name", "muted"}], "streaming", "free_mb"}``. ``urls``
        are the visible browser sources of the program scene, with groups and nested scenes.
        """
        cl = self._req_client

        def ask(request: str, args: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
            try:
                resp = cl.send(request, args or {}, raw=True)
            except Exception as e:
                if _is_timeout(e):
                    raise
                logger.debug("OBS %s skipped: %s", request, e)
                return {}
            return resp if isinstance(resp, dict) else {}

        scene = self._current_program_scene_name_locked()
        urls: List[str] = []
        seen = set()

        def walk(name: str, group: bool = False) -> None:
            if not name or name in seen:
                return
            seen.add(name)
            rows = ask("GetGroupSceneItemList" if group else "GetSceneItemList", {"sceneName": name}).get("sceneItems")
            for row in rows or []:
                source = str(row.get("sourceName") or "")
                if not row.get("sceneItemEnabled", True):
                    continue
                if row.get("isGroup"):
                    walk(source, group=True)
                elif row.get("sourceType") == "OBS_SOURCE_TYPE_SCENE":
                    walk(source)
                elif str(row.get("inputKind") or "").startswith("browser_source") and source not in seen:
                    seen.add(source)
                    url = (ask("GetInputSettings", {"inputName": source}).get("inputSettings") or {}).get("url")
                    if url:
                        urls.append(str(url))

        walk(scene)
        mics = []
        for row in ask("GetInputList").get("inputs") or []:
            kind = str(row.get("unversionedInputKind") or row.get("inputKind") or "")
            name = str(row.get("inputName") or "")
            if name and kind in _MIC_KINDS:
                muted = ask("GetInputMute", {"inputName": name}).get("inputMuted")
                if muted is not None:
                    mics.append({"name": name, "muted": bool(muted)})
        return {
            "scene": scene,
            "urls": urls,
            "mics": mics,
            "streaming": bool(ask("GetStreamStatus").get("outputActive")),
            "free_mb": ask("GetStats").get("availableDiskSpace"),
        }

    def _scene_browser_urls_locked(self) -> Dict[str, Any]:
        """Worker-thread: input names and browser-source URLs on each scene."""
        cl = self._req_client
        if cl is None:
            raise RuntimeError("OBS is not connected")
        taken = self._all_input_names_locked()
        scene_names: List[str] = []
        try:
            scene_names = self._scene_names_from_resp(cl.get_scene_list())
        except Exception as e:
            logger.debug("OBS scene list for add dialog skipped: %s", e)
        taken_names = list(dict.fromkeys([*taken, *scene_names]))

        url_by_input: Dict[str, str] = {}
        for row in self._list_browser_source_input_rows_locked():
            name = _attr(row, "input_name", "inputName")
            if not name:
                continue
            source_name = str(name)
            try:
                settings_resp = cl.get_input_settings(source_name)
            except Exception as e:
                logger.debug("OBS browser URL skip %s: %s", source_name, e)
                continue
            settings = _attr(settings_resp, "input_settings", "inputSettings")
            if not isinstance(settings, dict):
                continue
            raw_url = settings.get("url")
            if raw_url:
                url_by_input[source_name] = str(raw_url)

        urls_by_scene: Dict[str, List[str]] = {}
        for scene_name in scene_names:
            urls: List[str] = []
            lst: Any = []
            try:
                items = cl.get_scene_item_list(scene_name)
                lst = _attr(items, "scene_items", "sceneItems") or []
            except Exception as e:
                logger.debug("OBS scene items skip %s: %s", scene_name, e)
            if isinstance(lst, list):
                for item in lst:
                    src = _attr(item, "source_name", "sourceName")
                    found = url_by_input.get(str(src or ""))
                    if found:
                        urls.append(found)
            urls_by_scene[scene_name] = urls
        return {"taken_names": taken_names, "urls_by_scene": urls_by_scene}

    def program_screenshot_blocking(self, timeout_s: float = 10.0) -> Tuple[bool, str]:
        """A JPEG of what OBS sends out now, as a ``data:`` address. Not for the main thread."""
        if not self.is_connected():
            return False, "OBS is not connected"
        try:
            raw = self.enqueue_obs_request("__program_screenshot__").result(timeout=timeout_s)
        except Exception as e:
            logger.debug("OBS screenshot failed: %s", e)
            return False, str(e) or "No answer from OBS"
        if isinstance(raw, tuple) and len(raw) > 2 and raw[0]:
            return True, str(raw[2])
        return False, str((raw[1] if isinstance(raw, tuple) and len(raw) > 1 else "") or "OBS sent no picture")

    def _program_screenshot_locked(self) -> str:
        cl = self._req_client
        scene = (cl.send("GetCurrentProgramScene", {}, raw=True) or {}).get("currentProgramSceneName")
        if not scene:
            raise RuntimeError("OBS has no scene on air")
        answer = cl.send("GetSourceScreenshot", {"sourceName": scene, "imageFormat": "jpg"}, raw=True) or {}
        return str(answer.get("imageData") or "")

    def _repoint_browser_sources_locked(
        self, port: Any, old_route: str, new_route: str, apply: bool
    ) -> List[str]:
        """Worker-thread: find (and with *apply* change) the sources that open ``/old_route``."""
        from urllib.parse import quote, unquote

        from .obs_browser_source_match import is_mycelian_overlay_url, parse_browser_source_url

        cl = self._req_client
        if cl is None:
            raise RuntimeError("OBS is not connected")
        found: List[str] = []
        for row in self._list_browser_source_input_rows_locked():
            name = str(_attr(row, "input_name", "inputName") or "")
            if not name:
                continue
            try:
                settings_resp = cl.get_input_settings(name)
            except Exception as e:
                logger.debug("OBS browser URL skip %s: %s", name, e)
                continue
            settings = _attr(settings_resp, "input_settings", "inputSettings")
            if not isinstance(settings, dict) or settings.get("is_local_file"):
                continue
            url = settings.get("url")
            if not is_mycelian_overlay_url(url, int(port), [old_route, quote(old_route)]):
                continue
            parsed = parse_browser_source_url(url)
            if unquote(parsed.path or "").strip("/") == new_route:  # only upper/lower case changed
                continue
            if apply:
                # Only the page's name: the host, port and anything after ? stay.
                new_url = parsed._replace(path="/" + quote(new_route)).geturl()
                cl.set_input_settings(name, {"url": new_url}, True)
            found.append(name)
        return found

    def _source_showing_locked(self, source_name: str) -> bool:
        """True when OBS shows the source anywhere; True too when OBS can't say."""
        cl = self._req_client
        try:
            shown = _attr(cl.get_source_active(source_name), "video_showing", "videoShowing")
        except Exception as e:
            logger.debug("OBS source state skip %s: %s", source_name, e)
            return True
        return True if shown is None else bool(shown)

    @staticmethod
    def _sources_not_loaded(
        by_route: Dict[str, List[str]], status: Dict[str, Dict[str, int]], pressed: Any
    ) -> List[str]:
        """Sources whose template has fewer connected pages than open sources."""
        pressed = pressed if isinstance(pressed, dict) else {}
        out: List[str] = []
        for route, names in by_route.items():
            info = status.get(route) or {}
            if int(info.get("open") or 0) >= len(names):
                continue
            before = pressed.get(route)
            if before is not None and int(info.get("served") or 0) >= before:
                continue  # it loaded after the last refresh; another one won't help
            pressed[route] = int(time.time())
            out.extend(names)
        return out

    def _refresh_mycelian_browser_sources_locked(
        self, port: Any, template_routes: Any, status: Any = None, pressed: Any = None
    ) -> Dict[str, Any]:
        """Worker-thread: refreshnocache only for registered Mycelian overlay URLs."""
        from .obs_browser_source_match import (
            is_local_overlay_host,
            is_mycelian_overlay_url,
            overlay_template_route_from_url,
            parse_browser_source_url,
        )

        cl = self._req_client
        routes = [
            str(route).strip()
            for route in (template_routes or [])
            if str(route).strip()
        ]
        result: Dict[str, Any] = {"refreshed": [], "skipped": []}
        if cl is None or not routes:
            logger.info(
                "OBS Mycelian browser refresh skipped (connected=%s routes=%s)",
                cl is not None,
                len(routes),
            )
            return result

        overlay_port: Optional[int] = None
        if port is not None and port != "":
            try:
                overlay_port = int(port)
            except (TypeError, ValueError):
                overlay_port = None
        if overlay_port is None:
            logger.info("OBS Mycelian browser refresh skipped (invalid overlay port)")
            return result

        inputs_list = self._list_browser_source_input_rows_locked()
        if not inputs_list:
            logger.info("OBS Mycelian browser refresh: no browser_source inputs")
            return result

        to_refresh: List[str] = []
        by_route: Dict[str, List[str]] = {}
        local_unmatched: List[str] = []
        for row in inputs_list:
            name = _attr(row, "input_name", "inputName")
            if not name:
                continue
            source_name = str(name)
            try:
                settings_resp = cl.get_input_settings(source_name)
            except Exception as e:
                result["skipped"].append({"source_name": source_name, "reason": "settings"})
                logger.debug(
                    "OBS Mycelian browser refresh skip %s (settings): %s",
                    source_name,
                    e,
                )
                continue
            settings = _attr(settings_resp, "input_settings", "inputSettings")
            if not isinstance(settings, dict):
                settings = {}
            url = settings.get("url")
            if not is_mycelian_overlay_url(url, overlay_port, routes):
                result["skipped"].append(
                    {"source_name": source_name, "reason": "not_mycelian"}
                )
                parsed = parse_browser_source_url(url)
                host = (parsed.hostname or "").strip().lower() if parsed else ""
                if parsed is not None and is_local_overlay_host(host):
                    local_unmatched.append(f"{source_name}={url}")
                logger.debug(
                    "OBS Mycelian browser refresh skip %s url=%s",
                    source_name,
                    url,
                )
                continue
            if status is not None:
                if settings.get("shutdown") and not self._source_showing_locked(source_name):
                    # "Shutdown source when not visible": no page open, loads when shown.
                    result["skipped"].append({"source_name": source_name, "reason": "not_open"})
                    continue
                route = overlay_template_route_from_url(url, overlay_port, routes) or ""
                by_route.setdefault(route.lower(), []).append(source_name)
                continue
            to_refresh.append(source_name)

        if status is not None:
            to_refresh = self._sources_not_loaded(by_route, status(), pressed)

        for index, source_name in enumerate(to_refresh):
            if index > 0 and _BROWSER_REFRESH_STAGGER_SEC > 0:
                time.sleep(_BROWSER_REFRESH_STAGGER_SEC)
            try:
                self._press_browser_refresh_nocache(cl, source_name)
                result["refreshed"].append(source_name)
                logger.info("OBS refreshed Mycelian browser source %s", source_name)
            except Exception as e:
                result["skipped"].append(
                    {"source_name": source_name, "reason": "refresh_failed"}
                )
                logger.warning(
                    "OBS Mycelian browser refresh failed for %s: %s",
                    source_name,
                    e,
                )

        logger.log(
            logging.WARNING if result["refreshed"] else logging.INFO,
            "OBS Mycelian browser refresh done refreshed=%s skipped=%s",
            result["refreshed"],
            len(result["skipped"]),
        )
        if local_unmatched:
            logger.warning(
                "OBS Mycelian browser refresh skipped local overlay URLs "
                "with no matching template route: %s",
                local_unmatched,
            )
        return result

    def _lookup_browser_source_size_locked(
        self, route: str, port: Any
    ) -> Optional[Dict[str, Any]]:
        """Worker-thread: scan browser_source inputs for a URL matching *route*."""
        from .obs_browser_source_match import (
            browser_url_matches_route,
            coerce_browser_wh,
            is_browser_input_kind,
            pick_browser_source_size,
        )

        cl = self._req_client
        if cl is None:
            return None
        route = (route or "").strip()
        if not route:
            return None
        overlay_port: Optional[int] = None
        if port is not None and port != "":
            try:
                overlay_port = int(port)
            except (TypeError, ValueError):
                overlay_port = None

        defaults: Dict[str, Any] = {}
        try:
            def_resp = cl.get_input_default_settings("browser_source")
            raw_defs = _attr(def_resp, "default_input_settings", "defaultInputSettings")
            if isinstance(raw_defs, dict):
                defaults = raw_defs
        except Exception as e:
            logger.debug("OBS browser_source defaults skipped: %s", e)

        inputs_list: List[Any] = []
        try:
            inp = cl.get_input_list(kind="browser_source")
            inputs_list = list(_attr(inp, "inputs", None) or [])
        except Exception as e:
            logger.debug("OBS get_input_list(browser_source) failed: %s", e)
        if not inputs_list:
            # Some OBS builds ignore the kind filter; scan all inputs.
            try:
                inp = cl.get_input_list()
                raw_list = _attr(inp, "inputs", None) or []
                if isinstance(raw_list, list):
                    for row in raw_list:
                        kind = _attr(
                            row,
                            "input_kind",
                            "inputKind",
                            "unversioned_input_kind",
                            "unversionedInputKind",
                        )
                        if is_browser_input_kind(kind):
                            inputs_list.append(row)
            except Exception as e:
                logger.debug("OBS get_input_list() fallback failed: %s", e)

        if not isinstance(inputs_list, list) or not inputs_list:
            logger.info(
                "OBS browser source size: no browser_source inputs for route=%s",
                route,
            )
            return None

        def _collect(require_port: bool) -> List[Dict[str, Any]]:
            found: List[Dict[str, Any]] = []
            for row in inputs_list:
                name = _attr(row, "input_name", "inputName")
                if not name:
                    continue
                try:
                    settings_resp = cl.get_input_settings(str(name))
                except Exception:
                    continue
                settings = _attr(settings_resp, "input_settings", "inputSettings")
                if not isinstance(settings, dict):
                    settings = {}
                url = settings.get("url")
                if not browser_url_matches_route(
                    url,
                    route,
                    overlay_port=overlay_port,
                    require_port=require_port,
                ):
                    continue
                wh = coerce_browser_wh(settings, defaults)
                if wh is None:
                    continue
                found.append(
                    {
                        "source_name": str(name),
                        "width": int(wh[0]),
                        "height": int(wh[1]),
                        "url": str(url or ""),
                    }
                )
            return found

        matches = _collect(require_port=True)
        if not matches and overlay_port is not None:
            # Soft fallback: path match only (wrong/missing port in OBS URL).
            matches = _collect(require_port=False)
            if matches:
                logger.info(
                    "OBS browser source size: path-only match for route=%s "
                    "(ignored port %s)",
                    route,
                    overlay_port,
                )

        if not matches:
            sample_urls: List[str] = []
            for row in inputs_list[:8]:
                name = _attr(row, "input_name", "inputName")
                if not name:
                    continue
                try:
                    settings_resp = cl.get_input_settings(str(name))
                    settings = _attr(
                        settings_resp, "input_settings", "inputSettings"
                    )
                    if isinstance(settings, dict) and settings.get("url"):
                        sample_urls.append(str(settings.get("url")))
                except Exception:
                    continue
            logger.info(
                "OBS browser source size: no URL match for route=%s port=%s "
                "(browser_inputs=%s sample_urls=%s)",
                route,
                overlay_port,
                len(inputs_list),
                sample_urls,
            )
            return None

        program_names: Optional[set] = None
        try:
            prog = cl.get_current_program_scene()
            scene = (
                _attr(prog, "current_program_scene_name", "currentProgramSceneName")
                or _attr(prog, "scene_name", "sceneName")
                or ""
            )
            if scene:
                items = cl.get_scene_item_list(str(scene))
                lst = _attr(items, "scene_items", "sceneItems") or []
                if isinstance(lst, list):
                    program_names = set()
                    for it in lst:
                        src = _attr(it, "source_name", "sourceName")
                        if src:
                            program_names.add(str(src))
        except Exception as e:
            logger.debug("OBS program-scene filter skipped: %s", e)

        picked = pick_browser_source_size(matches, program_source_names=program_names)
        if picked:
            logger.info(
                "OBS browser source size: matched %s → %sx%s for route=%s",
                picked.get("source_name"),
                picked.get("width"),
                picked.get("height"),
                route,
            )
        return picked

    # --- Dispatcher ---
    def _dispatch_connector_operation(self, op: str, obs_args: Dict[str, Any]) -> None:
        cl = self._req_client
        if cl is None:
            raise RuntimeError("OBS is not connected")

        if op == "set_program_scene":
            nm = obs_args.get("scene_name") or obs_args.get("name")
            if not nm:
                raise ValueError("scene_name is required")
            cl.set_current_program_scene(str(nm))
            return
        if op == "set_preview_scene":
            nm = obs_args.get("scene_name") or obs_args.get("name")
            if not nm:
                raise ValueError("scene_name is required")
            cl.set_current_preview_scene(str(nm))
            return

        if op == "set_source_enabled":
            scene_name = obs_args.get("scene_name") or ""
            src = obs_args.get("source_name") or ""
            if not scene_name or not src:
                raise ValueError("scene_name and source_name are required")
            off_raw = obs_args.get("search_offset")
            offset = int(off_raw) if off_raw not in ("", None) else None
            item = cl.get_scene_item_id(str(scene_name), str(src), offset)
            sid = _attr(item, "scene_item_id", "sceneItemId")
            if sid is None:
                raise RuntimeError("Could not resolve scene item id")
            en_raw = obs_args.get("enabled", True)
            if isinstance(en_raw, bool):
                enabled = en_raw
            else:
                enabled = _truthy(en_raw)
            cl.set_scene_item_enabled(scene_name, int(sid), bool(enabled))
            return

        if op == "toggle_source":
            scene_name = obs_args.get("scene_name") or ""
            src = obs_args.get("source_name") or ""
            if not scene_name or not src:
                raise ValueError("scene_name and source_name are required")
            off_raw = obs_args.get("search_offset")
            offset = int(off_raw) if off_raw not in ("", None) else None
            item = cl.get_scene_item_id(str(scene_name), str(src), offset)
            sid = _attr(item, "scene_item_id", "sceneItemId")
            if sid is None:
                raise RuntimeError("Could not resolve scene item id")
            cur = cl.get_scene_item_enabled(scene_name, int(sid))
            prev = _attr(cur, "scene_item_enabled", "sceneItemEnabled")
            nv = not bool(prev)
            cl.set_scene_item_enabled(scene_name, int(sid), nv)
            return

        if op == "set_source_transform":
            scene_name = obs_args.get("scene_name") or ""
            src = obs_args.get("source_name") or ""
            if not scene_name or not src:
                raise ValueError("scene_name and source_name are required")
            off_raw = obs_args.get("search_offset")
            offset = int(off_raw) if off_raw not in ("", None) else None
            item = cl.get_scene_item_id(str(scene_name), str(src), offset)
            sid = _attr(item, "scene_item_id", "sceneItemId")
            if sid is None:
                raise RuntimeError("Could not resolve scene item id")
            # Only the wanted fields: OBS keeps the others, and refuses its own answer when it is
            # sent back (a source without a bounding box has a bounds size of 0).
            overrides = _gather_transform_overrides(obs_args)
            if "width" in overrides or "height" in overrides:
                raw_tr = cl.send(
                    "GetSceneItemTransform",
                    {"sceneName": str(scene_name), "sceneItemId": int(sid)},
                    raw=True,
                )
                sit = raw_tr.get("sceneItemTransform") if isinstance(raw_tr, dict) else None
                overrides = _size_as_scale(overrides, sit if isinstance(sit, dict) else {})
            if not overrides:
                raise ValueError("No transform fields supplied")
            cl.set_scene_item_transform(scene_name, int(sid), overrides)
            return

        if op == "set_input_mute":
            inp = obs_args.get("input_name") or ""
            if not inp:
                raise ValueError("input_name is required")
            cl.set_input_mute(str(inp), _truthy(obs_args.get("muted", True)))
            return
        if op == "toggle_input_mute":
            inp = obs_args.get("input_name") or ""
            if not inp:
                raise ValueError("input_name is required")
            cl.toggle_input_mute(str(inp))
            return
        if op == "start_stream":
            cl.start_stream()
            return
        if op == "stop_stream":
            cl.stop_stream()
            return
        if op == "toggle_stream":
            cl.toggle_stream()
            return
        if op == "start_record":
            cl.start_record()
            return
        if op == "stop_record":
            cl.stop_record()
            return
        if op == "toggle_record":
            cl.toggle_record()
            return
        if op in _SIMPLE_REQUESTS:
            cl.send(_SIMPLE_REQUESTS[op], {}, raw=True)
            return
        if op in ("set_filter_enabled", "toggle_filter", "set_filter_settings"):
            src = str(obs_args.get("source_name") or "")
            flt = str(obs_args.get("filter_name") or "")
            if not src or not flt:
                raise ValueError("source_name and filter_name are required")
            if op == "set_filter_enabled":
                enabled = _truthy(obs_args.get("enabled", True))
            elif op == "toggle_filter":
                cur = cl.send("GetSourceFilter", {"sourceName": src, "filterName": flt}, raw=True)
                enabled = not bool(cur.get("filterEnabled")) if isinstance(cur, dict) else True
            else:
                raw = obs_args.get("settings") or "{}"
                try:
                    settings = raw if isinstance(raw, dict) else json.loads(str(raw))
                except ValueError as exc:
                    raise ValueError(f"settings must be JSON, e.g. {{\"opacity\": 0.5}} ({exc})") from exc
                if not isinstance(settings, dict):
                    raise ValueError("settings must be a JSON object")
                overlay = str(obs_args.get("overlay", "1")).strip().lower() not in ("0", "false", "no")
                cl.send("SetSourceFilterSettings", {"sourceName": src, "filterName": flt,
                                                    "filterSettings": settings, "overlay": overlay}, raw=True)
                return
            cl.send("SetSourceFilterEnabled", {"sourceName": src, "filterName": flt,
                                               "filterEnabled": bool(enabled)}, raw=True)
            return
        if op == "media_action":
            inp = str(obs_args.get("input_name") or "")
            action = str(obs_args.get("media_action") or "play").strip().lower()
            if not inp:
                raise ValueError("input_name is required")
            if action not in MEDIA_ACTIONS:
                raise ValueError(f"media_action must be one of {', '.join(MEDIA_ACTIONS)}")
            cl.send("TriggerMediaInputAction", {"inputName": inp,
                                                "mediaAction": f"OBS_WEBSOCKET_MEDIA_INPUT_ACTION_{action.upper()}"}, raw=True)
            return
        if op == "set_studio_mode":
            cl.send("SetStudioModeEnabled", {"studioModeEnabled": _truthy(obs_args.get("enabled", True))}, raw=True)
            return
        if op == "save_screenshot":
            src = str(obs_args.get("source_name") or "")
            if not src:
                raise ValueError("source_name is required")
            fmt = str(obs_args.get("image_format") or "png").strip().lower()
            if fmt not in SCREENSHOT_FORMATS:
                fmt = "png"
            req: Dict[str, Any] = {"sourceName": src, "imageFormat": fmt,
                                   "imageFilePath": _screenshot_path(obs_args.get("file_path"), src, fmt)}
            for key, camel in (("width", "imageWidth"), ("height", "imageHeight")):
                val = _coerce_numeric(obs_args.get(key))
                if isinstance(val, (int, float)) and 8 <= int(val) <= 4096:
                    req[camel] = int(val)
            cl.send("SaveSourceScreenshot", req, raw=True)
            return
        if op == "set_text":
            inp = str(obs_args.get("input_name") or "")
            if not inp:
                raise ValueError("input_name is required")
            cl.send("SetInputSettings", {"inputName": inp, "inputSettings": {"text": str(obs_args.get("text") or "")},
                                         "overlay": True}, raw=True)
            return


obs_service = ObsServiceImpl()


def start_obs_service() -> None:
    # Avoid ERROR stack traces each attempt while OBS isn't running yet.
    logging.getLogger("obsws_python.baseclient.ObsClient").setLevel(logging.CRITICAL)
    logging.getLogger("obsws_python.reqs.ReqClient").setLevel(logging.CRITICAL)
    obs_service.start()
