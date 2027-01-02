# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""chat_pulse: chat speeding up, viewers sending the same thing, and the event bus sink."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pytest

from modules import chat_pulse as cp
from modules.connector_core import TriggerType
from modules.connector_triggers import create_trigger
from modules.events import Event
from modules.events.bus import EventBus


class Chat:
    """A chat on a fake clock that remembers what connectors were sent."""

    def __init__(self):
        self.now = 1000.0
        self.events = []
        self.pulse = cp.ChatPulse(clock=lambda: self.now,
                                  emit=lambda p, t, f: self.events.append(dict(f, event_type=t)))

    def say(self, user, text, emotes="", platform="twitch"):
        self.pulse.note(platform, user, text, emotes, user)

    def steady(self, seconds, every):
        end = self.now + seconds
        n = 0
        while self.now < end:
            self.say(f"u{n % 40}", f"message number {n}")
            n += 1
            self.now += every

    def fired(self, trigger):
        return [e for e in self.events if trigger.should_trigger(e)]


@pytest.fixture
def chat():
    return Chat()


def speed(**kw):
    return create_trigger(TriggerType.CHAT_SPEED_UP, "t", "n", **kw)


def combo(**kw):
    return create_trigger(TriggerType.CHAT_COMBO, "t", "n", **kw)


def test_steady_chat_never_counts_as_faster(chat):
    chat.steady(900, every=2.0)
    assert not chat.fired(speed(times_faster=1.5, min_per_minute=12))


def test_burst_fires_once_and_again_after_it_calms_down(chat):
    chat.steady(300, every=6.0)  # 10 a minute
    chat.steady(20, every=0.25)  # 240 a minute
    trigger = speed()
    fired = chat.fired(trigger)
    assert len(fired) == 1
    assert fired[0]["times_faster"] >= 3 and fired[0]["messages_per_minute"] >= 20
    assert fired[0]["normal_per_minute"] == pytest.approx(10, abs=1.5)
    chat.steady(400, every=6.0)
    chat.steady(20, every=0.25)
    assert len(chat.fired(trigger)) == 2


def test_a_burst_right_after_starting_has_nothing_to_compare_with(chat):
    chat.steady(20, every=0.25)
    assert not chat.fired(speed())


def test_burst_out_of_silence_fires(chat):
    chat.now += 600
    chat.steady(10, every=0.5)
    assert len(chat.fired(speed())) == 1


def test_every_trigger_uses_its_own_limits(chat):
    chat.steady(300, every=6.0)
    chat.steady(20, every=1.0)  # 60 a minute, 6 times faster
    assert len(chat.fired(speed(times_faster=4))) == 1
    assert not chat.fired(speed(times_faster=20))
    assert not chat.fired(speed(min_per_minute=200))


def test_speed_settings_are_kept_in_range():
    t = speed(times_faster="junk", min_per_minute=1)
    assert (t.times_faster, t.min_per_minute) == (3.0, cp.MIN_RATE)


def test_combo_fires_on_the_viewer_who_completes_it(chat):
    for n in range(8):
        chat.say(f"v{n}", "KEKW")
        chat.now += 1
    fired = chat.fired(combo(viewers=5))
    assert len(fired) == 1
    assert fired[0]["username"] == "v4" and fired[0]["text"] == "KEKW" and fired[0]["viewers"] == 5


def test_one_viewer_spamming_is_not_a_combo(chat):
    for _ in range(30):
        chat.say("spammer", "KEKW KEKW")
        chat.now += 0.2
    assert not chat.fired(combo(viewers=2))


def test_combo_needs_viewers_within_its_seconds(chat):
    for n in range(5):
        chat.say(f"v{n}", "gg")
        chat.now += 5
    assert not chat.fired(combo(viewers=5, seconds=15))
    assert len(chat.fired(combo(viewers=5, seconds=30))) == 1


def test_combo_mixes_platforms_and_can_watch_one_word(chat):
    chat.say("a", "Pog", platform="twitch")
    chat.say("a", "pog!", platform="kick")
    chat.say("a", "POG", platform="kick")
    chat.say("b", "pog", platform="youtube")
    assert len(chat.fired(combo(viewers=3, text="POG"))) == 1
    assert not chat.fired(combo(viewers=2, text="other"))


@pytest.mark.parametrize("message,emotes,expected", [
    ("KEKW KEKW kekw", "", ["KEKW"]),
    ("lets go", "", ["lets go"]),
    ("that was great LUL", "LUL", ["LUL", "that was great LUL"]),
    ("LUL", "LUL", ["LUL"]),
    ("!join please", "", []),
    ("", "", []),
    ("x" * 60, "", []),
])
def test_combo_texts(message, emotes, expected):
    assert cp.combo_texts(message, emotes) == expected


