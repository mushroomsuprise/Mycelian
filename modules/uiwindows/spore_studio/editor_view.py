#!/usr/bin/env python3
# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""
NiceGUI host for the Spore Studio iframe editor.

The tab renders one of two states:

* A placeholder card when the web engine isn't running yet (e.g. the user
  opened Spore Studio before the alert system started). A "Retry" button
  re-attempts the iframe load.
* A full-bleed iframe pointing at ``http://127.0.0.1:{port}/_spore_studio_editor``
  once the server is up. The iframe handles all editor interaction itself;
  this module never reaches into it.

The editor's own top bar has Reload and Open in browser. Inside the app those
buttons post a message (``layout_events.EVENT_SPORE_HOST``) and this module does
the work: it reloads the iframe with the server's current address and opens the
browser from Python, which works on every platform. The editor also reports
"ready" when it loads; if that doesn't arrive, the placeholder comes back with
a "didn't load" message and Retry, so a dead frame is never a dead end.
"""

from __future__ import annotations

import json
import logging
import time
import webbrowser
from typing import Any, Dict, Optional

from nicegui import ui

from ...ui_timer import layout_schedule
from .. import customsources as _customsources_module  # noqa: F401  (style consistency)
from ... import web_engine as web_engine_module

logger = logging.getLogger(__name__)


_TAB_CSS = """
.spore-studio-host {
    background: var(--color-bg-base);
    color: var(--color-text-primary);
}
.spore-studio-host iframe {
    width: 100%;
    height: 100%;
    border: 0;
    background: var(--color-bg-base);
}
.spore-studio-empty {
    color: var(--color-text-secondary);
    background: var(--color-bg-base);
    text-align: center;
    padding: 24px;
}
"""

_INJECTED_CSS = {"injected": False}


def _inject_css() -> None:
    if _INJECTED_CSS["injected"]:
        return
    ui.add_head_html(
        f"<style id='spore-studio-tab-css'>{_TAB_CSS}</style>", shared=True
    )
    # The editor lives in a cross-origin iframe. A click that prevents default
    # (selecting a block on the canvas) can leave keyboard focus out here, on
    # the main tab strip, so arrow keys would move tabs instead of the block.
    # The editor reports each click in it ("spore-pointer"): that click moves
    # host focus off the tab strip, and arrows that then land on the page are
    # forwarded into the editor. A tab focused afterwards (clicked or reached
    # with Tab) keeps its arrow keys.
    ui.run_javascript(
        """
        if (!window.__mycelianSporeNudge) {
            window.__mycelianSporeNudge = true;
            var editorActive = false;
            var sporeFrame = function () {
                var host = document.querySelector('.spore-studio-host');
                if (!host || host.offsetParent === null) { return null; }
                var iframe = host.querySelector('iframe');
                return iframe && iframe.contentWindow ? iframe : null;
            };
            window.addEventListener('message', function (ev) {
                var data = ev.data || {};
                if (data.source !== 'mycelian-spore-editor' || data.type !== 'spore-pointer') { return; }
                var iframe = sporeFrame();
                if (!iframe || ev.source !== iframe.contentWindow) { return; }
                editorActive = true;
                var active = document.activeElement;
                if (active && active !== document.body && active.closest &&
                        active.closest('.q-tab, .q-tabs') && active.blur) {
                    active.blur();
                }
            });
            document.addEventListener('pointerdown', function () { editorActive = false; }, true);
            document.addEventListener('keydown', function (ev) {
                if (ev.key === 'Tab') { editorActive = false; return; }
                if (!ev.key || ev.key.indexOf('Arrow') !== 0) { return; }
                if (!editorActive || ev.altKey || ev.ctrlKey || ev.metaKey) { return; }
                var target = ev.target;
                if (!target || !target.closest) { return; }
                if (target.closest('input, textarea, select, [contenteditable="true"]')) {
                    return;
                }
                // Only from the page itself or the editor's own host, never a tab strip or dialog.
                if (target !== document.body && target !== document.documentElement &&
                        !target.closest('.spore-studio-host')) { return; }
                var iframe = sporeFrame();
                if (!iframe) { return; }
                iframe.contentWindow.postMessage({
                    source: 'mycelian-host',
                    type: 'spore-nudge',
                    key: ev.key,
                    shiftKey: !!ev.shiftKey
                }, '*');
                ev.preventDefault();
                ev.stopPropagation();
            }, true);
        }
        """
    )
    _INJECTED_CSS["injected"] = True


def _editor_url() -> str:
    inst = getattr(web_engine_module, "web_engine_instance", None)
    if inst is None or not getattr(inst, "is_running", False):
        return ""
    port = getattr(inst, "port", 5000) or 5000
    return f"http://127.0.0.1:{port}/_spore_studio_editor"


def _state() -> Dict[str, Any]:
    return {"iframe": None, "placeholder": None, "container": None, "pending_template": ""}


# Seconds to wait for the editor's "ready" message after the iframe is pointed at it.
LOAD_TIMEOUT_S = 20.0

_PLACEHOLDER_TEXT = {
    "waiting": (
        "hourglass_empty",
        "Waiting for the overlay server to start…",
        "Spore Studio runs in-browser inside an iframe served by Mycelian's web engine. "
        "The server starts with the alert system.",
    ),
    "stuck": (
        "error_outline",
        "Spore Studio didn't load",
        "The overlay server may have stopped or restarted. Check it in the footer, then click Retry.",
    ),
}


_live_state: Dict[str, Any] = {"current": None, "dirty": False}


def spore_studio_has_unsaved_changes() -> bool:
    """True while the editor reports unsaved template or container edits."""
    return bool(_live_state.get("dirty"))


def on_editor_dirty(event: Any) -> None:
    """Page event from the editor iframe (``layout_events.EVENT_SPORE_DIRTY``).

    It also carries the open template's name, so "Open externally" can reopen it.
    """
    args = getattr(event, "args", None)
    if isinstance(args, dict):
        _live_state["dirty"] = bool(args.get("dirty"))
        if "template" in args:
            _live_state["template"] = str(args.get("template") or "").strip()[:200]


def _reload_guarded(state: Dict[str, Any], message: str) -> None:
    """Reload the editor iframe, asking first when it holds unsaved edits."""
    if not spore_studio_has_unsaved_changes():
        _refresh_iframe(state)
        return
    from ...ui_dialog_layout import confirm_dialog

    def go() -> None:
        _live_state["dirty"] = False
        _refresh_iframe(state)

    confirm_dialog(
        "Discard unsaved Spore Studio changes?",
        message,
        on_confirm=go,
        on_cancel=lambda: state.pop("pending_template", None),
        confirm="Discard and reload",
        danger=True,
        icon="refresh",
    )


def on_editor_host(event: Any) -> None:
    """Page event from the editor iframe (``layout_events.EVENT_SPORE_HOST``).

    ``ready``: the editor loaded. ``reload``: reload the iframe (the editor has already
    asked about unsaved edits). ``open-external``: open the editor in the default browser.
    ``export-to``: ask for a folder and export the template there (the editor saved first).
    ``packs``: open the template packs window. ``import``: pick a template or pack file to add.
    Each carries the open template and scene, so they stay open.
    """
    args = getattr(event, "args", None)
    if not isinstance(args, dict):
        return
    action = str(args.get("action") or "")
    template = str(args.get("template") or "").strip()[:200]
    scene = str(args.get("scene") or "").strip()[:200]
    state = _live_state.get("current")
    if action == "ready":
        if isinstance(state, dict):
            state["ready"] = True
            if state.get("placeholder_mode") == "stuck":
                _show_iframe(state)
        return
    if action == "reload":
        if not isinstance(state, dict):
            return
        _live_state["dirty"] = False
        state["pending_template"] = template
        state["pending_scene"] = scene
        _refresh_iframe(state)
        return
    if action == "open-external":
        _open_externally(template=template, scene=scene)
        return
    if action == "packs":
        from ..packs_ui import open_packs

        open_packs()
        return
    if action == "import":
        from ..packs_ui import import_pack

        import_pack()
        return
    if action == "export-to" and template:
        from ..template_bundle_ui import export_template_to

        export_template_to(template, source="spore_studio")


def open_template(name: str) -> None:
    """Switch to a template inside the Spore Studio iframe, once it exists."""
    cleaned = str(name or "").strip()
    if not cleaned:
        return
    state = _live_state.get("current")
    if not isinstance(state, dict):
        _live_state["pending_template"] = cleaned
        return
    state["pending_template"] = cleaned
    if state.get("iframe") is not None:
        _reload_guarded(
            state,
            f"Opening “{cleaned}” reloads the editor, and the edits you haven't saved are lost.",
        )


def refresh_templates() -> None:
    """Tell an open editor that templates were added elsewhere. What is open in it stays."""
    _post_to_editor("spore-templates")


def tell_template_renamed(old_name: str, new_name: str) -> None:
    """A template has a new name: the editor follows it, also in what is open and unsaved.

    The same news as the socket event (``template_versions.tell_renamed``), for an editor whose
    connection to the overlay server is down.
    """
    _post_to_editor("spore_template_renamed", old=old_name, new=new_name)


def tell_template_deleted(name: str) -> None:
    """A template is gone: the editor closes it, or says so when it holds unsaved edits."""
    _post_to_editor("spore_template_deleted", name=name)


def _post_to_editor(kind: str, **data: str) -> None:
    state = _live_state.get("current")
    iframe = state.get("iframe") if isinstance(state, dict) and state.get("ready") else None
    if iframe is None:
        return
    message = json.dumps({"source": "mycelian-host", "type": kind, **data})
    try:
        # The editor's own page: this also runs after work on another thread, without a page of its own.
        iframe.client.run_javascript(
            "var f = document.querySelector('.spore-studio-host iframe');"
            f"if (f && f.contentWindow) {{ f.contentWindow.postMessage({message}, '*'); }}"
        )
    except Exception:
        logger.debug("Couldn't reach the open editor", exc_info=True)


def open_guide(guide_id: str) -> None:
    """Start a "How do I…?" guide in the editor, once it exists.

    An open editor gets a message, so nothing in it is reloaded or lost. Otherwise the
    guide waits for the editor's next load.
    """
    from ...spore_studio.guide_index import GUIDE_IDS

    if guide_id not in GUIDE_IDS:
        return
    state = _live_state.get("current")
    if not isinstance(state, dict):
        _live_state["pending_guide"] = guide_id
        return
    if state.get("ready") and state.get("iframe") is not None:
        ui.run_javascript(
            "var f = document.querySelector('.spore-studio-host iframe');"
            "if (f && f.contentWindow) { f.contentWindow.postMessage("
            f"{{source: 'mycelian-host', type: 'spore-guide', guide: '{guide_id}'}}, '*'); }}"
        )
        return
    state["pending_guide"] = guide_id
    if state.get("iframe") is not None:
        _refresh_iframe(state)


def create_spore_studio_tab() -> None:
    """
    Build the Spore Studio tab body.

    The function is invoked lazily by ``mainuiwindow.create_ui_elements``
    via the same ``LazyTabPanel`` mechanism every other tab uses, so we
    can safely poll the web engine here without delaying app startup.
    """
    _inject_css()
    state = _state()
    if _live_state.get("pending_template") and not state.get("pending_template"):
        state["pending_template"] = _live_state.pop("pending_template")
    if _live_state.get("pending_guide"):
        state["pending_guide"] = _live_state.pop("pending_guide")
    _live_state["current"] = state

    with ui.element("div").classes(
        "spore-studio-host w-full h-full min-h-0 flex flex-col"
    ) as container:
        state["container"] = container

        body = ui.element("div").classes("w-full grow relative min-h-0")
        state["body"] = body

        with body:
            iframe = ui.element("iframe").classes("block w-full h-full border-0")
            state["iframe"] = iframe
            iframe.props("allow=clipboard-read;clipboard-write")

            placeholder = (
                ui.column()
                .classes(
                    "absolute inset-0 items-center justify-center " "spore-studio-empty"
                )
                .style("display:none;gap:8px;")
            )
            state["placeholder"] = placeholder
            icon_name, title, body_text = _PLACEHOLDER_TEXT["waiting"]
            with placeholder:
                state["placeholder_icon"] = ui.icon(icon_name, size="2rem")
                state["placeholder_title"] = ui.label(title).classes("text-sm")
                state["placeholder_body"] = ui.label(body_text).classes(
                    "text-xs opacity-70"
                )
                ui.button(
                    "Retry",
                    icon="refresh",
                    on_click=lambda: _refresh_iframe(state),
                ).props("dense").classes("mt-2")

    def _poll_editor(remaining: int = 40) -> None:
        url = _editor_url()
        _refresh_iframe(state)
        if url or remaining <= 0:
            return
        layout_schedule(1.5, lambda: _poll_editor(remaining - 1), once=True)

    layout_schedule(0.5, lambda: _poll_editor(), once=True)


def _show_placeholder(state: Dict[str, Any], mode: str) -> None:
    """Show the placeholder over the iframe: "waiting" (no server) or "stuck" (no editor)."""
    placeholder = state.get("placeholder")
    if placeholder is None:
        return
    icon_name, title, body_text = _PLACEHOLDER_TEXT.get(mode, _PLACEHOLDER_TEXT["waiting"])
    icon_el = state.get("placeholder_icon")
    if icon_el is not None:
        icon_el.name = icon_name
    for key, text in (("placeholder_title", title), ("placeholder_body", body_text)):
        label = state.get(key)
        if label is not None:
            label.text = text
    state["placeholder_mode"] = mode
    placeholder.style("display:flex")


def _show_iframe(state: Dict[str, Any]) -> None:
    placeholder = state.get("placeholder")
    if placeholder is not None:
        placeholder.style("display:none")
    state["placeholder_mode"] = ""


def _watch_load(state: Dict[str, Any]) -> None:
    """After pointing the iframe at the editor: show "didn't load" unless it reports ready."""
    generation = int(state.get("load_gen") or 0) + 1
    state["load_gen"] = generation
    state["ready"] = False

    def check() -> None:
        if state.get("load_gen") == generation and not state.get("ready"):
            _show_placeholder(state, "stuck")

    layout_schedule(LOAD_TIMEOUT_S, check, once=True)


def _refresh_iframe(state: Dict[str, Any]) -> None:
    iframe = state.get("iframe")
    placeholder = state.get("placeholder")
    if iframe is None or placeholder is None:
        return
    url = _editor_url()
    if not url:
        iframe.props("src=")
        iframe.style("display:none")
        _show_placeholder(state, "waiting")
        return
    iframe.style("display:block")
    # Cache-bust so the iframe actually reloads when the URL is otherwise
    # unchanged — without this, calling props(src=...) with the same value
    # is a no-op and the "Reload editor" button silently does nothing.
    from urllib.parse import quote

    query = f"_cb={int(time.time() * 1000)}"
    pending = str(state.pop("pending_template", "") or "").strip()
    if pending:
        query += "&template=" + quote(pending)
    scene = str(state.pop("pending_scene", "") or "").strip()
    if scene:
        query += "&scene=" + quote(scene)
    guide = str(state.pop("pending_guide", "") or "").strip()
    if guide:
        query += "&guide=" + quote(guide)
    cache_busted = f"{url}?{query}"
    iframe.props(f'src="{cache_busted}"')
    _show_iframe(state)
    _watch_load(state)


def _open_externally(template: Optional[str] = None, scene: str = "") -> None:
    """Open the editor in the default browser, with ``template`` (default: the open one)."""
    url = _editor_url()
    if not url:
        from ...notification_engine import notify

        notify(
            "Spore Studio runs on the overlay server, which hasn't started yet.",
            type="warning",
            source="overlay_server",
            title="Spore Studio can't open yet",
            hint="Wait for the overlay server to start (see the footer), then try again.",
        )
        return
    # external=1 makes the editor show its messages in that browser tab
    # instead of sending them to the app window. The template open in the
    # app's editor opens there too.
    from urllib.parse import quote

    url = f"{url}?external=1"
    if template is None:
        template = str(_live_state.get("template") or "")
    template = template.strip()
    if template:
        url += "&template=" + quote(template)
    scene = str(scene or "").strip()
    if scene:
        url += "&scene=" + quote(scene)
    # Server-side webbrowser.open is the pattern used elsewhere in the app
    # (settings, help_browser, spotify) and is far more reliable than
    # ui.run_javascript("window.open(...)") which is async-only and gets
    # blocked by browser popup heuristics when not in a click-stack.
    try:
        webbrowser.open(url, new=2)
    except Exception as e:
        logger.warning("Failed to open Spore Studio externally: %s", e)
        from ...notification_engine import notify

        notify(
            "Spore Studio couldn't be opened in your default browser.",
            type="error",
            source="spore_studio",
            title="Couldn't open your browser",
            hint="Click Copy address and paste it into any browser on this computer.",
            details=f"{url}\n{type(e).__name__}: {e}",
            actions=[{"kind": "copy", "text": url, "label": "Copy address"}],
        )
