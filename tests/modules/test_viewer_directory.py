# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""viewer_directory: who is who in the statistics. Renames, reused names, the same name on two
platforms, combining, and the shared SQL that groups events by viewer."""

from __future__ import annotations

import json
import sqlite3

import pytest

from modules import viewer_directory as vd
from modules.viewer_directory import ViewerDirectory

DAY = 86400.0


class Clock:
    now = 1_000_000.0

    def __call__(self):
        return self.now


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def people(clock):
    return ViewerDirectory(clock)


@pytest.fixture
def conn():
    c = sqlite3.connect(":memory:")
    c.execute("CREATE TABLE user_events (id INTEGER PRIMARY KEY, username TEXT, event_type TEXT, amount REAL, "
              "alert_name TEXT, timestamp REAL, username_lower TEXT)")
    c.execute("CREATE TABLE user_lifetime (username_lower TEXT, category TEXT, username TEXT, data_json TEXT, "
              "PRIMARY KEY (username_lower, category))")
    vd.create_tables(c.cursor())
    yield c
    c.close()


def store(conn, people):
    ViewerDirectory.write_pending(conn, people.take_pending())


def event(conn, name, viewer=None, amount=1.0, ts=1.0, platform=""):
    conn.execute("INSERT INTO user_events (username, event_type, amount, timestamp, username_lower, viewer, platform) "
                 "VALUES (?, 'bit', ?, ?, ?, ?, ?)", (name, amount, ts, name.lower(), viewer.key if viewer else None, platform))


def board(conn, where="1", params=()):
    return conn.execute(f"SELECT username, n, total FROM {vd.by_viewer(where)} ORDER BY total DESC, username", params).fetchall()


# ----- one person, one viewer -----


def test_a_renamed_viewer_stays_one_viewer(people):
    ann = people.resolve("Ann", "1", "ann", "twitch")
    again = people.resolve("AnnTheGreat", "1", "annthegreat", "twitch")
    assert again is ann and ann.label == "AnnTheGreat" and len(people) == 1
    assert people.find("ann") is ann and people.find(" ANNTHEGREAT ") is ann
    assert people.past_names(ann) == ["Ann"]
    assert people.renames == 1


def test_a_reused_name_stays_two_viewers(people):
    first = people.resolve("Bob", "1", "bob", "twitch")
    second = people.resolve("Bob", "2", "bob", "twitch")
    assert first is not second
    assert (first.label, second.label) == ("Bob (former)", "Bob")
    assert people.find("bob") is second
    # The next message shows the first one's new name, and the made-up label goes away.
    people.resolve("Bobby", "1", "bobby", "twitch")
    assert first.label == "Bobby"


def test_the_same_name_on_two_platforms_stays_two_viewers(people):
    twitch = people.resolve("Bob", "1", "bob", "twitch")
    kick = people.resolve("Bob", "1", "", "kick")
    assert twitch is not kick and (twitch.label, kick.label) == ("Bob", "Bob (Kick)")
    # Kick's gifts and follows come with a name only.
    assert people.resolve("bob", platform="kick") is kick
    assert people.resolve("BOB", platform="twitch") is twitch
    assert people.resolve("bob") is twitch


def test_a_name_only_viewer_gets_an_id_when_one_turns_up(people):
    people.add_names([("Ann", 10.0, 20.0)])
    old = people.find("ann")
    assert people.resolve("Ann", "1", "ann", "twitch") is old and old.user_id == "1" and old.first_seen == 10.0


def test_a_kick_viewer_takes_over_an_old_name_only_after_twitch_said_no(people):
    people.add_names([("Ann", 10.0, 20.0), ("Ben", 10.0, 20.0)])
    assert people.resolve("Ann", "7", "", "kick") is not people.find("ann")
    people.not_on_twitch(people.find("ben"))
    assert people.resolve("Ben", "8", "", "kick") is people.find("ben")


def test_a_name_somebody_had_before_is_not_theirs_any_more(people):
    ann = people.resolve("Ann", "1", "ann", "twitch")
    people.resolve("Zoe", "1", "zoe", "twitch")
    assert people.resolve("Ann", platform="twitch") is not ann


@pytest.mark.parametrize("name", ["", None, "  ", vd.SYSTEM_USERNAME])
def test_the_app_itself_is_not_a_viewer(people, name):
    assert people.resolve(name) is None and len(people) == 0


def test_anonymous_gifts_never_get_an_id(people):
    anon = people.resolve("Anonymous", "274598607", "ananonymousgifter", "twitch")
    assert anon.user_id == "" and people.unchecked_names() == []


# ----- asking Twitch -----


def test_twitch_tells_who_an_old_name_is(people, clock):
    people.add_names([("Ann", 500_000.0, 600_000.0)])
    ann = people.unchecked_names()[0]
    people.found_on_twitch(ann, "1", "ann", "Ann", created=1.0)
    assert people.by_id("twitch", "1") is ann and people.unchecked_names() == []


def test_an_account_younger_than_the_viewer_is_somebody_else(people):
    people.add_names([("Ann", 10.0, 20.0)])
    old = people.unchecked_names()[0]
    people.found_on_twitch(old, "1", "ann", "Ann", created=10.0 + 3 * DAY)
    assert old.gone and not old.user_id
    new = people.resolve("Ann", "1", "ann", "twitch")
    assert new is not old and new.label == "Ann" and old.label == "Ann (former)"


def test_an_old_name_of_somebody_known_is_counted_with_them(people):
    ann = people.resolve("Ann", "1", "ann", "twitch")
    people.add_names([("ann_old", 10.0, 20.0)])
    old = people.find("ann_old")
    people.found_on_twitch(old, "1", "ann", "Ann")
    assert people.find("ann_old") is ann and [v.key for v in people.group(ann)] == [ann.key, old.key]


def test_names_are_checked_again_after_a_while(people, clock):
    ann = people.resolve("Ann", "1", "ann", "twitch")
    people.resolve("Kim", "2", "", "kick")
    assert people.stale(clock.now - 7 * DAY) == []
    clock.now += 8 * DAY
    assert people.stale(clock.now - 7 * DAY) == [ann]
    people.found_on_twitch(ann, "1", "anna", "Anna")
    assert ann.label == "Anna" and people.stale(clock.now - 7 * DAY) == []


# ----- combining -----


def test_combine_and_undo(people):
    ann, old, older = (people.resolve(n, str(i), n.lower(), "twitch") for i, n in enumerate(("Ann", "Old", "Older"), 1))
    assert people.combine(old, older) and people.combine(ann, old)
    assert people.find("older") is ann and set(people.labels()) == {"Ann"}
    assert people.past_names(ann) == ["Old", "Older"] or set(people.past_names(ann)) == {"Old", "Older"}
    assert not people.combine(ann, old)
    assert people.separate(old) and not people.separate(old)
    assert people.find("old") is old and people.find("older") is ann


# ----- saving -----


def test_a_new_start_knows_everybody(people, conn, clock):
    ann = people.resolve("Ann", "1", "ann", "twitch")
    people.resolve("Anna", "1", "anna", "twitch")
    bob = people.resolve("Bob", "2", "bob", "twitch")
    people.combine(ann, bob)
    assert people.has_pending
    store(conn, people)
    assert not people.has_pending
    again = ViewerDirectory(clock)
    again.load(conn)
    assert again.by_id("twitch", "1").label == "Anna" and again.find("ann").key == ann.key
    assert again.find("bob").key == ann.key
    assert again.resolve("New", "3", "new", "twitch").key == bob.key + 1


def test_a_failed_write_is_tried_again(people, conn):
    people.resolve("Ann", "1", "ann", "twitch")
    people.resolve("Anna", "1", "anna", "twitch")
    pending = people.take_pending()
    people.resolve("Annie", "1", "annie", "twitch")
    people.give_back(pending)
    viewers, names, moves = people.take_pending()
    assert [v[5] for v in viewers] == ["Annie"] and len(names) == 3
    assert [m[:2] for m in moves] == [("Ann", "Anna"), ("Anna", "Annie")]


def test_lifetime_rows_move_with_a_rename(people, conn):
    people.resolve("Ann", "1", "ann", "twitch")
    conn.executemany("INSERT INTO user_lifetime VALUES (?, 'chat', ?, ?)", [
        ("ann", "Ann", json.dumps({"messages": 3, "first_seen": 5, "last_seen": 9, "by": {"a": 1}})),
        ("anna", "anna", json.dumps({"messages": 4, "first_seen": 2, "last_seen": 7, "by": {"a": 1, "b": 2}})),
    ])
    people.resolve("Anna", "1", "anna", "twitch")
    store(conn, people)
    rows = conn.execute("SELECT username_lower, username, data_json FROM user_lifetime").fetchall()
    assert [(r[0], r[1]) for r in rows] == [("anna", "Anna")]
    assert json.loads(rows[0][2]) == {"messages": 7, "first_seen": 2, "last_seen": 9, "by": {"a": 2, "b": 2}}


def test_lifetime_rows_follow_new_capitals(people, conn):
    people.resolve("ann", "1", "ann", "twitch")
    conn.execute("INSERT INTO user_lifetime VALUES ('ann', 'chat', 'ann', '{}')")
    people.resolve("Ann", "1", "ann", "twitch")
    store(conn, people)
    assert conn.execute("SELECT username FROM user_lifetime").fetchall() == [("Ann",)]


def test_merge_totals_keeps_the_highest_streak():
    assert vd.merge_totals({"highest_watch_streak": 3, "x": 1}, {"highest_watch_streak": 9, "y": 2}) == {
        "highest_watch_streak": 9, "x": 1, "y": 2}


# ----- shared SQL -----


def test_events_are_grouped_by_viewer(people, conn):
    ann = people.resolve("Ann", "1", "ann", "twitch")
    kick = people.resolve("Ann", "9", "", "kick")
    event(conn, "Ann", ann, 5)
    event(conn, "ann")                   # from before IDs, not converted yet
    people.resolve("Anna", "1", "anna", "twitch")
    event(conn, "Anna", ann, 10)
    event(conn, "Ann", kick, 3)
    event(conn, "Stranger", None, 2)
    store(conn, people)
    # The unconverted row says "ann", which is nobody's label any more: it stays by name until then.
    assert board(conn) == [("Anna", 2, 15.0), ("Ann (Kick)", 1, 3.0), ("Stranger", 1, 2.0), ("ann", 1, 1.0)]
    assert conn.execute(vd.distinct_viewers("1")).fetchall() == [("", 4)]


def test_combined_viewers_are_one_row(people, conn):
    ann, bob = people.resolve("Ann", "1", "ann", "twitch"), people.resolve("Bob", "2", "bob", "twitch")
    event(conn, "Ann", ann, 5)
    event(conn, "Bob", bob, 7)
    event(conn, "BOB", None, 1)
    people.combine(ann, bob)
    store(conn, people)
    assert board(conn) == [("Ann", 3, 13.0)]
    for name in ("ann", "Bob"):
        clause, params = vd.viewer_clause(people, name)
        assert conn.execute(f"SELECT COUNT(*) FROM user_events WHERE {clause}", params).fetchone() == (3,)
    people.separate(bob)
    store(conn, people)
    assert board(conn) == [("Bob", 2, 8.0), ("Ann", 1, 5.0)]


def test_hidden_viewers_stay_hidden_after_a_rename(people, conn):
    ann, bob = people.resolve("Ann", "1", "ann", "twitch"), people.resolve("Bob", "2", "bob", "twitch")
    event(conn, "Ann", ann)
    event(conn, "Bob", bob)
    event(conn, "ghost")
    people.resolve("Anna", "1", "anna", "twitch")
    store(conn, people)
    keep, params = vd.without_viewers(people, ["ann", "Ghost", " "])
    assert conn.execute(f"SELECT username FROM {vd.by_viewer('1')} WHERE {keep}", params).fetchall() == [("Bob",)]
    assert vd.without_viewers(people, []) == ("1", [])
    assert vd.without_viewers(None, ["Ann"]) == ("person NOT IN (?)", ["ann"])


def test_services_can_be_left_out(conn):
    for platform in ("twitch", "kick", ""):
        event(conn, "Ann", platform=platform)
    clause, params = vd.without_platforms(["kick"])
    assert conn.execute(f"SELECT COUNT(*) FROM user_events WHERE 1{clause}", params).fetchone() == (2,)
    assert vd.without_platforms([]) == ("", [])


def test_tables_are_added_to_an_old_database(conn):
    vd.create_tables(conn.cursor())  # a second time changes nothing
    columns = {r[1] for r in conn.execute("PRAGMA table_info(user_events)")}
    assert {"viewer", "platform", "unit"} <= columns
