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
import copy
import logging
import os
import sys
import threading
import time
from typing import Any, Dict, Optional, Tuple
from urllib.parse import quote

import aiohttp

from . import update_sync
from .hub_safe_lock import HubSafeLock
from .notification_engine import nav_actions_settings, notify, notify_progress
from .ui_timer import app_schedule
from packaging.version import \
    parse as parse_version  # For robust version comparison

logger = logging.getLogger(__name__)

# GitHub Configuration - Update these variables when the repo is created
GITHUB_OWNER = "mushroomsuprise"  # Replace with your GitHub username
GITHUB_REPO = "mycelian"        # Replace with your repository name
GITHUB_API_BASE = "https://api.github.com"

# Shared GitHub releases/latest cache (avoids duplicate startup fetches)
_GITHUB_RELEASE_CACHE_TTL_SEC = 60.0
_github_release_cache_lock = HubSafeLock()
_github_release_cache: Optional[Tuple[float, Optional[Dict[str, Any]]]] = None
# The first release whose updater can install an arbitrary release. Older tags have
# no per-file manifest this updater understands, so they are never offered.
MIN_DOWNGRADE_VERSION = "1.14.0"
_RELEASE_HISTORY_PAGES = 3

# shutdown_application reason when Mycelian closes so the update helper can take over.
UPDATE_RESTART_REASON = "update_restart"

# Why the last GitHub fetch returned nothing: (plain message, technical details), or None
# when it worked or found no release worth offering. Manual checks report it.
_last_fetch_error: Optional[Tuple[str, str]] = None


def last_update_check_error() -> Optional[Tuple[str, str]]:
    """(message, details) for the last failed GitHub fetch, or None."""
    return _last_fetch_error

# Ensure 'packaging' and 'aiohttp' libraries are installed: pip install packaging aiohttp


def _notify_check_not_ready() -> None:
    notify(
        "Mycelian is still starting up.",
        type="warning",
        source="updates",
        title="Can't check for updates yet",
        hint="Wait a few seconds, then click Check for updates again.",
    )


def _notify_update_failed(message: str, details: str = "") -> None:
    """The update failed after its window was closed, so nothing else will say so."""
    notify(
        message,
        type="error",
        source="updates",
        title="The update didn't finish",
        hint="Mycelian is unchanged. Try again from Settings → About.",
        details=details,
        dedupe_key="updates:apply_failed",
        actions=nav_actions_settings("About"),
    )

def release_download_ref(commit_payload: Any) -> Optional[str]:
    """Commit SHA to download, taken only from a GitHub commits API payload.

    ``target_commitish`` on a release is the branch the tag was cut from, and
    that branch keeps accepting commits after the release. It is never a
    download ref.
    """
    if not isinstance(commit_payload, dict):
        return None
    return update_sync.normalize_commit_sha(commit_payload.get("sha"))


async def _fetch_release_commit_sha(
    session: aiohttp.ClientSession,
    tag_name: str,
) -> Optional[str]:
    """Resolve a published release tag to the commit it points at."""
    safe_tag = quote(str(tag_name).strip(), safe="")
    if not safe_tag:
        return None
    url = f"{GITHUB_API_BASE}/repos/{GITHUB_OWNER}/{GITHUB_REPO}/commits/{safe_tag}"
    async with session.get(url) as response:
        if response.status != 200:
            logger.warning(
                "Release tag %s did not resolve to a commit (%s)",
                tag_name,
                response.status,
            )
            await response.read()
            return None
        try:
            payload = await response.json(content_type=None)
        except (aiohttp.ContentTypeError, ValueError) as exc:
            logger.warning("Release tag %s commit response was not JSON: %s", tag_name, exc)
            return None
    sha = release_download_ref(payload)
    if sha is None:
        logger.warning("Release tag %s did not resolve to a commit SHA", tag_name)
    return sha


def _compare_versions(current_v_str: str, new_v_str: str) -> bool:
    """
    Compares two version strings using packaging.version.
    Returns True if new_v_str is greater than current_v_str, False otherwise.
    Handles potential errors during parsing.
    """
    try:
        # packaging.version.parse can handle various version formats like 1.0.0, 1.0.1-beta, etc.
        return parse_version(new_v_str) > parse_version(current_v_str)
    except Exception as e: # More specific: packaging.version.InvalidVersion
        logger.error(f"Error comparing versions '{current_v_str}' and '{new_v_str}': {e}", exc_info=True)
        return False

