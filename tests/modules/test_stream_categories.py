# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Category names and pictures by ID."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import pytest  # noqa: E402

from _clips_env import ClipTwitch  # noqa: E402
from _statistics_env import make_env  # noqa: E402
from modules import clip_stats, statistics_store as store, stream_categories as sc  # noqa: E402


@pytest.fixture
def mgr(tmp_path, monkeypatch):
    env = make_env(tmp_path, monkeypatch)
    m = env.make()
    yield m
    env.close()


def known(mgr):
    return store.read(mgr, "SELECT platform, category_id, name, picture FROM categories ORDER BY 1, 2")


def test_a_new_name_replaces_the_old_one_and_a_picture_stays(mgr):
    sc.learn(mgr, "twitch", [("1", "Old", "https://x/1.jpg"), ("", "no id", ""), ("2", "", "")])
    sc.learn(mgr, "twitch", [("1", "New", "")])
    sc.learn(mgr, "kick", [("1", "Else", "")])
    assert known(mgr) == [("kick", "1", "Else", ""), ("twitch", "1", "New", "https://x/1.jpg")]


def test_unknown_ids_are_asked_in_batches(mgr, monkeypatch):
    twitch = ClipTwitch(monkeypatch, mgr)
    clip_stats._save(mgr, "42", [{"id": str(i), "game_id": str(i + 1)} for i in range(150)])
    assert sc.look_up(twitch.context) and len(known(mgr)) == 150
    assert [len(q) for _path, q in twitch.calls] == [100, 50] and known(mgr)[0][3].endswith("-104x144.jpg")
    twitch.calls.clear()
    assert sc.look_up(twitch.context) and twitch.calls == []


def test_without_an_answer_it_says_so(mgr, monkeypatch):
    twitch = ClipTwitch(monkeypatch, mgr)
    twitch.down = True
    clip_stats._save(mgr, "42", [{"id": "1", "game_id": "5"}])
    assert not sc.look_up(twitch.context) and known(mgr) == []
