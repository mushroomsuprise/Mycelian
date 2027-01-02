# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""A model someone else made can hold anything, and the overlay page is a Jinja template that the app
renders: no setting may reach it as template code (that would run on the user's computer).

``all_blocks.json`` holds one new block of every type, as the editor makes it, with its first rules.
Every text and number in it is replaced by template code that adds two numbers; a sum on the page
names the setting that got through."""

from __future__ import annotations

import copy
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pytest  # noqa: E402
from flask import Flask  # noqa: E402

from modules.spore_studio import template_codegen as cg  # noqa: E402

BLOCKS = json.loads((ROOT / "tests" / "js" / "fixtures" / "all_blocks.json").read_text(encoding="utf-8"))
BASE = 7_000_000
# Settings that pick a code path (or refuse a bad value): poisoned alone they'd only test the refusal.
KEEP = {"type", "kind", "v", "x", "y", "events", "target", "shape_kind", "mode"}
EXTRA = {"background": "red", "border_style": "solid", "accent_color": "#fff", "accent_background": "#fff", "unknown": "1",
         "border_width": 1, "border_radius": 1}


def poisoned(model, exposed, wrap):
    names = []
    model = copy.deepcopy(model)
    for el in model["elements"]:
        for key, value in EXTRA.items():
            el["props"].setdefault(key, value)
        el["animations"]["anim_chain"] = [{"effect": "pulse", "ms": 100}]
        el["source_settings_expose"] = {k: exposed for k in list(el["props"])}

    def walk(value, path):
        if isinstance(value, dict):
            return {k: v if k in KEEP or k == "source_settings_expose" else walk(v, path + (k,)) for k, v in value.items()}
        if isinstance(value, list):
            return [walk(v, path + (i,)) for i, v in enumerate(value)]
        if isinstance(value, bool) or value is None:
            return value
        names.append(path)
        return wrap(BASE + len(names) - 1)

    model["elements"] = [walk(el, ()) for el in model["elements"]]
    for i, el in enumerate(model["elements"]):
        el["id"] = f"block{i}"
    model["template_name"] = "x" + wrap(BASE + len(names))
    names.append(("template_name",))
    return model, names


@pytest.mark.parametrize("exposed", [True, False], ids=["in-source-settings", "fixed"])
@pytest.mark.parametrize("name", sorted(BLOCKS))
def test_no_setting_runs_as_template_code(name, exposed):
    app = Flask("x")
    for wrap in (lambda n: "{{" + f"{n}+{BASE}" + "}}", lambda n: "{%if 1%}" + f"{{{{{n}+{BASE}}}}}" + "{%endif%}"):
        model, names = poisoned(BLOCKS[name], exposed, wrap)
        page = cg.compile_model(model)[0]
        with app.app_context():
            shown = app.jinja_env.from_string(page).render()
        got = {".".join(map(str, names[int(n) - 2 * BASE])) for n in re.findall(r"14\d{6}", shown) if int(n) - 2 * BASE < len(names)}
        assert not got


def test_the_engine_renders_overlays_in_a_sandbox():
    from jinja2.exceptions import SecurityError

    from modules import web_engine

    web_engine._ensure_server_deps()
    app = web_engine._overlay_app_class()("x")
    with app.app_context():
        assert app.jinja_env.from_string("{{ name|default('Hi') }} {{ '<b>' }}").render() == "Hi &lt;b&gt;"
        assert app.jinja_env.from_string("{{ '<b>a<i'|spore_text }}").render() == "<b>a&lt;i</b>"
        with pytest.raises(SecurityError):
            app.jinja_env.from_string("{{ ''.__class__.__mro__[1].__subclasses__() }}").render()