async def fetch_latest_update_info_from_github(*, force_refresh: bool = False):
    """
    Fetches the latest update information from GitHub releases API asynchronously.
    
    Returns:
        dict: A dictionary with 'latest_version', 'tag_name', 'commit_sha',
              'release_notes', and 'release_url', or None if data is not found,
              the release tag does not resolve to a commit, or an error occurs.
              ``commit_sha`` is the snapshot file sync downloads. The release
              ``target_commitish`` branch is ignored.
    """
    global _github_release_cache, _last_fetch_error

    if not force_refresh:
        now = time.monotonic()
        with _github_release_cache_lock:
            if _github_release_cache is not None:
                cached_at, cached_value = _github_release_cache
                if now - cached_at < _GITHUB_RELEASE_CACHE_TTL_SEC:
                    if cached_value is None:
                        return None
                    return copy.deepcopy(cached_value)

    api_url = f"{GITHUB_API_BASE}/repos/{GITHUB_OWNER}/{GITHUB_REPO}/releases/latest"

    cached_fallback: Optional[Dict[str, Any]] = None
    with _github_release_cache_lock:
        if _github_release_cache is not None:
            _, cached_value = _github_release_cache
            if cached_value is not None:
                cached_fallback = copy.deepcopy(cached_value)

    result: Optional[Dict[str, Any]] = None
    _last_fetch_error = None
    try:
        # Set a reasonable timeout to prevent hanging
        timeout = aiohttp.ClientTimeout(total=15.0)
        async with aiohttp.ClientSession(timeout=timeout) as session:
            pending: Optional[Dict[str, Any]] = None
            async with session.get(api_url) as response:
                if response.status == 200:
                    data = await response.json()
                    
                    # Extract version from tag_name (remove 'v' prefix if present)
                    tag_name = data.get("tag_name", "")
                    latest_version = tag_name.lstrip("v")
                    release_notes = data.get("body", "")
                    release_page_url = data.get("html_url", "")

                    if latest_version and tag_name:
                        pending = {
                            "latest_version": latest_version,
                            "tag_name": tag_name,
                            "release_notes": release_notes,
                            "release_url": release_page_url,
                            "published_at": data.get("published_at") or "",
                        }
                    else:
                        pending = None
                        logger.warning(f"No valid version found in GitHub release data. Tag name: {tag_name}")
                        _last_fetch_error = (
                            "The latest release on GitHub has no version number.",
                            f"{api_url}: tag_name={tag_name!r}",
                        )

                elif response.status == 404:
                    logger.warning(f"GitHub repository '{GITHUB_OWNER}/{GITHUB_REPO}' not found or has no releases")
                    _last_fetch_error = (
                        "GitHub didn't return a release for Mycelian.",
                        f"{api_url}: HTTP 404",
                    )
                else:
                    body = await response.text()
                    logger.error(f"GitHub API request failed with status {response.status}: {body}")
                    limited = response.status in (403, 429)
                    _last_fetch_error = (
                        "GitHub is limiting requests right now." if limited
                        else f"GitHub returned an error (HTTP {response.status}).",
                        f"{api_url}: HTTP {response.status}: {body[:300]}",
                    )

            if pending is not None:
                commit_sha = await _fetch_release_commit_sha(session, pending["tag_name"])
                if commit_sha:
                    pending["commit_sha"] = commit_sha
                    logger.info(
                        "Successfully fetched update info from GitHub: version %s at %s",
                        pending["latest_version"],
                        commit_sha,
                    )
                    result = pending
                else:
                    logger.warning(
                        "Not offering update %s because tag %s did not resolve to a commit",
                        pending["latest_version"],
                        pending["tag_name"],
                    )
                    _last_fetch_error = (
                        f"Mycelian {pending['latest_version']} is on GitHub but can't be installed automatically.",
                        f"Release tag {pending['tag_name']} did not resolve to a commit.",
                    )
                    
    except (asyncio.TimeoutError, aiohttp.ServerTimeoutError) as e:
        logger.warning(
            "Timed out fetching update info from GitHub after 15s: %s", e
        )
        if cached_fallback is not None:
            return cached_fallback
        _last_fetch_error = ("GitHub didn't answer in time.", f"{api_url}: timed out after 15 s")
    except aiohttp.ClientError as e:
        logger.error(f"Network error while fetching update info from GitHub: {e}", exc_info=True)
        _last_fetch_error = ("Mycelian couldn't reach GitHub.", f"{api_url}: {type(e).__name__}: {e}")
    except asyncio.CancelledError:
        # CancelledError is a BaseException, so it needs its own clause. A real cancel of
        # this task (app shutdown) must still propagate; a stray one from aiohttp is handled.
        task = asyncio.current_task()
        if task is not None and task.cancelling():
            raise
        logger.warning("GitHub update check cancelled or timed out")
        if cached_fallback is not None:
            return cached_fallback
        _last_fetch_error = ("The update check was interrupted.", f"{api_url}: cancelled")
    except Exception as e:
        logger.error(f"Unexpected error fetching update info from GitHub: {e}", exc_info=True)
        _last_fetch_error = ("Something went wrong reading the release from GitHub.",
                             f"{api_url}: {type(e).__name__}: {e}")
    finally:
        with _github_release_cache_lock:
            if result is not None:
                _github_release_cache = (time.monotonic(), result)
            elif cached_fallback is None:
                _github_release_cache = (time.monotonic(), None)

    if result is None:
        return None
    return copy.deepcopy(result)

def _release_version(tag_name: Any) -> Optional[str]:
    text = str(tag_name or "").strip().lstrip("vV")
    try:
        parse_version(text)
    except Exception:
        return None
    return text or None


async def fetch_release_history() -> list:
    """Published releases this updater can install, newest first.

    Drafts, pre-releases, unparseable tags and anything older than
    ``MIN_DOWNGRADE_VERSION`` are left out. Commit SHAs are not resolved here;
    ``resolve_release_commit`` does that for the one release the user picks.
    Raises ``aiohttp.ClientError``/``RuntimeError`` when GitHub can't be read.
    """
    floor = parse_version(MIN_DOWNGRADE_VERSION)
    releases: list = []
    timeout = aiohttp.ClientTimeout(total=20.0)
    async with aiohttp.ClientSession(timeout=timeout) as session:
        for page in range(1, _RELEASE_HISTORY_PAGES + 1):
            url = (
                f"{GITHUB_API_BASE}/repos/{GITHUB_OWNER}/{GITHUB_REPO}/releases"
                f"?per_page=100&page={page}"
            )
            async with session.get(url) as response:
                if response.status != 200:
                    body = (await response.text())[:300]
                    raise RuntimeError(f"GitHub returned HTTP {response.status}: {body}")
                data = await response.json(content_type=None)
            if not isinstance(data, list) or not data:
                break
            for item in data:
                if not isinstance(item, dict) or item.get("draft") or item.get("prerelease"):
                    continue
                version = _release_version(item.get("tag_name"))
                if version is None or parse_version(version) < floor:
                    continue
                releases.append(
                    {
                        "latest_version": version,
                        "tag_name": str(item.get("tag_name")),
                        "release_notes": item.get("body") or "",
                        "release_url": item.get("html_url") or "",
                        "published_at": item.get("published_at") or "",
                    }
                )
            if len(data) < 100:
                break
    releases.sort(key=lambda r: parse_version(r["latest_version"]), reverse=True)
    return releases


def downgrade_choices(current_app_version: str, releases: list) -> list:
    """Releases older than the running version, newest first."""
    try:
        current = parse_version(str(current_app_version))
    except Exception:
        return []
    return [r for r in releases if parse_version(r["latest_version"]) < current]


async def resolve_release_commit(tag_name: str) -> Optional[str]:
    """The commit a release tag points at, or None when GitHub can't resolve it."""
    timeout = aiohttp.ClientTimeout(total=15.0)
    async with aiohttp.ClientSession(timeout=timeout) as session:
        return await _fetch_release_commit_sha(session, tag_name)


