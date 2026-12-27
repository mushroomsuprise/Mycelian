# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""RetroAchievements Web API client and its saved settings.

Reads one player's games, unlocks and profile with that player's own web API key
(retroachievements.org → Settings → Keys). The key travels in the query string, so error
messages never quote a URL. RetroAchievements is run by volunteers and publishes no request
limits: requests are spaced out, and a 429 pauses everything for a while.

Settings live in the database at ``RetroAchievements/settings``; the key is encrypted.
"""

from __future__ import annotations

import logging
import time
from dataclasses import asdict, dataclass, fields
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

import requests

from . import api_usage
from .hub_safe_lock import HubSafeLock, HubSafeRLock

logger = logging.getLogger(__name__)

DB_PATH = "RetroAchievements/settings"
API_BASE_URL = "https://retroachievements.org/API"
MEDIA_BASE_URL = "https://media.retroachievements.org"
SITE_URL = "https://retroachievements.org"
REQUEST_TIMEOUT = (5, 20)  # connect, read (seconds)
REQUEST_GAP_S = 1.0  # between two requests, whoever sends them
PAGE = 500
MAX_PAGES = 20
# The site's stand-ins for a missing icon, screenshot or box art.
_NO_IMAGE = ("/Images/000001.png", "/Images/000002.png")

rate_limit = api_usage.Backoff(base=60.0, cap=900.0)


class RetroAPIError(Exception):
    """A request failed. ``status`` is the HTTP status (None for network errors)."""

    def __init__(self, message: str, status: Optional[int] = None):
        super().__init__(message)
        self.status = status


class RetroKeyError(RetroAPIError):
    """RetroAchievements refused the web API key."""


class RetroUserError(RetroAPIError):
    """No player with that name."""


class RetroRateLimited(RetroAPIError):
    """Too many requests (or still waiting one out); nothing was sent."""


@dataclass
class RetroSettings:
    enabled: bool = False
    username: str = ""
    api_key: str = ""
    hardcore_only: bool = False

    def ready(self) -> bool:
        return bool(self.enabled and self.username.strip() and self.api_key.strip())


_settings: Optional[RetroSettings] = None
_settings_lock = HubSafeRLock()


def load_settings() -> RetroSettings:
    global _settings
    with _settings_lock:
        if _settings is not None:
            return _settings
        settings = RetroSettings()
        try:
            from . import database_manager
            from .encryption_utils import ensure_decrypted

            data, found = database_manager.get_data_checked(DB_PATH)
            if found and isinstance(data, dict):
                known = {f.name for f in fields(RetroSettings)}
                settings = RetroSettings(**{k: v for k, v in data.items() if k in known})
                if settings.api_key:
                    try:
                        settings.api_key = ensure_decrypted(settings.api_key) or ""
                    except Exception:
                        settings.api_key = ""
        except Exception:
            logger.debug("RetroAchievements settings load failed", exc_info=True)
            return settings  # not remembered: the database may not be open yet
        _settings = settings
        return settings


def save_settings(settings: RetroSettings) -> bool:
    global _settings
    settings.username, settings.api_key = settings.username.strip(), settings.api_key.strip()
    data = asdict(settings)
    try:
        from . import database_manager
        from .encryption_utils import ensure_encrypted

        if data["api_key"]:
            data["api_key"] = ensure_encrypted(data["api_key"])
        ok = bool(database_manager.set_data(DB_PATH, data))
    except Exception:
        logger.warning("Couldn't save the RetroAchievements settings", exc_info=True)
        ok = False
    if ok:
        with _settings_lock:
            _settings = settings
    return ok


def media_url(path: Any) -> str:
    """The address of an icon, box art or badge the API gave as a path ("" for none)."""
    path = str(path or "").strip()
    if not path or path in _NO_IMAGE:
        return ""
    if path.startswith("https://"):
        return path
    return MEDIA_BASE_URL + "/" + path.lstrip("/") if not path.startswith("http") else ""


def badge_url(name: Any, locked: bool = False) -> str:
    name = str(name or "").strip()
    return f"{MEDIA_BASE_URL}/Badge/{name}{'_lock' if locked else ''}.png" if name else ""


def parse_time(value: Any) -> float:
    """Seconds since 1970 for "2023-05-23 22:32:24" (UTC) or an ISO time; 0 when there's none."""
    text = str(value or "").strip()
    if not text:
        return 0.0
    try:
        when = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return 0.0
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    return max(0.0, when.timestamp())


