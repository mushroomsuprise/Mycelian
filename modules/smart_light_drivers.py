# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""How each make of smart light is found, read and set, all over the local network.

* Philips Hue: the bridge's HTTPS API (v2), with a key made by pressing the bridge's button.
  Bridges use their own certificate, so it is remembered when pairing and checked from then on.
* Govee: the LAN protocol over UDP; "LAN Control" has to be on for each light in the Govee app.
* WLED: its JSON API over HTTP.

A *light* is a plain dict: ``id``, ``kind``, ``name`` and what its driver needs. ``read`` returns
a state that ``restore`` accepts; ``apply`` sets a color, brightness or both. Everything here
blocks; :mod:`smart_lights` calls it from its own threads.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import socket
import ssl
import threading
import time
from typing import Any, Dict, List, Optional, Set, Tuple

import requests
from requests.adapters import HTTPAdapter

from .hub_safe_lock import HubSafeLock

logger = logging.getLogger(__name__)

HUE, GOVEE, WLED = "hue", "govee", "wled"
KIND_LABELS = {HUE: "Philips Hue", GOVEE: "Govee", WLED: "WLED"}
TIMEOUT = (3, 5)  # connect, read (seconds)
Color = Tuple[int, int, int]


def _lan_session() -> requests.Session:
    session = requests.Session()
    session.trust_env = False  # a system proxy can't reach a lamp on this network
    return session


HUE_DISCOVERY_URL = "https://discovery.meethue.com/"
HUE_AT_ONCE = 3  # requests a bridge takes at the same time
HUE_TRIES = 4

GOVEE_GROUP = "239.255.255.250"
GOVEE_SCAN_PORT, GOVEE_REPLY_PORT, GOVEE_CONTROL_PORT = 4001, 4002, 4003


class LightError(Exception):
    """A light couldn't be reached or refused; the message can be shown to the user."""


class LinkButtonError(LightError):
    """The Hue bridge's button wasn't pressed yet."""


def clean_host(text: Any) -> str:
    """"http://192.168.1.5/" -> "192.168.1.5" ("" when it can't be a host)."""
    host = re.sub(r"^https?://", "", str(text or "").strip(), flags=re.I).split("/")[0].strip()
    return host if re.fullmatch(r"[A-Za-z0-9._-]{1,253}(:\d{1,5})?", host) else ""


def _ms(seconds: float) -> int:
    return int(max(0.0, seconds) * 1000)


# ---------------------------------------------------------------------------
#  Philips Hue
# ---------------------------------------------------------------------------


class _PinnedAdapter(HTTPAdapter):
    """Accepts one certificate only, by fingerprint: a bridge's certificate isn't signed by a known authority."""

    def __init__(self, fingerprint: str) -> None:
        self._fingerprint = fingerprint
        super().__init__()

    def init_poolmanager(self, *args: Any, **kwargs: Any) -> None:
        super().init_poolmanager(*args, assert_fingerprint=self._fingerprint, **kwargs)


def certificate_fingerprint(host: str) -> str:
    name, _, port = host.partition(":")
    try:
        pem = ssl.get_server_certificate((name, int(port or 443)), timeout=TIMEOUT[0])
    except (OSError, ValueError) as e:
        raise LightError(f"There is no Hue bridge at {host}") from e
    return hashlib.sha256(ssl.PEM_cert_to_DER_cert(pem)).hexdigest()


def rgb_to_xy(color: Color) -> Tuple[float, float]:
    """CIE xy, as Hue wants a color. The bridge moves it to the nearest color the lamp has."""
    r, g, b = (((c / 255 + 0.055) / 1.055) ** 2.4 if c / 255 > 0.04045 else c / 255 / 12.92 for c in color)
    x = r * 0.4124 + g * 0.3576 + b * 0.1805
    y = r * 0.2126 + g * 0.7152 + b * 0.0722
    z = r * 0.0193 + g * 0.1192 + b * 0.9505
    total = x + y + z
    return (0.3127, 0.3290) if total == 0 else (round(x / total, 4), round(y / total, 4))


