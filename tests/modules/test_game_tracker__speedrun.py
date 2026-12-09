# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Tests for modules/game_tracker/speedrun.py: LiveSplit time parsing and formatting, .lss parsing,
the read-only file reads, per-game links and the watcher that re-reads changed split files."""

from __future__ import annotations

import os
import sys
import threading
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pytest  # noqa: E402

from modules.game_tracker import speedrun as sp  # noqa: E402
from modules.game_tracker.speedrun import SpeedrunLink, SpeedrunWatcher  # noqa: E402


def lss(attempts="5", history=(), pb=("01:00:00.5000000", "00:59:00"), segments=2, game="Celeste",
        category="Any%") -> bytes:
    """A minimal LiveSplit split file. ``history`` is (real, game) pairs; None leaves the time out."""
    rows = []
    for i, (real, gtime) in enumerate(history, 1):
        inner = (f"<RealTime>{real}</RealTime>" if real else "") + (f"<GameTime>{gtime}</GameTime>" if gtime else "")
        rows.append(f'<Attempt id="{i}">{inner}</Attempt>')
    segs = []
    for i in range(segments):
        split = ""
        if pb is not None and i == segments - 1:
            real, gtime = pb
            split = ('<SplitTimes><SplitTime name="Other"><RealTime>00:00:01</RealTime></SplitTime>'
                     f'<SplitTime name="Personal Best"><RealTime>{real}</RealTime><GameTime>{gtime}</GameTime>'
                     '</SplitTime></SplitTimes>')
        segs.append(f"<Segment><Name>S{i}</Name>{split}</Segment>")
    xml = (f'<?xml version="1.0" encoding="UTF-8"?><Run version="1.7.0"><GameName>{game}</GameName>'
           f"<CategoryName>{category}</CategoryName><AttemptCount>{attempts}</AttemptCount>"
           f"<AttemptHistory>{''.join(rows)}</AttemptHistory><Segments>{''.join(segs)}</Segments></Run>")
    return xml.encode("utf-8")


def write(path: Path, data: bytes, mtime_ns: int) -> Path:
    """Write the file and pin its modified time, so signatures differ without waiting on the clock."""
    path.write_bytes(data)
    os.utime(path, ns=(mtime_ns, mtime_ns))
    return path


# --------------------------------------------------------------------------- times


@pytest.mark.parametrize("text, ms", [
    ("01:23:45.6780000", 5025678),
    ("00:00:05", 5000),
    ("00:00:05.5", 5500),
    ("1.02:03:04", (26 * 3600 + 3 * 60 + 4) * 1000),
    ("-00:00:01.2500000", -1250),
    ("  00:01:00  ", 60000),
])
def test_parse_timespan(text, ms):
    assert sp.parse_timespan(text) == ms


@pytest.mark.parametrize("text", [None, "", "abc", "12", "1:2", "00:00:00:00"])
def test_parse_timespan_rejects_odd_text(text):
    assert sp.parse_timespan(text) is None


@pytest.mark.parametrize("ms, text", [
    (None, ""),
    (0, "0.00"),
    (5670, "5.67"),
    (83450, "1:23.45"),
    (5025678, "1:23:45.67"),
    (-1500, "-1.50"),
    (90 * 3600 * 1000, "90:00:00.00"),
])
def test_format_time(ms, text):
    assert sp.format_time(ms) == text


# --------------------------------------------------------------------------- parse_lss


def test_parse_lss_reads_the_personal_best_split_and_counts_finished_runs():
    stats = sp.parse_lss(lss(attempts="7", history=[
        ("01:10:00", "01:05:00"), (None, None), ("01:02:00", None), (None, "00:58:00"),
    ], segments=3))
    assert stats.game_name == "Celeste" and stats.category == "Any%"
    assert stats.attempts == 7 and stats.finished == 3 and stats.segments == 3
    assert stats.pb_real_ms == 3600500 and stats.pb_game_ms == 59 * 60 * 1000  # from the PB split, not history
    assert stats.to_dict()["pb_real_ms"] == 3600500


def test_parse_lss_falls_back_to_the_best_finished_run_without_a_pb_split():
    stats = sp.parse_lss(lss(attempts="2", pb=None, history=[
        ("01:10:00", "01:05:00"), ("01:02:00", None), (None, "00:58:00"),
    ]))
    assert stats.pb_real_ms == 62 * 60 * 1000 and stats.pb_game_ms == 58 * 60 * 1000
    assert stats.attempts == 3  # never fewer attempts than finished runs


def test_parse_lss_tolerates_missing_sections_and_bad_counts():
    stats = sp.parse_lss(b"<Run><AttemptCount>lots</AttemptCount></Run>")
    assert stats == sp.LssStats()
    assert sp.parse_lss(lss(attempts="-4", history=[])).attempts == 0


@pytest.mark.parametrize("data, words", [
    (b"<Run><GameName>half", "Not readable"),
    (b"", "Not readable"),
    (b"<Layout></Layout>", "Not a LiveSplit"),
])
def test_parse_lss_refuses_other_files(data, words):
    with pytest.raises(sp.LssError, match=words):
        sp.parse_lss(data)


# --------------------------------------------------------------------------- reading files


def test_read_shared_reads_the_whole_file_and_enforces_the_size_limit(tmp_path):
    path = tmp_path / "run.lss"
    path.write_bytes(b"x" * 50)
    assert sp.read_shared(str(path)) == b"x" * 50
    assert sp.read_shared(str(path), max_bytes=50) == b"x" * 50
    with pytest.raises(sp.LssError, match="over"):
        sp.read_shared(str(path), max_bytes=10)
    with pytest.raises(OSError):
        sp.read_shared(str(tmp_path / "missing.lss"))


def test_read_shared_uses_the_oplocked_reader_on_windows(monkeypatch):
    calls = []
    monkeypatch.setattr(sp, "os", SimpleNamespace(name="nt"))
    monkeypatch.setattr(sp, "_read_windows", lambda path, limit: calls.append((path, limit)) or b"data")
    assert sp.read_shared(Path("C:/runs/a.lss"), max_bytes=100) == b"data"
    assert calls == [(str(Path("C:/runs/a.lss")), 100)]


def test_file_signature(tmp_path):
    path = write(tmp_path / "a.lss", b"12345", 1_700_000_000_000_000_000)
    assert sp.file_signature(str(path)) == (1_700_000_000_000_000_000, 5)
    assert sp.file_signature(str(tmp_path / "gone.lss")) is None


def test_read_stats_returns_stats_and_signature(tmp_path):
    path = write(tmp_path / "a.lss", lss(), 1_700_000_000_000_000_000)
    stats, sig = sp.read_stats(str(path))
    assert stats.game_name == "Celeste" and sig == sp.file_signature(str(path))
    with pytest.raises(FileNotFoundError):
        sp.read_stats(str(tmp_path / "gone.lss"))


def test_read_stats_drops_a_read_that_overlapped_a_save(tmp_path, monkeypatch):
    path = write(tmp_path / "a.lss", lss(), 1_700_000_000_000_000_000)
    real_read = sp.read_shared

    def read_then_save(p, *a, **k):
        data = real_read(p, *a, **k)
        write(path, lss(attempts="9"), 1_700_000_000_500_000_000)  # LiveSplit saved meanwhile
        return data

    monkeypatch.setattr(sp, "read_shared", read_then_save)
    with pytest.raises(sp.LssError, match="changed while"):
        sp.read_stats(str(path))


# --------------------------------------------------------------------------- links


def test_link_from_dict_normalizes():
    link = SpeedrunLink.from_dict({
        "id": "", "platform": "psn", "game_id": "G", "path": "/r/a.lss", "category": "  Any%  ", "order": "3",
        "timing": "weird", "stats": ["not", "a", "dict"], "signature": ["10", "20", "30"], "extra": "ignored",
    })
    assert link.id and len(link.id) == 10
    assert link.category == "Any%" and link.order == 3 and link.timing == "auto"
    assert link.stats == {} and link.signature == [10, 20]
    assert link.key == "psn:G"
    assert SpeedrunLink.from_dict(link.to_dict()) == link
    blank = SpeedrunLink.from_dict(None)
    assert blank.path == "" and blank.timing == "auto" and blank.signature == []


def test_pb_ms_follows_the_timing_choice():
    link = SpeedrunLink(path="a.lss", stats={"pb_real_ms": 1000, "pb_game_ms": 900})
    assert sp.pb_ms(link) == (1000, "real")
    link.timing = "game"
    assert sp.pb_ms(link) == (900, "game")
    link.timing = "real"
    link.stats = {"pb_real_ms": None, "pb_game_ms": 900}
    assert sp.pb_ms(link) == (None, "real")
    link.timing = "auto"
    assert sp.pb_ms(link) == (900, "game")  # automatic falls back to game time
    assert sp.pb_ms(SpeedrunLink()) == (None, "game")


def test_category_label_and_sorting():
    mine = SpeedrunLink(path=str(Path("runs") / "x.lss"), category="Zeta", order=0)
    from_file = SpeedrunLink(path=str(Path("runs") / "y.lss"), stats={"category": " alpha "}, order=0)
    stem = SpeedrunLink(path=str(Path("runs") / "Beta Run.lss"), order=0)
    first = SpeedrunLink(path=str(Path("runs") / "z.lss"), category="Zzz", order=-1)
    assert sp.category_label(mine) == "Zeta"
    assert sp.category_label(from_file) == "alpha"
    assert sp.category_label(stem) == "Beta Run"
    assert sp.sorted_links([mine, from_file, stem, first]) == [first, from_file, stem, mine]


def test_speedrun_public_rows():
    assert sp.speedrun_public(None) is None
    assert sp.speedrun_public(SpeedrunLink(path="")) is None
    path = str(Path("runs") / "any.lss")
    link = SpeedrunLink(id="L1", path=path, order=2, timing="auto", read_at=50.0, stats={
        "game_name": "Celeste", "category": "Any%", "attempts": 12, "finished": 3,
        "pb_real_ms": 83450, "pb_game_ms": None})
    row = sp.speedrun_public(link)
    assert row == {
        "id": "L1", "category": "Any%", "category_set": False, "order": 2, "file": path, "file_name": "any.lss",
        "timing": "real", "timing_choice": "auto", "game_name": "Celeste", "file_category": "Any%",
        "attempts": 12, "finished": 3, "pb_ms": 83450, "pb": "1:23.45", "read": True, "read_at": 50.0, "error": "",
    }
    unread = sp.speedrun_public(SpeedrunLink(path=path, category="Mine", error="File not found"))
    assert unread["read"] is False and unread["pb"] == "" and unread["attempts"] == 0
    assert unread["category_set"] is True and unread["error"] == "File not found"


def test_speedruns_public_sorts_and_skips_empty_links():
    a = SpeedrunLink(id="a", path="a.lss", category="B", order=1)
    b = SpeedrunLink(id="b", path="b.lss", category="A", order=1)
    empty = SpeedrunLink(id="c", path="", order=0)
    assert [r["id"] for r in sp.speedruns_public([a, empty, b])] == ["b", "a"]


# --------------------------------------------------------------------------- refresh_link


def test_refresh_link_reads_a_new_file_and_skips_an_unchanged_one(tmp_path):
    path = write(tmp_path / "a.lss", lss(), 1_700_000_000_000_000_000)
    link = SpeedrunLink(path=str(path))
    assert sp.refresh_link(link, now=42.0) is True
    assert link.stats["game_name"] == "Celeste" and link.read_at == 42.0 and link.error == ""
    assert link.signature == list(sp.file_signature(str(path)))
    assert sp.refresh_link(link, now=43.0) is False and link.read_at == 42.0


def test_refresh_link_missing_file_reports_once(tmp_path):
    link = SpeedrunLink(path=str(tmp_path / "gone.lss"), stats={"attempts": 3})
    assert sp.refresh_link(link) is True and link.error == "File not found"
    assert sp.refresh_link(link) is False
    assert link.stats == {"attempts": 3}  # the last good read stays


def test_refresh_link_bad_file_keeps_the_last_good_read(tmp_path):
    path = write(tmp_path / "a.lss", lss(), 1_700_000_000_000_000_000)
    link = SpeedrunLink(path=str(path))
    sp.refresh_link(link, now=1.0)
    good = dict(link.stats)
    write(path, b"<Layout/>", 1_700_000_001_000_000_000)
    assert sp.refresh_link(link, now=2.0) is True
    assert link.error == "Not a LiveSplit split file" and link.stats == good and link.read_at == 1.0
    assert sp.refresh_link(link, now=3.0) is False  # same error again: nothing new
    write(path, lss(attempts="99"), 1_700_000_002_000_000_000)
    assert sp.refresh_link(link, now=4.0) is True
    assert link.error == "" and link.stats["attempts"] == 99


def test_refresh_link_leaves_everything_while_livesplit_saves(tmp_path, monkeypatch):
    path = write(tmp_path / "a.lss", lss(), 1_700_000_000_000_000_000)
    link = SpeedrunLink(path=str(path))

    def busy(p):
        raise sp.FileBusy("saving")

    monkeypatch.setattr(sp, "read_stats", busy)
    assert sp.refresh_link(link) is False
    assert link.error == "" and link.stats == {} and link.signature == []


def test_refresh_link_os_error_uses_its_plain_message(tmp_path, monkeypatch):
    path = write(tmp_path / "a.lss", lss(), 1_700_000_000_000_000_000)
    link = SpeedrunLink(path=str(path))

    def denied(p):
        raise PermissionError(13, "Permission denied", p)

    monkeypatch.setattr(sp, "read_stats", denied)
    assert sp.refresh_link(link) is True and link.error == "Permission denied"


# --------------------------------------------------------------------------- SpeedrunWatcher


class Recorder:
    def __init__(self, links):
        self.links = links
        self.saved = []
        self.changes = []
        self.changed = threading.Event()

    def load(self):
        return list(self.links)

    def save(self, link):
        self.saved.append(link.id)

    def on_change(self, keys):
        self.changes.append(keys)
        self.changed.set()


def test_watcher_reads_a_new_link_then_waits_for_a_save_to_settle(tmp_path):
    path = write(tmp_path / "a.lss", lss(attempts="1"), 1_700_000_000_000_000_000)
    link = SpeedrunLink(id="L", platform="psn", game_id="G", path=str(path))
    rec = Recorder([link])
    w = SpeedrunWatcher(rec.load, rec.save, rec.on_change)
    assert w.check_once() == ["psn:G"] and rec.saved == ["L"] and link.stats["attempts"] == 1
    assert w.check_once() == []  # nothing changed

    write(path, lss(attempts="2"), 1_700_000_001_000_000_000)
    assert w.check_once() == [] and link.stats["attempts"] == 1  # just changed: wait one check
    assert w.check_once() == ["psn:G"] and link.stats["attempts"] == 2
    assert rec.saved == ["L", "L"]


def test_watcher_does_not_retry_a_failed_read_until_the_file_changes(tmp_path, monkeypatch):
    path = write(tmp_path / "a.lss", b"<Layout/>", 1_700_000_000_000_000_000)
    link = SpeedrunLink(id="L", platform="steam", game_id="1", path=str(path))
    rec = Recorder([link])
    w = SpeedrunWatcher(rec.load, rec.save, rec.on_change)
    assert w.check_once() == ["steam:1"] and link.error == "Not a LiveSplit split file"

    reads = []
    real_refresh = sp.refresh_link
    monkeypatch.setattr(sp, "refresh_link", lambda lk, now=None: reads.append(lk.id) or real_refresh(lk, now))
    assert w.check_once() == [] and reads == []  # same broken version: not read again

    write(path, lss(), 1_700_000_001_000_000_000)
    assert w.check_once() == ["steam:1"] and reads == ["L"]
    assert link.error == "" and link.stats["game_name"] == "Celeste"


def test_watcher_reports_a_file_that_disappears(tmp_path):
    path = write(tmp_path / "a.lss", lss(), 1_700_000_000_000_000_000)
    link = SpeedrunLink(id="L", platform="psn", game_id="G", path=str(path))
    rec = Recorder([link])
    w = SpeedrunWatcher(rec.load, rec.save, rec.on_change)
    w.check_once()
    path.unlink()
    assert w.check_once() == ["psn:G"] and link.error == "File not found"
    assert w.check_once() == []  # already reported


def test_watcher_thread_reports_changes_and_survives_errors(tmp_path):
    path = write(tmp_path / "a.lss", lss(), 1_700_000_000_000_000_000)
    link = SpeedrunLink(id="L", platform="psn", game_id="G", path=str(path))
    rec = Recorder([link])
    fails = {"n": 1}

    def load():
        if fails["n"]:
            fails["n"] -= 1
            raise RuntimeError("database busy")
        return rec.load()

    w = SpeedrunWatcher(load, rec.save, rec.on_change, poll_sec=0.01)
    w.start()
    try:
        thread = w._thread
        w.start()  # already running: same thread
        assert w._thread is thread
        w.poke()  # the failed first check left it waiting for a poke
        assert rec.changed.wait(5.0)
        assert rec.changes[0] == ["psn:G"]
    finally:
        w.stop()
    assert w._thread is None and not thread.is_alive()
