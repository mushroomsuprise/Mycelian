# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Tests for modules/twitch_eventsub_patch.py (runtime twitchAPI EventSub patches)."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import asyncio  # noqa: E402
from types import SimpleNamespace  # noqa: E402
from typing import Optional  # noqa: E402

import pytest  # noqa: E402
from twitchAPI.eventsub.base import EventSubBase  # noqa: E402
from twitchAPI.object.eventsub import (  # noqa: E402
    ChannelBitsUseData,
    ChannelBitsUseEvent,
    ChannelChatNotificationData,
    ChannelModerateData,
    ChannelSubscriptionMessageData,
    ChatMessageFragment,
    HypeTrainData,
    HypeTrainEndData,
    HypeTrainEndEvent,
    HypeTrainEvent,
)

from modules import twitch_eventsub_patch as tp  # noqa: E402


@pytest.fixture
def saved(monkeypatch):
    """Snapshot every class attribute the patches touch so monkeypatch restores them."""
    classes = (ChannelBitsUseData, ChannelChatNotificationData, ChannelSubscriptionMessageData, ChatMessageFragment,
               HypeTrainData, HypeTrainEndData)
    originals = {cls: dict(getattr(cls, "__annotations__", {}) or {}) for cls in classes}
    for attr in (tp._WATCH_STREAK_PATCH_ATTR, tp._MODIVERSARY_PATCH_ATTR):
        monkeypatch.setattr(ChannelChatNotificationData, attr, getattr(ChannelChatNotificationData, attr, False),
                            raising=False)
    monkeypatch.setattr(ChatMessageFragment, tp._CHAT_GIF_PATCH_ATTR,
                        getattr(ChatMessageFragment, tp._CHAT_GIF_PATCH_ATTR, False), raising=False)
    monkeypatch.setattr(ChannelBitsUseData, tp._CUSTOM_POWER_UP_PATCH_ATTR,
                        getattr(ChannelBitsUseData, tp._CUSTOM_POWER_UP_PATCH_ATTR, False), raising=False)
    monkeypatch.setattr(ChannelSubscriptionMessageData, tp._STREAK_MONTHS_PATCH_ATTR,
                        getattr(ChannelSubscriptionMessageData, tp._STREAK_MONTHS_PATCH_ATTR, False), raising=False)
    for name in ("listen_hype_train_begin", "listen_hype_train_progress", "listen_hype_train_end"):
        monkeypatch.setattr(EventSubBase, name, getattr(EventSubBase, name))
    monkeypatch.setattr(EventSubBase, tp._HYPE_TRAIN_V2_PATCH_ATTR,
                        getattr(EventSubBase, tp._HYPE_TRAIN_V2_PATCH_ATTR, False), raising=False)
    yield monkeypatch
    for cls, ann in originals.items():
        cls.__annotations__ = ann


@pytest.mark.parametrize(
    "fn, cls, attr, field, desired",
    [
        (tp.ensure_channel_chat_notification_modiversary_patch, ChannelChatNotificationData,
         tp._MODIVERSARY_PATCH_ATTR, "modiversary", Optional[tp.ModiversaryNoticeData]),
        (tp.ensure_channel_subscription_message_streak_patch, ChannelSubscriptionMessageData,
         tp._STREAK_MONTHS_PATCH_ATTR, "streak_months", Optional[int]),
        (tp.ensure_channel_chat_notification_watch_streak_patch, ChannelChatNotificationData,
         tp._WATCH_STREAK_PATCH_ATTR, "watch_streak", Optional[tp.WatchStreakNoticeData]),
        (tp.ensure_channel_chat_message_gif_patch, ChatMessageFragment,
         tp._CHAT_GIF_PATCH_ATTR, "gif", Optional[tp.ChatMessageFragmentGifMetadata]),
        (tp.ensure_channel_bits_use_custom_power_up_patch, ChannelBitsUseData,
         tp._CUSTOM_POWER_UP_PATCH_ATTR, "custom_power_up", Optional[tp.CustomPowerUpData]),
    ],
)
def test_field_patches_apply_and_are_idempotent(saved, fn, cls, attr, field, desired):
    saved.setattr(cls, attr, False)
    cls.__annotations__ = {"other": int, field: dict}
    fn()
    assert cls.__annotations__[field] == desired
    assert cls.__annotations__["other"] is int
    assert getattr(cls, attr) is True
    before = cls.__annotations__
    fn()  # already patched: early return keeps the same dict object
    assert cls.__annotations__ is before


@pytest.mark.parametrize(
    "fn, cls, attr, field",
    [
        (tp.ensure_channel_chat_notification_modiversary_patch, ChannelChatNotificationData,
         tp._MODIVERSARY_PATCH_ATTR, "modiversary"),
        (tp.ensure_channel_chat_notification_watch_streak_patch, ChannelChatNotificationData,
         tp._WATCH_STREAK_PATCH_ATTR, "watch_streak"),
        (tp.ensure_channel_chat_message_gif_patch, ChatMessageFragment, tp._CHAT_GIF_PATCH_ATTR, "gif"),
        (tp.ensure_channel_bits_use_custom_power_up_patch, ChannelBitsUseData,
         tp._CUSTOM_POWER_UP_PATCH_ATTR, "custom_power_up"),
    ],
)
def test_field_patches_repatch_when_flag_set_but_annotation_lost(saved, fn, cls, attr, field):
    saved.setattr(cls, attr, True)
    cls.__annotations__ = {}
    fn()
    assert field in cls.__annotations__


