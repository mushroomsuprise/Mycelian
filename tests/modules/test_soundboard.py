# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Tests for modules/soundboard.py: pads, playing through the alerts overlay, and the action."""

from __future__ import annotations

import asyncio
import shutil
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pytest  # noqa: E402

from modules import connector_actions as ca, database_manager, path_utils  # noqa: E402
from modules import quick_actions, soundboard as sb, web_engine  # noqa: E402
from modules.saved_items import SavedItems  # noqa: E402


@pytest.fixture
def env(monkeypatch, tmp_path):
    docs, sent, routes = {}, [], {"Alerts"}
    monkeypatch.setattr(database_manager, "get_data_checked", lambda path: (docs.get(path), True))
    monkeypatch.setattr(database_manager, "set_data", lambda path, value: docs.__setitem__(path, value) or True)
    monkeypatch.setattr(sb, "_store", SavedItems(sb.DB_PATH, sb.clean_pad))
    monkeypatch.setattr(sb, "_volume", None)
    assets = tmp_path / "assets"
    (assets / "soundboard").mkdir(parents=True)
    (assets / "soundboard" / "air horn #1.mp3").write_bytes(b"x")
    (tmp_path / "secret.mp3").write_bytes(b"x")
    monkeypatch.setattr(path_utils, "get_assets_path", lambda *a: str(assets))
    monkeypatch.setattr(web_engine, "web_engine_instance", SimpleNamespace(
        safe_emit=lambda ev, data: sent.append((ev, data)), _overlay_connected_routes=lambda: routes))
    return SimpleNamespace(docs=docs, sent=sent, routes=routes)


HORN = {"name": "Horn", "sound": "/assets/soundboard/air horn #1.mp3", "volume": 50, "color": "#ff0000"}


def test_cleaning():
    assert sb.clean_pad({"name": "A"}) is None and sb.clean_pad({"sound": "/assets/a.mp3"}) is None
    pad = sb.clean_pad({"name": "A", "sound": "\\assets\\a.mp3", "volume": "900", "color": "red;x"})
    assert pad == {"name": "A", "sound": "/assets/a.mp3", "volume": 100, "color": ""}
    assert sb._percent("x") == 100 and sb._percent(float("nan"), 5) == 5 and sb._percent(-3) == 0


def test_play_uses_both_volumes_and_a_safe_address(env):
    pad = sb.store().save(HORN)
    assert sb.volume() == 100 and sb.set_volume(50) and env.docs[sb.SETTINGS_PATH] == {"volume": 50}
    assert sb.play(pad["id"]) == (True, "Playing “Horn”")
    assert env.sent == [("soundboard_play", {"url": "/assets/soundboard/air%20horn%20%231.mp3", "volume": 0.25})]
    assert sb.stop_all()[0] and env.sent[-1] == ("soundboard_stop", {})


def test_why_a_sound_does_not_play(env, monkeypatch):
    assert "no longer exists" in sb.play("nope")[1]
    sb.store().save({"name": "Gone", "sound": "/assets/soundboard/gone.mp3"})
    assert "missing" in sb.play("Gone")[1]
    sb.store().save(HORN)
    env.routes.clear()
    assert sb.play("Horn") == (False, sb.NOT_OPEN)
    monkeypatch.setattr(web_engine, "web_engine_instance", None)
    assert not sb.play("Horn")[0] and not sb.stop_all()[0] and env.sent == []


def test_only_sound_files_inside_assets(env):
    assert sb.sound_file(HORN["sound"]) is not None
    for bad in ("/assets/../secret.mp3", "/etc/a.mp3", "/assets/soundboard", "/assets/a.exe", "/assets/\0.mp3", ""):
        assert sb.sound_file(bad) is None


def test_unreadable_volume_is_not_remembered(env, monkeypatch):
    monkeypatch.setattr(database_manager, "get_data_checked", lambda path: (None, False))
    assert sb.volume() == 100
    monkeypatch.setattr(database_manager, "get_data_checked", lambda path: ({"volume": 30}, True))
    assert sb.volume() == 30


def test_pads_are_quick_actions(env):
    assert not any(a.group == "Soundboard" for a in quick_actions.user_actions())
    pad = sb.store().save(HORN)
    group = dict(quick_actions.grouped())["Soundboard"]
    assert [a.label for a in group] == ["Horn", "Stop all sounds"]
    assert quick_actions.run(sb.QUICK_PREFIX + pad["id"])[0] and quick_actions.run(sb.STOP_ID)[0]
    assert [ev for ev, _ in env.sent] == ["soundboard_play", "soundboard_stop"]


def test_connector_action(env, monkeypatch):
    problems = []
    monkeypatch.setattr(ca, "report_action_problem", lambda *a, **k: problems.append(a[-1]))

    def run(**config):
        action = ca.create_action(ca.ActionType.PLAY_SOUND, "a", "n", **config)
        return asyncio.run(action.execute({}, {}))

    sb.store().save(HORN)
    assert run(pad="Horn") and run(operation="stop") and not run(pad="gone")
    assert problems == ["That sound no longer exists"]


# ----- the overlay's side -----------------------------------------------------------------

_JS = r"""
const handlers = {}, clips = [];
const socket = { on: (name, fn) => { handlers[name] = fn; } };
class Audio {
  constructor(url) { this.url = url; this.paused = false; clips.push(this); }
  pause() { this.paused = true; } removeAttribute() {} load() {}
  play() { return Audio.fail ? Promise.reject(new Error("no")) : Promise.resolve(); }
}
console.warn = () => {};
BLOCK
const assert = require("assert");
(async () => {
  handlers.soundboard_play({ url: "https://evil.example/a.mp3" });
  handlers.soundboard_play(null);
  assert.strictEqual(clips.length, 0);
  handlers.soundboard_play({ url: "/assets/a.mp3", volume: 0.25 });
  handlers.soundboard_play({ url: "/assets/b.mp3", volume: 7 });
  assert.deepStrictEqual(clips.map(c => c.volume), [0.25, 1]);
  clips[0].onended();
  assert.strictEqual(soundboardClips.length, 1);
  handlers.soundboard_stop();
  assert.ok(soundboardClips.length === 0 && clips[1].paused);
  for (let i = 0; i < 20; i++) { handlers.soundboard_play({ url: "/assets/a.mp3" }); }
  assert.strictEqual(soundboardClips.length, 12);
  handlers.soundboard_stop();
  Audio.fail = true;
  handlers.soundboard_play({ url: "/assets/a.mp3" });
  await new Promise(r => setTimeout(r, 5));
  assert.strictEqual(soundboardClips.length, 0);
})().catch(e => { console.error(e); process.exit(1); });
"""


@pytest.mark.skipif(shutil.which("node") is None, reason="needs Node.js")
def test_overlay_plays_and_stops_sounds():
    page = (ROOT / "templates" / "alerts.html").read_text(encoding="utf-8")
    block = page[page.index("var soundboardClips"):page.index("// Connector action event listeners")]
    result = subprocess.run(["node", "-"], input=_JS.replace("BLOCK", block), capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stderr
