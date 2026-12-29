# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Per-alert-type rules: filters, priority, interrupting, and text-to-speech.

Stored under ``Alerts/Settings/rules`` as ``{"types": {<runtime type>: {...}},
"tts": {...}}`` and edited in the Alerts tab ("Rules" and "Text to speech"). Read on
every queued alert, so the dict is cached and replaced on save.

* Filters drop an event before it queues (test alerts and replays always play).
* Priority picks what plays next; ``interrupt`` cuts a lower-priority alert short.
* TTS: a voice, an engine (browser or Microsoft Edge neural), a minimum amount,
  a character cap and a blocked-words list applied to the spoken text.
* Random visuals: :func:`pick_random_visual` chooses an image from the alert's folder.
"""

from __future__ import annotations

import logging
import os
import random
import re
from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List, Optional

from .hub_safe_lock import HubSafeRLock
from .stored_state import StoredState

logger = logging.getLogger(__name__)

_DB_PATH = "Alerts/Settings/rules"

# Runtime alert types the rules know about, and how each one's "amount" is read.
AMOUNT_FIELDS: Dict[str, str] = {
    "bit": "amt_cheered",
    "donation": "donation_amount",
    "raid": "raider_count",
    "giftsub": "gift_qty",
    "resub": "resub_month",
    "streak": "streak_count",
    "hype_train_level": "hype_train_level",
    "point": "point_cost",
}
RULE_TYPES = ("bit", "sub", "resub", "giftsub", "streak", "donation", "raid", "hype_train_level", "follow", "point")

# Alerts tab id -> runtime alert types its rules apply to (Subscriptions covers resubs).
TAB_RUNTIME_TYPES: Dict[str, List[str]] = {
    "bits": ["bit"],
    "subs": ["sub", "resub"],
    "streaks": ["streak"],
    "giftsubs": ["giftsub"],
    "donations": ["donation"],
    "raids": ["raid"],
    "follows": ["follow"],
    "points": ["point"],
    "hypetrain": ["hype_train_level"],
}

TTS_ENGINES = ("browser", "edge")
# A few natural-sounding Microsoft Edge voices (any Edge voice name also works).
EDGE_VOICES = (
    "en-US-AriaNeural", "en-US-JennyNeural", "en-US-GuyNeural", "en-US-AndrewNeural", "en-US-EmmaNeural",
    "en-US-BrianNeural", "en-GB-SoniaNeural", "en-GB-RyanNeural", "en-AU-NatashaNeural", "en-CA-ClaraNeural",
)

VISUAL_EXTS = (".gif", ".png", ".jpg", ".jpeg", ".webp", ".apng", ".avif")


@dataclass
class TypeRules:
    enabled: bool = True       # off: never plays, but still reaches the activity feed
    priority: int = 0          # higher plays first
    interrupt: bool = False    # may cut short a lower-priority alert that is playing
    min_amount: float = 0.0    # drop events below this (bits, donation, raiders, gift count…)
    min_months: int = 0        # resubs: drop below this many months
    skip_anonymous: bool = False
    ignore_users: List[str] = field(default_factory=list)


@dataclass
class TtsRules:
    engine: str = "browser"    # browser | edge
    voice: str = ""            # browser voice name (partial match) or Edge voice id
    min_amount: float = 0.0    # don't speak below this amount
    max_chars: int = 0         # 0 = no limit
    blocked_words: List[str] = field(default_factory=list)


@dataclass
class AlertRules:
    types: Dict[str, TypeRules] = field(default_factory=dict)
    tts: TtsRules = field(default_factory=TtsRules)

    def for_type(self, alert_type: str) -> TypeRules:
        return self.types.get(alert_type) or TypeRules()


def _from_dict(data: Any) -> AlertRules:
    rules = AlertRules()
    if not isinstance(data, dict):
        return rules
    for key, raw in (data.get("types") or {}).items():
        if isinstance(raw, dict):
            known = {k: v for k, v in raw.items() if k in TypeRules.__dataclass_fields__}
            try:
                rules.types[str(key)] = TypeRules(**known)
            except TypeError:
                continue
    raw_tts = data.get("tts")
    if isinstance(raw_tts, dict):
        known = {k: v for k, v in raw_tts.items() if k in TtsRules.__dataclass_fields__}
        try:
            rules.tts = TtsRules(**known)
        except TypeError:
            pass
    if rules.tts.engine not in TTS_ENGINES:
        rules.tts.engine = "browser"
    return rules


class _StoredRules(StoredState):
    stored_name = "Alert rules"
    stored_paths = (_DB_PATH,)

    def __init__(self) -> None:
        self._lock = HubSafeRLock()
        self.rules = AlertRules()

    def load(self) -> AlertRules:
        self._read_stored()
        return self.rules

    def _apply_stored(self, data: Any) -> None:
        self.rules = _from_dict(data)

    def save(self, rules: AlertRules) -> bool:
        if not self._may_save():
            return False
        payload = {"types": {k: asdict(v) for k, v in rules.types.items()}, "tts": asdict(rules.tts)}
        try:
            from . import database_manager

            if not database_manager.set_data(_DB_PATH, payload):
                return False
        except Exception:
            logger.error("Could not save alert rules", exc_info=True)
            return False
        with self._lock:
            self.rules, self._loaded = rules, True
        return True


_stored = _StoredRules()


def get_rules() -> AlertRules:
    """The saved rules (defaults when nothing is saved, or until they could be read)."""
    return _stored.load()


def save_rules(rules: AlertRules) -> bool:
    return _stored.save(rules)


def rules_unread() -> bool:
    """True while the saved rules couldn't be read."""
    return _stored.stored_unread