def test_merge_annotations_keeps_existing_and_handles_non_dict(saved):
    class Dummy:
        pass

    Dummy.__annotations__ = {"a": int}
    tp._merge_annotations(Dummy, {"a": str, "b": float})
    assert Dummy.__annotations__ == {"a": int, "b": float}

    class Weird:
        pass

    Weird.__annotations__ = ["not", "a", "dict"]  # type: ignore[assignment]
    tp._merge_annotations(Weird, {"x": int})
    assert Weird.__annotations__ == {"x": int}


def test_hype_train_patch_noop_when_already_patched(saved):
    saved.setattr(EventSubBase, tp._HYPE_TRAIN_V2_PATCH_ATTR, True)
    sentinel = object()
    saved.setattr(EventSubBase, "listen_hype_train_begin", sentinel)
    tp.ensure_hype_train_v2_patch()
    assert EventSubBase.listen_hype_train_begin is sentinel


def test_hype_train_patch_skips_listeners_when_upstream_is_v2(saved):
    saved.setattr(EventSubBase, tp._HYPE_TRAIN_V2_PATCH_ATTR, False)

    async def listen_hype_train_begin(self, broadcaster_user_id, callback):
        return await self._subscribe("channel.hype_train.begin", "2", {}, callback, None)

    saved.setattr(EventSubBase, "listen_hype_train_begin", listen_hype_train_begin)
    tp.ensure_hype_train_v2_patch()
    assert EventSubBase.listen_hype_train_begin is listen_hype_train_begin
    assert getattr(EventSubBase, tp._HYPE_TRAIN_V2_PATCH_ATTR) is True
    assert "shared_train_participants" in HypeTrainData.__annotations__
    assert "is_shared_train" in HypeTrainEndData.__annotations__


def test_hype_train_patch_when_source_unavailable(saved):
    saved.setattr(EventSubBase, tp._HYPE_TRAIN_V2_PATCH_ATTR, False)
    saved.setattr(EventSubBase, "listen_hype_train_begin", len)  # builtin: getsource raises TypeError
    tp.ensure_hype_train_v2_patch()
    assert EventSubBase.listen_hype_train_begin is not len
    assert getattr(EventSubBase, tp._HYPE_TRAIN_V2_PATCH_ATTR) is True


def test_patched_listeners_subscribe_with_version_two(saved):
    saved.setattr(EventSubBase, tp._HYPE_TRAIN_V2_PATCH_ATTR, False)

    async def old(self, broadcaster_user_id, callback):  # v1 upstream
        return await self._subscribe("channel.hype_train.begin", "1", {}, callback, None)

    saved.setattr(EventSubBase, "listen_hype_train_begin", old)
    tp.ensure_hype_train_v2_patch()

    calls = []

    class Fake:
        async def _subscribe(self, *args):
            calls.append(args)
            return "sub-id"

    cb = object()
    fake = Fake()
    for name in ("listen_hype_train_begin", "listen_hype_train_progress", "listen_hype_train_end"):
        assert asyncio.run(getattr(EventSubBase, name)(fake, "b1", cb)) == "sub-id"
    assert [c[0] for c in calls] == [
        "channel.hype_train.begin", "channel.hype_train.progress", "channel.hype_train.end"]
    assert all(c[1] == "2" and c[2] == {"broadcaster_user_id": "b1"} and c[3] is cb for c in calls)
    assert calls[0][4] is HypeTrainEvent and calls[1][4] is HypeTrainEvent and calls[2][4] is HypeTrainEndEvent


def test_notice_data_objects_deserialize():
    ws = tp.WatchStreakNoticeData(streak_count=5, channel_points_awarded=350)
    assert ws.streak_count == 5 and ws.channel_points_awarded == 350
    assert tp.ModiversaryNoticeData(months=3).months == 3
    gif = tp.ChatMessageFragmentGifMetadata(url="u", id="i")
    assert gif.url == "u" and gif.id == "i"


@pytest.mark.parametrize(
    "fn, cls, field",
    [
        (tp.ensure_channel_chat_notification_modiversary_patch, ChannelChatNotificationData, "modiversary"),
        (tp.ensure_channel_chat_notification_watch_streak_patch, ChannelChatNotificationData, "watch_streak"),
        (tp.ensure_channel_chat_message_gif_patch, ChatMessageFragment, "gif"),
        (tp.ensure_channel_bits_use_custom_power_up_patch, ChannelBitsUseData, "custom_power_up"),
    ],
)
def test_field_patches_replace_non_dict_annotations(saved, fn, cls, field):
    cls.__annotations__ = ["broken"]  # type: ignore[assignment]
    fn()
    assert list(cls.__annotations__) == [field]


