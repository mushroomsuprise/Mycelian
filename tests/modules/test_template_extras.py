# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Tests for modules/template_extras.py: fonts and media from other folders travel with a shared template."""

from __future__ import annotations

import json
import os
import sys
import zipfile
from pathlib import Path

if str(Path(__file__).resolve().parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parent))

import pytest  # noqa: E402

from pack_env import PNG, env, model, sb  # noqa: E402,F401
from modules import template_bundles as tb, template_extras as te, template_packs as tp  # noqa: E402
from modules.spore_studio import fonts_registry, save_pipeline as sp, template_parser_back as back  # noqa: E402

FONT = b"\x00\x01\x00\x00" + b"brand" * 20
SHIPPED = "Anton-Regular.ttf"


@pytest.fixture
def fonts(env, monkeypatch):  # noqa: F811
    folder = env.assets / "default_assets" / "fonts"
    folder.mkdir(parents=True)
    (folder / SHIPPED).write_bytes(FONT + b"shipped")
    monkeypatch.setattr(fonts_registry, "get_assets_path", lambda rel="": os.path.join(str(env.assets), rel))
    monkeypatch.setattr(fonts_registry, "_fonts_listing_cache", None)
    env.fonts = folder
    return env


def branded(env, name="neon", font="My Brand.ttf", **props):
    """A template whose title uses ``font``, the way the streamer's own computer has it."""
    (env.fonts / "My Brand.ttf").write_bytes(FONT)
    fonts_registry._fonts_listing_cache = None
    m = model(name)
    m["elements"][1]["props"].update({"font_family": font, **props})
    sp.save_template(m)
    (env.assets / name / "logo.png").write_bytes(PNG)
    return m


def title_font(name):
    return back.load_sidecar(name)["elements"][1]["props"]["font_family"]


def another_computer(env):
    for name in ("neon", "other"):
        try:
            sp.delete_template(name)
        except sp.SporeStudioError:
            pass
    (env.fonts / "My Brand.ttf").unlink(missing_ok=True)
    fonts_registry._fonts_listing_cache = None


@pytest.mark.parametrize("written", ["My Brand.ttf", "my brand", "My Brand"])
def test_a_font_the_streamer_added_travels_with_a_template(fonts, written):
    branded(fonts, font=written)
    path = tb.export_bundle("neon", str(fonts.tmp / "out"))
    with zipfile.ZipFile(path) as zf:
        assert "fonts/My Brand.ttf" in zf.namelist()
    assert te.sharing_note(path) == "It includes the font My Brand.ttf. Check that the license lets you share it."
    another_computer(fonts)
    pack = tp.read_pack(path)
    assert list(pack.fonts) == ["My Brand.ttf"] and not pack.skipped
    name = tp.install_pack(path).templates["neon"]
    assert (fonts.fonts / "My Brand.ttf").read_bytes() == FONT
    assert title_font(name) in ("My Brand.ttf", written)
    page = (fonts.templates / f"{name}.html").read_text(encoding="utf-8")
    assert 'title_font_family|default("My Brand.ttf")' in page


def test_fonts_that_come_with_mycelian_and_unused_ones_stay_out(fonts):
    branded(fonts, font=SHIPPED)
    path = tb.export_bundle("neon", str(fonts.tmp / "out"))
    with zipfile.ZipFile(path) as zf:
        assert not [n for n in zf.namelist() if n.startswith("fonts/")]
    assert te.sharing_note(path) == "" and te.sharing_note(str(fonts.tmp / "nothing")) == ""


def test_another_font_with_the_same_name_is_kept_and_the_new_one_gets_a_free_name(fonts):
    branded(fonts)
    path = tb.export_bundle("neon", str(fonts.tmp / "out"))
    another_computer(fonts)
    (fonts.fonts / "My Brand.ttf").write_bytes(b"OTTO something else")
    fonts_registry._fonts_listing_cache = None
    name = tb.install_bundle(path)
    assert (fonts.fonts / "My Brand.ttf").read_bytes() == b"OTTO something else"
    assert (fonts.fonts / "My Brand 2.ttf").read_bytes() == FONT
    assert title_font(name) == "My Brand 2.ttf"
    # Once more: the font is there already.
    tb.install_bundle(path)
    assert sorted(p.name for p in fonts.fonts.iterdir()) == [SHIPPED, "My Brand 2.ttf", "My Brand.ttf"]


