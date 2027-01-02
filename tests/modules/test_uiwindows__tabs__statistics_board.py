# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""The card board: drawing cards off the window's loop, card settings, and Edit layout."""

# Fixtures come from the shared file, so each test that takes one "redefines" an import.
# ruff: noqa: F811

from __future__ import annotations

import sys
import asyncio
import threading
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import pytest  # noqa: E402
from nicegui import ui  # noqa: E402
from nicegui.testing.user_interaction import UserInteraction  # noqa: E402
from ui_sim import until  # noqa: E402

import modules.statistics_cards as cards  # noqa: E402
import modules.uiwindows.tabs.statistics_board as board  # noqa: E402
import modules.uiwindows.tabs.statistics_tab as tabmod  # noqa: E402
from modules.statistics_card_types import CardData, CardSpec  # noqa: E402
from _statistics_tab_env import (  # noqa: E402, F401  (fixtures are used by name)
    add, click_text, ctx, find_class, frame, recent, run_tab, seed, settled,
)


def leaders(ctx):
    seed(ctx.mgr)
    tab = tabmod.StatisticsTab()
    tab.section = "leaders"
    return tab


def order(tab):
    """Card names as they stand on the page."""
    by_element = {f.el: key for key, f in tab.board.frames.items()}
    return [by_element[el] for el in tab.board.grid.default_slot.children]


def menu_of(tab, key):
    """Open a card's settings menu and return its box."""
    buttons = [e for e in frame(tab, key).el.descendants() if isinstance(e, ui.menu)]
    menu = buttons[-1]
    menu.open()
    return menu


def press(user, menu, text):
    for el in menu.descendants():
        content = str(getattr(el, "content", "") or getattr(el, "text", "") or "")
        if text in content:
            target = el
            while not any(listener.type == "click" for listener in target._event_listeners.values()):
                target = target.parent_slot.parent
            UserInteraction(user, {target}, None).click()
            return
    raise AssertionError(f"the menu has no {text!r}")


def test_leaderboards_rank_viewers_and_open_them(ctx):
    tab = leaders(ctx)
    add(ctx.mgr, [("__system__", "chat_message", 1, "", recent())])

    async def check(user):
        await user.should_see("Click a viewer for details.")
        for spec in cards.CARDS:
            if spec.section == "leaders":
                await user.should_see(spec.title)
        await user.should_see("Nobody yet in this range.")
        await user.should_not_see("__system__")
        assert any(r.props.get("title") == "Alice: 3 messages" for r in find_class(user, "mst-rank-row"))
        click_text(user, "Dan")
        assert tab.section == "lookup" and tab.lookup_username == "Dan"

    run_tab(tab, check)


def test_a_card_drops_its_subtitle_when_the_new_period_has_none(ctx, monkeypatch):
    def best(q):
        return CardData(facts=[("Best", "1", "")], sub="Best: Saturday") if q.rng.days > 1 else CardData()

    specs = [CardSpec("best", "Best day", "star", "leaders", best), CardSpec("own", "Own", "star", "leaders", best, sub="What it is")]
    monkeypatch.setattr(cards, "CARDS", specs)
    monkeypatch.setattr("modules.statistics_layout.CARDS", specs)
    tab = leaders(ctx)

    async def check(user):
        for key, usual in (("best", ""), ("own", "What it is")):
            card = frame(tab, key)
            assert card.sub.text == "Best: Saturday"
            tab.board.change(card, range="today")
            assert await until(lambda: not card.data.has_content)
            assert card.sub.text == usual

    run_tab(tab, check)


def test_cards_are_read_on_a_worker_thread(ctx, monkeypatch):
    threads = []
    probe = CardSpec("probe", "Probe", "star", "leaders", lambda q: threads.append(threading.get_ident()) or CardData(), rows=3)
    monkeypatch.setattr(cards, "CARDS", [probe])
    monkeypatch.setattr("modules.statistics_layout.CARDS", [probe])
    tab = leaders(ctx)

    async def check(user):
        assert threads and threading.get_ident() not in threads
        await user.should_see("Nothing here in this range yet.")

    run_tab(tab, check)


