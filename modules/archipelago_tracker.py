# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Follow an Archipelago room through its website's tracker API, without joining the room.

The MultiServer only talks to clients that joined as a slot, so this reads the WebHost
instead: ``/api/room_status`` (players, tracker id), ``/api/static_tracker`` (item links,
data package checksums) and ``/api/tracker`` (items received, hints, goals). What's new
since the previous poll is turned into the same ``PrintJSON`` packets the server sends, so
everything after ``ArchipelagoService.handle_print_json`` is shared with the live connection.

The room saves about once a minute and the API caches for another minute, so lines arrive in
batches a minute or more late. Chat, joins, countdowns and server messages aren't in the API.

API: https://github.com/ArchipelagoMW/Archipelago/blob/main/docs/webhost%20api.md
"""

from __future__ import annotations

import logging
import re
from collections import Counter
from typing import Any, Callable, Dict, List, Optional, Set, Tuple

from .archipelago_service import (
    _HTTP_TIMEOUT_S,
    RoomContext,
    _int,
    load_cached_package,
    save_cached_package,
)

logger = logging.getLogger(__name__)

# Just over the API's 60 s cache, so a poll doesn't land on the copy it already has.
POLL_INTERVAL_S = 62.0
_CHEAT_LOCATION = -1
_GOAL_STATUS = 30
_HINT_STATUS_TEXT = {0: "(unspecified)", 10: "(no priority)", 20: "(avoid)", 30: "(priority)", 40: "(found)"}
_ID_RE = re.compile(r"[A-Za-z0-9_-]+")

Item = Tuple[int, int, int, int]  # item, location, sender, flags


def _dicts(value: Any) -> List[Dict[str, Any]]:
    return [v for v in value if isinstance(v, dict)] if isinstance(value, list) else []


def _item(raw: Any) -> Optional[Item]:
    if not isinstance(raw, (list, tuple)) or len(raw) < 3:
        return None
    return _int(raw[0]), _int(raw[1]), _int(raw[2]), _int(raw[3]) if len(raw) > 3 else 0


# -- packets: the same wording and parts the MultiServer sends ---------------------------------


def item_packet(item: Item, receiver: int) -> Dict[str, Any]:
    item_id, location, sender, flags = item
    item_part = {"text": str(item_id), "type": "item_id", "player": receiver, "flags": flags}
    data: List[Dict[str, Any]] = [{"text": str(sender), "type": "player_id"}]
    if sender == receiver:
        data += [{"text": " found their "}, item_part]
    else:
        data += [{"text": " sent "}, item_part, {"text": " to "}, {"text": str(receiver), "type": "player_id"}]
    data += [{"text": " ("}, {"text": str(location), "type": "location_id", "player": sender}, {"text": ")"}]
    return {"cmd": "PrintJSON", "type": "ItemSend", "receiving": receiver, "data": data,
            "item": {"item": item_id, "location": location, "player": sender, "flags": flags}}


def cheat_packet(item: Item, receiver: int, amount: int) -> Dict[str, Any]:
    item_id, location, sender, flags = item
    count = "" if amount == 1 else f"{amount} of "
    return {"cmd": "PrintJSON", "type": "ItemCheat", "receiving": receiver,
            "item": {"item": item_id, "location": location, "player": sender, "flags": flags},
            "data": [{"text": f'Cheat console: sending {count}"'},
                     {"text": str(item_id), "type": "item_id", "player": receiver, "flags": flags},
                     {"text": '" to '}, {"text": str(receiver), "type": "player_id"}]}


def hint_packet(hint: List[Any]) -> Dict[str, Any]:
    """``[receiver, finder, location, item, found, entrance, item_flags, status]``"""
    receiver, finder, location, item_id = (_int(v) for v in hint[:4])
    found = bool(hint[4]) if len(hint) > 4 else False
    entrance = str(hint[5] or "") if len(hint) > 5 else ""
    flags = _int(hint[6]) if len(hint) > 6 else 0
    status = _int(hint[7]) if len(hint) > 7 else (40 if found else 0)
    data: List[Dict[str, Any]] = [
        {"text": "[Hint]: "}, {"text": str(receiver), "type": "player_id"}, {"text": "'s "},
        {"text": str(item_id), "type": "item_id", "player": receiver, "flags": flags}, {"text": " is at "},
        {"text": str(location), "type": "location_id", "player": finder}, {"text": " in "},
        {"text": str(finder), "type": "player_id"},
    ]
    if entrance:
        data += [{"text": "'s World at "}, {"text": entrance, "type": "entrance_name"}]
    else:
        data.append({"text": "'s World"})
    data += [{"text": ". "}, {"text": _HINT_STATUS_TEXT.get(status, "(unknown)"), "type": "hint_status",
                              "hint_status": status}]
    return {"cmd": "PrintJSON", "type": "Hint", "receiving": receiver, "found": found, "data": data,
            "item": {"item": item_id, "location": location, "player": finder, "flags": flags}}


def goal_packet(slot: int, name: str) -> Dict[str, Any]:
    return {"cmd": "PrintJSON", "type": "Goal", "team": 0, "slot": slot,
            "data": [{"text": f"{name} (Team #1) has completed their goal."}]}


# -- the feed ----------------------------------------------------------------------------------


class TrackerFeed:
    """One room's tracker. ``open()`` once, then ``poll()``; the first poll only sets the baseline.

    Raises ``ValueError`` for what the user has to fix and ``ConnectionError`` for what may
    pass, like the live connection does.
    """

    def __init__(self, room_id: str, base: str, slot_name: str = "",
                 http_get: Optional[Callable[..., Any]] = None) -> None:
        self.room_id, self.base, self.slot_name = room_id, base, slot_name.strip()
        self._http_get = http_get
        self.ctx: Optional[RoomContext] = None
        self.games: List[str] = []
        self._tracker = ""
        self._names: Dict[int, str] = {}
        self._groups: Dict[int, Set[int]] = {}
        self._primed = False
        self._checks: Set[Tuple[int, int]] = set()
        self._cheats: Counter = Counter()
        self._hints: Set[Tuple[int, ...]] = set()
        self._goals: Set[int] = set()

    def _get(self, path: str, missing_ok: bool = False) -> Any:
        import requests

        http_get = self._http_get or requests.get
        try:
            resp = http_get(f"{self.base}/api/{path}", timeout=_HTTP_TIMEOUT_S)
            if resp.status_code == 404:
                if missing_ok:
                    return None
                raise ValueError("That room wasn't found")
            resp.raise_for_status()
        except requests.RequestException as exc:
            logger.debug("Archipelago tracker request %s failed: %s", path, exc)
            raise ConnectionError("The room's website didn't answer") from exc
        try:
            data = resp.json()
        except ValueError as exc:
            raise ConnectionError("The room's website didn't answer") from exc
        if not isinstance(data, dict):
            raise ConnectionError("The room's website sent an unexpected answer")
        return data

    def open(self) -> None:
        """Look up the room's players, games, item links and item/location names."""
        room = self._get(f"room_status/{self.room_id}")
        tracker = str(room.get("tracker") or "")
        if not _ID_RE.fullmatch(tracker):
            raise ConnectionError("The room has no tracker")
        static = self._get(f"static_tracker/{tracker}")

        ctx = RoomContext()
        names: Dict[int, str] = {}
        # Slot numbers are continuous from 1, with item link groups (not listed here) last.
        for slot, player in enumerate(room.get("players") or [], start=1):
            if isinstance(player, (list, tuple)) and len(player) >= 2:
                names[slot] = str(player[0])
                ctx.slot_info[slot] = {"name": names[slot], "game": str(player[1]), "type": 1}
        if self.slot_name:
            ctx.slot = next((s for s, name in names.items() if name == self.slot_name), 0)
            if not ctx.slot:
                raise ValueError("The slot name isn't in this room. Use the name from your YAML (not an alias).")
        groups: Dict[int, Set[int]] = {}
        for group in _dicts(static.get("groups")):
            slot = _int(group.get("slot"))
            members = [_int(m) for m in group.get("members") or []]
            if not slot or not members:
                continue
            groups[slot] = set(members)
            # Everyone in an item link plays the same game.
            ctx.slot_info[slot] = {"name": str(group.get("name") or ""), "game": ctx.game_of(members[0]), "type": 2,
                                   "group_members": members}

        packages = static.get("datapackage")
        for game, info in (packages.items() if isinstance(packages, dict) else ()):
            checksum = str((info if isinstance(info, dict) else {}).get("checksum") or "")
            package = load_cached_package(game, checksum)
            if package is None and _ID_RE.fullmatch(checksum):
                package = self._get(f"datapackage/{checksum}", missing_ok=True)
                if package is not None:
                    save_cached_package(game, {**package, "checksum": checksum})
            if package is not None:
                ctx.add_package(game, package)
        self._tracker, self._names, self._groups = tracker, names, groups
        self.games = sorted({str(i.get("game") or "") for i in ctx.slot_info.values()} - {""})
        self.ctx = ctx

    def poll(self) -> List[Dict[str, Any]]:
        """``PrintJSON`` packets for what happened since the previous poll, oldest first per player."""
        if self.ctx is None:
            self.open()
        data = self._get(f"tracker/{self._tracker}")
        self._update_aliases(data)
        packets = self._new_items(data) + self._new_hints(data) + self._new_goals(data)
        if not self._primed:
            self._primed = True
            return []
        return packets

    def _update_aliases(self, data: Dict[str, Any]) -> None:
        players = []
        for entry in _dicts(data.get("aliases")):
            slot = _int(entry.get("player"))
            name, alias = self._names.get(slot, ""), entry.get("alias")
            if name:
                # The live server shows an alias as "Alias (Name)" too.
                players.append({"team": 0, "slot": slot, "alias": f"{alias} ({name})" if alias else name})
        assert self.ctx is not None
        self.ctx.set_players(players)

    def _new_items(self, data: Dict[str, Any]) -> List[Dict[str, Any]]:
        checks: Dict[Tuple[int, int], Tuple[Item, Set[int]]] = {}
        cheats: Counter = Counter()
        for entry in _dicts(data.get("player_items_received")):
            receiver = _int(entry.get("player"))
            for raw in entry.get("items") or []:
                item = _item(raw)
                if item is None:
                    continue
                if item[1] == _CHEAT_LOCATION:
                    cheats[(receiver, item)] += 1
                elif item[2]:  # sender 0 is the server: starting items, never announced
                    # An item link's item is in every member's list; it was one check.
                    checks.setdefault((item[2], item[1]), (item, set()))[1].add(receiver)
        packets = [item_packet(item, self._receiver(receivers))
                   for key, (item, receivers) in checks.items() if key not in self._checks]
        packets += [cheat_packet(item, receiver, count - self._cheats[(receiver, item)])
                    for (receiver, item), count in cheats.items() if count > self._cheats[(receiver, item)]]
        self._checks, self._cheats = set(checks), cheats
        return packets

    def _receiver(self, receivers: Set[int]) -> int:
        if len(receivers) > 1:
            for slot, members in self._groups.items():
                if members == receivers:
                    return slot
        return min(receivers)

    def _new_hints(self, data: Dict[str, Any]) -> List[Dict[str, Any]]:
        hints: Dict[Tuple[int, ...], List[Any]] = {}
        for entry in _dicts(data.get("hints")):
            for hint in entry.get("hints") or []:
                if isinstance(hint, (list, tuple)) and len(hint) >= 4:
                    # Listed under both players, and again with a new status once found.
                    hints.setdefault(tuple(_int(v) for v in hint[:4]), list(hint))
        packets = [hint_packet(hint) for key, hint in hints.items() if key not in self._hints]
        self._hints = set(hints)
        return packets

    def _new_goals(self, data: Dict[str, Any]) -> List[Dict[str, Any]]:
        goals = [_int(e.get("player")) for e in _dicts(data.get("player_status"))
                 if _int(e.get("status")) == _GOAL_STATUS]
        assert self.ctx is not None
        packets = [goal_packet(slot, self.ctx.player_name(slot)) for slot in goals if slot not in self._goals]
        self._goals = set(goals)
        return packets
