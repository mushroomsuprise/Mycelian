"""Template settings a release resets for everyone: the build.py list and what the app does with it."""

import json
import shutil
from pathlib import Path

import pytest

import build as bld
from merge_template_configs import force_setting
from modules import forced_settings as fs

ROOT = Path(__file__).resolve().parents[1]


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding="utf-8")


@pytest.fixture
def user(tmp_path):
    """An installed copy whose user changed both settings."""
    templates = tmp_path / "templates"
    write(templates / "template_configs" / "chat.json", {"elements": [
        {"id": "Size", "value": 99}, {"id": "Color", "value": "#fff", "transparent": True},
        {"type": "group", "elements": [{"id": "Deep", "value": "mine"}]},
    ]})

    class User:
        source = tmp_path / "forced_settings.json"
        dir = templates

        def ship(self, *entries):
            write(self.source, {"settings": [
                dict(zip(("template", "id", "value", "version"), e)) for e in entries]})

        def values(self):
            config = json.loads((templates / "template_configs" / "chat.json").read_text(encoding="utf-8"))
            return config["elements"][0]["value"], config["elements"][1]["value"], config["elements"][2]["elements"][0]["value"]

        def set_size(self, value):
            path = templates / "template_configs" / "chat.json"
            config = json.loads(path.read_text(encoding="utf-8"))
            config["elements"][0]["value"] = value
            write(path, config)

        def start(self):
            return fs.apply_pending(self.source, templates)

    return User()


def test_applied_once_then_the_users_choice_is_kept(user):
    user.ship(("chat", "Size", 10, "1.15.0"), ("chat", "Deep", "new", "1.15.0"))
    assert user.start() == ["chat"]
    assert user.values() == (10, "#fff", "new")
    user.set_size(42)
    assert user.start() == [] and user.values()[0] == 42
    record = json.loads((user.dir / fs.RECORD_NAME).read_text(encoding="utf-8"))
    assert record["applied"]["chat/Size@1.15.0"] == {"replaced": 99}


def test_forcing_it_again_in_a_later_release_applies_again(user):
    user.ship(("chat", "Size", 10, "1.15.0"))
    user.start()
    user.set_size(42)
    user.ship(("chat", "Size", 20, "1.16.0"))
    assert user.start() == ["chat"] and user.values()[0] == 20


def test_new_install_with_shipped_values_is_not_rewritten(user):
    user.ship(("chat", "Size", 99, "1.15.0"))
    assert user.start() == []
    user.set_size(1)
    assert user.start() == [] and user.values()[0] == 1  # recorded on that first start


def test_unknown_template_or_setting_is_harmless(user):
    user.ship(("gone", "X", 1, "1.15.0"), ("chat", "Nope", 1, "1.15.0"), ("../evil", "X", 1, "1.15.0"))
    assert user.start() == [] and user.values()[0] == 99


def test_unreadable_config_is_tried_again_next_time(user):
    path = user.dir / "template_configs" / "chat.json"
    good = path.read_text(encoding="utf-8")
    user.ship(("chat", "Size", 10, "1.15.0"))
    path.write_text("{broken", encoding="utf-8")
    assert user.start() == [] and path.read_text(encoding="utf-8") == "{broken"
    path.write_text(good, encoding="utf-8")
    assert user.start() == ["chat"] and user.values()[0] == 10


def test_damaged_lists_do_not_stop_startup(user):
    assert user.start() == []  # no list shipped
    user.source.write_text("nope", encoding="utf-8")
    assert user.start() == []
    user.ship(("chat", "Size", 10, "1.15.0"))
    (user.dir / fs.RECORD_NAME).write_text("[]", encoding="utf-8")
    assert user.start() == ["chat"]


def test_source_checkout_is_left_alone():
    assert fs.apply_pending() == []


def test_color_transparency_travels_with_the_value():
    config = {"elements": [{"id": "C", "value": "#fff", "transparent": True}]}
    assert force_setting(config, {"id": "C", "value": "#000", "transparent": False}) == "#fff"
    assert config["elements"][0] == {"id": "C", "value": "#000", "transparent": False}


# ----- build.py ---------------------------------------------------------------

@pytest.fixture
def project(tmp_path):
    (tmp_path / "packaging").mkdir()
    shutil.copytree(ROOT / "templates" / "template_configs", tmp_path / "templates" / "template_configs")
    return tmp_path


def shipped(project):
    return json.loads((project / bld.FORCED_SETTINGS_FILE).read_text(encoding="utf-8"))["settings"]


