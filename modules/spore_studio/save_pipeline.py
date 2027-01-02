#!/usr/bin/env python3
# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""
Orchestrate Spore Studio template lifecycle: Create, Save, Delete.

Preview overrides, asset listings, and event registry are read-only.
"""

from __future__ import annotations

import json
import logging
import os
import re
import shutil
from typing import Any, Dict, List, Optional, Tuple

from . import template_codegen, template_parser_back, template_versions
from ..overlay_names import own_events, rewrite, rewrite_code, rewrite_strings, saved_data_paths
from ..path_utils import (
    ensure_directory_exists,
    get_assets_path,
    get_template_path,
)
from ..template_config_parser import TemplateConfigParser

logger = logging.getLogger(__name__)

# Public JSON fields always rewritten from the editor model on save (not merged
# from prior Source Settings values).
_CODEGEN_OWNED_CONFIG_VALUE_IDS = frozenset({"DesignWidth", "DesignHeight"})


def _is_codegen_owned_config_value(el_id: str) -> bool:
    """
    Config field ids whose ``value`` must follow the Spore model on save.

    Counter/data-display ``*_format`` fields are authored in Spore Studio;
    preserving stale Source Settings values breaks runtime tokens like
    ``{min}`` and ``{max}`` in OBS.
    """
    if el_id in _CODEGEN_OWNED_CONFIG_VALUE_IDS:
        return True
    return str(el_id).endswith("_format")


# First-party overlays: excluded from Spore Studio's picker and non-deletable.
SPORE_STUDIO_PROTECTED_TEMPLATES = frozenset({"activity_feed", "source_controls", "stream_health", "queue_dock",
                                              "ads_dock"})


# Names that would conflict with built-in Flask routes or our own helpers.
_RESERVED_TEMPLATE_NAMES = {
    "static",
    "assets",
    "api",
    "debug",
    "default_assets",
    "_spore_studio_editor",
}

# Words of letters/digits/_/- separated by single spaces ("game roulette").
_TEMPLATE_NAME_RE = re.compile(r"^[A-Za-z0-9_-]+(?: [A-Za-z0-9_-]+)*$")

# Windows can't make files or folders with these names (also not as "con.html").
WINDOWS_DEVICE_NAMES = frozenset({"con", "prn", "aux", "nul"} | {f"{d}{n}" for d in ("com", "lpt") for n in range(10)})
MAX_NAME_LENGTH = 80

# Element ids become HTML ids, JSON config ids and Jinja / JavaScript names.
_ELEMENT_ID_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def _clone(value: Any) -> Any:
    """Deep-clone a JSON-compatible value via roundtrip."""
    try:
        return json.loads(json.dumps(value))
    except (TypeError, ValueError):
        return value


def _merge_element_arrays(new_arr: list, old_arr: list) -> list:
    """
    Vendored copy of ``merge_template_configs.merge_element_arrays``.

    The standalone installer script is not bundled with the frozen exe,
    so we keep a small private copy here. Behavior matches the upstream
    implementation: new structure wins, user-tuned ``value`` fields are
    transferred from old by ``id``, and id-less rows (separators) are
    taken from new verbatim.
    """
    if not isinstance(new_arr, list) or not isinstance(old_arr, list):
        return _clone(new_arr)

    new_has_ids = any(isinstance(el, dict) and "id" in el for el in new_arr)
    old_has_ids = any(isinstance(el, dict) and "id" in el for el in old_arr)
    if not (new_has_ids and old_has_ids):
        return _clone(new_arr)

    old_by_id: Dict[str, Dict[str, Any]] = {}
    for el in old_arr:
        if isinstance(el, dict) and "id" in el:
            key = str(el["id"])
            old_by_id.setdefault(key, el)

    result: list = []
    for new_el in new_arr:
        if isinstance(new_el, dict) and "id" in new_el:
            merged = _clone(new_el)
            old_el = old_by_id.get(str(new_el["id"]))
            if old_el is not None:
                el_id = str(new_el["id"])
                if (
                    "value" in old_el
                    and "value" in merged
                    and not _is_codegen_owned_config_value(el_id)
                ):
                    merged["value"] = _clone(old_el["value"])
                if "elements" in merged and "elements" in old_el:
                    merged["elements"] = _merge_element_arrays(
                        merged["elements"], old_el["elements"]
                    )
            result.append(merged)
        else:
            result.append(_clone(new_el))
    return result


def _merge_config(new_obj: Any, old_obj: Any) -> Any:
    """
    Vendored copy of ``merge_template_configs.merge_config``.

    The new config is the authoritative structure. User-customized ``value``
    fields and nested element arrays are transferred from ``old_obj`` where
    matching keys/ids are found.
    """
    if not isinstance(new_obj, dict) or not isinstance(old_obj, dict):
        return _clone(new_obj)

    result = _clone(new_obj)
    for key in list(result.keys()):
        if key not in old_obj:
            continue
        new_val = result[key]
        old_val = old_obj[key]
        if key == "value":
            result[key] = _clone(old_val)
        elif isinstance(new_val, list) and isinstance(old_val, list):
            result[key] = _merge_element_arrays(new_val, old_val)
        elif isinstance(new_val, dict) and isinstance(old_val, dict):
            result[key] = _merge_config(new_val, old_val)
    return result


class SporeStudioError(Exception):
    """Raised for user-facing save / create failures."""


class SavedDataError(SporeStudioError):
    """The counters an overlay keeps couldn't come along, so it wasn't renamed."""


def check_name(name: Any) -> str:
    """
    Normalize and validate a template name.

    Allowed characters: letters, digits, underscore, hyphen, and single spaces
    between words. Names must not start with an underscore (those are
    reserved for boilerplate folders).
    """
    if not isinstance(name, str):
        raise SporeStudioError("Template name must be a string.")
    cleaned = name.strip()
    if not cleaned:
        raise SporeStudioError("Template name cannot be empty.")
    if not _TEMPLATE_NAME_RE.match(cleaned):
        raise SporeStudioError(
            "Template name may only contain letters, numbers, spaces, '_' and '-'."
        )
    if cleaned.startswith("_"):
        raise SporeStudioError("Template name cannot start with '_'.")
    if cleaned.lower() in _RESERVED_TEMPLATE_NAMES:
        raise SporeStudioError(f"'{cleaned}' is reserved.")
    return cleaned


def validate_new_name(name: Any) -> str:
    """:func:`_validate_name` for a template that is made, copied or renamed.

    Stricter, because files with this name have to work on every system. Templates that already have
    such a name keep working.
    """
    cleaned = _validate_name(name)
    if cleaned.lower() in WINDOWS_DEVICE_NAMES:
        raise SporeStudioError(f"Windows doesn't allow files named '{cleaned}'. Pick another name.")
    if len(cleaned) > MAX_NAME_LENGTH:
        raise SporeStudioError(f"That name is too long. Use at most {MAX_NAME_LENGTH} characters.")
    return cleaned


def _validate_name(name: str) -> str:
    """:func:`check_name`, and not the web address of a scene."""
    cleaned = check_name(name)
    from .containers import container_route_exists

    if container_route_exists(cleaned):
        raise SporeStudioError(f"'{cleaned}' is already the web address of a scene. Pick another name.")
    return cleaned


def _atomic_write(path: str, content: str) -> None:
    _write_together([(path, content)])


def _write_together(files: List[Tuple[str, str]]) -> None:
    """Replace several files, all of them or none: when one can't be written the others stay as they were."""
    replaced: List[Tuple[str, Optional[bytes]]] = []
    try:
        for path, content in files:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path + ".tmp", "w", encoding="utf-8") as fh:
                fh.write(content)
        for path, _content in files:
            before = None
            if os.path.isfile(path):
                with open(path, "rb") as fh:
                    before = fh.read()
            os.replace(path + ".tmp", path)
            replaced.append((path, before))
    except Exception:
        for path, before in replaced:
            try:
                if before is None:
                    os.remove(path)
                else:
                    with open(path, "wb") as fh:
                        fh.write(before)
            except OSError:
                logger.warning("Could not put %s back after a failed save", path, exc_info=True)
        for path, _content in files:
            try:
                os.remove(path + ".tmp")
            except OSError:
                pass
        raise


