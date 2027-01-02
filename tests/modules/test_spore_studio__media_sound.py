# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Sound that starts by itself, loops, and the volume and fades of a video's own sound."""
from __future__ import annotations

import pytest

from modules.spore_studio import media_sound, timing
from modules.spore_studio import template_codegen as tc


def _block(kind, **props):
    return {"id": "s1", "type": kind, "category": "Sound", "position": {"x": 0, "y": 0}, "size": {"w": 100, "h": 50},
            "props": {"src": "/assets/zz/a.file", **props}, "bindings": []}


def _html(block):
    return tc._render_dom_tree([block])


def _rows(block):
    model = {"template_name": "zz", "alert_system": "instant", "elements": [block]}
    return {row["id"]: row for row in tc._derived_json_config(model)["elements"] if "id" in row}


OLD_AUDIO = {"volume": 1, "fade_in_ms": 0, "fade_out_ms": 0}
OLD_VIDEO = {"autoplay": True, "loop": False, "muted": False, "visual_kind": "video", "audio_src": "",
             "audio_volume": 1, "audio_fade_in_ms": 0, "audio_fade_out_ms": 0}


def test_blocks_from_before_compile_to_the_same_markup_and_settings():
    audio, video = _html(_block("audio", **OLD_AUDIO)), _html(_block("video", **OLD_VIDEO))
    assert "auto=" not in audio and " loop" not in audio
    assert 'data-spore-type="audio" preload="auto" data-spore-audio-volume=' in audio
    visual = video[video.index("<video"):video.index("</video>")]
    assert "data-spore-audio" not in visual and visual.split("<source")[0].rstrip().endswith("playsinline>")
    assert not {"s1_autoplay", "s1_loop"} & set(_rows(_block("audio", **OLD_AUDIO)))
    assert not [key for key in _rows(_block("video", **OLD_VIDEO)) if "video_" in key]


def test_audio_that_starts_by_itself_and_loops():
    html = _html(_block("audio", autoplay=True, loop=True))
    assert 'data-spore-audio-auto="true"' in html and "loop" in html
    assert " autoplay " not in html, "the overlay starts it, with its volume and fade"
    rows = _rows(_block("audio", autoplay=True, loop=False))
    assert rows["s1_autoplay"]["value"] is True and rows["s1_loop"]["value"] is False


def test_hidden_from_source_settings_is_written_into_the_page():
    block = dict(_block("audio", autoplay=True, loop=False), source_settings_expose={"autoplay": False, "loop": False})
    html = _html(block)
    assert 'data-spore-audio-auto="true" preload' in html and "{% if" not in html
    assert not {"s1_autoplay", "s1_loop"} & set(_rows(block))


def test_a_videos_own_volume_and_fades():
    block = _block("video", muted=False, video_volume=0.3, video_fade_in_ms=200, video_fade_out_ms=900)
    html = _html(block)
    visual = html[html.index("<video"):html.index("</video>")]
    for part in ("data-spore-audio-volume=", "data-spore-audio-fade-in=", "data-spore-audio-fade-out="):
        assert part in visual
    rows = _rows(block)
    assert rows["s1_video_volume"]["value"] == 0.3 and rows["s1_video_volume"]["max"] == 1
    assert rows["s1_video_fade_out_ms"]["value"] == 900


@pytest.mark.parametrize("bad", ['"><script>alert(1)</script>', "nan", [], {}])
def test_bad_values_never_reach_the_page(bad):
    html = _html(_block("video", muted=False, video_volume=bad, video_fade_in_ms=bad, video_fade_out_ms=bad))
    assert "<script" not in html and "nan" not in html
    rows = _rows(_block("video", video_volume=bad, video_fade_in_ms=bad))
    assert 0 <= rows["s1_video_volume"]["value"] <= 1 and rows["s1_video_fade_in_ms"]["value"] == 0


def test_fades_count_for_the_shortest_alert_but_not_for_music():
    video = _block("video", muted=False, video_fade_in_ms=3000, video_fade_out_ms=4000)
    assert media_sound.fade_ms(video) == 7000 and timing.element_timeline_ms(video) == 7000
    video["props"]["muted"] = True
    assert timing.element_timeline_ms(video) == 0
    assert timing.element_timeline_ms(_block("audio", fade_in_ms=3000)) == 3000
    assert timing.element_timeline_ms(_block("audio", fade_in_ms=3000, autoplay=True)) == 0


def test_the_rule_action_to_stop_is_there_for_both():
    from modules.spore_studio.data_feed_registry import BLOCK_TARGETS

    for kind in ("audio", "video"):
        assert "stop_media" in [target["id"] for target in BLOCK_TARGETS[kind]]
