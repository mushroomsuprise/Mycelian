# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Tests for modules/uiwindows/connector_share_ui.py: the Connectors tab's export and import buttons
(export to Downloads, pick + preview a file, the confirm dialog and installing what's in it)."""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
for p in (str(ROOT), str(ROOT / "tests")):
    if p not in sys.path:
        sys.path.insert(0, p)

import pytest  # noqa: E402
from nicegui import ui  # noqa: E402
from ui_sim import run_ui, until  # noqa: E402

from modules import connector_layout_store, connector_manager  # noqa: E402
from modules import connector_share as cs  # noqa: E402
from modules.connector_manager import ConnectorManager  # noqa: E402
from modules.uiwindows import connector_share_ui as ui_mod  # noqa: E402


def stored(cid="c1", name="Hype", trigger_type="streamdeck", actions=None):
    return {
        "connector_id": cid, "name": name, "description": "d", "enabled": True, "created_at": 1.0,
        "last_triggered": 99.0, "trigger_count": 7, "metadata": {},
        "trigger": {"trigger_id": "t1", "trigger_type": trigger_type, "name": "T", "description": "",
                    "enabled": True, "conditions": [], "cooldown_seconds": 0, "last_triggered": 0.0,
                    "metadata": {}},
        "actions": actions if actions is not None else [
            {"action_id": "a1", "action_type": "send_chat_message", "name": "Say", "description": "",
             "enabled": True, "parameters": {}, "metadata": {}, "message": "hi", "reply_targets": ["twitch"]},
        ],
    }


def preview_of(*connectors, folder=""):
    return cs.parse_payload(cs.build_export(list(connectors), folder=folder))


class Mgr:
    """What the export and install paths use from ConnectorManager, backed by its real (de)serializer."""

    def __init__(self, existing=()):
        self.real = ConnectorManager.__new__(ConnectorManager)
        self.real._last_deserialize_error = ""
        self.connectors = {c["connector_id"]: self.real._deserialize_connector(c) for c in existing}
        self.fail_add = False

    def get_connector(self, cid):
        return self.connectors.get(cid)

    def connector_to_dict(self, connector):
        return self.real._serialize_connector(connector)

    def get_all_connectors(self):
        return dict(self.connectors)

    def connector_from_dict(self, data):
        return self.real._deserialize_connector(data)

    def add_connector(self, connector):
        if self.fail_add:
            return False
        self.connectors[connector.connector_id] = connector
        return True


async def _inline(fn, *args, **kwargs):
    return fn(*args, **kwargs)


@pytest.fixture
def env(monkeypatch, tmp_path):
    from modules.uiwindows import template_bundle_ui

    mgr = Mgr()
    monkeypatch.setattr(connector_manager, "get_manager", lambda: mgr)
    downloads = tmp_path / "Downloads"
    downloads.mkdir()
    monkeypatch.setattr(template_bundle_ui, "downloads_folder", lambda: downloads)
    monkeypatch.setattr(ui_mod, "run", SimpleNamespace(io_bound=_inline))
    notes = []
    monkeypatch.setattr(ui_mod, "notify", lambda msg="", **kw: notes.append((msg, kw)))
    layout = {"layout": {"root_items": [], "folders": {}}, "saves": []}
    monkeypatch.setattr(connector_layout_store, "load_layout", lambda: layout["layout"])
    monkeypatch.setattr(connector_layout_store, "save_layout", lambda lay: layout["saves"].append(lay) or True)
    return SimpleNamespace(mgr=mgr, downloads=downloads, notes=notes, layout=layout, mp=monkeypatch)


# --------------------------------------------------------------------------- export


def test_export_writes_the_connectors_in_order_and_offers_to_show_the_file(env):
    env.mgr = Mgr([stored("a", "Alpha"), stored("b", "Beta")])
    env.mp.setattr(connector_manager, "get_manager", lambda: env.mgr)
    asyncio.run(ui_mod.export_connectors(["b", "ghost", "a"], "My: set", folder="Stream"))

    target = env.downloads / f"My_ set{cs.EXTENSION}"
    payload = json.loads(target.read_text(encoding="utf-8"))
    assert [c["name"] for c in payload["connectors"]] == ["Beta", "Alpha"]  # missing IDs are skipped
    assert payload["folder"] == "Stream"
    msg, kw = env.notes[-1]
    assert kw["type"] == "positive" and kw["title"] == "Exported 2 connectors"
    assert target.name in msg and "add them" in msg and "Webhook keys aren't included" in msg

    revealed = []
    from modules import path_utils

    env.mp.setattr(path_utils, "reveal_in_file_manager", lambda p: revealed.append(Path(p)))
    action = kw["actions"][0]
    assert action["label"] == "Show in folder"
    action["fn"]()
    assert revealed == [env.downloads]


def test_export_one_connector_never_overwrites_an_earlier_file(env):
    env.mgr = Mgr([stored("a", "Alpha")])
    env.mp.setattr(connector_manager, "get_manager", lambda: env.mgr)
    (env.downloads / f"Alpha{cs.EXTENSION}").write_text("older", encoding="utf-8")
    asyncio.run(ui_mod.export_connectors(["a"], "Alpha"))
    assert (env.downloads / f"Alpha{cs.EXTENSION}").read_text(encoding="utf-8") == "older"
    assert (env.downloads / f"Alpha 2{cs.EXTENSION}").is_file()
    msg, kw = env.notes[-1]
    assert kw["title"] == "Exported 1 connector" and "add it" in msg


def test_export_with_nothing_found_writes_nothing(env):
    asyncio.run(ui_mod.export_connectors(["ghost"], "Nope"))
    assert list(env.downloads.iterdir()) == []
    assert env.notes == [("There's nothing to export.", {"type": "info", "source": "connectors"})]


def test_export_failures_are_reported(env):
    env.mgr = Mgr([stored("a", "Alpha")])
    env.mp.setattr(connector_manager, "get_manager", lambda: env.mgr)

    def share_error(*a, **k):
        raise cs.ShareError("Disk said no.")

    env.mp.setattr(cs, "export_file", share_error)
    asyncio.run(ui_mod.export_connectors(["a"], "Alpha"))
    assert env.notes[-1][0] == "Disk said no."
    assert env.notes[-1][1]["type"] == "warning" and env.notes[-1][1]["title"] == "Couldn't export"

    def crash(*a, **k):
        raise RuntimeError("boom")

    env.mp.setattr(cs, "export_file", crash)
    asyncio.run(ui_mod.export_connectors(["a"], "Alpha"))
    msg, kw = env.notes[-1]
    assert kw["type"] == "error" and kw["title"] == "Couldn't export" and kw["details"] == "RuntimeError: boom"


def test_reveal_opens_the_parent_folder_and_swallows_errors(monkeypatch, tmp_path):
    from modules import path_utils

    seen = []
    monkeypatch.setattr(path_utils, "reveal_in_file_manager", lambda p: seen.append(Path(p)))
    ui_mod._reveal(str(tmp_path / "x.mycelian-connector"))
    assert seen == [tmp_path]

    def broken(p):
        raise OSError("no file manager")

    monkeypatch.setattr(path_utils, "reveal_in_file_manager", broken)
    ui_mod._reveal(str(tmp_path / "x.mycelian-connector"))  # no exception


# --------------------------------------------------------------------------- import: pick + preview


def test_import_opens_the_picker_and_previews_the_picked_file(env):
    from modules.uiwindows import file_picker

    picker = {}
    env.mp.setattr(file_picker, "open_file_picker", lambda **kw: picker.update(kw))
    timers = []
    env.mp.setattr(ui_mod, "ui", SimpleNamespace(timer=lambda delay, fn, once=False: timers.append((delay, fn, once))))
    shown = []
    env.mp.setattr(ui_mod, "show_import_dialog", lambda preview, on_done: shown.append((preview, on_done)))

    done = []
    ui_mod.import_connectors(done.append)
    assert picker["extensions"] == [cs.EXTENSION] and picker["scope"] == "system"
    assert picker["start"] == str(env.downloads) and picker["confirm_label"] == "Open"

    path = Path(cs.export_file([stored()], str(env.downloads / f"x{cs.EXTENSION}")))
    picker["on_pick"](SimpleNamespace(path=path))
    assert len(timers) == 1 and timers[0][2] is True  # previewed on the next tick, outside the picker
    asyncio.run(timers[0][1]())
    assert len(shown) == 1
    preview, on_done = shown[0]
    assert [c["name"] for c in preview.connectors] == ["Hype"] and on_done == done.append


def test_preview_reports_unreadable_files(env, tmp_path):
    shown = []
    env.mp.setattr(ui_mod, "show_import_dialog", lambda *a: shown.append(a))
    bad = tmp_path / f"bad{cs.EXTENSION}"
    bad.write_text("not json", encoding="utf-8")
    asyncio.run(ui_mod._preview(str(bad), lambda ids: None))
    msg, kw = env.notes[-1]
    assert "isn't a Mycelian connector file" in msg
    assert kw["type"] == "warning" and kw["title"] == "Couldn't import"

    def crash(path):
        raise RuntimeError("disk gone")

    env.mp.setattr(cs, "read_import", crash)
    asyncio.run(ui_mod._preview(str(bad), lambda ids: None))
    msg, kw = env.notes[-1]
    assert kw["type"] == "error" and kw["details"] == "RuntimeError: disk gone"
    assert shown == []


def test_preview_with_nothing_importable_says_why(env, tmp_path):
    shown = []
    env.mp.setattr(ui_mod, "show_import_dialog", lambda *a: shown.append(a))
    path = cs.export_file([stored(name="Future", trigger_type="from_the_future")], str(tmp_path / f"f{cs.EXTENSION}"))
    asyncio.run(ui_mod._preview(path, lambda ids: None))
    msg, kw = env.notes[-1]
    assert kw["title"] == "Nothing to import" and kw["type"] == "warning"
    assert "Future" in msg and "from_the_future" in msg
    assert shown == []


# --------------------------------------------------------------------------- the confirm dialog


def _dialog(preview, done):
    def build():
        ui.button("open", on_click=lambda: ui_mod.show_import_dialog(preview, done.append))

    return build


def test_dialog_lists_the_file_and_imports_on_confirm(env):
    done = []
    preview = preview_of(stored("a", "Alpha"), stored("b", "Beta"), folder="Stream")

    async def check(user):
        user.find("open").click()
        await user.should_see("Import connectors")
        await user.should_see("“Alpha”, “Beta”")
        await user.should_see("2 connectors will be added, switched off.")
        await user.should_see("They'll go in a new folder: “Stream”.")
        await user.should_not_see("Import anyway")
        user.find(kind=ui.button, content="Import").click()
        assert await until(lambda: bool(done))

    run_ui(_dialog(preview, done), check)
    assert len(done[0]) == 2 and set(env.mgr.connectors) == set(done[0])
    assert env.notes[-1][1]["title"] == "Imported 2 connectors"
    folder = next(iter(env.layout["saves"][-1]["folders"].values()))
    assert folder == {"name": "Stream", "connector_ids": done[0]}


def test_dialog_warns_about_risky_actions_and_cancel_adds_nothing(env):
    done = []
    risky = stored("r", "Runner", actions=[
        {"action_id": "x", "action_type": "execute_command", "name": "Run", "description": "", "enabled": True,
         "parameters": {}, "metadata": {}}])
    others = [stored(f"c{i}", f"Conn {i}") for i in range(7)]
    preview = preview_of(risky, *others)

    async def check(user):
        user.find("open").click()
        await user.should_see("and 2 more")  # only the first six names are listed
        await user.should_see("Run a command")
        await user.should_see("Import anyway")
        await user.should_not_see("new folder")
        user.find("Cancel").click()
        await asyncio.sleep(0.05)

    run_ui(_dialog(preview, done), check)
    assert done == [] and env.mgr.connectors == {}


# --------------------------------------------------------------------------- installing


def test_install_closes_the_dialog_and_skips_the_folder_when_there_is_none(env):
    dialog = SimpleNamespace(closed=0)
    dialog.close = lambda: setattr(dialog, "closed", dialog.closed + 1)
    done = []
    ui_mod._install(preview_of(stored()), dialog, done.append)
    assert dialog.closed == 1
    assert len(done) == 1 and len(done[0]) == 1
    assert env.layout["saves"] == []
    msg, kw = env.notes[-1]
    assert kw["type"] == "positive" and kw["title"] == "Imported 1 connector" and "switched off" in msg


def test_install_partial_failure_is_a_warning_listing_what_was_left_out(env):
    preview = preview_of(stored("a", "Alpha"), stored("b", "Beta"))
    real_from_dict = env.mgr.connector_from_dict
    env.mgr.connector_from_dict = lambda data: None if data["name"] == "Beta" else real_from_dict(data)
    ui_mod._install(preview, None, lambda ids: None)
    msg, kw = env.notes[-1]
    assert kw["type"] == "warning" and kw["title"] == "Imported 1 connector"
    assert "Not added: “Beta” (its settings couldn't be read)" in msg


def test_install_errors_are_reported_without_refreshing(env):
    def crash(preview, manager):
        raise RuntimeError("db locked")

    env.mp.setattr(cs, "install", crash)
    called = []
    ui_mod._install(preview_of(stored()), None, called.append)
    msg, kw = env.notes[-1]
    assert kw["type"] == "error" and kw["details"] == "RuntimeError: db locked" and called == []


def test_install_survives_a_broken_layout_and_a_failing_refresh(env):
    def no_layout():
        raise OSError("layout unreadable")

    env.mp.setattr(connector_layout_store, "load_layout", no_layout)

    def bad_refresh(ids):
        raise RuntimeError("tab gone")

    ui_mod._install(preview_of(stored(), folder="Stream"), None, bad_refresh)
    assert len(env.mgr.connectors) == 1
    assert env.notes[-1][1]["title"] == "Imported 1 connector"


def test_install_with_nothing_added_says_why(env):
    env.mgr.fail_add = True
    done = []
    ui_mod._install(preview_of(stored("a", "Alpha")), None, done.append)
    assert done == [[]]
    msg, kw = env.notes[-1]
    assert kw["title"] == "Couldn't import" and msg == "“Alpha” (it couldn't be saved)"

    ui_mod._install(cs.ImportPreview(), None, done.append)
    assert env.notes[-1][0] == "Nothing was added."
