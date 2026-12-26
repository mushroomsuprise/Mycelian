#!/usr/bin/env python3
# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Install and feed the OBS helper script (``mycelian_overlays.lua``).

The script reloads Mycelian browser sources that opened before Mycelian, for people
who don't use OBS WebSocket. OBS runs Lua scripts itself on every platform, so there
is nothing to compile and nothing to match to an OBS version.

OBS keeps its script list inside each scene collection file and rewrites that file
when it quits. The script is therefore added while OBS is closed: right away, or as
soon as OBS quits. A copy of each file is kept before its first change.
"""

from __future__ import annotations

import json
import logging
import os
import shutil
import threading
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence

from .hub_safe_lock import HubSafeLock

logger = logging.getLogger(__name__)

SCRIPT_NAME = "mycelian_overlays.lua"
STATUS_NAME = "mycelian_overlays_status.json"
_BACKUP_DIR = "obs_scene_backups"
_SCRIPTS_KEY = "scripts-tool"

_files_lock = HubSafeLock()


def helper_dir() -> Path:
    from .obs_browser_docks import mycelian_app_support_dir

    return mycelian_app_support_dir() / "obs_helper"


def script_path() -> Path:
    return helper_dir() / SCRIPT_NAME


def is_installed() -> bool:
    """True once the user installed the helper (it may still wait for OBS to close)."""
    return script_path().is_file()


def _bundled_script() -> Path:
    from .path_utils import get_assets_path

    return Path(get_assets_path(f"default_assets/obs/{SCRIPT_NAME}"))


def _copy_script() -> None:
    source, target = _bundled_script(), script_path()
    data = source.read_bytes()
    if target.is_file() and target.read_bytes() == data:
        return
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(target.name + ".tmp")
    tmp.write_bytes(data)
    os.replace(tmp, target)


def scene_collection_files() -> List[Path]:
    """OBS scene collection files on this computer."""
    from .obs_browser_docks import iter_obs_config_paths

    found: List[Path] = []
    for folder in dict.fromkeys(path.parent for path in iter_obs_config_paths()):
        try:
            found.extend(sorted((folder / "basic" / "scenes").glob("*.json")))
        except OSError:
            continue
    return found


def _is_helper_entry(entry: Any) -> bool:
    path = str(entry.get("path") or "") if isinstance(entry, dict) else ""
    return path.replace("\\", "/").rsplit("/", 1)[-1] == SCRIPT_NAME


def _with_helper(data: Any, wanted: Optional[str]) -> Optional[Dict[str, Any]]:
    """Scene collection *data* with the helper listed (or removed), None if unchanged."""
    if not isinstance(data, dict) or not isinstance(data.get("sources"), list):
        return None
    modules = data.get("modules")
    if modules is None:
        modules = {}
    if not isinstance(modules, dict):
        return None
    scripts = modules.get(_SCRIPTS_KEY)
    if scripts is None:
        scripts = []
    if not isinstance(scripts, list):
        return None
    mine = [entry for entry in scripts if _is_helper_entry(entry)]
    if wanted is None:
        if not mine:
            return None
        updated = [entry for entry in scripts if not _is_helper_entry(entry)]
    else:
        if len(mine) == 1 and mine[0].get("path") == wanted:
            return None
        updated = [entry for entry in scripts if not _is_helper_entry(entry)]
        updated.append({"path": wanted, "settings": {}})
    return {**data, "modules": {**modules, _SCRIPTS_KEY: updated}}


def _update_scene_file(path: Path, wanted: Optional[str]) -> bool:
    path = path.resolve()  # keep a linked file a link
    raw = path.read_bytes()
    updated = _with_helper(json.loads(raw.decode("utf-8-sig")), wanted)
    if updated is None:
        return False
    backup = helper_dir() / _BACKUP_DIR / path.name
    if not backup.exists():
        backup.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, backup)
    text = json.dumps(updated, ensure_ascii=False, indent=4)
    tmp = path.with_name(path.name + ".mycelian-tmp")
    try:
        with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
            fh.flush()
            os.fsync(fh.fileno())
        if path.read_bytes() != raw:
            return False  # something wrote it meanwhile; the next try picks that up
        shutil.copymode(path, tmp)
        os.replace(tmp, path)
    finally:
        try:
            tmp.unlink()
        except OSError:
            pass
    return True


def _obs_running() -> bool:
    from .obs_browser_docks import obs_process_is_running

    return obs_process_is_running()


def _update_scene_files(wanted: Optional[str]) -> int:
    """Change every scene collection; 0 while OBS runs (it would overwrite the change)."""
    changed = 0
    with _files_lock:
        for path in scene_collection_files():
            if _obs_running():
                break
            try:
                changed += bool(_update_scene_file(path, wanted))
            except Exception as exc:
                logger.warning("OBS helper: couldn't update scene collection %s: %s", path.name, exc)
    return changed


def is_registered() -> bool:
    """True when OBS lists the helper in at least one scene collection."""
    for path in scene_collection_files():
        try:
            data = json.loads(path.read_text(encoding="utf-8-sig"))
            scripts = (data.get("modules") or {}).get(_SCRIPTS_KEY) or []
            if any(_is_helper_entry(entry) for entry in scripts):
                return True
        except Exception:
            continue
    return False


def register_if_possible() -> int:
    """Refresh the installed script and list it in OBS. Called at start and when OBS quits."""
    if not is_installed():
        if _removal_pending():
            _update_scene_files(None)
            _finish_removal()
        return 0
    try:
        _copy_script()
    except OSError as exc:
        logger.warning("OBS helper: couldn't update the script: %s", exc)
    changed = _update_scene_files(script_path().as_posix())
    if changed:
        logger.info("OBS helper: added to %s scene collection(s)", changed)
    return changed


def install() -> str:
    """Install the helper. Returns ``ready``, ``waiting`` (OBS must close once) or ``no_obs``."""
    marker = _removal_marker()
    if marker.exists():
        marker.unlink()
    _copy_script()
    register_if_possible()
    if is_registered():
        return "ready"
    return "waiting" if _obs_running() or scene_collection_files() else "no_obs"


def uninstall() -> str:
    """Remove the helper. Returns ``removed`` or ``waiting`` (OBS still lists it until it closes)."""
    for path in (script_path(), helper_dir() / STATUS_NAME):
        try:
            path.unlink()
        except FileNotFoundError:
            pass
    if not is_registered():
        return "removed"
    _removal_marker().write_text("", encoding="utf-8")
    register_if_possible()
    return "waiting" if is_registered() else "removed"


def _removal_marker() -> Path:
    return helper_dir() / "remove_pending"


def _removal_pending() -> bool:
    return _removal_marker().exists()


def _finish_removal() -> None:
    if not is_registered():
        try:
            _removal_marker().unlink()
        except OSError:
            pass


def write_status(payload: Dict[str, Any]) -> bool:
    """Write the status file the script reads. False when it is busy (tried again later)."""
    target = helper_dir() / STATUS_NAME
    tmp = target.with_name(target.name + ".tmp")
    try:
        tmp.write_text(json.dumps(payload, separators=(",", ":")), encoding="utf-8")
        os.replace(tmp, target)
        return True
    except OSError as exc:
        logger.debug("OBS helper: status not written: %s", exc)
        return False


def saved_source_routes(port: Any, routes: Iterable[str]) -> List[str]:
    """Mycelian routes of always-open sources in the scene collection OBS used last."""
    from .obs_browser_source_match import overlay_template_route_from_url

    files: List[Path] = []
    for path in scene_collection_files():
        try:
            path.stat()
            files.append(path)
        except OSError:
            continue
    if not files:
        return []
    newest = max(files, key=lambda path: path.stat().st_mtime)
    data = json.loads(newest.read_text(encoding="utf-8-sig"))
    known = list(routes)
    found: List[str] = []
    for source in data.get("sources") or []:
        settings = source.get("settings") if isinstance(source, dict) else None
        if not isinstance(settings, dict) or source.get("id") != "browser_source":
            continue
        if settings.get("shutdown") or settings.get("is_local_file"):
            continue
        route = overlay_template_route_from_url(settings.get("url"), int(port), known)
        if route and route not in found:
            found.append(route)
    return found


def notify_sources_not_loaded(routes: Sequence[str]) -> None:
    names = ", ".join(f"/{route}" for route in list(routes)[:5])
    if len(routes) > 5:
        names += f" and {len(routes) - 5} more"
    try:
        from .notification_engine import nav_actions_settings, notify

        notify(
            f"OBS opened before Mycelian, so these sources may be blank: {names}.",
            type="warning",
            source="obs",
            title="Some overlays didn't load in OBS",
            hint="Turn on OBS WebSocket or install the OBS helper in Settings → OBS, and Mycelian reloads "
                 "them for you from then on. For now, use “Refresh cache of current page” on each source.",
            dedupe_key="obs:sources:not-loaded",
            dedupe_cooldown_sec=3600.0,
            actions=nav_actions_settings("OBS"),
        )
    except Exception as exc:
        logger.debug("OBS source notice failed: %s", exc)


def register_in_background() -> None:
    """``register_if_possible`` off the server thread (reads every scene collection)."""
    if not is_installed() and not _removal_pending():
        return
    threading.Thread(target=register_if_possible, name="MycelianOBSHelper", daemon=True).start()
