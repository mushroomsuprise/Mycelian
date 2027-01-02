# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Tests for modules/spore_studio/paste_media.py (media of blocks pasted from another template)."""

from __future__ import annotations

import pytest

from modules import path_utils
from modules.spore_studio import assets_watcher as aw
from modules.spore_studio import paste_media as pm


@pytest.fixture
def assets(tmp_path, monkeypatch):
    root = tmp_path / "assets"
    for name, data in {
        "one/cat.png": b"cat", "one/my sounds/ding #1.mp3": b"ding", "one/Brand.ttf": b"font",
        "two/cat.png": b"another cat", "default_assets/click.mp3": b"click",
    }.items():
        file = root / name
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_bytes(data)
    monkeypatch.setattr(aw, "get_assets_path", lambda rel="": str(root))
    monkeypatch.setattr(path_utils, "get_assets_path", lambda rel="": str(root))
    return root


def _blocks():
    return [
        {"id": "image1", "type": "image", "props": {"src": "/assets/one/cat.png", "font_family": "/assets/one/Brand.ttf"}},
        {"id": "box", "type": "container", "props": {"background": "url('/assets/one/cat.png')"}, "data_feed": [
            {"actions": [{"target": "play_media", "options": {"src": "/assets/one/my%20sounds/ding%20%231.mp3"}}]}]},
    ]


def test_files_come_along_and_the_blocks_point_at_them(assets):
    got = pm.bring_to("two", _blocks())
    image, box = got["elements"]
    assert image["props"] == {"src": "/assets/two/from_one/cat.png", "font_family": "/assets/two/from_one/Brand.ttf"}
    assert box["props"]["background"] == "url('/assets/two/from_one/cat.png')"
    assert box["data_feed"][0]["actions"][0]["options"]["src"] == "/assets/two/from_one/my%20sounds/ding%20%231.mp3"
    assert (got["copied"], got["missing"]) == (3, [])
    assert (assets / "two/from_one/cat.png").read_bytes() == b"cat"
    assert (assets / "two/from_one/my sounds/ding #1.mp3").read_bytes() == b"ding"
    assert (assets / "two/cat.png").read_bytes() == b"another cat", "its own file is left alone"
    assert (assets / "one/cat.png").exists()
    assert not list(assets.rglob("*.part"))


def test_a_second_paste_uses_the_same_files_and_a_changed_one_gets_its_own_name(assets):
    pm.bring_to("two", _blocks())
    again = pm.bring_to("two", _blocks())
    assert (again["copied"], again["elements"][0]["props"]["src"]) == (0, "/assets/two/from_one/cat.png")
    (assets / "one/cat.png").write_bytes(b"new cat")
    third = pm.bring_to("two", _blocks()[:1])
    assert (third["copied"], third["elements"][0]["props"]["src"]) == (1, "/assets/two/from_one/cat 2.png")
    assert (assets / "two/from_one/cat.png").read_bytes() == b"cat"


def test_own_and_shipped_files_stay_and_missing_ones_are_named(assets):
    blocks = [{"id": "a", "props": {"src": "/assets/two/cat.png", "sound": "/assets/default_assets/nope.mp3",
                                    "other": "/assets/gone/dog.png", "up": "/assets/one/../../secret.png"}}]
    got = pm.bring_to("two", blocks)
    assert got["elements"] == blocks
    assert (got["copied"], got["missing"]) == (0, ["dog.png"])


@pytest.mark.parametrize("name,elements", [("../x", []), ("two", None), ("two", ["x"]), ("two", {}), ("", [])])
def test_bad_requests_are_refused(assets, name, elements):
    with pytest.raises(ValueError):
        pm.bring_to(name, elements)


def test_a_failed_copy_leaves_nothing_behind(assets, monkeypatch):
    def broken(_src, dst):
        with open(dst, "wb") as out:
            out.write(b"half")
        raise OSError("disk full")

    monkeypatch.setattr(pm.shutil, "copyfile", broken)
    with pytest.raises(OSError):
        pm.bring_to("two", _blocks())
    assert not [p for p in (assets / "two").rglob("*") if p.is_file() and p.name != "cat.png"]
