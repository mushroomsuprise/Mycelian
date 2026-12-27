#!/usr/bin/env python3
# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Build every platform from one ``build.py`` run, on GitHub's build machines.

PyInstaller (like every other Python packager) only builds for the OS it runs on, so
``build.py`` sends the project to GitHub Actions and collects the results:

1. The working copy is committed to a temporary ``mycelian-build/...`` branch. The
   checked-out branch, the index and the working files are not touched.
2. Pushing that branch starts ``.github/workflows/build-platforms.yml``, which runs
   ``build.py --ci-job`` on Windows, macOS and Linux at the same time.
3. Each job hands back one archive: ``packaged/<os>/`` for the updater, the installers, and
   ``result.json`` with the updater's file list. The list is made on the platform itself
   because Windows can't store execute bits or links.
4. The archives are checked and unpacked into the project. Then the branch and the run, with
   its logs and archives, are deleted from GitHub. A failed build stays there for
   ``--resume`` until the next build starts.

Nothing is published: committing the result and publishing the release stay manual
(draft_release.py only fills in a draft).

This directory must not contain ``__init__.py`` (see payload.py).
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import tarfile
import tempfile
import time
import zipfile
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Callable, Dict, Iterable, List, Optional, Sequence

PLATFORMS = ("windows", "macos", "linux")
WORKFLOW = ".github/workflows/build-platforms.yml"
INNO_SCRIPT = "Mycelian.iss"
INSTALLER_DIR = "Installers"
REMOTE = "origin"
BRANCH_PREFIX = "mycelian-build/"
ARTIFACT_PREFIX = "mycelian-"
WORK_DIR = Path("builds") / "all-platforms"
JOB_DIR = Path("builds") / "job"
STATE_FILE = WORK_DIR / "run.json"

API = "https://api.github.com"
POLL_SECONDS = 15
RUN_START_TIMEOUT = 5 * 60
RUN_TIMEOUT = 3 * 60 * 60
CANCEL_TIMEOUT = 2 * 60
# GitHub drops a job it finds no machine for in 15 minutes, which happens with Macs.
NO_MACHINE = "not acquired by Runner"
NO_MACHINE_TRIES = 8
REQUEST_TRIES = 8

# Not needed to build, and most of the project's size.
NOT_SENT = (
    "build", "builds", "logs", "Output", INSTALLER_DIR, "packaged", "runtime", "streamdeck-plugin", "tests",
    "RELEASE_NOTES.md", "TODO.md",
)
# Files build.py itself changes on every release, so they need no confirmation.
STAMPED = frozenset({
    "build.py", "pyproject.toml", "uv.lock", "modules/database_init.py",
    "modules/release_info.py", "packaging/forced_settings.json", INNO_SCRIPT,
})
# "name 2.ext": copies left behind by cloud folder sync.
_SYNC_COPY_RE = re.compile(r" \d+(\.[^/]*)?$")
_GITHUB_REMOTE_RE = re.compile(r"github\.com[:/]+([^/\s]+)/([^/\s]+?)(?:\.git)?/?$", re.IGNORECASE)


class RemoteBuildError(RuntimeError):
    """The all-platform build can't go on. The message is shown as is."""


class NotOnGitHub(RemoteBuildError):
    """GitHub answered 404: deleted, or the login may not see it."""


@dataclass
class RunState:
    """What ``--resume`` needs to pick a build up again."""

    repo: str
    branch: str
    commit: str
    version: str
    platforms: List[str]
    run_id: Optional[int] = None


@dataclass
class PlatformResult:
    os_name: str
    folder: Path
    entries: List[dict] = field(default_factory=list)
    installers: List[str] = field(default_factory=list)
    notes: List[str] = field(default_factory=list)


# --------------------------------------------------------------------------- git


