"""Readable names in Source Settings: every setting and choice has one, in the editor's words."""

import re
from pathlib import Path

from modules.spore_studio import setting_names as sn
from modules.spore_studio import template_codegen as tc
from modules.spore_studio.hype_cup_fields import HYPE_CUP_FIELDS
from modules.spore_studio.kit_blocks import KIT_LABELS

EDITOR = Path(__file__).parents[2] / "assets" / "default_assets" / "spore_studio"
# Shared text style, named by its key ("font size", "background color").
STYLE = {"font_size", "font_family", "font_weight", "color", "background_color"}
# Named apart from the editor, where a heading says what they belong to.
OWN_WORDS = {"pointer", "foreground", "game_source", "game_keys", "url", "rotate_seconds", "rotate_animation", "auto_size",
             "hide_empty", "dim_losers", "empty_text", "autohide_seconds", "value_format"}


def _fields():
    hype_cup = {f[0] for f in HYPE_CUP_FIELDS}
    for etype, fields in tc._WIDGET_CONFIG_FIELDS.items():
        for key, kind, *extra in fields:
            if key not in hype_cup:
                yield etype, key, kind, extra


def _config(*elements):
    rows = tc._derived_json_config({"template_name": "t", "elements": list(elements)})["elements"]
    return {row.get("id"): row for row in rows}


def test_every_setting_of_a_block_has_a_readable_name():
    for etype, key, _kind, _extra in _fields():
        name = KIT_LABELS.get(key) or sn.setting_name(etype, key) or (key in STYLE and key.replace("_", " "))
        assert name, f"{etype}.{key} needs a name in setting_names.py"
        assert "_" not in name and not re.search(r" (S|Ms|s|ms)$", name), name


def test_names_are_the_editors():
    js = "".join((EDITOR / name).read_text(encoding="utf-8") for name in ("editor.js", "time_tools.js"))
    editor = {}
    for key, label in re.findall(r'key: "(\w+)",\s*label: "([^"]+)"', js) + re.findall(r'addRow\("(\w+)", "([^"]+)"', js):
        editor.setdefault(key, set()).add(label)
    for key, name in sn.NAMES.items():
        if key in editor and key not in OWN_WORDS and not key.startswith(("result_", "rotator_", "ap_", "rain_")):
            assert name in editor[key], f"{key}: {name!r} isn't one of {editor[key]}"


def test_every_choice_has_words_and_keeps_its_value():
    for _etype, key, kind, extra in _fields():
        if kind == "select" and extra and extra[0] != "fonts":
            names = sn.choice_names(key, extra[0])
            assert list(names) == list(extra[0])
            assert all(name and "_" not in name and name[0] == name[0].upper() for name in names.values()), names
    assert sn.choice_names("my_cup_hc_bits_mode", ["one", "many"])["many"] == "Many marbles"
    assert sn.choice_names("x_new_thing", ["some_value"]) == {"some_value": "Some value"}


def test_choices_of_the_kit_blocks_are_the_editors():
    values = {key: extra[0] for _e, key, kind, extra in _fields() if kind == "select" and key in KIT_LABELS}
    seen = 0
    for path in (EDITOR / "kit").glob("*.js"):
        for part in re.split(r'(?=\bkey: ")', path.read_text(encoding="utf-8"))[1:]:
            key = re.match(r'key: "(\w+)"', part)[1]
            if key in values:
                editor = dict(re.findall(r'value: "([^"]*)", label: "([^"]*)"', part))
                assert sn.choice_names(key, values[key]) == {v: editor[v] for v in values[key]}, key
                seen += 1
    assert seen == len(values)


def test_the_config_keeps_ids_and_values():
    ids = _config(
        {"id": "sub", "type": "subathon_timer", "props": {"initial_s": 60, "cap_s": 0}},
        {"id": "t", "type": "timer", "props": {"mode": "to_time", "until_time": "19:00", "at_zero": "hide"}},
        {"id": "w", "type": "wheel", "props": {"result_font_family": "Arial"}},
    )
    assert ids["sub_initial_s"]["label"] == "sub: Starting time (seconds)" and ids["sub_initial_s"]["value"] == 60
    assert ids["sub_cap_s"]["label"] == "sub: Most time (seconds)"
    mode = ids["t_mode"]
    assert mode["value"] == "to_time" and mode["options"] == ["count_down", "count_up", "to_time", "to_date"]
    assert mode["option_labels"]["to_time"] == "Count down to a clock time"
    assert ids["t_at_zero"]["option_labels"]["hide"] == "Hide this block" and ids["t_until_time"]["label"] == "t: Clock time"
    assert "option_labels" not in ids["w_result_font_family"], "fonts go by their own name"
