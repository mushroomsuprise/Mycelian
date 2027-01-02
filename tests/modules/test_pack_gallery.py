# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Tests for modules/pack_gallery.py against a real local copy of the gallery repository, and for the
repository's own tool (gallery_repo/tools/gallery.py)."""

from __future__ import annotations

import http.server
import importlib.util
import json
import re
import shutil
import sys
import threading
import zipfile
from functools import partial
from pathlib import Path
from urllib.parse import parse_qs, urlparse

if str(Path(__file__).resolve().parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parent))

import pytest  # noqa: E402

from pack_env import HAS_GALLERY, NO_GALLERY, PACKS, PNG, ROOT, env, model, sb  # noqa: E402,F401
from modules import pack_gallery as pg, template_bundles as tb, template_extras as te, template_packs as tp  # noqa: E402
from modules.spore_studio import fonts_registry  # noqa: E402

if not HAS_GALLERY:
    pytest.skip(NO_GALLERY, allow_module_level=True)

_spec = importlib.util.spec_from_file_location("gallery_tool", ROOT / "gallery_repo" / "tools" / "gallery.py")
tool = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(tool)


@pytest.fixture(autouse=True)
def _no_real_gallery(monkeypatch):
    monkeypatch.setattr(pg, "FILES_URL", "http://127.0.0.1:9/")


@pytest.fixture
def repo(tmp_path, monkeypatch, _no_real_gallery):
    """The repository kit with two packs in it, served on this computer."""
    root = tmp_path / "repo"
    shutil.copytree(ROOT / "gallery_repo", root, ignore=shutil.ignore_patterns("*.mycelian", "*.webp", "__pycache__"))
    tool.rebuild(root, "2026-12-20")
    for i, path in enumerate(PACKS[1:3]):
        tool.add(root, path.read_bytes(), f"2026-12-2{i}")

    class Quiet(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *a):
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), partial(Quiet, directory=str(root)))
    threading.Thread(target=server.serve_forever, args=(0.02,), daemon=True).start()
    monkeypatch.setattr(pg, "FILES_URL", f"http://127.0.0.1:{server.server_port}/")
    monkeypatch.setattr(pg, "_folder", lambda: tmp_path / "cache")
    monkeypatch.setattr(pg, "_kept", None)
    yield root
    server.shutdown()
    server.server_close()


def edit_index(root, change):
    path = root / "index.json"
    index = json.loads(path.read_text(encoding="utf-8"))
    change(index)
    path.write_text(json.dumps(index), encoding="utf-8")


def test_browse_search_and_download(repo):
    gallery = pg.load()
    assert [p.id for p in gallery.packs] == ["neon-arcade", "subathon"] and not gallery.offline
    assert [p.id for p in pg.search(gallery.packs)] == ["neon-arcade", "subathon"]  # newest first
    assert [p.id for p in pg.search(gallery.packs, "WHEEL mycelian")] == ["subathon"] and pg.search(gallery.packs, "zzz") == []
    assert [p.id for p in pg.search(gallery.packs, "", "Theme")] == ["neon-arcade"]
    sub = gallery.packs[1]
    assert (sub.templates, sub.scenes, sub.looks, sub.custom_code) == (4, 1, 0, False) and sub.picture.endswith("previews/subathon.webp")
    pack = pg.download(sub)
    assert pack.title == "Subathon" and len(pack.templates) == 4
    (repo / "packs" / "subathon.mycelian").unlink()
    assert pg.download(sub).title == "Subathon"  # already here


def test_list_is_only_loaded_once_an_hour(repo, monkeypatch):
    first = pg.load()
    monkeypatch.setattr(pg, "_get", lambda *a: pytest.fail("asked again"))
    assert pg.load() is first


def test_no_internet_shows_the_last_list(repo, monkeypatch):
    pg.load()
    monkeypatch.setattr(pg, "FILES_URL", "http://127.0.0.1:9/")
    again = pg.load(force=True)
    assert again.offline and len(again.packs) == 2


