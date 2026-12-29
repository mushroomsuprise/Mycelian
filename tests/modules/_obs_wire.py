# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""A stand-in for OBS on this computer.

It speaks obs-websocket 5 and checks each request the way OBS does (known name, required fields,
types, limits), so a test reaches the app through the real ``obsws-python`` clients and sees what
OBS would refuse. Nothing here knows about the app's code.
"""

from __future__ import annotations

import base64
import hashlib
import json
import threading
from typing import Any, Dict, List, Optional

from websockets.exceptions import ConnectionClosed
from websockets.sync.server import serve

from _service_payloads import payloads

# https://github.com/obsproject/obs-websocket/blob/master/docs/generated/protocol.md#eventsubscription
SUBSCRIPTIONS = {"General": 1 << 0, "Scenes": 1 << 2, "Inputs": 1 << 3, "Outputs": 1 << 6, "Ui": 1 << 10}
TYPES = {"String": str, "Number": (int, float), "Boolean": bool, "Object": dict}


class Refused(Exception):
    def __init__(self, code: int, comment: str) -> None:
        super().__init__(comment)
        self.code, self.comment = code, comment


def _digest(text: str) -> str:
    return base64.b64encode(hashlib.sha256(text.encode()).digest()).decode()


class ObsServer:
    def __init__(self, password: str = "") -> None:
        self.password = password
        self.data = payloads("obs")
        self.state: Dict[str, Any] = self.data["state"]
        self.scene = "Gameplay"
        self.requests: List[tuple] = []  # (name, data) of what OBS accepted
        self.refused: List[tuple] = []  # (name, data, why)
        self._listeners: Dict[Any, int] = {}
        self._all: List[Any] = []
        self._server = serve(self._session, "127.0.0.1", 0)
        self.port = self._server.socket.getsockname()[1]
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)

    # -- the protocol

    def _session(self, ws: Any) -> None:
        self._all.append(ws)
        try:
            hello = dict(self.data["hello"])
            if not self.password:
                hello.pop("authentication")
            ws.send(json.dumps({"op": 0, "d": hello}))
            identify = json.loads(ws.recv())
            assert identify["op"] == 1 and identify["d"]["rpcVersion"] == 1
            if self.password:
                login = hello["authentication"]
                if identify["d"].get("authentication") != _digest(_digest(self.password + login["salt"]) + login["challenge"]):
                    ws.close(4009, "Authentication failed.")
                    return
            ws.send(json.dumps({"op": 2, "d": {"negotiatedRpcVersion": 1}}))
            if identify["d"].get("eventSubscriptions"):
                self._listeners[ws] = identify["d"]["eventSubscriptions"]
            for text in ws:
                message = json.loads(text)
                assert message["op"] == 6
                ws.send(json.dumps({"op": 7, "d": self._answer(message["d"])}))
        except ConnectionClosed:
            pass
        finally:
            self._listeners.pop(ws, None)

    def _answer(self, asked: Dict[str, Any]) -> Dict[str, Any]:
        name, data = asked["requestType"], asked.get("requestData")
        out = {"requestId": asked["requestId"], "requestType": name, "requestStatus": {"code": 100, "result": True}}
        try:
            self._check(name, data or {}, data is not None)
            found = self._run(name, data or {})
        except Refused as why:
            self.refused.append((name, data, why.comment))
            out["requestStatus"] = {"code": why.code, "comment": why.comment, "result": False}
            return out
        self.requests.append((name, data))
        if found is not None:
            out["responseData"] = found
        return out

    def _check(self, name: str, data: Dict[str, Any], given: bool) -> None:
        known = self.data["requests"].get(name)
        if known is None:
            raise Refused(204, "Your request type is not valid.")
        for field, kind, need, *limits in known["takes"]:
            value = data.get(field)
            if value is None:  # OBS reads null as "not there"
                if need == "required":
                    raise Refused(300 if given else 301, f"Your request is missing the `{field}` field.")
                continue
            wanted = TYPES.get(kind)
            if wanted and (not isinstance(value, wanted) or (kind == "Number" and isinstance(value, bool))):
                raise Refused(401, f"The field value of `{field}` must be a {kind.lower()}.")
            self._limits(field, value, limits)
        for field, rows in (("sceneName", self.data["scenes"]), ("inputName", self.data["inputs"])):
            if name != "CreateInput" and data.get(field) and data[field] not in [row[field] for row in rows]:
                raise Refused(600, f"No source was found by the name of `{data[field]}`.")

    @staticmethod
    def _limits(field: str, value: Any, limits: List[Any]) -> None:
        low, high = limits or (None, None)
        if low is not None and value < low:
            raise Refused(402, f"The field value of `{field}` is below the minimum of `{low:f}`")
        if high is not None and value > high:
            raise Refused(402, f"The field value of `{field}` is above the maximum of `{high:f}`")

    def item(self, scene: str, source: Any) -> Dict[str, Any]:
        """The row of *source* (a name or an item id) in *scene*."""
        for row in self.data["items"][scene]:
            if source in (row["sourceName"], row["sceneItemId"]):
                return row
        raise Refused(600, "No scene items were found in the specified scene by that ID or name.")

    def _filter(self, data: Dict[str, Any]) -> Dict[str, Any]:
        for row in self.data["filters"].get(data["sourceName"], []):
            if row["filterName"] == data["filterName"]:
                return row
        raise Refused(600, f"No filter was found in the source `{data['sourceName']}` with the name `{data['filterName']}`.")

    def _run(self, name: str, data: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        if name in self.state:
            return self.state[name]
        if name == "GetSceneList":
            return {"currentPreviewSceneName": None, "currentPreviewSceneUuid": None, "currentProgramSceneName": self.scene,
                    "currentProgramSceneUuid": "", "scenes": self.data["scenes"]}
        if name == "GetCurrentProgramScene":
            return {"currentProgramSceneName": self.scene, "currentProgramSceneUuid": "", "sceneName": self.scene, "sceneUuid": ""}
        if name == "GetInputList":
            kind = data.get("inputKind")
            return {"inputs": [r for r in self.data["inputs"] if not kind or kind in (r["inputKind"], r["unversionedInputKind"])]}
        if name == "GetSceneItemList":
            return {"sceneItems": self.data["items"][data["sceneName"]]}
        if name == "GetSceneItemId":
            return {"sceneItemId": self.item(data["sceneName"], data["sourceName"])["sceneItemId"]}
        if name == "GetSceneItemEnabled":
            return {"sceneItemEnabled": self.item(data["sceneName"], data["sceneItemId"])["sceneItemEnabled"]}
        if name == "SetSceneItemEnabled":
            self.item(data["sceneName"], data["sceneItemId"])["sceneItemEnabled"] = data["sceneItemEnabled"]
        elif name == "GetSceneItemTransform":
            return {"sceneItemTransform": self.item(data["sceneName"], data["sceneItemId"])["sceneItemTransform"]}
        elif name == "SetSceneItemTransform":
            self._transform(self.item(data["sceneName"], data["sceneItemId"])["sceneItemTransform"], data["sceneItemTransform"])
        elif name == "GetSourceFilterList":
            return {"filters": self.data["filters"].get(data["sourceName"], [])}
        elif name == "GetSourceFilter":
            return {k: v for k, v in self._filter(data).items() if k != "filterName"}
        elif name == "SetSourceFilterEnabled":
            self._filter(data)["filterEnabled"] = data["filterEnabled"]
        elif name == "SetSourceFilterSettings":
            self._filter(data)["filterSettings"].update(data["filterSettings"])
        elif name == "GetInputSettings":
            row = next(r for r in self.data["inputs"] if r["inputName"] == data["inputName"])
            return {"inputKind": row["inputKind"], "inputSettings": self.data["input_settings"][data["inputName"]]}
        elif name == "SetInputSettings":
            self.data["input_settings"][data["inputName"]].update(data["inputSettings"])
        elif name == "GetInputMute":
            return {"inputMuted": False}
        elif name == "GetSourceActive":
            return {"videoActive": True, "videoShowing": True}
        elif name == "GetReplayBufferStatus":
            raise Refused(604, "Replay buffer is not available.")
        elif name == "SetCurrentProgramScene":
            self.scene = data["sceneName"]
        return None

    def _transform(self, now: Dict[str, Any], wanted: Dict[str, Any]) -> None:
        """SetSceneItemTransform: only the given fields change; sizes in pixels are read-only."""
        fields = {k: v for k, v in wanted.items() if v is not None and k in now
                  and k not in ("width", "height", "sourceWidth", "sourceHeight")}
        for field, value in fields.items():
            kind = str if field == "boundsType" else bool if field == "cropToBounds" else (int, float)
            if not isinstance(value, kind):
                raise Refused(401, f"The field value of `{field}` has the wrong type.")
            self._limits(field, value, self.data["transform_limits"].get(field, []))
        if not fields:
            raise Refused(703, "You have not provided any valid transform changes.")
        now.update(fields)
        now.update(width=now["scaleX"] * now["sourceWidth"], height=now["scaleY"] * now["sourceHeight"])

    # -- used by the tests

    def start(self) -> "ObsServer":
        self._thread.start()
        return self

    def stop(self) -> None:
        self.drop()
        self._server.shutdown()
        self._thread.join(10)

    def drop(self) -> None:
        """Close every connection, as when OBS quits."""
        for ws in list(self._all):
            ws.close(1001, "Server stopping.")

    @property
    def listening(self) -> bool:
        return bool(self._listeners)

    def event(self, name: str, **data: Any) -> None:
        """Send an event to the clients that asked for its kind; the fields must be the ones OBS sends."""
        known = self.data["events"][name]
        assert sorted(data) == sorted(known["fields"]), f"{name} has the fields {known['fields']}"
        needs = SUBSCRIPTIONS[known["needs"]]
        text = json.dumps({"op": 5, "d": {"eventType": name, "eventIntent": needs, "eventData": data}})
        for ws, wants in list(self._listeners.items()):
            if wants & needs:
                ws.send(text)

    def output(self, name: str, state: str, **more: Any) -> None:
        """An output's new state. OBS calls it active in these three states only."""
        self.event(name, outputState=f"OBS_WEBSOCKET_OUTPUT_{state}",
                   outputActive=state in ("STARTED", "RESUMED", "RECONNECTED"), **more)
