# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""The user's smart lights and what connectors do with them.

An effect sets a color or flashes, and usually goes back to how the light was after a while.
Each light runs its effect on its own thread, newest wins: a new effect takes over, and the
light still goes back to how it was before the first one. An effect without an end is a normal
change, so nothing is put back.

Lights and bridges live in the database at ``SmartLights/settings``; bridge keys are encrypted.
"""

from __future__ import annotations

import copy
import logging
import random
import threading
import time
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Sequence, Tuple

from . import smart_light_drivers as drivers
from .hub_safe_lock import HubSafeLock, HubSafeRLock
from .smart_light_drivers import GOVEE, HUE, KIND_LABELS, WLED, Color, LightError
from .stored_state import StoredState

logger = logging.getLogger(__name__)

DB_PATH = "SmartLights/settings"
FLASH_STEP_S = 0.5  # light, then dim: one flash a second at most, which is safe for photosensitive viewers
FLASH_DIM = 3  # percent
FADE_S = 0.4
RETRY_S = 1.5
STUCK_S = 120.0  # how long the state of a light that couldn't be put back is worth another try
MAX_SECONDS = 3600.0
MAX_FLASHES = 20
OPERATIONS = ("color", "flash", "on", "off")
_RANDOM_COLORS: Tuple[Color, ...] = ((255, 0, 0), (255, 110, 0), (255, 200, 0), (0, 255, 0), (0, 255, 200), (0, 90, 255), (140, 0, 255), (255, 0, 160))


def parse_color(text: Any) -> Optional[Color]:
    """"#8b5cf6", "8b5cf6", "rgb(1,2,3)", "Hot Pink" or "random". None when it isn't a color."""
    value = str(text or "").strip().lower()
    if value == "random":
        return random.choice(_RANDOM_COLORS)
    from PIL import ImageColor

    for candidate in (value, value.replace(" ", ""), f"#{value}"):
        try:
            return ImageColor.getrgb(candidate)[:3]
        except ValueError:
            continue
    return None


@dataclass(frozen=True)
class Effect:
    operation: str = "color"
    color: Optional[Color] = None
    brightness: int = 100
    flashes: int = 3
    seconds: float = 0  # 0: stays


class _Job:
    """What one light is doing."""

    def __init__(self) -> None:
        self.stop = threading.Event()  # a newer effect takes over
        self.thread: Optional[threading.Thread] = None