async def check_for_updates(current_app_version: str, *, force_refresh: bool = False):
    """
    Checks if a newer version of the application is available on GitHub.

    Args:
        current_app_version (str): The current version of the running application.

    Returns:
        dict: Release info when a newer version is available, otherwise None.
              File sync downloads ``commit_sha`` and does not download an installer.
    """
    logger.info(f"Checking for updates on GitHub. Current application version: {current_app_version}")
    update_info = await fetch_latest_update_info_from_github(force_refresh=force_refresh)

    if update_info:
        if update_sync.normalize_commit_sha(update_info.get("commit_sha")) is None:
            logger.warning("Latest release has no commit snapshot; not offering an update")
            return None
        latest_version = update_info.get("latest_version")
        # Ensure latest_version is not None or empty before comparison
        if latest_version and _compare_versions(current_app_version, latest_version):
            logger.info(f"A new version '{latest_version}' is available (current: '{current_app_version}').")
            return update_info
        else:
            if latest_version:
                logger.info(f"Current version '{current_app_version}' is up to date. Latest available: '{latest_version}'.")

    return None

def finish_update_and_exit(helper_pid: int) -> threading.Thread:
    """Shut Mycelian down completely (the helper stays alive to replace files and relaunch).

    Runs on its own thread: this is called on the UI loop, and the shutdown takes seconds.
    The helper waits for this process to end, however long the last saves take.
    """
    if not isinstance(helper_pid, int) or helper_pid <= 0:
        raise update_sync.UpdateSyncError("The update helper did not start.")
    from .shutdown import protect_child_process_trees

    protect_child_process_trees([helper_pid])
    thread = threading.Thread(target=_shut_down_and_exit, name="mycelian-update-restart", daemon=True)
    thread.start()
    return thread


def _shut_down_and_exit() -> None:
    try:
        from .shutdown import shutdown_application

        shutdown_application(reason=UPDATE_RESTART_REASON)
    except Exception as e:
        logger.error("Shutdown before the update failed; exiting anyway: %s", e, exc_info=True)
    _force_application_exit()


def _force_application_exit():
    """
    Force immediate application exit with proper cleanup for NiceGUI/pywebview apps.

    Waits for a shutdown that another thread is still running, so its saves aren't cut off.
    """
    try:
        try:
            from .shutdown import wait_for_running_shutdown

            wait_for_running_shutdown()
        except Exception as e:
            logger.debug(f"Could not wait for the running shutdown: {e}")

        try:
            # Let a relaunch (update helper, user) start at once instead of
            # finding this exiting copy still holding the single-instance lock.
            from .single_instance import release as _release_single_instance

            _release_single_instance()
        except Exception as e:
            logger.debug(f"Could not release single-instance lock: {e}")

        try:
            from .shutdown import reap_child_process_trees

            reap_child_process_trees(exiting=False)
        except Exception as e:
            logger.debug(f"Could not reap child processes: {e}")

        # Special handling for NiceGUI with pywebview
        try:
            # Try to get NiceGUI app instance and close it properly
            from nicegui import app
            if hasattr(app, 'native') and hasattr(app.native, 'main_window'):
                # Close the native window if it exists
                if app.native.main_window:
                    app.native.main_window.destroy()
                    logger.info("Closed NiceGUI native window")
        except Exception as e:
            logger.debug(f"Could not close NiceGUI window: {e}")
        
        # Try to stop pywebview windows
        try:
            import webview

            # Get all active windows and close them
            for window in webview.windows:
                if hasattr(window, 'destroy'):
                    window.destroy()
                    logger.info("Closed pywebview window")
        except Exception as e:
            logger.debug(f"Could not close pywebview windows: {e}")
        
        # Try to cleanup asyncio event loop if it exists
        try:
            loop = asyncio.get_event_loop()
            if loop.is_running():
                # Schedule the exit in the event loop
                loop.call_soon_threadsafe(lambda: loop.stop())
                # Give it a moment to stop
                import time
                time.sleep(0.5)
        except RuntimeError:
            pass  # No event loop running
        
        # Clean up any remaining NiceGUI resources
        try:
            from nicegui import app
            if hasattr(app, 'shutdown'):
                app.shutdown()
                logger.info("Executed NiceGUI app shutdown")
        except Exception as e:
            logger.debug(f"Could not shutdown NiceGUI app: {e}")

        try:
            from .shutdown import reap_child_process_trees

            reap_child_process_trees()
        except Exception as e:
            logger.debug(f"Could not reap child processes: {e}")

        # Force immediate exit
        logger.info("Forcing application exit")
        os._exit(0)
        
    except Exception as e:
        logger.error(f"Error during application exit: {e}")
        try:
            from .shutdown import reap_child_process_trees

            reap_child_process_trees()
        except Exception:
            pass
        # Fallback to hard exit
        os._exit(1) 


# -----------------------------
# Enhanced utilities for UpdateManager
# -----------------------------

def _format_speed(bytes_per_second: float) -> str:
    try:
        if bytes_per_second <= 0:
            return "0 B/s"
        units = ["B/s", "KB/s", "MB/s", "GB/s"]
        index = 0
        value = float(bytes_per_second)
        while value >= 1024.0 and index < len(units) - 1:
            value /= 1024.0
            index += 1
        if index <= 1:
            return f"{value:.0f} {units[index]}"
        return f"{value:.2f} {units[index]}"
    except Exception:
        return "N/A"


# -----------------------------
# Update Manager (central coordinator)
# -----------------------------

# First automatic check: settle after UI is up, then a short pause before hitting GitHub.
STARTUP_SETTLE_SECONDS = 10.0
PRE_CHECK_DELAY_SECONDS = 3.0
# Start periodic timer scheduling shortly after on_ui_ready (reads settings from state).
PERIODIC_SCHEDULE_DELAY_SECONDS = 3.0
# After an automatic check that failed (no internet yet, GitHub busy) or couldn't start,
# try again this soon instead of waiting for the next scheduled one.
CHECK_RETRY_SECONDS = 300.0
CHECK_NOT_READY_RETRY_SECONDS = 15.0
# A check that has not answered by then is reported as timed out (the worker's own
# HTTP timeouts normally end it sooner).
CHECK_TIMEOUT_SECONDS = 30.0


