#!/usr/bin/env python3
# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""
Improved PyInstaller build script for Mycelian
Balances size optimization with proper NiceGUI and web engine support.

    python build.py            # Windows, macOS and Linux, from any of them
    python build.py --local    # only the OS this computer runs

PyInstaller only builds for the OS it runs on, so the first form builds on GitHub's
machines and brings the results back (packaging/all_platforms.py). Either way the
installers land in Installers/ (kept out of git) and the updater's files in packaged/.
The first form also fills in a release draft on GitHub from RELEASE_NOTES.md and the
installers (packaging/draft_release.py). Publishing it stays manual.
"""

import argparse
import hashlib
import json
import os
import platform
import plistlib
import re
import shutil
import subprocess
import sys
import sysconfig
import time
from datetime import datetime
from pathlib import Path


class BuildProgress:
    """Simple progress tracking for the build process"""

    def __init__(self, total_steps=5):
        self.current_step = 0
        self.total_steps = total_steps
        self.start_time = time.time()

    def next_step(self, message):
        """Move to next step and display progress"""
        self.current_step += 1
        elapsed = time.time() - self.start_time
        print(f"\n[{self.current_step}/{self.total_steps}] {message}")

    def update(self, message):
        """Update current step message"""
        print(f"  → {message}")

    def success(self, message="✓ Complete"):
        """Mark current step as successful"""
        print(f"  {message}")

    def error(self, message):
        """Display error message"""
        print(f"  ✗ ERROR: {message}")

    def summary(self):
        """Display build summary"""
        elapsed = time.time() - self.start_time
        print(f"\n{'='*50}")
        print(f"BUILD COMPLETE - {elapsed:.1f}s")
        print(f"{'='*50}")


# Global progress tracker
progress = BuildProgress(total_steps=7)


def get_project_root():
    """Get the project root directory"""
    return Path(__file__).parent


def detect_os():
    """Detect the current operating system"""
    system = platform.system().lower()
    if system == "windows":
        return "windows"
    elif system == "linux":
        return "linux"
    elif system == "darwin":
        return "macos"
    else:
        raise ValueError(
            f"Unsupported operating system: {system}. Only Windows, Linux, and macOS are supported."
        )


def get_os_specific_icon_path(os_name):
    """Get the appropriate icon path for the current OS"""
    from pathlib import Path

    project_root = get_project_root()
    icon_paths = {
        "windows": "assets/default_assets/icons/Mycelian.ico",
        "linux": None,  # No specific icon for Linux, will use default
        "macos": None,  # No specific icon for macOS, will use default
    }

    icon_path = icon_paths.get(os_name)
    if icon_path and Path(project_root / icon_path).exists():
        return icon_path
    else:
        return None


# ============================================================================
# EASY EDIT SECTION - Modify these values as needed
# ============================================================================

# Version and Build Date - Update these for new releases
VERSION = "1.14.8"
BUILD_DATE = "December 22nd 2026"
BUILD_NUMBER = "dev"

# Stream Deck plugin version (manifest.json "Version"; Elgato semver, e.g. 0.2.2.0)
STREAMDECK_PLUGIN_VERSION = "1.2.0.0"

# Template settings this release resets for EVERYONE, replacing what users have set.
# Normally an update keeps each user's values. Use the "id" from
# templates/template_configs/<template>.json. Two forms per template:
#
#   FORCE_TEMPLATE_SETTINGS = {
#       "chat": {"BGOpacity": 0.5, "BGColor": "#101010"},   # set these values
#       "hype_cup": ["CupStyle"],                           # use the value in the JSON file
#   }
#
# The build checks the names and values, writes the new values into the template JSON (so
# new installs get them too) and records them in packaging/forced_settings.json, which ships
# with the app. Each user gets each entry once, even if they skip versions; what they change
# afterwards is kept. This list is emptied after a successful build.
# Commit the template JSON and packaging/forced_settings.json with the release.
FORCE_TEMPLATE_SETTINGS = {}

# Version file path (set to None if no version file, or provide path like 'version.txt')
VERSION_FILE = None

# ============================================================================
# OS DETECTION AND BUILD CONFIGURATION
# ============================================================================

# Detect current OS
CURRENT_OS = detect_os()
progress.update(f"Target OS: {CURRENT_OS}")

# Set output directory to 'builds' folder in project root
OUTPUT_PATH = "builds"

# Windows app layout (--layout overrides):
#   "onefile": one Mycelian.exe that unpacks ~1,600 files to %TEMP% on every launch.
#   "folder":  Mycelian.exe plus a runtime\ folder next to it (PyInstaller onedir with
#              contents_directory="runtime"). Nothing is unpacked at launch, there is one
#              process instead of two, and the updater downloads only changed files.
# Ship one release with the parallel updater downloads before switching to "folder", so
# most installs fetch the ~1,600 runtime files in parallel when they move over.
# Linux always uses the folder layout: with Qt's web engine inside, one file is too big for
# GitHub, and every update would download all of it again.
WINDOWS_LAYOUT_DEFAULT = "folder"
WINDOWS_RUNTIME_DIR = "runtime"
WINDOWS_LAYOUT = WINDOWS_LAYOUT_DEFAULT


def folder_layout(os_name=None) -> bool:
    """True when this build ships the app + a runtime folder instead of one file."""
    os_name = os_name or CURRENT_OS
    return os_name == "linux" or (os_name == "windows" and WINDOWS_LAYOUT == "folder")

# Get OS-specific icon path
ICON_PATH = get_os_specific_icon_path(CURRENT_OS)

# ============================================================================


def ensure_dependencies():
    """Ensure PyInstaller is available via the uv dev group (not pip)."""
    try:
        import PyInstaller

        progress.update(f"PyInstaller v{PyInstaller.__version__} ready")
        return
    except ImportError:
        pass

    progress.update("Installing PyInstaller via uv (dev group)...")
    uv = shutil.which("uv")
    if uv is None:
        raise RuntimeError(
            "PyInstaller is not installed and 'uv' was not found. "
            "Install dependencies with: uv sync"
        )

    subprocess.run([uv, "sync", "--group", "dev"], check=True)
    import importlib

    importlib.invalidate_caches()
    import PyInstaller

    progress.update(f"PyInstaller v{PyInstaller.__version__} ready")


def deploy_streamdeck_plugin_to_sd_plugin(project_root: Path) -> Path:
    """
    Copy the built Stream Deck plugin into ``sd_plugin/`` for Mycelian.iss.

    Overwrites matching files and leaves any extra bundled assets (e.g. legacy
    action icons) that are not present in the TypeScript build output.
    """
    src = (
        project_root
        / "streamdeck-plugin"
        / "mycelian"
        / "com.mushroomsuprise.mycelian.sdPlugin"
    )
    dest = project_root / "sd_plugin" / "com.mushroomsuprise.mycelian.sdPlugin"
    if not src.is_dir():
        raise FileNotFoundError(f"Stream Deck build output missing: {src}")
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(src, dest, dirs_exist_ok=True)
    return dest


def update_streamdeck_plugin_manifest_version(project_root: Path) -> bool:
    """
    Write ``STREAMDECK_PLUGIN_VERSION`` into the plugin ``manifest.json`` before
    rollup/deploy so ``sd_plugin/`` and the installer bundle the new version.
    """
    import json

    manifest_path = (
        project_root
        / "streamdeck-plugin"
        / "mycelian"
        / "com.mushroomsuprise.mycelian.sdPlugin"
        / "manifest.json"
    )
    if not manifest_path.is_file():
        progress.update("Stream Deck manifest.json not found; skipping version stamp")
        return True

    version = str(STREAMDECK_PLUGIN_VERSION).strip()
    if not version:
        progress.error("STREAMDECK_PLUGIN_VERSION is empty")
        return False

    try:
        with open(manifest_path, "r", encoding="utf-8") as f:
            data = json.load(f)
        data["Version"] = version
        with open(manifest_path, "w", encoding="utf-8", newline="\n") as f:
            json.dump(data, f, indent="\t", ensure_ascii=False)
            f.write("\n")
    except (OSError, json.JSONDecodeError, TypeError) as e:
        progress.error(f"Could not update Stream Deck manifest version: {e}")
        return False

    progress.update(f"Stream Deck plugin version set to {version}")
    return True


def rollup_native_package_name() -> str | None:
    """
    Optional ``@rollup/rollup-*`` package that matches this OS, CPU, and libc.

    Rollup 4 loads its native parser from a platform optional dependency. A
    ``node_modules`` tree installed on another OS will not contain it.
    """
    machine = platform.machine().lower()
    arch_by_machine = {
        "x86_64": "x64",
        "amd64": "x64",
        "aarch64": "arm64",
        "arm64": "arm64",
        "armv7l": "arm",
        "armv6l": "arm",
        "ppc64le": "ppc64",
        "s390x": "s390x",
        "riscv64": "riscv64",
        "loongarch64": "loong64",
        "i686": "ia32",
        "i386": "ia32",
        "x86": "ia32",
    }
    arch = arch_by_machine.get(machine)
    if arch is None:
        return None

    if CURRENT_OS == "macos":
        if arch in ("arm64", "x64"):
            return f"@rollup/rollup-darwin-{arch}"
        return None

    if CURRENT_OS == "windows":
        if arch not in ("x64", "arm64", "ia32"):
            return None
        return f"@rollup/rollup-win32-{arch}-msvc"

    if CURRENT_OS != "linux":
        return None

    libc_name, _libc_version = platform.libc_ver()
    musl = "musl" in libc_name.lower()
    if arch == "arm":
        abi = "musleabihf" if musl else "gnueabihf"
        return f"@rollup/rollup-linux-arm-{abi}"
    # These Rollup builds are published for glibc only.
    if arch in ("ppc64", "s390x", "loong64"):
        return f"@rollup/rollup-linux-{arch}-gnu"
    libc = "musl" if musl else "gnu"
    return f"@rollup/rollup-linux-{arch}-{libc}"


def ensure_rollup_native_package(plugin_dir: Path, npm_cmd: str) -> bool:
    """
    Install Rollup's platform package when a vendored ``node_modules`` lacks it.

    Uses ``--no-save`` and ``--no-package-lock`` so package.json and the lockfile
    stay unchanged. The version matches the already installed ``rollup`` package.
    """
    package_name = rollup_native_package_name()
    if package_name is None:
        progress.update(
            "Could not determine Rollup native package for this platform; continuing"
        )
        return True

    native_dir = plugin_dir / "node_modules" / "@rollup" / package_name.split("/")[-1]
    if native_dir.is_dir():
        return True

    rollup_pkg = plugin_dir / "node_modules" / "rollup" / "package.json"
    if not rollup_pkg.is_file():
        progress.error("Rollup is not installed; cannot add the native package")
        return False

    try:
        with open(rollup_pkg, "r", encoding="utf-8") as f:
            rollup_meta = json.load(f)
        version = str(rollup_meta.get("version") or "").strip()
    except (OSError, json.JSONDecodeError, TypeError) as e:
        progress.error(f"Could not read Rollup version: {e}")
        return False

    if not version:
        progress.error("Installed Rollup package has no version")
        return False

    spec = f"{package_name}@{version}"
    progress.update(f"Installing Rollup native package {spec}...")
    install = subprocess.run(
        [npm_cmd, "install", "--no-save", "--no-package-lock", spec],
        cwd=plugin_dir,
        capture_output=True,
        text=True,
    )
    if install.returncode != 0 or not native_dir.is_dir():
        progress.error(f"Failed to install {spec}")
        detail = (install.stderr or install.stdout or "").strip()
        if detail:
            progress.update(detail)
        return False
    return True


def build_streamdeck_plugin(project_root: Path) -> bool:
    """
    Build the Stream Deck plugin and stage it under ``sd_plugin/`` for the
    Inno Setup installer (``Mycelian.iss`` → ``Source: "sd_plugin\\*"``).
    """
    plugin_dir = project_root / "streamdeck-plugin" / "mycelian"
    if not plugin_dir.is_dir():
        progress.update("Stream Deck plugin source not found; skipping")
        return True

    package_json = plugin_dir / "package.json"
    if not package_json.exists():
        progress.update("Stream Deck plugin package.json missing; skipping")
        return True

    if not update_streamdeck_plugin_manifest_version(project_root):
        return False

    npm_cmd = "npm.cmd" if CURRENT_OS == "windows" else "npm"
    try:
        subprocess.run(
            [npm_cmd, "--version"],
            cwd=plugin_dir,
            capture_output=True,
            check=True,
        )
    except (FileNotFoundError, subprocess.CalledProcessError):
        progress.error("npm is required to build the Stream Deck plugin")
        return False

    if not (plugin_dir / "node_modules").is_dir():
        progress.update("Installing Stream Deck plugin npm dependencies...")
        install = subprocess.run(
            [npm_cmd, "ci"],
            cwd=plugin_dir,
            capture_output=True,
            text=True,
        )
        if install.returncode != 0:
            progress.update("npm ci failed; trying npm install...")
            install = subprocess.run(
                [npm_cmd, "install"],
                cwd=plugin_dir,
                capture_output=True,
                text=True,
            )
            if install.returncode != 0:
                progress.error("Failed to install Stream Deck plugin dependencies")
                if install.stderr:
                    progress.update(install.stderr.strip())
                return False

    if not ensure_rollup_native_package(plugin_dir, npm_cmd):
        return False

    deploy_script = (
        "build:deploy:win" if CURRENT_OS == "windows" else "build:deploy"
    )
    progress.update(f"Running npm run {deploy_script}...")
    result = subprocess.run(
        [npm_cmd, "run", deploy_script],
        cwd=plugin_dir,
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        progress.update(
            f"npm run {deploy_script} failed; falling back to build + deploy"
        )
        build = subprocess.run(
            [npm_cmd, "run", "build"],
            cwd=plugin_dir,
            capture_output=True,
            text=True,
        )
        if build.returncode != 0:
            progress.error("Stream Deck plugin build failed")
            if build.stderr:
                progress.update(build.stderr.strip())
            return False
        try:
            dest = deploy_streamdeck_plugin_to_sd_plugin(project_root)
        except FileNotFoundError as e:
            progress.error(str(e))
            return False
    else:
        dest = project_root / "sd_plugin" / "com.mushroomsuprise.mycelian.sdPlugin"

    if not dest.is_dir():
        progress.error(f"Stream Deck plugin staging folder missing: {dest}")
        return False

    progress.update(f"Staged Stream Deck plugin for installer: {dest}")
    return True


def clean_build():
    """Clean previous build artifacts"""
    project_root = get_project_root()

    # Remove build directories with more aggressive cleanup
    for dir_name in ["build", "dist", "__pycache__"]:
        dir_path = project_root / dir_name
        if dir_path.exists():
            try:
                shutil.rmtree(dir_path, ignore_errors=True)
                progress.update(f"Cleaned {dir_path.name}")
            except Exception as e:
                progress.update(f"Could not remove {dir_path.name}")

    # Remove spec files
    spec_count = 0
    for spec_file in project_root.glob("*.spec"):
        try:
            spec_file.unlink()
            spec_count += 1
        except Exception:
            pass

    # Remove runtime hook files
    hook_count = 0
    for hook_file in project_root.glob("pyi_rth_*.py"):
        try:
            hook_file.unlink()
            hook_count += 1
        except Exception:
            pass

    if spec_count > 0 or hook_count > 0:
        progress.update(f"Removed {spec_count} spec files, {hook_count} hook files")


def get_hidden_imports(current_os):
    """Get list of hidden imports that PyInstaller might miss, filtered by OS"""
    hidden_imports = []

    # ============================================================================
    # CROSS-PLATFORM IMPORTS (work on all supported OSes)
    # ============================================================================

    # Core NiceGUI (essential only)
    hidden_imports.extend(
        [
            "nicegui",
            "nicegui.run",
            "nicegui.ui",
            "nicegui.app",
            "nicegui.events",
            "nicegui.native",
            "nicegui.functions",
            "nicegui.storage",
            "nicegui.version",
            "nicegui.binding",
            "nicegui.client",
            "nicegui.context",
            "nicegui.helpers",
            "nicegui.json",
            "nicegui.language",
            "nicegui.logging",
            "nicegui.observables",
            "nicegui.page",
            "nicegui.server",
            "nicegui.slot",
            "nicegui.timer",
            "nicegui.favicon",
            "nicegui.error",
            "nicegui.nicegui",
            # NiceGUI 3.x core modules (replace removed globals/tailwind/lifecycle)
            "nicegui.core",
            "nicegui.event",
            "nicegui.dataclasses",
            "nicegui.defaults",
            "nicegui.middlewares",
            "nicegui.dependencies",
            "nicegui.background_tasks",
            "nicegui.optional_features",
            "nicegui.air",
        ]
    )

    # Essential NiceGUI elements only
    hidden_imports.extend(
        [
            "nicegui.elements",
            "nicegui.elements.button",
            "nicegui.elements.card",
            "nicegui.elements.input",
            "nicegui.elements.label",
            "nicegui.elements.select",
            "nicegui.elements.checkbox",
            "nicegui.elements.radio",
            "nicegui.elements.slider",
            "nicegui.elements.switch",
            "nicegui.elements.textarea",
            "nicegui.elements.number",
            "nicegui.elements.html",
            "nicegui.elements.markdown",
            "nicegui.elements.image",
            "nicegui.elements.icon",
            "nicegui.elements.avatar",
            "nicegui.elements.link",
            # NiceGUI 3.x merged tab/menu/progress/notify into single modules.
            "nicegui.elements.tabs",
            "nicegui.elements.tree",
            "nicegui.elements.table",
            "nicegui.elements.separator",
            "nicegui.elements.space",
            "nicegui.elements.spinner",
            "nicegui.elements.menu",
            "nicegui.elements.context_menu",
            "nicegui.elements.tooltip",
            "nicegui.elements.notification",
            "nicegui.elements.dialog",
            "nicegui.elements.knob",
            "nicegui.elements.joystick",
            "nicegui.elements.progress",
            "nicegui.elements.keyboard",
            "nicegui.elements.json_editor",
            "nicegui.elements.code",
            "nicegui.elements.log",
            "nicegui.elements.timer",
        ]
    )

    # CRITICAL: NiceGUI infrastructure
    hidden_imports.extend(
        [
            "nicegui.elements.mixins",
            "nicegui.elements.mixins.color_elements",
            "nicegui.elements.mixins.content_element",
            "nicegui.elements.mixins.disableable_element",
            "nicegui.elements.mixins.source_element",
            "nicegui.elements.mixins.text_element",
            "nicegui.elements.mixins.validation_element",
            "nicegui.elements.mixins.value_element",
            "nicegui.staticfiles",
            "nicegui.element",
            "nicegui.element_filter",
            "nicegui.outbox",
            "nicegui.ui_run",
            "nicegui.ui_run_with",
        ]
    )

    # Docutils (required by NiceGUI)
    hidden_imports.extend(
        [
            "docutils",
            "docutils.core",
            "docutils.frontend",
            "docutils.io",
            "docutils.nodes",
            "docutils.parsers",
            "docutils.parsers.rst",
            "docutils.transforms",
            "docutils.utils",
            "docutils.writers",
            "docutils.writers.html4css1",
        ]
    )

    # TwitchAPI dependencies
    hidden_imports.extend(
        [
            "twitchAPI",
            "twitchAPI.twitch",
            "twitchAPI.oauth",
            "twitchAPI.helper",
            "twitchAPI.eventsub",
            "twitchAPI.eventsub.websocket",
            "twitchAPI.object.eventsub",
            "twitchAPI.type",
        ]
    )

    # Flask and SocketIO (CRITICAL for web engine)
    hidden_imports.extend(
        [
            "flask",
            "flask_socketio",
            "socketio",
            "engineio",
            "python_socketio",
            "python_engineio",
            "werkzeug",
            "werkzeug.serving",
            "werkzeug.middleware.proxy_fix",
            "werkzeug.routing",
            "werkzeug.exceptions",
            "werkzeug.wrappers",
        ]
    )

    # EngineIO and SocketIO async drivers
    hidden_imports.extend(
        [
            "engineio.async_drivers",
            "engineio.async_drivers.threading",
            "engineio.async_drivers.gevent",
            "socketio.async_handlers",
            "socketio.async_namespace",
            "socketio.server",
            "socketio.client",
            "socketio.namespace",
            "socketio.base_manager",
            "socketio.pubsub_manager",
            "engineio.server",
            "engineio.socket",
            "engineio.packet",
            "engineio.payload",
            "engineio.client",
        ]
    )

    # Networking and async libraries (SocketIO async_mode is gevent)
    hidden_imports.extend(
        [
            "gevent",
            "gevent.socket",
            "gevent.threading",
            "gevent.pywsgi",
        ]
    )

    # NiceGUI 3.x lazy-loads elements via ui.__getattr__; collect all submodules for frozen builds.
    try:
        from PyInstaller.utils.hooks import collect_submodules

        hidden_imports.extend(collect_submodules("nicegui"))
    except ImportError:
        pass

    # DNS resolution (dnspython dynamically imports submodules)
    try:
        from PyInstaller.utils.hooks import collect_submodules

        hidden_imports.extend(collect_submodules("dns"))
    except ImportError:
        hidden_imports.extend(
            [
                "dns",
                "dns.asyncbackend",
                "dns.asyncquery",
                "dns.asyncresolver",
                "dns.btree",
                "dns.btreezone",
                "dns.e164",
                "dns.namedict",
                "dns.tsigkeyring",
                "dns.versioned",
                "dns.dnssec",
            ]
        )

    # HTTP and networking
    hidden_imports.extend(
        [
            "aiohttp",
            "aiohttp.client",
            "aiohttp.web",
            "aiohttp.connector",
            "aiohttp.client_exceptions",
            "aiohttp.client_reqrep",
            "aiohttp.helpers",
            "aiohttp.http",
            "requests",
            "urllib3",
            "urllib3.exceptions",
            "urllib3.response",
            "urllib3.util",
            "urllib3.util.retry",
            "websockets",
            # Archipelago feed: sync client with permessage-deflate (imported inside a function).
            "websockets.sync.client",
            "websockets.extensions.permessage_deflate",
            "websocket",
            "websocket_client",
            "ssl",
            "certifi",
        ]
    )

    # Database drivers
    hidden_imports.extend(
        [
            "sqlite3",
            "firebase_admin",
            "firebase_admin.db",
            "firebase_admin.credentials",
            "google.auth",
            "google.auth.transport",
            "google.auth.transport.requests",
            "pymongo",
            "bson",
        ]
    )

    # Audio and multimedia (edge_tts: optional neural voices for alert TTS)
    hidden_imports.extend(
        [
            "obsws_python",
            "edge_tts",
        ]
    )

    # PSN API
    hidden_imports.extend(
        [
            "psnawp",
            "psnawp_api",
        ]
    )

    # Crypto and security
    hidden_imports.extend(
        [
            "cryptography",
            "cryptography.fernet",
            "cryptography.hazmat",
            "cryptography.hazmat.primitives",
            "cryptography.hazmat.backends",
        ]
    )

    # Utilities
    hidden_imports.extend(
        [
            "pyperclip",
            "psutil",
            "packaging",
            "dataclasses",
        ]
    )

    # Threading and multiprocessing
    hidden_imports.extend(
        [
            "multiprocessing",
            "multiprocessing.shared_memory",
            "threading",
            "asyncio",
            "concurrent.futures",
        ]
    )

    # Standard library modules
    hidden_imports.extend(
        [
            "json",
            "pathlib",
            "logging",
            "logging.handlers",
            "signal",
            "time",
            "datetime",
            "uuid",
            "webbrowser",
            "http.server",
            "socketserver",
            "urllib.parse",
            "typing",
            "enum",
            "copy",
            "glob",
            "os",
            "sys",
        ]
    )

    # Encoding modules (CRITICAL for Windows emoji support)
    if current_os == "windows":
        hidden_imports.extend(
            [
                "encodings",
                "encodings.utf_8",
                "encodings.cp1252",
                "codecs",
            ]
        )

    # ============================================================================
    # PLATFORM-SPECIFIC IMPORTS
    # ============================================================================

    if current_os == "windows":
        # Windows-specific audio control
        hidden_imports.extend(
            [
                "pycaw",
                "pycaw.pycaw",
                "pycaw.constants",
                "pycaw.utils",
                # Now playing from other players; imported when the user turns it on. The hook that
                # winrt-runtime ships adds the namespaces' data files.
                "winrt.runtime",
                "winrt.windows.media.control",
                "winrt.windows.storage.streams",
                "comtypes",
                "comtypes.automation",
                "comtypes.client",
                "comtypes.server",
                "comtypes.typeinfo",
                "comtypes.connectionpoints",
                "comtypes.persist",
                "comtypes.shell",
                "comtypes.messageloop",
            ]
        )

    elif current_os == "linux":
        # Linux-specific audio control
        hidden_imports.extend(
            [
                "pulsectl",
                "pulsectl_asyncio",
                # Now playing from other players (MPRIS); imported when the user turns it on.
                "jeepney",
                "jeepney.io.blocking",
            ]
        )

    elif current_os == "macos":
        # macOS-specific imports (none currently)
        pass

    # System tray. pystray picks its backend at import time by probing the desktop,
    # so PyInstaller cannot see which submodule is used and every candidate for this
    # platform has to be named explicitly.
    hidden_imports.extend(
        ["pystray", "pystray._base", "pystray._info", "pystray._util", "pystray._dummy"]
    )
    if current_os == "windows":
        hidden_imports.extend(["pystray._win32", "pystray._util.win32"])
    elif current_os == "macos":
        hidden_imports.append("pystray._darwin")
    elif current_os == "linux":
        hidden_imports.extend(
            [
                "pystray._appindicator",
                "pystray._gtk",
                "pystray._xorg",
                "pystray._util.gtk",
                "pystray._util.notify_dbus",
                "gi",
                "gi.repository",
            ]
        )

    # ============================================================================
    # MYCELIAN MODULE IMPORTS (all platforms)
    # ============================================================================

    hidden_imports.extend(
        [
            "modules.alertutils",
            "modules.alert_processor",
            "modules.database_manager",
            "modules.database_init",
            "modules.dataobjects",
            "modules.mainuiwindow",
            "modules.psnapi",
            "modules.psn_service",
            "modules.steamapi",
            "modules.steam_service",
            "modules.steam_data",
            "modules.spotify",
            "modules.template_config_parser",
            "modules.twitch",
            "modules.web_engine",
            "modules.encryption_utils",
            "modules.config_manager",
            "modules.api_credentials_manager",
            "modules.status_manager",
            "modules.updater",
            "modules.update_sync",
            # Imported only when an update window opens.
            "modules.uiwindows.update_dialog",
            "modules.uiwindows.update_dialog_styles",
            "merge_template_configs",
            "modules.uiwindows.activity_feed",
            "modules.uiwindows.alertsettings",
            "modules.uiwindows.customsources",
            "modules.uiwindows.settings",
            "modules.uiwindows.sourcecontrols",
            "modules.alerts_parser",
            "modules.autostart",
            "modules.system_notify",
            "modules.tray_controller",
            # Spawn target for the tray child; nothing imports it at module scope.
            "modules.tray_process",
            # Footer reads copy progress without importing customsources.
            "modules.template_copy_progress",
        ]
    )

    # Cross-platform input control
    hidden_imports.extend(
        [
            "pynput",
            "pynput.keyboard",
            "pynput.mouse",
        ]
    )
    if current_os == "linux":
        # PyInstaller finds these by importing pynput, which fails on a build machine
        # without a screen: hotkeys would be missing from the app without any error.
        hidden_imports.extend(
            [
                "pynput._util.uinput",
                "pynput._util.xorg",
                "pynput._util.xorg_keysyms",
                "pynput.keyboard._base",
                "pynput.keyboard._uinput",
                "pynput.keyboard._xorg",
                "pynput.mouse._base",
                "pynput.mouse._dummy",
                "pynput.mouse._xorg",
            ]
        )

    return list(dict.fromkeys(hidden_imports))


def get_data_files():
    """Get list of data files to include"""
    import nicegui

    data_files = []

    # Include COMPREHENSIVE NiceGUI files (required for UI to work)
    nicegui_path = os.path.dirname(nicegui.__file__)

    # Include NiceGUI static files (CSS, JS, fonts, UnoCSS utilities, Quasar, etc.)
    nicegui_static = os.path.join(nicegui_path, "static")
    if os.path.exists(nicegui_static):
        data_files.append((nicegui_static, "nicegui/static"))

    # Include NiceGUI templates
    nicegui_templates = os.path.join(nicegui_path, "templates")
    if os.path.exists(nicegui_templates):
        data_files.append((nicegui_templates, "nicegui/templates"))

    # CRITICAL: Include NiceGUI elements directory (contains JS files for select, input, etc.)
    nicegui_elements = os.path.join(nicegui_path, "elements")
    if os.path.exists(nicegui_elements):
        data_files.append((nicegui_elements, "nicegui/elements"))

    # CRITICAL: Include NiceGUI functions directory
    nicegui_functions = os.path.join(nicegui_path, "functions")
    if os.path.exists(nicegui_functions):
        data_files.append((nicegui_functions, "nicegui/functions"))

    # Include NiceGUI app directory
    nicegui_app = os.path.join(nicegui_path, "app")
    if os.path.exists(nicegui_app):
        data_files.append((nicegui_app, "nicegui/app"))

    # Include NiceGUI native directory
    nicegui_native = os.path.join(nicegui_path, "native")
    if os.path.exists(nicegui_native):
        data_files.append((nicegui_native, "nicegui/native"))

    # # CRITICAL: Include project templates (needed for web engine)
    # project_root = get_project_root()
    # project_templates = project_root / 'templates'
    # if project_templates.exists():
    #     data_files.append((str(project_templates), 'templates'))
    #     print(f"Including project templates: {project_templates}")

    # # CRITICAL: Include project static assets (needed for web engine)
    # project_static = project_root / 'static'
    # if project_static.exists():
    #     data_files.append((str(project_static), 'static'))
    #     print(f"Including project static: {project_static}")

    # # Include project assets directory
    # project_assets = project_root / 'assets'
    # if project_assets.exists():
    #     data_files.append((str(project_assets), 'assets'))
    #     print(f"Including project assets: {project_assets}")

    # Assets normally ship beside the executable, but the tray icon has to resolve even
    # if that folder is missing or the app was moved on its own; without an image there
    # is no tray icon and no way back from a minimized window. get_assets_path falls
    # back to _MEIPASS, so bundling just the icons covers it.
    project_icons = get_project_root() / "assets" / "default_assets" / "icons"
    if project_icons.is_dir():
        data_files.append((str(project_icons), "assets/default_assets/icons"))
        print(f"Including application icons: {project_icons}")

    # Help pages and their CSS/JS are read from disk at runtime (help_render.py).
    help_system_dir = get_project_root() / "modules" / "help_system"
    for sub in ("content", "assets"):
        help_dir = help_system_dir / sub
        if help_dir.is_dir():
            data_files.append((str(help_dir), f"modules/help_system/{sub}"))
            print(f"Including help {sub}: {help_dir}")

    forced_settings = get_project_root() / FORCED_SETTINGS_FILE
    if forced_settings.is_file():
        data_files.append((str(forced_settings), "."))

    factorio_mod = get_project_root() / "factorio_mod"
    if factorio_mod.is_dir():
        data_files.append((str(factorio_mod), "factorio_mod"))
        print(f"Including Factorio companion mod: {factorio_mod}")

    return data_files


def get_excluded_modules():
    """Get list of modules to exclude from build (conservative exclusions only)"""
    excludes = [
        # Development tools only (safe to exclude)
        "pytest",
        "black",
        "flake8",
        "mypy",
        "pylint",
        "ruff",
        # Jupyter/IPython (safe to exclude)
        "IPython",
        "jupyter",
        "notebook",
        # Documentation tools (but keep docutils!)
        "sphinx",
        # Testing frameworks (safe to exclude)
        "nose",
        "coverage",
        # Version control (safe to exclude)
        "git",
        "mercurial",
        "tkinter",  # We use NiceGUI, not tkinter
        # Large scientific libraries we don't use (safe to exclude)
        "tensorflow",
        "torch",
        "sklearn",
        "matplotlib",  # Not used in this project
        "numpy",  # Not used directly
        "pandas",  # Not used in this project
        "scipy",  # Not used in this project
        # Game development (safe to exclude)
        "pygame",
        "pygame.mixer",
        # Specific PIL components we don't need
        "PIL.ImageQt",  # Qt-specific PIL components
        # help() topic text; nothing in a windowed app calls help()
        "pydoc_data",
    ]

    # Unused compiled codecs (see packaging/bundle_filter.py for the evidence).
    excludes.extend(_load_bundle_filter_module().UNUSED_EXTENSION_MODULES)

    # Windows/macOS use WebView2/Cocoa; Qt is unused there. On Linux, pywebview
    # needs PyQt6 (+ WebEngine) for the native window — do not exclude it.
    if CURRENT_OS in ("windows", "macos"):
        excludes.extend(
            [
                "PyQt5",
                "PyQt6",
                "PySide2",
                "PySide6",
            ]
        )

    return excludes


def _load_bundle_filter_module():
    """Load packaging/bundle_filter.py (same loader rules as payload.py)."""
    import importlib.util

    path = get_project_root() / "packaging" / "bundle_filter.py"
    spec = importlib.util.spec_from_file_location("mycelian_bundle_filter", path)
    if spec is None or spec.loader is None:
        raise ImportError(f"Cannot load bundle filter: {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def create_runtime_hook():
    """Create a runtime hook to help with DLL loading and encoding"""
    project_root = get_project_root()
    hook_content = '''
# Runtime hook to help with DLL loading and encoding issues
import os
import sys

def ensure_dll_path():
    """Ensure DLL paths are properly set"""
    if hasattr(sys, '_MEIPASS'):
        # Running as PyInstaller bundle
        bundle_dir = sys._MEIPASS

        # Add bundle directory to DLL search path
        if hasattr(os, 'add_dll_directory'):
            try:
                os.add_dll_directory(bundle_dir)
            except (OSError, AttributeError):
                pass

        # Also try adding to PATH
        current_path = os.environ.get('PATH', '')
        if bundle_dir not in current_path:
            os.environ['PATH'] = bundle_dir + os.pathsep + current_path

def ensure_utf8_encoding():
    """Ensure UTF-8 encoding for console output"""
    if hasattr(sys, '_MEIPASS'):
        # Force UTF-8 encoding for console output in PyInstaller bundle
        import io
        try:
            # Set stdout and stderr to use UTF-8
            sys.stdout.reconfigure(encoding='utf-8')
            sys.stderr.reconfigure(encoding='utf-8')
        except (AttributeError, io.UnsupportedOperation):
            # Fallback for older Python versions
            pass

        # Set environment variable for subprocesses
        os.environ['PYTHONIOENCODING'] = 'utf-8'

# Call the functions
ensure_dll_path()
ensure_utf8_encoding()
'''

    hook_path = project_root / "pyi_rth_dll_fix.py"
    with open(hook_path, "w", encoding="utf-8") as f:
        f.write(hook_content)

    return str(hook_path)


def create_spec_file():
    """Create custom spec file for PyInstaller"""
    project_root = get_project_root()

    # Create runtime hook
    runtime_hook_path = create_runtime_hook()

    # Get data files with proper paths
    data_files = get_data_files()

    # Prepare macOS info_plist if needed
    macos_info_plist = ""
    if CURRENT_OS == "macos":
        macos_info_plist = f""",
    info_plist={{
        'CFBundleDisplayName': 'Mycelian',
        'CFBundleIdentifier': 'com.mycelian.app',
        'CFBundleVersion': '{VERSION}',
        'CFBundleShortVersionString': '{VERSION}',
        'LSBackgroundOnly': False,
        'LSUIElement': False,
        'NSHighResolutionCapable': True,
        'NSAppleEventsUsageDescription': 'Mycelian reads the current song from Music or Spotify to show it on your overlays.',
    }}"""

    # Prepare binaries list for platform-specific requirements
    python_dll_binaries = []
    if CURRENT_OS == "windows":
        major, minor = sys.version_info[:2]
        versioned_dll_name = f"python{major}{minor}.dll"
        stable_dll_name = f"python{major}.dll"
        python_dll_names = (versioned_dll_name, stable_dll_name)
        vcruntime_dll_names = (
            "VCRUNTIME140.dll",
            "VCRUNTIME140_1.dll",
            "msvcp140.dll",
        )

        search_roots = []
        seen_roots = set()
        for raw in (
            getattr(sys, "base_prefix", None),
            getattr(sys, "base_exec_prefix", None),
            sysconfig.get_config_var("installed_base"),
            sys.prefix,
            Path(sys.executable).parent,
        ):
            if not raw:
                continue
            root = Path(raw)
            try:
                key = str(root.resolve()).lower()
            except OSError:
                key = str(root).lower()
            if key in seen_roots:
                continue
            seen_roots.add(key)
            search_roots.append(root)

        candidate_dirs = []
        seen_dirs = set()
        for root in search_roots:
            for directory in (root, root / "DLLs"):
                if not directory.is_dir():
                    continue
                try:
                    key = str(directory.resolve()).lower()
                except OSError:
                    key = str(directory).lower()
                if key in seen_dirs:
                    continue
                seen_dirs.add(key)
                candidate_dirs.append(directory)

        collected = set()
        versioned_dll_found = False

        def add_binary(dll_path: Path) -> bool:
            try:
                key = str(dll_path.resolve()).lower()
            except OSError:
                key = str(dll_path).lower()
            if key in collected:
                return False
            collected.add(key)
            python_dll_binaries.append((str(dll_path), "."))
            return True

        for directory in candidate_dirs:
            for dll_name in python_dll_names:
                dll_path = directory / dll_name
                if dll_path.is_file() and add_binary(dll_path):
                    progress.update(f"Including Python DLL: {dll_path}")
                    if dll_name.lower() == versioned_dll_name.lower():
                        versioned_dll_found = True
            for dll_name in vcruntime_dll_names:
                dll_path = directory / dll_name
                if dll_path.is_file() and add_binary(dll_path):
                    progress.update(f"Including runtime DLL: {dll_path}")

        if not versioned_dll_found:
            progress.update("Warning: Python DLL not found - may cause runtime issues")

    spec_content = f"""# -*- mode: python ; coding: utf-8 -*-

