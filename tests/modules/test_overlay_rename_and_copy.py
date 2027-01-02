# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Renaming and copying an overlay, and saving it from two places: the real code on files in a scratch folder.

Covers what modules/overlay_names.py, spore_studio/save_pipeline.py, spore_studio/containers.py and
uiwindows/customsources.py do together.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

if str(Path(__file__).resolve().parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parent))

import pytest  # noqa: E402

from pack_env import PNG, env, model, sb  # noqa: E402,F401
from modules import database_manager, overlay_users, template_bundles as tb, template_packs as tp  # noqa: E402
from modules.spore_studio import containers, save_pipeline as sp, template_parser_back as back  # noqa: E402
from modules.uiwindows import customsources as cs  # noqa: E402


@pytest.fixture
def files(env, monkeypatch):  # noqa: F811
    monkeypatch.setattr(cs, "get_template_path", sp.get_template_path)
    monkeypatch.setattr(cs, "get_assets_path", sp.get_assets_path)
    monkeypatch.setattr(cs, "_invalidate_webengine_template_cache", lambda: None)
    env.said = []
    monkeypatch.setattr(overlay_users, "rename", lambda *a: [])
    monkeypatch.setattr(cs, "notify", lambda msg="", **kw: env.said.append((msg, kw)))
    return env


def element(el_id, kind, props=None, **more):
    return {"id": el_id, "type": kind, "category": "Elements", "position": {"x": 0, "y": 0}, "size": {"w": 300, "h": 100},
            "props": props or {}, "bindings": [], "data_feed": [], **more}


def listens_to(template, event):
    return [{"id": "feed1", "name": "n", "enabled": True, "v": 2, "filters": [], "value": {}, "actions": [{"type": "show"}],
             "source": {"kind": "template_output", "template_output": {"template": template, "event": event, "match": {}}}}]


def wheel(name="bar", **more):
    """An overlay with everything that can hold its own name."""
    return model(name, elements=[
        element("w", "wheel", {"segments": ["a", "b"]}),
        element("t", "text", {"text": "hi"}, data_feed=listens_to(name, "wheel_result")),
        element("c", "counter", {"text": "{value}"}, counter={
            "counter_id": "c", "initial_value": 0, "format": "{value}", "persist": True, "rules": []}),
        element("sub", "subathon_timer"),
        element("pic", "image", {"src": f"/assets/{name}/logo.png"}),
    ], **{"advanced_js": "", "streamdeck_options": {"description": "", "actions": {
        "action_1": {"name": "Go", "description": "", "event": f"{name}_action_1", "default_data": {}}}},
        "dynamic_controls": {"elements": [
            {"type": "button", "id": "b1", "label": "Go", "action": "element_show", "element_id": "t"}]}, **more})


def page(env, name):  # noqa: F811
    return (env.templates / f"{name}.html").read_text(encoding="utf-8")


def config_path(env, name):  # noqa: F811
    return Path(env.parser.get_config_path(name))


def settings(env, name):  # noqa: F811
    return json.loads(config_path(env, name).read_text(encoding="utf-8"))


def value(env, name, field):  # noqa: F811
    return next(e["value"] for e in settings(env, name)["elements"] if e.get("id") == field)


def text_field(env, name):  # noqa: F811
    return next(e["id"] for e in settings(env, name)["elements"] if e.get("value") == "hi")


def set_value(env, name, field, new):  # noqa: F811
    config = settings(env, name)
    next(e for e in config["elements"] if e.get("id") == field)["value"] = new
    config_path(env, name).write_text(json.dumps(config), encoding="utf-8")


def rename(env, old, new):  # noqa: F811
    return cs._rename_template_files(old, new, env.parser)


def copy_in_source_settings(env, old, new):  # noqa: F811
    cs._copy_template_files(old, new, env.parser)


def copy_in_spore_studio(_env, old, new):
    sp.create_template(name=new, copy_from=old)


both_copies = pytest.mark.parametrize("copy", [copy_in_source_settings, copy_in_spore_studio])
all_ways = pytest.mark.parametrize("act", [rename, copy_in_source_settings, copy_in_spore_studio])