def test_no_internet_and_no_list(tmp_path, monkeypatch):
    monkeypatch.setattr(pg, "_folder", lambda: tmp_path)
    monkeypatch.setattr(pg, "_kept", None)
    with pytest.raises(pg.GalleryError, match="internet"):
        pg.load()


def test_gallery_that_doesnt_exist_yet(repo):
    (repo / "index.json").unlink()
    with pytest.raises(pg.GalleryError, match="can't be found right now"):
        pg.load()


def test_changed_file_is_refused(repo):
    pack = pg.load().packs[0]
    path = repo / "packs" / f"{pack.id}.mycelian"
    data = bytearray(path.read_bytes())
    data[-1] ^= 1
    path.write_bytes(data)
    with pytest.raises(pg.GalleryError, match="checksum"):
        pg.download(pack)
    assert not list((repo.parent / "cache").glob("*.mycelian"))


def test_damaged_download_on_disk_is_fetched_again(repo):
    pack = pg.load().packs[0]
    pg.download(pack)
    kept = repo.parent / "cache" / f"{pack.id}.mycelian"
    kept.write_bytes(b"x" * pack.size)
    assert pg.download(pack).title == pack.title


def test_missing_and_too_large_files(repo, monkeypatch):
    one, two = pg.load().packs
    (repo / "packs" / f"{one.id}.mycelian").unlink()
    with pytest.raises(pg.GalleryError, match="isn't in the gallery anymore"):
        pg.download(one)
    monkeypatch.setattr(pg, "MAX_PACK_BYTES", 1000)
    with pytest.raises(pg.GalleryError, match="larger than it should be"):
        pg.download(two)


def test_pack_for_a_newer_mycelian(repo, monkeypatch):
    monkeypatch.setattr(tb, "_app_version", lambda: "1.14.8")
    edit_index(repo, lambda i: [p.update(min_app=v) for p, v in zip(i["packs"], ("99.0", "1.2"))])
    new, old = pg.load().packs
    with pytest.raises(pg.GalleryError, match="needs Mycelian 99.0"):
        pg.download(new)
    assert pg.download(old)


@pytest.mark.parametrize("change", [
    {"id": "../../evil"}, {"id": "A"}, {"id": 5}, {"id": ""}, {"sha256": "abc"}, {"sha256": None}, {"size": 0}, {"size": True}, {"size": 11 * 1024 * 1024}, {"title": ""},
])
def test_entries_that_make_no_sense_are_left_out(repo, change):
    edit_index(repo, lambda i: i["packs"][0].update(change))
    assert [p.id for p in pg.load().packs] == ["subathon"]


def test_entry_values_are_tamed(repo):
    edit_index(repo, lambda i: i["packs"][0].update(picture="svg", category="<b>", templates=-5, looks="x", description="a\nb" + "c" * 900, custom_code=None, url="https://evil.example"))
    pack = pg.load().packs[0]
    assert pack.picture == "" and pack.category == "Other" and (pack.templates, pack.looks) == (0, 0) and pack.custom_code
    assert pack.description.startswith("a b") and len(pack.description) == 400 and pack.url.startswith(pg.FILES_URL)


@pytest.mark.parametrize("data, message", [
    (b"\xff", "damaged"), (b"[]", "damaged"), (b'{"format": "mycelian-gallery"}', "damaged"),
    (b'{"format": "mycelian-gallery", "version": 9, "packs": []}', "newer Mycelian"),
])
def test_bad_lists(data, message):
    with pytest.raises(pg.GalleryError, match=message):
        pg.parse_index(data)


def test_old_downloads_are_cleared(repo, monkeypatch):
    cache = repo.parent / "cache"
    cache.mkdir()
    for i in range(12):
        (cache / f"old{i}.mycelian").write_bytes(b"x")
    pg.download(pg.load().packs[0])
    assert len(list(cache.glob("*.mycelian"))) == 9