# Mycelian Improved PyInstaller spec file
# Auto-generated by build_improved.py

import sys
from pathlib import Path

# Project root
PROJECT_ROOT = Path(r'{project_root}')

# Current OS for conditional settings
CURRENT_OS = '{CURRENT_OS}'
FOLDER_LAYOUT = {folder_layout()!r}

# Data files (includes NiceGUI assets only)
datas = {data_files!r}

# Hidden imports (includes all necessary web engine dependencies)
hiddenimports = {get_hidden_imports(CURRENT_OS)!r}

# Excluded modules (conservative exclusions)
excludes = {get_excluded_modules()!r}

# Binary includes (platform specific) - ensure Python DLL is included
binaries = {python_dll_binaries!r}

# Runtime hooks (helps with DLL loading)
runtime_hooks = [r'{runtime_hook_path}']

# Folder layout: Mycelian's own code ships as loose files, so an update that changes
# only app code does not replace the exe. See packaging/app_code.py.
SPLIT_APP_CODE = FOLDER_LAYOUT

# Analysis
a = Analysis(
    ([str(PROJECT_ROOT / 'packaging' / 'launcher.py')] if SPLIT_APP_CODE else []) + ['main.py'],
    pathex=[str(PROJECT_ROOT)],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={{}},
    runtime_hooks=runtime_hooks,
    excludes=excludes,
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=None,
    noarchive=False,
    # Bytecode without assert statements (docstrings kept: -O, not -OO). Mycelian has
    # a handful of asserts and no code that reads docstrings; library asserts are
    # checks, not control flow. Smaller PYZ, slightly faster imports.
    optimize=1,
)

