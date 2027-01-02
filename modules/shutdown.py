# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""
Central application shutdown coordinator.

All exit paths (NiceGUI on_shutdown, signals, post-ui.run, update restart) should
call ``shutdown_application()`` so background services are torn down consistently.
Several of them run at once when the window closes: the first one does the work, and
``wait_for_running_shutdown()`` keeps the others from ending the process before it is done.
"""

from __future__ import annotations

import logging
import os
import signal
import subprocess
import sys
import threading
import time
from typing import Any, Callable, Iterable, Optional

from .hub_safe_lock import HubSafeLock

logger = logging.getLogger(__name__)

# Per-step caps; daemon threads get short joins on exit.
_SHUTDOWN_JOIN_TIMEOUT = 1.5
_SHUTDOWN_INTEGRATION_PARALLEL_TIMEOUT = 2.5

_shutdown_in_progress = False
_shutdown_lock = HubSafeLock()
# Set when the running teardown is complete; the process may only end after that.
_shutdown_done = threading.Event()
# Ends the wait when the watchdog is off (MYCELIAN_SHUTDOWN_WATCHDOG_SEC=0).
_SHUTDOWN_WAIT_LIMIT_SEC = 60.0
# The final saves run once: after the services stopped, or from the watchdog when
# those took too long.
_final_saves_started = False
_final_saves_done = threading.Event()
_FINAL_SAVES_LIMIT_SEC = 15.0
_native_close_registered = False
_native_close_exit_started = False
_protect_lock = HubSafeLock()
_protected_child_pids: set[int] = set()

# Write-behind persistence (debounced saves) registers a flush here so the final
# state reaches the database before exit. Flushes run after every producer stopped.
_flush_lock = HubSafeLock()
_pending_flushes: list[tuple[str, Callable[[], None]]] = []


def register_shutdown_flush(name: str, func: Callable[[], None]) -> None:
    """Run ``func`` during shutdown, after services stop and before statistics save.

    Registering the same name twice keeps only the latest callable.
    """
    with _flush_lock:
        _pending_flushes[:] = [(n, f) for n, f in _pending_flushes if n != name]
        _pending_flushes.append((name, func))


def _run_registered_flushes() -> None:
    with _flush_lock:
        flushes = list(_pending_flushes)
    for name, func in flushes:
        _run_step(f"flush:{name}", func, timeout=5.0)


def is_shutdown_in_progress() -> bool:
    return _shutdown_in_progress


def mark_shutdown_in_progress() -> bool:
    """Mark shutdown started. Returns False if already in progress."""
    global _shutdown_in_progress
    with _shutdown_lock:
        if _shutdown_in_progress:
            return False
        _shutdown_in_progress = True
        return True


def wait_for_running_shutdown() -> None:
    """Block until a teardown that is already running (on any thread) has finished.

    Returns at once when none was started. The watchdog ends the process if it hangs.
    """
    if not _shutdown_in_progress or _shutdown_done.is_set():
        return
    logger.warning("Waiting for the running shutdown to finish before exiting")
    if not _shutdown_done.wait(_SHUTDOWN_WAIT_LIMIT_SEC):
        logger.error("Shutdown still running after %.0fs; exiting", _SHUTDOWN_WAIT_LIMIT_SEC)


def _run_final_saves() -> None:
    """Write everything that is still only in memory. Runs once; a second caller waits."""
    global _final_saves_started
    with _shutdown_lock:
        first = not _final_saves_started
        _final_saves_started = True
    if not first:
        _final_saves_done.wait(_FINAL_SAVES_LIMIT_SEC)
        return
    try:
        _run_registered_flushes()
        _run_step("statistics", _save_statistics, timeout=8.0)
        _run_step("sqlite_checkpoint", _checkpoint_sqlite, timeout=3.0)
    finally:
        _final_saves_done.set()


def save_before_sign_out() -> None:
    """Windows is about to end the process (sign-out, restart, power off) and waits a few seconds
    at most: save first, without stopping the services one by one."""
    logger.warning("Windows is signing out or shutting down; saving now")
    _run_final_saves()


_shutdown_watchdog_armed = False


def _start_shutdown_watchdog() -> None:
    global _shutdown_watchdog_armed
    with _shutdown_lock:
        if _shutdown_watchdog_armed:
            return
        _shutdown_watchdog_armed = True
    raw = os.environ.get("MYCELIAN_SHUTDOWN_WATCHDOG_SEC", "20").strip()
    if not raw:
        raw = "20"
    try:
        seconds = float(raw)
    except ValueError:
        logger.warning("Invalid MYCELIAN_SHUTDOWN_WATCHDOG_SEC=%r; ignoring", raw)
        return
    if seconds <= 0:
        return

    def _fire() -> None:
        try:
            names = [t.name for t in threading.enumerate()]
            logger.error(
                "Shutdown watchdog fired after %.1fs; threads=%s",
                seconds,
                names,
            )
        except Exception:
            logger.error("Shutdown watchdog fired after %.1fs", seconds)
        if _shutdown_in_progress and not _shutdown_done.is_set():
            # Services that were slow to stop used up the time; don't lose the saves too.
            try:
                saver = threading.Thread(
                    target=_run_final_saves, name="shutdown-final-saves", daemon=True
                )
                saver.start()
                saver.join(_FINAL_SAVES_LIMIT_SEC)
            except Exception:
                logger.error("Final saves failed", exc_info=True)
        try:
            reap_child_process_trees()
        except Exception:
            pass
        os._exit(0)

    timer = threading.Timer(seconds, _fire)
    timer.daemon = True
    timer.start()
    logger.warning("Shutdown watchdog armed for %.1fs", seconds)


def _run_step(name: str, func: Callable[[], None], timeout: float = 4.0) -> None:
    t0 = time.perf_counter()
    logger.info("Shutdown: %s", name)
    error: list[BaseException] = []
    done = threading.Event()

    def _worker() -> None:
        try:
            func()
        except Exception as e:
            error.append(e)
        finally:
            done.set()

    thread = threading.Thread(
        target=_worker, name=f"shutdown-{name}", daemon=True
    )
    thread.start()
    if not done.wait(timeout):
        logger.warning("Shutdown timed out: %s (%.1fs)", name, timeout)
        return
    if error:
        logger.error("Shutdown failed: %s — %s", name, error[0], exc_info=error[0])
        return
    logger.info("Shutdown: %s (%.2fs)", name, time.perf_counter() - t0)


def _run_parallel(
    steps: list[tuple[str, Callable[[], None]]], timeout: float
) -> None:
    if not steps:
        return
    t0 = time.perf_counter()
    names = ", ".join(n for n, _ in steps)
    logger.info("Shutdown (parallel): %s", names)

    def _safe(step_name: str, func: Callable[[], None]) -> None:
        try:
            func()
        except Exception as e:
            logger.debug("Shutdown %s: %s", step_name, e)

    threads = [
        threading.Thread(
            target=_safe,
            args=(name, func),
            name=f"shutdown-{name}",
            daemon=True,
        )
        for name, func in steps
    ]
    for thread in threads:
        thread.start()
    deadline = time.monotonic() + timeout
    for (name, _), thread in zip(steps, threads):
        remaining = max(0.0, deadline - time.monotonic())
        thread.join(timeout=remaining)
        if thread.is_alive():
            logger.warning(
                "Shutdown timed out: %s (batch %.1fs)", name, timeout
            )

    logger.info("Shutdown (parallel) done (%.2fs)", time.perf_counter() - t0)


def _pause_alerts_and_activity_feed() -> None:
    from . import web_engine
    from .uiwindows.activity_feed import stop_alert_processor

    try:
        from .alertutils import cancel_alert_storage_trim

        cancel_alert_storage_trim()
    except Exception as e:
        logger.debug("Alert storage trim cancel: %s", e)
    try:
        web_engine.set_alerts_paused(True)
    except Exception:
        pass
    stop_alert_processor()


def _stop_alert_processor() -> None:
    from . import alert_processor

    alert_processor.cleanup()


def _stop_connector_system() -> None:
    import asyncio

    from .connector_manager import get_manager

    manager = get_manager()
    loop = manager.connector_loop

    async def _async_stop() -> None:
        await manager.stop()

    if loop is not None and loop.is_running():
        try:
            fut = asyncio.run_coroutine_threadsafe(_async_stop(), loop)
            fut.result(timeout=2.0)
        except Exception as e:
            logger.debug("Connector manager async stop: %s", e)
        try:
            loop.call_soon_threadsafe(loop.stop)
        except Exception as e:
            logger.debug("Connector loop stop schedule: %s", e)

    manager.is_running = False
    th = manager.connector_thread
    if th is not None and th.is_alive():
        th.join(timeout=1.0)

    try:
        from .hotkey_listener import cleanup as cleanup_hotkey_listener

        cleanup_hotkey_listener()
    except Exception as e:
        logger.debug("Hotkey listener cleanup: %s", e)


def _stop_obs() -> None:
    from .obs_service import obs_service as _obs

    _obs.stop()


def _stop_youtube() -> None:
    from . import youtube

    youtube.stop_youtube_service(join_timeout=_SHUTDOWN_JOIN_TIMEOUT)


def _stop_kick() -> None:
    from .kick_service import get_kick_service

    get_kick_service().stop()


def _stop_heart_rate() -> None:
    from .heart_rate_service import stop_heart_rate_service

    stop_heart_rate_service(join_timeout=_SHUTDOWN_JOIN_TIMEOUT)


def _stop_livesplit() -> None:
    from .livesplit_service import stop_livesplit_service

    stop_livesplit_service(join_timeout=_SHUTDOWN_JOIN_TIMEOUT)


def _stop_vtube_studio() -> None:
    from .vtube_studio_service import stop_vtube_studio_service

    stop_vtube_studio_service(join_timeout=_SHUTDOWN_JOIN_TIMEOUT)


def _stop_smart_lights() -> None:
    from .smart_lights import stop_smart_lights

    stop_smart_lights(join_timeout=_SHUTDOWN_JOIN_TIMEOUT)


def _stop_archipelago() -> None:
    from .archipelago_service import stop_archipelago_service

    stop_archipelago_service(join_timeout=_SHUTDOWN_JOIN_TIMEOUT)


def _stop_event_simulator() -> None:
    from .event_simulator import stop_simulator

    stop_simulator()


def _stop_stream_sessions() -> None:
    from .stream_sessions import stop_stream_sessions

    stop_stream_sessions()


def _stop_statistics_jobs() -> None:
    from .statistics_jobs import stop_statistics_jobs

    stop_statistics_jobs()


def _stop_backup() -> None:
    from .backup import stop_backup_service

    stop_backup_service()


def _stop_system_media() -> None:
    from .system_media import stop_system_media

    stop_system_media(join_timeout=_SHUTDOWN_JOIN_TIMEOUT)


def _stop_spotify() -> None:
    from . import audio_ducking, spotify

    audio_ducking.get_audio_ducker().close()
    spotify.stop_spotify_service(join_timeout=_SHUTDOWN_JOIN_TIMEOUT)


def _stop_discord() -> None:
    from . import discord_service

    discord_service.disconnect()


def _stop_psn() -> None:
    from . import psn_service

    psn_service.stop_psn_data_updater_thread(join_timeout=_SHUTDOWN_JOIN_TIMEOUT)


def _stop_steam() -> None:
    from . import steam_service

    steam_service.stop_steam_data_updater_thread(join_timeout=_SHUTDOWN_JOIN_TIMEOUT)


def _stop_game_tracker() -> None:
    from .game_tracker.service import stop_game_tracker

    stop_game_tracker(join_timeout=_SHUTDOWN_JOIN_TIMEOUT)


def _stop_twitch() -> None:
    from . import twitch
    from .twitch_oauth import stop_active_oauth

    api = twitch.get_twitch_api()
    if api is not None:
        api.cancel_oauth()
        api.stop_connection()
    stop_active_oauth()


def _stop_chatbot() -> None:
    from . import chatbot
    from .twitch_oauth import stop_active_oauth

    api = chatbot.get_chatbot_api()
    if api is not None:
        api.cancel_oauth()
        api.stop_health_check()
    stop_active_oauth()


def _stop_connection_monitor() -> None:
    from .connection_monitor import stop as stop_connection_monitor

    stop_connection_monitor()


def _stop_deferred_services() -> None:
    try:
        from .service_manager import get_service_manager

        get_service_manager().shutdown()
    except Exception as e:
        logger.debug("Deferred service manager stop: %s", e)


def _checkpoint_sqlite() -> None:
    """Last step: fold the app database's write-ahead log into the file (all writes done)."""
    from . import database_manager

    database_manager.database_manager.checkpoint_wal()


