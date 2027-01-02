# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Kick (kick.com): chat and events in, chat out.

* **Reading** chat and events uses Kick's realtime websocket (the one kick.com's own page
  uses), so no public address is needed. The current Pusher key is looked up at start
  (Kick changed it in 2026), with the last known key as a fallback. Mycelian subscribes to
  the channel's chatroom (``chatrooms.{id}.v2`` and ``chatroom_{id}``) and channel feeds.
* **Signing in and sending chat** use Kick's official API (OAuth 2.1 with PKCE; the
  streamer creates an app at kick.com → Settings → Developer and pastes its client ID and
  secret). An optional second sign-in (the bot account) posts chat replies.

Each event becomes one :class:`modules.events.Event` on the event bus, which sends it to the
chat overlay (``EnableKickChat`` in the chat template, off by default), the chat moderation
filters (caught messages are hidden; nothing is enforced on Kick), chatbot commands and
events, alerts, the Activity Feed, Statistics and the ``kick_*`` connector triggers. Messages
deleted on Kick, and those of viewers who are timed out or banned there, leave the overlays too.
Kick sends follows and Kicks gifts to its official webhooks only, so those can be missing on the
websocket; subs, gifted subs, hosts and channel points rewards arrive.

Settings are saved under ``Kick/settings`` (tokens and the client secret encrypted).
"""

from __future__ import annotations

import base64
import copy
import hashlib
import json
import logging
import re
import secrets
import threading
import time
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Optional, Tuple
from urllib.parse import urlencode

from . import live_platforms as lp
from .chat_emotes import kick_parts, kick_text
from .coerce import count_or_zero, dataclass_from
from .events import Event
from .events import publish as publish_event
from .hub_safe_lock import HubSafeLock, HubSafeRLock
from .reconnect import Backoff, StopSignal, run_websocket
from .stored_state import StoredState

logger = logging.getLogger(__name__)

DB_PATH = "Kick/settings"
PLATFORM = "kick"
CHAT_FLAG = "EnableKickChat"
OAUTH_PORT = 9976
REDIRECT_URI = f"http://localhost:{OAUTH_PORT}/callback"
AUTHORIZE_URL = "https://id.kick.com/oauth/authorize"
TOKEN_URL = "https://id.kick.com/oauth/token"
API = "https://api.kick.com/public/v1"
SCOPES = "user:read channel:read chat:write"
REALTIME_NEGOTIATE = "https://web.kick.com/api/v1/realtime/connection"
FALLBACK_PUSHER = ("34bf7a0ff419a2a775b9", "us2")
PUSHER_URL = "wss://ws-{cluster}.pusher.com/app/{key}?protocol=7&client=js&version=8.4.0&flash=false"
CHANNEL_LOOKUP = "https://kick.com/api/v2/channels/{slug}"
BROWSER_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
                  "Chrome/131.0 Safari/537.36",
    "Accept": "application/json",
}
CHAT_LIMIT = 500  # characters in one message
_SECRETS = ("client_secret", "access_token", "refresh_token", "bot_access_token", "bot_refresh_token")


@dataclass
class KickSettings:
    enabled: bool = False
    channel_slug: str = ""
    client_id: str = ""
    client_secret: str = ""
    # Filled by sign-in and the channel lookup
    access_token: str = ""
    refresh_token: str = ""
    token_expires_at: float = 0.0
    account_name: str = ""
    broadcaster_user_id: str = ""
    chatroom_id: str = ""        # can be typed in when the automatic lookup is blocked
    channel_id: str = ""
    # Bot account
    bot_access_token: str = ""
    bot_refresh_token: str = ""
    bot_token_expires_at: float = 0.0
    bot_name: str = ""
    send_as_bot: bool = False
    alerts_enabled: bool = True
    chat_commands_enabled: bool = True     # Kick chat runs chatbot commands (as it always has)
    chatbot_events_enabled: bool = False   # Kick events fire the Kick chatbot events

    def can_read(self) -> bool:
        return bool(self.enabled and (self.chatroom_id or self.channel_slug))

    def signed_in(self) -> bool:
        return bool(self.access_token)


def settings_from_dict(raw: Any) -> KickSettings:
    return dataclass_from(KickSettings, raw)


# ---------------------------------------------------------------------- parsing


def _loads(value: Any) -> Dict[str, Any]:
    """Kick's ``data`` is a JSON string inside the frame's JSON."""
    if isinstance(value, dict):
        return value
    try:
        out = json.loads(value or "{}")
    except (TypeError, ValueError):
        return {}
    return out if isinstance(out, dict) else {}


def readable_text(text: Any) -> str:
    """Chat text as people read it: Kick writes an emote as ``[emote:37226:KEKW]``, this gives ``KEKW``."""
    return re.sub(r"\[emote:\d+:([^\]\s]+)\]", r"\1", kick_text(text))


def badges_text(identity: Dict[str, Any]) -> Tuple[str, int]:
    """Twitch-style badge text (``broadcaster/1,moderator/1,subscriber/6``) and sub months."""
    out: List[str] = []
    months = 0
    for badge in (identity or {}).get("badges") or []:
        if not isinstance(badge, dict):
            continue
        kind = str(badge.get("type") or "").lower()
        count = int(badge.get("count") or 1) if str(badge.get("count") or "").isdigit() else 1
        if kind in ("subscriber", "founder", "og"):
            months = max(months, count)
            out.append(f"subscriber/{count}")
        elif kind in ("broadcaster", "moderator", "vip", "verified", "staff"):
            out.append(f"{kind}/1")
        elif kind == "sub_gifter":
            out.append(f"sub-gifter/{count}")
    return ",".join(out), months


def _reply_to(metadata: Any) -> Dict[str, Any]:
    """Who and what a chat message answers, {} when it isn't a reply."""
    about = _loads(metadata)
    person, original = _loads(about.get("original_sender")), _loads(about.get("original_message"))
    if not person.get("username"):
        return {}
    return {"user_id": str(person.get("id") or ""), "username": str(person["username"]),
            "message_id": str(original.get("id") or ""), "message": readable_text(original.get("content"))}