# Remove duplicate entries
a.datas = list(set(a.datas))

# Drop data files nothing reads at runtime (source maps, pycountry gettext
# catalogs, NiceGUI npm build inputs and __pycache__). Onefile builds extract
# every data file on each launch. The filter fails the build if a file the app
# needs would go missing. Rules and evidence: packaging/bundle_filter.py
import importlib.util as _bf_util
_bf_spec = _bf_util.spec_from_file_location(
    "mycelian_bundle_filter", PROJECT_ROOT / "packaging" / "bundle_filter.py"
)
_bundle_filter = _bf_util.module_from_spec(_bf_spec)
_bf_spec.loader.exec_module(_bundle_filter)
a.datas, _bf_removed = _bundle_filter.filter_unused_data(a.datas)
for _bf_rule, (_bf_count, _bf_bytes) in sorted(_bf_removed.items()):
    print(f"bundle filter: dropped {{_bf_count}} {{_bf_rule}} files ({{_bf_bytes / 1048576:.1f}} MB)")

if CURRENT_OS == "linux":
    from PyInstaller.depend import bindepend as _bindepend
    a.binaries, _qt_dropped = _bundle_filter.trim_linux_libraries(
        a.binaries, lambda path: {{name for name, _ in _bindepend.get_imports(path)}}
    )
    _bundle_filter.verify_qt([e[0] for e in (*a.binaries, *a.datas)])
    print(f"bundle filter: dropped {{len(_qt_dropped)}} unused Qt and system libraries")