def _server_got_sigterm() -> bool:
    """True when the operating system ended Mycelian (sign-out, power off, kill).

    While the UI runs, uvicorn handles the signal instead of main.py, so the shutdown
    starts as an ordinary NiceGUI one and its reason doesn't say so.
    """
    try:
        from nicegui.server import Server

        return signal.SIGTERM in getattr(Server.instance, "_captured_signals", ())
    except Exception:
        return False


def _install_update_on_close(reason: str) -> None:
    """Start installing an update the user asked to get when they close Mycelian."""
    from .updater import update_manager

    if _server_got_sigterm():
        reason = f"signal_{int(signal.SIGTERM)}"
    update_manager.install_staged_on_close(reason)


def _save_statistics() -> None:
    from . import statistics_manager

    statistics_manager.shutdown_statistics()


# How long to let the webview child close its own window before we terminate it.
_NATIVE_WINDOW_EXIT_GRACE_SEC = 2.0


def _iter_child_pids() -> list[int]:
    """PIDs of spawn children and (via psutil) any other descendants such as WebView2."""
    pids: list[int] = []
    try:
        import multiprocessing

        for child in multiprocessing.active_children():
            pid = getattr(child, "pid", None)
            if isinstance(pid, int) and pid > 0:
                pids.append(pid)
    except Exception:
        pass
    try:
        import psutil

        for child in psutil.Process(os.getpid()).children(recursive=True):
            try:
                if child.is_running():
                    pids.append(int(child.pid))
            except Exception:
                pass
    except Exception:
        pass
    seen: set[int] = set()
    unique: list[int] = []
    me = os.getpid()
    for pid in pids:
        if pid == me or pid in seen:
            continue
        seen.add(pid)
        unique.append(pid)
    return unique


