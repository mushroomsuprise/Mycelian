#!/usr/bin/env python3
# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""packaging/linux_packages.py and the scripts in packaging/linux: what goes into the Linux
installers, and what an install or upgrade does to the app folder. nfpm is faked."""

from __future__ import annotations

import hashlib
import importlib.util
import io
import json
import os
import shutil
import subprocess
import tarfile
import types
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "packaging" / "linux"
POSIX_ONLY = pytest.mark.skipif(os.name == "nt", reason="runs shell scripts")


def _load():
    spec = importlib.util.spec_from_file_location(
        "mycelian_linux_packages_test", ROOT / "packaging" / "linux_packages.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


lp = _load()


def put(root: Path, name: str, data: bytes = b"x", mode: int = 0o644) -> Path:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    path.chmod(mode)
    return path


@pytest.fixture(autouse=True)
def x86(monkeypatch):
    monkeypatch.setattr(lp.platform, "machine", lambda: "x86_64")


# --------------------------------------------------------------------------- what is needed


def test_needed_glibc_is_the_newest_any_file_uses(tmp_path):
    put(tmp_path, "a.so", b"\x7fELF..GLIBC_2.17\0GLIBC_2.34\0")
    put(tmp_path, "b/c.so", b"\x7fELF..GLIBC_2.9\0GLIBC_2.28\0")
    put(tmp_path, "notes.txt", b"GLIBC_2.99\0")
    assert lp.needed_glibc(tmp_path) == "2.34"
    assert lp.needed_glibc(tmp_path / "notes.txt") == "2.17"


@pytest.mark.parametrize("name,expected", [("x86_64", "x86_64"), ("AMD64", "x86_64"), ("arm64", "aarch64")])
def test_machine_names(monkeypatch, name, expected):
    monkeypatch.setattr(lp.platform, "machine", lambda: name)
    assert lp.machine() == expected


def test_ubuntu_gets_the_real_sound_library():
    # Plain "libasound2" first makes apt on Ubuntu 24.04 pick liboss4-salsa-asound2.
    assert "libasound2t64 | libasound2" in lp.DEPENDS["deb"]
    assert "libasound2" not in lp.DEPENDS["deb"]


def test_every_package_declares_glibc_and_ships_the_same_files(tmp_path):
    config = lp.package_config(tmp_path, "1.2.3", "2.34")
    assert set(config["overrides"]) == set(lp.FORMATS) == set(lp.DEPENDS)
    for kind in lp.FORMATS:
        assert "2.34" in config["overrides"][kind]["depends"][0]
    targets = {item["dst"]: item.get("file_info", {}).get("mode") for item in config["contents"]}
    assert targets["/opt/mycelian"] is None and targets["/usr/bin/mycelian"] == 0o755
    # Each package runs the set-up after both an install and an upgrade.
    after = str(tmp_path / "after-install.sh")
    assert config["overrides"]["deb"]["scripts"]["postinstall"] == after
    assert config["rpm"]["scripts"]["posttrans"] == after
    assert config["overrides"]["archlinux"]["scripts"]["postinstall"] == after
    assert config["archlinux"]["scripts"]["postupgrade"] == after


# --------------------------------------------------------------------------- nfpm


def _nfpm_archive() -> bytes:
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as tar:
        info = tarfile.TarInfo("nfpm")
        info.size = 4
        tar.addfile(info, io.BytesIO(b"tool"))
    return buffer.getvalue()


def test_nfpm_is_checked_and_downloaded_once(tmp_path, monkeypatch):
    data, asked = _nfpm_archive(), []
    monkeypatch.setattr(lp.urllib.request, "urlopen", lambda url, timeout: asked.append(url) or io.BytesIO(data))
    with pytest.raises(RuntimeError, match="not the expected file"):
        lp.find_nfpm(tmp_path / "tools")
    assert list((tmp_path / "tools").iterdir()) == []
    monkeypatch.setitem(lp.NFPM_SHA256, "x86_64", hashlib.sha256(data).hexdigest())
    program = lp.find_nfpm(tmp_path / "tools")
    assert program.read_bytes() == b"tool" and lp.find_nfpm(tmp_path / "tools") == program
    assert len(asked) == 2 and lp.NFPM_VERSION in asked[0]


def test_nfpm_on_an_unknown_computer(tmp_path, monkeypatch):
    monkeypatch.setattr(lp.platform, "machine", lambda: "riscv64")
    with pytest.raises(RuntimeError, match="riscv64"):
        lp.find_nfpm(tmp_path)


# --------------------------------------------------------------------------- build_packages


@pytest.fixture
def made(tmp_path, monkeypatch):
    """build_packages with a fake nfpm that writes one file per format."""
    output = tmp_path / "Installers"
    output.mkdir()
    put(output, "mycelian_1.0.deb", b"older build")
    calls = []

    def run(cmd, check):
        config = json.loads(Path(cmd[cmd.index("--config") + 1]).read_text(encoding="utf-8"))
        assert all(Path(item["src"]).exists() for item in config["contents"])
        kind = cmd[cmd.index("--packager") + 1]
        calls.append(kind)
        ending = {"deb": "deb", "rpm": "rpm", "archlinux": "pkg.tar.zst"}[kind]
        put(output, f"mycelian_{config['version']}.{ending}", b"new")
        return types.SimpleNamespace(returncode=0)

    monkeypatch.setattr(lp, "find_nfpm", lambda tools: tools / "nfpm")
    monkeypatch.setattr(lp.subprocess, "run", run)

    def stage(payload):
        put(payload, "Mycelian", b"\x7fELF GLIBC_2.34\0", 0o700)
        put(payload, "runtime/lib.so", b"\x7fELF GLIBC_2.31\0", 0o600)
        put(payload, "templates/chat.html")

    def build(version="1.0"):
        return lp.build_packages(ROOT, version, tmp_path / "builds" / "work", output, stage, lambda m: None)

    return types.SimpleNamespace(build=build, output=output, calls=calls, work=tmp_path / "builds" / "work")


def test_one_build_makes_every_installer(made):
    names = [path.name for path in made.build()]
    assert names == [
        "mycelian_1.0.deb", "mycelian_1.0.rpm", "mycelian_1.0.pkg.tar.zst", "mycelian-1.0-linux-x86_64.tar.gz",
    ]
    assert made.calls == list(lp.FORMATS) and not made.work.exists()


def test_portable_archive_has_everything_install_sh_uses(made):
    archive = made.build()[-1]
    with tarfile.open(archive) as tar:
        members = {m.name.split("/", 1)[1]: m for m in tar.getmembers() if "/" in m.name}
        script = tar.extractfile(members["install.sh"]).read().decode()
    assert {"runtime-files", "mycelian.desktop", "mycelian.xml", "mycelian.png", "payload/Mycelian"} <= set(members)
    assert "mycelian_setup() {" in script and "# @common@" not in script
    assert "@glibc@" not in script and "@machine@" not in script and "2.34" in script
    if os.name != "nt":
        assert members["install.sh"].mode == 0o755 and members["payload/Mycelian"].mode == 0o755
        assert members["payload/runtime/lib.so"].mode == 0o644
    assert members["payload/Mycelian"].uid == 0 and members["payload/Mycelian"].uname == ""


def test_failed_or_missing_package_stops_the_build(made, monkeypatch):
    monkeypatch.setattr(lp.subprocess, "run", lambda cmd, check: types.SimpleNamespace(returncode=2))
    with pytest.raises(RuntimeError, match="deb package .exit code 2"):
        made.build()
    monkeypatch.setattr(lp.subprocess, "run", lambda cmd, check: types.SimpleNamespace(returncode=0))
    with pytest.raises(FileNotFoundError, match="deb package was not found"):
        made.build()


def test_scripts_survive_a_windows_checkout(tmp_path):
    put(tmp_path, "common.sh", b"shared\r\n")
    put(tmp_path, "a.sh", b"#!/bin/sh\r\n# @common@\r\necho @x@\r\n")
    assert lp._script(tmp_path, "a.sh", x="1") == "#!/bin/sh\nshared\necho 1\n"


# --------------------------------------------------------------------------- the scripts


@POSIX_ONLY
@pytest.mark.parametrize("name", ["install.sh", "after-install.sh", "after-remove.sh", "mycelian.sh"])
def test_scripts_are_valid_sh(name):
    text = lp._script(SCRIPTS, name, machine="x86_64", glibc="2.34")
    result = subprocess.run(["sh", "-n"], input=text, text=True, capture_output=True, check=False)
    assert result.returncode == 0, result.stderr


@POSIX_ONLY
def test_setup_removes_old_program_files_and_keeps_what_people_changed(tmp_path):
    new = tmp_path / "new"
    put(new, "lib.so")
    put(new, "PyQt6/Qt 6/core.so")
    listed = put(tmp_path, "runtime-files", lp.runtime_files(new).encode())
    app = tmp_path / "my app"
    shutil.copytree(new, app / "runtime")
    put(app, "runtime/old.so")
    put(app, "runtime/PyQt6/gone too.so")
    put(app, "installer_defaults/themes/dark.json", b"default")
    put(app, "installer_defaults/themes/light.json", b"default")
    put(app, "themes/dark.json", b"my colors")
    put(app, "merge_template_configs", b'#!/bin/sh\necho "$@" > "$(dirname "$0")/merged"\n', 0o755)

    subprocess.run(
        ["sh", "-c", f'. "{SCRIPTS / "common.sh"}"; mycelian_setup "$1" "$2"', "sh", str(app), str(listed)],
        check=True,
    )
    assert lp.runtime_files(app / "runtime") == lp.runtime_files(new)
    assert (app / "themes/dark.json").read_bytes() == b"my colors"
    assert (app / "themes/light.json").read_bytes() == b"default"
    assert "--keep-temp" in (app / "merged").read_text()
