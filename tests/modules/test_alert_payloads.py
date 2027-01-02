# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Alerts reach overlays with the field names the rule editor offers, on both alert systems.

The payloads come from the platforms' own handlers (the contract tests' harness), so a field the
editor lists but live alerts never send fails here.
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import test_events__contracts as platforms  # noqa: E402
import test_events__twitch_contracts as twitch_contracts  # noqa: E402

from modules import alertutils, twitch as tw  # noqa: E402
from modules.alert_payloads import alert_kind, with_common_names  # noqa: E402
from modules.spore_studio import preview_mocks  # noqa: E402
from modules.spore_studio.data_source_registry import ALERT_TYPES, get_data_source_registry  # noqa: E402
from modules.spore_studio.event_registry import PLUMBING_FIELDS, get_event  # noqa: E402

capture, api, _quiet_side_hooks = twitch_contracts.capture, twitch_contracts.api, twitch_contracts._quiet_side_hooks
kick, donations = platforms.kick, platforms.donations

KINDS = [row["id"] for row in ALERT_TYPES]
# A running train has no one viewer behind it.
NO_VIEWER = {"hype_train"}


def offered(event: str, kind: str) -> set:
    """The fields the editor offers for *kind* alerts of *event*, apart from the pictures."""
    return {f["key"] for f in get_event(event)["payload"]
            if (not f.get("alert_types") or kind in f["alert_types"]) and f["key"] not in PLUMBING_FIELDS
            and not f.get("picture")  # added on the way out of the app: see the test on pictures
            and f["key"] not in ("duration", "gif_name", "hold_queue_only")
            and not (f["key"] == "username" and kind in NO_VIEWER)}


def _named(name):
    alert = alertutils.AlertObj()
    alert.alert_name, alert.enable_alert = name, True
    return alert


def _twitch_event(msg_id, **fields):
    return twitch_contracts._data(msg_id, **fields)


@pytest.fixture
def real_alerts(api, capture, donations, monkeypatch):
    """kind -> (instant_alert payload, next_alert payload) as Twitch and the tip services send them."""
    monkeypatch.setattr(alertutils, "fetch_point_alert", lambda rid: _named("Hydrate"))
    monkeypatch.setattr(alertutils, "fetch_streak_alert", lambda n: _named("Streak"))
    monkeypatch.setattr(alertutils, "fetch_hype_train_alert", lambda level, record=False: _named("Train"))
    monkeypatch.setattr(tw, "_twitch_alerts_enabled", lambda: True)
    monkeypatch.setattr(tw, "_gift_duration_at_emit", lambda alert: 0, raising=False)
    registry = MagicMock()
    registry.was_new_sub_alerted_recently.return_value = False
    from modules import twitch_subscriber_registry

    monkeypatch.setattr(twitch_subscriber_registry, "get_subscriber_registry", lambda: registry)

    def run(kind, start):
        capture.raw.clear()
        asyncio.run(start())
        instant, queued = capture.raw.get("instant_alert"), capture.raw.get("next_alert")
        assert instant and queued, f"{kind}: nothing sent ({sorted(capture.raw)})"
        return with_common_names(instant[-1]), with_common_names(queued[-1])

    def handler(name):
        method, build = twitch_contracts.SCENARIOS[name]
        return lambda: getattr(api, method)(build())

    async def donation():
        from modules import donation_alerts

        donation_alerts.emit_donation_alert(username="Ann", amount="5", currency="usd", message="hi",
                                            source="streamlabs", event_id="sl-9")

    notice = dict(chatter_user_name="Bob", chatter_user_id="7", chatter_user_login="bob", chatter_is_anonymous=False)
    out = {
        "follow": run("follow", handler("follow")),
        "raid": run("raid", handler("raid")),
        "bit": run("bit", handler("cheer")),
        "point": run("point", handler("points")),
        "giftsub": run("giftsub", handler("gift_bomb")),
        "donation": run("donation", donation),
        "sub": run("sub", lambda: api.on_chat_notification(_twitch_event(
            "sb1", notice_type="sub", system_message="Bob subscribed with Prime", color="", badges=None,
            message=SimpleNamespace(text="hello", fragments=None), message_id="n0",
            sub=SimpleNamespace(sub_tier="1000", is_prime=True, duration_months=1), **notice))),
        "resub": run("resub", lambda: api.on_resub(_twitch_event(
            "rs1", user_name="Ada", user_login="ada", user_id="9", tier="2000", cumulative_months=12,
            streak_months=3, duration_months=1, message=SimpleNamespace(text="hey", emotes=None)))),
        "streak": run("streak", lambda: api.on_chat_notification(_twitch_event(
            "st1", notice_type="watch_streak", system_message="Bob watched 5 streams in a row",
            message=SimpleNamespace(text="", fragments=None), color="", badges=None, message_id="n1",
            watch_streak=SimpleNamespace(streak_count=5, channel_points_awarded=450), **notice))),
        "hype_train": run("hype_train", lambda: api.on_hype_train_start(
            twitch_contracts.SCENARIOS["hype_start"][1]())),
    }
    return out


def test_every_offered_field_is_in_the_real_alert(real_alerts):
    assert set(real_alerts) == set(KINDS)
    missing = {}
    for kind, (instant, queued) in real_alerts.items():
        for event, payload in (("instant_alert", instant), ("next_alert", queued)):
            gone = offered(event, kind) - set(payload)
            if gone:
                missing[(event, kind)] = sorted(gone)
            assert alert_kind(payload) == kind
    assert missing == {}