def _windows_hidden_subprocess_kwargs() -> dict:
    """Keep console-subsystem helpers (taskkill) from flashing a window."""
    if sys.platform != "win32":
        return {}
    kwargs: dict = {
        "creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0),
    }
    startupinfo_cls = getattr(subprocess, "STARTUPINFO", None)
    if startupinfo_cls is not None:
        info = startupinfo_cls()
        info.dwFlags |= getattr(subprocess, "STARTF_USESHOWWINDOW", 0)
        info.wShowWindow = getattr(subprocess, "SW_HIDE", 0)
        kwargs["startupinfo"] = info
    return kwargs


def _pid_is_running(pid: int) -> bool:
    try:
        import psutil

        return bool(psutil.Process(pid).is_running())
    except ImportError:
        return True
    except Exception:
        return False


def _leftover_tree_roots(pids: list[int]) -> list[int]:
    """Forest roots among leftover PIDs (parent is not also leftover)."""
    if not pids:
        return []
    remaining = set(pids)
    try:
        import psutil
    except Exception:
        return pids
    roots: list[int] = []
    for pid in pids:
        try:
            parent = psutil.Process(pid).ppid()
        except Exception:
            parent = None
        if parent not in remaining:
            roots.append(pid)
    return roots


def _kill_process_tree_psutil(pid: int) -> bool:
    """Kill descendants then the root. True if the tree is gone or was already gone."""
    if pid <= 0 or pid == os.getpid():
        return True
    try:
        import psutil
    except Exception:
        return False
    try:
        proc = psutil.Process(pid)
    except psutil.Error:
        return True
    try:
        descendants = proc.children(recursive=True)
    except psutil.Error:
        descendants = []
    errors = False
    for child in reversed(descendants):
        try:
            child_pid = int(child.pid)
            if child_pid in (pid, os.getpid()):
                continue
            child.kill()
        except psutil.NoSuchProcess:
            pass
        except Exception:
            errors = True
    try:
        proc.kill()
    except psutil.NoSuchProcess:
        pass
    except Exception:
        errors = True
    if errors:
        return False
    try:
        return not proc.is_running()
    except psutil.NoSuchProcess:
        return True
    except Exception:
        return False


