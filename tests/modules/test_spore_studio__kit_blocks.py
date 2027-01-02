# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Kit block settings (modules/spore_studio/kit_blocks.py) match the blocks' own scripts, and every
place that lists block types knows them."""

from __future__ import annotations

import html
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from modules.spore_studio import data_feed_registry as reg, template_codegen as cg  # noqa: E402
from modules.spore_studio.kit_blocks import KIT_FIELDS, KIT_LABELS, KIT_PROPS  # noqa: E402

KIT = ROOT / "assets" / "default_assets" / "spore_studio" / "kit"
DUMP = """
const fs = require("fs"), vm = require("vm");
const w = { document: {} }; w.window = w; vm.createContext(w);
for (const f of ["kit"].concat(JSON.parse(process.argv[1]))) { vm.runInContext(fs.readFileSync(process.argv[2] + "/" + f + ".js", "utf8"), w); }
const out = {};
for (const t of w.SporeKit.types()) {
    out[t] = w.SporeKit.get(t).fields.map((f) => [f.key, f.type, f.default, (f.options || []).map((o) => o.value), f.label]);
}
console.log(JSON.stringify(out));
"""


def test_the_scripts_and_the_table_hold_the_same_settings():
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not on PATH")
    types = sorted(KIT_FIELDS)
    assert types == sorted(p.stem for p in KIT.glob("*.js") if p.stem != "kit")
    done = subprocess.run([node, "-e", DUMP, json.dumps(types), str(KIT)], capture_output=True, text=True, timeout=30, encoding="utf-8")
    assert done.returncode == 0, done.stderr
    script = json.loads(done.stdout)
    for etype, fields in KIT_FIELDS.items():
        assert [[f[0], f[1], f[2], f[3] if len(f) > 3 else []] for f in fields] == [row[:4] for row in script[etype]], etype
        assert {row[0]: row[4] for row in script[etype]}.items() <= KIT_LABELS.items()
    assert len(KIT_PROPS) == sum(len(f) for f in KIT_FIELDS.values()), "a setting's name is used by one block only"


def test_every_kit_block_is_registered():
    editor = (ROOT / "assets/default_assets/spore_studio/editor.html").read_text(encoding="utf-8")
    for etype in KIT_FIELDS:
        assert etype in reg.BLOCK_TYPES and reg.DEFAULT_TARGET[etype] in reg.target_ids_for(etype)
        assert f"kit/{etype}.js" in editor


@pytest.mark.parametrize("etype", sorted(KIT_FIELDS))
def test_the_overlay_gets_an_empty_element_with_every_setting(etype):
    first = next(f for f in KIT_FIELDS[etype] if f[1] in ("number", "text"))
    out = cg._render_widget_element({"props": {first[0]: 7 if first[1] == "number" else "Hi"}}, eid="b1", etype=etype, style="", classes="",
                                    hidden_attr="", anim_attrs="")
    assert f'data-spore-kit="{etype}"' in out and out.endswith("></div>")
    for field in KIT_FIELDS[etype]:
        assert f'data-spore-{field[0].replace("_", "-")}="' in out
    assert f"b1_{first[0]}|default({7 if first[1] == 'number' else chr(34) + 'Hi' + chr(34)})" in out


def test_source_settings_list_every_setting_with_the_editors_label():
    for etype, fields in KIT_FIELDS.items():
        assert [row[0] for row in cg._WIDGET_CONFIG_FIELDS[etype]] == [f[0] for f in fields]
        assert all(KIT_LABELS[f[0]] for f in fields)


def test_slides_reach_the_page_as_typed():
    from jinja2.sandbox import SandboxedEnvironment

    slides = '8 | /assets/a/logo.png | Say "hi" <b>& more</b> {{ config }}\\nsecond line\n |  | It\'s {% raw %} late'
    out = cg._render_widget_element({"props": {"sld_slides": slides}}, eid="b1", etype="slideshow", style="", classes="", hidden_attr="", anim_attrs="")
    page = SandboxedEnvironment(autoescape=True).from_string(out).render()
    attr = page.split('data-spore-sld-slides="')[1].split('"')[0]
    assert html.unescape(attr) == slides and "<b>" not in attr


@pytest.mark.parametrize("etype,keys", [("emote_combo", ("ec_kick", "ec_7tv", "ec_bttv", "ec_ffz")), ("chat_avatars", ("avt_emotes",))])
def test_a_block_from_before_the_emote_switches_stays_as_it_was(etype, keys):
    out = cg._render_widget_element({"props": {}}, eid="b1", etype=etype, style="", classes="", hidden_attr="", anim_attrs="")
    for key in keys:
        assert f'data-spore-{key.replace("_", "-")}="{{{{ b1_{key}|default("false")|string|lower }}}}"' in out
