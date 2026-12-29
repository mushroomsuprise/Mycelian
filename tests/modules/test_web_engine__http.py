# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Overlay pages and routes over HTTP: the newest file is served, slow work stops nobody, odd input gets an answer."""

from __future__ import annotations

import io
import json
import os
import sys
import threading
from types import SimpleNamespace

import pytest
import requests

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

from modules import web_engine  # noqa: E402
from modules.spore_studio import assets_watcher, containers, save_pipeline  # noqa: E402

from _event_app import start_server  # noqa: E402

PAGE = "<html><head></head><body>%s</body></html>"


def write(engine, name, body, config=None, age=0):
    path = os.path.join(engine.template_dir, f"{name}.html")
    with open(path, "w", encoding="utf-8") as f:
        f.write(PAGE % body)
    os.utime(path, (1_700_000_000 - age, 1_700_000_000 - age))
    if config is not None:
        with open(engine.template_config_parser.get_config_path(name), "w", encoding="utf-8") as f:
            json.dump(config, f)


@pytest.fixture
def engine(tmp_path, monkeypatch):
    monkeypatch.setattr(web_engine, "web_engine_instance", web_engine.web_engine_instance)
    for method in ("ensure_web_engine_heartbeat", "ensure_template_control_emit_worker", "_refresh_cached_listener"):
        monkeypatch.setattr(web_engine.WebEngine, method, lambda self: None)
    (tmp_path / "template_configs").mkdir()
    eng = web_engine.WebEngine(template_dir=str(tmp_path), port=5993)
    yield eng
    eng._close_emit_wake_pipe()


@pytest.fixture
def client(engine, monkeypatch):
    from modules import streamdeck_pairing

    monkeypatch.setattr(streamdeck_pairing, "get_code", lambda: "TEST-CODE")
    c = engine.app.test_client()
    c.environ_base["HTTP_X_MYCELIAN_PAIRING"] = "TEST-CODE"
    return c


def text(response):
    return response.get_data(as_text=True)


@pytest.mark.parametrize("packaged", [False, True])
def test_a_saved_overlay_is_served_at_its_next_load(tmp_path, monkeypatch, packaged):
    monkeypatch.setattr(sys, "frozen", packaged, raising=False)
    monkeypatch.delenv("MYCELIAN_DEV", raising=False)
    monkeypatch.setattr(web_engine.WebEngine, "ensure_web_engine_heartbeat", lambda self: None)
    (tmp_path / "template_configs").mkdir()
    eng = web_engine.WebEngine(template_dir=str(tmp_path), port=5993)
    page = eng.app.test_client()
    for age, version in enumerate(("one", "two", "three")):
        write(eng, "demo", f"version {version}", age=100 - age)
        assert f"version {version}" in text(page.get("/demo"))
    eng._close_emit_wake_pipe()


def test_an_overlay_that_reads_its_address_is_not_served_from_another_address(engine, client):
    write(engine, "demo", "team {{ request.args.get('team', 'none') }}")
    assert "team red" in text(client.get("/demo?team=red"))
    assert "team blue" in text(client.get("/demo?team=blue"))
    assert "team none" in text(client.get("/demo"))
    assert "team red" in text(client.get("/demo?mycelian_embed=1&team=red"))
    assert "team blue" in text(client.get("/demo?mycelian_embed=1&team=blue"))


def test_a_preview_draft_shows_only_on_its_own_overlay(engine, client):
    write(engine, "first", "FIRST")
    write(engine, "second", "SECOND")
    engine._preview_sessions["tok"] = {"template": "first", "overrides": {}, "ts": 9e12,
                                       "draft_html": PAGE % "DRAFT", "draft_config": {"elements": []}}
    assert "DRAFT" in text(client.get("/first?__preview_token=tok"))
    other = text(client.get("/second?__preview_token=tok"))
    assert "SECOND" in other and "DRAFT" not in other


def test_routes_still_list_their_methods_after_a_rebuild(engine, client):
    write(engine, "demo", "x")
    assert engine._rebuild_url_map() is True
    answer = client.options("/api/spore-studio/preview/release")
    assert answer.status_code == 200 and "POST" in answer.headers["Allow"] and text(answer) == ""
    assert client.get("/demo").status_code == 200


