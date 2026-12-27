# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Tests for modules/overlay_sync.py: page revisions, presence, grouped saves, OBS refresh rounds."""

from __future__ import annotations

import concurrent.futures
import sys
import time
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pytest  # noqa: E402

from modules import obs_browser_docks, obs_helper_script, obs_service, overlay_sync  # noqa: E402

OBS_UA = "Mozilla/5.0 Chrome/103.0 OBS/30.1.2 Safari/537.36"
CHROME_UA = "Mozilla/5.0 Chrome/140.0 Safari/537.36"


class Engine(overlay_sync.OverlaySyncMixin):
    port = 5000

    def __init__(self, root: Path) -> None:
        self.template_dir = str(root)
        self.template_config_parser = SimpleNamespace(get_config_path=lambda name: str(root / f"{name}.json"))
        self.emitted = []
        self.invalidated = 0

    def safe_emit(self, event, data=None, to=None):
        self.emitted.append((event, data, to))
        return True

    def overlay_source_routes(self):
        return ["alerts", "chat"]

    def invalidate_all_template_configs_cache(self):
        self.invalidated += 1


@pytest.fixture
def engine(tmp_path, monkeypatch):
    for name in ("alerts", "chat"):
        (tmp_path / f"{name}.html").write_text(f"<head></head>{name}", encoding="utf-8")
        (tmp_path / f"{name}.json").write_text("{}", encoding="utf-8")
    monkeypatch.setattr(overlay_sync, "CONFIG_QUIET_SEC", 0.03)
    return Engine(tmp_path)


def hello(eng, sid, route, *, ua=OBS_UA, html=None, config=None, **extra):
    revs = eng.overlay_revisions(route) or ("", "")
    eng._sync_overlay_client(
        sid, route, {"html": revs[0] if html is None else html, "config": revs[1] if config is None else config, **extra}, ua
    )


