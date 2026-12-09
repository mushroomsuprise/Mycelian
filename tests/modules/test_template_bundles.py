# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Template share bundles: export → preview → install round trip, name clashes, value carry-over,
and the import guards (paths, links, sizes, zip bombs, wrong format)."""

from __future__ import annotations


import json
import os
import stat
import sys
import zipfile
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pytest  # noqa: E402

import modules  # noqa: E402
from modules import notification_engine, path_utils, template_bundles as tb, template_config_parser  # noqa: E402
from modules.spore_studio import containers, save_pipeline as sp  # noqa: E402
from modules.spore_studio import template_outputs, template_parser_back, template_reverse_parser  # noqa: E402


@pytest.fixture
def sb(tmp_path, monkeypatch):
    templates, assets = tmp_path / "templates", tmp_path / "assets"
    (templates / "template_configs").mkdir(parents=True)
    assets.mkdir()

    def tpl_path(rel=""):
        return os.path.join(str(templates), rel) if rel else str(templates)

    def assets_path(rel=""):
        return os.path.join(str(assets), rel) if rel else str(assets)

    for mod in (sp, template_parser_back, template_reverse_parser, containers):
        monkeypatch.setattr(mod, "get_template_path", tpl_path)
    monkeypatch.setattr(path_utils, "get_template_path", tpl_path)
    monkeypatch.setattr(sp, "get_assets_path", assets_path)
    monkeypatch.setattr(path_utils, "get_assets_path", assets_path)
    monkeypatch.setattr(template_config_parser, "get_data_path", lambda rel: str(tmp_path / rel))
    monkeypatch.setattr(modules, "web_engine", SimpleNamespace(web_engine_instance=None), raising=False)
    monkeypatch.setattr(notification_engine, "notify", lambda *a, **k: None)
    template_outputs.invalidate_cache()
    yield SimpleNamespace(templates=templates, assets=assets, tmp=tmp_path)
    template_outputs.invalidate_cache()


def model(name="neon", **extra):
    m = {"template_name": name, "alert_system": "queue", "design": {"width": 640, "height": 360},
         "duration_seconds": 5, "queued": False, "advanced_js": "",
         "elements": [{"id": "logo", "type": "image", "position": {"x": 0, "y": 0}, "size": {"w": 100, "h": 100},
                       "props": {"src": f"/assets/{name}/logo.png"}},
                      {"id": "title", "type": "text", "position": {"x": 10, "y": 20}, "size": {"w": 200, "h": 40},
                       "props": {"text": "Hello", "font_size": 24}, "source_settings_expose": {"text": True}}]}
    m.update(extra)
    return m


def make_template(sb, name="neon"):
    sp.save_template(model(name))
    (sb.assets / name / "logo.png").write_bytes(b"\x89PNG fake")
    (sb.assets / name / "notes.exe").write_bytes(b"MZ")


def test_round_trip_with_rename_and_values(sb):
    make_template(sb)
    cfg_path = template_config_parser.TemplateConfigParser().get_config_path("neon")
    cfg = json.loads(Path(cfg_path).read_text())
    title = next(e for e in cfg["elements"] if e.get("id") == "titleText")
    title["value"] = "Shared hello"
    Path(cfg_path).write_text(json.dumps(cfg))
    out = tb.export_bundle("neon", str(sb.tmp / "neon"))
    assert out.endswith(".mycelian")
    names = zipfile.ZipFile(out).namelist()
    assert "assets/logo.png" in names and "assets/notes.exe" not in names and not any(n.endswith(".html") for n in names)
    info = tb.preview_bundle(out)
    assert (info.template_name, info.install_name, info.asset_count, info.elements) == ("neon", "neon 2", 1, 2)
    installed = tb.install_bundle(out)
    assert installed == "neon 2"
    assert (sb.assets / "neon 2" / "logo.png").read_bytes() == b"\x89PNG fake"
    side = template_parser_back.load_sidecar("neon 2")
    assert side["elements"][0]["props"]["src"] == "/assets/neon 2/logo.png"
    assert (sb.templates / "neon 2.html").is_file()
    new_cfg = json.loads(Path(template_config_parser.TemplateConfigParser().get_config_path("neon 2")).read_text())
    assert any(e.get("value") == "Shared hello" for e in new_cfg["elements"])
    assert tb.install_bundle(out, name="neon") == "neon 3"  # never overwrites


def test_bundle_carries_the_whole_spore_sidecar(sb):
    """``template/model.json`` is the Spore Studio sidecar (``_spore/<name>.spore.json``), every
    field of it, and installing writes it back as the new template's sidecar."""
    sp.save_template(model("neon", advanced_js="console.log('hi')", rules=[{"id": "r1", "when": "alert"}],
                           future_field={"kept": True}))
    sidecar = sb.templates / "_spore" / "neon.spore.json"
    on_disk = json.loads(sidecar.read_text(encoding="utf-8"))
    out = tb.export_bundle("neon", str(sb.tmp / "neon"))
    with zipfile.ZipFile(out) as zf:
        assert json.loads(zf.read("template/model.json")) == on_disk

    # Moved to another computer (no "neon" there yet): the same sidecar comes back, byte for byte in content.
    sp.delete_template("neon")
    assert not sidecar.exists()
    assert tb.install_bundle(out) == "neon"
    assert json.loads(sidecar.read_text(encoding="utf-8")) == on_disk


