# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Tests for modules/uiwindows/alertsettings.py, part 7: what stays right after an alert was saved,
moved, copied, deleted or read again, on the real form."""

from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(ROOT / "tests"))

import _alertsettings_env as E  # noqa: E402
from ui_sim import run_ui  # noqa: E402

from modules.uiwindows import alertsettings as al  # noqa: E402

REWARD = "aaaaaaaa-1111"
NUMBERS = ("duration_input", "fade_in_input", "fade_out_input", "volume_input", "random_chance_input", "extra_chance_input")


@pytest.fixture
def env(monkeypatch, tmp_path):
    e = E.install(monkeypatch, tmp_path)
    yield e
    E.restore()


def on_form(alert_type, fn):
    """Build one real alert panel and run *fn* with its elements."""
    def build():
        if alert_type == "points":
            al.create_points_alert_panel()
        else:
            al.create_alert_type_panel(alert_type)

    async def check(user):
        with user:
            fn(al.alert_settings_state.get_elements(alert_type))

    run_ui(build, check)


def stored(env, alert_type):
    return sorted(al.get_alerts_for_type(alert_type))


# ----- a changed amount moves the alert


@pytest.mark.parametrize("use_range", [False, True])
def test_changing_the_amount_moves_the_alert(env, use_range):
    env.save("bits", "bits100", {"alert_type": "bits", "duration": 7.0, "amt_cheered": 100, "alert_name": "bits100"})

    def check(els):
        els["alert_select"].value = "bits100"
        if use_range:
            els["range_toggle"].value = True
            els["min_input"].value, els["max_input"].value = 200, 300
        else:
            els["amount_input"].value = 200
        al.save_alert("bits")
        new, name = ("bits200-300", "200-300 Bits") if use_range else ("bits200", "200 Bits")
        assert stored(env, "bits") == [new]
        saved = env.mgr.get_alert_by_id("bits", new)
        assert (saved["alert_name"], saved["duration"], saved["amt_cheered"]) == (name, 7.0, 200)
        assert els["alert_select"].value == new and els["alert_select"].options[new] == name
        assert "bits100" not in els["alert_select"].options and list(al._view("bits")["items"]) == [new]
        assert not al.alert_form_is_dirty("bits") and env.titles() == [f"Saved “{name}”"]
        assert al.alertutils.fetch_bits_alert(250 if use_range else 200).alert_name == name

    on_form("bits", check)


def test_an_alert_is_not_moved_onto_another_one(env):
    env.save("bits", "bits100", {"alert_type": "bits", "duration": 7.0})
    env.save("bits", "bits200", {"alert_type": "bits", "duration": 2.0})

    def check(els):
        els["alert_select"].value = "bits100"
        els["amount_input"].value = 200
        answers = []
        al._save_alert_type("bits", answers.append)
        assert answers == [False] and env.titles() == ["You already have an alert for 200 Bits"]
        assert {k: v["duration"] for k, v in al.get_alerts_for_type("bits").items()} == {"bits100": 7.0, "bits200": 2.0}
        assert els["alert_select"].value == "bits100" and al.alert_form_is_dirty("bits")

    on_form("bits", check)


@pytest.mark.parametrize("use_range", [False, True])
def test_a_new_alert_doesnt_replace_one_with_the_same_amount(env, use_range):
    taken = "bits200-300" if use_range else "bits200"
    env.save("bits", taken, {"alert_type": "bits", "duration": 2.0})

    def check(els):
        els["alert_select"].value = "new"
        els["duration_input"].value = 9
        if use_range:
            els["range_toggle"].value = True
            els["min_input"].value, els["max_input"].value = 200, 300
        else:
            els["amount_input"].value = 200
        answers = []
        al._save_alert_type("bits", answers.append)
        assert answers == [False] and env.titles()[-1].startswith("You already have an alert for")
        assert env.mgr.get_alert_by_id("bits", taken)["duration"] == 2.0
        els["max_input" if use_range else "amount_input"].value = 301  # another amount: saved
        al.save_alert("bits")
        assert len(stored(env, "bits")) == 2

    on_form("bits", check)


def test_an_old_alert_that_cant_be_removed_is_reported(env):
    env.save("bits", "bits100", {"alert_type": "bits"})
    env.db.delete_error.add("Alerts/BitAlerts/bits100")

    def check(els):
        els["alert_select"].value = "bits100"
        els["amount_input"].value = 200
        al.save_alert("bits")
        assert env.titles() == ["Saved “200 Bits”", "Couldn't remove the alert with the old amount"]
        assert els["alert_select"].value == "bits200"

    on_form("bits", check)


# ----- empty number fields


@pytest.mark.parametrize("name", NUMBERS)
def test_an_empty_number_is_saved_as_its_default(env, name):
    def check(els):
        els["amount_input"].value = 100
        els[name].value = None
        al.save_alert("bits")
        default = al._NUMBER_DEFAULTS[name]
        assert els[name].value == default and env.titles() == ["Saved “100 Bits”"]
        els["alert_select"].value = "new"
        els["alert_select"].value = "bits100"
        assert els[name].value == default and env.titles() == ["Saved “100 Bits”"]

    on_form("bits", check)


def test_alerts_saved_with_empty_numbers_open_again(env):
    empty = {"duration": None, "fade_in": None, "fade_out": "", "volume": None, "randomized_chance": None, "randomized_extra_chance": None}
    env.save("bits", "bits100", {**empty, "gif_name": "mine.gif"})
    env.save("points", REWARD, {**empty, "title": "Hydrate", "enable_alert": True, "gif_name": "mine.gif"})
    env.twitch.rewards = {REWARD: {"id": REWARD, "title": "Hydrate", "cost": 100}}
    defaults = list(al._NUMBER_DEFAULTS.values())

    def bits(els):
        els["alert_select"].value = "bits100"
        assert [els[n].value for n in NUMBERS] == defaults and els["gif_file_input"].value == "mine.gif"

    def points(els):
        al.load_point_reward_settings("points", REWARD)
        assert [els[n].value for n in NUMBERS] == defaults and els["gif_file_input"].value == "mine.gif"

    on_form("bits", bits)
    on_form("points", points)
    assert env.notices == []


# ----- alerts without an amount


@pytest.mark.parametrize("action", ["delete", "duplicate"])
@pytest.mark.parametrize("alert_type,special", [("subs", "subs_fallback"), ("hypetrain", "hypetrain_record")])
def test_the_amount_is_shown_again_after_an_alert_without_one(env, action, alert_type, special):
    env.save(alert_type, special, {"alert_type": alert_type, "duration": 7.0})

    def check(els):
        trigger = al._view(alert_type)["trigger"]
        els["alert_select"].value = special
        assert not els["amount_input"].visible and not trigger.visible
        if action == "delete":
            al.confirm_delete_alert(SimpleNamespace(close=lambda: None), alert_type, special)
        else:
            al.duplicate_current_alert(alert_type)
        assert els["alert_select"].value == "new"
        assert els["amount_input"].visible and els["range_toggle"].visible and trigger.visible

    on_form(alert_type, check)


# ----- Channel Points: the open reward while the list is read again


def hydrate(env, duration=3.0):
    env.twitch.fetch_result = {"status": "ok", "rewards": [{"id": REWARD, "title": "Hydrate", "cost": 100}]}
    env.twitch.rewards = {REWARD: {"id": REWARD, "title": "Hydrate", "cost": 100}}
    env.save("points", REWARD, {"alert_type": "points", "title": "Hydrate", "duration": duration, "enable_alert": True,
                                "twitch_reward_id": REWARD})


def test_a_reload_keeps_the_open_reward_and_its_edits(env):
    hydrate(env)

    def check(els):
        al.load_twitch_point_rewards()
        els["alert_select"].value = REWARD
        els["duration_input"].value = 9.0
        env.hold_threads = True
        al.load_twitch_point_rewards(user_initiated=True)
        assert list(els["alert_select"].options) == ["loading"]
        env.run_held_threads()
        assert els["alert_select"].value == REWARD and els["duration_input"].value == 9.0
        assert els["delete_btn"].visible and al.alert_form_is_dirty("points")
        assert env.state.loaded_alert_ids["points"] == REWARD
        env.hold_threads = False
        al.save_point_alert()
        assert stored(env, "points") == [REWARD] and env.mgr.get_alert_by_id("points", REWARD)["duration"] == 9.0

    on_form("points", check)


def test_saving_while_the_list_is_read_saves_the_open_reward(env):
    hydrate(env)

    def check(els):
        al.load_twitch_point_rewards()
        els["alert_select"].value = REWARD
        els["duration_input"].value = 9.0
        env.hold_threads = True
        al.load_twitch_point_rewards(user_initiated=True)
        env.hold_threads = False
        al.save_point_alert()
        assert stored(env, "points") == [REWARD] and env.mgr.get_alert_by_id("points", REWARD)["duration"] == 9.0

    on_form("points", check)


def test_a_slow_list_after_a_save_still_selects_the_saved_reward(env):
    hydrate(env)
    env.twitch.rewards["new-reward-id"] = {"id": "new-reward-id", "title": "Spin", "cost": 250}

    def check(els):
        al.load_twitch_point_rewards()
        els["alert_select"].value = "new"
        els["twitch_title_input"].value, els["twitch_cost_input"].value = "Spin", 250
        al.save_point_alert()  # the first list doesn't have it yet
        env.hold_threads = True
        al.load_twitch_point_rewards(force=True)
        env.run_scheduled()  # 0.85 s later, without an answer
        env.twitch.fetch_result["rewards"].append({"id": "new-reward-id", "title": "Spin", "cost": 250})
        env.run_held_threads()
        assert els["alert_select"].value == "new-reward-id" and els["twitch_title_input"].value == "Spin"

    on_form("points", check)


def test_a_reward_that_is_gone_is_not_saved_under_no_name(env):
    hydrate(env)

    def check(els):
        al.load_twitch_point_rewards()
        els["alert_select"].value = REWARD
        env.twitch.fetch_result = {"status": "error", "rewards": None}
        al.load_twitch_point_rewards()
        env.twitch.fetch_result = {"status": "ok", "rewards": [{"id": "bbbbbbbb-2222", "title": "Other", "cost": 1}]}
        al.load_twitch_point_rewards()
        assert els["alert_select"].value is None
        env.notices.clear()
        al.save_point_alert()
        assert env.titles() == ["Pick a reward first"] and stored(env, "points") == [REWARD]

    on_form("points", check)


def test_discarding_while_the_list_is_read_reloads_the_open_reward(env):
    hydrate(env, duration=4.0)

    def check(els):
        al.load_twitch_point_rewards()
        els["alert_select"].value = REWARD
        els["duration_input"].value = 9.0
        env.hold_threads = True
        al.load_twitch_point_rewards(user_initiated=True)
        al._discard_alert_form("points")
        env.run_held_threads()
        assert els["alert_select"].value == REWARD and els["duration_input"].value == 4.0

    on_form("points", check)
