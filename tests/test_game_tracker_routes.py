# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Games Tracker HTTP API (/api/game-tracker/...) through Flask's test client.

The tracker service runs on a temp store with no platform clients; the web engine's
background workers are faked as in tests/modules/test_web_engine__routes.py.
"""

from __future__ import annotations

import io
import time
from types import SimpleNamespace

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pytest
from PIL import Image

from modules import web_engine
from modules.game_tracker import covers
from modules.game_tracker import service as svc_mod
from modules.game_tracker.models import GameEvent, TrackedGame
from modules.game_tracker.service import GameTrackerService
from modules.game_tracker.store import GameTrackerStore
from modules.spore_studio import assets_watcher
from modules.spore_studio import containers as containers_mod
from modules.template_config_parser import TemplateConfigParser

WE = web_engine.WebEngine


@pytest.fixture
def client(tmp_path, monkeypatch):
    tdir = tmp_path / "templates"
    tdir.mkdir()
    adir = tmp_path / "assets"
    adir.mkdir()
    monkeypatch.setattr(web_engine, "get_template_path", lambda rel="": str(tdir / rel) if rel else str(tdir))
    monkeypatch.setattr(web_engine, "get_assets_path", lambda rel="": str(adir / rel) if rel else str(adir))
    for name in ("ALERT_PLAYING", "ALERTS_PAUSED", "ALERTS_MUTED", "web_engine_instance", "web_engine_running",
                 "EXPECTED_ALERT_COMPLETE_SEQ"):
        monkeypatch.setattr(web_engine, name, getattr(web_engine, name))
    for meth in ("ensure_web_engine_heartbeat", "ensure_template_control_emit_worker", "_refresh_cached_listener"):
        monkeypatch.setattr(WE, meth, lambda self: None)
    monkeypatch.setattr(assets_watcher, "ensure_background_poller", lambda sio: None)
    monkeypatch.setattr(containers_mod, "list_enabled_routes", lambda: [])
    eng = WE(template_dir=str(tdir), port=5994)
    eng.template_config_parser = TemplateConfigParser(config_dir=str(tdir / "template_configs"))
    monkeypatch.setattr(eng.socketio, "start_background_task", lambda fn, *a, **k: None)
    from modules import streamdeck_pairing

    monkeypatch.setattr(streamdeck_pairing, "get_code", lambda: "TEST-CODE")
    test_client = eng.app.test_client()
    test_client.environ_base["HTTP_X_MYCELIAN_PAIRING"] = "TEST-CODE"
    yield test_client
    eng._close_emit_wake_pipe()


@pytest.fixture
def tracker(tmp_path):
    store = GameTrackerStore(db_path=str(tmp_path / "gt.db"))
    now = time.time()
    store.upsert_games([
        TrackedGame("psn", "NPWR00001_00", title="Alpha", platform_label="PS5", earned={"bronze": 3}, defined={"bronze": 10},
                    progress=30, last_played=now - 10),
        TrackedGame("steam", "440", title="Bravo", platform_label="Steam", unlocked_ids=["a"], total_achievements=2,
                    progress=50, last_played=now),
        TrackedGame("steam", "441", title="Hidden", hidden=True, last_played=now + 5),
    ])
    store.record_events([GameEvent("unlock", "psn", "NPWR00001_00", "Alpha", unlock_name="First", unlock_grade="bronze")])
    resolved = SimpleNamespace(npwr="NPWR00002_00", calls=[])

    class FakePsn:
        def resolve_np_communication_id_from_np_title_id(self, tid):
            resolved.calls.append(tid)
            return resolved.npwr

    service = GameTrackerService(store=store, psn_client_fn=FakePsn, steam_client_fn=lambda: None)
    syncs = []
    service.sync_now = lambda platform=None: syncs.append(platform)
    old = svc_mod._service
    svc_mod.set_service(service)
    yield SimpleNamespace(store=store, service=service, syncs=syncs, resolved=resolved)
    svc_mod.set_service(old)


def test_list_games_filters_sorts_and_hides(client, tracker):
    games = client.get("/api/game-tracker/games").get_json()["games"]
    assert [g["title"] for g in games] == ["Bravo", "Alpha"]
    assert [g["title"] for g in client.get("/api/game-tracker/games?sort=name").get_json()["games"]] == ["Alpha", "Bravo"]
    assert [g["title"] for g in client.get("/api/game-tracker/games?sort=progress").get_json()["games"]] == ["Bravo", "Alpha"]
    assert [g["id"] for g in client.get("/api/game-tracker/games?platform=psn").get_json()["games"]] == ["NPWR00001_00"]
    assert len(client.get("/api/game-tracker/games?include_hidden=1").get_json()["games"]) == 3
    assert [g["title"] for g in client.get("/api/game-tracker/games?q=alp").get_json()["games"]] == ["Alpha"]
    assert client.get("/api/game-tracker/games?platform=xbox").status_code == 400


def test_summary_and_status(client, tracker):
    body = client.get("/api/game-tracker/summary").get_json()
    assert body["summary"]["games"] == 2
    assert set(body["status"]) == {"psn", "steam", "retro"}


def test_game_detail_and_unknowns(client, tracker):
    body = client.get("/api/game-tracker/games/psn/NPWR00001_00").get_json()
    assert body["game"]["title"] == "Alpha" and body["recent_unlocks"][0]["unlock_name"] == "First"
    assert client.get("/api/game-tracker/games/psn/NPWR09999_00").status_code == 404
    assert client.get("/api/game-tracker/games/xbox/1").status_code == 400


def test_patch_steam_title_and_hidden(client, tracker):
    res = client.patch("/api/game-tracker/games/steam/440", json={"title": "Bravo!", "hidden": True})
    assert res.status_code == 200 and res.get_json()["game"]["title"] == "Bravo!"
    game = tracker.store.get_game("steam", "440")
    assert game.title_override == "Bravo!" and game.hidden is True


def test_patch_bad_input(client, tracker):
    assert client.patch("/api/game-tracker/games/steam/440", data="nope", content_type="application/json").status_code == 400
    assert client.patch("/api/game-tracker/games/steam/999", json={"title": "x"}).status_code == 404
    res = client.patch("/api/game-tracker/games/psn/NPWR00001_00", json={"np_communication_id": "bad"})
    assert res.status_code == 400 and "NPWR" in res.get_json()["error"]


def test_patch_psn_rekeys(client, tracker, monkeypatch):
    from modules import psnapi

    monkeypatch.setattr(psnapi, "get_psn_game_cache_by_comm_id", lambda cid: None)
    monkeypatch.setattr(psnapi, "store_psn_game_cache_in_db", lambda doc: True)
    res = client.patch("/api/game-tracker/games/psn/NPWR00001_00", json={"np_communication_id": "npwr00005_00", "np_title_id": "ppsa00001_00"})
    assert res.status_code == 200 and res.get_json()["game"]["id"] == "NPWR00005_00"
    assert tracker.store.get_game("psn", "NPWR00001_00") is None
    assert tracker.store.get_game("psn", "NPWR00005_00").np_title_id == "PPSA00001_00"


def test_delete(client, tracker, monkeypatch):
    from modules import psnapi

    monkeypatch.setattr(psnapi, "delete_psn_game_cache_in_db", lambda cid: True)
    assert client.delete("/api/game-tracker/games/steam/440").get_json() == {"ok": True}
    assert client.delete("/api/game-tracker/games/steam/440").status_code == 404
    assert client.delete("/api/game-tracker/games/psn/NPWR00001_00").status_code == 200


def test_resolve(client, tracker, monkeypatch):
    from modules import psnapi

    monkeypatch.setattr(psnapi, "get_psn_game_cache_by_comm_id", lambda cid: None)
    monkeypatch.setattr(psnapi, "store_psn_game_cache_in_db", lambda doc: True)
    assert client.post("/api/game-tracker/games/psn/NPWR00001_00/resolve", json={}).status_code == 400
    assert client.post("/api/game-tracker/games/psn/NPWR09999_00/resolve", json={"np_title_id": "x"}).status_code == 404
    res = client.post("/api/game-tracker/games/psn/NPWR00001_00/resolve", json={"np_title_id": "ppsa04609_00"})
    assert res.status_code == 200 and res.get_json()["np_communication_id"] == "NPWR00002_00"
    assert tracker.resolved.calls == ["PPSA04609_00"]
    tracker.resolved.npwr = None
    assert client.post("/api/game-tracker/games/psn/NPWR00002_00/resolve", json={"np_title_id": "x"}).status_code == 404


def test_sync(client, tracker):
    assert client.post("/api/game-tracker/sync", json={"platform": "steam"}).status_code == 202
    assert client.post("/api/game-tracker/sync").status_code == 202
    assert client.post("/api/game-tracker/sync", json={"platform": "xbox"}).status_code == 400
    assert tracker.syncs == ["steam", None]


def test_cover(client, tracker, monkeypatch):
    buf = io.BytesIO()
    Image.new("RGB", (4, 4)).save(buf, "JPEG")
    monkeypatch.setattr(covers, "cover_bytes", lambda p, g: buf.getvalue() if (p, g) == ("steam", "440") else None)
    res = client.get("/api/game-tracker/cover/steam/440.jpg")
    assert res.status_code == 200 and res.headers["Content-Type"] == "image/jpeg"
    assert "max-age=86400" in res.headers["Cache-Control"]
    assert client.get("/api/game-tracker/cover/steam/1.jpg").status_code == 404
    assert client.get("/api/game-tracker/cover/xbox/440.jpg").status_code == 404


def test_export_png(client, tracker, monkeypatch):
    from modules.game_tracker import export

    seen = []
    real = export.render_games_image

    def fake(options, **kw):
        seen.append(options)
        return real(options, theme=None, channel_name="T", **{k: v for k, v in kw.items() if k != "theme"})

    monkeypatch.setattr(export, "render_games_image", fake)
    tracker.service.settings.export = {"layout": "square", "title": "Saved"}
    res = client.get("/api/game-tracker/export.png?title=Override&game=steam:440&template=game")
    assert res.status_code == 200 and res.headers["Content-Type"] == "image/png"
    assert Image.open(io.BytesIO(res.data)).size == (1080, 1080)
    assert (seen[-1].layout, seen[-1].title, seen[-1].game_key, seen[-1].template) == ("square", "Override", "steam:440", "game")
    assert client.get("/api/game-tracker/export.png?template=game&game=psn:NPWR09999_00").status_code == 404


def test_export_xlsx(client, tracker):
    from openpyxl import load_workbook

    tracker.service.settings.export = {"spreadsheet": {"include_history": False}}
    res = client.get("/api/game-tracker/export.xlsx")
    assert res.status_code == 200 and res.headers["Content-Type"].startswith("application/vnd.openxmlformats")
    assert 'filename="games_library_' in res.headers["Content-Disposition"]
    wb = load_workbook(io.BytesIO(res.data))
    assert wb.sheetnames == ["Games", "Summary"]  # saved option: no history sheet
    assert [r[0] for r in wb["Games"].iter_rows(min_row=2, values_only=True)] == ["Bravo", "Alpha"]
    res = client.get("/api/game-tracker/export.xlsx?platform=psn&include_hidden=1&include_history=yes")
    wb = load_workbook(io.BytesIO(res.data))
    assert wb.sheetnames == ["Games", "Summary", "Unlock history"] and wb["Games"].max_row == 2
    assert 'filename="games_psn_' in res.headers["Content-Disposition"]
    hidden_only = client.get("/api/game-tracker/export.xlsx?platform=steam&include_hidden=true")
    assert load_workbook(io.BytesIO(hidden_only.data))["Games"].max_row == 3
    tracker.store.delete_game("psn", "NPWR00001_00")
    assert client.get("/api/game-tracker/export.xlsx?platform=psn").status_code == 404


def test_games_rows_and_detail_carry_goals(client, tracker):
    tracker.service.add_goal("steam", "440", kind="manual", name="Every class", target=9)
    rows = {g["key"]: g for g in client.get("/api/game-tracker/games").get_json()["games"]}
    assert (rows["steam:440"]["goals_total"], rows["steam:440"]["goals_done"]) == (1, 0)
    assert rows["psn:NPWR00001_00"]["goals_total"] == 0
    body = client.get("/api/game-tracker/games/steam/440").get_json()
    assert [g["name"] for g in body["goals"]] == ["Every class"]


def test_backlog_route(client, tracker):
    assert client.get("/api/game-tracker/backlog").get_json()["games"] == []
    tracker.service.add_goal("psn", "NPWR00001_00", kind="percent", target=50)
    tracker.service.add_goal("steam", "441", kind="manual", name="Hidden one")
    games = client.get("/api/game-tracker/backlog").get_json()["games"]
    assert [g["key"] for g in games] == ["psn:NPWR00001_00"]
    assert games[0]["goals"][0]["name"] == "Reach 50%"
    assert len(client.get("/api/game-tracker/backlog?include_hidden=1").get_json()["games"]) == 2


def test_game_panel_socket_request(client, tracker, monkeypatch):
    sent = []
    monkeypatch.setattr(WE, "safe_emit", lambda self, event, data=None, to=None: sent.append((event, data, to)) or True)
    sio = client.application.extensions["socketio"]
    sc = sio.test_client(client.application, flask_test_client=client)
    sc.emit("game_tracker_request_games", {"mode": "selected", "keys": ["steam:440", "psn:nope", "psn:NPWR00001_00"]})
    sc.emit("game_tracker_request_games", {"mode": "current", "keys": "steam:440, psn:NPWR00001_00"})
    (first, second) = [s for s in sent if s[0] == "game_tracker_games"]
    assert [g["key"] for g in first[1]["games"]] == ["steam:440", "psn:NPWR00001_00"] and first[2]
    assert second[1]["mode"] == "current" and second[1]["keys"] == ["steam:440", "psn:NPWR00001_00"]
    assert [g["key"] for g in second[1]["games"]] == ["steam:440"]  # the last played visible game
    sc.disconnect()


def test_streamdeck_game_goals_and_adjust(client, tracker):
    endings, _ = tracker.service.add_goal("steam", "440", kind="manual", name="Every class", target=3)
    tracker.service.add_goal("steam", "440", kind="percent", target=90)  # automatic goals aren't listed
    tracker.service.add_goal("psn", "NPWR00001_00", kind="complete")
    body = client.get("/api/streamdeck/get_game_goals").get_json()
    assert body["success"] and [g["key"] for g in body["games"]] == ["steam:440"]
    (goal,) = body["games"][0]["goals"]
    assert (goal["id"], goal["name"], goal["current"], goal["target"]) == (endings.id, "Every class", 0, 3)
    one = client.get(f"/api/streamdeck/get_game_goals?goalId={endings.id}").get_json()
    assert one["games"][0]["goals"][0]["id"] == endings.id
    assert client.get("/api/streamdeck/get_game_goals?goalId=nope").status_code == 404

    res = client.post("/api/streamdeck/adjust_goal", json={"goalId": endings.id, "operation": "add", "amount": 2}).get_json()
    assert res["success"] and res["goal"]["current"] == 2 and res["game_title"] == "Bravo"
    res = client.post("/api/streamdeck/adjust_goal", json={"goalId": endings.id, "operation": "add"}).get_json()
    assert res["goal"]["completed"] is True and res["goal"]["progress"] == 100
    res = client.post("/api/streamdeck/adjust_goal", json={"goalId": endings.id, "operation": "subtract", "amount": "1"}).get_json()
    assert res["goal"]["current"] == 2

    assert client.post("/api/streamdeck/adjust_goal", json={}).status_code == 400
    assert client.post("/api/streamdeck/adjust_goal", json={"goalId": endings.id, "operation": "explode"}).status_code == 400
    assert client.post("/api/streamdeck/adjust_goal", json={"goalId": endings.id, "amount": "lots"}).status_code == 400
    assert client.post("/api/streamdeck/adjust_goal", json={"goalId": "nope"}).status_code == 404
    auto = tracker.service.goals_for("steam", "440")[1]
    assert client.post("/api/streamdeck/adjust_goal", json={"goalId": auto.id}).status_code == 400


def test_blocking_tracker_work_runs_off_the_hub(client, tracker, monkeypatch):
    """Library reads, PSN lookups and exports go through _run_off_hub (WE-41)."""
    offloaded = []
    real = WE._run_off_hub

    def spy(self, fn, *args):
        offloaded.append(getattr(fn, "__name__", None) or getattr(getattr(fn, "func", None), "__name__", "?"))
        return real(self, fn, *args)

    monkeypatch.setattr(WE, "_run_off_hub", spy)
    assert client.get("/api/game-tracker/games").status_code == 200
    assert client.get("/api/game-tracker/backlog").status_code == 200
    assert client.get("/api/game-tracker/summary").status_code == 200
    assert client.get("/api/game-tracker/games/psn/NPWR00001_00").status_code == 200
    res = client.post("/api/game-tracker/games/psn/NPWR00001_00/resolve", json={"np_title_id": "ppsa01234_00"})
    assert res.status_code == 200 and tracker.resolved.calls == ["PPSA01234_00"]
    assert offloaded == ["_games_rows", "backlog", "<lambda>", "_game_request", "_resolve"]