def own_names(html):
    """Names before the controls, counters and reload check in a compiled page."""
    return {
        *re.findall(r'"([^"]+)_element_show"', html), *re.findall(r'"([^"/]+)/counters"', html),
        *re.findall(r"if \(name === '([^']*)'\) location\.reload", html), *re.findall(r'__sporeTemplateName\s*=\s*"([^"]*)"', html)}


@all_ways
def test_a_spore_studio_overlay_goes_by_its_new_name_everywhere(files, act):
    sp.save_template(wheel())
    assert own_names(page(files, "bar")) == {"bar"}
    (files.assets / "bar").mkdir(exist_ok=True)
    (files.assets / "bar" / "logo.png").write_bytes(PNG)
    act(files, "bar", "new bar")
    assert own_names(page(files, "new bar")) == {"new bar"}
    made = back.load_sidecar("new bar")
    assert made["template_name"] == "new bar"
    assert made["elements"][1]["data_feed"][0]["source"]["template_output"]["template"] == "new bar"
    assert made["elements"][4]["props"]["src"] == "/assets/new bar/logo.png"
    assert settings(files, "new bar")["streamdeck_options"]["actions"]["action_1"]["event"] == "new bar_action_1"
    assert (files.assets / "new bar" / "logo.png").read_bytes() == PNG


@all_ways
def test_values_from_source_settings_come_along(files, act):
    sp.save_template(wheel())
    field = text_field(files, "bar")
    set_value(files, "bar", field, "typed in Source Settings")
    act(files, "bar", "baz")
    assert value(files, "baz", field) == "typed in Source Settings"
    assert back.parse_existing("baz")["elements"][1]["props"]["text"] == "typed in Source Settings"


@all_ways
def test_an_overlay_whose_name_ends_the_same_keeps_its_counter(files, act):
    sp.save_template(wheel("subs", advanced_js="load('bitsubs/counters'); load('subs/counters');"))
    act(files, "subs", "x")
    assert "load('bitsubs/counters'); load('x/counters');" in page(files, "x")


def test_a_renamed_overlay_keeps_its_counters_goals_and_timers(files):
    sp.save_template(wheel())
    files.docs.update({"bar/counters": {"c": 41}, "bar/subathon/sub": {"end": 9}, "other/counters": {"c": 1}})
    rename(files, "bar", "baz")
    assert files.docs["baz/counters"] == {"c": 41} and files.docs["baz/subathon/sub"] == {"end": 9}
    assert files.docs["bar/counters"] == {"c": 41} and files.docs["other/counters"] == {"c": 1}


@both_copies
def test_a_copy_starts_with_fresh_counters(files, copy):
    sp.save_template(wheel())
    files.docs["bar/counters"] = {"c": 41}
    copy(files, "bar", "baz")
    assert list(files.docs) == ["bar/counters"]


@pytest.mark.parametrize("broken", ["read", "write"])
def test_nothing_is_renamed_when_the_counters_cant_come_along(files, monkeypatch, broken):
    sp.save_template(wheel())
    files.docs["bar/counters"] = {"c": 41}
    if broken == "read":
        monkeypatch.setattr(database_manager, "get_data_checked", lambda path: ({}, False))
    else:
        monkeypatch.setattr(database_manager, "set_data", lambda path, data: False)
    before = {p: p.read_bytes() for p in files.templates.rglob("*") if p.is_file()}
    with pytest.raises(sp.SavedDataError, match="saved counters of 'bar'"):
        rename(files, "bar", "baz")
    assert {p: p.read_bytes() for p in files.templates.rglob("*") if p.is_file()} == before
    assert list(files.docs) == ["bar/counters"]


@pytest.mark.parametrize("name", ["chat", "ff7"])
def test_an_overlay_the_app_needs_keeps_its_name(files, name):
    config_path(files, name).write_text('{"elements": []}', encoding="utf-8")
    with pytest.raises(sp.SporeStudioError, match="only works under its own name"):
        rename(files, name, "mine")
    assert config_path(files, name).is_file() and not config_path(files, "mine").exists()
    copy_in_source_settings(files, name, "mine")
    assert config_path(files, "mine").is_file()


def test_connectors_and_alerts_are_told_about_a_rename(files, monkeypatch):
    told = []
    monkeypatch.setattr(overlay_users, "rename", lambda *a: told.append(a) or ["Connectors"])
    sp.save_template(wheel("bar"))
    rename(files, "bar", "prizes")
    (old, new, events), = told
    assert (old, new) == ("bar", "prizes") and events["bar_action_1"] == "prizes_action_1"
    assert "Connectors" in files.said[-1][0]


