# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""VTube Studio: signing in with approval, hotkeys, expressions and thrown items, against a pretend VTube Studio."""

import asyncio
import json
import threading
import time

import pytest
from websockets.sync.server import serve

from modules import connector_actions as ca
from modules import vtube_studio_service as vts


class Studio:
    """Answers like VTube Studio's plugin API."""

    def __init__(self, answer="allow"):
        self.answer, self.token, self.seen, self.model = answer, "tok-1", [], "Mossy"
        self.expressions = {"blush.exp3.json": False}
        self.loaded, self.sockets = 0, []
        self.server = serve(self.talk, "127.0.0.1", 0)
        self.port = self.server.socket.getsockname()[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def talk(self, ws):
        self.sockets.append(ws)
        for raw in ws:
            msg = json.loads(raw)
            kind, data = msg["messageType"], msg["data"]
            self.seen.append((kind, data))
            reply = self.reply(kind, data)
            error = isinstance(reply, int)
            ws.send(json.dumps({"apiName": "VTubeStudioPublicAPI", "apiVersion": "1.0", "requestID": msg["requestID"],
                                "messageType": "APIError" if error else kind.replace("Request", "Response"),
                                "data": {"errorID": reply, "message": "no"} if error else reply}))

    def reply(self, kind, data):
        if kind == "AuthenticationTokenRequest":
            return {"authenticationToken": self.token} if self.answer == "allow" else self.answer
        if kind == "AuthenticationRequest":
            return {"authenticated": data["authenticationToken"] == self.token, "reason": ""}
        if kind == "HotkeysInCurrentModelRequest":
            return {"modelLoaded": bool(self.model), "modelName": self.model,
                    "availableHotkeys": [{"name": "Wave", "type": "TriggerAnimation", "file": "", "hotkeyID": "hk1"}] if self.model else []}
        if kind == "HotkeyTriggerRequest":
            return {"hotkeyID": data["hotkeyID"]} if data["hotkeyID"] == "hk1" else 202
        if kind == "ExpressionStateRequest":
            return {"expressions": [{"name": f, "file": f, "active": on} for f, on in self.expressions.items()]}
        if kind == "ExpressionActivationRequest":
            if data["expressionFile"] not in self.expressions:
                return 651
            self.expressions[data["expressionFile"]] = data["active"]
            return {}
        if kind == "ItemListRequest":
            return {"availableItemFiles": [{"fileName": "tomato.png", "type": "PNG"}, {"fileName": "hat", "type": "Live2D"}]}
        if kind == "CurrentModelRequest":
            return {"modelLoaded": bool(self.model), "modelPosition": {"positionX": 0.2, "positionY": -0.4}}
        if kind == "ItemLoadRequest":
            self.loaded += 1
            return {"instanceID": f"i{self.loaded}"}
        return {}

    def asked(self, kind):
        return [d for k, d in list(self.seen) if k == kind]


@pytest.fixture
def kept(monkeypatch):
    """The saved approval."""
    box = {"token": ""}
    monkeypatch.setattr(vts, "_load_token", lambda: box["token"])
    monkeypatch.setattr(vts, "_save_token", lambda t: box.update(token=t))
    monkeypatch.setattr(vts, "FLIGHT_S", 0.01)
    monkeypatch.setattr(vts, "FALL_S", 0.01)
    return box


def wait_for(check, seconds=5.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if check():
            return True
        time.sleep(0.01)
    return False


@pytest.fixture
def connect(kept):
    started = []

    def go(studio, wait="connected"):
        service = vts.VTubeStudioService()
        service.settings, service._loaded = vts.VTubeStudioSettings(True, "127.0.0.1", studio.port), True
        started.append((service, studio))
        service.start()
        assert wait_for(lambda: service.status == wait), (service.status, service.status_detail)
        return service

    yield go
    for service, studio in started:
        service.stop()
        studio.server.shutdown()


def test_asks_for_approval_once_and_reads_the_lists(connect, kept):
    studio = Studio()
    service = connect(studio)
    assert kept["token"] == "tok-1"
    assert (service.model, service.hotkeys[0]["name"], service.expressions[0]["file"]) == ("Mossy", "Wave", "blush.exp3.json")
    assert service.items == ["tomato.png"], "things to wear aren't things to throw"
    service.restart()
    assert wait_for(lambda: service.status == "connected")
    assert len(studio.asked("AuthenticationTokenRequest")) == 1


def test_a_forgotten_approval_is_asked_for_again(connect, kept):
    kept["token"] = "old"
    connect(Studio())
    assert kept["token"] == "tok-1"


def test_a_no_is_respected_until_the_user_connects_again(connect):
    studio = Studio(answer=50)
    service = connect(studio, wait="error")
    assert "wasn't allowed" in service.status_detail
    time.sleep(0.2)
    assert len(studio.asked("AuthenticationTokenRequest")) == 1
    studio.answer = "allow"
    service.restart()
    assert wait_for(lambda: service.status == "connected")


def test_plugin_access_turned_off_says_so(connect):
    assert "turned off" in connect(Studio(answer=1), wait="error").status_detail


def test_hotkeys_by_id_or_name(connect):
    studio = Studio()
    service = connect(studio)
    assert service.trigger_hotkey("hk1") == "Wave" == service.trigger_hotkey("wave")
    assert studio.asked("HotkeyTriggerRequest") == [{"hotkeyID": "hk1"}] * 2
    with pytest.raises(vts.VTubeStudioError, match="doesn't have that hotkey"):
        service.trigger_hotkey("gone")


def test_expressions_switch_and_go_off_again(connect):
    studio = Studio()
    service = connect(studio)
    on = lambda: studio.expressions["blush.exp3.json"]  # noqa: E731
    assert service.set_expression("blush.exp3.json", "toggle") is True and on()
    assert service.set_expression("BLUSH.exp3.json", "toggle") is False and not on()
    service.set_expression("blush.exp3.json", "on", 0.1)
    assert on() and wait_for(lambda: not on())
    service.set_expression("blush.exp3.json", "on", 0.1)
    service.set_expression("blush.exp3.json", "on")  # now without an end
    time.sleep(0.25)
    assert on(), "the earlier countdown is over"


def test_a_throw_loads_moves_and_cleans_up(connect):
    studio = Studio()
    service = connect(studio)
    assert service.throw_item("Tomato.png", count=3, size=0.3, side="left", height=0.5) == 3
    assert wait_for(lambda: len(studio.asked("ItemUnloadRequest")) == 3)
    assert all(d["fileName"] == "tomato.png" and d["positionX"] < -1 for d in studio.asked("ItemLoadRequest"))
    moves = [m["itemsToMove"][0] for m in studio.asked("ItemMoveRequest")]
    first = [m for m in moves if m["itemInstanceID"] == "i1"]
    assert abs(first[0]["positionX"] - 0.2) < 0.1 and abs(first[0]["positionY"] - 0.1) < 0.1, "it hits the model"
    assert first[1]["positionY"] < -1, "then drops off the screen"
    assert {d["instanceIDs"][0] for d in studio.asked("ItemUnloadRequest")} == {"i1", "i2", "i3"}
    assert wait_for(lambda: service._in_air == 0)
    assert service.throw_item(vts.ANY_ITEM, count=500) == vts.MAX_IN_AIR
    with pytest.raises(vts.VTubeStudioError, match="doesn't have that item"):
        service.throw_item("brick.png")


def test_no_model_nothing_to_throw_at(connect):
    studio = Studio()
    service = connect(studio)
    studio.model = ""
    with pytest.raises(vts.VTubeStudioError, match="No model"):
        service.throw_item(vts.ANY_ITEM)


def test_another_model_brings_other_hotkeys(connect):
    studio = Studio()
    service = connect(studio)
    studio.model = "Other"
    studio.sockets[-1].send(json.dumps({"messageType": "ModelLoadedEvent", "data": {"modelLoaded": True}}))
    assert wait_for(lambda: service.model == "Other")


def test_without_a_connection():
    service = vts.VTubeStudioService()
    for call in (lambda: service.trigger_hotkey("x"), lambda: service.throw_item("*"), lambda: service.request("X"), service.refresh):
        with pytest.raises(vts.VTubeStudioError, match="isn't connected"):
            call()
    service.settings, service._loaded = vts.VTubeStudioSettings(), True
    service.start()
    assert service.status == "off"


def test_settings_and_token_storage(monkeypatch):
    from modules import database_manager, encryption_utils

    saved = {}
    monkeypatch.setattr(database_manager, "set_data", lambda path, data: saved.update({path: data}) or True)
    monkeypatch.setattr(database_manager, "get_data_checked", lambda path: (saved.get(path), path in saved))
    monkeypatch.setattr(encryption_utils, "ensure_encrypted", lambda v: "enc:" + v)
    monkeypatch.setattr(encryption_utils, "ensure_decrypted", lambda v: v.removeprefix("enc:"))
    assert vts._load_token() == ""
    vts._save_token("abc")
    assert saved[vts.TOKEN_PATH] == {"token": "enc:abc"} and vts._load_token() == "abc"
    service = vts.VTubeStudioService()
    assert service.save_settings(vts.VTubeStudioSettings(False, " ", 8002))
    assert vts.VTubeStudioService().load() == vts.VTubeStudioSettings(False, "127.0.0.1", 8002)


def test_the_connector_action(monkeypatch):
    calls, problems = [], []

    class Fake:
        def trigger_hotkey(self, hotkey):
            if hotkey == "bad":
                raise vts.VTubeStudioError("No model is loaded in VTube Studio", 201)
            return "Wave"

        def set_expression(self, *args):
            calls.append(args)
            return False

        def throw_item(self, item, **more):
            calls.append((item, more))
            return more["count"]

    monkeypatch.setattr(vts, "get_vtube_studio_service", Fake)
    monkeypatch.setattr(ca, "report_action_problem", lambda *a, **k: problems.append(a[0]))

    def run(event=None, **config):
        out = {}
        monkeypatch.setattr(ca, "_store_outputs", lambda trigger, values: out.update(values))
        action = ca.create_action(ca.ActionType.VTUBE_STUDIO, "a", "n", **config)
        return asyncio.run(action.execute(event or {}, event or {})), out

    assert run(hotkey="hk1") == (True, {"hotkey": "Wave"})
    assert run(hotkey="bad")[0] is False and problems == ["No model is loaded in VTube Studio"]
    assert run(operation="expression", expression="e", mode="toggle", seconds=5) == (True, {"on": "no"}) and calls[-1] == ("e", "toggle", 5.0)
    assert run({"gift_count": 5}, operation="throw", count="{gift_count}") == (True, {"thrown": 5})
    assert calls[-1] == ("*", {"count": 5, "size": 0.25, "side": "random", "height": 0.25})
    assert run(operation="throw", count="lots")[1] == {"thrown": 1} and run(operation="throw", count="0")[0] is False


def test_an_old_connection_that_ends_late_leaves_the_new_one_alone(kept, monkeypatch):
    from modules import database_manager

    monkeypatch.setattr(database_manager, "set_data", lambda *a: True)
    studio, let_go, hanging = Studio(), threading.Event(), threading.Event()
    real = vts.run_websocket

    def run(app, stop, **kwargs):
        if ":1" == app.url[-2:]:
            hanging.set()
            let_go.wait(5)
            return
        real(app, stop, **kwargs)

    monkeypatch.setattr(vts, "run_websocket", run)
    service = vts.VTubeStudioService()
    service.settings, service._loaded = vts.VTubeStudioSettings(True, "127.0.0.1", 1), True
    service.start()
    old = service._thread
    try:
        assert hanging.wait(2)
        began = time.monotonic()
        assert service.save_settings(vts.VTubeStudioSettings(True, "127.0.0.1", studio.port))
        assert time.monotonic() - began < 1.5, "saving doesn't hold up the window"
        assert wait_for(lambda: service.status == "connected")
        let_go.set()
        old.join(3)
        assert service.trigger_hotkey("Wave") == "Wave"
    finally:
        let_go.set()
        service.stop()
        studio.server.shutdown()