def test_looks_bring_their_font_and_get_its_new_name(fonts):
    branded(fonts)
    path = tp.export_pack(str(fonts.tmp / "look"), title="Look", templates=["neon"])
    with zipfile.ZipFile(path) as zf:
        files = {n: zf.read(n) for n in zf.namelist()}
    files["looks.json"] = json.dumps({"chat": {"FontName": "My Brand.ttf"}}).encode()
    files = {n: data for n, data in files.items() if not n.startswith("templates/")}
    with zipfile.ZipFile(path, "w") as zf:
        for rel, data in files.items():
            zf.writestr(rel, data)
    (fonts.fonts / "My Brand.ttf").write_bytes(b"OTTO something else")
    assert list(tp.read_pack(path).fonts) == ["My Brand.ttf"]
    tp.install_pack(path)
    chat = json.loads(Path(fonts.parser.get_config_path("chat")).read_text(encoding="utf-8"))
    assert next(e for e in chat["elements"] if e.get("id") == "FontName")["value"] == "My Brand 2.ttf"


def test_bad_fonts_in_a_file_are_left_out(fonts):
    m = model("neon")
    m["elements"][1]["props"]["font_family"] = "evil.ttf"
    path = fonts.tmp / "x.mycelian"
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("manifest.json", json.dumps({"format": tb.FORMAT, "format_version": 2, "title": "T"}))
        zf.writestr("templates/0/model.json", json.dumps(m))
        zf.writestr("fonts/evil.ttf", b"<html>")
        zf.writestr("fonts/sub/a.ttf", FONT)
        zf.writestr("fonts/run.exe", b"MZ")
        zf.writestr("fonts/con.ttf", FONT)
        zf.writestr("fonts/unused.ttf", FONT)
    pack = tp.read_pack(str(path))
    assert pack.fonts == {} and sorted(pack.skipped) == ["con.ttf", "evil.ttf", "run.exe", "sub/a.ttf"]
    tp.install_pack(str(path))
    assert [p.name for p in fonts.fonts.iterdir()] == [SHIPPED]


def test_a_failed_install_takes_the_fonts_back(fonts, monkeypatch):
    branded(fonts)
    path = tb.export_bundle("neon", str(fonts.tmp / "out"))
    another_computer(fonts)
    monkeypatch.setattr(sp, "save_template", lambda *_a, **_k: (_ for _ in ()).throw(sp.SporeStudioError("no")))
    for install in (tp.install_pack, tb.install_bundle):
        with pytest.raises(tb.BundleError):
            install(path)
        assert [p.name for p in fonts.fonts.iterdir()] == [SHIPPED]


def test_media_from_another_templates_folder_comes_along(fonts):
    other = fonts.assets / "other"
    other.mkdir()
    (other / "my pic.png").write_bytes(PNG + b"other")
    (other / "secret.txt").write_text("x", encoding="utf-8")
    branded(fonts, text='<img src="/assets/other/my%20pic.png"> /assets/other/../neon/logo.png /assets/other/gone.png')
    m = back.load_sidecar("neon")
    m["elements"][0]["props"]["src"] = "/assets/other/my pic.png"
    sp.save_template(m)
    path = tb.export_bundle("neon", str(fonts.tmp / "out"))
    with zipfile.ZipFile(path) as zf:
        assets = [n for n in zf.namelist() if n.startswith("assets/")]
        assert assets == ["assets/logo.png", "assets/from_other/my pic.png"]
    assert back.load_sidecar("neon")["elements"][0]["props"]["src"] == "/assets/other/my pic.png", "the own template stays as it is"
    (other / "my pic.png").unlink()
    name = tb.install_bundle(path)
    installed = back.load_sidecar(name)
    assert installed["elements"][0]["props"]["src"] == f"/assets/{name}/from_other/my pic.png"
    assert f"/assets/{name}/from_other/my%20pic.png" in installed["elements"][1]["props"]["text"]
    assert (fonts.assets / name / "from_other" / "my pic.png").read_bytes() == PNG + b"other"