def test_scenes_and_rules_follow_a_rename(files):
    sp.save_template(wheel())
    listener = model("clock", elements=[element("t", "text", {"text": "x"}, data_feed=listens_to("bar", "wheel_result"))])
    sp.save_template(listener)
    sp.save_template(model("other"))
    untouched = page(files, "other")
    containers.save_container({"name": "Main", "route": "main", "slots": [{"id": "1", "template": "bar"}, {"id": "2", "template": "chat"}]})
    containers.save_container({"name": "Side", "route": "side", "slots": [{"id": "1", "template": "chat"}]})
    rename(files, "bar", "baz")
    assert [s["template"] for s in containers.load_container("main")["slots"]] == ["baz", "chat"]
    assert [s["template"] for s in containers.load_container("side")["slots"]] == ["chat"]
    assert back.load_sidecar("clock")["elements"][0]["data_feed"][0]["source"]["template_output"]["template"] == "baz"
    assert '"baz"' in page(files, "clock") and '"bar"' not in page(files, "clock")
    assert page(files, "other") == untouched and files.said == []


def test_a_scene_that_cant_be_changed_is_reported(files, monkeypatch):
    sp.save_template(wheel())
    containers.save_container({"name": "Main", "route": "main", "slots": [{"id": "1", "template": "bar"}]})

    def full(*_a):
        raise OSError("disk full")

    monkeypatch.setattr(containers, "_atomic_write_json", full)
    assert rename(files, "bar", "baz") == "baz"
    (message, more), = files.said
    assert "Main" in message and more["title"] == "Renamed to baz, but not everywhere"


@both_copies
def test_the_original_isnt_touched_by_a_copy(files, copy):
    sp.save_template(wheel())
    containers.save_container({"name": "Main", "route": "main", "slots": [{"id": "1", "template": "bar"}]})
    before = {p: p.read_bytes() for p in files.templates.rglob("*") if p.is_file()}
    copy(files, "bar", "baz")
    assert all(p.read_bytes() == data for p, data in before.items())


def test_a_copy_fills_an_empty_asset_folder_that_is_already_there(files):
    sp.save_template(wheel())
    (files.assets / "bar").mkdir(exist_ok=True)
    (files.assets / "bar" / "logo.png").write_bytes(PNG)
    (files.assets / "baz").mkdir()
    sp.create_template(name="baz", copy_from="bar")
    assert (files.assets / "baz" / "logo.png").read_bytes() == PNG


@pytest.mark.parametrize("act", [rename, copy_in_source_settings])
def test_a_damaged_spore_studio_file_stops_it(files, act):
    sp.save_template(wheel())
    (files.templates / "_spore" / "bar.spore.json").write_text("{", encoding="utf-8")
    with pytest.raises(sp.SporeStudioError):
        act(files, "bar", "baz")
    assert not (files.templates / "baz.html").exists() and (files.templates / "bar.html").exists()


def test_handwritten_overlays_rename_and_copy_with_their_counter(files):
    root = Path(__file__).resolve().parents[2] / "templates"
    for name in ("counter.html", "template_configs/counter.json"):
        (files.templates / name).write_bytes((root / name).read_bytes())
    files.docs["counter/counters"] = {"value": 7}
    copy_in_source_settings(files, "counter", "wins")
    assert "/api/template-config/wins'" in page(files, "wins") and "wins/counters" not in files.docs
    rename(files, "counter", "deaths")
    assert "/api/template-config/deaths'" in page(files, "deaths") and "'deaths/counters'" in page(files, "deaths")
    assert files.docs["deaths/counters"] == {"value": 7}


# ---------------------------------------------------------------- packs and shared files

def test_a_shared_template_that_gets_another_name_listens_to_itself(files):
    sp.save_template(wheel())
    path = tb.export_bundle("bar", str(files.tmp / "out"))
    name = tb.install_bundle(path)
    assert name != "bar"
    check_installed(files, name)


