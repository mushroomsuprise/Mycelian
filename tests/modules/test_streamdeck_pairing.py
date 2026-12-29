# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Stream Deck pairing code: format, checks and the same-PC pairing file."""

from __future__ import annotations

import json
import sys
from pathlib import Path

if str(Path(__file__).resolve().parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parent))

import pytest  # noqa: E402

from _stored_state_env import db  # noqa: E402,F401
from modules import encryption_utils, stored_state, streamdeck_pairing as sp, streamdeck_plugin_utils  # noqa: E402


@pytest.fixture(autouse=True)
def plugin(db, monkeypatch, tmp_path):
    """An installed plugin folder, and nothing remembered from another test."""
    folder = tmp_path / "plugin"
    folder.mkdir()
    monkeypatch.setattr(sp, "_stored", sp._StoredCode())
    monkeypatch.setattr(streamdeck_plugin_utils, "get_installed_plugin_dir", lambda: folder)
    return folder


def save_code(db, code):
    db.store[sp.DB_PATH] = {"code": encryption_utils.ensure_encrypted(code)}


def saved_code(db):
    return encryption_utils.ensure_decrypted(db.store[sp.DB_PATH]["code"])


def written_code(plugin):
    return json.loads((plugin / sp.PAIRING_FILE).read_text())["pairingCode"]


def test_new_code_is_readable_and_normalize_ignores_case_spaces_and_dashes():
    code = sp.new_code()
    assert len(code) == 9 and code[4] == "-"
    assert not set(code.replace("-", "")) & set("01OIL")
    assert sp.normalize(" abcd-efgh ") == "ABCDEFGH"
    assert sp.normalize(None) == ""


def test_check_compares_against_the_current_code(db):
    save_code(db, "ABCD-EFGH")
    assert sp.check("abcd efgh")
    assert sp.check("ABCDEFGH")
    assert not sp.check("ABCD-EFGX")
    assert not sp.check("")
    assert not sp.check(None)


def test_code_is_made_once_and_saved(db):
    first = sp.get_code()
    assert sp.get_code() == first
    assert db.writes == [sp.DB_PATH] and saved_code(db) == first and first not in str(db.store)


def test_a_saved_code_is_used_and_not_written_again(db):
    save_code(db, "AAAA-AAAA")
    assert sp.get_code() == "AAAA-AAAA" and db.writes == [] and not sp.code_unread()


def test_regenerate_replaces_the_code_and_rewrites_the_plugin_file(db, plugin):
    save_code(db, "AAAA-AAAA")
    new = sp.regenerate()
    assert new != "AAAA-AAAA" and sp.get_code() == new
    assert saved_code(db) == new and written_code(plugin) == new


def test_failed_read_keeps_the_code_every_stream_deck_already_has(db, plugin):
    save_code(db, "AAAA-AAAA")
    sp.write_to_installed_plugin()
    sp._stored = sp._StoredCode()  # the next start, with a database that can't be read
    db.readable = False
    assert sp.check("AAAA-AAAA") and sp.code_unread()  # known from the installed plugin
    assert sp.regenerate() == "AAAA-AAAA"  # a new one would be replaced by the saved one later
    assert db.writes == [] and saved_code(db) == "AAAA-AAAA"
    db.readable = True
    stored_state.retry_unread()
    assert sp.check("AAAA-AAAA") and not sp.code_unread() and db.writes == []


def test_failed_read_without_an_installed_plugin_uses_a_code_for_now(db, plugin):
    save_code(db, "AAAA-AAAA")
    db.readable = False
    for_now = sp.get_code()
    assert for_now != "AAAA-AAAA" and sp.get_code() == for_now
    sp.write_to_installed_plugin()
    assert written_code(plugin) == for_now and db.writes == []
    db.readable = True
    stored_state.retry_unread()
    assert sp.get_code() == "AAAA-AAAA" == written_code(plugin) and db.writes == []


def test_nothing_saved_yet_but_unreadable_first(db):
    db.readable = False
    for_now = sp.get_code()
    db.readable = True
    stored_state.retry_unread()
    assert sp.get_code() == for_now == saved_code(db)


@pytest.mark.parametrize("text", ["", "nope", "[]", "{}", '{"pairingCode": 5}', '{"pairingCode": "short"}'])
def test_a_broken_pairing_file_is_ignored(db, plugin, text):
    (plugin / sp.PAIRING_FILE).write_text(text)
    db.readable = False
    assert len(sp.get_code()) == 9 and db.writes == []


def test_pairing_file_is_written_into_the_plugin_folder(db, tmp_path):
    save_code(db, "WXYZ-2345")
    assert sp.write_to_installed_plugin(tmp_path)
    assert json.loads((tmp_path / sp.PAIRING_FILE).read_text()) == {"pairingCode": "WXYZ-2345"}
    assert not sp.write_to_installed_plugin(tmp_path / "missing")


def test_request_refusal_rules(db):
    save_code(db, "WXYZ-2345")
    assert sp.request_refusal(None, None, "WXYZ-2345") is None
    assert sp.request_refusal("", "none", "wxyz2345") is None
    assert sp.request_refusal("http://x", None, "WXYZ-2345")[0] == 403
    assert sp.request_refusal(None, "same-site", "WXYZ-2345")[0] == 403
    status, body = sp.request_refusal(None, None, None)
    assert status == 401 and body["error"] == "pairing_required"
