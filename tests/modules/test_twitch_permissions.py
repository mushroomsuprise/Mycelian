# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Tests for modules/twitch_permissions.py: the optional permissions of polls, predictions and goals."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
for _path in (str(ROOT), str(ROOT / "tests")):
    if _path not in sys.path:
        sys.path.insert(0, _path)

from types import SimpleNamespace  # noqa: E402

import pytest  # noqa: E402

from modules import notification_engine, twitch, twitch_token_auth  # noqa: E402
from modules import twitch_permissions as perms  # noqa: E402

SCOPE = "channel:manage:polls"


def boom(*_args, **_kwargs):
    raise RuntimeError("down")


@pytest.fixture
def signed_in(monkeypatch):
    """Twitch is connected; ``granted`` holds what the token may do (None: not validated yet)."""
    state = SimpleNamespace(api=SimpleNamespace(is_connected=True, auth_token="token", user=None), granted={SCOPE})
    monkeypatch.setattr(twitch, "get_twitch_api", lambda: state.api)
    monkeypatch.setattr(twitch_token_auth, "token_scopes", lambda token: state.granted)
    return state


def test_granted_and_missing_permission(signed_in):
    assert perms.scope_status(SCOPE, "poll") == "ok"
    signed_in.granted = {"chat:read"}
    assert perms.scope_status(SCOPE, "poll") == "missing"
    signed_in.granted = set()
    assert perms.scope_status(SCOPE, "poll") == "missing"


@pytest.mark.parametrize("api", [None, SimpleNamespace(auth_token="token"), SimpleNamespace(is_connected=False, auth_token="token"),
                                 SimpleNamespace(is_connected=True, auth_token="")])
def test_offline_without_a_working_sign_in(signed_in, api):
    signed_in.api = api
    assert perms.scope_status(SCOPE, "poll") == "offline"


def test_a_token_that_is_not_validated_yet_starts_the_check(signed_in):
    asked = []
    signed_in.granted = None
    assert perms.scope_status(SCOPE, "poll", lambda: asked.append(1)) == "unknown"
    assert asked == [1]
    assert perms.scope_status(SCOPE, "poll") == "unknown"  # the callback is optional


def test_a_failing_check_is_unknown_and_starts_nothing(signed_in, monkeypatch):
    asked = []
    monkeypatch.setattr(twitch_token_auth, "token_scopes", boom)
    assert perms.scope_status(SCOPE, "poll", lambda: asked.append(1)) == "unknown"
    assert asked == []


@pytest.mark.parametrize("status", ["missing", "offline"])
def test_readiness_passes_other_answers_on(signed_in, status):
    assert perms.partner_readiness(status, boom) == status


def test_readiness_checks_an_unknown_permission_again():
    asked = []
    assert perms.partner_readiness("unknown", lambda: asked.append(1)) == "unknown"
    assert asked == [1]


@pytest.mark.parametrize("kind, expected", [
    ("partner", "ok"), ("affiliate", "ok"), (SimpleNamespace(value="affiliate"), "ok"),
    ("", "not_eligible"), (" ", "not_eligible"), (SimpleNamespace(value=""), "not_eligible"),
    (None, "ok"),  # not known: let Twitch decide
])
def test_only_partners_and_affiliates_are_ready(signed_in, kind, expected):
    signed_in.api.user = SimpleNamespace(broadcaster_type=kind)
    assert perms.partner_readiness("ok", boom) == expected


def test_readiness_survives_a_failing_twitch_module(monkeypatch):
    monkeypatch.setattr(twitch, "get_twitch_api", boom)
    assert perms.partner_readiness("ok", boom) == "ok"


def test_sign_in_notice_is_shown_once_per_feature(monkeypatch):
    shown = []
    monkeypatch.setattr(notification_engine, "notify", lambda message, **kw: shown.append((message, kw)))
    perms.ask_to_sign_in_again("Polls need a new permission.", "Sign in again", "polls")
    message, kw = shown[0]
    assert message == "Polls need a new permission." and kw["title"] == "Sign in again"
    assert kw["type"] == "warning" and kw["source"] == "twitch" and "click Connect" in kw["hint"]
    assert kw["dedupe_key"] == "twitch:polls_scope_missing" and kw["dedupe_cooldown_sec"] == 6 * 3600.0
    assert kw["actions"]

    monkeypatch.setattr(notification_engine, "notify", boom)
    perms.ask_to_sign_in_again("x", "y", "polls")  # must not raise


@pytest.mark.parametrize("error, expected", [
    ("must be a Partner", "Twitch only lets partners and affiliates run polls."),
    ("Affiliate only", "Twitch only lets partners and affiliates run polls."),
    ("There is already an active poll", "A poll is already running on your Twitch channel. End it there first."),
    ("already an active prediction", "Twitch said: already an active prediction"),  # another feature
    ("401 Unauthorized", "Sign in"), ("Missing scope", "Sign in"),
    ("title too long", "Twitch said: title too long"),
])
def test_refusals_are_readable(error, expected):
    assert perms.partner_error_text(Exception(error), "poll", "Sign in") == expected


def test_an_error_without_text_names_its_type():
    assert perms.partner_error_text(TimeoutError(), "poll", "Sign in") == "Twitch said: TimeoutError"
