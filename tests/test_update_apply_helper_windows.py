"""Runs the real Windows apply helper: PowerShell on Windows, or pwsh where it is installed."""

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from modules import update_sync as us

SHELL = us._powershell_executable() if sys.platform == "win32" else os.environ.get("MYCELIAN_TEST_PWSH") or shutil.which("pwsh")
pytestmark = pytest.mark.skipif(not SHELL, reason="PowerShell is not installed")


def run_helper(tmp_path, copies, deletes=()):
    staging, result = tmp_path / "staging", tmp_path / "data" / "update_result.txt"
    script = staging / "apply.ps1"
    text = us._windows_helper_script()
    if sys.platform != "win32":
        # The administrator check only exists on Windows.
        start = text.index("    $identity = "); end = text.index("    if (-not $isAdmin")
        text = text[:start] + "    $isAdmin = $true\n" + text[end:]
    script.write_bytes(b"\xef\xbb\xbf" + text.encode("utf-8"))
    us._write_apply_plan(staging, list(copies), list(deletes), [], "windows", tmp_path / "app" / "Mycelian.exe",
                         result_path=result, relaunch=False)
    plan = staging / "apply_plan.txt"
    text = plan.read_text(encoding="utf-8-sig").replace(f"PID\t{os.getpid()}\n", "PID\t0\n")
    plan.write_bytes(b"\xef\xbb\xbf" + text.encode("utf-8"))
    # Already "elevated": a failure must not open a permission prompt during tests.
    (staging / "elevated.flag").write_text("1")
    done = subprocess.run(
        [SHELL, "-NoProfile", *(["-ExecutionPolicy", "Bypass"] if sys.platform == "win32" else []), "-File", str(script)],
        capture_output=True, text=True, timeout=60, env={**os.environ, "TEMP": str(tmp_path)})
    return done, result.read_text(encoding="utf-8-sig").strip() if result.exists() else ""


@pytest.fixture
def app(tmp_path):
    root = tmp_path / "app"
    (root / "runtime" / "old folder").mkdir(parents=True)
    (root / "runtime" / "old folder" / "x.txt").write_text("x")
    (root / "a [1].txt").write_text("old a")
    (root / "gone.txt").write_text("gone")
    (tmp_path / "staging" / "files").mkdir(parents=True)
    return root


def staged(tmp_path, name, text):
    path = tmp_path / "staging" / "files" / name
    path.write_text(text, encoding="utf-8")
    return path


def test_copies_deletes_and_reports(app, tmp_path):
    copies = [(staged(tmp_path, "a", "new a"), app / "a [1].txt"),
              (staged(tmp_path, "b", "new b"), app / "runtime" / "modules" / "héllo.pyc")]
    done, result = run_helper(tmp_path, copies, deletes=[app / "gone.txt", app / "runtime" / "old folder", app / "never.txt"])
    assert result == "ok", done.stderr
    assert (app / "a [1].txt").read_text() == "new a"
    assert (app / "runtime" / "modules" / "héllo.pyc").read_text() == "new b"
    assert sorted(p.name for p in app.rglob("*") if p.is_file()) == ["a [1].txt", "héllo.pyc"]
    assert not (app / "runtime" / "old folder").exists()


def test_failure_restores_everything(app, tmp_path):
    copies = [(staged(tmp_path, "a", "new a"), app / "a [1].txt"), (staged(tmp_path, "b", "b"), app / "added.txt"),
              (tmp_path / "staging" / "files" / "missing", app / "z.txt")]
    script = us._windows_helper_script()
    assert "$attempt -ge 20" in script
    original = us._windows_helper_script
    us._windows_helper_script = lambda: original().replace("$attempt -ge 20", "$attempt -ge 2")
    try:
        done, result = run_helper(tmp_path, copies, deletes=[app / "gone.txt", app / "runtime" / "old folder"])
    finally:
        us._windows_helper_script = original
    assert result.startswith("failed\t"), done.stderr
    assert (app / "a [1].txt").read_text() == "old a" and (app / "gone.txt").read_text() == "gone"
    assert (app / "runtime" / "old folder" / "x.txt").read_text() == "x"
    assert sorted(p.name for p in app.rglob("*") if p.is_file()) == ["a [1].txt", "gone.txt", "x.txt"]


def test_many_small_files_are_quick(app, tmp_path):
    copies = []
    for i in range(400):
        (app / f"f{i}.pyc").write_text("old")
        copies.append((staged(tmp_path, f"f{i}", "new"), app / f"f{i}.pyc"))
    done, result = run_helper(tmp_path, copies)
    assert result == "ok", done.stderr
    assert all((app / f"f{i}.pyc").read_text() == "new" for i in range(400))