def ready(env, **more):
    values = dict(title="Signs & lights", author="Mika", description="Bright", category="Theme", looks=["chat"], preview=PNG)
    return tp.export_pack(str(env.tmp / "mine.zip"), **{**values, **more})


def test_submitting(env, monkeypatch):
    pack = pg.check_submission(ready(env))
    url = urlparse(pg.submit_url(pack))
    asked = parse_qs(url.query)
    assert url.netloc == "github.com" and url.path == f"/{pg.OWNER}/{pg.REPO}/issues/new"
    assert asked["template"] == ["submit-pack.yml"] and asked["pack_title"] == ["Signs & lights"] and asked["creator"] == ["Mika"]
    form = (ROOT / "gallery_repo" / ".github" / "ISSUE_TEMPLATE" / "submit-pack.yml").read_text(encoding="utf-8")
    assert all(f"id: {key}" in form for key in asked if key not in ("template", "title"))
    with pytest.raises(pg.GalleryError, match="your name or nickname and a picture"):
        pg.check_submission(ready(env, author="", preview=None))
    monkeypatch.setattr(pg, "MAX_PACK_BYTES", 10)
    with pytest.raises(pg.GalleryError, match="MB"):
        pg.check_submission(ready(env))


# ----- the repository's tool --------------------------------------------------------------


def test_tool_and_app_agree(env):
    path = ready(env)
    info = tool.inspect(Path(path).read_bytes())
    assert info["title"] == "Signs & lights" and info["picture"] == "png" and info["looks"] == 1 and not info["custom_code"]
    assert tool.CATEGORIES == tp.CATEGORIES and tool.LIMITS == tp.LIMITS and tool.ASSETS == set(tb.ASSET_TYPES) and tool.MAX_BYTES == pg.MAX_PACK_BYTES


def packed(env, extra=None, **manifest):
    """A pack with something added; what the app itself would never write."""
    path = env.tmp / "odd.zip"
    base = {"format": tb.FORMAT, "format_version": 2, "title": "T", "author": "A", "description": "D", **manifest}
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("manifest.json", json.dumps(base))
        zf.writestr("preview.png", PNG)
        for name, data in {"templates/0/model.json": json.dumps(model("neon")), **(extra or {})}.items():
            zf.writestr(name, data)
    return path.read_bytes()


@pytest.mark.parametrize("extra, message", [
    ({"run.exe": "MZ"}, "don't belong"), ({"templates/0/assets/x.html": "x"}, "don't belong"), ({"../x.png": "x"}, "Unsafe path"),
    ({"templates/0/assets/x.svg": "<svg onload='alert(1)'/>"}, "script or a web page"),
    ({"templates/0/assets/x.svg": '<s:svg xmlns:s="http://www.w3.org/2000/svg"><s:script>x()</s:script></s:svg>'}, "script or a web page"),
    ({"templates/0/assets/x.svg": '<svg><a href="java&#9;script:x()"/></svg>'}, "script or a web page"),
    ({"templates/0/assets/x.svg": "<svg><b></svg>"}, "can't be checked"),
    ({"templates/0/assets/x.svg": '<!DOCTYPE svg [<!ENTITY a "b">]><svg/>'}, "can't be checked"), ({"templates/0/model.json": "{"}, "isn't valid"),
])
def test_tool_refuses(env, extra, message):
    with pytest.raises(tool.Problem, match=message):
        tool.inspect(packed(env, extra))


@pytest.mark.parametrize("manifest, message", [({"title": ""}, "no title"), ({"format": "x"}, "isn't a template pack"), ({"format_version": 1}, "isn't a template pack")])
def test_tool_needs_the_facts(env, manifest, message):
    with pytest.raises(tool.Problem, match=message):
        tool.inspect(packed(env, **manifest))
    with pytest.raises(tool.Problem):
        tool.inspect(b"not a zip")


