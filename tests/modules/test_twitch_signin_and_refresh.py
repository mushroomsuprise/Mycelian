# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Signing in to Twitch again while connected, and token refreshes that fail once.

Runs the real connect, reconnect and refresh code with the real twitchAPI client. The websocket goes
to the stand-in server in ``_twitch_wire``.
"""

from __future__ import annotations

import asyncio
import datetime
import sys
import threading
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import aiohttp
import pytest
from aiohttp import web
from twitchAPI import oauth as library_oauth
from twitchAPI.twitch import Twitch

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from modules import (  # noqa: E402
    api_credentials_manager,
    connection_monitor,
    dataobjects,
    twitch as tw,
    twitch_goals,
    twitch_moderators,
    twitch_subscriber_registry,
    twitch_token_auth,
)

from _service_payloads import payloads  # noqa: E402
from _twitch_wire import TwitchServer, wait_until  # noqa: E402
from test_events__twitch_contracts import _alert, _quiet_side_hooks, api, capture  # noqa: E402,F401
from test_twitch__wire import Everything  # noqa: E402


class Server(TwitchServer):
    """Keeps every websocket, so a test can see and use more than one session."""

    def __init__(self):
        super().__init__()
        self.sockets, self.by_session = [], {}

    async def _socket(self, request):
        ws = web.WebSocketResponse()
        await ws.prepare(request)
        self.connections += 1
        self._ws = ws
        self.sockets.append(ws)
        session = dict(payloads("twitch")["session"], id=f"session-{self.connections}")
        await ws.send_str(self._frame("session_welcome", {"session": session}))
        async for _ in ws:
            pass
        return ws

    async def _subscribe(self, request):
        answer = await super()._subscribe(request)
        self.by_session[self.connections] = dict(self.subscriptions)
        return answer

    def live(self):
        """Numbers of the sessions that are still open."""
        return [n for n, ws in enumerate(self.sockets, 1) if not ws.closed]

    def notify_all(self, key):
        """Twitch sends one notification per subscription, so each session gets its own message."""
        for n in self.live():
            self._ws, self.subscriptions = self.sockets[n - 1], self.by_session[n]
            self.notify(key)


@pytest.fixture
def signin(api, capture, monkeypatch):  # noqa: F811
    """A connected app with stored tokens. ``consent`` is the user's click on Twitch's page."""
    server = Server().start()
    stored = SimpleNamespace(client_id="client-id", client_secret="s", auth_token="stored", refresh_token="r",
                             user_id="1337", token_expiry=None)
    env = SimpleNamespace(api=api, server=server, stored=stored, capture=capture, made=[], staged=[],
                          page_open=threading.Event(), consent=threading.Event(), hold_staging=threading.Event(),
                          threads=[])
    env.hold_staging.set()

    async def yes(*a, **k):
        return True

    async def stage():
        # like the real one: the stored tokens are loaded again, then a new client is made
        api.load_auth_data()
        env.staged.append(api.auth_token)
        while not env.hold_staging.is_set():
            await asyncio.sleep(0.02)
        client = Twitch("client-id", authenticate_app=False, base_url=server.helix_url, auth_base_url=server.auth_url)
        client.auto_refresh_auth = False
        await client.set_user_authentication(api.auth_token, [], validate=False)
        api.twitch = client
        return True

    async def browser_page():
        env.page_open.set()
        while not env.consent.is_set():
            await asyncio.sleep(0.02)
        api.auth_token, api.refresh_token, api.user_id = "new", "r2", "1337"
        stored.auth_token, stored.refresh_token = "new", "r2"
        return True

    monkeypatch.setattr(api, "stage_twitch_api", stage)
    monkeypatch.setattr(api, "authenticate_with_oauth", browser_page)
    for name in ("_ensure_user_authenticated", "_seed_current_category"):
        monkeypatch.setattr(api, name, yes)
    monkeypatch.setattr(api, "start_health_check", lambda: None)
    monkeypatch.setattr(api, "save_auth_data", lambda: True)
    monkeypatch.setattr(api, "_apply_api_credentials_from_store", lambda: None)
    monkeypatch.setattr(tw, "token_scopes", lambda token: Everything())
    monkeypatch.setattr(twitch_moderators, "get_moderator_cache", lambda: SimpleNamespace(refresh=yes))
    twitch_subscriber_registry.get_subscriber_registry().sync_from_helix = yes
    monkeypatch.setattr(twitch_goals, "refresh_from_twitch", lambda: None)
    monkeypatch.setattr(dataobjects, "state_manager", SimpleNamespace(_initialized=True, get_twitch_data=lambda: stored))
    monkeypatch.setattr(api_credentials_manager.api_credentials_manager, "get_twitch_credentials",
                        lambda: {"client_id": "client-id", "client_secret": "s"})
    monkeypatch.setattr(connection_monitor, "is_internet_available", lambda *a: True)
    monkeypatch.setattr(connection_monitor, "is_service_reachable", lambda *a: True)
    for state in ("_reconnect_attempts", "_last_reconnect_mono"):
        monkeypatch.setattr(connection_monitor, state, {})
    monkeypatch.setattr(tw, "_staging_complete", threading.Event())
    tw._staging_complete.set()
    real = tw.EventSubWebsocket

    def local(twitch, **kw):
        env.made.append(real(twitch, connection_url=server.socket_url, subscription_url=server.helix_url, **kw))
        return env.made[-1]

    monkeypatch.setattr(tw, "EventSubWebsocket", local)

    def connect_button():
        thread = threading.Thread(target=lambda: asyncio.run(api.reconnect_with_oauth()), daemon=True)
        thread.start()
        env.threads.append(thread)
        assert env.page_open.wait(20)
        return thread

    def monitor_tick():
        entry = next(e for e in connection_monitor._build_registry() if e.key == "twitch")
        connection_monitor._check_service(entry)

    env.connect_button, env.monitor_tick = connect_button, monitor_tick
    assert asyncio.run(api.intialize_twitch_api())
    yield env
    env.consent.set()
    env.hold_staging.set()
    for thread in env.threads:
        thread.join(20)
    for session in env.made:
        api._stop_session(session)
    server.stop()


def test_signing_in_again_leaves_one_session_when_the_monitor_reconnected_meanwhile(signin):
    thread = signin.connect_button()
    signin.monitor_tick()
    wait_until(lambda: signin.api.is_eventsub_live(), what="the monitor's connection")
    assert signin.staged[-1] == "stored"  # events keep coming while the page is open, or is never answered
    signin.consent.set()
    thread.join(30)
    wait_until(lambda: len(signin.server.live()) == 1, what="the old session to close")
    assert signin.api.eventsub is signin.made[-1] and signin.api.is_eventsub_live()
    assert signin.staged[-1] == "new" and signin.api._reconnect_in_progress is False

    signin.capture.raw.clear()
    signin.server.notify_all("channel.follow@2")
    wait_until(lambda: signin.capture.raw.get("connector"), what="the follow")
    assert len(signin.capture.raw["connector"]) == 1


def test_signing_in_while_the_monitor_is_still_connecting_leaves_one_session(signin):
    signin.hold_staging.clear()
    thread = signin.connect_button()
    signin.monitor_tick()
    wait_until(lambda: len(signin.staged) == 2, what="the monitor's reconnect")
    signin.consent.set()
    signin.hold_staging.set()
    thread.join(30)
    wait_until(lambda: len(signin.server.live()) == 1, what="one session")
    assert signin.staged[-1] == "new" and signin.api.is_eventsub_live()


def test_the_new_sign_in_survives_an_old_refresh_that_ends_later(signin, monkeypatch):
    """The reconnect with the old sign-in cleared its tokens after the user approved."""
    saved = []
    monkeypatch.setattr(signin.api, "save_auth_data", lambda: saved.append(signin.api.auth_token))

    async def claim(timeout=30.0):
        signin.api._reconnect_in_progress = True
        signin.api.auth_token = signin.api.refresh_token = ""

    monkeypatch.setattr(signin.api, "_claim_reconnect", claim)
    thread = signin.connect_button()
    signin.consent.set()
    thread.join(30)
    assert saved == ["new"]


def test_a_reconnect_does_not_open_a_second_sign_in_page(monkeypatch):
    app = tw.Twitch_API()
    notes = MagicMock()
    monkeypatch.setattr(tw, "notify_twitch_connect_failed", notes)
    monkeypatch.setattr(app, "authenticate_with_oauth", AsyncMock(return_value=True))
    app._oauth_signin_active = True
    assert asyncio.run(app._sign_in_from_staging("client_id_changed")) is False
    app.authenticate_with_oauth.assert_not_awaited()
    notes.assert_not_called()
    app._oauth_signin_active = False
    assert asyncio.run(app._sign_in_from_staging("client_id_changed")) is True
    notes.assert_called_once_with("client_id_changed")


def test_disconnecting_while_twitch_connects_leaves_no_session(signin, monkeypatch):
    """Settings > reset sign-in, while a reconnect is subscribing."""
    signin.api.stop_connection()

    async def disconnect(eventsub):
        signin.api.eventsub = None  # as stop_connection leaves it when the session couldn't be stopped yet
        signin.api._connection_epoch += 1

    monkeypatch.setattr(signin.api, "_subscribe_extra_events", disconnect)
    assert asyncio.run(signin.api.intialize_twitch_api()) is False
    wait_until(lambda: signin.server.live() == [], what="the session to close")


# ---------------------------------------------------------------------- failed refresh


@pytest.fixture
def expiring(monkeypatch):
    """A connected app whose token is about to expire; the first refresh request fails."""
    requests = []

    async def validate(token, *a, **k):
        return {"client_id": "cid", "login": "me", "user_id": "1", "scopes": [], "expires_in": 200}

    async def refresh(*a, **k):
        requests.append(1)
        if len(requests) == 1:
            raise aiohttp.ClientConnectionError("network dropped")
        return "new", "new-refresh"

    async def check(token, client_id=None):
        return twitch_token_auth.ValidateResult(ok=True, outcome="validated", expires_in=14000)

    monkeypatch.setattr(library_oauth, "validate_token", validate)
    monkeypatch.setattr(library_oauth, "refresh_access_token", refresh)
    monkeypatch.setattr(twitch_token_auth, "validate_access_token", check)
    app = tw.Twitch_API()
    app.client_id, app.client_secret, app.auth_token, app.refresh_token = "cid", "sec", "old", "old-refresh"
    app.authscope = []
    app.token_expiry = datetime.datetime.now() + datetime.timedelta(seconds=60)
    app.sync_client_credentials = lambda: None
    app.save_auth_data = lambda: True
    app._sync_tokens_to_state_manager = lambda: None
    app.twitch = Twitch("cid", "sec", authenticate_app=False)
    return app, requests


def test_a_token_refresh_works_again_after_one_failed(expiring):
    app, requests = expiring

    async def go():
        assert await app.refresh_auth_token() is False and app._last_refresh_transient
        return await asyncio.wait_for(app.refresh_auth_token(), 5)

    assert asyncio.run(go()) is True
    assert app.auth_token == "new" and len(requests) == 2


def test_a_cancelled_refresh_does_not_block_the_next_one(monkeypatch):
    client = Twitch("cid", "sec", authenticate_app=False)
    client._has_user_auth = True

    async def slow(*a, **k):
        await asyncio.Event().wait()

    async def quick(*a, **k):
        return "new", "r"

    async def go():
        monkeypatch.setattr(library_oauth, "refresh_access_token", slow)
        with pytest.raises(asyncio.TimeoutError):
            await asyncio.wait_for(client.refresh_used_token(), 0.05)
        monkeypatch.setattr(library_oauth, "refresh_access_token", quick)
        await asyncio.wait_for(client.refresh_used_token(), 5)

    asyncio.run(go())
    assert client.get_user_auth_token() == "new"


def test_a_failed_app_token_refresh_does_not_block_the_next_one(monkeypatch):
    client = Twitch("cid", "sec", authenticate_app=False)
    made = []

    async def generate():
        made.append(1)
        if len(made) == 1:
            raise aiohttp.ClientConnectionError("network dropped")

    monkeypatch.setattr(client, "_generate_app_token", generate)

    async def go():
        with pytest.raises(aiohttp.ClientConnectionError):
            await client.refresh_used_token()
        await asyncio.wait_for(client.refresh_used_token(), 5)

    asyncio.run(go())
    assert len(made) == 2


def test_a_failing_second_caller_does_not_release_a_running_refresh():
    """Only the caller that started the refresh may clear the library's flag."""
    client = Twitch("cid", "sec", authenticate_app=False)
    client._has_user_auth = client._user_token_refresh_lock = True

    async def go():
        with pytest.raises(asyncio.TimeoutError):
            await asyncio.wait_for(client.refresh_used_token(), 0.05)

    asyncio.run(go())
    assert client._user_token_refresh_lock is True
