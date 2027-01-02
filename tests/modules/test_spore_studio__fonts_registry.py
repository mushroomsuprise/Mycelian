# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Tests for modules/spore_studio/fonts_registry.py (default-asset font listing)."""

from __future__ import annotations

import os
import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pytest

from modules.spore_studio import fonts_registry as fr


@pytest.fixture
def fonts(tmp_path, monkeypatch):
    assets = tmp_path / "assets"
    fdir = assets / "default_assets" / "fonts"
    fdir.mkdir(parents=True)
    monkeypatch.setattr(fr, "get_assets_path", lambda rel="": str(assets))
    monkeypatch.setattr(fr, "_fonts_listing_cache", None)
    return fdir


def _touch(fdir, *names):
    for n in names:
        (fdir / n).write_bytes(b"x")


def test_list_missing_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(fr, "get_assets_path", lambda rel="": str(tmp_path / "none"))
    assert fr.list_default_font_files() == []


def test_list_filters_and_sorts_case_insensitive(fonts):
    _touch(fonts, "zeta.TTF", "Alpha.otf", "beta.woff2", "readme.txt", "c.woff")
    assert fr.list_default_font_files() == ["Alpha.otf", "beta.woff2", "c.woff", "zeta.TTF"]


def test_list_uses_cache_for_same_mtime(fonts, monkeypatch):
    _touch(fonts, "a.ttf")
    first = fr.list_default_font_files()
    calls = []
    monkeypatch.setattr(fr.os, "listdir", lambda d: calls.append(d) or [])
    second = fr.list_default_font_files()
    assert second == first == ["a.ttf"] and calls == []
    second.append("mutated")
    assert fr.list_default_font_files() == ["a.ttf"]


def test_list_getmtime_error(fonts, monkeypatch):
    def boom(_p):
        raise OSError

    monkeypatch.setattr(fr.os.path, "getmtime", boom)
    assert fr.list_default_font_files() == []


def test_list_listdir_error(fonts, monkeypatch):
    def boom(_p):
        raise OSError

    monkeypatch.setattr(fr.os, "listdir", boom)
    assert fr.list_default_font_files() == []


@pytest.mark.parametrize(
    "value,expected",
    [("a.ttf", True), (" A.WOFF2 ", True), ("dir/x.otf", True), ("dir\\x.woff", True),
     ("x.png", False), ("", False), (None, False), (5, False), ("ttf", False)],
)
def test_is_font_filename(value, expected):
    assert fr.is_font_filename(value) is expected


def test_resolve_font_filename(fonts):
    _touch(fonts, "Renogare.ttf", "Renogare.otf", "Solo.woff", "Pair.otf", "Pair.woff")
    assert fr.resolve_font_filename("") is None
    assert fr.resolve_font_filename(None) is None
    assert fr.resolve_font_filename("renogare.otf") == "Renogare.otf"  # exact match
    assert fr.resolve_font_filename("some/dir/Renogare") == "Renogare.ttf"  # ttf preferred
    assert fr.resolve_font_filename("solo") == "Solo.woff"  # single match
    assert fr.resolve_font_filename("Pair") == "Pair.otf"  # no ttf -> first
    assert fr.resolve_font_filename("Solo.ttf") == "Solo.woff"  # ext mismatch -> stem match
    assert fr.resolve_font_filename("Unknown") is None
    assert fr.resolve_font_filename(".ttf") is None  # dotfile: no extension, no stem match


def test_resolve_font_empty_stem(fonts):
    _touch(fonts, "a.ttf")
    # basename of a trailing slash is empty
    assert fr.resolve_font_filename("dir/") is None


def test_resolve_no_files(fonts):
    assert fr.resolve_font_filename("Renogare") is None


@pytest.mark.parametrize(
    "eid,expected",
    [("title", "spore-el-title"), ("a b.c", "spore-el-a_b_c"), ("", "spore-el-el"),
     (None, "spore-el-el"), ("!!", "spore-el-el"), ("x-1_y", "spore-el-x-1_y")],
)
def test_exposed_element_font_family(eid, expected):
    assert fr.exposed_element_font_family(eid) == expected


@pytest.mark.parametrize(
    "name,expected",
    [("Renogare.ttf", "spore-font-Renogare_ttf"), ("a b.otf", "spore-font-a_b_otf"),
     ("..", "spore-font-custom"), ("é.woff", "spore-font-é_woff")],
)
def test_font_css_family_name(name, expected):
    assert fr.font_css_family_name(name) == expected


def test_get_font_registry(fonts):
    _touch(fonts, "Renogare.ttf")
    assert fr.get_font_registry() == {"fonts": [{
        "filename": "Renogare.ttf",
        "url": "/assets/default_assets/fonts/Renogare.ttf",
        "css_family": "spore-font-Renogare_ttf",
        "label": "Renogare",
        "name": "Renogare",
    }]}


def _sfnt(names, tag=b"\x00\x01\x00\x00", base=0):
    """A tiny sfnt with only a ``name`` table: names is [(platform, encoding, language, name_id, text)].

    base: where the sfnt starts in the file (table offsets count from the file start, as in a .ttc).
    """
    records, blob = [], b""
    for platform, encoding, language, name_id, text in names:
        raw = text.encode("mac_roman" if platform == 1 else "utf-16-be")
        records.append(struct.pack(">6H", platform, encoding, language, name_id, len(raw), len(blob)))
        blob += raw
    table = struct.pack(">3H", 0, len(records), 6 + 12 * len(records)) + b"".join(records) + blob
    header = tag + struct.pack(">4H", 1, 16, 0, 0)
    return header + b"name" + struct.pack(">3I", 0, base + 12 + 16, len(table)) + table


