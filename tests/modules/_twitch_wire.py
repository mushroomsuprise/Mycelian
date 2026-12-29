# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""A stand-in for Twitch EventSub on this computer.

It speaks Twitch's websocket protocol and takes subscriptions like Helix does, so a test sends the
JSON Twitch sends and it reaches the app through the real ``twitchAPI`` library: the same parsing,
the same dropped and converted fields. Nothing here knows about the app's handlers.
"""

from __future__ import annotations

import asyncio
import itertools
import json
import threading
import time
from typing import Any, Dict, List, Optional

from aiohttp import web

from _service_payloads import payloads

STAMP = "2023-07-19T10:11:12.634234626Z"
MOD = {"broadcaster_user_id", "moderator_user_id"}
CHANNEL = {"broadcaster_user_id"}
# https://dev.twitch.tv/docs/eventsub/eventsub-subscription-types/ : what each condition must hold.
CONDITIONS = {
    "channel.chat.message@1": {"broadcaster_user_id", "user_id"},
    "channel.chat.notification@1": {"broadcaster_user_id", "user_id"},
    "channel.moderate@2": MOD, "channel.follow@2": MOD, "channel.shoutout.receive@1": MOD,
    "channel.shield_mode.begin@1": MOD, "channel.shield_mode.end@1": MOD,
    "channel.raid@1": {"to_broadcaster_user_id"},
}


class TwitchServer:
    def __init__(self) -> None:
        self.subscriptions: Dict[str, Dict[str, Any]] = {}  # "type@version" -> the request
        self.refused: List[Dict[str, Any]] = []
        self.connections = 0
        self.port = 0
        self._numbers = itertools.count(1)
        self._ws: Optional[web.WebSocketResponse] = None
        self._loop = asyncio.new_event_loop()
        self._up = threading.Event()
        self._thread = threading.Thread(target=self._run, daemon=True, name="FakeTwitch")

    # -- the server's own thread

    def _run(self) -> None:
        asyncio.set_event_loop(self._loop)
        self._loop.run_until_complete(self._serve())
        self._loop.run_forever()

    async def _serve(self) -> None:
        app = web.Application()
        app.router.add_get("/ws", self._socket)
        app.router.add_post("/helix/eventsub/subscriptions", self._subscribe)
        app.router.add_get("/oauth2/validate", self._validate)
        self._runner = web.AppRunner(app, shutdown_timeout=0.1)
        await self._runner.setup()
        site = web.TCPSite(self._runner, "127.0.0.1", 0)
        await site.start()
        self.port = site._server.sockets[0].getsockname()[1]
        self._up.set()

    async def _validate(self, request: web.Request) -> web.Response:
        """The library checks the sign-in before each subscription."""
        return web.json_response({"client_id": "client-id", "login": "me", "scopes": [], "user_id": "1337", "expires_in": 5000})

    async def _socket(self, request: web.Request) -> web.WebSocketResponse:
        ws = web.WebSocketResponse()
        await ws.prepare(request)
        self.connections += 1
        self._ws = ws
        session = dict(payloads("twitch")["session"], id=f"session-{self.connections}")
        await ws.send_str(self._frame("session_welcome", {"session": session}))
        async for _ in ws:
            pass
        return ws

    async def _subscribe(self, request: web.Request) -> web.Response:
        body = await request.json()
        key = f"{body['type']}@{body['version']}"
        given = {k for k, v in body["condition"].items() if v not in (None, "")}
        optional = {"reward_id"} if "channel_points" in key else set()
        problem = ""
        if key not in payloads("twitch")["events"]:
            problem = "invalid subscription type and version"
        elif given - optional != CONDITIONS.get(key, CHANNEL):
            problem = f"invalid condition {sorted(given)}"
        elif body["transport"] != {"method": "websocket", "session_id": f"session-{self.connections}"}:
            problem = "invalid transport"
        elif not request.headers.get("Authorization", "").startswith("Bearer ") or not request.headers.get("Client-ID"):
            problem = "OAuth token is missing"
        if problem:
            self.refused.append(dict(body, problem=problem))
            return web.json_response({"error": "Bad Request", "status": 400, "message": problem}, status=400)
        row = dict(body, id=f"sub-{next(self._numbers)}", status="enabled", cost=0, created_at=STAMP)
        self.subscriptions[key] = row
        return web.json_response({"data": [row], "total": 1, "total_cost": 0, "max_total_cost": 10}, status=202)

    # -- used by the tests

    def start(self) -> "TwitchServer":
        self._thread.start()
        assert self._up.wait(10), "the stand-in Twitch server didn't start"
        return self

    def stop(self) -> None:
        asyncio.run_coroutine_threadsafe(self._runner.cleanup(), self._loop).result(10)
        self._loop.call_soon_threadsafe(self._loop.stop)
        self._thread.join(10)
        self._loop.close()

    @property
    def socket_url(self) -> str:
        return f"ws://127.0.0.1:{self.port}/ws"

    @property
    def helix_url(self) -> str:
        return f"http://127.0.0.1:{self.port}/helix/"

    @property
    def auth_url(self) -> str:
        return f"http://127.0.0.1:{self.port}/oauth2/"

    def _frame(self, kind: str, payload: Dict[str, Any], message_id: str = "", **metadata: Any) -> str:
        return json.dumps({"metadata": {"message_id": message_id or f"message-{next(self._numbers)}",
                                        "message_type": kind, "message_timestamp": STAMP, **metadata},
                           "payload": payload})

    def send(self, kind: str, payload: Dict[str, Any], **metadata: Any) -> str:
        """Send one websocket message; returns its id."""
        text = self._frame(kind, payload, **metadata)
        asyncio.run_coroutine_threadsafe(self._ws.send_str(text), self._loop).result(10)
        return json.loads(text)["metadata"]["message_id"]

    def notify(self, key: str, variant: str = "", message_id: str = "", **changes: Any) -> str:
        """Send Twitch's own sample of *key* ("channel.follow@2"), as a *variant* and with *changes*."""
        data = payloads("twitch")
        event = dict(data["events"][key], **(data["variants"][variant] if variant else {}), **changes)
        kind, version = key.split("@")
        return self.send("notification", {"subscription": self.subscriptions[key], "event": event},
                         message_id=message_id, subscription_type=kind, subscription_version=version)

    def close_socket(self) -> None:
        asyncio.run_coroutine_threadsafe(self._ws.close(code=4000), self._loop).result(10)


def wait_until(check, timeout: float = 10.0, what: str = "") -> None:
    deadline = time.monotonic() + timeout
    while not check():
        assert time.monotonic() < deadline, f"timed out waiting for {what or check}"
        time.sleep(0.005)
