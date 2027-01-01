# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""How the user arranged the statistics cards: reading, changing and saving it."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pytest  # noqa: E402

from modules.statistics_cards import CARDS  # noqa: E402
from modules.statistics_layout import Layout  # noqa: E402

ALL = {"twitch", "youtube", "kick", "psn"}


def cards(layout, section="leaders", have=ALL):
    return [i.card for i in layout.shown(section, have)]


@pytest.mark.parametrize("raw", [None, {}, "junk", {"leaders": "x"}, {"leaders": [1, None, {"card": 5}, {}]}])
def test_without_a_usable_arrangement_the_cards_come_as_they_are(raw):
    layout = Layout(raw)
    assert cards(layout) == [s.key for s in CARDS if s.section == "leaders"]
    first = layout.items("leaders")[0]
    assert (first.width, first.view, first.rows, first.range, first.platforms) == (2, "list", 10, "", ())


def test_wrong_settings_fall_back_to_the_defaults():
    raw = {"leaders": [{"card": "top_chatters", "width": 5, "view": "pie", "rows": 7, "range": "1y", "platforms": ["myspace", "kick"],
                        "options": {"nope": "1"}}]}
    item = Layout(raw).items("leaders")[0]
    assert (item.width, item.view, item.rows, item.range, item.platforms, item.options) == (2, "list", 10, "", ("kick",), ())


def test_a_change_is_saved_and_read_back():
    saved = []
    layout = Layout({}, saved.append)
    layout.change("leaders", "raiders", view="donut", rows=5, range="7d", width=3, platforms=("kick",))
    layout.set_option("overview", "heatmap", "scope", "all")
    again = Layout(saved[-1])
    item = next(i for i in again.items("leaders") if i.card == "raiders")
    assert (item.view, item.rows, item.range, item.width, item.platforms) == ("donut", 5, "7d", 3, ("kick",))
    assert dict(next(i for i in again.items("overview") if i.card == "heatmap").options) == {"scope": "all"}
    assert again.is_changed("leaders") and not again.is_changed("lifetime")
    assert layout.change("leaders", "no such card", rows=5) is None and layout.set_option("leaders", "x", "a", "b") is None


def test_hidden_cards_can_be_added_again_also_in_another_section():
    layout = Layout()
    layout.hide("leaders", "raiders")
    assert "raiders" not in cards(layout)
    addable = [s.key for s in layout.addable("leaders", ALL)]
    assert addable[0] == "raiders" and "tiles" in addable and "top_chatters" not in addable
    layout.add("leaders", "raiders")
    layout.add("overview", "raiders")
    layout.add("overview", "no such card")
    assert cards(layout)[-1] == "raiders" and cards(layout, "overview")[-1] == "raiders"


def test_cards_of_services_that_are_not_connected_do_not_show_and_keep_their_place():
    layout = Layout()
    before = cards(layout)
    assert layout.move("leaders", "raiders", "top_cheerers", after=False)
    kick = cards(layout, have={"kick"})
    assert "top_cheerers" not in kick and "raiders" in kick and "giveaway_entries" in kick
    assert "top_cheerers" not in [s.key for s in layout.addable("overview", {"kick"})]
    both = cards(layout)
    assert both.index("raiders") + 1 == both.index("top_cheerers") and sorted(both) == sorted(before)


def test_moving_before_and_after_another_card():
    layout = Layout()
    a, b, c = cards(layout)[:3]
    assert layout.move("leaders", a, c, after=True) and cards(layout)[:3] == [b, c, a]
    assert layout.move("leaders", a, b, after=False) and cards(layout)[:3] == [a, b, c]
    assert not layout.move("leaders", a, a, True) and not layout.move("leaders", "x", a, True) and not layout.move("leaders", a, "x", True)


def test_stepping_skips_cards_that_are_not_shown():
    layout = Layout()
    first, second, third = cards(layout)[:3]
    layout.hide("leaders", second)
    assert layout.step("leaders", first, 1, ALL) and cards(layout)[:2] == [third, first]
    assert layout.step("leaders", first, -1, ALL) and cards(layout)[:2] == [first, third]
    assert not layout.step("leaders", first, -1, ALL) and not layout.step("leaders", second, 1, ALL)


def test_cards_of_a_newer_version_are_kept_but_not_shown():
    saved = []
    layout = Layout({"leaders": [{"card": "from_the_future", "width": 3}], "a_new_section": [{"card": "x"}]}, saved.append)
    layout.hide("leaders", "raiders")
    assert {"card": "from_the_future", "width": 3} in saved[-1]["leaders"] and saved[-1]["a_new_section"] == [{"card": "x"}]
    assert "from_the_future" not in cards(layout)


def test_cards_added_in_a_newer_version_appear_by_themselves():
    layout = Layout({"leaders": [{"card": "raiders", "width": 3}]})
    assert cards(layout)[0] == "raiders" and set(cards(layout)) == {s.key for s in CARDS if s.section == "leaders"}


def test_reset_only_touches_its_section():
    saved = []
    layout = Layout({}, saved.append)
    layout.hide("leaders", "raiders")
    layout.hide("lifetime", "life_polls")
    layout.reset("leaders")
    assert "raiders" in cards(layout) and "life_polls" not in cards(layout, "lifetime")
    assert set(saved[-1]) == {"lifetime"}