if SPLIT_APP_CODE:
    _ac_spec = _bf_util.spec_from_file_location(
        "mycelian_app_code", PROJECT_ROOT / "packaging" / "app_code.py"
    )
    _app_code = _bf_util.module_from_spec(_ac_spec)
    _ac_spec.loader.exec_module(_app_code)
    _app_files = _app_code.split_app_code(a.pure, a.scripts, PROJECT_ROOT, Path(workpath) / "app_code")
    a.datas += _app_files
    print(f"app code: {{len(_app_files)}} modules shipped outside the exe")

# Sorted, so the same input always gives the same bundle.
a.datas = sorted(a.datas)

# PYZ archive
pyz = PYZ(a.pure, a.zipped_data, cipher=None)

# Executable - macOS uses COLLECT + BUNDLE pattern for proper .app creation
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,  # Exclude binaries from EXE, they'll be in COLLECT
    name='Mycelian',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    upx_exclude=[],
    console=False,  # Hide terminal/console on all platforms
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon={repr(str(project_root / ICON_PATH) if ICON_PATH else None)},
    version={repr(str(project_root / VERSION_FILE) if VERSION_FILE and CURRENT_OS == "windows" else None)},
)

# For macOS: Use COLLECT + BUNDLE pattern for proper .app bundle creation
if CURRENT_OS == "macos":
    coll = COLLECT(
        exe,
        a.binaries,
        a.zipfiles,
        a.datas,
        strip=False,
        upx=False,
        upx_exclude=[],
        name='Mycelian'
    )

    app = BUNDLE(
        coll,
        name='Mycelian.app',
        icon=None,
        bundle_identifier='com.mycelian.app'{macos_info_plist}
    )
elif FOLDER_LAYOUT:
    # Folder layout: the app with every runtime file in the runtime folder
    exe_folder = EXE(
        pyz,
        a.scripts,
        [],
        exclude_binaries=True,
        name='Mycelian',
        debug=False,
        bootloader_ignore_signals=False,
        strip=False,
        upx=False,
        console=False,
        disable_windowed_traceback=False,
        argv_emulation=False,
        target_arch=None,
        codesign_identity=None,
        entitlements_file=None,
        icon={repr(str(project_root / ICON_PATH) if ICON_PATH else None)},
        version={repr(str(project_root / VERSION_FILE) if VERSION_FILE and CURRENT_OS == "windows" else None)},
        contents_directory={WINDOWS_RUNTIME_DIR!r},
    )
    coll = COLLECT(
        exe_folder,
        a.binaries,
        a.zipfiles,
        a.datas,
        strip=False,
        upx=False,
        upx_exclude=[],
        name='Mycelian'
    )
else:
    # For Windows/Linux: Use EXE with onefile=True for single executable
    exe_final = EXE(
        pyz,
        a.scripts,
        a.binaries,
        a.zipfiles,
        a.datas,
        [],
        exclude_binaries=False,
        name='Mycelian',
        debug=False,
        bootloader_ignore_signals=False,
        strip=False,
        upx=False,
        upx_exclude=[],
        runtime_tmpdir=None,
        console=False,
        disable_windowed_traceback=False,
        argv_emulation=False,
        target_arch=None,
        codesign_identity=None,
        entitlements_file=None,
        icon={repr(str(project_root / ICON_PATH) if ICON_PATH else None)},
        version={repr(str(project_root / VERSION_FILE) if VERSION_FILE and CURRENT_OS == "windows" else None)},
        manifest=None,
        onefile=True,
    )
