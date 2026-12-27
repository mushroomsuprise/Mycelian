# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Tests for building every platform from one build.py run (packaging/all_platforms.py).

Git is real, against a throwaway bare repository standing in for GitHub. The GitHub API and
the builds themselves are faked, so nothing leaves the computer.
"""

from __future__ import annotations

import io
import json
import os
import re
import subprocess
import sys
import tarfile
import types
import zipfile
from pathlib import Path

import pytest
import requests

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import build as bld  # noqa: E402

remote = bld._load_all_platforms_module()


def git(cwd, *args) -> str:
    env = dict(os.environ, GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")
    out = subprocess.run(["git", *args], cwd=cwd, env=env, capture_output=True, check=True)
    return out.stdout.decode()


def put(root: Path, name: str, data: bytes = b"x\n") -> Path:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


@pytest.fixture
def project(tmp_path):
    """A clone with a pushed first commit; ``origin`` is a local bare repository."""
    origin = tmp_path / "origin.git"
    git(tmp_path, "init", "-q", "--bare", "-b", "main", str(origin))
    root = tmp_path / "work"
    git(tmp_path, "init", "-q", "-b", "main", str(root))
    for key, value in (
        ("user.name", "T"), ("user.email", "t@example.com"), ("core.autocrlf", "false"), ("commit.gpgsign", "false"),
    ):
        git(root, "config", key, value)
    git(root, "remote", "add", "origin", str(origin))
    for name in ("build.py", "main.py", "modules/a.py", "modules/gone.py", "config.json", "templates/chat.html",
                 "packaged/windows/Mycelian.exe", "tests/test_a.py", "streamdeck-plugin/x.js"):
        put(root, name, b"first\n")
    git(root, "add", "-A")
    git(root, "commit", "-qm", "first")
    git(root, "push", "-q", "-u", "origin", "main")
    put(root, ".gitignore", b"config.json\nsecret.py\n.gitignore\n")
    return root


# --------------------------------------------------------------------------- what is sent


def test_only_build_inputs_are_sent_and_ignored_files_never_are(project):
    put(project, "modules/a.py", b"edited\n")
    (project / "modules" / "gone.py").unlink()
    put(project, "modules/new.py")
    put(project, "modules/new 2.py")  # cloud-sync copy
    put(project, "modules/__pycache__/a.cpython-314.pyc")
    put(project, "secret.py")
    put(project, "config.json", b"my key\n")  # tracked, but .gitignore says it is local
    put(project, "notes.txt")
    put(project, "templates/private.html")
    put(project, "templates/used.html")
    put(project, "tests/test_a.py", b"edited\n")
    put(project, "packaging/linux/mycelian.pkg.tar.zst")
    put(project, "packaging/linux/install.sh")
    put(project, "packaging/linux/mycelian.desktop")
    put(project, "packaging/macos/scripts/preinstall")
    put(project, "packaging/helper.py")
    put(project, remote.WORKFLOW)
    put(project, "Mycelian.iss")

    base = remote.public_base(project, "main")
    assert remote.files_to_send(project, base, ["templates/used.html", "templates/chat.html"]) == sorted([
        "modules/a.py", "modules/gone.py", "modules/new.py", "templates/used.html", "packaging/helper.py",
        "packaging/linux/install.sh", "packaging/linux/mycelian.desktop",
        "packaging/macos/scripts/preinstall", remote.WORKFLOW, "Mycelian.iss",
    ])


def test_what_the_installers_ship_is_sent_even_when_ignored(project):
    put(project, ".gitignore", b"Mycelian.iss\ntemplates/\n.gitignore\n")
    put(project, "Mycelian.iss")
    put(project, "templates/shipped.html")
    put(project, "templates/private.html")
    base = remote.public_base(project, "main")
    files = remote.files_to_send(project, base, ["templates/shipped.html"])
    assert files == ["Mycelian.iss", "templates/shipped.html"]
    branch, _ = remote.push_snapshot(project, base, files, "1", ["windows"], "folder")
    listed = git(project.parent / "origin.git", "ls-tree", "-r", "--name-only", branch).split()
    assert "templates/shipped.html" in listed and "templates/private.html" not in listed


def test_snapshot_holds_the_working_copy_and_leaves_the_project_alone(project):
    put(project, "modules/a.py", b"unpushed\n")
    git(project, "commit", "-qam", "secret message, not pushed")
    put(project, "modules/a.py", b"edited\r\n")
    put(project, "modules/new.py")
    put(project, "config.json", b"my key\n")
    (project / "modules" / "gone.py").unlink()
    git(project, "add", "modules/new.py")
    before = (git(project, "status", "--porcelain"), git(project, "rev-parse", "HEAD"), git(project, "branch"))

    base = remote.public_base(project, "main")
    files = remote.files_to_send(project, base, [])
    branch, commit = remote.push_snapshot(project, base, files, "1.2.3", ["windows", "linux"], "folder")

    assert before == (git(project, "status", "--porcelain"), git(project, "rev-parse", "HEAD"), git(project, "branch"))
    assert branch.startswith("mycelian-build/1.2.3-")
    origin = project.parent / "origin.git"
    assert git(origin, "rev-parse", branch).strip() == commit
    assert set(git(origin, "ls-tree", "-r", "--name-only", branch).split()) == {
        "build.py", "main.py", "modules/a.py", "modules/new.py", "config.json", "templates/chat.html",
    }
    assert git(origin, "show", f"{branch}:modules/a.py") == "edited\r\n"
    assert git(origin, "show", f"{branch}:config.json") == "first\n"  # the local one stayed here
    log = git(origin, "log", "--format=%B", branch)
    assert "[windows][linux] [layout=folder]" in log and "secret message" not in log

    remote.delete_branch(project, branch)
    remote.delete_branch(project, branch)  # already gone is fine
    assert git(origin, "branch", "--format=%(refname:short)").split() == ["main"]


def test_delete_branch_refuses_other_branches(project):
    with pytest.raises(remote.RemoteBuildError):
        remote.delete_branch(project, "main")
    assert "main" in git(project.parent / "origin.git", "branch")


def test_missing_workflow_scope_is_explained(project, monkeypatch):
    real = remote._git

    def fake(root, *args, **kwargs):
        if args[0] == "push":
            raise remote.RemoteBuildError("refusing to allow an OAuth App to create workflow without `workflow` scope")
        return real(root, *args, **kwargs)

    monkeypatch.setattr(remote, "_git", fake)
    with pytest.raises(remote.RemoteBuildError, match="'workflow' scope"):
        remote.push_snapshot(project, remote.public_base(project, "main"), [], "1", ["linux"], "folder")


@pytest.mark.parametrize("url,expected", [
    ("https://github.com/owner/App.git", "owner/App"),
    ("https://user@github.com/owner/App", "owner/App"),
    ("git@github.com:owner/my.app.git", "owner/my.app"),
    ("ssh://git@github.com/owner/App.git/", "owner/App"),
])
def test_github_repo(project, url, expected):
    git(project, "remote", "set-url", "origin", url)
    assert remote.github_repo(project) == expected


def test_github_repo_other_host(project):
    with pytest.raises(remote.RemoteBuildError, match="not a GitHub repository"):
        remote.github_repo(project)


def test_ignored_release_files_are_reported(project):
    put(project, "packaged/macos/Mycelian.app/config.json")
    put(project, "packaged/macos/Mycelian.app/ok.txt")
    assert remote.ignored_release_files(project, ["macos"]) == ["packaged/macos/Mycelian.app/config.json"]
    assert remote.ignored_release_files(project, ["linux"]) == []


# --------------------------------------------------------------------------- login


def test_find_token_order(tmp_path, monkeypatch):
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    monkeypatch.setenv("GH_TOKEN", " env ")
    assert remote.find_token(tmp_path, "o/r") == "env"

    monkeypatch.delenv("GH_TOKEN")
    monkeypatch.setattr(remote.shutil, "which", lambda name: None)
    seen = []

    def run(cmd, **kwargs):
        seen.append((cmd, kwargs))
        return types.SimpleNamespace(returncode=0, stdout="username=u\npassword=saved=1\n", stderr="")

    monkeypatch.setattr(remote.subprocess, "run", run)
    assert remote.find_token(tmp_path, "o/r") == "saved=1"
    assert seen[0][0] == ["git", "credential", "fill"]
    assert seen[0][1]["env"]["GIT_TERMINAL_PROMPT"] == "0"

    monkeypatch.setattr(remote.subprocess, "run", lambda *a, **k: types.SimpleNamespace(returncode=128, stdout=""))
    with pytest.raises(remote.RemoteBuildError, match="No GitHub login found"):
        remote.find_token(tmp_path, "o/r")


# --------------------------------------------------------------------------- GitHub API


class Response:
    def __init__(self, status=200, data=None, content=b""):
        self.status_code, self._data, self._content = status, data, content
        self.text = content.decode("utf-8", "replace")

    def json(self):
        return self._data

    def iter_content(self, size):
        yield self._content

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class Session:
    def __init__(self, *answers):
        self.answers = list(answers)
        self.urls = []
        self.changes = []

    def get(self, url, **kwargs):
        self.urls.append(url)
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer

    def request(self, method, url, **kwargs):
        self.changes.append((method, url.removeprefix(f"{remote.API}/repos/o/r")))
        return self.answers.pop(0)


def test_api_waits_out_outages_but_not_refusals():
    waits = []
    session = Session(requests.ConnectionError(), Response(502), Response(200, {"default_branch": "main"}))
    api = remote.GitHub("o/r", "tok", session=session, sleep=waits.append)
    assert api.repository() == {"default_branch": "main"}
    assert waits == [2, 4]

    api = remote.GitHub("o/r", "tok", session=Session(Response(404)), sleep=waits.append)
    with pytest.raises(remote.RemoteBuildError, match="HTTP 404") as error:
        api.repository()
    assert "tok" not in str(error.value).split()

    api = remote.GitHub("o/r", "tok", session=Session(*[requests.Timeout()] * remote.REQUEST_TRIES), sleep=waits.append)
    with pytest.raises(remote.RemoteBuildError, match="can't be reached"):
        api.repository()


def test_download_is_repeated_until_the_digest_matches(tmp_path):
    good = Response(content=b"good")
    digest = "sha256:" + remote.hashlib.sha256(b"good").hexdigest()
    api = remote.GitHub("o/r", "t", session=Session(Response(content=b"cut"), good), sleep=lambda s: None)
    api.download({"id": 5, "name": "mycelian-linux", "digest": digest}, tmp_path / "a.zip")
    assert (tmp_path / "a.zip").read_bytes() == b"good"


def test_find_run_matches_the_pushed_commit():
    runs = {"workflow_runs": [{"id": 1, "head_sha": "old"}, {"id": 2, "head_sha": "abc", "path": remote.WORKFLOW}]}
    api = remote.GitHub("o/r", "t", session=Session(Response(data=runs)))
    assert api.find_run("b", "abc")["id"] == 2


def _run(status="completed", branch="mycelian-build/1-x", path=remote.WORKFLOW):
    return Response(data={"id": 7, "status": status, "head_branch": branch, "path": path})


def test_delete_run_stops_it_first_when_it_is_still_going():
    session = Session(_run(), Response(204))
    remote.GitHub("o/r", "t", session=session).delete_run(7)
    assert session.changes == [("DELETE", "/actions/runs/7")]

    waits = []
    session = Session(_run("queued"), Response(202), _run("in_progress"), _run(), Response(204))
    remote.GitHub("o/r", "t", session=session, sleep=waits.append).delete_run(7)
    assert session.changes == [("POST", "/actions/runs/7/cancel"), ("DELETE", "/actions/runs/7")]
    assert waits == [remote.POLL_SECONDS] * 2


@pytest.mark.parametrize("other", [
    {"branch": "main"}, {"branch": None}, {"path": ".github/workflows/release.yml"},
])
def test_delete_run_refuses_everything_else(other):
    session = Session(_run(**other))
    with pytest.raises(remote.RemoteBuildError, match="Not a temporary build"):
        remote.GitHub("o/r", "t", session=session).delete_run(7)
    assert session.changes == []


def test_delete_run_that_is_gone_or_refused():
    session = Session(Response(404))
    remote.GitHub("o/r", "t", session=session).delete_run(7)
    assert session.changes == []
    with pytest.raises(remote.RemoteBuildError, match="HTTP 403"):
        remote.GitHub("o/r", "t", session=Session(_run(), Response(403))).delete_run(7)


# --------------------------------------------------------------------------- waiting


class FakeGitHub:
    def __init__(self, rounds, artifacts=None):
        self.rounds = rounds  # one (status, jobs) per poll
        self.zips = artifacts or {}
        self.started = 2  # polls before GitHub lists the run
        self.repo = "o/r"
        self.deleted = []

        self.problems = []
        self.attempt = 1

    def delete_run(self, run_id):
        self.deleted.append(run_id)

    def job_problems(self, job_id):
        return self.problems

    def rerun_failed(self, run_id):
        self.attempt += 1

    def find_run(self, branch, commit):
        self.started -= 1
        return {"id": 7, "html_url": "https://example/run/7"} if self.started <= 0 else None

    def run(self, run_id):
        self.current = self.rounds.pop(0) if len(self.rounds) > 1 else self.rounds[0]
        return {"status": self.current[0], "html_url": "https://example/run/7", "run_attempt": self.attempt}

    def jobs(self, run_id):
        return self.current[1]

    def job_log(self, job_id):
        return "2026-01-01T00:00:00.1Z compiling\n2026-01-01T00:00:01.1Z ##[error]boom\n2026-01-01T00:00:02.1Z cleanup"

    def artifacts(self, run_id):
        return {name: {"name": name, "id": name, "size_in_bytes": 1} for name in self.zips}

    def download(self, artifact, dest):
        dest.write_bytes(self.zips[artifact["name"]])


def job(name, status, conclusion=None, step=None):
    return {
        "id": 1, "name": name, "status": status, "conclusion": conclusion,
        "steps": [{"name": step, "status": "in_progress"}] if step else [],
    }


def _state(**kwargs):
    values = dict(repo="o/r", branch="mycelian-build/1-x", commit="abc", version="1", platforms=["windows", "linux"])
    return remote.RunState(**{**values, **kwargs})


NO_MACHINE = "The job was not acquired by Runner of type hosted even after multiple attempts"


def test_waits_again_when_github_has_no_machine():
    dropped = ("completed", [job("windows", "completed", "success"), job("linux", "completed", "cancelled")])
    good = ("completed", [job("windows", "completed", "success"), job("linux", "completed", "success")])
    github = FakeGitHub([dropped, dropped, ("queued", [job("linux", "queued")]), good])
    github.problems = [NO_MACHINE]
    said = []
    remote.wait_for_run(github, _state(run_id=7), said.append, sleep=lambda s: None, clock=lambda: 0)
    assert github.attempt == 3
    assert [line for line in said if "no free machine for linux" in line] == [
        "GitHub had no free machine for linux. Trying again (1 of 8)",
        "GitHub had no free machine for linux. Trying again (2 of 8)",
    ]

    github = FakeGitHub([dropped])  # never gets one
    github.problems = [NO_MACHINE]
    github.job_log = lambda job_id: (_ for _ in ()).throw(remote.NotOnGitHub("HTTP 404"))
    said.clear()
    with pytest.raises(remote.RemoteBuildError, match="Build failed for: linux"):
        remote.wait_for_run(github, _state(run_id=7), said.append, sleep=lambda s: None, clock=lambda: 0)
    assert github.attempt == 1 + remote.NO_MACHINE_TRIES and NO_MACHINE in said


@pytest.mark.parametrize("jobs,problems", [
    ([job("windows", "completed", "success"), job("linux", "completed", "cancelled")], ["Canceled by someone"]),
    ([job("windows", "completed", "failure", step="Build"), job("linux", "completed", "cancelled")], [NO_MACHINE]),
])
def test_real_failures_and_manual_cancels_are_not_tried_again(jobs, problems):
    github = FakeGitHub([("completed", jobs)])
    github.problems = problems
    with pytest.raises(remote.RemoteBuildError, match="Build failed"):
        remote.wait_for_run(github, _state(run_id=7), lambda m: None, sleep=lambda s: None, clock=lambda: 0)
    assert github.attempt == 1


def test_wait_reports_each_change_once():
    github = FakeGitHub([
        ("queued", [job("windows", "queued"), job("macos", "completed", "skipped")]),
        ("in_progress", [job("windows", "in_progress", step="Build app"), job("linux", "completed", "success")]),
        ("in_progress", [job("windows", "in_progress", step="Build app"), job("linux", "completed", "success")]),
        ("completed", [job("windows", "completed", "success"), job("linux", "completed", "success")]),
    ])
    said, saved = [], []
    state = _state()
    remote.wait_for_run(github, state, said.append, lambda s: saved.append(s.run_id), sleep=lambda s: None)
    assert said == [
        "Follow it at https://example/run/7", "windows: waiting for a build machine", "windows: Build app",
        "linux: done", "windows: done",
    ]
    assert saved == [7] and state.run_id == 7


def test_wait_shows_the_failing_log():
    github = FakeGitHub([("completed", [job("windows", "completed", "failure"), job("linux", "completed", "success")])])
    said = []
    with pytest.raises(remote.RemoteBuildError, match="Build failed for: windows.*packaged/ was not changed"):
        remote.wait_for_run(github, _state(run_id=7), said.append, sleep=lambda s: None)
    assert said[-2:] == ["compiling", "##[error]boom"]


def test_wait_gives_up_when_actions_never_start():
    github = FakeGitHub([])
    github.started = 10 ** 6
    now = [0.0]
    with pytest.raises(remote.RemoteBuildError, match="Actions is enabled"):
        remote.wait_for_run(
            github, _state(), print, sleep=lambda s: now.__setitem__(0, now[0] + s), clock=lambda: now[0]
        )


# --------------------------------------------------------------------------- results


def _job_archive(tmp_path, monkeypatch, os_name, files, version="1", installers=()):
    """Run the build machine's side for real and wrap it the way GitHub does."""
    root = tmp_path / f"job-{os_name}"
    for name, data in files.items():
        put(root, f"packaged/{os_name}/{name}", data)
    monkeypatch.setattr(bld, "CURRENT_OS", os_name)
    entries, notes = bld.release_binary_entries(root)
    made = [put(root, f"Installers/{name}", b"setup") for name in installers]
    archive = remote.pack_job_result(root, os_name, version, entries, made, notes)
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as bundle:
        bundle.write(archive, archive.name)
    return buffer.getvalue(), entries


