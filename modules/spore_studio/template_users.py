# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""What uses a template, a scene or a media file, for the question before deleting it.

Each answer is a list of ``{"what", "names", "note"}``, ready to show: "Scenes: Main, Ending".
Stream profiles only switch connectors and alerts on and off, so a template reaches them through
those. Mycelian can't see which keys a Stream Deck has, only which ones the template offers.
"""

from __future__ import annotations

import json
import logging
from typing import Any, Callable, Dict, Iterable, List, Optional
from urllib.parse import quote, unquote

from ..overlay_names import APP_EVENTS, own_events, rewrite

logger = logging.getLogger(__name__)

Use = Dict[str, Any]

_ALERTS = {"bits": "Bits", "subs": "Subs", "giftsubs": "Gift subs", "donations": "Donations", "raids": "Raids",
           "streaks": "Watch streaks", "hypetrain": "Hype train", "follows": "Follows", "points": "Channel points"}


def _use(what: str, names: Iterable[str], note: str = "") -> List[Use]:
    found = list(dict.fromkeys(str(n).strip() for n in names if str(n or "").strip()))
    return [{"what": what, "names": found, "note": note}] if found else []


def _all(name: str, checks: Iterable[Callable[[], List[Use]]]) -> List[Use]:
    """Every check's answer. One that fails is left out: it must not stand in the way of deleting."""
    out: List[Use] = []
    for check in checks:
        try:
            out += check()
        except Exception:
            logger.warning("Could not find everything that uses %s", name, exc_info=True)
    return out


def _scenes(name: str) -> List[Use]:
    from .containers import list_container_models

    return _use("Scenes", [m.get("name") or m.get("route") for m in list_container_models()
                           if any(s.get("template") == name for s in m.get("slots") or [])])


def _model(name: str) -> Dict[str, Any]:
    from .template_parser_back import load_sidecar
    from .template_versions import _config

    return load_sidecar(name) or _config(name) or {}


def _connectors(name: str, events: Iterable[str]) -> List[Use]:
    from ..connector_manager import get_manager

    wanted, events = name.strip().casefold(), set(events)

    def is_it(value: Any) -> bool:
        return isinstance(value, str) and value.strip().casefold() == wanted

    found = []
    for connector in get_manager().get_all_connectors().values():
        parts = (connector.trigger, *(connector.actions or []))
        if (any(is_it(getattr(p, key, None)) for p in parts for key in ("template", "template_name"))
                or any(getattr(p, "event_name", None) in events for p in parts)
                or any(c.field == "template" and is_it(c.value) for c in getattr(connector.trigger, "conditions", None) or [])):
            found.append(connector.name)
    return _use("Connectors", found)


def _alerts(name: str) -> List[Use]:
    from .. import alert_template_ties as ties

    manager = ties._manager()
    return _use("Alerts that it shows", [
        label for kind, label in _ALERTS.items()
        if any(isinstance(entry, dict) and str(entry.get("tied_template") or "").strip() == name
               for entry in (manager.get_alerts_by_type(kind) or {}).values())])


def _deck_keys(name: str, model: Dict[str, Any]) -> List[Use]:
    actions = (model.get("streamdeck_options") or {}).get("actions") or {}
    names = [(row.get("name") if isinstance(row, dict) else "") or key for key, row in actions.items()]
    return _use("Stream Deck keys it offers", names, "Keys on your Stream Deck that use them stop working.")


def _others(name: str, events: Iterable[str]) -> List[Use]:
    """Templates with a rule, picture or shared counter of this one."""
    from .save_pipeline import list_spore_templates
    from .template_parser_back import load_sidecar

    other = name + "\u0000"  # a name nothing can have: what changes is what points here
    renamed = {event: other for event in events}
    found = []
    for stem in list_spore_templates()[0]:
        saved = load_sidecar(stem) if stem != name else None
        if saved is not None and rewrite(saved, {name: other}, renamed) != saved:
            found.append(stem)
    return _use("Other templates", found)


