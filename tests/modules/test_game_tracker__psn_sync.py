# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""PlayStation library sync: silent first import, deltas, cache entries, naming, edits."""

from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
from psnawp_api.models.trophies import PlatformType

from modules import psnapi
from modules.game_tracker import psn_sync
from modules.game_tracker.models import PSN, TrackerSettings
from modules.game_tracker.store import GameTrackerStore


def ts(**kw):
    return SimpleNamespace(bronze=kw.get("b", 0), silver=kw.get("s", 0), gold=kw.get("g", 0), platinum=kw.get("p", 0))


def title(comm_id, name, earned, defined, progress, platform="PS5", updated=None):
    return SimpleNamespace(
        np_communication_id=comm_id, title_name=name, title_platform=frozenset({PlatformType(platform)}),
        title_icon_url=f"https://img/{comm_id}.png", earned_trophies=earned, defined_trophies=defined, progress=progress,
        last_updated_datetime=updated or datetime(2026, 1, 2, tzinfo=timezone.utc), has_trophy_groups=False,
    )


def trophy(name, grade, earned_at, rate=12.5, earned=True, group="default"):
    return SimpleNamespace(trophy_id=name, trophy_group_id=group, trophy_hidden=False, trophy_name=name,
                           trophy_detail=f"{name} detail", trophy_icon_url=f"https://t/{name}",
                           trophy_type=SimpleNamespace(value=grade), earned=earned, trophy_earn_rate=rate,
                           earned_date_time=datetime.fromtimestamp(earned_at, tz=timezone.utc) if earned else None)


class FakeUser:
    def __init__(self, client):
        self.client = client

    def trophy_titles(self, limit=None, offset=0, page_size=50):
        return iter(self.client.titles[offset:offset + page_size])

    def trophies(self, np_communication_id, platform, include_progress, trophy_group_id):
        self.client.trophy_calls.append((np_communication_id, platform, trophy_group_id))
        return iter(self.client.trophies.get(np_communication_id, []))


class FakeClient:
    def __init__(self, titles=(), account="acct-1"):
        self.titles = list(titles)
        self.trophies = {}
        self.trophy_calls = []
        self.earned_calls = []
        self.earned_error = False
        self.group_earned = {}
        self.group_earned_calls = []
        self.account = account
        self.connected = True
        self.api = SimpleNamespace(user=lambda account_id: FakeUser(self))

    def is_connected(self):
        return self.connected

    def get_trophy_target_account_id(self):
        return self.account

    def get_earned_trophies(self, comm_id, label):
        """The account's half of a list (PSNClient.get_earned_trophies)."""
        self.earned_calls.append(comm_id)
        if self.earned_error:
            return None
        return {str(t.trophy_id): {"earned": bool(t.earned), "rarity": t.trophy_earn_rate,
                                   "earned_at": t.earned_date_time.timestamp() if t.earned_date_time else 0.0}
                for t in self.trophies.get(comm_id, [])}

    def get_earned_trophy_groups(self, comm_id, label):
        self.group_earned_calls.append(comm_id)
        return self.group_earned.get(comm_id)

    def user_for(self, account_id, online_id=None):
        return self.api.user(account_id=account_id)

    def resolve_np_communication_id_from_np_title_id(self, np_title_id):
        return {"PPSA00001_00": "NPWR99999_00"}.get(np_title_id)


@pytest.fixture
def cache(monkeypatch):
    docs = {}
    # The sync reads cache documents through psnapi's in-memory index: start each test without one.
    monkeypatch.setattr(psnapi, "_game_cache_by_title_id", {})
    monkeypatch.setattr(psnapi, "_game_cache_by_name", {})
    monkeypatch.setattr(psnapi, "_game_cache_by_comm_id", {})
    monkeypatch.setattr(psnapi, "_game_cache_index_loaded", False)
    monkeypatch.setattr(psnapi, "load_all_psn_game_cache_docs_from_db", lambda: [dict(d) for d in docs.values()])
    monkeypatch.setattr(psnapi, "get_psn_game_cache_by_comm_id", lambda cid: dict(docs[cid]) if cid in docs else None)

    def store(doc):
        docs[doc["np_communication_id"]] = dict(doc)
        return True

    def update(cid, updates):
        if cid not in docs:
            return False
        docs[cid].update(updates)
        return True

    monkeypatch.setattr(psnapi, "store_psn_game_cache_in_db", store)
    monkeypatch.setattr(psnapi, "update_psn_game_cache_in_db", update)
    monkeypatch.setattr(psnapi, "delete_psn_game_cache_in_db", lambda cid: docs.pop(cid, None) is not None)
    return docs


