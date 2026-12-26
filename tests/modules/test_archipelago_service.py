# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Archipelago feed service: server/room parsing, PrintJSON rendering, the handshake, the
data package cache, the backlog, settings and the connection loop (fake sockets, no network)."""

from __future__ import annotations

import json
import sys
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pytest  # noqa: E402

from modules import archipelago_service as ap  # noqa: E402
from modules import database_manager  # noqa: E402


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


@pytest.fixture
def cache(monkeypatch, tmp_path):
    monkeypatch.setattr(ap, "_cache_dir", lambda: str(tmp_path))
    return tmp_path


@pytest.fixture
def svc(monkeypatch, cache):
    monkeypatch.setattr("modules.reconnect.random.uniform", lambda a, b: 0.0)
    store = {}
    monkeypatch.setattr(database_manager, "set_data", lambda path, data: store.update({path: data}) or True)
    monkeypatch.setattr(database_manager, "get_data_checked", lambda path: (store.get(path), path in store))
    s = ap.ArchipelagoService(clock=Clock())
    s.store, s.emitted = store, []
    monkeypatch.setattr(s, "_emit", lambda event, payload: s.emitted.append((event, payload)))
    # Server messages reach the overlay through the event bus.
    from types import SimpleNamespace

    from modules import web_engine

    monkeypatch.setattr(web_engine, "web_engine_instance",
                        SimpleNamespace(safe_emit=lambda event, payload: s.emitted.append((event, payload))),
                        raising=False)
    monkeypatch.setattr(ap, "_instance", s)
    return s


GAMES = {
    "Lantern Quest": {"item_name_to_id": {"Glowberry Tonic": 100, "Copper Compass": 101},
                       "location_name_to_id": {"Mossy Hollow Chest": 500}, "checksum": "aaa111"},
    "Tidepool Tales": {"item_name_to_id": {"Lantern Shard": 200},
                        "location_name_to_id": {"Tidepool Cave Ledge": 600}, "checksum": "bbb222"},
    "Archipelago": {"item_name_to_id": {"Nothing": -1}, "location_name_to_id": {"Cheat Console": -1, "Server": -2},
                    "checksum": "ccc333"},
}
SLOT_INFO = {
    "1": {"name": "Mossling", "game": "Lantern Quest", "type": 1, "group_members": []},
    "2": {"name": "Brightcap", "game": "Lantern Quest", "type": 1, "group_members": []},
    "3": {"name": "Inkcap", "game": "Tidepool Tales", "type": 1, "group_members": []},
    "4": {"name": "Everyone", "game": "Lantern Quest", "type": 2, "group_members": [1, 2]},
}
PLAYERS = [
    {"team": 0, "slot": 1, "alias": "Mossling", "name": "Mossling", "class": "NetworkPlayer"},
    {"team": 0, "slot": 2, "alias": "Brightcap", "name": "Brightcap", "class": "NetworkPlayer"},
    {"team": 0, "slot": 3, "alias": "Inkcap", "name": "Inkcap", "class": "NetworkPlayer"},
    {"team": 1, "slot": 1, "alias": "Other team", "name": "Mossling", "class": "NetworkPlayer"},
]
ROOM_INFO = {"cmd": "RoomInfo", "version": {"major": 0, "minor": 6, "build": 9, "class": "Version"},
             "games": ["Lantern Quest", "Tidepool Tales"], "seed_name": "S123",
             "datapackage_checksums": {g: GAMES[g]["checksum"] for g in GAMES}}
CONNECTED = {"cmd": "Connected", "team": 0, "slot": 1, "players": PLAYERS, "slot_info": SLOT_INFO,
             "missing_locations": [], "checked_locations": []}


def ctx():
    c = ap.RoomContext()
    c.team, c.slot = 0, 1
    c.set_players(PLAYERS)
    c.set_slot_info(SLOT_INFO)
    for game, package in GAMES.items():
        c.add_package(game, package)
    return c


def item_send(sender, receiver, item, location, flags):
    send = [{"text": str(sender), "type": "player_id"}]
    if sender == receiver:
        send += [{"text": " found their "}, {"text": str(item), "player": receiver, "flags": flags, "type": "item_id"}]
    else:
        send += [{"text": " sent "}, {"text": str(item), "player": receiver, "flags": flags, "type": "item_id"},
                 {"text": " to "}, {"text": str(receiver), "type": "player_id"}]
    send += [{"text": " ("}, {"text": str(location), "player": sender, "type": "location_id"}, {"text": ")"}]
    return {"cmd": "PrintJSON", "type": "ItemSend", "receiving": receiver,
            "item": {"item": item, "location": location, "player": sender, "flags": flags, "class": "NetworkItem"},
            "data": send}


# -- server address -------------------------------------------------------------------------


@pytest.mark.parametrize("text,expected", [
    ("archipelago.gg:54321", {"schemes": ["wss", "ws"], "host": "archipelago.gg", "port": 54321}),
    ("localhost", {"schemes": ["wss", "ws"], "host": "localhost", "port": 38281}),
    ("/connect archipelago.gg:40000", {"schemes": ["wss", "ws"], "host": "archipelago.gg", "port": 40000}),
    ("ws://192.168.1.5:38281", {"schemes": ["ws"], "host": "192.168.1.5", "port": 38281}),
    ("wss://my.host:1234", {"schemes": ["wss"], "host": "my.host", "port": 1234}),
    ("archipelago://name:pw@host.example:999", {"schemes": ["wss", "ws"], "host": "host.example", "port": 999}),
    ("https://archipelago.gg/room/AbC-12_x", {"room_id": "AbC-12_x", "base": "https://archipelago.gg"}),
    ("archipelago.gg/room/AbC12", {"room_id": "AbC12", "base": "https://archipelago.gg"}),
    ("http://localhost:8080/room/xyz", {"room_id": "xyz", "base": "http://localhost:8080"}),
])
def test_parse_server_forms(text, expected):
    assert ap.parse_server(text) == expected


@pytest.mark.parametrize("text", ["", "   ", "https://archipelago.gg/tracker/abc", "ftp://x:1", "host:notaport", "ws://:5"])
def test_parse_server_rejects(text):
    with pytest.raises(ValueError):
        ap.parse_server(text)


class Resp:
    def __init__(self, data=None, status=200, bad_json=False):
        self.data, self.status_code, self.bad_json = data, status, bad_json

    def raise_for_status(self):
        if self.status_code >= 400:
            raise IOError(f"HTTP {self.status_code}")

    def json(self):
        if self.bad_json:
            raise ValueError("not json")
        return self.data


def test_resolve_room_wakes_then_reads_port():
    calls = []

    def get(url, timeout):
        calls.append(url)
        return Resp({"last_port": 51234}) if "/api/" in url else Resp("<html>")

    assert ap.resolve_room("abc", "https://archipelago.gg", get) == ("archipelago.gg", 51234)
    assert calls == ["https://archipelago.gg/room/abc", "https://archipelago.gg/api/room_status/abc"]


def test_resolve_room_errors():
    with pytest.raises(ValueError):
        ap.resolve_room("x", "https://a.gg", lambda url, timeout: Resp({}, status=404))
    with pytest.raises(ConnectionError):  # not started yet: transient, the loop retries
        ap.resolve_room("x", "https://a.gg", lambda url, timeout: Resp({"last_port": 0}))
    with pytest.raises(ConnectionError):
        ap.resolve_room("x", "https://a.gg", lambda url, timeout: Resp(bad_json=True))

    def wake_fails(url, timeout):
        if "/api/" not in url:
            raise IOError("down")
        return Resp({"last_port": 40000})

    assert ap.resolve_room("x", "https://a.gg", wake_fails) == ("a.gg", 40000)


# -- rendering ----------------------------------------------------------------------------------


def test_item_class_priority():
    assert [ap.item_class(f) for f in (0, 1, 2, 4, 3, 5, 6, 8)] == [
        "filler", "progression", "useful", "trap", "progression", "progression", "useful", "filler"]


def test_render_item_sent_to_another_player():
    msg = ap.render_print_json(item_send(1, 2, 100, 500, 0), ctx(), msg_id=7, now=5.0)
    assert msg["text"] == "Mossling sent Glowberry Tonic to Brightcap (Mossy Hollow Chest)"
    assert (msg["id"], msg["ts"], msg["type"], msg["category"]) == (7, 5.0, "ItemSend", "item")
    assert (msg["sender"], msg["receiver"], msg["item"], msg["location"]) == ("Mossling", "Brightcap", "Glowberry Tonic",
                                                                              "Mossy Hollow Chest")
    assert msg["item_class"] == "filler" and msg["sender_self"] and not msg["receiver_self"] and msg["involves_self"]
    kinds = [(s["kind"], s["text"]) for s in msg["segments"]]
    assert kinds[0] == ("player", "Mossling") and msg["segments"][0]["self"] is True
    assert ("item", "Glowberry Tonic") in kinds and ("location", "Mossy Hollow Chest") in kinds
    assert msg["segments"][4]["self"] is False  # Brightcap


def test_render_self_find_uses_each_slots_game():
    msg = ap.render_print_json(item_send(3, 3, 200, 600, 1), ctx())
    assert msg["text"] == "Inkcap found their Lantern Shard (Tidepool Cave Ledge)"
    assert msg["category"] == "self_item" and msg["self_find"] and not msg["involves_self"]
    assert msg["item_class"] == "progression"
    item = next(s for s in msg["segments"] if s["kind"] == "item")
    assert item["class"] == "progression" and item["flags"] == 1


def test_render_unknown_ids_and_group_receiver():
    msg = ap.render_print_json(item_send(2, 4, 999, 888, 4), ctx())
    assert msg["item"] == "Item 999" and msg["location"] == "Location 888"
    assert msg["receiver"] == "Everyone" and msg["receiver_self"]  # our slot is in that group
    assert msg["item_class"] == "trap"


def test_render_hint_join_countdown_and_plain_text():
    hint = {"cmd": "PrintJSON", "type": "Hint", "receiving": 1, "found": False,
            "item": {"item": 101, "location": 600, "player": 3, "flags": 2},
            "data": [{"text": "[Hint]: "}, {"text": "1", "type": "player_id"}, {"text": "'s "},
                     {"text": "101", "type": "item_id", "player": 1, "flags": 2}, {"text": " is at "},
                     {"text": "600", "type": "location_id", "player": 3}, {"text": " in "},
                     {"text": "3", "type": "player_id"}, {"text": "'s World at "},
                     {"text": "Secret Door", "type": "entrance_name"}, {"text": ". "},
                     {"text": "(priority)", "type": "hint_status", "hint_status": 30}]}
    msg = ap.render_print_json(hint, ctx())
    assert msg["text"] == "[Hint]: Mossling's Copper Compass is at Tidepool Cave Ledge in Inkcap's World at Secret Door. (priority)"
    assert msg["category"] == "hint" and msg["involves_self"] and msg["found"] is False
    assert {"text": "Secret Door", "kind": "entrance"} in msg["segments"]
    assert msg["segments"][-1] == {"text": "(priority)", "kind": "hint_status", "status": "priority"}

    join = ap.render_print_json({"cmd": "PrintJSON", "type": "Join", "team": 0, "slot": 2, "tags": [],
                                 "data": [{"text": "Brightcap (Team #1) playing Lantern Quest has joined."}]}, ctx())
    assert join["category"] == "join" and join["sender"] == "Brightcap" and not join["involves_self"]
    count = ap.render_print_json({"cmd": "PrintJSON", "type": "Countdown", "countdown": 3,
                                  "data": [{"text": "[Server]: 3"}]}, ctx())
    assert count["category"] == "countdown" and count["countdown"] == 3
    plain = ap.render_print_json({"cmd": "PrintJSON", "data": [{"text": "Notice", "type": "color", "color": "red"}]},
                                 ctx())
    assert plain["type"] == "Text" and plain["category"] == "server"
    assert plain["segments"] == [{"text": "Notice", "kind": "text", "color": "red"}]
    chat = ap.render_print_json({"cmd": "PrintJSON", "type": "Chat", "team": 0, "slot": 1, "message": "hi",
                                 "data": [{"text": "Mossling: hi"}]}, ctx())
    assert chat["category"] == "chat" and chat["message"] == "hi" and chat["sender_self"]


def test_render_drops_tutorial_and_empty():
    assert ap.render_print_json({"cmd": "PrintJSON", "type": "Tutorial", "data": [{"text": "Welcome"}]}, ctx()) is None
    assert ap.render_print_json({"cmd": "PrintJSON", "type": "ItemSend", "data": []}, ctx()) is None
    assert ap.render_print_json({"cmd": "PrintJSON", "data": [{"text": "  "}, "junk"]}, ctx()) is None


def test_server_slot_and_player_name_fallbacks():
    c = ctx()
    assert c.player_name(0) == "Archipelago"
    assert c.player_name(42) == "Player 42"
    c.players.pop(3)
    assert c.player_name(3) == "Inkcap"  # slot_info name when the player list lacks it


# -- handshake, cache, backlog ---------------------------------------------------------------------


def test_room_info_requests_missing_packages_then_connects(svc, cache):
    ap.save_cached_package("Lantern Quest", GAMES["Lantern Quest"])
    svc.settings = ap.ArchipelagoSettings(enabled=True, server="localhost", slot="Mossling", password="")
    out = svc.handle_packet(ROOM_INFO)
    assert [p["cmd"] for p in out] == ["GetDataPackage", "GetDataPackage", "Connect"]
    assert [p["games"] for p in out[:2]] == [["Tidepool Tales"], ["Archipelago"]]
    connect = out[-1]
    assert connect == {"cmd": "Connect", "password": None, "game": "", "name": "Mossling", "uuid": svc._uuid,
                       "version": {"major": 0, "minor": 6, "build": 9, "class": "Version"},
                       "items_handling": 0, "tags": ["TextOnly"], "slot_data": False}
    assert svc.ctx.items["Lantern Quest"][100] == "Glowberry Tonic"  # from the cache

    svc.handle_packet({"cmd": "DataPackage", "data": {"games": {"Tidepool Tales": GAMES["Tidepool Tales"]}}})
    assert svc.ctx.items["Tidepool Tales"][200] == "Lantern Shard"
    assert ap.load_cached_package("Tidepool Tales", "bbb222")["item_name_to_id"] == {"Lantern Shard": 200}
    assert ap.load_cached_package("Tidepool Tales", "other") is None
    assert ap.load_cached_package("Lantern Quest", "") is None


def test_connect_packet_defaults_and_password(svc):
    svc.settings = ap.ArchipelagoSettings(slot=" Mossling ", password="pw")
    pkt = svc.connect_packet(None)
    assert pkt["version"] == ap.CLIENT_VERSION and pkt["password"] == "pw" and pkt["name"] == "Mossling"
    assert svc.connect_packet({"major": "x"})["version"] == ap.CLIENT_VERSION


def test_cache_ignores_corrupt_or_foreign_files(cache):
    path = Path(ap._cache_file("Game", "sum1"))
    path.write_text("{not json", encoding="utf-8")
    assert ap.load_cached_package("Game", "sum1") is None
    path.write_text(json.dumps({"game": "Other"}), encoding="utf-8")
    assert ap.load_cached_package("Game", "sum1") is None
    ap.save_cached_package("Game", {"item_name_to_id": {}})  # no checksum: nothing written
    assert not list(cache.glob("*none*"))
    assert "/" not in Path(ap._cache_file("A/B: C", "../x")).name


def test_connected_messages_backlog_and_aliases(svc):
    svc.handle_packet(ROOM_INFO)
    for game, package in GAMES.items():
        svc.ctx.add_package(game, package)
    svc.handle_packet(CONNECTED)
    assert svc.status == "connected" and svc.status_detail == "Connected as Mossling: 3 players, 2 games"
    assert ("archipelago_status", svc.snapshot()) in svc.emitted
    svc.handle_packet(item_send(1, 2, 100, 500, 0))
    events = [e for e, _ in svc.emitted]
    assert events[-1] == "archipelago_message"
    assert svc.get_backlog()[0]["id"] == 1 and svc.get_backlog()[0]["sender"] == "Mossling"

    svc.handle_packet({"cmd": "RoomUpdate", "players": [{"team": 0, "slot": 2, "alias": "Pfa2", "name": "Brightcap"}]})
    svc.handle_packet(item_send(1, 2, 100, 500, 0))
    assert svc.get_backlog()[-1]["receiver"] == "Pfa2" and svc.get_backlog()[-1]["id"] == 2
    assert svc.handle_packet({"cmd": "Bounced", "data": {}}) == []
    assert svc.handle_packet({"cmd": "InvalidPacket", "text": "x"}) == []


def test_backlog_is_capped(svc):
    svc.handle_packet(CONNECTED)
    for _ in range(ap.BACKLOG_SIZE + 5):
        svc.handle_print_json({"cmd": "PrintJSON", "type": "ServerChat", "data": [{"text": "hi"}]})
    log = svc.get_backlog()
    assert len(log) == ap.BACKLOG_SIZE and log[0]["id"] == 6 and log[-1]["id"] == ap.BACKLOG_SIZE + 5


def test_connection_refused_raises(svc):
    with pytest.raises(ap._Refused) as info:
        svc.handle_packet({"cmd": "ConnectionRefused", "errors": ["InvalidSlot"]})
    assert info.value.errors == ["InvalidSlot"]


# -- settings -------------------------------------------------------------------------------------


def test_settings_round_trip_encrypts_password(svc, monkeypatch):
    restarts = []
    monkeypatch.setattr(svc, "restart", lambda: restarts.append(1))
    assert svc.save_settings(ap.ArchipelagoSettings(True, " archipelago.gg:1 ", " Mossling ", "secret"))
    saved = svc.store[ap.DB_PATH]
    assert saved["password"] and saved["password"] != "secret"
    assert saved["server"] == "archipelago.gg:1" and saved["slot"] == "Mossling" and restarts == [1]
    assert svc.save_settings(ap.ArchipelagoSettings(), restart=False) and restarts == [1]

    svc.save_settings(ap.ArchipelagoSettings(True, "h", "s", "secret"), restart=False)
    fresh = ap.ArchipelagoService()
    assert fresh.load() == ap.ArchipelagoSettings(True, "h", "s", "secret")
    assert fresh.load() is fresh.settings  # loaded once


def test_start_needs_settings(svc, monkeypatch):
    started = []
    monkeypatch.setattr(threading.Thread, "start", lambda self: started.append(self.name))
    svc._loaded = True
    svc.start()
    assert svc.status == "off" and svc.status_detail == "" and not started
    svc.settings = ap.ArchipelagoSettings(enabled=True)
    svc.start()
    assert svc.status_detail == "Add the server and slot name first" and not started
    svc.settings = ap.ArchipelagoSettings(enabled=True, server="localhost", slot="Mossling")
    svc.start()
    assert started == ["Archipelago"]


# -- connection loop -------------------------------------------------------------------------------


class FakeWS:
    """Replays server frames; then either times out (stop set) or drops the connection."""

    def __init__(self, frames, svc=None, then="close"):
        self.frames = list(frames)
        self.sent = []
        self.closed = False
        self.svc, self.then = svc, then

    def recv(self, timeout=None):
        if self.frames:
            return self.frames.pop(0)
        if self.then == "stop":
            self.svc._stop.set()
            raise TimeoutError
        raise ConnectionError("dropped")

    def send(self, data):
        self.sent.append(json.loads(data))

    def close(self):
        self.closed = True


def run_loop(svc, monkeypatch, sockets):
    opened = []

    def fake_open(uri):
        opened.append(uri)
        ws = sockets.pop(0)
        if isinstance(ws, Exception):
            raise ws
        return ws

    monkeypatch.setattr(svc, "_open", fake_open)
    waits = []
    monkeypatch.setattr(svc._stop, "wait", lambda d: waits.append(d) or (svc._stop.set() if not sockets else None))
    svc._run()
    return opened, waits


def test_session_handshake_then_messages(svc, monkeypatch):
    svc.settings = ap.ArchipelagoSettings(enabled=True, server="ws://localhost:38281", slot="Mossling")
    packages = {"cmd": "DataPackage", "data": {"games": GAMES}}
    ws = FakeWS([json.dumps([ROOM_INFO]), json.dumps([packages, CONNECTED]),
                 json.dumps([item_send(3, 3, 200, 600, 1)]), "garbage"], svc, then="stop")
    opened, _ = run_loop(svc, monkeypatch, [ws])
    assert opened == ["ws://localhost:38281"]
    assert [p["cmd"] for p in ws.sent[0]] == ["GetDataPackage"] * 3 + ["Connect"]
    assert ws.closed and svc.get_backlog()[0]["text"] == "Inkcap found their Lantern Shard (Tidepool Cave Ledge)"


def test_wss_falls_back_to_ws_and_reconnects_after_drop(svc, monkeypatch):
    svc.settings = ap.ArchipelagoSettings(enabled=True, server="localhost:1234", slot="Mossling")
    first = FakeWS([json.dumps([CONNECTED])])  # joins, then drops
    second = FakeWS([], svc, then="stop")
    opened, waits = run_loop(svc, monkeypatch, [OSError("ssl"), first, OSError("ssl"), second])
    assert opened == ["wss://localhost:1234", "ws://localhost:1234", "wss://localhost:1234", "ws://localhost:1234"]
    assert waits == [2.0]  # back-off resets after a successful join


def test_fatal_refusal_stops_retrying(svc, monkeypatch):
    svc.settings = ap.ArchipelagoSettings(enabled=True, server="ws://h:1", slot="Nobody")
    ws = FakeWS([json.dumps([ROOM_INFO]), json.dumps([{"cmd": "ConnectionRefused", "errors": ["InvalidSlot"]}])])
    opened, waits = run_loop(svc, monkeypatch, [ws, FakeWS([])])
    assert opened == ["ws://h:1"] and waits == []
    assert svc.status == "error" and "slot name" in svc.status_detail


def test_bad_address_stops_and_unreachable_retries_with_backoff(svc, monkeypatch):
    svc.settings = ap.ArchipelagoSettings(enabled=True, server="ftp://nope", slot="Mossling")
    opened, waits = run_loop(svc, monkeypatch, [])
    assert opened == [] and waits == [] and svc.status == "error"

    svc._stop.clear()
    svc.settings = ap.ArchipelagoSettings(enabled=True, server="ws://h:1", slot="Mossling")
    opened, waits = run_loop(svc, monkeypatch, [OSError("refused"), OSError("refused"), OSError("refused")])
    assert waits[:2] == [2.0, 4.0] and svc.status == "error" and "refused" in svc.status_detail


def test_room_link_is_resolved_each_connect(svc, monkeypatch):
    svc.settings = ap.ArchipelagoSettings(enabled=True, server="https://archipelago.gg/room/abc", slot="Mossling")
    monkeypatch.setattr(ap, "resolve_room", lambda rid, base: ("archipelago.gg", 50000))
    opened, _ = run_loop(svc, monkeypatch, [FakeWS([], svc, then="stop")])
    assert opened == ["wss://archipelago.gg:50000"]


def test_stop_closes_socket_and_joins(svc):
    ws = FakeWS([])
    svc._ws = ws
    svc.status = "connected"
    svc.stop()
    assert ws.closed and svc._stop.is_set() and svc.status == "off"


def test_singleton_helpers(monkeypatch):
    monkeypatch.setattr(ap, "_instance", None)
    first = ap.get_archipelago_service()
    assert ap.get_archipelago_service() is first
    calls = []
    monkeypatch.setattr(first, "start", lambda: calls.append("start"))
    monkeypatch.setattr(first, "stop", lambda t: calls.append(("stop", t)))
    ap.start_archipelago_service()
    ap.stop_archipelago_service(1.5)
    assert calls == ["start", ("stop", 1.5)]
