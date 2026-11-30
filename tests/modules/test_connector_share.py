# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Tests for modules/connector_share.py: export / import of .mycelian-connector files."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from modules import connector_share as cs  # noqa: E402
from modules.connector_manager import ConnectorManager  # noqa: E402


def stored(cid="c1", name="Hype", trigger_type="streamdeck", actions=None, **trigger_extra):
    trig = {"trigger_id": "t1", "trigger_type": trigger_type, "name": "T", "description": "", "enabled": True,
            "conditions": [], "cooldown_seconds": 0, "last_triggered": 123.0, "metadata": {}}
    trig.update(trigger_extra)
    return {
        "connector_id": cid, "name": name, "description": "d", "enabled": True, "created_at": 1.0,
        "last_triggered": 99.0, "trigger_count": 7, "metadata": {"_unreadable_actions": [], "keep": 1},
        "trigger": trig,
        "actions": actions if actions is not None else [
            {"action_id": "a1", "action_type": "send_chat_message", "name": "Say", "description": "",
             "enabled": True, "parameters": {}, "metadata": {}, "message": "hi", "reply_targets": ["twitch"]},
        ],
    }


class Mgr:
    """The bits of ConnectorManager install() uses, backed by the real (de)serializer."""

    def __init__(self, existing=()):
        self.real = ConnectorManager.__new__(ConnectorManager)
        self.real._last_deserialize_error = ""
        self.connectors = {c["connector_id"]: self.real._deserialize_connector(c) for c in existing}
        self.fail_add = False

    def get_all_connectors(self):
        return dict(self.connectors)

    def connector_from_dict(self, data):
        return self.real._deserialize_connector(data)

    def add_connector(self, connector):
        if self.fail_add:
            return False
        self.connectors[connector.connector_id] = connector
        return True


def test_export_strips_local_only_data(tmp_path):
    data = stored(trigger_type="webhook", secret_key="SECRET")
    path = cs.export_file([data], str(tmp_path / f"x{cs.EXTENSION}"), folder="Stream")
    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    assert payload["format"] == cs.FORMAT and payload["version"] == cs.VERSION and payload["folder"] == "Stream"
    c = payload["connectors"][0]
    assert "trigger_count" not in c and "last_triggered" not in c and "created_at" not in c
    assert c["metadata"] == {"keep": 1}
    assert c["trigger"]["secret_key"] == "" and "last_triggered" not in c["trigger"]
    assert data["trigger"]["secret_key"] == "SECRET"  # the stored connector is untouched


def test_export_nothing_raises(tmp_path):
    with pytest.raises(cs.ShareError):
        cs.export_file([], str(tmp_path / "x.mycelian-connector"))


def test_free_path_and_safe_stem(tmp_path):
    first = cs.free_path(tmp_path, "My/Bad:Name")
    assert first.name == "My_Bad_Name.mycelian-connector"
    first.write_text("{}")
    assert cs.free_path(tmp_path, "My/Bad:Name").name == "My_Bad_Name 2.mycelian-connector"


def test_round_trip_install_gets_new_ids_switched_off_and_fresh_secret(tmp_path):
    data = stored(trigger_type="webhook", secret_key="SECRET")
    path = cs.export_file([data], str(tmp_path / "x.mycelian-connector"))
    preview = cs.read_import(path)
    assert [c["name"] for c in preview.connectors] == ["Hype"] and not preview.skipped
    mgr = Mgr(existing=[stored()])  # a connector called "Hype" already exists
    added, failed = cs.install(preview, mgr)
    assert failed == [] and len(added) == 1 and added[0] != "c1"
    new = mgr.connectors[added[0]]
    assert new.name == "Hype (2)" and new.enabled is False and new.trigger_count == 0
    assert new.trigger.trigger_id != "t1"
    assert new.trigger.secret_key not in ("", "SECRET")
    assert new.actions[0].action_id != "a1" and new.actions[0].message == "hi"


