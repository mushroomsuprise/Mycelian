# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Tests for modules/spore_studio/template_versions.py: two windows on one template, and renames and
deletes while a template is open. Real saves and renames in a scratch folder."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from types import SimpleNamespace

if str(Path(__file__).resolve().parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parent))

import pytest  # noqa: E402

from pack_env import env, sb  # noqa: E402,F401
from test_overlay_rename_and_copy import element, files, listens_to, model, rename, wheel  # noqa: E402,F401
from modules.spore_studio import save_pipeline as sp, template_parser_back as back, template_versions as tv  # noqa: E402


@pytest.fixture(autouse=True)
def fresh(monkeypatch):
    monkeypatch.setattr(tv, "_moved", type(tv._moved)())
    monkeypatch.setattr(tv, "_renamed", type(tv._renamed)())


def open_window(name):
    """What an editor window has: its own copy of the layout and the revision it loaded."""
    loaded = tv.revision(name)
    return SimpleNamespace(model=json.loads(json.dumps(back.parse_existing(name))), loaded=loaded)


def save(window, **how):
    done = sp.save_template(json.loads(json.dumps(window.model)), window.loaded, **how)
    window.loaded = tv.revision(done["template_name"])


def add(window, el_id):
    window.model["elements"].append(element(el_id, "text", {"text": el_id}))


def ids(name):
    return [e["id"] for e in back.load_sidecar(name)["elements"]]


def test_the_second_window_doesnt_overwrite_the_first(files):  # noqa: F811
    sp.save_template(model("bar", elements=[]))
    a, b = open_window("bar"), open_window("bar")
    add(a, "one")
    save(a)
    add(b, "two")
    with pytest.raises(tv.ChangedElsewhere) as err:
        save(b)
    assert err.value.kind == "changed" and ids("bar") == ["one"]
    save(b, overwrite=True)
    assert ids("bar") == ["two"]
    save(b)  # up to date again
    with pytest.raises(tv.ChangedElsewhere):
        save(a)


def test_save_mine_anyway_replaces_settings_values_too_but_keeps_source_settings(files):  # noqa: F811
    sp.save_template(model("bar", elements=[element("t", "text", {"text": "hi", "color": "#111111"})]))
    a, b = open_window("bar"), open_window("bar")
    a.model["elements"][0]["props"]["text"] = "from A"
    save(a)
    config = Path(files.parser.get_config_path("bar"))
    data = json.loads(config.read_text(encoding="utf-8"))
    next(r for r in data["elements"] if r.get("id") == "t_color")["value"] = "#222222"
    config.write_text(json.dumps(data), encoding="utf-8")
    save(b, overwrite=True)
    props = back.load_sidecar("bar")["elements"][0]["props"]
    assert props["text"] == "hi" and props["color"] == "#222222"


def test_source_settings_and_old_callers_dont_count_as_a_change(files):  # noqa: F811
    sp.save_template(model("bar", elements=[]))
    window = open_window("bar")
    config = Path(files.parser.get_config_path("bar"))
    config.write_text(config.read_text(encoding="utf-8").replace('"value": 5', '"value": 6'), encoding="utf-8")
    save(window)
    sp.save_template(window.model)
    sp.save_template(window.model, "")


def test_a_renamed_template_is_followed_with_its_unsaved_edits(files, monkeypatch):  # noqa: F811
    told = []
    monkeypatch.setattr(tv, "_tell", lambda event, data: told.append((event, data)))
    sp.save_template(wheel("bar"))
    window = open_window("bar")
    add(window, "unsaved")
    window.model["streamdeck_options"]["actions"]["fresh"] = {"name": "N", "event": "bar_fresh", "default_data": {}}
    rename(files, "bar", "my baz")
    assert told == [("spore_template_renamed", {"old": "bar", "new": "my baz"})]
    with pytest.raises(tv.ChangedElsewhere) as err:
        save(window)
    assert (err.value.kind, err.value.new_name) == ("renamed", "my baz")
    assert not (files.templates / "bar.html").exists()

    window.model, window.loaded = tv.follow(window.model, "bar", "my baz", window.loaded)
    assert window.model["template_name"] == "my baz"
    text = json.dumps(window.model)
    assert "/assets/my baz/logo.png" in text and "my baz_fresh" in text and "my baz_action_1" in text and '"bar' not in text
    save(window)
    assert "unsaved" in ids("my baz") and not (files.templates / "bar.html").exists()


