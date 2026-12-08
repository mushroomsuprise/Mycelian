# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Upgrade the user's Spore Studio templates to the current data feed shape at startup.

A template needs it when its sidecar (``templates/_spore/<name>.spore.json``) still has
old-style feeds (``mapping`` + one ``target``), counter rules, or a counter / data display
stored as a Text mode. Each one is backed up to
``templates/_spore/_backup/<YYYYMMDD-HHMMSS>/`` (sidecar, overlay HTML, Source Settings JSON)
and then saved through :func:`save_pipeline.save_template`, which converts and recompiles it.

Running it again finds nothing to do, so it is safe at every launch.
"""

from __future__ import annotations

import json
import logging
import os
import shutil
import time
from typing import Any, Callable, Dict, List, Optional

logger = logging.getLogger(__name__)

BACKUP_DIRNAME = "_backup"


def _templates_dir() -> str:
    from ..path_utils import get_template_path

    return get_template_path()


def model_needs_upgrade(model: Any) -> bool:
    """True when a sidecar still has something the current Spore Studio converts on save."""
    from .data_feed_registry import is_v2_feed

    if not isinstance(model, dict) or model.get("legacy"):
        return False
    for el in model.get("elements") or []:
        if not isinstance(el, dict):
            continue
        feeds = el.get("data_feed")
        if isinstance(feeds, list) and any(isinstance(f, dict) and not is_v2_feed(f) for f in feeds):
            return True
        counter = el.get("counter") if isinstance(el.get("counter"), dict) else {}
        if counter.get("rules"):
            return True
        mode = str(el.get("text_mode") or "").strip().lower()
        if str(el.get("type") or "").lower() in ("text", "marquee") and mode in ("counter", "data_display"):
            return True
    return False


def templates_needing_upgrade(templates_dir: Optional[str] = None) -> List[Dict[str, Any]]:
    """``[{name, path, model}]`` for each sidecar that :func:`model_needs_upgrade`."""
    folder = os.path.join(templates_dir or _templates_dir(), "_spore")
    found: List[Dict[str, Any]] = []
    try:
        names = sorted(os.listdir(folder))
    except OSError:
        return found
    for filename in names:
        if not filename.endswith(".spore.json"):
            continue
        path = os.path.join(folder, filename)
        try:
            with open(path, "r", encoding="utf-8") as fh:
                model = json.load(fh)
        except (OSError, ValueError):
            continue
        if not model_needs_upgrade(model):
            continue
        name = str(model.get("template_name") or filename[: -len(".spore.json")])
        found.append({"name": name, "path": path, "model": model})
    return found


def _config_path(name: str) -> str:
    from ..template_config_parser import TemplateConfigParser

    return TemplateConfigParser().get_config_path(name)


def _read_json(path: str) -> Any:
    try:
        with open(path, "r", encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return None


def _keep_source_settings(path: str, old: Any) -> None:
    """Saving rebuilds the Source Settings file from the model; put the user's values back."""
    from .save_pipeline import _atomic_write_json, _merge_config

    new = _read_json(path)
    if not isinstance(old, dict) or not isinstance(new, dict):
        return
    merged = _merge_config(new, old)
    if merged != new:
        _atomic_write_json(path, merged)


def _backup(templates_dir: str, name: str, sidecar_path: str, stamp: str) -> str:
    dest = os.path.join(templates_dir, "_spore", BACKUP_DIRNAME, stamp)
    os.makedirs(dest, exist_ok=True)
    sources = [
        sidecar_path,
        os.path.join(templates_dir, f"{name}.html"),
        _config_path(name),
    ]
    for src in sources:
        if os.path.isfile(src):
            shutil.copy2(src, os.path.join(dest, os.path.basename(src)))
    return dest


