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
