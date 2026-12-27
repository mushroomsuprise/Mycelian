# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""modules/spore_studio/obs_link.py: a guide's last step, getting the overlay into OBS."""

import types

import pytest

from modules.spore_studio import containers, obs_link, template_parser_back


class FakeObs:
    def __init__(self, connected=True, enabled=True, scenes=("Live", "Break"), urls=None):
        self.connected, self.enabled = connected, enabled
        self.scenes, self.urls = list(scenes), urls or {}
        self.created, self.refreshed, self.scanned = [], 0, 0
        self.create_result = (True, "Added “goal”")

    def is_connected(self):
        return self.connected

    def is_enabled(self):
        return self.enabled

    def get_connector_snapshot(self):
        return {"scene_names": self.scenes, "current_program_scene_name": "Live"}

    def refresh_snapshot_blocking(self, timeout_s=12.0):
        self.refreshed += 1
        self.scenes = ["Late"]
        return True, ""

    def list_scene_browser_urls_blocking(self, timeout_s=12.0):
        self.scanned += 1
        return True, {"taken_names": [], "urls_by_scene": self.urls}

    def create_browser_source_blocking(self, **kwargs):
        self.created.append(kwargs)
        return self.create_result


@pytest.fixture
def setup(monkeypatch):
    obs = FakeObs()
    monkeypatch.setattr(obs_link, "_obs", lambda: obs)
    monkeypatch.setattr(template_parser_back, "design_size", lambda n: (800, 160) if n == "Goal" else None)
    monkeypatch.setattr(containers, "container_route_exists", lambda r: r == "main")
    monkeypatch.setattr(containers, "load_container", lambda r: {"name": "Main scene", "width": 1280, "height": 720})
    pages = {}
    engine = types.SimpleNamespace(
        port=5000, _local_connect_host=lambda: "127.0.0.1",
        overlay_source_routes=lambda: ["Goal", "main", "chat"], overlay_status=lambda: pages)
    return engine, obs, pages


def test_status_connected(setup):
    engine, obs, pages = setup
    out = obs_link.status(engine, "goal")
    assert out["url"] == "http://127.0.0.1:5000/Goal"
    assert (out["width"], out["height"]) == (800, 160)
    assert out["scenes"] == ["Live", "Break"] and out["current"] == "Live"
    assert out["connected"] and out["enabled"] and not out["open"] and out["in_scenes"] == []
    pages["goal"] = {"open": 1, "served": 0}
    assert obs_link.status(engine, "goal")["open"] is True


def test_status_finds_scenes_that_already_show_it(setup):
    engine, obs, _pages = setup
    obs.urls = {"Live": ["http://127.0.0.1:5000/chat"], "Break": ["127.0.0.1:5000/Goal"]}
    assert obs_link.status(engine, "Goal")["in_scenes"] == ["Break"]
    scans = obs.scanned
    assert obs_link.status(engine, "Goal", scan=False)["in_scenes"] == []
    assert obs.scanned == scans, "polling doesn't question OBS"


def test_status_not_connected_never_asks_obs(setup):
    engine, obs, _pages = setup
    obs.connected = obs.enabled = False
    out = obs_link.status(engine, "main")
    assert out["scenes"] == [] and out["in_scenes"] == [] and not out["connected"]
    assert (out["source"], out["width"], out["height"]) == ("Main scene", 1280, 720)
    assert obs.scanned == obs.refreshed == 0


def test_status_asks_for_scenes_when_the_list_is_empty(setup):
    engine, obs, _pages = setup
    obs.scenes = []
    assert obs_link.status(engine, "chat")["scenes"] == ["Late"]
    assert obs_link.status(engine, "chat")["width"] == 1920


def test_add_creates_a_source(setup):
    engine, obs, _pages = setup
    out = obs_link.add(engine, "Goal", " Live ")
    assert out == {"ok": True, "already": False, "message": "Added “goal”"}
    assert obs.created == [{"scene_name": "Live", "input_name": "Goal", "url": "http://127.0.0.1:5000/Goal",
                            "width": 800, "height": 160}]


def test_add_twice_makes_one_source(setup):
    engine, obs, _pages = setup
    obs.urls = {"Live": ["http://127.0.0.1:5000/Goal"]}
    assert obs_link.add(engine, "Goal", "Live")["already"] is True
    assert obs.created == []


def test_add_reports_obs_refusal(setup):
    engine, obs, _pages = setup
    obs.create_result = (False, "")
    assert obs_link.add(engine, "Goal", "Live") == {"ok": False, "already": False, "message": "OBS didn't add the source."}


@pytest.mark.parametrize("payload, text", [
    ({"name": "nope", "scene": "Live"}, "Save it first"),
    ({"name": "", "scene": "Live"}, "Save it first"),
    ({"name": "Goal", "scene": " "}, "Pick an OBS scene"),
    (None, "Save it first"),
])
def test_handle_bad_requests(setup, payload, text):
    body, code = obs_link.handle(setup[0], "POST", payload)
    assert code == 400 and text in body["error"]


def test_handle_routes_and_failures(setup, monkeypatch):
    engine, obs, _pages = setup
    body, code = obs_link.handle(engine, "GET", {"name": "Goal", "scan": "0"})
    assert code == 200 and obs.scanned == 0 and body["route"] == "Goal"
    assert obs_link.handle(engine, "POST", {"name": "Goal", "scene": "Live"})[1] == 200
    obs.connected = False
    body, code = obs_link.handle(engine, "POST", {"name": "Goal", "scene": "Live"})
    assert code == 400 and "isn't connected" in body["error"]
    monkeypatch.setattr(obs_link, "_obs", lambda: (_ for _ in ()).throw(RuntimeError("boom")))
    body, code = obs_link.handle(engine, "GET", {"name": "Goal"})
    assert code == 500 and "boom" not in body["error"]