def _atomic_write_json(path: str, obj: Dict[str, Any]) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp_path = path + ".tmp"
    with open(tmp_path, "w", encoding="utf-8") as fh:
        json.dump(obj, fh, indent=4, ensure_ascii=False)
    os.replace(tmp_path, path)


def _load_existing_html(template_name: str) -> Optional[str]:
    path = get_template_path(f"{template_name}.html")
    if not os.path.isfile(path):
        return None
    try:
        with open(path, "r", encoding="utf-8") as fh:
            return fh.read()
    except OSError as e:
        logger.warning("Could not read existing template %s: %s", path, e)
        return None


def _rewrite_copied_strings(obj: Any, copy_from: str, new_name: str) -> Any:
    """Point a copied model's asset URLs and counter paths at the new template."""
    return rewrite_strings(obj, {copy_from: new_name})


def _validate_legacy_name(name: Any) -> str:
    """Legacy templates keep their file names (spaces and all); only refuse paths."""
    cleaned = str(name or "").strip()
    if not cleaned or cleaned.startswith("_") or any(part in cleaned for part in ("/", "\\", "..")):
        raise SporeStudioError("That legacy template name isn't valid.")
    if not os.path.isfile(get_template_path(f"{cleaned}.html")):
        raise SporeStudioError(f"There is no template named '{cleaned}' to save.")
    return cleaned


def _compile(model: Dict[str, Any], existing_html: Optional[str]) -> Tuple[str, Dict[str, Any]]:
    """Compile, turning a malformed value into a readable error (nothing is written yet)."""
    try:
        return template_codegen.compile_model(model, existing_html=existing_html)
    except (TypeError, ValueError, AttributeError, KeyError, OverflowError) as exc:
        logger.warning("Spore Studio couldn't compile %s", model.get("template_name"), exc_info=True)
        raise SporeStudioError(
            f"Spore Studio couldn't build the overlay from these settings ({type(exc).__name__}: {exc}). "
            "Check the values you changed last."
        ) from exc