def test_report_shows_scripts_and_cant_be_faked(env):
    risky = model("neon", advanced_js="fetch('https://x.example')\n````\n/publish " + "a" * 64)
    risky["elements"][1]["props"]["text"] = "<img src=//t.example/x>"
    text = tool.report(tool.inspect(packed(env, {"templates/0/model.json": json.dumps(risky)}, description="@everyone ``` hi")))
    assert "runs its own JavaScript" in text and "t.example" in text
    outside, fence = [], ""
    for line in text.splitlines():
        ticks = re.fullmatch(r"(`{3,})", line)
        if ticks and not fence:
            fence = ticks.group(1)
        elif ticks and len(line) >= len(fence):
            fence = ""
        elif not fence:
            outside.append(line)
    assert not any("@everyone" in line or "/publish aaaa" in line for line in outside)


@pytest.fixture
def issue(env, repo, monkeypatch, tmp_path):
    data = {"file": packed(env)}
    monkeypatch.setattr(tool, "attached", lambda body: data["file"])
    monkeypatch.setenv("REPLY_FILE", str(tmp_path / "reply.md"))
    monkeypatch.setenv("GITHUB_EVENT_PATH", str(tmp_path / "event.json"))
    monkeypatch.setattr(tool.workflow, "__defaults__", (repo,))

    def happen(command, comment="", who="OWNER"):
        (tmp_path / "event.json").write_text(json.dumps({"issue": {"body": "x"}, "comment": {"body": comment, "author_association": who}}), encoding="utf-8")
        code = tool.main(["gallery.py", command])
        return code, (tmp_path / "reply.md").read_text(encoding="utf-8")

    return data, happen, repo


def test_review_then_publish(issue):
    data, happen, root = issue
    code, reply = happen("review")
    line = re.search(r"/publish [0-9a-f]{64}", reply).group(0)
    assert code == 0
    assert happen("publish", line, who="NONE")[0] == 1 and happen("publish", "/publish yes")[0] == 1
    reviewed, data["file"] = data["file"], data["file"] + b"\0"
    code, reply = happen("publish", line)
    assert code == 1 and "isn't the one that was reviewed" in reply and not (root / "packs" / "t.mycelian").exists()
    data["file"] = reviewed
    assert happen("publish", line)[0] == 0 and [p.id for p in pg.load().packs] == ["neon-arcade", "subathon", "t"]
    assert happen("publish", line)[0] == 0 and (root / "packs" / "t-2.mycelian").exists()
    assert happen("publish", line + " replace nothing")[0] == 1
    assert happen("publish", line + " replace t-2")[0] == 0 and not (root / "packs" / "t-3.mycelian").exists()


def test_removing_a_pack_updates_the_list(repo):
    added = json.loads((repo / "index.json").read_text(encoding="utf-8"))["packs"][1]["added"]
    (repo / "packs" / "neon-arcade.mycelian").unlink()
    (left,) = tool.rebuild(repo, "2030-01-01")
    assert left["id"] == "subathon" and left["added"] == added
    assert sorted(p.name for p in (repo / "previews").iterdir()) == [".gitkeep", "subathon.webp"]


@pytest.mark.parametrize("body, count", [
    ("[a.zip](https://github.com/user-attachments/files/12/a.zip)", 1), ("https://evil.example/files/12/a.zip", 0), ("", 0),
    ("https://github.com/user-attachments/files/1/a.zip https://github.com/user-attachments/files/2/b.zip", 2), ("https://github.com/x/y/raw/main/a.zip", 0),
    ("https://github.com.evil.example/user-attachments/files/1/a.zip", 0),
])
def test_only_github_attachments_are_downloaded(monkeypatch, body, count):
    asked = []

    class Reply:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self, n):
            return b"data"

    monkeypatch.setattr(tool.urllib.request, "urlopen", lambda req, timeout: asked.append(req.full_url) or Reply())
    if count == 1:
        assert tool.attached(body) == b"data" and len(asked) == 1
    else:
        with pytest.raises(tool.Problem, match="exactly one"):
            tool.attached(body)
        assert not asked


