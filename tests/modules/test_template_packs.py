# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Tests for modules/template_packs.py: making, reading and installing packs, and the packs Mycelian comes with."""

from __future__ import annotations

import hashlib
import json
import sys
import zipfile
from pathlib import Path

if str(Path(__file__).resolve().parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parent))

import pytest  # noqa: E402

from pack_env import GALLERY, PACKS, PNG, env, model, needs_gallery, sb  # noqa: E402,F401
from modules import overlay_looks as ol, template_bundles as tb, template_packs as tp  # noqa: E402
from modules import web_engine as we  # noqa: E402  (before the fixtures put a stand-in there)
from modules.spore_studio import containers, save_pipeline as sp, template_parser_back as back  # noqa: E402


def scene(route="show", *names):
    return {"version": 1, "name": route.title(), "route": route, "width": 1920, "height": 1080, "slots": [
        {"id": f"s{i}", "template": n, "x": 0, "y": 0, "w": 100, "h": 100} for i, n in enumerate(names)]}


def make(env, **more):
    sp.save_template(model("neon"))
    (env.assets / "neon" / "logo.png").write_bytes(PNG)
    listener = model("clock", advanced_js="")
    listener["elements"][0]["data_feed"] = [{"source": {"kind": "template_output", "template_output": {"template": "neon", "event": "x"}}}]
    sp.save_template(listener)
    containers.save_container(scene("show", "neon", "clock", "chat"))
    values = dict(title="Neon night", author="Mika", description="Signs", category="Theme", templates=["neon"], scenes=["show"], looks=["chat"], preview=PNG)
    return tp.export_pack(str(env.tmp / "out"), **{**values, **more})


def zipped(env, files, name="x.mycelian"):
    path = env.tmp / name
    with zipfile.ZipFile(path, "w") as zf:
        for rel, data in files.items():
            zf.writestr(rel, data if isinstance(data, (str, bytes)) else json.dumps(data))
    return str(path)


def files(**more):
    base = {"manifest.json": {"format": tb.FORMAT, "format_version": 2, "title": "T"}, "templates/0/model.json": model("neon"), **more}
    return {k: v for k, v in base.items() if v is not None}


def test_round_trip_next_to_the_originals(env):
    pack = tp.read_pack(make(env))
    assert (pack.title, pack.author, pack.description, pack.category) == ("Neon night", "Mika", "Signs", "Theme")
    assert [t.name for t in pack.templates] == ["neon", "clock"]  # the scene brought the clock
    assert pack.preview.startswith("data:image/png;base64,") and not pack.custom_code and pack.asset_bytes > 0
    assert tp.planned_names(pack) == {"neon": "neon 2", "clock": "clock 2"}
    done = tp.install_pack(pack.path)
    assert done.templates == {"neon": "neon 2", "clock": "clock 2"} and done.scenes == {"show": "show_2"} and done.looks == ["chat"]
    assert (env.assets / "neon 2" / "logo.png").read_bytes() == PNG
    assert back.load_sidecar("neon 2")["elements"][0]["props"]["src"] == "/assets/neon 2/logo.png"
    assert '"template": "neon 2"' in json.dumps(back.load_sidecar("clock 2")) and '"template": "neon"' in json.dumps(back.load_sidecar("clock"))
    assert [s["template"] for s in containers.load_container("show_2")["slots"]] == ["neon 2", "clock 2", "chat"]
    assert [s["template"] for s in containers.load_container("show")["slots"]] == ["neon", "clock", "chat"]


def test_zip_ending_is_the_same_file(env):
    path = make(env)
    other = Path(path).rename(env.tmp / "copy.zip")
    assert tp.read_pack(str(other)).title == "Neon night"


def test_old_single_template_files_open_as_a_pack(env):
    sp.save_template(model("neon"))
    path = tb.export_bundle("neon", str(env.tmp / "one"))
    pack = tp.read_pack(path)
    assert pack.title == "neon" and [t.name for t in pack.templates] == ["neon"] and not pack.scenes
    assert tp.install_pack(path).templates == {"neon": "neon 2"}


def test_looks_are_optional(env):
    ol.apply({"chat": {"FontColor": "#123456"}}, "mine")
    path = make(env, templates=[], scenes=[])
    ol.undo()
    before = ol.current("chat")
    assert tp.install_pack(path, looks=False).looks == [] and ol.current("chat") == before
    assert tp.install_pack(path).looks == ["chat"] and ol.current("chat")["FontColor"] == "#123456"