@pytest.fixture
def db(tmp_path):
    return GameTrackerStore(db_path=str(tmp_path / "gt.db"))


SETTINGS = TrackerSettings(milestones=[25, 50, 75])


def test_platform_label_prefers_newest_console():
    assert psn_sync.platform_label(frozenset({PlatformType.PS4, PlatformType.PS5})) == "PS5"
    assert psn_sync.platform_label("PSVITA") == "PS Vita"
    assert psn_sync.platform_label(["PSPC"]) == "PC"
    assert psn_sync.platform_label(None) == "" and psn_sync.platform_label([PlatformType.UNKNOWN]) == ""


def test_first_import_is_silent_and_fills_store_and_cache(db, cache):
    client = FakeClient([title("NPWR00001_00", "ELDEN RING", ts(b=5), ts(b=10, p=1), 30),
                         title("NPWR00002_00", "Astro", ts(b=2, p=1), ts(b=2, p=1), 100, platform="PS4")])
    seen = []
    events = psn_sync.sync_library(client, db, SETTINGS, progress=lambda d, t: seen.append((d, t)))
    assert events == []
    assert db.baseline(PSN)["account"] == "acct-1"
    games = db.games_by_id(PSN)
    assert games["NPWR00001_00"].progress == 30 and games["NPWR00002_00"].platform_label == "PS4"
    assert games["NPWR00001_00"].last_played > 0 and games["NPWR00001_00"].first_seen > 0
    assert set(cache) == {"NPWR00001_00", "NPWR00002_00"}
    assert cache["NPWR00001_00"]["trophy_name"] == "ELDEN RING" and cache["NPWR00001_00"]["cover_art_url"]
    assert seen[-1] == (2, 2)
    assert client.trophy_calls == []


def test_later_sync_reports_unlocks_with_names(db, cache):
    client = FakeClient([title("NPWR00001_00", "ELDEN RING", ts(b=5), ts(b=10, g=1), 20)])
    psn_sync.sync_library(client, db, SETTINGS)
    client.titles = [title("NPWR00001_00", "ELDEN RING", ts(b=6, g=1), ts(b=10, g=1), 40)]
    client.trophies["NPWR00001_00"] = [trophy("Gold one", "gold", 200), trophy("Newest bronze", "bronze", 300),
                                       trophy("Old bronze", "bronze", 100)]
    events = psn_sync.sync_library(client, db, SETTINGS)
    assert [(e.kind, e.unlock_grade, e.unlock_name) for e in events if e.kind == "unlock"] == [
        ("unlock", "bronze", "Newest bronze"), ("unlock", "gold", "Gold one")]
    assert [e.milestone for e in events if e.kind == "milestone"] == [25]
    assert events[0].unlock_rarity == 12.5 and events[0].unlock_description == "Newest bronze detail"


def test_new_game_after_import_is_started(db, cache):
    client = FakeClient([title("NPWR00001_00", "A", ts(b=1), ts(b=10), 5)])
    psn_sync.sync_library(client, db, SETTINGS)
    client.titles.append(title("NPWR00003_00", "New", ts(b=1), ts(b=10), 5))
    events = psn_sync.sync_library(client, db, SETTINGS)
    assert [e.kind for e in events] == ["started", "unlock"]