"""

    spec_path = project_root / "mycelian_improved.spec"
    with open(spec_path, "w", encoding="utf-8") as f:
        f.write(spec_content)

    return spec_path


def reproducible_build_env() -> dict:
    """Environment that makes PyInstaller give the same bytes for the same input.

    Without it Mycelian.exe and base_library.zip differ on every build (hash order and
    build time), and every update downloads them again although nothing in them changed.
    """
    env = os.environ.copy()
    env["PYTHONHASHSEED"] = "1"
    env["SOURCE_DATE_EPOCH"] = "1704067200"  # any fixed time: 2024-01-01 UTC
    return env


def build_executable():
    """Build the executable using PyInstaller"""
    project_root = get_project_root()

    # Create spec file
    spec_path = create_spec_file()

    # Build command
    cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--clean",  # Clean PyInstaller cache
        "--noconfirm",  # Overwrite output directory
        str(
            spec_path
        ),  # Spec file contains all necessary settings (console=False, onefile=False for macOS)
    ]

    # Add custom output path if specified
    if OUTPUT_PATH:
        output_path = Path(OUTPUT_PATH)
        if not output_path.is_absolute():
            output_path = project_root / output_path
        # Create the builds directory if it doesn't exist
        output_path.mkdir(parents=True, exist_ok=True)
        cmd.extend(["--distpath", str(output_path)])
        dist_dir = output_path
    else:
        dist_dir = project_root / "dist"

    # Run PyInstaller
    result = subprocess.run(
        cmd, cwd=project_root, capture_output=True, text=True, env=reproducible_build_env()
    )

    if result.returncode == 0:
        progress.success("Build completed successfully")
        if dist_dir.exists():
            # OS-specific executable naming
            exe_names = {
                "windows": "Mycelian.exe",
                "linux": "Mycelian",
                "macos": "Mycelian.app",  # macOS creates .app bundle
            }
            exe_name = exe_names.get(CURRENT_OS, "Mycelian")
            exe_path = dist_dir / exe_name
            if folder_layout():
                folder = dist_dir / "Mycelian"
                files = (
                    [f for f in folder.rglob("*") if f.is_file() and not f.is_symlink()]
                    if folder.is_dir()
                    else []
                )
                total_mb = sum(f.stat().st_size for f in files) / (1024 * 1024)
                progress.update(f"Compiled Mycelian folder ({len(files)} files, {total_mb:.1f} MB)")
            elif exe_path.exists():
                if CURRENT_OS == "macos" and exe_path.is_dir():
                    # macOS .app bundle - calculate total size of all files
                    total_size = sum(
                        f.stat().st_size for f in exe_path.rglob("*") if f.is_file()
                    ) / (1024 * 1024)
                    progress.update(f"Compiled {exe_name} ({total_size:.1f} MB)")
                    progress.update(
                        "Note: Double-click in Finder to run without terminal"
                    )
                else:
                    # Single file executable
                    size_mb = exe_path.stat().st_size / (1024 * 1024)
                    progress.update(f"Compiled {exe_name} ({size_mb:.1f} MB)")
                    if CURRENT_OS == "macos":
                        progress.update(
                            "Note: Double-click in Finder to run without terminal"
                        )
        return True, dist_dir
    else:
        progress.error("Build failed")
        if result.stderr:
            progress.update(f"Error: {result.stderr.strip()}")
        return False, None

    return result.returncode == 0, dist_dir


def create_build_info(dist_dir):
    """Create build information file"""
    from datetime import datetime

    build_info = {
        "build_date": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "python_version": sys.version,
        "platform": sys.platform,
        "build_method": "improved_pyinstaller",
        "pyinstaller_version": None,
    }

    try:
        import PyInstaller

        build_info["pyinstaller_version"] = PyInstaller.__version__
    except ImportError:
        pass

    # Write build info
    build_info_path = dist_dir / "build_info.txt"
    if build_info_path.parent.exists():
        with open(build_info_path, "w") as f:
            for key, value in build_info.items():
                f.write(f"{key}: {value}\n")


def post_build_tasks(dist_dir):
    """Perform post-build tasks"""
    if not dist_dir or not dist_dir.exists():
        progress.update("No output directory found")
        return

    # Calculate total size
    if dist_dir.exists():
        total_size = sum(
            f.stat().st_size for f in dist_dir.rglob("*") if f.is_file()
        ) / (1024 * 1024)
        progress.update(f"Total build size: {total_size:.1f} MB")


def update_version_across_files():
    """Update version and build date across all relevant project files"""
    global BUILD_NUMBER
    project_root = get_project_root()

    sys.path.insert(0, str(project_root))
    from modules.build_info import get_git_commit

    BUILD_NUMBER = get_git_commit(project_root) or "dev"

    files_updated = []

    try:
        # 1. Update pyproject.toml
        pyproject_path = project_root / "pyproject.toml"
        if pyproject_path.exists():
            with open(pyproject_path, "r", encoding="utf-8") as f:
                content = f.read()

            # Update version line
            content = re.sub(
                r'^version = ".*"',
                f'version = "{VERSION}"',
                content,
                flags=re.MULTILINE,
            )

            with open(pyproject_path, "w", encoding="utf-8") as f:
                f.write(content)
            files_updated.append("pyproject.toml")

        # 2. Update uv.lock
        uv_lock_path = project_root / "uv.lock"
        if uv_lock_path.exists():
            with open(uv_lock_path, "r", encoding="utf-8") as f:
                lines = f.readlines()

            # Find and update the mycelian package version line
            for i, line in enumerate(lines):
                if 'name = "mycelian"' in line:
                    # Look for version line in the next few lines
                    for j in range(i + 1, min(i + 10, len(lines))):
                        if lines[j].strip().startswith('version = "'):
                            lines[j] = f'version = "{VERSION}"\n'
                            break
                    break

            with open(uv_lock_path, "w", encoding="utf-8") as f:
                f.writelines(lines)
            files_updated.append("uv.lock")

        # 3. Update modules/database_init.py
        db_init_path = project_root / "modules" / "database_init.py"
        if db_init_path.exists():
            with open(db_init_path, "r", encoding="utf-8") as f:
                content = f.read()

            # Update version and build_date lines
            content = re.sub(r"'version': '.*',", f"'version': '{VERSION}',", content)
            content = re.sub(
                r"'build_date': '.*',", f"'build_date': '{BUILD_DATE}',", content
            )
            content = re.sub(
                r"'build_number': '.*',", f"'build_number': '{BUILD_NUMBER}',", content
            )

            with open(db_init_path, "w", encoding="utf-8") as f:
                f.write(content)
            files_updated.append("modules/database_init.py")

        # 4. Update modules/release_info.py (what the app reports as its version)
        release_info_path = project_root / "modules" / "release_info.py"
        if release_info_path.exists():
            with open(release_info_path, "r", encoding="utf-8", newline="") as f:
                content = f.read()
            for name, value in (
                ("VERSION", VERSION),
                ("BUILD_NUMBER", BUILD_NUMBER),
                ("BUILD_DATE", BUILD_DATE),
            ):
                content, count = re.subn(
                    rf'^{name} = "[^"\r\n]*"', f'{name} = "{value}"', content, flags=re.MULTILINE
                )
                if count != 1:
                    raise RuntimeError(f"{release_info_path.name} has no {name} line to stamp")
            with open(release_info_path, "w", encoding="utf-8", newline="") as f:
                f.write(content)
            files_updated.append("modules/release_info.py")

        # 5. Update version.txt (Windows version info file)
        if VERSION_FILE:
            version_file_path = project_root / VERSION_FILE
            if version_file_path.exists():
                with open(version_file_path, "r", encoding="utf-8") as f:
                    content = f.read()

                # Convert version string (e.g. "1.0.6") to tuple format (1,0,6,0)
                version_parts = VERSION.split(".")
                # Pad with zeros to ensure we have 4 parts
                while len(version_parts) < 4:
                    version_parts.append("0")
                version_tuple = f"({','.join(version_parts[:4])})"
                version_string = ".".join(version_parts[:4])

                # Update filevers and prodvers tuples
                content = re.sub(
                    r"filevers=\([^)]+\)", f"filevers={version_tuple}", content
                )
                content = re.sub(
                    r"prodvers=\([^)]+\)", f"prodvers={version_tuple}", content
                )

                # Update StringStruct version entries
                content = re.sub(
                    r"StringStruct\(u'FileVersion', u'[^']+'\)",
                    f"StringStruct(u'FileVersion', u'{version_string}')",
                    content,
                )
                content = re.sub(
                    r"StringStruct\(u'ProductVersion', u'[^']+'\)",
                    f"StringStruct(u'ProductVersion', u'{version_string}')",
                    content,
                )

                with open(version_file_path, "w", encoding="utf-8") as f:
                    f.write(content)
                files_updated.append(VERSION_FILE)

        # 6. Update Inno Setup script (Mycelian.iss)
        iss_path = project_root / "Mycelian.iss"
        if iss_path.exists():
            with open(iss_path, "r", encoding="utf-8") as f:
                content = f.read()

            # Update MyAppVersion definition
            content = re.sub(
                r'#define MyAppVersion ".*"',
                f'#define MyAppVersion "{VERSION}"',
                content,
            )

            with open(iss_path, "w", encoding="utf-8") as f:
                f.write(content)
            files_updated.append("Mycelian.iss")

        return True

    except Exception as e:
        print(f"Error updating version across files: {e}")
        import traceback

        traceback.print_exc()
        return False


FORCED_SETTINGS_FILE = Path("packaging") / "forced_settings.json"


class ForcedSettingsError(ValueError):
    """FORCE_TEMPLATE_SETTINGS names something that can't be forced."""


def _read_config_text(path: Path) -> tuple[dict, str]:
    with open(path, "r", encoding="utf-8", newline="") as f:
        text = f.read()
    return json.loads(text), text


def _write_config_like(path: Path, config: dict, original: str) -> None:
    """Write template JSON in the style the file already has (line endings, escapes, indent)."""
    plain = original.replace("\r\n", "\n")
    old = json.loads(original)
    style = {"indent": 2, "ensure_ascii": False}
    for candidate in ({"indent": i, "ensure_ascii": e} for i in (2, 4) for e in (False, True)):
        if json.dumps(old, **candidate) == plain.rstrip("\n"):
            style = candidate
            break
    text = json.dumps(config, **style) + ("\n" if plain.endswith("\n") else "")
    if "\r\n" in original:
        text = text.replace("\n", "\r\n")
    with open(path, "w", encoding="utf-8", newline="") as f:
        f.write(text)


def _check_forced_value(where: str, element: dict, value) -> None:
    """Refuse a value the setting's control could not hold."""
    shipped = element["value"]
    number = (int, float)
    if isinstance(shipped, bool) or isinstance(value, bool):
        same_kind = isinstance(shipped, bool) and isinstance(value, bool)
    elif isinstance(shipped, number):
        same_kind = isinstance(value, number)
    else:
        same_kind = shipped is None or isinstance(value, type(shipped))
    if not same_kind:
        raise ForcedSettingsError(f"{where}: {value!r} is not the same kind of value as {shipped!r}")
    if isinstance(value, number) and not isinstance(value, bool):
        low, high = element.get("min"), element.get("max")
        if (isinstance(low, number) and value < low) or (isinstance(high, number) and value > high):
            raise ForcedSettingsError(f"{where}: {value!r} is outside {low} to {high}")
    options = element.get("options")
    if element.get("type") == "select" and isinstance(options, list) and options:
        allowed = [o.get("value") if isinstance(o, dict) else o for o in options]
        if value not in allowed:
            raise ForcedSettingsError(f"{where}: {value!r} is not one of {allowed}")


def _version_key(version: str) -> tuple:
    return tuple(int(part) for part in re.findall(r"\d+", str(version)))