def _gift_images(sender: Dict[str, Any], gift: Dict[str, Any]) -> Dict[str, Any]:
    """``images`` for a Kicks gift: the gift's own picture and the sender's, when Kick names them."""
    from .alert_images import KICK_GIFT_URL, first_url

    gift_id = str(gift.get("gift_id") or gift.get("id") or "")
    images = {
        "avatar": first_url(sender.get("profile_picture"), sender.get("profile_pic")),
        "gift": KICK_GIFT_URL.format(id=gift_id.replace("_", "-")) if re.fullmatch(r"[A-Za-z0-9_-]+", gift_id) else "",
    }
    images = {k: v for k, v in images.items() if v}
    return {"images": images} if images else {}


def parse_event(event: str, data: Any) -> Optional[Tuple[str, Dict[str, Any]]]:
    """(kind, fields) for the realtime events Mycelian uses, or None."""
    d = _loads(data)
    name = str(event or "").rsplit("\\", 1)[-1]
    if name == "ChatMessageEvent":
        sender = d.get("sender") or {}
        identity = sender.get("identity") or {}
        badges, months = badges_text(identity)
        return "chat", {
            "id": str(d.get("id") or ""), "message": readable_text(d.get("content")),
            "username": str(sender.get("username") or ""), "user_id": str(sender.get("id") or ""),
            "slug": str(sender.get("slug") or ""), "color": str(identity.get("color") or ""),
            "badges": badges, "sub_months": months, "message_type": str(d.get("type") or "message"),
            "emote_parts": kick_parts(d.get("content")), "raw": str(d.get("content") or ""),
            "reply": _reply_to(d.get("metadata")),
        }
    if name == "MessageDeletedEvent":
        message_id = str(_loads(d.get("message")).get("id") or "")
        return ("deleted", {"id": str(d.get("id") or ""), "message_id": message_id}) if message_id else None
    if name == "UserBannedEvent":
        # Kick calls a timeout a ban that isn't permanent. Its length is in minutes.
        user, by = _loads(d.get("user")), _loads(d.get("banned_by"))
        if not user.get("id"):
            return None
        return "banned", {"id": str(d.get("id") or ""), "user_id": str(user["id"]),
                          "username": str(user.get("username") or ""), "permanent": bool(d.get("permanent")),
                          "seconds": count_or_zero(d.get("duration")) * 60,
                          "moderator_id": str(by.get("id") or ""), "moderator": str(by.get("username") or "")}
    if name == "SubscriptionEvent":
        months = int(d.get("months") or 1) if str(d.get("months") or "").isdigit() else 1
        return "sub", {"username": str(d.get("username") or ""), "months": max(1, months)}
    if name == "GiftedSubscriptionsEvent":
        gifted = [str(u) for u in d.get("gifted_usernames") or [] if u]
        # A big gift arrives in parts. Each one repeats the total, so only the first is the gift;
        # the others only say who else got a sub.
        if count_or_zero(_loads(d.get("chunk_details")).get("chunk_index")) > 0:
            return ("gift_part", {"gifted": gifted}) if gifted else None
        return "gift", {"username": str(d.get("gifter_username") or "Anonymous"), "gifted": gifted,
                        "count": max(1, len(gifted), count_or_zero(d.get("gifted_total")))}
    if name == "StreamHostEvent":
        return "host", {"username": str(d.get("host_username") or ""),
                        "viewers": count_or_zero(d.get("number_viewers")), "message": str(d.get("optional_message") or "")}
    if name == "FollowersUpdated":
        if d.get("followed") is False or not d.get("username"):
            return None
        return "follow", {"username": str(d.get("username")), "followers": count_or_zero(d.get("followersCount"))}
    if name in ("KicksGifted", "KicksGiftedEvent"):
        sender = d.get("sender") or d.get("gifter") or {}
        gift = d.get("gift") or {}
        return "kicks", {"username": str(sender.get("username") or d.get("username") or ""),
                         "user_id": str(sender.get("id") or ""),
                         "amount": count_or_zero(gift.get("amount") or d.get("amount")),
                         "gift_name": str(gift.get("name") or ""), "message": str(d.get("message") or ""),
                         **_gift_images(sender, gift)}
    if name == "RewardRedeemedEvent":
        # Kick's own page gets the title, the viewer and their text. The cost, the status and an id
        # are in Kick's webhook for the same thing, so they are read when they are there.
        reward = _loads(d.get("reward"))
        title = str(d.get("reward_title") or reward.get("title") or "")
        if not title:
            return None
        return "reward", {
            "id": str(d.get("id") or d.get("redemption_id") or ""), "username": str(d.get("username") or ""),
            "user_id": str(d.get("user_id") or ""), "title": title, "user_input": readable_text(d.get("user_input")),
            "cost": count_or_zero(d.get("reward_cost") or d.get("cost") or reward.get("cost")),
            "status": str(d.get("status") or "").lower()}
    if name == "StreamerIsLive":
        return "online", _stream_info(d.get("livestream"))
    if name == "StopStreamBroadcast":
        return "offline", {}
    return None


