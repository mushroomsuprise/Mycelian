# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""The list behind the Clips window: reading, filters, favorites, and saving a video."""

from __future__ import annotations

import sys
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import pytest  # noqa: E402
import requests  # noqa: E402

from _clips_env import ClipTwitch  # noqa: E402
from _statistics_env import make_env  # noqa: E402
from modules import clip_library as lib, clip_stats, statistics_store as store, twitch_overlay_data  # noqa: E402

DAY = 86400.0
NOW = datetime(2026, 7, 1, 12).timestamp()


@pytest.fixture
def mgr(tmp_path, monkeypatch):
    env = make_env(tmp_path, monkeypatch)
    m = env.make()
    yield m
    env.close()


@pytest.fixture
def twitch(mgr, monkeypatch):
    return ClipTwitch(monkeypatch, mgr)


def clip(id="A", title="A clip", views=1, age=1.0, duration=20.0, category="Chess", by="Ann", **more):
    return lib.Clip(id, title, views, NOW - age * DAY, duration, category, by.lower(), by, **more)


def ids(clips):
    return "".join(c.id for c in clips)


# ----- reading ------------------------------------------------------------------------------


def test_nothing_was_read_yet(mgr):
    assert lib.load(mgr) == lib.Library([], 0.0, False)
    assert lib.signature(mgr) == (0, 0.0, False)
    assert lib.summary(mgr) == {"clips": 0, "unwatched": 0, "newest": []}


def test_clips_have_their_category_and_the_makers_current_name(mgr, twitch):
    now = time.time()
    twitch.add(now - 5 * DAY, "7", "AnnOld", views=90, title="Old name")
    twitch.add(now - 60, "9", "Stranger", views=5, game="404", title="New one", duration=12.5)
    clip_stats.run(twitch.context)
    ann = mgr.viewers.resolve("AnnNew", user_id="7", login="annnew", platform="twitch")
    library = lib.load(mgr)
    assert library.complete and library.updated > now - 60
    newest, oldest = library.clips
    assert (newest.title, newest.by, newest.maker, newest.category, newest.duration) == ("New one", "Stranger", "9", lib.NO_CATEGORY, 12.5)
    assert (oldest.title, oldest.by, oldest.maker, oldest.category, oldest.views) == ("Old name", "AnnNew", f"v{ann.key}", "Game 33", 90)
    assert oldest.url == "https://clips.twitch.tv/Clip0" and oldest.picture.startswith("https://")
    assert newest.is_new(now) and not newest.is_new(now + 15 * DAY)


def test_marks_stay_when_twitch_is_read_again(mgr, twitch):
    for i in range(4):
        twitch.add(time.time() - i * 60, title=f"T{i}")
    clip_stats.run(twitch.context)
    before = lib.signature(mgr)
    lib.set_favorite(mgr, "Clip1", True)
    lib.set_watched(mgr, "Clip1")
    lib.set_favorite(mgr, "Clip2", True)
    lib.set_favorite(mgr, "Clip2", False)
    assert lib.signature(mgr) == before  # a mark is no reason to read the list again
    twitch.add(time.time(), title="T4")
    clip_stats.run(twitch.context)
    assert lib.signature(mgr) != before
    marks = {c.id: (c.favorite, c.watched) for c in lib.load(mgr).clips}
    assert marks.pop("Clip1") == (True, True) and set(marks.values()) == {(False, False)} and len(marks) == 4
    found = lib.summary(mgr, newest=2)
    assert (found["clips"], found["unwatched"], [c.title for c in found["newest"]]) == (5, 4, ["T4", "T0"])


def test_a_channel_without_clips_was_still_checked(mgr, twitch):
    before = time.time()
    clip_stats.run(twitch.context)
    library = lib.load(mgr)
    assert library.clips == [] and library.complete and library.updated >= before
    first = lib.signature(mgr)
    twitch.down = True
    clip_stats.run(twitch.context)
    assert lib.signature(mgr) == first  # no answer doesn't count
    twitch.down = False
    time.sleep(0.01)
    clip_stats.run(twitch.context)
    assert lib.signature(mgr).updated > first.updated


