# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Following an Archipelago room through the website's tracker API (fake HTTP, no network)."""

from __future__ import annotations

import copy
import sys
import threading
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pytest  # noqa: E402
import requests  # noqa: E402

from modules import archipelago_service as ap, archipelago_tracker as at  # noqa: E402

BASE = "https://archipelago.gg"
ROOM = {"tracker": "TrK-1", "last_port": 0, "players": [
    ["Mossling", "Lantern Quest"], ["Brightcap", "Lantern Quest"], ["Inkcap", "Tidepool Tales"]]}
STATIC = {"groups": [{"slot": 4, "name": "Everyone", "members": [1, 2]}],
          "datapackage": {"Lantern Quest": {"checksum": "aaa111"}, "Tidepool Tales": {"checksum": "bbb222"},
                          "Archipelago": {"checksum": "ccc333"}},
          "player_game": [], "player_locations_total": []}
PACKAGES = {
    "aaa111": {"item_name_to_id": {"Glowberry Tonic": 100, "Copper Compass": 101},
               "location_name_to_id": {"Mossy Hollow Chest": 500, "Old Mill Cellar": 501}, "checksum": "aaa111"},
    "bbb222": {"item_name_to_id": {"Lantern Shard": 200}, "location_name_to_id": {"Tidepool Cave Ledge": 600},
               "checksum": "bbb222"},
    "ccc333": {"item_name_to_id": {"Nothing": -1}, "location_name_to_id": {"Cheat Console": -1, "Server": -2},
               "checksum": "ccc333"},
}


class Resp:
    def __init__(self, data, status=200):
        self.data, self.status_code = data, status

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(str(self.status_code))

    def json(self):
        if isinstance(self.data, Exception):
            raise self.data
        return copy.deepcopy(self.data)


class Site:
    """The WebHost: ``tracker`` is the current room state; ``fail`` maps a path prefix to an answer."""

    def __init__(self):
        self.calls, self.fail = [], {}
        self.items = {1: [], 2: [], 3: []}
        self.hints = {1: [], 2: [], 3: [], 4: []}
        self.status = {1: 20, 2: 0, 3: 20}
        self.aliases = {}

    def get(self, url, timeout):
        assert url.startswith(f"{BASE}/api/")
        path = url[len(f"{BASE}/api/"):]
        self.calls.append(path)
        for prefix, answer in self.fail.items():
            if path.startswith(prefix):
                if isinstance(answer, Exception):
                    raise answer
                return answer
        if path == "room_status/abc":
            return Resp(ROOM)
        if path == "static_tracker/TrK-1":
            return Resp(STATIC)
        if path.startswith("datapackage/"):
            return Resp(PACKAGES[path.split("/")[1]])
        assert path == "tracker/TrK-1"

        def rows(key, values):
            return [{"team": 0, "player": p, key: v} for p, v in values.items()]

        return Resp({"aliases": rows("alias", {p: self.aliases.get(p) for p in (1, 2, 3)}),
                     "player_items_received": rows("items", self.items), "hints": rows("hints", self.hints),
                     "player_status": rows("status", self.status)})


@pytest.fixture
def site(monkeypatch, tmp_path):
    monkeypatch.setattr(ap, "_cache_dir", lambda: str(tmp_path))
    return Site()


def feed(site, slot="Mossling"):
    return at.TrackerFeed("abc", BASE, slot, http_get=site.get)


def rendered(f, packets):
    return [ap.render_print_json(p, f.ctx) for p in packets]


def test_first_poll_is_the_baseline_then_only_new_items(site):
    site.items[2] = [[100, 500, 1, 0]]
    site.status[3] = 30
    f = feed(site)
    assert f.poll() == []
    assert f.poll() == []
    site.items[2].append([101, 501, 1, 1])
    site.items[3].append([200, 600, 3, 4])
    msgs = rendered(f, f.poll())
    assert [m["text"] for m in msgs] == ["Mossling sent Copper Compass to Brightcap (Old Mill Cellar)",
                                         "Inkcap found their Lantern Shard (Tidepool Cave Ledge)"]
    assert (msgs[0]["category"], msgs[0]["item_class"], msgs[0]["sender_self"]) == ("item", "progression", True)
    assert (msgs[1]["category"], msgs[1]["item_class"], msgs[1]["involves_self"]) == ("self_item", "trap", False)
    assert f.poll() == []