def test_account_switch_wipes_and_reimports_silently(db, cache):
    client = FakeClient([title("NPWR00001_00", "A", ts(b=1), ts(b=10), 5)])
    psn_sync.sync_library(client, db, SETTINGS)
    other = FakeClient([title("NPWR00007_00", "B", ts(b=9), ts(b=10), 90)], account="acct-2")
    assert psn_sync.sync_library(other, db, SETTINGS) == []
    assert set(db.games_by_id(PSN)) == {"NPWR00007_00"}
    assert db.baseline(PSN)["account"] == "acct-2"


def test_unavailable_client_returns_none(db, cache):
    assert psn_sync.sync_library(None, db, SETTINGS) is None
    c = FakeClient()
    c.connected = False
    assert psn_sync.sync_library(c, db, SETTINGS) is None

    class Broken(FakeClient):
        def __init__(self):
            super().__init__()
            self.api = SimpleNamespace(user=lambda account_id: (_ for _ in ()).throw(RuntimeError("boom")))

    assert psn_sync.sync_library(Broken(), db, SETTINGS) is None
    assert db.baseline(PSN) is None


def test_user_edits_survive_syncs(db, cache):
    client = FakeClient([title("NPWR00001_00", "ELDEN RING", ts(b=1), ts(b=10), 5)])
    psn_sync.sync_library(client, db, SETTINGS)
    game, err = psn_sync.apply_edit(db, "NPWR00001_00", title="Elden Ring", np_title_id="ppsa04609_00", hidden=True)
    assert err == "" and game.display_title == "Elden Ring" and game.np_title_id == "PPSA04609_00"
    assert cache["NPWR00001_00"]["presence_name"] == "Elden Ring" and cache["NPWR00001_00"]["np_title_id"] == "PPSA04609_00"
    psn_sync.sync_library(client, db, SETTINGS)
    again = db.get_game(PSN, "NPWR00001_00")
    assert again.title_override == "Elden Ring" and again.hidden and again.np_title_id == "PPSA04609_00"


def test_existing_cache_entry_keeps_presence_name(db, cache):
    cache["NPWR00001_00"] = {"np_communication_id": "NPWR00001_00", "presence_name": "Elden Ring", "np_title_id": "PPSA1_00",
                             "trophy_name": "", "cover_art_url": None}
    psn_sync.sync_library(FakeClient([title("NPWR00001_00", "ELDEN RING", ts(), ts(b=1), 0)]), db, SETTINGS)
    g = db.get_game(PSN, "NPWR00001_00")
    assert g.display_title == "Elden Ring" and g.np_title_id == "PPSA1_00"
    assert cache["NPWR00001_00"]["presence_name"] == "Elden Ring"
    assert cache["NPWR00001_00"]["trophy_name"] == "ELDEN RING" and cache["NPWR00001_00"]["cover_art_url"]


def test_npwr_edit_moves_game_and_cache_entry(db, cache):
    psn_sync.sync_library(FakeClient([title("NPWR00001_00", "A", ts(), ts(b=1), 0)]), db, SETTINGS)
    game, err = psn_sync.apply_edit(db, "NPWR00001_00", np_communication_id="npwr00005_00")
    assert err == "" and game.game_id == "NPWR00005_00"
    assert "NPWR00005_00" in cache and "NPWR00001_00" not in cache
    assert db.get_game(PSN, "NPWR00001_00") is None


@pytest.mark.parametrize("value", ["NPWR1_00", "CUSA00001_00", ""])
def test_bad_npwr_is_refused(db, cache, value):
    psn_sync.sync_library(FakeClient([title("NPWR00001_00", "A", ts(), ts(b=1), 0)]), db, SETTINGS)
    game, err = psn_sync.apply_edit(db, "NPWR00001_00", np_communication_id=value)
    assert game is None and "NPWR12345_00" in err


def test_npwr_already_used_and_unknown_game(db, cache):
    psn_sync.sync_library(FakeClient([title("NPWR00001_00", "A", ts(), ts(b=1), 0),
                                      title("NPWR00002_00", "B", ts(), ts(b=1), 0)]), db, SETTINGS)
    assert "already tracked" in psn_sync.apply_edit(db, "NPWR00001_00", np_communication_id="NPWR00002_00")[1]
    assert psn_sync.apply_edit(db, "NPWR00404_00", title="x")[0] is None


