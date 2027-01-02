# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""
Bridge NiceGUI native window_args into the webview subprocess (Windows spawn).

The native window runs in a separate process that imports a fresh ``nicegui.core.app``;
``app.native.window_args`` set in the main process is not visible there. This module
patches ``nicegui.native.native_mode._open_window`` so JSON in the environment
``MYCELIAN_NATIVE_WINDOW_ARGS`` is merged into ``core.app.native.window_args`` before
``webview.create_window`` runs.

It also owns the close-to-tray interception. NiceGUI deliberately does not bridge
pywebview's ``closing`` event across the process boundary, because vetoing a close
needs a synchronous answer. So the veto has to be decided inside the webview process:
we wrap ``webview.create_window`` to attach a ``closing`` handler that returns ``False``
(cancelling the close) whenever tray mode is on, and reports the click to the main
process as a custom native event. The main process then decides between hiding to the
tray and quitting.

Two helpers are attached to the window instance so the main process can drive that
state. NiceGUI's window method executor resolves calls with ``getattr(window, name)``,
so pushing ``mycelian_set_tray_mode`` or ``mycelian_allow_close`` onto its existing
``method_queue`` is enough to reach them; no extra IPC channel is needed.

The replacement must be a **module-level** function so multiprocessing spawn can pickle
``Process(target=native_mode._open_window, ...)`` on Windows (nested functions are not picklable).
"""

from __future__ import annotations

import inspect
import json
import logging
import os
import sys

logger = logging.getLogger(__name__)

_MYCELIAN_NATIVE_ENV = "MYCELIAN_NATIVE_WINDOW_ARGS"
_MYCELIAN_TRAY_MODE_ENV = "MYCELIAN_TRAY_MODE"
_PATCH_ATTR = "_mycelian_native_window_bridge"
_ORIG_ATTR = "_mycelian_orig_open_window"
_CREATE_PATCH_ATTR = "_mycelian_create_window_patched"
_ORIG_CREATE_ATTR = "_mycelian_orig_create_window"

# Subprocess-local state. Only ever touched inside the webview process.
_tray_mode = False
_allow_close = False
# Set by the main process while there are unsaved edits (modules/unsaved_work.py).
_close_guard = False
_event_sender = None
_app_url = ""


def _merge_window_args_from_env() -> None:
    raw = os.environ.get(_MYCELIAN_NATIVE_ENV, "")
    if not raw.strip():
        return
    try:
        extra = json.loads(raw)
    except json.JSONDecodeError:
        logger.warning("Invalid %s JSON; ignoring native window overrides", _MYCELIAN_NATIVE_ENV)
        return
    if not isinstance(extra, dict):
        return
    from nicegui import core

    for key, val in extra.items():
        if key == "min_size" and isinstance(val, list):
            val = tuple(val)
        core.app.native.window_args[key] = val


def _send_native_event(event_type: str, **args) -> None:
    """Push a custom event to the main process over NiceGUI's existing event pipe."""
    if _event_sender is None:
        return
    try:
        _event_sender.send({"type": event_type, "args": args})
    except (OSError, BrokenPipeError, ValueError):
        pass


def _is_app_quit_request() -> bool:
    """True when the pending close came from quitting the app, not the close button.

    On macOS the Quit menu item, Cmd+Q and Dock > Quit all land in
    ``BrowserView.AppDelegate.applicationShouldTerminate_``, which asks the very same
    ``closing`` event as the window's red X. Vetoing indiscriminately therefore makes
    the application impossible to quit. ``closing`` is emitted synchronously
    (``should_lock=True``), so the originating backend frame is still on our stack and
    tells the two apart.
    """
    try:
        frame = sys._getframe(1)
        while frame is not None:
            if frame.f_code.co_name == "applicationShouldTerminate_":
                return True
            frame = frame.f_back
    except Exception:
        pass
    return False