class HueBridge:
    """One bridge: ``id``, ``host``, ``key`` and the certificate's ``fingerprint``."""

    def __init__(self, bridge: Dict[str, Any]) -> None:
        self.id, self.host = str(bridge.get("id") or ""), str(bridge["host"])
        self.key, self.fingerprint = str(bridge.get("key") or ""), str(bridge["fingerprint"])
        self._session = _lan_session()
        self._session.mount("https://", _PinnedAdapter(self.fingerprint))
        self._slots = threading.BoundedSemaphore(HUE_AT_ONCE)

    def call(self, method: str, path: str, body: Any = None) -> Any:
        headers = {"hue-application-key": self.key} if self.key else {}
        for attempt in range(HUE_TRIES):
            try:
                with self._slots:
                    # verify=False only turns off the signature check; the adapter checks the fingerprint.
                    r = self._session.request(method, f"https://{self.host}{path}", json=body, headers=headers, timeout=TIMEOUT, verify=False)
            except requests.exceptions.SSLError as e:
                raise LightError("The Hue bridge's certificate changed. Connect the bridge again") from e
            except requests.RequestException as e:
                raise LightError("The Hue bridge doesn't answer") from e
            if r.status_code not in (429, 503) or attempt == HUE_TRIES - 1:
                break
            time.sleep(0.25 * (attempt + 1))
        if r.status_code in (401, 403):
            raise LightError("The Hue bridge no longer knows Mycelian. Connect the bridge again")
        try:
            data = r.json()
        except ValueError:
            data = None
        # 207: done, with a remark such as "the light is off".
        if r.status_code >= 400:
            raise LightError(f"The Hue bridge answered with an error ({r.status_code})")
        return data

    def pair(self) -> Dict[str, Any]:
        """Ask for a key; the user has just pressed the bridge's button."""
        reply = self.call("POST", "/api", {"devicetype": "mycelian#desktop"})
        first = reply[0] if isinstance(reply, list) and reply and isinstance(reply[0], dict) else {}
        key = str((first.get("success") or {}).get("username") or "")
        if not key:
            if (first.get("error") or {}).get("type") == 101:
                raise LinkButtonError("Press the round button on the bridge first")
            raise LightError("The Hue bridge didn't hand out a key")
        self.key = key
        about = self.call("GET", "/api/config")
        about = about if isinstance(about, dict) else {}
        self.id = str(about.get("bridgeid") or self.host).lower()
        return {"id": self.id, "host": self.host, "key": key, "fingerprint": self.fingerprint, "name": str(about.get("name") or "Hue bridge")}

    def lights(self) -> List[Dict[str, Any]]:
        reply = self.call("GET", "/clip/v2/resource/light")
        return [{"id": f"hue:{x['id']}", "kind": HUE, "name": str((x.get("metadata") or {}).get("name") or "Hue light"),
                 "bridge": self.id, "resource": str(x["id"]), "color": bool(x.get("color")), "dims": bool(x.get("dimming"))}
                for x in (reply or {}).get("data") or [] if x.get("id")]


def find_hue_bridges() -> List[str]:
    """Addresses of the bridges on this network, from Philips' own finder (it matches the internet address)."""
    try:
        r = requests.get(HUE_DISCOVERY_URL, timeout=TIMEOUT, headers={"User-Agent": "Mycelian"})
        rows = r.json() if r.status_code == 200 else []
    except (requests.RequestException, ValueError):
        return []
    return [host for host in (clean_host(x.get("internalipaddress")) for x in rows if isinstance(x, dict)) if host]


class HueDriver:
    def __init__(self) -> None:
        self._bridges: Dict[str, HueBridge] = {}

    def set_bridges(self, bridges: List[Dict[str, Any]]) -> None:
        self._bridges = {str(b["id"]): HueBridge(b) for b in bridges if b.get("host") and b.get("fingerprint")}

    def bridge(self, bridge_id: str) -> HueBridge:
        found = self._bridges.get(bridge_id)
        if found is None:
            raise LightError("This light's Hue bridge isn't connected")
        return found

    def _put(self, light: Dict[str, Any], body: Dict[str, Any]) -> None:
        self.bridge(light["bridge"]).call("PUT", f"/clip/v2/resource/light/{light['resource']}", body)

    def read(self, light: Dict[str, Any]) -> Dict[str, Any]:
        reply = self.bridge(light["bridge"]).call("GET", f"/clip/v2/resource/light/{light['resource']}")
        data = (reply or {}).get("data") or []
        if not data:
            raise LightError("The Hue bridge doesn't have this light anymore")
        x = data[0]
        state: Dict[str, Any] = {"on": bool((x.get("on") or {}).get("on"))}
        if x.get("dimming"):
            state["brightness"] = x["dimming"].get("brightness")
        white = x.get("color_temperature") or {}
        if white.get("mirek") and white.get("mirek_valid", True):
            state["mirek"] = white["mirek"]
        elif (x.get("color") or {}).get("xy"):
            state["xy"] = x["color"]["xy"]
        return state

    def apply(self, light: Dict[str, Any], color: Optional[Color], brightness: int, fade_s: float, before: Dict[str, Any]) -> None:
        body: Dict[str, Any] = {"on": {"on": True}, "dynamics": {"duration": _ms(fade_s)}}
        if light.get("dims", True):  # a smart plug is a light without it
            body["dimming"] = {"brightness": brightness}
        if color is not None and light.get("color", True):
            x, y = rgb_to_xy(color)
            body["color"] = {"xy": {"x": x, "y": y}}
        self._put(light, body)

    def power(self, light: Dict[str, Any], on: bool) -> None:
        self._put(light, {"on": {"on": on}})

    def restore(self, light: Dict[str, Any], state: Dict[str, Any]) -> None:
        body: Dict[str, Any] = {"on": {"on": state["on"]}, "dynamics": {"duration": 400}}
        if state.get("brightness"):
            body["dimming"] = {"brightness": state["brightness"]}
        if state.get("mirek"):
            body["color_temperature"] = {"mirek": state["mirek"]}
        elif state.get("xy"):
            body["color"] = {"xy": state["xy"]}
        self._put(light, body)


