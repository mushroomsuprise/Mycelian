#!/usr/bin/env python3
# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""
Round-trip a previously saved Spore Studio template back into the editor model.

Templates that were authored by Spore Studio always have a sibling
``.spore.json`` sidecar — that file IS the editor model and we trust it
verbatim. Legacy / hand-written templates do not have a sidecar; we fall
back to a minimal "advanced mode" model containing just the canvas size
plus an extracted ``advanced_js`` block so the user can still open them in
the editor and tweak the JS without losing the visual layout.
"""

from __future__ import annotations

import glob
import json
import logging
import os
import uuid
from collections import OrderedDict
from typing import Any, Dict, List, Optional, Tuple

from .template_codegen import _sanitize_streamdeck_options, extract_user_js
from .template_reverse_parser import (
    design_size_from_config,
    reverse_parse_legacy,
)
from ..hub_safe_lock import HubSafeLock
from ..path_utils import get_template_path

logger = logging.getLogger(__name__)

# A model handed to the editor carries this key; the editor sends it back on every save.
EDITOR_SESSION = "editor_session"
# {session: {Source Settings field: value the editor shows}}, so a save can tell what was changed
# in the editor from what was changed elsewhere meanwhile.
_editor_values: "OrderedDict[str, Dict[str, Any]]" = OrderedDict()
_editor_values_lock = HubSafeLock()
_MAX_EDITOR_SESSIONS = 100


def remember_editor_values(session: str, values: Dict[str, Any]) -> None:
    """Keep what the editor with this ``session`` shows for the Source Settings fields."""
    with _editor_values_lock:
        _editor_values[session] = values
        _editor_values.move_to_end(session)
        while len(_editor_values) > _MAX_EDITOR_SESSIONS:
            _editor_values.popitem(last=False)


def editor_values(session: Any) -> Optional[Dict[str, Any]]:
    """What :func:`remember_editor_values` kept, None for an unknown session."""
    with _editor_values_lock:
        return _editor_values.get(str(session or ""))


def _start_editor_session(model: Dict[str, Any], values: Dict[str, Any]) -> None:
    model[EDITOR_SESSION] = uuid.uuid4().hex
    remember_editor_values(model[EDITOR_SESSION], values)


def _hydrate_streamdeck_from_public_config(
    template_name: str, sidecar: Dict[str, Any]
) -> None:
    """If the sidecar defines no Stream Deck actions, copy from public JSON."""
    acts_raw = sidecar.get("streamdeck_options")
    if isinstance(acts_raw, dict):
        inner = acts_raw.get("actions")
        if isinstance(inner, dict) and inner:
            return
    try:
        from ..template_config_parser import TemplateConfigParser
    except ImportError:  # pragma: no cover - rare circular/import timing
        return
    parser = TemplateConfigParser()
    cfg_path = parser.get_config_path(template_name)
    if not os.path.isfile(cfg_path):
        return
    try:
        with open(cfg_path, "r", encoding="utf-8") as fh:
            cfg = json.load(fh)
    except (OSError, json.JSONDecodeError):
        return
    if not isinstance(cfg, dict):
        return
    pub = cfg.get("streamdeck_options")
    if not isinstance(pub, dict):
        return
    sanitized = _sanitize_streamdeck_options(pub)
    if not sanitized["description"] and not sanitized["actions"]:
        return
    sidecar["streamdeck_options"] = sanitized


def _hydrate_dynamic_controls_from_public_config(
    template_name: str, sidecar: Dict[str, Any]
) -> None:
    """Copy dynamic_controls from public JSON when absent on the sidecar."""
    if isinstance(sidecar.get("dynamic_controls"), dict):
        return
    try:
        from ..template_config_parser import TemplateConfigParser
    except ImportError:  # pragma: no cover
        return
    parser = TemplateConfigParser()
    cfg_path = parser.get_config_path(template_name)
    if not os.path.isfile(cfg_path):
        return
    try:
        with open(cfg_path, "r", encoding="utf-8") as fh:
            cfg = json.load(fh)
    except (OSError, json.JSONDecodeError):
        return
    if not isinstance(cfg, dict):
        return
    dc = cfg.get("dynamic_controls")
    if isinstance(dc, dict):
        sidecar["dynamic_controls"] = dc


def _hydrate_advanced_js_from_html(template_name: str, sidecar: Dict[str, Any]) -> None:
    """Show the Advanced JS the overlay actually runs.

    The user block in the saved HTML can differ from the sidecar (hand edits, or an older
    sidecar without the code). The editor saves its value over the block, so load what runs.
    """
    html_path = get_template_path(f"{template_name}.html")
    if not os.path.isfile(html_path):
        return
    try:
        with open(html_path, "r", encoding="utf-8") as fh:
            running = extract_user_js(fh.read())
    except OSError as e:
        logger.warning("Could not read %s for its Advanced JS: %s", html_path, e)
        return
    if running and running != str(sidecar.get("advanced_js") or "").strip():
        sidecar["advanced_js"] = running


def _hydrate_canvas_timing_from_public_config(
    template_name: str, sidecar: Dict[str, Any]
) -> None:
    """Copy Duration / Queued from public JSON when absent on the sidecar."""
    if (
        sidecar.get("duration_seconds") is not None
        and sidecar.get("queued") is not None
    ):
        return
    try:
        from ..template_config_parser import (
            TemplateConfigParser,
            _config_element_value,
        )
    except ImportError:  # pragma: no cover
        return
    parser = TemplateConfigParser()
    cfg_path = parser.get_config_path(template_name)
    if not os.path.isfile(cfg_path):
        return
    try:
        with open(cfg_path, "r", encoding="utf-8") as fh:
            cfg = json.load(fh)
    except (OSError, json.JSONDecodeError):
        return
    if not isinstance(cfg, dict):
        return
    if sidecar.get("duration_seconds") is None:
        raw = _config_element_value(cfg, "Duration")
        if raw is not None and raw != "":
            try:
                sidecar["duration_seconds"] = float(raw)
            except (TypeError, ValueError):
                pass
    if sidecar.get("queued") is None:
        q = _config_element_value(cfg, "Queued")
        if q is not None:
            sidecar["queued"] = bool(q)


def _coerce_like(value: Any, current: Any) -> Any:
    """A Source Settings value in the shape the model keeps (8.0 -> 8 for a whole number)."""
    if isinstance(value, float) and value.is_integer() and not isinstance(current, float):
        return int(value)
    return value


def _set_model_path(root: Dict[str, Any], path: Tuple[Any, ...], value: Any) -> bool:
    """Write ``value`` at ``path`` (dict keys / list indexes), creating dicts on the way."""
    node: Any = root
    for i, key in enumerate(path[:-1]):
        nxt = path[i + 1]
        if isinstance(key, int):
            if not isinstance(node, list) or key >= len(node) or not isinstance(node[key], dict):
                return False
            node = node[key]
            continue
        if not isinstance(node, dict):
            return False
        child = node.get(key)
        if isinstance(nxt, int):
            if not isinstance(child, list):
                return False
        elif not isinstance(child, dict):
            child = {}
            node[key] = child
        node = child
    last = path[-1]
    if isinstance(last, int) or not isinstance(node, dict):
        return False
    node[last] = _coerce_like(value, node.get(last))
    return True


def source_settings_values(model: Dict[str, Any]) -> Dict[str, Any]:
    """``{field: value}`` of the Source Settings file that ``model`` compiles to."""
    from .template_codegen import _derived_json_config, _normalize_model_font_families

    model = json.loads(json.dumps(model))
    _normalize_model_font_families(model)
    return _values_by_id(_derived_json_config(model))


def _values_by_id(config: Any) -> Dict[str, Any]:
    rows = config.get("elements") if isinstance(config, dict) else None
    return {
        str(row["id"]): row["value"]
        for row in (rows if isinstance(rows, list) else [])
        if isinstance(row, dict) and "id" in row and "value" in row
    }


def saved_settings_values(template_name: str) -> Dict[str, Any]:
    """``{field: value}`` in the Source Settings file on disk; {} without one or when it is damaged.

    Raises OSError when the file is there but can't be read.
    """
    from ..template_config_parser import TemplateConfigParser

    path = TemplateConfigParser().get_config_path(template_name)
    if not os.path.isfile(path):
        return {}
    with open(path, "r", encoding="utf-8") as fh:
        try:
            return _values_by_id(json.load(fh))
        except ValueError:
            return {}


def pull_values(model: Dict[str, Any], values: Dict[str, Any]) -> List[str]:
    """Put Source Settings ``values`` into the editor model. Returns the fields it has a place for."""
    from .fonts_registry import resolve_font_filename
    from .template_codegen import _normalize_model_font_families, source_settings_field_targets

    if not values:
        return []
    lookup = json.loads(json.dumps(model))
    _normalize_model_font_families(lookup)
    targets = source_settings_field_targets(lookup)
    elements = model.get("elements") if isinstance(model.get("elements"), list) else []
    pulled: List[str] = []
    for fid, value in values.items():
        target = targets.get(fid)
        if target is None:
            continue
        index, path = target
        if str(path[-1]).endswith("font_family") and isinstance(value, str):
            value = resolve_font_filename(value) or value
        if index is None:
            ok = _set_model_path(model, path, value)
        elif index < len(elements) and isinstance(elements[index], dict):
            ok = _set_model_path(elements[index], path, value)
            if ok and path == ("counter", "format"):
                # The counter's format box edits both (editor.js renderCounterSection).
                _set_model_path(elements[index], ("props", "text"), value)
        else:
            ok = False
        if ok:
            pulled.append(fid)
    return pulled


def _hydrate_source_settings_edits(template_name: str, sidecar: Dict[str, Any]) -> None:
    """Pull values changed in Source Settings back into the editor model.

    Every save regenerates the public config from the model, so a value the user changed
    in Source Settings (or a connector wrote) would silently go back on the next save.
    A field whose saved value differs from what the model generates was edited outside
    the editor: the model takes that value, so the editor shows what OBS shows and the
    next save keeps it.
    """
    try:
        on_disk = saved_settings_values(template_name)
    except OSError:
        return
    if not on_disk:
        return
    generated = source_settings_values(sidecar)
    changed = {fid: on_disk[fid] for fid, value in generated.items() if fid in on_disk and on_disk[fid] != value}
    pulled = pull_values(sidecar, changed)
    if pulled:
        logger.info(
            "Spore Studio: %s picked up Source Settings changes: %s",
            template_name,
            ", ".join(pulled),
        )


# Sidecars used to live next to the public JSON in ``template_configs/`` —
# the dual ``.json`` extension caused them to leak into the Source Settings
# dropdown via ``TemplateConfigParser.get_config_files()``. They now live
# under the hidden ``_spore/`` folder (mirrors the existing
# ``_boilerplates/`` convention which is already filtered out by other
# template enumerators).
_LEGACY_SIDECAR_DIR = "template_configs"
_SIDECAR_DIR = "_spore"
_SIDECAR_SUFFIX = ".spore.json"


def _spore_sidecar_path(template_name: str) -> str:
    return get_template_path(
        os.path.join(_SIDECAR_DIR, f"{template_name}{_SIDECAR_SUFFIX}")
    )


def _legacy_sidecar_path(template_name: str) -> str:
    return get_template_path(
        os.path.join(_LEGACY_SIDECAR_DIR, f"{template_name}{_SIDECAR_SUFFIX}")
    )


def _migrate_legacy_sidecar(template_name: str) -> None:
    """
    If a sidecar still lives in the old ``template_configs/`` location,
    move it to the new ``_spore/`` directory. Idempotent: silently does
    nothing when the new path already exists or the legacy path is absent.
    """
    new_path = _spore_sidecar_path(template_name)
    old_path = _legacy_sidecar_path(template_name)
    if os.path.isfile(new_path) or not os.path.isfile(old_path):
        return
    try:
        os.makedirs(os.path.dirname(new_path), exist_ok=True)
        os.replace(old_path, new_path)
        logger.info("Spore sidecar migrated: %s -> %s", old_path, new_path)
    except OSError as e:
        logger.warning(
            "Could not migrate spore sidecar %s -> %s: %s",
            old_path,
            new_path,
            e,
        )


def migrate_all_sidecars() -> int:
    """
    Move every ``*.spore.json`` left in the old ``template_configs/``
    folder into the new ``_spore/`` folder. Returns the count of files
    migrated. Safe to call repeatedly; idempotent when run on an
    already-migrated tree.
    """
    legacy_dir = get_template_path(_LEGACY_SIDECAR_DIR)
    if not os.path.isdir(legacy_dir):
        return 0
    pattern = os.path.join(legacy_dir, f"*{_SIDECAR_SUFFIX}")
    migrated = 0
    for old_path in glob.glob(pattern):
        stem = os.path.basename(old_path)[: -len(_SIDECAR_SUFFIX)]
        if not stem:
            continue
        before = os.path.isfile(_spore_sidecar_path(stem))
        _migrate_legacy_sidecar(stem)
        if not before and os.path.isfile(_spore_sidecar_path(stem)):
            migrated += 1
    return migrated


def load_sidecar(template_name: str) -> Optional[Dict[str, Any]]:
    """Return the ``.spore.json`` sidecar if present, else None."""
    _migrate_legacy_sidecar(template_name)
    path = _spore_sidecar_path(template_name)
    if not os.path.isfile(path):
        return None
    try:
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        if isinstance(data, dict):
            return data
    except (OSError, json.JSONDecodeError) as e:
        logger.warning("Spore sidecar at %s could not be loaded: %s", path, e)
    return None


def design_size(template_name: str) -> Optional[Tuple[int, int]]:
    """Canvas ``(width, height)`` of a Spore Studio template, or None for other templates."""
    if not template_name:
        return None
    model = load_sidecar(template_name)
    design = (model or {}).get("design")
    if not isinstance(design, dict):
        return None
    try:
        width, height = int(float(design.get("width"))), int(float(design.get("height")))
    except (TypeError, ValueError, OverflowError):
        return None
    if width < 1 or height < 1:
        return None
    return width, height


def save_sidecar(template_name: str, model: Dict[str, Any]) -> bool:
    """Write the editor sidecar atomically. Returns True on success."""
    path = _spore_sidecar_path(template_name)
    tmp_path = path + ".tmp"
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(tmp_path, "w", encoding="utf-8") as fh:
            json.dump(model, fh, indent=2, ensure_ascii=False)
        os.replace(tmp_path, path)
        return True
    except OSError as e:
        logger.error("Failed to save spore sidecar %s: %s", path, e)
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
        return False


def remove_sidecar(template_name: str) -> None:
    """Delete ``.spore.json`` sidecar(s) for this template if they exist."""
    _migrate_legacy_sidecar(template_name)
    for path in (
        _spore_sidecar_path(template_name),
        _legacy_sidecar_path(template_name),
    ):
        try:
            if os.path.isfile(path):
                os.remove(path)
        except OSError as e:
            logger.warning("Could not remove sidecar %s: %s", path, e)


_LEGACY_TYPE_MAP = {
    # JSON-config field types → editor element types. Anything not listed
    # collapses to "text" for the editor since the JSON config widget is
    # what actually renders the value in Source Settings.
    "text": "text",
    "textarea": "text",
    "number": "text",
    "select": "text",
    "checkbox": "text",
    "color": "text",
    "switch": "text",
    "toggle": "text",
}


def _synthesize_legacy_elements(template_name: str) -> list:
    """
    Build a list of synthetic editor elements from the public JSON config.

    Walks ``template_configs/{name}.json``'s ``elements`` array. Each
    ``{"type":"separator","label":...}`` row resets the active category;
    every other entry that has an ``id`` becomes one synthetic element
    with ``position``/``size`` set to ``None`` so the editor knows not to
    render it on the canvas. The original JSON entry is kept under
    ``legacy_field`` so the save pipeline can write user edits back to
    the public JSON config without losing per-field metadata
    (description, options, min/max, ...).
    """
    # Late import: TemplateConfigParser belongs to a higher layer and a
    # top-level import would create a circular dependency at package init.
    from ..template_config_parser import TemplateConfigParser

    parser = TemplateConfigParser()
    config_path = parser.get_config_path(template_name)
    if not os.path.isfile(config_path):
        return []
    try:
        with open(config_path, "r", encoding="utf-8") as fh:
            config = json.load(fh)
    except (OSError, json.JSONDecodeError) as e:
        logger.warning("Legacy config %s could not be parsed: %s", config_path, e)
        return []

    raw_elements = config.get("elements")
    if not isinstance(raw_elements, list):
        return []

    out: list = []
    current_category = "Settings"
    for entry in raw_elements:
        if not isinstance(entry, dict):
            continue
        entry_type = str(entry.get("type") or "").lower()
        if entry_type == "separator":
            label = str(entry.get("label") or "").strip()
            if label:
                current_category = label
            continue
        eid = entry.get("id")
        if not eid:
            continue
        out.append(
            {
                "id": str(eid),
                "type": _LEGACY_TYPE_MAP.get(entry_type, "text"),
                "category": current_category,
                "props": {"value": entry.get("value")},
                "legacy_field": entry,
                "position": None,
                "size": None,
                "bindings": [],
            }
        )
    return out


def _has_public_config(template_name: str) -> bool:
    from ..template_config_parser import TemplateConfigParser

    try:
        return os.path.isfile(TemplateConfigParser().get_config_path(template_name))
    except Exception:
        return False


def _warn_damaged_sidecar(template_name: str) -> None:
    """The editor file exists but can't be read, so the template opens in advanced mode."""
    try:
        from ..notification_engine import nav_spore_template, notify

        notify(
            "Its Spore Studio layout file couldn't be read, so it opened as a legacy template "
            "(advanced mode). The overlay itself is unchanged.",
            type="warning",
            source="spore_studio",
            title=f"\u201c{template_name}\u201d opened in advanced mode",
            hint="Restore the .spore.json file from a backup if you have one. Saving now only "
            "updates its settings, not the layout.",
            details=_spore_sidecar_path(template_name),
            actions=nav_spore_template(template_name),
            dedupe_key=f"spore:sidecar_damaged:{template_name}",
            dedupe_cooldown_sec=600,
        )
    except Exception:
        logger.debug("Could not show the damaged sidecar warning", exc_info=True)


