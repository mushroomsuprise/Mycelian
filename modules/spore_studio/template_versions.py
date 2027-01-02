# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Which version of a template an open editor has, and what happened to the template since.

Every Spore Studio window gets the :func:`revision` of the layout it loads and sends it back with a
save. A save on top of another version raises :class:`ChangedElsewhere`, and the editor asks.

Renaming or deleting a template is told to every open window with a socket event,
``spore_template_renamed`` ``{old, new}`` or ``spore_template_deleted`` ``{name}``. :func:`follow`
then points the layout a window has open, unsaved edits included, at the new name.
"""

from __future__ import annotations

import hashlib
import json
import logging
from collections import OrderedDict
from typing import Any, Dict, Optional, Tuple

from ..hub_safe_lock import HubSafeLock

logger = logging.getLogger(__name__)

EVENT_RENAMED = "spore_template_renamed"
EVENT_DELETED = "spore_template_deleted"

_lock = HubSafeLock()
_MAX_KEPT = 500
# {revision: revision}: a rename wrote the same layout under the new name, so a window that has the
# first one is still up to date.
_moved: "OrderedDict[str, str]" = OrderedDict()
# {old name: new name} since Mycelian started.
_renamed: "OrderedDict[str, str]" = OrderedDict()


class ChangedElsewhere(Exception):
    """The template on disk isn't the one the editor loaded.

    ``kind``: "changed" (saved by another window), "renamed" (``new_name`` has the name) or "gone".
    """

    def __init__(self, kind: str, new_name: str = "") -> None:
        super().__init__(f"The template was {kind} since it was opened.")
        self.kind = kind
        self.new_name = new_name


def revision(template_name: str) -> str:
    """A short hash of the saved layout; "" for a template without one (legacy, or deleted)."""
    from .template_parser_back import _spore_sidecar_path

    try:
        with open(_spore_sidecar_path(template_name), "rb") as fh:
            return hashlib.sha1(fh.read()).hexdigest()[:16]
    except OSError:
        return ""


def _follow_chain(chain: Dict[str, str], start: str) -> str:
    seen = {start}
    while start in chain and chain[start] not in seen:
        start = chain[start]
        seen.add(start)
    return start


def note_moved(before: str, after: str) -> None:
    """A rename wrote the layout ``before`` again as ``after``, with nothing else changed."""
    if not before or not after or before == after:
        return
    with _lock:
        _moved.pop(after, None)
        _moved[before] = after
        while len(_moved) > _MAX_KEPT:
            _moved.popitem(last=False)


def check(template_name: str, loaded: Any) -> None:
    """Raise :class:`ChangedElsewhere` unless the disk still has the ``loaded`` revision."""
    loaded = str(loaded or "")
    if not loaded:
        return
    now = revision(template_name)
    with _lock:
        loaded = _follow_chain(_moved, loaded)
        new_name = "" if now else _follow_chain(_renamed, template_name)
    if now == loaded:
        return
    if now:
        raise ChangedElsewhere("changed")
    if new_name and new_name != template_name and revision(new_name):
        raise ChangedElsewhere("renamed", new_name)
    raise ChangedElsewhere("gone")


def same_layout(first: Any, second: Any) -> bool:
    """Two revisions are the same layout, whatever its template was called at the time."""
    with _lock:
        return _follow_chain(_moved, str(first or "")) == _follow_chain(_moved, str(second or ""))


def _tell(event: str, data: Dict[str, str]) -> None:
    try:
        from .. import web_engine as web_engine_module

        emit = getattr(getattr(web_engine_module, "web_engine_instance", None), "safe_emit", None)
        if callable(emit):
            emit(event, data)
    except Exception:
        logger.debug("Could not tell open editors about %s", event, exc_info=True)


def tell_renamed(old_name: str, new_name: str) -> None:
    """Remember a finished rename and tell every open Spore Studio window."""
    with _lock:
        _renamed.pop(new_name, None)
        _renamed[old_name] = new_name
        while len(_renamed) > _MAX_KEPT:
            _renamed.popitem(last=False)
    _tell(EVENT_RENAMED, {"old": old_name, "new": new_name})


def tell_deleted(template_name: str) -> None:
    """Tell every open Spore Studio window that the template is gone."""
    _tell(EVENT_DELETED, {"name": template_name})


def _config(template_name: str) -> Optional[Dict[str, Any]]:
    """The Source Settings file of a template without a layout of its own, None when there is none."""
    from ..template_config_parser import TemplateConfigParser

    try:
        with open(TemplateConfigParser().get_config_path(template_name), "r", encoding="utf-8") as fh:
            config = json.load(fh)
    except (OSError, ValueError):
        return None
    return config if isinstance(config, dict) else None


def follow(model: Dict[str, Any], old_name: str, new_name: str, loaded: Any = "") -> Tuple[Dict[str, Any], str]:
    """The layout a window has open, after the rename ``old_name`` -> ``new_name``: ``(model, revision)``.

    Works for the renamed template itself and for another one that shows its pictures, shares its
    counters or listens to it. Nothing is written.
    """
    from ..overlay_names import APP_EVENTS, own_events, rewrite
    from . import template_parser_back as back

    own = str(model.get("template_name") or "") == old_name
    saved = back.load_sidecar(new_name) or _config(new_name)
    if saved is None:  # renamed or deleted again meanwhile; that is told too
        return model, str(loaded or "")
    names = {old_name: new_name}
    # As the rename itself does (customsources._repoint_users_of).
    events = {f"{old_name}{event[len(new_name):]}": event for event in own_events(saved, new_name, new_name)}
    events = {old: new for old, new in events.items() if old not in APP_EVENTS}
    if own:
        events.update(own_events(model, old_name, new_name))
    followed = rewrite(model, names, events)
    if own:
        followed["template_name"] = new_name
    session = model.get(back.EDITOR_SESSION)
    shown = back.editor_values(session)
    if shown:
        back.remember_editor_values(str(session), rewrite(shown, names, events))
    with _lock:
        return followed, _follow_chain(_moved, str(loaded or ""))
