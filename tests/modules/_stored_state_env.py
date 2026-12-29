# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""A database that can be unreadable, for the tests of features built on modules/stored_state.py."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from modules import database_manager, stored_state


@pytest.fixture
def db(monkeypatch):
    """A database that can be unreadable. ``writes`` lists every path that was written."""
    fake = SimpleNamespace(store={}, readable=True, writes=[], reads=0, threads=[])

    def get(path):
        fake.reads += 1
        return (fake.store.get(path), True) if fake.readable else ({}, False)

    def put(path, data):
        fake.writes.append(path)
        fake.store[path] = data
        return True

    monkeypatch.setattr(database_manager, "get_data_checked", get)
    monkeypatch.setattr(database_manager, "set_data", put)
    monkeypatch.setattr(stored_state, "_unread", type(stored_state._unread)())
    monkeypatch.setattr(stored_state, "_retry_thread", None)

    class NoThread:
        def __init__(self, **kw):
            fake.threads.append(kw["target"])

        def start(self):
            pass

    monkeypatch.setattr(stored_state, "threading", SimpleNamespace(Thread=NoThread))  # tests call retry_unread() themselves
    return fake
