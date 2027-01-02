# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Shared fakes and fixtures for the modules/youtube.py tests (not a test file itself)."""

from __future__ import annotations

import copy
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pytest

from modules import youtube as yt
from modules.dataobjects import _SECRET_FIELDS, YouTubeData


# --------------------------------------------------------------------------- fakes


class FakeState:
    """Mirrors StateManager's YouTube API: get returns a deep copy, update writes through."""

    def __init__(self, data=None, fail_get=False):
        self.data = data if data is not None else YouTubeData()
        self.fail_get = fail_get
        self.updates = []
        self.saves = 0
        self.set_calls = []
        self.initialized = 0

    def initialize(self):
        self.initialized += 1

    def get_youtube_data(self):
        if self.fail_get:
            raise RuntimeError("db down")
        return copy.deepcopy(self.data)

    def update_youtube_field(self, field, value):
        self.updates.append((field, value))
        if field in _SECRET_FIELDS["youtube_data"] and not value:
            return True  # a blank secret never replaces a stored one; clear_fields does that
        setattr(self.data, field, copy.deepcopy(value))
        return True

    def clear_fields(self, key, fields):
        assert key == "youtube_data"
        for name, value in fields.items():
            setattr(self.data, name, value)
        self.save_changes()
        return True

    def save_changes(self):
        self.saves += 1

    def set_youtube_data(self, d):
        self.set_calls.append(d)
        return True


class Resp:
    def __init__(self, status=200, payload=None, text="", json_error=None, headers=None):
        self.headers = headers or {}
        self.status_code = status
        self._payload = payload
        self.text = text
        self._json_error = json_error

    def json(self):
        if self._json_error is not None:
            raise self._json_error
        return self._payload


class FakeHTTP:
    """Routes requests.get/post to responses keyed by URL suffix (or a FIFO list)."""

    def __init__(self, routes=None):
        self.routes = routes or {}
        self.calls = []

    def _pick(self, url):
        for suffix, value in self.routes.items():
            if url.endswith(suffix):
                if isinstance(value, list):
                    value = value.pop(0) if len(value) > 1 else value[0]
                if isinstance(value, BaseException):
                    raise value
                return value
        raise AssertionError(f"unexpected URL {url}")

    def get(self, url, **kw):
        self.calls.append(("GET", url, kw))
        return self._pick(url)

    def post(self, url, **kw):
        self.calls.append(("POST", url, kw))
        return self._pick(url)


class FakeClock:
    def __init__(self, now=10_000.0):
        self.now = now
        self.sleeps = []

    def time(self):
        return self.now

    monotonic = time

    def sleep(self, s):
        self.sleeps.append(s)
        self.now += s

    def strftime(self, fmt):
        return "2026-01-01 00:00:00"


@pytest.fixture
def state(monkeypatch):
    st = FakeState()
    monkeypatch.setattr(yt, "state_manager", st)
    return st


@pytest.fixture
def creds(monkeypatch):
    from modules import api_credentials_manager as acm

    box = {"value": {}}

    def get():
        v = box["value"]
        if isinstance(v, BaseException):
            raise v
        return v

    monkeypatch.setattr(acm.api_credentials_manager, "get_youtube_credentials", get)
    return box


@pytest.fixture
def clock(monkeypatch):
    c = FakeClock()
    monkeypatch.setattr(yt, "time", c)
    return c


@pytest.fixture
def http(monkeypatch):
    def install(routes=None):
        f = FakeHTTP(routes)
        monkeypatch.setattr(yt.requests, "get", f.get)
        monkeypatch.setattr(yt.requests, "post", f.post)
        return f

    return install


@pytest.fixture(autouse=True)
def _no_browser(monkeypatch):
    opened = []
    monkeypatch.setattr(yt.webbrowser, "open", lambda url, *a, **k: opened.append(url) or True)
    return opened


@pytest.fixture
def notices(monkeypatch):
    from modules import notification_engine as ne

    got = []
    monkeypatch.setattr(ne, "notify", lambda *a, **k: got.append((a, k)))
    return got


@pytest.fixture
def client(state, creds, clock):
    c = yt.YouTubeClient()
    state.updates.clear()
    state.saves = 0
    return c

CID = "UC" + "a" * 22  # a valid 24-char channel id


def quota_403():
    return Resp(403, {"error": {"errors": [{"reason": "quotaExceeded"}]}}, text="quota")