def _taskkill_process_tree(pid: int) -> None:
    if sys.platform != "win32" or pid <= 0 or pid == os.getpid():
        return
    try:
        result = subprocess.run(
            ["taskkill", "/PID", str(pid), "/T", "/F"],
            capture_output=True,
            text=True,
            timeout=5.0,
            check=False,
            **_windows_hidden_subprocess_kwargs(),
        )
        if result.returncode == 0:
            logger.warning("Killed process tree PID %s", pid)
        else:
            logger.debug(
                "taskkill PID %s rc=%s: %s",
                pid,
                result.returncode,
                (result.stderr or result.stdout or "").strip(),
            )
    except Exception as e:
        logger.debug("taskkill PID %s: %s", pid, e)


def protect_child_process_trees(pids: Iterable[int]) -> None:
    """Keep these PIDs (and their descendants) alive across reap_child_process_trees.

    The auto-updater helper must outlive Mycelian so it can replace installed
    files and relaunch the app after this process exits. Normal quit still
    reaps every other child.
    """
    added: list[int] = []
    with _protect_lock:
        for pid in pids:
            if isinstance(pid, int) and pid > 0:
                if pid not in _protected_child_pids:
                    _protected_child_pids.add(pid)
                    added.append(pid)
    if added:
        logger.info("Protecting child process trees from reaping: %s", added)


def _expanded_protected_pids() -> set[int]:
    with _protect_lock:
        roots = set(_protected_child_pids)
    expanded = set(roots)
    if not roots:
        return expanded
    try:
        import psutil
    except Exception:
        return expanded
    for pid in roots:
        try:
            for child in psutil.Process(pid).children(recursive=True):
                try:
                    expanded.add(int(child.pid))
                except Exception:
                    pass
        except Exception:
            pass
    return expanded