def _win(name_id, text, language=0x409):
    return (3, 1, language, name_id, text)


def test_display_names_come_from_the_font_name_table(fonts):
    (fonts / "calibrib.ttf").write_bytes(_sfnt([_win(1, "Calibri"), _win(2, "Bold"), _win(1, "Kalibri", 0x407)]))
    (fonts / "Roboto-Regular.ttf").write_bytes(_sfnt([_win(1, "Roboto"), _win(2, "Regular")]))
    # Typographic family / style (16 / 17) win over the legacy pair.
    (fonts / "TW-XLI.ttf").write_bytes(_sfnt([_win(1, "Titillium Web ExtraLight"), _win(2, "Italic"),
                                             _win(16, "Titillium Web"), _win(17, "ExtraLight Italic")]))
    (fonts / "Mac.otf").write_bytes(_sfnt([(1, 0, 0, 1, "Old Mac"), (1, 0, 0, 2, "Oblique")], tag=b"OTTO"))
    (fonts / "Coll.ttf").write_bytes(b"ttcf" + struct.pack(">HHI", 1, 0, 1) + struct.pack(">I", 16)
                                     + _sfnt([_win(1, "Sitka"), _win(2, "Bold")], base=16))
    (fonts / "Squashed.woff2").write_bytes(b"wOF2" + b"\0" * 40)
    (fonts / "junk.ttf").write_bytes(b"\x00\x01\x00\x00\xff\xff")
    (fonts / "TrajanA.ttf").write_bytes(_sfnt([_win(1, "Trajan Pro")]))
    (fonts / "TrajanB.otf").write_bytes(_sfnt([_win(1, "Trajan Pro")]))
    shown = {f["filename"]: f["name"] for f in fr.get_font_registry()["fonts"]}
    assert shown == {
        "calibrib.ttf": "Calibri Bold", "Roboto-Regular.ttf": "Roboto", "TW-XLI.ttf": "Titillium Web ExtraLight Italic",
        "Mac.otf": "Old Mac Oblique", "Coll.ttf": "Sitka Bold", "Squashed.woff2": "Squashed", "junk.ttf": "junk",
        "TrajanA.ttf": "Trajan Pro (TrajanA.ttf)", "TrajanB.otf": "Trajan Pro (TrajanB.otf)",
    }
    # Listed by the name people see; the file stays the value (and label stays the stem saved templates may use).
    listed = fr.get_font_registry()["fonts"]
    assert [f["name"] for f in listed] == sorted((f["name"] for f in listed), key=str.lower)
    assert next(f for f in listed if f["filename"] == "calibrib.ttf")["label"] == "calibrib"


def test_display_name_is_read_again_when_the_file_changes(fonts):
    path = fonts / "a.ttf"
    path.write_bytes(_sfnt([_win(1, "First")]))
    assert fr.font_display_name("a.ttf") == "First"
    path.write_bytes(_sfnt([_win(1, "Second One"), _win(2, "Bold")]))
    os.utime(path, (1, 1))
    assert fr.font_display_name("a.ttf") == "Second One Bold"
    assert fr.font_display_name("missing.ttf") == "missing"
    assert fr.read_font_names(str(fonts / "missing.ttf")) == ("", "")


def test_fonts_in_an_overlays_own_folder(fonts):
    own = fonts.parents[1] / "My bar"
    (own / "more").mkdir(parents=True)
    _touch(own, "b.ttf", "A#1.woff2", "pic.png", ".hidden.ttf")
    _touch(own / "more", "c.otf")
    assert fr.list_template_fonts("My bar") == [
        {"url": "/assets/My%20bar/A%231.woff2", "name": "A#1"},
        {"url": "/assets/My%20bar/b.ttf", "name": "b"},
        {"url": "/assets/My%20bar/more/c.otf", "name": "c"},
    ]
    assert fr.template_font_url("My bar", "b.ttf") == "/assets/My%20bar/b.ttf"
    for name, value in (("My bar", "gone.ttf"), ("My bar", "pic.png"), ("My bar", "../My bar/b.ttf"),
                        ("../assets/My bar", "b.ttf"), ("", "b.ttf"), ("..", "b.ttf"), ("My bar", None)):
        assert fr.template_font_url(name, value) is None
    for name in ("", None, "..", "../assets/My bar", "nothing here", "default_assets"):
        assert fr.list_template_fonts(name) == []


def test_an_own_font_is_never_taken_for_one_that_comes_with_mycelian(fonts):
    _touch(fonts, "Hand.ttf")
    assert fr.own_font_url("/assets/bar/Hand.ttf") == "/assets/bar/Hand.ttf"
    assert fr.resolve_font_filename("/assets/bar/Hand.ttf") is None
    assert fr.resolve_font_filename("/assets/default_assets/fonts/Hand.ttf") == "Hand.ttf"
    for value in ("Hand.ttf", "/assets/default_assets/fonts/Hand.ttf", "/assets/bar/a.png", "/assets/../x/a.ttf", None, 3):
        assert fr.own_font_url(value) is None