def test_observe_title_waits_for_import_then_reports(db, cache):
    client = FakeClient([title("NPWR00001_00", "A", ts(b=1), ts(b=10), 10)])
    result = {"np_communication_id": "NPWR00001_00", "np_title_id": "PPSA1_00", "title_name": "A",
              "earned_trophies": {"bronze": 3, "total": 3}, "defined_trophies": {"bronze": 10, "total": 10},
              "progress": 30, "platform": frozenset({PlatformType.PS5}), "icon_url": "https://i"}
    assert psn_sync.observe_title(client, db, SETTINGS, result) == []  # no import yet
    psn_sync.sync_library(client, db, SETTINGS)
    events = psn_sync.observe_title(client, db, SETTINGS, result)
    assert [e.kind for e in events] == ["unlock", "unlock", "milestone"]
    g = db.get_game(PSN, "NPWR00001_00")
    assert g.np_title_id == "PPSA1_00" and g.earned["bronze"] == 3
    assert psn_sync.observe_title(client, db, SETTINGS, {}) == []


def test_resolve_and_remove(db, cache):
    assert psn_sync.resolve_npwr(FakeClient(), "ppsa00001_00") == "NPWR99999_00"
    assert psn_sync.resolve_npwr(None, "x") is None
    psn_sync.sync_library(FakeClient([title("NPWR00001_00", "A", ts(), ts(b=1), 0)]), db, SETTINGS)
    assert psn_sync.remove_game(db, "NPWR00001_00") and "NPWR00001_00" not in cache
    assert psn_sync.cover_items(db.list_games()) == []


class GroupsUser(FakeUser):
    def trophy_groups_summary(self, np_communication_id, platform, include_progress):
        assert include_progress is False  # names and totals only; the earned half is its own request
        self.client.group_def_calls.append((np_communication_id, platform))
        return SimpleNamespace(trophy_groups=[
            SimpleNamespace(trophy_group_id="default", trophy_group_name=None, defined_trophies=ts(b=4)),
            SimpleNamespace(trophy_group_id="001", trophy_group_name="DLC", defined_trophies=ts(g=2)),
        ])


def groups_client():
    client = FakeClient()
    client.group_def_calls = []
    client.api = SimpleNamespace(user=lambda account_id: GroupsUser(client))
    client.group_earned["NPWR00001_00"] = {"default": {"earned": {"bronze": 3}, "progress": 0},
                                            "001": {"earned": {"gold": 1}, "progress": 50}}
    return client


def test_group_progress_is_cached_and_safe(monkeypatch, db):
    monkeypatch.setattr(psn_sync, "_groups_cache", {})
    client = groups_client()
    groups = psn_sync.group_progress(client, "NPWR00001_00", "PS4", store=db)
    assert groups == [
        {"id": "default", "name": "Base game", "earned": 3, "defined": 4, "progress": 75},
        {"id": "001", "name": "DLC", "earned": 1, "defined": 2, "progress": 50},
    ]
    assert psn_sync.group_progress(client, "NPWR00001_00", "PS4", store=db) is groups
    assert client.group_def_calls == [("NPWR00001_00", PlatformType.PS4)] and client.group_earned_calls == ["NPWR00001_00"]
    assert psn_sync.group_progress(None, "NPWR00002_00", "PS5") is None
    broken = FakeClient()
    broken.api = SimpleNamespace(user=lambda account_id: (_ for _ in ()).throw(RuntimeError("x")))
    broken.group_earned["NPWR00003_00"] = {}
    assert psn_sync.group_progress(broken, "NPWR00003_00", "PS5", store=db) is None
    assert psn_sync.group_progress(FakeClient(), "NPWR00004_00", "PS5", store=db) is None  # earned half unavailable