def test_the_last_check_counts_when_no_clip_is_recent(mgr, twitch):
    twitch.add(time.time() - 100 * DAY)
    clip_stats.run(twitch.context)
    store.write(mgr, lambda conn: conn.execute("UPDATE clips SET checked = 5"))
    before = time.time()
    clip_stats.run(twitch.context)
    assert lib.load(mgr).updated >= before


def test_state_from_before_the_last_check_was_kept(mgr):
    store.save_state(mgr, clip_stats.STATE, {"channel": "42", "complete": 1000.0})
    assert lib.signature(mgr) == (0, 1000.0, True)


# ----- choosing -----------------------------------------------------------------------------


CLIPS = [clip("A", "Zebra run", 50, 1, 10, "Chess", "Ann", favorite=True),
         clip("B", "big Fail", 900, 20, 30, "Art", "Bob", watched=True),
         clip("C", "Big win", 50, 60, 45, "Chess", "Bob"),
         clip("D", "ällaby", 7, 400, 15, lib.NO_CATEGORY, "Cy", watched=True)]


@pytest.mark.parametrize("sort,order", [("views", "BACD"), ("new", "ABCD"), ("old", "DCBA"), ("long", "CBDA"), ("short", "ADBC"),
                                        ("title", "BCAD"), ("made up", "BACD")])
def test_every_order(sort, order):
    assert ids(lib.arrange(CLIPS, lib.Filters(sort=sort), NOW)) == order


@pytest.mark.parametrize("filters,found", [
    ({"text": "  BIG "}, "BC"), ({"text": "bob chess"}, "C"), ({"text": "nothing"}, ""),
    ({"period": "7"}, "A"), ({"period": "30"}, "BA"), ({"period": "90"}, "BAC"), ({"period": "365"}, "BAC"), ({"period": "y2025"}, "D"),
    ({"length": "short"}, "A"), ({"length": "medium"}, "BD"), ({"length": "long"}, "C"),
    ({"categories": {"Chess"}}, "AC"), ({"categories": {"Art", lib.NO_CATEGORY}}, "BD"), ({"makers": {"bob"}}, "BC"),
    ({"favorites": True}, "A"), ({"unwatched": True}, "AC"), ({"makers": {"bob"}, "categories": {"Chess"}, "unwatched": True}, "C")])
def test_every_filter(filters, found):
    chosen = lib.Filters(**filters)
    assert ids(lib.arrange(CLIPS, chosen, NOW)) == found and chosen.active()


def test_clearing_keeps_the_order():
    filters = lib.Filters(text="x", period="7", categories={"Art"}, favorites=True, sort="old")
    filters.clear()
    assert filters == lib.Filters(sort="old") and not filters.active()


def test_choices_for_the_filters():
    assert lib.categories(CLIPS) == [("Chess", "Chess", 2), ("Art", "Art", 1), (lib.NO_CATEGORY, lib.NO_CATEGORY, 1)]
    assert lib.makers(CLIPS) == [("bob", "Bob", 2), ("ann", "Ann", 1), ("cy", "Cy", 1)]
    periods = lib.periods(CLIPS)
    assert list(periods)[:5] == list(lib.PERIODS) and list(periods.items())[5:] == [("y2026", "2026"), ("y2025", "2025")]
    assert lib.periods([]) == lib.PERIODS


# ----- how the player was left ----------------------------------------------------------------


def test_preferences_survive_anything_that_was_saved(mgr):
    usual = {"volume": 0.7, "muted": False, "speed": 1.0, "autoplay": True}
    assert lib.preferences(mgr) == usual
    for odd in (None, [], {"volume": "loud", "speed": 3, "muted": None}, {"volume": float("nan")}):
        assert lib.clean_preferences(odd) == usual
    assert lib.clean_preferences({"volume": 7})["volume"] == 1.0 and lib.clean_preferences({"volume": -1})["volume"] == 0.0
    lib.save_preferences(mgr, {"volume": 0.256, "muted": True, "speed": 1.5, "autoplay": False, "other": 1})
    assert lib.preferences(mgr) == {"volume": 0.26, "muted": True, "speed": 1.5, "autoplay": False}