def clear_cache() -> None:
    """Read the rules again on the next use."""
    global _stored
    _stored = _StoredRules()


# ----- filters and priority ------------------------------------------------------


def amount_of(alert: Any) -> float:
    name = AMOUNT_FIELDS.get(str(getattr(alert, "alert_type", "") or ""))
    try:
        return float(getattr(alert, name, 0) or 0) if name else 0.0
    except (TypeError, ValueError):
        return 0.0


def filter_reason(alert: Any, rules: Optional[AlertRules] = None) -> str:
    """Why this event should not play ("" when it should). Tests and replays always play."""
    if getattr(alert, "is_replay", False) or (getattr(alert, "is_test", False) and not getattr(alert, "is_simulation", False)):
        return ""
    rules = rules or get_rules()
    alert_type = str(getattr(alert, "alert_type", "") or "")
    r = rules.for_type(alert_type)
    if not r.enabled:
        return "this alert type is turned off"
    user = str(getattr(alert, "username", "") or "").strip().lower()
    if r.ignore_users and user and user in {u.strip().lower().lstrip("@") for u in r.ignore_users if u.strip()}:
        return f"{user} is on the ignore list"
    if r.skip_anonymous and getattr(alert, "anonymous", False):
        return "anonymous events are skipped"
    if r.min_months and alert_type == "resub":
        months = int(getattr(alert, "resub_month", 0) or 0)
        if months < r.min_months:
            return f"resub of {months} months is below the {r.min_months}-month minimum"
    if r.min_amount and alert_type in AMOUNT_FIELDS:
        amount = amount_of(alert)
        if amount < r.min_amount:
            return f"amount {amount:g} is below the minimum of {r.min_amount:g}"
    return ""


def priority_of(alert: Any, rules: Optional[AlertRules] = None) -> int:
    rules = rules or get_rules()
    try:
        return int(rules.for_type(str(getattr(alert, "alert_type", "") or "")).priority)
    except (TypeError, ValueError):
        return 0


def interrupts(alert: Any, rules: Optional[AlertRules] = None) -> bool:
    rules = rules or get_rules()
    return bool(rules.for_type(str(getattr(alert, "alert_type", "") or "")).interrupt)


