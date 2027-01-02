# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Stream profiles: which connectors, commands, chat events and alerts are on for one kind of stream.

A profile only lists its differences from the normal setup ("turn these on", "turn these
off") plus an optional title preset. Switching to one remembers how those things were
(``base`` in ``Streams/ActiveProfile``); leaving it puts them back. Anything a profile doesn't
list is never touched, so new connectors and changes made meanwhile are kept.

A profile can switch on by itself when the Twitch category becomes one of its categories.
"""

from __future__ import annotations

import logging
import threading
from typing import Any, Dict, List, Optional, Tuple

from .hub_safe_lock import HubSafeRLock
from .saved_items import Item, SavedItems

logger = logging.getLogger(__name__)

DB_PATH = "Streams/Profiles"
ACTIVE_PATH = "Streams/ActiveProfile"
QUICK_PREFIX = "profile:"
DEFAULT = "default"
DEFAULT_NAME = "Default"

# Alerts tab type -> name; which runtime types each covers is alert_rules.TAB_RUNTIME_TYPES.
ALERT_NAMES = {"bits": "Bits", "subs": "Subscriptions", "streaks": "Streaks", "giftsubs": "Gift subs", "donations": "Donations",
               "raids": "Raids", "hypetrain": "Hype train", "follows": "Follows", "points": "Channel points"}
KIND_NAMES = {"alert": "Alerts", "connector": "Connector", "command": "Command", "event": "Chat event"}

States = Dict[str, Tuple[str, bool]]  # "kind:id" -> (name, on)

_lock = HubSafeRLock()
_expected_category = ""  # set by a profile's own title preset; that change must not switch profiles


def _strings(raw: Any) -> List[str]:
    parts = raw if isinstance(raw, (list, tuple)) else str(raw or "").split(",")
    return list(dict.fromkeys(str(p).strip() for p in parts if str(p or "").strip()))


def clean_profile(raw: Item) -> Optional[Item]:
    name = str(raw.get("name") or "").strip()[:60]
    if not name or name.casefold() == DEFAULT_NAME.casefold():
        return None
    off = [k for k in _strings(raw.get("off")) if ":" in k]
    return {"name": name, "preset": str(raw.get("preset") or ""), "categories": _strings(raw.get("categories")),
            "off": off, "on": [k for k in _strings(raw.get("on")) if ":" in k and k not in off]}


_store = SavedItems(DB_PATH, clean_profile)


def store() -> SavedItems:
    return _store


def options() -> Dict[str, str]:
    return {DEFAULT: DEFAULT_NAME, **{p["id"]: p["name"] for p in store().all()}}


# ----- what can be switched -----------------------------------------------------------------


def states() -> States:
    """Everything a profile can switch, and whether it is on right now."""
    from . import alert_rules, chatbot_manager, connector_manager

    rules = alert_rules.get_rules()
    out: States = {f"alert:{tab}": (name, rules.for_type(alert_rules.TAB_RUNTIME_TYPES[tab][0]).enabled)
                   for tab, name in ALERT_NAMES.items()}
    try:
        for cid, c in sorted(dict(connector_manager.get_manager().connectors).items(), key=lambda i: str(i[1].name).casefold()):
            out[f"connector:{cid}"] = (str(c.name or "Connector"), bool(c.enabled))
    except Exception:
        logger.warning("Stream profiles: connectors could not be read", exc_info=True)
    try:
        bot = chatbot_manager.get_manager()
        for cid, c in dict(bot.commands).items():
            out[f"command:{cid}"] = (f"!{c.command_name}" if c.command_name else str(c.name or "Command"), bool(c.enabled))
        for eid, e in dict(bot.events).items():
            out[f"event:{eid}"] = (str(e.name or "Chat event"), bool(e.enabled))
    except Exception:
        logger.warning("Stream profiles: chatbot items could not be read", exc_info=True)
    return out


def label(key: str, name: str) -> str:
    """For example "Connector: Discord ping"."""
    return f"{KIND_NAMES.get(key.partition(':')[0], '')}: {name}"


def _set_states(wanted: Dict[str, bool]) -> None:
    from dataclasses import replace

    from . import alert_rules, chatbot_manager, connector_manager

    kinds: Dict[str, Dict[str, bool]] = {}
    for key, on in wanted.items():
        kind, _, item = key.partition(":")
        kinds.setdefault(kind, {})[item] = on
    if kinds.get("alert"):
        rules = alert_rules.get_rules()
        types = dict(rules.types)
        for tab, on in kinds["alert"].items():
            for runtime in alert_rules.TAB_RUNTIME_TYPES.get(tab, []):
                types[runtime] = replace(rules.for_type(runtime), enabled=on)
        if not alert_rules.save_rules(replace(rules, types=types)):
            raise OSError("the alert rules were not saved")
    for on in (False, True):
        ids = [i for i, state in kinds.get("connector", {}).items() if state is on]
        if ids:
            connector_manager.get_manager().set_connectors_enabled(ids, on)
    for item, on in {**kinds.get("command", {}), **kinds.get("event", {})}.items():
        chatbot_manager.get_manager().toggle_item(item, on)


# ----- the active profile -------------------------------------------------------------------


def _read_active() -> Optional[Dict[str, Any]]:
    """{"id", "base", "auto"}, or None while the database can't be read."""
    from . import database_manager

    try:
        data, ok = database_manager.get_data_checked(ACTIVE_PATH)
    except Exception:
        logger.debug("The active stream profile could not be read", exc_info=True)
        return None
    if not ok:
        return None
    data = data if isinstance(data, dict) else {}
    base = data.get("base") if isinstance(data.get("base"), list) else []
    return {"id": str(data.get("id") or DEFAULT), "auto": bool(data.get("auto")),
            "base": {str(b["key"]): bool(b["on"]) for b in base if isinstance(b, dict) and "key" in b and "on" in b}}


def _write_active(profile_id: str, base: Dict[str, bool], auto: bool) -> bool:
    from . import database_manager

    # A list, because Firebase doesn't allow every character of an id in a key.
    return bool(database_manager.set_data(ACTIVE_PATH, {
        "id": profile_id, "auto": auto, "base": [{"key": k, "on": on} for k, on in base.items()]}))


def active_id() -> str:
    active = _read_active()
    known = active and (active["id"] == DEFAULT or any(p["id"] == active["id"] for p in store().all()))
    return active["id"] if known else DEFAULT


def _find(ref: Any) -> Optional[Item]:
    """A profile by id or name; the Default one as a profile without differences."""
    ref = str(ref or "").strip()
    if ref.casefold() == DEFAULT:
        return {"id": DEFAULT, "name": DEFAULT_NAME, "preset": "", "categories": [], "off": [], "on": []}
    return store().find(ref)


def _plan(profile: Item, active: Dict[str, Any], now: States) -> Tuple[Dict[str, bool], Dict[str, bool]]:
    """(the changes to make, the normal state to put back later)."""
    wanted = {k: False for k in profile["off"] if k in now}
    wanted.update({k: True for k in profile["on"] if k in now})
    base = {k: active["base"].get(k, now[k][1]) for k in wanted}
    # What isn't loaded right now (a failed read) can't be put back yet, so it stays on record.
    base.update({k: on for k, on in active["base"].items() if k not in now})
    target = {**{k: on for k, on in active["base"].items() if k in now}, **wanted}
    return {k: on for k, on in target.items() if now[k][1] != on}, base


def preview(profile: Item) -> List[Tuple[str, bool]]:
    """(what, whether it turns on) for everything that would change by switching to *profile*."""
    active = _read_active()
    if active is None:
        return []
    now = states()
    changes, _base = _plan(profile, active, now)
    return [(label(k, now[k][0]), on) for k, on in changes.items()]


def _changes_text(changes: Dict[str, bool]) -> str:
    on, off = sum(changes.values()), sum(not v for v in changes.values())
    return " and ".join(t for t in (f"{on} turned on" if on else "", f"{off} turned off" if off else "") if t)


def switch(ref: Any, *, auto: bool = False, with_preset: bool = True) -> Tuple[bool, str]:
    """Switch to a profile by id or name, or to "default". Waits for Twitch: never call on the UI thread.

    *auto*: switched by the category, so the title preset leaves the category alone.
    """
    global _expected_category
    from . import alert_rules

    with _lock:
        profile = _find(ref)
        if profile is None:
            return False, "That stream profile no longer exists"
        active = _read_active()
        if active is None:
            return False, "The database can't be read right now"
        now = states()
        if alert_rules.rules_unread():
            return False, "The alert settings can't be read right now"
        changes, base = _plan(profile, active, now)
        try:
            # Everything still to be put back is on record before anything changes.
            if not _write_active(profile["id"], {**active["base"], **base}, auto):
                return False, "The profile couldn't be saved"
            if changes:
                _set_states(changes)
            _write_active(profile["id"], base, auto)
        except Exception as exc:
            logger.error("Switching to stream profile %s failed", profile["name"], exc_info=True)
            return False, f"Not everything could be switched: {exc}"
    logger.info("Stream profile %s: %s", profile["name"], _changes_text(changes) or "nothing to change")
    if changes:
        _refresh_pages()
    text = f"Stream profile “{profile['name']}” is on" + (f": {_changes_text(changes)}" if changes else "")
    problem = _apply_preset(profile, auto) if with_preset else ""
    return (False, f"{text}, but the title preset failed: {problem}") if problem else (True, text)


def _apply_preset(profile: Item, auto: bool) -> str:
    """Set the profile's title preset; returns what went wrong."""
    global _expected_category
    from . import stream_presets

    preset = stream_presets.store().find(profile["preset"]) if profile["preset"] else None
    if preset is None:
        return ""
    if auto:
        preset = {**preset, "category": "", "category_id": ""}
        if not (preset["title"] or preset["tags"]):
            return ""
    _expected_category = preset["category"].casefold()
    ok, message = stream_presets.run_preset(preset)
    if not ok:
        _expected_category = ""
    return "" if ok else message


def _refresh_pages() -> None:
    """Redraw the lists that show what is on, when they are open."""
    from .unsaved_work import in_main_page

    def redraw() -> None:
        try:
            from .uiwindows import chatbot, connectors

            if connectors.connectors_container is not None:
                connectors.refresh_connectors()
            for kind in ("commands", "events"):
                chatbot.refresh_tab_content(kind)
        except Exception:
            logger.debug("Lists not redrawn after a profile switch", exc_info=True)

    in_main_page(redraw)


def delete(profile_id: str) -> bool:
    """Delete a profile; the normal setup comes back first when it is the active one."""
    with _lock:
        if active_id() == profile_id and not switch(DEFAULT)[0]:
            return False
        return store().delete(profile_id)


# ----- switching by Twitch category -----------------------------------------------------------


def for_category(category: str) -> Optional[Item]:
    key = category.strip().casefold()
    return next((p for p in store().all() if key and key in {c.casefold() for c in p["categories"]}), None)


def on_category(category: str) -> None:
    """The channel's Twitch category changed."""
    global _expected_category
    expected, _expected_category = _expected_category, ""
    if expected and expected == category.strip().casefold():
        return
    profiles = store().all()
    if not any(p["categories"] for p in profiles):
        return
    active = _read_active()
    if active is None:
        return
    match = for_category(category)
    # Without a match only a profile that came by itself goes away by itself.
    target = match["id"] if match else (DEFAULT if active["auto"] else active["id"])
    if target == active["id"]:
        return
    ok, message = switch(target, auto=match is not None)
    from .notification_engine import notify

    notify(f"Your Twitch category is now {category}." if ok else message, type="info" if ok else "error", source="app",
           title=message if ok else "Couldn't switch the stream profile", dedupe_key="stream_profile:auto")


def category_changed(category: str) -> None:
    """Like :func:`on_category`, without making the caller wait."""
    threading.Thread(target=on_category, args=(category,), name="StreamProfile", daemon=True).start()
