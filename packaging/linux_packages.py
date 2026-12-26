#!/usr/bin/env python3
# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Linux installers, all made from one build of the app:

* ``.deb``: Ubuntu, Debian, Linux Mint, Pop!_OS and relatives
* ``.rpm``: Fedora, Nobara, openSUSE and relatives
* ``.pkg.tar.zst``: Arch, CachyOS, EndeavourOS, Manjaro
* ``.tar.gz``: everything else, installed for one user by ``install.sh``. Also for systems
  with a read-only system folder (SteamOS, Bazzite).

The first three install to ``/opt/mycelian`` and are written by nfpm, a single program that
needs none of the distributions' own tools, so any Linux computer can make all of them.

An app built on Linux only starts on systems whose glibc is at least as new as what it links
to. GitHub builds on Ubuntu 22.04 for that reason (build-platforms.yml), and the packages
declare the version, so an older system refuses the install instead of failing to start.

This directory must not contain ``__init__.py`` (see payload.py).
"""

from __future__ import annotations

import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
import tarfile
import urllib.request
from pathlib import Path
from typing import Callable, Dict, List

NFPM_VERSION = "2.49.2"
NFPM_SHA256 = {
    "x86_64": "494554fc9105c0bcea5c5e8e6cb9b4ac155ff5b22f27501c9e9e8d8803ca1c15",
    "arm64": "c8fbda66464c76d0dff238ac6edbca5d818c14b333a10611f7dd9a492b7cefde",
}
FORMATS = ("deb", "rpm", "archlinux")
APP_DIR = "/opt/mycelian"
FILES_LIST = "/usr/share/mycelian/runtime-files"

# Libraries the app takes from the system (bundle_filter.py leaves them out), by the name of
# the package that has them.
DEPENDS: Dict[str, List[str]] = {
    "deb": [
        # The t64 names first: on Ubuntu 24.04 apt would take "libasound2" to mean
        # liboss4-salsa-asound2, which lacks functions the web engine needs.
        "libasound2t64 | libasound2", "libdbus-1-3", "libdrm2", "libegl1", "libexpat1",
        "libfontconfig1", "libfreetype6", "libgbm1", "libgcc-s1", "libgl1",
        "libglib2.0-0t64 | libglib2.0-0", "libgssapi-krb5-2", "libnspr4", "libnss3", "libstdc++6",
        "libudev1", "libwayland-client0", "libwayland-cursor0", "libwayland-egl1", "libx11-6",
        "libx11-xcb1", "libxcb-glx0", "libxcb-randr0", "libxcb-render0", "libxcb-shape0",
        "libxcb-shm0", "libxcb-sync1", "libxcb-xfixes0", "libxcb-xkb1", "libxcb1",
        "libxcomposite1", "libxdamage1", "libxext6", "libxfixes3", "libxkbcommon-x11-0",
        "libxkbcommon0", "libxkbfile1", "libxrandr2", "libxtst6", "libzstd1", "zlib1g",
    ],
    # By library, because Fedora and openSUSE name the packages differently.
    "rpm": [
        f"{library}()(64bit)"
        for library in (
            "libEGL.so.1", "libGL.so.1", "libX11-xcb.so.1", "libX11.so.6", "libXcomposite.so.1",
            "libXdamage.so.1", "libXext.so.6", "libXfixes.so.3", "libXrandr.so.2", "libXtst.so.6",
            "libasound.so.2", "libdbus-1.so.3", "libdrm.so.2", "libexpat.so.1", "libfontconfig.so.1",
            "libfreetype.so.6", "libgbm.so.1", "libgcc_s.so.1", "libglib-2.0.so.0",
            "libgssapi_krb5.so.2", "libgthread-2.0.so.0", "libnspr4.so", "libnss3.so", "libsmime3.so",
            "libstdc++.so.6", "libudev.so.1", "libwayland-client.so.0", "libwayland-cursor.so.0",
            "libwayland-egl.so.1", "libxcb-glx.so.0", "libxcb-randr.so.0", "libxcb-render.so.0",
            "libxcb-shape.so.0", "libxcb-shm.so.0", "libxcb-sync.so.1", "libxcb-xfixes.so.0",
            "libxcb-xkb.so.1", "libxcb.so.1", "libxkbcommon-x11.so.0", "libxkbcommon.so.0",
            "libxkbfile.so.1", "libz.so.1", "libzstd.so.1",
        )
    ]
    # What the install script runs; a minimal openSUSE has none of them.
    + ["coreutils", "findutils", "gawk"],
    "archlinux": [
        "alsa-lib", "dbus", "expat", "fontconfig", "freetype2", "gcc-libs", "glib2", "krb5",
        "libdrm", "libglvnd", "libx11", "libxcb", "libxcomposite", "libxdamage", "libxext",
        "libxfixes", "libxkbcommon", "libxkbcommon-x11", "libxkbfile", "libxrandr", "libxtst",
        "libnotify", "libpulse", "mesa", "nspr", "nss", "systemd-libs", "wayland", "xdg-utils",
        "zlib", "zstd",
    ],
}
# Opening links and folders, desktop notifications, audio volume. pacman has no such list, so
# they are in DEPENDS there.
RECOMMENDS: Dict[str, List[str]] = {
    "deb": ["libnotify-bin", "libpulse0", "xdg-utils"],
    "rpm": ["/usr/bin/notify-send", "libpulse.so.0()(64bit)", "xdg-utils"],
}

_GLIBC = re.compile(rb"GLIBC_2\.(\d+)\0")


def machine() -> str:
    name = platform.machine().lower()
    return {"amd64": "x86_64", "arm64": "aarch64"}.get(name, name)


def needed_glibc(*roots: Path) -> str:
    """Oldest glibc that has every function the built files use."""
    newest = 17
    for root in roots:
        for path in [root] if root.is_file() else sorted(root.rglob("*")):
            if path.is_symlink() or not path.is_file():
                continue
            with open(path, "rb") as handle:
                if handle.read(4) != b"\x7fELF":
                    continue
                handle.seek(0)
                newest = max([newest, *(int(m) for m in _GLIBC.findall(handle.read()))])
    return f"2.{newest}"


def find_nfpm(tools: Path) -> Path:
    """nfpm in the pinned version, downloaded once and checked."""
    arch = {"x86_64": "x86_64", "aarch64": "arm64"}.get(machine())
    if arch is None:
        raise RuntimeError(f"Linux packages can't be made on a {machine()} computer")
    program = tools / f"nfpm-{NFPM_VERSION}"
    if program.is_file():
        return program
    tools.mkdir(parents=True, exist_ok=True)
    url = (
        f"https://github.com/goreleaser/nfpm/releases/download/v{NFPM_VERSION}/"
        f"nfpm_{NFPM_VERSION}_Linux_{arch}.tar.gz"
    )
    archive = tools / "nfpm.tar.gz"
    with urllib.request.urlopen(url, timeout=120) as response, open(archive, "wb") as out:
        shutil.copyfileobj(response, out)
    if hashlib.sha256(archive.read_bytes()).hexdigest() != NFPM_SHA256[arch]:
        archive.unlink()
        raise RuntimeError(f"The downloaded nfpm {NFPM_VERSION} is not the expected file")
    partial = tools / "nfpm.partial"
    with tarfile.open(archive) as tar, tar.extractfile("nfpm") as source, open(partial, "wb") as out:
        shutil.copyfileobj(source, out)
    partial.chmod(0o755)
    os.replace(partial, program)
    archive.unlink()
    return program


def _script(folder: Path, name: str, **values: str) -> str:
    """A script from packaging/linux with its shared part and values filled in."""
    # A Windows checkout may have CRLF, which no Linux shell accepts.
    text = (folder / name).read_text(encoding="utf-8").replace("\r\n", "\n")
    if "# @common@" in text:
        common = (folder / "common.sh").read_text(encoding="utf-8").replace("\r\n", "\n")
        text = text.replace("# @common@\n", common, 1)
    for key, value in values.items():
        text = text.replace(f"@{key}@", value)
    return text


def _write(path: Path, text: str, mode: int = 0o644) -> Path:
    path.write_text(text, encoding="utf-8", newline="\n")
    path.chmod(mode)
    return path


def runtime_files(runtime: Path) -> str:
    """What ``find . ! -type d | LC_ALL=C sort`` prints there: the scripts compare the two."""
    names = [
        f"./{path.relative_to(runtime).as_posix()}"
        for path in runtime.rglob("*")
        if path.is_symlink() or not path.is_dir()
    ]
    return "".join(f"{name}\n" for name in sorted(names, key=os.fsencode))


def _icon(source: Path, dest: Path) -> Path:
    from PIL import Image

    with Image.open(source) as image:
        image.convert("RGBA").resize((256, 256), Image.LANCZOS).save(dest)
    dest.chmod(0o644)
    return dest


def package_config(work: Path, version: str, glibc: str) -> dict:
    """nfpm's settings. Paths are the files ``build_packages`` put in ``work``."""

    def file(name: str, dest: str, mode: int) -> dict:
        return {"src": str(work / name), "dst": dest, "file_info": {"mode": mode}}

    after = str(work / "after-install.sh")
    return {
        "name": "mycelian",
        "arch": {"x86_64": "amd64", "aarch64": "arm64"}[machine()],
        "platform": "linux",
        "version": version,
        "release": "1",
        "section": "video",
        "priority": "optional",
        "maintainer": "mushroomsuprise",
        "description": "Custom alert and browser source tool for Twitch streamers",
        "homepage": "https://github.com/mushroomsuprise/Mycelian",
        "license": "MIT",
        "contents": [
            {"src": str(work / "payload"), "dst": APP_DIR, "type": "tree"},
            file("runtime-files", FILES_LIST, 0o644),
            file("mycelian.sh", "/usr/bin/mycelian", 0o755),
            file("mycelian.desktop", "/usr/share/applications/mycelian.desktop", 0o644),
            file("mycelian.xml", "/usr/share/mime/packages/mycelian.xml", 0o644),
            file("mycelian.png", "/usr/share/icons/hicolor/256x256/apps/mycelian.png", 0o644),
        ],
        "scripts": {"postremove": str(work / "after-remove.sh")},
        "overrides": {
            "deb": {
                "depends": [f"libc6 (>= {glibc})", *DEPENDS["deb"]],
                "recommends": RECOMMENDS["deb"],
                "scripts": {"postinstall": after},
            },
            "rpm": {
                "depends": [f"libc.so.6(GLIBC_{glibc})(64bit)", *DEPENDS["rpm"]],
                "recommends": RECOMMENDS["rpm"],
            },
            "archlinux": {
                "depends": [f"glibc>={glibc}", *DEPENDS["archlinux"]],
                "scripts": {"postinstall": after},
            },
        },
        "deb": {"compression": "zstd"},
        # After rpm has removed the old version's files, which is later than postinstall.
        "rpm": {"compression": "zstd", "scripts": {"posttrans": after}},
        "archlinux": {"scripts": {"postupgrade": after}},
    }