# ----- random visuals ----------------------------------------------------------------


def _assets_folder(web_dir: str) -> Optional[str]:
    """The real folder an alert's ``assets/...`` directory points at (inside assets only)."""
    from .path_utils import get_assets_path

    rel = str(web_dir or "").replace("\\", "/").strip().strip("/")
    if not rel or "://" in rel or "\x00" in rel:
        return None
    if rel.lower().startswith("assets/"):
        rel = rel[len("assets/"):]
    elif rel.lower() == "assets":
        rel = ""
    root = os.path.realpath(get_assets_path())
    folder = os.path.realpath(os.path.join(root, rel))
    try:
        if os.path.commonpath([root, folder]) != root:
            return None
    except ValueError:
        return None
    return folder if os.path.isdir(folder) else None


def visual_files(web_dir: str) -> List[str]:
    folder = _assets_folder(web_dir)
    if folder is None:
        return []
    try:
        with os.scandir(folder) as it:
            names = [e.name for e in it if e.is_file() and os.path.splitext(e.name.lower())[1] in VISUAL_EXTS]
    except OSError:
        return []
    return sorted(names)


def pick_random_visual(alert_data: Dict[str, Any], rng: Optional[random.Random] = None) -> bool:
    """When the alert uses a random image folder, point ``gif_dir``/``gif_name`` at one file."""
    if not alert_data.get("gif_random"):
        return False
    folder = str(alert_data.get("gif_random_dir") or "").strip()
    names = visual_files(folder)
    if not names:
        return False
    alert_data["gif_dir"] = folder.rstrip("/\\")
    alert_data["gif_name"] = (rng or random).choice(names)
    return True


# ----- text to speech ------------------------------------------------------------------


def _mask_words(text: str, words: List[str]) -> str:
    for word in words:
        word = str(word or "").strip()
        if not word:
            continue
        # Not \b: that never matches next to a symbol, so "a$$" would be read out.
        text = re.sub(rf"(?<!\w){re.escape(word)}(?!\w)", "beep", text, flags=re.IGNORECASE)
    return text


def tts_text(alert_data: Dict[str, Any], rules: Optional[AlertRules] = None) -> str:
    """What the overlay should say for this alert ("" = nothing), filters applied."""
    if not alert_data.get("tts_enabled"):
        return ""
    rules = rules or get_rules()
    t = rules.tts
    if t.min_amount and str(alert_data.get("alert_type") or "") in AMOUNT_FIELDS:
        name = AMOUNT_FIELDS[str(alert_data.get("alert_type"))]
        try:
            if float(alert_data.get(name) or 0) < t.min_amount:
                return ""
        except (TypeError, ValueError):
            pass
    if (alert_data.get("tts_source") or "alert_message") == "custom_message":
        text = str(alert_data.get("tts_custom_message") or "")
    else:
        text = str(alert_data.get("message") or "")
    text = " ".join(text.split())
    if t.blocked_words:
        text = _mask_words(text, t.blocked_words)
    if t.max_chars and len(text) > t.max_chars:
        text = text[: t.max_chars].rsplit(" ", 1)[0] or text[: t.max_chars]
    return text.strip()


def prepare_tts(alert_data: Dict[str, Any], rules: Optional[AlertRules] = None) -> None:
    """Fill ``tts_text`` / ``tts_voice`` (and ``tts_audio_url`` for Edge voices) for the overlay."""
    rules = rules or get_rules()
    text = tts_text(alert_data, rules)
    alert_data["tts_text"] = text
    alert_data["tts_voice"] = rules.tts.voice or ""
    alert_data["tts_audio_url"] = ""
    if not text or rules.tts.engine != "edge":
        return
    try:
        from .tts_edge import synthesize

        url = synthesize(text, rules.tts.voice or EDGE_VOICES[0])
    except Exception:
        logger.warning("Edge TTS failed; falling back to the browser voice", exc_info=True)
        url = ""
    alert_data["tts_audio_url"] = url or ""
