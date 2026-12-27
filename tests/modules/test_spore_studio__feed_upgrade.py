# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Tests for modules/spore_studio/feed_upgrade.py (startup conversion of user templates)."""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pytest  # noqa: E402

from modules import path_utils  # noqa: E402
from modules.spore_studio import feed_upgrade as fu  # noqa: E402

OLD_FEED = {"id": "f1", "source": {"kind": "event", "events": ["next_alert"]},
            "mapping": {"template": "{username}!"}, "target": {"id": "set_text", "options": {}}}


def _old_model(name="mine"):
    return {
        "template_name": name, "alert_system": "queue", "design": {"width": 400, "height": 100},
        "duration_seconds": 5, "advanced_js": "",
        "elements": [{"id": "t1", "type": "text", "position": {"x": 0, "y": 0}, "size": {"w": 100, "h": 40},
                      "props": {"text": "hi"}, "data_feed": [OLD_FEED]}],
    }


@pytest.fixture
def tdir(tmp_path, monkeypatch):
    """A throwaway templates/assets/data folder; nothing may reach the real ones."""
    import modules
    from modules import notification_engine, template_config_parser
    from modules.spore_studio import containers, overlay_recovery_inject, save_pipeline, template_parser_back, template_reverse_parser

    templates = tmp_path / "templates"
    assets = tmp_path / "assets"
    (templates / "_spore").mkdir(parents=True)
    (templates / "template_configs").mkdir()
    assets.mkdir()

    def tpl_path(rel=""):
        return str(templates / rel) if rel else str(templates)

    def assets_path(rel=""):
        return str(assets / rel) if rel else str(assets)

    for mod in (save_pipeline, template_parser_back, template_reverse_parser, containers):
        monkeypatch.setattr(mod, "get_template_path", tpl_path)
    monkeypatch.setattr(path_utils, "get_template_path", tpl_path)
    monkeypatch.setattr(save_pipeline, "get_assets_path", assets_path)
    monkeypatch.setattr(path_utils, "get_assets_path", assets_path)
    monkeypatch.setattr(template_config_parser, "get_data_path", lambda rel: str(tmp_path / rel))
    monkeypatch.setattr(modules, "web_engine", type("E", (), {"web_engine_instance": None}), raising=False)
    monkeypatch.setattr(notification_engine, "notify", lambda *a, **k: None)
    overlay_recovery_inject._has_local_socket_io.cache_clear()
    yield templates
    overlay_recovery_inject._has_local_socket_io.cache_clear()  # it remembers the answer for this folder


def _write(tdir, name, model, html="<html>old</html>", config='{"old": true}'):
    (tdir / "_spore" / f"{name}.spore.json").write_text(json.dumps(model), encoding="utf-8")
    if html is not None:
        (tdir / f"{name}.html").write_text(html, encoding="utf-8")
    (tdir / "template_configs" / f"{name}.json").write_text(config, encoding="utf-8")


def test_model_needs_upgrade():
    assert fu.model_needs_upgrade(_old_model()) is True
    assert fu.model_needs_upgrade(None) is False
    assert fu.model_needs_upgrade({"legacy": True, "elements": [{"data_feed": [OLD_FEED]}]}) is False
    v2 = {"elements": ["junk", {"type": "text", "data_feed": [{"v": 2, "actions": []}, "junk"]}]}
    assert fu.model_needs_upgrade(v2) is False
    assert fu.model_needs_upgrade({"elements": [{"type": "counter", "counter": {"rules": [{"event": "e"}]}}]}) is True
    assert fu.model_needs_upgrade({"elements": [{"type": "text", "text_mode": "counter"}]}) is True
    assert fu.model_needs_upgrade({"elements": [{"type": "marquee", "text_mode": "data_display"}]}) is True
    assert fu.model_needs_upgrade({"elements": [{"type": "image", "text_mode": "counter"}]}) is False


def test_templates_needing_upgrade_scans_sidecars(tdir):
    _write(tdir, "mine", _old_model())
    _write(tdir, "fresh", {"template_name": "fresh", "elements": []})
    (tdir / "_spore" / "broken.spore.json").write_text("{nope", encoding="utf-8")
    (tdir / "_spore" / "notes.txt").write_text("x", encoding="utf-8")
    nameless = _old_model()
    del nameless["template_name"]
    _write(tdir, "nameless", nameless)
    rows = fu.templates_needing_upgrade(str(tdir))
    assert [r["name"] for r in rows] == ["mine", "nameless"]
    assert fu.templates_needing_upgrade(str(tdir / "missing")) == []


def test_upgrade_backs_up_converts_and_is_idempotent(tdir):
    _write(tdir, "mine", _old_model(), html=None)  # no overlay yet: built from the boilerplate
    result = fu.upgrade_user_templates(str(tdir), clock=lambda: 0)
    assert result["upgraded"] == ["mine"] and result["failed"] == [] and result["problems"] == {}
    backup = Path(result["backup_dir"])
    assert backup.parent.name == "_backup" and backup.parent.parent.name == "_spore"
    assert sorted(p.name for p in backup.iterdir()) == ["mine.json", "mine.spore.json"]
    assert (backup / "mine.json").read_text(encoding="utf-8") == '{"old": true}'
    sidecar = json.loads((tdir / "_spore" / "mine.spore.json").read_text(encoding="utf-8"))
    (feed,) = sidecar["elements"][0]["data_feed"]
    assert feed["v"] == 2 and feed["actions"][0]["target"] == "set_text" and feed["value"]["text"] == "{username}!"
    assert "__sporeFeeds" in (tdir / "mine.html").read_text(encoding="utf-8")
    # nothing left to do
    assert fu.upgrade_user_templates(str(tdir)) == {"upgraded": [], "failed": [], "problems": {}, "backup_dir": ""}
    # the backup folder is not scanned as templates
    assert fu.templates_needing_upgrade(str(tdir)) == []