def _int(value: Any) -> int:
    try:
        return int(float(value or 0))
    except (TypeError, ValueError):
        return 0


class RetroClient:
    def __init__(self, username: str, api_key: str, *, hardcore_only: bool = False):
        self.username = username.strip()
        self.api_key = api_key.strip()
        self.hardcore_only = hardcore_only
        self._session = requests.Session()
        self._session.headers.update({"Accept": "application/json", "User-Agent": "Mycelian"})
        self._lock = HubSafeLock()
        self._last_request = 0.0
        self._reported: set = set()

    @property
    def account(self) -> str:
        """Whose unlocks these are. Counting hardcore only gives other totals, so it's another account."""
        return self.username.casefold() + ("|hardcore" if self.hardcore_only else "")

    def _get(self, name: str, **params: Any) -> Any:
        if rate_limit.active():
            raise RetroRateLimited(f"RetroAchievements asked for a break: {rate_limit.remaining():.0f} s left", 429)
        with self._lock:
            wait = REQUEST_GAP_S - (time.monotonic() - self._last_request)
            if wait > 0:
                time.sleep(min(wait, REQUEST_GAP_S))
            self._last_request = time.monotonic()
        try:
            r = self._session.get(f"{API_BASE_URL}/API_{name}.php", params={**params, "y": self.api_key}, timeout=REQUEST_TIMEOUT)
        except requests.RequestException as e:
            api_usage.record("RetroAchievements", name, None)
            # The exception's own text quotes the URL, and with it the key.
            raise RetroAPIError(f"Couldn't reach RetroAchievements ({type(e).__name__})") from None
        api_usage.record("RetroAchievements", name, r.status_code)
        if r.status_code in (401, 403):
            raise RetroKeyError("RetroAchievements refused the web API key", r.status_code)
        if r.status_code == 404:
            raise RetroUserError("RetroAchievements doesn't know that player or game", 404)
        if r.status_code == 429:
            rate_limit.hit(r.headers.get("Retry-After"))
            raise RetroRateLimited("RetroAchievements asked for a break", 429)
        if r.status_code >= 400:
            raise RetroAPIError(f"RetroAchievements answered with an error ({r.status_code})", r.status_code)
        rate_limit.ok()
        try:
            return r.json()
        except ValueError:
            raise RetroAPIError("RetroAchievements sent something that isn't JSON", r.status_code) from None

    # -- profile ------------------------------------------------------------------------

    def profile(self) -> Dict[str, Any]:
        raw = self._get("GetUserProfile", u=self.username)
        if not isinstance(raw, dict) or not raw.get("User"):
            raise RetroUserError(f"There is no RetroAchievements player called {self.username}", 404)
        return {
            "user": str(raw["User"]),
            "avatar": media_url(raw.get("UserPic")),
            "points": _int(raw.get("TotalPoints")),
            "softcore_points": _int(raw.get("TotalSoftcorePoints")),
            "doing": str(raw.get("RichPresenceMsg") or "").strip(),
            "last_game_id": str(raw.get("LastGameID") or ""),
        }

    # -- library ------------------------------------------------------------------------

    def played_games(self) -> List[Dict[str, Any]]:
        """Every game with an unlock, plus the last 50 played: ``id``, ``title``, ``console``, ``icon``,
        ``box_art``, ``total``, ``earned`` and ``last_played``."""
        games: Dict[str, Dict[str, Any]] = {}
        earned_key = "NumAwardedHardcore" if self.hardcore_only else "NumAwarded"
        offset = 0
        for _ in range(MAX_PAGES):
            raw = self._get("GetUserCompletionProgress", u=self.username, c=PAGE, o=offset)
            rows = raw.get("Results") if isinstance(raw, dict) else None
            for row in rows or []:
                gid = str(row.get("GameID") or "")
                if gid:
                    games[gid] = {
                        "id": gid, "title": str(row.get("Title") or ""), "console": str(row.get("ConsoleName") or ""),
                        "icon": media_url(row.get("ImageIcon")), "box_art": "", "total": _int(row.get("MaxPossible")),
                        "earned": _int(row.get(earned_key)), "last_played": parse_time(row.get("MostRecentAwardedDate")),
                    }
            offset += len(rows or [])
            if not rows or offset >= _int(raw.get("Total")):
                break
        recent = self._get("GetUserRecentlyPlayedGames", u=self.username, c=50)
        for row in recent if isinstance(recent, list) else []:
            gid = str(row.get("GameID") or "")
            if not gid:
                continue
            game = games.setdefault(gid, {
                "id": gid, "title": str(row.get("Title") or ""), "console": str(row.get("ConsoleName") or ""),
                "icon": media_url(row.get("ImageIcon")), "box_art": "",
                "total": _int(row.get("AchievementsTotal") or row.get("NumPossibleAchievements")),
                "earned": _int(row.get("NumAchievedHardcore" if self.hardcore_only else "NumAchieved")), "last_played": 0.0,
            })
            game["last_played"] = max(game["last_played"], parse_time(row.get("LastPlayed")))
            game["box_art"] = media_url(row.get("ImageBoxArt"))
        return list(games.values())

    def new_unlock_games(self, minutes: int) -> List[str]:
        """Games with an unlock in the last ``minutes`` that this client hasn't reported yet, oldest first."""
        raw = self._get("GetUserRecentAchievements", u=self.username, m=int(minutes))
        seen = set()
        out: List[str] = []
        for row in reversed(raw if isinstance(raw, list) else []):
            gid = str(row.get("GameID") or "")
            hardcore = bool(_int(row.get("HardcoreMode")))
            if not gid or (self.hardcore_only and not hardcore):
                continue
            unlock = (gid, str(row.get("AchievementID") or ""), str(row.get("Date") or ""), hardcore)
            seen.add(unlock)
            if unlock not in self._reported and gid not in out:
                out.append(gid)
        self._reported = seen  # older ones have left the window
        return out

    def report_again(self, game_id: Any) -> None:
        """The game couldn't be read: its new unlocks come back at the next check."""
        self._reported = {u for u in self._reported if u[0] != str(game_id)}

    def game_progress(self, game_id: Any) -> Dict[str, Any]:
        """One game with every achievement (``id``, ``name``, ``description``, ``points``, ``icon``, ``earned_at``,
        ``hardcore``, ``percent`` of players who have it), in the site's order."""
        raw = self._get("GetGameInfoAndUserProgress", u=self.username, g=str(game_id))
        if not isinstance(raw, dict) or not raw.get("ID"):
            raise RetroAPIError("RetroAchievements has no such game", 404)
        players = _int(raw.get("NumDistinctPlayersHardcore" if self.hardcore_only else "NumDistinctPlayersCasual")
                       or raw.get("NumDistinctPlayers"))
        found = raw.get("Achievements")
        # An empty list comes back as [], a filled one as {"<id>": {...}}.
        rows = list(found.values()) if isinstance(found, dict) else []
        rows.sort(key=lambda a: (_int(a.get("DisplayOrder")), _int(a.get("ID"))))
        achievements = []
        for a in rows:
            hardcore = parse_time(a.get("DateEarnedHardcore"))
            earned_at = hardcore if self.hardcore_only else parse_time(a.get("DateEarned")) or hardcore
            has = _int(a.get("NumAwardedHardcore" if self.hardcore_only else "NumAwarded"))
            achievements.append({
                "id": str(a.get("ID") or ""), "name": str(a.get("Title") or ""),
                "description": str(a.get("Description") or ""), "points": _int(a.get("Points")),
                "badge": str(a.get("BadgeName") or ""), "earned_at": earned_at, "hardcore": hardcore > 0,
                "percent": round(min(100.0, has * 100 / players), 1) if players else None,
            })
        return {
            "id": str(raw["ID"]), "title": str(raw.get("Title") or ""), "console": str(raw.get("ConsoleName") or ""),
            "icon": media_url(raw.get("ImageIcon")), "box_art": media_url(raw.get("ImageBoxArt")),
            "achievements": [a for a in achievements if a["id"]],
        }


_client: Optional[RetroClient] = None


def get_client() -> Optional[RetroClient]:
    """A client for the saved player, or None while it's off or not set up."""
    global _client
    settings = load_settings()
    if not settings.ready():
        _client = None
        return None
    wanted = (settings.username.strip(), settings.api_key.strip(), settings.hardcore_only)
    if _client is None or (_client.username, _client.api_key, _client.hardcore_only) != wanted:
        _client = RetroClient(wanted[0], wanted[1], hardcore_only=wanted[2])
    return _client
