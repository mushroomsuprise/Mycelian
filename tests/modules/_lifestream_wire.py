# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""A stand-in for Lifestream on this computer (not a test file itself).

It opens a session the way ``crates/lifestream-api/src/server.rs`` does: ``hello`` first, with the
right protocol and token, then ``welcome`` and only the topics that were asked for.
"""

from __future__ import annotations

import json
import threading
from pathlib import Path
from typing import Any, Dict, List

from websockets.exceptions import ConnectionClosed
from websockets.sync.server import serve

from _service_payloads import payloads

TOKEN = "3f9a1c0d5e7b24683f9a1c0d5e7b2468"


class LifestreamServer:
    def __init__(self, folder: Path, *, access: str = "ReadOnly", protocol: int = 1) -> None:
        self.data: Dict[str, Any] = payloads("lifestream")
        self.protocol = protocol
        self.hellos: List[Dict[str, Any]] = []
        self.asked: List[str] = []
        self.answer_lists = True
        self.state = {"game": "game_field", "party": "party", "battle": "battle_none"}
        self._sessions: List[Any] = []
        self._server = serve(self._session, "127.0.0.1", 0, close_timeout=0.3)
        self.port = self._server.socket.getsockname()[1]
        folder.mkdir(parents=True, exist_ok=True)
        self.folder = folder
        self.set_access(access)
        (folder / "stream-api-token.txt").write_text(TOKEN + "\n", encoding="utf-8")
        threading.Thread(target=self._server.serve_forever, daemon=True).start()

    def set_access(self, access: str) -> None:
        prefs = {"music_volume": 100, "stream_api": {"access": access, "port": self.port}}
        (self.folder / "preferences.json").write_text(json.dumps(prefs), encoding="utf-8")

    def _session(self, ws: Any) -> None:
        try:
            hello = json.loads(ws.recv(timeout=5))
            self.hellos.append(hello)
            assert hello["type"] == "hello" and hello["client"]
            if hello["protocol"] != self.protocol:
                ws.send(json.dumps(self.data["wrong_protocol"]))
                return
            if hello["token"] != TOKEN:
                ws.send(json.dumps(self.data["wrong_token"]))
                return
            ws.send(json.dumps(self.data["welcome"]))
            for topic in hello["topics"]:
                ws.send(json.dumps(self.data[self.state[topic]]))
            self._sessions.append(ws)
            for text in ws:
                message = json.loads(text)
                assert message["type"] == "list"
                self.asked.append(message["list"])
                if self.answer_lists:
                    ws.send(json.dumps(self.data[message["list"]]))
        except ConnectionClosed:
            pass

    def send(self, *names: str) -> None:
        for ws in list(self._sessions):
            for name in names:
                ws.send(json.dumps(self.data[name]))

    def drop(self) -> None:
        sessions, self._sessions = self._sessions, []
        for ws in sessions:
            ws.close()

    def close(self) -> None:
        self.drop()
        self._server.shutdown()