# ---------------------------------------------------------------------------
#  Govee
# ---------------------------------------------------------------------------


def _local_addresses() -> List[str]:
    """This computer's IPv4 addresses: a scan goes out on each, or it may miss the network the lights are on."""
    found: Set[str] = set()
    try:
        found.update(info[4][0] for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET))
    except OSError:
        pass
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect((GOVEE_GROUP, GOVEE_SCAN_PORT))  # sends nothing; picks the usual network card
            found.add(s.getsockname()[0])
    except OSError:
        pass
    return sorted(a for a in found if not a.startswith("127."))


def _govee_message(cmd: str, data: Dict[str, Any]) -> bytes:
    return json.dumps({"msg": {"cmd": cmd, "data": data}}).encode("utf-8")


class GoveeDriver:
    """Lights answer to port 4002 of the computer that asks, so one question goes out at a time."""

    def __init__(self) -> None:
        self._lock = HubSafeLock()
        self._moved: Dict[str, str] = {}  # device -> address, when the router gave it another one

    def _listen(self) -> socket.socket:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        if hasattr(socket, "SO_REUSEPORT"):
            try:
                s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEPORT, 1)
            except OSError:
                pass
        try:
            s.bind(("", GOVEE_REPLY_PORT))
        except OSError as e:
            s.close()
            raise LightError("Another program is using the port Govee lights answer on (4002)") from e
        return s

    @staticmethod
    def _replies(s: socket.socket, wait_s: float):
        """(address, cmd, data) of each answer until the time is up."""
        end = time.monotonic() + wait_s
        while (left := end - time.monotonic()) > 0:
            s.settimeout(left)
            try:
                raw, sender = s.recvfrom(4096)
                msg = json.loads(raw)["msg"]
                yield sender[0], msg.get("cmd"), msg.get("data") or {}
            except socket.timeout:
                return
            except (OSError, ValueError, KeyError, TypeError, AttributeError):
                continue

    def scan(self, wait_s: float = 2.5) -> List[Dict[str, Any]]:
        question = _govee_message("scan", {"account_topic": "reserve"})
        found: Dict[str, Dict[str, Any]] = {}
        with self._lock, self._listen() as s:
            s.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 2)
            for address in _local_addresses() or [""]:
                try:
                    if address:
                        s.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_IF, socket.inet_aton(address))
                    s.sendto(question, (GOVEE_GROUP, GOVEE_SCAN_PORT))
                except OSError:
                    logger.debug("Govee scan on %s failed", address, exc_info=True)
            for sender, cmd, data in self._replies(s, wait_s):
                device = str(data.get("device") or "")
                if cmd == "scan" and device:
                    model = str(data.get("sku") or "").strip()
                    found[device] = {"id": f"govee:{device}", "kind": GOVEE, "name": f"Govee {model or 'light'}", "device": device,
                                     "model": model, "host": str(data.get("ip") or sender)}
        self._moved.update({d: x["host"] for d, x in found.items()})
        return sorted(found.values(), key=lambda x: (x["name"], x["id"]))

    def _host(self, light: Dict[str, Any]) -> str:
        return self._moved.get(light["device"]) or light["host"]

    def _send(self, light: Dict[str, Any], *messages: Tuple[str, Dict[str, Any]]) -> None:
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
                for i, (cmd, data) in enumerate(messages):
                    if i:
                        time.sleep(0.05)  # some models drop commands that arrive back to back
                    s.sendto(_govee_message(cmd, data), (self._host(light), GOVEE_CONTROL_PORT))
        except OSError as e:
            raise LightError(f"{light['name']} can't be reached") from e

    def _status(self, light: Dict[str, Any], wait_s: float = 1.0) -> Optional[Dict[str, Any]]:
        host = self._host(light)
        with self._lock, self._listen() as s:
            try:
                s.sendto(_govee_message("devStatus", {}), (host, GOVEE_CONTROL_PORT))
            except OSError:
                return None
            return next((data for sender, cmd, data in self._replies(s, wait_s) if cmd == "devStatus" and sender == host), None)

    def read(self, light: Dict[str, Any]) -> Dict[str, Any]:
        status = self._status(light)
        if status is None:
            self.scan(1.5)  # it may have a new address
            status = self._status(light)
        if status is None:
            raise LightError(f"{light['name']} doesn't answer. Is LAN Control on in the Govee app?")
        c = status.get("color") or {}
        return {"on": bool(status.get("onOff")), "brightness": int(status.get("brightness") or 0),
                "color": [int(c.get(k) or 0) for k in "rgb"], "kelvin": int(status.get("colorTemInKelvin") or 0)}

    def apply(self, light: Dict[str, Any], color: Optional[Color], brightness: int, fade_s: float, before: Dict[str, Any]) -> None:
        messages: List[Tuple[str, Dict[str, Any]]] = [("turn", {"value": 1})]
        if color is not None:
            messages.append(("colorwc", {"color": dict(zip("rgb", color)), "colorTemInKelvin": 0}))
        self._send(light, *messages, ("brightness", {"value": brightness}))

    def power(self, light: Dict[str, Any], on: bool) -> None:
        self._send(light, ("turn", {"value": int(on)}))

    def restore(self, light: Dict[str, Any], state: Dict[str, Any]) -> None:
        self._send(light, ("colorwc", {"color": dict(zip("rgb", state["color"])), "colorTemInKelvin": state["kelvin"]}),
                   ("brightness", {"value": max(1, state["brightness"])}), ("turn", {"value": int(state["on"])}))