def test_both_alert_systems_agree_on_the_numbers(real_alerts):
    wanted = {"bit": {"amt_cheered": 100, "quantity": 100}, "giftsub": {"gift_qty": 5, "quantity": 5},
              "donation": {"amount": 5, "currency": "USD"}, "raid": {"raider_count": 25, "quantity": 25},
              "resub": {"cumulative_months": 12, "tier": 2}, "point": {"alert_name": "Hydrate", "point_cost": 500},
              "sub": {"is_prime": True, "tier": 1}, "hype_train": {"level": 2, "total": 500},
              "streak": {"streak_count": 5, "channel_points_awarded": 450}}
    for kind, values in wanted.items():
        for payload in real_alerts[kind]:
            assert {k: payload[k] for k in values} == values, kind
            assert payload["platform"] == ("streamlabs" if kind == "donation" else "twitch")


@pytest.mark.parametrize("kind", KINDS)
def test_preview_samples_have_the_real_alerts_fields(real_alerts, kind):
    instant, queued = real_alerts[kind]
    for system, real in (("instant", instant), ("queue", queued)):
        sample = preview_mocks.build_typed_alert_payload(system, kind)
        rule_fields = offered("next_alert" if system == "queue" else "instant_alert", kind)
        assert rule_fields <= set(sample), system
        # Nothing a rule could read in the preview and then miss live (the sample train is
        # part-way through a level, which also sends its progress).
        assert set(sample) - set(real) <= {"queue_seq", "username", "goal", "progress", "images"}, system
        assert alert_kind(sample) == kind
        for key in rule_fields - {"timestamp"}:
            same = (int, float) if isinstance(real[key], (int, float)) else (type(real[key]), str, type(None))
            assert isinstance(sample[key], same), (system, key, sample[key], real[key])


@pytest.mark.parametrize("kind", KINDS)
def test_every_offered_picture_can_come_with_the_alert(kind):
    from modules import alert_images

    for system, event in (("instant", "instant_alert"), ("queue", "next_alert")):
        pictures = {f["key"] for f in get_event(event)["payload"]
                    if f.get("picture") and (not f.get("alert_types") or kind in f["alert_types"])}
        sample = preview_mocks.build_typed_alert_payload(system, kind).get("images") or {}
        assert {"images." + name for name in sample} <= pictures <= {"images." + name for name in alert_images.KINDS}


@pytest.mark.parametrize("scenario,kind", [("sub", "sub"), ("resub", "resub"), ("gift", "giftsub"), ("host", "raid"),
                                           ("follow", "follow"), ("kicks", "bit")])
def test_kick_alerts_use_the_same_names(kick, capture, scenario, kind):
    what, info = platforms.KICK_SCENARIOS[scenario]
    kick.handle(what, dict(info))
    for sink in ("instant_alert", "next_alert"):
        payload = with_common_names(capture.raw[sink][-1])
        assert alert_kind(payload) == kind and payload["platform"] == "kick"
        number = {"resub": ("cumulative_months", 4), "giftsub": ("gift_qty", 3), "raid": ("raider_count", 20),
                  "bit": ("amt_cheered", 50)}.get(kind)
        if number:
            assert payload[number[0]] == number[1]


def test_live_values_only_name_fields_alerts_have():
    keys = get_data_source_registry()["alert_payload_keys"]
    known = {f["key"] for f in get_event("next_alert")["payload"]}
    assert set(keys.values()) <= known


# --------------------------------------------------------------------- the way out of the app
# (the queue's own: test_alert_processor.test_process_alert_sends_the_names_rules_use)


def test_instant_alerts_send_the_common_names(monkeypatch):
    from modules import web_engine

    sent = []
    engine = SimpleNamespace(_with_alert_media=lambda d: d, _with_alert_images=lambda d: d,
                             safe_emit=lambda name, data: sent.append((name, data)) or True)
    web_engine.WebEngine.instant_alert(engine, {"type": "donation", "username": "Ann", "donation_amount": 5})
    ((name, data),) = sent
    assert name == "instant_alert" and data["amount"] == 5 and data["alert_type"] == "donation"


# --------------------------------------------------------------------- with_common_names


def test_existing_names_keep_their_values_and_the_input_is_not_changed():
    payload = {"type": "cheer", "amt_cheered": 100, "quantity": 7, "username": "B"}
    out = with_common_names(payload)
    assert out == {**payload, "alert_type": "cheer"}
    assert "alert_type" not in payload


def test_zero_and_empty_fields_of_a_queued_alert_are_filled():
    out = with_common_names({"alert_type": "raid", "raider_count": 12, "quantity": 0})
    assert out["quantity"] == 12
    out = with_common_names({"alert_type": "raid", "raider_count": 0})
    assert out["quantity"] == 0


def test_only_the_alerts_own_kind_is_filled():
    out = with_common_names({"alert_type": "follow", "donation_amount": 0, "raider_count": 4})
    assert "amount" not in out and "quantity" not in out


@pytest.mark.parametrize("value", [None, "text", 5, []])
def test_anything_else_passes_through(value):
    assert with_common_names(value) is value
    assert alert_kind(value) == ""