def test_never_touches_the_room_page_or_joins(site):
    f = feed(site)
    f.poll()
    f.poll()
    assert site.calls == ["room_status/abc", "static_tracker/TrK-1", "datapackage/aaa111", "datapackage/bbb222",
                          "datapackage/ccc333", "tracker/TrK-1", "tracker/TrK-1"]
    other = feed(site)
    site.calls.clear()
    other.open()
    assert site.calls == ["room_status/abc", "static_tracker/TrK-1"]  # packages came from the disk cache


def test_item_link_item_shows_once_for_the_group(site):
    f = feed(site)
    f.poll()
    site.items[1].append([100, 600, 3, 2])
    site.items[2].append([100, 600, 3, 2])
    (msg,) = rendered(f, f.poll())
    assert msg["text"] == "Inkcap sent Glowberry Tonic to Everyone (Tidepool Cave Ledge)"
    assert msg["receiver_self"]


def test_starting_items_are_skipped_and_cheats_are_counted(site):
    f = feed(site)
    f.poll()
    site.items[1] += [[100, -2, 0, 0], [101, -1, 0, 0], [101, -1, 0, 0]]
    site.items[3] += [[200, -1, 3, 0]]
    msgs = rendered(f, f.poll())
    assert [m["text"] for m in msgs] == ['Cheat console: sending 2 of "Copper Compass" to Mossling',
                                         'Cheat console: sending "Lantern Shard" to Inkcap']
    assert {m["category"] for m in msgs} == {"cheat"}
    site.items[1].append([101, -1, 0, 0])
    assert [m["text"] for m in rendered(f, f.poll())] == ['Cheat console: sending "Copper Compass" to Mossling']


def test_hints_show_once_and_not_again_when_found(site):
    f = feed(site)
    f.poll()
    hint = [2, 3, 600, 101, False, "", 1, 30]
    site.hints[2], site.hints[3] = [hint], [hint]
    site.hints[1] = [[1, 2, 500, 100, False, "Secret Door", 0, 0]]
    msgs = rendered(f, f.poll())
    assert [m["text"] for m in msgs] == [
        "[Hint]: Mossling's Glowberry Tonic is at Mossy Hollow Chest in Brightcap's World at Secret Door. (unspecified)",
        "[Hint]: Brightcap's Copper Compass is at Tidepool Cave Ledge in Inkcap's World. (priority)"]
    assert msgs[1]["found"] is False and msgs[1]["segments"][-1]["status"] == "priority"
    found = [2, 3, 600, 101, True, "", 1, 40]
    site.hints[2], site.hints[3] = [found], [found]
    assert f.poll() == []


def test_goal_and_alias(site):
    f = feed(site)
    f.poll()
    site.aliases[2] = "Capper"
    site.status[2] = 30
    (msg,) = rendered(f, f.poll())
    assert msg["text"] == "Capper (Brightcap) (Team #1) has completed their goal."
    assert msg["category"] == "goal" and msg["sender"] == "Capper (Brightcap)"
    assert f.poll() == []


def test_slot_name_is_optional_but_must_exist(site):
    f = feed(site, slot="")
    f.poll()
    site.items[1].append([100, 500, 1, 0])
    (msg,) = rendered(f, f.poll())
    assert msg["sender"] == "Mossling" and not msg["involves_self"]
    with pytest.raises(ValueError, match="slot name"):
        feed(site, slot="Nobody").poll()


def test_errors_are_fatal_only_when_the_user_must_act(site):
    site.fail = {"room_status": Resp({}, 404)}
    with pytest.raises(ValueError, match="wasn't found"):
        feed(site).poll()
    for answer in (requests.ConnectionError("down"), Resp({}, 503), Resp(requests.JSONDecodeError("x", "", 0)),
                   Resp(["odd"])):
        site.fail = {"static_tracker": answer}
        with pytest.raises(ConnectionError):
            feed(site).poll()