def compile_as(
    source_name: str, new_name: str, config: Dict[str, Any], html_text: Optional[str], *, copy_of: bool
) -> Tuple[Dict[str, Any], str, Dict[str, Any]]:
    """Build the Spore Studio template ``source_name`` under ``new_name``: ``(model, html, config)``.

    The one way to rename and to copy (``copy_of``) a template; nothing is written. ``config`` and
    ``html_text`` are the source's files. What was changed in Source Settings is kept.
    """
    model = template_parser_back.parse_existing(source_name)
    for key in (template_parser_back.EDITOR_SESSION, "legacy"):
        model.pop(key, None)
    names = {source_name: new_name}
    events = own_events(model, source_name, new_name)
    model = rewrite(model, names, events, fresh=copy_of)
    model["template_name"] = new_name
    if model.get("alert_system") not in ("queue", "instant"):
        model["alert_system"] = "queue"
    html_text, new_config = _compile(model, rewrite_code(html_text, names, events) if html_text else None)
    _carry_config(new_config, rewrite(config, names, events, fresh=copy_of))
    return model, html_text, new_config


def _carry_config(new_config: Dict[str, Any], old_config: Dict[str, Any]) -> None:
    """Values and hand-written parts of ``old_config`` that the compiler doesn't know about."""
    old_rows = {str(r["id"]): r for r in old_config.get("elements") or [] if isinstance(r, dict) and "id" in r}
    for row in new_config.get("elements") or []:
        old = old_rows.get(str(row.get("id"))) if isinstance(row, dict) else None
        # The title follows the new name, unless the user typed one (the model has that).
        if old is None or row["id"] == "TemplateTitle":
            continue
        row.update({key: old[key] for key in ("value", "transparent") if key in old})
    made = {str(r.get("id")) for r in new_config.get("elements") or [] if isinstance(r, dict)}
    new_config.setdefault("elements", []).extend(r for key, r in old_rows.items() if key not in made)
    _carry_outputs(new_config, old_config)
    for key, part in old_config.items():
        new_config.setdefault(key, part)


def move_saved_data(model: Optional[Dict[str, Any]], old_name: str, new_name: str) -> None:
    """Copy the counters, goals and timers an overlay keeps to where it looks under its new name.

    The old ones stay. Raises before anything is written when one can't be read: the overlay would
    start from zero under its new name.
    """
    from .. import database_manager

    found: Dict[str, Any] = {}
    for old_path, new_path in saved_data_paths(model, old_name, new_name).items():
        data, ok = database_manager.get_data_checked(old_path)
        if not ok:
            raise SavedDataError(f"The saved counters of '{old_name}' couldn't be read, so nothing was changed.")
        if data:
            found[new_path] = data
    for new_path, data in found.items():
        if not database_manager.set_data(new_path, data):
            raise SavedDataError(f"The saved counters of '{old_name}' couldn't be copied, so it wasn't renamed.")


def repoint_other_templates(old_name: str, new_name: str, events: Dict[str, str]) -> List[str]:
    """Make rules, pictures and shared counters in other templates follow a rename.

    Returns the names of the templates that couldn't be changed.
    """
    failed: List[str] = []
    names = {old_name: new_name}
    for name in list_spore_templates()[0]:
        if name == new_name:
            continue
        saved = template_parser_back.load_sidecar(name)
        if saved is None or rewrite(saved, names, events) == saved:
            continue
        try:
            before = template_versions.revision(name)
            model = template_parser_back.parse_existing(name)
            model.pop(template_parser_back.EDITOR_SESSION, None)
            save_template(rewrite(model, names, events), keep_earlier=False)
            template_versions.note_moved(before, template_versions.revision(name))
        except Exception:
            logger.warning("Could not point %s at %s", name, new_name, exc_info=True)
            failed.append(name)
    return failed


def forget_saved_data(model: Optional[Dict[str, Any]], template_name: str) -> None:
    """Delete the counters, goals and timers a deleted overlay kept, so a new one starts from zero.

    Counters that another template shares stay.
    """
    from .. import database_manager

    paths = list(saved_data_paths(model, template_name, ""))
    counters = f"{template_name}/counters"
    try:
        for name in list_spore_templates()[0]:
            if name != template_name and f'"{counters}"' in json.dumps(template_parser_back.load_sidecar(name), ensure_ascii=False):
                paths.remove(counters)
                break
        for path in paths:
            database_manager.delete_data(path)
    except Exception:
        logger.warning("Could not delete the saved counters of %s", template_name, exc_info=True)


def _is_handwritten_template(template_name: str) -> bool:
    """An existing overlay Spore Studio didn't write (saving a Spore model would replace it)."""
    html_path = get_template_path(f"{template_name}.html")
    if not os.path.isfile(html_path):
        return False
    if template_parser_back.load_sidecar(template_name) is not None:
        return False
    try:
        with open(html_path, "r", encoding="utf-8") as fh:
            return "SPORE_STUDIO:dom-begin" not in fh.read()
    except OSError:
        return False


