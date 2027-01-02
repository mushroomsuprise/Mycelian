# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""The Lifetime cards: all-time totals."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import pytest  # noqa: E402

from _statistics_env import make_env  # noqa: E402
from modules import statistics_services as services  # noqa: E402
from modules.statistics_card_types import Item, Query  # noqa: E402
from modules.statistics_cards_lifetime import LIFETIME_CARDS  # noqa: E402
from modules.statistics_insights import preset_range  # noqa: E402

BY_KEY = {spec.key: spec for spec in LIFETIME_CARDS}


@pytest.fixture
def mgr(tmp_path, monkeypatch):
    env = make_env(tmp_path, monkeypatch)
    m = env.make()
    yield m
    env.close()


def read(mgr, key, have=tuple(services.NAMES), hidden=(), **item):
    spec = BY_KEY[key]
    return spec.query(Query(mgr, spec, Item(key, **item), preset_range("30d"), True, have, hidden=hidden))


def facts(data):
    return {label: value for label, value, _more in data.facts}


def test_empty_statistics_read_as_zero(mgr):
    assert facts(read(mgr, "life_alerts"))["Bits cheered"] == "0" and len(read(mgr, "life_alerts").facts) == 13
    polls = facts(read(mgr, "life_polls"))
    assert polls["Votes per poll"] == "0.0" and polls["Most voted option"] == "—"
    assert facts(read(mgr, "life_predictions"))["Biggest pot"] == "—"
    assert not read(mgr, "life_hype").has_content and not read(mgr, "life_overlays").has_content
    assert read(mgr, "life_chatbot").rows == []


def test_numbers_of_services_that_are_not_connected_are_left_out(mgr):
    kick = facts(read(mgr, "life_alerts", have=("kick",)))
    assert "New subs" in kick and "Bits cheered" not in kick and "Longest watch streak" not in kick
    steam = facts(read(mgr, "life_games", have=("steam",)))
    assert set(steam) == {"Achievements", "Perfect games", "New games started", "Progress milestones"}


def test_hype_trains_count_per_level_and_survive_odd_data(mgr, monkeypatch):
    mgr.increment_hype_train_completion(2)
    mgr.increment_hype_train_completion(7)
    data = read(mgr, "life_hype")
    assert data.labels == [f"Level {i}" for i in range(1, 8)] and data.values == [0, 1, 0, 0, 0, 0, 1] and not data.dated
    monkeypatch.setattr(mgr, "get_all_statistics", lambda: {"hype_trains": {"level_completions": {"x": 1, "2": None}}})
    assert read(mgr, "life_hype").values == [0] * 5


def test_lists_show_the_most_used_first(mgr):
    for name, times in (("!a", 1), ("!b", 3), ("!c", 2)):
        for _ in range(times):
            mgr.increment_commands_triggered("Ann", name)
    mgr.increment_connectors_triggered("Ann", "Lights")
    mgr.increment_quote_redeemed("12", "Ann")
    data = read(mgr, "life_chatbot", rows=2)
    assert [(r["username"], r["value"], r["viewer"]) for r in data.rows] == [("!b", 3, False), ("!c", 2, False)]
    assert read(mgr, "life_connectors").rows[0]["username"] == "Lights"
    assert read(mgr, "life_quotes").rows[0]["username"] == "Quote #12"


def test_giveaway_winners_are_viewers_and_can_be_hidden(mgr):
    mgr.record_giveaway_entry("Dan")
    mgr.record_giveaway_entry("Eve")
    mgr.record_giveaway_round_complete()
    mgr.record_giveaway_winner("Dan")
    data = read(mgr, "life_giveaways")
    assert data.rows == [{"username": "Dan", "value": 1, "viewer": True}] and facts(data)["Entries per draw"] == "2.0"
    assert read(mgr, "life_giveaways", hidden=("dan",)).rows == []


def test_giveaway_winners_are_still_there_after_a_restart(tmp_path, monkeypatch):
    env = make_env(tmp_path, monkeypatch)
    first = env.make()
    for name in ("Ann", "Ann", "Bo"):
        first.record_giveaway_winner(name)
    assert first.force_save()
    env.close()
    mgr = env.make()
    mgr.record_giveaway_winner("bo")
    assert {r["username"]: r["value"] for r in read(mgr, "life_giveaways").rows} == {"Ann": 2, "Bo": 2}
    env.close()


def test_connectors_that_ran_count_once_each(mgr):
    for name in ("Lights", "Lights", "Sound"):
        mgr.increment_connector_triggers(1, "Ann", name)
    shown = facts(read(mgr, "life_connectors"))
    assert (shown["Distinct ran"], shown["Total runs"]) == ("2", "3")


def test_polls_name_the_favorites(mgr):
    mgr.record_poll_finished([{"keyword": "pizza", "name": "Pizza", "votes": 1200}], [{"keyword": "pizza"}])
    assert facts(read(mgr, "life_polls"))["Most voted option"] == "Pizza (1,200)"


def test_predictions_show_the_biggest_pot_and_winners(mgr):
    mgr.record_prediction_finished({"status": "resolved", "title": "Boss fight", "total_points": 4200, "total_users": 9, "outcomes": [
        {"name": "Win", "winner": True, "top_predictors": [{"name": "Ann", "points_won": 1500}, {"name": "Bo", "points_won": 300}]},
        {"name": "Lose", "winner": False, "top_predictors": []}]})
    mgr.record_prediction_finished({"status": "canceled"})
    mgr._flush_pending_events()
    data = read(mgr, "life_predictions")
    assert facts(data) == {"Paid out": "1", "Refunded": "1", "Points bet": "4,200", "Predictors per prediction": "9.0",
                           "Biggest pot": "4,200 · Boss fight"}
    assert [r["username"] for r in data.rows] == ["Ann", "Bo"]
    assert [r["username"] for r in read(mgr, "life_predictions", hidden=("ann",)).rows] == ["Bo"]


def test_overlay_counters_name_their_overlay(mgr):
    mgr.submit_template_stat("Overlay A", "goal_count", 12345)
    mgr.submit_template_stat("Overlay A", "mood", "hype")
    assert read(mgr, "life_overlays").facts == [("Goal count", "12,345", "Overlay A"), ("Mood", "hype", "Overlay A")]