def _tree_contains_protected(pid: int, protected: set[int]) -> bool:
    if not isinstance(pid, int) or pid <= 0:
        return False
    if pid in protected:
        return True
    try:
        import psutil

        for child in psutil.Process(pid).children(recursive=True):
            if int(child.pid) in protected:
                return True
    except Exception:
        pass
    return False


def _kill_process_tree(pid: int) -> None:
    """Kill a Windows process tree without flashing a console window."""
    if sys.platform != "win32" or pid <= 0 or pid == os.getpid():
        return
    if _tree_contains_protected(pid, _expanded_protected_pids()):
        logger.info("Skipping kill of protected process tree pid=%s", pid)
        return
    was_running = _pid_is_running(pid)
    if _kill_process_tree_psutil(pid):
        if was_running:
            logger.warning("Killed process tree PID %s", pid)
        return
    _taskkill_process_tree(pid)


def _resource_tracker_pid() -> Optional[int]:
    """Python's helper process that remembers this app's semaphores (macOS and Linux)."""
    try:
        from multiprocessing import resource_tracker

        return resource_tracker._resource_tracker._pid
    except Exception:
        return None


def reap_child_process_trees(*, exiting: bool = True) -> None:
    """Terminate spawn children and, on Windows, their WebView2 process trees.

    ``exiting=False`` while the process still has work to do: Python's resource tracker then
    stays. Without it every semaphore freed later starts a new one, which prints a KeyError.

    ``os._exit`` skips multiprocessing's atexit reaper, so callers must run this
    before a hard exit. On Windows the whole tree is killed in one pass while the
    child is still alive; ``terminate()`` first would orphan WebView2 helpers.
    Trees are killed with psutil when possible so ``taskkill.exe`` does not flash
    a console in the windowed exe. Hidden ``taskkill /T /F`` is the fallback.

    PIDs registered with ``protect_child_process_trees`` (and their descendants)
    are left running so the updater helper can apply files and relaunch after exit.
    """
    import multiprocessing

    protected = _expanded_protected_pids()
    children = list(multiprocessing.active_children())
    if sys.platform == "win32":
        seen: set[int] = set()
        for child in children:
            pid = getattr(child, "pid", None)
            if isinstance(pid, int) and pid > 0:
                seen.add(pid)
                if _tree_contains_protected(pid, protected):
                    logger.info(
                        "Skipping reap of protected spawn child %s (pid=%s)",
                        getattr(child, "name", "?"),
                        pid,
                    )
                    continue
                logger.warning(
                    "Terminating surviving child process %s (pid=%s)",
                    getattr(child, "name", "?"),
                    pid,
                )
                _kill_process_tree(pid)
        leftover = [
            pid
            for pid in _iter_child_pids()
            if pid not in seen and _pid_is_running(pid)
        ]
        for pid in _leftover_tree_roots(leftover):
            if _tree_contains_protected(pid, protected):
                logger.info("Skipping reap of protected leftover tree pid=%s", pid)
                continue
            _kill_process_tree(pid)
        return

    for child in children:
        name = getattr(child, "name", "?")
        pid = getattr(child, "pid", None)
        if isinstance(pid, int) and _tree_contains_protected(pid, protected):
            logger.info("Skipping reap of protected spawn child %s (pid=%s)", name, pid)
            continue
        logger.warning("Terminating surviving child process %s (pid=%s)", name, pid)
        try:
            if child.is_alive():
                child.terminate()
                child.join(timeout=1.0)
            if child.is_alive():
                child.kill()
                child.join(timeout=0.5)
        except Exception as e:
            logger.debug("Could not terminate child %s: %s", name, e)

    remaining = _iter_child_pids()
    if not exiting:
        tracker = _resource_tracker_pid()
        remaining = [pid for pid in remaining if pid != tracker]
    if not remaining:
        return
    try:
        import psutil

        for pid in remaining:
            if _tree_contains_protected(pid, protected):
                logger.info("Skipping reap of protected leftover pid=%s", pid)
                continue
            try:
                proc = psutil.Process(pid)
                if proc.is_running():
                    proc.kill()
            except Exception:
                pass
    except Exception:
        pass