def _check_element_ids(model: Dict[str, Any]) -> None:
    """Refuse ids the overlay can't use, before anything is written."""
    bad: List[str] = []
    seen: Dict[str, int] = {}
    for el in model.get("elements") or []:
        if not isinstance(el, dict):
            continue
        el_id = str(el.get("id") or "")
        if not _ELEMENT_ID_RE.match(el_id):
            bad.append(el_id or "(empty)")
        seen[el_id] = seen.get(el_id, 0) + 1
    if bad:
        shown = ", ".join(f"'{b}'" for b in bad[:5]) + (" and more" if len(bad) > 5 else "")
        raise SporeStudioError(
            f"Element IDs can only use letters, numbers and _, and can't start with a number: {shown}. "
            "Rename them in Properties → Element."
        )
    dupes = [k for k, n in seen.items() if n > 1]
    if dupes:
        raise SporeStudioError(f"Two elements share the ID '{dupes[0]}'. Each element needs its own ID.")


def _shared_field_names(config: Dict[str, Any]) -> List[str]:
    """Source Settings fields that are in ``config`` more than once."""
    ids = [str(row["id"]) for row in config.get("elements") or [] if isinstance(row, dict) and row.get("id")]
    return sorted({i for i in ids if ids.count(i) > 1})


def _check_field_names(template_name: str, model: Dict[str, Any], json_config: Dict[str, Any]) -> None:
    """Refuse two blocks that share a Source Settings field: one would show the other's value.

    A field is called ``<block>_<property>``, so "subs" and "subs_label" both have a
    ``subs_label_color``. A template that was already saved like that can still be saved.
    """
    shared = _shared_field_names(json_config)
    if not shared:
        return
    derive = template_codegen._derived_json_config
    saved = template_parser_back.load_sidecar(template_name)
    known = _shared_field_names(derive(_clone(saved))) if saved else []
    base = {k: v for k, v in model.items() if k not in ("elements", "streamdeck_options", "dynamic_controls")}
    for field in shared:
        if field in known:
            continue
        owners = [
            str(el["id"]) for el in model.get("elements") or []
            if isinstance(el, dict) and any(
                isinstance(row, dict) and row.get("id") == field
                for row in derive(dict(base, elements=[_clone(el)])).get("elements") or [])
        ]
        if len(owners) > 1:
            raise SporeStudioError(
                f"The blocks '{owners[0]}' and '{owners[1]}' would share the setting '{field}', so one would show "
                f"the other's value. Give '{max(owners[:2], key=len)}' another name."
            )


def compile_preview_draft(model: Dict[str, Any]) -> Tuple[str, Dict[str, Any]]:
    """
    Compile an in-memory editor model to (html, json_config) for live preview.

    Does not write to disk. Raises SporeStudioError on invalid model or legacy
    templates (no codegen path).
    """
    if not isinstance(model, dict):
        raise SporeStudioError("Editor model must be a JSON object.")
    if model.get("legacy"):
        raise SporeStudioError("Live draft preview is only for Spore templates.")
    template_name = _validate_name(model.get("template_name") or "")
    _check_element_ids(model)
    existing = _load_existing_html(template_name)
    return _compile(model, existing)


def ensure_template_assets_folder(template_name: str) -> str:
    """
    Make sure ``assets/{template_name}/`` exists and return the absolute path.

    Uses :func:`get_assets_path` so behavior matches the rest of the
    codebase regardless of whether we are running from source or frozen.
    """
    assets_dir = get_assets_path()
    ensure_directory_exists(assets_dir)
    template_dir = os.path.join(assets_dir, template_name)
    ensure_directory_exists(template_dir)
    return template_dir


def _refresh_web_engine_routes(template_name: Optional[str] = None) -> bool:
    """Ask the running web engine to register routes for any new template.

    Returns False (after telling the user) when the overlay server could not
    pick up the change, so OBS may keep serving the old version or a 404.
    """
    try:
        from .. import web_engine as web_engine_module
    except Exception as e:
        logger.debug("web_engine import skipped during route refresh: %s", e)
        return True
    inst = getattr(web_engine_module, "web_engine_instance", None)
    if inst is None:
        return True
    try:
        inst.register_routes()
        return True
    except Exception as e:
        logger.warning("Failed to refresh web engine routes: %s", e)
        try:
            from ..notification_engine import nav_spore_template, notify

            name = str(template_name or "").strip()
            notify(
                (
                    f"\u201c{name}\u201d was saved, but its OBS address may still show the old "
                    "version (or nothing, if it's new)."
                    if name
                    else "The template change is on disk, but OBS may still show the old version."
                ),
                type="warning",
                source="overlay_server",
                title="The overlay server didn't pick up the change",
                hint="Refresh the browser source in OBS. If it still looks old, restart Mycelian.",
                details=f"register_routes: {type(e).__name__}: {e}",
                actions=nav_spore_template(name) if name else None,
                dedupe_key="spore:route_refresh",
                dedupe_cooldown_sec=300,
            )
        except Exception:
            logger.debug("Could not show the route refresh warning", exc_info=True)
        return False


# Canvas size limits for a new template (same as the DesignWidth / DesignHeight fields).
_DESIGN_MIN_PX = 50
_DESIGN_MAX_W = 7680
_DESIGN_MAX_H = 4320


def _clamp_design_size(value: Any, default: int, maximum: int) -> int:
    """Whole pixels in ``_DESIGN_MIN_PX..maximum``; ``default`` when ``value`` isn't a number."""
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    if number != number or number in (float("inf"), float("-inf")):
        return default
    return max(_DESIGN_MIN_PX, min(maximum, int(number)))