def _on_window_closing():
    """pywebview ``closing`` handler. Returning ``False`` cancels the close.

    Every backend (cocoa, winforms, gtk, qt) treats a ``False`` from any handler as
    "cancel", so this is the one place that can stop the window from being destroyed.
    """
    if _allow_close:
        return None
    app_quit = _is_app_quit_request()
    if _close_guard:
        # Unsaved edits: hold the close (or Cmd+Q) and let the main process ask first.
        _send_native_event("mycelian_close_requested", app_quit=app_quit)
        return False
    if not _tray_mode:
        return None
    if app_quit:
        # A real quit. Let it through and tell the main process to tear down, or the
        # window would vanish while every background service kept running.
        _send_native_event("mycelian_quit_requested")
        return None
    _send_native_event("mycelian_close_requested")
    return False


_MACOS_POLICY_REGULAR = 0  # NSApplicationActivationPolicyRegular
_MACOS_POLICY_ACCESSORY = 1  # NSApplicationActivationPolicyAccessory


def _set_macos_dock_visible(visible: bool) -> None:
    """Show or hide the Dock icon of the process that owns the window.

    Hiding the window alone leaves the Dock icon behind, and clicking it makes macOS
    order the window back on screen behind our back — showing the blank page we parked
    it on. Dropping to accessory policy removes the icon, so the tray becomes the only
    way back in and that path cannot be reached.
    """
    if sys.platform != "darwin":
        return
    try:
        import AppKit
        from PyObjCTools import AppHelper

        app = AppKit.NSApplication.sharedApplication()
        policy = _MACOS_POLICY_REGULAR if visible else _MACOS_POLICY_ACCESSORY

        def _apply() -> None:
            app.setActivationPolicy_(policy)
            if visible:
                app.activateIgnoringOtherApps_(True)

        # Activation policy is main-thread only, and this runs on NiceGUI's window
        # method executor thread.
        AppHelper.callAfter(_apply)
    except Exception as e:
        logger.warning("native_window_bridge: could not change Dock visibility: %s", e)


def _suppress_esm_warning(window) -> None:
    """Drop NiceGUI's "Vue failed to load" check.

    NiceGUI probes for Vue on every ``loaded`` event. Minimizing parks the window on
    ``about:blank`` deliberately, so that probe fails every time and logs an alarming
    error about an unsupported browser engine. The check has already served its purpose
    on the first real page load.
    """
    try:
        handlers = window.events.loaded._items
    except Exception:
        return
    for handler in list(handlers):
        if getattr(handler, "__name__", "") == "check":
            module = getattr(handler, "__module__", "")
            if module.startswith("nicegui"):
                handlers.remove(handler)


def _guard_nicegui_bind_drop(window) -> None:
    """Swap NiceGUI's ``bind_drop`` loaded-handler for one that tolerates a dead DOM.

    ``bind_drop`` reads ``window.dom.document`` on every ``loaded`` event. On
    ``about:blank`` (minimize parks the window there) and while WebView2 tears the
    window down, the DOM query returns nothing and pywebview logs
    ``'NoneType' object is not iterable`` with a traceback. The app does not use
    native file drops (connectors use a plain DOM listener), so a failure here is
    harmless and only worth a debug line.
    """
    try:
        handlers = window.events.loaded._items
    except Exception:
        return
    for handler in list(handlers):
        if getattr(handler, "__name__", "") != "bind_drop":
            continue
        if not str(getattr(handler, "__module__", "")).startswith("nicegui"):
            continue

        def safe_bind_drop(_orig=handler) -> None:
            try:
                _orig()
            except Exception as e:
                logger.debug("native_window_bridge: bind_drop skipped: %s", e)

        safe_bind_drop.__name__ = "mycelian_safe_bind_drop"
        try:
            # Replace in place: pywebview runs loaded handlers in list order on one
            # thread, so this takes effect for the handler that runs next.
            handlers[handlers.index(handler)] = safe_bind_drop
        except ValueError:
            pass


# ----- Side windows -----
#
# Help and Clips open in native windows of their own, owned by this same webview process, so
# they share the app's Dock icon and quit with it. They are created with the original
# ``create_window`` (no close veto: closing one never goes to the tray). Geometry is reported
# back to the main process (``modules/side_window.py``), which stores it in AppSettings and
# hands it back the next time the window opens.

