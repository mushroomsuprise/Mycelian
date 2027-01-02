# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Tests for modules/spore_studio/unsaved_work.py, with real saves and renames."""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path

if str(Path(__file__).resolve().parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parent))

from _kept_support import env, files, ids, kept, model, save, sb, text  # noqa: E402,F401
from test_overlay_rename_and_copy import element, rename  # noqa: E402
from modules.spore_studio import containers, save_pipeline as sp, template_versions as tv, unsaved_work as uw  # noqa: E402

T, S = uw.TEMPLATE, uw.SCENE


def draft(name, *elements, **how):
    return uw.keep(T, name, model(name, elements=list(elements)), revision=tv.revision(name), **how)


def test_unsaved_work_is_offered_and_gone_after_a_save(kept):  # noqa: F811
    save("bar", text("one"))
    assert uw.offer(T, "bar") is None
    draft("bar", text("one"), text("two"), owner="w1")
    offer = uw.offer(T, "bar", revision=tv.revision("bar"))
    assert [e["id"] for e in offer["model"]["elements"]] == ["one", "two"]
    assert offer["older"] is False and abs(offer["saved_at"] - time.time()) < 5
    assert ids("bar") == ["one"]  # only offered
    assert uw.drop(T, "bar", owner="w1") and uw.offer(T, "bar") is None


def test_a_draft_from_before_the_last_save_says_so(kept):  # noqa: F811
    save("bar", text("one"))
    draft("bar", text("two"))
    save("bar", text("three"))
    assert uw.offer(T, "bar", revision=tv.revision("bar"))["older"] is True


def test_a_draft_that_is_the_saved_template_isnt_offered(kept):  # noqa: F811
    saved = save("bar", text("one"))
    uw.keep(T, "bar", {**saved, "preview_mocks": [1], "editor_session": "x"})
    assert uw.offer(T, "bar") is None and uw.read(T, "bar") is None


def test_another_windows_work_isnt_dropped(kept):  # noqa: F811
    save("bar")
    draft("bar", text("two"), owner="w1")
    assert uw.drop(T, "bar", owner="w2") is False and uw.read(T, "bar")
    assert uw.drop(T, "bar") is True


def test_it_follows_a_rename(kept):  # noqa: F811
    save("bar", text("one"))
    draft("bar", text("one"), element("p", "image", {"src": "/assets/bar/a.png"}))
    rename(kept, "bar", "foo")
    offer = uw.offer(T, "foo", revision=tv.revision("foo"))
    assert offer["older"] is False and offer["model"]["template_name"] == "foo"
    assert offer["model"]["elements"][1]["props"]["src"] == "/assets/foo/a.png"
    assert uw.read(T, "bar") is None


def test_a_new_template_doesnt_get_the_old_ones_work(kept):  # noqa: F811
    uw.keep(T, "bar", model("bar", elements=[text("old")]))
    sp.create_template(name="bar")
    assert uw.offer(T, "bar") is None


def test_scenes_too(kept):  # noqa: F811
    scene = containers.create_container("Main", "main")
    uw.keep(S, "main", {**scene, "name": "Main 2"})
    offer = uw.offer(S, "main")
    assert offer["model"]["name"] == "Main 2" and offer["older"] is False
    os.utime(containers.container_path("main"), (time.time() + 9, time.time() + 9))
    assert uw.offer(S, "main")["older"] is True
    assert uw.read(T, "main") is None  # a template with that name is something else


def test_damaged_and_old_ones_go(kept):  # noqa: F811
    draft("bar")
    path = next((kept.kept / "drafts").iterdir())
    os.utime(path, (1, 1))
    uw.clean_up()
    assert not path.exists()
    path.write_text("{", encoding="utf-8")
    assert uw.offer(T, "bar") is None
