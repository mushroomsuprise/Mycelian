# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Tests for modules/obs_helper_script.py: installing the OBS script into scene collections."""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pytest  # noqa: E402

from modules import notification_engine, obs_browser_docks  # noqa: E402
from modules import obs_helper_script as helper  # noqa: E402

SCENE = {
    "name": "Größe 配信",
    "sources": [
        {"id": "browser_source", "name": "a", "settings": {"url": "http://127.0.0.1:5000/alerts"}},
        {"id": "browser_source", "name": "b", "settings": {"url": "127.0.0.1:5000/chat", "shutdown": True}},
        {"id": "browser_source", "name": "c", "settings": {"url": "http://127.0.0.1:5000/alerts?x=1"}},
        {"id": "browser_source", "name": "d", "settings": {"url": "https://example.com/alerts"}},
        {"id": "image_source", "name": "e", "settings": {}},
    ],
    "modules": {"scripts-tool": [{"path": "C:/mine/clock.lua", "settings": {"n": 0.1}}], "output-timer": {"x": 1}},
}


@pytest.fixture
def env(tmp_path, monkeypatch):
    class Env:
        running = False
        scenes = tmp_path / "obs" / "basic" / "scenes"

    Env.scenes.mkdir(parents=True)
    Env.main = Env.scenes / "Main.json"
    Env.main.write_text(json.dumps(SCENE, ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(obs_browser_docks, "mycelian_app_support_dir", lambda: tmp_path / "support")
    monkeypatch.setattr(
        obs_browser_docks, "iter_obs_config_paths",
        lambda: [tmp_path / "obs" / "user.ini", tmp_path / "obs" / "global.ini", tmp_path / "none" / "global.ini"],
    )
    monkeypatch.setattr(obs_browser_docks, "obs_process_is_running", lambda: Env.running)
    return Env


def scripts(path):
    return json.loads(path.read_text(encoding="utf-8"))["modules"]["scripts-tool"]


def test_install_while_obs_is_closed_keeps_everything_else(env):
    assert helper.is_installed() is False
    assert helper.install() == "ready"
    data = json.loads(env.main.read_text(encoding="utf-8"))
    mine = {"path": helper.script_path().as_posix(), "settings": {}}
    assert data["modules"]["scripts-tool"] == [*SCENE["modules"]["scripts-tool"], mine]
    data["modules"]["scripts-tool"].pop()
    assert data == SCENE
    backup = helper.helper_dir() / "obs_scene_backups" / "Main.json"
    assert json.loads(backup.read_text(encoding="utf-8")) == SCENE
    before = env.main.read_bytes()
    assert helper.register_if_possible() == 0
    assert env.main.read_bytes() == before
    assert list(env.scenes.iterdir()) == [env.main]


def test_install_while_obs_runs_waits_for_it_to_close(env):
    env.running = True
    before = env.main.read_bytes()
    assert helper.install() == "waiting"
    assert env.main.read_bytes() == before
    env.running = False
    (env.scenes / "New.json").write_text('{"sources": []}', encoding="utf-8")
    assert helper.register_if_possible() == 2
    assert helper.is_registered()
    assert len(scripts(env.scenes / "New.json")) == 1


def test_uninstall_waits_for_obs_and_leaves_other_scripts(env):
    helper.install()
    env.running = True
    assert helper.uninstall() == "waiting"
    assert helper.is_installed() is False
    env.running = False
    helper.register_if_possible()
    assert scripts(env.main) == SCENE["modules"]["scripts-tool"]
    assert not (helper.helper_dir() / "remove_pending").exists()
    assert helper.uninstall() == "removed"


def test_reinstall_cancels_a_pending_removal(env):
    helper.install()
    env.running = True
    helper.uninstall()
    helper.install()
    env.running = False
    helper.register_if_possible()
    assert helper.is_registered()


@pytest.mark.parametrize("text", ["not json", "[]", '{"sources": 1}', '{"sources": [], "modules": []}',
                                  '{"sources": [], "modules": {"scripts-tool": 5}}'])
def test_unexpected_files_are_never_rewritten(env, text):
    env.main.write_text(text, encoding="utf-8")
    assert helper.install() == "waiting"
    assert env.main.read_text(encoding="utf-8") == text


def test_file_changed_meanwhile_is_not_overwritten(env, monkeypatch):
    real = helper.json.dumps

    def slow(*args, **kwargs):
        env.main.write_text('{"sources": [], "by": "obs"}', encoding="utf-8")
        return real(*args, **kwargs)

    monkeypatch.setattr(helper.json, "dumps", slow)
    helper.install()
    assert json.loads(env.main.read_text(encoding="utf-8")) == {"sources": [], "by": "obs"}
    assert list(env.scenes.iterdir()) == [env.main]


def test_no_obs_on_this_computer(env):
    env.main.unlink()
    assert helper.install() == "no_obs"


def test_status_file(env):
    assert helper.write_status({"a": 1}) is False  # not installed: no folder
    helper.install()
    assert helper.write_status({"a": 1}) is True
    assert json.loads((helper.helper_dir() / helper.STATUS_NAME).read_text(encoding="utf-8")) == {"a": 1}


def test_saved_source_routes_skips_hidden_and_foreign_sources(env):
    assert helper.saved_source_routes(5000, ["alerts", "chat"]) == ["alerts"]
    assert helper.saved_source_routes(5001, ["alerts"]) == []
    env.main.unlink()
    assert helper.saved_source_routes(5000, ["alerts"]) == []


def test_notice_names_a_few_sources(monkeypatch):
    seen = []
    monkeypatch.setattr(notification_engine, "notify", lambda message, **kw: seen.append((message, kw)))
    helper.notify_sources_not_loaded(["a", "b", "c", "d", "e", "f", "g"])
    assert "/a, /b, /c, /d, /e and 2 more" in seen[0][0]


def test_obs_exit_watcher_registers_the_helper(monkeypatch):
    calls = []
    monkeypatch.setattr(helper, "register_if_possible", lambda: calls.append(1))
    obs_browser_docks._register_helper_script()
    monkeypatch.setattr(helper, "register_if_possible", lambda: 1 / 0)
    obs_browser_docks._register_helper_script()
    assert calls == [1]