def test_failed_poll_loses_nothing(site):
    f = feed(site)
    f.poll()
    site.items[1].append([100, 500, 1, 0])
    site.fail = {"tracker/": Resp({}, 500)}
    with pytest.raises(ConnectionError):
        f.poll()
    site.fail = {}
    assert len(f.poll()) == 1


def test_missing_package_and_malformed_rows_are_tolerated(site):
    site.fail = {"datapackage/aaa111": Resp({}, 404)}
    f = feed(site)
    f.poll()
    site.items[1] += [None, [1], [100, 500, 1]]
    site.hints[1] = ["bad", [1]]
    (msg,) = rendered(f, f.poll())
    assert msg["text"] == "Mossling found their Item 100 (Location 500)"


# -- through the service -------------------------------------------------------------------------


@pytest.fixture
def svc(monkeypatch, site):
    from modules import web_engine

    monkeypatch.setattr("modules.reconnect.random.uniform", lambda a, b: 0.0)
    s = ap.ArchipelagoService()
    s.emitted = []
    emit = lambda event, payload: s.emitted.append((event, payload))  # noqa: E731
    monkeypatch.setattr(s, "_emit", emit)
    monkeypatch.setattr(web_engine, "web_engine_instance", SimpleNamespace(safe_emit=emit), raising=False)
    monkeypatch.setattr(requests, "get", site.get)
    monkeypatch.setattr(s, "_open", lambda uri: pytest.fail("joined the room"))
    monkeypatch.setattr(ap, "resolve_room", lambda *a: pytest.fail("woke the room"))
    s.settings = ap.ArchipelagoSettings(True, f"{BASE}/room/abc", "Mossling", "", no_join=True)
    s._loaded = True
    return s


def test_service_follows_and_recovers_without_joining(svc, site, monkeypatch):
    waits, seen = [], []

    def wait(delay):
        waits.append(delay)
        seen.append(svc.status)
        if len(waits) == 1:
            site.items[2].append([100, 500, 1, 0])
            site.fail = {"tracker/": Resp({}, 502)}
        elif len(waits) == 2:
            site.fail = {}
        else:
            svc._stop.set()

    monkeypatch.setattr(svc._stop, "wait", wait)
    svc._run()
    assert waits == [at.POLL_INTERVAL_S, 2.0, at.POLL_INTERVAL_S]
    assert seen == ["connected", "connecting", "connected"]
    assert svc.status_detail == "Following without joining: 3 players, 2 games"
    assert [m["text"] for m in svc.get_backlog()] == ["Mossling sent Glowberry Tonic to Brightcap (Mossy Hollow Chest)"]
    assert [e for e, _ in svc.emitted].count("archipelago_message") == 1
    assert svc.snapshot()["slot"] == "Mossling"


def test_service_needs_a_room_link(svc):
    svc.settings.server = "archipelago.gg:38281"
    svc._run()
    assert svc.status == "error" and "room link" in svc.status_detail


def test_joining_stays_the_default_and_slot_is_optional_without_it():
    assert ap.ArchipelagoSettings().no_join is False
    assert not ap.ArchipelagoSettings(server="x").credentials_ready()
    assert ap.ArchipelagoSettings(server="x", no_join=True).credentials_ready()


def test_worker_that_outlives_stop_stays_stopped(svc, site, monkeypatch):
    entered, release = threading.Event(), threading.Event()
    real_get = site.get

    def slow_get(url, timeout):
        entered.set()
        assert release.wait(5)
        return real_get(url, timeout)

    monkeypatch.setattr(requests, "get", slow_get)
    svc.start()
    old = svc._thread
    assert entered.wait(5)
    svc.stop(join_timeout=0.05)
    monkeypatch.setattr(threading.Thread, "start", lambda self: None)
    svc.start()
    release.set()
    old.join(5)
    assert not old.is_alive() and svc.status == "off" and not svc._stop.is_set()