def test_workflows_never_put_event_text_in_a_shell():
    for path in (ROOT / "gallery_repo" / ".github" / "workflows").glob("*.yml"):
        for line in path.read_text(encoding="utf-8").splitlines():
            if re.search(r"^\s*(- )?run:|^\s{10,}", line):
                assert "${{" not in line, f"{path.name}: {line}"


def test_workflows_use_only_what_github_knows_for_a_whole_job():
    """GitHub refuses the whole file when a job's own env names the runner or a step."""
    for path in (ROOT / "gallery_repo" / ".github" / "workflows").glob("*.yml"):
        head = re.split(r"^    steps:$", path.read_text(encoding="utf-8"), flags=re.MULTILINE)[0]
        assert not re.search(r"\$\{\{[^}]*\b(runner|steps|job|env)\.", head), path.name


FONT = b"\x00\x01\x00\x00" + b"brand" * 20


def test_a_pack_with_a_font_made_by_the_app_is_listed(env, repo, monkeypatch):
    fonts = env.assets / "default_assets" / "fonts"
    fonts.mkdir(parents=True, exist_ok=True)
    (fonts / "My Brand.ttf").write_bytes(FONT)
    monkeypatch.setattr(fonts_registry, "get_assets_path", lambda rel="": str(env.assets / rel))
    monkeypatch.setattr(fonts_registry, "_fonts_listing_cache", None)
    monkeypatch.setattr(te, "own_fonts", lambda value: {"My Brand.ttf": str(fonts / "My Brand.ttf")})
    data = Path(ready(env)).read_bytes()
    info = tool.inspect(data)
    assert info["fonts"] == ["My Brand.ttf"] and not info["custom_code"]
    text = tool.report(info)
    assert "fonts: 1" in text and "licenses" in text and "My Brand.ttf" in text
    assert tool.add(repo, data, "d") == "signs-lights"
    assert "licenses" not in tool.report(tool.inspect(packed(env)))


def test_the_tool_and_the_app_have_the_same_font_rules():
    assert set(tool.FONTS) == set(fonts_registry.FONT_EXTS) and tool.FONT_STARTS == te._FONT_STARTS
    assert (tool.MAX_FONTS, tool.MAX_FONT_BYTES) == (te.MAX_FONTS, te.MAX_FONT_BYTES)
    assert tool.BAD_NAME.pattern == tb._BAD_NAME.pattern and tool.BAD_NAME.flags == tb._BAD_NAME.flags


@pytest.mark.parametrize("start", te._FONT_STARTS)
def test_every_kind_of_font_is_accepted(env, start):
    assert tool.inspect(packed(env, {"fonts/a.WOFF2": start + b"x"}))["fonts"] == ["a.WOFF2"]


@pytest.mark.parametrize("extra, message", [
    ({"fonts/a.ttf": "MZ not a font"}, "isn't a font"), ({"fonts/a.ttf": ""}, "isn't a font"), ({"fonts/a.exe": FONT}, "isn't a font"),
    ({"fonts/a.png": FONT}, "isn't a font"), ({"fonts/more/a.ttf": FONT}, "don't belong"), ({"fonts/con.ttf": FONT}, "every computer"),
    ({"fonts/a?.ttf": FONT}, "every computer"), ({"fonts/a.ttf": FONT, "fonts/A.ttf": FONT}, "Two fonts"),
    ({f"fonts/{n}.ttf": FONT for n in range(51)}, "more than 50"),
])
def test_fonts_the_app_would_leave_out_are_refused(env, extra, message):
    with pytest.raises(tool.Problem, match=message):
        tool.inspect(packed(env, extra))
    with zipfile.ZipFile(env.tmp / "odd.zip") as zf:
        _used, skipped = te.font_members(zf, {i.filename: i for i in zf.infolist()}, [])
    assert skipped