def test_a_failure_leaves_nothing_behind(env, monkeypatch):
    path = make(env)
    had = sorted(p.name for p in env.templates.rglob("*"))

    def fail(*_a):
        raise OSError("disk full")

    monkeypatch.setattr(ol, "apply", fail)
    with pytest.raises(tb.BundleError, match="disk full"):
        tp.install_pack(path)
    assert sorted(p.name for p in env.templates.rglob("*")) == had and not (env.assets / "neon 2").exists()


@pytest.mark.parametrize("change, message", [
    ({"title": " "}, "name"), ({"templates": [], "scenes": [], "looks": []}, "something"), ({"preview": b"GIF89a"}, "picture"),
    ({"scenes": ["gone"]}, "doesn't exist"), ({"preview": PNG + b"0" * tp.MAX_PREVIEW_BYTES}, "picture"),
])
def test_export_says_what_is_wrong(env, change, message):
    with pytest.raises(tb.BundleError, match=message):
        make(env, **change)
    assert not list(env.tmp.glob("out*"))


def test_handwritten_overlays_cant_be_shared(env):
    make(env)
    containers.save_container(scene("mixed", "alerts", "myown"))
    (env.templates / "myown.html").write_text("x", encoding="utf-8")
    with pytest.raises(tb.BundleError, match="isn't made in Spore Studio"):
        tp.export_pack(str(env.tmp / "o"), title="x", scenes=["mixed"])


@pytest.mark.parametrize("bad, message", [
    ({"manifest.json": {"format": "other"}}, "isn't a Mycelian"), ({"manifest.json": {"format": tb.FORMAT, "format_version": 3}}, "newer Mycelian"),
    ({"manifest.json": {"format": tb.FORMAT, "format_version": "x"}}, "isn't a Mycelian"), ({"templates/0/model.json": None}, "nothing in this pack"),
    ({"templates/0/model.json": {"elements": 5}}, "isn't valid"), ({"templates/1/model.json": model("NEON")}, "same name"),
    ({"templates/0/model.json": model("../x")}, "name in the pack"), ({"scenes/0.json": {"route": "/etc"}}, "scene in the pack"),
    ({"../evil.txt": "x"}, "unsafe path"), ({f"templates/{i}/model.json": model(f"t{i}") for i in range(40)}, "more than"),
])
def test_bad_files_are_refused(env, bad, message):
    with pytest.raises(tb.BundleError, match=message):
        tp.read_pack(zipped(env, files(**bad)))


def test_notes_name_scripts_html_and_hosts(env):
    risky = model("neon", advanced_js="alert(1)")
    risky["elements"][1]["props"]["text"] = "<b>hi</b>"
    risky["elements"][0]["props"]["src"] = "https://Tracker.example/a.png"
    notes = " ".join(tp.read_pack(zipped(env, files(**{"templates/0/model.json": risky}))).notes)
    assert "JavaScript" in notes and "HTML" in notes and "tracker.example" in notes
    assert tp.read_pack(zipped(env, files())).notes == []


def test_template_code_in_a_pack_is_pulled_apart(env):
    bad = model("neon")
    bad["elements"][1]["props"]["text"] = "{{ 7*7 }}{% raw %}"
    tp.install_pack(zipped(env, files(**{"templates/0/model.json": bad})))
    assert "{{" not in json.dumps(back.load_sidecar("neon")["elements"][1]["props"])


def test_file_names_windows_cant_write_are_left_out(env):
    pack = tp.read_pack(zipped(env, files(**{"templates/0/assets/con.png": PNG, "templates/0/assets/a?.png": PNG, "templates/0/assets/x.exe": "MZ",
                                             "templates/0/assets/fine.png": PNG})))
    assert list(pack.templates[0].assets) == ["fine.png"] and len(pack.skipped) == 3


def test_two_new_names_dont_mix(env):
    # "a" becomes "a 2" while the pack's own "a 2" becomes something else: neither may take the other's place.
    sp.save_template(model("a"))
    pack = {f"templates/{i}/model.json": model(n) for i, n in enumerate(("a", "a 2"))}
    done = tp.install_pack(zipped(env, files(**pack)))
    assert done.templates == {"a": "a 3", "a 2": "a 2"}
    for new in done.templates.values():
        assert back.load_sidecar(new)["elements"][0]["props"]["src"] == f"/assets/{new}/logo.png"


