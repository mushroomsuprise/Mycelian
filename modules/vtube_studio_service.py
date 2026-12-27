# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""VTube Studio over its plugin API: hotkeys, expressions and thrown items.

VTube Studio runs a WebSocket server (port 8001) once the user turns on "Allow Plugin API access".
The first time, it asks the user to allow Mycelian and then hands out a token, which is kept
encrypted at ``VTubeStudio/token``. After a "no", Mycelian doesn't ask again by itself.

A worker thread keeps the connection; requests come from other threads (``request`` waits for its
answer), so callers on an event loop go through ``asyncio.to_thread``. The API has no "throw", so
:meth:`VTubeStudioService.throw_item` loads an item off screen, moves it to the model, lets it
drop and unloads it.

Settings live in the database at ``VTubeStudio/settings``.
"""

from __future__ import annotations

import json
import logging
import random
import threading
import uuid
from dataclasses import asdict, dataclass, fields
from typing import Any, Callable, Dict, List, Optional

from .hub_safe_lock import HubSafeLock, HubSafeRLock
from .reconnect import Backoff, StopSignal, run_websocket

logger = logging.getLogger(__name__)

DB_PATH = "VTubeStudio/settings"
TOKEN_PATH = "VTubeStudio/token"
DEFAULT_PORT = 8001
PLUGIN_NAME = "Mycelian"
PLUGIN_DEVELOPER = "Mycelian"
REQUEST_TIMEOUT_S = 5.0
RESTART_WAIT_S = 0.3  # saving settings must not hold up the window; an old connection ends by itself
APPROVAL_TIMEOUT_S = 600.0  # the user has to click Allow
MAX_IN_AIR = 30  # VTube Studio holds 60 items per scene, the user's own included
FLIGHT_S, FALL_S = 0.35, 0.65
ANY_ITEM = "*"
_ITEM_TYPES = ("PNG", "JPG", "GIF", "AnimationFolder")  # not Live2D items: they are props to wear, not to throw

_NOT_AUTHENTICATED, _DENIED = 8, 50
_ERRORS = {
    1: "Plugin access is turned off in VTube Studio",
    _NOT_AUTHENTICATED: "VTube Studio doesn't know Mycelian yet",
    _DENIED: "Mycelian wasn't allowed in VTube Studio",
    51: "VTube Studio is already asking whether to allow Mycelian",
    200: "VTube Studio is still busy with earlier hotkeys",
    201: "No model is loaded in VTube Studio",
    202: "The loaded model doesn't have that hotkey",
    203: "That hotkey was used a moment ago",
    650: "That isn't an expression file",
    651: "The loaded model doesn't have that expression",
    652: "No model is loaded in VTube Studio",
    751: "VTube Studio doesn't have that item",
    753: "VTube Studio can't load items right now",
    754: "There are too many items in VTube Studio's scene",
}


class VTubeStudioError(Exception):
    """A request failed; the message can be shown to the user."""

    def __init__(self, message: str, code: int = 0):
        super().__init__(message)
        self.code = code


@dataclass
class VTubeStudioSettings:
    enabled: bool = False
    host: str = "127.0.0.1"
    port: int = DEFAULT_PORT


def _load_token() -> str:
    try:
        from . import database_manager
        from .encryption_utils import ensure_decrypted

        data, found = database_manager.get_data_checked(TOKEN_PATH)
        value = data.get("token") if found and isinstance(data, dict) else ""
        return ensure_decrypted(value) or "" if value else ""
    except Exception:
        logger.debug("VTube Studio token load failed", exc_info=True)
        return ""


def _save_token(token: str) -> None:
    try:
        from . import database_manager
        from .encryption_utils import ensure_encrypted

        database_manager.set_data(TOKEN_PATH, {"token": ensure_encrypted(token) if token else ""})
    except Exception:
        logger.warning("Couldn't save the VTube Studio approval", exc_info=True)


class _Waiting:
    def __init__(self, ws: Any) -> None:
        self.ws = ws  # the connection the question went out on
        self.done = threading.Event()
        self.reply: Optional[Dict[str, Any]] = None


class VTubeStudioService:
    def __init__(self, app_factory: Optional[Callable[..., Any]] = None) -> None:
        self._app_factory = app_factory
        self._lock = HubSafeRLock()
        self.settings = VTubeStudioSettings()
        self._loaded = False
        self._stop = StopSignal()
        self._thread: Optional[threading.Thread] = None
        self._ws: Any = None
        self._waiting: Dict[str, _Waiting] = {}
        self._refused = False  # the user said no: wait until they ask for it
        self._in_air = 0
        self._off_timers: Dict[str, threading.Timer] = {}
        self.status = "off"  # off | connecting | approve | connected | error
        self.status_detail = ""
        self.model = ""
        self.hotkeys: List[Dict[str, str]] = []  # id, name, type
        self.expressions: List[Dict[str, Any]] = []  # file, name, active
        self.items: List[str] = []

    # -- settings -----------------------------------------------------------------------

    def load(self) -> VTubeStudioSettings:
        with self._lock:
            if self._loaded:
                return self.settings
            try:
                from . import database_manager

                data, found = database_manager.get_data_checked(DB_PATH)
            except Exception:
                logger.debug("VTube Studio settings load failed", exc_info=True)
                return self.settings
            self._loaded = True
            if found and isinstance(data, dict):
                known = {f.name for f in fields(VTubeStudioSettings)}
                self.settings = VTubeStudioSettings(**{k: v for k, v in data.items() if k in known})
            return self.settings

    def save_settings(self, settings: VTubeStudioSettings) -> bool:
        settings.host = settings.host.strip() or "127.0.0.1"
        try:
            from . import database_manager

            ok = bool(database_manager.set_data(DB_PATH, asdict(settings)))
        except Exception:
            logger.warning("Couldn't save the VTube Studio settings", exc_info=True)
            ok = False
        if ok:
            with self._lock:
                self.settings, self._loaded = settings, True
            self.restart()
        return ok

    # -- lifecycle ------------------------------------------------------------------------

    def start(self) -> None:
        if not self.load().enabled:
            self._set_status("off", "")
            return
        if self._thread is not None and self._thread.is_alive() and not self._stop.is_set():
            return
        self._refused = False
        self._stop = StopSignal()
        self._thread = threading.Thread(target=self._run, name="VTubeStudio", daemon=True)
        self._thread.start()

    def stop(self, join_timeout: float = 3.0) -> None:
        self._stop.set()
        with self._lock:
            timers, self._off_timers = list(self._off_timers.values()), {}
        for timer in timers:
            timer.cancel()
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
        self.stop(join_timeout=RESTART_WAIT_S)
        self.start()

    def _set_status(self, status: str, detail: str) -> None:
        self.status, self.status_detail = status, detail

    # -- requests -------------------------------------------------------------------------

    def request(self, kind: str, data: Optional[Dict[str, Any]] = None, *, timeout: float = REQUEST_TIMEOUT_S) -> Dict[str, Any]:
        """Send one request and wait for its answer. Raises :class:`VTubeStudioError`."""
        ws = self._ws
        if ws is None:
            raise VTubeStudioError("VTube Studio isn't connected")
        rid, waiting = uuid.uuid4().hex, _Waiting(ws)
        with self._lock:
            self._waiting[rid] = waiting
        try:
            ws.send(json.dumps({"apiName": "VTubeStudioPublicAPI", "apiVersion": "1.0", "requestID": rid,
                                "messageType": kind, "data": data or {}}))
            answered = waiting.done.wait(timeout)
        except Exception as e:
            raise VTubeStudioError("The connection to VTube Studio was lost") from e
        finally:
            with self._lock:
                self._waiting.pop(rid, None)
        if not answered:
            raise VTubeStudioError("VTube Studio didn't answer")
        if waiting.reply is None:
            raise VTubeStudioError("The connection to VTube Studio was lost")
        body = waiting.reply.get("data") or {}
        if waiting.reply.get("messageType") == "APIError":
            code = int(body.get("errorID") or 0)
            raise VTubeStudioError(_ERRORS.get(code) or f"VTube Studio said: {body.get('message') or 'error ' + str(code)}", code)
        return body

    def _on_message(self, text: Any) -> None:
        try:
            reply = json.loads(text if isinstance(text, str) else text.decode("utf-8", "replace"))
        except (ValueError, AttributeError):
            return
        if not isinstance(reply, dict):
            return
        if reply.get("messageType") == "ModelLoadedEvent":
            self._spawn(self._read_catalog_quietly, "VTubeStudioModel")
            return
        with self._lock:
            waiting = self._waiting.get(str(reply.get("requestID") or ""))
        if waiting is not None:
            waiting.reply = reply
            waiting.done.set()

    @staticmethod
    def _spawn(target: Callable[..., None], name: str, *args: Any) -> None:
        threading.Thread(target=target, args=args, name=name, daemon=True).start()

    # -- connection -----------------------------------------------------------------------

    def _run(self) -> None:
        stop, backoff = self._stop, Backoff(2.0, 20.0)
        while not stop.is_set():
            settings = self.settings
            if self.status != "error":
                self._set_status("connecting", "Open VTube Studio and turn on its plugin access")
            session: List[threading.Thread] = []

            def on_open(ws: Any) -> None:
                if stop.is_set():  # it took so long that the settings have changed since
                    ws.close()
                    return
                # Signing in waits for answers, and those are read by this thread.
                thread = threading.Thread(target=self._sign_in, args=(ws, backoff), name="VTubeStudioSignIn", daemon=True)
                session.append(thread)
                thread.start()

            app = self._make_app(f"ws://{settings.host}:{settings.port}", on_open=on_open,
                                 on_message=lambda _ws, text: self._on_message(text),
                                 on_error=lambda _ws, error: logger.debug("VTube Studio connection: %s", error))
            self._ws = app
            try:
                run_websocket(app, stop, ping_interval=30, ping_timeout=10)
            except Exception:
                logger.debug("VTube Studio connection ended", exc_info=True)
            finally:
                # After a restart these may belong to the next connection already.
                if self._ws is app:
                    self._ws = None
                with self._lock:
                    waiting = [w for w in self._waiting.values() if w.ws is app]
                for w in waiting:
                    w.done.set()
                for thread in session:
                    thread.join(timeout=2.0)
            if stop.is_set():
                break
            if self._refused:
                stop.wait()  # until the user presses Connect again, or saves
                break
            if self.status != "error" or not session:
                self._set_status("connecting", "Open VTube Studio and turn on its plugin access")
            stop.wait(backoff.next())

    def _make_app(self, url: str, **callbacks: Any) -> Any:
        if self._app_factory is not None:
            return self._app_factory(url, **callbacks)
        import websocket  # websocket-client

        return websocket.WebSocketApp(url, **callbacks)

    def _sign_in(self, ws: Any, backoff: Backoff) -> None:
        me = {"pluginName": PLUGIN_NAME, "pluginDeveloper": PLUGIN_DEVELOPER}
        try:
            token = _load_token()
            known = bool(token) and bool(self.request("AuthenticationRequest", {**me, "authenticationToken": token}).get("authenticated"))
            if not known:
                self._set_status("approve", "Click Allow in VTube Studio")
                token = str(self.request("AuthenticationTokenRequest", me, timeout=APPROVAL_TIMEOUT_S).get("authenticationToken") or "")
                if not self.request("AuthenticationRequest", {**me, "authenticationToken": token}).get("authenticated"):
                    raise VTubeStudioError("VTube Studio didn't accept Mycelian")
                _save_token(token)
            self._read_catalog()
            self.request("EventSubscriptionRequest", {"eventName": "ModelLoadedEvent", "subscribe": True, "config": {}})
            backoff.connected()
            self._set_status("connected", "")
            return
        except VTubeStudioError as e:
            if self._stop.is_set():
                return
            if e.code == _DENIED:
                self._refused = True
            lost = self._ws is not ws
            self._set_status("connecting" if lost and not self._refused else "error", f"{e}.")
        except Exception:
            logger.warning("VTube Studio sign-in failed", exc_info=True)
            self._set_status("error", "Something went wrong. The details are in the log.")
        try:
            ws.close()
        except Exception:
            pass

    # -- what can be used ------------------------------------------------------------------

    def _read_catalog(self) -> None:
        reply = self.request("HotkeysInCurrentModelRequest")
        self.model = str(reply.get("modelName") or "") if reply.get("modelLoaded") else ""
        self.hotkeys = [{"id": str(h.get("hotkeyID") or ""), "name": str(h.get("name") or h.get("file") or h.get("type") or ""),
                         "type": str(h.get("type") or "")} for h in reply.get("availableHotkeys") or [] if h.get("hotkeyID")]
        self.expressions = []
        if self.model:
            reply = self.request("ExpressionStateRequest", {"details": False, "expressionFile": ""})
            self.expressions = [{"file": str(x.get("file") or ""), "name": str(x.get("name") or x.get("file") or ""),
                                 "active": bool(x.get("active"))} for x in reply.get("expressions") or [] if x.get("file")]
        reply = self.request("ItemListRequest", {"includeAvailableSpots": False, "includeItemInstancesInScene": False,
                                                 "includeAvailableItemFiles": True, "onlyItemsWithFileName": "", "onlyItemsWithInstanceID": ""})
        self.items = [str(x["fileName"]) for x in reply.get("availableItemFiles") or []
                      if x.get("fileName") and x.get("type") in _ITEM_TYPES]

    def _read_catalog_quietly(self) -> None:
        try:
            self._read_catalog()
        except VTubeStudioError as e:
            logger.debug("VTube Studio lists not read: %s", e)

    def refresh(self) -> None:
        """Read hotkeys, expressions and items again. Raises :class:`VTubeStudioError`."""
        self._need_connection()
        self._read_catalog()

    def _need_connection(self) -> None:
        if self.status != "connected":
            raise VTubeStudioError("VTube Studio isn't connected")

    # -- actions ---------------------------------------------------------------------------

    def trigger_hotkey(self, hotkey: str) -> str:
        """Press a hotkey by id or name. Returns its name."""
        self._need_connection()
        wanted = hotkey.strip()
        found = next((h for h in self.hotkeys if h["id"] == wanted), None) or next(
            (h for h in self.hotkeys if h["name"].casefold() == wanted.casefold()), None)
        # An unknown one still goes out: it may be new, or belong to a model loaded this second.
        self.request("HotkeyTriggerRequest", {"hotkeyID": found["id"] if found else wanted})
        return found["name"] if found else wanted

    def set_expression(self, expression: str, mode: str = "on", seconds: float = 0) -> bool:
        """Turn an expression on, off or over (toggle); with ``seconds``, off again after that. Returns whether it's on now."""
        self._need_connection()
        wanted = expression.strip()
        found = next((x for x in self.expressions if wanted.casefold() in (x["file"].casefold(), x["name"].casefold())), None)
        file = found["file"] if found else wanted
        if mode == "toggle":
            state = self.request("ExpressionStateRequest", {"details": False, "expressionFile": file}).get("expressions") or []
            active = not any(x.get("active") for x in state)
        else:
            active = mode != "off"
        self._switch(file, active)
        with self._lock:
            timer = self._off_timers.pop(file, None)
            if timer is not None:
                timer.cancel()
            if active and seconds > 0:
                timer = threading.Timer(seconds, self._expression_over, (file,))
                timer.daemon = True
                self._off_timers[file] = timer
                timer.start()
        return active

    def _switch(self, file: str, active: bool) -> None:
        self.request("ExpressionActivationRequest", {"expressionFile": file, "fadeTime": 0.25, "active": active})

    def _expression_over(self, file: str) -> None:
        with self._lock:
            self._off_timers.pop(file, None)
        try:
            self._switch(file, False)
        except VTubeStudioError as e:
            logger.info("VTube Studio expression %s stayed on: %s", file, e)

    def throw_item(self, item: str, *, count: int = 1, size: float = 0.25, side: str = "random", height: float = 0.25) -> int:
        """Throw items at the model. ``height``: where they hit, from its middle (screen halves). Returns how many fly."""
        self._need_connection()
        if item != ANY_ITEM:
            known = {name.casefold(): name for name in self.items}
            if item.strip().casefold() not in known:
                self.refresh()
                known = {name.casefold(): name for name in self.items}
            item = known.get(item.strip().casefold(), "")
        if not self.items or not item:
            raise VTubeStudioError(_ERRORS[751], 751)
        where = self.request("CurrentModelRequest")
        if not where.get("modelLoaded"):
            raise VTubeStudioError(_ERRORS[201], 201)
        at = where.get("modelPosition") or {}
        target = (float(at.get("positionX") or 0), max(-1.0, min(1.0, float(at.get("positionY") or 0) + height)))
        with self._lock:
            count = min(max(1, count), MAX_IN_AIR - self._in_air)
            if count <= 0:
                raise VTubeStudioError("Too many items are still in the air")
            self._in_air += count
        for i in range(count):
            file = random.choice(self.items) if item == ANY_ITEM else item
            left = side == "left" or (side != "right" and random.random() < 0.5)
            self._spawn(self._throw_one, "VTubeStudioThrow", file, i * 0.12, -1 if left else 1, target, max(0.05, min(1.0, size)))
        return count

    def _throw_one(self, file: str, wait: float, side: int, target: Any, size: float) -> None:
        """``side``: -1 comes from the left, 1 from the right."""
        instance = ""
        try:
            if self._stop.wait(wait):
                return
            x, y = target[0] + random.uniform(-0.06, 0.06), target[1] + random.uniform(-0.06, 0.06)
            start_y = max(-0.9, min(0.9, y + random.uniform(-0.5, 0.4)))
            instance = str(self.request("ItemLoadRequest", {
                "fileName": file, "positionX": side * 1.35, "positionY": start_y, "size": size, "rotation": 0, "fadeTime": 0,
                "order": random.randint(20, 29), "failIfOrderTaken": False, "smoothing": 0, "censored": False, "flipped": False,
                "locked": False, "unloadWhenPluginDisconnects": True,
            }).get("instanceID") or "")
            self._move(instance, FLIGHT_S, "linear", x, y, size, side * 180)
            self._stop.wait(FLIGHT_S)
            self._move(instance, FALL_S, "easeIn", x + side * random.uniform(0.15, 0.6), -1.6, size, side * 350)
            self._stop.wait(FALL_S)
        except VTubeStudioError as e:
            logger.info("A thrown item didn't make it: %s", e)
        finally:
            if instance:
                try:
                    self.request("ItemUnloadRequest", {
                        "unloadAllInScene": False, "unloadAllLoadedByThisPlugin": False,
                        "allowUnloadingItemsLoadedByUserOrOtherPlugins": False, "instanceIDs": [instance], "fileNames": [],
                    })
                except VTubeStudioError:
                    pass  # it goes away with the connection
            with self._lock:
                self._in_air -= 1

    def _move(self, instance: str, seconds: float, fade: str, x: float, y: float, size: float, rotation: float) -> None:
        self.request("ItemMoveRequest", {"itemsToMove": [{
            "itemInstanceID": instance, "timeInSeconds": seconds, "fadeMode": fade, "positionX": round(x, 3), "positionY": round(y, 3),
            "size": size, "rotation": rotation, "order": -1000, "setFlip": False, "flip": False, "userCanStop": False,
        }]})


_instance: Optional[VTubeStudioService] = None
_instance_lock = HubSafeLock()


def get_vtube_studio_service() -> VTubeStudioService:
    global _instance
    with _instance_lock:
        if _instance is None:
            _instance = VTubeStudioService()
        return _instance


def start_vtube_studio_service() -> None:
    get_vtube_studio_service().start()


def stop_vtube_studio_service(join_timeout: float = 3.0) -> None:
    if _instance is not None:
        _instance.stop(join_timeout=join_timeout)