def create_template(
    name: str,
    *,
    alert_system: str = "queue",
    copy_from: Optional[str] = None,
    design_width: int = 800,
    design_height: int = 200,
) -> Dict[str, Any]:
    """
    Stamp a new Spore Studio template (HTML + JSON + sidecar + asset folder).

    Args:
        name: The desired template name. Must be unique within
            ``templates/``.
        alert_system: ``queue`` or ``instant``. Selects the boilerplate.
        copy_from: Optional name of an existing Spore Studio template to
            clone. When set, the new template's editor model is a deep
            copy of ``copy_from``'s sidecar with the name updated.
        design_width: Initial canvas width in pixels (clamped to 50..7680).
        design_height: Initial canvas height in pixels (clamped to 50..4320).
            A copy keeps the source's alert system and size instead.

    Returns:
        The newly-created editor model.

    Raises:
        SporeStudioError: when validation fails or the template already exists.
    """
    template_name = validate_new_name(name)
    from .containers import APP_PAGES

    if template_name.lower() in APP_PAGES:
        raise SporeStudioError(f"'{template_name}' is a page of Mycelian. Pick another name.")
    if alert_system not in ("queue", "instant"):
        raise SporeStudioError(
            f"alert_system must be 'queue' or 'instant', got '{alert_system}'."
        )

    html_path = get_template_path(f"{template_name}.html")
    if os.path.exists(html_path):
        raise SporeStudioError(f"Template '{template_name}' already exists.")
    existing_assets = os.path.join(get_assets_path(), template_name)
    if os.path.isdir(existing_assets) and os.listdir(existing_assets):
        # A folder left from something else; deleting the template later would remove it.
        raise SporeStudioError(
            f"assets/{template_name} already exists and isn't empty. Pick another name, "
            "or move that folder first."
        )

    if copy_from:
        copy_from = _validate_name(copy_from)
        if not template_parser_back.load_sidecar(copy_from):
            raise SporeStudioError(
                f"Cannot copy from '{copy_from}': it is not a Spore Studio template."
            )
        model, html_text, json_config = compile_as(
            copy_from, template_name, _read_config(copy_from), _load_existing_html(copy_from), copy_of=True
        )

        src_assets = os.path.join(get_assets_path(), copy_from)
        dst_assets = os.path.join(get_assets_path(), template_name)
        if os.path.isdir(src_assets):
            # The folder can be there already, but only empty (checked above).
            shutil.copytree(src_assets, dst_assets, dirs_exist_ok=True)
        _write_template(template_name, model, html_text, json_config)
        _forget_kept_work(template_name)
        return model
    else:
        model = {
            "template_name": template_name,
            "alert_system": alert_system,
            "design": {
                "width": _clamp_design_size(design_width, 800, _DESIGN_MAX_W),
                "height": _clamp_design_size(design_height, 200, _DESIGN_MAX_H),
            },
            "duration_seconds": 5,
            "queued": False,
            "elements": [],
            "rules_version": 2,
            "advanced_js": "",
            "streamdeck_options": {"description": "", "actions": {}},
            "dynamic_controls": {"elements": []},
        }

    ensure_template_assets_folder(template_name)
    save_template(model)
    _forget_kept_work(template_name)
    return model


def _forget_kept_work(template_name: str) -> None:
    """A new template doesn't get the earlier versions and unsaved work of an older one with its name."""
    from . import earlier_versions, unsaved_work

    earlier_versions.forget(template_name)
    unsaved_work.drop(unsaved_work.TEMPLATE, template_name)


def _resolve_model_path(el: Dict[str, Any], dotted: str) -> Any:
    """
    Walk a dotted path inside a model element (e.g. ``"props.font_size"``).

    Returns ``None`` when any segment is missing — callers treat that as
    "no edit to apply" and leave the JSON config field untouched.
    """
    cur: Any = el
    for segment in dotted.split("."):
        if not isinstance(cur, dict):
            return None
        cur = cur.get(segment)
    return cur


def _resolved_legacy_binding_value(
    el: Dict[str, Any],
    model_path: str,
    design: Dict[str, Any],
) -> Any:
    """
    Compute the value to write back to the JSON config for one binding.

    For position/size, the editor model always stores the rendered
    top-left coordinates. When the original template anchored the
    element to ``bottom`` / ``right`` we have to invert the value
    against the design canvas size before writing it back, otherwise
    the next render would jump.
    """
    anchor = el.get("legacy_anchor") or {}
    raw = _resolve_model_path(el, model_path)
    if raw is None:
        return None

    if model_path == "position.y" and anchor.get("y") == "bottom":
        height = _resolve_model_path(el, "size.h")
        try:
            return int(
                round(
                    float(design.get("height") or 0) - float(raw) - float(height or 0)
                )
            )
        except (TypeError, ValueError, OverflowError):
            return raw
    if model_path == "position.x" and anchor.get("x") == "right":
        width = _resolve_model_path(el, "size.w")
        try:
            return int(
                round(float(design.get("width") or 0) - float(raw) - float(width or 0))
            )
        except (TypeError, ValueError, OverflowError):
            return raw
    return raw