def test_shareable(env):
    make(env)
    have = tp.shareable()
    assert have["templates"] == ["clock", "neon"] and have["scenes"] == [("show", "Show")] and have["looks"][:2] == ["alerts", "chat"]


def test_picture(env):
    from PIL import Image

    Image.new("RGBA", (3000, 1500), "red").save(env.tmp / "big.png")
    data = tp.picture(str(env.tmp / "big.png"))
    assert tp.picture_url(data).startswith("data:image/webp;") and len(data) < tp.MAX_PREVIEW_BYTES
    (env.tmp / "no.png").write_text("x")
    with pytest.raises(tb.BundleError):
        tp.picture(str(env.tmp / "no.png"))


# ----- Mycelian's own packs in the gallery --------------------------------------------------


def own_packs():
    return [tp.read_pack(str(path)) for path in PACKS]


@needs_gallery
def test_own_packs_are_all_there_and_not_in_the_app():
    packs = own_packs()
    listed = {p["title"]: p for p in json.loads((GALLERY / "index.json").read_text(encoding="utf-8"))["packs"]}
    assert {p.title for p in packs} <= set(listed)
    assert all(hashlib.sha256(path.read_bytes()).hexdigest() == listed[pack.title]["sha256"] for path, pack in zip(PACKS, packs))
    assert not list((GALLERY.parent / "assets").rglob("*.mycelian")), "packs download from the gallery"
    assert [p.title for p in packs] == ["Speedrun layout", "Subathon", "Neon Arcade", "Mushroom Forest", "Print Shop"]
    assert all(p.preview and p.description and p.author == "Mycelian" and not p.notes and not p.skipped for p in packs)
    assert all(set(p.looks) == {"chat", "alerts"} and len(p.templates) == 3 for p in packs if p.category == "Theme")
    assert not any("backlog" in t.name for p in packs for t in p.templates)


@needs_gallery
def test_controls_and_rules_name_blocks_that_exist():
    for pack in own_packs():
        for t in pack.templates:
            ids = {e["id"] for e in t.model["elements"]}
            for control in (t.model.get("dynamic_controls") or {}).get("elements", []):
                assert control["target_timer_id"] in ids, t.name


@needs_gallery
@pytest.mark.parametrize("path", PACKS, ids=lambda p: p.stem)
def test_own_pack_installs_twice_and_undoes(env, path):
    before = {n: ol.current(n) for n in ("chat", "alerts")}
    pack = tp.read_pack(str(path))
    for name, look in pack.looks.items():
        assert ol.clean(name, look) == look, "a setting the overlay doesn't have or accept"
    first, second = tp.install_pack(str(path)), tp.install_pack(str(path))
    assert not set(first.templates.values()) & set(second.templates.values()) and len(ol.history()) == (2 if pack.looks else 0)
    for name in [*first.templates.values(), *second.templates.values()]:
        assert (env.templates / f"{name}.html").stat().st_size > 1000
    if pack.scenes:
        wheel = second.templates["subathon_wheel"]
        assert f'"template": "{wheel}"' in json.dumps(back.load_sidecar(second.templates["subathon_clock"]))
    while ol.undo():
        pass
    assert {n: ol.current(n) for n in before} == before


# ----- packs that try something -----------------------------------------------------------------


def one_template(env, elements, assets=None, name="nice"):
    path = env.tmp / "odd.mycelian"
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("manifest.json", json.dumps({"format": tb.FORMAT, "format_version": 2, "title": "Nice"}))
        zf.writestr("templates/0/model.json", json.dumps({
            "template_name": name, "alert_system": "queue", "design": {"width": 10, "height": 10}, "advanced_js": "", "elements": elements}))
        for inner, data in (assets or {}).items():
            zf.writestr(f"templates/0/assets/{inner}", data)
    return str(path)


def block(kind, **more):
    return {"id": "a", "type": kind, "position": {"x": 0, "y": 0}, "size": {"w": 9, "h": 9}, "props": {}, **more}


def rendered(env, name):
    we._ensure_server_deps()
    app = we._overlay_app_class()("overlay_test", template_folder=str(env.templates), static_folder=None, root_path=str(env.tmp))
    config = json.loads(Path(env.parser.get_config_path(name)).read_text(encoding="utf-8"))
    with app.test_request_context("/?size=3"):
        return we.render_template(f"{name}.html", **we.WebEngine._template_variable_map(config)), app


