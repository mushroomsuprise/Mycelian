# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""App-wide keyboard shortcuts for the main window.

Ctrl+S (Windows / Linux) or Cmd+S (macOS) saves whatever is in front: an open
chatbot or connector editor first, otherwise the visible Alerts, Settings or
Source Settings form. Places that already handle the key themselves (the Database
explorer) call ``preventDefault`` and are left alone.

The browser side is one document listener (:data:`SHORTCUTS_HEAD_HTML`); it reports
through the page event ``layout_events.EVENT_SAVE_SHORTCUT`` so no element gains a
listener after the page is drawn.
"""

from __future__ import annotations

import logging
import re
from typing import Any, Callable, Optional

from . import layout_events

logger = logging.getLogger(__name__)

SHORTCUTS_HEAD_HTML = """
<script id="mycelian-shortcuts-js">
(function () {
  if (window.__mycelianShortcuts) return;
  window.__mycelianShortcuts = true;
  document.addEventListener('keydown', function (e) {
    if (e.defaultPrevented || e.altKey || e.repeat) return;
    if (!(e.metaKey || e.ctrlKey)) return;
    var k = e.key;
    if (k === 'k' || k === 'K') {
      e.preventDefault();
      if (typeof emitEvent === 'function') emitEvent('mycelian-palette', {});
      return;
    }
    if (k !== 's' && k !== 'S') return;
    e.preventDefault();
    if (typeof emitEvent === 'function') emitEvent('mycelian-save', {});
  });
  // F1 opens help for the page in front, like its Help button.
  document.addEventListener('keydown', function (e) {
    if (e.key !== 'F1' || e.defaultPrevented || e.altKey || e.ctrlKey || e.metaKey || e.shiftKey) return;
    e.preventDefault();
    if (typeof emitEvent === 'function') emitEvent('mycelian-help', { topic: '', context: true });
  });
  // Clickable divs/labels (ui_tooltip.clickable): Enter or Space clicks them.
  document.addEventListener('keydown', function (e) {
    if (e.defaultPrevented || e.altKey || e.ctrlKey || e.metaKey) return;
    if (e.key !== 'Enter' && e.key !== ' ') return;
    var t = e.target;
    if (!t || !t.hasAttribute || !t.hasAttribute('data-mclick')) return;
    e.preventDefault();
    t.click();
  });
  // Embedded editors (Spore Studio) report unsaved edits with postMessage. Only frames
  // inside this page are trusted, whatever their origin (the overlay server's port).
  window.addEventListener('message', function (e) {
    var d = e && e.data;
    if (!d || d.type !== 'mycelian-spore-dirty') return;
    var frames = document.querySelectorAll('iframe');
    var ours = false;
    for (var i = 0; i < frames.length; i++) { if (frames[i].contentWindow === e.source) { ours = true; break; } }
    if (!ours || typeof emitEvent !== 'function') return;
    emitEvent('mycelian-spore-dirty', { dirty: !!d.dirty, template: String(d.template || '').slice(0, 200) });
  });
  // The Spore Studio top bar asks the app to reload it or open it in the browser, and
  // reports that it loaded ("ready"), the same way. Template settings asks for a folder to
  // export the template into ("export-to"), and the home screen for the template packs ("packs")
  // or the import dialog ("import").
  window.addEventListener('message', function (e) {
    var d = e && e.data;
    if (!d || d.type !== 'mycelian-spore-host') return;
    var action = String(d.action || '');
    if (action !== 'ready' && action !== 'reload' && action !== 'open-external' && action !== 'export-to' && action !== 'packs' && action !== 'import') return;
    var frames = document.querySelectorAll('iframe');
    var ours = false;
    for (var i = 0; i < frames.length; i++) { if (frames[i].contentWindow === e.source) { ours = true; break; } }
    if (!ours || typeof emitEvent !== 'function') return;
    emitEvent('mycelian-spore-host', {
      action: action,
      template: String(d.template || '').slice(0, 200),
      scene: String(d.scene || '').slice(0, 200)
    });
  });
  // The Spore Studio rail's Help button asks for a help topic the same way.
  window.addEventListener('message', function (e) {
    var d = e && e.data;
    if (!d || d.type !== 'mycelian-open-help') return;
    var frames = document.querySelectorAll('iframe');
    var ours = false;
    for (var i = 0; i < frames.length; i++) { if (frames[i].contentWindow === e.source) { ours = true; break; } }
    if (!ours || typeof emitEvent !== 'function') return;
    emitEvent('mycelian-help', { topic: String(d.topic || '').slice(0, 80) });
  });
})();
</script>
"""


def _open_editor() -> Optional[Any]:
    """The chatbot or connector editor dialog that is open, if any."""
    for module_name in ("chatbot", "connectors"):
        try:
            module = __import__(f"modules.uiwindows.{module_name}", fromlist=["_active_editor"])
        except Exception:
            continue
        editor = getattr(module, "_active_editor", None)
        dialog = getattr(editor, "dialog", None)
        if dialog is not None and not getattr(dialog, "is_deleted", False) and getattr(dialog, "value", False):
            return editor
    return None


def _current_main_tab() -> str:
    try:
        from .help_system.contextual_help import get_current_tab_context

        return get_current_tab_context()[0] or ""
    except Exception:
        return ""


def _save_alerts() -> bool:
    from .uiwindows.alertsettings import alerts_have_unsaved_changes, save_active_alert

    if not alerts_have_unsaved_changes():
        return False
    save_active_alert(lambda *_args: None)
    return True


def _save_settings() -> bool:
    from .uiwindows.settings import settings_ui

    name = getattr(settings_ui, "_active_tab_name", "") or ""
    if not name or not settings_ui._tab_is_dirty(name):
        return False
    settings_ui.save_tab(name)
    return True


def _save_source_settings() -> bool:
    from .uiwindows.customsources import save_open_source_settings, source_settings_is_dirty

    if not source_settings_is_dirty():
        return False
    save_open_source_settings()
    return True


_TAB_SAVERS: dict[str, Callable[[], bool]] = {
    "Alerts": _save_alerts,
    "Settings": _save_settings,
    "Source Settings": _save_source_settings,
}


def handle_save_shortcut(_event: Any = None) -> str:
    """Save what is in front. Returns what was saved ("" when nothing needed saving)."""
    editor = _open_editor()
    if editor is not None:
        try:
            editor.save()
            return "editor"
        except Exception:
            logger.error("Save shortcut: editor save failed", exc_info=True)
            return ""
    tab = _current_main_tab()
    saver = _TAB_SAVERS.get(tab)
    if saver is None:
        return ""
    try:
        return tab if saver() else ""
    except Exception:
        logger.error("Save shortcut: saving %s failed", tab, exc_info=True)
        return ""


def _on_palette(event: Any) -> None:
    from .command_palette import open_palette

    open_palette(event)


def _on_spore_dirty(event: Any) -> None:
    from .uiwindows.spore_studio.editor_view import on_editor_dirty

    on_editor_dirty(event)


_HELP_TOPIC_RE = re.compile(r"^[a-z0-9_]{1,80}$")


def _on_spore_host(event: Any) -> None:
    from .uiwindows.spore_studio.editor_view import on_editor_host

    on_editor_host(event)


def _on_help(event: Any) -> None:
    """Open the help window (``EVENT_HELP``): at the topic an embedded editor asked for, or
    for F1 (``context``) at the help of the tab in front, as its Help button does."""
    args = getattr(event, "args", None)
    topic = str(args.get("topic") or "") if isinstance(args, dict) else ""
    if not _HELP_TOPIC_RE.match(topic):
        topic = ""
    try:
        if not topic and isinstance(args, dict) and args.get("context"):
            from .help_system import contextual_help

            target = contextual_help.get_help_target_for_tab(*contextual_help.get_current_tab_context())
            if target:
                contextual_help._open_help_target(target)
                return
        from .help_system.help_browser import show_help_browser

        show_help_browser(topic_id=topic or None)
    except Exception:
        logger.error("Could not open help for %r", topic, exc_info=True)


def install() -> None:
    """Route the page's save shortcut, editor dirty reports and help requests here (every page)."""
    layout_events.set_default(layout_events.EVENT_SAVE_SHORTCUT, handle_save_shortcut)
    layout_events.set_default(layout_events.EVENT_SPORE_DIRTY, _on_spore_dirty)
    layout_events.set_default(layout_events.EVENT_SPORE_HOST, _on_spore_host)
    layout_events.set_default(layout_events.EVENT_PALETTE, _on_palette)
    layout_events.set_default(layout_events.EVENT_HELP, _on_help)
