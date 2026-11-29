# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Connector actions Create a clip and Change a channel point reward (Helix calls faked)."""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pytest  # noqa: E402

from modules import chatbot_lookups as cl, connector_actions as ca  # noqa: E402
from modules.connector_core import ActionType  # noqa: E402
from modules.uiwindows import connector_action_schemas as schemas  # noqa: E402


@pytest.fixture
def helix(monkeypatch):
    calls, answers = [], []

    async def fake(method, url, params=None, json_data=None, headers=None):
        calls.append((method, url.rsplit("/helix", 1)[-1], params, json_data))
        answer = answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return 200, answer

    monkeypatch.setattr(cl, "helix_request", fake)
    monkeypatch.setattr(cl, "broadcaster_id", lambda: "42")
    return calls, answers


def run_action(action, results=None):
    results = {} if results is None else results
    ok = asyncio.run(action.execute({"action_index": 1, "action_results": results}, {"username": "Ann"}))
    return ok, results.get("1", {})


def make(kind, **kw):
    return ca.create_action(ActionType(kind), kind, kind, **kw)


def test_create_clip(helix):
    calls, answers = helix
    answers.append({"data": [{"id": "Abc", "edit_url": "https://clips.twitch.tv/Abc/edit"}]})
    ok, out = run_action(make("twitch_create_clip", has_delay=True))
    assert ok and out["clip_url"] == "https://clips.twitch.tv/Abc"
    assert calls == [("POST", "/clips", {"broadcaster_id": "42", "has_delay": "true"}, None)]
    answers.append(cl.HelixError(404, "offline"))
    assert run_action(make("twitch_create_clip"))[0] is False
    answers.append({"data": []})
    assert run_action(make("twitch_create_clip"))[0] is False


REWARDS = {"data": [{"id": "r1", "title": "Hydrate!", "cost": 100, "is_paused": False, "is_enabled": True}]}


def test_update_reward_by_title_and_changes(helix):
    calls, answers = helix
    answers.extend([REWARDS, {"data": [{"id": "r1", "title": "Hydrate!", "cost": 100, "is_paused": True,
                                        "is_enabled": True}]}])
    ok, out = run_action(make("twitch_update_reward", reward="hydrate!", change="toggle_pause"))
    assert ok and out["reward_paused"] == "yes"
    assert calls[0][2] == {"broadcaster_id": "42", "only_manageable_rewards": "true"}
    assert calls[1] == ("PATCH", "/channel_points/custom_rewards", {"broadcaster_id": "42", "id": "r1"}, {"is_paused": True})
    answers.extend([REWARDS, {"data": []}])
    ok, out = run_action(make("twitch_update_reward", reward="r1", change="cost", value="{username}5"))
    assert not ok  # "Ann5" isn't a number: no PATCH sent
    assert calls[-1][0] == "GET"
    answers.clear()
    answers.append({"data": []})
    assert run_action(make("twitch_update_reward", reward="Other", change="pause"))[0] is False
    answers.append(cl.HelixError(401, "missing scope"))
    assert run_action(make("twitch_update_reward", reward="Hydrate!"))[0] is False


def test_reward_bodies():
    act = make("twitch_update_reward", reward="x")
    reward = {"is_paused": True, "is_enabled": False, "is_user_input_required": True}
    for change, value, body in (("unpause", "", {"is_paused": False}), ("toggle_enable", "", {"is_enabled": True}),
                                ("disable", "", {"is_enabled": False}), ("cost", "250", {"cost": 250}),
                                ("title", "T" * 60, {"title": "T" * 45}),
                                ("prompt", "Say hi", {"prompt": "Say hi", "is_user_input_required": True})):
        act.change = change
        assert act.body_for(reward, value) == (body, "")
    act.change = "cost"
    assert act.body_for(reward, "0")[0] is None
    act.change = "title"
    assert act.body_for(reward, "")[0] is None