def _system_is_shutting_down() -> bool:
    """True while Windows is ending the session, when a file swap could be cut off half way."""
    if sys.platform != "win32":
        return False
    try:
        import ctypes

        return bool(ctypes.windll.user32.GetSystemMetrics(0x2000))  # SM_SHUTTINGDOWN
    except Exception:
        return False


def refresh_after_live_update() -> None:
    """Make the running app use the files an update just replaced.

    Overlays need nothing here: they watch their own files and reload (overlay_sync).
    """
    from . import dataobjects, forced_settings, release_info

    def templates() -> None:
        forced_settings.apply_pending()
        from . import web_engine
        from .template_config_parser import get_shared_parser

        get_shared_parser().invalidate_cache()
        engine = getattr(web_engine, "web_engine_instance", None)
        if engine is not None:
            engine.invalidate_all_template_configs_cache()

    def source_controls() -> None:
        from .uiwindows.sourcecontrols import mark_source_controls_dirty

        mark_source_controls_dirty()

    def help_pages() -> None:
        from .help_system.help_render import clear_caches

        clear_caches()

    def version() -> None:
        release_info.reload_from_disk()
        dataobjects.state_manager.refresh_release_info()

    for step in (version, templates, source_controls, help_pages):
        try:
            step()
        except Exception as e:
            logger.error("Refreshing %s after an update failed: %s", step.__name__, e, exc_info=True)


def _connected_client():
    """Return a NiceGUI client that can actually show a dialog, or None.

    While Mycelian is minimised to the tray the webview sits on a blank page, so there
    is no client and anything that builds UI elements has to be deferred.
    """
    try:
        from nicegui import Client

        from .side_window import is_side_client

        for client in list(Client.instances.values()):
            if getattr(client, "is_deleted", False) or is_side_client(client):
                continue
            if getattr(client, "has_socket_connection", False):
                return client
    except Exception as e:
        logger.debug("UpdateManager: could not resolve a connected client: %s", e)
    return None