def test_results_replace_packaged_and_reach_output(tmp_path, monkeypatch):
    root = tmp_path / "work"
    put(root, "packaged/windows/stale.dll")
    put(root, "packaged/linux/Mycelian", b"kept")
    data, entries = _job_archive(
        tmp_path, monkeypatch, "windows", {"Mycelian.exe": b"exe", "runtime/a.dll": b"dll"}, installers=["Mycelian v1.exe"]
    )
    github = FakeGitHub([], {"mycelian-windows": data})
    results = remote.collect(root, github, _state(platforms=["windows"], run_id=7), lambda m: None)
    assert (root / "packaged/windows/stale.dll").exists()  # nothing changes until it is all checked
    (root / "Installers").mkdir()
    assert remote.install_results(root, results, root / "Installers") == [root / "Installers" / "Mycelian v1.exe"]
    assert (root / "packaged/windows/runtime/a.dll").read_bytes() == b"dll"
    assert not (root / "packaged/windows/stale.dll").exists()
    assert (root / "packaged/linux/Mycelian").read_bytes() == b"kept"
    assert results[0].entries == entries


@pytest.mark.skipif(os.name == "nt", reason="needs links and execute bits")
def test_macos_links_and_execute_bits_travel_in_the_list(tmp_path, monkeypatch):
    app = tmp_path / "job-macos" / "packaged" / "macos" / "Mycelian.app" / "Contents"
    put(app, "MacOS/Mycelian", b"macho").chmod(0o755)
    (app / "Frameworks").mkdir()
    (app / "Frameworks" / "link").symlink_to("../MacOS/Mycelian")
    data, entries = _job_archive(tmp_path, monkeypatch, "macos", {})
    result = remote.collect(tmp_path / "w", FakeGitHub([], {"mycelian-macos": data}),
                            _state(platforms=["macos"], run_id=7), lambda m: None)[0]
    by_name = {e["install"]: e for e in result.entries}
    assert by_name["Contents/MacOS/Mycelian"]["exec"] is True
    assert by_name["Contents/Frameworks/link"]["target"] == "../MacOS/Mycelian"
    contents = result.folder / "packaged/macos/Mycelian.app/Contents"
    assert os.access(contents / "MacOS/Mycelian", os.X_OK)
    assert not (contents / "Frameworks").exists()  # same files on every OS that runs the build


