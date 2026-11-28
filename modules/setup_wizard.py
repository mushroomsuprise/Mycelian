# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""First-run setup wizard: Twitch → OBS → an overlay in OBS → a test alert.

Shown once on a fresh install (``AppSettings.setup_complete``); installs that
already have Twitch set up are marked complete without being asked. It can be
reopened any time from the command palette ("Run the setup wizard").

Each step shows whether it is done (checked live) and a button that takes the user
there. Those buttons close the wizard so the page behind it can be used; a small
"Continue setup" chip in the header brings it back until setup is finished.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional

from nicegui import background_tasks, context, run, ui

from .ui_kit import esc

logger = logging.getLogger(__name__)

_state: Dict[str, Any] = {
    "overlay_found": None,  # None = not checked yet
    "test_sent": False,
    "chip": None,
    "dialog": None,
}


@dataclass
class Step:
    key: str
    title: str
    text: str
    action_label: str
    action: Callable[[], None]
    done: Callable[[], bool]


# ----- checks ---------------------------------------------------------------------


def twitch_connected() -> bool:
    try:
        from . import twitch

        return bool(twitch.get_twitch_connection_status().get("is_valid"))
    except Exception:
        return False


def obs_connected() -> bool:
    try:
        from .obs_service import obs_service

        return bool(obs_service.is_connected())
    except Exception:
        return False


def _overlay_port() -> Optional[int]:
    try:
        from . import web_engine

        engine = getattr(web_engine, "web_engine_instance", None)
        return int(getattr(engine, "port", 0) or 0) or None
    except Exception:
        return None


def obs_has_mycelian_overlay() -> bool:
    """Blocking: does any OBS scene show a browser source served by Mycelian?"""
    from .obs_browser_source_match import is_local_overlay_host, parse_browser_source_url
    from .obs_service import obs_service

    ok, payload = obs_service.list_scene_browser_urls_blocking(timeout_s=8.0)
    if not ok:
        return False
    port = _overlay_port()
    for urls in (payload.get("urls_by_scene") or {}).values():
        for url in urls or []:
            parsed = parse_browser_source_url(url)
            if parsed is None or not is_local_overlay_host(parsed.hostname or ""):
                continue
            if port is None or parsed.port == port:
                return True
    return False


def setup_already_done_elsewhere() -> bool:
    """An install that already has Twitch set up does not need the wizard."""
    try:
        from .connection_status_tracker import service_configured

        return bool(service_configured("twitch"))
    except Exception:
        return False


# ----- persistence ----------------------------------------------------------------


def setup_complete() -> bool:
    try:
        from .dataobjects import state_manager

        return bool(getattr(state_manager.get_app_settings(), "setup_complete", False))
    except Exception:
        return True  # never nag when settings can't be read


def mark_setup_complete() -> None:
    try:
        from .mainuiwindow import remember_ui_pref

        remember_ui_pref("setup_complete", True)
    except Exception:
        logger.debug("could not save setup_complete", exc_info=True)
    _sync_chip()


# ----- actions --------------------------------------------------------------------


def _go_settings(sub: str) -> Callable[[], None]:
    def run_it() -> None:
        _leave_for_a_step()
        from .help_system.contextual_help import navigate_to_settings_subtab

        navigate_to_settings_subtab(sub, main_tab="Settings")

    return run_it


def _go_add_overlay() -> None:
    _leave_for_a_step()
    from .help_system.contextual_help import navigate_to_settings_subtab

    # About lists every overlay address with an "Add to OBS" button.
    navigate_to_settings_subtab("About", main_tab="Settings")


def send_test_alert() -> None:
    """Queue the configured Follow alert, like a real follow from "Mycelian test"."""
    from .connector_actions import TriggerAlertAction

    action = TriggerAlertAction(alert_type="follow", alert_data={"username": "Mycelian test"})

    async def go() -> None:
        ok = await action.execute({}, {"username": "Mycelian test", "message": ""})
        _state["test_sent"] = bool(ok) or _state["test_sent"]
        _refresh_dialog()

    background_tasks.create(go(), name="setup-wizard-test-alert")


def steps() -> List[Step]:
    return [
        Step("twitch", "Connect Twitch",
             "Sign in so follows, subs, cheers, raids and chat reach Mycelian.",
             "Open Twitch settings", _go_settings("Twitch"), twitch_connected),
        Step("obs", "Connect OBS",
             "Turn on OBS's WebSocket server (Tools → WebSocket Server Settings) and enter its password.",
             "Open OBS settings", _go_settings("OBS"), obs_connected),
        Step("overlay", "Add an overlay to OBS",
             "Pick an overlay (the alerts box is a good start) and press its OBS button to add it to a scene.",
             "Show overlay addresses", _go_add_overlay, lambda: bool(_state["overlay_found"])),
        Step("test", "Send a test alert",
             "Plays your Follow alert in OBS so you can see and hear it.",
             "Send test alert", send_test_alert, lambda: bool(_state["test_sent"])),
    ]


# ----- dialog ---------------------------------------------------------------------


def _leave_for_a_step() -> None:
    dialog = _state.get("dialog")
    if dialog is not None and not getattr(dialog, "is_deleted", False):
        dialog.close()
    _sync_chip(show=True)