_GEOMETRY_DEBOUNCE_SEC = 0.6
_MACOS_FULLSCREEN_STYLE = 1 << 14  # NSWindowStyleMaskFullScreen


def _view_of(window):
    return window.gui.BrowserView.instances.get(window.uid)


def _is_fullscreen(window) -> bool:
    """Whether the window fills the screen now, also when the user did that without us."""
    view = _view_of(window)
    if sys.platform == "darwin":
        # pywebview only counts its own toggles; the green button and Ctrl+Cmd+F bypass it.
        view.is_fullscreen = bool(view.window.styleMask() & _MACOS_FULLSCREEN_STYLE)
    return bool(view.is_fullscreen)


def _is_minimized(window) -> bool:
    try:
        view = _view_of(window)
        if sys.platform == "win32":
            return str(view.WindowState) == "Minimized"
        if hasattr(view, "isMinimized"):  # Qt
            return bool(view.isMinimized())
    except Exception:
        pass
    return True  # not known, and restoring a window that isn't minimized does nothing there


def _bring_to_front(window) -> None:
    if _is_minimized(window):  # elsewhere "restore" would also undo maximized (Windows, Qt)
        try:
            window.restore()
        except Exception:
            pass
    try:
        window.show()
    except Exception:
        pass
    if sys.platform == "darwin":
        try:
            import AppKit
            from PyObjCTools import AppHelper

            AppHelper.callAfter(
                lambda: AppKit.NSApplication.sharedApplication().activateIgnoringOtherApps_(True)
            )
        except Exception:
            pass


def _screen_areas() -> list:
    """(x, y, width, height) of each screen, counted from the top left of the first one."""
    import webview

    screens = list(webview.screens)
    areas = []
    for screen in screens:
        x, y, width, height = int(screen.x), int(screen.y), int(screen.width), int(screen.height)
        if sys.platform == "darwin":  # macOS counts upwards from the bottom of the first screen
            y = int(screens[0].height) - y - height
        areas.append((x, y, width, height))
    return areas