def test_unknown_trigger_skipped_unknown_action_dropped_risky_listed():
    risky = [{"action_type": "execute_command", "command": "echo"}, {"action_type": "teleport"},
             {"action_type": "write_file"}]
    payload = cs.build_export([stored(name="Bad", trigger_type="mind_reading"), stored(name="Ok", actions=risky)])
    preview = cs.parse_payload(payload)
    assert [c["name"] for c in preview.connectors] == ["Ok"]
    assert preview.skipped[0][0] == "Bad" and "mind_reading" in preview.skipped[0][1]
    assert preview.dropped_actions == [("Ok", "teleport")]
    assert [a["action_type"] for a in preview.connectors[0]["actions"]] == ["execute_command", "write_file"]
    assert {label for _n, label in preview.risky} == {"Run a command", "Write to a file"}
    assert "Run a command" in cs.risky_summary(preview)
    lines = cs.describe_preview(preview)
    assert lines[0].startswith("1 connector will be added, switched off")
    assert any("Skipped" in line for line in lines) and any("teleport" in line for line in lines)


@pytest.mark.parametrize("payload, words", [
    ({"format": "something-else"}, "isn't a Mycelian connector file"),
    ({"format": cs.FORMAT, "version": 99, "connectors": [{}]}, "newer Mycelian"),
    ({"format": cs.FORMAT, "version": 1, "connectors": []}, "no connectors"),
    ({"format": cs.FORMAT, "connectors": [{}]}, "damaged"),
    ([], "isn't a Mycelian connector file"),
])
def test_bad_files_are_refused(payload, words):
    with pytest.raises(cs.ShareError, match=words):
        cs.parse_payload(payload)


def test_unreadable_and_huge_files(tmp_path, monkeypatch):
    bad = tmp_path / "bad.mycelian-connector"
    bad.write_bytes(b"\xff\xfe not json")
    with pytest.raises(cs.ShareError, match="couldn't be read"):
        cs.read_import(str(bad))
    with pytest.raises(cs.ShareError, match="couldn't be opened"):
        cs.read_import(str(tmp_path / "missing.mycelian-connector"))
    monkeypatch.setattr(cs, "MAX_FILE_BYTES", 5)
    bad.write_text('{"format": 1}')
    with pytest.raises(cs.ShareError, match="too big"):
        cs.read_import(str(bad))


def test_install_reports_failures():
    preview = cs.parse_payload(cs.build_export([stored()]))
    mgr = Mgr()
    mgr.fail_add = True
    added, failed = cs.install(preview, mgr)
    assert added == [] and failed == [("Hype", "it couldn't be saved")]


def test_add_folder_moves_ids_into_a_new_folder():
    layout = {"root_items": [{"kind": "connector", "id": "x"}, {"kind": "connector", "id": "n1"},
                             {"kind": "folder", "id": "f"}],
              "folders": {"f": {"name": "Old", "connector_ids": ["n2", "y"]}}}
    out = cs.add_folder(layout, "Imported", ["n1", "n2"])
    assert out["root_items"][0] == {"kind": "connector", "id": "x"}
    assert out["root_items"][-1]["kind"] == "folder"
    new_id = out["root_items"][-1]["id"]
    assert out["folders"][new_id] == {"name": "Imported", "connector_ids": ["n1", "n2"]}
    assert out["folders"]["f"]["connector_ids"] == ["y"]
    assert layout["folders"]["f"]["connector_ids"] == ["n2", "y"]  # input untouched


def test_ui_install_puts_folder_imports_in_a_folder_and_reports(monkeypatch):
    from modules import connector_layout_store, connector_manager
    from modules.uiwindows import connector_share_ui as ui_mod

    mgr = Mgr()
    monkeypatch.setattr(connector_manager, "get_manager", lambda: mgr)
    saved = []
    monkeypatch.setattr(connector_layout_store, "load_layout", lambda: {"root_items": [], "folders": {}})
    monkeypatch.setattr(connector_layout_store, "save_layout", lambda lay: saved.append(lay) or True)
    notes = []
    monkeypatch.setattr(ui_mod, "notify", lambda msg="", **kw: notes.append((msg, kw)))
    done = []
    preview = cs.parse_payload(cs.build_export([stored(), stored(cid="c2", name="Other")], folder="Stream"))
    ui_mod._install(preview, None, done.append)
    assert len(done) == 1 and len(done[0]) == 2
    folder = next(iter(saved[0]["folders"].values()))
    assert folder == {"name": "Stream", "connector_ids": done[0]}
    assert notes[-1][1]["title"] == "Imported 2 connectors" and "switched off" in notes[-1][0]

    mgr.fail_add = True
    ui_mod._install(cs.parse_payload(cs.build_export([stored()])), None, done.append)
    assert notes[-1][1]["title"] == "Couldn't import" and "couldn't be saved" in notes[-1][0]