def upgrade_user_templates(
    templates_dir: Optional[str] = None,
    *,
    save: Optional[Callable[[Dict[str, Any]], Any]] = None,
    clock: Callable[[], float] = time.time,
) -> Dict[str, Any]:
    """Back up and re-save every template that needs it.

    Returns ``{"upgraded": [names], "failed": [{name, error}], "problems": {name: [...]},
    "backup_dir": path or ""}``.
    """
    from .data_feed_registry import feed_problems

    folder = templates_dir or _templates_dir()
    if save is None:
        from .save_pipeline import save_template as save
    result: Dict[str, Any] = {"upgraded": [], "failed": [], "problems": {}, "backup_dir": ""}
    todo = templates_needing_upgrade(folder)
    if not todo:
        return result
    stamp = time.strftime("%Y%m%d-%H%M%S", time.localtime(clock()))
    for row in todo:
        name = row["name"]
        row["model"].setdefault("template_name", name)
        try:
            result["backup_dir"] = _backup(folder, name, row["path"], stamp)
            config_path = _config_path(name)
            old_config = _read_json(config_path)
            saved = save(row["model"])
            _keep_source_settings(config_path, old_config)
            model = saved if isinstance(saved, dict) else row["model"]
            result["upgraded"].append(name)
            found = [p for p in feed_problems(model) if p.get("severity") == "error"]
            if found:
                result["problems"][name] = found
        except Exception as exc:  # one broken template must not stop the others
            logger.warning("Spore Studio: couldn't upgrade %s: %s", name, exc, exc_info=True)
            result["failed"].append({"name": name, "error": str(exc)})
    return result


def notify_upgrade_result(result: Dict[str, Any]) -> None:
    """One notification that lists what was converted (and what needs a look)."""
    from ..notification_engine import nav_actions_main_tab, nav_spore_template, notify

    upgraded = list(result.get("upgraded") or [])
    failed = list(result.get("failed") or [])
    problems = dict(result.get("problems") or {})
    if not upgraded and not failed:
        return
    lines = [f"{name}: converted" for name in upgraded]
    for name, rows in problems.items():
        lines += [f"{name}: {p.get('element')}/{p.get('feed')}: {p.get('message')}" for p in rows]
    lines += [f"{row['name']}: not converted ({row['error']})" for row in failed]
    if result.get("backup_dir"):
        lines.append(f"Backups: {result['backup_dir']}")
    details = "\n".join(lines)
    needs_look = sorted(set(problems) | {row["name"] for row in failed})
    if len(upgraded) == 1 and not failed:
        title = f"“{upgraded[0]}” now uses the new rules"
    else:
        title = f"{len(upgraded)} Spore templates now use the new rules"
    message = "Spore Studio converted their rules to the Source → Filter → Value → Action setup. "
    message += "A backup of each is in templates/_spore/_backup."
    if needs_look:
        shown = ", ".join(needs_look[:5]) + (f" and {len(needs_look) - 5} more" if len(needs_look) > 5 else "")
        message += f" Please check: {shown}."
    target = needs_look[0] if len(needs_look) == 1 else (upgraded[0] if len(upgraded) == 1 else "")
    notify(
        message,
        type="warning" if needs_look else "success",
        source="spore_studio",
        title=title,
        hint="Open a template in Spore Studio to see its rules (Behavior tab)." if not needs_look
        else "Open these in Spore Studio; the rule window shows what needs fixing.",
        details=details,
        actions=nav_spore_template(target) if target else nav_actions_main_tab("Spore Studio"),
        dedupe_key="spore:feed_upgrade",
    )


def run_startup_upgrade() -> Dict[str, Any]:
    """Startup entry point: upgrade, notify, never raise."""
    try:
        result = upgrade_user_templates()
    except Exception as exc:
        logger.error("Spore Studio feed upgrade failed: %s", exc, exc_info=True)
        return {"upgraded": [], "failed": [], "problems": {}, "backup_dir": ""}
    try:
        notify_upgrade_result(result)
    except Exception as exc:
        logger.error("Spore Studio feed upgrade notice failed: %s", exc, exc_info=True)
    return result
