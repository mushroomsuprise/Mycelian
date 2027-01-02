# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""viewer_conversion: events from before viewer IDs get their viewer, safely, and names stay current."""

from __future__ import annotations

import json
import sqlite3
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from _statistics_env import make_env, old_database  # noqa: E402
from modules import viewer_conversion as vc  # noqa: E402
from modules.community_stats import active  # noqa: E402
from modules.statistics_insights import Insights, preset_range  # noqa: E402
from modules.statistics_jobs import Context  # noqa: E402

DAY = 86400.0


@pytest.fixture
def env(tmp_path, monkeypatch):
    e = make_env(tmp_path, monkeypatch)
    monkeypatch.setattr(vc, "_known_ids", lambda: list(e.known.items()))
    e.known, e.users, e.asked = {}, {}, []

    def helix(path, pairs):
        assert path == "/users"
        e.asked.append(pairs)
        return {"data": [u for u in e.users.values() if ("login", u["login"]) in pairs or ("id", u["id"]) in pairs]}

    monkeypatch.setattr(vc, "helix", helix)
    monkeypatch.setattr(vc, "twitch_ready", lambda: True)
    yield e
    e.close()


def user(uid, login, name=None, created="2015-01-01T00:00:00Z"):
    return {"id": uid, "login": login, "display_name": name or login, "created_at": created}


def context(mgr):
    return Context(mgr, threading.Event())


def viewers_of(env):
    conn = sqlite3.connect(env.db)
    try:
        return conn.execute("SELECT username, viewer FROM user_events ORDER BY id").fetchall()
    finally:
        conn.close()


def leaders(mgr):
    return [(r["username"], r["events"]) for r in Insights(mgr).leaders(preset_range("30d"), ["chat_message"])]


NOW = time.time()
CHAT = [("Ann", "chat_message", 1, NOW - 3 * DAY), ("ann", "chat_message", 1, NOW - 2 * DAY),
        ("Bob", "chat_message", 1, NOW - DAY), ("__system__", "poll_complete", 2, NOW - DAY)]


def test_old_events_get_their_viewer_and_a_later_rename_keeps_them(env, monkeypatch):
    monkeypatch.setattr(vc, "USERS_PER_CALL", 1)
    old_database(env.db, CHAT)
    env.users = {"1": user("1", "ann", "Ann")}
    mgr = env.make()
    assert leaders(mgr) == [("Ann", 2), ("Bob", 1)]  # works before the conversion too
    ctx = context(mgr)
    ctx.pause = lambda s: False
    assert vc.run(ctx) is None
    ann, bob = mgr.viewers.find("ann"), mgr.viewers.find("bob")
    assert [v for _n, v in viewers_of(env)] == [ann.key, ann.key, bob.key, None]
    assert (ann.user_id, bob.user_id) == ("1", "")
    mgr.increment_twitch_messages("Annabel", user_id="1", login="annabel")
    mgr._flush_pending_events()
    assert leaders(mgr) == [("Annabel", 3), ("Bob", 1)]
    assert (env.root / "data" / vc.COPY_NAME).is_file()


def test_the_copy_is_the_database_as_it_was(env):
    old_database(env.db, CHAT)
    vc.convert(env.make(), threading.Event())
    conn = sqlite3.connect(env.root / "data" / vc.COPY_NAME)
    assert conn.execute("SELECT COUNT(*), COUNT(viewer) FROM user_events").fetchone() == (4, 0)
    conn.close()


def test_no_copy_means_no_conversion(env, monkeypatch):
    old_database(env.db, CHAT)
    mgr = env.make()
    monkeypatch.setattr(vc.shutil, "disk_usage", lambda p: SimpleNamespace(free=10))
    assert vc.run(context(mgr)) is None
    assert {v for _n, v in viewers_of(env)} == {None} and env.asked == []
    assert env.notes == ["Older statistics still count viewers by name"]
    assert not list((env.root / "data").glob("*before*"))
    monkeypatch.undo()


def test_a_damaged_copy_is_not_kept(env, monkeypatch):
    old_database(env.db, CHAT)
    mgr = env.make()
    monkeypatch.setattr(vc.os, "replace", lambda a, b: (_ for _ in ()).throw(OSError("full")))
    assert not vc.convert(mgr, threading.Event())
    assert not list((env.root / "data").glob("*before*"))


def test_a_conversion_that_was_stopped_goes_on_at_the_next_start(env, monkeypatch):
    monkeypatch.setattr(vc, "BATCH", 2)
    old_database(env.db, [("Ann", "chat_message", 1, NOW - i) for i in range(5)] + CHAT[2:])
    mgr = env.make()
    stop = threading.Event()
    stop.wait = lambda s=None: stop.set()  # Mycelian closes after the first batch
    assert not vc.convert(mgr, stop)
    assert sum(v is not None for _n, v in viewers_of(env)) == 2 and not vc.is_done(mgr)
    assert leaders(mgr) == [("Ann", 5), ("Bob", 1)]
    again = env.make()
    assert vc.convert(again, threading.Event()) and vc.is_done(again)
    assert sum(v is None for _n, v in viewers_of(env)) == 1  # the app's own row
    assert leaders(again) == [("Ann", 5), ("Bob", 1)] and len(again.viewers) == 2