def _git(root: Path, *args: str, data: Optional[bytes] = None, env: Optional[dict] = None) -> bytes:
    try:
        result = subprocess.run(
            ["git", *args], cwd=root, input=data, env=env, capture_output=True, check=False
        )
    except OSError as e:
        raise RemoteBuildError(f"git is needed to build for every platform: {e}") from e
    if result.returncode != 0:
        detail = result.stderr.decode("utf-8", errors="replace").strip()
        raise RemoteBuildError(f"git {args[0]} failed: {detail or result.returncode}")
    return result.stdout


def _paths(output: bytes) -> List[str]:
    return [p for p in output.decode("utf-8", errors="surrogateescape").split("\0") if p]


def _encode(paths: Iterable[str]) -> bytes:
    return "".join(f"{p}\0" for p in paths).encode("utf-8", errors="surrogateescape")


def github_repo(root: Path) -> str:
    """``owner/name`` of the GitHub project this folder pushes to."""
    url = _git(root, "remote", "get-url", REMOTE).decode("utf-8", errors="replace").strip()
    match = _GITHUB_REMOTE_RE.search(url)
    if not match:
        raise RemoteBuildError(f"The git remote '{REMOTE}' is not a GitHub repository.")
    return f"{match.group(1)}/{match.group(2)}"


def public_base(root: Path, default_branch: str) -> str:
    """Newest commit of this branch that GitHub already has.

    The snapshot is built on it, so commits that were never pushed stay private.
    """
    try:
        out = _git(root, "merge-base", "HEAD", f"refs/remotes/{REMOTE}/{default_branch}")
    except RemoteBuildError as e:
        raise RemoteBuildError(
            f"No common history with {REMOTE}/{default_branch}. Run: git fetch {REMOTE}"
        ) from e
    return out.decode("ascii").strip()


def _sent(path: str) -> bool:
    return PurePosixPath(path).parts[0] not in NOT_SENT


def files_to_send(root: Path, base: str, payload_files: Iterable[str]) -> List[str]:
    """Files whose current content is not in ``base``: edited, new or deleted.

    Files .gitignore names stay here, even when git tracks them (config.json and other
    local data): the build then uses the version that is already on GitHub. The exception
    is what the installers ship anyway (``payload_files`` and the Inno Setup script).
    New files are sent only when the build uses them.
    """
    ignored = set(_paths(_git(root, "ls-files", "-z", "--cached", "--ignored", "--exclude-standard")))
    changed = _paths(_git(root, "diff", "--name-only", "--no-renames", "-z", base, "--"))
    payload = set(payload_files)
    new = [
        path
        for path in _paths(_git(root, "ls-files", "-z", "--others", "--exclude-standard"))
        if (_used_by_build(path) or path in payload) and not _SYNC_COPY_RE.search(path)
    ]
    tracked = set(_paths(_git(root, "ls-files", "-z", "--cached")))
    new += [p for p in (*payload, INNO_SCRIPT) if p not in tracked and (root / p).is_file()]
    return sorted({p for p in changed if p not in ignored and _sent(p)} | {p for p in new if _sent(p)})


def _used_by_build(path: str) -> bool:
    parts = PurePosixPath(path).parts
    if path == WORKFLOW:
        return True
    if "__pycache__" in parts:
        return False
    if len(parts) == 1:
        return path.endswith(".py")
    if parts[0] == "modules":
        return True
    if path.startswith("packaging/macos/scripts/"):  # preinstall and postinstall: no extension
        return True
    return parts[0] == "packaging" and (len(parts) == 2 or path.endswith((".sh", ".desktop", ".xml")))