def test_one_broken_card_does_not_stop_the_others(ctx, monkeypatch):
    def broken(_q):
        raise RuntimeError("bad query")

    undrawable = CardSpec("odd", "Odd", "star", "leaders", lambda q: CardData(rows=[{"username": "x"}]), rows=3)
    specs = [CardSpec("bad", "Bad", "star", "leaders", broken, rows=3), undrawable, cards.by_key()["top_chatters"]]
    monkeypatch.setattr(cards, "CARDS", specs)
    monkeypatch.setattr("modules.statistics_layout.CARDS", specs)
    tab = leaders(ctx)

    async def check(user):
        texts = [e for e in user.find(kind=ui.html).elements if "This card could not be loaded" in str(e.content)]
        assert len(texts) == 2
        await user.should_see("Alice")
        await tab.board.refresh()  # a card that fails again is left alone

    run_tab(tab, check)


def test_a_card_s_menu_changes_how_it_looks(ctx):
    tab = leaders(ctx)

    async def check(user):
        card = frame(tab, "top_chatters")
        menu = menu_of(tab, "top_chatters")
        press(user, menu, "Donut")
        assert await until(lambda: any(isinstance(e, ui.echart) for e in card.body.descendants()))
        assert card.data.total == 4  # read again: a donut needs the whole
        press(user, menu, "Table")
        assert any(getattr(e, "tag", "") == "table" for e in card.body.descendants())
        press(user, menu, "15")
        tab.board.change(card, rows=3)
        press(user, menu, "7 days")
        assert card.item.range == "7d" and card.tag.text == "7 days"
        press(user, menu, "Full")
        assert "mst-w6" in card.el.classes and "mst-w2" not in card.el.classes
        tabmod._layout_writer.flush()
        saved = next(c for c in ctx.saved[-1]["statistics_layout"]["leaders"] if c["card"] == "top_chatters")
        assert saved == {"card": "top_chatters", "width": 6, "view": "table", "rows": 3, "range": "7d"}

    run_tab(tab, check)


def test_services_can_be_chosen_when_there_is_more_than_one(ctx):
    tab = leaders(ctx)
    ctx.have = frozenset({"twitch", "kick"})

    async def check(user):
        card = frame(tab, "top_chatters")
        menu = menu_of(tab, "top_chatters")
        press(user, menu, "Twitch")  # all are on, so this switches Twitch off
        assert card.item.platforms == ("kick",) and card.tag.text == "Kick"
        assert await until(lambda: card.data.rows == [])  # these events are from before services were kept: Twitch's
        press(user, menu, "Kick")  # at least one stays
        assert card.item.platforms == ("kick",)
        press(user, menu, "Twitch")
        assert card.item.platforms == () and not card.tag.visible

    run_tab(tab, check)


def test_with_one_service_there_is_nothing_to_choose(ctx):
    tab = leaders(ctx)
    ctx.have = frozenset({"twitch"})

    async def check(user):
        menu = menu_of(tab, "top_chatters")
        assert "Services" not in [getattr(e, "text", "") for e in menu.descendants()]

    run_tab(tab, check)