def wait_for(check, timeout=2.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if check():
            return True
        time.sleep(0.01)
    return False


# --- revisions


def test_revisions_follow_file_contents_not_times(engine, tmp_path):
    first = engine.overlay_revisions("alerts")
    assert first and all(first)
    page = tmp_path / "alerts.html"
    page.write_text(page.read_text(encoding="utf-8"), encoding="utf-8")
    assert engine.overlay_revisions("alerts") == first
    page.write_text("changed", encoding="utf-8")
    html, config = engine.overlay_revisions("alerts")
    assert html != first[0] and config == first[1]
    assert engine.overlay_revisions("../alerts") is None
    assert engine.overlay_revisions("") is None


def test_inject_overlay_revision():
    page = overlay_sync.inject_overlay_revision("<head></head>", ("a", "b"))
    assert '<script>window.__MYCELIAN_REV__={"html":"a","config":"b"}</script>' in page
    again = overlay_sync.inject_overlay_revision(page, ("c", "d"))
    assert again.count("__MYCELIAN_REV__") == 1 and '"c"' in again
    assert overlay_sync.inject_overlay_revision("<p>", ("a", "b")) == "<p>"
    assert overlay_sync.inject_overlay_revision("<head></head>", None) == "<head></head>"


# --- a page that says hello


def test_current_page_gets_no_message(engine):
    hello(engine, "s1", "alerts")
    assert engine.emitted == []


def test_outdated_page_is_told_only_to_itself(engine):
    revs = engine.overlay_revisions("alerts")
    hello(engine, "s1", "alerts", html="old")
    hello(engine, "s2", "alerts", config="old")
    assert engine.emitted == [
        ("overlay_reload", {"rev": revs[0]}, "s1"),
        ("template_config_updated", {"template": "alerts", "config_rev": revs[1]}, "s2"),
    ]


def test_status_counts_only_direct_obs_pages_with_a_revision(engine):
    hello(engine, "obs", "alerts")
    hello(engine, "obs2", "Alerts", html="x")
    hello(engine, "browser", "alerts", ua=CHROME_UA)
    hello(engine, "inside-scene", "alerts", embed=True)
    engine._sync_overlay_client("before-update", "chat", {"path": "/chat"}, OBS_UA)
    engine.note_overlay_served("chat", CHROME_UA)
    assert engine.overlay_status() == {"alerts": {"open": 2, "served": 0}}
    engine.note_overlay_served("chat", OBS_UA)
    assert engine.overlay_status()["chat"]["served"] > 0
    engine._forget_overlay_client("obs")
    assert engine.overlay_status()["alerts"]["open"] == 1
    engine._reset_overlay_clients()
    assert engine.overlay_status() == {}


# --- grouped saves


def test_a_burst_of_saves_is_one_event(engine):
    engine.broadcast_template_config_updated("")
    for _ in range(10):
        engine.broadcast_template_config_updated("alerts")
    engine.broadcast_template_config_updated("chat")
    assert wait_for(lambda: len(engine.emitted) == 2)
    time.sleep(0.08)
    assert sorted(data["template"] for _, data, _ in engine.emitted) == ["alerts", "chat"]
    assert engine.emitted[0][1]["config_rev"] == engine.overlay_revisions("alerts")[1]


def test_endless_saves_still_go_out(engine, monkeypatch):
    monkeypatch.setattr(overlay_sync, "CONFIG_QUIET_SEC", 0.2)
    monkeypatch.setattr(overlay_sync, "CONFIG_MAX_WAIT_SEC", 0.1)
    end = time.monotonic() + 0.5
    while time.monotonic() < end and not engine.emitted:
        engine.broadcast_template_config_updated("alerts")
        time.sleep(0.02)
    assert engine.emitted


# --- files changed on disk


def test_file_change_reloads_open_pages_once_it_settles(engine, tmp_path):
    keeper = overlay_sync.OverlayKeeper(engine, now=0.0)
    hello(engine, "s1", "alerts")
    keeper.check_files(0)
    (tmp_path / "alerts.html").write_text("half", encoding="utf-8")
    keeper.check_files(0)
    (tmp_path / "alerts.html").write_text("whole file", encoding="utf-8")
    keeper.check_files(0)
    assert engine.emitted == []  # still being written
    keeper.check_files(0)
    rev = engine.overlay_revisions("alerts")[0]
    assert engine.emitted == [("overlay_reload", {"rev": rev}, "s1")]
    keeper.check_files(0)
    keeper.check_files(0)
    assert len(engine.emitted) == 1


def test_page_that_already_reloaded_is_left_alone(engine, tmp_path):
    keeper = overlay_sync.OverlayKeeper(engine, now=0.0)
    hello(engine, "s1", "alerts")
    keeper.check_files(0)
    (tmp_path / "alerts.html").write_text("new", encoding="utf-8")
    keeper.check_files(0)
    hello(engine, "s1", "alerts")
    keeper.check_files(0)
    assert engine.emitted == []


def test_settings_edited_by_hand_are_sent_but_saved_ones_not_twice(engine, tmp_path):
    keeper = overlay_sync.OverlayKeeper(engine, now=0.0)
    hello(engine, "s1", "alerts")
    keeper.check_files(0)
    (tmp_path / "alerts.json").write_text('{"a": 1}', encoding="utf-8")
    keeper.check_files(0)
    keeper.check_files(0)
    assert engine.invalidated == 1
    assert wait_for(lambda: len(engine.emitted) == 1)

    (tmp_path / "alerts.json").write_text('{"a": 2}', encoding="utf-8")
    engine.broadcast_template_config_updated("alerts")  # what a save does
    assert wait_for(lambda: len(engine.emitted) == 2)
    for _ in range(3):
        keeper.check_files(0)
    time.sleep(0.08)
    assert len(engine.emitted) == 2


# --- refresh rounds over OBS WebSocket


class FakeObs:
    def __init__(self):
        self.session = 0
        self.calls = []
        self.answers = []

    def is_connected(self):
        return self.session > 0

    def connection_session(self):
        return self.session

    def enqueue_refresh_mycelian_browser_sources(self, port, routes, *, status, pressed):
        self.calls.append((port, routes))
        future = concurrent.futures.Future()
        answer = self.answers.pop(0) if self.answers else (True, None, {"refreshed": []})
        if isinstance(answer, Exception):
            future.set_exception(answer)
        elif answer is not None:
            future.set_result(answer)
        return future


@pytest.fixture
def obs(monkeypatch):
    fake = FakeObs()
    monkeypatch.setattr(obs_service, "obs_service", fake)
    return fake


def run_obs(keeper, start, end):
    for second in range(start, end):
        keeper.check_obs(float(second))


def test_each_obs_connection_gets_one_check_when_all_is_well(engine, obs):
    keeper = overlay_sync.OverlayKeeper(engine, now=0.0)
    run_obs(keeper, 0, 5)
    assert obs.calls == []
    obs.session = 1
    run_obs(keeper, 5, 9)
    assert obs.calls == []  # open pages get time to reconnect first
    run_obs(keeper, 9, 100)
    assert obs.calls == [(5000, ["alerts", "chat"])]
    obs.session = 0
    run_obs(keeper, 100, 105)
    obs.session = 2  # OBS restarted while Mycelian runs
    run_obs(keeper, 105, 115)
    assert len(obs.calls) == 1
    run_obs(keeper, 115, 200)
    assert len(obs.calls) == 2


def test_rounds_stop_after_a_few_tries(engine, obs):
    keeper = overlay_sync.OverlayKeeper(engine, now=0.0)
    obs.session = 1
    obs.answers = [(True, None, {"refreshed": ["alerts"]}), RuntimeError("closed"), (False, "Not connected", None)] * 3
    run_obs(keeper, 0, 600)
    assert len(obs.calls) == overlay_sync.OBS_MAX_ROUNDS


def test_a_request_without_an_answer_does_not_block_later_rounds(engine, obs):
    keeper = overlay_sync.OverlayKeeper(engine, now=0.0)
    obs.session = 1
    obs.answers = [None]
    run_obs(keeper, 0, 300)
    assert len(obs.calls) == 2


# --- helper status and the notice


def test_helper_status_file_content(engine, obs, monkeypatch):
    written = []
    monkeypatch.setattr(obs_helper_script, "is_installed", lambda: False)
    monkeypatch.setattr(obs_helper_script, "write_status", lambda payload: written.append(payload) or True)
    keeper = overlay_sync.OverlayKeeper(engine, now=0.0)
    keeper.write_helper_status(1.0)
    assert written == []
    monkeypatch.setattr(obs_helper_script, "is_installed", lambda: True)
    hello(engine, "s1", "alerts")
    keeper.write_helper_status(1.0)
    keeper.write_helper_status(2.0)
    assert len(written) == 1  # unchanged and still fresh
    assert written[0]["active"] is True and written[0]["port"] == 5000
    assert written[0]["routes"] == {"alerts": {"open": 1, "served": 0}, "chat": {"open": 0, "served": 0}}
    obs.session = 1
    keeper.write_helper_status(3.0)
    assert written[-1]["active"] is False  # Mycelian does it over WebSocket
    keeper.write_helper_status(9.0)
    assert len(written) == 3


def test_notice_only_when_nothing_can_reload_the_sources(engine, obs, monkeypatch):
    told = []
    monkeypatch.setattr(obs_helper_script, "is_installed", lambda: False)
    monkeypatch.setattr(obs_helper_script, "saved_source_routes", lambda port, routes: ["alerts", "chat"])
    monkeypatch.setattr(obs_helper_script, "notify_sources_not_loaded", told.append)
    monkeypatch.setattr(obs_browser_docks, "obs_process_is_running", lambda: True)
    hello(engine, "s1", "alerts")
    keeper = overlay_sync.OverlayKeeper(engine, now=0.0)
    keeper.check_notice(5.0)
    assert told == []
    keeper.check_notice(30.0)
    keeper.check_notice(31.0)
    assert told == [["chat"]]
    obs.session = 1
    overlay_sync.OverlayKeeper(engine, now=0.0).check_notice(30.0)
    assert len(told) == 1


def test_tick_survives_a_failing_check(engine, monkeypatch):
    keeper = overlay_sync.OverlayKeeper(engine, now=0.0)
    ran = []
    monkeypatch.setattr(keeper, "check_files", lambda now: ran.append("files"))
    monkeypatch.setattr(keeper, "check_obs", lambda now: 1 / 0)
    monkeypatch.setattr(keeper, "write_helper_status", lambda now: ran.append("helper"))
    monkeypatch.setattr(keeper, "check_notice", lambda now: None)
    keeper.tick(1.0)
    keeper.tick(2.0)
    assert ran == ["helper", "files", "helper"]


# --- reload after a simulation


def test_reload_overlay_pages_leaves_previews_and_old_pages_alone(engine):
    hello(engine, "a", "alerts")
    hello(engine, "p", "chat", embed=True)
    hello(engine, "old", "chat", html="", config="")
    engine.emitted.clear()
    pages = engine.open_overlay_pages()
    assert {sid: p["reloads"] for sid, p in pages.items()} == {"a": True, "p": False, "old": False}
    assert pages["p"] == {"route": "chat", "embed": True, "reloads": False}
    engine.reload_overlay_pages("simulation-1")
    assert engine.emitted == [("overlay_reload", {"rev": "simulation-1"}, "a")]
