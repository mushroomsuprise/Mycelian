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

import atexit
import logging
import multiprocessing
import os
import signal
import sys
import threading
import time
from pathlib import Path

from modules.app_startup import is_spawn_child
from modules.linux_env import prepare as prepare_linux
from modules.ssl_certs import ensure_ssl_certificates

# Before anything can start another program.
prepare_linux()

# Frozen spawn children (webview, tray) run this file as __main__ until
# freeze_support() diverts them; dev children are already renamed by spawn.
_IS_SPAWN_CHILD = is_spawn_child()

# python.org 3.14 on macOS has no default CA file unless the user ran
# Install Certificates.command. Do this before any aiohttp import.
# Children inherit the parent's SSL_CERT_FILE env, so they skip the probe.
if not _IS_SPAWN_CHILD:
    ensure_ssl_certificates()

_NPSSO_HELPER_FLAG = "--mycelian-npsso-capture"

if __name__ == "__main__" and _NPSSO_HELPER_FLAG in sys.argv:
    from modules.npsso_webview_capture import main as _npsso_capture_main

    raise SystemExit(_npsso_capture_main())

from modules.log_trim import trim_log_file as _trim_log_file

# Set True to print [startup] timing lines and summaries to the console.
ENABLE_STARTUP_PROFILING = False

# Claim profiling for this OS process before other modules import startup_profiler
if os.environ.get("MYCELIAN_STARTUP_PROFILE_OWNER_PID") is None:
    os.environ["MYCELIAN_STARTUP_PROFILE_OWNER_PID"] = str(os.getpid())

from modules.startup_profiler import (
    StartupTimer,
    configure_startup_profiling,
    get_elapsed_since_baseline,
    log_startup_summary,
    mark_process_start,
    print_import_timing,
    print_startup_message,
    set_total_startup_time,
)

configure_startup_profiling(ENABLE_STARTUP_PROFILING)

mark_process_start()
print_import_timing("process start")


def get_resource_path(relative_path):
    """Get absolute path to resource, works for dev and for PyInstaller"""
    try:
        # PyInstaller creates a temp folder and stores path in _MEIPASS
        base_path = sys._MEIPASS  # type: ignore
    except Exception:
        # In development, use the current working directory
        base_path = os.path.abspath(".")

    return os.path.join(base_path, relative_path)


def get_data_path(relative_path):
    """Get absolute path to data files, works for dev and for PyInstaller"""
    if getattr(sys, "frozen", False):
        # Running in a PyInstaller bundle
        # Data files should be relative to the executable location
        base_path = os.path.dirname(sys.executable)
    else:
        # Running in development
        base_path = os.path.dirname(os.path.abspath(__file__))

    return os.path.join(base_path, relative_path)


LOG_MAX_BYTES = 15 * 1024 * 1024  # 15 MiB cap for mycelian.log
# Past the cap, trim down to this so the next rewrite is ~3 MiB of logging away
# (trimming back to the cap itself rewrote the whole file on every record).
LOG_TRIM_KEEP_BYTES = 12 * 1024 * 1024


