# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Settings → Statistics dashboard, part 2: Save now, the Lifetime section and
Export highlights (preview, PNG save, exports folder, channel name)."""
# Fixtures come from the shared file, so each test that takes one "redefines" an import.
# ruff: noqa: F811

from __future__ import annotations

import asyncio
import sys
from pathlib import Path
from unittest.mock import Mock

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))
TESTS = ROOT / "tests"
if str(TESTS) not in sys.path:
    sys.path.insert(0, str(TESTS))

import pytest  # noqa: E402
from nicegui import ui  # noqa: E402
from nicegui.testing.user_interaction import UserInteraction  # noqa: E402
from PIL import Image  # noqa: E402
from ui_sim import until  # noqa: E402

import modules.uiwindows.tabs.statistics_tab as tabmod  # noqa: E402
from modules.statistics_insights import METRICS  # noqa: E402
from _statistics_tab_env import (  # noqa: F401  (fixtures are used by name)
    click_text, ctx, icon_button, run_tab, seed, settled,
)


# --------------------------------------------------------------------------- save now


def test_save_now_reports_success_and_updates_the_label(ctx, monkeypatch):
    tab = tabmod.StatisticsTab()
    force = Mock()
    monkeypatch.setattr(ctx.mgr, "force_save", force)
    tab._save_now()  # no label yet
    tab._save_label = Mock()
    tab._save_now()
    assert force.call_count == 2
    assert [n["title"] for n in ctx.notes] == ["Statistics saved"] * 2
    assert ctx.notes[0]["type"] == "success" and ctx.notes[0]["source"] == "statistics"
    tab._save_label.set_text.assert_called_once()


def test_save_now_stays_quiet_when_the_manager_already_reported(ctx, monkeypatch):
    tab = tabmod.StatisticsTab()

    def failing_save():
        ctx.mgr.last_save_ok = False

    monkeypatch.setattr(ctx.mgr, "force_save", failing_save)
    tab._save_now()
    assert ctx.notes == []


def test_save_now_reports_errors(ctx, monkeypatch):
    tab = tabmod.StatisticsTab()
    monkeypatch.setattr(ctx.mgr, "force_save", Mock(side_effect=OSError("read-only")))
    tab._save_now()
    note = ctx.notes[-1]
    assert note["type"] == "error" and note["title"] == "Couldn't save statistics"
    assert note["details"] == "OSError: read-only"


def test_save_now_really_saves(ctx):
    ctx.mgr.increment_twitch_messages("Ann")
    tab = tabmod.StatisticsTab()
    tab._save_now()
    assert ctx.notes[-1]["title"] == "Statistics saved"
    assert ctx.mgr._load_lifetime_totals_from_stats_db()["data"]["chat"]["total_messages"] == 1


# --------------------------------------------------------------------------- lifetime


def seed_lifetime(m):
    m.increment_bit_alerts(1500, "Alice")
    m.increment_gift_subs(5, "Bob")
    m.increment_hype_train_completion(2)
    m.increment_hype_train_completion(7)
    m.increment_commands_triggered("Cara", "!hello")
    m.increment_connectors_triggered("Cara", "Lights")
    m.increment_quote_redeemed("12", "Cara")
    m.record_giveaway_entry("Dan")
    m.record_giveaway_round_complete()
    m.record_giveaway_winner("Dan")
    m.record_poll_finished([{"keyword": "pizza", "name": "Pizza", "votes": 6}], [{"keyword": "pizza"}])
    m.increment_twitch_messages("Eve")
    m.submit_template_stat("Overlay A", "goal_count", 12345)
    m.submit_template_stat("Overlay A", "mood", "hype")
    m.submit_template_stat("Overlay B", "empty", 0)
    m.data.templates["Overlay B"].custom_stats.clear()


def test_lifetime_section_shows_every_card(ctx):
    seed_lifetime(ctx.mgr)
    tab = tabmod.StatisticsTab()
    tab.section = "lifetime"

    async def check(user):
        for text in ("Alerts", "Bits cheered", "1,500", "Hype trains", "Chatbot", "Most used commands", "!hello",
                     "Connectors", "Most active connectors", "Lights", "Quotes", "Most requested", "Quote #12",
                     "Giveaways", "Luckiest viewers", "Polls", "Pizza (6)", "Overlay statistics", "Overlay A",
                     "Goal count", "12,345", "hype"):
            await user.should_see(text)
        await user.should_not_see("Overlay B")
        await user.should_not_see("No hype trains completed yet.")
        charts = [e for e in user.find(kind=ui.echart).elements]
        levels = charts[0].options["xAxis"]["data"]
        assert levels == [f"Level {i}" for i in range(1, 8)] and charts[0].options["series"][0]["data"][1] == 1
        click_text(user, "Dan")
        assert tab.section == "lookup" and tab.lookup_username == "Dan"

    run_tab(tab, check)


# --------------------------------------------------------------------------- export


def test_export_section_previews_the_image(ctx):
    seed(ctx.mgr)
    tab = tabmod.StatisticsTab()
    tab.section = "export"

    async def check(user):
        await user.should_see("Share your stream highlights")
        await user.should_see("Change it in the bar above.")
        imgs = [e for e in user.find(kind=ui.html).elements if "data:image/jpeg;base64," in e.content]
        assert len(imgs) == 1
        r = ctx.renders[-1]
        assert r["layout"] == "wide" and r["streamer_name"] == "TwitchName" and r["theme"] is ctx.theme
        assert r["source"] == "event_log" and r["highlights"]["total_events"] == 10
        assert sum(r["extra"]["activity_values"]) == 9  # the giveaway draw is not activity
        assert r["extra"]["activity_bucket"] == "day" and set(r["extra"]["deltas"]) == {m.key for m in METRICS}
        click_text(user, "Portrait 4:5")
        await settled(tab)
        assert tab.export_layout == "portrait" and ctx.renders[-1]["layout"] == "portrait"
        assert "is-portrait" in tab._export_preview.classes

    run_tab(tab, check)


def test_export_range_labels(ctx):
    tab = tabmod.StatisticsTab()
    tab.section = "export"
    tab.range_key = "today"

    async def check(user):
        await user.should_see("Today")
        await user.should_see("Nothing to export for this range yet.")
        tab.set_range("7d")
        rng = tab.date_range()
        await user.should_see(f"{rng.start:%b %d} – {rng.end:%b %d, %Y}")

    run_tab(tab, check)


def test_export_preview_failure(ctx, monkeypatch):
    seed(ctx.mgr)
    import modules.statistics_export as ex

    monkeypatch.setattr(ex, "render_highlights_image", Mock(side_effect=RuntimeError("font missing")))
    tab = tabmod.StatisticsTab()
    tab.section = "export"

    async def check(user):
        await user.should_see("draw the preview. Details are in the log.")
        tab._export_preview = None
        tab._render_export_preview()  # no preview box: nothing to do

    run_tab(tab, check)


def test_export_inputs_without_comparison(ctx):
    seed(ctx.mgr)
    tab = tabmod.StatisticsTab()
    tab.range_key = "all"
    highlights, source, extra = tab._export_inputs(tab.date_range())
    assert source == "event_log" and "deltas" not in extra
    assert len(extra["activity_labels"]) == len(extra["activity_values"])


def test_save_png_writes_the_file_and_notifies(ctx):
    seed(ctx.mgr)
    tab = tabmod.StatisticsTab()
    tab.section = "export"

    async def check(user):
        user.find("Save PNG").click()
        assert await until(lambda: ctx.notes)
        path = tab.export_last_path
        assert path and Path(path).parent == ctx.exports_root / "exports"
        assert Path(path).name.startswith("highlights_") and not path.endswith("_portrait.png")
        with Image.open(path) as img:
            assert img.format == "PNG" and img.size == (64, 36)
        await user.should_see("Last saved")
        await user.should_see(path)
        note = ctx.notes[-1]
        assert note["title"] == "Highlights image saved" and note["message"] == f"Saved to {path}."
        assert note["actions"][1] == {"kind": "copy", "text": path, "label": "Copy path"}
        note["actions"][0]["fn"]()
        assert ctx.reveals[-1] == Path(path)
        click_text(user, "Portrait 4:5")
        await settled(tab)
        user.find("Save PNG").click()
        assert await until(lambda: tab.export_last_path.endswith("_portrait.png"))

    run_tab(tab, check)


def test_save_png_notes_lifetime_totals(ctx):
    ctx.mgr.increment_twitch_messages()
    tab = tabmod.StatisticsTab()
    asyncio.run(tab._export_save())
    assert ctx.renders[-1]["source"] == "lifetime"
    assert "Numbers are lifetime totals" in ctx.notes[-1]["message"]
    assert tab.export_last_path


def test_save_png_with_nothing_to_export(ctx):
    tab = tabmod.StatisticsTab()
    asyncio.run(tab._export_save())
    assert ctx.notes[-1]["title"] == "Nothing to export" and ctx.notes[-1]["type"] == "info"
    assert tab.export_last_path is None and ctx.renders == []


def test_save_png_failure_is_reported(ctx, monkeypatch):
    seed(ctx.mgr)
    tab = tabmod.StatisticsTab()
    import modules.statistics_export as ex

    monkeypatch.setattr(ex, "render_highlights_image", Mock(return_value=Mock(info={}, convert=Mock(side_effect=OSError("disk full")))))
    asyncio.run(tab._export_save())
    note = ctx.notes[-1]
    assert note["type"] == "error" and note["title"] == "Couldn't save the highlights image"
    assert note["details"] == "OSError: disk full"


def test_open_exports_folder(ctx, monkeypatch):
    tab = tabmod.StatisticsTab()
    tab._open_exports_folder()
    assert ctx.reveals == [ctx.exports_root / "exports"] and (ctx.exports_root / "exports").is_dir()
    tab.export_last_path = str(ctx.exports_root / "exports" / "x.png")
    tab._open_exports_folder()
    assert ctx.reveals[-1] == Path(tab.export_last_path)
    import modules.path_utils as pu

    monkeypatch.setattr(pu, "reveal_in_file_manager", Mock(side_effect=OSError("no file manager")))
    tab._open_exports_folder()
    note = ctx.notes[-1]
    assert note["type"] == "warning" and note["source"] == "files"
    assert note["actions"] == [{"kind": "copy", "text": tab.export_last_path, "label": "Copy path"}]


def test_open_exports_folder_button(ctx):
    tab = tabmod.StatisticsTab()
    tab.section = "export"

    async def check(user):
        UserInteraction(user, {icon_button(user, "folder_open")}, None).click()
        assert ctx.reveals == [ctx.exports_root / "exports"]

    run_tab(tab, check)


def test_render_export_status_without_a_container(ctx):
    tab = tabmod.StatisticsTab()
    tab.export_last_path = "x"
    tab._render_export_status()  # nothing built yet


@pytest.mark.parametrize("twitch_name,streamer,expected", [
    ("TwitchName", "Streamy", "TwitchName"),
    ("N/A", "Streamy", "Streamy"),
    ("  ", "  ", "Mycelian"),
    (None, None, "Mycelian"),
    ("Unknown", "Streamy", "Streamy"),
])
def test_channel_name(ctx, twitch_name, streamer, expected):
    ctx.status["user_name"] = twitch_name
    ctx.settings.streamer_name = streamer
    assert tabmod.StatisticsTab._channel_name() == expected


def test_channel_name_when_twitch_fails(ctx):
    ctx.twitch.get_twitch_connection_status = Mock(side_effect=RuntimeError("offline"))
    assert tabmod.StatisticsTab._channel_name() == "Streamy"


def test_any_list_tile_and_chart_can_be_picked_for_the_image(ctx):
    seed(ctx.mgr)
    tab = tabmod.StatisticsTab()
    tab.section = "export"

    async def check(user):
        def lists():
            return [title for title, _rows, _key in ctx.renders[-1]["extra"]["lists"]]

        await user.should_see("Leaderboards (4)")
        assert lists()[0] == "Top chatters" and "Subscribers" not in lists()
        click_text(user, "Newest viewers")
        await settled(tab)
        await user.should_see("Community (1)")
        assert lists()[-1] == "Newest viewers" and ctx.saved[-1]["statistics_filters"]["export_lists"][-1] == "newest"
        click_text(user, "Bot commands")
        await settled(tab)
        assert ctx.renders[-1]["extra"]["tiles"][-1][0] == "Bot commands"
        picker = next(s for s in user.find(kind=ui.select).elements if "followers" in s.options)
        picker.set_value("chat")
        await settled(tab)
        assert ctx.renders[-1]["extra"]["chart"]["title"] == "Chat messages"
        click_text(user, "Long")
        await settled(tab)
        assert ctx.renders[-1]["layout"] == "long"
        # Lists with nothing in them are named, so nobody wonders where they are.
        await user.should_see("Nothing in this range: ")

    run_tab(tab, check)


def test_what_is_missing_from_the_image():
    assert tabmod.StatisticsTab._missing_text({}) == ""
    assert tabmod.StatisticsTab._missing_text({"left_out": ["A", "B"], "empty": ["C"]}) == (
        "No room for A, B. Choose Long to show everything, or turn something off. Nothing in this range: C.")
