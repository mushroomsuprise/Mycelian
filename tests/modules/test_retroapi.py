# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""RetroAchievements client: reading its answers, its errors and the saved settings."""

import pytest
import requests

from modules import api_usage, retroapi
from modules.retroapi import RetroClient, RetroSettings


class Reply:
    def __init__(self, body=None, status=200, headers=None):
        self.body, self.status_code, self.headers = body, status, headers or {}

    def json(self):
        if isinstance(self.body, Exception):
            raise self.body
        return self.body


class Site:
    """Answers by API name; a list value is one answer per call."""

    def __init__(self, **answers):
        self.answers, self.asked = answers, []

    def get(self, url, params=None, timeout=None):
        name = url.rsplit("API_", 1)[1][:-4]
        self.asked.append((name, dict(params)))
        answer = self.answers[name]
        if isinstance(answer, list) and answer and isinstance(answer[0], (Reply, Exception)):
            answer = answer.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer if isinstance(answer, Reply) else Reply(answer)


@pytest.fixture(autouse=True)
def fresh(monkeypatch):
    monkeypatch.setattr(retroapi, "REQUEST_GAP_S", 0)
    monkeypatch.setattr(retroapi, "rate_limit", api_usage.Backoff(base=60.0, cap=900.0))
    monkeypatch.setattr(retroapi, "_stored", retroapi._StoredSettings())
    monkeypatch.setattr(retroapi, "_client", None)
    monkeypatch.setattr(api_usage, "record", lambda *a, **k: None)


def client(hardcore_only=False, **answers):
    c = RetroClient("MossyMika", "secret-key", hardcore_only=hardcore_only)
    c._session = Site(**answers)
    return c


GAME = {
    "ID": 319, "Title": "Chrono Trigger", "ConsoleName": "SNES", "ImageIcon": "/Images/1.png", "ImageBoxArt": "/Images/2.png",
    "NumDistinctPlayersCasual": 200, "NumDistinctPlayersHardcore": 50,
    "Achievements": {
        "12": {"ID": 12, "Title": "Second", "Description": "d2", "Points": 5, "BadgeName": "222", "DisplayOrder": 2,
               "NumAwarded": 20, "NumAwardedHardcore": 5, "DateEarned": "2026-01-02 10:00:00"},
        "11": {"ID": 11, "Title": "First", "Description": "d1", "Points": 10, "BadgeName": "111", "DisplayOrder": 1,
               "NumAwarded": 100, "NumAwardedHardcore": 25, "DateEarned": "2026-01-01 10:00:00",
               "DateEarnedHardcore": "2026-01-01 10:00:00"},
        "13": {"ID": 13, "Title": "Third", "Points": 50, "BadgeName": "333", "DisplayOrder": 3},
    },
}


def test_media_and_times():
    assert retroapi.media_url("/Images/086127.png") == "https://media.retroachievements.org/Images/086127.png"
    assert retroapi.media_url("/Images/000002.png") == "" and retroapi.media_url(None) == ""
    assert retroapi.media_url("http://elsewhere.example/x.png") == ""
    assert retroapi.badge_url("111") == "https://media.retroachievements.org/Badge/111.png"
    assert retroapi.badge_url("111", locked=True).endswith("/111_lock.png") and retroapi.badge_url("") == ""
    assert retroapi.parse_time("1970-01-01 00:01:00") == 60 == retroapi.parse_time("1970-01-01T00:01:00+00:00")
    assert retroapi.parse_time("nope") == 0 == retroapi.parse_time(None)


def test_profile():
    c = client(GetUserProfile={"User": "MossyMika", "UserPic": "/UserPic/M.png", "TotalPoints": 1200, "TotalSoftcorePoints": "30",
                               "RichPresenceMsg": " Exploring ", "LastGameID": 319})
    assert c.profile() == {"user": "MossyMika", "avatar": "https://media.retroachievements.org/UserPic/M.png", "points": 1200,
                           "softcore_points": 30, "doing": "Exploring", "last_game_id": "319"}
    assert c._session.asked == [("GetUserProfile", {"u": "MossyMika", "y": "secret-key"})]
    with pytest.raises(retroapi.RetroUserError):
        client(GetUserProfile=[]).profile()


def test_the_library_is_read_page_by_page_and_gets_recent_games(monkeypatch):
    monkeypatch.setattr(retroapi, "PAGE", 1)

    def row(gid, **more):
        return {"GameID": gid, "Title": f"Game {gid}", "ConsoleName": "NES", "ImageIcon": f"/Images/{gid}.png", "MaxPossible": 10,
                "NumAwarded": 4, "NumAwardedHardcore": 1, "MostRecentAwardedDate": "1970-01-01T00:01:00+00:00", **more}

    def answers():
        return {"GetUserCompletionProgress": [Reply({"Total": 2, "Results": [row(1)]}), Reply({"Total": 2, "Results": [row(2)]})],
                "GetUserRecentlyPlayedGames": [
                    {"GameID": 2, "LastPlayed": "1970-01-01 00:05:00", "ImageBoxArt": "/Images/9.png"},
                    {"GameID": 3, "Title": "New", "AchievementsTotal": 7, "NumAchieved": 0, "LastPlayed": "1970-01-01 00:02:00"}]}

    c = client(**answers())
    games = {g["id"]: g for g in c.played_games()}
    assert set(games) == {"1", "2", "3"}
    assert (games["1"]["earned"], games["1"]["total"], games["1"]["last_played"]) == (4, 10, 60)
    assert games["2"]["last_played"] == 300 and games["2"]["box_art"].endswith("/Images/9.png")
    assert (games["3"]["total"], games["3"]["earned"]) == (7, 0)
    assert [p.get("o") for n, p in c._session.asked if n == "GetUserCompletionProgress"] == [0, 1]
    assert next(g for g in client(True, **answers()).played_games() if g["id"] == "1")["earned"] == 1


