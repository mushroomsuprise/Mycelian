# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Live text feed from an Archipelago multiworld room (the "console" the Text Client shows).

Connects to the room's MultiServer as a text-only client (``tags: ["TextOnly"]``,
``game: ""``, ``items_handling: 0``) with the user's own slot name, and turns every
``PrintJSON`` packet into a small message with styled segments. Item and location ids are
resolved through each game's DataPackage, which is cached on disk by checksum.

* Server: ``host:port``, ``ws(s)://host:port`` or a room link
  (``https://archipelago.gg/room/<id>``). A room link is looked up again on every
  (re)connect through ``/api/room_status/<id>`` because the port changes when a sleeping
  room restarts.
* With ``no_join`` set, the room is followed through its website's tracker API instead
  (``archipelago_tracker``): nobody sees Mycelian join, but lines are late and fewer.
* Every message goes to overlays as ``archipelago_message``; the last ``BACKLOG_SIZE`` are
  replayed to an overlay that sends ``archipelago_request_backlog`` (refresh, scene switch).
* Settings live in the database at ``Archipelago/settings``; the password is encrypted.

Protocol: https://github.com/ArchipelagoMW/Archipelago/blob/main/docs/network%20protocol.md
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import threading
import time
import uuid
from collections import deque
from dataclasses import asdict, dataclass, fields
from typing import Any, Callable, Deque, Dict, List, Optional, Tuple
from urllib.parse import urlsplit

from .hub_safe_lock import HubSafeLock, HubSafeRLock
from .reconnect import Backoff, StopSignal

logger = logging.getLogger(__name__)

DB_PATH = "Archipelago/settings"
DEFAULT_PORT = 38281
BACKLOG_SIZE = 200
MAX_FRAME = 16 * 1024 * 1024
CACHE_DIR = "archipelago_cache"
CLIENT_VERSION = {"major": 0, "minor": 6, "build": 8, "class": "Version"}
_SECRETS = ("password",)
_HTTP_TIMEOUT_S = 15.0
# Refusals the user has to fix in settings; retrying would only spam Join/Part to the room.
_FATAL_REFUSALS = {
    "InvalidSlot": "The slot name isn't in this room. Use the name from your YAML (not an alias).",
    "InvalidPassword": "The room password was wrong.",
    "IncompatibleVersion": "This server needs a different client version.",
    "InvalidGame": "The server refused the text-only connection.",
}

FLAG_PROGRESSION, FLAG_USEFUL, FLAG_TRAP = 1, 2, 4

# PrintJSON type -> feed category (what the overlay's message toggles filter on).
_CATEGORIES = {
    "ItemSend": "item",
    "ItemCheat": "cheat",
    "Hint": "hint",
    "Join": "join",
    "Part": "join",
    "Chat": "chat",
    "ServerChat": "server",
    "TagsChanged": "server",
    "CommandResult": "server",
    "AdminCommandResult": "server",
    "Goal": "goal",
    "Release": "goal",
    "Collect": "goal",
    "Countdown": "countdown",
}
_DROPPED_TYPES = {"Tutorial"}
HINT_STATUS = {0: "unspecified", 10: "no_priority", 20: "avoid", 30: "priority", 40: "found"}


@dataclass
class ArchipelagoSettings:
    enabled: bool = False
    server: str = ""
    slot: str = ""
    password: str = ""
    no_join: bool = False  # follow the website's tracker instead of joining as the slot

    def credentials_ready(self) -> bool:
        # The tracker lists every player, so the slot name only marks which one is the user.
        return bool(self.server.strip() and (self.slot.strip() or self.no_join))


# -- server address ----------------------------------------------------------------------

_ROOM_RE = re.compile(r"/room/([A-Za-z0-9_-]+)")


def parse_server(text: str) -> Dict[str, Any]:
    """Classify what the user typed.

    Returns ``{"room_id", "base"}`` for a room link, otherwise ``{"schemes", "host", "port"}``
    where ``schemes`` is the order to try (``wss`` first unless the user named one).
    Raises ``ValueError`` for an empty or unusable value.
    """
    raw = (text or "").strip()
    if not raw:
        raise ValueError("Enter the server address or room link")
    if raw.startswith("/connect "):
        raw = raw[len("/connect "):].strip()
    probe = raw if "://" in raw else "//" + raw
    parts = urlsplit(probe)
    scheme = parts.scheme.lower()
    match = _ROOM_RE.search(parts.path or "")
    if match and scheme in ("", "http", "https"):
        base_scheme = scheme or "https"
        return {"room_id": match.group(1), "base": f"{base_scheme}://{parts.netloc}"}
    if scheme in ("http", "https"):
        raise ValueError("That link isn't a room link (…/room/<id>)")
    if scheme not in ("", "ws", "wss", "archipelago"):
        raise ValueError(f"Unsupported address type: {scheme}")
    host = parts.hostname or ""
    if not host:
        raise ValueError("The server address has no host name")
    try:
        port = parts.port or DEFAULT_PORT
    except ValueError as exc:
        raise ValueError("The port must be a number") from exc
    schemes = [scheme] if scheme in ("ws", "wss") else ["wss", "ws"]
    return {"schemes": schemes, "host": host, "port": port}


def resolve_room(room_id: str, base: str, http_get: Optional[Callable[..., Any]] = None) -> Tuple[str, int]:
    """Wake a hosted room and return ``(host, port)`` from its status API."""
    if http_get is None:
        import requests

        http_get = requests.get
    try:
        # Opening the room page is what wakes a sleeping room on the WebHost.
        http_get(f"{base}/room/{room_id}", timeout=_HTTP_TIMEOUT_S)
    except Exception:
        logger.debug("archipelago room wake request failed", exc_info=True)
    resp = http_get(f"{base}/api/room_status/{room_id}", timeout=_HTTP_TIMEOUT_S)
    if getattr(resp, "status_code", 200) == 404:
        raise ValueError("That room wasn't found")
    resp.raise_for_status()
    try:
        data = resp.json() or {}
    except ValueError as exc:  # requests' JSONDecodeError is a ValueError; a bad page is transient
        raise ConnectionError("The room status page didn't answer") from exc
    port = data.get("last_port")
    if not isinstance(port, int) or port <= 0:
        raise ConnectionError("The room hasn't started yet")
    return urlsplit(base).hostname or "", port


# -- data package cache ---------------------------------------------------------------------


def _cache_dir() -> str:
    from .path_utils import get_data_path

    path = get_data_path(CACHE_DIR)
    os.makedirs(path, exist_ok=True)
    return path


def _cache_file(game: str, checksum: str) -> str:
    key = hashlib.sha1(game.encode("utf-8")).hexdigest()[:16]
    safe_sum = re.sub(r"[^A-Za-z0-9]", "", checksum or "")[:64] or "none"
    return os.path.join(_cache_dir(), f"{key}_{safe_sum}.json")


def load_cached_package(game: str, checksum: str) -> Optional[Dict[str, Any]]:
    if not checksum:
        return None
    try:
        with open(_cache_file(game, checksum), "r", encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) and data.get("game") == game else None


def save_cached_package(game: str, package: Dict[str, Any]) -> None:
    checksum = str(package.get("checksum") or "")
    if not checksum:
        return
    data = {
        "game": game,
        "item_name_to_id": package.get("item_name_to_id") or {},
        "location_name_to_id": package.get("location_name_to_id") or {},
    }
    path = _cache_file(game, checksum)
    tmp = path + ".tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(data, fh)
        os.replace(tmp, path)
    except OSError:
        logger.debug("archipelago data package cache write failed", exc_info=True)


# -- room state + rendering -------------------------------------------------------------------


class RoomContext:
    """Names known for the current room: players on our team, slot games, id -> name maps."""

    def __init__(self) -> None:
        self.team = 0
        self.slot = 0
        self.players: Dict[int, str] = {}
        self.slot_info: Dict[int, Dict[str, Any]] = {}
        self.items: Dict[str, Dict[int, str]] = {}
        self.locations: Dict[str, Dict[int, str]] = {}
        self.seed = ""

    def add_package(self, game: str, package: Dict[str, Any]) -> None:
        self.items[game] = {int(v): k for k, v in (package.get("item_name_to_id") or {}).items()}
        self.locations[game] = {int(v): k for k, v in (package.get("location_name_to_id") or {}).items()}

    def set_players(self, players: Any) -> None:
        for p in players or []:
            if isinstance(p, dict) and int(p.get("team", -1)) == self.team:
                self.players[int(p.get("slot", 0))] = str(p.get("alias") or p.get("name") or "")

    def set_slot_info(self, slot_info: Any) -> None:
        for key, info in (slot_info or {}).items():
            try:
                self.slot_info[int(key)] = info if isinstance(info, dict) else {}
            except (TypeError, ValueError):
                continue

    def game_of(self, slot: int) -> str:
        return str((self.slot_info.get(slot) or {}).get("game") or "")

    def player_name(self, slot: int) -> str:
        if slot == 0:
            return "Archipelago"
        return self.players.get(slot) or str((self.slot_info.get(slot) or {}).get("name") or f"Player {slot}")

    def is_self(self, slot: int) -> bool:
        if slot == self.slot and slot:
            return True
        info = self.slot_info.get(slot) or {}
        return int(info.get("type", 1) or 1) == 2 and self.slot in (info.get("group_members") or [])

    def item_name(self, item_id: int, slot: int) -> str:
        return self.items.get(self.game_of(slot), {}).get(item_id) or self.items.get("Archipelago", {}).get(
            item_id) or f"Item {item_id}"

    def location_name(self, location_id: int, slot: int) -> str:
        return self.locations.get(self.game_of(slot), {}).get(location_id) or self.locations.get(
            "Archipelago", {}).get(location_id) or f"Location {location_id}"


def item_class(flags: int) -> str:
    """The official client's priority: progression, then useful, then trap; nothing set = filler."""
    if flags & FLAG_PROGRESSION:
        return "progression"
    if flags & FLAG_USEFUL:
        return "useful"
    if flags & FLAG_TRAP:
        return "trap"
    return "filler"


def _int(value: Any, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def render_segments(parts: Any, ctx: RoomContext) -> List[Dict[str, Any]]:
    """JSONMessagePart list -> ``[{text, kind, ...}]`` with names resolved."""
    out: List[Dict[str, Any]] = []
    for part in parts or []:
        if not isinstance(part, dict):
            continue
        ptype = part.get("type") or "text"
        text = str(part.get("text", ""))
        if ptype == "player_id":
            slot = _int(text)
            out.append({"text": ctx.player_name(slot), "kind": "player", "self": ctx.is_self(slot)})
        elif ptype == "player_name":
            out.append({"text": text, "kind": "player", "self": text == ctx.player_name(ctx.slot)})
        elif ptype in ("item_id", "item_name"):
            flags = _int(part.get("flags"))
            name = ctx.item_name(_int(text), _int(part.get("player"))) if ptype == "item_id" else text
            out.append({"text": name, "kind": "item", "flags": flags, "class": item_class(flags)})
        elif ptype in ("location_id", "location_name"):
            name = ctx.location_name(_int(text), _int(part.get("player"))) if ptype == "location_id" else text
            out.append({"text": name, "kind": "location"})
        elif ptype == "entrance_name":
            out.append({"text": text, "kind": "entrance"})
        elif ptype == "hint_status":
            status = _int(part.get("hint_status"))
            out.append({"text": text, "kind": "hint_status", "status": HINT_STATUS.get(status, "unknown")})
        elif ptype == "color":
            out.append({"text": text, "kind": "text", "color": str(part.get("color") or "")})
        else:
            out.append({"text": text, "kind": "text"})
    return out


def render_print_json(packet: Dict[str, Any], ctx: RoomContext, msg_id: int = 0,
                      now: Optional[float] = None) -> Optional[Dict[str, Any]]:
    """One ``PrintJSON`` packet -> the overlay message, or ``None`` when it shouldn't show."""
    ptype = str(packet.get("type") or "")
    if ptype in _DROPPED_TYPES:
        return None
    segments = render_segments(packet.get("data"), ctx)
    text = "".join(s["text"] for s in segments)
    if not text.strip():
        return None
    msg: Dict[str, Any] = {
        "id": msg_id,
        "ts": now if now is not None else time.time(),
        "type": ptype or "Text",
        "category": _CATEGORIES.get(ptype, "server"),
        "text": text,
        "segments": segments,
        "involves_self": False,
        "sender": "", "receiver": "", "item": "", "location": "", "item_class": "",
        "sender_self": False, "receiver_self": False, "self_find": False,
    }
    item = packet.get("item") if isinstance(packet.get("item"), dict) else None
    if ptype in ("ItemSend", "ItemCheat", "Hint") and item is not None:
        receiver = _int(packet.get("receiving"))
        sender = _int(item.get("player"))
        flags = _int(item.get("flags"))
        msg.update({
            "sender": ctx.player_name(sender),
            "receiver": ctx.player_name(receiver),
            "item": ctx.item_name(_int(item.get("item")), receiver),
            "location": ctx.location_name(_int(item.get("location")), sender),
            "item_class": item_class(flags),
            "item_flags": flags,
            "sender_self": ctx.is_self(sender),
            "receiver_self": ctx.is_self(receiver),
            "self_find": sender == receiver,
        })
        msg["involves_self"] = msg["sender_self"] or msg["receiver_self"]
        if ptype == "ItemSend" and sender == receiver:
            msg["category"] = "self_item"
        if ptype == "Hint":
            msg["found"] = bool(packet.get("found"))
    elif ptype in ("Join", "Part", "Chat", "Goal", "Release", "Collect", "TagsChanged"):
        slot = _int(packet.get("slot"))
        msg["sender"] = ctx.player_name(slot) if slot else ""
        msg["sender_self"] = ctx.is_self(slot)
        msg["involves_self"] = msg["sender_self"]
        if ptype == "Chat":
            msg["message"] = str(packet.get("message") or "")
    elif ptype == "Countdown":
        msg["countdown"] = _int(packet.get("countdown"))
    return msg


# -- service -------------------------------------------------------------------------------------


class _Refused(Exception):
    def __init__(self, errors: List[str]) -> None:
        super().__init__(", ".join(errors))
        self.errors = errors


class ArchipelagoService:
    def __init__(self, clock: Callable[[], float] = time.time) -> None:
        self.clock = clock
        self._lock = HubSafeRLock()
        self.settings = ArchipelagoSettings()
        self._loaded = False
        self._stop = StopSignal()
        self._backoff = Backoff(2.0, 60.0)
        self._thread: Optional[threading.Thread] = None
        self._ws: Any = None
        self._uuid = uuid.uuid4().hex
        self.status = "off"  # off | connecting | connected | error
        self.status_detail = ""
        self.ctx = RoomContext()
        self.backlog: Deque[Dict[str, Any]] = deque(maxlen=BACKLOG_SIZE)
        self._next_id = 1
        self._games: List[str] = []
        self._joined = False

    # -- settings -----------------------------------------------------------------------

    def load(self) -> ArchipelagoSettings:
        with self._lock:
            if self._loaded:
                return self.settings
            self._loaded = True
            try:
                from . import database_manager
                from .encryption_utils import ensure_decrypted

                data, found = database_manager.get_data_checked(DB_PATH)
            except Exception:
                logger.debug("archipelago settings load failed", exc_info=True)
                return self.settings
            if found and isinstance(data, dict):
                known = {f.name for f in fields(ArchipelagoSettings)}
                values = {k: v for k, v in data.items() if k in known}
                for key in _SECRETS:
                    if values.get(key):
                        try:
                            values[key] = ensure_decrypted(values[key])
                        except Exception:
                            values[key] = ""
                self.settings = ArchipelagoSettings(**values)
            return self.settings

    def save_settings(self, settings: ArchipelagoSettings, restart: bool = True) -> bool:
        settings.server = settings.server.strip()
        settings.slot = settings.slot.strip()
        with self._lock:
            self.settings = settings
            self._loaded = True
        data = asdict(settings)
        try:
            from . import database_manager
            from .encryption_utils import ensure_encrypted

            for key in _SECRETS:
                if data.get(key):
                    data[key] = ensure_encrypted(data[key])
            ok = bool(database_manager.set_data(DB_PATH, data))
        except Exception:
            logger.warning("Couldn't save Archipelago settings", exc_info=True)
            ok = False
        if restart:
            self.restart()
        return ok

    # -- state ----------------------------------------------------------------------------

    def snapshot(self) -> Dict[str, Any]:
        with self._lock:
            ctx = self.ctx
            return {
                "status": self.status,
                "detail": self.status_detail,
                "connected": self.status == "connected",
                "slot": ctx.player_name(ctx.slot) if ctx.slot else self.settings.slot,
                "players": len([s for s, i in ctx.slot_info.items() if int(i.get("type", 1) or 1) != 2]),
                "games": len([g for g in self._games if g != "Archipelago"]),
                "seed": ctx.seed,
            }

    def get_backlog(self) -> List[Dict[str, Any]]:
        with self._lock:
            return list(self.backlog)

    def _set_status(self, status: str, detail: str) -> None:
        with self._lock:
            changed = (status, detail) != (self.status, self.status_detail)
            self.status, self.status_detail = status, detail
        if changed:
            self._emit("archipelago_status", self.snapshot())

    def handle_print_json(self, packet: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        with self._lock:
            msg = render_print_json(packet, self.ctx, self._next_id, self.clock())
            if msg is None:
                return None
            self._next_id += 1
            self.backlog.append(msg)
        self._publish_message(msg)
        return msg

    @staticmethod
    def _publish_message(msg: Dict[str, Any]) -> None:
        """One server message is one event: the overlay gets it with its ``event_id``."""
        try:
            from .events import Event, publish

            publish(Event(platform="archipelago", kind="message", message=str(msg.get("text") or ""),
                          payloads={"socket": [("archipelago_message", msg)]}))
        except Exception:
            logger.debug("archipelago_message emit failed", exc_info=True)

    @staticmethod
    def _emit(event: str, payload: Any) -> None:
        try:
            from . import web_engine

            engine = web_engine.web_engine_instance
            if engine is not None:
                engine.safe_emit(event, payload)
        except Exception:
            logger.debug("%s emit failed", event, exc_info=True)

    # -- protocol -------------------------------------------------------------------------

    def connect_packet(self, room_version: Any) -> Dict[str, Any]:
        version = dict(CLIENT_VERSION)
        if isinstance(room_version, dict) and all(isinstance(room_version.get(k), int)
                                                   for k in ("major", "minor", "build")):
            # Echo the server's version so an exact-match (--compatibility 0) server accepts us.
            version = {"major": room_version["major"], "minor": room_version["minor"],
                       "build": room_version["build"], "class": "Version"}
        return {
            "cmd": "Connect",
            "password": self.settings.password or None,
            "game": "",
            "name": self.settings.slot.strip(),
            "uuid": self._uuid,
            "version": version,
            "items_handling": 0,
            "tags": ["TextOnly"],
            "slot_data": False,
        }

    def handle_packet(self, packet: Dict[str, Any]) -> List[Dict[str, Any]]:
        """Process one server packet; return the packets to send back."""
        cmd = packet.get("cmd")
        if cmd == "RoomInfo":
            return self._on_room_info(packet)
        if cmd == "DataPackage":
            games = ((packet.get("data") or {}).get("games") or {})
            with self._lock:
                for game, package in games.items():
                    if isinstance(package, dict):
                        self.ctx.add_package(game, package)
            for game, package in games.items():
                if isinstance(package, dict):
                    save_cached_package(game, package)
            return []
        if cmd == "Connected":
            with self._lock:
                self.ctx.team = _int(packet.get("team"))
                self.ctx.slot = _int(packet.get("slot"))
                self.ctx.players = {}
                self.ctx.set_players(packet.get("players"))
                self.ctx.set_slot_info(packet.get("slot_info"))
                self._joined = True
            self._backoff.connected()
            snap = self.snapshot()
            self._set_status("connected", f"Connected as {snap['slot']}: {snap['players']} players, "
                                          f"{snap['games']} games")
            return []
        if cmd == "ConnectionRefused":
            raise _Refused([str(e) for e in packet.get("errors") or []] or ["Refused"])
        if cmd == "RoomUpdate":
            if packet.get("players"):
                with self._lock:
                    self.ctx.set_players(packet.get("players"))
            return []
        if cmd == "PrintJSON":
            self.handle_print_json(packet)
            return []
        if cmd == "InvalidPacket":
            logger.debug("Archipelago InvalidPacket: %s", packet)
        return []

    def _on_room_info(self, packet: Dict[str, Any]) -> List[Dict[str, Any]]:
        games = [str(g) for g in packet.get("games") or []]
        if "Archipelago" not in games:
            games.append("Archipelago")
        checksums = packet.get("datapackage_checksums") or {}
        out: List[Dict[str, Any]] = []
        with self._lock:
            self.ctx = RoomContext()
            self.ctx.seed = str(packet.get("seed_name") or "")
            self._games = games
        for game in games:
            checksum = str(checksums.get(game) or "")
            cached = load_cached_package(game, checksum)
            if cached is not None:
                with self._lock:
                    self.ctx.add_package(game, cached)
            else:
                # One request per game keeps each frame small (some games' packages are large).
                out.append({"cmd": "GetDataPackage", "games": [game]})
        out.append(self.connect_packet(packet.get("version")))
        return out

    # -- connection -----------------------------------------------------------------------

    def start(self) -> None:
        settings = self.load()
        if not settings.enabled or not settings.credentials_ready():
            missing = "Add the room link first" if settings.no_join else "Add the server and slot name first"
            self._set_status("off", "" if not settings.enabled else missing)
            return
        if self._thread is not None and self._thread.is_alive():
            return
        # A new event per worker: one that outlived stop() (a slow request) must stay stopped.
        self._stop = StopSignal()
        self._thread = threading.Thread(target=self._run, name="Archipelago", daemon=True)
        self._thread.start()

    def stop(self, join_timeout: float = 3.0) -> None:
        self._stop.set()
        ws = self._ws
        if ws is not None:
            try:
                ws.close()
            except Exception:
                pass
        thread = self._thread
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=join_timeout)
        self._thread = None
        self._set_status("off", "")

    def restart(self) -> None:
        self.stop()
        self.start()

    def _targets(self) -> List[str]:
        target = parse_server(self.settings.server)
        if "room_id" in target:
            self._set_status("connecting", "Waking the room…")
            host, port = resolve_room(target["room_id"], target["base"])
            return [f"wss://{host}:{port}", f"ws://{host}:{port}"]
        return [f"{scheme}://{target['host']}:{target['port']}" for scheme in target["schemes"]]

    @staticmethod
    def _open(uri: str) -> Any:
        from websockets.sync.client import connect

        ssl_ctx = None
        if uri.startswith("wss://"):
            import ssl

            import certifi

            ssl_ctx = ssl.create_default_context(cafile=certifi.where())
        return connect(uri, ssl=ssl_ctx, max_size=MAX_FRAME, open_timeout=15, compression="deflate",
                       ping_interval=30, ping_timeout=30, user_agent_header="Mycelian")

    def _connect_any(self, uris: List[str], stop: StopSignal) -> Any:
        last: Optional[BaseException] = None
        for uri in uris:
            if stop.is_set():
                return None
            try:
                return self._open(uri)
            except Exception as exc:  # TLS/handshake failure: try the next scheme
                logger.debug("Archipelago connect %s failed: %s", uri, exc)
                last = exc
        raise ConnectionError(str(last) if last else "Couldn't connect")

    def _session(self, ws: Any, stop: StopSignal) -> None:
        while not stop.is_set():
            try:
                raw = ws.recv(timeout=1.0)
            except TimeoutError:
                continue
            try:
                packets = json.loads(raw)
            except ValueError:
                continue
            if isinstance(packets, dict):
                packets = [packets]
            replies: List[Dict[str, Any]] = []
            for packet in packets if isinstance(packets, list) else []:
                if isinstance(packet, dict):
                    replies.extend(self.handle_packet(packet))
            if replies:
                ws.send(json.dumps(replies))

    def _tracker_feed(self) -> Any:
        from .archipelago_tracker import TrackerFeed

        target = parse_server(self.settings.server)
        if "room_id" not in target:
            raise ValueError("Following without joining needs a room link (…/room/<id>), not a server address")
        return TrackerFeed(target["room_id"], target["base"], self.settings.slot)

    def _follow_tracker(self, feed: Any, stop: StopSignal) -> None:
        from .archipelago_tracker import POLL_INTERVAL_S

        while not stop.is_set():
            packets = feed.poll()
            if stop.is_set():
                return
            with self._lock:
                self.ctx = feed.ctx
                self._games = feed.games
                self._joined = True
            self._backoff.connected()
            snap = self.snapshot()
            self._set_status("connected", f"Following without joining: {snap['players']} players, "
                                          f"{snap['games']} games")
            for packet in packets:
                self.handle_print_json(packet)
            stop.wait(POLL_INTERVAL_S)

    def _run(self) -> None:
        stop = self._stop
        backoff = self._backoff = Backoff(2.0, 60.0)
        feed: Any = None  # kept across retries so nothing is missed or shown twice
        while not stop.is_set():
            self._joined = False
            try:
                self._set_status("connecting", "")
                if self.settings.no_join:
                    if feed is None:
                        feed = self._tracker_feed()
                    self._follow_tracker(feed, stop)
                    break
                ws = self._connect_any(self._targets(), stop)
                if ws is None or stop.is_set():
                    if ws is not None:
                        ws.close()
                    break
                self._ws = ws
                self._set_status("connecting", "Joining the room…")
                try:
                    self._session(ws, stop)
                finally:
                    if self._ws is ws:
                        self._ws = None
                    try:
                        ws.close()
                    except Exception:
                        pass
            except _Refused as refused:
                fatal = [e for e in refused.errors if e in _FATAL_REFUSALS]
                if fatal:
                    # Retrying can't help and would announce a join to the room each time.
                    self._set_status("error", _FATAL_REFUSALS[fatal[0]])
                    return
                self._set_status("error", f"Refused: {refused}")
            except ValueError as exc:  # unusable address or unknown room: the user has to fix settings
                if stop.is_set():
                    break
                self._set_status("error", str(exc)[:200])
                return
            except Exception as exc:
                if stop.is_set():
                    break
                if self._joined:
                    self._set_status("connecting", "Connection lost, reconnecting…")
                else:
                    self._set_status("error", (str(exc) or type(exc).__name__)[:200])
            if stop.is_set():
                break
            stop.wait(backoff.next())


_instance: Optional[ArchipelagoService] = None
_instance_lock = HubSafeLock()


def get_archipelago_service() -> ArchipelagoService:
    global _instance
    with _instance_lock:
        if _instance is None:
            _instance = ArchipelagoService()
        return _instance


def start_archipelago_service() -> None:
    get_archipelago_service().start()


def stop_archipelago_service(join_timeout: float = 3.0) -> None:
    if _instance is not None:
        _instance.stop(join_timeout)