class CappedFileHandler(logging.FileHandler):
    """File handler that trims oldest log content when the file exceeds max_bytes."""

    def __init__(
        self,
        filename,
        max_bytes: int = LOG_MAX_BYTES,
        keep_bytes: int = LOG_TRIM_KEEP_BYTES,
        trim: bool = True,
        **kwargs,
    ):
        self.max_bytes = max_bytes
        self.keep_bytes = min(keep_bytes, max_bytes)
        # Only the main process trims. The webview and tray child processes append to
        # the same file; two processes trimming it at once lost lines (and on Windows
        # the replace fails while the other process holds the file open).
        self.trim = trim
        # Size of the file as this handler last knew it plus what it wrote since, so
        # the real size is read only near the cap instead of a stat per record.
        self._approx_size = None
        path = Path(filename)
        if trim:
            _trim_log_file(path, max_bytes, self.keep_bytes)
        super().__init__(filename, mode="a", **kwargs)

    def _over_cap(self, written: int) -> bool:
        if self._approx_size is None:
            self._approx_size = os.path.getsize(self.baseFilename)
        else:
            self._approx_size += written
        if self._approx_size <= self.max_bytes:
            return False
        # Near the cap: check the real size (multi-byte text, other processes' lines).
        self._approx_size = os.path.getsize(self.baseFilename)
        return self._approx_size > self.max_bytes

    def _bytes_on_disk(self, text: str, stream) -> int:
        """Size *text* takes in the file: encoded, and with text-mode newlines.

        Counting characters undercounts on Windows, where each "\\n" is written as
        "\\r\\n", so the file crept past max_bytes before the real size was read.
        The stream's codec is used: ``self.encoding`` may be the pseudo-name "locale".
        """
        encoding = getattr(stream, "encoding", None) or "utf-8"
        try:
            size = len(text.encode(encoding, errors="replace"))
        except LookupError:
            size = len(text.encode("utf-8", errors="replace"))
        if os.linesep != "\n":
            size += text.count("\n") * (len(os.linesep) - 1)
        return size

    def emit(self, record):
        if self.baseFilename is None:
            return
        try:
            self.acquire()
            try:
                if self.stream is None:
                    self.stream = self._open()
                msg = self.format(record)
                stream = self.stream
                text = msg + self.terminator
                stream.write(text)
                self.flush()
                if self.trim and self._over_cap(self._bytes_on_disk(text, stream)):
                    if self.stream:
                        self.stream.close()
                        self.stream = None
                    _trim_log_file(
                        Path(self.baseFilename), self.max_bytes, self.keep_bytes
                    )
                    self._approx_size = None
                    if not self.delay:
                        self.stream = self._open()
            except RecursionError:
                raise
            except Exception:
                self.handleError(record)
            finally:
                self.release()
        except Exception:
            self.handleError(record)


# Set up logging configuration
def setup_logging():
    # Prefer UTF-8 console output on Windows (matches frozen build behavior)
    try:
        if hasattr(sys.stdout, "reconfigure"):
            sys.stdout.reconfigure(encoding="utf-8")
        if hasattr(sys.stderr, "reconfigure"):
            sys.stderr.reconfigure(encoding="utf-8")
    except Exception:
        pass

    # Create logs directory if it doesn't exist - use data path for exe
    log_dir = Path(get_data_path("logs"))
    log_dir.mkdir(exist_ok=True)

    # Single log file capped at 15MB; oldest entries trimmed in place on startup and rollover
    handlers = [
        CappedFileHandler(
            log_dir / "mycelian.log",
            max_bytes=LOG_MAX_BYTES,
            encoding="utf-8",
            trim=not _IS_SPAWN_CHILD,
        ),
    ]
    # Also log to the console, when there is one: a windowed frozen build has
    # sys.stderr = None, and the handler then failed (and was caught) on every record.
    if sys.stderr is not None:
        handlers.append(logging.StreamHandler())
    logging.basicConfig(
        level=logging.WARNING,  # Changed to WARNING to reduce log noise while keeping errors
        format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
        handlers=handlers,
    )

    # Set logging level for specific modules
    logging.getLogger("twitchAPI").setLevel(logging.WARNING)
    logging.getLogger("websockets").setLevel(logging.WARNING)
    logging.getLogger("urllib3").setLevel(logging.WARNING)
    logging.getLogger("google.auth").setLevel(logging.WARNING)
    logging.getLogger("werkzeug").setLevel(logging.WARNING)
    logging.getLogger("asyncio").setLevel(logging.WARNING)

    # Set engineio and socketio to WARNING to reduce noise but capture "Too many packets" errors
    logging.getLogger("engineio.server").setLevel(logging.WARNING)
    logging.getLogger("socketio.server").setLevel(logging.WARNING)
    logging.getLogger("pyrate_limiter").setLevel(logging.CRITICAL)
    logging.getLogger("modules.template_log").setLevel(logging.INFO)

    from modules.log_filters import install_keepalive_missed_filter

    install_keepalive_missed_filter()


# Set up logging first (timed for startup diagnosis)
with StartupTimer("setup_logging"):
    setup_logging()
logger = logging.getLogger(__name__)

# Count requests to Twitch, YouTube, Spotify, Streamlabs and StreamElements from the first one
# (Settings → each service → API use); importing api_usage installs the request hooks.
# Spawn children (webview window, tray icon) send none of these requests; importing
# requests + aiohttp there cost ~200 ms and ~30 MB per child process.
if not _IS_SPAWN_CHILD:
    from modules import api_usage as _api_usage  # noqa: E402

    _api_usage.install_http_hooks()