def _stream_info(stream: Any) -> Dict[str, Any]:
    """Title, and Kick's id of the stream when it has one."""
    stream = _loads(stream)
    found = {"title": str(stream.get("session_title") or "")}
    return {**found, "stream_id": str(stream["id"])} if stream.get("id") else found


def realtime_key(answer: Any) -> Tuple[str, str]:
    """(key, cluster) from Kick's answer about its realtime connection, ("", "") without a Pusher one.

    Kick lists the connections it offers under ``data.connections``, each with its provider and
    credentials.
    """
    body = _loads(answer)
    nodes = [body, _loads(body.get("pusher"))]
    offered = _loads(body.get("data")).get("connections")
    for item in offered if isinstance(offered, list) else []:
        if isinstance(item, dict) and str(item.get("provider") or "").lower() == "pusher":
            nodes.append(_loads(item.get("credentials")))
    for node in nodes:
        if node.get("app_key"):
            return str(node["app_key"]), str(node.get("cluster") or "us2")
    return "", ""


def pkce_pair() -> Tuple[str, str]:
    verifier = base64.urlsafe_b64encode(secrets.token_bytes(48)).rstrip(b"=").decode()
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    return verifier, challenge


# ---------------------------------------------------------------------- service


class KickService(StoredState):
    stored_name = "Kick"
    stored_paths = (DB_PATH,)

    def __init__(self) -> None:
        self._lock = HubSafeRLock()
        # One token refresh at a time: Kick's refresh tokens work once.
        self._token_lock = HubSafeLock()
        self.settings = KickSettings()
        self.status = "off"            # off | connecting | connected | error
        self.detail = ""
        self.live = False
        self._ws: Any = None
        self._thread: Optional[threading.Thread] = None
        self._stop = StopSignal()
        self._backoff = Backoff(2.0, 60.0)
        self._seen: Dict[str, float] = {}  # chat ids (both chatroom channels repeat some messages)
        self._mirrored: Dict[str, Tuple[str, float]] = {}  # other events: the channel that brought them, and when
        # Text this app just posted (times sent). Kick echoes our own messages
        # back as chat; commands and connectors skip them so the app can't answer itself.
        self._sent: Dict[str, List[float]] = {}
        self._forget_stream()
        self.http = None                   # requests-like; set in tests

    # -- storage -------------------------------------------------------------------

    def load(self) -> KickSettings:
        self._read_stored()
        return self.settings

    def _apply_stored(self, raw: Any) -> None:
        from .encryption_utils import ensure_decrypted

        if not isinstance(raw, dict):
            return
        raw = dict(raw)
        for key in _SECRETS:
            if raw.get(key):
                try:
                    raw[key] = ensure_decrypted(raw[key])
                except Exception:
                    raw[key] = ""
        self.settings = settings_from_dict(raw)

    def _recovered(self) -> None:
        self.start()

    def save_settings(self, settings: KickSettings, restart: bool = True) -> bool:
        if not self._may_save():
            return False
        with self._lock:
            old = self.settings
            self.settings = new = settings_from_dict(asdict(settings))
            if old.channel_slug and new.channel_slug != old.channel_slug:
                # Another channel: the IDs found for the old one would go on reading its chat.
                new.channel_id = ""
                if new.chatroom_id == old.chatroom_id:
                    new.chatroom_id = ""
                self._forget_stream()
            self._loaded = True
        ok = self._persist()
        if restart and (old.enabled, old.channel_slug, old.chatroom_id) != (
                self.settings.enabled, self.settings.channel_slug, self.settings.chatroom_id):
            self.restart()
        return ok

    def _persist(self) -> bool:
        if not self._may_save():
            return False
        try:
            from . import database_manager
            from .encryption_utils import ensure_encrypted

            data = asdict(self.settings)
            for key in _SECRETS:
                if data.get(key):
                    data[key] = ensure_encrypted(data[key])
            return bool(database_manager.set_data(DB_PATH, data))
        except Exception:
            logger.warning("Couldn't save Kick settings", exc_info=True)
            return False

    def _http(self):
        if self.http is not None:
            return self.http
        import requests

        return requests

    def snapshot(self) -> Dict[str, Any]:
        s = self.settings
        return {"status": self.status, "detail": self.detail, "live": self.live, "account": s.account_name,
                "bot": s.bot_name, "chatroom_id": s.chatroom_id, "slug": s.channel_slug}

    # -- channel lookup -------------------------------------------------------------

    def resolve_channel(self) -> bool:
        """Fill chatroom / channel / broadcaster ids from the slug (kick.com's channel page data)."""
        s = self.settings
        slug = s.channel_slug.strip().lower().lstrip("@")
        if not slug:
            return bool(s.chatroom_id)
        try:
            resp = self._http().get(CHANNEL_LOOKUP.format(slug=slug), headers=BROWSER_HEADERS, timeout=15)
            if resp.status_code != 200:
                raise RuntimeError(f"HTTP {resp.status_code}")
            data = resp.json()
        except Exception as exc:
            logger.warning("Kick channel lookup for %s failed: %s", slug, exc)
            self.detail = ("Kick blocked the channel lookup. Type the chatroom ID in Settings → Kick, "
                           "or try again later.") if not s.chatroom_id else ""
            return bool(s.chatroom_id)
        with self._lock:
            s.chatroom_id = str((data.get("chatroom") or {}).get("id") or s.chatroom_id or "")
            s.channel_id = str(data.get("id") or s.channel_id or "")
            s.broadcaster_user_id = str(data.get("user_id") or s.broadcaster_user_id or "")
        self._persist()
        if "livestream" in data:
            self._note_running_stream(data["livestream"])
        return bool(s.chatroom_id)

    def _forget_stream(self) -> None:
        """Nothing is known about the channel's stream: at the start, and for another channel."""
        self.live = False
        self._looked = False  # a channel lookup said whether it is live
        self._announced = False  # the running stream's start went out as an event
        self._stream_ids: Dict[str, str] = {}  # the running stream's id, as the lookup and the websocket name it

    def _is_new_stream(self, source: str, stream_id: str) -> bool:
        """True when *source* ("lookup" or "realtime") tells of another stream than the running one."""
        known = self._stream_ids.get(source)
        return not self.live or bool(stream_id and known and stream_id != known)

    def _go_live(self, source: str, info: Dict[str, Any]) -> None:
        """Say once that a stream started, whichever of the two noticed it first."""
        stream_id = str(info.get("stream_id") or "")
        new = self._is_new_stream(source, stream_id)
        if new:
            self._stream_ids, self._announced = {}, False
        if stream_id:
            self._stream_ids[source] = stream_id
        self.live = True
        if self._announced:
            return
        self._announced = True
        self._publish("online", info)

    def _note_running_stream(self, stream: Any) -> None:
        """Kick only tells the moment a stream starts or ends, so what happened while we weren't
        connected is found here. A stream that already runs at the first look is no news."""
        from .stream_sessions import get_stream_sessions

        looked, self._looked = self._looked, True
        if not isinstance(stream, dict) or not stream.get("is_live"):
            if self.live:
                self.handle("offline", {})
            else:
                get_stream_sessions().platform_offline(PLATFORM)  # it ended while Mycelian was closed
            return
        started = 0.0
        text = str(stream.get("start_time") or stream.get("created_at") or "").strip().replace(" ", "T").replace("Z", "+00:00")
        try:
            when = datetime.fromisoformat(text)
            started = (when if when.tzinfo else when.replace(tzinfo=timezone.utc)).timestamp()
        except ValueError:
            pass
        get_stream_sessions().platform_live(PLATFORM, started)
        info = _stream_info(stream)
        if looked and self._is_new_stream("lookup", info.get("stream_id", "")):
            self._go_live("lookup", info)
            return
        self.live = True
        if info.get("stream_id"):
            self._stream_ids["lookup"] = info["stream_id"]

    def pusher_key(self) -> Tuple[str, str]:
        """The realtime key kick.com uses now (falls back to the last known one)."""
        try:
            resp = self._http().post(REALTIME_NEGOTIATE, json={
                "client": {"id": "mycelian", "type": "web"},
                "capabilities": {"accepted_providers": [{"provider": "pusher"}]}},
                headers=BROWSER_HEADERS, timeout=10)
            data = resp.json() if resp.status_code == 200 else {}
            key, cluster = realtime_key(data)
            if key:
                return key, cluster
        except Exception:
            logger.debug("Kick realtime key lookup failed", exc_info=True)
        return FALLBACK_PUSHER

    def channels(self) -> List[str]:
        s = self.settings
        out = []
        if s.chatroom_id:
            out += [f"chatrooms.{s.chatroom_id}.v2", f"chatroom_{s.chatroom_id}"]
        if s.channel_id:
            out += [f"channel.{s.channel_id}", f"channel_{s.channel_id}"]
        return out

    # -- realtime --------------------------------------------------------------------

    def start(self) -> None:
        self.load()
        if not self.settings.can_read():
            self.status = "off"
            return
        if self._thread is not None and self._thread.is_alive() and not self._stop.is_set():
            return
        # A new signal per worker: clearing a shared one could revive a worker still closing.
        self._stop = StopSignal()
        self._thread = threading.Thread(target=self._run, name="KickRealtime", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        ws = self._ws
        if ws is not None:
            try:
                ws.close()
            except Exception:
                pass
        self.status = "off"

    def restart(self) -> None:
        self.stop()
        if self._thread is not None:
            self._thread.join(timeout=3)
        self._thread = None
        self.start()

    def _run(self) -> None:
        import websocket

        stop = self._stop
        backoff = self._backoff = Backoff(2.0, 60.0)
        while not stop.is_set():
            self.status, self.detail = "connecting", "Connecting to Kick…"
            if not self.resolve_channel():
                if stop.is_set():
                    break
                self.status = "error"
                stop.wait(backoff.next())
                continue
            key, cluster = self.pusher_key()
            ws_app = None
            try:
                ws_app = self._ws = websocket.WebSocketApp(
                    PUSHER_URL.format(cluster=cluster, key=key),
                    header=[f"User-Agent: {BROWSER_HEADERS['User-Agent']}", "Origin: https://kick.com"],
                    on_message=lambda ws, msg: self.on_frame(msg, ws),
                )
                run_websocket(ws_app, stop, ping_interval=60, ping_timeout=20)
            except Exception as exc:
                logger.warning("Kick websocket failed: %s", exc)
            if self._ws is ws_app:
                self._ws = None
            if stop.is_set():
                break
            self.status = "connecting"
            self.detail = "Reconnecting to Kick…"
            stop.wait(backoff.next())
        if self._stop is stop:
            self.status = "off"

    def on_frame(self, raw: str, ws: Any = None) -> None:
        try:
            frame = json.loads(raw)
        except (TypeError, ValueError):
            return
        event = str(frame.get("event") or "")
        if event == "pusher:connection_established":
            for channel in self.channels():
                self._send(ws, {"event": "pusher:subscribe", "data": {"auth": "", "channel": channel}})
            self._backoff.connected()
            self.status, self.detail = "connected", f"Reading {self.settings.channel_slug or 'your channel'}'s chat"
            return
        if event == "pusher:ping":
            self._send(ws, {"event": "pusher:pong", "data": {}})
            return
        if event == "pusher:error":
            data = _loads(frame.get("data"))
            self.status, self.detail = "error", str(data.get("message") or "Kick refused the connection")
            return
        if event.startswith("pusher"):
            return
        parsed = parse_event(event, frame.get("data"))
        if parsed is None:
            return
        kind, info = parsed
        if kind == "chat":
            if frame.get("channel", "").startswith("chatroom_"):
                return  # the same messages as chatrooms.{id}.v2, with a different shape
            if not self._first_time(info["id"]):
                return
        elif self._is_mirror(event, frame):
            return
        try:
            self.handle(kind, info)
        except Exception:
            logger.error("Kick %s event failed", kind, exc_info=True)

    @staticmethod
    def _send(ws: Any, payload: Dict[str, Any]) -> None:
        if ws is None:
            return
        try:
            ws.send(json.dumps(payload))
        except Exception:
            logger.debug("Kick websocket send failed", exc_info=True)

    def _first_time(self, msg_id: str) -> bool:
        if not msg_id:
            return True
        now = time.time()
        if len(self._seen) > 500:
            self._seen = {k: t for k, t in self._seen.items() if now - t < 300}
        if msg_id in self._seen:
            return False
        self._seen[msg_id] = now
        return True

    _MIRROR_WINDOW_S = 10.0

    def _is_mirror(self, event: str, frame: Dict[str, Any]) -> bool:
        """True when another of our channels just brought this same event.

        Kick sends some events on more than one channel. The same event on the same channel is a
        real second one (two follows, two equal gifts).
        """
        now = time.time()
        channel = str(frame.get("channel") or "")
        key = event + json.dumps(_loads(frame.get("data")), sort_keys=True)
        self._mirrored = {k: v for k, v in self._mirrored.items() if now - v[1] < self._MIRROR_WINDOW_S}
        first = self._mirrored.setdefault(key, (channel, now))
        return first[0] != channel

    # -- events -> Mycelian ------------------------------------------------------------

    def handle(self, kind: str, info: Dict[str, Any]) -> None:
        if kind == "online":
            self._go_live("realtime", info)
            return
        if kind == "offline":
            self.live, self._announced, self._stream_ids = False, False, {}
        elif kind == "reward" and not self._first_time(f"reward:{info['id']}" if info.get("id") else ""):
            return  # the same redemption again, with another status
        self._publish(kind, info)

    def _publish(self, kind: str, info: Dict[str, Any]) -> None:
        ev = self.build_event(kind, info)
        if ev is not None:
            publish_event(ev)

    def build_event(self, kind: str, info: Dict[str, Any]) -> Optional[Event]:
        """One parsed realtime event as an :class:`Event` with every destination's payload."""
        from .chatbot_core import EventType

        s = self.settings
        alerts = s.alerts_enabled
        user = info.get("username") or "Someone"
        user_id = str(info.get("user_id") or "")
        payloads: Dict[str, Any] = {}
        chatbot_events: List[Tuple[Any, Dict[str, Any]]] = []
        ev = Event(PLATFORM, kind, username=user, user_id=user_id, payloads=payloads)

        def connector(event_type: str, fields: Dict[str, Any], **opts: Any) -> None:
            payloads["connector"] = dict(opts, events=[lp.connector_payload(event_type, fields, PLATFORM)])

        def stat(event_type: str, amount: float = 0, name: str = "", **more: Any) -> Any:
            return lp.stat_call(event_type, name or user, amount, platform=PLATFORM, user_id="" if name else user_id, **more)

        def alert(alert_type: str, **kw: Any) -> None:
            _, payloads["alert"] = lp.build_alert(PLATFORM, alert_type, user, alerts_on=alerts, **kw)

        if kind == "chat":
            parts, reply = info.get("emote_parts") or [], info.get("reply") or {}
            extra: Dict[str, Any] = {"emote_parts": parts} if parts else {}
            if reply:
                extra["reply"] = {  # the names Twitch's replies have
                    "parent_message_id": reply["message_id"], "parent_message_body": reply["message"],
                    "parent_user_name": reply["username"], "parent_user_login": reply["username"].lower(),
                    "thread_message_id": reply["message_id"]}
            msg = lp.chat_message(PLATFORM, msg_id=info["id"], username=user, user_id=info["user_id"],
                                  message=info["message"], color=info.get("color", ""), badges=info.get("badges", ""),
                                  **extra)
            text = info["message"].strip()
            ev.source_id, ev.message = info["id"], text
            payloads["gate"] = {"msg": msg, "mode": "check"}
            payloads["overlay_chat"] = {"msg": msg, "flag": CHAT_FLAG}
            # Statistics read Kick's own text: it says which words are emotes.
            payloads["stats"] = lp.chat_stat_calls(
                user, str(info.get("raw") or "").strip() or text, platform=PLATFORM, user_id=user_id,
                reply_to=(reply["user_id"], reply["username"]) if reply else None)
            own = self.is_own_echo(text)
            if not own:
                # Connectors still see messages the filters hide (with blocked: true), like Twitch.
                connector("kick_chat_message", {
                    "username": user, "user_id": info["user_id"], "message": text, "badges": info.get("badges", ""),
                    "is_command": text.startswith("!"),
                    # Original case, like Twitch chat (conditions choose case-sensitivity).
                    "command": text[1:].split()[0] if text.startswith("!") and len(text) > 1 else "",
                    "emotes": ",".join(p["text"] for p in parts if p.get("url")),
                    "message_id": info["id"]}, fire_when_blocked=True)
                chatbot_events.append((EventType.KICK_CHAT_MESSAGE, {
                    "username": user, "user_login": str(user).lower(), "user_id": info["user_id"],
                    "message": text, "badges": info.get("badges", ""), "message_id": info["id"]}))
                if s.chat_commands_enabled:
                    payloads["chat_command"] = {"msg": msg, "origin": PLATFORM, "lane": PLATFORM}
        elif kind in ("deleted", "banned"):
            # Overlays take the messages away, as they do for Twitch.
            ev.source_id, who = info["id"], {}
            if kind == "deleted":
                ev.username = ""  # Kick doesn't say whose message it was
                actions = {"delete": {"user_id": "", "user_name": "", "message_id": info["message_id"]}}
            else:
                ev.user_id = info["user_id"]
                viewer = {"user_id": info["user_id"], "user_name": info["username"], "reason": None}
                actions = ({"ban": dict(viewer, permanent=True)} if info["permanent"]
                           else {"timeout": dict(viewer, duration=info["seconds"])})
                who = {"moderator_id": info["moderator_id"], "moderator_name": info["moderator"]}
            payloads["socket"] = [("message_moderation", lp.moderation(PLATFORM, actions, **who))]
        elif kind == "sub":
            months = int(info.get("months") or 1)
            resub = months > 1
            alert("resub" if resub else "sub", months=months,
                  feed_label="Resub" if resub else "Sub", badge_type="resub" if resub else "sub",
                  feed_message=f"{user} subscribed on Kick" + (f" for {months} months!" if resub else "!"))
            payloads["stats"] = [stat("resub", months) if resub else stat("sub")]
            connector("kick_subscription", {"username": user, "user_id": user_id, "months": months})
            chatbot_events.append((EventType.KICK_SUBSCRIPTION, {"username": user, "months": months}))
        elif kind == "gift":
            count = int(info.get("count") or 1)
            gifted = info.get("gifted") or []
            recipients = ", ".join(gifted)
            alert("giftsub", amount=count, feed_label="Gift", badge_type="giftsub", gift_qty=count,
                  recipient=gifted[0] if count == len(gifted) == 1 else "", recipients=recipients,
                  feed_message=f"{user} gifted {count} sub{'s' if count != 1 else ''} on Kick!")
            payloads["stats"] = [stat("giftsub", count),
                                 *(stat("giftsub_received", 1, name) for name in gifted)]
            connector("kick_gift_subscription",
                      {"username": user, "user_id": user_id, "count": count, "recipients": recipients})
            chatbot_events.append((EventType.KICK_GIFT_SUBSCRIPTION,
                                   {"username": user, "count": count, "amount": count, "recipients": recipients}))
        elif kind == "gift_part":
            ev.username = ""  # the gift itself was handled with its first part
            payloads["stats"] = [stat("giftsub_received", 1, name) for name in info["gifted"]]
        elif kind == "host":
            viewers = int(info.get("viewers") or 0)
            alert("raid", amount=max(1, viewers), message=info.get("message", ""), feed_label="Raid",
                  badge_type="raid", raider_count=viewers,
                  feed_message=f"{user} hosted with {viewers} viewers on Kick!")
            payloads["stats"] = [stat("raid", viewers)]
            connector("kick_host", {"username": user, "viewers": viewers, "message": info.get("message", "")})
            chatbot_events.append((EventType.KICK_HOST,
                                   {"username": user, "viewers": viewers, "message": info.get("message", "")}))
        elif kind == "follow":
            alert("follow", feed_label="Follow", badge_type="follow", feed_message=f"{user} followed on Kick!")
            payloads["stats"] = [stat("follow")]
            connector("kick_follow", {"username": user})
            chatbot_events.append((EventType.KICK_FOLLOW, {"username": user}))
        elif kind == "kicks":
            amount = int(info.get("amount") or 0)
            ev.amount = float(amount)
            alert("bits", amount=max(1, amount), message=info.get("message", ""), feed_label="Kicks",
                  badge_type="bits", amt_cheered=amount, gift_name=info.get("gift_name", ""), feed_message=f"{user} sent {amount} Kicks!")
            if info.get("images") and payloads["alert"].get("instant"):
                payloads["alert"]["instant"]["images"] = info["images"]
            payloads["stats"] = [stat("kicks", amount)]
            fields_ = {"username": user, "user_id": user_id, "amount": amount, "gift_name": info.get("gift_name", ""),
                       "message": info.get("message", "")}
            connector("kick_kicks_gifted", fields_)
            chatbot_events.append((EventType.KICK_KICKS, dict(fields_)))
        elif kind == "reward":
            title, cost, typed = info["title"], int(info.get("cost") or 0), info.get("user_input") or ""
            ev.kind, ev.source_id = "points", info.get("id") or ""
            ev.amount, ev.message = float(cost), typed
            payloads["alert"] = lp.build_points_alert(PLATFORM, user, title=title, cost=cost, message=typed,
                                                      alerts_on=alerts)
            payloads["stats"] = [stat("point_redeem", cost, alert_name=title)]
            connector("kick_reward", {"username": user, "user_id": user_id, "reward_title": title, "user_input": typed,
                                      "cost": cost, "status": info.get("status") or ""})
            chatbot_events.append((EventType.KICK_REWARD, {
                "username": user, "user_login": str(user).lower(), "user_id": user_id, "reward_title": title,
                "reward_name": title, "amount": cost, "cost": cost, "message": typed, "user_input": typed}))
        elif kind in ("online", "offline"):
            ev.kind = "stream_online" if kind == "online" else "stream_offline"
            connector("kick_stream_online" if kind == "online" else "kick_stream_offline", dict(info))
        else:
            return None
        if chatbot_events and s.chatbot_events_enabled:
            payloads["chatbot_events"] = {"events": chatbot_events, "origin": PLATFORM, "lane": PLATFORM}
        return ev

    # -- OAuth --------------------------------------------------------------------------

    def authorize_url(self, challenge: str, state: str) -> str:
        return AUTHORIZE_URL + "?" + urlencode({
            "response_type": "code", "client_id": self.settings.client_id, "redirect_uri": REDIRECT_URI,
            "scope": SCOPES, "code_challenge": challenge, "code_challenge_method": "S256", "state": state})

    def connect(self, bot: bool = False, open_browser: Callable[[str], Any] = None, timeout: float = 300) -> Tuple[bool, str]:
        """Sign in through the browser (blocking). Returns (ok, message)."""
        s = self.load()
        if not s.client_id or not s.client_secret:
            return False, "Paste your Kick app's client ID and secret first, then Save."
        verifier, challenge = pkce_pair()
        state = secrets.token_urlsafe(16)
        server = lp.OAuthCallbackServer(OAUTH_PORT, "Kick")
        if not server.start():
            return False, f"Couldn't listen on port {OAUTH_PORT} for Kick's answer."
        try:
            url = self.authorize_url(challenge, state)
            if open_browser is None:
                import webbrowser

                open_browser = webbrowser.open
            open_browser(url)
            result = server.wait(timeout)
        finally:
            server.stop()
        if result.get("error"):
            return False, f"Kick said: {result['error']}"
        if result.get("state") != state:
            return False, "The answer from Kick didn't match this sign-in. Try again."
        ok, tokens = self._token_request({"grant_type": "authorization_code", "code": result.get("code", ""),
                                          "code_verifier": verifier, "redirect_uri": REDIRECT_URI})
        if not ok:
            return False, tokens.get("message", "Kick didn't accept the sign-in.")
        self._store_tokens(tokens, bot=bot)
        name = self._fetch_identity(bot=bot)
        if not bot:
            self.start()  # the sign-in may have filled in the channel name that was missing until now
        return True, f"Signed in to Kick as {name}" if name else "Signed in to Kick"

    def _token_request(self, form: Dict[str, str]) -> Tuple[bool, Dict[str, Any]]:
        s = self.settings
        body = dict(form, client_id=s.client_id, client_secret=s.client_secret)
        try:
            resp = self._http().post(TOKEN_URL, data=body, timeout=20,
                                     headers={"Content-Type": "application/x-www-form-urlencoded"})
            data = resp.json() if resp.content else {}
        except Exception as exc:
            return False, {"message": f"Couldn't reach Kick: {exc}"}
        if resp.status_code != 200 or not data.get("access_token"):
            return False, {"message": str(data.get("error_description") or data.get("message") or f"HTTP {resp.status_code}")}
        return True, data

    def _store_tokens(self, tokens: Dict[str, Any], bot: bool) -> None:
        prefix = "bot_" if bot else ""
        with self._lock:
            setattr(self.settings, prefix + "access_token", str(tokens.get("access_token") or ""))
            if tokens.get("refresh_token"):
                setattr(self.settings, prefix + "refresh_token", str(tokens["refresh_token"]))
            expires = float(tokens.get("expires_in") or 3600)
            setattr(self.settings, prefix + "token_expires_at", time.time() + expires - 60)
        self._persist()

    def _fetch_identity(self, bot: bool) -> str:
        token = self.settings.bot_access_token if bot else self.settings.access_token
        try:
            resp = self._http().get(f"{API}/users", headers={"Authorization": f"Bearer {token}"}, timeout=15)
            rows = (resp.json() or {}).get("data") or []
            name = str(rows[0].get("name") or "") if rows else ""
            if not bot:
                ch = self._http().get(f"{API}/channels", headers={"Authorization": f"Bearer {token}"}, timeout=15)
                crow = ((ch.json() or {}).get("data") or [{}])[0]
                with self._lock:
                    self.settings.broadcaster_user_id = str(crow.get("broadcaster_user_id") or
                                                            (rows[0].get("user_id") if rows else "") or "")
                    if crow.get("slug") and not self.settings.channel_slug:
                        self.settings.channel_slug = str(crow["slug"])
        except Exception:
            logger.debug("Kick identity lookup failed", exc_info=True)
            name = ""
        with self._lock:
            if bot:
                self.settings.bot_name = name
            else:
                self.settings.account_name = name
        self._persist()
        return name

    def fetch_avatar(self, username: str) -> str:
        """A viewer's profile picture link, or "". Blocking: two calls (name to id, id to picture)."""
        token = self._valid_token(False)
        slug = str(username or "").strip().lower().replace("_", "-")
        if not token or not re.fullmatch(r"[a-z0-9-]{1,40}", slug):
            return ""

        def rows(path: str, params: Dict[str, Any]) -> List[Dict[str, Any]]:
            resp = self._http().get(f"{API}/{path}", params=params, timeout=15,
                                    headers={"Authorization": f"Bearer {token}"})
            data = (resp.json() or {}).get("data") if resp.status_code == 200 else None
            return [r for r in data if isinstance(r, dict)] if isinstance(data, list) else []

        channel = next(iter(rows("channels", {"slug": slug})), {})
        user_id = channel.get("broadcaster_user_id")
        if not user_id:
            return ""
        user = next((r for r in rows("users", {"id": user_id}) if str(r.get("user_id")) == str(user_id)), {})
        return str(user.get("profile_picture") or "")

    def channel_state(self) -> Optional[Dict[str, Any]]:
        """Viewers, category and subscribers of the signed-in channel, None when Kick doesn't say. Blocking."""
        token = self._valid_token(False)
        if not token:
            return None
        try:
            resp = self._http().get(f"{API}/channels", headers={"Authorization": f"Bearer {token}"}, timeout=15)
            row = ((resp.json() or {}).get("data") or [None])[0] if resp.status_code == 200 else None
        except Exception as exc:
            logger.debug("Kick channel could not be read: %s", type(exc).__name__)
            return None
        if not isinstance(row, dict):
            return None
        # Never log or keep the row: it holds the stream key.
        stream, category = row.get("stream") or {}, row.get("category") or {}
        return {"live": bool(stream.get("is_live")), "viewers": int(stream.get("viewer_count") or 0),
                "category_id": str(category.get("id") or ""), "category": str(category.get("name") or ""),
                "title": str(row.get("stream_title") or ""),
                "subs": row.get("active_subscribers_count")}

    def disconnect_account(self, bot: bool = False) -> None:
        prefix = "bot_" if bot else ""
        with self._lock:
            for key in ("access_token", "refresh_token"):
                setattr(self.settings, prefix + key, "")
            setattr(self.settings, prefix + "token_expires_at", 0.0)
            setattr(self.settings, "bot_name" if bot else "account_name", "")
        self._persist()

    def _valid_token(self, bot: bool) -> str:
        prefix = "bot_" if bot else ""
        token = getattr(self.settings, prefix + "access_token")
        if not token:
            return ""
        if time.time() < float(getattr(self.settings, prefix + "token_expires_at") or 0):
            return token
        with self._token_lock:
            token = getattr(self.settings, prefix + "access_token")
            if time.time() < float(getattr(self.settings, prefix + "token_expires_at") or 0):
                return token  # another thread refreshed it while we waited
            refresh = getattr(self.settings, prefix + "refresh_token")
            if not refresh:
                return token
            ok, tokens = self._token_request({"grant_type": "refresh_token", "refresh_token": refresh})
            if not ok:
                logger.warning("Kick token refresh failed: %s", tokens.get("message"))
                return token
            self._store_tokens(tokens, bot=bot)
            return getattr(self.settings, prefix + "access_token")

    # -- chat out --------------------------------------------------------------------------

    _ECHO_WINDOW_S = 30.0

    @staticmethod
    def _echo_key(text: Any) -> str:
        return " ".join(readable_text(text).split())

    def _note_sent(self, text: str) -> None:
        now = time.time()
        with self._lock:
            fresh = {t: [at for at in times if now - at < self._ECHO_WINDOW_S] for t, times in self._sent.items()}
            self._sent = {t: times for t, times in fresh.items() if times}
            self._sent.setdefault(self._echo_key(text), []).append(now)

    def _forget_sent(self, text: str) -> None:
        with self._lock:
            times = self._sent.get(self._echo_key(text))
            if times:
                times.pop()

    def is_own_echo(self, text: str) -> bool:
        """True when *text* is a message this app posted in Kick chat moments ago (used once each)."""
        now = time.time()
        with self._lock:
            times = self._sent.get(self._echo_key(text)) or []
            while times:
                if now - times.pop(0) < self._ECHO_WINDOW_S:
                    return True
            return False

    def send_chat(self, message: str) -> bool:
        """Post in the streamer's Kick chat (as the bot account when it's set up and chosen).

        A long message goes out in parts. False when one of them wasn't sent; the rest is left out then.
        """
        from .chatbot_core import split_chat_message

        parts = split_chat_message(str(message or ""), CHAT_LIMIT)
        s = self.load()
        if not parts or not s.broadcaster_user_id:
            return False
        return all(self._send_part(part) for part in parts)

    @staticmethod
    def _was_posted(resp: Any) -> bool:
        """Kick can accept the request and still say that the message wasn't sent."""
        try:
            return _loads(_loads(resp.json()).get("data")).get("is_sent") is not False
        except Exception:
            return True

    def _send_part(self, text: str) -> bool:
        s = self.settings
        tries = []
        if s.send_as_bot and s.bot_access_token:
            tries.append(True)
        tries.append(False)
        for bot in tries:
            token = self._valid_token(bot)
            if not token:
                continue
            self._note_sent(text)  # before the request: the echo can arrive before its answer
            try:
                resp = self._http().post(f"{API}/chat", timeout=15, headers={"Authorization": f"Bearer {token}"},
                                         json={"type": "user", "content": text,
                                               "broadcaster_user_id": int(s.broadcaster_user_id)})
                if resp.status_code in (200, 201) and self._was_posted(resp):
                    return True
                self._forget_sent(text)
                logger.warning("Kick chat send failed (%s): %s", resp.status_code, getattr(resp, "text", "")[:200])
            except Exception as exc:
                logger.warning("Kick chat send failed: %s", exc)
        return False


_service: Optional[KickService] = None
_service_lock = HubSafeLock()


def get_kick_service() -> KickService:
    global _service
    with _service_lock:
        if _service is None:
            _service = KickService()
        return _service


def start_kick_service() -> None:
    get_kick_service().start()


def send_kick_chat_message(message: str) -> bool:
    return get_kick_service().send_chat(message)


def settings_copy() -> KickSettings:
    return copy.deepcopy(get_kick_service().load())