def test_group_names_and_totals_are_read_once(monkeypatch, db):
    monkeypatch.setattr(psn_sync, "_groups_cache", {})
    client = groups_client()
    psn_sync.group_progress(client, "NPWR00001_00", "PS4", defined=ts(b=4, g=2), store=db)
    psn_sync._groups_cache.clear()  # ten minutes later
    client.group_earned["NPWR00001_00"]["default"]["earned"]["bronze"] = 4
    groups = psn_sync.group_progress(client, "NPWR00001_00", "PS4", defined=ts(b=4, g=2), store=db)
    assert groups[0]["earned"] == 4
    assert len(client.group_def_calls) == 1 and len(client.group_earned_calls) == 2  # one request per open
    psn_sync._groups_cache.clear()
    psn_sync.group_progress(client, "NPWR00001_00", "PS4", defined=ts(b=4, g=3), store=db)  # a DLC trophy landed
    assert len(client.group_def_calls) == 2


def test_service_group_progress(db, monkeypatch):
    from modules.game_tracker import service as svc

    service = svc.GameTrackerService(db, psn_client_fn=lambda: "client", steam_client_fn=lambda: None)
    assert service.group_progress("NPWR00404_00") is None
    db.upsert_games([psn_sync.title_to_game({"np_communication_id": "NPWR00001_00", "name": "A", "platform": "PS4"})])
    monkeypatch.setattr(psn_sync, "group_progress", lambda client, cid, label, **kw: [(client, cid, label)])
    assert service.group_progress("NPWR00001_00") == [("client", "NPWR00001_00", "PS4")]


# --------------------------------------------------------------------------- catalog: one request per read


def test_trophy_list_reads_definitions_once_then_only_the_earned_half(db):
    client = FakeClient()
    client.trophies["NPWR00001_00"] = [trophy("A", "bronze", 100), trophy("B", "gold", 0, earned=False, rate=3.0)]
    first = psn_sync.trophy_list(client, "NPWR00001_00", "PS5", defined={"bronze": 1, "gold": 1}, store=db)
    assert [(t["id"], t["earned"], t["grade"]) for t in first] == [("A", True, "bronze"), ("B", False, "gold")]
    assert first[1]["rarity"] == 3.0 and first[0]["name"] == "A" and first[0]["earned_at"] == 100
    assert len(client.trophy_calls) == 1 and client.earned_calls == ["NPWR00001_00"]
    again = psn_sync.trophy_list(client, "NPWR00001_00", "PS5", earned_only=True, defined={"bronze": 1, "gold": 1}, store=db)
    assert [t["id"] for t in again] == ["A"]
    assert len(client.trophy_calls) == 1 and len(client.earned_calls) == 2  # definitions came from the catalog


def test_trophy_list_rereads_definitions_when_a_dlc_lands(db):
    client = FakeClient()
    client.trophies["NPWR00001_00"] = [trophy("A", "bronze", 100)]
    psn_sync.trophy_list(client, "NPWR00001_00", "PS5", defined={"bronze": 1}, store=db)
    client.trophies["NPWR00001_00"].append(trophy("DLC1", "silver", 200))
    out = psn_sync.trophy_list(client, "NPWR00001_00", "PS5", defined={"bronze": 1, "silver": 1}, store=db)
    assert [t["id"] for t in out] == ["A", "DLC1"] and len(client.trophy_calls) == 2
    # Counts not known yet, but an earned trophy the list doesn't have: read the definitions again too.
    client.trophies["NPWR00001_00"].append(trophy("DLC2", "gold", 300))
    out = psn_sync.trophy_list(client, "NPWR00001_00", "PS5", store=db)
    assert [t["id"] for t in out] == ["A", "DLC1", "DLC2"] and len(client.trophy_calls) == 3


def test_trophy_list_unavailable(db):
    assert psn_sync.trophy_list(None, "NPWR00001_00", "PS5", store=db) is None
    client = FakeClient()
    client.earned_error = True
    assert psn_sync.trophy_list(client, "NPWR00001_00", "PS5", store=db) is None
    assert client.trophy_calls == []  # no definitions read when the earned half failed
    client.earned_error = False
    client.api = SimpleNamespace(user=lambda account_id: (_ for _ in ()).throw(RuntimeError("x")))
    assert psn_sync.trophy_list(client, "NPWR00001_00", "PS5", store=db) is None  # nothing cached, PSN failing