# ---------------------------------------------------------------------------
#  WLED
# ---------------------------------------------------------------------------

_SEGMENT_KEYS = ("id", "on", "bri", "col", "fx", "sx", "ix", "pal", "c1", "c2", "c3", "o1", "o2", "o3", "frz", "cct")


class WledDriver:
    def __init__(self) -> None:
        self._session = _lan_session()

    def _call(self, host: str, path: str, body: Any = None) -> Any:
        url = f"http://{host}/json/{path}"
        try:
            r = self._session.request("GET" if body is None else "POST", url, json=body, timeout=TIMEOUT)
            if r.status_code >= 400:
                raise LightError(f"WLED at {host} answered with an error ({r.status_code})")
            return r.json()
        except ValueError as e:  # first: requests' own "not JSON" error is a RequestException as well
            raise LightError(f"The device at {host} isn't a WLED light") from e
        except requests.RequestException as e:
            raise LightError(f"WLED at {host} doesn't answer") from e

    def find(self, host: str) -> Dict[str, Any]:
        host = clean_host(host)
        if not host:
            raise LightError("Type the light's address, for example 192.168.1.50")
        info = self._call(host, "info")
        if not isinstance(info, dict) or not info.get("ver") or "leds" not in info:
            raise LightError(f"The device at {host} isn't a WLED light")
        return {"id": f"wled:{info.get('mac') or host}", "kind": WLED, "name": str(info.get("name") or "WLED"), "host": host}

    def read(self, light: Dict[str, Any]) -> Dict[str, Any]:
        state = self._call(light["host"], "state")
        if not isinstance(state, dict):
            raise LightError(f"WLED at {light['host']} doesn't answer")
        segments = [{k: s[k] for k in _SEGMENT_KEYS if k in s} for s in state.get("seg") or [] if isinstance(s, dict) and "id" in s]
        return {"on": bool(state.get("on")), "bri": int(state.get("bri") or 0), "pl": int(state.get("pl") or -1), "seg": segments}

    def apply(self, light: Dict[str, Any], color: Optional[Color], brightness: int, fade_s: float, before: Dict[str, Any]) -> None:
        body: Dict[str, Any] = {"on": True, "bri": max(1, round(brightness * 2.55)), "tt": round(max(0.0, fade_s) * 10)}
        if color is not None:
            look = {"on": True, "bri": 255, "fx": 0, "frz": False, "col": [list(color), [0, 0, 0], [0, 0, 0]]}
            body["seg"] = [{"id": s["id"], **look} for s in before.get("seg") or []] or look
        self._call(light["host"], "state", body)

    def power(self, light: Dict[str, Any], on: bool) -> None:
        self._call(light["host"], "state", {"on": on})

    def restore(self, light: Dict[str, Any], state: Dict[str, Any]) -> None:
        body: Dict[str, Any] = {"on": state["on"], "bri": max(1, state["bri"]), "tt": 4}
        if state["pl"] > 0:
            self._call(light["host"], "state", {"ps": state["pl"]})  # a playlist was running: start it again
        else:
            body["seg"] = state["seg"]
        self._call(light["host"], "state", body)
