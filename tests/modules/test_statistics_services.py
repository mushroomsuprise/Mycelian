# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Which services the statistics show."""

from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pytest  # noqa: E402

import modules.connection_status_tracker as tracker  # noqa: E402
import modules.dataobjects as dataobjects  # noqa: E402
import modules.kick_service as kick_service  # noqa: E402
import modules.retroapi as retroapi  # noqa: E402
import modules.statistics_services as services  # noqa: E402


@pytest.fixture(autouse=True)
def fresh():
    services.forget()
    yield
    services.forget()


@pytest.fixture
def world(monkeypatch):
    """Nothing is set up; tests switch services on."""
    w = SimpleNamespace(twitch=SimpleNamespace(auth_token="", refresh_token=""),
                        youtube=SimpleNamespace(access_token="", refresh_token=""),
                        kick=SimpleNamespace(can_read=lambda: False, enabled=False, signed_in=lambda: False),
                        retro=SimpleNamespace(username="", api_key=""), twitch_keys=False, configured=set())
    monkeypatch.setattr(dataobjects, "state_manager",
                        SimpleNamespace(get_twitch_data=lambda: w.twitch, get_youtube_data=lambda: w.youtube))
    monkeypatch.setattr(tracker, "twitch_configured", lambda: w.twitch_keys)
    monkeypatch.setattr(tracker, "service_configured", lambda key: key in w.configured)
    monkeypatch.setattr(kick_service, "get_kick_service", lambda: SimpleNamespace(settings=w.kick))
    monkeypatch.setattr(retroapi, "load_settings", lambda: w.retro)
    return w


def test_nothing_is_connected_at_first(world):
    assert services.connected() == frozenset()


def test_a_service_counts_once_it_is_set_up_and_signed_in(world):
    world.twitch_keys = True
    assert "twitch" not in services.connected()  # keys but no sign-in
    services.forget()
    world.twitch.refresh_token = "r"
    world.youtube.access_token = "a"
    world.kick.can_read = lambda: True
    world.retro.username, world.retro.api_key = "ann", "k"
    world.configured = {"steam", "streamlabs"}
    assert services.connected() == {"twitch", "youtube", "kick", "retro", "steam", "streamlabs"}


def test_kick_counts_with_a_sign_in_only_while_it_is_on(world):
    world.kick.signed_in = lambda: True
    assert "kick" not in services.connected()
    services.forget()
    world.kick.enabled = True
    assert "kick" in services.connected()


def test_a_check_that_fails_counts_as_not_connected(world):
    del world.twitch.auth_token, world.twitch.refresh_token
    world.twitch_keys = True
    world.kick = None
    world.youtube.access_token = "a"
    assert services.connected() == {"youtube"}


def test_the_answer_is_remembered_for_a_few_seconds(world):
    now = [100.0]
    assert services.connected(lambda: now[0]) == frozenset()
    world.youtube.access_token = "a"
    now[0] += services.KEEP_S - 1
    assert services.connected(lambda: now[0]) == frozenset()
    now[0] += 2
    assert services.connected(lambda: now[0]) == {"youtube"}


def test_names_keep_their_order():
    assert services.names({"kick", "twitch"}) == ["Twitch", "Kick"]


def test_events_of_services_that_are_not_connected_are_left_out():
    assert services.left_out({"twitch", "streamlabs"}) == ("youtube", "kick", "streamelements")


def test_events_of_an_unknown_service_stay_unless_twitch_is_left_out():
    have = {"twitch", "kick"}
    assert "" not in services.left_out(have)
    assert "" not in services.left_out(have, ["twitch"]) and "kick" in services.left_out(have, ["twitch"])
    assert "" in services.left_out(have, ["kick"]) and "twitch" in services.left_out(have, ["kick"])
