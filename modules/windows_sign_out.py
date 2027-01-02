# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Windows only: save when the user signs out, restarts or shuts down with Mycelian open.

Windows tells this by sending messages to a program's windows. Mycelian's window belongs to another
process, so the main process, which holds the unsaved changes, would just be ended. It gets a
hidden window of its own here. macOS and Linux send a signal instead (see ``main.py``).
"""

from __future__ import annotations

import ctypes
import logging
import sys
import threading
from ctypes import wintypes
from typing import Any, Callable, Optional

logger = logging.getLogger(__name__)

WM_QUERYENDSESSION = 0x0011  # may Windows end the session?
WM_ENDSESSION = 0x0016  # it does (wParam 1), or somebody cancelled it (0)
# Programs are told from high to low; 0x280 is usual. This one goes before the window's process.
_SHUTDOWN_LEVEL = 0x2FF
_LRESULT = ctypes.c_ssize_t
_CLASS_NAME = "MycelianSignOutWatcher"

_thread: Optional[threading.Thread] = None


def watch(save: Callable[[], None]) -> None:
    """Call ``save`` when Windows ends the session. Does nothing on other systems."""
    global _thread
    if sys.platform != "win32" or _thread is not None:
        return
    _thread = threading.Thread(target=_run, args=(save,), name="WindowsSignOut", daemon=True)
    _thread.start()


def _run(save: Callable[[], None]) -> None:
    try:
        _message_loop(save)
    except Exception:
        logger.warning("Can't watch for a Windows sign-out; the last changes may be lost then", exc_info=True)


def _answer(message: int, wparam: int, save: Callable[[], None]) -> Optional[int]:
    """What to return for a window message; None: nothing special about it."""
    if message == WM_QUERYENDSESSION:
        return 1
    if message == WM_ENDSESSION:
        if wparam:
            try:
                save()  # Windows may end the process as soon as this returns
            except Exception:
                logger.error("Saving at the Windows sign-out failed", exc_info=True)
        return 0
    return None


def _message_loop(save: Callable[[], None]) -> None:
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    procedure = ctypes.WINFUNCTYPE(_LRESULT, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)

    class WindowClass(ctypes.Structure):
        _fields_ = [
            ("style", wintypes.UINT), ("lpfnWndProc", procedure), ("cbClsExtra", ctypes.c_int),
            ("cbWndExtra", ctypes.c_int), ("hInstance", wintypes.HINSTANCE), ("hIcon", wintypes.HANDLE),
            ("hCursor", wintypes.HANDLE), ("hbrBackground", wintypes.HANDLE), ("lpszMenuName", wintypes.LPCWSTR),
            ("lpszClassName", wintypes.LPCWSTR),
        ]

    _declare(user32.DefWindowProcW, _LRESULT, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
    _declare(user32.RegisterClassW, wintypes.ATOM, ctypes.POINTER(WindowClass))
    _declare(user32.CreateWindowExW, wintypes.HWND, wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
             ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.HWND, wintypes.HMENU,
             wintypes.HINSTANCE, wintypes.LPVOID)
    _declare(user32.GetMessageW, ctypes.c_int, ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT)
    _declare(user32.DispatchMessageW, _LRESULT, ctypes.POINTER(wintypes.MSG))
    _declare(kernel32.GetModuleHandleW, wintypes.HMODULE, wintypes.LPCWSTR)
    _declare(kernel32.SetProcessShutdownParameters, wintypes.BOOL, wintypes.DWORD, wintypes.DWORD)

    @procedure
    def on_message(hwnd, message, wparam, lparam):
        answer = _answer(message, wparam, save)
        return user32.DefWindowProcW(hwnd, message, wparam, lparam) if answer is None else answer

    window_class = WindowClass()
    window_class.lpfnWndProc = on_message
    window_class.hInstance = kernel32.GetModuleHandleW(None)
    window_class.lpszClassName = _CLASS_NAME
    if not user32.RegisterClassW(ctypes.byref(window_class)):
        raise ctypes.WinError(ctypes.get_last_error())
    # A normal window that is never shown: message-only windows aren't told about a sign-out.
    window = user32.CreateWindowExW(0, _CLASS_NAME, "Mycelian", 0, 0, 0, 0, 0, None, None, window_class.hInstance, None)
    if not window:
        raise ctypes.WinError(ctypes.get_last_error())
    if not kernel32.SetProcessShutdownParameters(_SHUTDOWN_LEVEL, 0):
        logger.debug("Windows kept the usual shutdown order")
    message = wintypes.MSG()
    while user32.GetMessageW(ctypes.byref(message), None, 0, 0) > 0:
        user32.DispatchMessageW(ctypes.byref(message))


def _declare(function: Any, result: Any, *arguments: Any) -> None:
    """64-bit handles get cut off without this."""
    function.restype = result
    function.argtypes = list(arguments)