def test_wrong_version_damage_and_expiry_are_refused(tmp_path, monkeypatch):
    data, _ = _job_archive(tmp_path, monkeypatch, "linux", {"Mycelian": b"elf"}, version="0.9")
    state = _state(platforms=["linux"], run_id=7)
    with pytest.raises(remote.RemoteBuildError, match="build.py says 1"):
        remote.collect(tmp_path / "w", FakeGitHub([], {"mycelian-linux": data}), state, lambda m: None)
    with pytest.raises(remote.RemoteBuildError, match="no longer on GitHub"):
        remote.collect(tmp_path / "w", FakeGitHub([], {}), state, lambda m: None)

    real = bld._sha256_file
    monkeypatch.setattr(bld, "_sha256_file", lambda path: "0" * 64)
    data, _ = _job_archive(tmp_path, monkeypatch, "linux", {"Mycelian": b"elf"})
    monkeypatch.setattr(bld, "_sha256_file", real)
    with pytest.raises(remote.RemoteBuildError, match="arrived damaged"):
        remote.collect(tmp_path / "w", FakeGitHub([], {"mycelian-linux": data}), state, lambda m: None)


@pytest.mark.parametrize("name", ["../evil", "packaged/linux/../../evil", "packaged/macos/x", "Installers/a/b", "/etc/x"])
def test_files_outside_the_expected_places_are_refused(tmp_path, name):
    packed = io.BytesIO()
    with tarfile.open(fileobj=packed, mode="w:gz") as tar:
        tar.addfile(tarfile.TarInfo(name), io.BytesIO())
    with zipfile.ZipFile(tmp_path / "a.zip", "w") as bundle:
        bundle.writestr("linux.tar.gz", packed.getvalue())
    with pytest.raises(remote.RemoteBuildError, match="Unexpected file"):
        remote.unpack_job_result(tmp_path / "a.zip", tmp_path / "out", "linux", "1")
    assert not (tmp_path / "evil").exists()


