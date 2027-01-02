# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Tests for modules/spore_studio/earlier_versions.py, with real saves."""

from __future__ import annotations

import sys
import time
from pathlib import Path

if str(Path(__file__).resolve().parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parent))

import pytest  # noqa: E402

from _kept_support import env, files, ids, kept, model, save, sb, text  # noqa: E402,F401
from test_overlay_rename_and_copy import element, listens_to, rename, set_value, text_field  # noqa: E402
from modules.spore_studio import earlier_versions as ev, save_pipeline as sp  # noqa: E402

DAY = 86400


def blocks(name, row):
    return [e["id"] for e in ev.load(name, row["id"])["model"]["elements"]]


def test_each_save_keeps_the_one_before(kept):  # noqa: F811
    save("bar", text("one"))
    assert ev.listing("bar") == []
    save("bar", text("one", "changed"), text("two"))
    save("bar", text("two"))
    rows = ev.listing("bar")
    assert [blocks("bar", r) for r in rows] == [["one", "two"], ["one"]]
    assert rows[1]["removed"] == ["one"] and rows[1]["added"] == ["two"] and rows[0]["changed"] == []
    assert rows[0]["blocks"] == 2 and rows[0]["width"] and abs(rows[0]["saved_at"] - time.time()) < 5


def test_saving_the_same_again_keeps_nothing(kept):  # noqa: F811
    save("bar", text("one"))
    save("bar", text("one"))
    assert ev.listing("bar") == []


def test_an_empty_new_template_is_not_kept(kept):  # noqa: F811
    save("bar")
    save("bar", text("one"))
    assert ev.listing("bar") == []


def test_source_settings_values_are_in_it(kept):  # noqa: F811
    save("bar", text("one"))
    set_value(kept, "bar", text_field(kept, "bar"), "from Source Settings")
    save("bar", text("two"))
    assert ev.load("bar", ev.listing("bar")[0]["id"])["model"]["elements"][0]["props"]["text"] == "from Source Settings"


def test_the_last_ten_and_one_a_day_for_a_week(kept):  # noqa: F811
    now = time.mktime((2026, 6, 20, 20, 0, 0, 0, 0, -1))
    for day in range(12, -1, -1):
        for hour in (1, 2):
            at = now - day * DAY - hour * 3600
            ev._put_aside("bar", {"elements": [], "at": at}, at, ev.SAVED, at)
    for minute in range(12):
        at = now + minute
        ev._put_aside("bar", {"elements": [], "at": at}, at, ev.SAVED, at)
    kept_days = [time.strftime("%d", time.localtime(int(i) / 1000)) for i in ev._ids("bar")]
    assert kept_days == ["20"] * 10 + ["19", "18", "17", "16", "15", "14", "13"]


def test_a_clock_that_went_back_doesnt_mix_up_the_order(kept):  # noqa: F811
    now = time.time()
    ev._put_aside("bar", {"elements": [text("a")]}, now + 999, ev.SAVED, now)
    ev._put_aside("bar", {"elements": [text("b")]}, now - 999, ev.SAVED, now)
    assert [blocks("bar", {"id": i}) for i in ev._ids("bar")] == [["b"], ["a"]]


def test_they_follow_a_rename_and_lead_to_the_renamed_overlays(kept):  # noqa: F811
    save("other", text("x"))
    save("bar", element("p", "image", {"src": "/assets/bar/a.png"}, data_feed=listens_to("other", "other_go")))
    save("bar", text("one"))
    rename(kept, "bar", "foo")
    rename(kept, "other", "else")
    row = next(r for r in ev.listing("foo") if r["blocks"] == 1)
    found = ev.load("foo", row["id"])
    picture = found["model"]["elements"][0]
    assert picture["props"]["src"] == "/assets/foo/a.png" and found["model"]["template_name"] == "foo"
    assert picture["data_feed"][0]["source"]["template_output"]["template"] == "else"
    assert ev.listing("bar") == []


def test_a_rename_of_another_template_isnt_a_version(kept):  # noqa: F811
    save("other", text("x"))
    save("bar", element("t", "text", {"text": "hi"}, data_feed=listens_to("other", "other_go")))
    rename(kept, "other", "else")
    assert ev.listing("bar") == []


def test_missing_media_is_named(kept):  # noqa: F811
    save("bar", element("p", "image", {"src": "/assets/bar/my%20pic.png"}), element("q", "image", {"src": "/assets/bar/b.png"}))
    save("bar")
    (kept.assets / "bar" / "b.png").write_bytes(b"x")
    assert ev.load("bar", ev.listing("bar")[0]["id"])["missing"] == ["my pic.png"]


@pytest.mark.parametrize("bad", ["", "../x", "123", "9" * 13])
def test_an_unknown_version_is_none(kept, bad):  # noqa: F811
    assert ev.load("bar", bad) is None


def test_a_full_disk_doesnt_stop_the_save(kept, monkeypatch):  # noqa: F811
    save("bar", text("one"))

    def full(*_args):
        raise OSError("disk full")

    monkeypatch.setattr(ev.kept_files, "write_json", full)
    save("bar", text("two"))
    assert ids("bar") == ["two"]


def test_a_new_template_starts_without_versions(kept):  # noqa: F811
    save("bar", text("one"))
    save("bar", text("two"))
    sp.delete_template("bar")
    sp.create_template(name="bar")
    assert ev.listing("bar") == []


def test_unsaved_work_can_become_a_version(kept):  # noqa: F811
    save("bar", text("one"))
    assert ev.keep_unsaved("bar", model("bar", elements=[text("two")]), time.time())
    assert ev.listing("bar")[0]["kind"] == ev.UNSAVED