def test_build_writes_the_template_and_the_shipped_list(project):
    path = project / "templates" / "template_configs" / "chat.json"
    before = path.read_bytes()
    lines = bld.apply_forced_template_settings(project, {"chat": {"BGOpacity": 0.5}}, "9.1.0")
    assert lines == ["chat.BGOpacity = 0.5"]
    assert shipped(project) == [{"template": "chat", "id": "BGOpacity", "value": 0.5, "version": "9.1.0"}]
    after = path.read_bytes()
    assert after.count(b"\r\n") == before.count(b"\r\n")
    changed = [(a, b) for a, b in zip(before.splitlines(), after.splitlines()) if a != b]
    assert len(before.splitlines()) == len(after.splitlines()) and len(changed) == 1


def test_later_builds_keep_history_and_follow_the_template(project):
    bld.apply_forced_template_settings(project, {"chat": {"BGOpacity": 0.5}}, "9.1.0")
    bld.apply_forced_template_settings(project, {"chat": ["ChatPadding"]}, "9.2.0")
    path = project / "templates" / "template_configs" / "chat.json"
    path.write_text(path.read_text(encoding="utf-8").replace('"value": 0.5', '"value": 0.75', 1), encoding="utf-8")
    bld.apply_forced_template_settings(project, {}, "9.10.0")
    entries = shipped(project)
    assert [(e["id"], e["version"]) for e in entries] == [("BGOpacity", "9.1.0"), ("ChatPadding", "9.2.0")]
    assert entries[0]["value"] == 0.75
    bld.apply_forced_template_settings(project, {"chat": ["BGOpacity"]}, "9.10.0")
    assert [(e["id"], e["version"]) for e in shipped(project)] == [("ChatPadding", "9.2.0"), ("BGOpacity", "9.10.0")]


@pytest.mark.parametrize("forced, message", [
    ({"nope": ["A"]}, "not a template"),
    ({"chat": ["Nope"]}, "no setting with that id"),
    ({"chat": {"BGOpacity": "0.5"}}, "same kind of value"),
    ({"chat": {"BGOpacity": True}}, "same kind of value"),
    ({"chat": {"BGOpacity": 3}}, "outside"),
    ({"chat": "BGOpacity"}, "use"),
])
def test_mistakes_stop_the_build_before_anything_is_written(project, forced, message):
    path = project / "templates" / "template_configs" / "chat.json"
    before = path.read_bytes()
    with pytest.raises(bld.ForcedSettingsError, match=message):
        bld.apply_forced_template_settings(project, {"chat": {"ChatPadding": 3, **forced.get("chat", {})}
                                                     if isinstance(forced.get("chat"), dict) else ["ChatPadding"],
                                                     **forced} if not isinstance(forced.get("chat"), dict)
                                           else {"chat": {"ChatPadding": 3, **forced["chat"]}}, "9.1.0")
    assert path.read_bytes() == before and not (project / bld.FORCED_SETTINGS_FILE).exists()


@pytest.mark.parametrize("eol", ["\n", "\r\n"])
def test_clear_empties_only_the_list(tmp_path, eol):
    script = tmp_path / "build.py"
    text = 'VERSION = "1"\n# FORCE_TEMPLATE_SETTINGS = {...}\nFORCE_TEMPLATE_SETTINGS = {\n    "chat": {"A": 1},  # why\n}\n\nX = {"a": 1}\n'
    script.write_bytes(text.replace("\n", eol).encode())
    assert bld.clear_forced_template_settings(script) is True
    expected = 'VERSION = "1"\n# FORCE_TEMPLATE_SETTINGS = {...}\nFORCE_TEMPLATE_SETTINGS = {}\n\nX = {"a": 1}\n'
    assert script.read_bytes() == expected.replace("\n", eol).encode()
    assert bld.clear_forced_template_settings(script) is False  # nothing left to do


def test_the_real_build_script_can_be_cleared(tmp_path):
    copy = tmp_path / "build.py"
    source = (ROOT / "build.py").read_text(encoding="utf-8")
    copy.write_text(source.replace("FORCE_TEMPLATE_SETTINGS = {}\n", 'FORCE_TEMPLATE_SETTINGS = {\n    "chat": ["A"],\n}\n', 1),
                    encoding="utf-8")
    assert bld.clear_forced_template_settings(copy) is True
    assert copy.read_text(encoding="utf-8") == source