def push_snapshot(
    root: Path, base: str, files: Sequence[str], version: str, platforms: Sequence[str], layout: str
) -> tuple[str, str]:
    """Commit the working copy to a new temporary branch on GitHub; returns (branch, commit)."""
    with tempfile.TemporaryDirectory() as tmp:
        env = dict(os.environ, GIT_INDEX_FILE=str(Path(tmp) / "index"))
        _git(root, "read-tree", base, env=env)
        _git(root, "update-index", "--add", "--remove", "-z", "--stdin", data=_encode(files), env=env)
        unused = _paths(_git(root, "ls-files", "-z", "--cached", "--", *NOT_SENT, env=env))
        _git(root, "update-index", "--force-remove", "-z", "--stdin", data=_encode(unused), env=env)
        tree = _git(root, "write-tree", env=env).decode("ascii").strip()
    message = f"Temporary build of {version}\n\n{''.join(f'[{p}]' for p in platforms)} [layout={layout}]\n"
    commit = _git(root, "commit-tree", tree, "-p", base, "-F", "-", data=message.encode("utf-8"))
    sha = commit.decode("ascii").strip()
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    branch = f"{BRANCH_PREFIX}{version}-{stamp}"
    try:
        _git(root, "push", "--no-verify", "--quiet", REMOTE, f"{sha}:refs/heads/{branch}")
    except RemoteBuildError as e:
        if "workflow" in str(e) and "scope" in str(e):
            raise RemoteBuildError(
                "GitHub refused the build instructions: the saved GitHub login may not change "
                f"workflows. Push {WORKFLOW} once with a login that has the 'workflow' scope, "
                "or add that scope to your token."
            ) from e
        raise
    return branch, sha


def delete_branch(root: Path, branch: str) -> None:
    """Delete a branch this module made. Refuses any other branch."""
    if not branch.startswith(BRANCH_PREFIX):
        raise RemoteBuildError(f"Not a temporary build branch: {branch}")
    try:
        _git(root, "push", "--no-verify", "--quiet", REMOTE, "--delete", f"refs/heads/{branch}")
    except RemoteBuildError as e:
        if "remote ref does not exist" not in str(e):  # already deleted
            raise


def ignored_release_files(root: Path, platforms: Iterable[str]) -> List[str]:
    """Release files .gitignore would silently keep out of a commit."""
    files = [
        path.relative_to(root).as_posix()
        for name in platforms
        for path in sorted((root / "packaged" / name).rglob("*"))
        if path.is_file()
    ]
    if not files:
        return []
    result = subprocess.run(
        ["git", "check-ignore", "-z", "--stdin"], cwd=root, input=_encode(files), capture_output=True, check=False
    )
    return _paths(result.stdout) if result.returncode == 0 else []


# --------------------------------------------------------------------------- GitHub


