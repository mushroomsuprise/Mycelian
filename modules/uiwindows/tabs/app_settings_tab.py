# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
from __future__ import annotations

import html
import json
import logging
from contextlib import contextmanager
from typing import Dict, Any, Optional

from nicegui import ui
from ...ui_tooltip import clickable

from ...font_utils import SYSTEM_DEFAULT_LABEL, get_available_font_families
from ...ui_buttons import outline_button, primary_button
from ...ui_font import apply_app_font, apply_ui_scale
from ...ui_form_controls import form_number, form_select
from ..unread_guard import UnreadGuard, tell_not_saved
from .app_settings_styles import APP_SETTINGS_CSS
from ...notification_engine import FOOTER_FULL_STYLES, FOOTER_MINIMAL_STYLES, notify, refresh_service_status_footer
from ...notify_settings import DEFAULT_DURATIONS, LEVEL_LABELS, LEVELS, MAX_DURATION_SECONDS, POSITIONS, SOURCES, NotifyPrefs
from ...help_system.contextual_help import help_button
from ...streamdeck_plugin_utils import (
    PluginInstallError,
    PluginInstallState,
    get_install_button_label,
    get_plugin_status,
    get_plugin_status_display,
    install_bundled_plugin,
    maybe_notify_streamdeck_plugin_outdated,
)

from ... import dataobjects
from ...dataobjects import state_manager

logger = logging.getLogger(__name__)

_BUILD_FIELDS = frozenset({"version", "build_number", "build_date"})  # fixed per build, never saved


