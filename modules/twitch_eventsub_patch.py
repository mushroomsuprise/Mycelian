#!/usr/bin/env python3
# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""
MIT License — same as repository root.

Runtime patches for twitchAPI gaps (EventSub payloads, sign-in scopes and token refresh):

1. ChannelChatNotificationData omits Twitch's ``watch_streak`` and ``modiversary``
   payload fields, so TwitchObject drops them during deserialization.
2. Hype Train EventSub v1 was withdrawn by Twitch (2026-01-15); twitchAPI 4.5.0
   on PyPI still subscribes with version ``1``. Patch listen methods to use ``2``
   and ensure v2 payload fields are annotated for deserialization.
3. ChatMessageFragment omits Twitch's ``gif`` fragment metadata (added 2026-07-16),
   so TwitchObject drops ``gif.url`` / ``gif_id`` during deserialization.
4. ChannelBitsUseData omits Twitch's ``custom_power_up`` object, so the title of
   a Custom Power-Up is dropped during deserialization.
5. ChannelSubscriptionMessageData omits ``streak_months``, so every resub looked like a
   viewer who hides their streak.
6. AuthScope omits ``channel:manage:clips`` (Get Clips Download), so it could neither be
   requested nor recognised on a token.
7. ``Twitch.refresh_used_token`` keeps its "a refresh is running" flag set when the refresh
   fails, so every later refresh waits forever. The app token refresh does the same.