def test_goal_check_marker_survives_a_restart(db):
    from modules.game_tracker import goals as goal_kinds
    from modules.game_tracker import service as svc
    from modules.game_tracker.goals import GameGoal

    client = FakeClient()
    client.trophies["NPWR00001_00"] = [trophy("A", "bronze", 100)]
    game = psn_sync.title_to_game({"np_communication_id": "NPWR00001_00", "name": "A", "platform": "PS5",
                                   "earned": {"bronze": 1}, "defined": {"bronze": 2}})
    db.upsert_games([game])
    goal = GameGoal(platform=PSN, game_id="NPWR00001_00", kind=goal_kinds.UNLOCK, unlock_id="Z")
    service = svc.GameTrackerService(db, psn_client_fn=lambda: client, steam_client_fn=lambda: None)
    assert service._refresh_psn_unlocks(client, db.get_game(PSN, "NPWR00001_00"), [goal]) == []
    assert client.earned_calls == ["NPWR00001_00"]
    assert db.get_game(PSN, "NPWR00001_00").extra[svc.CHECKED_EARNED] == 1
    restarted = svc.GameTrackerService(db, psn_client_fn=lambda: client, steam_client_fn=lambda: None)
    restarted._refresh_psn_unlocks(client, db.get_game(PSN, "NPWR00001_00"), [goal])
    assert client.earned_calls == ["NPWR00001_00"]  # same earned total: not read again


# --------------------------------------------------------------------------- incremental sync


class PagedUser(FakeUser):
    """Yields titles lazily and records how far the sync read (psnawp asks for a page at a time)."""

    def trophy_titles(self, limit=None, offset=0, page_size=50):
        self.client.page_sizes.append(page_size)
        for i, t in enumerate(self.client.titles):
            self.client.read = i + 1
            yield t


def paged_client(n=12):
    client = FakeClient([title(f"NPWR{i:05d}_00", f"G{i}", ts(b=1), ts(b=10), 10) for i in range(n)])
    client.page_sizes, client.read = [], 0
    client.api = SimpleNamespace(user=lambda account_id: PagedUser(client))
    return client


def test_routine_sync_reads_only_the_recent_titles(db, cache):
    client = paged_client()
    psn_sync.sync_library(client, db, SETTINGS)  # first import: everything
    assert client.page_sizes == [psn_sync.PAGE_SIZE] and client.read == 12
    client.titles[0] = title("NPWR00000_00", "G0", ts(b=2), ts(b=10), 20)  # newest first: one unlock
    events = psn_sync.sync_library(client, db, SETTINGS)
    assert client.page_sizes[-1] == psn_sync.INCREMENTAL_PAGE_SIZE
    assert client.read == 1 + psn_sync.UNCHANGED_RUN_STOP  # stopped after a run of unchanged titles
    assert [e.kind for e in events] == ["unlock"]
    assert db.get_game(PSN, "NPWR00000_00").earned["bronze"] == 2


def test_full_listing_on_request_and_when_due(db, cache, monkeypatch):
    client = paged_client()
    psn_sync.sync_library(client, db, SETTINGS)
    psn_sync.sync_library(client, db, SETTINGS, full=True)
    assert client.page_sizes[-1] == psn_sync.PAGE_SIZE and client.read == 12
    full_at = db.get_meta(psn_sync.SYNC_META_KEY)["full_at"]
    now = psn_sync.time.time()
    monkeypatch.setattr(psn_sync.time, "time", lambda: full_at + psn_sync.FULL_SYNC_SEC + 1)
    psn_sync.sync_library(client, db, SETTINGS)
    assert client.page_sizes[-1] == psn_sync.PAGE_SIZE
    monkeypatch.setattr(psn_sync.time, "time", lambda: now)