def _geometry_on_screen(geometry: dict) -> bool:
    """True when the saved top-left corner lands on a connected screen.

    A monitor that was unplugged since the last session would otherwise open the window
    somewhere the user cannot see or reach it.
    """
    try:
        x, y = int(geometry["x"]), int(geometry["y"])
        width = int(geometry.get("width") or 0)
        for sx, sy, swidth, sheight in _screen_areas():
            if sx <= x + max(width // 2, 1) < sx + swidth and sy <= y + 20 < sy + sheight:
                return True
    except Exception:
        return False
    return False


def _place_at(x, y, width) -> dict:
    """``create_window`` arguments that open a window at a saved position, or nothing when that
    spot is on no connected screen (the system picks a place then)."""
    if not _geometry_on_screen({"x": x, "y": y, "width": width}):
        return {}
    place = {"x": int(x), "y": int(y)}
    if sys.platform != "win32":
        import webview

        # pywebview counts from a screen here: on macOS the one the user works on right now,
        # on Linux the main one, which isn't at 0,0 with another screen to its left.
        first = webview.screens[0]
        place["screen"] = first
        if sys.platform != "darwin":
            place["x"] -= int(first.x)
            place["y"] -= int(first.y)
    return place


def _position(window, x, y) -> tuple:
    """Where the window is, counted from the top left of the first screen.

    pywebview counts from the top of the screen the window is on (macOS), which puts a window
    on a second screen of another height in the wrong place the next time.
    """
    if sys.platform != "darwin":
        return x, y
    try:
        import AppKit

        frame = window.native.frame()
        top = AppKit.NSScreen.screens()[0].frame().size.height
        return frame.origin.x, top - frame.origin.y - frame.size.height
    except Exception:
        return x, y


class SideWindow:
    """One kind of window beside the main one. Lives in the webview process.

    ``reload``: opening it again loads the new address. Without it an open window only comes
    to the front, so what plays there goes on.
    """

    def __init__(self, name: str, title: str, size: tuple, min_size: tuple, *, reload: bool) -> None:
        self.name, self.title, self.size, self.min_size, self.reload = name, title, size, min_size, reload
        self.window = None
        self.geometry: dict = {}
        self._reported: dict = {}
        self._timer = None
        self._fullscreen_by_us = False
        self._maximize_after = False  # Windows forgets that the window was maximized

    def open(self, url: str, options: dict | None = None) -> None:
        """Open the window at ``url``, or bring the existing one forward.

        ``options`` may carry ``title``, ``width``, ``height``, ``x``, ``y`` and
        ``background_color`` (hex). Missing or off-screen positions let the OS place it.
        """
        import webview

        options = dict(options or {})
        if self.window is not None:
            try:
                if url and self.reload:
                    self.window.load_url(url)
                _bring_to_front(self.window)
                return
            except Exception as e:
                logger.debug("native_window_bridge: %s window reuse failed, recreating: %s", self.name, e)
                self.window = None

        width = max(int(options.get("width") or self.size[0]), self.min_size[0])
        height = max(int(options.get("height") or self.size[1]), self.min_size[1])
        kwargs = {
            "title": options.get("title") or self.title,
            "url": url,
            "width": width,
            "height": height,
            "resizable": True,
            "min_size": self.min_size,
            "text_select": True,
        }
        if options.get("background_color"):
            kwargs["background_color"] = options["background_color"]
        if options.get("x") is not None and options.get("y") is not None:
            kwargs.update(_place_at(options["x"], options["y"], width))

        create = getattr(webview, _ORIG_CREATE_ATTR, None) or webview.create_window
        window = create(**kwargs)
        if window is None:
            return
        self.window = window
        self._fullscreen_by_us = self._maximize_after = False
        self.geometry = {"width": width, "height": height}
        if "x" in kwargs:
            self.geometry.update(x=int(options["x"]), y=int(options["y"]))
        self._reported = dict(self.geometry)

        try:
            window.events.resized += lambda w, h: self._changed(width=w, height=h)
            window.events.moved += self._moved
            window.events.closed += self._closed
        except Exception as e:
            logger.debug("native_window_bridge: could not attach %s window events: %s", self.name, e)

    def focus(self) -> None:
        if self.window is not None:
            _bring_to_front(self.window)

    def close(self) -> None:
        window = self.window
        if window is None:
            return
        try:
            window.destroy()
        except Exception:
            pass

    # ----- size and position

    def _moved(self, x, y) -> None:
        x, y = _position(self.window, x, y)
        self._changed(x=x, y=y)

    def _changed(self, **changes) -> None:
        import threading

        self.geometry.update({k: int(v) for k, v in changes.items() if v is not None})
        if self._timer is not None:
            self._timer.cancel()
        self._timer = threading.Timer(_GEOMETRY_DEBOUNCE_SEC, self._report)
        self._timer.daemon = True
        self._timer.start()

    def _fills_screen(self) -> bool:
        if self._fullscreen_by_us:
            return True
        try:
            return _is_fullscreen(self.window)
        except Exception:
            return False  # closed already

    def _report(self) -> None:
        if self._fills_screen():
            self.geometry = dict(self._reported)  # the next time it opens as it was before
        elif self.geometry:
            self._reported = dict(self.geometry)
            _send_native_event(f"mycelian_{self.name}_geometry", **self.geometry)

    def _closed(self) -> None:
        if self._timer is not None:
            self._timer.cancel()
            self._timer = None
        self._report()
        self.window = None
        self._fullscreen_by_us = self._maximize_after = False
        _send_native_event(f"mycelian_{self.name}_closed")

    # ----- full screen
    #
    # The web views have no full screen for a single element (macOS) or only fill the window with
    # it (WebView2), so the page fills the window and the window itself goes full screen.

    def fullscreen(self, on: bool) -> None:
        """Enter full screen, or leave it. A window that was full screen before stays that way."""
        window = self.window
        if window is None:
            return
        try:
            now = _is_fullscreen(window)
            if on and not now:
                self._maximize_after = sys.platform == "win32" and str(_view_of(window).WindowState) == "Maximized"
                self._fullscreen_by_us = True
                window.toggle_fullscreen()
            elif not on:
                if now and self._fullscreen_by_us:
                    window.toggle_fullscreen()
                    if self._maximize_after:
                        window.maximize()
                self._fullscreen_by_us = self._maximize_after = False
        except Exception as e:
            self._fullscreen_by_us = self._maximize_after = False
            logger.warning("native_window_bridge: could not change full screen: %s", e)


HELP_WINDOW = SideWindow("help", "Mycelian Help", (1100, 800), (720, 480), reload=True)
CLIPS_WINDOW = SideWindow("clips", "Mycelian Clips", (1240, 860), (560, 480), reload=False)
SIDE_WINDOWS = (HELP_WINDOW, CLIPS_WINDOW)


def close_side_windows() -> None:
    for side in SIDE_WINDOWS:
        side.close()


def _attach_tray_hooks(window) -> None:
    """Wire the close veto and the main-process control helpers onto the window."""

    def mycelian_set_tray_mode(enabled) -> None:
        global _tray_mode
        _tray_mode = bool(enabled)

    def mycelian_allow_close() -> None:
        global _allow_close
        _allow_close = True

    def mycelian_set_close_guard(enabled) -> None:
        global _close_guard
        _close_guard = bool(enabled)

    def mycelian_set_dock_visible(visible) -> None:
        _set_macos_dock_visible(bool(visible))

    def mycelian_prepare_for_blank() -> None:
        _suppress_esm_warning(window)

    def mycelian_force_quit() -> None:
        """Drop the close veto and tear the window down in this process.

        ``destroy()`` is scheduled onto the cocoa runloop and goes through the same
        ``closing`` handler as the red X. Clearing the veto here, in the same executor
        turn, is what makes a tray Quit actually close a visible window. Hide first so
        the window leaves the screen even if that scheduled close is delayed.
        """
        global _allow_close, _tray_mode
        _allow_close = True
        _tray_mode = False
        close_side_windows()
        try:
            window.hide()
        except Exception:
            pass
        try:
            window.destroy()
        except Exception:
            pass

    try:
        window.events.closing += _on_window_closing
        window.mycelian_set_tray_mode = mycelian_set_tray_mode
        window.mycelian_allow_close = mycelian_allow_close
        window.mycelian_set_close_guard = mycelian_set_close_guard
        window.mycelian_set_dock_visible = mycelian_set_dock_visible
        window.mycelian_prepare_for_blank = mycelian_prepare_for_blank
        window.mycelian_force_quit = mycelian_force_quit
        window.mycelian_bring_to_front = lambda: _bring_to_front(window)
        # The side windows live in this process too; the main window is only the mailbox.
        for side in SIDE_WINDOWS:
            setattr(window, f"mycelian_open_{side.name}_window", side.open)
            setattr(window, f"mycelian_focus_{side.name}_window", side.focus)
            setattr(window, f"mycelian_close_{side.name}_window", side.close)
            setattr(window, f"mycelian_fullscreen_{side.name}_window", side.fullscreen)
    except Exception as e:
        logger.error("native_window_bridge: could not attach tray hooks: %s", e)
        return

    # webview.start() only returns once every window is gone, so an open side window
    # would keep the app alive after the main window closed.
    try:
        window.events.closed += close_side_windows
    except Exception as e:
        logger.debug("native_window_bridge: could not attach side window close hook: %s", e)

    def _on_shown_or_restored() -> None:
        # Dock / taskbar / Alt-Tab can order a hidden start-minimized window on
        # screen while it still shows about:blank. Tell the main process to restore.
        _send_native_event("mycelian_window_shown")

    for _event_name in ("shown", "restored"):
        ev = getattr(getattr(window, "events", None), _event_name, None)
        if ev is not None:
            try:
                ev += _on_shown_or_restored
            except Exception as e:
                logger.debug(
                    "native_window_bridge: could not attach %s handler: %s",
                    _event_name,
                    e,
                )

    # Registered here, before NiceGUI's _open_window adds bind_drop, so it runs
    # first on every loaded event and can wrap bind_drop before it fires.
    try:
        window.events.loaded += lambda: _guard_nicegui_bind_drop(window)
    except Exception as e:
        logger.debug("native_window_bridge: could not attach bind_drop guard: %s", e)

    _send_native_event("mycelian_window_ready", url=_app_url)


def _create_window_with_tray_hooks(*args, **kwargs):
    import webview

    orig = getattr(webview, _ORIG_CREATE_ATTR, None)
    if orig is None:
        raise RuntimeError("native_window_bridge: original create_window not installed")
    if kwargs.get("x") is not None and kwargs.get("y") is not None:
        place = _place_at(kwargs.pop("x"), kwargs.pop("y"), kwargs.get("width"))
        kwargs.update(place)
    window = orig(*args, **kwargs)
    if window is not None:
        _attach_tray_hooks(window)
    return window


def _patch_create_window() -> None:
    import webview

    if getattr(webview, _CREATE_PATCH_ATTR, False):
        return
    setattr(webview, _ORIG_CREATE_ATTR, webview.create_window)
    webview.create_window = _create_window_with_tray_hooks
    setattr(webview, _CREATE_PATCH_ATTR, True)


def _capture_open_window_context(orig, args, kwargs) -> None:
    """Pull ``event_sender`` and the real application URL out of the call.

    Bound by name rather than by position: the signature of ``_open_window`` has
    already changed once between NiceGUI majors.
    """
    global _event_sender, _app_url

    try:
        bound = inspect.signature(orig).bind(*args, **kwargs)
        bound.apply_defaults()
    except TypeError as e:
        logger.warning("native_window_bridge: could not bind _open_window args: %s", e)
        return

    _event_sender = bound.arguments.get("event_sender")

    protocol = bound.arguments.get("protocol") or "http"
    host = bound.arguments.get("host")
    port = bound.arguments.get("port")
    if host and port:
        try:
            from nicegui import helpers

            _app_url = helpers.format_url(protocol, host, port)
        except Exception:
            _app_url = f"{protocol}://{host}:{port}/"


def _open_window_with_mycelian_env(*args, **kwargs):
    """Wrapper for ``nicegui.native.native_mode._open_window`` (must stay module-level for pickle).

    The positional signature of ``_open_window`` changed between NiceGUI 2.x and 3.x
    (3.x prepends ``protocol`` and adds ``event_sender``/``favicon``). To stay robust
    across versions we accept ``*args``/``**kwargs`` and forward them unchanged to the
    original implementation after merging native window args from the environment.
    """
    global _tray_mode

    import nicegui.native.native_mode as nm

    # Parent calls install() before ui.run. The spawned webview child re-imports
    # this module without that call, so stash the original _open_window here too.
    _install_patch()

    _merge_window_args_from_env()
    orig = getattr(nm, _ORIG_ATTR, None)
    if orig is None:
        raise RuntimeError("native_window_bridge: original _open_window not installed")

    # Seed the veto from the environment so the close button behaves correctly even if
    # the window is closed before the main process pushes the current setting.
    _tray_mode = os.environ.get(_MYCELIAN_TRAY_MODE_ENV, "").strip() == "1"

    _capture_open_window_context(orig, args, kwargs)
    from .linux_webview import install as install_linux_webview

    install_linux_webview()
    try:
        _patch_create_window()
    except Exception as e:
        logger.error("native_window_bridge: create_window patch failed: %s", e)

    return orig(*args, **kwargs)


def _install_patch() -> None:
    try:
        import nicegui.native.native_mode as nm
    except Exception as e:
        logger.debug("NiceGUI native_mode not importable; skipping native bridge: %s", e)
        return

    if getattr(nm, _PATCH_ATTR, False):
        return

    setattr(nm, _ORIG_ATTR, nm._open_window)
    nm._open_window = _open_window_with_mycelian_env
    setattr(nm, _PATCH_ATTR, True)


def install() -> None:
    """Patch NiceGUI native_mode before ``ui.run(native=True)`` spawns the webview."""
    _install_patch()
