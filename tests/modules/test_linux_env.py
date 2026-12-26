#!/usr/bin/env python3
# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""modules/linux_env.py: programs the packaged Linux app starts get the system's libraries."""

from __future__ import annotations

import os
import subprocess
import sys

import pytest

from modules import linux_env as le


@pytest.fixture
def packaged(monkeypatch):
    """The packaged Linux app; records the environment programs are started with."""
    monkeypatch.setattr(le.sys, "platform", "linux")
    monkeypatch.setattr(le.sys, "frozen", True, raising=False)
    monkeypatch.setenv("LD_LIBRARY_PATH", "/opt/mycelian/runtime")
    monkeypatch.delenv("LD_LIBRARY_PATH_ORIG", raising=False)
    monkeypatch.setenv("PYWEBVIEW_GUI", "x")
    started = []

    def start(self, args, *rest, **kwargs):
        started.append((args, kwargs.get("env")))

    monkeypatch.setattr(subprocess.Popen, "__init__", start)
    monkeypatch.setattr(subprocess.Popen, "__del__", lambda self: None)
    return started


def test_system_env_gives_back_the_original(packaged, monkeypatch):
    assert "LD_LIBRARY_PATH" not in le.system_env()
    monkeypatch.setenv("LD_LIBRARY_PATH_ORIG", "/usr/mine")
    env = le.system_env()
    assert env["LD_LIBRARY_PATH"] == "/usr/mine" and "LD_LIBRARY_PATH_ORIG" not in env
    # The window and tray processes still need the app's own folder.
    assert os.environ["LD_LIBRARY_PATH"] == "/opt/mycelian/runtime"


def test_system_env_from_source_is_unchanged(monkeypatch):
    monkeypatch.delattr(le.sys, "frozen", raising=False)
    monkeypatch.setenv("LD_LIBRARY_PATH", "/mine")
    assert le.system_env() == dict(os.environ)


def test_only_other_programs_get_the_system_environment(packaged):
    le.prepare()
    le.prepare()  # each process calls it; twice must not wrap twice
    subprocess.Popen(["xdg-open", "https://example.com"])
    subprocess.Popen("echo hi", shell=True)
    subprocess.Popen([sys.executable, "--child"])
    subprocess.Popen(["tool"], env={"A": "1"})
    envs = [env for _, env in packaged]
    assert "LD_LIBRARY_PATH" not in envs[0] and envs[0]["PYWEBVIEW_GUI"] == "x"
    assert "LD_LIBRARY_PATH" not in envs[1]
    assert envs[2] is None and envs[3] == {"A": "1"}


def test_prepare_picks_the_qt_window(monkeypatch):
    monkeypatch.setattr(le.sys, "platform", "linux")
    monkeypatch.delattr(le.sys, "frozen", raising=False)
    monkeypatch.setenv("PYWEBVIEW_GUI", "")
    monkeypatch.delenv("PYWEBVIEW_GUI")
    le.prepare()
    assert os.environ["PYWEBVIEW_GUI"] == "qt"


@pytest.mark.parametrize("name", ["win32", "darwin"])
def test_other_systems_are_left_alone(monkeypatch, name):
    before = subprocess.Popen.__init__
    monkeypatch.setattr(le.sys, "platform", name)
    monkeypatch.setattr(le.sys, "frozen", True, raising=False)
    monkeypatch.delenv("PYWEBVIEW_GUI", raising=False)
    le.prepare()
    assert "PYWEBVIEW_GUI" not in os.environ and subprocess.Popen.__init__ is before
