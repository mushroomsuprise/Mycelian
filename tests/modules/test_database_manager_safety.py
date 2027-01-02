# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Stored data survives a failed write, an outage, a move to another database and a changed connection.

Firebase is reached through the real ``firebase_admin`` (see ``_rtdb_wire``), the local file is real SQLite.
"""

from __future__ import annotations

import sqlite3
import sys
from contextlib import closing
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
for p in (str(ROOT), str(ROOT / "tests" / "modules")):
    if p not in sys.path:
        sys.path.insert(0, p)

import pytest  # noqa: E402

from _rtdb_wire import RealtimeDatabase, service_account  # noqa: E402
from modules import database_manager as dbm  # noqa: E402
from modules.database_manager import DatabaseConfig, FirebaseDatabase, SQLDatabase  # noqa: E402


@pytest.fixture(autouse=True)
def quiet(monkeypatch):
    for name in ("notify", "notify_critical"):
        monkeypatch.setattr(dbm, name, lambda *a, **k: None)


def sql_config(path: Path) -> DatabaseConfig:
    return DatabaseConfig(database_type="sql", sql_database_path=str(path))


@pytest.fixture
def local(tmp_path):
    made = []

    def open_(name="local.db"):
        db = SQLDatabase(sql_config(tmp_path / name))
        assert db.initialize()
        made.append(db)
        return db

    yield open_
    for db in made:
        for conn in db._connection_pool:
            conn.close()


@pytest.fixture(scope="module")
def keys(tmp_path_factory):
    folder = tmp_path_factory.mktemp("keys")
    return {name: str(service_account(folder, name)) for name in ("typo", "stream")}


@pytest.fixture
def rtdb(monkeypatch):
    import firebase_admin

    server = RealtimeDatabase()
    monkeypatch.setenv("FIREBASE_DATABASE_EMULATOR_HOST", server.host)
    yield server
    for app in list(firebase_admin._apps.values()):
        firebase_admin.delete_app(app)
    server.close()


def firebase_config(keys, project="stream", **changes) -> DatabaseConfig:
    return DatabaseConfig(**{
        "database_type": "firebase", "firebase_service_account_path": keys[project],
        "firebase_database_url": f"https://{project}-default-rtdb.firebaseio.com/", "connection_timeout": 5, **changes})


# ----- STORAGE-1: a write that failed ------------------------------------------------------


def test_a_failed_write_doesnt_break_later_writes(local, tmp_path):
    db = local()
    assert db.set_data("a", {"n": 1})
    for conn in db._connection_pool:
        conn.execute("PRAGMA busy_timeout=50")  # only shortens the wait
    with closing(sqlite3.connect(str(tmp_path / "local.db"))) as other:
        other.execute("BEGIN IMMEDIATE")  # a backup tool or a database browser holds the file
        assert db.set_data("a", {"n": 2}) is False
        other.rollback()
        assert db.get_data("a") == {"n": 1}
        other.execute("UPDATE app_data SET data_json = '{\"n\": 50}' WHERE data_path = 'a'")
        other.commit()
        assert [db.set_data("a", {"n": n}) for n in (3, 4)] == [True, True]
        assert other.execute("SELECT data_json FROM app_data WHERE data_path = 'a'").fetchone()[0] == '{"n": 4}'
    assert not any(conn.in_transaction for conn in db._connection_pool)


def test_a_connection_that_cannot_roll_back_isnt_used_again(local):
    db = local()

    class Broken:
        in_transaction = True
        closed = False

        def rollback(self):
            raise sqlite3.OperationalError("disk I/O error")

        def close(self):
            self.closed = True

    conn = Broken()
    db._connection_pool.clear()
    db._return_connection(conn)
    assert conn.closed and db._connection_pool == []


# ----- STORAGE-2 and STORAGE-5: moving the data --------------------------------------------

STORED = {
    "connectors": {"c1": {"connector_id": "c1", "name": "A", "triggers": [{"x": 1}]},
                   "c2": {"connector_id": "c2", "name": "B", "triggers": [{"x": 1}]}},
    "BotData/Commands": [{"command_id": "1", "name": "!hi"}],
    "BotData/Settings": {"enabled": True},
    "Alerts/AlertStorage/bits1": {"id": "bits1", "type": "bits"},
    "Alerts/AlertStorage/bits2": {"id": "bits2", "type": "bits"},
    "Alerts/Settings/rules": {"rules": [{"id": "r"}]},
    "Chatbot/MiniGames/settings": {"enabled": True},
    "Chatbot/SongRequests/queue": {"items": [{"title": "t"}]},
    "AppSettings": {"theme": "dark", "nested": {"x": 1}},
    "TwitchData": {"user": "u"},
}


def test_firebase_data_arrives_where_the_local_file_looks_for_it(rtdb, keys, local, tmp_path):
    source = FirebaseDatabase(firebase_config(keys))
    assert all(source.set_data(path, value) for path, value in STORED.items())
    manager = dbm.DatabaseManager()
    assert manager.migrate_data(firebase_config(keys), sql_config(tmp_path / "local.db")) is True
    target = local()
    assert {path: target.get_data(path) for path in STORED} == STORED
    assert sorted(target.get_all_paths()) == sorted(STORED)
    assert manager.last_migration_result["target_had_data"] is False


def test_overlay_data_is_kept_under_both_readings(rtdb, keys, local, tmp_path):
    source = FirebaseDatabase(firebase_config(keys))
    source.set_data("MyOverlay/scores", {"a": 1})
    source.set_data("Other", {"count": 3})
    assert dbm.DatabaseManager().migrate_data(firebase_config(keys), sql_config(tmp_path / "local.db"))
    target = local()
    assert target.get_data("MyOverlay/scores") == {"a": 1}
    assert target.get_data("Other") == {"count": 3}


def test_a_part_that_cannot_be_read_is_reported(rtdb, keys, tmp_path):
    source = FirebaseDatabase(firebase_config(keys))
    assert all(source.set_data(path, value) for path, value in STORED.items())
    rtdb.unreadable.add("mycelian/BotData")
    manager = dbm.DatabaseManager()
    assert manager.migrate_data(firebase_config(keys), sql_config(tmp_path / "local.db")) is False
    result = manager.last_migration_result
    assert result["failed"] == 1 and result["failed_paths"][0].startswith("BotData (")
    assert result["total"] == result["migrated"] + 1


def test_a_source_that_cannot_be_listed_isnt_an_empty_database(rtdb, keys, tmp_path):
    rtdb.unreadable.add("mycelian")
    manager = dbm.DatabaseManager()
    assert manager.migrate_data(firebase_config(keys), sql_config(tmp_path / "local.db")) is False
    assert manager.last_migration_result["stage"] == "source" and manager.last_migration_result["error"]


def test_moving_leaves_the_connection_settings_out_of_the_data(local, tmp_path):
    source = local("source.db")
    source.set_data("AppSettings", {"theme": "dark"})
    target = local("target.db")
    target.set_data("Old", {"x": 1})
    manager = dbm.DatabaseManager()
    assert manager.migrate_data(sql_config(tmp_path / "source.db"), sql_config(tmp_path / "target.db"))
    assert target.get_all_paths() == ["AppSettings", "Old"]
    assert manager.last_migration_result["target_had_data"] is True


# ----- STORAGE-6 and STORAGE-7: changed connection details ----------------------------------


def test_corrected_firebase_details_reach_the_corrected_project(rtdb, keys):
    manager = dbm.DatabaseManager()
    assert manager.initialize(firebase_config(keys, "typo"))
    assert manager.set_data("AppSettings", {"theme": "dark"})
    assert manager.initialize(firebase_config(keys, "stream"))
    assert manager.set_data("AppSettings", {"theme": "light"})
    assert manager._database._app.project_id == "stream"
    assert rtdb.projects["typo-default-rtdb"]["mycelian"]["AppSettings"] == {"theme": "dark"}
    assert rtdb.projects["stream-default-rtdb"]["mycelian"]["AppSettings"] == {"theme": "light"}


def test_the_same_firebase_details_share_one_app(rtdb, keys):
    import firebase_admin

    first, second = (FirebaseDatabase(firebase_config(keys)) for _ in range(2))
    assert first.initialize() and second.initialize()
    assert first._app is second._app and len(firebase_admin._apps) == 1


def test_checking_new_details_contacts_them_and_leaves_the_open_database_alone(rtdb, keys, tmp_path):
    manager = dbm.DatabaseManager()
    assert manager.initialize(sql_config(tmp_path / "local.db"))
    assert manager.check_config(firebase_config(keys)) == (True, "")
    rtdb.close()
    ok, reason = manager.check_config(firebase_config(keys))
    assert not ok and "Firebase" in reason
    assert manager.get_config().database_type == "sql" and isinstance(manager._database, SQLDatabase)


def test_same_database(monkeypatch, tmp_path, keys):
    monkeypatch.setattr(dbm, "get_data_path", lambda rel="": str(tmp_path / rel))
    same = dbm.same_database
    assert same(DatabaseConfig(sql_database_path="mycelian.db"), sql_config(tmp_path / "mycelian.db"))
    assert same(firebase_config(keys), firebase_config(keys, connection_timeout=99, retry_attempts=1))
    assert same(firebase_config(keys), firebase_config(keys, firebase_database_url="https://stream-default-rtdb.firebaseio.com"))
    assert not same(firebase_config(keys), firebase_config(keys, "typo"))
    assert not same(firebase_config(keys), sql_config(tmp_path / "mycelian.db"))


# ----- STORAGE-4: fields waiting for the connection -----------------------------------------


def test_fields_waiting_for_the_connection_are_not_taken_for_the_whole_document(rtdb, keys):
    manager = dbm.DatabaseManager()
    assert manager.initialize(firebase_config(keys))
    assert manager.set_data("AppSettings", {"theme": "dark", "volume": 5})
    manager._offline_writes._offline = True
    rtdb.unreadable.add("mycelian/AppSettings")
    manager._offline_writes.queue("update", "AppSettings", {"theme": "light"})
    assert manager.get_data_checked("AppSettings") == ({}, False)
    manager._offline_writes.queue("set", "BotData/Settings", {"enabled": True})
    rtdb.unreadable.add("mycelian/BotData/Settings")
    assert manager.get_data_checked("BotData/Settings") == ({"enabled": True}, True)
    rtdb.unreadable.clear()
    assert manager.get_data_checked("AppSettings") == ({"theme": "light", "volume": 5}, True)


# ----- STORAGE-8: MongoDB through its real driver -------------------------------------------


@pytest.fixture
def mongo():
    from _mongo_wire import MongoServer

    server = MongoServer()
    yield server
    server.close()


def mongo_config(url) -> DatabaseConfig:
    return DatabaseConfig(database_type="mongodb", mongodb_connection_string=url, mongodb_database_name="mycelian",
                          connection_timeout=1)


def test_mongodb_is_one_of_the_choices():
    assert "mongodb" in dbm.DatabaseManager().get_available_databases()


def test_mongodb_keeps_what_the_local_file_keeps(mongo, local):
    from datetime import datetime

    manager = dbm.DatabaseManager()
    assert manager.initialize(mongo_config(mongo.url))
    here = local()
    values = {**STORED, "AppSettings": {1: "a key that is a number", "when": datetime(2026, 1, 2), "a.b": {"$x": [None]}},
              "Alerts/AlertStorage/1": {"id": "1", "timestamp": 100}, "Alerts/AlertStorage/2": {"id": "2", "timestamp": 200}}
    for path, value in values.items():
        assert manager.set_data(path, value) and here.set_data(path, value), path
    assert {p: manager.get_data(p) for p in values} == {p: here.get_data(p) for p in values}
    assert manager.update_data("TwitchData", {"new": 1}) and manager.get_data("TwitchData") == {"user": "u", "new": 1}
    assert manager.delete_data("TwitchData") and manager.get_data_checked("TwitchData") == ({}, True)
    assert sorted(manager.get_all_paths()) == sorted(set(values) - {"TwitchData"})
    page = manager._database.query_alert_storage_page(1, 2)
    assert page["total_count"] == 4 and [a["alert_id"] for a in page["alerts"]] == ["2", "1"]
    assert manager.get_connection_status()["is_connected"] and manager.test_connection()


def test_moving_to_mongodb(mongo, local, tmp_path):
    source = local()
    assert all(source.set_data(path, value) for path, value in STORED.items())
    assert dbm.DatabaseManager().migrate_data(sql_config(tmp_path / "local.db"), mongo_config(mongo.url))
    target = dbm.MongoDatabase(mongo_config(mongo.url))
    assert {path: target.get_data(path) for path in STORED} == STORED


def test_mongodb_that_doesnt_answer_says_so(mongo, caplog):
    mongo.close()
    secret = mongo.url.replace("mongodb://", "mongodb://me:hunter2@")
    ok, reason = dbm.DatabaseManager().check_config(mongo_config(secret))
    assert not ok and reason.startswith("Couldn't reach the MongoDB server")
    assert "hunter2" not in caplog.text + reason


def test_the_mongodb_password_isnt_logged(mongo, caplog):
    import logging

    caplog.set_level(logging.DEBUG, logger="modules.database_manager")
    url = mongo.url + "?appName=hunter2"  # anything in the connection string
    assert dbm.DatabaseManager().initialize(mongo_config(url))
    assert "hunter2" not in caplog.text