def test_game_progress_keeps_the_sites_order():
    info = client(GetGameInfoAndUserProgress=GAME).game_progress(319)
    assert [a["name"] for a in info["achievements"]] == ["First", "Second", "Third"]
    first, second, third = info["achievements"]
    assert first["hardcore"] and first["percent"] == 50 and not second["hardcore"] and second["earned_at"] > first["earned_at"]
    assert third["earned_at"] == 0 and info["console"] == "SNES"
    hard = client(True, GetGameInfoAndUserProgress=GAME).game_progress(319)["achievements"]
    assert [a["earned_at"] > 0 for a in hard] == [True, False, False] and hard[0]["percent"] == 50
    assert client(GetGameInfoAndUserProgress={"ID": 5, "Achievements": []}).game_progress(5)["achievements"] == []
    with pytest.raises(retroapi.RetroAPIError):
        client(GetGameInfoAndUserProgress=[]).game_progress(5)


def test_new_unlocks_are_reported_once():
    def unlock(aid, gid, date, hardcore=0):
        return {"AchievementID": aid, "GameID": gid, "Date": date, "HardcoreMode": hardcore}

    c = client(GetUserRecentAchievements=[
        Reply([unlock(2, 20, "b"), unlock(1, 10, "a")]), Reply([unlock(2, 20, "b"), unlock(1, 10, "a")]),
        Reply([unlock(3, 10, "c", 1), unlock(2, 20, "b")])])
    assert c.new_unlock_games(15) == ["10", "20"]
    assert c.new_unlock_games(15) == []
    assert c.new_unlock_games(15) == ["10"]
    c = client(True, GetUserRecentAchievements=[unlock(2, 20, "b"), unlock(1, 10, "a", 1)])
    assert c.new_unlock_games(15) == ["10"]


@pytest.mark.parametrize("reply,error", [
    (Reply({"message": "Unauthenticated."}, 401), retroapi.RetroKeyError), (Reply({}, 404), retroapi.RetroUserError),
    (Reply({}, 500), retroapi.RetroAPIError), (Reply(ValueError("x")), retroapi.RetroAPIError),
    (requests.ConnectionError("https://retroachievements.org/API/x.php?y=secret-key"), retroapi.RetroAPIError),
])
def test_errors_never_quote_the_key(reply, error):
    with pytest.raises(error) as caught:
        client(GetUserProfile=[reply]).profile()
    assert "secret" not in str(caught.value) and caught.value.__cause__ is None


def test_a_busy_site_gets_a_break():
    c = client(GetUserProfile=[Reply({}, 429, {"Retry-After": "30"}), Reply({"User": "x"})])
    for _ in range(2):
        with pytest.raises(retroapi.RetroRateLimited):
            c.profile()
    assert len(c._session.asked) == 1, "nothing is sent during the break"


def test_settings_keep_the_key_encrypted(monkeypatch):
    from modules import database_manager, encryption_utils

    saved = {}
    monkeypatch.setattr(database_manager, "set_data", lambda path, data: saved.update({path: data}) or True)
    monkeypatch.setattr(database_manager, "get_data_checked", lambda path: (saved.get(path), True))
    monkeypatch.setattr(encryption_utils, "ensure_encrypted", lambda v: "enc:" + v)
    monkeypatch.setattr(encryption_utils, "ensure_decrypted", lambda v: v.removeprefix("enc:"))
    assert retroapi.get_client() is None
    assert retroapi.save_settings(RetroSettings(True, " MossyMika ", " key ", False))
    assert saved[retroapi.DB_PATH]["api_key"] == "enc:key"
    first = retroapi.get_client()
    assert (first.username, first.api_key) == ("MossyMika", "key") and retroapi.get_client() is first
    monkeypatch.setattr(retroapi, "_stored", retroapi._StoredSettings())
    assert retroapi.load_settings() == RetroSettings(True, "MossyMika", "key", False)
    retroapi.save_settings(RetroSettings(True, "MossyMika", "key", True))
    assert retroapi.get_client() is not first and retroapi.get_client().account != first.account
    retroapi.save_settings(RetroSettings(False, "MossyMika", "key", True))
    assert retroapi.get_client() is None


def test_an_unlock_can_be_reported_again():
    rows = [{"AchievementID": 2, "GameID": 20, "Date": "b"}, {"AchievementID": 1, "GameID": 10, "Date": "a"}]
    c = client(GetUserRecentAchievements=[Reply(rows), Reply(rows)])
    assert c.new_unlock_games(15) == ["10", "20"]
    c.report_again(20)
    assert c.new_unlock_games(15) == ["20"]
