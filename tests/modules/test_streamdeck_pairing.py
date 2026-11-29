# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Stream Deck pairing code: format, checks and the same-PC pairing file."""

from __future__ import annotations

import json

from modules import streamdeck_pairing as sp


def test_new_code_is_readable_and_normalize_ignores_case_spaces_and_dashes():
    code = sp.new_code()
    assert len(code) == 9 and code[4] == "-"
    assert not set(code.replace("-", "")) & set("01OIL")
    assert sp.normalize(" abcd-efgh ") == "ABCDEFGH"
    assert sp.normalize(None) == ""


def test_check_compares_against_the_current_code(monkeypatch):
    monkeypatch.setattr(sp, "_code", "ABCD-EFGH")
    assert sp.check("abcd efgh")
    assert sp.check("ABCDEFGH")
    assert not sp.check("ABCD-EFGX")
    assert not sp.check("")
    assert not sp.check(None)


def test_code_is_made_once_and_saved(monkeypatch):
    saved = []
    monkeypatch.setattr(sp, "_code", None)
    monkeypatch.setattr(sp, "_load", lambda: "")
    monkeypatch.setattr(sp, "_save", lambda c: saved.append(c) or True)
    first = sp.get_code()
    assert sp.get_code() == first
    assert saved == [first]


def test_regenerate_replaces_the_code_and_rewrites_the_plugin_file(monkeypatch, tmp_path):
    monkeypatch.setattr(sp, "_code", "AAAA-AAAA")
    monkeypatch.setattr(sp, "_save", lambda c: True)
    written = []
    monkeypatch.setattr(sp, "write_to_installed_plugin", lambda plugin_dir=None: written.append(True) or True)
    new = sp.regenerate()
    assert new != "AAAA-AAAA" and sp.get_code() == new
    assert written == [True]


def test_pairing_file_is_written_into_the_plugin_folder(monkeypatch, tmp_path):
    monkeypatch.setattr(sp, "_code", "WXYZ-2345")
    assert sp.write_to_installed_plugin(tmp_path)
    assert json.loads((tmp_path / sp.PAIRING_FILE).read_text()) == {"pairingCode": "WXYZ-2345"}
    assert not sp.write_to_installed_plugin(tmp_path / "missing")


def test_request_refusal_rules(monkeypatch):
    monkeypatch.setattr(sp, "_code", "WXYZ-2345")
    assert sp.request_refusal(None, None, "WXYZ-2345") is None
    assert sp.request_refusal("", "none", "wxyz2345") is None
    assert sp.request_refusal("http://x", None, "WXYZ-2345")[0] == 403
    assert sp.request_refusal(None, "same-site", "WXYZ-2345")[0] == 403
    status, body = sp.request_refusal(None, None, None)
    assert status == 401 and body["error"] == "pairing_required"
