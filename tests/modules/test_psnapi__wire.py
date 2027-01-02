# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""modules/psnapi.py with what the PlayStation API really answers, through the real psnawp library."""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
for folder in (ROOT, Path(__file__).resolve().parent):
    if str(folder) not in sys.path:
        sys.path.insert(0, str(folder))

import pytest  # noqa: E402

from _psn_wire import PsnServer  # noqa: E402
from modules import psn_service, psnapi  # noqa: E402

ASTRO = "NPWR20188_00"
NO_TROPHIES = {"bronze": 0, "silver": 0, "gold": 0, "platinum": 0, "total": 0}


@pytest.fixture
def psn(monkeypatch, tmp_path):
    return PsnServer().install(monkeypatch, tmp_path)


@pytest.fixture
def notices(monkeypatch):
    seen = {"expired": [], "forbidden": []}
    monkeypatch.setattr(psn_service, "notify_psn_npsso_expired", lambda *a, **k: seen["expired"].append(a))
    monkeypatch.setattr(psn_service, "clear_psn_npsso_expired_notice", lambda: None)
    monkeypatch.setattr(psnapi, "_notify_psn_forbidden", lambda target, exc: seen["forbidden"].append(target))
    return seen


@pytest.fixture
def client(psn, notices):
    client = psnapi.PSNClient("npsso")
    assert client.connect() is True
    psn.requests.clear()
    return client


def test_connect_reads_the_account(client):
    assert (client.account_id, client.user_online_id) == ("1234567890123456789", "Some_Streamer")
    assert client.psn_data.connection_status == "Connected"


def test_an_expired_npsso_is_reported(psn, notices):
    psn.npsso_expired = True
    client = psnapi.PSNClient("old")
    assert client.connect() is False
    assert client.is_auth_expired() and len(notices["expired"]) == 1


def test_presence_gives_the_running_game(client):
    client.get_presence()
    data = client.psn_data
    assert data.is_online is True and data.current_game_name == "Rust"
    assert data.current_game_art_url.endswith("icon0.png")


def test_presence_of_a_watched_player_uses_their_account(psn, client):
    client.update_psn_username("Some_Friend")
    client.get_presence()
    assert [p for p, _ in psn.requests if p.endswith("/basicPresences")] == [
        "/api/userProfile/v2/internal/users/9876543210987654321/basicPresences"]


def test_every_game_is_listed(psn, client):
    games = client.get_all_games()
    assert {i: (g["name"], g["platform"], g["progress"]) for i, g in games.items()} == {
        "NPWR21575_00": ("Destiny 2", "PS5", 53),
        "NPWR22596_00": ("Crash Bandicoot 4: It's About Time", "PS5", 27),
        "NPWR18910_00": ("Two Point Hospital", "PS4", 1)}
    assert games["NPWR21575_00"]["earned_trophies"] == {"bronze": 2, "silver": 3, "gold": 6, "platinum": 0, "total": 11}
    assert games["NPWR21575_00"]["defined_trophies"]["total"] == 24
    json.dumps(games)  # it goes into the database


def test_a_library_of_several_pages_is_read_once(psn, client):
    row = psn.data["titles"][0]
    psn.data["titles"] = [{**row, "npCommunicationId": f"NPWR{i:05d}_00"} for i in range(1700)]
    assert len(client.get_all_games()) == 1700
    assert [q["offset"] for q in psn.paths("/trophyTitles")] == ["0", "800", "1600"]


def test_a_game_for_several_consoles_keeps_them_all(psn, client):
    psn.data["titles"][0]["trophyTitlePlatform"] = "PS4,PSVITA"
    assert client.get_all_games()["NPWR21575_00"]["platform"] == "PSVITA,PS4"


def test_a_player_without_trophies_has_no_games(psn, client):
    psn.data["titles"] = []
    assert client.get_all_games() == {}


def test_a_private_trophy_list_is_reported(psn, client, notices):
    psn.fail["/trophyTitles"] = 403
    assert client.get_all_games() is None
    assert notices["forbidden"] == [""]


def test_an_expired_sign_in_during_the_list_is_reported(psn, client, notices):
    psn.fail["/trophyTitles"] = 401
    assert client.get_all_games() is None
    assert client.is_auth_expired() and len(notices["expired"]) == 1


def test_a_rate_limit_pauses_the_next_requests(psn, client):
    psn.fail["/trophyTitles"] = 429
    assert client.get_all_games() is None and client.rate_limited()
    asked = len(psn.requests)
    assert client.get_all_games() is None and len(psn.requests) == asked


def test_the_running_game_is_found_by_name_in_the_library(psn, client, monkeypatch):
    stored = []
    monkeypatch.setattr(psnapi.database_manager, "set_data", lambda path, value: stored.append(json.loads(json.dumps(value))) or True)
    monkeypatch.setattr(psn_service, "psn_client_instance", client)
    found = psn_service._resolve_game_via_bulk_fallback("Crash Bandicoot™ 4: It’s About Time", "PPSA99999_00", "PS5")
    assert found == "NPWR22596_00"
    assert (stored[0]["platform"], stored[0]["np_title_id"]) == ("PS5", "PPSA99999_00")


def test_progress_of_the_running_game(client):
    found = client.get_title_trophy_progress("CUSA09171_00")
    assert (found["np_communication_id"], found["title_name"], found["progress"]) == ("NPWR15179_00", "RESIDENT EVIL 2", 95)
    # psnawp leaves these two as plain dicts, unlike in the full list
    assert found["earned_trophies"] == {"bronze": 29, "silver": 9, "gold": 4, "platinum": 1, "total": 43}
    assert found["defined_trophies"]["total"] == 45
    assert client.psn_data.current_game_progress == 95


def test_a_game_without_trophies_has_no_progress(client):
    assert client.get_title_trophy_progress("PPSA04874_00") is None
    assert client.resolve_np_communication_id_from_np_title_id("PPSA04874_00") is None
    assert client.resolve_np_communication_id_from_np_title_id("PPSA01284_00") == "NPWR20004_00"


def test_reading_the_trophy_groups_keeps_the_base_and_dlc_totals(psn, client):
    found = client.get_game_trophies(ASTRO, "PS5")
    assert [g["trophy_group_id"] for g in found["trophy_groups"]] == ["default", "001"]
    data = client.psn_data
    # The title refresh counts base + DLC too, so the Trophies overlay sees no jump between the two.
    assert data.current_game_trophies["earned"]["total"] == 46
    assert data.current_game_trophies == data.current_game_trophies_all
    assert {q["npServiceName"] for q in psn.paths("/trophyGroups")} == {"trophy2"}


def test_earned_trophies_and_groups(client):
    earned = client.get_earned_trophies(ASTRO, "PS5")
    assert earned["0"] == {"earned": True, "earned_at": 1605916393.0, "rarity": 8.0}
    assert client.get_earned_trophy_groups(ASTRO, "PS5")["001"] == {
        "earned": {"bronze": 1, "silver": 0, "gold": 2, "platinum": 0}, "progress": 100}


def test_earned_trophies_are_read_page_by_page(psn, client):
    row = psn.data["earned"]["trophies"][0]
    psn.data["earned"]["trophies"] = [{**row, "trophyId": i} for i in range(450)]
    assert len(client.get_earned_trophies(ASTRO, "PS5")) == 450
    assert [q["offset"] for q in psn.paths("/trophies")] == ["0", "200", "400"]


def test_overall_trophy_counts(client):
    client.get_overall_trophy_summary()
    assert client.psn_data.trophy_counts == {"bronze": 6212, "silver": 1450, "gold": 525, "platinum": 55}