@pytest.mark.parametrize("url", ["/api/streamdeck/template_action", "/api/streamdeck/deeplink/template_action"])
def test_a_button_for_a_deleted_overlay_says_so(engine, client, monkeypatch, url):
    sent = []
    monkeypatch.setattr(engine, "safe_emit", lambda event, *a, **k: sent.append(event))
    press = {"templateName": "demo", "actionName": "reset"}
    answer = client.post(url, json=press)
    assert answer.status_code == 404 and answer.get_json()["success"] is False and sent == []
    write(engine, "demo", "x")
    assert client.post(url, json=press).get_json()["success"] is True and sent
    assert client.post(url, json={**press, "templateName": "../demo"}).status_code == 404


@pytest.mark.parametrize("body", ["[1]", "null", '"x"', "5", "{broken"])
@pytest.mark.parametrize("url", [
    "/api/spore-studio/save", "/api/spore-studio/create", "/api/spore-studio/delete", "/api/spore-studio/export",
    "/api/spore-studio/containers/create", "/api/spore-studio/containers/save", "/api/spore-studio/preview/draft",
    "/api/spore-studio/preview/register", "/api/spore-studio/js-popout/open", "/api/streamdeck/template_action",
    "/api/streamdeck/adjust_goal", "/api/streamdeck/trigger_connector"])
def test_a_body_that_is_no_object_is_refused_politely(client, url, body):
    assert client.post(url, data=body, content_type="application/json").status_code == 400


def test_a_scene_with_an_endless_width_is_refused(client):
    answer = client.post("/api/spore-studio/containers/create", data='{"name": "wide", "width": 1e999}',
                         content_type="application/json")
    assert answer.status_code == 400


def test_opening_a_deleted_overlay_in_the_editor_is_not_found(client):
    answer = client.get("/api/spore-studio/model/deleted_one")
    assert answer.status_code == 404 and "deleted_one" in answer.get_json()["error"]
    assert ".html" not in answer.get_json()["error"]


def test_new_scenes_and_overlays_stay_off_the_phone_remote_page():
    assert containers.suggest_route("Remote") == "scene"
    with pytest.raises(containers.ContainerError):
        containers.create_container("Any", "Remote")
    with pytest.raises(save_pipeline.SporeStudioError):
        save_pipeline.create_template("remote")
    assert containers.validate_route_syntax("remote") == "remote"  # an old one can still be opened and deleted
    assert save_pipeline.check_name("remote") == "remote"


# ------------------------------------------------------------------ on a running server


@pytest.fixture
def server(tmp_path):
    (tmp_path / "template_configs").mkdir()
    eng = start_server(str(tmp_path))
    yield eng
    eng.stop()


def test_slow_work_does_not_stop_the_other_overlays(server, monkeypatch):
    from modules import phone_remote

    release, started = threading.Event(), threading.Semaphore(0)

    def slow(result):
        def work(*args):
            started.release()
            assert release.wait(20)
            return result
        return work

    monkeypatch.setattr(web_engine, "spore_studio_point_rewards", slow({"status": "ok", "rewards": []}))
    monkeypatch.setattr(assets_watcher, "save_uploaded_asset", slow({"files": []}))
    monkeypatch.setattr(phone_remote, "get_phone_remote", lambda: SimpleNamespace(
        is_enabled=lambda: True, token_ok=lambda token: True,
        run_action=slow((True, "done")), run_connector=slow((True, "done"))))
    base = f"http://127.0.0.1:{server.port}"
    ours = {"X-Mycelian-Remote": "1"}
    calls = [
        lambda: requests.get(f"{base}/api/spore-studio/point-rewards", timeout=30),
        lambda: requests.post(f"{base}/api/spore-studio/assets/demo/upload",
                              files={"file": ("a.png", io.BytesIO(b"x"))}, timeout=30),
        lambda: requests.post(f"{base}/remote/api/action", json={"action": "spotify_next"}, headers=ours, timeout=30),
        lambda: requests.post(f"{base}/remote/api/action", json={"connector": "c1"}, headers=ours, timeout=30),
    ]
    codes = []
    threads = [threading.Thread(target=lambda call=call: codes.append(call().status_code)) for call in calls]
    try:
        for thread in threads:
            thread.start()
        for _ in threads:
            assert started.acquire(timeout=10)
        assert requests.get(f"{base}/api/dock-boot.js", timeout=5).status_code == 200  # while all four wait
    finally:
        release.set()
        for thread in threads:
            thread.join(20)
    assert codes == [200, 200, 200, 200]