def legacy_edited_values(model: Dict[str, Any]) -> Dict[str, Any]:
    """``{"element|property|Source Settings field": value}`` that a legacy editor model holds (see below).

    Several properties can write to one field (a wheel's width and height are its size), so each is
    listed by itself: only the one that was changed may be saved.
    """
    design = model.get("design") or {}
    values: Dict[str, Any] = {}
    for el in model.get("elements") or []:
        if not isinstance(el, dict):
            continue
        eid = el.get("id")
        props = el.get("props") or {}
        if eid and "value" in props:
            values[f"{eid}|props.value|{eid}"] = props["value"]

        bindings = el.get("legacy_bindings") or {}
        if isinstance(bindings, dict):
            for model_path, field_id in bindings.items():
                if not field_id:
                    continue
                value = _resolved_legacy_binding_value(el, model_path, design)
                if value is None:
                    continue
                values[f"{eid}|{model_path}|{field_id}"] = value
    return values


# In what save_template returns: the editor has to load the template again to show what was saved.
RELOAD_EDITOR = "reload_editor"


def _save_legacy_template(
    model: Dict[str, Any], template_name: str, session: Optional[str] = None
) -> Dict[str, Any]:
    """
    Persist value edits for a legacy template without touching its HTML.

    Legacy templates are hand-authored HTML files with no
    ``.spore.json`` sidecar; their structure is loaded into the editor
    in one of two ways:

    * **JSON-only** (``legacy_source == "json_config"``): one synthetic
      element per id'd JSON config field. Edits arrive on
      ``el.props.value`` and write back to ``entry.value`` by element
      ``id``.
    * **HTML-parsed** (``legacy_source == "html_parsed"``): synthetic
      elements with a ``legacy_bindings`` map. Each map entry is
      ``"position.x" -> "TitleLeft"`` etc. — we resolve the dotted
      path on the model and write the value to the matching JSON
      config field, applying inverse anchoring for bottom/right
      positioned elements so the JSON value stays semantically correct.

    On save we must NOT regenerate the HTML (that would clobber
    hand-authored JS / animations) and we must NOT write a sidecar
    (the template would silently become a Spore Studio template on
    the next load). Only the public JSON config is touched, and in it only
    what was changed in the editor: the rest may have been changed elsewhere
    since the template was opened.
    """
    parser = TemplateConfigParser()
    json_path = parser.get_config_path(template_name)
    if not os.path.isfile(json_path):
        raise SporeStudioError(
            f"Legacy template '{template_name}' has no JSON config to update."
        )

    try:
        with open(json_path, "r", encoding="utf-8") as fh:
            config = json.load(fh)
    except (OSError, json.JSONDecodeError) as e:
        raise SporeStudioError(f"Could not read legacy config {json_path}: {e}") from e

    shown = legacy_edited_values(model)
    opened = template_parser_back.editor_values(session) or {}
    edited_values = {
        key.split("|", 2)[2]: value for key, value in shown.items() if key not in opened or opened[key] != value
    }
    # The editor still shows the old value in the other properties of a changed field.
    reload_editor = any(
        value != edited_values.get(key.split("|", 2)[2], value) for key, value in shown.items()
    )

    raw_elements = config.get("elements")
    if isinstance(raw_elements, list):
        for entry in raw_elements:
            if not isinstance(entry, dict):
                continue
            eid = entry.get("id")
            if eid and str(eid) in edited_values:
                entry["value"] = edited_values[str(eid)]

    _atomic_write_json(json_path, config)
    if session:
        template_parser_back.remember_editor_values(session, shown)
    _refresh_web_engine_routes(template_name)
    if reload_editor:
        model[RELOAD_EDITOR] = True
    return model


def _read_config(template_name: str) -> Dict[str, Any]:
    """The Source Settings file as it is on disk, {} without one. Raises when it can't be read."""
    path = TemplateConfigParser().get_config_path(template_name)
    if not os.path.isfile(path):
        return {}
    try:
        with open(path, "r", encoding="utf-8") as fh:
            config = json.load(fh)
    except (OSError, ValueError) as e:
        raise SporeStudioError(f"Could not read the settings of '{template_name}': {e}") from e
    return config if isinstance(config, dict) else {}


def _carry_handwritten_outputs(json_path: str, new_config: Dict[str, Any]) -> None:
    """
    Keep ``outputs`` entries a person wrote by hand when the config is regenerated.

    Entries codegen produced carry ``generated: true`` and are rebuilt from the
    model on every save, so a deleted or renamed widget drops its old output.
    """
    try:
        with open(json_path, "r", encoding="utf-8") as fh:
            old = json.load(fh)
    except (OSError, ValueError):
        return
    _carry_outputs(new_config, old)


def _carry_outputs(new_config: Dict[str, Any], old: Any) -> None:
    old_outputs = old.get("outputs") if isinstance(old, dict) else None
    if not isinstance(old_outputs, dict):
        return
    kept = {
        key: _clone(row)
        for key, row in old_outputs.items()
        if isinstance(row, dict) and not row.get("generated")
    }
    if not kept:
        return
    merged = new_config.setdefault("outputs", {})
    for key, row in kept.items():
        merged.setdefault(key, row)


