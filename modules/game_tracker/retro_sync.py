# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""RetroAchievements library sync for the Games Tracker.

A sweep reads every game's counts in a few requests, then the achievement list of only the
games whose counts moved. The first sweep reads them all, silently. Between sweeps the worker
asks every ``POLL_ACTIVE_SEC`` whether something was unlocked in the last minutes (one small
request) and re-reads that game, so an unlock shows up on stream within half a minute.
All of it runs on the tracker's RetroAchievements worker thread.
"""

from __future__ import annotations

import logging
import threading
import time
from typing import Any, Callable, Dict, List, Optional

from .deltas import NEW_PLAY, diff, mark_read, read_before
from .models import RETRO, UNLOCK, GameEvent, TrackedGame, TrackerSettings, game_changed, percent_done
from .store import GameTrackerStore

logger = logging.getLogger(__name__)

BATCH_SAVE = 20
RETRY_READ_SEC = 6 * 3600.0  # a failed read of one game is tried again after this
FAILED_AT = "read_failed_at"  # TrackedGame.extra
POLL_ACTIVE_SEC = 30.0  # while a game was played in the last hour
POLL_IDLE_SEC = 120.0
ACTIVE_WINDOW_SEC = 3600.0
POLL_LOOKBACK_MIN = 15  # overlaps the last polls: an unlock found twice changes nothing


def _merge(old: Optional[TrackedGame], new: TrackedGame) -> TrackedGame:
    now = time.time()
    if old is None:
        new.first_seen = now
        return new
    new.title_override, new.hidden = old.title_override, old.hidden
    new.first_seen = old.first_seen or now
    new.title = new.title or old.title
    new.platform_label = new.platform_label or old.platform_label
    new.cover_url = new.cover_url or old.cover_url
    new.last_played = max(new.last_played, old.last_played)
    new.extra = {**old.extra, **new.extra}
    return new


def _keep(old: Optional[TrackedGame], new: TrackedGame) -> None:
    """Carry the last reading over; a game never read stays un-baselined so its first reading is silent."""
    if old is None:
        new.baselined = False
        return
    new.unlocked_ids = list(old.unlocked_ids)
    new.total_achievements, new.progress = old.total_achievements, old.progress
    new.has_achievements, new.baselined = old.has_achievements, old.baselined


def with_achievements(game: TrackedGame, info: Dict[str, Any]) -> TrackedGame:
    rows = info.get("achievements") or []
    unlocked = sorted((a for a in rows if a["earned_at"] > 0), key=lambda a: (a["earned_at"], a["id"]))
    game.title = info.get("title") or game.title
    game.platform_label = info.get("console") or game.platform_label or "Retro"
    game.cover_url = info.get("box_art") or game.cover_url or info.get("icon") or ""
    game.has_achievements = bool(rows)
    game.total_achievements = len(rows)
    game.unlocked_ids = [a["id"] for a in unlocked]  # oldest first: events come out in that order
    game.progress = percent_done(len(unlocked), len(rows))
    if unlocked:
        game.last_played = max(game.last_played, unlocked[-1]["earned_at"])
    return game


def name_unlocks(events: List[GameEvent], info: Dict[str, Any]) -> None:
    from ..retroapi import badge_url

    by_id = {a["id"]: a for a in info.get("achievements") or []}
    for e in events:
        a = by_id.get(e.unlock_name) if e.kind == UNLOCK else None
        if a is None:
            continue
        e.unlock_name = a["name"] or e.unlock_name
        e.unlock_description = a["description"]
        e.unlock_rarity = a["percent"]
        e.unlock_icon = badge_url(a["badge"])
        e.unlock_points = a["points"]
        e.unlock_hardcore = a["hardcore"]


def _needs_read(old: Optional[TrackedGame], row: Dict[str, Any], now: float) -> bool:
    if old is None:
        return True
    if now - float(old.extra.get(FAILED_AT) or 0) < RETRY_READ_SEC:
        return False
    return not old.baselined or row["earned"] != old.earned_total or row["total"] != old.total_achievements


def sync_library(
    client,
    store: GameTrackerStore,
    settings: TrackerSettings,
    *,
    stop_event: Optional[threading.Event] = None,
    progress: Optional[Callable[[int, int], None]] = None,
) -> Optional[List[GameEvent]]:
    """Read the player's games. Returns the changes (empty during the first import), or None when the site was unavailable."""
    from ..retroapi import RetroAPIError, RetroKeyError, RetroRateLimited

    if client is None:
        return None
    try:
        rows = sorted(client.played_games(), key=lambda g: g["last_played"], reverse=True)
    except RetroAPIError as e:
        logger.warning("Games Tracker: RetroAchievements library unavailable: %s", e)
        return None
    baseline_done = store.baseline_done(RETRO, client.account, "RetroAchievements player")
    stored = store.games_by_id(RETRO)
    events: List[GameEvent] = []
    pending: List[TrackedGame] = []
    finished = True
    for i, row in enumerate(rows, 1):
        if stop_event is not None and stop_event.is_set():
            finished = False
            break
        old = stored.get(row["id"])
        new = _merge(old, TrackedGame(platform=RETRO, game_id=row["id"], title=row["title"], platform_label=row["console"],
                                      cover_url=row["box_art"] or (old.cover_url if old else "") or row["icon"],
                                      last_played=row["last_played"]))
        _keep(old, new)
        if _needs_read(old, row, time.time()):
            seen_before = old is None and store.seen_before(RETRO, row["id"])
            try:
                info = client.game_progress(row["id"])
                if old is not None and read_before(old) and not info.get("achievements"):
                    raise RetroAPIError("The site left out the achievements of a game that has them")
                with_achievements(new, info)
                new.extra.pop(FAILED_AT, None)
                changes = diff(old, new, baseline_done=baseline_done, seen_before=seen_before, milestones=settings.milestones)
                name_unlocks(changes, info)
                events.extend(changes)
                mark_read(new)
            except (RetroRateLimited, RetroKeyError) as e:
                # Games not read yet keep their last values until the next sweep.
                logger.info("Games Tracker: RetroAchievements stopped this sync: %s", e)
                finished = False
                if old is not None and game_changed(old, new):
                    pending.append(new)
                break
            except RetroAPIError as e:
                logger.debug("Games Tracker: achievements unavailable for %s: %s", row["id"], e)
                new.extra[FAILED_AT] = time.time()
                if old is None and baseline_done and not seen_before:
                    new.extra[NEW_PLAY] = True
        if game_changed(old, new):
            pending.append(new)
        if len(pending) >= BATCH_SAVE:
            store.save_readings(pending, had=stored)
            pending = []
        if progress:
            progress(i, len(rows))
    store.save_readings(pending, had=stored)
    if finished:
        if baseline_done:
            store.set_library_swept(RETRO)
        else:
            store.set_baseline(RETRO, client.account)
    return events


