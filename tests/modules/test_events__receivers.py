# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""What each part of the app makes of an event, from the service's message to the overlay page.

Messages start at the wire (the stand-in Twitch server and Kick's own frames), pass the libraries
and handlers, and reach the real receivers in ``_event_app``.
"""

from __future__ import annotations

import json
import sys
import threading
from pathlib import Path
from unittest.mock import MagicMock

import pytest

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from modules import alert_processor, alert_rules, alertutils, chatbot, database_manager  # noqa: E402
from modules import event_simulator, kick_service as ks, web_engine  # noqa: E402
from modules import giveaway_manager, poll_manager, twitch as tw, twitch_moderators, twitch_subscriber_registry  # noqa: E402

from _event_app import App, start_server  # noqa: E402
from _service_payloads import payloads  # noqa: E402
from _twitch_wire import wait_until  # noqa: E402
from test_events__contracts import YOUTUBE_SCENARIOS, donations, youtube  # noqa: E402,F401
from test_twitch__wire import _alert, _quiet_side_hooks, api, server, wire  # noqa: E402,F401

FRAMES = payloads("kick")["frames"]


@pytest.fixture(scope="module")
def engine(tmp_path_factory):
    running = start_server(str(tmp_path_factory.mktemp("templates")))
    yield running
    running.stop()


@pytest.fixture
def app(engine, monkeypatch, tmp_path):
    a = App(engine, monkeypatch, tmp_path)
    yield a
    a.close()


@pytest.fixture
def kick(app, monkeypatch):
    store = {}
    monkeypatch.setattr(database_manager, "set_data", lambda path, data: store.update({path: data}) or True)
    monkeypatch.setattr(database_manager, "get_data_checked", lambda path: (store.get(path), True))
    service = ks.KickService()
    service.load()

    def send(name, **data):
        frame = dict(FRAMES[name])
        frame["data"] = json.dumps(dict(json.loads(frame["data"]), **data))
        service.on_frame(json.dumps(frame))

    service.send = send
    yield service
    settle_kick()


def settle_kick():
    """Wait for the chatbot's work on Kick events: it has a thread of its own."""
    from modules.events.lanes import get_lane

    get_lane("kick").submit(lambda: None).result(10)


@pytest.fixture
def capture(app, monkeypatch):
    """The Twitch fixtures of the other tests install their fakes here; these get the real app."""
    monkeypatch.setattr(tw, "_alert_user_message_cache", {})
    monkeypatch.setattr(tw, "_cheer_bits_cache", {})
    monkeypatch.setattr(tw, "_twitch_alerts_enabled", lambda: True)
    monkeypatch.setattr(tw, "get_chatbot_manager", lambda: app.chatbot)
    monkeypatch.setattr(chatbot, "is_own_chat_message", lambda uid, msg: False)
    for module, getter in ((giveaway_manager, "get_giveaway_manager"), (poll_manager, "get_poll_manager"),
                           (twitch_subscriber_registry, "get_subscriber_registry")):
        fake = MagicMock()
        for name in ("try_register_entry", "try_moderator_start", "try_register_vote", "has_pending"):
            getattr(fake, name).return_value = False
        monkeypatch.setattr(module, getter, lambda fake=fake: fake)

    async def no_moderator(*args, **kwargs):
        return False

    monkeypatch.setattr(twitch_moderators, "resolve_is_moderator_async", no_moderator)
    for name in ("follow", "raid", "cheer", "giftsub"):
        monkeypatch.setattr(alertutils, f"fetch_{name}_alert", lambda *a, name=name: _alert(name))
    return app


def _event_ids(app, connector_type):
    """The event ids the overlay page, queue, activity feed and connector got for one event."""
    (instant,), (alert,), (row,), (run,) = (
        app.page.got("instant_alert"), app.queued(), app.feed(), app.ran(connector_type))
    return [instant["event_id"], alert.event_id, row["event_id"], run["event_id"]]


def _counted(app):
    """What Statistics logged, without its own rows for connectors that ran and for who got a gift."""
    return [tuple(row) for row in app.counted() if row[1] not in ("connector", "giftsub_received")]


KICK = {
    "gifted_subs": ("kick_gift_subscription", "giftsub", "gift_qty", 50, ("MorelSupport", "giftsub", 50)),
    "host": ("kick_host", "raid", "raider_count", 12, ("ButtonBud", "raid", 12)),
    "subscription": ("kick_subscription", "resub", "resub_month", 14, ("ChanterElla", "resub", 14)),
    "kicks_gifted": ("kick_kicks_gifted", "bit", "amt_cheered", 500, ("EnokiEcho", "kicks", 500)),
}


@pytest.mark.parametrize("name", sorted(KICK))
def test_a_kick_event_reaches_every_part_of_the_app(app, kick, name):
    connector_type, alert_type, number, value, row = KICK[name]
    app.connect(connector_type)
    kick.send(name)
    assert len(set(_event_ids(app, connector_type))) == 1
    (alert,) = app.queued()
    assert (alert.alert_type, getattr(alert, number)) == (alert_type, value)
    assert _counted(app) == [row]
    if name == "gifted_subs":
        assert [r[0] for r in app.counted() if r[1] == "giftsub_received"] == ["a_viewer", "b_viewer", "c_viewer"]
    assert app.bingo.events == [connector_type]


TWITCH = {
    "channel.follow@2": ("twitch_follow", "follow", "username", "Cool_User", ("Cool_User", "follow", 0)),
    "channel.raid@1": ("twitch_raid", "raid", "raider_count", 9001, ("Cool_User", "raid", 9001)),
    "channel.subscription.gift@1": ("twitch_giftsub", "giftsub", "gift_qty", 2, ("Cool_User", "giftsub", 2)),
    "channel.subscription.message@1": ("twitch_resub", "resub", "resub_month", 15, ("Cool_User", "resub", 15)),
}


@pytest.mark.parametrize("key", sorted(TWITCH))
def test_a_twitch_event_reaches_every_part_of_the_app(app, wire, key):  # noqa: F811
    connector_type, alert_type, number, value, row = TWITCH[key]
    app.connect(connector_type)
    wire.notify(key)
    assert len(set(_event_ids(app, connector_type))) == 1
    (alert,) = app.queued()
    assert (alert.alert_type, getattr(alert, number)) == (alert_type, value)
    assert _counted(app) == [row]
    assert app.bingo.events == [connector_type]


def test_a_repeated_twitch_message_changes_nothing_anywhere(app, wire):  # noqa: F811
    app.connect("twitch_follow")
    wire.notify("channel.follow@2", message_id="same")
    wire.server.notify("channel.follow@2", message_id="same")
    wire.notify("channel.unban@1")  # comes after it, so the repeat was handled by now
    assert len(app.queued()) == len(app.feed()) == len(app.ran("twitch_follow")) == len(_counted(app)) == 1
    assert len(app.page.got("instant_alert")) == 1


@pytest.mark.parametrize("scenario,alert_type,number,value", [
    ("gift", "giftsub", "gift_qty", 5), ("superchat", "donation", "donation_amount", 5.0),
    ("milestone_12", "resub", "resub_month", 12), ("sponsor", "sub", "username", "Viewer")])
def test_a_youtube_event_reaches_the_queue_feed_and_overlays(app, youtube, scenario, alert_type, number, value):  # noqa: F811
    youtube._route_live_chat_message(YOUTUBE_SCENARIOS[scenario])
    (alert,), (row,), (instant,) = app.queued(), app.feed(), app.page.got("instant_alert")
    assert (alert.alert_type, getattr(alert, number)) == (alert_type, value)
    assert alert.event_id == row["event_id"] == instant["event_id"]


def test_a_donation_reaches_every_part_once(app, donations):  # noqa: F811
    for _ in range(2):  # services repeat a tip after a reconnect
        donations.emit_donation_alert(username="Ann", amount="5", currency="usd", message="hi", source="streamlabs",
                                      event_id="sl-1")
    (alert,), (row,), (instant,) = app.queued(), app.feed(), app.page.got("instant_alert")
    assert (alert.alert_type, alert.donation_amount) == ("donation", 5.0)
    assert alert.event_id == row["event_id"] == instant["event_id"]
    assert [c[:2] for c in _counted(app)] == [("Ann", "donation")]


def test_a_big_kick_gift_is_one_alert_and_every_viewer_is_counted(app, kick):
    app.connect("kick_gift_subscription")
    kick.send("gifted_subs_first_part")
    kick.send("gifted_subs_second_part")
    assert len(app.queued()) == len(app.feed()) == len(app.ran("kick_gift_subscription")) == 1
    assert [tuple(r) for r in app.counted() if r[1] != "connector"] == [
        ("MorelSupport", "giftsub", 150), ("d_viewer", "giftsub_received", 1), ("e_viewer", "giftsub_received", 1)]


def test_kicks_are_called_kicks_in_the_feed_also_after_a_restart(app, kick):
    from modules.uiwindows.activity_feed import convert_stored_alert_to_feed_format

    kick.send("kicks_gifted")
    (row,), (alert,) = app.feed(), app.queued()
    restored = convert_stored_alert_to_feed_format(alertutils.alert_state_manager.get_stored_alert_by_id(alert.alert_id))
    for shown in (row["row"], restored["row"]):
        assert (shown["kind"], shown["what"], shown["amount"]) == ("kicks", "sent Rage Quit", "500 Kicks")


def test_a_kick_reward_without_an_alert_shows_and_can_be_replayed(app, kick):
    app.connect("kick_reward")
    kick.send("reward_redeemed")
    (row,), (instant,), (run,) = app.feed(), app.page.got("instant_alert"), app.ran("kick_reward")
    assert (row["row"]["kind"], row["source"], run["reward_title"]) == ("points", "kick", "Hydrate")
    assert app.queued() == [] and _counted(app) == [("LilTruffle", "point_redeem", 0)]
    assert row["event_id"] == instant["event_id"] == run["event_id"]
    assert alertutils.replay_alert(row["alert_id"])["reason"] == "instant_only"


def test_a_row_without_a_stored_alert_offers_no_replay(app, kick):
    kick.settings.alerts_enabled = False
    kick.send("kicks_gifted")
    (row,) = app.feed()
    assert not row.get("alert_id") and row["row"]["alert_id"] is None and app.queued() == []


def test_a_test_tip_does_everything_except_count(app, donations):  # noqa: F811
    app.connect("donation")
    for _ in range(2):
        donations.emit_donation_alert(username="Kevin", amount=5, currency="USD", source="streamlabs", event_id="t", is_test=True)
    assert len(app.queued()) == len(app.feed()) == len(app.ran("donation")) == len(app.page.got("instant_alert")) == 2
    assert _counted(app) == []


# ---------------------------------------------------------------------- chat


def test_a_slow_command_doesnt_hold_up_kick(app, kick, monkeypatch):
    go_on = threading.Event()
    seen = []
    monkeypatch.setattr(app.chatbot, "process_chat_message", lambda msg: (go_on.wait(10), seen.append(msg["message"]))[1])
    kick.send("chat", content="!slow")
    kick.send("chat", id="second", content="!next")
    kick.send("host")
    assert len(app.queued()) == 1 and len(app.page.got("new-message")) == 2 and seen == []
    go_on.set()
    settle_kick()
    assert seen == ["!slow", "!next"]  # one after the other, in order


def test_the_apps_own_kick_message_runs_no_command(app, kick, monkeypatch):
    ran = []
    monkeypatch.setattr(app.chatbot, "process_chat_message", lambda msg: ran.append(msg["message"]))
    kick._note_sent("!hi there")
    kick.send("chat", content="!hi there")
    settle_kick()
    assert ran == [] and len(app.page.got("new-message")) == 1


def test_an_emote_in_kick_chat_makes_a_combo(app, kick):
    app.connect("chat_combo")
    for n in (1, 2):
        kick.send("chat", id=f"c{n}", content=f"[emote:1:KEKW] a long message that nobody else would ever type like this {n}",
                  sender={"id": n, "username": f"u{n}", "identity": {}})
    (combo,) = app.page.got("chat_combo")
    assert (combo["text"], combo["viewers"], combo["emote"]) == ("KEKW", 2, True)


def test_a_chat_command_shows_on_the_overlay_and_gets_an_answer(app, kick, monkeypatch):
    monkeypatch.setattr(app.chatbot, "process_chat_message",
                        lambda msg: ("Hi Mossy_Cap", None, ["kick"]) if msg["message"] == "!hi" else None)
    kick.send("chat", content="!hi")
    (shown,) = app.page.got("new-message")
    assert (shown["platform"], shown["username"], shown["message"]) == ("kick", "Mossy_Cap", "!hi")
    wait_until(lambda: app.said, what="the reply")
    assert app.said == [("Hi Mossy_Cap", ["kick"])]
    assert [c[:2] for c in _counted(app)] == [("Mossy_Cap", "chat_message")]
    assert [c[2:] for c in app.bingo.chat] == [("Mossy_Cap", "!hi")]


def test_a_message_deleted_on_kick_is_taken_off_the_overlay(app, kick):
    kick.send("chat")
    kick.send("message_deleted")
    kick.send("message_deleted")  # sent again
    kick.send("user_banned")
    (shown,) = app.page.got("new-message")
    deleted, timeout = app.page.got("message_moderation")
    assert deleted["actions"]["delete"]["message_id"] == shown["id"]
    assert timeout["actions"]["timeout"]["user_name"] == "PuffballPete"
    assert app.queued() == app.feed() == []
    assert [c[:2] for c in _counted(app)] == [("Mossy_Cap", "chat_message")]


def test_a_hidden_message_reaches_only_connectors_and_is_marked(app, wire, monkeypatch):  # noqa: F811
    acted = []

    async def enforce(verdict, message):
        acted.append((verdict.action, message["message"]))
        return True

    monkeypatch.setattr(app.moderation, "enforce", enforce)
    app.moderation.settings.enabled = app.moderation.settings.words.enabled = True
    app.moderation.settings.words.words = "buy followers"
    app.connect("twitch_chat_message")
    chat = {"badges": [], "message": {"text": "buy followers now", "fragments": []}}
    wire.notify("channel.chat.message@1", **chat)
    (run,) = app.ran("twitch_chat_message")
    assert run["blocked"] is True and len(acted) == 1
    assert app.page.got("new-message") == [] and _counted(app) == [] and app.bingo.chat == [] and app.said == []


# ---------------------------------------------------------------------- alert rules and playback


def _queue_all(app):
    """Take the alerts off the queue the way playback does."""
    out = []
    while True:
        with alert_processor._ALERT_QUEUE_LOCK:
            alert = alert_processor._pop_next_locked()
        if alert is None:
            return out
        out.append(alert)


def test_alert_rules_judge_a_kick_gift_by_its_own_number(app, kick):
    app.rules.types["giftsub"] = alert_rules.TypeRules(min_amount=100)
    kick.send("gifted_subs")
    kick.send("gifted_subs_first_part")
    assert [a.gift_qty for a in app.queued()] == [150]
    assert len(app.feed()) == 2  # a rule only keeps the alert from playing


def test_rules_for_bits_also_count_for_kicks(app, kick):
    app.rules.types["bit"] = alert_rules.TypeRules(enabled=False)
    kick.send("kicks_gifted")
    assert app.queued() == [] and len(app.feed()) == 1


def test_a_replay_shows_the_numbers_of_the_event(app, kick):
    app.connect("kick_gift_subscription")
    kick.send("gifted_subs")
    (alert,) = _queue_all(app)
    assert alertutils.replay_alert(alert.alert_id)["ok"]
    (again,) = app.queued()
    assert (again.is_replay, again.gift_qty, again.username) == (True, 50, "MorelSupport")
    assert len(app.ran("kick_gift_subscription")) == len(app.feed()) == len(_counted(app)) == 1


@pytest.fixture
def playing(app, monkeypatch):
    """The real playback thread, with the overlay page answering as the alert overlay."""
    done = threading.Event()
    monkeypatch.setattr(alert_processor, "is_shutdown_in_progress", done.is_set)
    monkeypatch.setattr(web_engine, "ALERTS_PAUSED", False)
    monkeypatch.setattr(web_engine, "ALERT_PLAYING", False)
    thread = threading.Thread(target=alert_processor.alert_queue, daemon=True)
    thread.start()
    yield app
    done.set()
    alert_processor.wake_alert_queue()
    web_engine.abort_alert_playback("test_done")
    thread.join(10)
    assert not thread.is_alive()


def test_alerts_play_one_after_the_other_as_the_overlay_finishes_them(playing, kick):
    app = playing
    kick.send("gifted_subs")
    kick.send("host")
    wait_until(lambda: app.page.got("next_alert"), what="the first alert")
    (first,) = app.page.got("next_alert")
    assert first["gift_qty"] == 50
    answer = {"queue_seq": first["queue_seq"], "route": "alerts"}
    app.page.client.emit("alert_playing", answer)
    app.page.client.emit("alert_complete", answer)
    wait_until(lambda: len(app.page.got("next_alert")) == 2, what="the second alert")
    second = app.page.got("next_alert")[1]
    assert second["raider_count"] == 12 and second["queue_seq"] > first["queue_seq"]


# ---------------------------------------------------------------------- pretend events


def test_simulated_events_stay_out_of_the_real_numbers(app, monkeypatch):
    for event_type in ("twitch_raid", "twitch_chat_message"):
        app.connect(event_type)
    simulator = event_simulator.Simulator()
    monkeypatch.setattr(event_simulator, "RELOAD_WAIT_S", 0.1)
    monkeypatch.setattr(event_simulator, "why_not", lambda: "")
    monkeypatch.setattr(simulator, "_wait_for_alerts", lambda: None)
    script = {"name": "t", "steps": [
        {"kind": "raid", "name": "Pretender", "amount": 30, "message": "", "wait": 0},
        {"kind": "chat", "name": "Pretender", "amount": 1, "message": "!hi", "wait": 0}]}
    assert simulator.start(script, speed=100) == (True, "")
    wait_until(lambda: not simulator.running, what="the script")
    assert [m["message"] for m in app.page.got("new-message")] == ["!hi"]
    assert [a["username"] for a in app.page.got("instant_alert")] == ["Pretender"]
    assert app.feed() == [] and _counted(app) == [] and app.said == [] and app.bingo.events == []
    assert not any(app.ran(t) for t in list(app.connectors.connectors))


# ---------------------------------------------------------------------- the stream itself


def test_going_live_and_offline_opens_and_closes_the_stream(app, wire):  # noqa: F811
    app.connect("twitch_stream_online")
    wire.notify("stream.online@1")
    assert app.streams.is_live() and len(app.ran("twitch_stream_online")) == 1
    wire.notify("channel.update@2")
    session = app.streams.snapshot()
    assert [(c["title"], c["category"]) for c in session["changes"]] == [("Best Stream Ever", "Grand Theft Auto")]
    wire.notify("stream.offline@1")
    assert not app.streams.is_live()
    assert app.streams.snapshot()["ended"] and app.streams.snapshot()["platforms"] == ["twitch"]
