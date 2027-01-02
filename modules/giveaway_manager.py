#!/usr/bin/env python3
# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""
Giveaway pool, configuration, and draw logic for the chatbot.

Viewers enter from Twitch, Kick and YouTube chat. The same ID on two platforms is two viewers
(``broadcast.viewer_key``), and the winners are announced in every chat that entries came from.
"""

from __future__ import annotations

import logging
import random
import re
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

from .broadcast import CHATS, chat_of, send_to_overlays, viewer_key
from .hub_safe_lock import HubSafeLock, HubSafeRLock

logger = logging.getLogger(__name__)


def format_winners_message(template: str, winners: List[str]) -> str:
    """The winner announcement: {winners}/{winner} become the names, {count} how many."""
    names = ", ".join(winners)
    return (template or "").replace("{winners}", names).replace("{winner}", names).replace("{count}", str(len(winners)))

DATA_PATH = "BotData/Giveaway"
PLATFORM_NAMES = {"twitch": "Twitch", "youtube": "YouTube", "kick": "Kick"}

DEFAULT_CONFIG: Dict[str, Any] = {
    "keyword": "",
    "no_duplicate_entries": True,
    "unique_winners_per_draw": True,
    "remove_winners_from_pool": True,
    "num_winners": 1,
    "exclude_mods": False,
    "exclude_vips": False,
    "blocked_usernames": [],
    "winning_message_template": "Congratulations {winners}!",
    "announce_winners_as_banner": False,
}


@dataclass
class GiveawayEntry:
    user_id: str  # unique over all platforms: the plain ID on Twitch, "kick:<id>" elsewhere
    display_name: str
    entered_at: float = field(default_factory=time.time)
    platform: str = "twitch"


_giveaway_manager: Optional["GiveawayManager"] = None
_giveaway_lock = HubSafeLock()


def get_giveaway_manager() -> "GiveawayManager":
    global _giveaway_manager
    with _giveaway_lock:
        if _giveaway_manager is None:
            _giveaway_manager = GiveawayManager()
            try:
                from .shutdown import register_shutdown_flush

                register_shutdown_flush("giveaway_config", _giveaway_manager.flush)
            except ImportError:
                pass
        return _giveaway_manager


class GiveawayManager:
    """Thread-safe giveaway state and operations."""

    def __init__(self):
        self._lock = HubSafeRLock()
        self._accepting_entries = False
        self._started_at = 0.0
        self._last_draw: Dict[str, Any] = {}
        self._pool: List[GiveawayEntry] = []
        self._chats: set = set()  # platforms someone entered from in this giveaway
        self._config: Dict[str, Any] = dict(DEFAULT_CONFIG)
        self._last_error: str = ""
        # Config writes run after the state lock is released so chat entries never
        # wait on the DB. The sequence keeps the newest snapshot last (TH-06).
        self._write_lock = HubSafeLock()
        self._save_seq = 0
        self._written_seq = 0
        # Config as loaded when the stored copy could not be read (a failed read
        # looks like no config). The path is re-read before it is written.
        self._failed_load_baseline: Optional[Dict[str, Any]] = None
        self._save_blocked = False
        self._load_config()

    def _load_config(self) -> None:
        try:
            from .database_manager import get_data_checked

            raw, ok = get_data_checked(DATA_PATH)
            if not ok:
                self._failed_load_baseline = dict(self._config)
                logger.warning(
                    "%s could not be read; it will be re-read before it is saved",
                    DATA_PATH,
                )
            if isinstance(raw, dict) and raw:
                merged = dict(DEFAULT_CONFIG)
                merged.update(raw)
                self._normalize_config_in_place(merged)
                self._config = merged
        except Exception as e:
            logger.warning("Giveaway config load failed: %s", e)
            self._config = dict(DEFAULT_CONFIG)

    def _normalize_config_in_place(self, cfg: Dict[str, Any]) -> None:
        cfg["keyword"] = str(cfg.get("keyword", "") or "").strip()
        cfg["no_duplicate_entries"] = bool(cfg.get("no_duplicate_entries", True))
        cfg["unique_winners_per_draw"] = bool(cfg.get("unique_winners_per_draw", True))
        cfg["remove_winners_from_pool"] = bool(cfg.get("remove_winners_from_pool", True))
        try:
            n = int(cfg.get("num_winners", 1))
        except (TypeError, ValueError):
            n = 1
        cfg["num_winners"] = max(1, min(100, n))
        cfg["exclude_mods"] = bool(cfg.get("exclude_mods", False))
        cfg["exclude_vips"] = bool(cfg.get("exclude_vips", False))
        blocked = cfg.get("blocked_usernames", [])
        if isinstance(blocked, str):
            blocked = [x.strip() for x in re.split(r"[\n,]+", blocked) if x.strip()]
        elif not isinstance(blocked, list):
            blocked = []
        cfg["blocked_usernames"] = [str(x).strip().lower() for x in blocked if str(x).strip()]
        cfg["winning_message_template"] = str(
            cfg.get("winning_message_template") or DEFAULT_CONFIG["winning_message_template"]
        )
        cfg["announce_winners_as_banner"] = bool(
            cfg.get("announce_winners_as_banner", False)
        )

    def _snapshot_config_locked(self) -> Tuple[int, Dict[str, Any]]:
        self._save_seq += 1
        return self._save_seq, dict(self._config)

    def _save_config(self, pending: Optional[Tuple[int, Dict[str, Any]]]) -> None:
        """Write a snapshot from ``_snapshot_config_locked``. Call without ``_lock``."""
        if pending is None:
            return
        if self._failed_load_baseline is not None:
            pending = self._recover_after_failed_load()
            if pending is None:
                self._save_blocked = True
                self._notify_save_problem(
                    "Giveaway changes not saved yet",
                    "Your giveaway settings are kept and saved once the database can be read.",
                    f"Not saving {DATA_PATH}: it could not be read",
                    critical=False,
                )
                return
        self._save_blocked = False
        seq, payload = pending
        with self._write_lock:
            if seq <= self._written_seq:
                return
            self._written_seq = seq
            self._write_config(payload)

    def _recover_after_failed_load(self) -> Optional[Tuple[int, Dict[str, Any]]]:
        """Re-read the stored config; keep fields changed in memory since the failed load.

        Returns a snapshot to write, or None while the path still cannot be read.
        """
        try:
            from .database_manager import get_data_checked

            raw, ok = get_data_checked(DATA_PATH)
        except Exception as e:
            logger.debug("Giveaway config re-read failed: %s", e)
            ok = False
        if not ok:
            logger.warning(
                "Not saving %s: it could not be read from the database", DATA_PATH
            )
            return None
        with self._lock:
            baseline = self._failed_load_baseline
            if baseline is None:
                return self._snapshot_config_locked()
            merged = dict(DEFAULT_CONFIG)
            if isinstance(raw, dict):
                merged.update(raw)
            for key, value in self._config.items():
                if baseline.get(key) != value:
                    merged[key] = value
            self._normalize_config_in_place(merged)
            self._config = merged
            if not self._config["keyword"]:
                self._accepting_entries = False
            self._failed_load_baseline = None
            logger.info("Re-read %s after a failed load; local changes kept", DATA_PATH)
            return self._snapshot_config_locked()

    def _write_config(self, payload: Dict[str, Any]) -> None:
        try:
            from .database_manager import last_write_problem, quiet_notifications, set_data

            # Reported here with giveaway context, not by the database layer.
            with quiet_notifications():
                ok = set_data(DATA_PATH, payload)
                problem = last_write_problem()
            if ok is False:
                logger.error("Giveaway config save failed: database write returned False")
                reason = ": ".join(str(p) for p in problem if p) if problem else ""
                self._notify_save_problem(
                    "Couldn't save giveaway settings",
                    "Your latest giveaway changes may be lost when Mycelian closes.",
                    f"Database write returned no success for {DATA_PATH}" + (f" ({reason})" if reason else ""),
                )
        except Exception as e:
            logger.error("Giveaway config save failed: %s", e)
            self._notify_save_problem(
                "Couldn't save giveaway settings",
                "Your latest giveaway changes may be lost when Mycelian closes.",
                f"{type(e).__name__}: {e}",
            )

    @staticmethod
    def _notify_save_problem(title: str, message: str, details: str, *, critical: bool = True) -> None:
        try:
            from .notification_engine import nav_chatbot, notify

            notify(
                message,
                type="error" if critical else "warning",
                source="chatbot",
                title=title,
                hint="Check Settings → Database, then change the setting again.",
                details=details,
                actions=nav_chatbot("Giveaways"),
                dedupe_key="giveaway:save_config" if critical else "giveaway:save_blocked",
                dedupe_cooldown_sec=120 if critical else 600,
            )
        except Exception:
            logger.debug("Could not show the giveaway save notification", exc_info=True)

    def flush(self) -> None:
        """Retry a config write that was held back because the load had failed."""
        if not self._save_blocked:
            return
        with self._lock:
            pending = self._snapshot_config_locked()
        self._save_config(pending)

    def get_config(self) -> Dict[str, Any]:
        with self._lock:
            return dict(self._config)

    def set_config_field(self, key: str, value: Any) -> None:
        with self._lock:
            if key not in DEFAULT_CONFIG:
                return
            self._config[key] = value
            self._normalize_config_in_place(self._config)
            if key == "keyword" and not self._config["keyword"]:
                self._accepting_entries = False
            pending = self._snapshot_config_locked()
        self._save_config(pending)

    def update_config(self, updates: Dict[str, Any]) -> None:
        with self._lock:
            for k, v in updates.items():
                if k in DEFAULT_CONFIG:
                    self._config[k] = v
            self._normalize_config_in_place(self._config)
            if not self._config["keyword"]:
                self._accepting_entries = False
            pending = self._snapshot_config_locked()
        self._save_config(pending)

    def is_giveaway_active(self) -> bool:
        with self._lock:
            return bool(self._accepting_entries and self._config.get("keyword", "").strip())

    def get_pool_size(self) -> int:
        with self._lock:
            return len(self._pool)

    def get_pool_entries(self) -> List[str]:
        """Return display names of all pool entries, newest first."""
        with self._lock:
            return [e.display_name for e in reversed(self._pool)]

    def get_pool_details(self) -> List[Dict[str, Any]]:
        """Entrants newest first: name, user id (unique over all platforms), platform and when they entered."""
        with self._lock:
            return [{"name": e.display_name, "user_id": e.user_id, "entered_at": e.entered_at,
                     "platform": e.platform} for e in reversed(self._pool)]

    def get_status(self) -> Dict[str, Any]:
        """Everything the Giveaways tab shows in one snapshot."""
        with self._lock:
            return {
                "accepting": bool(self._accepting_entries and self._config.get("keyword", "").strip()),
                "keyword": self._config.get("keyword", "") or "",
                "pool_size": len(self._pool),
                "started_at": self._started_at,
                "last_draw": dict(self._last_draw),
                "last_error": self._last_error,
            }

    def remove_entry(self, user_id: str, *, block: bool = False) -> bool:
        """Take one viewer out of the pool (optionally blocking them from entering again)."""
        with self._lock:
            entry = next((e for e in self._pool if e.user_id == user_id), None)
            if entry is None:
                return False
            self._pool = [e for e in self._pool if e.user_id != user_id]
            pending = None
            if block:
                blocked = list(self._config.get("blocked_usernames") or [])
                name = entry.display_name.lower().strip()
                if name and name not in blocked:
                    blocked.append(name)
                    self._config["blocked_usernames"] = blocked
                    self._normalize_config_in_place(self._config)
                    pending = self._snapshot_config_locked()
        if pending is not None:
            self._save_config(pending)
        self._emit_event("giveaway_sync", self.get_overlay_state())
        return True

    def announce_last_draw(self) -> Tuple[bool, str]:
        """Send the last draw's announcement again (chat and, if enabled, the banner)."""
        with self._lock:
            winners = list(self._last_draw.get("names") or self._last_draw.get("winners") or [])
            chats = list(self._last_draw.get("chats") or ["twitch"])
            template = self._config.get("winning_message_template") or ""
            banner = bool(self._config.get("announce_winners_as_banner"))
        if not winners:
            return False, "No winners to announce yet."
        text = format_winners_message(template, winners)
        failed, _error = self._announce(text, chats)
        if banner:
            try:
                from .chat_banner import emit_chat_banner

                emit_chat_banner(text, source="giveaway")
            except Exception as banner_err:
                logger.error("Giveaway winner banner failed: %s", banner_err, exc_info=True)
        if not failed:
            return True, "Announced again."
        if chats == ["twitch"]:
            return False, "Couldn't send the announcement (check the chatbot connection)."
        return False, f"Couldn't send the announcement in {self._chat_names(failed)} chat."

    @staticmethod
    def _chat_names(chats: List[str]) -> str:
        return " and ".join(PLATFORM_NAMES[c] for c in chats)

    @staticmethod
    def _announce(text: str, chats: List[str]) -> Tuple[List[str], str]:
        """Post the winners in each chat and wait for it. Returns (chats it failed in, the error)."""
        failed: List[str] = []
        error = ""
        for chat in chats:
            try:
                if chat == "twitch":
                    from .chatbot import send_chatbot_announcement

                    ok = send_chatbot_announcement(text, "primary")
                else:
                    from .chatbot import send_chatbot_response_now

                    ok = send_chatbot_response_now(text, [chat])
            except Exception as e:
                logger.error("Giveaway announcement error (%s): %s", chat, e, exc_info=True)
                ok, error = False, f"{type(e).__name__}: {e}"
            if not ok:
                failed.append(chat)
        return failed, error

    def get_overlay_state(self) -> Dict[str, Any]:
        """Snapshot for overlay reconnect (keyword, accepting, pool)."""
        with self._lock:
            return {
                "keyword": self._config.get("keyword", "") or "",
                "accepting": bool(
                    self._accepting_entries and self._config.get("keyword", "").strip()
                ),
                "pool_size": len(self._pool),
                "pool_entries": [e.display_name for e in reversed(self._pool)],
            }

    def get_overlay_snapshot(self) -> Dict[str, Any]:
        return self.get_overlay_state()

    def _emit_event(self, event: str, data: Dict[str, Any]) -> None:
        """Emit a Socket.IO event to the giveaway browser template."""
        send_to_overlays(event, data)
        self._emit_connector(event, data)

    @staticmethod
    def _emit_connector(event: str, data: Dict[str, Any]) -> None:
        """Fire the matching connector trigger (giveaway started / entry / closed / winner)."""
        if event == "giveaway_start":
            event_type, fields = "giveaway_started", {"keyword": data.get("keyword", "")}
        elif event == "giveaway_entry":
            event_type = "giveaway_entry"
            fields = {"username": data.get("username", ""), "entries": int(data.get("pool_size") or 0)}
        elif event == "giveaway_stop":
            event_type, fields = "giveaway_closed", {"entries": int(data.get("pool_size") or 0)}
        elif event == "giveaway_winner":
            winners = [str(w) for w in (data.get("winners") or [])]
            event_type = "giveaway_winner"
            fields = {"winner": winners[0] if winners else "", "winners": ", ".join(winners),
                      "winner_count": len(winners), "entries": int(data.get("pool_size") or 0)}
        else:
            return
        try:
            from .connector_integration import emit_event

            emit_event("giveaway", event_type, fields)
        except Exception as e:
            logger.debug("giveaway connector event %s: %s", event_type, e)

    def get_last_error(self) -> str:
        with self._lock:
            return self._last_error

    def set_last_error(self, msg: str) -> None:
        with self._lock:
            self._last_error = msg or ""

    def start_giveaway(self) -> Tuple[bool, str]:
        with self._lock:
            if not self._config.get("keyword", "").strip():
                return False, "Set an entry keyword before starting."
            self._accepting_entries = True
            if not self._pool:
                self._started_at = time.time()
                self._chats = set()
            keyword = self._config["keyword"]
        self._emit_event("giveaway_start", {"keyword": keyword})
        return True, ""

    def stop_accepting(self) -> None:
        with self._lock:
            self._accepting_entries = False
            pool_size = len(self._pool)
        self._emit_event("giveaway_stop", {"pool_size": pool_size})

    def clear_giveaway(self) -> None:
        with self._lock:
            self._pool.clear()
            self._chats = set()
            self._config["keyword"] = ""
            self._accepting_entries = False
            self._started_at = 0.0
            self._last_draw = {}
            self._normalize_config_in_place(self._config)
            pending = self._snapshot_config_locked()
        self._save_config(pending)
        self._emit_event("giveaway_clear", {})

    def _badges_str(self, msg_dict: Dict[str, Any]) -> str:
        b = msg_dict.get("badges")
        return b if isinstance(b, str) else ""

    def _is_blocked_user(self, username: str) -> bool:
        u = username.lower().strip()
        return u in set(self._config.get("blocked_usernames") or [])

    def try_register_entry(self, msg_dict: Dict[str, Any]) -> bool:
        """Add the sender when the message is the keyword. Twitch's own chat handler calls this, and
        ``events.sinks`` for Kick and YouTube. YouTube has no VIPs, so that rule never applies there.
        """
        with self._lock:
            if not self._accepting_entries:
                return False
            kw = self._config.get("keyword", "").strip()
            if not kw:
                return False

            message = (msg_dict.get("message") or "").strip()
            if message.lower() != kw.lower():
                return False

            username = msg_dict.get("username") or "Unknown"
            platform = chat_of(msg_dict)
            user_id = (str(msg_dict.get("userid") or msg_dict.get("user_id") or username) if platform == "twitch"
                       else viewer_key({**msg_dict, "username": username}))

            if self._is_blocked_user(username):
                return False

            badges = self._badges_str(msg_dict)
            if self._config.get("exclude_mods") and "moderator/" in badges:
                return False
            if self._config.get("exclude_vips") and "vip/" in badges:
                return False

            if self._config.get("no_duplicate_entries"):
                for e in self._pool:
                    if e.user_id == user_id:
                        return False

            self._pool.append(GiveawayEntry(user_id=user_id, display_name=username, platform=platform))
            self._chats.add(platform)
            pool_size = len(self._pool)
            pool_entries = [e.display_name for e in reversed(self._pool)]
            try:
                from .statistics_manager import get_statistics_manager
                from .viewer_directory import who

                get_statistics_manager().record_giveaway_entry(username, **who(msg_dict))
            except Exception as e:
                logger.debug("giveaway entry stat: %s", e)

        self._emit_event(
            "giveaway_entry",
            {
                "username": username,
                "pool_size": pool_size,
                "pool_entries": pool_entries,
            },
        )
        return True

    def draw_winners(self) -> Tuple[bool, str, List[str]]:
        """
        Pick up to num_winners, announce, update stats.
        Removes winners from pool when remove_winners_from_pool is enabled.
        Returns (success, message_for_ui, winner_display_names).
        """
        with self._lock:
            self._last_error = ""
            if not self._pool:
                self._last_error = "Pool is empty."
                return False, self._last_error, []

            num = int(self._config.get("num_winners", 1))
            unique_per_draw = bool(self._config.get("unique_winners_per_draw"))
            template = self._config.get("winning_message_template") or ""
            remove_from_pool = bool(self._config.get("remove_winners_from_pool", True))

            tickets = list(self._pool)
            picked: List[GiveawayEntry] = []

            if unique_per_draw:
                remaining = tickets[:]
                while len(picked) < num and remaining:
                    pick = random.choice(remaining)
                    picked.append(pick)
                    uid = pick.user_id
                    remaining = [t for t in remaining if t.user_id != uid]
            else:
                k = min(num, len(tickets))
                picked = random.sample(tickets, k=k)

            winners = [p.display_name for p in picked]
            if not winners:
                self._last_error = "No winners selected."
                return False, self._last_error, []

            if remove_from_pool:
                winner_id_set = {p.user_id for p in picked}
                self._pool = [e for e in self._pool if e.user_id not in winner_id_set]

            pool_size = len(self._pool)
            pool_entries = [e.display_name for e in reversed(self._pool)]

            chats = [c for c in CHATS if c in self._chats | {p.platform for p in picked}]
            # With entries from several chats, "Mika (Kick)" says which Mika won.
            names = [f"{p.display_name} ({PLATFORM_NAMES[p.platform]})" for p in picked] if len(chats) > 1 else winners
            text = format_winners_message(template, names)
            self._last_draw = {"winners": list(winners), "names": list(names), "chats": list(chats), "failed": [], "at": time.time(), "announced": True,
                               "banner": bool(self._config.get("announce_winners_as_banner"))}

        # The caller reports a failed announcement (one notification).
        failed, error = self._announce(text, chats)
        if failed:
            with self._lock:
                self._last_error = error or (
                    "Failed to send announcement (check chatbot connection)." if chats == ["twitch"]
                    else f"Failed to send the announcement in {self._chat_names(failed)} chat.")
                self._last_draw.update(announced=False, failed=failed)
            logger.warning("Giveaway announcement failed in %s; overlay winners still emitted", ", ".join(failed))

        if bool(self._config.get("announce_winners_as_banner")):
            try:
                from .chat_banner import emit_chat_banner

                emit_chat_banner(text, source="giveaway")
            except Exception as banner_err:
                logger.error(
                    "Giveaway winner banner failed: %s", banner_err, exc_info=True
                )

        try:
            from .statistics_manager import get_statistics_manager

            sm = get_statistics_manager()
            for p in picked:
                viewer_id = p.user_id.removeprefix(f"{p.platform}:")
                sm.record_giveaway_winner(
                    p.display_name, platform=p.platform,
                    user_id=viewer_id if viewer_id.lower() != p.display_name.lower() else "")
            sm.record_giveaway_round_complete()
        except Exception as e:
            logger.debug("giveaway draw stats: %s", e)

        self._emit_event(
            "giveaway_winner",
            {
                "winners": winners,
                "pool_size": pool_size,
                "pool_entries": pool_entries,
            },
        )
        if failed:
            # Callers check get_status()["last_draw"]["announced"] for this case.
            where = "" if chats == ["twitch"] else f" in {self._chat_names(failed)} chat"
            return True, f"Winners drawn, but the chat announcement didn't send{where}.", winners
        return True, f"Drew {len(winners)} winner(s).", winners