class AppSettingsTab(UnreadGuard):  # the guard is for the hotkeys
    name = "App Settings"

    def __init__(self) -> None:
        self.dirty: bool = False
        self.buffer: Optional[dataobjects.AppSettings] = None
        self._loaded: Dict[str, Any] = {}  # the values the buffer started from
        self.ui_elements: Dict[str, Any] = {}

    def _apply_plugin_status_display(self, status) -> None:
        display = get_plugin_status_display(status)

        badge = self.ui_elements.get("plugin_badge")
        if badge is not None:
            if status.state == PluginInstallState.UP_TO_DATE:
                css, icon = "is-ok", "check_circle"
            elif status.state == PluginInstallState.OUTDATED:
                css, icon = "is-warn", "update"
            elif status.state == PluginInstallState.UNKNOWN:
                css, icon = "is-ok", "check_circle"
            else:
                css, icon = "is-muted", "extension_off"
            versions = []
            if display.installed_version:
                versions.append(f"Installed: v{display.installed_version}")
            if display.new_version_available:
                versions.append(f"New version available: v{display.new_version_available}")
            title = html.escape(" · ".join(versions), quote=True)
            badge.set_content(
                f'<span class="aps-plugin-badge {css}" title="{title}"><span class="aps-icon">{icon}</span>'
                f"{html.escape(display.status_text)}</span>"
            )

        primary = self.ui_elements.get("plugin_status_primary")
        if primary is not None:
            primary.set_text(display.status_text)

        version_label = self.ui_elements.get("plugin_installed_version")
        if version_label is not None:
            if display.installed_version:
                version_label.set_text(f"Installed version: v{display.installed_version}")
                version_label.visible = True
            else:
                version_label.visible = False

        update_label = self.ui_elements.get("plugin_new_version")
        if update_label is not None:
            if display.new_version_available:
                update_label.set_text(
                    f"New version available: v{display.new_version_available}"
                )
                update_label.visible = True
            else:
                update_label.visible = False

    def _refresh_plugin_ui(self, *, notify_if_outdated: bool = False) -> None:
        status = get_plugin_status()
        if notify_if_outdated:
            maybe_notify_streamdeck_plugin_outdated()

        self._apply_plugin_status_display(status)

        button = self.ui_elements.get("install_plugin_button")
        if button is not None:
            button.set_text(get_install_button_label(status))

    def _install_streamdeck_plugin(self) -> None:
        """Install or reinstall the Stream Deck plugin from the bundled copy."""
        was_installed = get_plugin_status().is_installed
        try:
            result = install_bundled_plugin()
            from ...streamdeck_pairing import write_to_installed_plugin

            write_to_installed_plugin(getattr(result, "destination", None))

            status = get_plugin_status()
            if status.state in (
                PluginInstallState.UP_TO_DATE,
                PluginInstallState.UNKNOWN,
            ):
                verb = (
                    "reinstalled"
                    if was_installed or result.replaced_existing
                    else "installed"
                )
                notify(
                    "Quit and reopen Stream Deck so it loads the plugin.",
                    type="success",
                    source="app",
                    title=f"Stream Deck plugin {verb}",
                )
                self._refresh_plugin_ui()
            else:
                notify(
                    "Mycelian copied the plugin but couldn't confirm which version Stream Deck will load.",
                    type="warning",
                    source="app",
                    title="Stream Deck plugin copied",
                    hint="Restart Stream Deck, then check the plugin status here.",
                )
                self._refresh_plugin_ui()

        except PluginInstallError as e:
            notify(
                e.user_message,
                type="error",
                source="app",
                title="Couldn't install the Stream Deck plugin",
                hint="Close Stream Deck and try again.",
                details=f"{type(e).__name__}: {e}",
            )
        except Exception as e:
            logger.error("Stream Deck plugin install failed: %s", e, exc_info=True)
            notify(
                "",
                type="error",
                source="app",
                title="Couldn't install the Stream Deck plugin",
                hint="Close Stream Deck and try again.",
                details=f"{type(e).__name__}: {e}",
            )

    # ----- lifecycle -----
    def on_enter(self) -> None:
        if self.buffer is not None and not self.dirty and self._stored_values() != self._loaded:
            self._show_stored()  # another page or the window saved settings since
        self._refresh_plugin_ui(notify_if_outdated=True)

    def on_exit(self) -> None:
        pass

    # ----- building -----
    def build(self, parent_container) -> None:
        from ...help_system.help_render import (
            inject_page_stylesheet,
            promote_color_importance,
            scope_selectors,
        )

        inject_page_stylesheet(
            "mycelian-app-settings",
            promote_color_importance(scope_selectors(APP_SETTINGS_CSS, ".aps")),
        )
        self._load_from_state()
        self._dims: Dict[str, Any] = {}
        self._autostart_ok = self._autostart_supported()
        initial_status = get_plugin_status()

        with parent_container:
            with ui.element("div").classes("aps"):
                with ui.element("div").classes("aps-shell"):
                    self._build_header()
                    with ui.element("div").classes("aps-body"):
                        with ui.element("div").classes("aps-col"):
                            self._build_appearance()
                            self._build_notifications()
                            self._build_streamdeck(initial_status)
                        with ui.element("div").classes("aps-col"):
                            self._build_window()
                            self._build_hotkeys()
                            self._build_updates()
                        with ui.element("div").classes("aps-col"):
                            self._build_storage()
                            self._build_phone_remote()
                    self._feed_panel = ui.element("div").classes("aps-npanel aps-feed").props('id="aps-activity-feed"')
                    self._notify_panel = ui.element("div").classes("aps-npanel")
        self._render_feed_panel()
        self._render_notify_panel()
        self._apply_plugin_status_display(initial_status)
        self._refresh_derived()

    def _build_header(self) -> None:
        with ui.element("div").classes("aps-head"):
            ui.html(
                '<span class="aps-title-icon"><span class="aps-icon">tune</span></span>'
                '<span><div class="aps-title-name">App Settings</div>'
                '<div class="aps-title-sub">How Mycelian looks, starts and stores history</div></span>',
                sanitize=False,
            ).classes("aps-title")
            self.ui_elements["_dirty_label"] = ui.html("", sanitize=False)
            ui.element("div").classes("aps-spacer")
            self.ui_elements["_discard_btn"] = outline_button("Discard", self.discard).props("dense").classes("px-3")
            primary_button("Save", self.save, icon="check").props("dense").classes("px-4")

    @staticmethod
    def _section(icon: str, title: str):
        sec = ui.element("div").classes("aps-sec")
        with sec:
            ui.html(f'<span class="aps-icon">{icon}</span>{html.escape(title)}', sanitize=False).classes("aps-sec-head")
        return sec

    @contextmanager
    def _row(self, title: str, description: str = "", *, key: Optional[str] = None, tag: str = "", help_topic: str = ""):
        """One line: label with hover help (or a help link) on the left, the control on the right."""
        row = ui.element("div").classes("aps-row")
        if key:
            self._dims[key] = row
        with row:
            with ui.element("div").classes("aps-label"):
                ui.label(title)
                if tag:
                    ui.label(tag).classes("aps-tag")
                if help_topic:
                    help_button(topic_id=help_topic, tooltip=description, size="sm")
                elif description:
                    ui.html('<span class="aps-icon">help_outline</span>', sanitize=False).classes("aps-help").tooltip(description)
            with ui.element("div").classes("aps-ctrl"):
                yield

    def _switch(self, field: str, setter=None) -> Any:
        setter = setter or self._set
        el = ui.switch(value=bool(getattr(self.buffer, field, False))).props("dense")
        el.on_value_change(lambda e, f=field: setter(f, bool(e.value)))
        self.ui_elements[field] = el
        return el

    def _number(self, field: str, tooltip: str, *, lo: int, hi: int, step: int, default: int, unit: str) -> Any:
        el = form_number(
            tooltip=tooltip,
            value=getattr(self.buffer, field, default),
            min=lo,
            max=hi,
            step=step,
            classes="aps-num",
            on_change=lambda e, f=field, d=default: self._set(f, int(e.value or d)),
        )
        self.ui_elements[field] = el
        ui.label(unit).classes("aps-unit")
        return el

    def _build_appearance(self) -> None:
        with self._section("palette", "Appearance"):
            with self._row("App font", "Used everywhere in this window. Overlays keep their own fonts."):
                fonts = get_available_font_families()
                chosen = self.buffer.ui_font_family or SYSTEM_DEFAULT_LABEL
                if chosen not in fonts:
                    fonts.append(chosen)  # removed since, or saved by its file name in an older version
                self.ui_elements["ui_font_family"] = form_select(
                    tooltip="Font used across the Mycelian interface",
                    options=fonts,
                    value=chosen,
                    classes="w-44",
                )
                self.ui_elements["ui_font_family"].on_value_change(
                    lambda e: self._set("ui_font_family", self._font_from_value(e.value))
                )
            with self._row("Interface scale", "Zooms the whole window. Changes show right away."):
                scale_options = {str(step): f"{step}%" for step in (90, 95, 100, 105, 110, 115, 120, 125)}
                current_scale = str(int(getattr(self.buffer, "ui_scale_percent", 100) or 100))
                if current_scale not in scale_options:
                    current_scale = "100"
                self.ui_elements["ui_scale_percent"] = form_select(
                    tooltip="Zoom the Mycelian window between 90% and 125%",
                    options=scale_options,
                    value=current_scale,
                    classes="w-24",
                )

                def on_scale_change(event) -> None:
                    percent = int(event.value or 100)
                    self._set("ui_scale_percent", percent)
                    apply_ui_scale(percent)

                self.ui_elements["ui_scale_percent"].on_value_change(on_scale_change)
            self._font_preview = ui.html("<b>Aa</b><span>Mycelian streaming toolkit</span>", sanitize=False).classes("aps-sample")

    def _build_notifications(self) -> None:
        with self._section("signal_cellular_alt", "Status bar"):
            with self._row(
                "Connection status bar",
                "The bar along the bottom that shows each service's connection. Click for what the colors mean.",
                help_topic="status_footer",
            ):
                self._switch("status_footer_enabled")
            with self._row("Badge style", "How each service looks with its name and status showing.", key="status_footer_full_style"):
                self._style_select("status_footer_full_style", FOOTER_FULL_STYLES, "stacked", "Full badge style")
            with self._row("Minimal badges", "Only icons; hover a badge for its status.", key="status_footer_minimal"):
                self._switch("status_footer_minimal")
            with self._row("Minimal badge style", "How the icons show each service's status.", key="status_footer_minimal_style"):
                self._style_select("status_footer_minimal_style", FOOTER_MINIMAL_STYLES, "tiles", "Minimal badge style")

    def _style_select(self, field: str, options: Dict[str, str], default: str, tooltip: str) -> Any:
        value = getattr(self.buffer, field, default)
        el = form_select(tooltip=tooltip, options=dict(options), value=value if value in options else default, classes="w-56")
        el.on_value_change(lambda e, f=field: self._set(f, e.value))
        self.ui_elements[field] = el
        return el

    # ----- notifications panel -----
    def _render_notify_panel(self) -> None:
        panel = getattr(self, "_notify_panel", None)
        if panel is None or getattr(panel, "is_deleted", False):
            return
        b = self.buffer
        prefs = NotifyPrefs.from_app_settings(b)
        panel.clear()
        with panel:
            with ui.element("div").classes("aps-nhead"):
                ui.html('<span class="aps-icon">notifications</span>Notifications', sanitize=False).classes("aps-sec-head")
                help_button(topic_id="notifications", tooltip="How notifications work", size="sm")
                ui.element("div").classes("aps-spacer")
                outline_button("Send a test", self._send_test_notifications, icon="science").props("dense").classes("px-3").tooltip(
                    "Shows one of each kind with the saved settings")
            with ui.element("div").classes("aps-ngrid"):
                with ui.element("div"):
                    with self._row("Pop-up notifications", "Turn every pop-up off. The notification centre (the bell) still records them."):
                        self._switch("notifications_enabled")
                    with self._row("Where pop-ups appear", "Corner of the window pop-ups slide into."):
                        form_select(tooltip="Pop-up position", options=dict(POSITIONS), value=prefs.position, classes="w-40",
                                    on_change=lambda e: self._set("notify_position", str(e.value or "top-right")))
                    with self._row("Most on screen at once", "Older pop-ups close early when more arrive (errors stay longest)."):
                        form_select(tooltip="Maximum pop-ups shown together", options={str(n): str(n) for n in range(1, 9)},
                                    value=str(prefs.max_visible), classes="w-20",
                                    on_change=lambda e: self._set("notify_max_visible", int(e.value or 4)))
                with ui.element("div"):
                    with self._row("Desktop notifications when minimized",
                                   "Errors and warnings also show as system notifications while Mycelian is in the tray."):
                        self._switch("notify_desktop_when_minimized")
                    with self._row("Keep muted ones in the notification centre",
                                   "Notifications you silenced below are still listed under the bell, marked Muted."):
                        self._switch("notify_record_muted")
            ui.label("By level").classes("aps-nsub")
            with ui.element("div").classes("aps-levels"):
                for level in LEVELS:
                    on = prefs.levels[level]
                    with ui.element("div").classes(f"aps-level is-{level}" + ("" if on else " is-off")):
                        with ui.element("div").classes("aps-level-top"):
                            ui.element("span").classes("d")
                            ui.label(LEVEL_LABELS[level])
                            ui.element("div").classes("aps-spacer")
                            ui.switch(value=on, on_change=lambda e, lv=level: self._set_level(lv, bool(e.value))).props("dense").tooltip(
                                f"Show {LEVEL_LABELS[level].lower()} as pop-ups")
                        current = prefs.durations[level]
                        never = current <= 0
                        with ui.element("div").classes("aps-level-row"):
                            ui.label("Stays up")
                            seconds = ui.number(value=None if never else current, min=1, max=MAX_DURATION_SECONDS, step=1, format="%g",
                                                placeholder="Never").props("dense outlined suffix=sec").classes("aps-level-secs")
                            seconds.tooltip(f"How many seconds {LEVEL_LABELS[level].lower()} stay on screen")
                            if never:
                                seconds.disable()
                            seconds.on("blur", lambda _e, lv=level, box=seconds: self._set_duration(lv, box.value))
                            seconds.on("keydown.enter", lambda _e, lv=level, box=seconds: self._set_duration(lv, box.value))
                        with ui.element("div").classes("aps-level-row"):
                            ui.label("Never dismiss")
                            ui.switch(value=never, on_change=lambda e, lv=level: self._set_never(lv, bool(e.value))).props("dense").tooltip(
                                f"Keep {LEVEL_LABELS[level].lower()} on screen until you close them")
            ui.label("By feature: untick to silence one kind of notification for one feature").classes("aps-nsub")
            with ui.element("div").classes("aps-mx-wrap"):
                with ui.element("div").classes("aps-mx-cols"):
                    half = (len(SOURCES) + 1) // 2
                    for chunk in (SOURCES[:half], SOURCES[half:]):
                        self._feature_table(chunk, prefs)

    def _feature_table(self, sources, prefs: "NotifyPrefs") -> None:
        with ui.element("table").classes("aps-mx"):
            with ui.element("tr"):
                ui.html("<th>Feature</th>", sanitize=False).classes("contents")
                for lv in LEVELS:
                    th = ui.element("th")
                    with th:
                        ui.html(f'<span class="d" style="background:var(--color-notify-{lv})"></span>{LEVEL_LABELS[lv]}', sanitize=False).classes("contents")
                    clickable(th).on("click", lambda _e, level=lv: self._toggle_level_column(level))
                    th.tooltip(f"Tick or untick {LEVEL_LABELS[lv].lower()} for every feature")
            for sid, label, icon in sources:
                muted = prefs.muted.get(sid, [])
                with ui.element("tr").classes("is-muted" if len(muted) == len(LEVELS) else ""):
                    with ui.element("td"):
                        ui.html(f'<span class="mod"><span class="aps-icon">{icon}</span>{html.escape(label)}</span>'
                                + ('<span class="aps-mute-tag">Muted</span>' if len(muted) == len(LEVELS) else ""), sanitize=False)
                    for lv in LEVELS:
                        with ui.element("td"):
                            ui.checkbox(value=lv not in muted, on_change=lambda e, s=sid, level=lv: self._set_source_level(s, level, bool(e.value))
                                        ).props("dense size=sm")

    def _set_level(self, level: str, on: bool) -> None:
        levels = dict(NotifyPrefs.from_app_settings(self.buffer).levels)
        levels[level] = on
        self._set("notify_levels", levels)
        self._render_notify_panel()

    def _set_duration(self, level: str, raw) -> None:
        durations = dict(NotifyPrefs.from_app_settings(self.buffer).durations)
        if durations.get(level, 0) <= 0:
            return  # "Never dismiss" is on; the box is disabled
        try:
            seconds = max(1.0, min(MAX_DURATION_SECONDS, float(raw)))
        except (TypeError, ValueError):
            return
        if durations[level] != seconds:
            durations[level] = seconds
            self._set("notify_durations", durations)

    def _set_never(self, level: str, never: bool) -> None:
        durations = dict(NotifyPrefs.from_app_settings(self.buffer).durations)
        if never:
            durations[level] = 0
        elif durations.get(level, 0) <= 0:
            durations[level] = DEFAULT_DURATIONS.get(level) or 10
        self._set("notify_durations", durations)
        self._render_notify_panel()

    def _set_source_level(self, source: str, level: str, on: bool) -> None:
        muted = {k: list(v) for k, v in NotifyPrefs.from_app_settings(self.buffer).muted.items()}
        levels_off = set(muted.get(source, []))
        if on:
            levels_off.discard(level)
        else:
            levels_off.add(level)
        if levels_off:
            muted[source] = sorted(levels_off)
        else:
            muted.pop(source, None)
        self._set("notify_muted", muted)
        self._render_notify_panel()

    def _toggle_level_column(self, level: str) -> None:
        """Header click: if any feature has this level on, turn it off everywhere; else on everywhere."""
        muted = {k: set(v) for k, v in NotifyPrefs.from_app_settings(self.buffer).muted.items()}
        any_on = any(level not in muted.get(sid, set()) for sid, _l, _i in SOURCES)
        for sid, _label, _icon in SOURCES:
            levels_off = muted.setdefault(sid, set())
            if any_on:
                levels_off.add(level)
            else:
                levels_off.discard(level)
        self._set("notify_muted", {k: sorted(v) for k, v in muted.items() if v})
        self._render_notify_panel()

    def _send_test_notifications(self) -> None:
        if self.dirty:
            notify("Save first to test your new settings", type="info", source="app",
                   message="The test uses the saved notification settings.")
            return
        notify("Something went wrong", type="error", source="app", message="This is what an error looks like.",
               hint="Errors say how to fix the problem here.", actions=[{"kind": "navigate", "main_tab": "Settings",
                                                                          "settings_subtab": "App Settings", "label": "Open App Settings"}],
               dedupe_key="test:error")
        notify("Worth a look", type="warning", source="app", message="This is what a warning looks like.", dedupe_key="test:warning")
        notify("Just so you know", type="info", source="app", message="This is what info looks like.", dedupe_key="test:info")
        notify("All done", type="success", source="app", dedupe_key="test:success")

    def _build_window(self) -> None:
        with self._section("desktop_windows", "Window and startup"):
            with self._row("Start maximized", "Open the window full size.", tag="Next launch"):
                self._switch("start_maximized")
            with self._row("Run at login", self._login_description(), key="run_at_startup"):
                startup_switch = self._switch("run_at_startup", self._set_tray_option)
                if not self._autostart_ok:
                    startup_switch.disable()
            with self._row("Minimize to tray", "Closing or minimizing the window keeps Mycelian running in the system tray."):
                self._switch("minimize_to_tray", self._set_tray_option)
            with self._row("Start minimized to tray", "Launch straight into the tray without showing the window."):
                self._switch("start_minimized", self._set_tray_option)
            self._tray_note = ui.html("", sanitize=False).classes("aps-foot")

    # -- phone remote (saved at once, outside Save / Discard) -------------------------

    @staticmethod
    def remote_address() -> str:
        from ... import web_engine
        from ...phone_remote import lan_address

        engine = web_engine.web_engine_instance
        port = int(getattr(engine, "port", 5000) or 5000) if engine is not None else 5000
        return f"http://{lan_address()}:{port}/remote"

    def _build_phone_remote(self) -> None:
        from ...phone_remote import get_phone_remote

        remote = get_phone_remote()
        with self._section("phone_iphone", "Phone remote"):
            with self._row("Phone remote", "A control page for your phone on the same Wi-Fi: pause, skip and mute "
                           "alerts, instant replay, Spotify and Stream Deck connectors. It needs the PIN below.",
                           help_topic="phone_remote"):
                self._remote_switch = ui.switch(value=remote.is_enabled()).props("dense")
                self._remote_switch.on_value_change(lambda e: self._set_remote(bool(e.value)))
            self._remote_box = ui.element("div").classes("w-full")
            self._render_remote()

    def _render_remote(self) -> None:
        from ...phone_remote import get_phone_remote

        remote = get_phone_remote()
        box = self._remote_box
        box.clear()
        if not remote.is_enabled():
            with box:
                ui.label("Off. Turn it on to show the address, the PIN and a QR code.").classes("aps-foot")
            return
        url = self.remote_address()
        with box:
            with ui.element("div").style("display:flex;gap:14px;align-items:center;flex-wrap:wrap;margin-top:6px"):
                ui.html('<div id="aps-remote-qr" style="width:132px;height:132px;background:#fff;padding:6px;'
                        'border-radius:8px"></div>', sanitize=False)
                with ui.element("div").style("display:flex;flex-direction:column;gap:6px;min-width:0"):
                    ui.label("Open on your phone").classes("aps-foot")
                    ui.label(url).style("font-family:monospace;font-size:.85rem;word-break:break-all")
                    ui.label("PIN").classes("aps-foot")
                    with ui.element("div").style("display:flex;gap:8px;align-items:center"):
                        ui.label(" ".join(remote.current_pin())).style(
                            "font-family:monospace;font-size:1.3rem;font-weight:700;letter-spacing:.08em")
                        ui.button("New PIN", icon="autorenew", on_click=self._new_remote_pin).props(
                            "flat dense no-caps color=primary").tooltip("Also signs out every phone")
            ui.label("Only devices on your local network can open it. The connection isn't encrypted, so use it on "
                     "a network you trust and make a new PIN if someone else learns it.").classes("aps-foot")
        engine_port = url.rsplit(":", 1)[-1].split("/", 1)[0]
        ui.run_javascript(
            "(function(){var url=%s,src='http://127.0.0.1:%s/assets/default_assets/spore_studio/qrcode.js';"
            "function draw(){var el=document.getElementById('aps-remote-qr');if(!el||typeof qrcode!=='function')return;"
            "var q=qrcode(0,'M');q.addData(url);q.make();el.innerHTML=q.createSvgTag({cellSize:4,margin:0,scalable:true});}"
            "if(typeof qrcode==='function'){draw();return;}var s=document.createElement('script');s.src=src;"
            "s.onload=draw;document.head.appendChild(s);})();" % (json.dumps(url), engine_port)
        )

    def _set_remote(self, value: bool) -> None:
        from ...phone_remote import get_phone_remote

        remote = get_phone_remote()
        if remote.stored_unread:
            if value != remote.is_enabled():
                tell_not_saved()
                self._remote_switch.value = remote.is_enabled()
            return
        if not remote.set_enabled(value):
            notify("Try again.", type="error", source="app", title="Couldn't save the phone remote setting")
        self._render_remote()

    def _new_remote_pin(self) -> None:
        from ...phone_remote import get_phone_remote

        get_phone_remote().regenerate()
        notify("Phones that were signed in have to enter the new PIN.", type="info", source="app",
               title="New phone remote PIN")
        self._render_remote()

    # -- quick-action hotkeys (saved at once, outside Save / Discard) ------------------

    def _build_hotkeys(self) -> None:
        self._load_hotkeys()
        with self._section("keyboard", "Hotkeys"):
            ui.label("Keys that work everywhere, even while a game has focus. They save as you change them.").classes(
                "aps-foot")
            self._hotkey_box = ui.element("div").classes("w-full").style("display:flex;flex-direction:column;gap:6px")
            self._render_hotkeys()

    def _load_hotkeys(self) -> None:
        from ...quick_hotkeys import load, unread

        self._hotkey_rows = load()
        self._note_shown(unread())

    def _reload_hotkeys(self) -> None:
        self._load_hotkeys()
        self._render_hotkeys()

    def _render_hotkeys(self) -> None:
        from ...hotkey_listener import normalize_hotkey_combo
        from ...quick_actions import options

        box = self._hotkey_box
        box.clear()
        with box:
            for index, row in enumerate(self._hotkey_rows):
                with ui.element("div").style("display:flex;gap:6px;align-items:center;width:100%"):
                    ui.select(options(), value=row.get("action") or None, label="Action",
                              on_change=lambda e, i=index: self._set_hotkey(i, "action", e.value or "")).props(
                        "outlined dense options-dense").style("flex:1 1 55%;min-width:0")
                    combo = ui.input("Keys", value=row.get("combo") or "", placeholder="ctrl+shift+p").props(
                        "outlined dense").style("flex:1 1 35%;min-width:0")
                    combo.validation = {"Use modifiers and one key, e.g. ctrl+shift+p":
                                        lambda v: not str(v or "").strip() or bool(normalize_hotkey_combo(str(v)))}
                    combo.on("blur", lambda _e, i=index, c=combo: self._set_hotkey(i, "combo", c.value or ""))
                    ui.button(icon="delete", on_click=lambda _e=None, i=index: self._remove_hotkey(i)).props(
                        "flat round dense").tooltip("Remove this hotkey")
            ui.button("Add hotkey", icon="add", on_click=self._add_hotkey).props("flat dense no-caps color=primary")

    def _save_hotkeys(self) -> None:
        from ...quick_hotkeys import save, unread

        if self._save_blocked(unread(), self._reload_hotkeys):
            return
        if not save(self._hotkey_rows):
            notify("Try again.", type="error", source="app", title="Couldn't save the hotkeys")

    def _set_hotkey(self, index: int, key: str, value: str) -> None:
        if 0 <= index < len(self._hotkey_rows) and self._hotkey_rows[index].get(key) != value:
            self._hotkey_rows[index][key] = value
            self._save_hotkeys()

    def _add_hotkey(self) -> None:
        self._hotkey_rows.append({"action": "", "combo": ""})
        self._render_hotkeys()

    def _remove_hotkey(self, index: int) -> None:
        if 0 <= index < len(self._hotkey_rows):
            del self._hotkey_rows[index]
            self._save_hotkeys()
            self._render_hotkeys()

    def _login_description(self) -> str:
        if self._autostart_ok:
            return "Start Mycelian when you sign in to this computer."
        return "Only available in an installed build of Mycelian."

    def _build_updates(self) -> None:
        with self._section("system_update", "Updates"):
            with self._row("Check for updates automatically", "Look for a new version in the background and offer to install it."):
                self._switch("auto_update")
            with self._row("Check every", "How often the automatic check runs.", key="update_check_interval_minutes"):
                self._number(
                    "update_check_interval_minutes",
                    "How often Mycelian checks for application updates (minutes)",
                    lo=5, hi=120, step=5, default=30, unit="min",
                )

    def _build_storage(self) -> None:
        with self._section("inventory_2", "Activity feed and storage").props('id="aps-storage"'):
            with self._row("Items per page", "How many events each page of the Activity Feed shows."):
                self._number(
                    "activity_feed_limit", "Number of activity items shown per page",
                    lo=5, hi=100, step=5, default=5, unit="items",
                )
            with self._row("Pages to load", "How many pages of stored events the Feed loads when Mycelian starts. New events add pages while it runs."):
                self._number(
                    "activity_feed_max_pages", "Maximum pages of history kept in the activity feed",
                    lo=1, hi=50, step=1, default=1, unit="pages",
                )
            with self._row("Auto-trim stored alerts", "Delete old alerts from storage automatically after saving and at startup."):
                self._switch("alert_storage_auto_trim")
            with self._row("Trim by", "Which rule decides what gets deleted.", key="alert_storage_trim_mode"):
                self.ui_elements["alert_storage_trim_mode"] = form_select(
                    tooltip="Quantity keeps the newest N alerts. Time deletes alerts older than the retention window. Both applies both rules.",
                    options={"quantity": "Max number", "time": "Age", "both": "Number and age"},
                    value=self.buffer.alert_storage_trim_mode or "both",
                    classes="w-44",
                    on_change=lambda e: self._set("alert_storage_trim_mode", str(e.value or "both")),
                )
            with self._row("Keep the newest", "Used when trimming by number.", key="alert_storage_keep_count"):
                self._number(
                    "alert_storage_keep_count",
                    "Maximum number of past alerts to keep when quantity trim is enabled",
                    lo=10, hi=10000, step=10, default=10, unit="alerts",
                )
            with self._row("Delete alerts older than", "Used when trimming by age.", key="alert_storage_keep_days"):
                self._number(
                    "alert_storage_keep_days",
                    "Delete stored alerts older than this many days when age trim is enabled",
                    lo=1, hi=3650, step=1, default=1, unit="days",
                )
            self._storage_note = ui.html("", sanitize=False).classes("aps-foot")

    # ----- activity feed look (applies and saves straight away) -----
    _FEED_LAYOUTS = (("rows", "Rows", "Timeline list"), ("cards", "Cards", "Grid of cards"), ("ticker", "Ticker", "One dense line each"))

    def _feed_values(self) -> Dict[str, Any]:
        from ..activity_feed import current_feed_settings

        return current_feed_settings(self.buffer)

    def _set_feed(self, key: str, value: Any) -> None:
        """Feed look settings skip the Save button: stored now, shown live in the tab and the dock."""
        from ..activity_feed import set_feed_setting
        from ..activity_feed_model import FEED_SETTINGS, feed_setting_value

        field = FEED_SETTINGS[key][0]
        stored = feed_setting_value(key, value)
        if self.buffer is not None:
            setattr(self.buffer, field, stored)
            self._loaded[field] = stored
        if not set_feed_setting(key, stored):
            notify("It shows now but may reset after a restart.", type="warning", source="app",
                   title="Couldn't save the Activity Feed setting",
                   hint="Check your database connection in Settings → Database.")
        if key in ("layout", "sub_duration"):
            self._render_feed_panel()

    def _feed_select(self, key: str, options: dict, tooltip: str, width: str = "w-44") -> None:
        values = self._feed_values()
        form_select(tooltip=tooltip, options=options, value=values[key], classes=width,
                    on_change=lambda e, k=key: self._set_feed(k, e.value))

    def _feed_switch(self, key: str) -> None:
        values = self._feed_values()
        ui.switch(value=bool(values[key]), on_change=lambda e, k=key: self._set_feed(k, bool(e.value))).props("dense")

    def _render_feed_panel(self) -> None:
        panel = getattr(self, "_feed_panel", None)
        if panel is None or getattr(panel, "is_deleted", False):
            return
        values = self._feed_values()
        panel.clear()
        with panel:
            with ui.element("div").classes("aps-nhead"):
                ui.html('<span class="aps-icon">dynamic_feed</span>Activity Feed', sanitize=False).classes("aps-sec-head")
                ui.label("Applies instantly").classes("aps-tag")
                ui.element("div").classes("aps-spacer")
            with ui.element("div").classes("aps-ngrid"):
                with ui.element("div"):
                    ui.label("Look").classes("aps-nsub aps-feed-sub")
                    with ui.element("div").classes("aps-feed-tiles"):
                        for key, label, hint in self._FEED_LAYOUTS:
                            tile = ui.element("button").classes("aps-feed-tile" + (" is-on" if values["layout"] == key else "")).props('type="button"')
                            with tile:
                                ui.html(f'<span class="aps-feed-art is-{key}"><i></i><i></i><i></i><i></i></span>', sanitize=False).classes("contents")
                                ui.label(label).classes("aps-feed-tile-name")
                                ui.label(hint).classes("aps-feed-tile-hint")
                            tile.on("click", lambda _e, k=key: self._set_feed("layout", k))
                    with self._row("Density", "Row height and spacing."):
                        self._feed_select("density", {"compact": "Compact", "comfortable": "Comfortable", "spacious": "Spacious"}, "Row height and spacing")
                    with self._row("Event colours", "How each event type is marked."):
                        self._feed_select("color", {"icon": "Coloured icon", "bar": "Accent bar", "tint": "Tinted row", "none": "Off"}, "How each event type is marked")
                    with self._row("Show event icons"):
                        self._feed_switch("icons")
                    with self._row("Tier badge", "Where T1 / T2 / T3 appears."):
                        self._feed_select("tier", {"icon": "On the icon corner", "name": "After the name", "hidden": "Hidden"}, "Where the sub tier shows", "w-52")
                    with self._row("Show platform marks", "Twitch / YouTube logo on each row; tips get a Streamlabs or StreamElements logo."):
                        self._feed_switch("platform")
                    with self._row("Show viewer messages", "The message a viewer sent with a cheer, sub or tip."):
                        self._feed_switch("messages")
                    with self._row("Show multi-month subs", "A tag such as \u201c6 months paid ahead\u201d when a sub or gifted sub covers several months."):
                        self._feed_switch("sub_duration")
                    with self._row("Multi-month tag style", "How the months look. Shortens to \u201c6 mo ahead\u201d only where a row runs out of room.",
                                   key="feed_sub_duration_style"):
                        self._feed_select("sub_duration_style", {"split": "Split tag", "chip": "Chip", "calendar": "Calendar", "dots": "Dots"},
                                          "How multi-month subs are marked", "w-36")
                    with self._row("Multi-month tag placement", "Where the tag sits on a row.", key="feed_sub_duration_place"):
                        self._feed_select("sub_duration_place", {"inline": "After the text", "right": "Right side", "below": "Below the text"},
                                          "Where the multi-month tag sits", "w-44")
                    if not values["sub_duration"]:
                        for dim_key in ("feed_sub_duration_style", "feed_sub_duration_place"):
                            self._dims[dim_key].classes(add="is-dim")
                    with self._row("Wrap long text", "Off: one line per event."):
                        self._feed_switch("wrap")
                    with self._row("Text size"):
                        self._feed_select("text_size", {"small": "Small", "medium": "Medium", "large": "Large"}, "Feed text size", "w-32")
                with ui.element("div"):
                    ui.label("Behaviour").classes("aps-nsub aps-feed-sub")
                    with self._row("Times", "\u201c3m\u201d or \u201c14:32\u201d."):
                        self._feed_select("times", {"relative": "Relative", "clock": "Clock", "hidden": "Hidden"}, "How event times show", "w-32")
                    with self._row("Move to \u201cEarlier\u201d after", "Splits the Feed into Recent and Earlier."):
                        self._feed_select("earlier_minutes", {15: "15 minutes", 30: "30 minutes", 60: "1 hour", 120: "2 hours", 0: "Never"}, "When events move under Earlier", "w-36")
                    with self._row("Show order numbers", "#41, #42 \u2026 in the order alerts arrived."):
                        self._feed_switch("order_numbers")
                    with self._row("Timeline dots", "Coloured dots and a line down the left (Rows)."):
                        self._feed_switch("dots")
                    with self._row("Highlight new events for", "NEW tag on fresh rows."):
                        self._feed_select("new_minutes", {0: "Off", 1: "1 minute", 2: "2 minutes", 5: "5 minutes", 10: "10 minutes", 15: "15 minutes", 30: "30 minutes"}, "How long the NEW tag stays", "w-36")
                    with self._row("Show \u201cNow playing\u201d strip", "What is playing now, above the Feed."):
                        self._feed_switch("now_playing")
                    with self._row("Alert timer", "Where the countdown for each alert shows."):
                        self._feed_select("timer", {"strip": "In the Now playing strip", "item": "On each alert", "off": "Off"}, "Where the alert countdown shows", "w-60")
                    with self._row("Up next", "Upcoming alerts in the Now playing strip."):
                        self._feed_select("up_next", {0: "Off", 1: "Next alert", 3: "Next 3 alerts", 5: "Next 5 alerts"}, "Upcoming alerts in the strip", "w-40")
                    with self._row("\u201cBy person\u201d covers the last", "How far back the By person summary looks."):
                        self._feed_select("person_hours", {h: (f"{h} hours" if h < 48 else f"{h // 24} days") if h != 1 else "1 hour" for h in (1, 2, 4, 6, 8, 12, 24, 48, 72, 168)} | ({values["person_hours"]: f"{values['person_hours']} hours"} if values["person_hours"] not in (1, 2, 4, 6, 8, 12, 24, 48, 72, 168) else {}), "By person time window", "w-36")
            ui.html('<span class="aps-icon">info</span><span>Applies to the Activity Feed tab and the OBS dock straight away. '
                    'Rows per page and how much history is kept stay under <b>Activity feed and storage</b>.</span>',
                    sanitize=False).classes("aps-foot aps-feed-foot")

    def _build_streamdeck(self, initial_status) -> None:
        with self._section("grid_view", "Stream Deck plugin"):
            with ui.element("div").classes("aps-plugin"):
                self.ui_elements["plugin_badge"] = ui.html("", sanitize=False)
                # Kept as (hidden) labels: _apply_plugin_status_display updates these by key;
                # the badge's hover text shows the versions.
                self.ui_elements["plugin_status_primary"] = ui.label(
                    get_plugin_status_display(initial_status).status_text
                ).classes("hidden")
                self.ui_elements["plugin_installed_version"] = ui.label("").classes("hidden")
                self.ui_elements["plugin_new_version"] = ui.label("").classes("hidden")
                ui.element("div").classes("aps-spacer")
                self.ui_elements["install_plugin_button"] = primary_button(
                    get_install_button_label(initial_status),
                    self._install_streamdeck_plugin,
                    icon="download",
                ).props("dense").classes("px-3")
            with self._row("Pairing code", "Stream Deck on this PC pairs by itself. For a Stream Deck on another "
                           "PC, type this code into any Mycelian action's settings there."):
                with ui.element("div").style("display:flex;gap:8px;align-items:center"):
                    self._pairing_label = ui.label("").style(
                        "font-family:monospace;font-size:1.05rem;font-weight:700;letter-spacing:.08em")
                    ui.button("New code", icon="autorenew", on_click=self._new_pairing_code).props(
                        "flat dense no-caps color=primary").tooltip("Stream Decks on other PCs need the new code")
            self._show_pairing_code()

    def _show_pairing_code(self) -> None:
        from ...streamdeck_pairing import code_unread, get_code

        label = getattr(self, "_pairing_label", None)
        if label is not None:
            label.set_text("Can't be read right now" if code_unread() else get_code())

    def _new_pairing_code(self) -> None:
        from ...streamdeck_pairing import code_unread, regenerate

        if code_unread():
            tell_not_saved()
            return
        regenerate()
        self._show_pairing_code()
        notify("Stream Decks on other PCs need the new code typed in.", type="info", source="app",
               title="New Stream Deck pairing code")

    # ----- live summaries -----
    def _refresh_derived(self) -> None:
        """Dim rows that don't apply, and update the summary lines, font sample and header."""
        if not self.buffer or not getattr(self, "_dims", None):
            return
        b = self.buffer
        trim_on = bool(b.alert_storage_auto_trim)
        mode = b.alert_storage_trim_mode or "both"
        dim = {
            "status_footer_minimal": not b.status_footer_enabled,
            "status_footer_full_style": not b.status_footer_enabled or bool(b.status_footer_minimal),
            "status_footer_minimal_style": not b.status_footer_enabled or not b.status_footer_minimal,
            "run_at_startup": not getattr(self, "_autostart_ok", True),
            "update_check_interval_minutes": not b.auto_update,
            "alert_storage_trim_mode": not trim_on,
            "alert_storage_keep_count": not trim_on or mode == "time",
            "alert_storage_keep_days": not trim_on or mode == "quantity",
        }
        for key, off in dim.items():
            row = self._dims.get(key)
            if row is None:
                continue
            if off:
                row.classes(add="is-dim")
            else:
                row.classes(remove="is-dim")

        per_page = int(b.activity_feed_limit or 0)
        pages = int(b.activity_feed_max_pages or 0)
        feed = f"Feed starts with up to <b>{per_page * pages:,}</b> stored events."
        if not trim_on:
            storage = "Stored alerts are <b>kept forever</b>."
        else:
            count, days = int(b.alert_storage_keep_count or 0), int(b.alert_storage_keep_days or 0)
            age = f"<b>{days:,} day{'s' if days != 1 else ''}</b>"
            storage = {
                "quantity": f"Keeps the newest <b>{count:,}</b> alerts.",
                "time": f"Deletes alerts older than {age}.",
            }.get(mode, f"Keeps the newest <b>{count:,}</b> alerts, none older than {age}.")
        self._set_note(getattr(self, "_storage_note", None), f"{feed} {storage}")

        tray = b.minimize_to_tray or b.start_minimized
        self._set_note(
            getattr(self, "_tray_note", None),
            "Alerts, chat and overlays stay live while the window is in the tray." if tray else "",
        )

        family = self._font_from_value(getattr(b, "ui_font_family", ""))
        if getattr(self, "_font_preview", None) is not None:
            self._font_preview.style(f"font-family: {self._css_font(family)}")

        label = self.ui_elements.get("_dirty_label")
        if label is not None:
            if self.dirty:
                label.set_content('<span class="aps-pill is-warn"><span class="aps-icon">edit</span>Unsaved changes</span>')
            else:
                label.set_content('<span class="aps-pill is-ok"><span class="aps-icon">check_circle</span>All changes saved</span>')
        discard = self.ui_elements.get("_discard_btn")
        if discard is not None:
            if self.dirty:
                discard.props(remove="disable")
            else:
                discard.props("disable")

    @staticmethod
    def _css_font(family: str) -> str:
        if not family:
            return "inherit"
        return "'" + family.replace("\\", "").replace("'", "") + "', sans-serif"

    @staticmethod
    def _set_note(element, text: str) -> None:
        if element is None:
            return
        element.set_content(f'<span class="aps-icon">info</span><span>{text}</span>' if text else "")

    # ----- buffer helpers -----
    @staticmethod
    def _stored_values() -> Dict[str, Any]:
        app_settings = state_manager.get_app_settings()
        return {k: getattr(app_settings, k) for k in app_settings.__dataclass_fields__.keys()}

    def _load_from_state(self) -> None:
        # a detached copy for buffering
        self._loaded = self._stored_values()
        self.buffer = dataobjects.AppSettings(**self._loaded)
        self.dirty = False

    def _changed_fields(self) -> Dict[str, Any]:
        """What was edited on this page. The buffer also holds fields that other pages and the
        window save themselves; those may be newer in the saved settings by now."""
        return {
            field: getattr(self.buffer, field)
            for field, loaded in self._loaded.items()
            if field not in _BUILD_FIELDS and getattr(self.buffer, field) != loaded
        }

    @staticmethod
    def _font_from_value(raw) -> str:
        if raw is None or raw == "" or raw == SYSTEM_DEFAULT_LABEL:
            return ""
        return str(raw)

    def _sync_font_from_ui(self) -> None:
        el = self.ui_elements.get("ui_font_family")
        if el is not None:
            self.buffer.ui_font_family = self._font_from_value(el.value)

    def _set(self, field: str, value) -> None:
        current_value = getattr(self.buffer, field)
        if current_value != value:
            setattr(self.buffer, field, value)
            self.dirty = True
            self._refresh_derived()

    @staticmethod
    def _autostart_supported() -> bool:
        try:
            from ...autostart import is_supported

            return is_supported()
        except Exception:
            return False

    def _set_tray_option(self, field: str, value: bool) -> None:
        """Set a background-operation toggle and warn about metered database usage."""
        self._set(field, value)
        if not value:
            return
        try:
            from ...tray_controller import warn_background_database_usage

            warn_background_database_usage()
        except Exception:
            pass

    # ----- actions -----
    def save(self) -> None:
        if not self.buffer:
            return
        self._sync_font_from_ui()
        changed = self._changed_fields()
        update_schedule_changed = bool({"auto_update", "update_check_interval_minutes"} & changed.keys())
        feed_size_changed = bool({"activity_feed_limit", "activity_feed_max_pages"} & changed.keys())
        for field, value in changed.items():
            state_manager.update_app_setting(field, value)
        if state_manager.save_changes():
            self._load_from_state()
            apply_app_font(self.buffer.ui_font_family)
            apply_ui_scale(self.buffer.ui_scale_percent)
            self._apply_background_settings()
            if update_schedule_changed:
                self._reschedule_update_checks()
            if feed_size_changed:
                self._reload_feed()
            self._apply_alert_storage_trim()
            try:
                refresh_service_status_footer()
            except Exception:
                logger.debug("status footer refresh after save failed", exc_info=True)
            self._push_notify_settings_to_docks()
            notify("", type="success", source="app", title="App settings saved")
            self.dirty = False
            self._refresh_derived()
        # A failed save_changes() was already reported once (changes stay pending).

    @staticmethod
    def _reschedule_update_checks() -> None:
        """Apply a changed automatic-update switch or interval without a restart."""
        try:
            from ... import updater

            updater.update_manager.settings_changed()
        except Exception:
            logger.debug("could not reschedule update checks", exc_info=True)

    @staticmethod
    def _reload_feed() -> None:
        """Items per page or Pages to load changed: the Feed reloads its stored alerts."""
        try:
            from ..activity_feed import reload_stored_feed

            reload_stored_feed()
        except Exception:
            logger.debug("could not reload the activity feed", exc_info=True)

    @staticmethod
    def _push_notify_settings_to_docks() -> None:
        """OBS docks show their own pop-ups; send them the new level switches and durations."""
        try:
            from ... import web_engine

            engine = web_engine.web_engine_instance
            if engine is not None:
                engine.safe_emit("notify_settings", NotifyPrefs.from_app_settings(state_manager.get_app_settings()).for_client())
        except Exception:
            logger.debug("could not push notification settings to docks", exc_info=True)

    def _apply_background_settings(self) -> None:
        """Push the saved tray / autostart toggles to the OS and the tray process."""
        try:
            from ...autostart import set_enabled as set_autostart_enabled

            set_autostart_enabled(bool(self.buffer.run_at_startup))
        except Exception as e:
            logger.warning("Could not update run-at-startup: %s", e, exc_info=True)
            notify(
                "Your other settings were saved.",
                type="warning",
                source="app",
                title=f"Couldn't turn 'Run at startup' {'on' if self.buffer.run_at_startup else 'off'}",
                hint="Try again, or change it in your system's startup/login items settings.",
                details=f"{type(e).__name__}: {e}",
            )

        try:
            from ...tray_controller import apply_settings

            apply_settings()
        except Exception:
            # Tray availability is reported by tray_controller itself; a failure here
            # must not block the rest of the save.
            pass

    def _apply_alert_storage_trim(self) -> None:
        """Kick off stored-alert retention in the background after save."""
        if not self.buffer or not self.buffer.alert_storage_auto_trim:
            return
        try:
            from ... import alertutils

            alertutils.alert_state_manager.initialize()
            alertutils.schedule_auto_trim_stored_alerts()
        except Exception as e:
            logger.warning("Could not schedule stored-alert cleanup: %s", e, exc_info=True)
            notify(
                "Your settings were saved, but stored alerts won't be trimmed automatically for now.",
                type="warning",
                source="alerts",
                title="Automatic alert cleanup couldn't start",
                hint="Restart Mycelian to try again.",
                details=f"{type(e).__name__}: {e}",
            )

    def has_unsaved_changes(self) -> bool:
        """The dirty flag. Save calls save() directly, so the Settings field snapshot goes stale."""
        return bool(self.dirty)

    def discard(self) -> None:
        self._show_stored()
        apply_ui_scale(int(getattr(self.buffer, "ui_scale_percent", 100) or 100))

    def _show_stored(self) -> None:
        """Reload the saved settings and update the controls."""
        self._load_from_state()
        for key, element in self.ui_elements.items():
            if hasattr(element, "value") and hasattr(self.buffer, key):
                if key == "ui_font_family":
                    element.value = self.buffer.ui_font_family or SYSTEM_DEFAULT_LABEL
                elif key == "ui_scale_percent":
                    element.value = str(
                        int(getattr(self.buffer, "ui_scale_percent", 100) or 100)
                    )
                else:
                    element.value = getattr(self.buffer, key)
        self.dirty = False
        self._render_feed_panel()
        self._render_notify_panel()
        self._refresh_derived()
