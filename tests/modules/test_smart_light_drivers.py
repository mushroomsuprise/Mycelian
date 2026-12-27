# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Hue, Govee and WLED drivers against pretend lights on this computer."""

import datetime
import json
import socket
import ssl
import threading
import warnings
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from modules import smart_light_drivers as d


class Device:
    """A small web server that records what it's asked. ``answers``: "METHOD path" -> (status, body) or a list of them."""

    def __init__(self, answers, cert=None):
        self.answers, self.seen = answers, []
        device = self

        class Handler(BaseHTTPRequestHandler):
            def handle_any(self):
                raw = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                device.seen.append((self.command, self.path, json.loads(raw) if raw else None, self.headers.get("hue-application-key")))
                answer = device.answers.get(f"{self.command} {self.path}", (404, {}))
                if isinstance(answer, list):
                    answer = answer.pop(0) if len(answer) > 1 else answer[0]
                body = json.dumps(answer[1]).encode() if not isinstance(answer[1], bytes) else answer[1]
                self.send_response(answer[0])
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            do_GET = do_POST = do_PUT = handle_any

            def log_message(self, *_args):
                pass

        self.server = HTTPServer(("127.0.0.1", 0), Handler)
        if cert:
            context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            context.load_cert_chain(cert)
            self.server.socket = context.wrap_socket(self.server.socket, server_side=True)
        self.host = f"127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture
def device():
    made = []

    def make(answers, cert=None):
        made.append(Device(answers, cert))
        return made[-1]

    yield make
    for x in made:
        x.close()


def make_cert(path):
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID

    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "001788fffe000001")])
    now = datetime.datetime.now(datetime.timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key()).serial_number(1)
            .not_valid_before(now - datetime.timedelta(days=1)).not_valid_after(now + datetime.timedelta(days=9)).sign(key, hashes.SHA256()))
    path.write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
                     + cert.public_bytes(serialization.Encoding.PEM))
    return str(path)


def test_addresses():
    assert d.clean_host(" http://192.168.1.5/json ") == "192.168.1.5" and d.clean_host("wled-desk.local") == "wled-desk.local"
    assert d.clean_host("a b") == "" == d.clean_host("user@host") == d.clean_host(None)


# ----- Hue --------------------------------------------------------------------------------

LIGHT = "/clip/v2/resource/light"


def test_hue_pairing_waits_for_the_button_and_keeps_the_certificate(device, tmp_path):
    bridge = device({
        "POST /api": [(200, [{"error": {"type": 101}}]), (200, [{"success": {"username": "key-1"}}])],
        "GET /api/config": (200, {"bridgeid": "001788FFFE000001", "name": "Living room"}),
        f"GET {LIGHT}": (200, {"data": [{"id": "l1", "metadata": {"name": "Desk"}, "color": {}}, {"id": "l2", "metadata": {"name": "Sofa"}, "color": {"xy": {}}}]}),
    }, make_cert(tmp_path / "a.pem"))
    fingerprint = d.certificate_fingerprint(bridge.host)
    hue = d.HueBridge({"host": bridge.host, "fingerprint": fingerprint})
    with warnings.catch_warnings():
        warnings.simplefilter("error")  # the pinned certificate counts as checked
        with pytest.raises(d.LinkButtonError):
            hue.pair()
        saved = hue.pair()
    assert saved == {"id": "001788fffe000001", "host": bridge.host, "key": "key-1", "fingerprint": fingerprint, "name": "Living room"}
    assert [(x["name"], x["color"]) for x in hue.lights()] == [("Desk", False), ("Sofa", True)]
    assert bridge.seen[-1][3] == "key-1"


def test_hue_never_sends_its_key_to_another_device(device, tmp_path):
    impostor = device({f"GET {LIGHT}": (200, {"data": []})}, make_cert(tmp_path / "b.pem"))
    hue = d.HueBridge({"host": impostor.host, "key": "secret", "fingerprint": "00" * 32})
    with pytest.raises(d.LightError, match="certificate changed"):
        hue.lights()
    assert impostor.seen == []