def apply_forced_template_settings(project_root: Path, forced=None, version: str | None = None) -> list:
    """Write FORCE_TEMPLATE_SETTINGS into the template JSON and the shipped list.

    Returns ``"template.id = value"`` for each entry. Everything is checked before any file
    is written. Entries from earlier releases stay in the shipped list for users who skip
    versions; their value follows the template JSON, so a new install is never changed.
    """
    if str(project_root) not in sys.path:
        sys.path.insert(0, str(project_root))
    from merge_template_configs import find_settings

    forced = FORCE_TEMPLATE_SETTINGS if forced is None else forced
    version = version or VERSION
    stems = _load_payload_module().TEMPLATE_STEMS
    if not isinstance(forced, dict):
        raise ForcedSettingsError("FORCE_TEMPLATE_SETTINGS must be a dictionary of templates")

    configs: dict[str, tuple[dict, str]] = {}

    def config_for(template: str) -> dict:
        if template not in configs:
            path = project_root / "templates" / "template_configs" / f"{template}.json"
            configs[template] = _read_config_text(path)
        return configs[template][0]

    described = []
    new_keys = []
    edited = set()
    for template, wanted in forced.items():
        if template not in stems:
            raise ForcedSettingsError(f"{template!r} is not a template that ships with Mycelian")
        if isinstance(wanted, dict):
            pairs = [(setting_id, True, value) for setting_id, value in wanted.items()]
        elif isinstance(wanted, (list, tuple, set)):
            pairs = [(setting_id, False, None) for setting_id in wanted]
        else:
            raise ForcedSettingsError(f"{template}: use {{'id': value}} or ['id']")
        for setting_id, has_value, value in pairs:
            where = f"{template}.{setting_id}"
            elements = find_settings(config_for(template), setting_id)
            if not elements:
                raise ForcedSettingsError(f"{where}: no setting with that id in {template}.json")
            if has_value:
                for element in elements:
                    _check_forced_value(where, element, value)
                    if element["value"] != value or type(element["value"]) is not type(value):
                        element["value"] = value
                        edited.add(template)
            new_keys.append((template, setting_id))
            described.append(f"{where} = {elements[0]['value']!r}")

    list_path = project_root / FORCED_SETTINGS_FILE
    previous = []
    if list_path.is_file():
        previous = json.loads(list_path.read_text(encoding="utf-8")).get("settings", [])
    newest: dict[tuple, str] = {}
    for item in previous:
        key = (item["template"], item["id"])
        if key not in newest or _version_key(item["version"]) > _version_key(newest[key]):
            newest[key] = item["version"]
    for key in new_keys:
        newest[key] = version

    settings = []
    for (template, setting_id), since in sorted(newest.items(), key=lambda kv: (_version_key(kv[1]), kv[0])):
        # A setting or template that no longer exists has nothing left to reset.
        elements = find_settings(config_for(template), setting_id) if template in stems else []
        if not elements:
            continue
        entry = {"template": template, "id": setting_id, "value": elements[0]["value"], "version": since}
        if "transparent" in elements[0]:
            entry["transparent"] = elements[0]["transparent"]
        settings.append(entry)

    for template in sorted(edited):
        config, original = configs[template]
        path = project_root / "templates" / "template_configs" / f"{template}.json"
        _write_config_like(path, config, original)
    list_path.write_text(
        json.dumps({"settings": settings}, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    return described


def clear_forced_template_settings(build_script: Path) -> bool:
    """Empty FORCE_TEMPLATE_SETTINGS in build.py; the shipped list keeps the entries."""
    import ast

    with open(build_script, "r", encoding="utf-8", newline="") as f:
        text = f.read()
    for node in ast.parse(text).body:
        if (
            isinstance(node, ast.Assign)
            and any(isinstance(t, ast.Name) and t.id == "FORCE_TEMPLATE_SETTINGS" for t in node.targets)
        ):
            break
    else:
        return False
    if isinstance(node.value, ast.Dict) and not node.value.keys:
        return False
    lines = re.findall(r"[^\n]*\n|[^\n]+$", text)  # the way ast counts lines
    last = lines[node.end_lineno - 1]
    ending = last[len(last.rstrip("\r\n")):]
    lines[node.lineno - 1 : node.end_lineno] = ["FORCE_TEMPLATE_SETTINGS = {}" + ending]
    with open(build_script, "w", encoding="utf-8", newline="") as f:
        f.write("".join(lines))
    return True


def app_binary_name(os_name=None):
    """PyInstaller output name for the Mycelian application."""
    os_name = os_name or CURRENT_OS
    if os_name == "windows":
        return "Mycelian.exe"
    if os_name == "macos":
        return "Mycelian.app"
    return "Mycelian"


def merge_helper_name(os_name=None):
    """PyInstaller output name for the template config merge helper."""
    os_name = os_name or CURRENT_OS
    if os_name == "windows":
        return "merge_template_configs.exe"
    return "merge_template_configs"


def _load_payload_module():
    """Load packaging/payload.py without importing the third-party packaging package."""
    import importlib.util

    path = get_project_root() / "packaging" / "payload.py"
    spec = importlib.util.spec_from_file_location("mycelian_install_payload", path)
    if spec is None or spec.loader is None:
        raise ImportError(f"Cannot load installer payload helper: {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _copy_build_artifact(src: Path, dest: Path) -> None:
    """Overwrite dest with a file or directory produced by PyInstaller."""
    if not src.exists():
        raise FileNotFoundError(f"Build output missing: {src}")
    if src.is_dir():
        if dest.exists():
            shutil.rmtree(dest)
        # Keep the .app bundle's relative links as links (its code signature covers them).
        shutil.copytree(src, dest, symlinks=True)
        return
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dest)
    if CURRENT_OS != "windows":
        dest.chmod(dest.stat().st_mode | 0o755)


def installer_output_dir(project_root: Path) -> Path:
    """Folder for finished installers, ready to attach to a release. Git ignores all of it."""
    output_dir = project_root / "Installers"
    output_dir.mkdir(parents=True, exist_ok=True)
    # In the folder itself: the project's own .gitignore is not shared between computers.
    (output_dir / ".gitignore").write_text("*\n", encoding="utf-8")
    return output_dir


def copy_binaries_to_project_root(project_root: Path, dist_dir: Path):
    """Copy the app and merge helper into the project root, then remove the dist copies."""
    app_dest = project_root / app_binary_name()
    helper_dest = project_root / merge_helper_name()
    if folder_layout():
        # dist/Mycelian/{Mycelian[.exe], runtime/} -> project root (where Mycelian.iss looks)
        folder = dist_dir / "Mycelian"
        _copy_build_artifact(folder / app_binary_name(), app_dest)
        _copy_build_artifact(folder / WINDOWS_RUNTIME_DIR, project_root / WINDOWS_RUNTIME_DIR)
        shutil.rmtree(folder, ignore_errors=True)
        _copy_build_artifact(dist_dir / merge_helper_name(), helper_dest)
        src = dist_dir / merge_helper_name()
        if src.exists() and src.resolve() != helper_dest.resolve():
            src.unlink()
        return app_dest, helper_dest
    if CURRENT_OS == "windows":
        # A runtime\ left by an earlier folder-layout build would otherwise be packed
        # into this one-file installer by Mycelian.iss ("runtime\*").
        shutil.rmtree(project_root / WINDOWS_RUNTIME_DIR, ignore_errors=True)
    _copy_build_artifact(dist_dir / app_binary_name(), app_dest)
    _copy_build_artifact(dist_dir / merge_helper_name(), helper_dest)
    for name in (app_binary_name(), merge_helper_name()):
        src = dist_dir / name
        dest = project_root / name
        if not src.exists():
            continue
        try:
            same_file = src.resolve() == dest.resolve()
        except OSError:
            same_file = False
        if same_file:
            continue
        if src.is_dir():
            shutil.rmtree(src)
        else:
            src.unlink()
    return app_dest, helper_dest


# GitHub rejects blobs at or above 100 MB.
GITHUB_MAX_FILE_BYTES = 100 * 1024 * 1024


class FileTooBigForGitHub(RuntimeError):
    """The updater downloads from the repository, and GitHub won't store this file."""


# Bigger files are stored as .xz where the updater can unpack them: Qt's web engine on Linux
# is 204 MB (61 MB packed). Not on Windows, where installed versions since 1.14.0 can't.
PACK_ABOVE_BYTES = 90 * 1024 * 1024
PACKED_PLATFORMS = ("linux",)


def _pack_for_github(path: Path) -> Path:
    """Replace ``path`` with ``path.xz``. The same file always gives the same bytes."""
    import lzma

    packed = path.with_name(path.name + ".xz")
    progress.update(f"Packing {path.name} ({path.stat().st_size / (1024 * 1024):.0f} MB) for the updater")
    with open(path, "rb") as source, lzma.open(packed, "wb", preset=6) as out:
        shutil.copyfileobj(source, out, 1024 * 1024)
    path.unlink()
    return packed


# Git stores these as text. Hash the LF form so the manifest matches GitHub.
_TEXT_SUFFIXES = {
    ".html",
    ".json",
    ".js",
    ".css",
    ".md",
    ".txt",
    ".xml",
    ".map",
    ".svg",
    ".py",
    ".sh",
    ".yml",
    ".yaml",
    ".toml",
    ".ini",
    ".cfg",
    ".lua",
}


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _release_hash_and_size(src: Path) -> tuple[str, int]:
    """Hash the bytes GitHub serves. Text is LF-normalized; binaries stay exact."""
    if src.suffix.lower() in _TEXT_SUFFIXES:
        data = src.read_bytes()
        if b"\0" not in data:
            data = data.replace(b"\r\n", b"\n").replace(b"\r", b"\n")
        return hashlib.sha256(data).hexdigest(), len(data)
    return _sha256_file(src), src.stat().st_size


def _manifest_entry(
    src: Path,
    repo_path: str,
    install_path: str,
    action: str,
    *,
    os_name: str | None = None,
    bundle: bool = False,
    exact: bool = False,
) -> dict:
    if exact:
        digest, size = _sha256_file(src), src.stat().st_size
    else:
        digest, size = _release_hash_and_size(src)
    if size >= GITHUB_MAX_FILE_BYTES:
        raise FileTooBigForGitHub(
            f"{src} is {size / (1024 * 1024):.1f} MB. "
            "GitHub rejects files over 100 MB, so this build cannot be "
            "published for the file updater."
        )
    entry = {
        "path": repo_path.replace("\\", "/"),
        "install": install_path.replace("\\", "/"),
        "sha256": digest,
        "size": size,
        "action": action,
    }
    if os_name:
        entry["os"] = os_name
    if bundle:
        entry["bundle"] = True
    return entry


def _symlink_manifest_entry(link: Path, repo_path: str, install_path: str, *, bundle: bool) -> dict:
    """A link inside the app bundle. The updater recreates it instead of downloading it."""
    target = os.readlink(link)
    if os.path.isabs(target):
        raise RuntimeError(f"{link} links to an absolute path ({target}); the updater only installs relative links.")
    data = target.encode("utf-8")
    entry = {
        "path": repo_path,
        "install": install_path,
        "sha256": hashlib.sha256(data).hexdigest(),
        "size": len(data),
        "action": "symlink",
        "target": target,
        "os": CURRENT_OS,
    }
    if bundle:
        entry["bundle"] = True
    return entry


def _binary_manifest_entries(project_root: Path) -> list:
    """Hash the compiled app just copied under ``packaged/<os>/``.

    PyInstaller's macOS bundle cross-links ``Contents/Frameworks`` and
    ``Contents/Resources`` with relative symlinks. Those are listed as
    ``symlink`` entries and never followed, so each file is listed once at its
    real path. Files with the execute bit carry ``exec`` so the updater keeps it.

    A file too big for GitHub is packed in place (see ``PACK_ABOVE_BYTES``): its entry
    describes the installed file, with the download itself under ``packed``.
    """
    os_dir = project_root / "packaged" / CURRENT_OS
    if CURRENT_OS == "macos":
        base = os_dir / "Mycelian.app"
        repo_prefix = "packaged/macos/Mycelian.app"
        bundle = True
    else:
        base = os_dir
        repo_prefix = f"packaged/{CURRENT_OS}"
        bundle = False
    if not base.exists():
        raise FileNotFoundError(f"Packaged binary missing: {base}")

    if base.is_file():
        found = [(base, base.name)]
    else:
        found = []
        for dirpath, dirnames, filenames in os.walk(base, followlinks=False):
            here = Path(dirpath)
            for name in list(dirnames):
                if (here / name).is_symlink():
                    found.append((here / name, (here / name).relative_to(base).as_posix()))
            dirnames[:] = sorted(n for n in dirnames if not (here / n).is_symlink())
            for name in sorted(filenames):
                found.append((here / name, (here / name).relative_to(base).as_posix()))
        found.sort(key=lambda item: item[1])

    entries = []
    for path, rel in found:
        if path.name == ".DS_Store" or "__pycache__" in Path(rel).parts:
            continue
        repo_path = f"{repo_prefix}/{rel}"
        if path.is_symlink():
            entries.append(_symlink_manifest_entry(path, repo_path, rel, bundle=bundle))
            continue
        executable = CURRENT_OS != "windows" and path.stat().st_mode & 0o111
        installed = None
        if CURRENT_OS in PACKED_PLATFORMS and path.stat().st_size > PACK_ABOVE_BYTES:
            installed = {"sha256": _sha256_file(path), "size": path.stat().st_size}
            path = _pack_for_github(path)
            repo_path = f"{repo_path}.xz"
        entry = _manifest_entry(
            path,
            repo_path,
            rel,
            "replace",
            os_name=CURRENT_OS,
            bundle=bundle,
            exact=True,
        )
        if installed:
            entry["packed"] = {"sha256": entry["sha256"], "size": entry["size"]}
            entry.update(installed)
        if executable:
            entry["exec"] = True
        entries.append(entry)
    if not any(entry["action"] == "replace" for entry in entries):
        raise FileNotFoundError(f"Packaged binary directory is empty: {base}")
    return entries


def release_binary_entries(project_root: Path) -> tuple[list, list]:
    """This OS's updater entries, plus notes for the person building.

    If Qt's web engine ever outgrows GitHub's limit even when packed, Linux ships as a
    package only, instead of failing the build.
    """
    try:
        return _binary_manifest_entries(project_root), []
    except FileTooBigForGitHub as e:
        if CURRENT_OS != "linux":
            raise
        shutil.rmtree(project_root / "packaged" / "linux", ignore_errors=True)
        return [], [f"Linux gets the package but no in-app updates: {e}"]


def _load_manifest_files(manifest_path: Path) -> list:
    if not manifest_path.is_file():
        return []
    try:
        data = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    files = data.get("files") if isinstance(data, dict) else None
    return files if isinstance(files, list) else []


def _tracked_repo_paths(project_root: Path) -> set[str] | None:
    """Paths Git already tracks. Untracked files are not on GitHub, so the updater must not list them."""
    try:
        result = subprocess.run(
            ["git", "ls-files", "-z"],
            cwd=project_root,
            capture_output=True,
            check=False,
        )
    except OSError:
        return None
    if result.returncode != 0:
        return None
    text = result.stdout.decode("utf-8", errors="replace")
    return {line.replace("\\", "/") for line in text.split("\0") if line}


def write_update_manifest(project_root: Path, built: dict | None = None) -> Path:
    """Rewrite ``packaged/manifest.json`` without dropping platforms that weren't built.

    ``built`` maps each OS to its entries; by default it is this OS, read from ``packaged/``.
    """
    if built is None:
        own_entries, notes = release_binary_entries(project_root)
        built = {CURRENT_OS: own_entries}
        for note in notes:
            progress.update(note)
    payload = _load_payload_module()
    tracked = _tracked_repo_paths(project_root)
    entries = []
    skipped = []
    for relative, action in payload.iter_payload_files(project_root):
        if tracked is not None and relative not in tracked:
            skipped.append(relative)
            continue
        src = project_root / Path(relative)
        entries.append(_manifest_entry(src, relative, relative, action))
    if skipped:
        progress.update(
            f"Skipping {len(skipped)} untracked files that are not in the repository"
        )
    for binary_entries in built.values():
        entries.extend(binary_entries)

    manifest_path = project_root / "packaged" / "manifest.json"
    kept = []
    for entry in _load_manifest_files(manifest_path):
        if not isinstance(entry, dict):
            continue
        entry_os = entry.get("os")
        if entry_os and entry_os not in built:
            kept.append(entry)
    files = entries + kept
    files.sort(key=lambda item: (str(item.get("os") or ""), str(item.get("path") or "")))
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(
        json.dumps({"version": VERSION, "files": files}, indent=2) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    return manifest_path


def stage_packaged_binary(project_root: Path, app_path: Path) -> None:
    """Replace ``packaged/<this OS>/`` with the app that was just built."""
    os_dir = project_root / "packaged" / CURRENT_OS
    if os_dir.exists():
        shutil.rmtree(os_dir)
    os_dir.mkdir(parents=True, exist_ok=True)
    if CURRENT_OS == "macos":
        dest = os_dir / "Mycelian.app"
    else:
        dest = os_dir / app_binary_name()
    _copy_build_artifact(app_path, dest)
    if folder_layout():
        # Every runtime file is its own manifest entry: an update downloads only the
        # ones whose hash changed and deletes the ones a release no longer has.
        _copy_build_artifact(app_path.parent / WINDOWS_RUNTIME_DIR, os_dir / WINDOWS_RUNTIME_DIR)


def publish_packaged_release(project_root: Path, app_path: Path) -> Path:
    """Copy this OS binary into ``packaged/`` and refresh the updater manifest."""
    stage_packaged_binary(project_root, app_path)
    manifest_path = write_update_manifest(project_root)
    progress.update(f"Updater manifest: {manifest_path}")
    return manifest_path


def build_merge_helper(project_root: Path, dist_dir: Path) -> bool:
    """Build the template config merge tool as a one-file executable."""
    work = project_root / "build" / "merge_template_configs"
    work.mkdir(parents=True, exist_ok=True)
    cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--onefile",
        "--name",
        "merge_template_configs",
        "--distpath",
        str(dist_dir),
        "--workpath",
        str(work),
        "--specpath",
        str(work),
        str(project_root / "merge_template_configs.py"),
    ]
    result = subprocess.run(cmd, cwd=project_root, capture_output=True, text=True)
    helper = dist_dir / merge_helper_name()
    if result.returncode != 0 or not helper.exists():
        detail = (result.stderr or result.stdout or "").strip()
        if detail:
            progress.update(detail[-2000:])
        return False
    return True


def find_iscc() -> Path:
    """Locate the Inno Setup command-line compiler."""
    found = shutil.which("ISCC") or shutil.which("iscc")
    if found:
        return Path(found)
    candidates = []
    for env_name in ("ProgramFiles(x86)", "ProgramFiles"):
        root = os.environ.get(env_name)
        if root:
            candidates.append(Path(root) / "Inno Setup 6" / "ISCC.exe")
    candidates.extend(
        [
            Path(r"C:\Program Files (x86)\Inno Setup 6\ISCC.exe"),
            Path(r"C:\Program Files\Inno Setup 6\ISCC.exe"),
        ]
    )
    seen = set()
    for candidate in candidates:
        key = str(candidate).lower()
        if key in seen:
            continue
        seen.add(key)
        if candidate.is_file():
            return candidate
    raise FileNotFoundError(
        "Inno Setup compiler (ISCC.exe) was not found. "
        "Install Inno Setup 6 and add ISCC.exe to PATH, "
        "or install it in Program Files\\Inno Setup 6."
    )


def build_inno_setup(project_root: Path) -> Path:
    """Compile Mycelian.iss. The script already runs the config merge helper."""
    iscc = find_iscc()
    output_dir = installer_output_dir(project_root)
    iss_path = project_root / "Mycelian.iss"
    if not iss_path.is_file():
        raise FileNotFoundError(f"Inno Setup script not found: {iss_path}")
    progress.update(f"Running {iscc}")
    result = subprocess.run(
        [str(iscc), f"/O{output_dir}", str(iss_path)],
        cwd=project_root,
    )
    if result.returncode != 0:
        raise RuntimeError(f"Inno Setup failed with exit code {result.returncode}")
    installer = output_dir / f"Mycelian v{VERSION}.exe"
    if not installer.is_file():
        matches = sorted(output_dir.glob("Mycelian v*.exe"))
        if not matches:
            raise FileNotFoundError(
                f"Inno Setup finished but no installer was found in {output_dir}"
            )
        installer = matches[-1]
    return installer


def _load_linux_packages_module():
    """Load packaging/linux_packages.py (same loader rules as payload.py)."""
    import importlib.util

    path = get_project_root() / "packaging" / "linux_packages.py"
    spec = importlib.util.spec_from_file_location("mycelian_linux_packages", path)
    if spec is None or spec.loader is None:
        raise ImportError(f"Cannot load the Linux package builder: {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def build_linux_packages(project_root: Path) -> list:
    """Build the .deb, .rpm, pacman and .tar.gz installers from the app in the project folder."""

    def stage(payload: Path) -> None:
        _load_payload_module().stage_install_payload(payload, project_root)
        for name in (app_binary_name(), merge_helper_name(), WINDOWS_RUNTIME_DIR):
            _copy_build_artifact(project_root / name, payload / name)

    return _load_linux_packages_module().build_packages(
        project_root,
        VERSION,
        project_root / "builds" / "linux-packages",
        installer_output_dir(project_root),
        stage,
        progress.update,
    )


def _normalize_lf(path: Path) -> None:
    data = path.read_bytes()
    normalized = data.replace(b"\r\n", b"\n").replace(b"\r", b"\n")
    if normalized != data:
        path.write_bytes(normalized)


def _macos_host_arch() -> str:
    machine = platform.machine().lower()
    if machine in {"arm64", "aarch64"}:
        return "arm64"
    return "x86_64"


def build_macos_pkg(project_root: Path) -> Path:
    """Build a .pkg that installs Mycelian.app to /Applications."""
    pkgbuild = shutil.which("pkgbuild")
    productbuild = shutil.which("productbuild")
    if pkgbuild is None or productbuild is None:
        raise RuntimeError(
            "pkgbuild and productbuild were not found. "
            "Install the Xcode command line tools."
        )

    builds_dir = project_root / "builds"
    staging = builds_dir / "pkg-staging"
    if staging.exists():
        shutil.rmtree(staging)

    app_dest = staging / "root" / "Applications" / "Mycelian.app"
    # Links stay links: copying what they point to breaks the app's signature.
    shutil.copytree(project_root / "Mycelian.app", app_dest, symlinks=True)
    macos_dir = app_dest / "Contents" / "MacOS"
    if not macos_dir.is_dir():
        raise FileNotFoundError(f"App bundle is missing Contents/MacOS: {app_dest}")

    _load_payload_module().stage_install_payload(macos_dir, project_root)
    _copy_build_artifact(
        project_root / merge_helper_name(),
        macos_dir / merge_helper_name(),
    )

    scripts = staging / "scripts"
    shutil.copytree(project_root / "packaging" / "macos" / "scripts", scripts)
    for name in ("preinstall", "postinstall"):
        _normalize_lf(scripts / name)
        (scripts / name).chmod(0o755)

    # An empty list: install the app as plain files. By default macOS replaces the whole
    # app, which deletes the user's database and settings in Contents/MacOS.
    components = staging / "components.plist"
    components.write_bytes(plistlib.dumps([]))

    host_arch = _macos_host_arch()
    distribution = staging / "distribution.xml"
    distribution.write_text(
        "\n".join(
            [
                '<?xml version="1.0" encoding="utf-8"?>',
                '<installer-gui-script minSpecVersion="2">',
                "    <title>Mycelian</title>",
                (
                    "    <options customize=\"never\" require-scripts=\"false\" "
                    f'hostArchitectures="{host_arch}"/>'
                ),
                "    <choices-outline>",
                '        <line choice="mycelian"/>',
                "    </choices-outline>",
                '    <choice id="mycelian" title="Mycelian" '
                'description="Install Mycelian">',
                '        <pkg-ref id="com.mycelian.app"/>',
                "    </choice>",
                f'    <pkg-ref id="com.mycelian.app" version="{VERSION}" '
                'auth="root">Mycelian-component.pkg</pkg-ref>',
                "</installer-gui-script>",
                "",
            ]
        ),
        encoding="utf-8",
        newline="\n",
    )

    component = staging / "Mycelian-component.pkg"
    progress.update("Running pkgbuild")
    component_result = subprocess.run(
        [
            pkgbuild,
            "--root",
            str(staging / "root"),
            "--component-plist",
            str(components),
            "--identifier",
            "com.mycelian.app",
            "--version",
            VERSION,
            "--install-location",
            "/",
            "--scripts",
            str(scripts),
            str(component),
        ],
        cwd=staging,
    )
    if component_result.returncode != 0:
        raise RuntimeError(
            f"pkgbuild failed with exit code {component_result.returncode}"
        )

    installer = installer_output_dir(project_root) / f"Mycelian-{VERSION}.pkg"
    progress.update("Running productbuild")
    product_result = subprocess.run(
        [
            productbuild,
            "--distribution",
            str(distribution),
            "--package-path",
            str(staging),
            str(installer),
        ],
        cwd=staging,
    )
    if product_result.returncode != 0:
        raise RuntimeError(
            f"productbuild failed with exit code {product_result.returncode}"
        )
    shutil.rmtree(staging, ignore_errors=True)
    return installer


def build_installers(project_root: Path) -> list:
    """Build the installers for the OS this script is running on: one, or several for Linux."""
    if CURRENT_OS == "windows":
        return [build_inno_setup(project_root)]
    if CURRENT_OS == "linux":
        return build_linux_packages(project_root)
    if CURRENT_OS == "macos":
        return [build_macos_pkg(project_root)]
    raise RuntimeError(f"No installer is configured for {CURRENT_OS}")


def _load_packaging_module(name: str):
    """Load packaging/<name>.py (same loader rules as payload.py)."""
    import importlib.util

    path = get_project_root() / "packaging" / f"{name}.py"
    spec = importlib.util.spec_from_file_location(f"mycelian_{name}", path)
    if spec is None or spec.loader is None:
        raise ImportError(f"Cannot load the build module: {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # dataclasses look their module up by name
    spec.loader.exec_module(module)
    return module


def _load_all_platforms_module():
    return _load_packaging_module("all_platforms")


def _load_draft_release_module():
    return _load_packaging_module("draft_release")


ALL_PLATFORMS = ("windows", "macos", "linux")


def _parse_platforms(text: str) -> list:
    names = [name.strip().lower() for name in text.split(",") if name.strip()]
    unknown = [name for name in names if name not in ALL_PLATFORMS]
    if unknown or not names:
        raise argparse.ArgumentTypeError(f"choose from {', '.join(ALL_PLATFORMS)}")
    return [name for name in ALL_PLATFORMS if name in names]


def _parse_args(argv=None):
    parser = argparse.ArgumentParser(
        description="Build Mycelian and its installers for Windows, macOS and Linux"
    )
    parser.add_argument(
        "--local",
        action="store_true",
        help="Build only for this computer's OS, on this computer",
    )
    parser.add_argument(
        "--platforms",
        type=_parse_platforms,
        default=None,
        metavar="LIST",
        help="Build only these on GitHub, for example: windows,linux",
    )
    parser.add_argument(
        "--resume",
        action="store_true",
        help="Collect the last GitHub build instead of starting a new one",
    )
    parser.add_argument(
        "--yes",
        action="store_true",
        help="Don't ask before sending uncommitted changes to a public GitHub repository",
    )
    parser.add_argument(
        "--no-draft",
        action="store_true",
        help="Don't fill in a release draft on GitHub after the build",
    )
    parser.add_argument(
        "--draft-only",
        action="store_true",
        help="Build nothing: fill in the release draft from RELEASE_NOTES.md and Installers/",
    )
    parser.add_argument("--ci-job", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument(
        "--layout",
        choices=("onefile", "folder"),
        default=WINDOWS_LAYOUT_DEFAULT,
        help="Windows only: one Mycelian.exe, or Mycelian.exe plus a runtime folder",
    )
    parser.add_argument(
        "--skip-installer",
        action="store_true",
        help="With --local: copy binaries into the project folder and skip the installer",
    )
    parser.add_argument(
        "--skip-tests",
        action="store_true",
        help="Don't run the test suite before building",
    )
    parser.add_argument(
        "--ignore-test-failures",
        action="store_true",
        help="Keep building when tests fail, without asking",
    )
    return parser.parse_args(argv)


def run_test_gate(args, project_root: Path, ask=input) -> None:
    """Run every test before compiling. On failures, list them and ask whether to build anyway.

    The full report goes to logs/tests/ (see run_tests.py). Exits the build when the
    user says no, or when tests fail in a non-interactive run without --ignore-test-failures.
    """
    if args.skip_tests:
        progress.update("Tests skipped (--skip-tests)")
        return
    if str(project_root) not in sys.path:
        sys.path.insert(0, str(project_root))
    import run_tests

    result = run_tests.run_all_tests(echo=print)
    run_tests.print_report(result)
    if result.ok:
        progress.success()
        return

    if args.ignore_test_failures:
        progress.update("Continuing despite test failures (--ignore-test-failures)")
        return
    if not sys.stdin or not sys.stdin.isatty():
        progress.error("Tests failed. Re-run with --ignore-test-failures to build anyway.")
        sys.exit(1)
    try:
        answer = ask("\nTests did not pass. Continue building anyway? (y/N): ").strip().lower()
    except EOFError:
        answer = ""
    if answer not in ("y", "yes"):
        progress.update("Build cancelled. Fix the failures listed above (details in the log).")
        sys.exit(1)
    progress.update("Continuing the build with failing tests")


def prepare_sources(project_root: Path) -> None:
    """Stamp the version and apply FORCE_TEMPLATE_SETTINGS. Exits when either fails."""
    progress.next_step("Updating version information")
    if not update_version_across_files():
        progress.error("Version update failed")
        sys.exit(1)
    try:
        for line in apply_forced_template_settings(project_root):
            progress.update(f"Resetting for every user: {line}")
    except ForcedSettingsError as e:
        progress.error(f"FORCE_TEMPLATE_SETTINGS in build.py: {e}")
        sys.exit(1)
    progress.success()


def prepare_streamdeck_plugin(project_root: Path) -> None:
    progress.next_step("Building Stream Deck plugin for installer")
    if not build_streamdeck_plugin(project_root):
        progress.error("Stream Deck plugin build failed")
        sys.exit(1)
    progress.success()


def finish_forced_settings(project_root: Path) -> None:
    if clear_forced_template_settings(project_root / "build.py"):
        progress.update(
            "Emptied FORCE_TEMPLATE_SETTINGS in build.py "
            f"(kept for users who skip versions in {FORCED_SETTINGS_FILE.as_posix()})"
        )


def build_ci_job(project_root: Path) -> Path:
    """One platform's part of an all-platform build, on a GitHub build machine.

    The sources arrive stamped and tested, with the Stream Deck plugin built. The updater
    manifest is written by the computer that started the build, once it has every platform.
    """
    remote = _load_all_platforms_module()
    progress.total_steps = 4
    progress.next_step("Checking dependencies")
    ensure_dependencies()
    clean_build()

    progress.next_step("Building executable")
    success, dist_dir = build_executable()
    if not success or not build_merge_helper(project_root, dist_dir):
        raise RuntimeError("PyInstaller failed")
    app_path, _helper = copy_binaries_to_project_root(project_root, dist_dir)
    stage_packaged_binary(project_root, app_path)
    entries, notes = release_binary_entries(project_root)

    progress.next_step("Building installer")
    installers = []
    if CURRENT_OS == "windows" and not (project_root / remote.INNO_SCRIPT).is_file():
        notes.append(f"No Windows installer: {remote.INNO_SCRIPT} is not in the project folder")
    else:
        installers = build_installers(project_root)

    progress.next_step("Packing the result")
    archive = remote.pack_job_result(project_root, CURRENT_OS, VERSION, entries, installers, notes)
    progress.update(f"{archive} ({archive.stat().st_size / (1024 * 1024):.1f} MB)")
    return archive


def _confirm_upload(repo: dict, files: list, stamped, assume_yes: bool, ask=input) -> bool:
    """A public repository shows the temporary branch to anyone while the build runs."""
    unexpected = [name for name in files if name not in stamped]
    if not unexpected or not repo.get("public"):
        return True
    progress.update("These changes are not on GitHub yet. The build uploads them to a temporary")
    progress.update(f"branch of {repo['name']}, which is PUBLIC:")
    for name in unexpected[:40]:
        print(f"      {name}")
    if len(unexpected) > 40:
        print(f"      ... and {len(unexpected) - 40} more")
    if assume_yes:
        return True
    if not sys.stdin or not sys.stdin.isatty():
        progress.error("Commit and push them, or run again with --yes.")
        return False
    try:
        return ask("\nUpload them and build? (y/N): ").strip().lower() in ("y", "yes")
    except EOFError:
        return False


def draft_release(project_root: Path, github, version: str) -> None:
    """Fill in the GitHub release draft. It is never published from here."""
    drafts = _load_draft_release_module()
    output_dir = installer_output_dir(project_root)
    url = drafts.make_draft(
        project_root, github, version, drafts.find_installers(output_dir, version), output_dir,
        github.repository()["default_branch"], progress.update,
    )
    progress.update(f"Draft (only you can see it): {url}")
    progress.update("Before you publish it: commit and push this version with packaged/. The tag is made")
    progress.update("from GitHub's newest commit, and in-app updates download from that tag.")


def _draft_wanted(args, github) -> bool:
    if args.no_draft:
        return False
    if _load_draft_release_module().is_published(github, VERSION):
        progress.update(f"v{VERSION} is already published, so this build makes no release draft.")
        progress.update("For a new release, raise VERSION in build.py first.")
        return False
    return True


def draft_only(project_root: Path) -> None:
    remote = _load_all_platforms_module()
    progress.total_steps = 1
    progress.next_step(f"Filling in the release draft of v{VERSION}")
    repo_name = remote.github_repo(project_root)
    draft_release(project_root, remote.GitHub(repo_name, remote.find_token(project_root, repo_name)), VERSION)
    progress.success()


def build_all_platforms(args, project_root: Path) -> None:
    """Build on GitHub for every OS, then put the results where a local build puts them."""
    remote = _load_all_platforms_module()
    progress.total_steps = 3 if args.resume else 7

    # Everything that can ask a question comes first; after the tests it runs unattended.
    progress.next_step("Checking access to GitHub")
    repo_name = remote.github_repo(project_root)
    github = remote.GitHub(repo_name, remote.find_token(project_root, repo_name))
    if args.resume:
        state = remote.load_state(project_root)
        if state is None:
            raise remote.RemoteBuildError("There is no GitHub build to resume.")
        if state.version != VERSION or state.repo != repo_name:
            raise remote.RemoteBuildError(
                f"The last GitHub build was {state.version}, but build.py says {VERSION}. Start a new build."
            )
        with_draft = _draft_wanted(args, github)
        progress.success(f"Resuming the build of {state.version}")
    else:
        info = github.repository()
        base = remote.public_base(project_root, info["default_branch"])
        payload = [path for path, _action in _load_payload_module().iter_payload_files(project_root)]
        repo = {"name": repo_name, "public": not info.get("private")}
        files = remote.files_to_send(project_root, base, payload)
        if not _confirm_upload(repo, files, remote.STAMPED, args.yes):
            progress.update("Build cancelled. Nothing was uploaded.")
            sys.exit(1)
        with_draft = _draft_wanted(args, github)
        platforms = list(args.platforms or ALL_PLATFORMS)
        if "windows" in platforms and not (project_root / remote.INNO_SCRIPT).is_file():
            progress.update(
                f"{remote.INNO_SCRIPT} is not in this folder: Windows gets the app and updater files, no installer"
            )
        progress.success()

        progress.next_step("Running the test suite")
        run_test_gate(args, project_root)
        prepare_sources(project_root)
        prepare_streamdeck_plugin(project_root)

        progress.next_step("Sending the project to GitHub")
        files = remote.files_to_send(project_root, base, payload)
        branch, commit = remote.push_snapshot(project_root, base, files, VERSION, platforms, WINDOWS_LAYOUT)
        state = remote.RunState(repo_name, branch, commit, VERSION, platforms)
        abandoned = remote.load_state(project_root)
        remote.save_state(project_root, state)
        if abandoned:  # failed or interrupted, and no longer resumable
            progress.update("Removing the previous unfinished build from GitHub")
            remote.clean_up(project_root, github, abandoned, progress.update)
        progress.success(f"Temporary branch: {branch}")

    progress.next_step(f"Building on GitHub: {', '.join(state.platforms)}")
    try:
        remote.wait_for_run(github, state, progress.update, lambda s: remote.save_state(project_root, s))
    except KeyboardInterrupt:
        progress.update("The build keeps running on GitHub. Collect it with: build.py --resume")
        raise
    progress.success()

    progress.next_step("Collecting the results")
    results = remote.collect(project_root, github, state, progress.update)
    installers = remote.install_results(project_root, results, installer_output_dir(project_root))
    manifest_path = write_update_manifest(project_root, {r.os_name: r.entries for r in results})
    progress.update(f"Updater manifest: {manifest_path}")
    for installer in installers:
        progress.update(f"Installer: {installer}")
    for result in results:
        for note in result.notes:
            progress.update(f"Note: {note}")
    hidden = remote.ignored_release_files(project_root, state.platforms)
    if hidden:
        progress.update(f"{len(hidden)} files in packaged/ match .gitignore. Commit with: git add -f packaged")
    finish_forced_settings(project_root)
    progress.update("Removing the build and its files from GitHub")
    remote.clean_up(project_root, github, state, progress.update)
    shutil.rmtree(project_root / remote.WORK_DIR, ignore_errors=True)
    progress.success()

    if with_draft:
        progress.total_steps += 1
        progress.next_step("Filling in the release draft")
        try:
            draft_release(project_root, github, VERSION)
        except Exception as e:  # the build itself is done and safe
            progress.error(f"The build is fine, but the release draft isn't ready: {e}")
            progress.update("Your release notes are unchanged. Try again with: build.py --draft-only")
            sys.exit(1)
        progress.success()
    progress.summary()


def main():
    """Main build function"""
    global WINDOWS_LAYOUT
    args = _parse_args()
    WINDOWS_LAYOUT = getattr(args, "layout", WINDOWS_LAYOUT_DEFAULT) or WINDOWS_LAYOUT_DEFAULT
    progress.total_steps = (6 if args.skip_installer else 7) + 1

    print(f"Mycelian Build Script v{VERSION} - {CURRENT_OS.upper()}")
    print("=" * 50)

    # Check if we're in the right directory
    project_root = get_project_root()
    main_py = project_root / "main.py"
    if not main_py.exists():
        progress.error(f"main.py not found in {project_root}")
        progress.update("Please run this script from the project root directory")
        sys.exit(1)

    if args.ci_job or args.draft_only or not args.local:
        try:
            if args.draft_only:
                draft_only(project_root)
            elif args.ci_job:
                build_ci_job(project_root)
            else:
                build_all_platforms(args, project_root)
        except KeyboardInterrupt:
            progress.error("Build interrupted by user")
            sys.exit(1)
        except Exception as e:
            progress.error(f"{'Release draft' if args.draft_only else 'Build'} failed: {e}")
            if type(e).__name__ not in ("RemoteBuildError", "NotOnGitHub", "DraftError"):
                import traceback

                traceback.print_exc()
            sys.exit(1)
        return

    # Step 1: every component is tested before anything is compiled
    progress.next_step("Running the test suite")
    run_test_gate(args, project_root)

    # macOS-specific requirements check
    if CURRENT_OS == "macos":
        progress.update("Checking macOS requirements...")
        try:
            import subprocess

            result = subprocess.run(
                ["xcode-select", "-p"], capture_output=True, text=True
            )
            if result.returncode != 0:
                progress.error("Xcode command line tools not found!")
                progress.update("Install with: xcode-select --install")
                progress.update("Then agree to license with: sudo xcodebuild -license")
                response = input("Continue anyway? (y/N): ").strip().lower()
                if response != "y":
                    progress.update("Build cancelled.")
                    sys.exit(1)
        except FileNotFoundError:
            progress.error("xcode-select command not found")
            progress.update("Please install Xcode command line tools")
            sys.exit(1)

    try:
        # Step 2: Ensure dependencies
        progress.next_step("Checking dependencies")
        ensure_dependencies()
        progress.success()

        # Step 3: Clean previous builds
        progress.next_step("Cleaning build artifacts")
        clean_build()
        progress.success()

        # Step 4: Update version across files
        prepare_sources(project_root)

        # Step 5: Build Stream Deck plugin into sd_plugin for the installer
        prepare_streamdeck_plugin(project_root)

        # Step 6: Build executable and the template config merge helper
        progress.next_step("Building executable")
        success, dist_dir = build_executable()
        if not success:
            progress.error("Build failed")
            sys.exit(1)
        progress.update("Building template config merge helper")
        if not build_merge_helper(project_root, dist_dir):
            progress.error("merge_template_configs build failed")
            sys.exit(1)
        progress.success()

        # Step 7: Copy binaries where the installers expect them
        progress.next_step("Copying binaries into the project folder")
        app_path, helper_path = copy_binaries_to_project_root(project_root, dist_dir)
        progress.update(f"App: {app_path}")
        progress.update(f"Merge helper: {helper_path}")
        progress.update("Publishing packaged binary for the updater")
        publish_packaged_release(project_root, app_path)
        post_build_tasks(dist_dir)
        progress.success()

        # Step 8: OS installer
        if args.skip_installer:
            progress.update("Installer skipped (--skip-installer)")
        else:
            progress.next_step("Building installer")
            for installer in build_installers(project_root):
                progress.update(f"Installer: {installer}")
            progress.success()

        finish_forced_settings(project_root)
        progress.summary()

    except KeyboardInterrupt:
        progress.error("Build interrupted by user")
        sys.exit(1)
    except Exception as e:
        progress.error(f"Build failed: {e}")
        import traceback

        traceback.print_exc()
        sys.exit(1)
    finally:
        # Clean up temporary files
        cleanup_count = 0
        for hook_file in project_root.glob("pyi_rth_*.py"):
            try:
                hook_file.unlink()
                cleanup_count += 1
            except Exception:
                pass
        if cleanup_count > 0:
            progress.update(f"Cleaned up {cleanup_count} temporary files")


if __name__ == "__main__":
    main()