def parse_existing(template_name: str) -> Dict[str, Any]:
    """
    Build a usable editor model for ``template_name``.

    Resolution order:

    1. If a ``.spore.json`` sidecar exists, return it verbatim.
    2. Else try the HTML reverse parser. When the legacy template has
       absolutely-positioned descendants with ``id`` attributes the
       parser produces synthetic elements with real ``position`` /
       ``size`` and a ``legacy_bindings`` map back to the JSON-config
       field IDs that drive each property. The model is flagged
       ``legacy=True`` so the editor renders the elements on the canvas
       (because positions are non-null) but the save pipeline still
       skips HTML codegen — only JSON-config field values are written
       back, never the hand-authored HTML.
    3. Fall back to the JSON-only synthesizer
       (:func:`_synthesize_legacy_elements`) — produces position-less
       Outline entries, same as before.
    """
    sidecar = load_sidecar(template_name)
    if sidecar is None and os.path.isfile(_spore_sidecar_path(template_name)):
        _warn_damaged_sidecar(template_name)
    if sidecar is not None:
        sidecar.setdefault("template_name", template_name)
        sidecar.setdefault("alert_system", sidecar.get("alert_system", "queue"))
        sidecar.setdefault("design", {"width": 800, "height": 200})
        sidecar.setdefault("elements", [])
        sidecar.setdefault("advanced_js", "")
        _hydrate_advanced_js_from_html(template_name, sidecar)
        sidecar.setdefault("streamdeck_options", {"description": "", "actions": {}})
        sidecar["streamdeck_options"] = _sanitize_streamdeck_options(
            sidecar.get("streamdeck_options")
        )
        _hydrate_streamdeck_from_public_config(template_name, sidecar)
        _hydrate_canvas_timing_from_public_config(template_name, sidecar)
        _hydrate_dynamic_controls_from_public_config(template_name, sidecar)
        sidecar.setdefault("dynamic_controls", {"elements": []})
        # Older models wire data per widget; give each block an explicit data_feed.
        try:
            from .data_feed_registry import (
                migrate_bindings_to_feeds,
                migrate_counter_rules,
                migrate_legacy_element_types,
                migrate_model_feeds,
            )

            # Feeds first, while text_mode still says what the old widget was.
            migrate_model_feeds(sidecar)
            migrate_legacy_element_types(sidecar)
            migrate_counter_rules(sidecar)
            # Old rules (bindings) become rules on the feed model.
            migrate_bindings_to_feeds(sidecar)
        except Exception as e:  # pragma: no cover - migration must not block loading
            logger.warning("Data feed migration failed for %s: %s", template_name, e)
        try:
            _hydrate_source_settings_edits(template_name, sidecar)
        except Exception as e:  # must not block loading
            logger.warning("Could not read Source Settings changes for %s: %s", template_name, e)
        try:
            _start_editor_session(sidecar, source_settings_values(sidecar))
        except Exception as e:  # a model that doesn't compile still opens, so it can be fixed
            logger.warning("Could not note what %s looks like now: %s", template_name, e)
        return sidecar

    html_path = get_template_path(f"{template_name}.html")
    if not os.path.isfile(html_path) and not _has_public_config(template_name):
        # Nothing on disk: don't hand the editor an empty "legacy" model that
        # looks like a real template (it was renamed or deleted).
        raise FileNotFoundError(f"No template named '{template_name}' ({html_path})")
    advanced_js = ""
    if os.path.isfile(html_path):
        try:
            with open(html_path, "r", encoding="utf-8") as fh:
                advanced_js = extract_user_js(fh.read())
        except OSError as e:
            logger.warning("Could not read legacy template %s: %s", html_path, e)

    positioned: Optional[list] = None
    try:
        positioned = reverse_parse_legacy(template_name)
    except Exception as e:  # pragma: no cover - parser is best-effort
        logger.warning(
            "Reverse parser failed for %s: %s",
            template_name,
            e,
        )
        positioned = None

    from .save_pipeline import legacy_edited_values

    if positioned:
        design_w, design_h = design_size_from_config(template_name)
        model = {
            "template_name": template_name,
            "alert_system": "queue",
            "design": {"width": design_w, "height": design_h},
            "elements": positioned,
            "advanced_js": advanced_js,
            "legacy": True,
            "legacy_source": "html_parsed",
        }
        _start_editor_session(model, legacy_edited_values(model))
        return model

    model = {
        "template_name": template_name,
        "alert_system": "queue",
        "design": {"width": 800, "height": 200},
        "elements": _synthesize_legacy_elements(template_name),
        "advanced_js": advanced_js,
        "legacy": True,
        "legacy_source": "json_config",
    }
    _start_editor_session(model, legacy_edited_values(model))
    return model