def _close_native_window() -> None:
    """Destroy the native window and reap the process that owns it.

    Under NiceGUI native mode the pywebview window lives in a spawn child, so
    ``webview.windows`` is empty here and the only way to reach the window is the proxy
    that marshals calls over NiceGUI's method queue. This never had to be explicit
    before: closing the window was what *started* shutdown. Quitting from the tray
    reverses that, and without this the child outlives the app as an orphan still
    showing the window.
    """
    import multiprocessing

    _cleanup_pywebview_windows()

    try:
        from nicegui import app as ng_app

        main_window = getattr(getattr(ng_app, "native", None), "main_window", None)
        if main_window is not None:
            main_window.destroy()
    except Exception as e:
        logger.debug("Native window destroy: %s", e)

    # Let the child act on the queued destroy, then make sure it is really gone.
    # The exit path ends in os._exit(), which skips the multiprocessing atexit hook
    # that would otherwise terminate daemon children for us.
    deadline = time.monotonic() + _NATIVE_WINDOW_EXIT_GRACE_SEC
    while time.monotonic() < deadline:
        if not multiprocessing.active_children():
            break
        time.sleep(0.05)

    reap_child_process_trees(exiting=False)


def _cleanup_pywebview_windows() -> None:
    import platform

    try:
        import webview
    except ImportError:
        return

    if not getattr(webview, "windows", None):
        return

    for window in webview.windows:
        try:
            if window and hasattr(window, "destroy"):
                window.destroy()
        except AttributeError as e:
            if platform.system() == "Windows" and (
                "BrowserProcessId" in str(e) or "NoneType" in str(e)
            ):
                logger.debug("WebView2 cleanup handled: %s", e)
            else:
                logger.error("WebView cleanup attribute error: %s", e)
        except Exception as e:
            logger.error("Error destroying WebView window: %s", e)


def cleanup_shared_memory() -> None:
    try:
        from multiprocessing import shared_memory  # type: ignore

        try:
            status_shm = shared_memory.SharedMemory(name="status_flags", create=False)
            status_shm.close()
            status_shm.unlink()
            logger.info("Shared memory status_flags cleaned up")
        except FileNotFoundError:
            logger.debug("Shared memory status_flags not found")
    except Exception as e:
        logger.debug("Shared memory cleanup: %s", e)


def _signal_native_shutdown() -> None:
    """Tell the webview child to unwind dialogs. Do not set uvicorn should_exit.

    Setting ``Server.should_exit`` starts uvicorn's connection drain, which can hang
    forever on a ghost Windows connection (NiceGUI #5443). Hard-exit instead.
    """
    try:
        from nicegui import app as ng_app

        mw = getattr(getattr(ng_app, "native", None), "main_window", None)
        if mw is not None and hasattr(mw, "signal_server_shutdown"):
            mw.signal_server_shutdown()
    except Exception as e:
        logger.debug("Native signal_server_shutdown: %s", e)


def _hard_exit_after_native_close() -> None:
    """Worker thread: shut down and exit after the native window closes.

    Must not run on the event loop. NiceGUI 3.13 dropped ``core.stop_and_exit``.
    Setting ``Server.should_exit`` starts uvicorn's connection drain, which can hang
    forever on a ghost Windows connection (NiceGUI #5443), so hard-exit instead.

    Runs the full ``shutdown_application`` first (bounded by its 20 s watchdog) so
    statistics and registered flushes are saved; it ends in ``os._exit``. If another
    teardown is already running, its armed watchdog guarantees the exit.
    """
    try:
        if is_shutdown_in_progress():
            return
        # Arm the force-exit timer first: if anything below blocks before
        # shutdown_application gets to arm it, the process still exits.
        _start_shutdown_watchdog()
        shutdown_application(reason="native_window_closed", force=True)
    except Exception:
        logger.error("Native close shutdown failed; forcing exit", exc_info=True)
    try:
        from .updater import _force_application_exit

        _force_application_exit()
    except Exception:
        os._exit(1)


def _start_native_close_hard_exit() -> None:
    global _native_close_exit_started
    with _shutdown_lock:
        if _native_close_exit_started:
            return
        _native_close_exit_started = True
    threading.Thread(
        target=_hard_exit_after_native_close,
        name="mycelian-window-closed-exit",
        daemon=True,
    ).start()


# After the webview process dies, how long the normal exit paths get before the
# watchdog forces a shutdown, and the last-resort hard exit after that.
_WINDOW_PROCESS_EXIT_GRACE_SEC = 10.0
_WINDOW_PROCESS_FORCE_EXIT_SEC = 45.0
_WINDOW_PROCESS_FIND_TIMEOUT_SEC = 180.0
_window_watchdog_started = False
# Set once the webview process has been seen, so "not found" afterwards means gone.
_webview_process_seen = False
_WEBVIEW_PROCESS_TARGETS = frozenset({"_open_window", "_open_window_with_mycelian_env"})


