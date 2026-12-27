# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Tests for the GitHub release draft build.py fills in (packaging/draft_release.py).

GitHub is a small stand-in that keeps releases in memory; nothing leaves the computer.
"""

from __future__ import annotations

import hashlib
import sys
import types
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest
import requests

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import build as bld  # noqa: E402

remote = bld._load_all_platforms_module()
drafts = bld._load_draft_release_module()

NOTES = "New Features:\n-One\n-Two\n\nBugfixes:\n-Fixed a\n"
EMPTY = "New Features:\n\nBugfixes:\n"


class Answer:
    def __init__(self, status, data=None):
        self.status_code, self._data = status, data

    def json(self):
        return self._data


class Session:
    """Releases and their files. ``trouble`` is asked first and may answer or raise instead."""

    def __init__(self, releases=()):
        self.releases = [dict(r) for r in releases]
        self.assets = {r["id"]: [] for r in self.releases}
        self.log = []
        self.trouble = lambda method, path: None

    def request(self, method, url, headers=None, timeout=None, json=None, data=None):
        parts = urlsplit(url)
        path = parts.path.removeprefix("/repos/o/r")
        self.log.append((method, path))
        assert headers["Authorization"] == "Bearer t"
        content = data.read() if data else None
        problem = self.trouble(method, path)
        if problem is not None:
            return problem
        if (method, path) == ("GET", "/releases"):
            page = int(parse_qs(parts.query)["page"][0])
            return Answer(200, self.releases[(page - 1) * 100: page * 100])
        if (method, path) == ("POST", "/releases"):
            release = {"id": 900 + len(self.releases), "html_url": "https://example/draft", **json}
            self.releases.append(release)
            self.assets[release["id"]] = []
            return Answer(201, release)
        bits = path.strip("/").split("/")
        if method == "DELETE":
            for files in self.assets.values():
                files[:] = [a for a in files if a["id"] != int(bits[2])]
            return Answer(204)
        release = next(r for r in self.releases if r["id"] == int(bits[1]))
        if method == "PATCH":
            release.update(json)
            return Answer(200, release)
        files = self.assets[release["id"]]
        if method == "GET":
            return Answer(200, files)
        assert parts.netloc == "uploads.github.com" and headers["Content-Length"] == str(len(content))
        name = parse_qs(parts.query)["name"][0]
        if any(a["name"] == name for a in files):
            return Answer(422)
        files.append({"id": len(self.log), "name": name, "size": len(content), "state": "uploaded",
                      "digest": f"sha256:{hashlib.sha256(content).hexdigest()}"})
        return Answer(201, files[-1])


@pytest.fixture
def env(tmp_path):
    installers = tmp_path / "Installers"
    installers.mkdir()
    for name in ("Mycelian v1.2.0.exe", "Mycelian-1.2.0.pkg", "mycelian_1.2.0-1_amd64.deb",
                 "Mycelian v1.1.0.exe", "Mycelian v11.2.0.exe", "Mycelian v1.2.0.1.exe", ".gitignore"):
        (installers / name).write_bytes(name.encode())
    (tmp_path / "RELEASE_NOTES.md").write_text(NOTES, encoding="utf-8")
    said = []

    def run(session, version="1.2.0"):
        github = remote.GitHub("o/r", "t", session=session, sleep=lambda s: None)
        return drafts.make_draft(
            tmp_path, github, version, drafts.find_installers(installers, version), installers, "main",
            said.append, sleep=lambda s: None)

    return types.SimpleNamespace(root=tmp_path, installers=installers, run=run, said=said,
                                 notes=lambda: (tmp_path / "RELEASE_NOTES.md").read_text(encoding="utf-8"))


def names(session, index=-1):
    return sorted(a["name"] for a in session.assets[session.releases[index]["id"]])


ALL = ["Mycelian-1.2.0.pkg", "Mycelian.v1.2.0.exe", "mycelian_1.2.0-1_amd64.deb"]


def test_draft_gets_the_notes_and_only_this_versions_installers(env):
    session = Session([{"id": 1, "tag_name": "v1.1.0", "draft": False, "body": "old"}])
    assert env.run(session) == "https://example/draft"
    release = session.releases[-1]
    assert release["draft"] is True and release["tag_name"] == release["name"] == "v1.2.0"
    assert release["target_commitish"] == "main" and release["body"] == NOTES.strip()
    assert names(session) == ALL
    assert session.releases[0]["body"] == "old" and session.assets[1] == []
    assert env.notes() == EMPTY
    assert drafts.notes_copy(env.installers, "1.2.0").read_text(encoding="utf-8") == NOTES.strip()


def test_building_again_replaces_files_and_adds_only_new_notes(env):
    session = Session()
    env.run(session)
    session.releases[0]["body"] = "New Features:\r\n-One, reworded\r\n-Two\r\n\r\nBugfixes:\r\n-Fixed a"  # by hand
    (env.installers / "Mycelian v1.2.0.exe").write_bytes(b"new build")
    (env.root / "RELEASE_NOTES.md").write_text("New Features:\n\nBugfixes:\n-Fixed a\n-Fixed b\n", encoding="utf-8")
    session.log.clear()
    env.run(session)
    assert len(session.releases) == 1 and names(session) == ALL
    assert session.releases[0]["body"] == "New Features:\n-One, reworded\n-Two\n\nBugfixes:\n-Fixed a\n-Fixed b"
    assert sum(1 for method, path in session.log if method == "POST") == 1  # the unchanged two stayed

    env.run(session)  # nothing new: the text by hand stays as it is
    assert "reworded" in session.releases[0]["body"] and env.notes() == EMPTY


def test_deleted_draft_comes_back_with_its_notes(env):
    env.run(Session())
    session = Session()
    env.run(session)
    assert session.releases[0]["body"] == NOTES.strip()


def test_published_release_is_never_touched(env):
    # More than one page of releases, and a stray draft of the same version.
    old = [{"id": n, "tag_name": f"v0.{n}", "draft": False} for n in range(1, 101)]
    session = Session([{"id": 500, "tag_name": "v1.2.0", "draft": True}, *old,
                       {"id": 501, "tag_name": "v1.2.0", "draft": False}])
    with pytest.raises(drafts.DraftError, match="already published"):
        env.run(session)
    assert {method for method, _ in session.log} == {"GET"} and env.notes() == NOTES


def test_missing_installers_or_a_refused_login_keep_the_notes(env):
    session = Session()
    with pytest.raises(drafts.DraftError, match="no installers of 9.9"):
        env.run(session, "9.9")
    session.trouble = lambda method, path: Answer(403) if method == "POST" else None
    with pytest.raises(drafts.DraftError, match="write access"):
        env.run(session)
    assert env.notes() == NOTES


def test_lost_answer_does_not_make_a_second_draft(env):
    session = Session()
    lost = []

    def trouble(method, path):
        if (method, path) == ("POST", "/releases") and not lost:
            lost.append(1)
            session.trouble = lambda *a: None
            session.request("POST", "https://api.github.com/repos/o/r/releases", {"Authorization": "Bearer t"},
                            json={"tag_name": "v1.2.0", "draft": True, "body": ""})
            raise requests.ConnectionError()

    session.trouble = trouble
    env.run(session)
    assert len(session.releases) == 1 and session.releases[0]["body"] == NOTES.strip()


def test_broken_upload_is_repeated_and_giving_up_keeps_the_notes(env):
    session = Session()
    failures = [1, 1]

    def trouble(method, path):
        if path.endswith("/assets") and method == "POST" and failures:
            failures.pop()
            release = session.releases[-1]["id"]  # GitHub keeps an empty file with that name
            session.assets[release].append({"id": 7000 + len(session.log), "name": ALL[1], "size": 0, "state": "starter"})
            return Answer(502)

    session.trouble = trouble
    env.run(session)
    assert names(session) == ALL and all(a["state"] == "uploaded" for a in session.assets[session.releases[0]["id"]])

    (env.root / "RELEASE_NOTES.md").write_text(NOTES + "-More\n", encoding="utf-8")
    (env.installers / "Mycelian-1.2.0.pkg").write_bytes(b"changed")
    session.trouble = lambda method, path: Answer(502) if method == "POST" else None
    with pytest.raises(drafts.DraftError, match="could not be uploaded"):
        env.run(session)
    assert "-More" in env.notes()


def test_notes_sections():
    assert drafts.clean_notes(EMPTY) == "" and drafts.clean_notes("\ufeffloose\n\n## Head\n- a\n") == "loose\n\n## Head\n- a"
    merged = drafts.merge_notes("Bugfixes:\n-b", "New Features:\n-a\nBugfixes:\n-b\n-c: with colon:")
    assert merged == "Bugfixes:\n-b\n-c: with colon:\n\nNew Features:\n-a"


def test_notes_live_in_their_own_file():
    assert (ROOT / drafts.NOTES_FILE).is_file()
    assert "Next Release Notes" not in (ROOT / "TODO.md").read_text(encoding="utf-8")
    assert drafts.NOTES_FILE in remote.NOT_SENT  # not part of the public temporary branch


# --------------------------------------------------------------------------- build.py


@pytest.fixture
def cli(env, monkeypatch):
    session = Session()
    github = remote.GitHub("o/r", "t", session=session, sleep=lambda s: None)
    github.repository = lambda: {"default_branch": "main"}
    (env.root / "main.py").write_text("", encoding="utf-8")
    monkeypatch.setattr(bld, "get_project_root", lambda: env.root)
    monkeypatch.setattr(bld, "_load_all_platforms_module", lambda: remote)
    monkeypatch.setattr(bld, "_load_draft_release_module", lambda: drafts)
    monkeypatch.setattr(bld, "VERSION", "1.2.0")
    monkeypatch.setattr(bld.progress, "total_steps", 1)
    monkeypatch.setattr(remote, "github_repo", lambda root: "o/r")
    monkeypatch.setattr(remote, "find_token", lambda root, repo: "t")
    monkeypatch.setattr(remote, "GitHub", lambda repo, token: github)
    return types.SimpleNamespace(session=session, github=github)


def test_draft_only_builds_nothing(cli, env, monkeypatch, capsys):
    monkeypatch.setattr(bld, "build_all_platforms", lambda *a: pytest.fail("built"))
    monkeypatch.setattr(sys, "argv", ["build.py", "--draft-only"])
    bld.main()
    assert names(cli.session) == ALL and "https://example/draft" in capsys.readouterr().out
    cli.session.releases[0]["draft"] = False
    with pytest.raises(SystemExit):
        bld.main()
    assert "Release draft failed: v1.2.0 is already published" in capsys.readouterr().out


def test_trial_and_already_published_builds_make_no_draft(cli, capsys):
    args = types.SimpleNamespace(no_draft=False)
    assert bld._draft_wanted(args, cli.github) is True
    assert bld._draft_wanted(types.SimpleNamespace(no_draft=True), cli.github) is False
    cli.session.releases.append({"id": 1, "tag_name": "v1.2.0", "draft": False})
    assert bld._draft_wanted(args, cli.github) is False
    assert "raise VERSION" in capsys.readouterr().out