# Signal handlers for graceful shutdown
def signal_handler(sig, frame):
    """Handle termination signals"""
    try:
        from modules.shutdown import (
            cleanup_shared_memory,
            is_shutdown_in_progress,
            shutdown_application,
        )
    except ImportError:
        # A signal can land while shutdown.py is still executing its import
        # (atexit in a spawn child). Returning avoids the circular-import traceback.
        return

    if is_shutdown_in_progress():
        # Shutdown is already underway. Returning (instead of sys.exit) avoids the
        # "Exception ignored in atexit callback" noise that occurs when a second
        # signal fires while urllib3/atexit handlers are still closing sockets.
        return

    # Use print instead of logger to avoid reentrant logging issues
    print(f"Received signal {sig}, shutting down...")

    try:
        shutdown_application(reason=f"signal_{sig}", force=False)
        cleanup_shared_memory()
        print("Cleanup completed, exiting...")
        from modules.updater import _force_application_exit

        _force_application_exit()
    except Exception as e:
        print(f"Error during cleanup: {str(e)}")
        sys.exit(1)


def emergency_stats_save():
    """Emergency statistics save as final fallback"""
    try:
        from modules.shutdown import is_shutdown_in_progress, mark_shutdown_in_progress
    except ImportError:
        return

    if is_shutdown_in_progress():
        return
    if not mark_shutdown_in_progress():
        return

    try:
        from modules import statistics_manager

        print("Emergency statistics save (atexit fallback)...")
        statistics_manager.shutdown_statistics()
        print("Emergency statistics save completed")
    except Exception as e:
        print(f"Emergency statistics save failed: {str(e)}")


def _show_fatal_startup_error(reason: str) -> None:
    """Tell the user why Mycelian is about to quit during startup.

    Startup failures happen before any window exists, so an in-app notification
    would never be seen. Shows a native dialog (Windows/macOS) or a desktop
    notification, and never raises.
    """
    title = "Mycelian couldn't start"
    try:
        from modules.log_parser import get_log_file_path

        log_hint = f"Details are in the log: {get_log_file_path()}"
    except Exception:
        log_hint = "Details are in mycelian.log."
    message = f"{(reason or 'Something went wrong while starting.').strip()}\n\n{log_hint}"
    logger.critical("Startup failed: %s", message)
    try:
        if sys.platform == "win32":
            import ctypes

            ctypes.windll.user32.MessageBoxW(0, message, title, 0x10)  # MB_ICONERROR
            return
        if sys.platform == "darwin":
            import subprocess

            def _esc(text: str) -> str:
                return text.replace("\\", "\\\\").replace('"', '\\"')

            subprocess.run(
                [
                    "osascript",
                    "-e",
                    f'display alert "{_esc(title)}" message "{_esc(message)}" as critical',
                ],
                timeout=600,
                check=False,
            )
            return
    except Exception as e:
        logger.debug("Native startup error dialog failed: %s", e)
    try:
        from modules import system_notify

        system_notify.notify(message, title=title, force=True)
    except Exception:
        pass


def _exit_startup_failed(reason: str) -> None:
    _show_fatal_startup_error(reason)
    sys.exit(1)


# Spawn children re-import this module (NiceGUI's webview process is SpawnProcess-N).
# They must not install these handlers: a SIGTERM during their atexit import of
# modules.shutdown raises "cannot import name ... from partially initialized module".
# Frozen children still report "MainProcess" here, hence _IS_SPAWN_CHILD.
if not _IS_SPAWN_CHILD:
    signal.signal(signal.SIGINT, signal_handler)
    signal.signal(signal.SIGTERM, signal_handler)
    atexit.register(emergency_stats_save)