def test_packed_file_arrives_and_is_checked_as_stored(tmp_path, monkeypatch):
    monkeypatch.setattr(bld, "PACK_ABOVE_BYTES", 100)
    data, entries = _job_archive(tmp_path, monkeypatch, "linux", {"Mycelian": b"elf", "runtime/web.so": b"a" * 5000})
    assert any("packed" in e for e in entries)
    result = remote.collect(tmp_path / "w", FakeGitHub([], {"mycelian-linux": data}),
                            _state(platforms=["linux"], run_id=7), lambda m: None)[0]
    assert (result.folder / "packaged/linux/runtime/web.so.xz").stat().st_size < 5000


def test_linux_over_the_github_limit_still_ships_its_package(tmp_path, monkeypatch):
    monkeypatch.setattr(bld, "GITHUB_MAX_FILE_BYTES", 3)
    data, entries = _job_archive(tmp_path, monkeypatch, "linux", {"Mycelian": b"big elf"}, installers=["m.deb", "m.pkg.tar.zst"])
    assert entries == []
    result = remote.collect(tmp_path / "w", FakeGitHub([], {"mycelian-linux": data}),
                            _state(platforms=["linux"], run_id=7), lambda m: None)[0]
    assert result.installers == ["m.deb", "m.pkg.tar.zst"] and "no in-app updates" in result.notes[0]
    assert not (result.folder / "packaged").exists()

    monkeypatch.setattr(bld, "CURRENT_OS", "windows")
    put(tmp_path / "win", "packaged/windows/Mycelian.exe", b"big exe")
    with pytest.raises(bld.FileTooBigForGitHub):  # Windows can't lose its updater quietly
        bld.release_binary_entries(tmp_path / "win")


