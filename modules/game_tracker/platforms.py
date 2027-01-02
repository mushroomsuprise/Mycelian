# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""What differs between the Games Tracker's platforms, one adapter per platform.

The service only knows this interface: how to get a client, sweep the library, take a live
reading, list achievements and edit or remove a game. A new platform is one more adapter
(plus its ``*_sync`` module and its entry in ``models.PLATFORMS``).
"""

from __future__ import annotations

import logging
import threading
import time
from typing import Any, Callable, Dict, Iterable, List, Optional, Set, Tuple

from . import goals as goal_kinds
from . import psn_sync, retro_sync, steam_sync
from .goals import GameGoal
from .models import PSN, RETRO, STEAM, GameEvent, TrackedGame, TrackerSettings
from .store import GameTrackerStore

logger = logging.getLogger(__name__)

CHECKED_EARNED = "checked_earned"  # TrackedGame.extra: earned total when its trophy goals were last read


class PlatformAdapter:
    key = ""

    def __init__(self, client_fn: Callable[[], Any]):
        self.client_fn = client_fn

    def client(self) -> Any:
        return self.client_fn()

    def sync(self, client: Any, store: GameTrackerStore, settings: TrackerSettings, *, stop_event: threading.Event,
             progress: Callable[[int, int], None], full: bool) -> Optional[List[GameEvent]]:
        """Read the library. None when the platform couldn't be reached."""
        raise NotImplementedError

    def observe(self, store: GameTrackerStore, settings: TrackerSettings,
                payload: Any) -> Tuple[Any, List[GameEvent], Set[str]]:
        """A live reading of the game being played: (client, changes, keys of the games read)."""
        raise NotImplementedError

    def poll(self, store: GameTrackerStore) -> List[Any]:
        """Payloads for :meth:`observe` when it's time to look for news. For platforms with no live poller of their own."""
        return []

    def poll_wait(self) -> Optional[float]:
        """Seconds until :meth:`poll` has something to do (None: never)."""
        return None

    def refresh_goal_unlocks(self, client: Any, store: GameTrackerStore, game: TrackedGame,
                             goals: List[GameGoal]) -> List[GameGoal]:
        """Goals for one achievement that turned out to be earned. Only for platforms that don't list unlocks."""
        return []

    def achievements(self, store: GameTrackerStore, game: TrackedGame) -> Optional[List[Dict[str, Any]]]:
        raise NotImplementedError

    def cover_items(self, games: Iterable[TrackedGame]) -> List[Tuple[str, str, str]]:
        return [(self.key, g.game_id, g.cover_url) for g in games if g.cover_url]

    def update_game(self, store: GameTrackerStore, game_id: str, **changes: Any) -> Tuple[Optional[TrackedGame], str]:
        game = store.get_game(self.key, game_id)
        if game is None:
            return None, "That game isn't in the tracker."
        if changes.get("title") is not None:
            game.title_override = str(changes["title"]).strip()
        if changes.get("hidden") is not None:
            game.hidden = bool(changes["hidden"])
        store.upsert_games([game])
        return game, ""

    def remove_game(self, store: GameTrackerStore, game_id: str) -> bool:
        return store.delete_game(self.key, game_id)


class PsnAdapter(PlatformAdapter):
    key = PSN

    def sync(self, client, store, settings, *, stop_event, progress, full):
        return psn_sync.sync_library(client, store, settings, progress=progress, full=full)

    def observe(self, store, settings, payload):
        client = self.client()
        events = psn_sync.observe_title(client, store, settings, payload)
        return client, events, {f"{PSN}:{payload.get('np_communication_id')}"}

    def refresh_goal_unlocks(self, client, store, game, goals):
        """PSN only keeps trophy counts: read the earned list when a game with open trophy goals earns something."""
        pending = [g for g in goals if g.kind == goal_kinds.UNLOCK and g.unlock_id and not g.unlocked]
        # The earned total last read is kept on the game, so a restart doesn't read every list again.
        if not pending or client is None or game.extra.get(CHECKED_EARNED) == game.earned_total:
            return []
        trophies = psn_sync.trophy_list(client, game.game_id, game.platform_label, earned_only=True,
                                        defined=game.defined, store=store)
        if trophies is None:
            return []
        game.extra[CHECKED_EARNED] = game.earned_total
        store.save_readings([game], had=(game.game_id,))
        earned = {str(t["id"]) for t in trophies}
        found = [g for g in pending if g.unlock_id in earned]
        for g in found:
            g.unlocked = True
        return found

    def achievements(self, store, game):
        return psn_sync.trophy_list(self.client(), game.game_id, game.platform_label, defined=game.defined, store=store)

    def cover_items(self, games):
        return psn_sync.cover_items(games)

    def update_game(self, store, game_id, **changes):
        return psn_sync.apply_edit(store, game_id, **changes)

    def remove_game(self, store, game_id):
        return psn_sync.remove_game(store, game_id)