def test_unchanged_titles_skip_the_cache_and_store_work(db, cache, monkeypatch):
    client = paged_client(3)
    psn_sync.sync_library(client, db, SETTINGS)
    monkeypatch.setattr(psnapi, "_game_cache_index_loaded", False)  # the fake cache store doesn't index
    writes = []
    monkeypatch.setattr(psn_sync, "_ensure_cache_doc", lambda game, docs: writes.append(game.game_id))
    assert psn_sync.sync_library(client, db, SETTINGS, full=True) == []
    assert writes == []


# --------------------------------------------------------------------------- what counts as already known


def platinum_client():
    return FakeClient([title("NPWR00001_00", "ELDEN RING", ts(b=20, s=10, g=3, p=1), ts(b=20, s=10, g=3, p=1), 100)])


def test_a_removed_game_comes_back_silently(db, cache):
    client = platinum_client()
    psn_sync.sync_library(client, db, SETTINGS)
    psn_sync.remove_game(db, "NPWR00001_00")
    assert psn_sync.sync_library(client, db, SETTINGS, full=True) == []
    assert db.get_game(PSN, "NPWR00001_00").has_platinum


def test_the_old_npwr_id_comes_back_silently(db, cache):
    client = platinum_client()
    psn_sync.sync_library(client, db, SETTINGS)
    assert psn_sync.apply_edit(db, "NPWR00001_00", np_communication_id="NPWR00009_00")[1] == ""
    assert psn_sync.sync_library(client, db, SETTINGS, full=True) == []
    assert set(db.games_by_id(PSN)) == {"NPWR00001_00", "NPWR00009_00"}


def test_a_game_an_older_version_removed_is_silent_on_the_first_start(db, cache):
    client = platinum_client()
    psn_sync.sync_library(client, db, SETTINGS)
    db.delete_game(PSN, "NPWR00001_00")
    db.delete_meta("seen:psn")  # older versions kept no list; their last full read was a moment ago
    assert psn_sync.sync_library(client, db, SETTINGS) == []
    client.titles.append(title("NPWR00003_00", "New", ts(b=1), ts(b=10), 5))
    assert [e.kind for e in psn_sync.sync_library(client, db, SETTINGS)] == ["started", "unlock"]


def test_an_edit_while_playstation_answers_stays(db, cache):
    client = platinum_client()
    psn_sync.sync_library(client, db, SETTINGS)
    client.titles = [title("NPWR00001_00", "ELDEN RING", ts(b=20, s=10, g=3, p=1), ts(b=21, s=10, g=3, p=1), 99)]
    listed = client.user_for

    def edit_meanwhile(account_id):
        psn_sync.apply_edit(db, "NPWR00001_00", title="My title", hidden=True)
        return listed(account_id)

    client.user_for = edit_meanwhile
    psn_sync.sync_library(client, db, SETTINGS)
    game = db.get_game(PSN, "NPWR00001_00")
    assert (game.title_override, game.hidden, game.defined["bronze"]) == ("My title", True, 21)


def test_clearing_the_title_brings_the_playstation_name_back(db, cache):
    cache["NPWR00001_00"] = {"np_communication_id": "NPWR00001_00", "presence_name": "Elden Ring",
                             "trophy_name": "ELDEN RING", "cover_art_url": "x"}
    client = platinum_client()
    psn_sync.sync_library(client, db, SETTINGS)
    for own in ("My title", "Another title"):
        assert psn_sync.apply_edit(db, "NPWR00001_00", title=own)[0].display_title == own
        assert cache["NPWR00001_00"]["presence_name"] == own
        psn_sync.sync_library(client, db, SETTINGS, full=True)
    assert psn_sync.apply_edit(db, "NPWR00001_00", title="")[0].display_title == "Elden Ring"
    assert cache["NPWR00001_00"]["presence_name"] == "Elden Ring"
    # A title an older version saved over the name: the trophy list's name is what's left.
    game = db.get_game(PSN, "NPWR00001_00")
    game.title_override = game.extra["presence_name"] = "Old own title"
    db.upsert_games([game])
    assert psn_sync.apply_edit(db, "NPWR00001_00", title="")[0].display_title == "ELDEN RING"