def test_bits_use_event_keeps_custom_power_up_title(saved):
    """A real channel.bits.use payload keeps the Custom Power-Up after the patch."""
    tp.ensure_channel_bits_use_custom_power_up_patch()
    event = ChannelBitsUseEvent(
        subscription={"id": "s", "type": "channel.bits.use", "version": "1"},
        event={
            "broadcaster_user_id": "1337", "broadcaster_user_login": "cooler_user",
            "broadcaster_user_name": "Cooler_User", "user_id": "1234", "user_login": "cool_user",
            "user_name": "Cool_User", "bits": 50, "type": "custom_power_up", "message": None,
            "power_up": None, "custom_power_up": {"title": "Hydrate", "reward_id": "r-1"},
        },
    )
    assert isinstance(event.event.custom_power_up, tp.CustomPowerUpData)
    assert event.event.custom_power_up.title == "Hydrate"
    assert event.event.custom_power_up.reward_id == "r-1"
    from modules import twitch as tw

    assert tw._bits_use_power_up_label(event.event) == "Hydrate"


def test_missing_auth_scope_is_a_real_member():
    from twitchAPI.helper import build_scope, fields_to_enum
    from twitchAPI.type import AuthScope

    scope = tp.ensure_auth_scope("CHANNEL_MANAGE_CLIPS", "channel:manage:clips")
    assert scope is AuthScope("channel:manage:clips") is AuthScope.CHANNEL_MANAGE_CLIPS is AuthScope["CHANNEL_MANAGE_CLIPS"]
    assert isinstance(scope, AuthScope) and (scope.name, scope.value) == ("CHANNEL_MANAGE_CLIPS", "channel:manage:clips")
    assert list(AuthScope).count(scope) == 1 and len({scope, AuthScope.BITS_READ}) == 2
    assert tp.ensure_auth_scope("OTHER_NAME", "channel:manage:clips") is scope and "OTHER_NAME" not in AuthScope.__members__
    assert tp.ensure_auth_scope("X", "bits:read") is AuthScope.BITS_READ
    # What the library does when it signs in and when it checks a token.
    assert build_scope([scope]) == "channel:manage:clips"
    assert fields_to_enum({"scopes": ["channel:manage:clips"]}, ["scopes"], AuthScope, None)["scopes"] == [scope]


@pytest.mark.parametrize("text, expected", [
    ("\x01ACTION waves\x01", ("waves", True)),
    ("\x01ACTION waves", ("waves", True)),
    ("\x01ACTION two\nlines\x01", ("two\nlines", True)),
    ("ACTION waves", ("ACTION waves", False)),
    ("say \x01ACTION waves\x01", ("say \x01ACTION waves\x01", False)),
    ("/me waves", ("/me waves", False)),
    ("", ("", False)),
    (None, (None, False)),
])
def test_split_me_message(text, expected):
    assert tp.split_me_message(text) == expected


@pytest.mark.parametrize("fields, expected", [
    ({"is_anonymous": True, "user_id": None}, True),
    ({"is_anonymous": False, "user_id": "1", "user_login": "a"}, False),
    ({"user_id": None, "user_login": None, "user_name": None}, True),
    ({"user_id": "407665396", "user_name": "Someone"}, True),
    ({"user_id": "1", "user_name": "AnAnonymousCheerer"}, True),
    ({"user_id": "1", "user_name": "Ann"}, False),
])
def test_is_anonymous_cheerer(fields, expected):
    assert tp.is_anonymous_cheerer(SimpleNamespace(**fields)) is expected


def test_shared_chat_source():
    def source(**fields):
        return tp.shared_chat_source(SimpleNamespace(broadcaster_user_id="1", **fields))

    assert source() is None and source(source_broadcaster_user_id=None) is None
    assert source(source_broadcaster_user_id="1", source_broadcaster_user_name="Me") is None
    assert source(source_broadcaster_user_id="2", source_broadcaster_user_name="Other", source_broadcaster_user_login="other") == {
        "source_channel": "Other", "source_channel_login": "other"}
    assert source(source_broadcaster_user_id="2", source_broadcaster_user_login="other")["source_channel"] == "other"


def test_shared_chat_moderation_and_notice_sources_are_read():
    tp.ensure_channel_moderate_shared_chat_patch()
    tp.ensure_channel_chat_notification_source_patch()
    user = {"user_id": "5", "user_login": "x", "user_name": "X"}
    event = ChannelModerateData(action="shared_chat_delete", source_broadcaster_user_id="2",
                                shared_chat_delete={**user, "message_id": "m", "message_body": "b"},
                                shared_chat_unban=user, shared_chat_untimeout=user)
    assert event.source_broadcaster_user_id == "2" and event.shared_chat_delete.message_id == "m"
    assert event.shared_chat_unban.user_name == event.shared_chat_untimeout.user_name == "X"
    notice = ChannelChatNotificationData(source_broadcaster_user_id="2", pay_it_forward={
        "gifter_is_anonymous": True, "recipient_user_name": "Rita"})
    assert notice.source_broadcaster_user_id == "2" and notice.pay_it_forward.recipient_user_name == "Rita"