class SteamAdapter(PlatformAdapter):
    key = STEAM

    def sync(self, client, store, settings, *, stop_event, progress, full):
        return steam_sync.sync_library(client, store, settings, stop_event=stop_event, progress=progress, full=full)

    def observe(self, store, settings, payload):
        appid, name, achievements = payload
        client = self.client()
        account = client.resolve_steam_id() if client else ""
        events = steam_sync.observe_game(store, settings, account or "", appid, name, achievements)
        return client, events, {f"{STEAM}:{appid}"}

    def achievements(self, store, game):
        client = self.client()
        if client is None:
            return None
        try:
            # The stored unlocks are what the picker needs: no player request.
            earned = game.unlocked_ids if game.baselined else None
            return client.achievement_list(int(game.game_id), earned=earned)
        except Exception as e:
            logger.debug("Games Tracker: Steam achievement list for %s failed: %s", game.game_id, e)
            return None


class RetroAdapter(PlatformAdapter):
    key = RETRO

    def __init__(self, client_fn):
        super().__init__(client_fn)
        self._poll_at = 0.0

    def sync(self, client, store, settings, *, stop_event, progress, full):
        return retro_sync.sync_library(client, store, settings, stop_event=stop_event, progress=progress)

    def poll_wait(self):
        return max(0.0, self._poll_at - time.time())

    def poll(self, store):
        now = time.time()
        if now < self._poll_at:
            return []
        self._poll_at = now + retro_sync.poll_gap(store, now)
        client = self.client()
        return retro_sync.unlocked_lately(client, store) if client is not None else []

    def observe(self, store, settings, payload):
        client = self.client()
        return client, retro_sync.observe_game(client, store, settings, payload), {f"{RETRO}:{payload}"}

    def achievements(self, store, game):
        return retro_sync.achievement_list(self.client(), game)


def default_retro_client() -> Any:
    try:
        from ..retroapi import get_client

        return get_client()
    except Exception:
        return None


def default_psn_client() -> Any:
    try:
        from ..psn_service import get_psn_client

        return get_psn_client()
    except Exception:
        return None


class SteamClientHolder:
    """The Steam client for library syncs: the live poller's client when it uses the saved key and
    profile (one HTTP session, one schema / percentage cache), else a client of our own, rebuilt
    when the saved key or profile changes."""

    def __init__(self):
        self._client = None
        self._for: Tuple[str, str] = ("", "")

    def get(self):
        try:
            from ..dataobjects import state_manager
            from ..steamapi import SteamClient

            s = state_manager.get_steam_settings_data()
            key, profile = (s.api_key or "").strip(), (s.steam_profile or "").strip()
        except Exception:
            return None
        if not key or not profile:
            self._client = None
            return None
        try:
            from ..steam_service import get_steam_client

            live = get_steam_client()
        except Exception:
            live = None
        if live is not None and live.api_key == key and live.profile == profile:
            return live
        if self._client is None or self._for != (key, profile):
            self._client = SteamClient(key, profile)
            self._for = (key, profile)
        return self._client


def build_adapters(psn_client_fn: Optional[Callable[[], Any]] = None,
                   steam_client_fn: Optional[Callable[[], Any]] = None,
                   retro_client_fn: Optional[Callable[[], Any]] = None) -> Dict[str, PlatformAdapter]:
    return {
        PSN: PsnAdapter(psn_client_fn or default_psn_client),
        STEAM: SteamAdapter(steam_client_fn or SteamClientHolder().get),
        RETRO: RetroAdapter(retro_client_fn or default_retro_client),
    }