def test_viewers_known_only_from_their_totals_are_not_new(env):
    old_database(env.db, [])
    conn = sqlite3.connect(env.db)
    for name, category, data in (("OldFan", "chat.user_stats", {"first_seen": NOW - 400 * DAY, "last_seen": NOW - 300 * DAY}),
                                 ("OldFan", "quotes.user_stats", {"first_seen": NOW - 350 * DAY, "last_seen": NOW - 200 * DAY}),
                                 ("Winner", "giveaways.user_wins", {"wins": 2}), ("Odd", "chat.user_stats", ["x"])):
        conn.execute("INSERT INTO user_lifetime VALUES (?, ?, ?, ?)", (name.lower(), category, name, json.dumps(data)))
    conn.commit()
    conn.close()
    mgr = env.make()
    assert vc.convert(mgr, threading.Event())
    fan = mgr.viewers.find("oldfan")
    assert (fan.first_seen, fan.last_seen) == (NOW - 400 * DAY, NOW - 200 * DAY)
    for name in ("OldFan", "Winner", "Odd", "Somebody"):
        mgr.increment_twitch_messages(name, user_id=f"id-{name}", login=name.lower())
    mgr._flush_pending_events()
    assert {name: new for name, _since, new in active(mgr, preset_range("7d"))} == {
        "OldFan": False, "Winner": False, "Odd": False, "Somebody": True}


def test_a_new_database_needs_no_copy(env):
    mgr = env.make()
    assert vc.convert(mgr, threading.Event()) and vc.is_done(mgr)
    assert not list((env.root / "data").glob("*before*"))


def test_ids_that_are_known_already_are_used(env):
    old_database(env.db, CHAT)
    env.known = {"ann": "1"}
    mgr = env.make()
    vc.convert(mgr, threading.Event())
    assert mgr.viewers.by_id("twitch", "1").label == "Ann"


def test_a_name_taken_by_a_newer_account_is_not_the_old_viewer(env):
    old_database(env.db, CHAT)
    env.users = {"9": user("9", "bob", "Bob", created=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(NOW + DAY)))}
    mgr = env.make()
    vc.run(context_without_waiting(mgr))
    old = mgr.viewers.find("bob")
    assert old.gone and not old.user_id
    mgr.increment_twitch_messages("Bob", user_id="9", login="bob")
    mgr._flush_pending_events()
    assert sorted(leaders(mgr)) == [("Ann", 2), ("Bob", 1), ("Bob (former)", 1)]


def context_without_waiting(mgr):
    ctx = context(mgr)
    ctx.pause = lambda s: False
    return ctx


def test_a_renamed_viewer_who_does_not_chat_gets_the_new_name(env, monkeypatch):
    mgr = env.make()
    mgr.increment_twitch_messages("Ann", user_id="1", login="ann")
    env.users = {"1": user("1", "annabel", "Annabel")}
    monkeypatch.setattr(vc, "STALE_S", -60.0)
    ctx = context_without_waiting(mgr)
    ctx.pause = lambda s: True
    vc.look_up(ctx)
    assert env.asked == [[("id", "1")]] and mgr.viewers.find("ann").label == "Annabel"


def test_events_from_an_older_version_are_linked_later(env):
    mgr = env.make()
    vc.convert(mgr, threading.Event())
    mgr.increment_twitch_messages("Ann", user_id="1", login="ann")
    mgr._flush_pending_events()
    conn = sqlite3.connect(env.db)  # the older version writes without a viewer
    conn.execute("INSERT INTO user_events (username, event_type, amount, timestamp, username_lower) "
                 "VALUES ('Ann', 'chat_message', 1, ?, 'ann')", (NOW,))
    conn.commit()
    assert conn.execute("SELECT username, COUNT(*) FROM user_events GROUP BY username_lower").fetchall() == [("Ann", 2)]
    conn.close()
    again = env.make()
    vc.convert(again, threading.Event())
    assert leaders(again) == [("Ann", 2)] and len({v for _n, v in viewers_of(env)}) == 1


def test_twitch_not_answering_is_tried_again_soon(env, monkeypatch):
    old_database(env.db, CHAT)
    mgr = env.make()
    monkeypatch.setattr(vc, "helix", lambda *a: None)
    assert vc.run(context_without_waiting(mgr)) == vc.WAIT_FOR_TWITCH_S
    monkeypatch.setattr(vc, "twitch_ready", lambda: False)
    assert vc.run(context_without_waiting(mgr)) == vc.WAIT_FOR_TWITCH_S
    assert len(mgr.viewers.unchecked_names()) == 2
