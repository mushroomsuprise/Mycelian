# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""LiveSplit live (modules/livesplit_service.py): the protocol against a stand-in LiveSplit server on a
real socket, and what a run turns into (splits, golds, personal bests, resets, undone splits)."""

import os
import socket
import sys
import threading
import time

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from modules import livesplit_service as ls  # noqa: E402
from modules.game_tracker.speedrun import parse_segments  # noqa: E402

LSS = """<?xml version="1.0"?><Run version="1.7.0"><GameName>Celeste</GameName><CategoryName>Any%</CategoryName>
<AttemptCount>40</AttemptCount><AttemptHistory/><Segments>
<Segment><Name>-Start</Name><SplitTimes><SplitTime name="Personal Best"><RealTime>00:01:00.0000000</RealTime></SplitTime></SplitTimes>
<BestSegmentTime><RealTime>00:00:55.0000000</RealTime></BestSegmentTime></Segment>
<Segment><Name>{City} Boss</Name><SplitTimes><SplitTime name="Other"><RealTime>00:09:00</RealTime></SplitTime>
<SplitTime name="Personal Best"><RealTime>00:02:00.5000000</RealTime></SplitTime></SplitTimes>
<BestSegmentTime><RealTime>00:00:58.0000000</RealTime></BestSegmentTime></Segment>
</Segments></Run>"""


class FakeLiveSplit:
    """Answers like CommandServer.cs: one line per question, nothing for an unknown or empty one."""

    def __init__(self, path=""):
        self.values = {"getcurrenttimerphase": "NotRunning", "getsplitindex": "-1", "getcurrenttime": "00:00:00",
                       "getlastsplittime": "-", "getdelta": "-", "getgamename": "Celeste", "getcategoryname": "Any%",
                       "getattemptcount": "40", "gettimingmethod": "RealTime", "getsplitcount": "2", "getsplitspath": path,
                       "getfinaltime Personal Best": "00:02:00.5000000", "getsplitname 0": "-Start", "getsplitname 1": "{City} Boss",
                       "ping": "pong"}
        self.asked = []
        self.sock = socket.create_server(("127.0.0.1", 0))
        self.port = self.sock.getsockname()[1]
        threading.Thread(target=self._serve, daemon=True).start()

    def _serve(self):
        while True:
            try:
                conn, _ = self.sock.accept()
            except OSError:
                return
            threading.Thread(target=self._talk, args=(conn,), daemon=True).start()

    def _talk(self, conn):
        try:
            for line in conn.makefile("r", encoding="utf-8"):
                command = line.rstrip("\n")
                self.asked.append(command)
                answer = self.values.get(command, "")
                if answer:
                    conn.sendall((answer + "\n").encode())
        except OSError:
            pass

    def close(self):
        self.sock.close()


@pytest.fixture
def lss(tmp_path):
    p = tmp_path / "celeste.lss"
    p.write_text(LSS, encoding="utf-8")
    return str(p)


def info(**over):
    return {"game": "Celeste", "category": "Any%", "attempts": 40, "timing": "real", "names": ["Start", "Boss"], **over}


def tracker(segments=True, **over):
    t = ls.RunTracker()
    t.load(info(**over), parse_segments(LSS.encode()) if segments else None)
    assert t.update("NotRunning", -1, 0, None, None) == []
    return t


def kinds(changes):
    return [c["kind"] for c in changes]


def test_segments_come_from_the_split_file():
    start, boss = parse_segments(LSS.encode())
    assert (start.name, start.pb_real_ms, start.best_real_ms) == ("Start", 60000, 55000)
    assert (boss.name, boss.pb_real_ms, boss.best_real_ms, boss.best_game_ms) == ("Boss", 120500, 58000, None)


def test_client_keeps_answers_apart_when_one_is_missing():
    server = FakeLiveSplit()
    server.values["getgamename"] = ""
    client = ls.LiveSplitClient("127.0.0.1", server.port)
    try:
        assert client.ask("getgamename", "getcategoryname", "nonsense", "getdelta") == ["", "Any%", "", ""]
    finally:
        client.close()
        server.close()


def test_a_whole_run_with_a_gold_and_a_personal_best():
    t = tracker()
    assert kinds(t.update("Running", 0, 100, None, None)) == ["started"]
    assert t.update("Running", 0, 5000, None, None) == []
    changes = t.update("Running", 1, 54000, 54000, -6000)
    assert kinds(changes) == ["split", "gold"]
    f = t.event_fields(changes[1])
    assert (f["split_name"], f["split_number"], f["split_count"], f["time"], f["delta"], f["gold"], f["ahead"]) == (
        "Start", 1, 2, "54.00", "-6.00", True, True)
    changes = t.update("Ended", 2, 119000, 119000, -1500)
    assert kinds(changes) == ["split", "finished", "pb"]  # the second segment took 65 s: no gold
    f = t.event_fields(changes[-1])
    assert (f["time"], f["delta"], f["personal_best"], f["best_time"], f["finished"]) == ("1:59.00", "-1.50", True, "2:00.50", True)
    assert kinds(t.update("NotRunning", -1, 0, None, None)) == ["reset"]
    assert all(s.time_ms is None and not s.gold for s in t.run.splits)


def test_slower_run_is_finished_without_a_personal_best():
    t = tracker()
    t.update("Running", 0, 0, None, None)
    t.update("Running", 1, 70000, 70000, 10000)
    assert kinds(t.update("Ended", 2, 140000, 140000, 19500)) == ["split", "finished"]


def test_reset_undo_skip_and_pause():
    t = tracker()
    t.update("Running", 0, 0, None, None)
    t.update("Running", 1, 54000, 54000, -6000)
    assert t.update("Running", 0, 55000, None, None) == []  # undone
    assert t.run.splits[0].time_ms is None and not t.run.splits[0].gold
    assert t.update("Running", 1, 56000, None, None) == []  # skipped: no time, no event
    assert t.update("Paused", 1, 57000, None, None) == []
    assert kinds(t.update("Ended", 2, 118000, 118000, None)) == ["split", "finished", "pb"]
    assert t.run.splits[1].delta_ms == -2500  # worked out from the split file when LiveSplit has none
    changes = t.update("NotRunning", -1, 0, None, None)
    assert t.event_fields(changes[0])["finished"] is True


def test_joining_a_run_that_is_under_way_stays_quiet():
    t = ls.RunTracker()
    t.load(info(), parse_segments(LSS.encode()))
    assert t.update("Running", 1, 80000, 61000, 1000) == []
    assert t.run.splits[0].time_ms == 61000
    assert kinds(t.update("Ended", 2, 119000, 119000, -1500)) == ["split", "finished", "pb"]
    blind = ls.RunTracker()  # no split file here, and the record was never read
    blind.load(info(), None)
    blind.update("Running", 1, 80000, 61000, 1000)
    assert kinds(blind.update("Ended", 2, 119000, 119000, -1500)) == ["split", "finished"], "no claim without knowing the record"


def test_a_beaten_segment_counts_until_the_file_is_saved():
    t = tracker()
    t.update("Running", 0, 0, None, None)
    t.update("Running", 1, 54000, 54000, -6000)
    t.update("NotRunning", -1, 0, None, None)
    t.load(info(attempts=41), parse_segments(LSS.encode()))  # the file still says 55
    t.update("Running", 0, 0, None, None)
    assert kinds(t.update("Running", 1, 54500, 54500, -5500)) == ["split"]


def test_record_without_a_split_file_on_this_computer():
    t = tracker(segments=False, pb_ms=120500)
    assert t.run.splits[-1].pb_ms == 120500 and t.run.splits[0].pb_ms is None
    t.update("Running", 0, 0, None, None)
    assert kinds(t.update("Running", 1, 50000, 50000, -10000)) == ["split"]  # best segments are unknown
    assert kinds(t.update("Ended", 2, 119000, 119000, None)) == ["split", "finished", "pb"]


def wait_for(test, seconds=5.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if test():
            return True
        time.sleep(0.02)
    return False


def test_service_follows_a_run_over_the_network(lss, monkeypatch):
    sent, events = [], []
    monkeypatch.setattr(ls, "_emit_overlay", lambda name, payload: sent.append((name, payload)))
    monkeypatch.setattr("modules.connector_integration.emit_event", lambda source, kind, f: events.append((source, kind)))
    server = FakeLiveSplit(lss)
    svc = ls.LiveSplitService()
    svc.settings, svc._loaded = ls.LiveSplitSettings(enabled=True, port=server.port), True
    svc.start()
    try:
        assert wait_for(lambda: svc.status == "connected" and sent)
        state = svc.state()
        assert svc.compares and [s["name"] for s in state["splits"]] == ["Start", "Boss"] and state["best_time"] == "2:00.50"
        server.values.update({"getsplitindex": "0", "getcurrenttime": "00:00:01"})
        server.values["getcurrenttimerphase"] = "Running"
        assert wait_for(lambda: ("livesplit", "speedrun_started") in events)
        assert svc.state()["running"] and 1000 <= svc.state()["time_ms"] < 3000
        server.values.update({"getlastsplittime": "00:00:54.0000000", "getdelta": "-00:00:06.0000000"})
        server.values["getsplitindex"] = "1"
        assert wait_for(lambda: ("livesplit", "speedrun_gold") in events)
        assert any(n == "livesplit_event" and p["kind"] == "gold" for n, p in sent)
        assert not [c for c in server.asked if not (c.startswith("get") or c == "ping")], "only questions are ever sent"
    finally:
        svc.stop()
        server.close()
    gone = svc.state()
    assert svc.status == "off" and gone["connected"] is False
    assert (gone["phase"], gone["last_phase"]) == (ls.NOT_RUNNING, "Running"), "the block can keep its list in place"


def test_an_old_livesplit_that_never_answers(monkeypatch):
    monkeypatch.setattr(ls, "REPLY_TIMEOUT_S", 0.1)
    server = FakeLiveSplit()
    server.values = {}
    svc = ls.LiveSplitService()
    svc.settings, svc._loaded = ls.LiveSplitSettings(enabled=True, port=server.port), True
    monkeypatch.setattr(ls, "_emit_overlay", lambda *a: None)
    svc.start()
    try:
        assert wait_for(lambda: svc.status == "error")
        assert "newest version" in svc.status_detail
    finally:
        svc.stop()
        server.close()


def test_remote_split_file_is_never_opened(lss):
    svc = ls.LiveSplitService()
    svc.settings.host = "192.168.1.20"
    assert svc._segments(lss) is None and not svc.compares
    svc.settings.host = "127.0.0.1"
    assert svc._segments(lss + ".txt") is None
    assert len(svc._segments(lss)) == 2


def test_settings_round_trip(monkeypatch):
    from modules import database_manager

    store = {}
    monkeypatch.setattr(database_manager, "set_data", lambda path, data: store.__setitem__(path, data) or True)
    monkeypatch.setattr(database_manager, "get_data_checked", lambda path: (store.get(path), True))
    assert ls.LiveSplitService().save_settings(ls.LiveSplitSettings(host=" ", port=17000))
    loaded = ls.LiveSplitService().load()
    assert (loaded.enabled, loaded.host, loaded.port) == (False, "127.0.0.1", 17000)


def test_the_ready_made_overlay_holds_one_splits_block(monkeypatch):
    from modules import twitch_goals
    from modules.spore_studio import save_pipeline, template_codegen

    saved = []
    monkeypatch.setattr(save_pipeline, "save_template", saved.append)
    monkeypatch.setattr(twitch_goals, "free_template_name", lambda base: base)
    assert ls.create_overlay() == (True, "speedrun_splits")
    html, config = template_codegen.compile_model(saved[0])
    assert html.count('data-spore-kit="splits"') == 1 and config

    def fail(model):
        raise OSError("Disk full")

    monkeypatch.setattr(save_pipeline, "save_template", fail)
    assert ls.create_overlay() == (False, "Disk full")


def test_a_record_that_is_not_saved_yet_counts():
    t = ls.RunTracker()
    segments = parse_segments(LSS.encode())
    t.load(info(pb_ms=120500), segments)
    t.update("NotRunning", -1, 0, None, None)
    t.load(info(pb_ms=100000), segments)  # beaten and reset, the file still says 2:00.5
    assert t.run.splits[-1].pb_ms == 100000
    t.update("Running", 0, 0, None, None)
    t.load(info(), segments)  # read again in the middle of a run: LiveSplit isn't asked for the record then
    t.update("Running", 1, 60000, 60000, None)
    assert kinds(t.update("Ended", 2, 110000, 110000, None)) == ["split", "gold", "finished"]


def test_an_undone_gold_does_not_count():
    t = tracker()
    t.update("Running", 0, 0, None, None)
    assert kinds(t.update("Running", 1, 500, 500, None)) == ["split", "gold"]  # pressed twice by mistake
    t.update("Running", 0, 900, None, None)
    t.load(info(), parse_segments(LSS.encode()))
    assert t.run.splits[0].best_ms == 55000
    assert kinds(t.update("Running", 1, 54000, 54000, None)) == ["split", "gold"]


def test_a_skipped_split_has_no_difference():
    t = tracker()
    t.update("Running", 0, 0, None, None)
    t.update("Running", 1, 70000, None, 2000)
    assert t.run.splits[0].delta_ms is None


def test_a_reset_after_the_end_has_no_split_number():
    t = tracker()
    t.update("Running", 0, 0, None, None)
    t.update("Running", 1, 60000, 60000, None)
    t.update("Ended", 2, 130000, 130000, None)
    change = t.update("NotRunning", -1, 0, None, None)[0]
    assert (t.event_fields(change)["split_number"], t.event_fields(change)["finished"]) == ("", True)


def test_saving_does_not_wait_for_a_connection_that_hangs(monkeypatch):
    from modules import database_manager

    monkeypatch.setattr(database_manager, "set_data", lambda *a: True)
    let_go, made = threading.Event(), []

    def slow(host, port):
        made.append(host)
        if host == "gone":
            let_go.wait(5)
        raise OSError("no")

    service = ls.LiveSplitService(slow)
    service.settings, service._loaded = ls.LiveSplitSettings(True, "gone"), True
    service.start()
    began = time.monotonic()
    while not made and time.monotonic() - began < 2:
        time.sleep(0.01)
    began = time.monotonic()
    assert service.save_settings(ls.LiveSplitSettings(True, "here"))
    assert time.monotonic() - began < 1.5
    let_go.set()
    service.stop()