def test_a_pack_template_that_gets_another_name_listens_to_itself(files):
    sp.save_template(wheel())
    path = tp.export_pack(str(files.tmp / "out"), title="T", author="A", description="", category="Theme",
                          templates=["bar"], scenes=[], looks=[], preview=PNG)
    name = tp.install_pack(path).templates["bar"]
    assert name != "bar"
    check_installed(files, name)


def check_installed(files, name):
    made = back.load_sidecar(name)
    assert made["elements"][1]["data_feed"][0]["source"]["template_output"]["template"] == name
    assert settings(files, name)["streamdeck_options"]["actions"]["action_1"]["event"] == f"{name}_action_1"


@pytest.mark.parametrize("method, noted", [("PATCH", True), ("post", True), ("GET", False)])
def test_a_control_button_that_changes_something_on_twitch_is_mentioned(files, method, noted):
    shared = model("bar", dynamic_controls={"elements": [
        {"type": "button", "id": "b", "label": "Go", "action": "twitch", "request": {"endpoint": "channels", "method": method}}]})
    notes = tp.code_notes("bar", shared, {})
    assert any("sends commands to Twitch" in n for n in notes) is noted


# ---------------------------------------------------------------- two editors on one overlay

def test_a_save_in_spore_studio_keeps_a_later_source_settings_change(files):
    sp.save_template(wheel())
    field = text_field(files, "bar")
    opened = back.parse_existing("bar")
    set_value(files, "bar", field, "from Source Settings")
    opened["design"]["width"] = 900
    saved = sp.save_template(opened)
    assert value(files, "bar", field) == "from Source Settings" and settings(files, "bar")["elements"]
    assert saved["elements"][1]["props"]["text"] == "from Source Settings"
    assert value(files, "bar", "DesignWidth") == 900
    assert back.EDITOR_SESSION not in json.loads((files.templates / "_spore" / "bar.spore.json").read_text(encoding="utf-8"))


def test_the_open_editor_keeps_it_on_every_later_save_and_can_still_change_it(files):
    sp.save_template(wheel())
    field = text_field(files, "bar")
    opened = back.parse_existing("bar")
    browser = json.dumps(opened)
    set_value(files, "bar", field, "from Source Settings")
    for width in (900, 901):
        again = json.loads(browser)
        again["design"]["width"] = width
        sp.save_template(again)
        assert value(files, "bar", field) == "from Source Settings"
    again["elements"][1]["props"]["text"] = "typed in the editor"
    sp.save_template(json.loads(json.dumps(again)))
    assert value(files, "bar", field) == "typed in the editor"
    again["elements"][1]["props"]["text"] = "hi"
    sp.save_template(json.loads(json.dumps(again)))
    assert value(files, "bar", field) == "hi"


def test_the_editor_wins_for_a_field_changed_in_both(files):
    sp.save_template(wheel())
    field = text_field(files, "bar")
    opened = back.parse_existing("bar")
    set_value(files, "bar", field, "from Source Settings")
    opened["elements"][1]["props"]["text"] = "typed in the editor"
    sp.save_template(opened)
    assert value(files, "bar", field) == "typed in the editor"


def test_settings_that_cant_be_read_stop_the_save(files, monkeypatch):
    sp.save_template(wheel())
    opened = back.parse_existing("bar")
    before = config_path(files, "bar").read_bytes()

    def locked(_name):
        raise OSError("locked")

    monkeypatch.setattr(back, "saved_settings_values", locked)
    with pytest.raises(sp.SporeStudioError, match="couldn't be read, so nothing was saved"):
        sp.save_template(opened)
    assert config_path(files, "bar").read_bytes() == before


def test_a_legacy_overlay_saves_only_what_was_changed_in_the_editor(files):
    config_path(files, "old").write_text(json.dumps({"template_name": "old", "elements": [
        {"type": "text", "id": "A", "label": "A", "value": "a"}, {"type": "text", "id": "B", "label": "B", "value": "b"}]}), encoding="utf-8")
    (files.templates / "old.html").write_text("<html><body><p>hand-made</p></body></html>", encoding="utf-8")
    opened = back.parse_existing("old")
    assert opened["legacy"]
    set_value(files, "old", "A", "from Source Settings")
    next(e for e in opened["elements"] if e.get("id") == "B")["props"]["value"] = "typed"
    sp.save_template(opened)
    assert (value(files, "old", "A"), value(files, "old", "B")) == ("from Source Settings", "typed")
