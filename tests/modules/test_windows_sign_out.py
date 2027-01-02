# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""modules/windows_sign_out.py: saving when Windows ends the session. Windows itself is a stand-in here."""

from __future__ import annotations

import ctypes
import logging
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from modules import shutdown, windows_sign_out as ws  # noqa: E402


class Function:
    """A function of a Windows library; ``calls`` keeps its arguments."""

    def __init__(self, act):
        self.act, self.calls = act, []

    def __call__(self, *args):
        self.calls.append(args)
        return self.act(*args)


@pytest.fixture
def windows(monkeypatch):
    """Windows that sends ``messages`` (number, wParam) to the window and then ends the loop."""
    w = SimpleNamespace(messages=[], answers=[], window=77, registered=None)

    def register(reference):
        w.registered = reference._obj
        return 1

    def get(*_args):
        for number, wparam in w.messages:
            w.answers.append(w.registered.lpfnWndProc(w.window, number, wparam, 0))
        return 0

    w.user32 = SimpleNamespace(
        DefWindowProcW=Function(lambda *a: 55), RegisterClassW=Function(register),
        CreateWindowExW=Function(lambda *a: w.window), GetMessageW=Function(get), DispatchMessageW=Function(lambda *a: 0))
    w.kernel32 = SimpleNamespace(GetModuleHandleW=Function(lambda name: 4), SetProcessShutdownParameters=Function(lambda *a: 1))
    monkeypatch.setattr(ctypes, "WinDLL", lambda name, **_kw: getattr(w, name), raising=False)
    monkeypatch.setattr(ctypes, "WINFUNCTYPE", ctypes.CFUNCTYPE, raising=False)
    monkeypatch.setattr(ctypes, "get_last_error", lambda: 5, raising=False)
    monkeypatch.setattr(ctypes, "WinError", lambda code: OSError(code, "no"), raising=False)
    return w


def test_saves_when_the_session_ends(windows):
    saved = []
    windows.messages = [(0x0001, 0), (ws.WM_QUERYENDSESSION, 0), (ws.WM_ENDSESSION, 1)]
    ws._run(lambda: saved.append(1))
    assert windows.answers == [55, 1, 0] and saved == [1]
    (args,) = windows.user32.CreateWindowExW.calls
    assert args[1] == ws._CLASS_NAME and args[8] is None  # top level, not message-only
    assert windows.kernel32.SetProcessShutdownParameters.calls == [(ws._SHUTDOWN_LEVEL, 0)]


def test_a_cancelled_sign_out_saves_nothing(windows):
    windows.messages = [(ws.WM_QUERYENDSESSION, 0), (ws.WM_ENDSESSION, 0)]
    ws._run(lambda: pytest.fail("saved"))
    assert windows.answers == [1, 0]


def test_a_failing_save_still_answers_windows(windows, caplog):
    windows.messages = [(ws.WM_ENDSESSION, 1)]
    with caplog.at_level(logging.ERROR, logger=ws.logger.name):
        ws._run(lambda: 1 / 0)
    assert windows.answers == [0] and "sign-out failed" in caplog.text


@pytest.mark.parametrize("broken", ["RegisterClassW", "CreateWindowExW"])
def test_no_window_is_only_logged(windows, caplog, broken):
    getattr(windows.user32, broken).act = lambda *a: 0
    with caplog.at_level(logging.WARNING, logger=ws.logger.name):
        ws._run(lambda: None)
    assert "Can't watch for a Windows sign-out" in caplog.text


@pytest.mark.parametrize("platform, started", [("win32", 1), ("darwin", 0), ("linux", 0)])
def test_only_watches_on_windows_and_once(monkeypatch, platform, started):
    runs = []
    monkeypatch.setattr(ws, "_thread", None)
    monkeypatch.setattr(ws.sys, "platform", platform)
    monkeypatch.setattr(ws, "_run", runs.append)
    ws.watch(print)
    ws.watch(print)
    if ws._thread is not None:
        ws._thread.join(3)
    assert runs == [print] * started


def test_the_save_writes_everything_once(monkeypatch):
    steps = []
    monkeypatch.setattr(shutdown, "_final_saves_started", False)
    monkeypatch.setattr(shutdown, "_final_saves_done", shutdown.threading.Event())
    monkeypatch.setattr(shutdown, "_run_registered_flushes", lambda: steps.append("flushes"))
    monkeypatch.setattr(shutdown, "_run_step", lambda name, func, timeout=0: steps.append(name))
    shutdown.save_before_sign_out()
    shutdown._run_final_saves()  # the window closes too
    assert steps == ["flushes", "statistics", "sqlite_checkpoint"]