def test_edit_layout_moves_resizes_hides_and_adds_cards(ctx):
    tab = leaders(ctx)

    async def check(user):
        assert not tab.board.tools.visible
        user.find("Edit layout").click()
        assert tab.board.editing and "is-editing" in tab.board.grid.classes and tab.board.tools.visible
        first, second, third = order(tab)[:3]
        assert frame(tab, first).el.props.get("draggable")
        chart_elements = list(frame(tab, first).body.default_slot.children)
        tab.board._dropped(third, {"card": first, "after": True})
        assert order(tab)[:3] == [second, third, first]
        assert list(frame(tab, first).body.default_slot.children) == chart_elements  # moved, not drawn again
        tab.board._dropped(third, {"card": "no such card", "after": True})
        tab.board._dropped(third, None)
        tab.board.step(frame(tab, first), -1)
        assert order(tab)[:3] == [second, first, third]
        tab.board._resized(frame(tab, first), 4)
        tab.board._resized(frame(tab, first), 5)
        assert "mst-w4" in frame(tab, first).el.classes
        tab.board.hide(frame(tab, second))
        assert second not in tab.board.frames and order(tab)[0] == first
        menu = [e for e in tab.board.tools.descendants() if isinstance(e, ui.menu)][0]
        menu.open()
        press(user, menu, "Headline numbers")  # from another section
        await settled(tab)
        assert order(tab)[-1] == "tiles"
        tab.board.add(second)
        await settled(tab)
        assert second in tab.board.frames
        user.find("Done").click()
        assert not tab.board.editing and frame(tab, first).el.props.get("draggable") is None

    run_tab(tab, check)


def test_reset_brings_the_section_back_and_stays_in_edit_layout(ctx):
    ctx.settings.statistics_layout = {"leaders": [{"card": "raiders", "width": 6}, {"card": "top_chatters", "off": True}]}
    tab = tabmod.StatisticsTab()
    tab.section = "leaders"

    async def check(user):
        assert order(tab)[0] == "raiders" and "top_chatters" not in tab.board.frames
        tab.board.set_editing(True)
        tab.board.reset()
        await settled(tab)
        assert order(tab)[0] == "top_chatters" and tab.board.editing

    run_tab(tab, check)


def test_a_section_without_cards_says_how_to_add_some(ctx):
    ctx.settings.statistics_layout = {"streams": [{"card": s.key, "off": True} for s in cards.CARDS if s.section == "streams"]}
    tab = tabmod.StatisticsTab()
    tab.section = "streams"

    async def check(user):
        await user.should_see("No cards here. Use Edit layout to add some.")

    run_tab(tab, check)


def test_a_change_while_a_card_is_being_read_wins(ctx):
    tab = leaders(ctx)

    async def check(user):
        card = frame(tab, "top_chatters")
        slow, release = threading.Event(), threading.Event()
        real = tab.board._query

        def query(f, rng, memo):
            if f.item.rows == 3:
                slow.set()
                release.wait(2)
            return real(f, rng, memo)

        tab.board._query = query
        tab.board.change(card, rows=3)
        await until(slow.is_set)
        before = card.drawn
        tab.board.change(card, rows=5)
        assert await until(lambda: card.drawn is not before)
        drawn = card.drawn
        release.set()
        await asyncio.sleep(0.05)
        assert card.item.rows == 5 and card.drawn is drawn

    run_tab(tab, check)


@pytest.mark.parametrize("script", [board.DRAGSTART_JS, board.DRAGOVER_JS, board.DRAGLEAVE_JS, board.DROP_JS, board.RESIZE_JS])
def test_scripts_are_valid_javascript(script, tmp_path):
    import shutil
    import subprocess

    node = shutil.which("node")
    if not node:
        pytest.skip("needs Node.js")
    path = tmp_path / "handler.js"
    path.write_text(f"const handler = {script};", encoding="utf-8")
    assert subprocess.run([node, "--check", str(path)], capture_output=True, timeout=20).returncode == 0


def test_live_updates_rest_after_a_slow_one(ctx, monkeypatch):
    tab = leaders(ctx)

    async def check(user):
        await settled(tab)
        clock, reads = [1000.0], []
        monkeypatch.setattr(board, "time", SimpleNamespace(monotonic=lambda: clock[0]))

        async def slow(frames, live=False):
            reads.append(clock[0])
            clock[0] += 5  # five seconds to add up years of events

        monkeypatch.setattr(tab.board, "_load", slow)
        await tab.board.refresh()
        clock[0] += 30
        await tab.board.refresh()  # the next turn is skipped
        clock[0] += 5 * board.LIVE_REST
        await tab.board.refresh()
        assert reads == [1000.0, 1035.0 + 5 * board.LIVE_REST]

    run_tab(tab, check)
