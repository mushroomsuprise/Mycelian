# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Unsaved edits across the app window, and the warning before quitting with them.

:func:`unsaved_areas` asks every place that can hold edits (Settings, Alerts, Source
Settings, Spore Studio, an open chatbot or connector editor) whether it has any. A
module that was never imported has no UI built, so it cannot hold edits and is not
imported just to ask.

While anything is unsaved, :func:`start_close_guard_sync` tells the native window
process to hold the close button / Cmd+Q, so :func:`request_quit` can ask first.
Closing to the tray never loses edits (the page stays loaded while hidden), so only
a real quit is guarded.
"""

from __future__ import annotations

import logging
import sys
from typing import Any, Callable, List, Optional

logger = logging.getLogger(__name__)

_SYNC_INTERVAL_SEC = 1.0
_guard_pushed: Optional[bool] = None
_sync_timer: Any = None
_prompt_open = False


def _loaded(name: str) -> Any:
    return sys.modules.get(f"modules.{name}")


def _editor_dirty(module_name: str) -> bool:
    module = _loaded(f"uiwindows.{module_name}")
    editor = getattr(module, "_active_editor", None) if module else None
    dialog = getattr(editor, "dialog", None)
    if dialog is None or getattr(dialog, "is_deleted", False) or not getattr(dialog, "value", False):
        return False
    dirty = getattr(editor, "_dirty", None)
    return bool(dirty()) if callable(dirty) else False


def _settings_area() -> Optional[str]:
    module = _loaded("uiwindows.settings")
    ui_obj = getattr(module, "settings_ui", None) if module else None
    if ui_obj is None or not ui_obj.has_unsaved_changes():
        return None
    name = ui_obj._first_dirty_tab_name()
    return f"Settings ({name})" if name else "Settings"


def _check(label: str, fn: Callable[[], bool]) -> Optional[str]:
    try:
        return label if fn() else None
    except Exception:
        logger.debug("unsaved check failed for %s", label, exc_info=True)
        return None


def unsaved_areas() -> List[str]:
    """Human names of the places with unsaved edits (empty when everything is saved)."""
    areas: List[Optional[str]] = []
    try:
        areas.append(_settings_area())
    except Exception:
        logger.debug("unsaved check failed for Settings", exc_info=True)
    alerts = _loaded("uiwindows.alertsettings")
    if alerts is not None:
        areas.append(_check("Alerts", alerts.alerts_have_unsaved_changes))
    sources = _loaded("uiwindows.customsources")
    if sources is not None:
        areas.append(_check("Source Settings", sources.source_settings_is_dirty))
    spore = _loaded("uiwindows.spore_studio.editor_view")
    if spore is not None:
        areas.append(_check("Spore Studio", spore.spore_studio_has_unsaved_changes))
    areas.append(_check("Chatbot editor", lambda: _editor_dirty("chatbot")))
    areas.append(_check("Connector editor", lambda: _editor_dirty("connectors")))
    return [a for a in areas if a]


# ----- native close guard -----------------------------------------------------


def sync_close_guard() -> bool:
    """Tell the window process whether to hold the close button. Returns the state."""
    global _guard_pushed
    wanted = bool(unsaved_areas())
    if wanted != _guard_pushed:
        try:
            from .tray_controller import push_window_method

            if push_window_method("mycelian_set_close_guard", wanted):
                _guard_pushed = wanted
        except Exception:
            logger.debug("close guard push failed", exc_info=True)
    return wanted


def reset_close_guard() -> None:
    """Forget what was pushed (a new native window starts with the guard off)."""
    global _guard_pushed
    _guard_pushed = None


def start_close_guard_sync() -> None:
    """Keep the window's close guard in step with unsaved edits (app-wide timer)."""
    global _sync_timer
    if _sync_timer is not None:
        return
    from .ui_timer import app_schedule

    _sync_timer = app_schedule(_SYNC_INTERVAL_SEC, sync_close_guard)


# ----- quitting -----------------------------------------------------------------


def request_quit(reason: str, *, quit_fn: Optional[Callable[[str], None]] = None) -> None:
    """Quit now, or first ask when there are unsaved edits."""
    from . import tray_controller

    do_quit = quit_fn or (lambda r: tray_controller.quit_application(reason=r))
    areas = unsaved_areas()
    if not areas:
        do_quit(reason)
        return
    if tray_controller.is_minimized():
        tray_controller.restore_from_tray(reason="unsaved_quit")
    if not _in_main_page(lambda: _show_quit_prompt(areas, reason, do_quit)):
        do_quit(reason)  # no page to ask on, so nothing visible can be lost


def _show_quit_prompt(areas: List[str], reason: str, do_quit: Callable[[str], None]) -> None:
    global _prompt_open
    if _prompt_open:
        return
    _prompt_open = True
    from .ui_dialog_layout import confirm_dialog

    def release() -> None:
        global _prompt_open
        _prompt_open = False

    def quit_now() -> None:
        release()
        do_quit(reason)

    where = ", ".join(areas)
    confirm_dialog(
        "Quit with unsaved changes?",
        f"You have unsaved changes in {where}. Quitting now throws them away.",
        on_confirm=quit_now,
        on_cancel=release,
        confirm="Quit without saving",
        cancel="Keep editing",
        danger=True,
        icon="logout",
    )


def _in_main_page(fn: Callable[[], None]) -> bool:
    """Run ``fn`` inside the app window's page on the UI loop. False when there is none."""
    try:
        from nicegui import Client

        from . import mainuiwindow
        from .ui_timer import run_on_ui_loop

        client = Client.instances.get(mainuiwindow._ui_client_id or "")
        if client is None or getattr(client, "is_deleted", False):
            return False

        def run() -> None:
            with client.layout:
                fn()

        run_on_ui_loop(run)
        return True
    except Exception:
        logger.debug("could not show the quit prompt", exc_info=True)
        return False