def _running(name: str) -> List[Use]:
    from ..poll_manager import get_poll_manager
    from ..prediction_manager import get_prediction_manager

    found = []
    if str(get_poll_manager().get_overlay_state(name).get("status") or "") == "open":
        found.append("a poll")
    live = getattr(get_prediction_manager(), "_live", None)
    if isinstance(live, dict) and live.get("template") == name:
        found.append("a prediction")
    return _use("Running now", found)


def _open_now(name: str, engine: Any) -> List[Use]:
    page = (engine.overlay_status() if engine is not None else {}).get(name.lower()) or {}
    return _use("Open in OBS", ["now"], "The overlay goes empty there.") if int(page.get("open") or 0) > 0 else []


def of_template(name: str, engine: Any = None) -> List[Use]:
    model = _model(name)
    events = [e for e in own_events(model, name, name) if e not in APP_EVENTS]
    return _all(name, (
        lambda: _open_now(name, engine), lambda: _running(name), lambda: _scenes(name), lambda: _connectors(name, events),
        lambda: _alerts(name), lambda: _deck_keys(name, model), lambda: _others(name, events)))


def of_scene(route: str, engine: Any = None) -> List[Use]:
    def connectors() -> List[Use]:
        from ..connector_manager import get_manager

        return _use("Connectors that show or hide its boxes", [
            c.name for c in get_manager().get_all_connectors().values()
            if any(getattr(a, "scene", None) == route for a in c.actions or [])])

    return _all(route, (lambda: _open_now(route, engine), connectors))


# ----- media ------------------------------------------------------------------------------


def _mentions(value: Any, paths: Iterable[str]) -> bool:
    text = json.dumps(value, ensure_ascii=False, default=str)
    plain = unquote(text)
    return any(p in text or p in plain for p in paths)


def _label(element: Dict[str, Any]) -> str:
    return str(element.get("label") or element.get("id") or "A block")


def of_media(name: str, rel_path: str, model: Optional[Dict[str, Any]] = None) -> List[Use]:
    """``model``: what the editor has open, which may not be saved yet."""
    from .save_pipeline import list_spore_templates
    from .template_parser_back import load_sidecar

    model = model if isinstance(model, dict) else _model(name)
    encoded = "/".join(quote(p, safe="") for p in [name, *rel_path.split("/")])
    paths = (f"assets/{encoded}", f"assets/{name}/{rel_path}")

    def here() -> List[Use]:
        blocks, rules = [], 0
        for element in model.get("elements") or []:
            if not isinstance(element, dict):
                continue
            own_rules = [element.get(k) for k in ("data_feed", "bindings", "rules") if element.get(k)]
            rest = {k: v for k, v in element.items() if k not in ("data_feed", "bindings", "rules")}
            if _mentions(rest, paths):
                blocks.append(_label(element))
            if own_rules and _mentions(own_rules, paths):
                rules += 1
                blocks.append(_label(element))
        other = {k: v for k, v in model.items() if k not in ("elements", "advanced_js", "preview_mocks")}
        out = _use("Blocks", blocks, "Some use it in a rule." if rules else "")
        if _mentions(other, paths):
            out += _use("Template", ["its settings or rules"])
        if _mentions(str(model.get("advanced_js") or ""), paths):
            out += _use("Advanced JS", ["the code of this template"])
        return out

    def others() -> List[Use]:
        return _use("Other templates", [stem for stem in list_spore_templates()[0]
                                        if stem != name and _mentions(load_sidecar(stem) or {}, paths)])

    def connectors() -> List[Use]:
        from ..connector_manager import get_manager

        return _use("Connectors", [c.name for c in get_manager().get_all_connectors().values()
                                   if any(_mentions({k: v for k, v in vars(a).items() if isinstance(v, (str, dict, list))}, paths)
                                          for a in c.actions or [] if hasattr(a, "__dict__"))])

    return _all(f"{name}/{rel_path}", (here, others, connectors))
