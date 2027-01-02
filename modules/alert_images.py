#!/usr/bin/env python3
# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Picture links for alerts: what the services themselves show for an event.

Every alert sent to overlays can carry ``images``, a dict of https links:

==================  =========================================================================
``avatar``          the viewer's profile picture (Twitch, YouTube, Kick, some tip services)
``cheermote``       the cheermote of a bits cheer, at the tier of its amount (still picture)
``cheermote_moving`` the same cheermote, animated
``badge``           the sub badge for the tier and months, the gift or the Hype Train badge
``reward``          the channel point reward's own icon, or the channel's points icon
``emote``           the emote of a gigantified emote Power-up
``sticker``         a YouTube Super Sticker
``gift``            a Kick Kicks gift
==================  =========================================================================

Services put links they already have in the payload's ``images``; :func:`attach` adds the rest
from what is already known and never waits. What has to be looked up first is fetched in the
background and handed to ``on_late(alert_id, images)``.
"""

from __future__ import annotations

import asyncio
import csv
import io
import logging
import threading
import time
from collections import OrderedDict
from typing import Any, Callable, Dict, List, Optional, Tuple

from .hub_safe_lock import HubSafeLock

logger = logging.getLogger(__name__)

KINDS = ("avatar", "cheermote", "cheermote_moving", "badge", "reward", "emote", "sticker", "gift")

HELIX = "https://api.twitch.tv/helix/"
EMOTE_URL = "https://static-cdn.jtvnw.net/emoticons/v2/{id}/static/dark/3.0"
KICK_GIFT_URL = "https://files.kick.com/kicks/gifts/{id}.webp"
# Linked from YouTube's superStickerMetadata.stickerId docs; the API itself has no picture link.
STICKERS_URL = "https://youtube.googleapis.com/super_stickers/sticker_ids_to_urls.csv"

FRESH_SEC = 6 * 3600
RETRY_SEC = 60
_CALL_TIMEOUT_SEC = 15.0
_REMEMBERED = 300

OnLate = Callable[[str, Dict[str, str]], Any]

_lock = HubSafeLock()
_by_alert: "OrderedDict[str, Dict[str, str]]" = OrderedDict()
_kick_avatars: "OrderedDict[str, Tuple[str, float]]" = OrderedDict()

_TYPES = {
    "follow": "follow", "sub": "sub", "resub": "resub", "giftsub": "gift", "cheer": "bits", "bits": "bits",
    "bit": "bits", "bits_use": "bits", "raid": "raid", "points": "points", "point": "points",
    "donation": "tip", "streak": "streak", "hype_train": "train", "hype_train_start": "train",
    "hype_train_end": "train",
}


def clean(images: Any) -> Dict[str, str]:
    """Only known kinds with an https link."""
    if not isinstance(images, dict):
        return {}
    return {k: images[k] for k in KINDS
            if isinstance(images.get(k), str) and images[k].startswith("https://") and len(images[k]) < 2000}


def first_url(*values: Any) -> str:
    """The first https link among *values* (protocol-less ``//host/...`` links get https)."""
    for value in values:
        text = str(value or "").strip()
        if text.startswith("//"):
            text = "https:" + text
        if text.startswith("https://"):
            return text
    return ""


# ------------------------------------------------------------------ what the services offer


class _Source:
    """One list of pictures, fetched in the background and kept for a few hours."""

    def __init__(self, name: str, loader: Callable[[], Any]) -> None:
        self.name = name
        self.loader = loader
        self.data: Any = None
        self.fetched = 0.0
        self.tried = 0.0
        self.loading = HubSafeLock()

    def due(self, now: float) -> bool:
        """True when a fetch is worthwhile: nothing fresh, and no failed try moments ago."""
        return now - self.fetched >= FRESH_SEC and now - self.tried >= RETRY_SEC

    def load(self) -> None:
        with self.loading:  # a second caller waits for the first one's answer
            now = time.time()
            if not self.due(now):
                return
            self.tried = now
            try:
                data = self.loader()
            except Exception as exc:
                logger.debug("Couldn't fetch alert pictures (%s): %s", self.name, exc)
                return
            if data is not None:
                self.data = data
                self.fetched = time.time()


def _helix(path: str) -> Optional[List[Dict[str, Any]]]:
    from . import twitch

    api = twitch.get_twitch_api()
    if api is None or not getattr(api, "is_connected", False):
        return None
    data = asyncio.run(asyncio.wait_for(api.generic_api_call(HELIX + path, "GET"), _CALL_TIMEOUT_SEC))
    rows = (data or {}).get("data")
    return [r for r in rows if isinstance(r, dict)] if isinstance(rows, list) else None


def _broadcaster_id() -> str:
    from . import twitch

    api = twitch.get_twitch_api()
    return str(getattr(api, "user_id", "") or "")


def _largest(sizes: Any) -> str:
    sizes = sizes if isinstance(sizes, dict) else {}
    return first_url(*(sizes.get(k) for k in ("4", "3", "2", "1.5", "1")))


def _load_cheermotes() -> Optional[Dict[str, List[Tuple[int, str, str]]]]:
    """{prefix: [(from bits, still, animated), largest first]}"""
    owner = _broadcaster_id()
    rows = _helix("bits/cheermotes" + (f"?broadcaster_id={owner}" if owner else ""))
    if rows is None:
        return None
    out: Dict[str, List[Tuple[int, str, str]]] = {}
    for row in rows:
        tiers = []
        for tier in row.get("tiers") or []:
            art = (tier.get("images") or {}).get("dark") or (tier.get("images") or {}).get("light") or {}
            moving = _largest(art.get("animated"))
            still = _largest(art.get("static")) or moving
            if still:
                tiers.append((int(tier.get("min_bits") or 1), still, moving))
        if tiers:
            out[str(row.get("prefix") or "").lower()] = sorted(tiers, reverse=True)
    return out


def _load_badges() -> Optional[Dict[str, Dict[str, str]]]:
    """{badge set: {version: picture}}; the channel's own sets replace Twitch's."""
    owner = _broadcaster_id()
    sets: Dict[str, Dict[str, str]] = {}
    for path in ["chat/badges/global"] + ([f"chat/badges?broadcaster_id={owner}"] if owner else []):
        rows = _helix(path)
        if rows is None:
            return None
        for row in rows:
            versions = {str(v.get("id")): first_url(v.get("image_url_4x"), v.get("image_url_2x"), v.get("image_url_1x"))
                        for v in row.get("versions") or [] if isinstance(v, dict)}
            versions = {k: v for k, v in versions.items() if v}
            if versions:
                sets[str(row.get("set_id") or "")] = versions
    return sets


def _load_rewards() -> Optional[Dict[str, str]]:
    """{reward id: the icon uploaded for it}, and under ``""`` the channel's points icon."""
    from . import twitch

    owner = _broadcaster_id()
    if not owner:
        return None

    def pick(sizes: Any) -> str:
        sizes = sizes if isinstance(sizes, dict) else {}
        return first_url(sizes.get("url_4x"), sizes.get("url_2x"), sizes.get("url_1x"))

    out: Dict[str, str] = {}
    icon = pick(twitch.fetch_channel_points_currency_icon(owner))
    if icon:
        out[""] = icon
    rows, status = asyncio.run(asyncio.wait_for(twitch._fetch_channel_point_rewards_async(), _CALL_TIMEOUT_SEC))
    if status == "ok":
        for row in rows or []:
            art = pick(row.get("image"))
            if art:
                out[str(row.get("id") or "")] = art
    elif status in ("not_connected", "error") and not out:
        return None
    return out


def _load_stickers() -> Optional[Dict[str, str]]:
    import requests

    resp = requests.get(STICKERS_URL, timeout=_CALL_TIMEOUT_SEC)
    if resp.status_code != 200:
        return None
    rows = csv.reader(io.StringIO(resp.content.decode("utf-8", "replace")))
    return {r[0].strip(): r[1].strip() for r in rows if len(r) > 1 and r[1].strip().startswith("https://")} or None


_sources: Dict[str, _Source] = {
    "cheermotes": _Source("cheermotes", lambda: _load_cheermotes()),
    "badges": _Source("badges", lambda: _load_badges()),
    "rewards": _Source("rewards", lambda: _load_rewards()),
    "stickers": _Source("stickers", lambda: _load_stickers()),
}


# ------------------------------------------------------------------------ one alert's pictures


def _int(*values: Any) -> int:
    for value in values:
        try:
            number = int(float(value))
        except (TypeError, ValueError, OverflowError):
            continue
        if number > 0:
            return number
    return 0


def _version(versions: Optional[Dict[str, str]], wanted: int, base: int = 0) -> str:
    """The badge version with the highest number up to *wanted* (tier 2 and 3 start at 2000 / 3000)."""
    best, best_number = "", -1
    for key, url in (versions or {}).items():
        if not key.isdigit():
            continue
        number = int(key) - base
        if best_number < number <= wanted and 0 <= number < 1000:
            best, best_number = url, number
    return best


def _cheermote(alert: Dict[str, Any], sets: Dict[str, List[Tuple[int, str, str]]]) -> Dict[str, str]:
    bits = max(1, _int(alert.get("amt_cheered"), alert.get("amount"), alert.get("bits"), alert.get("quantity")))
    used = [f for f in alert.get("fragments") or [] if isinstance(f, dict) and f.get("type") == "cheermote"]
    used.sort(key=lambda f: _int(f.get("bits")), reverse=True)
    tiers = next((sets[p] for p in [str(f.get("prefix") or "").lower() for f in used] + ["cheer"] if p in sets), None)
    for start, still, moving in tiers or []:
        if start <= bits:
            return clean({"cheermote": still, "cheermote_moving": moving})
    return {}


def _badge(kind: str, alert: Dict[str, Any], sets: Dict[str, Dict[str, str]]) -> str:
    if kind == "train":
        return _version(sets.get("hype-train"), 1)
    if kind == "gift":
        gifts = sets.get("sub-gifter") or {}
        return _version(gifts, _int(alert.get("gift_qty"), alert.get("quantity"), alert.get("amount")) or 1) \
            or gifts.get("1", "")
    tier = str(alert.get("tier") or "").lower()
    if kind == "sub" and (alert.get("is_prime") is True or tier == "prime"):
        return (sets.get("premium") or {}).get("1", "")
    level = _int(tier) or 1
    level = min(3, level // 1000 if level >= 1000 else level)
    months = _int(alert.get("cumulative_months"), alert.get("resub_month"), alert.get("months")) if kind == "resub" else 0
    for tier_now in range(level, 0, -1):
        url = _version(sets.get("subscriber"), months, tier_now * 1000 if tier_now > 1 else 0)
        if url:
            return url
    return ""


def _avatar(platform: str, name: str) -> Optional[str]:
    """A known profile picture, "" when there is none, None when it has to be looked up."""
    if platform == "kick":
        with _lock:
            entry = _kick_avatars.get(name.lower())
        return entry[0] if entry and time.time() - entry[1] < FRESH_SEC else None
    if platform == "youtube":
        return ""  # always comes with the event itself
    from . import twitch_avatars

    return twitch_avatars.cached_avatar(name)


def _fetch_avatar(platform: str, name: str) -> None:
    if platform == "kick":
        from .kick_service import get_kick_service

        url = first_url(get_kick_service().fetch_avatar(name))
        with _lock:
            _kick_avatars[name.lower()] = (url, time.time())
            while len(_kick_avatars) > _REMEMBERED:
                _kick_avatars.popitem(last=False)
        return
    from . import twitch_avatars

    twitch_avatars.fetch_avatar(name)


def viewer_pictures(platform: str, names: Any) -> Dict[str, str]:
    """{name: link} for viewers in chat; names without a picture are left out.

    Waits for lookups, so never call it on the server thread. YouTube messages bring their own.
    """
    if platform not in ("twitch", "kick") or not isinstance(names, (list, tuple)):
        return {}
    wanted = list(dict.fromkeys(n for n in names if isinstance(n, str) and 0 < len(n) <= 100))[:100]
    if platform == "twitch":
        from . import twitch_avatars

        return {name: url for name, url in twitch_avatars.fetch_avatars(wanted).items() if url}
    found = {}
    for name in wanted:
        url = _avatar(platform, name)
        if url is None:
            try:
                _fetch_avatar(platform, name)
            except Exception as exc:
                logger.debug("No picture for a chatter: %s", exc)
            url = _avatar(platform, name)
        if url:
            found[name] = url
    return found


def chat_badges() -> Dict[str, Dict[str, str]]:
    """{badge set: {version: picture}}, {} while Twitch can't be asked.

    Waits for Twitch the first time, so never call it on the server thread.
    """
    source = _sources["badges"]
    source.load()
    return source.data or {}


def _resolve(alert: Dict[str, Any], avatar_name: str) -> Tuple[Dict[str, str], List[Callable[[], None]]]:
    """(pictures known now, lookups that could add more)."""
    kind = _TYPES.get(str(alert.get("alert_type") or alert.get("type") or "").lower())
    given = clean(alert.get("images"))
    if not kind:
        return given, []
    platform = str(alert.get("platform") or alert.get("source") or "").lower()
    twitch_event = platform in ("", "twitch")
    found: Dict[str, str] = {}
    lookups: List[Callable[[], None]] = []
    now = time.time()

    def source(name: str) -> Any:
        entry = _sources[name]
        if entry.due(now):
            lookups.append(entry.load)
        return entry.data

    if twitch_event and kind == "bits":
        if alert.get("gigantified_emote_id"):
            found["emote"] = EMOTE_URL.format(id=alert["gigantified_emote_id"])
        found.update(_cheermote(alert, source("cheermotes") or {}))
    elif twitch_event and kind in ("sub", "resub", "gift", "train"):
        found["badge"] = _badge(kind, alert, source("badges") or {})
    elif twitch_event and kind == "points":
        rewards = source("rewards") or {}
        found["reward"] = rewards.get(str(alert.get("twitch_reward_id") or "-")) or rewards.get("", "")
    if alert.get("sticker_id") and "sticker" not in given:
        found["sticker"] = (source("stickers") or {}).get(str(alert["sticker_id"]), "")

    name = avatar_name or str(alert.get("username") or alert.get("conductor_name") or "").strip()
    if "avatar" not in given and name and not alert.get("anonymous") and name.lower() not in ("anonymous", "someone"):
        known = _avatar("twitch" if avatar_name else platform, name)
        if known is None:
            lookups.append(lambda: _fetch_avatar("twitch" if avatar_name else platform, name))
        else:
            found["avatar"] = known
    return {**clean(found), **given}, lookups


def _remember(alert_id: str, images: Dict[str, str]) -> None:
    if not alert_id or not images:
        return
    with _lock:
        _by_alert[alert_id] = images
        _by_alert.move_to_end(alert_id)
        while len(_by_alert) > _REMEMBERED:
            _by_alert.popitem(last=False)


def remembered(alert: Any) -> Any:
    """*alert* with the pictures found when it arrived: a queued alert plays later, without its platform."""
    if not isinstance(alert, dict) or "images" in alert:
        return alert
    with _lock:
        images = _by_alert.get(str(alert.get("alert_id") or ""))
    return {**alert, "images": images} if images else alert


def attach(alert: Any, on_late: Optional[OnLate] = None, *, avatar_name: str = "") -> Any:
    """*alert* with ``images`` added (a copy), from what is known right now.

    ``on_late(alert_id, images)`` is called from a background thread when a lookup found more.
    *avatar_name* is whose picture to use instead of the alert's viewer (the preview's made-up
    viewers are never looked up). A failure never holds up the alert.
    """
    if not isinstance(alert, dict):
        return alert
    try:
        alert_id = str(alert.get("alert_id") or "")
        images, lookups = _resolve(alert, avatar_name)
        if images:
            alert = {**alert, "images": images}
            _remember(alert_id, images)
        if lookups and on_late is not None and alert_id:
            threading.Thread(target=_look_up, args=(dict(alert), lookups, on_late, avatar_name),
                             name="AlertImages", daemon=True).start()
    except Exception as exc:
        logger.debug("No pictures for this alert: %s", exc)
    return alert


def _look_up(alert: Dict[str, Any], lookups: List[Callable[[], None]], on_late: OnLate, avatar_name: str) -> None:
    before = clean(alert.get("images"))
    for lookup in lookups:
        try:
            lookup()
        except Exception as exc:
            logger.debug("Alert picture lookup failed: %s", exc)
            continue
        try:
            images, _ = _resolve(alert, avatar_name)
            if images != before:  # tell right away: the next lookup can take a while
                before = images
                _remember(str(alert["alert_id"]), images)
                on_late(str(alert["alert_id"]), images)
        except Exception as exc:
            logger.debug("Late alert pictures skipped: %s", exc)


def _reset_for_tests() -> None:
    with _lock:
        _by_alert.clear()
        _kick_avatars.clear()
    for source in _sources.values():
        source.data, source.fetched, source.tried = None, 0.0, 0.0