https://dev.twitch.tv/docs/eventsub/eventsub-reference/#channel-chat-notification-event
https://dev.twitch.tv/docs/eventsub/eventsub-subscription-types/#channelhype_trainbegin
https://dev.twitch.tv/docs/eventsub/eventsub-reference/#channel-chat-message-event
https://dev.twitch.tv/docs/eventsub/eventsub-subscription-types/#channelbitsuse
https://dev.twitch.tv/docs/eventsub/eventsub-reference/#channel-subscription-message-event
https://dev.twitch.tv/docs/authentication/scopes/
"""

from __future__ import annotations

import functools
import logging
from typing import Any, Awaitable, Callable, List, Optional

from twitchAPI.eventsub.base import EventSubBase
from twitchAPI.object.base import TwitchObject
from twitchAPI.object.eventsub import (
    ChannelBitsUseData,
    ChannelChatNotificationData,
    ChannelSubscriptionMessageData,
    ChatMessageFragment,
    HypeTrainData,
    HypeTrainEndData,
    HypeTrainEndEvent,
    HypeTrainEvent,
)
from twitchAPI.twitch import Twitch
from twitchAPI.type import AuthScope

logger = logging.getLogger(__name__)

_WATCH_STREAK_PATCH_ATTR = "__mycelian_watch_streak_field_patched__"
_MODIVERSARY_PATCH_ATTR = "__mycelian_modiversary_field_patched__"
_HYPE_TRAIN_V2_PATCH_ATTR = "__mycelian_hype_train_v2_patched__"
_CHAT_GIF_PATCH_ATTR = "__mycelian_chat_message_gif_patched__"
_CUSTOM_POWER_UP_PATCH_ATTR = "__mycelian_bits_use_custom_power_up_patched__"
_STREAK_MONTHS_PATCH_ATTR = "__mycelian_subscription_message_streak_patched__"
_TOKEN_REFRESH_PATCH_ATTR = "__mycelian_token_refresh_patched__"


class WatchStreakNoticeData(TwitchObject):
    """Subset of Twitch ``watch_streak`` chat-notification notice payload."""

    streak_count: int
    channel_points_awarded: int


class ModiversaryNoticeData(TwitchObject):
    """Subset of Twitch ``modiversary`` chat-notification notice payload."""

    months: int


# twitchAPI TwitchObject reads __annotations__ directly and cannot resolve
# postponed (string) annotations from ``from __future__ import annotations``.
WatchStreakNoticeData.__annotations__ = {
    "streak_count": int,
    "channel_points_awarded": int,
}
ModiversaryNoticeData.__annotations__ = {"months": int}


class SharedTrainParticipants(TwitchObject):
    """Broadcaster participating in a shared Hype Train (EventSub v2)."""

    broadcaster_user_id: str
    broadcaster_user_login: str
    broadcaster_user_name: str


class ChatMessageFragmentGifMetadata(TwitchObject):
    """Twitch ``channel.chat.message`` GIF fragment metadata.

    Changelog uses ``gif_id``; some EventSub tables document ``id``. Keep both.
    """

    url: str
    gif_id: Optional[str]
    id: Optional[str]


# twitchAPI TwitchObject reads __annotations__ directly and cannot resolve
# postponed (string) annotations from ``from __future__ import annotations``.
ChatMessageFragmentGifMetadata.__annotations__ = {
    "url": str,
    "gif_id": Optional[str],
    "id": Optional[str],
}


class CustomPowerUpData(TwitchObject):
    """Twitch ``channel.bits.use`` ``custom_power_up`` payload."""

    title: str
    reward_id: str


# twitchAPI TwitchObject reads __annotations__ directly and cannot resolve
# postponed (string) annotations from ``from __future__ import annotations``.
CustomPowerUpData.__annotations__ = {"title": str, "reward_id": str}


def _force_annotation(cls: type, field: str, desired: Any, patched_attr: str) -> None:
    """Make twitchAPI read *field* of *cls* as *desired* (once; *patched_attr* marks the class)."""
    existing = getattr(cls, "__annotations__", None) or {}
    if not isinstance(existing, dict):
        existing = {}
    if getattr(cls, patched_attr, False) and existing.get(field) is desired:
        return

    merged = dict(existing)
    merged[field] = desired
    cls.__annotations__ = merged
    setattr(cls, patched_attr, True)
    logger.debug("Patched %s.%s for EventSub deserialization", cls.__name__, field)


def ensure_channel_chat_notification_modiversary_patch() -> None:
    """Force ``modiversary`` onto twitchAPI as ``ModiversaryNoticeData``.

    ``months`` is how long the chatter has been a moderator in this channel.
    """
    _force_annotation(ChannelChatNotificationData, "modiversary", Optional[ModiversaryNoticeData], _MODIVERSARY_PATCH_ATTR)


def ensure_channel_chat_notification_watch_streak_patch() -> None:
    """Force ``watch_streak`` onto twitchAPI as ``WatchStreakNoticeData``.

    Always overwrites a dict/Any/missing annotation so TwitchObject builds a
    real nested object instead of dropping the field or leaving a raw dict.
    """
    _force_annotation(ChannelChatNotificationData, "watch_streak", Optional[WatchStreakNoticeData], _WATCH_STREAK_PATCH_ATTR)


def ensure_channel_chat_message_gif_patch() -> None:
    """Force ``gif`` onto twitchAPI ``ChatMessageFragment``.

    twitchAPI 4.5.x has no GIF fragment field, so TwitchObject drops the URL.
    Always overwrites a missing/weak annotation so nested metadata is kept.
    """
    _force_annotation(ChatMessageFragment, "gif", Optional[ChatMessageFragmentGifMetadata], _CHAT_GIF_PATCH_ATTR)


def ensure_channel_bits_use_custom_power_up_patch() -> None:
    """Force ``custom_power_up`` onto twitchAPI ``ChannelBitsUseData``.

    twitchAPI 4.5.x only knows built-in ``power_up``, so a Custom Power-Up's
    title and reward id are dropped. Always overwrites a missing/weak annotation.
    """
    _force_annotation(ChannelBitsUseData, "custom_power_up", Optional[CustomPowerUpData], _CUSTOM_POWER_UP_PATCH_ATTR)


def ensure_channel_subscription_message_streak_patch() -> None:
    """Force ``streak_months`` onto twitchAPI ``ChannelSubscriptionMessageData``.

    It is None when the viewer doesn't share their streak.
    """
    _force_annotation(ChannelSubscriptionMessageData, "streak_months", Optional[int], _STREAK_MONTHS_PATCH_ATTR)


def ensure_auth_scope(name: str, value: str) -> AuthScope:
    """The ``AuthScope`` member for *value*, added as *name* when twitchAPI doesn't have it.

    A real member (not a look-alike) also works where the library turns a token's scopes
    back into ``AuthScope``; there an unknown one becomes None and counts as missing.
    """
    known = AuthScope._value2member_map_.get(value)
    if known is not None:
        return known  # type: ignore[return-value]
    member = object.__new__(AuthScope)
    member._name_ = name
    member._value_ = value
    member.__objclass__ = AuthScope
    member._sort_order_ = len(AuthScope._member_names_)
    AuthScope._member_names_.append(name)
    AuthScope._member_map_[name] = member
    AuthScope._value2member_map_[value] = member
    type.__setattr__(AuthScope, name, member)
    logger.info("Patched twitchAPI AuthScope: added %s", value)
    return member


def _release_flag_on_failure(refresh: Callable[[Twitch], Awaitable[None]], flag: str) -> Callable[[Twitch], Awaitable[None]]:
    """*refresh*, but a failed or cancelled run clears *flag* when it was the one that set it."""

    @functools.wraps(refresh)
    async def wrapper(self: Twitch) -> None:
        was_running = getattr(self, flag, False)
        try:
            await refresh(self)
        except BaseException:
            if not was_running:
                setattr(self, flag, False)
            raise

    return wrapper


def ensure_token_refresh_patch() -> None:
    """Let twitchAPI refresh a token again after a refresh that failed (network drop, Twitch error)."""
    if getattr(Twitch, _TOKEN_REFRESH_PATCH_ATTR, False):
        return
    Twitch.refresh_used_token = _release_flag_on_failure(  # type: ignore[method-assign]
        Twitch.refresh_used_token, "_user_token_refresh_lock")
    Twitch._refresh_app_token = _release_flag_on_failure(  # type: ignore[method-assign]
        Twitch._refresh_app_token, "_app_token_refresh_lock")
    setattr(Twitch, _TOKEN_REFRESH_PATCH_ATTR, True)


def _merge_annotations(cls: type, extra: dict) -> None:
    existing = getattr(cls, "__annotations__", None) or {}
    if not isinstance(existing, dict):
        existing = {}
    merged = dict(existing)
    for key, value in extra.items():
        if key not in merged:
            merged[key] = value
    cls.__annotations__ = merged


def ensure_hype_train_v2_patch() -> None:
    """Subscribe to Hype Train EventSub v2 and accept v2 payload fields.

    No-op when upstream already uses version ``2`` (e.g. a post-4.5.0 release).
    """
    if getattr(EventSubBase, _HYPE_TRAIN_V2_PATCH_ATTR, False):
        return

    # Detect upstream that already migrated to v2 (post-PyPI 4.5.0).
    already_v2 = False
    try:
        import inspect

        src = inspect.getsource(EventSubBase.listen_hype_train_begin)
        already_v2 = "'2'" in src or '"2"' in src
    except (OSError, TypeError):
        already_v2 = False

    _merge_annotations(
        HypeTrainData,
        {
            "type": Optional[str],
            "is_shared_train": Optional[bool],
            "all_time_high_level": Optional[int],
            "all_time_high_total": Optional[int],
            "shared_train_participants": Optional[List[SharedTrainParticipants]],
        },
    )
    _merge_annotations(
        HypeTrainEndData,
        {
            "type": Optional[str],
            "is_shared_train": Optional[bool],
            "shared_train_participants": Optional[List[SharedTrainParticipants]],
        },
    )

    if already_v2:
        setattr(EventSubBase, _HYPE_TRAIN_V2_PATCH_ATTR, True)
        logger.debug(
            "twitchAPI Hype Train listeners already use EventSub v2; "
            "only ensured payload field annotations"
        )
        return

    async def listen_hype_train_begin(
        self,
        broadcaster_user_id: str,
        callback: Callable[[HypeTrainEvent], Awaitable[None]],
    ) -> str:
        return await self._subscribe(
            "channel.hype_train.begin",
            "2",
            {"broadcaster_user_id": broadcaster_user_id},
            callback,
            HypeTrainEvent,
        )

    async def listen_hype_train_progress(
        self,
        broadcaster_user_id: str,
        callback: Callable[[HypeTrainEvent], Awaitable[None]],
    ) -> str:
        return await self._subscribe(
            "channel.hype_train.progress",
            "2",
            {"broadcaster_user_id": broadcaster_user_id},
            callback,
            HypeTrainEvent,
        )

    async def listen_hype_train_end(
        self,
        broadcaster_user_id: str,
        callback: Callable[[HypeTrainEndEvent], Awaitable[None]],
    ) -> str:
        return await self._subscribe(
            "channel.hype_train.end",
            "2",
            {"broadcaster_user_id": broadcaster_user_id},
            callback,
            HypeTrainEndEvent,
        )

    EventSubBase.listen_hype_train_begin = listen_hype_train_begin  # type: ignore[method-assign]
    EventSubBase.listen_hype_train_progress = listen_hype_train_progress  # type: ignore[method-assign]
    EventSubBase.listen_hype_train_end = listen_hype_train_end  # type: ignore[method-assign]
    setattr(EventSubBase, _HYPE_TRAIN_V2_PATCH_ATTR, True)
    logger.info(
        "Patched twitchAPI Hype Train EventSub subscriptions to version 2 "
        "(Twitch withdrew v1)"
    )