def test_another_open_template_keeps_pointing_at_the_renamed_one(files):  # noqa: F811
    sp.save_template(wheel("bar"))
    sp.save_template(model("clock", elements=[
        element("pic", "image", {"src": "/assets/bar/logo.png"}),
        element("t", "text", {"text": "x"}, data_feed=listens_to("bar", "wheel_result"))]))
    sp.save_template(model("alone", elements=[]))
    window, alone = open_window("clock"), open_window("alone")
    add(window, "unsaved")
    rename(files, "bar", "baz")
    window.model, window.loaded = tv.follow(window.model, "bar", "baz", window.loaded)
    save(window)
    saved = json.dumps(back.load_sidecar("clock"))
    assert "/assets/baz/logo.png" in saved and '"template": "baz"' in saved and "unsaved" in saved and "/assets/bar/" not in saved
    assert tv.follow(alone.model, "bar", "baz", alone.loaded) == (alone.model, alone.loaded)


def test_a_version_from_before_the_rename_still_asks(files):  # noqa: F811
    sp.save_template(wheel("bar"))
    old, other = open_window("bar"), open_window("bar")
    add(other, "theirs")
    save(other)
    rename(files, "bar", "baz")
    old.model, old.loaded = tv.follow(old.model, "bar", "baz", old.loaded)
    with pytest.raises(tv.ChangedElsewhere) as err:
        save(old)
    assert err.value.kind == "changed" and "theirs" in ids("baz")


def test_rename_back_and_forth(files):  # noqa: F811
    sp.save_template(wheel("bar"))
    window = open_window("bar")
    for old, new in (("bar", "baz"), ("baz", "bar"), ("bar", "baz"), ("baz", "qux")):
        rename(files, old, new)
    with pytest.raises(tv.ChangedElsewhere) as err:
        save(window)
    assert err.value.new_name == "qux"
    window.model, window.loaded = tv.follow(window.model, "bar", "qux", window.loaded)
    save(window)


def test_a_deleted_template_isnt_made_again_without_asking(files):  # noqa: F811
    sp.save_template(wheel("bar"))
    window = open_window("bar")
    sp.delete_template("bar")
    with pytest.raises(tv.ChangedElsewhere) as err:
        save(window)
    assert err.value.kind == "gone" and not (files.templates / "bar.html").exists()
    assert tv.follow(window.model, "bar", "nothing", window.loaded) == (window.model, window.loaded)
    save(window, overwrite=True)
    assert (files.templates / "bar.html").exists()


def test_a_handwritten_overlay_is_followed(files):  # noqa: F811
    (files.templates / "old.html").write_text("<html></html>", encoding="utf-8")
    Path(files.parser.get_config_path("old")).write_text('{"elements": [{"id": "A", "value": "/assets/old/a.png"}]}', encoding="utf-8")
    window = open_window("old")
    assert window.loaded == "" and window.model["legacy"]
    rename(files, "old", "new")
    window.model, window.loaded = tv.follow(window.model, "old", "new", window.loaded)
    assert window.model["template_name"] == "new"
    save(window)
    assert "/assets/new/a.png" in Path(files.parser.get_config_path("new")).read_text(encoding="utf-8")


def test_everyone_is_told_through_the_overlay_server(monkeypatch):
    import modules.web_engine as web_engine

    sent = []
    monkeypatch.setattr(web_engine, "web_engine_instance", SimpleNamespace(safe_emit=lambda *a: sent.append(a)))
    tv.tell_renamed("a", "b")
    tv.tell_deleted("b")
    assert sent == [("spore_template_renamed", {"old": "a", "new": "b"}), ("spore_template_deleted", {"name": "b"})]
    monkeypatch.setattr(web_engine, "web_engine_instance", None)
    tv.tell_deleted("c")
