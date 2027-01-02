# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""
Discord bot integration for Mycelian.

Uses discord.py with a user-provided bot token. Runs the gateway client on a
dedicated background thread so NiceGUI / gevent remain responsive.
"""

from __future__ import annotations

import asyncio
import logging
import re
import threading
import time
from typing import TYPE_CHECKING, Any, Dict, List, Optional
from urllib.parse import urlencode

from .dataobjects import DiscordData, state_manager
from .hub_safe_lock import HubSafeLock, HubSafeRLock

if TYPE_CHECKING:
    import discord

logger = logging.getLogger(__name__)

# View Channel + Send Messages + Embed Links + Read Message History
_BOT_INVITE_PERMISSIONS = 1024 | 2048 | 16384 | 65536

_READY_TIMEOUT_SEC = 45.0
DISCORD_MESSAGE_LIMIT = 2000  # what Discord takes in one message
_MESSAGE_MAX_PARTS = 5
_CUSTOM_EMOJI_RE = re.compile(r"<a?(:\w+:)\d+>")
# discord.py retries a dropped connection by itself; after this long, start a new one.
_RECONNECT_OVERDUE_SEC = 120.0


def _normalize_channel_targets(raw: Any) -> List[Dict[str, str]]:
    """Normalize channel target list to {guild_id, channel_id, ...} dicts."""
    out: List[Dict[str, str]] = []
    if not raw:
        return out
    if not isinstance(raw, (list, tuple)):
        return out
    for item in raw:
        if not isinstance(item, dict):
            continue
        guild_id = str(item.get("guild_id") or "").strip()
        channel_id = str(item.get("channel_id") or "").strip()
        if not guild_id or not channel_id:
            continue
        entry = {
            "guild_id": guild_id,
            "channel_id": channel_id,
        }
        for key in ("guild_name", "channel_name"):
            val = item.get(key)
            if val:
                entry[key] = str(val)
        out.append(entry)
    return out


RECAP_MIN_SECONDS = 5 * 60  # streams shorter than this get no recap
RECAP_TOKENS = ("{duration}", "{follows}", "{subs}", "{gift_subs}", "{bits}", "{raids}", "{donations}",
                "{chat}", "{chatters}", "{title}")


def duration_text(seconds: float) -> str:
    minutes = max(0, int(seconds // 60))
    hours, minutes = divmod(minutes, 60)
    if hours:
        return f"{hours} h {minutes} min"
    return f"{minutes} min"


def format_recap(template: str, stats: Dict[str, Any], *, duration_s: float, title: str = "") -> str:
    """The recap message: {duration} plus the stream's totals (see RECAP_TOKENS)."""
    def num(key: str) -> str:
        value = stats.get(key, 0) or 0
        try:
            value = float(value)
        except (TypeError, ValueError):
            return "0"
        return f"{int(value):,}" if value.is_integer() else f"{value:,.2f}"

    values = {
        "duration": duration_text(duration_s), "follows": num("follows"), "subs": num("subs"),
        "gift_subs": num("gift_subs"), "bits": num("bits"), "raids": num("raids"),
        "donations": num("donations"), "chat": num("chat"), "chatters": num("unique_users"), "title": title,
    }
    out = str(template or "")
    for key, value in values.items():
        out = out.replace("{" + key + "}", str(value))
    return out


def stream_stats(start: float, end: float) -> Dict[str, Any]:
    """Totals between two times, the same way the stream-health dock counts a session."""
    try:
        from .statistics_manager import get_statistics_manager
        from .stream_health import StreamHealth

        summary = get_statistics_manager().get_date_range_summary(start, end) or {}
        return StreamHealth.session_from_summary(summary)
    except Exception:
        logger.debug("Discord recap stats failed", exc_info=True)
        return {}