def test_export_refuses_non_spore(sb):
    with pytest.raises(tb.BundleError, match="isn't a Spore Studio template"):
        tb.export_bundle("legacy", str(sb.tmp / "x"))


def zip_file(sb, files, name="b.mycelian", link=None):
    path = sb.tmp / name
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for member, data in files.items():
            zf.writestr(member, data)
        if link:
            info = zipfile.ZipInfo(link)
            info.external_attr = (stat.S_IFLNK | 0o777) << 16
            zf.writestr(info, "/etc/passwd")
    return str(path)


def good_files(name="evil", **extra):
    files = {"manifest.json": json.dumps({"format": tb.FORMAT, "format_version": 1, "template_name": name}),
             "template/model.json": json.dumps(model(name))}
    files.update(extra)
    return files


@pytest.mark.parametrize("bad,match", [
    ({"assets/../../escape.png": b"x"}, "unsafe path"),
    ({"/abs/path.png": b"x"}, "unsafe path"),
    ({"C:/win.png": b"x"}, "unsafe path"),
])
def test_unsafe_paths_rejected(sb, bad, match):
    with pytest.raises(tb.BundleError, match=match):
        tb.preview_bundle(zip_file(sb, good_files(**bad)))
    assert not (sb.tmp / "escape.png").exists()


def test_links_wrong_format_newer_version_and_garbage(sb):
    with pytest.raises(tb.BundleError, match="unsafe path"):
        tb.preview_bundle(zip_file(sb, good_files(), link="assets/link.png"))
    with pytest.raises(tb.BundleError, match="isn't a Mycelian template bundle"):
        tb.preview_bundle(zip_file(sb, {"manifest.json": "{}", "template/model.json": "{}"}))
    newer = good_files()
    newer["manifest.json"] = json.dumps({"format": tb.FORMAT, "format_version": 99})
    with pytest.raises(tb.BundleError, match="newer Mycelian"):
        tb.preview_bundle(zip_file(sb, newer))
    (sb.tmp / "junk.mycelian").write_bytes(b"not a zip")
    with pytest.raises(tb.BundleError, match="valid .mycelian"):
        tb.preview_bundle(str(sb.tmp / "junk.mycelian"))
    with pytest.raises(tb.BundleError, match="missing template/model.json"):
        tb.preview_bundle(zip_file(sb, {"manifest.json": json.dumps({"format": tb.FORMAT})}))