def _changed_elsewhere(
    template_name: str, shown: Dict[str, Any], session: Optional[str], *, overwrite: bool = False
) -> Dict[str, Any]:
    """Source Settings values that were changed outside the editor and not in it.

    ``shown`` is what the editor has now. It is compared with what the editor had when it opened or
    last saved the template, or else with what Spore Studio saved last. ``overwrite``: values that
    another Spore Studio window saved don't count, only later changes in Source Settings.
    """
    try:
        on_disk = template_parser_back.saved_settings_values(template_name)
    except OSError as e:
        raise SporeStudioError(
            f"The current settings of '{template_name}' couldn't be read, so nothing was saved: {e}"
        ) from e
    if not on_disk:
        return {}
    before = template_parser_back.editor_values(session)
    by_spore_studio: Dict[str, Any] = {}
    if before is None or overwrite:
        saved = template_parser_back.load_sidecar(template_name)
        by_spore_studio = template_parser_back.source_settings_values(saved) if saved else {}
    if before is None:
        before = by_spore_studio
    return {
        fid: on_disk[fid]
        for fid, value in shown.items()
        if fid in on_disk and fid in before and value == before[fid] and on_disk[fid] != value
        and not (overwrite and on_disk[fid] == by_spore_studio.get(fid))
    }


def _tell_kept_changes(template_name: str, kept: Dict[str, Any], json_config: Dict[str, Any]) -> None:
    """Say once that the overlay has Source Settings changes the open editor doesn't show yet."""
    saved = template_parser_back.load_sidecar(template_name)
    known = template_parser_back.source_settings_values(saved) if saved else {}
    labels = {str(r["id"]): str(r.get("label") or r["id"]) for r in json_config.get("elements") or []
              if isinstance(r, dict) and "id" in r}
    new = [labels.get(fid, fid) for fid, value in kept.items() if known.get(fid) != value]
    if not new:
        return
    try:
        from ..notification_engine import nav_spore_template, notify

        notify(
            f"These were changed in Source Settings while the template was open here: {', '.join(new[:3])}"
            f"{'…' if len(new) > 3 else ''}. The overlay keeps those changes.",
            type="info",
            source="spore_studio",
            title=f"Kept the Source Settings changes in \u201c{template_name}\u201d",
            hint="Open the template again in Spore Studio to see them there.",
            details=", ".join(new),
            actions=nav_spore_template(template_name),
        )
    except Exception:
        logger.debug("Could not show the kept changes notice", exc_info=True)


def save_template(
    model: Dict[str, Any], loaded_revision: Optional[str] = None, *, overwrite: bool = False, keep_earlier: bool = True
) -> Dict[str, Any]:
    """
    Save an editor model to disk.

    ``loaded_revision``: the version the editor started from (``template_versions.revision``).
    When the disk has another one, nothing is written and ``template_versions.ChangedElsewhere``
    is raised, so a save never silently replaces what another window saved. ``overwrite``: the user
    chose to replace it.

    ``keep_earlier``: the replaced layout goes to Template settings → Earlier versions. Not for changes
    the app makes by itself.

    For Spore Studio (non-legacy) templates this writes:

    * ``templates/{name}.html``
    * ``templates/template_configs/{name}.json``
    * ``templates/_spore/{name}.spore.json``
    * ``assets/{name}/`` (created if missing)

    For legacy templates (``model["legacy"]`` is truthy) only the public
    JSON config is updated — see :func:`_save_legacy_template`.

    The public JSON config is always regenerated from the editor model on
    save. Values changed in Source Settings are pulled into the model when the
    template is opened (``template_parser_back._hydrate_source_settings_edits``),
    so the editor shows them and this save keeps them. Values changed there
    while the template was open in the editor are pulled in here
    (:func:`_changed_elsewhere`), unless the editor changed the same field.

    Returns:
        The model as written (with name/alert_system normalized).
    """
    if not isinstance(model, dict):
        raise SporeStudioError("Editor model must be a JSON object.")

    if model.get("legacy"):
        template_name = _validate_legacy_name(model.get("template_name"))
    else:
        template_name = _validate_name(model.get("template_name") or "")
        if not overwrite:
            template_versions.check(template_name, loaded_revision)
        if template_name.lower() in SPORE_STUDIO_PROTECTED_TEMPLATES:
            raise SporeStudioError(f"'{template_name}' is a built-in overlay and can't be saved from Spore Studio.")
        if _is_handwritten_template(template_name):
            raise SporeStudioError(
                f"'{template_name}' wasn't made in Spore Studio. Reopen it, or create a new template."
            )
        _check_element_ids(model)
    alert_system = model.get("alert_system") or "queue"
    if alert_system not in ("queue", "instant"):
        alert_system = "queue"

    model = dict(model)
    session = model.pop(template_parser_back.EDITOR_SESSION, None)
    model["template_name"] = template_name
    model["alert_system"] = alert_system

    # duration_seconds stays what the user chose; the overlay config gets
    # max(choice, minimum from layout), so removing a long binding lets it drop again.

    if model.get("legacy"):
        return _save_legacy_template(model, template_name, session)

    from .data_feed_registry import (
        migrate_counter_rules,
        migrate_legacy_element_types,
        migrate_model_feeds,
    )

    migrate_model_feeds(model)
    migrate_legacy_element_types(model)
    migrate_counter_rules(model)

    existing_html = _load_existing_html(template_name)
    from .template_codegen import migrate_rules

    migrate_rules(model, existing_html)
    shown: Dict[str, Any] = {}
    kept: Dict[str, Any] = {}
    pulled: List[str] = []
    try:
        shown = template_parser_back.source_settings_values(model)
        kept = _changed_elsewhere(template_name, shown, session, overwrite=overwrite)
        pulled = template_parser_back.pull_values(model, kept)
    except (TypeError, ValueError, AttributeError, KeyError, OverflowError):
        logger.debug("No values to compare for %s", template_name, exc_info=True)  # _compile says why
    html_text, json_config = _compile(model, existing_html)
    for row in json_config.get("elements") or []:
        # A field without a place in the model lives in the settings file only.
        if isinstance(row, dict) and row.get("id") in kept and row["id"] not in pulled:
            row["value"] = kept[row["id"]]

    _carry_handwritten_outputs(TemplateConfigParser().get_config_path(template_name), json_config)
    if session:
        _check_field_names(template_name, model, json_config)
    if session and pulled:
        _tell_kept_changes(template_name, {fid: kept[fid] for fid in pulled}, json_config)
    if keep_earlier and model != template_parser_back.load_sidecar(template_name):
        from . import earlier_versions

        earlier_versions.keep(template_name)
    _write_template(template_name, model, html_text, json_config)
    if session:
        template_parser_back.remember_editor_values(session, shown)
    return model