def test_remembered_texts_stay_limited(chat):
    for n in range(cp._MAX_COMBO_KEYS * 3):
        chat.say("u", f"different {n}")
        chat.now += 0.01
    assert len(chat.pulse._combos) <= cp._MAX_COMBO_KEYS


def test_sink_counts_chat_but_not_own_hidden_or_other_events(monkeypatch):
    seen = []
    monkeypatch.setattr(cp, "get_chat_pulse", lambda: type("P", (), {"note": staticmethod(lambda *a: seen.append(a))}))
    bus = EventBus()
    bus.register(cp.ChatPulseSink())
    connector = {"connector": {"events": [{"event_type": "twitch_chat_message", "emotes": "LUL"}]}}
    bus.publish(Event("twitch", "chat", username="Ann", user_id="7", message="hi LUL", payloads=dict(connector)))
    bus.publish(Event("kick", "chat", username="Bot", message="own message"))
    bus.publish(Event("twitch", "chat", username="Bad", message="spam", payloads=dict(connector), blocked=True))
    bus.publish(Event("twitch", "follow", username="Bob", payloads=dict(connector)))
    # A chat combo sent while a message is handled comes by with that message's own event.
    bus.publish(Event("twitch", "chat", username="Ann", user_id="7", message="hi LUL",
                      payloads={"connector": {"events": [{"event_type": "chat_combo"}]}}))
    assert seen == [("twitch", "7", "hi LUL", "LUL", "Ann")]


@pytest.mark.parametrize("platform", ["twitch", "youtube", "kick"])
def test_a_combo_sent_while_a_message_is_handled_is_sent_once(monkeypatch, platform):
    """Twitch handles chat inside event_scope: the combo's connector event joins the message's event."""
    from modules.events import context as bus_module

    combos = []
    monkeypatch.setattr(cp, "get_chat_pulse", lambda: pulse)
    bus = EventBus()
    bus.register(cp.ChatPulseSink())

    def emit(origin, kind, fields):
        event = bus_module.current_event()
        combos.append(kind)
        bus.deliver(event, {"connector": {"events": [{"event_type": kind}]}})

    pulse = cp.ChatPulse(emit=emit, show=lambda fields: None)
    for viewer in ("Ann", "Bob"):
        event = Event(platform, "chat", username=viewer, user_id=viewer, message="gg", payloads={})
        with bus_module.event_scope(event):
            bus.deliver(event, {"connector": {"events": [{"event_type": f"{platform}_chat_message"}]}})
    assert combos == ["chat_combo"]


def test_a_long_combo_remembers_who_joined_in(chat):
    """KITCUP-5: after more than a minute the same viewer still says when they joined in before."""
    for i in range(70):  # 35 viewers taking turns, one message every two seconds
        chat.say(f"v{i % 35}", "KEKW", "KEKW")
        chat.now += 2
    combos = [e for e in chat.events if e["event_type"] == "chat_combo"]
    assert [e["own_age"] for e in combos[:34]] == [None] * 34
    assert {e["own_age"] for e in combos[34:]} == {70.0}
    # After a quiet minute it is a new combo: nobody has joined in yet.
    chat.now += 61
    chat.say("v1", "KEKW", "KEKW")
    chat.say("v2", "KEKW", "KEKW")
    assert chat.events[-1]["own_age"] is None and chat.events[-1]["viewers"] == 2


def test_viewers_remembered_for_a_long_combo_stay_limited(chat, monkeypatch):
    monkeypatch.setattr(cp, "_MAX_BEFORE", 20)
    for i in range(400):
        chat.say(f"v{i}", "GG")
        chat.now += 1
    assert len(chat.pulse._combos["gg"]["before"]) <= 21


def test_several_emotes_in_one_message_are_not_shown_as_text(monkeypatch):
    """KITCUP-17: overlays get each emote, connectors also the whole message."""
    sent, shown = [], []
    pulse = cp.ChatPulse(clock=lambda: 5.0, emit=lambda p, t, f: sent.append(f["text"]), show=lambda f: shown.append((f["text"], f["emote"])))
    for user in ("a", "b"):
        pulse.note("twitch", user, "KEKW LUL", "KEKW,LUL", user)
    assert sent == ["KEKW", "LUL", "KEKW LUL"]
    assert shown == [("KEKW", True), ("LUL", True)]
    for user in ("c", "d"):
        pulse.note("twitch", user, "so good LUL", "LUL", user)
    assert ("so good LUL", False) in shown