# --------------------------------------------------------------------------- build.py


@pytest.fixture
def all_env(project, tmp_path, monkeypatch):
    """build.py --yes with real git, a fake GitHub and faked local steps."""
    put(project, "modules/a.py", b"edited\n")
    payload = types.SimpleNamespace(iter_payload_files=lambda root: iter([("templates/chat.html", "replace")]))
    monkeypatch.setattr(bld, "get_project_root", lambda: project)
    monkeypatch.setattr(bld, "_load_payload_module", lambda: payload)
    monkeypatch.setattr(bld, "_load_all_platforms_module", lambda: remote)
    monkeypatch.setattr(bld, "VERSION", "1")
    order = []
    monkeypatch.setattr(bld, "run_test_gate", lambda *a: order.append("tests"))
    monkeypatch.setattr(bld, "update_version_across_files", lambda: order.append("stamp") or True)
    monkeypatch.setattr(bld, "apply_forced_template_settings", lambda root: [])
    monkeypatch.setattr(bld, "build_streamdeck_plugin", lambda root: order.append("plugin") or True)
    monkeypatch.setattr(bld, "clear_forced_template_settings", lambda path: order.append("cleared"))
    monkeypatch.setattr(bld.progress, "total_steps", bld.progress.total_steps)
    monkeypatch.setattr(remote, "github_repo", lambda root: "o/r")
    monkeypatch.setattr(remote, "find_token", lambda root, repo: "t")
    monkeypatch.setattr(remote.time, "sleep", lambda s: None)
    archives = {
        f"mycelian-{name}": _job_archive(tmp_path, monkeypatch, name, files, installers=[f"setup-{name}"])[0]
        for name, files in {
            "windows": {"Mycelian.exe": b"exe"},
            "macos": {"Mycelian.app/Contents/MacOS/Mycelian": b"macho"},
            "linux": {"Mycelian": b"elf"},
        }.items()
    }
    names = list(remote.PLATFORMS)
    github = FakeGitHub([("completed", [job(n, "completed", "success") for n in names])], archives)
    github.started = 1
    github.repository = lambda: {"default_branch": "main", "private": False}
    monkeypatch.setattr(remote, "GitHub", lambda repo, token: github)
    monkeypatch.setattr(sys, "argv", ["build.py", "--yes", "--no-draft"])
    return types.SimpleNamespace(root=project, order=order, github=github)


