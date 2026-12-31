# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""FF7 played with Lifestream (github.com/kozanryusui/lifestream): live data from its stream API.

Lifestream is a new engine for the original game, so there is no known memory to read. It
serves its state over a WebSocket on this computer instead, once the player turns on
``Stream API`` in its options. :class:`LifestreamReader` keeps that connection and answers
with the same snapshot as the memory hook in ``ff7_hook.py``, so overlays and connectors
don't notice the difference.

The API has no window colors, ATB gauges, ATB mode, inventory or characters outside the
party. Those fields stay empty.
"""

from __future__ import annotations

import json
import logging
import os
import sys
import threading
import time
from collections import deque
from pathlib import Path
from typing import Any, Callable, Deque, Dict, List, Optional, Tuple

from ..coerce import int_or
from ..hub_safe_lock import HubSafeLock
from ..reconnect import Backoff, StopSignal, run_websocket

logger = logging.getLogger(__name__)

PROTOCOL = 1
DEFAULT_PORT = 7778
TOPICS = ("game", "party", "battle")

_LIST_RETRY_S = 5.0
_FAILURES_BEFORE_ERROR = 4  # the game needs a few seconds to start before it answers

ERROR_API_OFF = "Lifestream's Stream API is off. In Lifestream, open Options and set Stream API to Read only"
ERROR_NO_ANSWER = "Lifestream's Stream API doesn't answer. Restart Lifestream, or give the Stream API another port"
ERROR_TOKEN = "Lifestream didn't accept its own access token. Restart Lifestream"
ERROR_PROTOCOL = "This version of Lifestream needs a newer version of Mycelian"

# The game's own character ids. 9 and 10 are the guests of the Nibelheim flashback.
_CHARACTER_IDS = {
    "cloud": 0,
    "barret": 1,
    "tifa": 2,
    "aerith": 3,
    "red_xiii": 4,
    "yuffie": 5,
    "cait_sith": 6,
    "vincent": 7,
    "cid": 8,
    "young_cloud": 9,
    "sephiroth": 10,
}

# Statuses that Lifestream calls differently than the memory hook.
_STATUS_ALIASES = {"mini": "small", "magicbarrier": "mbarrier", "manipulated": "manipulate"}

# Scene -> current_module of the original game. A minigame has no single number there.
_SCENE_MODULES: Dict[str, Tuple[Optional[int], str]] = {
    "title": (20, "Start"),
    "field": (1, "Field"),
    "world_map": (3, "World Map"),
    "battle": (23, "Battle swirl"),  # the scene before its actors exist
    "menu": (5, "Menu"),
    "minigame": (None, "Minigame"),
    "game_over": (26, "Game Over"),
    "credits": (28, "Credits"),
}

_FIRST_ITEM_ID = {"weapon": 0x80, "armor": 0x100, "accessory": 0x120}


def process_names() -> Tuple[str, ...]:
    return ("lifestream.exe",) if sys.platform == "win32" else ("lifestream",)


def settings_dir() -> Optional[Path]:
    """Lifestream's settings folder, from the same rules as its ``user_dirs.rs``."""
    if sys.platform == "win32":
        base = os.environ.get("APPDATA")
        return Path(base) / "lifestream" if base else None
    home = os.environ.get("HOME")
    if sys.platform == "darwin":
        return Path(home) / "Library" / "Application Support" / "lifestream" if home else None
    base = os.environ.get("XDG_CONFIG_HOME") or (os.path.join(home, ".config") if home else None)
    return Path(base) / "lifestream" if base else None


def read_settings() -> Tuple[bool, int, str]:
    """``(API is on, port, access token)``. Missing or unreadable files read as off, or as no token."""
    folder = settings_dir()
    if folder is None:
        return False, DEFAULT_PORT, ""
    api: Any = None
    try:
        prefs = json.loads((folder / "preferences.json").read_text(encoding="utf-8"))
        api = prefs.get("stream_api") if isinstance(prefs, dict) else None
    except (OSError, ValueError):
        pass
    if not isinstance(api, dict):
        api = {}
    port = int_or(api.get("port"), DEFAULT_PORT)
    if not 0 < port < 65536:
        port = DEFAULT_PORT
    try:
        token = (folder / "stream-api-token.txt").read_text(encoding="utf-8").strip()
    except (OSError, ValueError):
        token = ""
    return api.get("access") in ("ReadOnly", "Actions"), port, token


def status_mask(statuses: Any) -> int:
    """The game's status bits for a list of Lifestream statuses. Unknown ones are left out."""
    from .ff7_hook import _STATUS_NAME_TO_MASK

    mask = 0
    for status in statuses if isinstance(statuses, list) else []:
        name = str(status).replace("_", "").lower()
        mask |= _STATUS_NAME_TO_MASK.get(_STATUS_ALIASES.get(name, name), 0)
    return mask