def _check_overlay() -> None:
    async def go() -> None:
        if not obs_connected():
            _state["overlay_found"] = False
        else:
            try:
                _state["overlay_found"] = await run.io_bound(obs_has_mycelian_overlay)
            except Exception:
                logger.debug("overlay check failed", exc_info=True)
                _state["overlay_found"] = False
        _refresh_dialog()

    background_tasks.create(go(), name="setup-wizard-overlay-check")


def _refresh_dialog() -> None:
    body = _state.get("body")
    if body is None or getattr(body, "is_deleted", False):
        return
    body.clear()
    with body:
        _build_steps()


def _build_steps() -> None:
    items = steps()
    done = [s.done() for s in items]
    ui.label(f"{sum(done)} of {len(items)} done").classes("swz-progress")
    for number, (step, is_done) in enumerate(zip(items, done), start=1):
        with ui.element("div").classes("swz-step" + (" is-done" if is_done else "")):
            mark = '<span class="material-icons" aria-hidden="true">check</span>' if is_done else str(number)
            ui.html(f'<span class="swz-n">{mark}</span>'
                    f'<div class="swz-text"><div class="swz-title">{esc(step.title)}</div>'
                    f'<div class="swz-sub">{esc(step.text)}</div></div>', sanitize=False).classes("contents")
            props = "flat no-caps dense color=primary" if is_done else "outline no-caps dense color=primary"
            ui.button(step.action_label, on_click=step.action).props(props)
            if step.key == "overlay" and not is_done:
                ui.button(icon="refresh", on_click=_check_overlay).props("flat round dense").props(
                    'aria-label="Check OBS again" data-mtip="Check OBS again"')


def open_setup_wizard() -> None:
    """Open the wizard on the current page."""
    client = context.client
    old = _state.get("dialog")
    if old is not None and not getattr(old, "is_deleted", False):
        old.delete()
    with client.layout:
        dialog = ui.dialog().props("persistent")
        _state["dialog"] = dialog
        with dialog, ui.card().classes("swz w-[640px] max-w-[94vw] p-5 gap-3"):
            with ui.row().classes("w-full items-center no-wrap"):
                ui.icon("auto_fix_high").classes("text-2xl text-primary")
                with ui.column().classes("gap-0 grow"):
                    ui.label("Set up Mycelian").classes("text-xl font-bold")
                    ui.label("Four steps to your first alert on stream. You can come back any time "
                             "with Ctrl+K (Cmd+K on Mac) → “setup”.").classes("secondary-text text-sm")
            _state["body"] = ui.column().classes("w-full gap-2")
            with ui.row().classes("w-full justify-end gap-2 mt-2"):
                ui.button("Skip for now", on_click=lambda: (_close_wizard(), _sync_chip(show=False))).props("flat")
                ui.button("Finish", icon="check", on_click=_finish).props("unelevated color=primary")
    _refresh_dialog()
    dialog.open()
    if not _state["overlay_found"]:  # look again each time until one is found
        _check_overlay()


def _close_wizard() -> None:
    dialog = _state.get("dialog")
    if dialog is not None and not getattr(dialog, "is_deleted", False):
        dialog.close()


def _finish() -> None:
    _close_wizard()
    mark_setup_complete()


# ----- header chip and first launch --------------------------------------------------


def create_continue_chip() -> None:
    """The "Continue setup" chip in the window header (hidden until a step is left open)."""
    chip = ui.button("Continue setup", icon="auto_fix_high", on_click=open_setup_wizard).props(
        "outline dense no-caps color=primary size=sm")
    chip.classes("swz-chip")
    chip.set_visibility(False)
    _state["chip"] = chip


def _sync_chip(show: Optional[bool] = None) -> None:
    chip = _state.get("chip")
    if chip is None or getattr(chip, "is_deleted", False):
        return
    visible = (bool(show) if show is not None else chip.visible) and not setup_complete()
    chip.set_visibility(visible)


def maybe_show_on_first_launch() -> bool:
    """Open the wizard on a fresh install (once per app run). Returns True when it opened."""
    if _state.get("prompted") or setup_complete():
        return False
    _state["prompted"] = True  # a tray restore or reload rebuilds the page: don't ask again
    if setup_already_done_elsewhere():
        mark_setup_complete()
        return False
    open_setup_wizard()
    return True


SETUP_WIZARD_CSS = """
.swz-progress { font-size: .78rem; font-weight: 600; color: var(--color-text-muted); }
.swz-step { display: flex; align-items: center; gap: 12px; padding: 10px 12px; border-radius: 10px;
  border: 1px solid var(--color-border-subtle); background: var(--color-bg-surface); }
.swz-step.is-done { border-color: color-mix(in srgb, var(--color-success) 45%, transparent); }
.swz-n { flex: 0 0 auto; width: 28px; height: 28px; border-radius: 999px; display: inline-flex; align-items: center;
  justify-content: center; font-weight: 700; background: var(--color-bg-elevated); border: 1px solid var(--color-border-default); }
.swz-step.is-done .swz-n { background: var(--color-success); color: white; border-color: transparent; }
.swz-n .material-icons { font-size: 18px; }
.swz-text { flex: 1 1 auto; min-width: 0; }
.swz-title { font-weight: 600; }
.swz-sub { font-size: .8125rem; color: var(--color-text-muted); }
"""
