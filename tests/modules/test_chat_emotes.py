# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""The emotes of Kick, 7TV, BetterTTV and FrankerFaceZ in the chat messages overlays get."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pytest  # noqa: E402

from modules import chat_emotes as ce  # noqa: E402
from modules.emote_catalog import EmoteCatalog  # noqa: E402


@pytest.fixture
def catalog(tmp_path, monkeypatch):
    found = EmoteCatalog(tmp_path / "lists.json")
    found.set_list("7tv_global", [("7A", "RainTime", True), ("7B", "peepoHey")])
    found.set_list("bttv_global", [("B1", ":tf:")])
    found.set_list("ffz_global", [("3", "ZrehplaR")])
    monkeypatch.setattr(ce, "get_catalog", lambda: found)
    return found


def joined(parts):
    return "".join(p["text"] for p in parts)


def services(parts):
    return [(p["text"], p["service"]) for p in parts if p.get("url")]


def test_words_that_are_emotes_become_pieces_with_a_picture(catalog):
    text = "hi  peepoHey :tf: and ZrehplaR\nRainTime bye"
    parts = ce.find_parts({"message": text, "platform": "twitch"})
    assert joined(parts) == text
    assert services(parts) == [("peepoHey", "7tv"), (":tf:", "bttv"), ("ZrehplaR", "ffz"), ("RainTime", "7tv")]
    assert [p["text"] for p in parts if p.get("over")] == ["RainTime"]
    assert all(p["url"].startswith("https://cdn.") for p in parts if p.get("url"))


def test_twitch_emotes_stay_where_they_are(catalog):
    parts = ce.find_parts({"message": "Kappa peepoHey", "platform": "twitch", "emotes": "25:0-4", "fragments": [
        {"type": "emote", "text": "Kappa", "emote_id": "25", "emote_name": "Kappa"}, {"type": "text", "text": " peepoHey"}]})
    assert joined(parts) == "Kappa peepoHey" and services(parts) == [("Kappa", "twitch"), ("peepoHey", "7tv")]
    assert "/v2/25/" in parts[0]["url"]


def test_a_kick_message_has_its_own_emotes_and_those_of_7tv(catalog):
    given = ce.kick_parts("so good [emote:37226:KEKW][emote:37230:POLICE] :tf: peepoHey")
    parts = ce.find_parts({"message": joined(given), "platform": "kick", "emote_parts": given})
    assert joined(parts) == "so good KEKW POLICE :tf: peepoHey"
    # BetterTTV only counts on Twitch, like in the chat overlay.
    assert services(parts) == [("KEKW", "kick"), ("POLICE", "kick"), ("peepoHey", "7tv")]
    assert parts[1]["url"] == "https://files.kick.com/emotes/37226/fullsize"
    assert ce.kick_parts("no [emote:x:y] here") == [] and ce.kick_parts(None) == []


@pytest.mark.parametrize("message", [
    {"message": "just words", "platform": "twitch"},
    {"message": "Kappa", "fragments": [{"type": "emote", "text": "Kappa", "emote_id": "25"}]},
    {"message": "peepoHey Kappa", "emotes": "25:9-13"},   # positions only: overlays read those themselves
    {"message": "Ann is celebrating! peepoHey", "type": "event"},
    {"message": ""}, {}, None, "text", {"message": "x", "fragments": ["odd", None]},
])
def test_a_message_without_such_emotes_stays_the_same(catalog, message):
    assert ce.with_parts(message) is message


def test_a_problem_never_costs_the_message(monkeypatch):
    def broken():
        raise RuntimeError("x")

    monkeypatch.setattr(ce, "get_catalog", broken)
    message = {"message": "peepoHey"}
    assert ce.with_parts(message) is message


def test_overlays_get_the_pieces_with_every_chat_message(catalog, monkeypatch):
    from modules.web_engine import WebEngine

    sent = []
    engine = WebEngine.__new__(WebEngine)
    monkeypatch.setattr(engine, "safe_emit", lambda event, data=None, to=None: sent.append((event, data)) or True)
    message = {"message": "peepoHey", "platform": "twitch"}
    engine.new_message(message)
    assert sent[0][0] == "new-message" and services(sent[0][1]["emote_parts"]) == [("peepoHey", "7tv")]
    assert "emote_parts" not in message
