# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Everything in an overlay that holds the overlay's own name, and how to change it.

Renaming and copying (Source Settings, Spore Studio, template packs) all go through here. Only
places that mean the overlay are changed, never every occurrence of the word: an overlay called
"chat" keeps its ``#chat`` block and the Twitch addresses with "chat" in them.

* :func:`rewrite` changes a settings file or a Spore Studio model.
* :func:`rewrite_code` changes the code of a hand-written overlay or Advanced JS.
* :func:`saved_data_paths` lists where an overlay keeps its counters, goals and timers.
"""

from __future__ import annotations

import re
from typing import Any, Dict, Iterable, Mapping, Optional
from urllib.parse import quote

# The app sends these itself under a fixed name, whatever the overlay is called.
APP_EVENTS = frozenset({"alerts_play_alert", "alerts_skip_alert", "chat_display_banner"})

_EVENT_KEYS = frozenset({"event", "events", "source_event"})
# Keys title.html keeps in the browser.
_BROWSER_KEY_PREFIX = "mycelian_"


def _any_of(names: Iterable[str]) -> str:
    return "(" + "|".join(re.escape(n) for n in sorted(names, key=len, reverse=True)) + ")"


def _rewrite_assets(text: str, names: Mapping[str, str]) -> str:
    """``assets/<name>/``, also when the name is written as in a web address (``my%20bar``)."""
    if "assets/" not in text:
        return text
    spelled = {**{quote(old): quote(new) for old, new in names.items()}, **names}
    # Not where a page checks the address of a file the app sent it: startsWith('/assets/alerts/').
    return re.sub(r"(?<![\w-])(?<!startsWith\(['\"]/)assets/" + _any_of(spelled) + r"/(?!['\"]\.length)",
                  lambda m: f"assets/{spelled[m.group(1)]}/", text)


def rewrite_strings(value: Any, names: Mapping[str, str]) -> Any:
    """Asset addresses and saved counter paths in every text.

    Only a whole ``<name>/counters`` moves: names can have spaces, so "bar" must not match in
    "sub bar/counters" or "crowbar/counters", only at the start or after a "/".
    """
    names = {old: new for old, new in names.items() if old != new}
    if not names:
        return value
    counters = re.compile(r"(?<![^/])" + _any_of(names) + r"(?=/counters(?:/|$))")

    def walk(node: Any) -> Any:
        if isinstance(node, dict):
            return {k: walk(v) for k, v in node.items()}
        if isinstance(node, list):
            return [walk(v) for v in node]
        if isinstance(node, str):
            return counters.sub(lambda m: names[m.group(1)], _rewrite_assets(node, names))
        return node

    return walk(value)


def own_events(source: Mapping[str, Any], old: str, new: str) -> Dict[str, str]:
    """``{old event: new event}`` of the overlay's controls, connector actions and Stream Deck keys.

    ``source`` is a settings file or a Spore Studio model. They are sent as ``<overlay>_<action>``.
    """
    actions = set()

    def controls(node: Any) -> None:
        if isinstance(node, list):
            for item in node:
                controls(item)
        elif isinstance(node, dict):
            actions.update(v for k, v in node.items() if isinstance(v, str) and (k == "action" or k.startswith("action_")))
            controls(node.get("elements"))

    controls(source.get("dynamic_controls"))
    connector = source.get("connector_actions")
    for key, row in connector.items() if isinstance(connector, dict) else ():
        actions.update(str(a) for a in (key, row.get("trigger") if isinstance(row, dict) else "") if a)
    deck = source.get("streamdeck_options")
    deck = deck.get("actions") if isinstance(deck, dict) else None
    for key, row in deck.items() if isinstance(deck, dict) else ():
        actions.add(str(key))
        event = str((row.get("event") if isinstance(row, dict) else "") or "")
        if event.startswith(f"{old}_") and not _is_app_event(event):
            actions.add(event[len(old) + 1:])
    return {f"{old}_{a}": f"{new}_{a}" for a in actions if a and f"{old}_{a}" not in APP_EVENTS}


def _is_app_event(event: str) -> bool:
    from .spore_studio.event_registry import get_event_registry

    return any(row.get("event") == event for row in get_event_registry().get("events") or [] if isinstance(row, dict))


def rewrite(value: Any, names: Mapping[str, str], events: Optional[Mapping[str, str]] = None, *, fresh: bool = False) -> Any:
    """A model or settings file in which everything points at the new names.

    Besides :func:`rewrite_strings`: rules that listen to an overlay, events from ``events``, and the
    Advanced JS. ``fresh``: see :func:`rewrite_code`.
    """
    names = {old: new for old, new in names.items() if old != new}
    events = events or {}
    if not names:
        return value

    def walk(node: Any, key: str = "") -> Any:
        if isinstance(node, dict):
            out = {}
            for k, v in node.items():
                # In a rule's "mapping" the template is the text to show, not an overlay.
                if isinstance(v, str) and ((k == "template" and key != "mapping") or (k == "value" and node.get("field") == "template")):
                    out[k] = names.get(v, v)
                elif isinstance(v, str) and fresh and k == "runtime_database_path":
                    out[k] = _rewrite_first_folder(v, names)
                elif isinstance(v, str) and k == "advanced_js":
                    out[k] = rewrite_code(v, names, events, fresh=fresh)
                else:
                    out[k] = walk(v, k)
            return out
        if isinstance(node, list):
            return [walk(v, key) for v in node]
        if isinstance(node, str):
            return events[node] if key in _EVENT_KEYS and node in events else rewrite_strings(node, names)
        return node

    return walk(value)


def _rewrite_first_folder(path: str, names: Mapping[str, str]) -> str:
    first, slash, rest = path.partition("/")
    for old, new in names.items():
        if slash and first.lower() == old.lower():
            return f"{new}/{rest}"
    return path


def rewrite_code(text: str, names: Mapping[str, str], events: Optional[Mapping[str, str]] = None, *, fresh: bool = False) -> str:
    """Overlay code (a whole page or Advanced JS) in which the overlay goes by its new name.

    ``fresh`` is for a copy: what the overlay saves in the browser or the database gets a place of
    its own, so the copy doesn't count along with the original. A renamed overlay keeps its place.
    """
    names = {old: new for old, new in names.items() if old != new}
    if not names:
        return text
    name = "(?P<name>" + _any_of(names)[1:]

    def put(pattern: str) -> None:
        nonlocal text
        text = re.sub(pattern, lambda m: m.group()[:m.start("name") - m.start()] + names[m.group("name")]
                      + m.group()[m.end("name") - m.start():], text, flags=re.M)

    text = _rewrite_assets(text, names)
    put(r"/api/template-config/" + name + r"(?=['\"`?&#\s]|$)")
    put(r"(?<![\w\- ])" + name + r"/counters(?![\w-])")
    # Is this message about me?  data.template !== 'chat'
    put(r"\b(?:template|template_name|templateName)\s*(?:[=!]==?|:)\s*['\"]" + name + r"(?=['\"])")
    # var name = (data.template_name || ...); if (name === 'title')
    put(r"\btemplate(?:_name|Name)?\b[^;]{0,60};\s*(?:if\s*\(\s*)?name\s*[=!]==?\s*['\"]" + name + r"(?=['\"])")
    # What Spore Studio writes into a page.
    put(r"(?:\b__sporeTemplateName\s*=\s*|\bdata-mycelian-template=)['\"]" + name + r"(?=['\"])")
    put(r"\bGenerated for: " + name + r"(?=\s*$)")
    put(r"['\"]\[" + name + r"(?=\] )")
    for old, new in (events or {}).items():
        text = re.sub(r"(['\"`])" + re.escape(old) + r"\1", lambda m, n=new: m.group(1) + n + m.group(1), text)
    return _fresh_places(text, names) if fresh else text


def _fresh_places(text: str, names: Mapping[str, str]) -> str:
    """Saved state in the browser and the database under the (one) new name."""
    new = next(iter(names.values()))
    old = next(iter(names))
    text = re.sub(r"((?:\blocalStorage\.\w+Item\(|\b\w*_KEY\s*=)\s*(['\"]))[\w -]+(_state)(?=\2)",
                  lambda m: f"{m.group(1)}{new}{m.group(3)}", text)
    text = re.sub(r"(['\"])" + _BROWSER_KEY_PREFIX + "(?:title|" + re.escape(old) + r")_(\w+)(?=\1)",
                  lambda m: f"{m.group(1)}{_BROWSER_KEY_PREFIX}{new}_{m.group(2)}", text)
    path = r"(?:\bpath\s*:|\b\w*_PATH\s*=)\s*"
    text = re.sub("(" + path + r"(['\"]))[^'\"/]+(/state)(?=\2)", lambda m: f"{m.group(1)}{new}{m.group(3)}", text)
    return re.sub("((?:" + path + r"|\bsporeDb(?:Get|Set|Load)\()\s*['\"])" + re.escape(old) + "(?=/)",
                  lambda m: m.group(1) + new, text, flags=re.I)


def saved_data_paths(model: Optional[Mapping[str, Any]], old: str, new: str) -> Dict[str, str]:
    """``{old path: new path}`` of everything the overlay keeps between streams.

    Mirrors the paths in ``templates/_boilerplates/spore_data_runtime.js``.
    """
    from .spore_studio.kit_blocks import KIT_FIELDS

    def slug(name: str) -> str:
        return re.sub(r"[^\w-]+", "_", name, flags=re.ASCII)

    paths = {f"{old}/counters": f"{new}/counters"}
    for element in (model or {}).get("elements") or []:
        if not isinstance(element, dict) or not element.get("id"):
            continue
        el_id = slug(str(element["id"])).strip("_") or "el"
        kind = str(element.get("type") or "").lower()
        if kind in KIT_FIELDS:
            paths[f"spore_kit/{slug(old)}__{el_id}"] = f"spore_kit/{slug(new)}__{el_id}"
        elif kind == "hype_cup":
            paths[f"spore_hype_cup/{slug(old)}__{el_id}"] = f"spore_hype_cup/{slug(new)}__{el_id}"
        elif kind == "subathon_timer":
            paths[f"{old}/subathon/{el_id}"] = f"{new}/subathon/{el_id}"
        elif kind == "timer":
            paths[f"{old}/timers/{el_id}"] = f"{new}/timers/{el_id}"
        elif kind == "list":
            paths[f"{old}/lists/{el_id}"] = f"{new}/lists/{el_id}"
    return {a: b for a, b in paths.items() if a != b}