class SmartLights(StoredState):
    stored_name = "Smart lights"
    stored_paths = (DB_PATH,)

    def __init__(self, light_drivers: Optional[Dict[str, Any]] = None) -> None:
        self.drivers = light_drivers or {HUE: drivers.HueDriver(), GOVEE: drivers.GoveeDriver(), WLED: drivers.WledDriver()}
        self._lock = HubSafeRLock()
        self._lights: List[Dict[str, Any]] = []
        self._bridges: List[Dict[str, Any]] = []
        self._jobs: Dict[str, _Job] = {}
        self._before: Dict[str, Dict[str, Any]] = {}  # how a light was before its running effect
        self._stuck_at: Dict[str, float] = {}  # light id -> when putting it back failed
        self.problems: Dict[str, str] = {}  # light id -> why the last effect failed

    # -- settings -----------------------------------------------------------------------

    def load(self) -> None:
        self._read_stored()

    def _apply_stored(self, data: Any) -> None:
        from .encryption_utils import ensure_decrypted

        data = data if isinstance(data, dict) else {}
        self._lights = [x for x in data.get("lights") or [] if isinstance(x, dict) and x.get("id") and x.get("kind") in KIND_LABELS]
        self._bridges = []
        for b in data.get("bridges") or []:
            if isinstance(b, dict) and b.get("id"):
                try:
                    key = ensure_decrypted(b.get("key") or "") or ""
                except Exception:
                    key = ""
                self._bridges.append({**b, "key": key})
        self._use_bridges()

    def _need_saved_lights(self) -> None:
        """Nothing can be added while the saved lights couldn't be read: it would replace them."""
        self.load()
        if self.stored_unread:
            raise LightError("Your saved lights couldn't be read. Mycelian keeps trying, so try again in a minute")

    def _use_bridges(self) -> None:
        hue = self.drivers.get(HUE)
        if hasattr(hue, "set_bridges"):
            hue.set_bridges(self._bridges)

    def _save(self, lights: List[Dict[str, Any]], bridges: List[Dict[str, Any]]) -> bool:
        """Call with the lock held."""
        if not self._may_save():
            return False
        try:
            from . import database_manager
            from .encryption_utils import ensure_encrypted

            ok = bool(database_manager.set_data(DB_PATH, {
                "lights": lights, "bridges": [{**b, "key": ensure_encrypted(b["key"]) if b.get("key") else ""} for b in bridges]}))
        except Exception:
            logger.warning("Couldn't save the smart lights", exc_info=True)
            ok = False
        if ok:
            changed = bridges != self._bridges
            self._lights, self._bridges = lights, bridges
            if changed:
                self._use_bridges()
        return ok

    def lights(self) -> List[Dict[str, Any]]:
        self.load()
        with self._lock:
            return sorted(copy.deepcopy(self._lights), key=lambda x: (x["name"].casefold(), x["id"]))

    def bridges(self) -> List[Dict[str, Any]]:
        self.load()
        with self._lock:
            return [{"id": b["id"], "host": b["host"], "name": b.get("name") or "Hue bridge"} for b in self._bridges]

    def add(self, found: Sequence[Dict[str, Any]], bridge: Optional[Dict[str, Any]] = None) -> int:
        """Add lights; ones already there keep their name and get the new address. Returns how many are new."""
        self._need_saved_lights()
        with self._lock:
            by_id = {x["id"]: x for x in copy.deepcopy(self._lights)}
            new = 0
            for light in found:
                old = by_id.get(light["id"])
                new += old is None
                by_id[light["id"]] = {**light, "name": old["name"] if old else self._free_name(light["name"], by_id)}
            bridges = [b for b in self._bridges if bridge is None or b["id"] != bridge["id"]] + ([bridge] if bridge else [])
            if not self._save(list(by_id.values()), bridges):
                raise LightError("The lights couldn't be saved")
            return new

    @staticmethod
    def _free_name(name: str, others: Dict[str, Dict[str, Any]]) -> str:
        taken, n, out = {x["name"].casefold() for x in others.values()}, 2, name
        while out.casefold() in taken:
            out, n = f"{name} {n}", n + 1
        return out

    def rename(self, light_id: str, name: str) -> bool:
        self.load()
        name = name.strip()
        with self._lock:
            lights = copy.deepcopy(self._lights)
            light = next((x for x in lights if x["id"] == light_id), None)
            if light is None or not name:
                return False
            light["name"] = name
            return self._save(lights, self._bridges)

    def remove(self, light_id: str) -> bool:
        self.load()
        with self._lock:
            lights = [x for x in self._lights if x["id"] != light_id]
            used = {x.get("bridge") for x in lights}
            return self._save(lights, [b for b in self._bridges if b["id"] in used])

    # -- finding lights ---------------------------------------------------------------------

    def connect_hue(self, host: str) -> Tuple[int, str]:
        """Pair with the bridge at ``host`` and add its lights: (new lights, the bridge's name)."""
        host = drivers.clean_host(host)
        if not host:
            raise LightError("Type the bridge's address, for example 192.168.1.20")
        self._need_saved_lights()
        bridge = drivers.HueBridge({"host": host, "fingerprint": drivers.certificate_fingerprint(host)})
        saved = bridge.pair()
        return self.add(bridge.lights(), saved), saved["name"]

    def refresh_hue(self) -> int:
        """Lights added to a connected bridge since."""
        self.load()
        return sum(self.add(drivers.HueBridge(b).lights()) for b in list(self._bridges))

    def find_govee(self) -> int:
        found = self.drivers[GOVEE].scan()
        if not found:
            raise LightError("No Govee light answered")
        return self.add(found)

    def add_wled(self, host: str) -> int:
        return self.add([self.drivers[WLED].find(host)])

    # -- effects ----------------------------------------------------------------------------

    def pick(self, ids: Sequence[str]) -> List[Dict[str, Any]]:
        """The lights with these ids or names; every light when the list is empty."""
        wanted = {str(x).strip().casefold() for x in ids if str(x).strip()}
        return [x for x in self.lights() if not wanted or x["id"].casefold() in wanted or x["name"].casefold() in wanted]

    def run(self, effect: Effect, ids: Sequence[str] = ()) -> int:
        """Start an effect on these lights (all of them when empty). Returns how many."""
        lights = self.pick(ids)
        for light in lights:
            job = _Job()
            with self._lock:
                old, self._jobs[light["id"]] = self._jobs.get(light["id"]), job
                job.thread = threading.Thread(target=self._play, args=(light, effect, job, old), name="SmartLight", daemon=True)
                if old is not None:
                    old.stop.set()
                job.thread.start()
        return len(lights)

    def wait(self, timeout: float = 10.0) -> None:
        """Until every running effect is over (tests, and the Test button)."""
        for job in list(self._jobs.values()):
            if job.thread is not None:
                job.thread.join(timeout)

    def _play(self, light: Dict[str, Any], effect: Effect, job: _Job, old: Optional[_Job]) -> None:
        if old is not None and old.thread is not None:
            old.thread.join(15.0)  # its last command first, or that would land on top of ours
        lid, driver = light["id"], self.drivers[light["kind"]]
        try:
            if job.stop.is_set():
                return
            before = self._remembered(lid)
            if before is None:
                before = driver.read(light)
            goes_back = effect.operation == "flash" or effect.seconds > 0
            if goes_back:
                self._before[lid] = before
            try:
                over = self._perform(light, driver, effect, job, before)
            except Exception:
                if goes_back and not job.stop.is_set():
                    try:
                        self._put_back(light, driver, before, job)
                    except LightError:
                        pass  # the first problem is the one to tell
                raise
            if not goes_back:
                self._before.pop(lid, None)
            elif over:
                self._put_back(light, driver, before, job)
            self.problems.pop(lid, None)
        except LightError as e:
            self._note_stuck(lid)
            self.problems[lid] = str(e)
            logger.info("Smart light %s: %s", light["name"], e)
        except Exception:
            self._note_stuck(lid)
            self.problems[lid] = "Something went wrong. The details are in the log"
            logger.warning("Smart light effect failed", exc_info=True)
        finally:
            with self._lock:
                if self._jobs.get(lid) is job:
                    del self._jobs[lid]

    def _put_back(self, light: Dict[str, Any], driver: Any, before: Dict[str, Any], job: _Job) -> None:
        try:
            driver.restore(light, before)
        except LightError:
            if job.stop.wait(RETRY_S):  # one lost message must not leave the light in the effect's color
                return
            driver.restore(light, before)
        self._before.pop(light["id"], None)

    def _note_stuck(self, lid: str) -> None:
        if lid in self._before:
            self._stuck_at[lid] = time.monotonic()

    def _remembered(self, lid: str) -> Optional[Dict[str, Any]]:
        """How the light was before an effect that is still on it. After a while a light that couldn't be put
        back counts as the user's own again: they may have changed it since."""
        stuck_at = self._stuck_at.pop(lid, None)
        if stuck_at is not None and time.monotonic() - stuck_at > STUCK_S:
            self._before.pop(lid, None)
        return self._before.get(lid)

    @staticmethod
    def _perform(light: Dict[str, Any], driver: Any, effect: Effect, job: _Job, before: Dict[str, Any]) -> bool:
        """Do it and wait until it's over. False when a newer effect took over."""
        if effect.operation in ("on", "off"):
            driver.power(light, effect.operation == "on")
        elif effect.operation == "flash":
            for _ in range(max(1, min(MAX_FLASHES, effect.flashes))):
                driver.apply(light, effect.color, effect.brightness, 0, before)
                if job.stop.wait(FLASH_STEP_S):
                    return False
                driver.apply(light, None, FLASH_DIM, 0, before)
                if job.stop.wait(FLASH_STEP_S):
                    return False
            return True
        else:
            driver.apply(light, effect.color, effect.brightness, FADE_S, before)
        return not job.stop.wait(max(0.0, min(MAX_SECONDS, effect.seconds))) if effect.seconds > 0 else True

    def stop(self, timeout: float = 3.0) -> None:
        """Mycelian closes: put every light back that is in the middle of an effect."""
        with self._lock:
            jobs = list(self._jobs.values())
        for job in jobs:
            job.stop.set()
        lights = {x["id"]: x for x in self._lights}

        def put_back(light: Dict[str, Any], state: Dict[str, Any]) -> None:
            try:
                self.drivers[light["kind"]].restore(light, state)
            except Exception:
                logger.debug("Smart light not put back", exc_info=True)

        for job in jobs:
            if job.thread is not None:
                job.thread.join(timeout / 2)
        for lid in list(self._before):
            self._remembered(lid)
        left, self._before = self._before, {}
        threads = [threading.Thread(target=put_back, args=(lights[lid], state), daemon=True) for lid, state in left.items() if lid in lights]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout / 2)


_instance: Optional[SmartLights] = None
_instance_lock = HubSafeLock()


def get_smart_lights() -> SmartLights:
    global _instance
    with _instance_lock:
        if _instance is None:
            _instance = SmartLights()
        return _instance


def options() -> Dict[str, str]:
    """light id -> name, for pickers."""
    return {x["id"]: x["name"] for x in get_smart_lights().lights()}


def stop_smart_lights(join_timeout: float = 3.0) -> None:
    if _instance is not None:
        _instance.stop(join_timeout)
