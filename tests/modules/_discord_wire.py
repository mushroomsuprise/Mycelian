# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""A stand-in for Discord on this computer: the few REST calls a bot makes, and the gateway.

A test sends the JSON Discord sends and it reaches the app through the real ``discord.py``.
"""

from __future__ import annotations

import asyncio
import json
import threading
from typing import Any, Dict, List, Optional

import yarl
from aiohttp import web

from _service_payloads import payloads

MEMBERS, MESSAGE_CONTENT = 1 << 1, 1 << 15


def _json(data: Any, status: int = 200) -> web.Response:
    """discord.py reads the body as JSON only when the type is exactly this, without a charset."""
    return web.Response(body=json.dumps(data).encode(), status=status, content_type="application/json")


class DiscordServer:
    def __init__(self, token: str = "bot-token") -> None:
        self.token = token
        self.data: Dict[str, Any] = payloads("discord")
        self.allowed_intents = ~0  # what is switched on in the Developer Portal
        self.sent: List[tuple] = []  # (channel id, text)
        self.refuse_send = False
        self.identified: Optional[Dict[str, Any]] = None
        self.resumed = 0
        self.port = 0
        self._sequence = 0
        self._ws: Any = None
        self._loop = asyncio.new_event_loop()
        self._up = threading.Event()
        self._thread = threading.Thread(target=self._run, daemon=True)

    def install(self, monkeypatch) -> None:
        """Point discord.py here, and don't make it wait two seconds for more servers."""
        import discord

        monkeypatch.setattr(discord.http.Route, "BASE", f"http://127.0.0.1:{self.port}/api/v10")
        monkeypatch.setattr(discord.gateway.DiscordWebSocket, "DEFAULT_GATEWAY", yarl.URL(f"ws://127.0.0.1:{self.port}/gateway"))
        start = discord.state.ConnectionState.__init__
        monkeypatch.setattr(discord.state.ConnectionState, "__init__",
                            lambda state, **options: start(state, **{"guild_ready_timeout": 0.1, **options}))

    # -- REST

    def _run(self) -> None:
        asyncio.set_event_loop(self._loop)
        self._loop.run_until_complete(self._open())
        self._loop.run_forever()

    async def _open(self) -> None:
        app = web.Application()
        app.router.add_get("/gateway", self._gateway)
        app.router.add_route("*", "/api/v10/{path:.*}", self._rest)
        self._runner = web.AppRunner(app, shutdown_timeout=0.1)
        await self._runner.setup()
        site = web.TCPSite(self._runner, "127.0.0.1", 0)
        await site.start()
        self.port = site._server.sockets[0].getsockname()[1]
        self._up.set()

    async def _rest(self, request: web.Request) -> web.Response:
        path = request.match_info["path"]
        if request.headers.get("Authorization") != f"Bot {self.token}":
            return _json({"message": "401: Unauthorized", "code": 0}, status=401)
        if path == "users/@me":
            return _json(self.data["user"])
        if path == "oauth2/applications/@me":
            return _json(self.data["application"])
        parts = path.split("/")
        if parts[0] == "channels" and parts[-1] == "messages" and request.method == "POST":
            if self.refuse_send:
                return _json({"message": "Missing Permissions", "code": 50013}, status=403)
            text = (await request.json())["content"]
            self.sent.append((parts[1], text))
            return _json({**self.data["message"], "channel_id": parts[1], "content": text, "author": self.data["user"]})
        return _json({"message": "Unknown Channel", "code": 10003}, status=404)

    # -- the gateway

    async def _gateway(self, request: web.Request) -> web.WebSocketResponse:
        ws = web.WebSocketResponse()
        await ws.prepare(request)
        self._ws = ws
        await self._frame(10, {"heartbeat_interval": 41250})
        async for raw in ws:
            message = json.loads(raw.data)
            if message["op"] == 1:
                await self._frame(11, None)
            elif message["op"] == 2:
                await self._identify(message["d"])
            elif message["op"] == 6:
                self.resumed += 1
                await self._frame(0, {}, "RESUMED")
            elif message["op"] == 8:
                guild = self.data["guild"]
                await self._frame(0, {"guild_id": guild["id"], "members": guild["members"], "chunk_index": 0,
                                      "chunk_count": 1, "nonce": message["d"].get("nonce")}, "GUILD_MEMBERS_CHUNK")
        return ws

    async def _identify(self, asked: Dict[str, Any]) -> None:
        if asked["intents"] & (MEMBERS | MESSAGE_CONTENT) & ~self.allowed_intents:
            await self._ws.close(code=4014, message=b"Disallowed intent(s).")
            return
        self.identified = asked
        guild = self.data["guild"]
        await self._frame(0, {"v": 10, "user": self.data["user"], "guilds": [{"id": guild["id"], "unavailable": True}],
                              "session_id": "session-1", "resume_gateway_url": f"ws://127.0.0.1:{self.port}/gateway",
                              "application": {"id": self.data["application"]["id"], "flags": 0}}, "READY")
        await self._frame(0, guild, "GUILD_CREATE")

    async def _frame(self, op: int, data: Any, name: Optional[str] = None) -> None:
        if name:
            self._sequence += 1
        await self._ws.send_str(json.dumps({"op": op, "d": data, "s": self._sequence if name else None, "t": name}))

    # -- used by the tests

    def start(self) -> "DiscordServer":
        self._thread.start()
        assert self._up.wait(10), "the stand-in Discord server didn't start"
        return self

    def _do(self, coroutine: Any) -> None:
        asyncio.run_coroutine_threadsafe(coroutine, self._loop).result(10)

    def stop(self) -> None:
        self._do(self._runner.cleanup())
        self._loop.call_soon_threadsafe(self._loop.stop)
        self._thread.join(10)
        self._loop.close()

    def event(self, name: str, data: Dict[str, Any]) -> None:
        self._do(self._frame(0, data, name))

    def message(self, **changes: Any) -> None:
        """Send Discord's sample message with *changes* (None leaves a field out). No intent, no text."""
        data = {k: v for k, v in {**self.data["message"], **changes}.items() if k in self.data["message"] and v is not None}
        if not self.identified["intents"] & MESSAGE_CONTENT:
            data["content"] = ""
        self.event("MESSAGE_CREATE", data)

    def ask_to_reconnect(self) -> None:
        self._do(self._frame(7, None))