def test_size_limits_and_zip_bomb(sb, monkeypatch):
    bomb = good_files(**{"assets/big.png": b"\0" * (3 * 1024 * 1024)})
    with pytest.raises(tb.BundleError, match="unpacks to far more"):
        tb.preview_bundle(zip_file(sb, bomb))
    monkeypatch.setattr(tb, "MAX_FILES", 3)
    many = good_files(**{f"assets/{i}.png": b"x" for i in range(3)})
    with pytest.raises(tb.BundleError, match="more than 3 files"):
        tb.preview_bundle(zip_file(sb, many))
    monkeypatch.setattr(tb, "MAX_FILES", 2000)
    monkeypatch.setattr(tb, "MAX_TOTAL_BYTES", 10)
    with pytest.raises(tb.BundleError, match="unpacks to more than"):
        tb.preview_bundle(zip_file(sb, good_files()))


def test_preview_flags_js_and_skipped_types(sb):
    files = good_files("js")
    files["template/model.json"] = json.dumps(model("js", advanced_js="console.log(1)"))
    files["assets/run.sh"] = b"rm -rf /"
    info = tb.preview_bundle(zip_file(sb, files))
    assert info.has_advanced_js and info.skipped == ["run.sh"]
    tb.install_bundle(zip_file(sb, files, "c.mycelian"))
    assert not (sb.assets / "js" / "run.sh").exists()


def test_safe_member_path():
    assert tb.safe_member_path("assets/a/./b.png") == "assets/a/b.png"
    assert tb.safe_member_path("assets\\x.png") == "assets/x.png"
    for bad in ("", "../x", "a/../../x", "/x", "D:x", "a\x00b"):
        assert tb.safe_member_path(bad) is None


def _inline_ui(monkeypatch, ui_mod):
    """run.io_bound runs inline; ui.timer callbacks are collected to run by hand."""
    from types import SimpleNamespace

    async def io_bound(fn, *args, **kwargs):
        return fn(*args, **kwargs)

    timers = []
    monkeypatch.setattr(ui_mod, "run", SimpleNamespace(io_bound=io_bound))
    monkeypatch.setattr(ui_mod, "ui", SimpleNamespace(timer=lambda _delay, fn, once=False: timers.append(fn)))
    exports = []
    monkeypatch.setattr(ui_mod, "export_and_notify", lambda name, folder=None, *, source: exports.append((name, folder, source)))
    return timers, exports


def test_share_template_exports_to_downloads(monkeypatch):
    import asyncio

    from modules.uiwindows import template_bundle_ui as ui_mod

    _timers, exports = _inline_ui(monkeypatch, ui_mod)
    asyncio.run(ui_mod.share_template("neon"))
    asyncio.run(ui_mod.share_template("neon", source="spore_studio"))
    asyncio.run(ui_mod.share_template(""))
    assert exports == [("neon", None, "source_settings"), ("neon", None, "spore_studio")]


def test_export_template_to_asks_for_a_folder_then_exports_there(monkeypatch, tmp_path):
    import asyncio
    from types import SimpleNamespace

    from modules import template_exporter
    from modules.uiwindows import file_picker
    from modules.uiwindows import template_bundle_ui as ui_mod

    timers, exports = _inline_ui(monkeypatch, ui_mod)
    monkeypatch.setattr(template_exporter, "downloads_folder", lambda: tmp_path)
    monkeypatch.setattr(ui_mod, "downloads_folder", lambda: tmp_path)
    pickers = []
    monkeypatch.setattr(file_picker, "open_file_picker", lambda **kw: pickers.append(kw))
    ui_mod.export_template_to("")
    assert pickers == []
    ui_mod.export_template_to("neon", source="spore_studio")
    (kw,) = pickers
    assert kw["mode"] == "folder" and kw["scope"] == "system" and kw["start"] == str(tmp_path)
    assert kw["extensions"] == [] and exports == []
    kw["on_pick"](SimpleNamespace(path=tmp_path / "out"))
    asyncio.run(timers[0]())
    assert exports == [("neon", tmp_path / "out", "spore_studio")]
