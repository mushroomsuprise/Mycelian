# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Data shapes for the Games Tracker: tracked games, change events and settings."""

from __future__ import annotations

import time
from dataclasses import asdict, dataclass, field, fields
from typing import Any, Dict, List, Optional

from ..coerce import int_or as _int

PSN = "psn"
STEAM = "steam"
RETRO = "retro"
PLATFORMS = (PSN, STEAM, RETRO)
PLATFORM_LABELS = {PSN: "PlayStation", STEAM: "Steam", RETRO: "RetroAchievements"}


def platform_name(platform: str, label: str = "") -> str:
    """The console a game is on ("PS5", "SNES") when known, else the platform's name."""
    return label or PLATFORM_LABELS.get(platform, platform)


GRADES = ("bronze", "silver", "gold", "platinum")

# GameEvent kinds
UNLOCK = "unlock"
COMPLETED = "completed"
STARTED = "started"
MILESTONE = "milestone"
GOAL_PROGRESS = "goal_progress"
GOAL_COMPLETED = "goal_completed"
EVENT_KINDS = (UNLOCK, COMPLETED, STARTED, MILESTONE, GOAL_PROGRESS, GOAL_COMPLETED)


def grade_counts(raw: Any) -> Dict[str, int]:
    """{bronze, silver, gold, platinum} from a dict (missing grades count as 0)."""
    raw = raw if isinstance(raw, dict) else {}
    return {g: _int(raw.get(g)) for g in GRADES}


def percent_done(done: int, total: int) -> int:
    """Whole percent, and 100 only when nothing is missing (199 of 200 is 99)."""
    if total <= 0:
        return 0
    return 100 if done >= total else min(99, round(done * 100 / total))


@dataclass
class TrackedGame:
    """One game in the library. PSN games keep per-grade counts; the other platforms keep which achievements are unlocked."""

    platform: str
    game_id: str  # NPWR..._00 for PSN, the app ID for Steam, the game ID for RetroAchievements
    title: str = ""  # name from the platform (trophy list name / Steam store name)
    title_override: str = ""  # display title the user chose
    platform_label: str = ""  # PS5, PS4, ..., Steam, or the console on RetroAchievements
    np_title_id: str = ""
    cover_url: str = ""
    earned: Dict[str, int] = field(default_factory=dict)  # PSN: per grade
    defined: Dict[str, int] = field(default_factory=dict)  # PSN: per grade
    unlocked_ids: List[str] = field(default_factory=list)  # Steam API names / RetroAchievements IDs
    total_achievements: int = 0  # not PSN
    progress: int = 0  # 0-100 (PSN's own weighted value; the others unlocked/total)
    playtime_min: int = 0  # Steam
    last_played: float = 0.0
    first_seen: float = 0.0
    updated_at: float = 0.0
    hidden: bool = False
    has_achievements: bool = True
    # False until this game's progress has been read once; the first read is never a change.
    baselined: bool = True
    extra: Dict[str, Any] = field(default_factory=dict)

    @property
    def key(self) -> str:
        return f"{self.platform}:{self.game_id}"

    @property
    def display_title(self) -> str:
        """The user's title, else the PSN presence name (nicer casing than most trophy lists), else the platform's."""
        return (
            (self.title_override or "").strip()
            or str(self.extra.get("presence_name") or "").strip()
            or self.title
            or self.game_id
        )

    @property
    def earned_total(self) -> int:
        if self.platform == PSN:
            return sum(grade_counts(self.earned).values())
        return len(self.unlocked_ids)

    @property
    def defined_total(self) -> int:
        if self.platform == PSN:
            return sum(grade_counts(self.defined).values())
        return self.total_achievements

    @property
    def has_platinum(self) -> bool:
        return self.platform == PSN and grade_counts(self.earned)["platinum"] > 0

    @property
    def is_complete(self) -> bool:
        """Platinum (PSN), every achievement (Steam, RetroAchievements), or 100% for lists without a platinum."""
        if self.platform == PSN:
            if self.has_platinum:
                return True
            return grade_counts(self.defined)["platinum"] == 0 and self.defined_total > 0 and self.progress >= 100
        return self.total_achievements > 0 and len(self.unlocked_ids) >= self.total_achievements

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, raw: Dict[str, Any]) -> "TrackedGame":
        known = {f.name for f in fields(cls)}
        data = {k: v for k, v in (raw or {}).items() if k in known}
        game = cls(**data)
        game.earned = grade_counts(game.earned) if game.platform == PSN else dict(game.earned or {})
        game.defined = grade_counts(game.defined) if game.platform == PSN else dict(game.defined or {})
        game.unlocked_ids = [str(x) for x in (game.unlocked_ids or [])]
        game.progress = max(0, min(100, _int(game.progress)))
        if game.platform != PSN and game.progress == 100 and len(game.unlocked_ids) < game.total_achievements:
            game.progress = 99  # saved by a version that rounded 199 of 200 up
        return game

    def public(self) -> Dict[str, Any]:
        """JSON for the API, overlays and placeholders (no internal bookkeeping)."""
        return {
            "platform": self.platform,
            "id": self.game_id,
            "title": self.display_title,
            "source_title": self.title,
            "platform_label": self.platform_label,
            "np_title_id": self.np_title_id,
            "progress": self.progress,
            "earned": self.earned_total,
            "total": self.defined_total,
            "grades_earned": grade_counts(self.earned) if self.platform == PSN else {},
            "grades_total": grade_counts(self.defined) if self.platform == PSN else {},
            "completed": self.is_complete,
            "playtime_min": self.playtime_min,
            "last_played": self.last_played,
            "first_seen": self.first_seen,
            "hidden": self.hidden,
            "has_achievements": self.has_achievements,
        }


