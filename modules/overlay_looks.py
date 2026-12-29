# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Looks: colors, fonts and animations for overlays that aren't made in Spore Studio, such as chat and alerts.

An overlay pack can carry a look for them. Only settings that change how an overlay looks count, and
only values its own settings page would accept, so a pack can't switch features or change texts. What
was there before is kept, and :func:`undo` brings it back.
"""

from __future__ import annotations

import json
import logging
import os
import re
import time
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)

HISTORY_PATH = "OverlayLooks/History"
HISTORY_MAX = 10

_STYLE_ID = re.compile(r"Color|BG|Background|Border|Font|Shadow|Radius|Opacity|Padding|Margin|Gap|Animation|Easing|Shimmer|"
                       r"Align|Justify|LineHeight")
_NOT_STYLE_ID = re.compile(r"URL|Image|Video|MediaType|Randomization|^Enable")
_COLOR = re.compile(r"(transparent|inherit|#[0-9a-fA-F]{3,4}|#[0-9a-fA-F]{6}|#[0-9a-fA-F]{8}|(rgb|hsl)a?\([\d.,%\s]{1,40}\))$")
_SHADOW = re.compile(r"[\w\s.,()#%-]{0,160}$")


def _config(name: str) -> Dict[str, Any]:
    """The overlay's settings file, or {} when there is none or it belongs to Spore Studio."""
    from .spore_studio import template_parser_back
    from .template_config_parser import get_shared_parser

    try:
        path = get_shared_parser().get_config_path(name)
        if not os.path.isfile(path) or template_parser_back.load_sidecar(name):
            return {}
        with open(path, "r", encoding="utf-8") as fh:
            config = json.load(fh)
    except (OSError, ValueError):
        return {}
    return config if isinstance(config, dict) and isinstance(config.get("elements"), list) else {}


def _style_elements(config: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
    out = {}
    for element in config.get("elements") or []:
        if not isinstance(element, dict):
            continue
        key, kind = str(element.get("id") or ""), element.get("type")
        if not _STYLE_ID.search(key) or _NOT_STYLE_ID.search(key):
            continue
        if kind in ("color", "number", "select") or (kind == "checkbox" and "Shimmer" in key) or (
                kind == "text" and (key == "Font" or "Shadow" in key)):
            out[key] = element
    return out


def _fonts() -> List[str]:
    from .spore_studio.fonts_registry import list_default_font_files

    return list_default_font_files()


def _accepts(element: Dict[str, Any], value: Any) -> Tuple[bool, Any]:
    kind = element.get("type")
    if kind == "color":
        return isinstance(value, str) and bool(_COLOR.match(value.strip())), str(value).strip()
    if kind == "number":
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not abs(value) < 1e6:
            return False, None
        for bound, pick in (("min", max), ("max", min)):
            if isinstance(element.get(bound), (int, float)):
                value = pick(value, element[bound])
        return True, value
    if kind == "checkbox":
        return isinstance(value, bool), value
    if element.get("options_from") == "fonts" or element.get("id") == "Font":
        return isinstance(value, str) and value in _fonts(), value
    if kind == "select":
        options = [o.get("value") if isinstance(o, dict) else o for o in element.get("options") or []]
        return value in options, value
    return isinstance(value, str) and bool(_SHADOW.match(value)) and "url" not in value.lower(), value


def available() -> List[str]:
    """Overlays on this computer that can have a look, chat and alerts first."""
    from .template_config_parser import get_shared_parser

    names = [n for n in get_shared_parser().get_non_hidden_config_files() if _style_elements(_config(n))]
    return sorted(names, key=lambda n: (n not in ("chat", "alerts"), n.lower()))


def current(name: str) -> Dict[str, Any]:
    """The look an overlay has now: {setting id: value}."""
    return {key: element.get("value") for key, element in _style_elements(_config(name)).items() if "value" in element}


def clean(name: str, look: Any) -> Dict[str, Any]:
    """The part of ``look`` this overlay knows and accepts."""
    elements = _style_elements(_config(name))
    out = {}
    for key, value in (look.items() if isinstance(look, dict) else ()):
        if key in elements:
            fine, value = _accepts(elements[key], value)
            if fine:
                out[key] = value
    return out


def _write(name: str, values: Dict[str, Any]) -> bool:
    from .template_config_parser import get_shared_parser

    config = _config(name)
    for key, element in _style_elements(config).items():
        if key in values:
            element["value"] = values[key]
    return bool(config) and get_shared_parser().save_config(name, config)


def _read_history() -> Tuple[List[Dict[str, Any]], bool]:
    """(the looks applied here, whether they could be read)."""
    from .database_manager import get_data_checked

    data, ok = get_data_checked(HISTORY_PATH)
    items = data.get("items") if isinstance(data, dict) else None
    return [x for x in items or [] if isinstance(x, dict) and isinstance(x.get("before"), dict)], ok


def history() -> List[Dict[str, Any]]:
    """Looks applied here, latest first: ``{"title", "at", "before": {overlay: {setting: value}}}``."""
    return _read_history()[0]


def _keep(items: List[Dict[str, Any]]) -> bool:
    from .database_manager import set_data

    return bool(set_data(HISTORY_PATH, {"items": items[:HISTORY_MAX]}))


def apply(looks: Dict[str, Any], title: str) -> List[str]:
    """Give overlays a look. Saves what they had first; without that nothing changes.

    Returns the overlays that changed. Raises :class:`OSError` when a file can't be written.
    """
    wanted = {name: values for name, values in ((n, clean(n, look)) for n, look in (looks or {}).items()) if values}
    before = {name: {k: v for k, v in current(name).items() if k in values} for name, values in wanted.items()}
    if not wanted:
        return []
    past, ok = _read_history()
    if not ok:
        raise OSError("Your earlier looks couldn't be read, so nothing was changed. Try again in a minute.")
    if not _keep([{"title": str(title)[:80], "at": time.time(), "before": before}, *past]):
        raise OSError("Your current look couldn't be saved, so nothing was changed.")
    for name, values in wanted.items():
        if not _write(name, values):
            for back in before:
                _write(back, before[back])
            _keep(past)
            raise OSError(f"The settings of “{name}” couldn't be written, so nothing was changed.")
    logger.info("Applied the look %r to %s", title, ", ".join(wanted))
    return list(wanted)


def undo() -> Optional[Dict[str, Any]]:
    """Bring back what the latest look replaced. Returns that history entry, or None when there is none.

    Raises :class:`OSError` when the earlier looks can't be read or a file can't be written.
    """
    past, ok = _read_history()
    if not ok:
        raise OSError("Your earlier looks couldn't be read, so nothing was changed. Try again in a minute.")
    if not past:
        return None
    for name, values in past[0]["before"].items():
        if _config(name) and not _write(name, values):
            raise OSError(f"The settings of “{name}” couldn't be written.")
    _keep(past[1:])
    return past[0]