def test_hue_reads_sets_and_restores(device, tmp_path, monkeypatch):
    monkeypatch.setattr(d.time, "sleep", lambda s: None)
    state = {"on": {"on": True}, "dimming": {"brightness": 40.5}, "color_temperature": {"mirek": 300, "mirek_valid": True}, "color": {"xy": {"x": 0.4, "y": 0.4}}}
    white = {**state, "color_temperature": {"mirek": None, "mirek_valid": False}, "on": {"on": False}}
    bridge = device({f"GET {LIGHT}/l1": [(200, {"data": [state]}), (200, {"data": [white]}), (200, {"data": []})],
                     f"PUT {LIGHT}/l1": [(429, {}), (207, {"errors": [{"description": "off"}]})]}, make_cert(tmp_path / "c.pem"))
    driver = d.HueDriver()
    light = {"id": "hue:l1", "bridge": "b", "resource": "l1", "name": "Desk", "color": True}
    with pytest.raises(d.LightError, match="isn't connected"):
        driver.read(light)
    driver.set_bridges([{"id": "b", "host": bridge.host, "key": "k", "fingerprint": d.certificate_fingerprint(bridge.host)}])
    before = driver.read(light)
    assert before == {"on": True, "brightness": 40.5, "mirek": 300}
    driver.apply(light, (255, 0, 0), 80, 0.4, before)
    body = bridge.seen[-1][2]
    assert body["on"] == {"on": True} and body["dimming"] == {"brightness": 80} and body["dynamics"] == {"duration": 400}
    assert body["color"]["xy"]["x"] == pytest.approx(0.64, abs=0.01)
    assert len([x for x in bridge.seen if x[0] == "PUT"]) == 2, "a busy bridge is asked again"
    driver.restore(light, before)
    assert bridge.seen[-1][2]["color_temperature"] == {"mirek": 300} and "color" not in bridge.seen[-1][2]
    off = driver.read(light)
    driver.restore(light, off)
    assert bridge.seen[-1][2]["on"] == {"on": False} and bridge.seen[-1][2]["color"] == {"xy": {"x": 0.4, "y": 0.4}}
    driver.apply({**light, "color": False}, (255, 0, 0), 80, 0, before)
    assert "color" not in bridge.seen[-1][2]
    with pytest.raises(d.LightError, match="anymore"):
        driver.read(light)


def test_finding_a_bridge(monkeypatch):
    class Reply:
        status_code = 200

        def json(self):
            return [{"id": "x", "internalipaddress": "192.168.1.20"}, {"id": "y", "internalipaddress": "bad address"}]

    monkeypatch.setattr(d.requests, "get", lambda *a, **k: Reply())
    assert d.find_hue_bridges() == ["192.168.1.20"]

    def down(*_a, **_k):
        raise d.requests.ConnectionError("offline")

    monkeypatch.setattr(d.requests, "get", down)
    assert d.find_hue_bridges() == []


# ----- Govee ------------------------------------------------------------------------------


@pytest.fixture
def govee(monkeypatch):
    """A pretend Govee light: scans and commands both arrive on one local port, answers go to ours."""

    def free_port():
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.bind(("127.0.0.1", 0))
            return s.getsockname()[1]

    lamp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    lamp.bind(("127.0.0.1", 0))
    port, reply_port, seen = lamp.getsockname()[1], free_port(), []
    state = {"onOff": 1, "brightness": 55, "color": {"r": 1, "g": 2, "b": 3}, "colorTemInKelvin": 0}

    def answer(cmd, data):
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.bind(("127.0.0.1", 0))
            s.sendto(b"not json", ("127.0.0.1", reply_port))
            s.sendto(json.dumps({"msg": {"cmd": cmd, "data": data}}).encode(), ("127.0.0.1", reply_port))

    def run():
        while True:
            try:
                msg = json.loads(lamp.recv(4096))["msg"]
            except OSError:
                return
            seen.append((msg["cmd"], msg["data"]))
            if msg["cmd"] == "scan":
                answer("scan", {"ip": "127.0.0.1", "device": "AA:BB", "sku": "H6072"})
            elif msg["cmd"] == "devStatus":
                answer("devStatus", state)

    threading.Thread(target=run, daemon=True).start()
    monkeypatch.setattr(d, "GOVEE_GROUP", "127.0.0.1")
    monkeypatch.setattr(d, "GOVEE_SCAN_PORT", port)
    monkeypatch.setattr(d, "GOVEE_CONTROL_PORT", port)
    monkeypatch.setattr(d, "GOVEE_REPLY_PORT", reply_port)
    monkeypatch.setattr(d, "_local_addresses", lambda: ["127.0.0.1"])
    yield seen
    lamp.close()


