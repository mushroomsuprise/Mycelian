# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""modules/spore_studio/scene_live.py: boxes a connector shows or hides while live."""

import pytest

from modules.spore_studio import containers, scene_live


@pytest.fixture(autouse=True)
def scenes(tmp_path, monkeypatch):
    monkeypatch.setattr(containers, "get_template_path", lambda: str(tmp_path))
    monkeypatch.setattr(scene_live, "_overrides", {})
    return containers.save_container({"name": "Main", "route": "main", "slots": [
        {"id": "cam", "template": "camera"}, {"id": "chat", "template": "chat", "visible": False}]})


def test_show_hide_toggle_send_every_box(scenes):
    sent = []
    emit = lambda event, data: sent.append((event, data))  # noqa: E731
    assert scene_live.set_box("main", "chat", "show", emit) is True
    assert scene_live.set_box("main", "cam", "toggle", emit) is False
    assert scene_live.set_box("main", "cam", "toggle", emit) is True
    assert scene_live.set_box("main", "cam", "hide", emit) is False
    assert sent[-1] == ("spore_scene_boxes", {"scene": "main", "boxes": {"cam": False, "chat": True}})
    assert containers.load_container("main") == scenes, "the saved scene stays as designed"


def test_missing_scene_or_box():
    with pytest.raises(scene_live.SceneBoxError, match="gone"):
        scene_live.set_box("gone", "cam", "show")
    with pytest.raises(scene_live.SceneBoxError, match="Main"):
        scene_live.set_box("main", "nope", "show")
    assert scene_live.overrides("main") == {}


def test_saving_keeps_other_boxes_and_drops_the_changed_one(scenes):
    scene_live.set_box("main", "chat", "show")
    scene_live.set_box("main", "cam", "hide")
    containers.save_container({**scenes, "spacing": 4}, previous_route="main")
    assert scene_live.overrides("main") == {"chat": True, "cam": False}
    scenes["slots"][0]["visible"] = False  # the user changes Visible of the camera
    containers.save_container({**scenes, "route": "second"}, previous_route="main")
    assert scene_live.overrides("main") == {} and scene_live.overrides("second") == {"chat": True}


def test_deleting_forgets(scenes):
    scene_live.set_box("main", "cam", "hide")
    containers.delete_container("main")
    assert scene_live.overrides("main") == {}