@dataclass
class GameEvent:
    """One change after the silent first import: an unlock, a completion, a new game or a milestone."""

    kind: str
    platform: str
    game_id: str
    game_title: str
    platform_label: str = ""
    progress: int = 0
    earned: int = 0
    total: int = 0
    unlock_name: str = ""
    unlock_grade: str = ""  # bronze/silver/gold/platinum, or "achievement"
    unlock_description: str = ""
    unlock_rarity: Optional[float] = None  # percent of players
    unlock_icon: str = ""
    unlock_points: int = 0  # RetroAchievements only
    unlock_hardcore: bool = False  # RetroAchievements only
    milestone: Optional[int] = None
    # goal_progress / goal_completed only
    goal_id: str = ""
    goal_name: str = ""
    goal_kind: str = ""
    goal_current: int = 0
    goal_target: int = 0
    goal_progress: int = 0
    goals_done: int = 0
    goals_total: int = 0
    ts: float = field(default_factory=time.time)

    def fields_for_events(self) -> Dict[str, Any]:
        """Flat fields shared by chatbot events, connector triggers and overlays."""
        return {
            "kind": self.kind,
            "platform": self.platform,
            "platform_name": PLATFORM_LABELS.get(self.platform, self.platform),
            "platform_label": self.platform_label,
            "game_id": self.game_id,
            "game_title": self.game_title,
            "progress": self.progress,
            "earned": self.earned,
            "total": self.total,
            "unlock_name": self.unlock_name,
            "unlock_grade": self.unlock_grade,
            "unlock_description": self.unlock_description,
            "unlock_rarity": "" if self.unlock_rarity is None else self.unlock_rarity,
            "unlock_icon": self.unlock_icon,
            "unlock_points": self.unlock_points or "",
            "unlock_hardcore": self.unlock_hardcore,
            "milestone": "" if self.milestone is None else self.milestone,
            "goal_id": self.goal_id,
            "goal_name": self.goal_name,
            "goal_type": self.goal_kind,
            "goal_current": self.goal_current,
            "goal_target": self.goal_target,
            "goal_progress": self.goal_progress,
            "goal_completed": self.goal_target > 0 and self.goal_current >= self.goal_target,
            "goals_done": self.goals_done,
            "goals_total": self.goals_total,
            "goals_remaining": max(0, self.goals_total - self.goals_done),
            "all_goals_done": self.goals_total > 0 and self.goals_done >= self.goals_total,
            "timestamp": self.ts,
        }

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


# While a game is being played every observe moves ``last_played``; that alone is written at most this often.
LAST_PLAYED_WRITE_SEC = 300.0


def game_changed(old: Optional["TrackedGame"], new: "TrackedGame", *, ignore_last_played: bool = False) -> bool:
    """True when ``new`` differs from the stored ``old`` in anything worth writing.

    With ``ignore_last_played`` a newer ``last_played`` only counts once it's
    ``LAST_PLAYED_WRITE_SEC`` past the stored one."""
    if old is None:
        return True
    a, b = old.to_dict(), new.to_dict()
    for k in ("updated_at", "last_played"):
        a.pop(k, None)
        b.pop(k, None)
    if a != b:
        return True
    if ignore_last_played:
        return new.last_played - old.last_played >= LAST_PLAYED_WRITE_SEC
    return new.last_played != old.last_played


DEFAULT_MILESTONES = [25, 50, 75]
SETTINGS_VERSION = 2  # 2: cover art kept 30 days by default (was 7)


@dataclass
class TrackerSettings:
    psn_enabled: bool = True
    steam_enabled: bool = True
    retro_enabled: bool = True
    sync_minutes: int = 10
    cover_ttl_days: int = 30
    cover_missing_hours: int = 6
    milestones: List[int] = field(default_factory=lambda: list(DEFAULT_MILESTONES))
    record_stats: bool = True
    send_events: bool = True
    export: Dict[str, Any] = field(default_factory=dict)  # remembered export-image options
    backlog_section: bool = True  # games with goals get their own Backlog section above the library
    view: Dict[str, Any] = field(default_factory=dict)  # remembered filter and sort of the Backlog and Library lists
    version: int = SETTINGS_VERSION

    @classmethod
    def from_dict(cls, raw: Optional[Dict[str, Any]]) -> "TrackerSettings":
        known = {f.name for f in fields(cls)}
        raw = dict(raw or {})
        if raw and _int(raw.get("version")) < 2 and _int(raw.get("cover_ttl_days")) == 7:
            raw["cover_ttl_days"] = 30  # the old default, saved along with other settings: move it to the new one
        raw["version"] = SETTINGS_VERSION
        s = cls(**{k: v for k, v in raw.items() if k in known})
        s.sync_minutes = max(5, min(120, _int(s.sync_minutes) or 10))
        s.cover_ttl_days = max(1, min(90, _int(s.cover_ttl_days) or 30))
        s.cover_missing_hours = max(1, min(72, _int(s.cover_missing_hours) or 6))
        s.milestones = clean_milestones(s.milestones)
        s.export = dict(s.export or {}) if isinstance(s.export, dict) else {}
        s.view = dict(s.view or {}) if isinstance(s.view, dict) else {}
        s.backlog_section = bool(s.backlog_section)
        return s

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    def platform_enabled(self, platform: str) -> bool:
        return bool(getattr(self, f"{platform}_enabled", False))


def clean_milestones(values: Any) -> List[int]:
    """Whole percents between 1 and 99, sorted, no repeats."""
    out = set()
    for v in values if isinstance(values, (list, tuple, set)) else []:
        n = _int(v)
        if 1 <= n <= 99:
            out.add(n)
    return sorted(out)