def find_token(root: Path, repo: str) -> str:
    """The GitHub login this computer already uses for pushing. Never printed or stored."""
    for name in ("GH_TOKEN", "GITHUB_TOKEN"):
        if os.environ.get(name, "").strip():
            return os.environ[name].strip()
    if shutil.which("gh"):
        result = subprocess.run(["gh", "auth", "token"], capture_output=True, text=True, check=False)
        if result.returncode == 0 and result.stdout.strip():
            return result.stdout.strip()
    try:
        result = subprocess.run(
            ["git", "credential", "fill"],
            cwd=root,
            input=f"protocol=https\nhost=github.com\npath={repo}.git\n\n",
            env=dict(os.environ, GIT_TERMINAL_PROMPT="0"),
            capture_output=True,
            text=True,
            timeout=180,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        result = None
    if result is not None and result.returncode == 0:
        for line in result.stdout.splitlines():
            if line.startswith("password=") and line[len("password="):]:
                return line[len("password="):]
    raise RemoteBuildError(
        "No GitHub login found. Push once over HTTPS so git saves it, run 'gh auth login', "
        "or set GH_TOKEN to a token with the 'repo' and 'workflow' scopes."
    )


class GitHub:
    """The few GitHub API calls this needs. Short outages are waited out."""

    def __init__(self, repo: str, token: str, *, session=None, sleep: Callable[[float], None] = time.sleep):
        if session is None:
            import requests

            session = requests.Session()
        self.repo = repo
        self._session = session
        self._sleep = sleep
        self._headers = {
            "Accept": "application/vnd.github+json",
            "Authorization": f"Bearer {token}",
            "X-GitHub-Api-Version": "2022-11-28",
        }

    def _get(self, path: str, *, stream: bool = False, **params):
        import requests

        problem = ""
        for attempt in range(REQUEST_TRIES):
            if attempt:
                self._sleep(min(60, 2 ** attempt))
            try:
                # requests drops the login when GitHub redirects a download to another host.
                response = self._session.get(
                    f"{API}/repos/{self.repo}{path}",
                    params=params or None,
                    headers=self._headers,
                    timeout=(15, 120),
                    stream=stream,
                )
            except requests.RequestException as e:
                problem = type(e).__name__
                continue
            if response.status_code == 429 or response.status_code >= 500:
                problem = f"HTTP {response.status_code}"
                continue
            if response.status_code in (401, 403, 404):
                kind = NotOnGitHub if response.status_code == 404 else RemoteBuildError
                raise kind(
                    f"GitHub refused the request (HTTP {response.status_code}). The saved login needs "
                    "access to this repository and its Actions."
                )
            if response.status_code != 200:
                raise RemoteBuildError(f"GitHub answered HTTP {response.status_code}")
            return response
        raise RemoteBuildError(f"GitHub can't be reached ({problem})")

    def send(self, method: str, path: str, *, base: str = API, tries: int = REQUEST_TRIES, headers=None,
             timeout=(15, 120), **body):
        """GitHub's answer, whatever it is. With ``tries=1`` the caller repeats: None when there was none."""
        import requests

        problem = ""
        for attempt in range(tries):
            if attempt:
                self._sleep(min(60, 2 ** attempt))
            try:
                response = self._session.request(
                    method, f"{base}/repos/{self.repo}{path}", headers={**self._headers, **(headers or {})},
                    timeout=timeout, **body
                )
            except requests.RequestException as e:
                problem = type(e).__name__
                continue
            if tries == 1 or (response.status_code != 429 and response.status_code < 500):
                return response
            problem = f"HTTP {response.status_code}"
        if tries == 1:
            return None
        raise RemoteBuildError(f"GitHub can't be reached ({problem})")

    def _change(self, method: str, path: str) -> int:
        return self.send(method, path).status_code

    def delete_run(self, run_id: int) -> None:
        """Delete a build this module started, with its logs and files. Refuses any other run."""
        try:
            run = self.run(run_id)
        except NotOnGitHub:
            return  # already deleted
        if (
            str(run.get("path", "")).split("@")[0] != WORKFLOW
            or not str(run.get("head_branch") or "").startswith(BRANCH_PREFIX)
        ):
            raise RemoteBuildError(f"Not a temporary build: {run.get('html_url') or run_id}")
        if run.get("status") != "completed":  # GitHub keeps a run that is still going
            self._change("POST", f"/actions/runs/{run_id}/cancel")
            for _ in range(CANCEL_TIMEOUT // POLL_SECONDS):
                self._sleep(POLL_SECONDS)
                if self.run(run_id).get("status") == "completed":
                    break
        status = self._change("DELETE", f"/actions/runs/{run_id}")
        if status not in (204, 404):  # 404: already deleted
            raise RemoteBuildError(f"GitHub refused to delete the build (HTTP {status})")

    def repository(self) -> dict:
        return self._get("").json()

    def find_run(self, branch: str, commit: str) -> Optional[dict]:
        runs = self._get("/actions/runs", branch=branch, event="push").json().get("workflow_runs", [])
        return next((r for r in runs if r.get("head_sha") == commit and r.get("path", WORKFLOW).split("@")[0] == WORKFLOW), None)

    def run(self, run_id: int) -> dict:
        return self._get(f"/actions/runs/{run_id}").json()

    def jobs(self, run_id: int) -> List[dict]:
        return self._get(f"/actions/runs/{run_id}/jobs", per_page=100).json().get("jobs", [])

    def job_log(self, job_id: int) -> str:
        return self._get(f"/actions/jobs/{job_id}/logs").text

    def job_problems(self, job_id: int) -> List[str]:
        """What GitHub itself says about a job, for jobs that never ran and have no log."""
        found = self._get(f"/check-runs/{job_id}/annotations").json()
        return [str(a.get("message") or "") for a in found]

    def rerun_failed(self, run_id: int) -> None:
        status = self._change("POST", f"/actions/runs/{run_id}/rerun-failed-jobs")
        if status != 201:
            raise RemoteBuildError(f"GitHub refused to run the failed jobs again (HTTP {status})")

    def artifacts(self, run_id: int) -> Dict[str, dict]:
        found = self._get(f"/actions/runs/{run_id}/artifacts", per_page=100).json().get("artifacts", [])
        # A job that was run again uploads again: keep the newest.
        return {a["name"]: a for a in sorted(found, key=lambda a: a.get("created_at") or "") if not a.get("expired")}

    def download(self, artifact: dict, dest: Path) -> None:
        import requests

        expected = str(artifact.get("digest") or "")
        for attempt in range(REQUEST_TRIES):
            if attempt:
                self._sleep(min(60, 2 ** attempt))
            digest = hashlib.sha256()
            try:
                with self._get(f"/actions/artifacts/{artifact['id']}/zip", stream=True) as response:
                    with open(dest, "wb") as handle:
                        for chunk in response.iter_content(1024 * 1024):
                            digest.update(chunk)
                            handle.write(chunk)
            except requests.RequestException:
                continue
            if not expected.startswith("sha256:") or expected == f"sha256:{digest.hexdigest()}":
                return
        raise RemoteBuildError(f"{artifact['name']} could not be downloaded")


def _job_text(job: dict) -> str:
    if job.get("status") == "completed":
        return "done" if job.get("conclusion") == "success" else str(job.get("conclusion"))
    if job.get("status") != "in_progress":
        return "waiting for a build machine"
    step = next((s for s in job.get("steps") or [] if s.get("status") == "in_progress"), None)
    return str(step["name"]) if step else "running"


def wait_for_run(
    github: GitHub,
    state: RunState,
    say: Callable[[str], None],
    save: Callable[[RunState], None] = lambda state: None,
    *,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
) -> None:
    """Follow the build until it ends. Raises when a platform failed, with the end of its log."""
    started = clock()
    while state.run_id is None:
        run = github.find_run(state.branch, state.commit)
        if run:
            state.run_id = int(run["id"])
            save(state)
            say(f"Follow it at {run.get('html_url')}")
            break
        if clock() - started > RUN_START_TIMEOUT:
            raise RemoteBuildError(
                f"GitHub did not start the build. Check that Actions is enabled for {state.repo} "
                "(Settings, Actions, General)."
            )
        sleep(POLL_SECONDS)

    shown: Dict[str, str] = {}
    attempt = 0
    tries = 0
    while True:
        run = github.run(state.run_id)
        if int(run.get("run_attempt") or 1) < attempt and clock() - started <= RUN_TIMEOUT:  # not listed yet
            sleep(POLL_SECONDS)
            continue
        jobs = [j for j in github.jobs(state.run_id) if j.get("name") in state.platforms]
        for job in jobs:
            text = _job_text(job)
            if shown.get(job["name"]) != text:
                shown[job["name"]] = text
                say(f"{job['name']}: {text}")
        if run.get("status") == "completed":
            waiting = _without_machine(github, jobs)
            if not waiting or tries >= NO_MACHINE_TRIES or clock() - started > RUN_TIMEOUT:
                break
            tries += 1
            attempt = int(run.get("run_attempt") or 1) + 1
            say(f"GitHub had no free machine for {', '.join(waiting)}. Trying again ({tries} of {NO_MACHINE_TRIES})")
            for name in waiting:
                shown.pop(name, None)
            github.rerun_failed(state.run_id)
        elif clock() - started > RUN_TIMEOUT:
            raise RemoteBuildError("The build is taking too long. Collect it later with: build.py --resume")
        sleep(POLL_SECONDS)

    failed = [j for j in jobs if j.get("conclusion") != "success"]
    missing = [p for p in state.platforms if p not in {j["name"] for j in jobs}]
    if not failed and not missing:
        return
    for job in failed:
        say(f"--- end of the {job['name']} log ---")
        try:
            lines = github.job_log(int(job["id"])).splitlines()
        except NotOnGitHub:
            lines = github.job_problems(int(job["id"])) or ["The job never ran."]
        except RemoteBuildError as e:
            lines = [str(e)]
        for line in _log_tail(lines):
            say(line)
    names = ", ".join([j["name"] for j in failed] + missing)
    raise RemoteBuildError(
        f"Build failed for: {names}. packaged/ was not changed. Full log: {run.get('html_url')}\n"
        "    If it was a hiccup on GitHub's side, choose 'Re-run failed jobs' there, then: build.py --resume"
    )


def _without_machine(github: GitHub, jobs: Sequence[dict]) -> List[str]:
    """The jobs GitHub dropped before they started, if that is all that went wrong."""
    failed = [j for j in jobs if j.get("conclusion") != "success"]
    for job in failed:
        # A job someone cancelled while it was waiting looks the same, except for the reason.
        if job.get("steps") or not any(NO_MACHINE in p for p in github.job_problems(int(job["id"]))):
            return []
    return [j["name"] for j in failed]


def _log_tail(lines: Sequence[str], count: int = 40) -> List[str]:
    """The end of the failing step, without timestamps and the clean-up output after it."""
    clean = [re.sub(r"^\ufeff?\d{4}-\d\d-\d\dT[\d:.]+Z ", "", line) for line in lines]
    last_error = max((i for i, line in enumerate(clean) if line.startswith("##[error]")), default=len(clean) - 1)
    return clean[max(0, last_error + 1 - count): last_error + 1]


# --------------------------------------------------------------------------- results


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _os_path(path: Path) -> Path:
    """Windows: allow paths over 260 characters (the Mac app has deep folders)."""
    if os.name != "nt":
        return path
    text = os.path.abspath(path)
    return Path(text if text.startswith("\\\\") else "\\\\?\\" + text)


def pack_job_result(
    root: Path, os_name: str, version: str, entries: List[dict], installers: Sequence[Path], notes: List[str]
) -> Path:
    """Runs on the build machine: put everything build.py needs back into one archive."""
    job_dir = root / JOB_DIR
    job_dir.mkdir(parents=True, exist_ok=True)
    result_file = job_dir / "result.json"
    result_file.write_text(
        json.dumps(
            {
                "os": os_name,
                "version": version,
                "installers": [installer.name for installer in installers],
                "entries": entries,
                "notes": notes,
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    archive = job_dir / f"{os_name}.tar.gz"
    with tarfile.open(archive, "w:gz", compresslevel=3) as tar:
        tar.add(result_file, "result.json")
        for entry in entries:
            if entry["action"] != "symlink":  # the updater makes links from the list
                tar.add(root / entry["path"], entry["path"], recursive=False)
        for installer in installers:
            tar.add(installer, f"{INSTALLER_DIR}/{installer.name}")
    return archive


def unpack_job_result(archive_zip: Path, dest: Path, os_name: str, version: str) -> PlatformResult:
    """Unpack one platform into ``dest`` and check every file against its list."""
    if dest.exists():
        shutil.rmtree(_os_path(dest))
    dest.mkdir(parents=True)
    tar_path = dest / f"{os_name}.tar.gz"
    with zipfile.ZipFile(archive_zip) as bundle, open(tar_path, "wb") as out:
        with bundle.open(tar_path.name) as packed:
            shutil.copyfileobj(packed, out)
    with tarfile.open(tar_path) as tar:
        for member in tar:
            parts = PurePosixPath(member.name).parts
            expected = (
                member.name == "result.json"
                or parts[:2] == ("packaged", os_name)
                or (len(parts) == 2 and parts[0] == INSTALLER_DIR)
            )
            if not member.isfile() or not expected or ".." in parts or "\\" in member.name:
                raise RemoteBuildError(f"Unexpected file in the {os_name} build: {member.name}")
            target = _os_path(dest.joinpath(*parts))
            target.parent.mkdir(parents=True, exist_ok=True)
            with tar.extractfile(member) as source, open(target, "wb") as out:
                shutil.copyfileobj(source, out)
    tar_path.unlink()

    data = json.loads((dest / "result.json").read_text(encoding="utf-8"))
    if data["os"] != os_name or data["version"] != version:
        raise RemoteBuildError(
            f"The {os_name} build is {data['os']} {data['version']}, but build.py says {version}."
        )
    result = PlatformResult(os_name, dest, data["entries"], data["installers"], data["notes"])
    for entry in result.entries:
        if entry["action"] == "symlink":
            continue
        path = _os_path(dest / entry["path"])
        stored = entry.get("packed") or entry  # what the repository holds
        if not path.is_file() or path.stat().st_size != stored["size"] or _sha256(path) != stored["sha256"]:
            raise RemoteBuildError(f"The {os_name} build arrived damaged: {entry['path']}")
        if entry.get("exec") and os.name != "nt":
            path.chmod(0o755)
    for installer in result.installers:
        if not (dest / INSTALLER_DIR / installer).is_file():
            raise RemoteBuildError(f"An installer is missing from the {os_name} build: {installer}")
    return result


def install_results(root: Path, results: Sequence[PlatformResult], output_dir: Path) -> List[Path]:
    """Move checked results into ``packaged/`` and ``Installers/``; returns the installers."""
    installers = []
    for result in results:
        target = root / "packaged" / result.os_name
        if target.exists():
            shutil.rmtree(_os_path(target))
        built = result.folder / "packaged" / result.os_name
        if built.is_dir():
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(_os_path(built)), str(_os_path(target)))
        for name in result.installers:
            os.replace(result.folder / INSTALLER_DIR / name, output_dir / name)
            installers.append(output_dir / name)
    return installers


# --------------------------------------------------------------------------- whole run


def save_state(root: Path, state: RunState) -> None:
    path = root / STATE_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(asdict(state), indent=2), encoding="utf-8")


def load_state(root: Path) -> Optional[RunState]:
    try:
        return RunState(**json.loads((root / STATE_FILE).read_text(encoding="utf-8")))
    except (OSError, ValueError, TypeError):
        return None


def collect(root: Path, github: GitHub, state: RunState, say: Callable[[str], None]) -> List[PlatformResult]:
    """Download and check every platform. Nothing in the project changes until all are good."""
    artifacts = github.artifacts(int(state.run_id or 0))
    results = []
    for name in state.platforms:
        artifact = artifacts.get(f"{ARTIFACT_PREFIX}{name}")
        if artifact is None:
            raise RemoteBuildError(f"The {name} build is no longer on GitHub (kept for 3 days). Build again.")
        say(f"Downloading {name} ({artifact.get('size_in_bytes', 0) / 1048576:.0f} MB)")
        archive = root / WORK_DIR / f"{name}.zip"
        archive.parent.mkdir(parents=True, exist_ok=True)
        github.download(artifact, archive)
        results.append(unpack_job_result(archive, root / WORK_DIR / name, name, state.version))
        archive.unlink()
    return results


def clean_up(root: Path, github: GitHub, state: RunState, say: Callable[[str], None]) -> None:
    """Remove a build from GitHub: its files, logs and branch. Never fails the build."""
    if state.repo != github.repo:
        return
    try:
        run_id = state.run_id or (github.find_run(state.branch, state.commit) or {}).get("id")
        if run_id:
            github.delete_run(int(run_id))
    except RemoteBuildError as e:
        say(
            f"The build files are still on GitHub ({e}). They disappear after 3 days, or delete the run at "
            f"https://github.com/{state.repo}/actions"
        )
    try:
        delete_branch(root, state.branch)
    except RemoteBuildError as e:
        say(f"Delete the branch {state.branch} on GitHub yourself: {e}")
