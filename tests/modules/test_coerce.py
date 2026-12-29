# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Tests for modules/coerce.py: stored values become the type a feature needs."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
for _path in (str(ROOT), str(ROOT / "tests")):
    if _path not in sys.path:
        sys.path.insert(0, _path)

import math  # noqa: E402
from dataclasses import dataclass  # noqa: E402

import pytest  # noqa: E402

from modules import coerce  # noqa: E402


@dataclass
class Settings:
    enabled: bool = True
    minutes: int = 5


@pytest.mark.parametrize("value, whole, cut", [
    (7, 7, 7), (3.9, 3, 3), (-3.9, -3, -3), (True, 1, 1), (" 12 ", 12, 12), ("-2", -2, -2),
    ("3.9", 99, 3), ("1e3", 99, 1000),  # the one difference between the two
    ("", 99, 99), ("x", 99, 99), (None, 99, 99), ([], 99, 99), ({}, 99, 99),
])
def test_whole_numbers_and_their_fallback(value, whole, cut):
    assert coerce.int_or(value, 99) == whole
    assert coerce.truncated_int_or(value, 99) == cut


def test_big_numbers_keep_every_digit_only_in_int_or():
    channel_id = str(2 ** 53 + 1)
    assert coerce.int_or(channel_id) == 2 ** 53 + 1
    assert coerce.truncated_int_or(channel_id) == 2 ** 53  # goes through a float


@pytest.mark.parametrize("value", [math.inf, -math.inf, math.nan])
def test_infinity_is_no_whole_number(value):
    assert coerce.int_or(value, 7) == 7 and coerce.truncated_int_or(value, 7) == 7
    assert coerce.truncated_int_or(str(value), 7) == 7
    assert coerce.count_or_zero(value) == 0


def test_number_defaults_are_zero_and_returned_as_given():
    assert coerce.int_or(None) == 0 and coerce.truncated_int_or(None) == 0 and coerce.float_or(None) == 0.0
    assert coerce.int_or("x", None) is None and coerce.float_or("x", None) is None


@pytest.mark.parametrize("value, expected", [("2.5", 2.5), (2, 2.0), (True, 1.0), ("", 1.5), ("x", 1.5), (None, 1.5), ([], 1.5)])
def test_float_or(value, expected):
    result = coerce.float_or(value, 1.5)
    assert result == expected and isinstance(result, float)


def test_float_or_passes_nan_and_infinity_on():
    assert math.isnan(coerce.float_or("nan", 1.0)) and coerce.float_or("inf", 1.0) == math.inf


@pytest.mark.parametrize("value, expected", [(4, 4), ("4", 4), (-4, 0), ("-4", 0), (None, 0), ("", 0), ("4.5", 0), ("x", 0), ([1], 0)])
def test_a_count_is_never_negative(value, expected):
    assert coerce.count_or_zero(value) == expected


@pytest.mark.parametrize("default", [True, False])
def test_switches_are_read_from_words_and_numbers(default):
    for on in (True, 1, 2, -1, 0.5, "1", "true", " Yes ", "ON"):
        assert coerce.bool_or(on, default) is True, on
    for off in (False, 0, 0.0, "0", "false", "No", " off ", "", "  "):
        assert coerce.bool_or(off, default) is False, off
    for unknown in (None, "maybe", [], [1], {"a": 1}):
        assert coerce.bool_or(unknown, default) is default, unknown


def test_dataclass_keeps_defaults_and_ignores_unknown_keys():
    assert coerce.dataclass_from(Settings, {"minutes": 9, "removed_long_ago": 1}) == Settings(True, 9)
    assert coerce.dataclass_from(Settings, {}) == Settings()


@pytest.mark.parametrize("raw", [None, [], "text", 5, [("minutes", 9)]])
def test_dataclass_from_something_that_is_no_dict_is_the_default(raw):
    assert coerce.dataclass_from(Settings, raw) == Settings()


def test_dataclass_that_refuses_its_values_is_the_default():
    @dataclass
    class Strict:
        size: int = 1

        def __post_init__(self):
            self.size + 0  # text raises TypeError

    assert coerce.dataclass_from(Strict, {"size": "big"}) == Strict()


def test_placeholders():
    fill = coerce.fill_placeholders
    assert fill("{user} is #{pos}, {user}!", {"user": "Ana", "pos": 2}) == "Ana is #2, Ana!"
    assert fill("{later} stays", {"user": "Ana"}) == "{later} stays"
    assert fill(None, {"user": "Ana"}) == "" and fill("", {}) == ""
    assert fill("100% {a} {", {"a": None}) == "100% None {"  # stray braces are no error
    # What a viewer typed is never filled in, whichever order the values come in.
    assert fill("{user}: {question} (#{position})",
                {"user": "{question}", "question": "what is {position}?", "position": 3}) == "{question}: what is {position}? (#3)"
    assert fill("{a}", {"a": r"\1 \g<0>"}) == r"\1 \g<0>"
