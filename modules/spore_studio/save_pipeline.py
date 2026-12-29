#!/usr/bin/env python3
# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""
Orchestrate Spore Studio template lifecycle: Create, Save, Delete.

Preview overrides, asset listings, and event registry are read-only.
"""

from __future__ import annotations

import copy
import json
import logging
import os
import re
import shutil
from typing import Any, Dict, List, Optional, Tuple

from . import template_codegen, template_parser_back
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


def _validate_name(name: str) -> str:
    """:func:`check_name`, and not the web address of a scene."""
    cleaned = check_name(name)
    from .containers import container_route_exists

    if container_route_exists(cleaned):
        raise SporeStudioError(f"'{cleaned}' is already the web address of a scene. Pick another name.")
    return cleaned


def _atomic_write(path: str, content: str) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp_path = path + ".tmp"
    with open(tmp_path, "w", encoding="utf-8") as fh:
        fh.write(content)
    os.replace(tmp_path, path)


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
    """Point a copied model's asset URLs and counter paths at the new template.

    Only a whole ``<copy_from>/counters`` path segment moves (``bitsubs/counters`` stays).
    """
    old_asset = f"/assets/{copy_from}/"
    new_asset = f"/assets/{new_name}/"
    # Names can have spaces, so "bar" must not match in "sub bar/counters": only at the start or after "/".
    counters_re = re.compile(r"(?<![^/])" + re.escape(f"{copy_from}/counters") + r"(?=/|$)")
    new_counters = f"{new_name}/counters"

    def walk(value: Any) -> Any:
        if isinstance(value, dict):
            return {k: walk(v) for k, v in value.items()}
        if isinstance(value, list):
            return [walk(v) for v in value]
        if isinstance(value, str):
            return counters_re.sub(new_counters, value.replace(old_asset, new_asset))
        return value

    return walk(obj)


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
    template_name = _validate_name(name)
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
        source_model = template_parser_back.load_sidecar(copy_from)
        if not source_model:
            raise SporeStudioError(
                f"Cannot copy from '{copy_from}': it is not a Spore Studio template."
            )
        model = copy.deepcopy(source_model)
        model["template_name"] = template_name
        model.pop("legacy", None)

        src_assets = os.path.join(get_assets_path(), copy_from)
        dst_assets = os.path.join(get_assets_path(), template_name)
        if os.path.isdir(src_assets) and not os.path.isdir(dst_assets):
            shutil.copytree(src_assets, dst_assets)
        model = _rewrite_copied_strings(model, copy_from, template_name)
        model["template_name"] = template_name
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
    return model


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


def _save_legacy_template(model: Dict[str, Any], template_name: str) -> Dict[str, Any]:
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
    the next load). Only the public JSON config is touched.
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

    design = model.get("design") or {}
    edited_values: Dict[str, Any] = {}
    for el in model.get("elements") or []:
        if not isinstance(el, dict):
            continue
        eid = el.get("id")
        props = el.get("props") or {}
        if eid and "value" in props:
            edited_values[str(eid)] = props["value"]

        bindings = el.get("legacy_bindings") or {}
        if isinstance(bindings, dict):
            for model_path, field_id in bindings.items():
                if not field_id:
                    continue
                value = _resolved_legacy_binding_value(el, model_path, design)
                if value is None:
                    continue
                edited_values[str(field_id)] = value

    raw_elements = config.get("elements")
    if isinstance(raw_elements, list):
        for entry in raw_elements:
            if not isinstance(entry, dict):
                continue
            eid = entry.get("id")
            if eid and str(eid) in edited_values:
                entry["value"] = edited_values[str(eid)]

    _atomic_write_json(json_path, config)
    _refresh_web_engine_routes(template_name)
    return model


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


def save_template(model: Dict[str, Any]) -> Dict[str, Any]:
    """
    Save an editor model to disk.

    For Spore Studio (non-legacy) templates this writes:

    * ``templates/{name}.html``
    * ``templates/template_configs/{name}.json``
    * ``templates/_spore/{name}.spore.json``
    * ``assets/{name}/`` (created if missing)

    For legacy templates (``model["legacy"]`` is truthy) only the public
    JSON config is updated — see :func:`_save_legacy_template`.

    The public JSON config is always regenerated from the editor model on
    save. Prior Source Settings values are not merged back in here, so OBS and
    the in-app settings tab stay aligned with Spore Studio. Instead, values
    changed in Source Settings are pulled into the model when the template is
    opened (``template_parser_back._hydrate_source_settings_edits``), so the
    editor shows them and this save keeps them.

    Returns:
        The model as written (with name/alert_system normalized).
    """
    if not isinstance(model, dict):
        raise SporeStudioError("Editor model must be a JSON object.")

    if model.get("legacy"):
        template_name = _validate_legacy_name(model.get("template_name"))
    else:
        template_name = _validate_name(model.get("template_name") or "")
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
    model["template_name"] = template_name
    model["alert_system"] = alert_system

    # duration_seconds stays what the user chose; the overlay config gets
    # max(choice, minimum from layout), so removing a long binding lets it drop again.

    if model.get("legacy"):
        return _save_legacy_template(model, template_name)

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
    html_text, json_config = _compile(model, existing_html)

    parser = TemplateConfigParser()
    json_path = parser.get_config_path(template_name)
    _carry_handwritten_outputs(json_path, json_config)

    html_path = get_template_path(f"{template_name}.html")
    _atomic_write(html_path, html_text)
    _atomic_write_json(json_path, json_config)
    sidecar_ok = template_parser_back.save_sidecar(template_name, model)
    ensure_template_assets_folder(template_name)
    try:
        from .template_outputs import invalidate_cache

        invalidate_cache()
    except Exception:
        logger.debug("Could not refresh template output cache", exc_info=True)

    _refresh_web_engine_routes(template_name)
    if not sidecar_ok:
        # The overlay HTML/JSON are written, but the editor model is not:
        # the next open would reverse-parse the HTML and could lose layout.
        raise SporeStudioError(
            "The overlay itself was saved, but Spore Studio couldn't write its own copy of "
            "the layout, so it may not reopen correctly. Check that the templates folder "
            "isn't read-only or out of space."
        )
    return model


def delete_template(name: str) -> None:
    """
    Delete a Spore Studio template's HTML, public JSON config, sidecar, and assets.

    Refuses protected or non-Spore templates.
    """
    template_name = _validate_name(name)
    if template_name.lower() in SPORE_STUDIO_PROTECTED_TEMPLATES:
        raise SporeStudioError(
            f"Template '{template_name}' is protected and cannot be deleted."
        )
    if template_parser_back.load_sidecar(template_name) is None:
        raise SporeStudioError(
            f"'{template_name}' is not a Spore Studio template (no sidecar)."
        )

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

    _refresh_web_engine_routes()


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