def _portable(work: Path, version: str, output: Path) -> Path:
    """One folder with the app and install.sh."""
    name = f"mycelian-{version}-linux-{machine()}"
    archive = output / f"{name}.tar.gz"

    def as_root(info: tarfile.TarInfo) -> tarfile.TarInfo:
        info.uid = info.gid = 0
        info.uname = info.gname = ""
        return info

    with tarfile.open(archive, "w:gz", compresslevel=6) as tar:
        for part in (
            "install.sh", "payload", "runtime-files", "mycelian.desktop", "mycelian.xml", "mycelian.png",
        ):
            tar.add(work / part, f"{name}/{part}", filter=as_root)
    return archive


def build_packages(
    project: Path, version: str, work: Path, output: Path, stage: Callable[[Path], None],
    say: Callable[[str], None],
) -> List[Path]:
    """Make every Linux installer. ``stage(folder)`` puts the installed files in ``folder``."""
    nfpm = find_nfpm(work.parent / "tools")
    if work.exists():
        shutil.rmtree(work)
    payload = work / "payload"
    payload.mkdir(parents=True)
    stage(payload)
    for path in payload.rglob("*"):
        if not path.is_symlink():  # whatever the build computer's umask was
            path.chmod(0o755 if path.is_dir() or path.stat().st_mode & 0o100 else 0o644)

    glibc = needed_glibc(payload)
    say(f"Works on Linux with glibc {glibc} or later")
    source = project / "packaging" / "linux"
    _write(work / "runtime-files", runtime_files(payload / "runtime"))
    for name in ("after-install.sh", "after-remove.sh", "mycelian.sh"):
        _write(work / name, _script(source, name), 0o755)
    _write(work / "install.sh", _script(source, "install.sh", machine=machine(), glibc=glibc), 0o755)
    for name in ("mycelian.desktop", "mycelian.xml"):
        _write(work / name, _script(source, name))
    _icon(project / "assets" / "default_assets" / "icons" / "Mycelian.ico", work / "mycelian.png")

    # JSON is YAML too.
    config = _write(work / "nfpm.yaml", json.dumps(package_config(work, version, glibc), indent=2))
    made = []
    for kind in FORMATS:
        say(f"Making the {kind} package")
        before = {p: p.stat().st_mtime_ns for p in output.iterdir()}
        result = subprocess.run(
            [str(nfpm), "package", "--config", str(config), "--packager", kind, "--target", str(output)],
            check=False,
        )
        if result.returncode != 0:
            raise RuntimeError(f"nfpm could not make the {kind} package (exit code {result.returncode})")
        new = [p for p in output.iterdir() if before.get(p) != p.stat().st_mtime_ns]
        if len(new) != 1:
            raise FileNotFoundError(f"nfpm finished but the {kind} package was not found in {output}")
        made += new
    say("Making the .tar.gz for every other distribution")
    made.append(_portable(work, version, output))
    shutil.rmtree(work)
    return made
