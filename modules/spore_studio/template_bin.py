# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""The bin: deleted templates and scenes, for 30 days.

Deleting in Spore Studio or Source Settings moves a template's page, settings, layout, media folder,
earlier versions and saved counters into ``data/spore_studio/bin/<id>/``. The home screen ("All
templates") lists them with Restore and Delete for good.

    item.json       {kind, name, deleted_at, size, ...}
    page.html settings.json model.json   a template's files, as far as it had them
    scene.json      a scene
    saved.json      {database path: counters, goals and timers the overlay kept}
    assets/ versions/

The item is complete before anything of the original goes, so a crash in between leaves both.
"""

from __future__ import annotations

import logging
import os
import re
import shutil
import time
from typing import Any, Dict, List, Optional, Tuple

from ..hub_safe_lock import HubSafeLock
from ..overlay_names import own_events, rewrite, rewrite_code, saved_data_paths
from . import kept_files

logger = logging.getLogger(__name__)

KEEP_DAYS = 30
TEMPLATE, SCENE = "template", "scene"

_ID_RE = re.compile(r"^\d{13}$")
_PAGE, _SETTINGS, _MODEL, _SCENE = "page.html", "settings.json", "model.json", "scene.json"

_lock = HubSafeLock()


def _error(text: str) -> Exception:
    from .save_pipeline import SporeStudioError

    return SporeStudioError(text)


def _folder(item_id: str = "") -> str:
    return kept_files.folder("bin", item_id) if item_id else kept_files.folder("bin")


def _ids() -> List[str]:
    try:
        return sorted((e for e in os.listdir(_folder()) if _ID_RE.match(e)), reverse=True)
    except OSError:
        return []


def _new_id(now: float) -> str:
    ids = _ids()
    return f"{max(int(now * 1000), int(ids[0]) + 1 if ids else 0):013d}"


def _size_of(path: str) -> int:
    total = 0
    for base, _dirs, names in os.walk(path):
        for name in names:
            try:
                total += os.path.getsize(os.path.join(base, name))
            except OSError:
                continue
    return total


def _move_folder(source: str, target: str) -> None:
    """Move a folder. One with a file in use (Windows) is copied; the original is then deleted by the caller."""
    try:
        os.rename(source, target)
    except OSError:
        try:
            shutil.copytree(source, target, dirs_exist_ok=True)
        except (OSError, shutil.Error):
            shutil.rmtree(target, ignore_errors=True)
            raise


def _template_files(name: str) -> Dict[str, str]:
    from ..template_config_parser import TemplateConfigParser
    from . import save_pipeline as sp
    from . import template_parser_back as back

    back._migrate_legacy_sidecar(name)
    return {_PAGE: sp.get_template_path(f"{name}.html"), _SETTINGS: TemplateConfigParser().get_config_path(name),
            _MODEL: back._spore_sidecar_path(name)}


def _assets_of(name: str) -> str:
    from .save_pipeline import get_assets_path

    return os.path.join(get_assets_path(), name)


def _saved_data(name: str, model: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    from .. import database_manager

    kept: Dict[str, Any] = {}
    for path in saved_data_paths(model, name, ""):
        data, ok = database_manager.get_data_checked(path)
        if not ok:
            logger.warning("The saved counters at %s couldn't be read for the bin", path)
        elif data:
            kept[path] = data
    return kept


def put_files(name: str, *, now: Optional[float] = None) -> str:
    """Put everything of a template in the bin and return the item's id, "" when there is nothing.

    Its media folder and versions move; the other files are copied, so the caller still deletes
    those. Raises SporeStudioError, with the template as it was, when it doesn't fit.
    """
    from . import earlier_versions

    now = time.time() if now is None else now
    with _lock:
        item_id = _new_id(now)
        folder = _folder(item_id)
        assets, versions = _assets_of(name), earlier_versions.folder_of(name)
        if not os.path.isdir(assets) and not any(os.path.isfile(p) for p in _template_files(name).values()):
            return ""  # deleted meanwhile
        try:
            os.makedirs(folder)
            for target, source in _template_files(name).items():
                if os.path.isfile(source):
                    shutil.copy2(source, os.path.join(folder, target))
            model = kept_files.read_json(os.path.join(folder, _MODEL))
            design = model.get("design") if model and isinstance(model.get("design"), dict) else {}
            kept_files.write_json(os.path.join(folder, "saved.json"), _saved_data(name, model))
            kept_files.write_json(os.path.join(folder, "item.json"), {
                "kind": TEMPLATE, "name": name, "deleted_at": now, "legacy": model is None,
                "blocks": len(model.get("elements") or []) if model else 0, "width": design.get("width"),
                "height": design.get("height"), "size": _size_of(folder) + _size_of(assets)})
            if os.path.isdir(assets):
                _move_folder(assets, os.path.join(folder, "assets"))
        except (OSError, shutil.Error) as exc:
            _put_assets_back(folder, assets)
            shutil.rmtree(folder, ignore_errors=True)
            raise _error(f"“{name}” couldn't be moved to the bin, so nothing was deleted. Check that the disk "
                         "isn't full and that no other program uses its files.") from exc
        if os.path.isdir(versions):
            try:
                _move_folder(versions, os.path.join(folder, "versions"))
            except (OSError, shutil.Error):
                logger.warning("The earlier versions of %s didn't fit in the bin", name, exc_info=True)
    return item_id


def _put_assets_back(folder: str, assets: str) -> None:
    moved = os.path.join(folder, "assets")
    if os.path.isdir(moved) and not os.path.isdir(assets):
        try:
            os.rename(moved, assets)
        except OSError:
            logger.warning("Could not put %s back", assets, exc_info=True)


def delete_template(name: str) -> str:
    """Move a Spore Studio template to the bin. Returns the item's id."""
    from . import save_pipeline as sp
    from . import template_parser_back as back
    from . import unsaved_work

    name = sp.check_deletable(name)
    item_id = put_files(name)
    try:
        sp.delete_template(name)
    except sp.SporeStudioError:
        # A file is in use: everything stays, as if nothing happened.
        folder = _folder(item_id)
        _put_assets_back(folder, _assets_of(name))
        sidecar = back._spore_sidecar_path(name)
        for kept, target in _template_files(name).items():
            source = os.path.join(folder, kept)
            if os.path.isfile(source) and not os.path.isfile(target):
                shutil.copy2(source, target)
        if os.path.isfile(sidecar):
            delete_for_good(item_id)
        raise
    unsaved_work.drop(unsaved_work.TEMPLATE, name)
    clean_up()
    return item_id


def delete_scene(route: str) -> str:
    """Move a scene to the bin. Returns the item's id."""
    from . import containers, unsaved_work

    model = containers.load_container(route)
    if model is None:  # not there, or damaged: the same answer as before there was a bin
        containers.delete_container(route)
        return ""
    now = time.time()
    with _lock:
        item_id = _new_id(now)
        folder = _folder(item_id)
        try:
            os.makedirs(folder)
            kept_files.write_json(os.path.join(folder, _SCENE), model)
            kept_files.write_json(os.path.join(folder, "item.json"), {
                "kind": SCENE, "name": model["name"], "route": model["route"], "deleted_at": now,
                "blocks": len(model["slots"]), "width": model["width"], "height": model["height"],
                "size": _size_of(folder)})
        except OSError as exc:
            shutil.rmtree(folder, ignore_errors=True)
            raise containers.ContainerError("The scene couldn't be moved to the bin, so it wasn't deleted. Check "
                                            "that the disk isn't full.") from exc
    try:
        containers.delete_container(model["route"])
    except containers.ContainerError:
        delete_for_good(item_id)
        raise
    unsaved_work.drop(unsaved_work.SCENE, model["route"])
    clean_up()
    return item_id


def _item(item_id: str) -> Optional[Dict[str, Any]]:
    if not _ID_RE.match(str(item_id or "")):
        return None
    item = kept_files.read_json(os.path.join(_folder(item_id), "item.json"))
    return item if item and item.get("kind") in (TEMPLATE, SCENE) and item.get("name") else None


def listing(now: Optional[float] = None) -> List[Dict[str, Any]]:
    """What can be restored, latest first; ``days_left`` until it goes for good."""
    now = time.time() if now is None else now
    clean_up(now)
    out = []
    for item_id in _ids():
        item = _item(item_id)
        if item is None:
            continue
        gone_at = int(item_id) / 1000 + KEEP_DAYS * 86400
        out.append({**item, "id": item_id, "days_left": max(1, int((gone_at - now) // 86400) + 1)})
    return out


def _free_name(wanted: str) -> str:
    """``wanted``, or the first free ``wanted_2``, ``wanted_3``…"""
    from .containers import APP_PAGES, container_route_exists

    for number in range(1, 1000):
        name = wanted if number == 1 else f"{wanted}_{number}"
        assets = _assets_of(name)
        if (name.lower() not in APP_PAGES and not container_route_exists(name)
                and not any(os.path.exists(path) for path in _template_files(name).values())
                and not (os.path.isdir(assets) and os.listdir(assets))):
            return name
    raise _error("There is no free name for it. Rename or delete a template with this name first.")


def _renamed(item: Dict[str, Any], name: str, folder: str) -> Tuple[Dict[str, Any], str, Optional[Dict[str, Any]]]:
    """The template's ``(settings, page, model)`` under ``name`` and with the renames since it was deleted."""
    from . import save_pipeline as sp

    was = str(item["name"])
    settings = kept_files.read_json(os.path.join(folder, _SETTINGS)) or {}
    model = kept_files.read_json(os.path.join(folder, _MODEL))
    page_file = os.path.join(folder, _PAGE)
    page = ""
    if os.path.isfile(page_file):
        with open(page_file, "r", encoding="utf-8", newline="") as fh:
            page = fh.read()
    steps = kept_files.renames_since(float(item.get("deleted_at") or 0))
    if name != was:
        steps.append(({was: name}, own_events(model or settings, was, name)))
    new_settings, new_model = settings, model
    for names, events in steps:
        new_settings = rewrite(new_settings, names, events)
        new_model = rewrite(new_model, names, events) if new_model else new_model
        page = rewrite_code(page, names, events)
    if new_model is not None and (new_model != model or name != was):
        new_model["template_name"] = name
        page, compiled = sp._compile(new_model, page or None)
        sp._carry_config(compiled, new_settings)
        new_settings = compiled
    elif new_model is None and name != was:
        new_settings["template_name"] = name
    return new_settings, page, new_model


def _restore_saved_data(folder: str, model: Optional[Dict[str, Any]], was: str, name: str) -> bool:
    """Counters, goals and timers come back, except where something else is saved by now."""
    from .. import database_manager

    paths = saved_data_paths(model, was, name) if was != name else {}
    done = True
    for path, data in (kept_files.read_json(os.path.join(folder, "saved.json")) or {}).items():
        target = paths.get(path, path)
        current, ok = database_manager.get_data_checked(target)
        if ok and not current:
            done = bool(database_manager.set_data(target, data)) and done
        elif not ok:
            done = False
    return done


def _restore_template(item_id: str, item: Dict[str, Any]) -> Dict[str, Any]:
    import json

    from . import earlier_versions, unsaved_work
    from . import save_pipeline as sp

    folder = _folder(item_id)
    was = str(item["name"])
    name = _free_name(was)
    settings, page, model = _renamed(item, name, folder)
    places = _template_files(name)
    files = []
    if page:
        files.append((places[_PAGE], page))
    if settings:
        files.append((places[_SETTINGS], json.dumps(settings, indent=4, ensure_ascii=False)))
    if model is not None:
        files.append((places[_MODEL], json.dumps(model, indent=2, ensure_ascii=False)))
    if not files:
        raise _error("Its files in the bin can't be read, so it can't be restored.")
    assets, kept_assets = _assets_of(name), os.path.join(folder, "assets")
    try:
        if os.path.isdir(kept_assets):
            if os.path.isdir(assets):
                os.rmdir(assets)  # only an empty one counts as free
            os.makedirs(os.path.dirname(assets), exist_ok=True)
            _move_folder(kept_assets, assets)
        sp._write_together(files)
    except (OSError, shutil.Error) as exc:
        if os.path.isdir(assets) and not os.path.isdir(kept_assets):
            os.rename(assets, kept_assets)
        raise _error("Its files couldn't be written, so it is still in the bin. Check that the disk isn't full.") from exc
    sp.ensure_template_assets_folder(name)
    counters = _restore_saved_data(folder, model, was, name)
    earlier_versions.forget(name)
    unsaved_work.drop(unsaved_work.TEMPLATE, name)
    kept_versions = os.path.join(folder, "versions")
    if os.path.isdir(kept_versions):
        try:
            target = earlier_versions.folder_of(name)
            os.makedirs(os.path.dirname(target), exist_ok=True)
            _move_folder(kept_versions, target)
        except (OSError, shutil.Error):
            logger.warning("The earlier versions of %s stay behind", name, exc_info=True)
    try:
        from .template_outputs import invalidate_cache

        invalidate_cache()
    except Exception:
        logger.debug("Could not refresh template output cache", exc_info=True)
    sp._refresh_web_engine_routes(name)
    return {"kind": TEMPLATE, "name": name, "was": was, "counters": counters}


def _restore_scene(item_id: str, item: Dict[str, Any]) -> Dict[str, Any]:
    from . import containers

    raw = kept_files.read_json(os.path.join(_folder(item_id), _SCENE))
    if raw is None:
        raise _error("Its file in the bin can't be read, so it can't be restored.")
    was = str(raw.get("route") or item.get("route") or "")
    raw = kept_files.bring_up_to_date(raw, float(item.get("deleted_at") or 0))
    raw["route"] = _free_name(was)
    try:
        model = containers.save_container(raw)
    except (containers.ContainerError, OSError) as exc:
        raise _error(f"The scene couldn't be restored: {exc}") from exc
    return {"kind": SCENE, "name": model["name"], "route": model["route"], "was": was, "counters": True}


def restore(item_id: str) -> Dict[str, Any]:
    """Put an item back: ``{kind, name, was, counters}``. ``name`` differs from ``was`` when that is taken."""
    with _lock:
        item = _item(item_id)
        if item is None:
            raise _error("It isn't in the bin any more.")
        done = (_restore_scene if item["kind"] == SCENE else _restore_template)(item_id, item)
        shutil.rmtree(_folder(item_id), ignore_errors=True)
    return done


def delete_for_good(item_id: str) -> bool:
    """False when some of its files are still there."""
    if not _ID_RE.match(str(item_id or "")):
        return False
    folder = _folder(item_id)
    shutil.rmtree(folder, ignore_errors=True)
    return not os.path.exists(folder)


def clean_up(now: Optional[float] = None) -> None:
    """Items older than 30 days go for good."""
    too_old = int(((time.time() if now is None else now) - KEEP_DAYS * 86400) * 1000)
    for item_id in _ids():
        if int(item_id) < too_old and not delete_for_good(item_id):
            logger.warning("An old item in the bin couldn't be deleted: %s", item_id)
