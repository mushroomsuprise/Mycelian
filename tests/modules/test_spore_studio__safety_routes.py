# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Tests for modules/spore_studio/safety_routes.py: the real overlay server's routes on a scratch folder."""

from __future__ import annotations

import sys
from pathlib import Path

if str(Path(__file__).resolve().parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parent))

import pytest  # noqa: E402

from _kept_support import env, files, ids, kept, model, save, sb, text  # noqa: E402,F401
from modules import web_engine  # noqa: E402
from modules.spore_studio import containers, template_versions as tv, unsaved_work as uw  # noqa: E402

API = "/api/spore-studio"


@pytest.fixture
def client(kept, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setattr(web_engine, "web_engine_instance", web_engine.web_engine_instance)
    for method in ("ensure_web_engine_heartbeat", "ensure_template_control_emit_worker", "_refresh_cached_listener"):
        monkeypatch.setattr(web_engine.WebEngine, method, lambda self: None)
    engine = web_engine.WebEngine(template_dir=str(kept.templates), port=5993)
    yield engine.app.test_client()
    engine._close_emit_wake_pipe()


def post(client, path, **body):
    answer = client.post(API + path, json=body)
    return answer.status_code, answer.get_json()


def test_unsaved_work_from_keeping_it_to_the_save(client):
    saved = save("bar", text("one"))
    loaded = tv.revision("bar")
    work = model("bar", elements=[text("one"), text("two")])
    assert post(client, "/draft/template/bar", model=work, owner="w1", loaded_revision=loaded)[1]["ok"]
    draft = client.get(f"{API}/draft/template/bar?revision={loaded}").get_json()["draft"]
    assert draft["older"] is False and len(draft["model"]["elements"]) == 2 and "preview_mocks" in draft["model"]
    answer = post(client, "/save", model=work, loaded_revision=loaded, draft_owner="w1")
    assert answer[0] == 200, answer
    assert client.get(f"{API}/draft/template/bar").get_json()["draft"] is None
    post(client, "/draft/template/bar", model=saved, owner="w1")
    assert post(client, "/draft/template/bar/drop", owner="w2")[1] == {"ok": False}
    assert post(client, "/draft/template/bar/drop", owner="w1")[1] == {"ok": True}


def test_work_that_wasnt_put_back_becomes_an_earlier_version(client):
    save("bar", text("one"))
    post(client, "/draft/template/bar", model=model("bar", elements=[text("old")]), owner="w1")
    post(client, "/draft/template/bar", model=model("bar", elements=[text("new")]), owner="w2", keep_other=True)
    post(client, "/draft/template/bar", model=model("bar", elements=[text("newer")]), owner="w2", keep_other=True)
    row, = client.get(f"{API}/versions/bar").get_json()["versions"]
    assert row["kind"] == "unsaved"
    found = client.get(f"{API}/versions/bar/{row['id']}").get_json()
    assert found["model"]["elements"][0]["id"] == "old" and "preview_mocks" in found["model"]
    assert client.get(f"{API}/versions/bar/123").status_code == 404


def test_what_isnt_a_draft_is_refused(client, monkeypatch):
    assert client.get(f"{API}/draft/other/bar").status_code == 404
    assert post(client, "/draft/other/bar/drop")[0] == 404
    assert post(client, "/draft/template/bar", model=[1])[0] == 400
    monkeypatch.setattr(uw, "MAX_BYTES", 10)
    assert post(client, "/draft/template/bar", model=model("bar"))[0] == 413


def test_delete_bin_restore(client):
    save("bar", text("one"))
    containers.create_container("Main", "main")
    assert post(client, "/delete", name="bar")[1]["bin"]
    assert post(client, "/containers/delete", route="main")[1]["bin"]
    items = client.get(f"{API}/bin").get_json()["items"]
    assert [i["name"] for i in items] == ["Main", "bar"]
    assert post(client, "/bin/restore", id=items[1]["id"])[1]["name"] == "bar" and ids("bar") == ["one"]
    assert post(client, "/bin/restore", id=items[1]["id"])[0] == 400
    assert post(client, "/bin/delete", all=True)[1] == {"ok": True}
    assert client.get(f"{API}/bin").get_json()["items"] == []
    assert post(client, "/bin/delete", id="../x")[0] == 400


def test_a_saved_scene_has_no_unsaved_work(client):
    scene = containers.create_container("Main", "main")
    uw.keep(uw.SCENE, "main", scene, owner="w1")
    assert post(client, "/containers/save", container={**scene, "route": "start"}, previous_route="main", draft_owner="w1")[1]["ok"]
    assert uw.read(uw.SCENE, "main") is None


def test_rename(client):
    save("bar", text("one"))
    save("foo", text("two"))
    assert post(client, "/rename", name="bar", new_name="my bar")[1] == {"ok": True, "old": "bar", "name": "my bar"}
    assert ids("my bar") == ["one"]
    for name, new in (("my bar", "foo"), ("my bar", ""), ("my bar", "a/b"), ("none", "x"), ("alerts", "x")):
        status, answer = post(client, "/rename", name=name, new_name=new)
        assert status == 400 and answer["error"]


def test_uses(client):
    save("bar", text("one"))
    containers.save_container({**containers.create_container("Main", "main"), "slots": [
        {"id": "s1", "template": "bar", "x": 0, "y": 0, "w": 100, "h": 100}]}, previous_route="main")
    assert {"what": "Scenes", "names": ["Main"], "note": ""} in post(client, "/uses", kind="template", name="bar")[1]["uses"]
    assert post(client, "/uses", kind="scene", name="main")[1] == {"uses": []}
    work = model("bar", elements=[{**text("p"), "props": {"src": "/assets/bar/a.png"}}])
    assert post(client, "/uses", kind="media", name="bar", rel_path="a.png", model=work)[1]["uses"][0]["names"] == ["p"]
