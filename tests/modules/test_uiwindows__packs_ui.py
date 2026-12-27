# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Tests for modules/uiwindows/packs_ui.py: the template packs window."""

from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

if str(Path(__file__).resolve().parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parent))

import pytest  # noqa: E402
from nicegui import ui  # noqa: E402

from pack_env import PACKS, PNG, env, model, needs_gallery, sb  # noqa: E402,F401
from modules import overlay_looks as ol, pack_gallery as pg, template_packs as tp  # noqa: E402
from modules.spore_studio import obs_link, save_pipeline as sp  # noqa: E402
from modules.uiwindows import customsources, file_picker, packs_ui as mod  # noqa: E402
from ui_sim import run_ui, until  # noqa: E402

LISTED = pg.Listing("neon-arcade", "Neon Arcade", "Mika", "Glow", "Theme", "0" * 64, 10, templates=3, looks=2, custom_code=True, picture="https://x.example/a.webp")


def own(number):
    return tp.read_pack(str(PACKS[number]))


@pytest.fixture
def notes(env, monkeypatch):
    said = []
    monkeypatch.setattr(mod, "notify", lambda message="", **k: said.append((k.get("title"), message)))
    monkeypatch.setattr(mod, "_window", None)
    monkeypatch.setattr(pg, "load", lambda force=False: pg.Gallery([LISTED]))
    monkeypatch.setattr(mod, "downloads_folder", lambda: env.tmp)
    monkeypatch.setattr(mod, "bundle_path", lambda name: env.tmp / f"{name}.mycelian")
    return said


@needs_gallery
def test_install_a_theme_then_undo(notes):
    before = ol.current("chat")

    async def check(user):
        with user.client:
            w = mod.open_packs()
            assert mod.open_packs() is w
        await user.should_see("Neon Arcade")
        await user.should_see("Got a pack from someone?")
        with user.client:
            w.preview(own(3))
        await user.should_see("Restyle my chat and alerts")
        with user.client:
            await w.install(own(3), True)
        await user.should_see("Mushroom Forest is ready")
        await user.should_see("forest_break")
        assert ol.current("chat") != before
        with user.client:
            await w.undo()
        assert ol.current("chat") == before and notes[-1][0] == "The earlier look is back"
        with user.client:
            w.preview(own(3))
        await user.should_see("Installs as forest_break 2, because the name is taken")

    run_ui(lambda: ui.label("app"), check)


@needs_gallery
def test_problems_are_told(notes, monkeypatch, env):
    (env.tmp / "junk.mycelian").write_text("x")

    def fail(*_a, **_k):
        raise RuntimeError("boom")

    async def check(user):
        with user.client:
            w = mod.open_packs()
            await w.open_file(str(env.tmp / "junk.mycelian"))
            assert notes[-1][0] == "Couldn't open the file"
            monkeypatch.setattr(tp, "install_pack", fail)
            await w.install(own(0), True)
            assert notes[-1] == ("Couldn't install “Speedrun layout”", "See the log for details.") and not w.busy
            monkeypatch.setattr(ol, "undo", fail)
            await w.undo()
            assert notes[-1][0] == "Couldn't bring back the earlier look"

    run_ui(lambda: ui.label("app"), check)


@needs_gallery
def test_gallery_browse_filter_and_open(notes, monkeypatch):
    more = [pg.Listing(f"p{i}", f"Pack {i}", "", "", "Goals", "0" * 64, 10, templates=1) for i in range(60)]
    monkeypatch.setattr(pg, "load", lambda force=False: pg.Gallery([LISTED, *more], 1.0))
    answers = [pg.GalleryError("The download doesn't match"), own(2)]

    def download(listing):
        answer = answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer

    monkeypatch.setattr(pg, "download", download)

    async def check(user):
        with user.client:
            w = mod.open_packs("gallery")
        assert await until(lambda: w.gallery is not None and not w.busy)
        await user.should_see("61 packs")
        await user.should_see("13 more. Search to find them.")
        with user.client:
            w._filter(text="neon")
        await user.should_see("Contains code")
        await user.should_not_see("Pack 5")
        with user.client:
            w._filter(category="Alerts")
        await user.should_see("No pack matches.")
        with user.client:
            await w.fetch(LISTED)
            assert notes[-1] == ("Couldn't open “Neon Arcade”", "The download doesn't match") and not w.busy
            await w.fetch(LISTED)
        await user.should_see("neon_starting")

    run_ui(lambda: ui.label("app"), check)


def test_gallery_without_internet(notes, monkeypatch):
    problems = [pg.GalleryError("Couldn't reach the gallery."), RuntimeError("x")]

    def load(force=False):
        if problems:
            raise problems.pop(0)
        return pg.Gallery([], 1.0, offline=True)

    monkeypatch.setattr(pg, "load", load)

    async def check(user):
        with user.client:
            w = mod.open_packs("gallery")
        await user.should_see("Couldn't reach the gallery.")
        with user.client:
            await w.load(True)
        await user.should_see("The gallery could not load. See the log for details.")
        with user.client:
            await w.load(True)
        await user.should_see("Offline, showing the last list")
        await user.should_see("No packs yet. Share the first one.")

    run_ui(lambda: ui.label("app"), check)


