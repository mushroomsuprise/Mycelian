# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Tests for modules/uiwindows/clips_ui.py: the Clips window and its section on the Twitch page."""

from __future__ import annotations

import asyncio
import json
import re
import sys
import time
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT / "tests") not in sys.path:
    sys.path.insert(0, str(ROOT / "tests"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import pytest  # noqa: E402
from nicegui import events, ui  # noqa: E402

from _clips_env import ClipTwitch  # noqa: E402
from _statistics_env import make_env  # noqa: E402
from modules import clip_library as lib, clip_stats, path_utils, statistics_jobs, twitch_goals, twitch_overlay_data  # noqa: E402
from modules.help_system import help_content  # noqa: E402
from modules.uiwindows import clips_ui as mod  # noqa: E402
from ui_sim import run_ui, until  # noqa: E402

NOW = time.time()
DAY = 86400.0


def clip(i, title="", views=0, age=1.0, category="Chess", by="Ann", **more):
    return lib.Clip(f"C{i}", title or f"Clip number {i}", views or 1000 - i, NOW - age * DAY, 20.0, category, by.lower(), by,
                    f"https://clips.twitch.tv/C{i}", f"https://pictures.example/{i}.jpg", **more)


class Writer:
    """Saves at once."""

    def submit(self, _key, save):
        save()


@pytest.fixture
def env(monkeypatch):
    e = SimpleNamespace(clips=[clip(1, "Great save"), clip(2, "Oops", by="Bob", category="Art"), clip(3, "Third")], complete=True, updated=NOW,
                        signature=lib.Signature(3, 1.0, True), state=lib.clean_preferences({}), marks=[], notes=[], js=[], asked=[], full=[], ready=True,
                        links={}, scope="ok", jobs=[], busy=False, fail=False)

    def load(_manager):
        if e.fail:
            raise RuntimeError("locked")
        return lib.Library([lib.Clip(**c.__dict__) for c in e.clips], e.updated, e.complete)

    def link(clip_id):
        e.asked.append(clip_id)
        return e.links.get(clip_id, f"https://video.example/{clip_id}.mp4")

    monkeypatch.setattr(mod, "_manager", lambda: None)
    monkeypatch.setattr(mod, "_writer", Writer())
    monkeypatch.setattr(mod, "notify", lambda message, **k: e.notes.append({"message": message, **k}))
    monkeypatch.setattr(lib, "load", load)
    monkeypatch.setattr(lib, "signature", lambda m: e.signature)
    monkeypatch.setattr(lib, "preferences", lambda m: dict(e.state))
    monkeypatch.setattr(lib, "save_preferences", lambda m, state: e.state.update(state))
    monkeypatch.setattr(lib, "set_favorite", lambda m, c, on: e.marks.append((c, on)))
    monkeypatch.setattr(lib, "set_watched", lambda m, c: e.marks.append((c, "watched")))
    monkeypatch.setattr(twitch_overlay_data, "video_url", link)
    monkeypatch.setattr(twitch_goals, "scope_status", lambda scope: e.scope)
    monkeypatch.setattr(statistics_jobs, "twitch_ready", lambda: e.ready)
    monkeypatch.setattr(statistics_jobs, "run_soon", e.jobs.append)
    monkeypatch.setattr(statistics_jobs, "busy", lambda name: e.busy)
    monkeypatch.setattr(mod, "CHECK_S", 999.0)  # the tests call _tick themselves
    monkeypatch.setattr(mod.CLIPS, "call", lambda what, on: e.full.append((what, on)))
    monkeypatch.setattr(mod.ClipsWindow, "_js", lambda self, method, *args: e.js.append((method, *json.loads(json.dumps(args)))))
    return e


def run_window(env, steps):
    async def check(user):
        with user.client:
            window = mod.open_clips()
        assert await until(lambda: window.loaded or env.fail)
        with user.client:
            await steps(window, user)

    run_ui(lambda: None, check)


def titles(w):
    return re.findall(r'class="clp-title" title="([^"]*)"', w.grid.content)


def calls(env, method):
    return [c[1:] for c in env.js if c[0] == method]


# ----- opening --------------------------------------------------------------------------------


def test_opens_in_its_own_window(env, monkeypatch):
    opened = []
    monkeypatch.setattr(mod.CLIPS, "open", lambda: opened.append(1) or True)
    monkeypatch.setattr(mod.ClipsWindow, "open", lambda self: pytest.fail("no dialog as well"))
    assert mod.open_clips() is None and opened == [1]


def test_the_page_of_its_own_window(env):
    """The same page, filling the window, without the dialog's close button."""
    made = []

    def build():
        made.append(mod.ClipsWindow())
        made[0].build(ui.element("div"))

    async def check(user):
        w = made[0]
        assert await until(lambda: w.loaded)
        assert titles(w) == ["Great save", "Oops", "Third"] and {"is-window", "is-page"} <= set(w.page.root.classes)
        await user.should_see("3 clips")
        icons = [b.props.get("icon") for b in w.page.head.descendants() if isinstance(b, ui.button)]
        assert "refresh" in icons and "close" not in icons
        with user.client:
            w._grid_click("play", "C2")
            assert await until(lambda: calls(env, "load"))
            w._from_player({"do": "full", "on": True})
            w.back()
        assert env.full == [("fullscreen", True), ("fullscreen", False)]

    run_ui(build, check)


# ----- texts ----------------------------------------------------------------------------------


def test_texts():
    assert [mod.length_text(s) for s in (0, 9.9, 60, 125)] == ["0:00", "0:09", "1:00", "2:05"]
    assert [mod._count(1, "view"), mod._count(1200, "view"), mod._count(2, "a", "many")] == ["1 view", "1,200 views", "2 many"]
    assert [mod._ago(s) for s in (5, 120, 3600, 200000)] == ["just now", "2 minutes ago", "1 hour ago", "2 days ago"]


def test_titles_and_names_cant_add_html():
    odd = lib.Clip('"><i>', "<script>x</script>", by="<b>Ann", category="<u>", picture="javascript:alert(1)")
    for html in (mod.card_html(odd, NOW), mod.line_html(odd, 0, True)):
        assert not re.search(r"<(script|b|i|u)>", html) and "<img" not in html
    assert 'aria-pressed="false"' in mod.card_html(odd, NOW) and "aria-current=true" in mod.line_html(odd, 0, True)


# ----- the list -------------------------------------------------------------------------------


def test_list_filters_and_order(env):
    async def steps(w, user):
        assert titles(w) == ["Great save", "Oops", "Third"] and env.jobs == []
        await user.should_see("3 clips")
        await user.should_see("Updated just now")
        w._set(categories={"Chess"})
        assert titles(w) == ["Great save", "Third"]
        await user.should_see("Category: <b>Chess</b>")
        w._set(makers={"ann", "bob"}, sort="title")
        await user.should_see("2 chosen")
        await w._search("third")
        assert titles(w) == ["Third"]
        await w._search("nothing like it")
        await user.should_see("No clip matches these filters.")
        w.clear_filters()
        assert titles(w) == ["Great save", "Oops", "Third"] and w.filters == lib.Filters(sort="title")

    run_window(env, steps)


def test_only_the_last_search_counts(env):
    async def steps(w, _user):
        await asyncio.gather(w._search("oo"), w._search("third"))
        assert w.filters.text == "third"

    run_window(env, steps)


def test_long_lists_come_in_parts(env):
    env.clips = [clip(i) for i in range(mod.PAGE + 5)]

    async def steps(w, user):
        assert len(titles(w)) == mod.PAGE
        user.find("Show more (5)").click()
        assert await until(lambda: len(titles(w)) == mod.PAGE + 5)
        w._set(sort="new")
        assert len(titles(w)) == mod.PAGE  # a new order starts at the top

    run_window(env, steps)


def test_ticking_several_in_a_menu(env):
    env.clips = [clip(i, category=f"Game {i}") for i in range(10)]

    async def steps(w, user):
        with w.page.root:
            menu = ui.menu()
            with menu:
                w._several(menu, lib.categories(w.library.clips), "categories", "Find a category")
        menu.open()

        def options():
            return [b for b in menu.descendants() if "clp-opt" in b.classes]

        assert len(options()) == 10
        for _ in range(2):
            button = options()[1]
            listener = next(x for x in button._event_listeners.values() if x.type == "click")
            events.handle_event(listener.handler, events.GenericEventArguments(sender=button, client=button.client, args={}))
        assert w.filters.categories == {"Game 0", "Game 1"}  # chosen ones move to the top, so the second is another one
        assert len(titles(w)) == 2
        menu.close()

    run_window(env, steps)


def test_stars_on_the_cards(env):
    async def steps(w, _user):
        w._grid_click("star", "C2")
        w._grid_click("star", "gone")
        assert env.marks == [("C2", True)] and w.shown[1].favorite
        w._set(favorites=True)
        assert titles(w) == ["Oops"]
        w._grid_click("star", "C2")
        assert titles(w) == [] and env.marks[-1] == ("C2", False)

    run_window(env, steps)


# ----- nothing to show, and new clips ---------------------------------------------------------------


@pytest.mark.parametrize("ready,complete,words", [(False, False, "Connect your main account"), (True, False, "Reading your clips from Twitch"),
                                                  (True, True, "Nobody made a clip")])
def test_an_empty_list_says_why(env, ready, complete, words):
    env.clips, env.ready, env.complete, env.updated, env.signature = [], ready, complete, 0.0, lib.Signature()

    async def steps(w, user):
        await user.should_see(words, retries=10)
        assert await until(lambda: env.jobs == (["clips"] if ready else []))

    run_window(env, steps)


def test_clips_that_cant_be_read(env):
    env.fail = True

    async def steps(w, user):
        await user.should_see("couldn't be read", retries=20)
        assert not w.loaded

    run_window(env, steps)


def test_new_clips_appear_without_touching_what_plays(env):
    async def steps(w, user):
        w.play(w.shown, 1)
        w.check_twitch()
        assert env.jobs == ["clips"]
        await user.should_see("Checking Twitch…")
        env.clips = [clip(9, "Brand new", views=5000)] + env.clips
        env.clips[2].favorite, env.signature = True, lib.Signature(4, time.time(), True)
        loads = len(calls(env, "load"))
        await w._tick()
        assert titles(w)[0] == "Brand new" and [c.id for c in w.queue] == ["C1", "C2", "C3"] and w.queue[1].favorite
        assert w.queue[w.at].id == "C2" and len(calls(env, "load")) <= loads + 1
        await user.should_see("Updated just now")

    run_window(env, steps)


def test_checking_ends_when_there_are_no_clips(env):
    """A channel without clips, or without new ones: nothing in the list changes."""
    env.clips, env.updated, env.signature, env.busy = [], 0.0, lib.Signature(), True

    async def steps(w, user):
        assert await until(lambda: env.jobs == ["clips"])
        await w._tick()
        await user.should_see("Checking Twitch…")
        env.busy, env.updated = False, time.time()
        env.signature = lib.Signature(0, env.updated, True)
        await w._tick()
        await user.should_not_see("Checking Twitch…")
        await user.should_see("Updated just now")
        await user.should_see("Nobody made a clip on your channel yet.")

    run_window(env, steps)


def test_a_channel_without_clips_from_start_to_end(tmp_path, monkeypatch):
    """The real list and the real background job, with Twitch answering that there are no clips."""
    stats = make_env(tmp_path, monkeypatch)
    manager = stats.make()
    twitch = ClipTwitch(monkeypatch, manager)
    jobs = statistics_jobs.StatisticsJobs(manager, [statistics_jobs.Job("clips", clip_stats.EVERY_S, clip_stats.run, due=float("inf"))])
    monkeypatch.setattr(statistics_jobs, "_services", [jobs])
    monkeypatch.setattr(clip_stats, "PAUSE_S", 0.0)
    monkeypatch.setattr(mod, "_manager", lambda: manager)
    monkeypatch.setattr(mod, "CHECK_S", 0.05)

    async def check(user):
        with user.client:
            window = mod.open_clips()
        assert await until(lambda: window._checking)
        await user.should_see("Checking Twitch…")
        jobs.start()
        assert await until(lambda: not window._checking and window.library.complete, 5)
        await user.should_see("Updated just now")
        await user.should_see("Nobody made a clip on your channel yet.")
        asked = len(twitch.calls)
        with user.client:
            again = mod.open_clips()
        assert await until(lambda: again.loaded)
        await asyncio.sleep(0.2)
        assert not again._checking and len(twitch.calls) == asked

    try:
        run_ui(lambda: None, check)
    finally:
        jobs.stop()
        stats.close()


def test_an_empty_list_isnt_checked_every_time(env):
    env.clips, env.signature = [], lib.Signature(0, NOW, True)

    async def steps(w, user):
        await asyncio.sleep(0.2)
        assert env.jobs == [] and not w._checking
        await user.should_see("Updated just now")

    run_window(env, steps)


def test_a_check_that_failed_says_so(env):
    async def steps(w, user):
        w.check_twitch()
        await w._tick()
        await user.should_see("Twitch didn&#x27;t answer")
        w.check_twitch()
        await user.should_see("Checking Twitch…")

    run_window(env, steps)


def test_checking_needs_twitch(env):
    env.ready = False

    async def steps(w, _user):
        w.check_twitch()
        assert env.jobs == [] and env.notes[-1]["title"] == "Twitch isn't connected" and env.notes[-1]["actions"]

    run_window(env, steps)


# ----- watching ---------------------------------------------------------------------------------


def test_playing_goes_through_the_list(env):
    async def steps(w, user):
        w._grid_click("play", "C2")
        assert w.watch.visible and not w.browse.visible
        assert await until(lambda: len(calls(env, "load")) == 1)
        first = calls(env, "load")[0][0]
        assert (first["id"], first["src"], first["prev"]) == ("C2", "https://video.example/C2.mp4", True)
        assert first["next"] == {"title": "Third", "picture": "https://pictures.example/3.jpg"} and first["sub"] == "Clipped by Bob · Art"
        assert await until(lambda: env.asked == ["C2", "C3"])  # the next link is ready early
        assert w._save_button.enabled and "2 of 3" in w.next_head.content and "most viewed first" in w.where.content
        w._from_player({"do": "played", "id": "C2"})
        w._from_player({"do": "played", "id": "C2"})
        w._from_player({"do": "played", "id": "other"})
        assert env.marks == [("C2", "watched")]
        w._from_player({"do": "ended"})
        assert await until(lambda: len(calls(env, "load")) == 2)
        assert w.at == 2 and calls(env, "load")[1][0]["next"] is None
        w._from_player({"do": "next"})
        assert w.at == 2
        w._from_player({"do": "prev"})
        assert w.at == 1
        for odd in (None, "x", {}, {"do": "failed", "id": "C3"}):
            w._from_player(odd)
        w.back()
        assert w.browse.visible and not w.watch.visible and calls(env, "stop") and w.shown[1].watched

    run_window(env, steps)


def test_a_late_answer_doesnt_replace_a_newer_clip(env):
    async def steps(w, _user):
        w.play(w.shown)
        old = w._turn
        w.play_at(2)
        assert await until(lambda: calls(env, "load"))
        before = len(calls(env, "load"))
        await w._load(old, w.queue[0])
        assert len(calls(env, "load")) == before and {c[0]["id"] for c in calls(env, "load")} == {"C3"}

    run_window(env, steps)


@pytest.mark.parametrize("scope,words", [("missing", "Click Connect in Settings"), ("ok", "no video link for this clip right now")])
def test_twitchs_own_player_when_there_is_no_link(env, scope, words):
    env.scope, env.links = scope, {"C1": "", "C2": "http://not.safe/x.mp4"}

    async def steps(w, user):
        w.play(w.shown)
        await user.should_see(words, retries=20)
        assert calls(env, "load")[-1][0]["src"] == "" and not w._save_button.enabled and env.asked == ["C1"]
        w.play_at(2)
        assert await until(lambda: w._save_button.enabled)
        w._from_player({"do": "failed", "id": "C3"})
        assert calls(env, "load")[-1][0]["src"] == "" and not w._save_button.enabled

    run_window(env, steps)


def test_shuffle_and_play_all(env, monkeypatch):
    monkeypatch.setattr(mod.random, "shuffle", lambda clips: clips.reverse())

    async def steps(w, user):
        user.find("Shuffle").click()
        assert await until(lambda: [c.id for c in w.queue] == ["C3", "C2", "C1"])
        assert "shuffled" in w.where.content and [c.id for c in w.shown] == ["C1", "C2", "C3"]
        w.back()
        user.find("Play all").click()
        assert await until(lambda: [c.id for c in w.queue] == ["C1", "C2", "C3"]) and w.at == 0
        w.play([])
        assert len(w.queue) == 3

    run_window(env, steps)


def test_the_player_is_left_as_it_was(env):
    env.state = lib.clean_preferences({"volume": 0.2, "autoplay": False})

    async def steps(w, _user):
        assert await until(lambda: w.autoplay.value is False)
        w._from_player({"do": "state", "volume": 0.5, "muted": True, "speed": 2, "other": "x"})
        assert env.state == {"volume": 0.5, "muted": True, "speed": 2.0, "autoplay": False}
        w.autoplay.set_value(True)
        assert env.state["autoplay"] is True and calls(env, "autoplay")[-1] == (True,)

    run_window(env, steps)


@pytest.mark.parametrize("leave", ["player", "back", "close"])
def test_full_screen_always_ends(env, leave):
    async def steps(w, _user):
        w.play(w.shown)
        w._from_player({"do": "full", "on": True})
        w._from_player({"do": "full", "on": True})
        assert env.full == [("fullscreen", True)]
        if leave == "player":
            w._from_player({"do": "full", "on": False})
        elif leave == "back":
            w.back()
        else:
            w.dialog.close()
            assert await until(lambda: bool(calls(env, "destroy")))
        assert env.full[1:] == [("fullscreen", False)]

    run_window(env, steps)


# ----- buttons under the video ----------------------------------------------------------------------


def test_favorite_and_save_from_the_player(env, monkeypatch, tmp_path):
    results = [tmp_path / "a.mp4", lib.SaveProblem("The download stopped early."), ValueError("odd")]
    shown = []

    def save(_clip):
        result = results.pop(0)
        if isinstance(result, Exception):
            raise result
        return result

    monkeypatch.setattr(lib, "save_video", save)
    monkeypatch.setattr(path_utils, "reveal_in_file_manager", shown.append)

    async def steps(w, _user):
        w.play(w.shown)
        assert await until(lambda: w._save_button.enabled)
        w._favorite_here(w.queue[0])
        assert env.marks == [("C1", True)] and w.queue[0].favorite and w._save_button.enabled
        for _ in range(3):
            await w.save(w.queue[0])
        good, known, unknown = env.notes
        assert good["title"] == "Clip saved" and "a.mp4" in good["message"]
        good["actions"][0]["fn"]()
        assert shown == [tmp_path / "a.mp4"]
        assert known["message"] == "The download stopped early." and unknown["details"] == "ValueError"

    run_window(env, steps)


def test_a_folder_that_doesnt_open(env, monkeypatch):
    def fail(_path):
        raise OSError("no file manager")

    monkeypatch.setattr(path_utils, "reveal_in_file_manager", fail)
    mod._show_file("/x/a.mp4")
    assert env.notes[-1]["message"] == "It's at /x/a.mp4."


# ----- the rest -----------------------------------------------------------------------------------


def test_the_section_on_the_twitch_page(env, monkeypatch):
    answers = [RuntimeError("locked"), {"clips": 0, "unwatched": 0, "newest": []}, {"clips": 1, "unwatched": 0, "newest": [clip(1, "One <b>")]}]

    def summary(_manager):
        answer = answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer

    monkeypatch.setattr(lib, "summary", summary)
    made = []

    async def check(_user):
        section = made[0]
        for _ in range(2):
            await section.refresh()
            assert not section.strip.visible and "Every clip of your channel" in section.text.content
        await section.refresh()
        assert section.strip.visible and "1 clip. Newest: One &lt;b&gt;" in section.text.content

    run_ui(lambda: made.append(mod.ClipsSection()), check)


def test_a_missing_script_is_no_crash(monkeypatch, caplog):
    assert "MycelianClips" in mod._script()
    monkeypatch.setattr(path_utils, "get_assets_path", lambda rel: f"/nowhere/{rel}")
    assert mod._script() == "" and "script is missing" in caplog.text


def test_the_help_page_exists():
    """The help button of the window names this topic."""
    assert 'help_topic="twitch_clips"' in Path(mod.__file__).read_text(encoding="utf-8")
    assert "twitch_clips" in help_content.HELP_TOPICS
    assert (ROOT / "modules" / "help_system" / "content" / "twitch_clips.html").is_file()