@pytest.mark.parametrize("kind, key", [("text", "text_var"), ("image", "src_var"), ("video", "src_var"), ("video", "audio_src_var"), ("audio", "src_var")])
def test_a_pack_cannot_run_python(env, kind, key):
    marker = env.tmp / "ran"
    file = Path(env.assets) / "nice" / "notes.txt"
    path = one_template(env, [block(kind, **{key: f"config.from_pyfile('{file.as_posix()}')"})],
                        {"notes.txt": f"open({str(marker)!r}, 'w').write('x')"})
    name = tp.install_pack(path).templates["nice"]
    html, app = rendered(env, name)
    assert not marker.exists() and "from_pyfile" not in html
    # And should such code ever get into a page some other way, there is nothing there to call.
    with app.test_request_context("/?size=3"):
        for thing in ("config", "session", "g", "request.environ", "self._TemplateReference__context"):
            assert we.render_template_string("{{ " + thing + " }}") == "", thing
        assert we.render_template_string("{{ request.args.get('size') }}") == "3"


@pytest.mark.parametrize("address, host", [
    ("https:\\\\www.example/x", "www.example"), ("https:/\\www.example/x", "www.example"), ("https:evil.example/x", "evil.example"), ("https://a:b@evil.example/x", "evil.example"),
    ("https://%65vil.example/x", "evil.example"), ("ht\ntps:/\n/evil.example/x", "evil.example"), ("//evil.example/x", "evil.example"),
    ("url(\\2f\\2f evil.example/a.png)", "evil.example"), ("https://\u00e9vil.example/", "\u00e9vil.example"),
    ("https://2130706433/", "an unusual address"), ("https://[::1]/", "an unusual address"), ("/assets/nice/x.png", None),
    ("3 // 4 and <3", None), ("Time: 10:30", None)])
def test_addresses_are_found_however_they_are_written(address, host):
    assert tp.hosts_in(address) == ({host} if host else set())


@pytest.mark.parametrize("element, words", [
    (block("counter", counter={"counter_id": "a", "format": "<{max}img src=x on{max}error=alert(1)>"}), "HTML code"),
    (block("embed", props={"url": "data:text/html;base64,PHNjcmlwdD4="}), "HTML code"),
    (block("embed", props={"url": "/assets/nice/x.svg"}), "another web page"),
    (block("text", data_feed=[{"source": {"twitch": {"method": "POST"}}}]), "commands to Twitch")])
def test_what_a_pack_can_do_is_said_before_installing(env, element, words):
    assert any(words in note for note in tp.read_pack(one_template(env, [element])).notes)


def test_ordinary_texts_have_no_notes(env):
    texts = ["I <3 you", "5 < 6", "{value}/{max}", "on time = good", "Follow // Sub"]
    assert tp.read_pack(one_template(env, [block("text", props={"text": t}) for t in texts])).notes == []


def test_a_saved_counter_stays_with_its_template(env):
    from modules.spore_studio import template_parser_back as back

    def counter(path):
        return block("counter", counter={"counter_id": "c", "persist": True, "database_path": path})

    for path, expected in (("TwitchData", "nice/counters"), ("nice/counters", "nice 2/counters"), ("Chatbot/commands", "nice 3/counters")):
        name = tp.install_pack(one_template(env, [counter(path)])).templates["nice"]
        assert back.load_sidecar(name)["elements"][0]["counter"]["database_path"] == expected


def test_renaming_bar_leaves_sub_bar_alone():
    from modules.spore_studio.save_pipeline import _rewrite_copied_strings

    texts = ["bar/counters", "sub bar/counters", "x/bar/counters/a", "/assets/bar/x.png"]
    assert _rewrite_copied_strings(texts, "bar", "bar 2") == [
        "bar 2/counters", "sub bar/counters", "x/bar 2/counters/a", "/assets/bar 2/x.png"]


def test_a_failed_install_leaves_nothing(env, monkeypatch):
    from modules.spore_studio import save_pipeline

    path = one_template(env, [block("text")], {"a.png": "x"})
    def full(files):
        raise OSError("disk full")

    monkeypatch.setattr(save_pipeline, "_write_together", full)
    with pytest.raises(tp.BundleError):
        tp.install_pack(path)
    assert [str(p) for p in Path(env.tmp).rglob("nice*")] == []
