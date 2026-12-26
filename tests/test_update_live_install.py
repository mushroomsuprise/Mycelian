"""Updates that replace files while Mycelian keeps running."""

import json
import os

import pytest

from modules import update_sync as us


def item(install, action="replace", **extra):
    return {"path": install, "install": install, "action": action, "sha256": "0" * 64, "size": 1, **extra}


@pytest.fixture
def app(tmp_path, monkeypatch):
    root = tmp_path / "app"
    monkeypatch.setenv("MYCELIAN_DATA_DIR", str(root))
    monkeypatch.setattr(us, "_LIVE_RETRY_SECONDS", 0)
    files = {
        "templates/chat.html": "old page",
        "templates/template_configs/chat.json": json.dumps({"elements": [{"id": "Size", "value": 99}]}),
        "assets/default_assets/gone.js": "obsolete",
        "data/update_manifest.json": json.dumps({"version": "1.0", "files": {}}),
    }
    for name, text in files.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text, encoding="utf-8")
    return root


def make_staged(app, tmp_path, new, deletes=(), **extra):
    staging = tmp_path / "staging"
    fetched = []
    for name, (text, action) in new.items():
        path = staging / "files" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        fetched.append(item(name, action))
    values = dict(staging=staging, version="1.1", from_version="1.0", fetched=fetched, links=[],
                  deletes=[{"install": d, "bundle": False} for d in deletes], files={"x": {"sha256": "1"}},
                  data_root=app, bundle_root=None, elevate=False)
    return us.StagedUpdate(**{**values, **extra})


CONTENT = {
    "templates/chat.html": ("new page", "replace"),
    "templates/new.html": ("added", "replace"),
    "templates/template_configs/chat.json": (
        json.dumps({"elements": [{"id": "Size", "value": 1, "max": 200}, {"id": "New", "value": 5}]}), "merge"),
}


def snapshot(root):
    return {p.relative_to(root).as_posix(): p.read_text() for p in root.rglob("*") if p.is_file()}


def test_installs_merges_deletes_and_leaves_nothing_behind(app, tmp_path):
    staged = make_staged(app, tmp_path, CONTENT, deletes=["assets/default_assets/gone.js"])
    assert staged.live
    state = {}
    us.install_live(staged, state)
    files = snapshot(app)
    assert files["templates/chat.html"] == "new page" and files["templates/new.html"] == "added"
    config = json.loads(files["templates/template_configs/chat.json"])
    assert config["elements"] == [{"id": "Size", "value": 99, "max": 200}, {"id": "New", "value": 5}]
    assert "assets/default_assets/gone.js" not in files
    assert json.loads(files["data/update_manifest.json"])["version"] == "1.1"
    assert not [n for n in files if ".mycelian-" in n] and not staged.staging.exists()
    assert state["total_progress"] == 1.0


def test_failure_puts_every_file_back_and_keeps_the_download(app, tmp_path, monkeypatch):
    before = snapshot(app)
    staged = make_staged(app, tmp_path, CONTENT, deletes=["assets/default_assets/gone.js"])
    real = os.replace

    def locked(src, dest):
        if str(src).endswith(".mycelian-new") and str(dest).endswith("update_manifest.json"):
            raise PermissionError("in use")
        real(src, dest)

    monkeypatch.setattr(us.os, "replace", locked)
    with pytest.raises(us.UpdateSyncError, match="in use"):
        us.install_live(staged, {})
    after = {k: v for k, v in snapshot(app).items() if "update_backups" not in k}
    assert after == before and staged.staging.exists()


def test_a_file_in_use_for_a_moment_is_retried(app, tmp_path, monkeypatch):
    staged = make_staged(app, tmp_path, CONTENT)
    real, busy = os.replace, [1, 1, 1]

    def flaky(src, dest):
        if busy:
            busy.pop()
            raise PermissionError("in use")
        real(src, dest)

    monkeypatch.setattr(us.os, "replace", flaky)
    us.install_live(staged, {})
    assert (app / "templates/chat.html").read_text() == "new page"


@pytest.mark.parametrize("install, live", [
    ("templates/chat.html", True),
    ("templates/template_configs/chat.json", True),
    ("assets/default_assets/overlay_recovery.js", True),
    ("runtime/modules/help_system/content/a.html", True),
    ("runtime/modules/release_info.pyc", True),
    ("runtime/forced_settings.json", True),
    ("runtime/modules/updater.pyc", False),
    ("runtime/main.pyc", False),
    ("runtime/modules/help_system/help_render.pyc", False),
    ("runtime/base_library.zip", False),
    ("runtime/nicegui/static/nicegui.js", False),
    ("assets/default_assets/tool.dll", False),
    ("Mycelian.exe", False),
])
def test_which_files_need_a_restart(install, live):
    assert us.is_live_path(item(install)) is live


def test_one_code_file_or_a_permission_prompt_means_a_restart(app, tmp_path):
    assert not make_staged(app, tmp_path, CONTENT, deletes=["runtime/modules/old.pyc"]).live
    assert not make_staged(app, tmp_path, CONTENT, elevate=True).live
    staged = make_staged(app, tmp_path, {**CONTENT, "runtime/modules/updater.pyc": ("code", "replace")})
    assert not staged.live
    with pytest.raises(us.UpdateSyncError, match="restart"):
        us.install_live(staged, {})
    assert (app / "templates/chat.html").read_text() == "old page"
