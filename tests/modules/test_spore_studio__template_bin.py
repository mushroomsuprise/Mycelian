# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Tests for modules/spore_studio/template_bin.py: real templates, scenes and media in a scratch folder."""

from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

if str(Path(__file__).resolve().parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parent))

import pytest  # noqa: E402

from _kept_support import env, files, ids, kept, save, sb, text  # noqa: E402,F401
from test_overlay_rename_and_copy import element, listens_to, rename  # noqa: E402
from modules import database_manager  # noqa: E402
from modules.spore_studio import containers, earlier_versions as ev, save_pipeline as sp, template_bin as tb  # noqa: E402
from modules.spore_studio import unsaved_work as uw  # noqa: E402
from modules.uiwindows import customsources as cs  # noqa: E402


@pytest.fixture
def saved(monkeypatch):
    data = {}
    monkeypatch.setattr(database_manager, "get_data_checked", lambda path: (data.get(path), True))
    monkeypatch.setattr(database_manager, "set_data", lambda path, value: data.__setitem__(path, value) or True)
    monkeypatch.setattr(database_manager, "delete_data", lambda path: data.pop(path, None) is not None or True)
    return data


def bar(kept_env):
    save("bar", text("one"))
    save("bar", text("one"), element("p", "image", {"src": "/assets/bar/a.png"}))
    (kept_env.assets / "bar" / "sub").mkdir()
    (kept_env.assets / "bar" / "a.png").write_bytes(b"picture")
    (kept_env.assets / "bar" / "sub" / "b.mp3").write_bytes(b"sound")


def everything(kept_env, name):
    return {p.name: p.read_bytes() for p in (kept_env.templates / f"{name}.html", Path(kept_env.parser.get_config_path(name)),
                                             kept_env.templates / "_spore" / f"{name}.spore.json")}


def test_delete_and_restore_give_the_same_template_back(kept, saved):  # noqa: F811
    bar(kept)
    saved["bar/counters"] = {"c": 5}
    uw.keep(uw.TEMPLATE, "bar", {"elements": []})
    before = everything(kept, "bar")
    item = tb.delete_template("bar")
    assert not (kept.templates / "bar.html").exists() and not (kept.assets / "bar").exists()
    assert saved == {} and ev.listing("bar") == [] and uw.read(uw.TEMPLATE, "bar") is None
    row, = tb.listing()
    assert row["id"] == item and row["name"] == "bar" and row["blocks"] == 2 and row["days_left"] == 30 and row["size"] > 12
    done = tb.restore(item)
    assert done == {"kind": "template", "name": "bar", "was": "bar", "counters": True}
    assert everything(kept, "bar") == before and saved == {"bar/counters": {"c": 5}}
    assert (kept.assets / "bar" / "sub" / "b.mp3").read_bytes() == b"sound"
    assert len(ev.listing("bar")) == 1 and tb.listing() == []


def test_it_comes_back_beside_a_new_template_with_its_name(kept, saved):  # noqa: F811
    bar(kept)
    saved["bar/counters"] = {"c": 5}
    item = tb.delete_template("bar")
    save("bar", text("new"))
    saved["bar/counters"] = {"c": 1}
    done = tb.restore(item)
    assert done["name"] == "bar_2" and ids("bar") == ["new"] and ids("bar_2") == ["one", "p"]
    page = (kept.templates / "bar_2.html").read_text(encoding="utf-8")
    assert "/assets/bar_2/a.png" in page and "/assets/bar/" not in page
    assert saved == {"bar/counters": {"c": 1}, "bar_2/counters": {"c": 5}}
    assert (kept.assets / "bar_2" / "a.png").exists()


def test_a_rename_meanwhile_is_caught_up_with(kept, saved):  # noqa: F811
    save("other", text("x"))
    save("bar", element("t", "text", {"text": "hi"}, data_feed=listens_to("other", "other_go")))
    item = tb.delete_template("bar")
    rename(kept, "other", "else")
    tb.restore(item)
    layout = json.loads((kept.templates / "_spore" / "bar.spore.json").read_text(encoding="utf-8"))
    assert layout["elements"][0]["data_feed"][0]["source"]["template_output"]["template"] == "else"
    assert '"template": "else"' in (kept.templates / "bar.html").read_text(encoding="utf-8").replace('":"', '": "')