def test_editor_specs():
    cfg = schemas.apply_defaults(schemas.spec_for("twitch_update_reward"), {"reward": "Hydrate!"})
    assert cfg["change"] == "pause" and "value" not in cfg
    assert schemas.summarize("twitch_update_reward", dict(cfg, change="cost", value="500")) == "Hydrate! · Set the cost · 500"
    assert schemas.summarize("twitch_create_clip", {"has_delay": False}) == "Clip"


# ------------------------------------------------------------------ moderation actions

USER = {"data": [{"id": "77", "login": "spammer", "display_name": "Spammer"}]}


def test_timeout_ban_unban(helix, monkeypatch):
    calls, answers = helix
    monkeypatch.setattr(ca, "report_action_problem", lambda *a, **k: None)
    answers.extend([USER, {}])
    ok, out = run_action(make("twitch_timeout_user", user="@Spammer", seconds="120", reason="Spam"))
    assert ok and out == {"target_user": "Spammer", "target_user_id": "77"}
    assert calls[0][:3] == ("GET", "/users", {"login": "spammer"})
    assert calls[1] == ("POST", "/moderation/bans", {"broadcaster_id": "42", "moderator_id": "42"},
                        {"data": {"user_id": "77", "reason": "Spam", "duration": 120}})
    answers.extend([USER, {}])
    assert run_action(make("twitch_ban_user", user="{username}"))[0]
    assert calls[2][2] == {"login": "ann"} and "duration" not in calls[3][3]["data"]
    answers.extend([USER, {}])
    assert run_action(make("twitch_unban_user", user="77"))[0]
    assert calls[4][2] == {"id": "77"}
    assert calls[5][:3] == ("DELETE", "/moderation/bans", {"broadcaster_id": "42", "moderator_id": "42", "user_id": "77"})


def test_moderation_action_problems(helix, monkeypatch):
    calls, answers = helix
    problems = []
    monkeypatch.setattr(ca, "report_action_problem", lambda what, *a, **k: problems.append(what))
    assert run_action(make("twitch_ban_user", user=""))[0] is False
    answers.extend([{"data": []}])
    assert run_action(make("twitch_ban_user", user="nobody"))[0] is False
    answers.extend([{"data": [{"id": "42", "login": "me"}]}])
    assert run_action(make("twitch_ban_user", user="me"))[0] is False
    answers.extend([USER])
    assert run_action(make("twitch_timeout_user", user="x", seconds="soon"))[0] is False
    answers.extend([USER, cl.HelixError(400, "not banned")])
    assert run_action(make("twitch_unban_user", user="x"))[0] is False
    assert problems == ["no viewer to ban", "couldn't find “nobody” on Twitch to ban", "you can't ban yourself",
                        "“soon” isn't a number of seconds", "x isn't banned"]


def test_delete_message(helix, monkeypatch):
    calls, answers = helix
    problems = []
    monkeypatch.setattr(ca, "report_action_problem", lambda what, *a, **k: problems.append(what))
    answers.append({})
    ok = asyncio.run(make("twitch_delete_message").execute({"action_index": 1, "action_results": {}},
                                                           {"message_id": "abc-1"}))
    assert ok and calls[-1] == ("DELETE", "/moderation/chat",
                                {"broadcaster_id": "42", "moderator_id": "42", "message_id": "abc-1"}, None)
    assert run_action(make("twitch_delete_message"))[0] is False  # no {message_id} in the event
    assert problems == ["no chat message to delete"]


def test_moderation_schemas_and_summaries():
    for kind in ("twitch_timeout_user", "twitch_ban_user", "twitch_unban_user", "twitch_delete_message"):
        spec = schemas.spec_for(kind)
        assert spec is not None and spec.group == "Twitch"
        kwargs = schemas.config_to_kwargs(kind, schemas.apply_defaults(spec, {}))
        assert ca.create_action(ActionType(kind), kind, kind, **kwargs).action_type == ActionType(kind)
    assert schemas.summarize("twitch_timeout_user", {"user": "Ann", "seconds": "60"}, lambda t: t) == "Time out Ann for 60s"
    assert schemas.summarize("twitch_ban_user", {}, lambda t: t) == "Ban a viewer"
    assert schemas.summarize("twitch_delete_message", {}, lambda t: t) == "Delete the chat message"