def _find_webview_process():
    """The NiceGUI native-mode webview child process, if it is still running."""
    global _webview_process_seen
    import multiprocessing

    for proc in multiprocessing.active_children():
        target = getattr(proc, "_target", None)
        if getattr(target, "__name__", "") in _WEBVIEW_PROCESS_TARGETS:
            _webview_process_seen = True
            return proc
    return None


def _native_window_process_watchdog() -> None:
    """Exit the app when the webview process is gone, without the asyncio loop.

    Both normal exit paths after the window closes (the ``closed`` native event and
    NiceGUI's ``check_shutdown``) are dispatched through the NiceGUI asyncio loop.
    When that loop is stalled the window can die while the main process lives on
    with no window: the user sees Mycelian "still running" and has to end it in
    Task Manager. This thread only polls the child process.
    """
    deadline = time.monotonic() + _WINDOW_PROCESS_FIND_TIMEOUT_SEC
    proc = None
    while proc is None:
        if is_shutdown_in_progress():
            return
        try:
            proc = _find_webview_process()
        except Exception:
            proc = None
        if proc is None:
            if time.monotonic() > deadline:
                logger.warning(
                    "Window watchdog: webview process not found after %.0fs; not watching",
                    _WINDOW_PROCESS_FIND_TIMEOUT_SEC,
                )
                return
            time.sleep(0.5)

    while True:
        if is_shutdown_in_progress():
            return
        try:
            alive = proc.is_alive()
        except Exception:
            alive = False
        if not alive:
            break
        time.sleep(1.0)

    logger.warning(
        "Window watchdog: webview process exited (exitcode=%s); waiting %.0fs for "
        "normal shutdown",
        getattr(proc, "exitcode", None),
        _WINDOW_PROCESS_EXIT_GRACE_SEC,
    )
    time.sleep(_WINDOW_PROCESS_EXIT_GRACE_SEC)
    if not is_shutdown_in_progress() and not _native_close_exit_started:
        logger.error(
            "Window watchdog: main process still running %.0fs after the window "
            "closed; shutting down",
            _WINDOW_PROCESS_EXIT_GRACE_SEC,
        )
        _start_native_close_hard_exit()
    time.sleep(_WINDOW_PROCESS_FORCE_EXIT_SEC)
    logger.error(
        "Window watchdog: process still alive %.0fs after shutdown began; forcing exit",
        _WINDOW_PROCESS_FORCE_EXIT_SEC,
    )
    try:
        reap_child_process_trees()
    except Exception:
        pass
    os._exit(0)


def start_native_window_process_watchdog() -> None:
    global _window_watchdog_started
    with _shutdown_lock:
        if _window_watchdog_started:
            return
        _window_watchdog_started = True
    threading.Thread(
        target=_native_window_process_watchdog,
        name="mycelian-window-watchdog",
        daemon=True,
    ).start()


class _ClosedEventTap:
    """Wraps NiceGUI's native event pipe and reacts to ``closed`` on its thread.

    NiceGUI hands every window event to its asyncio loop with
    ``call_soon_threadsafe``. If that loop is stalled when the user closes the
    window, the ``closed`` handler never runs and the process lives on with no
    window. Starting the hard-exit thread here, on the pipe-reader thread,
    needs no loop. Everything else is delegated to the real connection.
    """

    def __init__(self, receiver: Any) -> None:
        self._receiver = receiver

    def recv(self) -> Any:
        data = self._receiver.recv()
        try:
            if isinstance(data, dict) and data.get("type") == "closed":
                logger.warning("Native window closed; starting shutdown off the UI loop")
                _start_native_close_hard_exit()
        except Exception as e:
            logger.debug("Native closed tap failed: %s", e)
        return data

    def __getattr__(self, name: str) -> Any:
        return getattr(self._receiver, name)


def _install_closed_event_tap(event_manager: Any) -> None:
    """Wrap ``native.event_receiver`` just before NiceGUI's event thread reads it.

    The pipe is created when the native window starts, after this handler is
    registered, so the tap is installed from a wrapper around the instance's
    ``_event_loop`` (the thread target). Best effort: leaves NiceGUI untouched
    if its internals differ.
    """
    try:
        from nicegui.native import native as ng_native

        original = getattr(event_manager, "_event_loop", None)
        if original is None or getattr(original, "_mycelian_closed_tap", False):
            return

        def _event_loop_with_tap() -> None:
            try:
                receiver = getattr(ng_native, "event_receiver", None)
                if receiver is not None and not isinstance(receiver, _ClosedEventTap):
                    ng_native.event_receiver = _ClosedEventTap(receiver)
            except Exception as e:
                logger.debug("Native closed tap install failed: %s", e)
            original()

        _event_loop_with_tap._mycelian_closed_tap = True  # type: ignore[attr-defined]
        event_manager._event_loop = _event_loop_with_tap
    except Exception as e:
        logger.debug("Native closed tap unavailable: %s", e)