def _write_template(template_name: str, model: Dict[str, Any], html_text: str, json_config: Dict[str, Any]) -> None:
    """Write every file of a compiled template and let the overlay server know."""
    json_path = TemplateConfigParser().get_config_path(template_name)
    html_path = get_template_path(f"{template_name}.html")
    try:
        ensure_template_assets_folder(template_name)
        _write_together([
            (html_path, html_text),
            (json_path, json.dumps(json_config, indent=4, ensure_ascii=False)),
            (template_parser_back._spore_sidecar_path(template_name), json.dumps(model, indent=2, ensure_ascii=False)),
        ])
    except OSError as e:
        raise SporeStudioError(
            "The template's files couldn't be written, so the overlay stays as it was. Check that the disk "
            "isn't full and the templates folder isn't read-only."
        ) from e
    try:
        from .template_outputs import invalidate_cache

        invalidate_cache()
    except Exception:
        logger.debug("Could not refresh template output cache", exc_info=True)

    _refresh_web_engine_routes(template_name)


def check_deletable(name: str) -> str:
    """The cleaned name. Refuses protected or non-Spore templates."""
    template_name = _validate_name(name)
    if template_name.lower() in SPORE_STUDIO_PROTECTED_TEMPLATES:
        raise SporeStudioError(
            f"Template '{template_name}' is protected and cannot be deleted."
        )
    if template_parser_back.load_sidecar(template_name) is None:
        raise SporeStudioError(
            f"'{template_name}' is not a Spore Studio template (no sidecar)."
        )
    return template_name


def delete_template(name: str) -> None:
    """
    Delete a Spore Studio template's HTML, public JSON config, sidecar, and assets for good.

    What the user deletes goes through ``template_bin.delete_template``, which keeps it for a while.
    """
    template_name = check_deletable(name)
    model = template_parser_back.load_sidecar(template_name)

    html_path = get_template_path(f"{template_name}.html")
    parser = TemplateConfigParser()
    json_path = parser.get_config_path(template_name)

    template_parser_back.remove_sidecar(template_name)

    for path in (html_path, json_path):
        try:
            if os.path.isfile(path):
                os.remove(path)
        except OSError as e:
            raise SporeStudioError(f"Could not remove {path}: {e}") from e

    assets_dir = os.path.join(get_assets_path(), template_name)
    if os.path.isdir(assets_dir):
        try:
            shutil.rmtree(assets_dir)
        except OSError as e:
            logger.warning("Could not remove assets directory %s: %s", assets_dir, e)

    forget_saved_data(model, template_name)
    _refresh_web_engine_routes()
    template_versions.tell_deleted(template_name)


def last_edited(names: List[str]) -> Dict[str, float]:
    """``{template: when it was last saved}``, for sorting. In Spore Studio for its own templates."""
    out: Dict[str, float] = {}
    for name in names:
        for path in (template_parser_back._spore_sidecar_path(name), TemplateConfigParser().get_config_path(name),
                     get_template_path(f"{name}.html")):
            try:
                out[name] = os.path.getmtime(path)
                break
            except OSError:
                continue
    return out


def list_spore_templates() -> Tuple[list, list]:
    """
    Enumerate templates by Spore Studio authorship.

    Returns:
        ``(spore_names, legacy_names)`` — each a sorted list of stems.
    """
    template_dir = get_template_path()
    if not os.path.isdir(template_dir):
        return [], []
    spore: list = []
    legacy: list = []
    for entry in sorted(os.listdir(template_dir)):
        if not entry.endswith(".html"):
            continue
        stem = entry[:-5]
        if stem.startswith("_"):
            continue
        if stem.lower() in SPORE_STUDIO_PROTECTED_TEMPLATES:
            continue
        if template_parser_back.load_sidecar(stem) is not None:
            spore.append(stem)
        else:
            legacy.append(stem)
    return spore, legacy