class GoLiveAnnouncer:
    """Session-scoped multi-platform go-live Discord announcement with dedupe."""

    def __init__(self) -> None:
        self._lock = HubSafeLock()
        self.twitch_live = False
        self.youtube_live = False
        self.announcement_sent = False
        self.live_since: Optional[float] = None
        self.last_title = ""

    def reset_session(self) -> None:
        with self._lock:
            self.twitch_live = False
            self.youtube_live = False
            self.announcement_sent = False
            self.live_since = None

    def on_platform_live(
        self,
        platform: str,
        *,
        title: str = "",
        url: str = "",
    ) -> bool:
        """Handle a platform going live. Returns True if a Discord message was sent."""
        platform = (platform or "").strip().lower()
        if platform not in ("twitch", "youtube"):
            return False
        self.note_live(title)

        need_helix = False
        with self._lock:
            if platform == "twitch":
                self.twitch_live = True
            else:
                need_helix = not self.twitch_live

        helix_live = _helix_twitch_is_live() if need_helix else False

        with self._lock:
            if platform == "youtube":
                if helix_live:
                    self.twitch_live = True
                self.youtube_live = True

            try:
                data = state_manager.get_discord_data()
            except Exception:
                logger.debug("go-live: could not load DiscordData", exc_info=True)
                return False

            if not getattr(data, "go_live_enabled", False):
                return False
            channels = _normalize_channel_targets(
                getattr(data, "go_live_channels", None)
            )
            if not channels:
                logger.debug("go-live: enabled but no channels configured")
                return False

            if self.announcement_sent:
                logger.info(
                    "Skipping Discord go-live announcement (%s) — already sent this session",
                    platform,
                )
                return False

            template = (
                getattr(data, "go_live_message", "") or "Stream is live on {platform}!"
            ).strip()
            message = _format_go_live_message(
                template, platform=platform, title=title, url=url
            )
            # Claim the slot before send to avoid double-send races
            self.announcement_sent = True

        ok = send_to_channels(message, channels)
        if not ok:
            with self._lock:
                # Allow a later platform event to retry if send failed entirely
                self.announcement_sent = False
            logger.warning("Discord go-live send failed for platform=%s", platform)
            _notify_go_live_failed(platform)
        else:
            logger.info("Discord go-live announcement sent for platform=%s", platform)
        return ok

    def on_platform_offline(self, platform: str) -> None:
        platform = (platform or "").strip().lower()
        started: Optional[float] = None
        with self._lock:
            if platform == "twitch":
                self.twitch_live = False
            elif platform == "youtube":
                self.youtube_live = False
            if not self.twitch_live and not self.youtube_live:
                self.announcement_sent = False
                started, self.live_since = self.live_since, None
                logger.debug("Discord go-live session reset (all platforms offline)")
        if started is not None:
            self.send_recap(started, time.time())

    def note_live(self, title: str = "") -> None:
        """Remember when this stream started (first platform live) for the recap."""
        with self._lock:
            if self.live_since is None:
                self.live_since = time.time()
                self.last_title = ""  # the one before belongs to an older stream
            if title:
                self.last_title = title

    def send_recap(self, started: float, ended: float) -> bool:
        """Post the end-of-stream recap (when turned on and the stream ran long enough)."""
        data = state_manager.get_discord_data()
        if not getattr(data, "recap_enabled", False):
            return False
        if ended - started < RECAP_MIN_SECONDS:
            logger.info("Discord recap skipped: the stream was shorter than %s minutes", RECAP_MIN_SECONDS // 60)
            return False
        return post_recap(started, ended, self.last_title)


def recap_channels() -> List[Dict[str, Any]]:
    """Where recaps go: the go-live channels."""
    return _normalize_channel_targets(getattr(state_manager.get_discord_data(), "go_live_channels", None))


def post_recap(started: float, ended: float, title: str = "") -> bool:
    """Post the recap of a stream to the go-live channels, whether or not automatic recaps are on."""
    channels = recap_channels()
    if not channels:
        return False
    message = format_recap(getattr(state_manager.get_discord_data(), "recap_message", "") or "", stream_stats(started, ended),
                           duration_s=ended - started, title=title)
    if not message.strip():
        return False
    ok = send_to_channels(message, channels)
    if not ok:
        logger.warning("Discord end-of-stream recap failed to send")
    return ok


def _format_go_live_message(
    template: str, *, platform: str, title: str = "", url: str = ""
) -> str:
    platform_label = "Twitch" if platform == "twitch" else "YouTube"
    if not url:
        if platform == "twitch":
            url = _twitch_stream_url()
        elif platform == "youtube":
            url = _youtube_live_url()
    if not title and platform == "youtube":
        try:
            yd = state_manager.get_youtube_data()
            title = getattr(yd, "latest_video_title", "") or ""
        except Exception:
            title = ""
    try:
        return template.format(
            platform=platform_label,
            title=title or "",
            url=url or "",
        )
    except Exception:
        return (
            f"{template} ({platform_label}"
            + (f": {url}" if url else "")
            + ")"
        ).strip()


def _twitch_stream_url() -> str:
    try:
        from . import twitch

        api = twitch.get_twitch_api()
        if api and api.user and getattr(api.user, "login", None):
            return f"https://twitch.tv/{api.user.login}"
    except Exception:
        pass
    try:
        settings = state_manager.get_app_settings()
        name = (getattr(settings, "streamer_name", "") or "").strip()
        if name:
            return f"https://twitch.tv/{name}"
    except Exception:
        pass
    return ""


def _youtube_live_url() -> str:
    try:
        yd = state_manager.get_youtube_data()
        channel_id = (getattr(yd, "oauth_channel_id", "") or "").strip()
        if channel_id:
            return f"https://www.youtube.com/channel/{channel_id}/live"
        title = (getattr(yd, "oauth_channel_title", "") or "").strip()
        if title:
            return "https://www.youtube.com/"
    except Exception:
        pass
    return ""


def _helix_twitch_is_live() -> bool:
    """Best-effort Helix check whether the authenticated Twitch user is live."""
    try:
        from . import twitch

        api = twitch.get_twitch_api()
        if not api or not getattr(api, "is_connected", False) or not api.user_id:
            return False

        # Prefer the Twitch client's own async bridge when available
        async def _fetch():
            url = "https://api.twitch.tv/helix/streams"
            data = await api.generic_api_call(
                url, "GET", params={"user_id": api.user_id}
            )
            items = (data or {}).get("data") or []
            return bool(items)

        if hasattr(api, "run_coroutine") and callable(api.run_coroutine):
            return bool(api.run_coroutine(_fetch(), timeout=8))

        # Fallback: schedule on a short-lived thread with its own loop
        result: Dict[str, Any] = {"live": False}

        def _worker():
            try:
                result["live"] = bool(asyncio.run(_fetch()))
            except Exception:
                result["live"] = False

        t = threading.Thread(target=_worker, daemon=True)
        t.start()
        t.join(timeout=8.0)
        return bool(result.get("live"))
    except Exception:
        logger.debug("Helix live probe failed", exc_info=True)
        return False


class DiscordService:
    """Manages the discord.py client lifecycle on a background thread."""

    def __init__(self) -> None:
        self._lock = HubSafeRLock()
        self._thread: Optional[threading.Thread] = None
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._client: Optional["discord.Client"] = None
        self._ready = threading.Event()
        self._stop_requested = False
        self._token: str = ""
        self._status: str = "Disconnected"
        self._reconnecting_since: Optional[float] = None
        # The user clicked Disconnect: stay off until they connect again or restart the app.
        self.user_disconnected = False
        self.go_live = GoLiveAnnouncer()
        # Why the last send_to_channels call failed, per channel (for notices).
        self.last_send_errors: List[str] = []

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def get_status(self) -> Dict[str, Any]:
        with self._lock:
            # A failed login/crash also sets ready (to unblock waiters) while _client is still set.
            connected = bool(
                self._client
                and self._ready.is_set()
                and not self._stop_requested
                and self._status not in ("Auth Failed", "Error", "Intents needed")
            )
            bot_name = ""
            bot_id = ""
            bot_avatar = ""
            app_id = ""
            if self._client and self._client.user:
                bot_name = str(self._client.user)
                bot_id = str(self._client.user.id)
                try:
                    # display_avatar falls back to Discord's default avatar when none is set.
                    bot_avatar = str(self._client.user.display_avatar.replace(size=128).url)
                except Exception:
                    bot_avatar = ""
            if self._client and getattr(self._client, "application_id", None):
                app_id = str(self._client.application_id)
            return {
                "status": self._status,
                "is_connected": connected,
                "bot_username": bot_name,
                "bot_user_id": bot_id,
                "bot_avatar_url": bot_avatar,
                "application_id": app_id,
                "invite_url": self.get_invite_url() if connected else "",
            }

    def is_connected(self) -> bool:
        return bool(self.get_status().get("is_connected"))

    def get_invite_url(self, permissions: int = _BOT_INVITE_PERMISSIONS) -> str:
        app_id = ""
        with self._lock:
            if self._client and getattr(self._client, "application_id", None):
                app_id = str(self._client.application_id)
        if not app_id:
            try:
                data = state_manager.get_discord_data()
                app_id = (getattr(data, "application_id", "") or "").strip()
            except Exception:
                app_id = ""
        if not app_id:
            return ""
        params = urlencode(
            {
                "client_id": app_id,
                "permissions": str(permissions),
                "scope": "bot",
            }
        )
        return f"https://discord.com/api/oauth2/authorize?{params}"

    def list_guilds(self) -> List[Dict[str, str]]:
        return self._run_coro(self._list_guilds_async(), default=[]) or []

    def list_text_channels(self, guild_id: str) -> List[Dict[str, str]]:
        return (
            self._run_coro(self._list_text_channels_async(guild_id), default=[]) or []
        )

    def send_to_channels(
        self, message: str, targets: List[Dict[str, Any]]
    ) -> bool:
        message = (message or "").strip()
        channels = _normalize_channel_targets(targets)
        if not message or not channels:
            return False
        if not self.is_connected():
            logger.warning("Discord send failed: bot not connected")
            self.last_send_errors = ["bot not connected"]
            return False
        result = self._run_coro(
            self._send_to_channels_async(message, channels),
            default=False,
            timeout=30.0,
        )
        return bool(result)

    def connect_with_token(self, token: str, *, wait_for_ready: bool = True) -> bool:
        token = (token or "").strip()
        if not token:
            self._set_status("Disconnected")
            return False

        with self._lock:
            same_token = self._token == token
            thread_alive = bool(self._thread and self._thread.is_alive())
            status = self._status
        if thread_alive and same_token and status in {"Connecting", "Connected", "Reconnecting"}:
            if not wait_for_ready:
                return True
            if self._ready.wait(timeout=_READY_TIMEOUT_SEC) and self.is_connected():
                return True

        self.disconnect(join_timeout=8.0)

        with self._lock:
            self._token = token
            self._stop_requested = False
            self._ready.clear()
            self._set_status("Connecting")

        self._thread = threading.Thread(
            target=self._thread_main,
            name="MycelianDiscordBot",
            daemon=True,
        )
        self._thread.start()

        if not wait_for_ready:
            return True

        if not self._ready.wait(timeout=_READY_TIMEOUT_SEC):
            logger.error("Discord bot failed to become ready within timeout")
            self.disconnect(join_timeout=5.0)
            self._set_status("Error")
            self._persist_status_fields()
            return False

        if not self.is_connected():
            status = self.get_status().get("status") or "Error"
            logger.error("Discord bot failed to connect (status=%s)", status)
            # After a failed login or crash the bot thread is already closing its client and
            # loop; let it finish so disconnect() doesn't queue a close on a loop about to stop.
            thread = self._thread
            if status in ("Auth Failed", "Error", "Intents needed") and thread is not None and thread is not threading.current_thread():
                thread.join(timeout=5.0)
            self.disconnect(join_timeout=5.0)
            self._set_status(status if status != "Disconnected" else "Error")
            self._persist_status_fields()
            return False

        self._persist_status_fields(token=token)
        return True

    def disconnect(self, join_timeout: float = 10.0) -> None:
        with self._lock:
            self._stop_requested = True
            loop = self._loop
            client = self._client

        if loop and client and loop.is_running():
            try:
                fut = asyncio.run_coroutine_threadsafe(client.close(), loop)
                fut.result(timeout=5.0)
            except Exception:
                logger.debug("Discord client close error", exc_info=True)
            try:
                loop.call_soon_threadsafe(loop.stop)
            except Exception:
                pass

        thread = self._thread
        if thread and thread.is_alive():
            thread.join(timeout=join_timeout)

        with self._lock:
            self._thread = None
            self._loop = None
            self._client = None
            self._ready.clear()
            self._set_status("Disconnected")
            session_token = (self._token or "").strip()

        try:
            data = state_manager.get_discord_data()
            stored = (getattr(data, "bot_token", "") or "").strip()
            # Shutdown/disconnect must not wipe a session token if state was cleared
            # by a blank password-field save race.
            if not stored and session_token:
                state_manager.update_discord_field("bot_token", session_token)
            state_manager.update_discord_field("connection_status", "Disconnected")
            state_manager.save_changes()
        except Exception:
            logger.debug("Could not persist Discord disconnect status", exc_info=True)

    def start_discord_service(self) -> None:
        """Deferred startup: reconnect if a bot token is stored."""
        try:
            if not state_manager._initialized:
                state_manager.initialize()
            data = state_manager.get_discord_data()
            token = (getattr(data, "bot_token", "") or "").strip()
            # Fallback: preload list may have omitted DiscordData; read DB directly.
            if not token:
                try:
                    from . import database_manager
                    from .encryption_utils import ensure_decrypted

                    raw = database_manager.get_data("DiscordData") or {}
                    raw_tok = str((raw or {}).get("bot_token") or "").strip()
                    if raw_tok:
                        token = ensure_decrypted(raw_tok).strip()
                        if token:
                            state_manager.update_discord_field("bot_token", token)
                            logger.info(
                                "Discord: seeded bot_token from DB fallback (len=%s)",
                                len(token),
                            )
                except Exception:
                    logger.debug(
                        "Discord: DB fallback token load failed", exc_info=True
                    )
            if not token:
                logger.warning("Discord: no bot token configured, skipping connect")
                return
            logger.info("Discord: connecting with stored bot token (len=%s)", len(token))
            ok = self.connect_with_token(token, wait_for_ready=False)
            if ok:
                # Seed YouTube live flag from current status for session accuracy
                try:
                    yd = state_manager.get_youtube_data()
                    if (getattr(yd, "live_chat_status", "") or "") == "Live" or getattr(yd, "live_broadcast_id", ""):
                        self.go_live.youtube_live = True
                except Exception:
                    pass
            else:
                logger.warning("Discord: auto-connect failed")
        except Exception as e:
            logger.error("Discord service start failed: %s", e, exc_info=True)

    def reconnect_overdue(self) -> bool:
        """True when discord.py has been retrying for a while.

        Its own delays grow to many minutes, so after a long outage the bot could stay away
        long after the internet is back."""
        since = self._reconnecting_since
        return (
            self._status == "Reconnecting"
            and since is not None
            and time.monotonic() - since >= _RECONNECT_OVERDUE_SEC
        )

    def needs_auto_reconnect(self) -> bool:
        """False while connected or connecting, and when only the user can fix or change it."""
        if self.user_disconnected or self._status in ("Auth Failed", "Intents needed"):
            return False
        if self.reconnect_overdue():
            return True
        if self._status in ("Connecting", "Connected", "Reconnecting"):
            return False
        return not self.is_connected()

    def attempt_auto_reconnect(self) -> bool:
        if self.reconnect_overdue():
            logger.info("Discord is still reconnecting; starting a new connection")
            self.disconnect(join_timeout=8.0)
        elif self.is_connected():
            return True
        try:
            data = state_manager.get_discord_data()
            token = (getattr(data, "bot_token", "") or "").strip()
            if not token or self.user_disconnected:
                return False
            return self.connect_with_token(token)
        except Exception:
            logger.debug("Discord auto-reconnect failed", exc_info=True)
            return False

    # ------------------------------------------------------------------
    # Internal
    # ------------------------------------------------------------------

    def _set_status(self, status: str) -> None:
        with self._lock:
            if status != "Reconnecting":
                self._reconnecting_since = None
            elif self._reconnecting_since is None:
                self._reconnecting_since = time.monotonic()
            self._status = status

    def _persist_status_fields(self, token: Optional[str] = None) -> None:
        try:
            if token is not None and str(token).strip():
                state_manager.update_discord_field("bot_token", str(token).strip())

            info = self.get_status()
            for field, value in (
                ("connection_status", info["status"]),
                ("bot_user_id", info.get("bot_user_id") or ""),
                ("bot_username", info.get("bot_username") or ""),
                ("application_id", info.get("application_id") or ""),
            ):
                state_manager.update_discord_field(field, value)

            if not state_manager.save_changes():
                logger.warning("Discord status persist: save_changes failed")
        except Exception:
            logger.warning("Failed to persist Discord status fields", exc_info=True)

    def _thread_main(self) -> None:
        import discord

        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        with self._lock:
            self._loop = loop

        data = state_manager.get_discord_data()
        intents = discord.Intents.default()
        # Privileged intents: they must also be switched on for the bot in the Discord
        # Developer Portal, or the login fails (handled below).
        if getattr(data, "listen_messages", False):
            intents.message_content = True
        if getattr(data, "listen_members", False):
            intents.members = True
        client = discord.Client(intents=intents)

        # The switches count as they are now, not as they were when the bot connected. Turning one
        # on still needs a reconnect, because Discord only sends what the login asked for.
        @client.event
        async def on_message(message):
            data = state_manager.get_discord_data()
            if not (intents.message_content and getattr(data, "listen_messages", False)):
                return
            fields = discord_message_fields(message, getattr(client.user, "id", None))
            if fields is not None:
                _emit_discord_event("discord_message", fields, data)

        @client.event
        async def on_member_join(member):
            data = state_manager.get_discord_data()
            if not (intents.members and getattr(data, "listen_members", False)):
                return
            guild = getattr(member, "guild", None)
            _emit_discord_event("discord_member_join", {
                "username": str(getattr(member, "name", "") or ""),
                "display_name": str(getattr(member, "display_name", "") or ""),
                "user_id": str(getattr(member, "id", "") or ""),
                "guild_id": str(getattr(guild, "id", "") or ""),
                "guild_name": str(getattr(guild, "name", "") or ""),
                "member_count": int(getattr(guild, "member_count", 0) or 0),
            }, data)

        @client.event
        async def on_ready():
            logger.info(
                "Discord bot ready as %s (%s)",
                client.user,
                getattr(client.user, "id", "?"),
            )
            with self._lock:
                self._client = client
                self._set_status("Connected")
            self._ready.set()
            self._persist_status_fields()

        @client.event
        async def on_disconnect():
            if not self._stop_requested:
                logger.warning("Discord gateway disconnected")
                self._set_status("Reconnecting")

        @client.event
        async def on_resumed():
            self._set_status("Connected")

        with self._lock:
            self._client = client
            token = self._token

        # Not in every discord.py build (or test stub); () matches nothing.
        intents_error = getattr(discord, "PrivilegedIntentsRequired", None) or ()
        try:
            loop.run_until_complete(client.start(token))
        except intents_error:
            logger.error("Discord login failed: privileged intents are not enabled for the bot")
            self._set_status("Intents needed")
            self._ready.set()
            self._persist_status_fields()
            _notify_intents_needed()
        except discord.LoginFailure:
            logger.error("Discord login failed: invalid bot token")
            self._set_status("Auth Failed")
            self._ready.set()  # unblock waiters
            self._persist_status_fields()
        except Exception as e:
            logger.error("Discord client crashed: %s", e, exc_info=True)
            self._set_status("Error")
            self._ready.set()
            self._persist_status_fields()
        finally:
            try:
                if not client.is_closed():
                    loop.run_until_complete(client.close())
            except Exception:
                pass
            try:
                pending = asyncio.all_tasks(loop)
                for task in pending:
                    task.cancel()
                if pending:
                    loop.run_until_complete(
                        asyncio.gather(*pending, return_exceptions=True)
                    )
            except Exception:
                pass
            loop.close()
            with self._lock:
                self._loop = None
                self._client = None
                if self._status not in ("Auth Failed", "Error", "Intents needed"):
                    self._set_status("Disconnected")
                self._ready.clear()

    def _run_coro(
        self,
        coro,
        *,
        default: Any = None,
        timeout: float = 15.0,
    ) -> Any:
        with self._lock:
            loop = self._loop
            ready = self._ready.is_set()
        if not loop or not ready or not loop.is_running():
            try:
                coro.close()
            except Exception:
                pass
            return default
        try:
            fut = asyncio.run_coroutine_threadsafe(coro, loop)
            return fut.result(timeout=timeout)
        except Exception:
            logger.debug("Discord coro failed", exc_info=True)
            return default

    async def _list_guilds_async(self) -> List[Dict[str, str]]:
        client = self._client
        if not client:
            return []
        return [
            {"id": str(g.id), "name": g.name}
            for g in sorted(client.guilds, key=lambda g: (g.name or "").lower())
        ]

    async def _list_text_channels_async(self, guild_id: str) -> List[Dict[str, str]]:
        client = self._client
        if not client:
            return []
        try:
            gid = int(guild_id)
        except (TypeError, ValueError):
            return []
        guild = client.get_guild(gid)
        if not guild:
            return []
        channels: List[Dict[str, str]] = []
        for ch in guild.text_channels:
            channels.append(
                {
                    "id": str(ch.id),
                    "name": ch.name,
                    "guild_id": str(guild.id),
                    "guild_name": guild.name,
                }
            )
        channels.sort(key=lambda c: (c.get("name") or "").lower())
        return channels

    async def _send_to_channels_async(
        self, message: str, channels: List[Dict[str, str]]
    ) -> bool:
        client = self._client
        self.last_send_errors = []
        if not client:
            self.last_send_errors.append("bot not connected")
            return False
        from .chatbot_core import split_chat_message

        parts = [message]
        if len(message) > DISCORD_MESSAGE_LIMIT:
            parts = split_chat_message(message, DISCORD_MESSAGE_LIMIT, _MESSAGE_MAX_PARTS)
        any_ok = False
        for target in channels:
            channel_id = target.get("channel_id") or ""
            try:
                cid = int(channel_id)
            except (TypeError, ValueError):
                logger.warning("Invalid Discord channel id: %s", channel_id)
                self.last_send_errors.append(f"{channel_id!r}: not a channel id")
                continue
            channel = client.get_channel(cid)
            if channel is None:
                try:
                    channel = await client.fetch_channel(cid)
                except Exception as e:
                    logger.warning(
                        "Could not fetch Discord channel %s: %s", channel_id, e
                    )
                    self.last_send_errors.append(f"{channel_id}: can't open channel ({type(e).__name__}: {e})")
                    continue
            try:
                if not hasattr(channel, "send"):
                    logger.warning("Discord target %s is not sendable", channel_id)
                    self.last_send_errors.append(f"{channel_id}: not a text channel")
                    continue
                for part in parts:
                    await channel.send(part)
                any_ok = True
            except Exception as e:
                logger.error(
                    "Failed to send Discord message to %s: %s",
                    channel_id,
                    e,
                    exc_info=True,
                )
                self.last_send_errors.append(f"{channel_id}: {type(e).__name__}: {e}")
        return any_ok


def _readable_text(message: Any, text: str) -> str:
    """*text* with names instead of ids: @Mika, #general, :pog:."""
    try:
        clean = message.clean_content
    except Exception:
        clean = None
    return _CUSTOM_EMOJI_RE.sub(r"\1", clean if isinstance(clean, str) else text)


def discord_message_fields(message: Any, own_id: Any = None) -> Optional[Dict[str, Any]]:
    """Connector fields for a Discord message, or None for bots (and this bot), DMs and the
    lines Discord writes itself ("Mika joined the server", pins, boosts)."""
    author = getattr(message, "author", None)
    if author is None or getattr(author, "bot", False) or (own_id is not None and getattr(author, "id", None) == own_id):
        return None
    guild = getattr(message, "guild", None)
    is_system = getattr(message, "is_system", None)
    if guild is None or (callable(is_system) and is_system()):
        return None
    channel = getattr(message, "channel", None)
    text = str(getattr(message, "content", "") or "")
    is_command = text.startswith("!")
    return {
        "username": str(getattr(author, "name", "") or ""),
        "display_name": str(getattr(author, "display_name", "") or ""),
        "user_id": str(getattr(author, "id", "") or ""),
        "message": text,
        "message_clean": _readable_text(message, text),
        "attachment_urls": ", ".join(
            str(a.url) for a in getattr(message, "attachments", None) or () if getattr(a, "url", "")),
        "is_command": is_command,
        # Original case, like Twitch chat (conditions choose case-sensitivity).
        "command": text[1:].split()[0] if is_command and len(text) > 1 else "",
        "channel_id": str(getattr(channel, "id", "") or ""),
        "channel_name": str(getattr(channel, "name", "") or ""),
        "guild_id": str(getattr(guild, "id", "") or ""),
        "guild_name": str(getattr(guild, "name", "") or ""),
        "message_id": str(getattr(message, "id", "") or ""),
    }


def build_discord_event(event_type: str, fields: Dict[str, Any], chatbot_events: bool = False):
    """A Discord message / member join as an event-bus :class:`~modules.events.Event`.

    Connectors always get it; with *chatbot_events* the Discord chatbot events fire too, on
    their own lane (a reply goes back through this bot's loop, so it must not run on it),
    and replies also go to the channel the message came from.
    """
    from .events import Event
    from .events.sinks import connector_event

    kind = "message" if event_type == "discord_message" else "member_join"
    payloads: Dict[str, Any] = {"connector": {"events": [connector_event("discord", event_type, fields)]}}
    if chatbot_events:
        from .chatbot_core import EventType

        etype = EventType.DISCORD_MESSAGE if kind == "message" else EventType.DISCORD_MEMBER_JOIN
        chatbot: Dict[str, Any] = {"events": [(etype, dict(fields))], "origin": "discord", "lane": "discord"}
        if kind == "message" and fields.get("channel_id"):
            chatbot["origin_channels"] = [{
                "guild_id": fields.get("guild_id", ""), "channel_id": fields.get("channel_id", ""),
                "guild_name": fields.get("guild_name", ""), "channel_name": fields.get("channel_name", ""),
            }]
        payloads["chatbot_events"] = chatbot
    return Event(
        "discord",
        kind,
        # Message ids are unique; a member may leave and join again, so joins are never deduped.
        source_id=str(fields.get("message_id") or "") if kind == "message" else "",
        username=str(fields.get("username") or ""),
        user_id=str(fields.get("user_id") or ""),
        message=str(fields.get("message") or ""),
        raw_type=event_type,
        payloads=payloads,
    )


def _emit_discord_event(event_type: str, fields: Dict[str, Any], data: Any = None) -> None:
    try:
        from .events import publish

        if data is None:
            data = state_manager.get_discord_data()
        publish(build_discord_event(event_type, fields, bool(getattr(data, "chatbot_events_enabled", False))))
    except Exception:
        logger.debug("Discord event %s skipped", event_type, exc_info=True)


def _notify_intents_needed() -> None:
    try:
        from .notification_engine import notify

        notify(
            "Mycelian asked Discord for chat messages or member joins, but the bot isn't allowed them yet.",
            type="error", source="discord", title="Discord needs a permission switched on",
            hint="In the Discord Developer Portal open your app → Bot, turn on Message Content Intent "
                 "and/or Server Members Intent, save, then Reconnect in Settings → Discord. Or turn off "
                 "the Discord triggers there.",
        )
    except Exception:
        logger.debug("intents notify failed", exc_info=True)


def _notify_go_live_failed(platform: str) -> None:
    """The go-live announcement didn't reach any Discord channel."""
    errors = list(getattr(discord_service, "last_send_errors", None) or [])
    not_connected = errors == ["bot not connected"]
    if not_connected:
        hint = ("The Discord bot isn't connected. Check the bot token in Settings → Discord; "
                "Mycelian tries again on the next go-live event.")
    else:
        hint = ("Check that the bot is still in your server and has Send Messages permission in "
                "the go-live channels (Settings → Discord).")
    try:
        from .notification_engine import nav_actions_settings, notify

        name = {"twitch": "Twitch", "youtube": "YouTube"}.get(str(platform).lower(), str(platform))
        notify(
            f"Your {name} go-live announcement wasn't posted to Discord.",
            type="warning",
            source="discord",
            title="Discord go-live announcement failed",
            hint=hint,
            details="\n".join(errors) or None,
            dedupe_key="discord:golive_failed",
            dedupe_cooldown_sec=1800.0,
            actions=nav_actions_settings("Discord"),
        )
    except Exception:
        logger.debug("Discord go-live notice failed", exc_info=True)


# Module singleton + thin wrappers -------------------------------------------------

discord_service = DiscordService()


def start_discord_service() -> None:
    discord_service.start_discord_service()


def get_discord_status() -> Dict[str, Any]:
    return discord_service.get_status()


def connect_with_token(token: str, *, wait_for_ready: bool = True) -> bool:
    discord_service.user_disconnected = False
    return discord_service.connect_with_token(token, wait_for_ready=wait_for_ready)


def disconnect() -> None:
    """Disconnect because the user (or shutdown) asked: no automatic reconnect."""
    discord_service.user_disconnected = True
    discord_service.disconnect()


def list_guilds() -> List[Dict[str, str]]:
    return discord_service.list_guilds()


def list_text_channels(guild_id: str) -> List[Dict[str, str]]:
    return discord_service.list_text_channels(guild_id)


def send_to_channels(message: str, targets: List[Dict[str, Any]]) -> bool:
    return discord_service.send_to_channels(message, targets)


def get_invite_url() -> str:
    return discord_service.get_invite_url()


def discord_configured_for_monitor() -> bool:
    try:
        data = state_manager.get_discord_data()
        return bool((getattr(data, "bot_token", "") or "").strip())
    except Exception:
        return False


def attempt_auto_reconnect() -> bool:
    return discord_service.attempt_auto_reconnect()


def notify_platform_live(
    platform: str, *, title: str = "", url: str = ""
) -> bool:
    return discord_service.go_live.on_platform_live(
        platform, title=title, url=url
    )


def notify_platform_offline(platform: str) -> None:
    discord_service.go_live.on_platform_offline(platform)