def test_sharing(notes, monkeypatch, env):
    sp.save_template(model("neon"))
    opened = []
    monkeypatch.setattr(mod, "open_url", opened.append)
    from PIL import Image

    Image.new("RGB", (64, 36), "red").save(env.tmp / "shot.png")
    picks = []
    monkeypatch.setattr(file_picker, "open_file_picker", lambda **k: picks.append(k))

    async def check(user):
        with user.client:
            w = mod.open_packs("share")
            await w.export(False)
            assert notes[-1] == ("Couldn't save the pack", "Give the pack a name.")
            w.form["title"].value = "My  signs"
            await w.export(False)
            assert "Choose something" in notes[-1][1]
            w.form["templates"]["neon"].value = True
            await w.export(True)
            assert notes[-1][0] == "Couldn't send the pack" and not opened and not list(env.tmp.glob("My*"))
            await w.export(False)
            assert notes[-1][0] == "Pack saved" and tp.read_pack(str(env.tmp / "My signs.mycelian")).title == "My  signs"
            w.form["author"].value, w.form["description"].value = "Mika", "Bright signs"
            w.pick_picture()
            picks[-1]["on_pick"](SimpleNamespace(path=env.tmp / "shot.png"))
            assert w.form["picture"].value == "shot.png"
            await w.export(True)
            await w.export(True)
        assert notes[-1][0] == "One step left" and len(opened) == 2 and "submit-pack.yml" in opened[0]
        assert sorted(p.name for p in env.tmp.glob("*.zip")) == ["My signs 2.zip", "My signs.zip"]
        with user.client:
            picks[-1]["on_pick"](SimpleNamespace(path=env.tmp / "My signs.zip"))
        assert notes[-1][0] == "Couldn't use the picture"

    run_ui(lambda: ui.label("app"), check)


@needs_gallery
def test_import_from_source_settings(notes, monkeypatch):
    picks, told = [], []
    monkeypatch.setattr(file_picker, "open_file_picker", lambda **k: picks.append(k))

    async def check(user):
        with user.client:
            mod.import_pack(told.append)
            assert picks[-1]["extensions"] == [".mycelian", ".zip"]
            picks[-1]["on_pick"](SimpleNamespace(path=PACKS[0]))
        await user.should_see("speedrun_layout", retries=20)
        with user.client:
            await mod._window.install(own(0), False)
        assert told == ["speedrun_layout"]

    run_ui(lambda: ui.label("app"), check)


def test_add_to_obs(notes, monkeypatch):
    from modules import web_engine

    state = {"connected": False, "current": "", "scenes": ["Main"]}
    added = []
    monkeypatch.setattr(web_engine, "web_engine_instance", object())
    monkeypatch.setattr(obs_link, "status", lambda engine, name: state)
    monkeypatch.setattr(obs_link, "add", lambda engine, name, scene: added.append((name, scene)) or {"ok": True, "already": len(added) > 1, "message": "m"})

    async def check(user):
        with user.client:
            add = mod.PacksWindow.add_to_obs
            await add("subathon")
            assert notes[-1][0] == "Not added to OBS"
            state["connected"] = True
            await add("subathon")
            await add("subathon")
        assert added == [("subathon", "Main")] * 2 and [n[0] for n in notes[-2:]] == ["Added to OBS", "Already in OBS"]

    run_ui(lambda: ui.label("app"), check)


def test_text_from_a_pack_is_never_html(notes, env):
    path = tp.export_pack(str(env.tmp / "x"), title="<img src=x onerror=alert(1)>", description="<script>1</script>", looks=["chat"], preview=PNG)

    async def check(user):
        with user.client:
            w = mod.open_packs()
            await w.open_file(path)
            shown = "".join(str(getattr(e, "content", "")) for e in w.body.descendants())
        assert "<script>" not in shown and "&lt;script&gt;" in shown and "<img src=x" not in shown

    run_ui(lambda: ui.label("app"), check)


def test_source_settings_list_is_refreshed_when_open(monkeypatch):
    calls = []
    monkeypatch.setattr(customsources, "load_config_files", lambda *a: calls.append(a))
    monkeypatch.setattr(customsources, "_custom_sources_ctx", {})
    customsources.reload_template_list()
    assert calls == []
    sel, box = SimpleNamespace(is_deleted=False), SimpleNamespace(is_deleted=False)
    monkeypatch.setattr(customsources, "_custom_sources_ctx", {"config_select": sel, "config_container": box, "config_parser": "p"})
    customsources.reload_template_list()
    assert calls == [("p", sel, box)]