@pytest.mark.parametrize("host", ["windows", "macos", "linux"])
def test_one_run_builds_every_platform_from_any_os(all_env, monkeypatch, host):
    monkeypatch.setattr(bld, "CURRENT_OS", host)
    bld.main()
    manifest = json.loads((all_env.root / "packaged" / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["version"] == "1"
    assert [(f.get("os"), f["path"]) for f in manifest["files"]] == [
        (None, "templates/chat.html"),
        ("linux", "packaged/linux/Mycelian"),
        ("macos", "packaged/macos/Mycelian.app/Contents/MacOS/Mycelian"),
        ("windows", "packaged/windows/Mycelian.exe"),
    ]
    assert sorted(p.name for p in (all_env.root / "Installers").glob("setup-*")) == ["setup-linux", "setup-macos", "setup-windows"]
    assert all_env.order == ["tests", "stamp", "plugin", "cleared"]
    assert git(all_env.root.parent / "origin.git", "branch", "--format=%(refname:short)").split() == ["main"]
    assert not (all_env.root / remote.WORK_DIR).exists()
    assert all_env.github.deleted == [7]


def test_build_survives_a_failed_clean_up(all_env, monkeypatch, capsys):
    def refuse(run_id):
        raise remote.RemoteBuildError("HTTP 403")

    all_env.github.delete_run = refuse
    bld.main()
    assert "still on GitHub (HTTP 403)" in capsys.readouterr().out
    assert (all_env.root / "Installers" / "setup-linux").is_file()
    assert git(all_env.root.parent / "origin.git", "branch", "--format=%(refname:short)").split() == ["main"]


def test_new_build_removes_the_unfinished_one(all_env, project):
    base = remote.public_base(project, "main")
    old, commit = remote.push_snapshot(project, base, [], "0.9", ["linux"], "folder")
    remote.save_state(project, remote.RunState("o/r", old, commit, "0.9", ["linux"], run_id=3))
    bld.main()
    assert all_env.github.deleted == [3, 7]
    assert git(project.parent / "origin.git", "branch", "--format=%(refname:short)").split() == ["main"]


def test_failed_platform_changes_nothing_and_can_be_resumed(all_env, monkeypatch, capsys):
    good = all_env.github.rounds
    all_env.github.rounds = [("completed", [
        job("windows", "completed", "success"), job("macos", "completed", "failure"), job("linux", "completed", "success"),
    ])]
    with pytest.raises(SystemExit):
        bld.main()
    assert "Build failed for: macos" in capsys.readouterr().out
    assert (all_env.root / "packaged/windows/Mycelian.exe").read_bytes() == b"first\n"
    assert not (all_env.root / "packaged/manifest.json").exists() and "cleared" not in all_env.order
    assert all_env.github.deleted == []  # --resume still needs it

    all_env.github.rounds = good  # "Re-run failed jobs" worked
    all_env.order.clear()
    monkeypatch.setattr(sys, "argv", ["build.py", "--resume", "--no-draft"])
    bld.main()
    assert (all_env.root / "packaged/windows/Mycelian.exe").read_bytes() == b"exe"
    assert all_env.order == ["cleared"]  # no second test run, no second upload


def test_nothing_is_uploaded_without_consent(all_env, monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["build.py"])
    monkeypatch.setattr(sys, "stdin", io.StringIO(""))
    with pytest.raises(SystemExit):
        bld.main()
    out = capsys.readouterr().out
    assert "PUBLIC" in out and "modules/a.py" in out
    assert all_env.order == []
    assert git(all_env.root.parent / "origin.git", "branch", "--format=%(refname:short)").split() == ["main"]


def test_confirmation_is_only_for_unexpected_files_in_public_repositories():
    def never(prompt):
        raise AssertionError("asked")

    public = {"name": "o/r", "public": True}
    assert bld._confirm_upload(public, ["build.py", "uv.lock"], remote.STAMPED, False, never)
    assert bld._confirm_upload({"name": "o/r", "public": False}, ["modules/a.py"], remote.STAMPED, False, never)


def test_platform_list_argument():
    assert bld._parse_args(["--platforms", "Linux, windows"]).platforms == ["windows", "linux"]
    assert tuple(bld.ALL_PLATFORMS) == remote.PLATFORMS
    with pytest.raises(SystemExit):
        bld._parse_args(["--platforms", "amiga"])


@pytest.mark.parametrize("os_name,script,has_installer", [
    ("windows", True, True), ("windows", False, False), ("macos", False, True), ("linux", False, True),
])
def test_ci_job_packs_its_platform(tmp_path, monkeypatch, os_name, script, has_installer):
    put(tmp_path, "main.py")
    if script:
        put(tmp_path, "Mycelian.iss")
    app = {"windows": "Mycelian.exe", "macos": "Mycelian.app/Contents/MacOS/Mycelian", "linux": "Mycelian"}[os_name]
    put(tmp_path, app, b"app")
    put(tmp_path, "runtime/lib", b"lib")
    monkeypatch.setattr(bld, "CURRENT_OS", os_name)
    monkeypatch.setattr(bld, "get_project_root", lambda: tmp_path)
    monkeypatch.setattr(bld, "_load_all_platforms_module", lambda: remote)
    monkeypatch.setattr(bld, "ensure_dependencies", lambda: None)
    monkeypatch.setattr(bld, "clean_build", lambda: None)
    monkeypatch.setattr(bld, "build_executable", lambda: (True, tmp_path / "builds"))
    monkeypatch.setattr(bld, "build_merge_helper", lambda *a: True)
    monkeypatch.setattr(
        bld, "copy_binaries_to_project_root", lambda root, dist: (root / bld.app_binary_name(os_name), None)
    )
    monkeypatch.setattr(bld, "build_installers", lambda root: [put(root, "Installers/setup", b"setup")])
    monkeypatch.setattr(bld, "run_test_gate", lambda *a: pytest.fail("tests run once, on the starting computer"))
    monkeypatch.setattr(bld.progress, "total_steps", bld.progress.total_steps)
    monkeypatch.setattr(sys, "argv", ["build.py", "--ci-job", "--layout", "onefile"])
    monkeypatch.setattr(bld, "WINDOWS_LAYOUT", bld.WINDOWS_LAYOUT)
    bld.main()
    with tarfile.open(tmp_path / "builds" / "job" / f"{os_name}.tar.gz") as tar:
        names = tar.getnames()
        result = json.load(tar.extractfile("result.json"))
    assert f"packaged/{os_name}/{app}" in names
    assert ("Installers/setup" in names) is has_installer
    assert bool(result["notes"]) is not has_installer
    assert result["version"] == bld.VERSION


def test_ci_job_failure_fails_the_machine(tmp_path, monkeypatch):
    put(tmp_path, "main.py")
    monkeypatch.setattr(bld, "get_project_root", lambda: tmp_path)
    monkeypatch.setattr(bld, "build_ci_job", lambda root: (_ for _ in ()).throw(RuntimeError("x")))
    monkeypatch.setattr(sys, "argv", ["build.py", "--ci-job"])
    with pytest.raises(SystemExit) as error:
        bld.main()
    assert error.value.code == 1


# --------------------------------------------------------------------------- workflow file


def test_workflow_matches_the_code():
    text = (ROOT / remote.WORKFLOW).read_text(encoding="utf-8")
    assert f'branches: ["{remote.BRANCH_PREFIX}**"]' in text
    for name in remote.PLATFORMS:
        assert re.search(rf"^  {name}:$", text, re.MULTILINE)
        assert f"'[{name}]'" in text
        assert f"name: {remote.ARTIFACT_PREFIX}{name}\n" in text
        assert f"path: {remote.JOB_DIR.as_posix()}/{name}.tar.gz" in text
    assert "contents: read" in text and "write" not in text
    # Third-party steps are pinned to a commit, so a moved tag can't change the build.
    assert all(re.search(r"@[0-9a-f]{40} # v", line) for line in text.splitlines() if "uses:" in line)


def test_build_ends_with_a_release_draft_and_a_failed_draft_keeps_the_build(all_env, monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["build.py", "--yes"])
    monkeypatch.setattr(bld, "_draft_wanted", lambda args, github: True)
    seen = []
    monkeypatch.setattr(bld, "draft_release", lambda root, github, version: seen.append(
        (version, sorted(p.name for p in (root / "Installers").glob("setup-*")))))
    bld.main()
    assert seen == [("1", ["setup-linux", "setup-macos", "setup-windows"])]

    def fail(*args):
        raise RuntimeError("no network")

    monkeypatch.setattr(bld, "draft_release", fail)
    all_env.github.deleted.clear()
    with pytest.raises(SystemExit):
        bld.main()
    assert "The build is fine, but the release draft isn't ready: no network" in capsys.readouterr().out
    assert (all_env.root / "packaged" / "manifest.json").is_file() and all_env.github.deleted == [7]
