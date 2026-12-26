#!/usr/bin/env python3
# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Linux: keep the packaged app's library folder away from the programs it starts.

The packaged app runs with ``LD_LIBRARY_PATH`` pointing at its runtime folder, and every
program it starts inherits that: a browser opened for a link, the file manager, notify-send,
a connector's command, the update helper. They would load Mycelian's copies of libraries
instead of the system's and could fail to start.

Mycelian's own child processes (window, tray) do need it. They are started by
multiprocessing, not subprocess, so only ``subprocess`` is changed here.
"""

import os
import subprocess
import sys
from typing import Dict


def _packaged_linux() -> bool:
    return sys.platform.startswith("linux") and bool(getattr(sys, "frozen", False))


def system_env() -> Dict[str, str]:
    """A copy of the environment as it was before the packaged app changed it."""
    env = os.environ.copy()
    if _packaged_linux():
        original = env.pop("LD_LIBRARY_PATH_ORIG", None)
        if original:
            env["LD_LIBRARY_PATH"] = original
        else:
            env.pop("LD_LIBRARY_PATH", None)
    return env


def _starts_mycelian(args) -> bool:
    if isinstance(args, (str, bytes, os.PathLike)):
        return False
    first = next(iter(args), None)
    return first is not None and os.fspath(first) == sys.executable


def prepare() -> None:
    """Call once at startup, in every process, before anything starts a program."""
    if not sys.platform.startswith("linux"):
        return
    # pywebview tries GTK first, which is never there, and logs an error with a traceback.
    os.environ.setdefault("PYWEBVIEW_GUI", "qt")
    if not _packaged_linux() or getattr(subprocess.Popen.__init__, "_mycelian", False):
        return
    start = subprocess.Popen.__init__

    def __init__(self, args, *rest, **kwargs):
        # ``env`` given by the caller is left as it is (it is the 11th positional argument).
        if len(rest) < 10 and kwargs.get("env") is None and not _starts_mycelian(args):
            kwargs["env"] = system_env()
        start(self, args, *rest, **kwargs)

    __init__._mycelian = True
    subprocess.Popen.__init__ = __init__
