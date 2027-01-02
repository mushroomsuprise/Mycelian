# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Formatting tags in text blocks. ``CASES`` also runs through the editor's and overlay's own
copy (``SporeFeedCore.formatText``), so the two can't drift apart."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pytest  # noqa: E402

from modules.spore_studio.text_format import format_text  # noqa: E402

CASES = [
    ("plain text", "plain text"),
    ("", ""),
    ("I <3 you & \"them\"", "I &lt;3 you &amp; &quot;them&quot;"),
    ("<b>Hi</b> <I>there</i>", "<b>Hi</b> <i>there</i>"),
    ("one<br>two<br/>three<BR />four", "one<br>two<br>three<br>four"),
    ("<u>a</u><s>b</s><strong>c</strong><em>d</em><small>e</small><big>f</big><sub>g</sub><sup>h</sup>",
     "<u>a</u><s>b</s><strong>c</strong><em>d</em><small>e</small><big>f</big><sub>g</sub><sup>h</sup>"),
    ("<span>x</span>", "<span>x</span>"),
    ("<span style=\"color: #f00; font-size:20px\">x</span>", "<span style=\"color: #f00; font-size: 20px\">x</span>"),
    ("<span style='font-family: \"Comic Neue\", cursive'>x</span>",
     "<span style=\"font-family: &quot;Comic Neue&quot;, cursive\">x</span>"),
    # Left open: closed at the end, so the next block isn't drawn inside this one.
    ("<b>open <i>both", "<b>open <i>both</i></b>"),
    ("<b>a<i>b</b>c", "<b>a<i>b</i></b>c"),
    ("</b>lone", "&lt;/b&gt;lone"),
    ("</div></div>", "&lt;/div&gt;&lt;/div&gt;"),
    # Anything else shows as typed.
    ("<script>alert(1)</script>", "&lt;script&gt;alert(1)&lt;/script&gt;"),
    ("<img src=x onerror=alert(1)>", "&lt;img src=x onerror=alert(1)&gt;"),
    ("<b onclick=\"x()\">a</b>", "&lt;b onclick=&quot;x()&quot;&gt;a&lt;/b&gt;"),
    ("<b style=\"color: red\">a</b>", "&lt;b style=&quot;color: red&quot;&gt;a&lt;/b&gt;"),
    ("<span class=\"x\">a</span>", "&lt;span class=&quot;x&quot;&gt;a&lt;/span&gt;"),
    ("<span style=\"position: fixed\">a</span>", "&lt;span style=&quot;position: fixed&quot;&gt;a&lt;/span&gt;"),
    ("<span style=\"background: url(//x.example/a)\">a", "&lt;span style=&quot;background: url(//x.example/a)&quot;&gt;a"),
    ("<span style=\"background: u\\72l(x)\">a", "&lt;span style=&quot;background: u\\72l(x)&quot;&gt;a"),
    ("<!-- note --> a < b > c", "&lt;!-- note --&gt; a &lt; b &gt; c"),
    ("&lt;b&gt; &amp;", "&amp;lt;b&amp;gt; &amp;amp;"),
    ("<b", "&lt;b"),
    ("<b/>x", "&lt;b/&gt;x"),
]


@pytest.mark.parametrize("typed, html", CASES)
def test_format_text(typed, html):
    assert str(format_text(typed)) == html


def test_other_values():
    assert format_text(None) == "" and format_text(5) == "5"


@pytest.mark.skipif(shutil.which("node") is None, reason="needs Node.js")
def test_editor_and_overlay_do_the_same():
    core = ROOT / "assets/default_assets/spore_studio/spore_feed_core.js"
    script = ("const core = require(process.argv[1]);"
              "const typed = JSON.parse(require('fs').readFileSync(0, 'utf8'));"
              "process.stdout.write(JSON.stringify(typed.map((t) => core.formatText(t))));")
    out = subprocess.run(["node", "-e", script, str(core)], input=json.dumps([typed for typed, _ in CASES]),
                         capture_output=True, encoding="utf-8", timeout=60, check=True).stdout
    assert json.loads(out) == [html for _, html in CASES]