# ----- saving a video ---------------------------------------------------------------------------


class Answer:
    def __init__(self, pieces=(b"abc", b"de"), headers=None, error=None):
        self.pieces, self.headers, self.error = pieces, {"Content-Length": "5"} if headers is None else headers, error

    def __enter__(self):
        return self

    def __exit__(self, *_a):
        return False

    def raise_for_status(self):
        if self.error:
            raise self.error

    def iter_content(self, _size):
        for piece in self.pieces:
            if isinstance(piece, Exception):
                raise piece
            yield piece


@pytest.fixture
def web(tmp_path, monkeypatch):
    state = {"url": "https://video.example/a.mp4", "answer": Answer(), "asked": []}
    monkeypatch.setattr(lib, "folder", lambda: tmp_path / "exports" / "clips")
    monkeypatch.setattr(twitch_overlay_data, "video_url", lambda clip_id: state["url"])
    monkeypatch.setattr(requests, "get", lambda url, **kw: state["asked"].append((url, kw)) or state["answer"])
    return state


def test_file_names_are_safe_and_never_the_same():
    when = datetime(2026, 3, 4, 12).timestamp()
    odd = lib.Clip("Ab-Cd_EfGhIjKl", ' ../CON: "wow"?\n<b> ', when=when)
    assert lib.file_name(odd) == "2026-03-04 CON wow b (EfGhIjKl).mp4"
    assert lib.file_name(lib.Clip("x1", "???", when=when)) == "2026-03-04 Clip (x1).mp4"
    long = lib.file_name(lib.Clip("x2", "ä" * 300, when=when))
    assert len(long) < 90 and long.endswith("(x2).mp4")


def test_saving_writes_the_whole_video(web):
    path = lib.save_video(CLIPS[0])
    assert path.read_bytes() == b"abcde" and [p.name for p in path.parent.iterdir()] == [lib.file_name(CLIPS[0])]
    url, options = web["asked"][0]
    assert url == web["url"] and options["stream"] and options["timeout"]
    web["answer"] = Answer(pieces=(b"new",), headers={})
    assert lib.save_video(CLIPS[0]).read_bytes() == b"new"


@pytest.mark.parametrize("answer,words", [
    (Answer(headers={"Content-Length": "9"}), "stopped early"), (Answer(pieces=(), headers={}), "stopped early"),
    (Answer(error=requests.HTTPError("404")), "internet connection"),
    (Answer(pieces=(b"abc", requests.ConnectionError("gone"))), "internet connection"),
    (Answer(pieces=(b"abc", OSError("full"))), "free space")])
def test_a_failed_download_leaves_the_old_file_alone(web, answer, words):
    path = lib.save_video(CLIPS[0])
    web["answer"] = answer
    with pytest.raises(lib.SaveProblem, match=words):
        lib.save_video(CLIPS[0])
    assert path.read_bytes() == b"abcde" and len(list(path.parent.iterdir())) == 1


def test_too_large_and_no_link(web, monkeypatch):
    monkeypatch.setattr(lib, "BIGGEST", 4)
    with pytest.raises(lib.SaveProblem, match="too large"):
        lib.save_video(CLIPS[0])
    for url in ("", "http://plain.example/a.mp4", "file:///etc/hosts"):
        web["url"] = url
        with pytest.raises(lib.SaveProblem, match="didn't give a link"):
            lib.save_video(CLIPS[0])
    assert len(web["asked"]) == 1


def test_videos_go_to_the_data_folder(monkeypatch):
    from modules import path_utils

    monkeypatch.setattr(path_utils, "get_data_path", lambda rel: f"/somewhere/{rel}")
    assert lib.folder().as_posix() == "/somewhere/exports/clips"


def test_the_marks_table_is_made_with_the_clips(mgr):
    columns = [r[1] for r in store.read(mgr, "PRAGMA table_info(clip_marks)")]
    assert columns == ["id", "favorite", "watched"]