class UpdateManager:
    """
    Centralized manager for update checks, UI prompts, and installation flow.
    """

    def __init__(self) -> None:
        self._initial_timer = None
        self._periodic_timer = None
        self._periodic_schedule_timer = None
        self._check_running = False
        self._dialog_open = False
        # Set when the user declines an update, however the offer was opened. Nothing asks
        # again until Mycelian restarts; Settings → About still works.
        self._session_suppressed = False
        self._ui_ready_scheduled = False
        self._automatic_check_timer = None  # the startup check, or a retry
        # Downloaded, and installed when Mycelian closes (update_sync.StagedUpdate).
        self.staged_update: Optional[update_sync.StagedUpdate] = None
        self._pending_prompt: Optional[Dict[str, Any]] = None
        # Last check outcome, for the About tab: None (not checked this session),
        # "up_to_date", "available" or "error".
        self.last_check_result: Optional[str] = None
        self.last_check_at: Optional[float] = None
        self.last_check_error: str = ""
        self.available_update: Optional[Dict[str, Any]] = None

    @property
    def is_checking(self) -> bool:
        return self._check_running

    def show_available_update(self) -> bool:
        """Re-open the prompt for an update found by an earlier check. False if none."""
        if self._dialog_is_open():
            return False
        if self.staged_update is not None:
            return self._show_staged_window()
        if not self.available_update:
            return False
        self._show_update_modal(self.available_update, manual=True)
        return True

    def _record_check(self, result: str, update_info: Optional[Dict[str, Any]] = None, error: str = "") -> None:
        import time

        self.last_check_result = result
        self.last_check_at = time.time()
        self.last_check_error = error
        self.available_update = update_info if result == "available" else None

    def _dialog_is_open(self) -> bool:
        """Treat a missing/tray-unloaded client as the dialog no longer being open."""
        if not self._dialog_open:
            return False
        if _connected_client() is None:
            self._dialog_open = False
            return False
        return True

    # ---------------- Scheduling ----------------
    def on_ui_ready(self) -> None:
        """Schedule initial and periodic checks once the server is up.

        Every timer here uses ``app_schedule``. Client-bound timers die with the
        NiceGUI websocket, which is exactly what happens when the app is minimised to
        the tray, and update checks have to keep running there.
        """
        if self._ui_ready_scheduled:
            logger.debug("UpdateManager.on_ui_ready already scheduled; skipping")
            return
        self._ui_ready_scheduled = True
        self.report_last_apply_result()

        try:
            def _after_settle_schedule_pre_check() -> None:
                self._schedule_automatic_check(PRE_CHECK_DELAY_SECONDS)

            self._initial_timer = app_schedule(
                STARTUP_SETTLE_SECONDS,
                _after_settle_schedule_pre_check,
                once=True,
            )
            if self._periodic_schedule_timer is None:
                self._periodic_schedule_timer = app_schedule(
                    PERIODIC_SCHEDULE_DELAY_SECONDS,
                    self.reschedule_periodic_timer,
                    once=True,
                )
        except Exception as e:
            logger.error(f"UpdateManager.on_ui_ready error: {e}", exc_info=True)
            self._ui_ready_scheduled = False

    def report_last_apply_result(self) -> None:
        """Say whether the update applied while Mycelian was closed went in."""
        try:
            outcome = update_sync.take_update_result()
        except Exception as e:
            logger.debug("UpdateManager: could not read the last update result: %s", e)
            return
        if outcome is None:
            return
        applied, message = outcome
        if applied:
            try:
                from . import dataobjects

                version = dataobjects.state_manager.get_app_settings().version
            except Exception:
                version = ""
            notify(
                f"Mycelian is now on version {version}." if version else "The update was installed.",
                type="success",
                source="updates",
                title="Update installed",
            )
            return
        _notify_update_failed(
            "Mycelian couldn't replace its files, so the previous version was restored.",
            message,
        )

    def _automatic_checks_allowed(self) -> bool:
        """The switch in App Settings is on and the user hasn't answered an update already."""
        if self._session_suppressed or self.staged_update is not None:
            return False
        from . import dataobjects

        return bool(getattr(dataobjects.state_manager.get_app_settings(), "auto_update", False))

    def _schedule_automatic_check(self, delay: float) -> None:
        """One automatic check after ``delay``, replacing one that is still waiting."""
        if self._automatic_check_timer is not None:
            try:
                self._automatic_check_timer.cancel()
            except Exception:
                pass

        def run() -> None:
            self._automatic_check_timer = None
            self._automatic_check()

        self._automatic_check_timer = app_schedule(delay, run, once=True)

    def _automatic_check(self) -> None:
        """The startup, scheduled and retried checks. Each reads the switch when it runs."""
        self.trigger_check_and_prompt()

    def settings_changed(self) -> None:
        """The automatic-check switch or interval was saved in App Settings."""
        self.reschedule_periodic_timer()
        try:
            if self.last_check_at is None and self._automatic_checks_allowed():
                # Just switched on, so the check at startup was skipped.
                self._schedule_automatic_check(PRE_CHECK_DELAY_SECONDS)
        except Exception as e:
            logger.error(f"UpdateManager.settings_changed failed: {e}", exc_info=True)

    def reschedule_periodic_timer(self) -> None:
        """(Re)start the scheduled checks, or stop them when they are off or declined."""
        try:
            from nicegui import app

            from . import dataobjects

            settings = dataobjects.state_manager.get_app_settings()
            if not self._automatic_checks_allowed():
                logger.info("UpdateManager: automatic checks are off or declined; stopping them")
                self._cancel_periodic()
                return

            interval_minutes = max(5, min(120, int(getattr(settings, "update_check_interval_minutes", 30))))
            interval_seconds = float(interval_minutes) * 60.0

            if self._periodic_timer:
                try:
                    self._periodic_timer.cancel()
                except Exception:
                    pass
                self._periodic_timer = None

            self._periodic_timer = app_schedule(interval_seconds, self._automatic_check)
            setattr(app, "update_check_timer", self._periodic_timer)
            logger.info(f"UpdateManager: scheduled periodic checks every {interval_minutes} minutes")
        except Exception as e:
            logger.error(f"UpdateManager.reschedule_periodic_timer failed: {e}", exc_info=True)

    # ---------------- Public triggers ----------------
    def trigger_manual_check(self) -> None:
        """Manual check initiated by user via settings button."""
        self.trigger_check_and_prompt(manual=True)

    def trigger_check_and_prompt(self, manual: bool = False) -> None:
        logger.info("UpdateManager: update check requested (manual=%s)", manual)
        if self._check_running:
            logger.info("UpdateManager: check already running; skipping")
            if manual:
                notify(
                    "Mycelian is already checking GitHub. The result will appear here shortly.",
                    type="info",
                    source="updates",
                    title="Already checking for updates",
                    dedupe_key="updates:check_running",
                )
            return
        if self._dialog_is_open():
            logger.info("UpdateManager: update dialog already open; skipping")
            if manual:
                notify(
                    "Close the update window that's already open, then try again.",
                    type="info",
                    source="updates",
                    title="An update window is already open",
                    dedupe_key="updates:dialog_open",
                )
            return
        work = None
        try:
            from nicegui import ui

            from . import database_manager, dataobjects

            if not database_manager.database_manager._initialized:
                logger.warning("UpdateManager: database not initialized; skipping check")
                if manual:
                    _notify_check_not_ready()
                else:
                    self._schedule_automatic_check(CHECK_NOT_READY_RETRY_SECONDS)
                return

            settings = dataobjects.state_manager.get_app_settings()
            if not manual and not self._automatic_checks_allowed():
                logger.info("UpdateManager: automatic checks are off or declined; skipping")
                return

            current_app_version = settings.version
            if not current_app_version:
                logger.warning("UpdateManager: unknown current version; skipping check")
                if manual:
                    _notify_check_not_ready()
                return

            self._check_running = True

            if manual:
                work = notify_progress("Checking for updates", source="updates")

            result_holder: Dict[str, Any] = {"completed": False, "update_info": None, "error": None}

            def worker():
                try:
                    result_holder["update_info"] = asyncio.run(
                        check_for_updates(
                            current_app_version, force_refresh=manual
                        )
                    )
                    if result_holder["update_info"] is None:
                        failure = last_update_check_error()
                        if failure:
                            result_holder["error"] = failure
                except Exception as e:
                    logger.error(f"UpdateManager: error in async check: {e}", exc_info=True)
                    result_holder["error"] = (
                        "Something went wrong while checking.",
                        f"{type(e).__name__}: {e}",
                    )
                finally:
                    result_holder["completed"] = True

            import threading

            t = threading.Thread(target=worker, daemon=True)
            t.start()

            # NiceGUI timers ignore the callback's return value, so the poll timer
            # has to be cancelled explicitly. One timer, one finish path: an
            # earlier second "safety" timer could pause the poll after the worker
            # finished but before its result was read, leaving the check marked
            # as running forever (About tab stuck on "Checking for updates…").
            deadline = time.monotonic() + CHECK_TIMEOUT_SECONDS
            poll_state: Dict[str, Any] = {"timer": None, "finished": False}

            def finish() -> None:
                poll_state["finished"] = True
                self._check_running = False
                timer = poll_state.get("timer")
                poll_state["timer"] = None
                if timer is not None:
                    try:
                        timer.cancel()
                    except Exception as e:
                        logger.debug(f"UpdateManager: error stopping check timer: {e}")

            def poll_result():
                if poll_state["finished"]:
                    return
                try:
                    if not result_holder["completed"]:
                        if time.monotonic() < deadline:
                            return
                        logger.warning("UpdateManager: update check timed out")
                        self._record_check("error", error="The update check timed out")
                        if manual:
                            work.done(
                                "The update check timed out",
                                f"GitHub didn't answer within {CHECK_TIMEOUT_SECONDS:.0f} seconds.",
                                type="warning",
                                hint="Check your internet connection, then try again from Settings → About.",
                                actions=nav_actions_settings("About"),
                            )
                        else:
                            self._schedule_automatic_check(CHECK_RETRY_SECONDS)
                        return

                    if result_holder["error"]:
                        message, details = result_holder["error"]
                        self._record_check("error", error=message)
                        if manual:
                            work.fail(
                                "Couldn't check for updates",
                                message,
                                hint="Check your internet connection and try again from Settings → About in a few minutes.",
                                details=details,
                                actions=nav_actions_settings("About"),
                            )
                        else:
                            self._schedule_automatic_check(CHECK_RETRY_SECONDS)
                        return

                    update_info = result_holder["update_info"]
                    self._record_check("available" if update_info else "up_to_date", update_info)
                    # Asked again here: the switch may have been turned off, or the update
                    # declined, while GitHub was answering.
                    if update_info and (manual or self._automatic_checks_allowed()):
                        if manual:
                            work.close()  # the update window takes over
                        self._show_update_modal(update_info, manual=manual)
                    elif manual:
                        work.done("You're up to date", f"Mycelian {current_app_version} is the latest version.")
                except Exception as e:
                    logger.error(f"UpdateManager: poll_result error: {e}", exc_info=True)
                    if manual and work is not None:
                        try:
                            work.fail("Couldn't check for updates", "Something went wrong while checking.",
                                      hint="Try again from Settings → About.", details=f"{type(e).__name__}: {e}")
                        except Exception:
                            pass
                finally:
                    if result_holder["completed"] or time.monotonic() >= deadline:
                        finish()

            poll_state["timer"] = app_schedule(0.2, poll_result)
        except Exception as e:
            logger.error(f"UpdateManager.trigger_check_and_prompt error: {e}", exc_info=True)
            if work is not None:
                work.fail("Couldn't check for updates", "Something went wrong while checking.",
                          hint="Try again from Settings → About.", details=f"{type(e).__name__}: {e}")
            self._check_running = False

    # ---------------- Modal and download flow ----------------
    def _show_update_modal(self, update_info: Dict[str, Any], *, manual: bool = False) -> None:
        """Prompt for an update, or fall back to a desktop notification.

        Checks now run on client-independent timers, so there may be no UI on screen
        when one finds a release. In that case the user gets an OS notification and the
        prompt is held until the window comes back.
        """
        client = _connected_client()
        if client is None:
            self._defer_update_prompt(update_info)
            return

        try:
            # app_schedule timers carry no client context, so enter one explicitly
            # before building elements.
            with client:
                self._build_update_modal(update_info, manual=manual)
        except Exception as e:
            logger.error(f"UpdateManager._show_update_modal error: {e}", exc_info=True)

    def _defer_update_prompt(self, update_info: Dict[str, Any]) -> None:
        """Hold an update prompt until a window is available, and notify the desktop."""
        version = update_info.get("latest_version", "?")
        waiting = self._pending_prompt
        self._pending_prompt = update_info  # the newest one, if another came out meanwhile
        if waiting is not None and waiting.get("latest_version") == version:
            return
        logger.info("UpdateManager: no UI on screen; deferring prompt for v%s", version)

        from .system_notify import notify_async

        notify_async(
            f"Mycelian {version} is available. Open Mycelian to update.",
            title="Update available",
        )
        try:
            from .tray_controller import set_tray_update_available

            set_tray_update_available(True)
        except Exception:
            pass

    def flush_pending_prompt(self) -> None:
        """Show a deferred update prompt now that the UI is back."""
        update_info = self._pending_prompt
        if update_info is None:
            return
        try:
            from .tray_controller import set_tray_update_available

            set_tray_update_available(False)
        except Exception:
            pass

        # The window has only just been told to reload, so poll for its socket rather
        # than assuming a client is already there.
        state: Dict[str, Any] = {"timer": None, "attempts": 0}
        max_attempts = 30

        def _stop() -> None:
            timer = state.get("timer")
            if timer is not None:
                try:
                    timer.cancel()
                except Exception:
                    pass
                state["timer"] = None

        def _show() -> None:
            state["attempts"] += 1
            client = _connected_client()
            if client is None:
                if state["attempts"] >= max_attempts:
                    logger.info("UpdateManager: gave up waiting for a UI to prompt on")
                    _stop()
                return
            _stop()
            if self._pending_prompt is None:
                return  # answered in another window meanwhile
            self._pending_prompt = None
            try:
                if not self._automatic_checks_allowed():
                    return
                with client:
                    self._build_update_modal(update_info, manual=False)
            except Exception as e:
                logger.error(f"UpdateManager.flush_pending_prompt error: {e}", exc_info=True)

        state["timer"] = app_schedule(1.0, _show)

    def _current_version(self) -> str:
        try:
            from . import dataobjects

            return str(dataobjects.state_manager.get_app_settings().version or "")
        except Exception:
            return ""

    def _new_dialog(self):
        from .uiwindows.update_dialog import UpdateDialog

        def dismissed() -> None:
            self._dialog_open = False

        dialog = UpdateDialog(on_dismiss=dismissed)
        self._dialog_open = True
        return dialog

    def _build_update_modal(self, update_info: Dict[str, Any], *, manual: bool = False) -> None:
        try:
            if self._dialog_open:
                logger.info("UpdateManager: update dialog already open; skipping")
                return
            dialog = self._new_dialog()
            self._pending_prompt = None

            def on_later() -> None:
                try:
                    self._decline_for_session()
                finally:
                    dialog.dismiss()

            dialog.show_offer(
                update_info,
                self._current_version(),
                on_update=lambda: self._begin_install(dialog, update_info),
                on_later=on_later,
                on_close_install=(
                    (lambda: self._begin_install(dialog, update_info, on_close=True))
                    if update_sync.can_install_on_close()
                    else None
                ),
            )
            dialog.open()
        except Exception as e:
            self._dialog_open = False
            logger.error(f"UpdateManager._show_update_modal error: {e}", exc_info=True)
            notify(
                f"Mycelian {update_info.get('latest_version') or 'update'} is available, but the update window couldn't open.",
                type="warning",
                source="updates",
                title="Update available",
                hint="Open Settings → About and click Check for updates to try again.",
                details=f"{type(e).__name__}: {e}",
                dedupe_key="updates:modal_failed",
                actions=nav_actions_settings("About"),
            )

    def _decline_for_session(self) -> None:
        """The user said no: no reminders until Mycelian is started again."""
        logger.info("UpdateManager: update declined; no reminders until the next start")
        self._session_suppressed = True
        self._pending_prompt = None
        self._cancel_periodic()
        if self._automatic_check_timer is not None:
            try:
                self._automatic_check_timer.cancel()
            except Exception:
                pass
            self._automatic_check_timer = None

    # ---------------- Update waiting for Mycelian to close ----------------
    def _show_staged_window(self) -> bool:
        client = _connected_client()
        if client is None:
            return False
        with client:
            dialog = self._new_dialog()
            self._draw_staged(dialog)
            dialog.open()
        return True

    def _draw_staged(self, dialog) -> None:
        staged = self.staged_update
        if staged is None:
            return
        dialog.show_ready_on_close(staged.version, on_restart=lambda: self._restart_with_staged(dialog))

    def _restart_with_staged(self, dialog) -> None:
        """Restart now for an update that was waiting for Mycelian to close."""
        staged, self.staged_update = self.staged_update, None
        if staged is None:
            dialog.dismiss()
            return
        dialog.show_progress(staged.version, downgrade=False, on_cancel=lambda: None, cancellable=False)
        release = dict(self.available_update or {}, latest_version=staged.version)
        self._start_sync_flow(dialog, release, cancel_event=threading.Event(), staged=staged)

    def install_staged_on_close(self, reason: str = "") -> None:
        """Called while Mycelian shuts down: hand a waiting update to the helper."""
        staged, self.staged_update = self.staged_update, None
        if staged is None:
            return
        if reason == UPDATE_RESTART_REASON:
            # The helper is already installing the version the user picked last.
            staged.discard()
            return
        if reason.startswith("signal_") or _system_is_shutting_down():
            # The computer may be turning off; a half-replaced install is worse than
            # being offered the update again.
            logger.info("UpdateManager: not installing %s while the system shuts down", staged.version)
            staged.discard()
            return
        from .shutdown import protect_child_process_trees

        try:
            pid = update_sync.install_with_helper(staged, {}, relaunch=False)
            protect_child_process_trees([pid])
            logger.info("UpdateManager: installing %s after closing (helper pid %s)", staged.version, pid)
        except Exception as e:
            logger.error("Could not install the update while closing: %s", e, exc_info=True)

    def show_older_versions(self) -> bool:
        """Open the older-versions window (Settings → About). False if a window is already open."""
        if self._dialog_is_open():
            return False
        current = self._current_version()
        try:
            dialog = self._new_dialog()
        except Exception as e:
            logger.error(f"UpdateManager.show_older_versions error: {e}", exc_info=True)
            self._dialog_open = False
            return False
        loading: Dict[str, Any] = {"done": False, "releases": None, "error": None, "timer": None, "cancelled": False}

        def cancel() -> None:
            loading["cancelled"] = True
            dialog.dismiss()

        dialog.show_loading("Older versions", "Loading releases from GitHub…", on_cancel=cancel)
        dialog.open()

        def worker() -> None:
            try:
                loading["releases"] = asyncio.run(fetch_release_history())
            except Exception as e:
                logger.warning("UpdateManager: could not list releases: %s", e)
                loading["error"] = f"{type(e).__name__}: {e}"
            finally:
                loading["done"] = True

        def poll() -> None:
            if not loading["done"]:
                return
            timer = loading["timer"]
            if timer is not None:
                timer.cancel()
                loading["timer"] = None
            if loading["cancelled"] or dialog.is_gone:
                return
            try:
                with dialog.client:
                    if loading["error"]:
                        dialog.show_message(
                            "Couldn't load older versions",
                            "GitHub didn't answer. Check your internet connection and try again.",
                            kind="is-error",
                            art="cloud_off",
                        )
                        return
                    dialog.show_picker(
                        current,
                        downgrade_choices(current, loading["releases"] or []),
                        on_install=lambda release: self._begin_install(dialog, release, downgrade=True),
                        on_cancel=dialog.dismiss,
                    )
            except Exception as e:
                logger.error(f"UpdateManager: older versions window error: {e}", exc_info=True)

        threading.Thread(target=worker, daemon=True).start()
        loading["timer"] = app_schedule(0.2, poll)
        return True

    def _begin_install(
        self, dialog, release: Dict[str, Any], *, downgrade: bool = False, on_close: bool = False
    ) -> None:
        """Switch the window to progress and start downloading ``release``."""
        release_url = str(release.get("release_url") or "")
        try:
            if not update_sync.can_apply_updates():
                notify(
                    "This copy of Mycelian runs from source code, so it can't update itself.",
                    type="warning",
                    source="updates",
                    title="Updates need the installed app",
                    hint="Install the packaged build from the release page, or update your checkout with git.",
                    actions=[{"kind": "copy", "text": release_url, "label": "Copy release link"}]
                    if release_url else None,
                )
                return
            if not update_sync.normalize_commit_sha(release.get("commit_sha")) and not release.get("tag_name"):
                notify(
                    "This release can't be installed automatically.",
                    type="warning",
                    source="updates",
                    title="Can't install this update",
                    hint="Download it from the release page on GitHub instead.",
                    actions=[{"kind": "copy", "text": release_url, "label": "Copy release link"}]
                    if release_url else None,
                )
                return
            cancel_event = threading.Event()

            def cancel() -> None:
                cancel_event.set()
                if not downgrade:
                    self._decline_for_session()
                try:
                    dialog.sub_label.set_text("Cancelling…")
                except Exception:
                    pass

            dialog.show_progress(
                str(release.get("latest_version") or "?"), downgrade=downgrade, on_cancel=cancel
            )
            self._start_sync_flow(dialog, release, cancel_event=cancel_event, downgrade=downgrade, on_close=on_close)
        except Exception as e:
            logger.error(f"Error starting update: {e}", exc_info=True)
            notify(
                "The update couldn't start. Mycelian is unchanged.",
                type="error",
                source="updates",
                title="Couldn't start the update",
                hint="Close the update window and try again from Settings → About.",
                details=f"{type(e).__name__}: {e}",
            )

    def _start_sync_flow(
        self,
        dialog,
        release: Dict[str, Any],
        *,
        cancel_event: threading.Event,
        downgrade: bool = False,
        on_close: bool = False,
        staged: Optional[update_sync.StagedUpdate] = None,
    ) -> None:
        """Download ``release`` (unless it is already ``staged``) and install it.

        An update that touches no code is installed right away and Mycelian keeps running.
        Otherwise it restarts, or with ``on_close`` waits until the user closes it.
        """
        try:
            version = str(release.get("latest_version") or "")
            download_state: Dict[str, Any] = {
                "status": "working",
                "error": None,
                "helper_pid": None,
                "done": False,
            }
            update_sync._report(
                download_state,
                "merging" if staged is not None else "listing",
                0.0,
                0.0,
                "" if staged is not None else f"Finding Mycelian {version} on GitHub...",
            )

            def download() -> Optional[update_sync.StagedUpdate]:
                commit_sha = update_sync.normalize_commit_sha(release.get("commit_sha"))
                if commit_sha is None:
                    commit_sha = asyncio.run(resolve_release_commit(str(release.get("tag_name") or "")))
                    if commit_sha is None:
                        raise update_sync.UpdateSyncError(
                            f"GitHub couldn't find the files for Mycelian {version}."
                        )
                return asyncio.run(
                    update_sync.stage_release(
                        commit_sha=commit_sha,
                        owner=GITHUB_OWNER,
                        repo=GITHUB_REPO,
                        state=download_state,
                        cancel_event=cancel_event,
                        expected_version=version or None,
                    )
                )

            def install(ready: update_sync.StagedUpdate) -> str:
                if ready.live:
                    try:
                        update_sync.install_live(ready, download_state)
                        refresh_after_live_update()
                        return "live"
                    except update_sync.UpdateSyncError as e:
                        # A file is in use, for example. The helper can do it after closing.
                        logger.warning("Updating without a restart failed: %s", e)
                if on_close:
                    self.staged_update = ready
                    return "staged"
                download_state["helper_pid"] = update_sync.install_with_helper(
                    ready, download_state, cancel_event
                )
                return "ready"

            def worker():
                try:
                    ready = staged if staged is not None else download()
                    if ready is not None:
                        download_state["status"] = install(ready)
                    elif cancel_event.is_set():
                        download_state["status"] = "cancelled"
                        download_state["error"] = "Update cancelled."
                    else:
                        download_state["status"] = "current"
                except update_sync.UpdateCancelled as exc:
                    download_state["status"] = "cancelled"
                    download_state["error"] = str(exc)
                except Exception as e:
                    logger.error(f"UpdateManager sync worker error: {e}", exc_info=True)
                    download_state["status"] = "failed"
                    download_state["error"] = str(e) or type(e).__name__
                finally:
                    download_state["done"] = True

            poll_holder: Dict[str, Any] = {"timer": None}

            def _stop_poll() -> None:
                timer = poll_holder.get("timer")
                if timer is None:
                    return
                poll_holder["timer"] = None
                # deactivate() only pauses a NiceGUI timer; cancel() ends its loop.
                try:
                    timer.cancel()
                except Exception:
                    pass

            def retry() -> None:
                self._begin_install(dialog, release, downgrade=downgrade, on_close=on_close)

            def fail(message: str) -> None:
                if dialog.is_gone:
                    self._dialog_open = False
                    _notify_update_failed(
                        "Something went wrong while downloading the update.", message
                    )
                    return
                with dialog.client:
                    dialog.show_failed(
                        download_state, message, self._current_version(), on_retry=retry, details=message
                    )

            def poll_update():
                try:
                    if not download_state["done"]:
                        if _connected_client() is None or dialog.is_gone:
                            return
                        dialog.render_progress(download_state)
                        return

                    _stop_poll()
                    status = download_state["status"]
                    if status == "failed":
                        fail(str(download_state.get("error") or "Unknown error"))
                        return
                    if status in ("live", "staged"):
                        if status == "live":
                            if not downgrade:
                                self._record_check("up_to_date")
                            self._recheck_streamdeck_plugin()
                        else:
                            self._cancel_periodic()
                        if dialog.is_gone:
                            self._dialog_open = False
                            if status == "live":
                                notify(
                                    f"Mycelian is now on version {version}. No restart was needed.",
                                    type="success",
                                    source="updates",
                                    title="Update installed",
                                )
                            return
                        with dialog.client:
                            if status == "live":
                                dialog.show_updated_live(version)
                            else:
                                self._draw_staged(dialog)
                        return
                    if status in ("cancelled", "current"):
                        if dialog.is_gone:
                            self._dialog_open = False
                            return
                        with dialog.client:
                            if status == "cancelled":
                                dialog.show_message(
                                    "Update cancelled", "Nothing was changed.", art="block"
                                )
                            else:
                                dialog.show_message(
                                    f"Already on {version}" if downgrade else "Already up to date",
                                    "Your installed files already match this release.",
                                    kind="is-ok",
                                    art="check_circle",
                                )
                        return
                    if status != "ready":
                        return

                    if not dialog.is_gone:
                        dialog.render_progress(download_state)
                        dialog.show_restarting()

                    def launch():
                        try:
                            finish_update_and_exit(download_state.get("helper_pid"))
                            self._dialog_open = False
                        except Exception as e:
                            logger.error(f"Error restarting after update: {e}", exc_info=True)
                            message = f"The update downloaded, but Mycelian couldn't restart to apply it. {e}"
                            try:
                                fail(message)
                            except Exception:
                                self._dialog_open = False
                                _notify_update_failed(message, f"{type(e).__name__}: {e}")

                    app_schedule(0.6, launch, once=True)
                except Exception as e:
                    logger.error(f"UpdateManager.poll_update error: {e}")
                    if download_state["done"]:
                        _stop_poll()

            t = threading.Thread(target=worker, daemon=True)
            t.start()
            poll_holder["timer"] = app_schedule(0.2, poll_update)
        except Exception as e:
            logger.error(f"UpdateManager._start_sync_flow error: {e}", exc_info=True)

    @staticmethod
    def _recheck_streamdeck_plugin() -> None:
        """The update may have brought a newer Stream Deck plugin; the app checks at startup only."""
        try:
            from .streamdeck_plugin_utils import maybe_notify_streamdeck_plugin_outdated

            maybe_notify_streamdeck_plugin_outdated()
        except Exception as e:
            logger.debug("Stream Deck plugin check after an update failed: %s", e)

    def _cancel_periodic(self) -> None:
        if self._periodic_timer:
            try:
                self._periodic_timer.cancel()
            except Exception:
                pass
            self._periodic_timer = None


# Shared singleton instance
update_manager = UpdateManager()