def test_source_settings_deletes_into_the_bin_also_a_handwritten_overlay(kept, saved):  # noqa: F811
    (kept.templates / "own.html").write_bytes(b"<p>own</p>\r\n")
    Path(kept.parser.get_config_path("own")).write_text('{"template_name": "own", "elements": []}', encoding="utf-8")
    (kept.assets / "own").mkdir()
    (kept.assets / "own" / "a.png").write_bytes(b"x")
    steps = []
    cs._delete_template_files("own", kept.parser, lambda *a: steps.append(a))
    assert steps[-1][1] == steps[-1][2] and not (kept.templates / "own.html").exists() and not (kept.assets / "own").exists()
    row, = tb.listing()
    assert row["legacy"] is True
    tb.restore(row["id"])
    assert (kept.templates / "own.html").read_bytes() == b"<p>own</p>\r\n" and (kept.assets / "own" / "a.png").exists()


def test_scenes(kept):  # noqa: F811
    save("bar", text("one"))
    containers.save_container({**containers.create_container("Main", "main"), "slots": [
        {"id": "s1", "template": "bar", "x": 0, "y": 0, "w": 100, "h": 100}]}, previous_route="main")
    item = tb.delete_scene("main")
    assert containers.load_container("main") is None
    rename(kept, "bar", "foo")
    assert tb.restore(item)["name"] == "Main"
    assert containers.load_container("main")["slots"][0]["template"] == "foo"
    with pytest.raises(containers.ContainerError):
        tb.delete_scene("nothing")


def test_nothing_is_deleted_when_the_bin_cant_take_it(kept, saved, monkeypatch):  # noqa: F811
    bar(kept)
    before = everything(kept, "bar")

    def full(*_args, **_kw):
        raise OSError("disk full")

    for broken in ("rename", "makedirs"):
        with monkeypatch.context() as m:
            m.setattr(tb.os, broken, full)
            m.setattr(tb.shutil, "copytree", full)
            with pytest.raises(sp.SporeStudioError, match="nothing was deleted"):
                tb.delete_template("bar")
        assert everything(kept, "bar") == before and (kept.assets / "bar" / "a.png").exists() and tb.listing() == []


def test_a_file_in_use_leaves_the_template_whole(kept, saved, monkeypatch):  # noqa: F811
    bar(kept)
    before = everything(kept, "bar")
    remove = os.remove

    def busy(path, *a, **k):
        if str(path).endswith("bar.json"):
            raise PermissionError("in use")
        return remove(path, *a, **k)

    monkeypatch.setattr(sp.os, "remove", busy)
    with pytest.raises(sp.SporeStudioError):
        tb.delete_template("bar")
    monkeypatch.setattr(sp.os, "remove", remove)
    assert everything(kept, "bar") == before and (kept.assets / "bar" / "a.png").exists() and tb.listing() == []


def test_a_restore_that_fails_keeps_the_item(kept, saved, monkeypatch):  # noqa: F811
    bar(kept)
    item = tb.delete_template("bar")

    def full(*_args):
        raise OSError("disk full")

    with monkeypatch.context() as m:
        m.setattr(sp, "_write_together", full)
        with pytest.raises(sp.SporeStudioError, match="still in the bin"):
            tb.restore(item)
    assert [r["id"] for r in tb.listing()] == [item]
    tb.restore(item)
    assert (kept.assets / "bar" / "a.png").exists() and ids("bar") == ["one", "p"]


def test_after_thirty_days_or_by_hand_it_goes_for_good(kept, saved):  # noqa: F811
    bar(kept)
    item = tb.delete_template("bar")
    day = 86400
    assert tb.listing(time.time() + 29.5 * day)[0]["days_left"] == 1
    assert tb.listing(time.time() + 31 * day) == [] and not (kept.kept / "bin" / item).exists()
    bar(kept)
    item = tb.delete_template("bar")
    assert tb.delete_for_good(item) and tb.listing() == []
    for bad in ("", "../versions", None):
        assert tb.delete_for_good(bad) is False
        with pytest.raises(sp.SporeStudioError):
            tb.restore(bad)


def test_built_in_overlays_stay(kept):  # noqa: F811
    with pytest.raises(sp.SporeStudioError):
        tb.delete_template("alerts")