def observe_game(client, store: GameTrackerStore, settings: TrackerSettings, game_id: str) -> List[GameEvent]:
    """Read one game now (something was just unlocked in it)."""
    from ..retroapi import RetroAPIError

    base = store.baseline(RETRO)
    if client is None or base is None or base.get("account") != client.account:
        return []
    try:
        info = client.game_progress(game_id)
    except RetroAPIError as e:
        logger.debug("Games Tracker: couldn't read RetroAchievements game %s: %s", game_id, e)
        client.report_again(game_id)
        return []
    old = store.get_game(RETRO, str(game_id))
    new = _merge(old, TrackedGame(platform=RETRO, game_id=str(game_id), title=info["title"], platform_label=info["console"],
                                  cover_url=info["icon"]))
    with_achievements(new, info)
    new.extra.pop(FAILED_AT, None)
    events = diff(old, new, baseline_done=True, seen_before=old is None and store.seen_before(RETRO, str(game_id)),
                  milestones=settings.milestones)
    mark_read(new)
    if game_changed(old, new, ignore_last_played=True):
        store.save_readings([new], had=(str(game_id),) if old is not None else ())
    name_unlocks(events, info)
    return events


def poll_gap(store: GameTrackerStore, now: float) -> float:
    last = max((g.last_played for g in store.list_games(RETRO)), default=0.0)
    return POLL_ACTIVE_SEC if now - last < ACTIVE_WINDOW_SEC else POLL_IDLE_SEC


def unlocked_lately(client, store: GameTrackerStore) -> List[str]:
    """Games with an unlock the tracker may not have yet."""
    from ..retroapi import RetroAPIError

    base = store.baseline(RETRO)
    if client is None or base is None or base.get("account") != client.account:
        return []
    try:
        return client.new_unlock_games(POLL_LOOKBACK_MIN)
    except RetroAPIError as e:
        logger.debug("Games Tracker: RetroAchievements check failed: %s", e)
        return []


def achievement_list(client, game: TrackedGame) -> Optional[List[Dict[str, Any]]]:
    from ..retroapi import RetroAPIError, badge_url

    if client is None:
        return None
    try:
        info = client.game_progress(game.game_id)
    except RetroAPIError as e:
        logger.debug("Games Tracker: RetroAchievements list for %s failed: %s", game.game_id, e)
        return None
    return [{"id": a["id"], "name": a["name"], "description": a["description"], "grade": "achievement",
             "icon": badge_url(a["badge"]), "earned": a["earned_at"] > 0,
             "rarity": a["percent"]} for a in info["achievements"]]