def register_native_window_close_handler() -> None:
    """Ensure parent process stops when the native window closes."""
    global _native_close_registered
    if _native_close_registered:
        return
    try:
        from nicegui.native.event_manager import event_manager
    except ImportError:
        logger.debug("NiceGUI native event_manager not available")
        return

    def _on_native_closed(_event) -> None:
        logger.info("Native window closed event received")
        _signal_native_shutdown()
        _start_native_close_hard_exit()

    event_manager.on("closed", _on_native_closed)
    _install_closed_event_tap(event_manager)
    _native_close_registered = True
    start_native_window_process_watchdog()
    from . import windows_sign_out

    windows_sign_out.watch(save_before_sign_out)
    logger.debug("Registered native window closed shutdown handler")


def _stop_ui_health_monitor() -> None:
    try:
        from .ui_health_monitor import stop_ui_health_monitor

        stop_ui_health_monitor()
    except Exception as e:
        logger.debug("UI health monitor stop: %s", e)


def _stop_tray() -> None:
    try:
        from .tray_controller import allow_window_close, shutdown as shutdown_tray

        # Drop the close veto first, or the window will refuse to be destroyed below.
        allow_window_close()
        shutdown_tray()
    except Exception as e:
        logger.debug("Tray stop: %s", e)


def shutdown_application(*, reason: str, force: bool = False) -> None:
    """
    Idempotent full-application teardown.

    Args:
        reason: Short label for logs (e.g. ``nicegui_on_shutdown``).
        force: If True, call ``os._exit`` after cleanup (signals / watchdog).
    """
    if not mark_shutdown_in_progress():
        logger.debug("Shutdown already in progress (reason=%s)", reason)
        return

    logger.info("Application shutdown starting (reason=%s)", reason)
    _start_shutdown_watchdog()

    try:
        _run_step("ui_health_monitor", _stop_ui_health_monitor, timeout=1.0)
        # Drop the close veto and stop the tray, then reap the webview child
        # before long service stops. os._exit skips multiprocessing atexit.
        _run_step("tray", _stop_tray, timeout=3.0)
        _run_step("pywebview", _close_native_window, timeout=5.0)
        _run_step("pause_alerts", _pause_alerts_and_activity_feed, timeout=2.0)
        _run_step("connection_monitor", _stop_connection_monitor, timeout=3.0)
        _run_step("event_simulator", _stop_event_simulator, timeout=3.0)  # needs the web engine
        # Stops web engine, game hooks, alert threads (no separate web_engine step).
        _run_step("alert_processor", _stop_alert_processor, timeout=6.0)
        _run_step("connectors", _stop_connector_system, timeout=4.0)
        _run_step("obs", _stop_obs, timeout=6.0)
        _run_parallel(
            [
                ("youtube", _stop_youtube),
                ("spotify", _stop_spotify),
                ("system_media", _stop_system_media),
                ("backup", _stop_backup),
                ("stream_sessions", _stop_stream_sessions),
                ("statistics_jobs", _stop_statistics_jobs),
                ("heart_rate", _stop_heart_rate),
                ("livesplit", _stop_livesplit),
                ("vtube_studio", _stop_vtube_studio),
                ("smart_lights", _stop_smart_lights),
                ("archipelago", _stop_archipelago),
                ("kick", _stop_kick),
                ("discord", _stop_discord),
                ("psn", _stop_psn),
                ("steam", _stop_steam),
                ("game_tracker", _stop_game_tracker),
                ("twitch", _stop_twitch),
                ("chatbot", _stop_chatbot),
            ],
            timeout=_SHUTDOWN_INTEGRATION_PARALLEL_TIMEOUT,
        )
        _run_step("deferred_services", _stop_deferred_services, timeout=2.0)
        _run_final_saves()
        # After everything that saves settings, so the update merges the final values.
        _run_step("pending_update", lambda: _install_update_on_close(reason), timeout=8.0)
    finally:
        # Leave the watchdog armed until os._exit. Cancelling it here used to
        # let sys.exit hang forever on leftover non-daemon threads.
        _shutdown_done.set()
        logger.info("Application shutdown finished (reason=%s)", reason)

    if force:
        from .updater import _force_application_exit

        _force_application_exit()


def request_native_window_shutdown() -> None:
    """Called when the native webview window closes without a full server shutdown."""
    _signal_native_shutdown()
    _start_native_close_hard_exit()