def test_a_pack_with_both_templates_keeps_the_address(fonts):
    sp.save_template(model("other"))
    (fonts.assets / "other" / "logo.png").write_bytes(PNG)
    m = branded(fonts)
    m["elements"][0]["props"]["src"] = "/assets/other/logo.png"
    sp.save_template(m)
    path = tp.export_pack(str(fonts.tmp / "both"), title="Both", templates=["neon", "other"])
    with zipfile.ZipFile(path) as zf:
        assert not [n for n in zf.namelist() if "from_other" in n]
    done = tp.install_pack(path)
    src = back.load_sidecar(done.templates["neon"])["elements"][0]["props"]["src"]
    assert src == f"/assets/{done.templates['other']}/logo.png"


def test_bring_media_leaves_shipped_files_and_picks_free_names(fonts):
    (fonts.assets / "bitcounter").mkdir()
    (fonts.assets / "bitcounter" / "cheer1.gif").write_bytes(b"GIF")
    (fonts.assets / "default_assets" / "mine.png").write_bytes(PNG)
    own = [("from_default_assets/mine.png", "/somewhere")]
    m = {"a": "/assets/bitcounter/cheer1.gif", "b": ["/assets/default_assets/mine.png"]}
    new, _config, files = te.bring_media("neon", m, {}, own)
    assert new == {"a": "/assets/bitcounter/cheer1.gif", "b": ["/assets/neon/from_default_assets/mine 2.png"]}
    assert len(files) == 2 and len(own) == 1


def test_point_fonts_changes_settings_and_addresses_only():
    value = {"font_family": "Brand", "font_size": "Brand", "text": "Brand", "elements": [{"id": "title_font_family", "value": "brand.ttf"}],
             "css": "url('/assets/default_assets/fonts/Brand.ttf')"}
    assert te.fonts_used(value, ["Brand.ttf", "Else.ttf"]) == {"Brand.ttf"}
    assert te.point_fonts(value, {"Brand.ttf": "Brand 2.ttf"}) == {
        "font_family": "Brand 2.ttf", "font_size": "Brand", "text": "Brand", "elements": [{"id": "title_font_family", "value": "Brand 2.ttf"}],
        "css": "url('/assets/default_assets/fonts/Brand%202.ttf')"}


def test_old_dates_and_failures_leave_no_half_file(fonts, monkeypatch):
    branded(fonts)
    os.utime(fonts.assets / "neon" / "logo.png", (0, 0))
    os.utime(fonts.fonts / "My Brand.ttf", (0, 0))
    tb.export_bundle("neon", str(fonts.tmp / "old"))
    tp.export_pack(str(fonts.tmp / "oldpack"), title="Old", templates=["neon"])

    def full(*_a, **_k):
        raise OSError("disk full")

    monkeypatch.setattr(zipfile.ZipFile, "write", full)
    with pytest.raises(OSError):
        tb.export_bundle("neon", str(fonts.tmp / "broken"))
    assert sorted(p.name for p in fonts.tmp.glob("*.mycelian*")) == ["old.mycelian", "oldpack.mycelian"]


@pytest.mark.parametrize("wanted, name", [("con", "con 2"), ("COM1", "COM1 2"), ("n" * 200, "n" * 76)])
def test_names_windows_cant_use_get_a_free_one(fonts, wanted, name):
    assert tb.free_name(wanted) == name


def test_the_pack_window_names_the_fonts_it_adds(fonts):
    from nicegui import ui
    from modules.uiwindows import packs_ui
    from ui_sim import run_ui

    branded(fonts)
    pack = tp.read_pack(tb.export_bundle("neon", str(fonts.tmp / "out")))

    async def check(user):
        with user.client:
            packs_ui.open_packs("share").preview(pack)
        await user.should_see("My Brand.ttf")
        await user.should_see("Font, added to the fonts in Mycelian")

    run_ui(lambda: ui.label("app"), check)