def test_a_font_that_is_too_large_or_damaged_is_refused(env, monkeypatch):
    data = packed(env, {"fonts/a.ttf": FONT})
    with zipfile.ZipFile(env.tmp / "odd.zip") as zf:
        at = zf.getinfo("fonts/a.ttf").header_offset
    with pytest.raises(tool.Problem, match="damaged"):
        tool.inspect(data[:at] + b"XXXX" + data[at + 4:])
    monkeypatch.setattr(tool, "MAX_FONT_BYTES", 10)
    with pytest.raises(tool.Problem, match="larger than"):
        tool.inspect(data)


def two_templates(env, names, scripts=("one()", "two()")):
    return packed(env, {f"templates/{n}/model.json": json.dumps({**model(name), "template_name": name, "advanced_js": code})
                        for n, (name, code) in enumerate(zip(names, scripts))})


def test_every_script_is_in_the_report(env):
    text = tool.report(tool.inspect(two_templates(env, ("neon", "neon two"), ("harmless()", "hidden()"))))
    assert "harmless()" in text and "hidden()" in text
    for names, message in ((("n" * 81, "b"), "up to 80"), (("Neon", "neon"), "Two templates")):
        with pytest.raises(tool.Problem, match=message):
            tool.inspect(two_templates(env, names))
    info = tool.inspect(packed(env))
    info["scripts"] = [(f"t{n}", "x" * 15000) for n in range(5)]
    with pytest.raises(tool.Problem, match="too much code"):
        tool.report(info)


def test_an_update_never_lands_on_someone_elses_pack(env, repo):
    first, second = tool.add(repo, packed(env, author="Ann"), "d"), tool.add(repo, packed(env, author="Bo"), "d")
    assert (first, second) == ("t", "t-2")
    text = tool.report(tool.inspect(packed(env, author="Bo")), repo)
    assert "T, by Ann" in text and "replace t\n" in text and "T, by Bo" in text and "replace t-2\n" in text
    before = (repo / "packs" / "t.mycelian").read_bytes()
    assert tool.add(repo, packed(env, author="Bo", description="new"), "d", replace="t-2") == "t-2"
    assert (repo / "packs" / "t.mycelian").read_bytes() == before


def test_one_bad_file_does_not_stop_the_others(repo, capsys):
    (repo / "packs" / "broken.mycelian").write_bytes(b"x")
    (repo / "packs" / "Bad_Name.mycelian").write_bytes((repo / "packs" / "subathon.mycelian").read_bytes())
    assert [p["id"] for p in tool.rebuild(repo, "d")] == ["neon-arcade", "subathon"]
    said = capsys.readouterr().out
    assert "broken.mycelian" in said and "Bad_Name.mycelian" in said


def test_the_tool_and_the_app_note_the_same(env, tmp_path):
    odd = {**model("neon"), "elements": [
        {"id": "a", "type": "embed", "props": {"url": "https:\\\\evil.example/x"}, "data_feed": [{"source": {"twitch": {"method": "post"}}}]},
        {"id": "b", "type": "counter", "props": {}, "counter": {"format": "<{max}img>"}}]}
    data = packed(env, {"templates/0/model.json": json.dumps(odd)})
    ours, theirs = tp.read_pack(str(env.tmp / "odd.zip")).notes, tool.inspect(data)["notes"]
    for text in ("HTML", "another web page", "commands to Twitch", "evil.example"):
        assert any(text in n for n in ours) and any(text in n for n in theirs), text


def test_the_tool_mentions_a_control_button_that_changes_something_on_twitch(env):
    button = {"type": "button", "id": "b", "label": "Go", "action": "twitch", "request": {"endpoint": "channels", "method": "PATCH"}}
    shared = model("neon", dynamic_controls={"elements": [button]})
    notes = tool.inspect(packed(env, {"templates/0/model.json": json.dumps(shared)}))["notes"]
    assert notes == ["neon: sends commands to Twitch from the user's account"]