if __name__ == "__main__":
    # Enable multiprocessing support for frozen executables
    multiprocessing.freeze_support()

    from modules.app_startup import critical_startup_done, mark_critical_startup_done

    # NiceGUI native mode re-executes this script on some HTTP 404 paths while its
    # asyncio loop is already running. Skip ALL blocking work on re-entry —
    # including Phase 4 — otherwise start_ui()/ui.run returns immediately and
    # we call sys.exit(0), tearing down the live app.
    if critical_startup_done():
        logger.debug("NiceGUI script re-entry — skipping startup phases and UI start")
    else:
        startup_start = time.perf_counter()

        # Set working directory for exe files - important for resource access
        if getattr(sys, "frozen", False):
            # Running as exe - change to the directory containing the executable
            exe_dir = os.path.dirname(sys.executable)
            os.chdir(exe_dir)
            logger.info(f"Running as executable, set working directory to: {exe_dir}")

        # One Mycelian at a time: a second launch shows the running copy's window
        # and exits, or replaces a copy that has stopped responding (which used to
        # need Task Manager, and fought the new copy over the overlay port).
        from modules.single_instance import ensure_single_instance

        if not ensure_single_instance():
            sys.exit(0)

        # A restore the user asked for: before anything opens a database or reads a template.
        from modules.backup import apply_pending as _apply_pending_restore

        _apply_pending_restore()

        # Before anything reads the templates (see build.py FORCE_TEMPLATE_SETTINGS).
        from modules.forced_settings import apply_pending as _apply_forced_settings

        _apply_forced_settings()

        # =========================================
        # Phase 1: Critical Path (Blocking)
        # =========================================

        # Import NiceGUI during Phase 1 DB work so it does not share the GIL
        # with Flask/gevent (overlay starts later, from start_ui).
        _nicegui_import_error: list[BaseException] = []

        def _preload_nicegui():
            try:
                with StartupTimer("import:nicegui"):
                    import nicegui  # noqa: F401 — first NiceGUI import
            except Exception as exc:
                _nicegui_import_error.append(exc)

        nicegui_preload = threading.Thread(
            target=_preload_nicegui,
            daemon=True,
            name="NiceGUIImport",
        )
        nicegui_preload.start()

        # Database must be ready first
        logger.info("Phase 1: Initializing critical components...")
        try:
            from modules.database_init import ensure_database_initialized

            with StartupTimer("ensure_database_initialized"):
                if not ensure_database_initialized():
                    logger.error("Failed to initialize database system")
                    from modules import database_init

                    _exit_startup_failed(database_init.last_startup_error)
            logger.info("Database system initialized successfully")
        except Exception as e:
            logger.error(f"Error initializing database system: {str(e)}", exc_info=True)
            _exit_startup_failed(f"Mycelian's database system failed to start.\n\n{e}")

        # Load all data in parallel (instead of sequential database calls)
        logger.info("Loading all startup data in parallel...")
        try:
            import asyncio
            from modules import database_manager

            with StartupTimer("load_all_initial_data"):
                loop = asyncio.new_event_loop()
                asyncio.set_event_loop(loop)
                all_data = loop.run_until_complete(
                    database_manager.load_all_initial_data()
                )
                loop.close()
            logger.info(f"Loaded data for {len(all_data)} paths")
        except Exception as e:
            logger.error(f"Error loading startup data: {str(e)}", exc_info=True)
            _exit_startup_failed(f"Mycelian couldn't load your data from the database.\n\n{e}")

        # Initialize core modules with pre-loaded data
        try:
            from modules import (
                dataobjects,
                alertutils,
                statistics_manager,
            )

            with StartupTimer("dataobjects.initialize_with_data"):
                dataobjects.initialize_with_data(all_data)

            with StartupTimer("alertutils.initialize_alert_state_with_data"):
                alertutils.initialize_alert_state_with_data(all_data)

            with StartupTimer("statistics_manager.initialize_statistics"):
                # Reads its own database; nothing of it is in all_data.
                statistics_manager.initialize_statistics()

            logger.info("Core modules initialized successfully")
        except Exception as e:
            logger.error(f"Error initializing core modules: {str(e)}", exc_info=True)
            _exit_startup_failed(f"Mycelian couldn't set up your settings and alerts.\n\n{e}")

        # =========================================
        # Phase 2: UI Initialization
        # =========================================

        logger.info("Phase 2: Initializing UI shell...")
        try:
            nicegui_preload.join()
            if _nicegui_import_error:
                raise _nicegui_import_error[0]

            with StartupTimer("import:mainuiwindow"):
                from modules import mainuiwindow

            with StartupTimer("mainuiwindow.initialize_ui_shell"):
                mainuiwindow.initialize_ui_shell()

            from modules.theme_manager import get_theme_manager

            with StartupTimer("theme_manager.load_active_theme"):
                theme_manager = get_theme_manager()
                active_theme = "dark"
                try:
                    from modules import dataobjects

                    settings = dataobjects.state_manager.get_app_settings()
                    saved = (
                        getattr(settings, "current_theme", None)
                        if settings
                        else None
                    )
                    if isinstance(saved, str) and saved.strip():
                        active_theme = saved.strip()
                except Exception:
                    active_theme = "dark"
                theme_manager.load_active_theme(active_theme)
                logger.info(
                    "Active theme '%s' loaded (%d in memory; remaining themes load with the Theme tab)",
                    active_theme,
                    len(theme_manager._loaded_themes),
                )

            logger.info("UI shell ready")
        except Exception as e:
            logger.error(f"Error initializing UI shell: {str(e)}", exc_info=True)
            _exit_startup_failed(f"Mycelian couldn't build its window.\n\n{e}")

        # =========================================
        # Phase 3: Deferred Initialization (Background)
        # =========================================

        logger.info("Phase 3: Setting up deferred services...")
        try:
            from modules.service_manager import get_service_manager
            from modules.mainuiwindow import update_splash_progress, close_splash_screen

            # Create service manager with progress callback
            def progress_callback(progress, message):
                update_splash_progress(progress, message)

            service_manager = get_service_manager(progress_callback=progress_callback)

            # Register services by priority (lower = higher priority)
            service_manager.register(
                "statistics_saving",
                statistics_manager.start_statistics_saving,
                priority=1,
            )

            def _start_twitch():
                from modules import twitch

                twitch.initialize()

            def _start_chatbot():
                from modules import chatbot

                chatbot.initialize()

            service_manager.register("twitch", _start_twitch, priority=2)
            service_manager.register("chatbot", _start_chatbot, priority=3)

            def _start_connectors():
                from modules import connector_integration, connector_manager

                connector_manager.initialize()
                connector_integration.initialize_integration()

            service_manager.register("connectors", _start_connectors, priority=4)

            # 3rd party services (import inside starters so ui.run is not delayed)
            def _start_spotify():
                from modules import audio_ducking, spotify

                spotify.start_spotify_service()
                audio_ducking.get_audio_ducker().recover()

            def _start_psn():
                from modules import psn_service

                psn_service.initialize_psn_module()

            def _start_steam():
                from modules import steam_service

                steam_service.initialize_steam_module()

            def _start_youtube():
                from modules import youtube

                youtube.start_youtube_service()

            def _start_streamlabs():
                from modules import streamlabs

                streamlabs.start_streamlabs_service()

            def _start_streamelements():
                from modules import streamelements

                streamelements.start_streamelements_service()

            service_manager.register("spotify", _start_spotify, priority=5)
            service_manager.register("psn", _start_psn, priority=6)
            service_manager.register("steam", _start_steam, priority=6)

            def _start_game_tracker():
                from modules.game_tracker.service import start_game_tracker

                start_game_tracker()

            service_manager.register("game_tracker", _start_game_tracker, priority=7)
            service_manager.register("youtube", _start_youtube, priority=7)
            service_manager.register("streamlabs", _start_streamlabs, priority=8)
            service_manager.register("streamelements", _start_streamelements, priority=8)

            def _start_discord():
                from modules import discord_service as discord_svc

                discord_svc.start_discord_service()

            service_manager.register(
                "discord",
                _start_discord,
                priority=7,
                background=True,
            )

            def _start_obs():
                from modules.obs_service import start_obs_service

                start_obs_service()

            service_manager.register("obs", _start_obs, priority=5)

            def _start_heart_rate():
                from modules.heart_rate_service import start_heart_rate_service

                start_heart_rate_service()

            service_manager.register("heart_rate", _start_heart_rate, priority=8)

            def _start_livesplit():
                from modules.livesplit_service import start_livesplit_service

                start_livesplit_service()

            service_manager.register("livesplit", _start_livesplit, priority=8)

            def _start_vtube_studio():
                from modules.vtube_studio_service import start_vtube_studio_service

                start_vtube_studio_service()

            service_manager.register("vtube_studio", _start_vtube_studio, priority=8)

            def _start_system_media():
                from modules.system_media import start_system_media

                start_system_media()

            service_manager.register("system_media", _start_system_media, priority=8)

            def _start_archipelago():
                from modules.archipelago_service import start_archipelago_service

                start_archipelago_service()

            service_manager.register("archipelago", _start_archipelago, priority=8)

            def _start_ad_manager():
                from modules.ad_manager import get_ad_manager

                get_ad_manager().start()

            service_manager.register("ad_manager", _start_ad_manager, priority=8)

            def _start_kick():
                from modules.kick_service import start_kick_service

                start_kick_service()

            service_manager.register("kick", _start_kick, priority=7)

            def _start_backup():
                from modules.backup import start_backup_service

                start_backup_service()

            service_manager.register("backup", _start_backup, priority=9)

            def _start_stream_sessions():
                from modules.stream_sessions import start_stream_sessions

                start_stream_sessions()

            service_manager.register("stream_sessions", _start_stream_sessions, priority=9)

            def _start_statistics_jobs():
                from modules.statistics_jobs import start_statistics_jobs

                start_statistics_jobs()

            service_manager.register("statistics_jobs", _start_statistics_jobs, priority=9)

            from modules.connection_monitor import start as start_connection_monitor

            service_manager.register(
                "connection_monitor", start_connection_monitor, priority=8
            )

            # Connector processing and the update manager used to be started from
            # build_root_ui, which never runs when the app boots straight into the
            # tray. They are UI-independent, so they belong with the other services.
            service_manager.register(
                "background_ui_services",
                mainuiwindow.initialize_background_ui_services,
                priority=8,
            )

            from modules import tray_controller

            service_manager.register("tray", tray_controller.initialize, priority=9)

            # Start deferred init after UI is responsive
            service_manager.start_deferred_init(delay_seconds=1.0)

            # Folder build on Windows: delete one-file unpack folders crashes left in %TEMP%.
            try:
                from modules.onefile_cleanup import start_background_cleanup

                start_background_cleanup()
            except Exception:
                logger.debug("One-file leftover cleanup not started", exc_info=True)

            # Close splash screen after a short delay to show "Ready!" message
            def close_splash():
                time.sleep(2.0)  # Show "Ready!" for 2 seconds
                close_splash_screen()

            splash_thread = threading.Thread(target=close_splash, daemon=True)
            splash_thread.start()

            logger.info("Deferred services registered and started")
        except Exception as e:
            logger.error(f"Error setting up deferred services: {str(e)}", exc_info=True)
            # Continue anyway - deferred services are not critical

        total_startup_time = time.perf_counter() - startup_start
        set_total_startup_time(total_startup_time)
        print_startup_message(
            f"critical path (__main__ only) ready in {total_startup_time:.3f}s "
            "(UI server not started yet)"
        )
        print_startup_message(
            f"total since import baseline: {get_elapsed_since_baseline():.3f}s "
            "(includes module imports above)"
        )
        log_startup_summary()

        mark_critical_startup_done()

        # =========================================
        # Phase 4: Start UI Server (Blocking)
        # =========================================
        try:
            logger.info("Starting NiceGUI server...")
            print_startup_message(
                "starting UI server (ui.run will block until shutdown)..."
            )
            mainuiwindow.start_ui()
            print_startup_message("ui.run returned (application shutdown)")
            logger.warning("ui.run returned — finalizing shutdown and exiting process")

            from modules.shutdown import shutdown_application
            from modules.updater import _force_application_exit

            shutdown_application(reason="ui_run_returned", force=False)
            _force_application_exit()
        except Exception as e:
            from modules.shutdown import is_shutdown_in_progress, shutdown_application
            from modules.mainuiwindow import _is_benign_shutdown_websocket_error
            from modules.updater import _force_application_exit

            if is_shutdown_in_progress() or _is_benign_shutdown_websocket_error(e):
                logger.warning("UI server stopped during shutdown: %s", e)
                shutdown_application(reason="ui_run_returned", force=False)
                _force_application_exit()
            logger.error(f"Error starting UI server: {str(e)}", exc_info=True)
            sys.exit(1)