def test_upgrade_reports_failures_and_problems(tdir):
    _write(tdir, "bad", _old_model("bad"))
    _write(tdir, "odd", _old_model("odd"))

    def save(model):
        if model["template_name"] == "bad":
            raise RuntimeError("disk full")
        model["elements"][0]["data_feed"] = [{"v": 2, "source": {"kind": "event", "events": []}, "actions": []}]
        return model

    result = fu.upgrade_user_templates(str(tdir), save=save)
    assert result["failed"] == [{"name": "bad", "error": "disk full"}]
    assert result["upgraded"] == ["odd"]
    assert {p["message"] for p in result["problems"]["odd"]} >= {"No event is chosen, so this rule never runs."}
    # save returning nothing falls back to the model it was given
    _write(tdir, "plain", _old_model("plain"))
    assert fu.upgrade_user_templates(str(tdir), save=lambda m: None)["upgraded"][-1] == "plain"


def test_notify_upgrade_result(monkeypatch):
    from modules import notification_engine as ne

    notes = []
    monkeypatch.setattr(ne, "notify", lambda msg, **kw: notes.append((msg, kw)))
    fu.notify_upgrade_result({"upgraded": [], "failed": []})
    assert notes == []
    fu.notify_upgrade_result({"upgraded": ["Card"], "failed": [], "problems": {}, "backup_dir": "/b/1"})
    ((msg, kw),) = notes
    assert kw["title"] == "“Card” now uses the new rules" and kw["type"] == "success"
    assert kw["actions"] == [{"kind": "navigate", "main_tab": "Spore Studio", "spore_template": "Card"}]
    assert kw["details"].splitlines() == ["Card: converted", "Backups: /b/1"]
    notes.clear()
    many = [f"t{i}" for i in range(7)]
    fu.notify_upgrade_result({
        "upgraded": many, "failed": [{"name": "zz", "error": "boom"}],
        "problems": {n: [{"element": "e", "feed": "f", "message": "m"}] for n in many[:6]},
    })
    ((msg, kw),) = notes
    assert kw["title"] == "7 Spore templates now use the new rules" and kw["type"] == "warning"
    assert "and 2 more" in msg and kw["actions"] == [{"kind": "navigate", "main_tab": "Spore Studio"}]
    assert "zz: not converted (boom)" in kw["details"] and "t0: e/f: m" in kw["details"]


def test_run_startup_upgrade_never_raises(monkeypatch, caplog):
    def boom(*a, **k):
        raise RuntimeError("nope")

    monkeypatch.setattr(fu, "upgrade_user_templates", boom)
    assert fu.run_startup_upgrade()["upgraded"] == []
    monkeypatch.setattr(fu, "upgrade_user_templates", lambda: {"upgraded": ["x"], "failed": []})
    monkeypatch.setattr(fu, "notify_upgrade_result", boom)
    assert fu.run_startup_upgrade()["upgraded"] == ["x"]
    assert "feed upgrade failed" in caplog.text and "notice failed" in caplog.text


def test_backup_includes_the_overlay(tdir):
    _write(tdir, "mine", _old_model())
    stamp_dir = fu._backup(str(tdir), "mine", str(tdir / "_spore" / "mine.spore.json"), "s1")
    assert sorted(p.name for p in Path(stamp_dir).iterdir()) == ["mine.html", "mine.json", "mine.spore.json"]
    assert (Path(stamp_dir) / "mine.html").read_text(encoding="utf-8") == "<html>old</html>"


def test_upgrade_keeps_source_settings_values(tdir):
    _write(tdir, "mine", _old_model(), html=None)
    fu.upgrade_user_templates(str(tdir))
    cfg_path = tdir / "template_configs" / "mine.json"
    cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
    rows = [el for el in cfg.get("elements", []) if isinstance(el, dict) and "value" in el and "id" in el]
    assert rows, "the compiled config has settings"
    custom = next(r for r in rows if r["id"] not in ("DesignWidth", "DesignHeight") and not r["id"].endswith("_format"))
    custom["value"] = "user picked this"
    cfg_path.write_text(json.dumps(cfg), encoding="utf-8")
    # an old template is upgraded again (e.g. restored from a backup)
    _write(tdir, "mine", _old_model(), html=None, config=json.dumps(cfg))
    fu.upgrade_user_templates(str(tdir))
    after = json.loads(cfg_path.read_text(encoding="utf-8"))
    kept = next(el for el in after["elements"] if isinstance(el, dict) and el.get("id") == custom["id"])
    assert kept["value"] == "user picked this"
    fu._keep_source_settings(str(cfg_path), None)
    fu._keep_source_settings(str(tdir / "missing.json"), {"a": 1})
