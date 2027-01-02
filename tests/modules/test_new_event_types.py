# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""The event types added together (sub upgrades, charity, Jewels, Kick rewards ...) are known everywhere."""

from __future__ import annotations

import pytest

from modules import chatbot_variables as cbv
from modules import connector_triggers as ct
from modules import connector_variables as cv
from modules.chatbot_core import ChatEvent, EventType
from modules.connector_core import TriggerType
from modules.statistics_cards import CARDS
from modules.statistics_insights import EVENT_TYPES, METRICS_BY_KEY
from modules.uiwindows.activity_feed_model import KIND_META, feed_kind, feed_row_model

TRIGGERS = ("twitch_sub_upgrade", "twitch_pay_it_forward", "twitch_bits_badge", "kick_reward", "youtube_gift")
CHATBOT = ("sub_upgrade", "pay_it_forward", "bits_badge", "charity_donation", "kick_reward", "youtube_gift")


@pytest.mark.parametrize("event_type", TRIGGERS)
def test_a_connector_can_start_from_it(event_type):
    assert TriggerType(event_type) and event_type in ct.CONNECTOR_EVENT_TYPES
    trigger = ct.create_trigger(TriggerType(event_type), "t1", "Test")
    assert trigger.should_trigger({"event_type": event_type}) and not trigger.should_trigger({"event_type": "twitch_sub"})
    sample = cv.sample_event(event_type)
    assert {v["key"] for v in cv.EVENT_VARIABLES[event_type]} <= set(sample)
    assert event_type in cv.EXTRA_TRIGGER_ICONS and cv.trigger_info(event_type)["group"] in ("Twitch", "Kick", "YouTube")


@pytest.mark.parametrize("value", CHATBOT)
def test_the_chatbot_can_answer_it(value):
    event = ChatEvent(event_type=value)
    assert event.event_type == EventType(value)
    sample = cbv.sample_data("event", value, event)
    assert event.should_trigger(sample)
    assert {v["key"] for v in cbv.EVENT_VARIABLES[value]} <= set(sample) | {"date", "time", "timestamp"}


def test_a_kick_reward_event_can_be_for_one_reward():
    event = ChatEvent(event_type="kick_reward", channel_point_reward_name="hydrate ")
    assert event.should_trigger({"reward_title": "Hydrate"}) and not event.should_trigger({"reward_title": "Dance"})


def test_statistics_know_them():
    assert {"sub_upgrade", "charity", "jewels"} <= set(EVENT_TYPES)
    assert METRICS_BY_KEY["upgrades"].parts == (("sub_upgrade", "count"),)
    assert {"sub_upgrades", "charity", "top_jewels"} <= {c.key for c in CARDS}


ROWS = [
    ({"alert_type": "sub_upgrade", "upgrade_type": "prime", "tier": 1}, "upgrade", "turned their Prime sub into a paid Tier 1 sub", ""),
    ({"alert_type": "sub_upgrade", "upgrade_type": "gift", "gifter_name": "Gia"}, "upgrade", "turned their gifted sub from Gia into a paid sub", ""),
    ({"alert_type": "pay_it_forward", "gifter_name": "Gia"}, "payforward", "is paying forward the sub they got from Gia", ""),
    ({"alert_type": "pay_it_forward", "recipient_name": "Lu"}, "payforward", "is paying forward the sub they got · gift for Lu", ""),
    ({"alert_type": "pay_it_forward"}, "payforward", "is paying forward the sub they got", ""),
    ({"alert_type": "bits_badge", "threshold": 5000}, "bitsbadge", "earned the 5,000 bits badge", ""),
    ({"alert_type": "charity_donation", "charity_name": "Kind Cause", "amount": 10, "currency": "USD"}, "charity", "donated to Kind Cause", "$10.00"),
    ({"alert_type": "bit", "badge_type": "bits", "source": "kick", "amt_cheered": 500, "gift_name": "Rage Quit"}, "kicks", "sent Rage Quit", "500 Kicks"),
    ({"alert_type": "youtube_gift", "gift_name": "Rose", "amount": 100, "combo_count": 3}, "jewels", "sent Rose ×3", "100 Jewels"),
    ({"alert_type": "hype_train_level", "level": 3}, "hype", "reached level 3", ""),
]


@pytest.mark.parametrize("alert,kind,what,amount", ROWS, ids=[f"{r[1]}-{i}" for i, r in enumerate(ROWS)])
def test_feed_rows_read_well_live_and_restored(alert, kind, what, amount):
    name = {} if kind == "hype" else {"username": "Mo"}
    live = feed_row_model({**alert, **name})
    restored = feed_row_model({"type": "", "badge_type": alert["alert_type"], "source": alert.get("source"), **name,
                               "is_restored": True, "stored_alert_data": alert})
    assert feed_kind(alert) == kind and kind in KIND_META
    for row in (live, restored):
        assert (row["kind"], row["what"], row["amount"]) == (kind, what, amount)
    assert live["platform"] == {"kicks": "kick", "jewels": "youtube"}.get(kind, "twitch")


@pytest.mark.parametrize("alert,amount", [
    ({"alert_type": "charity_donation", "charity_name": "Kind Cause", "amount": 10, "currency": "USD"}, "$10.00"),
    ({"alert_type": "youtube_gift", "gift_name": "Rose", "amount": 100}, "100 Jewels"),
])
def test_unused_fields_of_a_stored_alert_do_not_hide_the_amount(alert, amount):
    stored = {"donation_amount": 0.0, "amt_cheered": 0, **alert}  # stored alerts have every field
    row = feed_row_model({"username": "Mo", "badge_type": alert["alert_type"], "is_restored": True, "stored_alert_data": stored})
    assert row["amount"] == amount