def limit_units(percent: Any) -> int:
    """Limit gauge from percent to the game's 0..255, where only a full gauge is 255."""
    value = max(0, min(100, int_or(percent, 0)))
    return 255 if value == 100 else round(value * 255 / 100)


class LifestreamReader:
    """Keeps the connection to a running Lifestream and turns its state into FF7 snapshots."""

    def __init__(self, app_factory: Optional[Callable[..., Any]] = None) -> None:
        self._app_factory = app_factory
        self._lock = HubSafeLock()
        self._stop = StopSignal()
        self._thread: Optional[threading.Thread] = None
        self._ws: Any = None
        self._forget()
        self._last_item: Optional[Dict[str, Any]] = None
        self._log: List[str] = []
        self._log_statuses: Dict[str, int] = {}
        self._was_in_battle = False

    def _forget(self) -> None:
        """Drop everything that belongs to one connection. Call with the lock held, or before the thread runs."""
        self._connected = False
        self._error: Optional[str] = None
        self._version = ""
        self._topics: Dict[str, Dict[str, Any]] = {}
        self._item_ids: Dict[Tuple[str, str], int] = {}
        self._limit_lines: Deque[str] = deque(maxlen=50)
        self._lists_asked_at: Optional[float] = None

    # -- connection -----------------------------------------------------------------------

    def ensure_started(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop = StopSignal()
        self._thread = threading.Thread(
            target=self._run, args=(self._stop,), name="LifestreamApi", daemon=True
        )
        self._thread.start()

    def close(self) -> None:
        self._stop.set()
        ws, thread = self._ws, self._thread
        if ws is not None:
            try:
                ws.close()
            except Exception:
                logger.debug("Lifestream: closing the connection failed", exc_info=True)
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=2.0)
        self._thread = None
        with self._lock:
            self._forget()
        self._last_item = None
        self._log = []
        self._log_statuses = {}
        self._was_in_battle = False

    def _run(self, stop: StopSignal) -> None:
        backoff = Backoff(1.0, 5.0)
        failures = 0
        while not stop.is_set():
            enabled, port, token = read_settings()
            opened = threading.Event()
            if enabled and token:

                def on_open(ws: Any, token: str = token, opened: threading.Event = opened) -> None:
                    opened.set()
                    ws.send(json.dumps({
                        "type": "hello",
                        "protocol": PROTOCOL,
                        "token": token,
                        "client": "Mycelian",
                        "topics": list(TOPICS),
                        "events": True,
                    }))

                app = self._make_app(
                    f"ws://127.0.0.1:{port}",
                    on_open=on_open,
                    on_message=lambda ws, text: self._on_message(ws, text, stop, backoff),
                    on_error=lambda _ws, error: logger.debug("Lifestream connection: %s", type(error).__name__),
                )
                self._ws = app
                try:
                    run_websocket(app, stop, ping_interval=20, ping_timeout=10)
                except Exception:
                    logger.debug("Lifestream connection ended", exc_info=True)
                finally:
                    if self._ws is app:
                        self._ws = None
            if stop.is_set():
                return
            with self._lock:
                was_connected, refused = self._connected, self._error if opened.is_set() else None
                self._forget()
                failures = 0 if was_connected else failures + 1
                if not enabled:
                    self._error = ERROR_API_OFF
                elif refused:
                    self._error = refused
                elif failures >= _FAILURES_BEFORE_ERROR:
                    self._error = ERROR_NO_ANSWER
            stop.wait(backoff.next())

    def _make_app(self, url: str, **callbacks: Any) -> Any:
        if self._app_factory is not None:
            return self._app_factory(url, **callbacks)
        import websocket  # websocket-client

        return websocket.WebSocketApp(url, **callbacks)

    def _on_message(self, ws: Any, text: Any, stop: StopSignal, backoff: Backoff) -> None:
        if stop.is_set():
            return
        try:
            message = json.loads(text)
        except (TypeError, ValueError):
            return
        if not isinstance(message, dict):
            return
        kind = message.get("type")
        if kind == "welcome":
            backoff.connected()
            with self._lock:
                self._connected, self._error = True, None
                self._version = str(message.get("game_version") or "")
            logger.info("Connected to Lifestream %s", self._version)
        elif kind == "state":
            state = message.get("state")
            if isinstance(state, dict) and isinstance(state.get("data"), dict):
                with self._lock:
                    self._topics[str(state.get("topic"))] = state["data"]
        elif kind == "list_entries":
            self._on_list(message)
        elif kind == "event" and isinstance(message.get("event"), dict):
            self._on_event(message["event"])
        elif kind == "error":
            reason = str(message.get("reason") or "")
            logger.warning("Lifestream refused a message: %s", reason[:200])
            with self._lock:
                if not self._connected:
                    self._error = ERROR_PROTOCOL if "protocol" in reason else ERROR_TOKEN

    def _on_list(self, message: Dict[str, Any]) -> None:
        found: Dict[Tuple[str, str], int] = {}
        for entry in message.get("entries") or []:
            if not isinstance(entry, dict):
                continue
            kind, item_id = str(entry.get("kind")), int_or(entry.get("id"), -1)
            if kind in _FIRST_ITEM_ID and item_id >= _FIRST_ITEM_ID[kind]:
                found.setdefault((kind, str(entry.get("name") or "").strip()), item_id - _FIRST_ITEM_ID[kind])
        with self._lock:
            self._item_ids = found

    def _on_event(self, event: Dict[str, Any]) -> None:
        name = event.get("name")
        if name == "limit_used":
            with self._lock:
                self._limit_lines.append(f"{str(event.get('character_name') or '?').strip()} used a limit break")
        elif name in ("location_checked", "item_received") and event.get("item"):
            # Only randomizer games report items.
            self._last_item = {
                "kind": "item",
                "name": str(event["item"]),
                "delta": 1,
                "item_id": None,
                "materia_id": None,
            }

    def _ask_for_ids(self) -> None:
        """The party topic names equipment but gives no ids. The item list has both, in the game's language."""
        now = time.monotonic()
        ws = self._ws
        with self._lock:
            if ws is None or not self._connected:
                return
            if self._lists_asked_at is not None and now - self._lists_asked_at < _LIST_RETRY_S:
                return
            self._lists_asked_at = now
        try:
            ws.send(json.dumps({"type": "list", "list": "items"}))
        except Exception:
            logger.debug("Lifestream: asking for the item list failed", exc_info=True)

    # -- snapshot -------------------------------------------------------------------------

    def snapshot(self) -> Dict[str, Any]:
        """The same fields as ``FF7Hook.snapshot``."""
        self.ensure_started()
        with self._lock:
            connected, error, version = self._connected, self._error, self._version
            topics, ids = dict(self._topics), self._item_ids
            limit_lines = list(self._limit_lines)
            self._limit_lines.clear()
        ready = connected and all(topic in topics for topic in TOPICS)
        snap: Dict[str, Any] = {
            "hook": "ff7",
            "edition": "lifestream",
            "edition_name": "Lifestream",
            "attached": ready,
            "error": error,
            "battle": False,
            "battle_ui": False,
            "current_module": 0,
            "party": [],
            "characters": [],
            "enemies": [],
            "gil": 0,
            "playtime_seconds": 0,
            "playtime_text": "--:--:--",
            "avg_party_level": 0,
            "equipped_materia_count": 0,
            "atb_available": False,
            "battle_atb_mode": None,
            "battle_speed_byte": None,
            "battle_mode_ram": None,
            "recent_item": self._last_item,
            "battle_log": [],
            "inventory_query": None,
            "debug": {"stage": "ok" if ready else "lifestream_connecting", "game_version": version},
        }
        if ready:
            snap.update(self._live_fields(topics, ids, limit_lines))
        return snap

    def _live_fields(
        self, topics: Dict[str, Dict[str, Any]], ids: Dict[Tuple[str, str], int], limit_lines: List[str]
    ) -> Dict[str, Any]:
        from .ff7_hook import _records_party_aggregates

        game, battle_state = topics["game"], topics["battle"]
        battle = battle_state.get("active") is True
        module, module_name = (
            (2, "Battle") if battle else _SCENE_MODULES.get(str(game.get("scene")), (None, "Unknown"))
        )
        party = [
            row
            for member in topics["party"].get("members") or []
            if isinstance(member, dict) and (row := self._party_row(member, battle, ids)) is not None
        ]
        enemies = [
            self._enemy_row(enemy)
            for enemy in (battle_state.get("enemies") or [] if battle else [])
            if isinstance(enemy, dict)
        ]
        self._tick_log(battle, party, enemies, limit_lines)
        seconds = max(0, int_or(game.get("play_time_seconds"), 0))
        level, materia = _records_party_aggregates(party, None)
        return {
            "battle": battle,
            "battle_ui": battle,
            "current_module": module,
            "current_module_name": module_name,
            "field_name": str(game.get("location") or "").strip(),
            "party": party,
            "characters": [dict(row) for row in party],
            "enemies": enemies,
            "gil": max(0, int_or(game.get("gil"), 0)),
            "playtime_seconds": seconds,
            "playtime_text": f"{seconds // 3600:02d}:{seconds % 3600 // 60:02d}:{seconds % 60:02d}",
            "avg_party_level": level,
            "equipped_materia_count": materia,
            "battle_log": list(self._log),
        }

    def _party_row(
        self, member: Dict[str, Any], battle: bool, ids: Dict[Tuple[str, str], int]
    ) -> Optional[Dict[str, Any]]:
        from .ff7_hook import (
            _ailments_from_status,
            _armor_materia_slot_types,
            _status_effect_from_battle_status,
            _weapon_materia_slot_types,
        )

        slot = int_or(member.get("slot"), -1)
        if slot not in (0, 1, 2):
            return None
        status = status_mask(member.get("statuses"))
        weapon, armor = (
            value if isinstance(value, dict) else {} for value in (member.get("weapon"), member.get("armor"))
        )
        names = {
            "weapon": str(weapon.get("name") or "").strip(),
            "armor": str(armor.get("name") or "").strip(),
            "accessory": str(member.get("accessory") or "").strip(),
        }
        gear = {kind: ids.get((kind, name), -1) if name else -1 for kind, name in names.items()}
        if any(name and gear[kind] < 0 for kind, name in names.items()):
            self._ask_for_ids()
        row: Dict[str, Any] = {
            "party_slot": slot,
            "id": _CHARACTER_IDS.get(str(member.get("character")), -1),
            "name": str(member.get("name") or "").strip(),
            "level": int_or(member.get("level"), 0),
            "hp": max(0, int_or(member.get("hp"), 0)),
            "max_hp": max(0, int_or(member.get("hp_max"), 0)),
            "mp": max(0, int_or(member.get("mp"), 0)),
            "max_mp": max(0, int_or(member.get("mp_max"), 0)),
            "limit": limit_units(member.get("limit_percent")),
            "atb": 0.0,
            "slot_empty": False,
            "row": "BR" if member.get("back_row") is True else "FR",
            "status_effect": _status_effect_from_battle_status(status),
            "weapon_id": gear["weapon"],
            "armor_id": gear["armor"],
            "accessory_id": gear["accessory"],
            "weapon_name": names["weapon"],
            "armor_name": names["armor"],
            "accessory_name": names["accessory"],
            "materia_weapon": _materia_slots(weapon.get("materia")),
            "materia_armor": _materia_slots(armor.get("materia")),
            "materia_weapon_slot_types": _weapon_materia_slot_types(gear["weapon"]),
            "materia_armor_slot_types": _armor_materia_slot_types(gear["armor"]),
        }
        if battle:  # like the memory hook, which has these only during a battle
            row.update(slot=slot, status=status, status_raw=status, ailments=_ailments_from_status(status))
        return row

    @staticmethod
    def _enemy_row(enemy: Dict[str, Any]) -> Dict[str, Any]:
        from .ff7_hook import _ailments_from_status

        status = status_mask(enemy.get("statuses"))
        return {
            "slot": int_or(enemy.get("number"), 0) + 4,  # enemies follow the party in the game's actor list
            "enemy_id": int_or(enemy.get("enemy"), -1),
            "status": status,
            "status_raw": status,
            "ailments": _ailments_from_status(status),
            "hp": 0 if enemy.get("defeated") is True else max(0, int_or(enemy.get("hp"), 0)),
            "max_hp": max(0, int_or(enemy.get("hp_max"), 0)),
            "mp": max(0, int_or(enemy.get("mp"), 0)),
            "max_mp": max(0, int_or(enemy.get("mp_max"), 0)),
            "atb": 0.0,
            "limit": 0,
            "name": str(enemy.get("name") or "").strip() or "?",
            "level": int_or(enemy.get("level"), 0),
            "slot_empty": False,
        }

    def _tick_log(
        self, battle: bool, party: List[Dict[str, Any]], enemies: List[Dict[str, Any]], limit_lines: List[str]
    ) -> None:
        """Battle log from limit breaks and status changes; the API doesn't report other commands."""
        from .ff7_hook import battle_status_lines

        if battle:
            if not self._was_in_battle:
                self._log, self._log_statuses = [], {}
            self._log += limit_lines + battle_status_lines(party, enemies, self._log_statuses)
            self._log = self._log[-200:]
        self._was_in_battle = battle


def _materia_slots(materia: Any) -> List[Dict[str, Any]]:
    """All eight slots; the API lists only the filled ones."""
    from .ff7_hook import _materia_orb_stem

    slots: List[Dict[str, Any]] = [
        {"id": 0xFF, "ap": 0, "empty": True, "orb": "", "name": ""} for _ in range(8)
    ]
    for item in materia if isinstance(materia, list) else []:
        if not isinstance(item, dict):
            continue
        slot, materia_id = int_or(item.get("slot"), -1), int_or(item.get("id"), 0xFF)
        if 0 <= slot < 8 and 0 <= materia_id < 0xFF:
            slots[slot] = {
                "id": materia_id,
                "ap": 0,  # not in the API, which has the level
                "level": int_or(item.get("level"), 0),
                "empty": False,
                "orb": _materia_orb_stem(materia_id),
                "name": str(item.get("name") or "").strip(),
            }
    return slots