def settle(seen, count):
    for _ in range(200):
        if len(seen) >= count:
            break
        threading.Event().wait(0.01)
    return list(seen)


def test_govee_scan_read_set_and_restore(govee):
    driver = d.GoveeDriver()
    [light] = driver.scan(0.3)
    assert light == {"id": "govee:AA:BB", "kind": "govee", "name": "Govee H6072", "device": "AA:BB", "model": "H6072", "host": "127.0.0.1"}
    before = driver.read(light)
    assert before == {"on": True, "brightness": 55, "color": [1, 2, 3], "kelvin": 0}
    govee.clear()
    driver.apply(light, (9, 8, 7), 60, 0, before)
    assert settle(govee, 3) == [("turn", {"value": 1}), ("colorwc", {"color": {"r": 9, "g": 8, "b": 7}, "colorTemInKelvin": 0}), ("brightness", {"value": 60})]
    govee.clear()
    driver.restore(light, {**before, "on": False})
    assert settle(govee, 3)[-1] == ("turn", {"value": 0})


def test_a_silent_govee_light_gets_a_useful_message(govee, monkeypatch):
    driver = d.GoveeDriver()
    monkeypatch.setattr(driver, "_status", lambda light: None)
    monkeypatch.setattr(driver, "scan", lambda wait_s: [])
    with pytest.raises(d.LightError, match="LAN Control"):
        driver.read({"device": "x", "name": "Bar", "host": "127.0.0.1"})


# ----- WLED -------------------------------------------------------------------------------


def test_wled_find_read_set_and_restore(device):
    state = {"on": True, "bri": 90, "pl": -1, "seg": [{"id": 0, "start": 0, "stop": 9, "on": True, "bri": 255, "col": [[1, 2, 3]], "fx": 9, "sx": 1, "ix": 2, "pal": 3},
                                                      {"id": 1, "col": [[4, 5, 6]], "fx": 0}]}
    lamp = device({"GET /json/info": (200, {"ver": "0.15", "leds": {}, "name": "Shelf", "mac": "aabb"}), "GET /json/state": (200, state),
                   "POST /json/state": (200, {"success": True})})
    driver = d.WledDriver()
    light = driver.find("http://" + lamp.host + "/")
    assert light == {"id": "wled:aabb", "kind": "wled", "name": "Shelf", "host": lamp.host}
    before = driver.read(light)
    assert before["seg"][0]["fx"] == 9 and "start" not in before["seg"][0]
    driver.apply(light, (255, 0, 0), 50, 0.4, before)
    body = lamp.seen[-1][2]
    assert (body["bri"], body["tt"], [s["id"] for s in body["seg"]]) == (127, 4, [0, 1]) and body["seg"][0]["col"][0] == [255, 0, 0]
    driver.apply(light, None, 3, 0, before)
    assert "seg" not in lamp.seen[-1][2]
    driver.restore(light, before)
    assert lamp.seen[-1][2] == {"on": True, "bri": 90, "tt": 4, "seg": before["seg"]}
    driver.restore(light, {**before, "pl": 4})
    assert lamp.seen[-2][2] == {"ps": 4} and "seg" not in lamp.seen[-1][2]


def test_wled_says_what_is_wrong(device):
    driver = d.WledDriver()
    with pytest.raises(d.LightError, match="Type the light"):
        driver.find("not an address!")
    with pytest.raises(d.LightError, match="isn't a WLED"):
        driver.find(device({"GET /json/info": (200, {"hello": 1})}).host)
    with pytest.raises(d.LightError, match="isn't a WLED"):
        driver.find(device({"GET /json/info": (200, b"<html>")}).host)
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        closed = f"127.0.0.1:{s.getsockname()[1]}"
    with pytest.raises(d.LightError, match="doesn't answer"):
        driver.find(closed)


def test_a_hue_plug_is_never_sent_a_brightness(monkeypatch):
    driver, sent = d.HueDriver(), []
    monkeypatch.setattr(driver, "_put", lambda light, body: sent.append(body))
    driver.apply({"color": False, "dims": False}, (255, 0, 0), 80, 0, {})
    driver.apply({"color": False}, (255, 0, 0), 80, 0, {})
    assert "dimming" not in sent[0] and sent[0]["on"] == {"on": True} and sent[1]["dimming"] == {"brightness": 80}
