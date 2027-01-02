# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""Tests for modules/spore_studio/shell_upgrade.py (the shell of a saved overlay gets today's fixes).

Run this file as a script after a change to a boilerplate: it adds the fingerprints of the new
statements to ``KNOWN``. ``--history`` reads every version git knows (only needed once).
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pytest  # noqa: E402

from modules.spore_studio import shell_upgrade as su  # noqa: E402
from modules.spore_studio import spore_data_codegen as sdc  # noqa: E402
from modules.spore_studio import template_codegen as tc  # noqa: E402
from modules.spore_studio.overlay_recovery_inject import inject_overlay_recovery  # noqa: E402

BOILERPLATES = ROOT / "templates" / "_boilerplates"
SHELLS = ROOT / "tests" / "fixtures" / "spore_shells"
MODULE = ROOT / "modules" / "spore_studio" / "shell_upgrade.py"
SYSTEMS = ("queue", "instant")


def _boilerplate(system: str) -> str:
    return (BOILERPLATES / f"{system}_alert.html").read_bytes().decode("utf-8")


def _every_form(html: str):
    """A shell as it was made, and as later saves may have left it (they patched single helpers)."""
    yield html
    yield sdc.upgrade_boilerplate_helpers(html)
    yield inject_overlay_recovery(html)
    yield sdc.upgrade_boilerplate_helpers(inject_overlay_recovery(html))


def _marks(html: str) -> set:
    return set().union(*(su.known_marks(form) for form in _every_form(html)))


def test_every_statement_of_the_boilerplates_is_known():
    for system in SYSTEMS:
        missing = _marks(_boilerplate(system)) - su.KNOWN
        assert not missing, "run: python tests/modules/test_spore_studio__shell_upgrade.py"


# ---------------------------------------------------------------- shells of older versions

USER_JS = "  // mine: {{ not jinja }}\n  socket.on('chat_message', function (m) { hi(m); });"


def _old_overlay(name: str) -> str:
    """An overlay as Mycelian saved it at the version in the file's name, with its own content."""
    html = (SHELLS / name).read_bytes().decode("utf-8")
    eol = "\r\n" if "\r\n" in html else "\n"
    html = html.replace("__TEMPLATE_NAME__", "My Raid_1")
    html = html.replace("<!-- SPORE_STUDIO:dom-begin -->", '<!-- SPORE_STUDIO:dom-begin --><p id="a"></p>')
    begin = html.index("// SPORE_STUDIO:user-begin")
    return html[:begin] + "// SPORE_STUDIO:user-begin" + eol + USER_JS.replace("\n", eol) + eol + html[
        html.index("// SPORE_STUDIO:user-end"):]


def _parts(html: str):
    html = html.replace("\r\n", "\n")
    shell = su._find_shell(html)
    assert shell is not None
    return [html[a:b] for a, b in shell]


@pytest.mark.parametrize("name", sorted(p.name for p in SHELLS.glob("*.html")))
def test_an_old_shell_becomes_todays(name):
    system = name.split("_")[0]
    old = _old_overlay(name)
    new = su.upgrade_shell(old, system)
    today = _boilerplate(system).replace("__TEMPLATE_NAME__", "My Raid_1")
    assert _parts(new) == _parts(today), "exactly the shell a new overlay gets"
    assert USER_JS in new.replace("\r\n", "\n") and '<p id="a"></p>' in new
    assert su._HEADER_RE.search(new).group(0).replace("\r\n", "\n") == su._HEADER_RE.search(today).group(0).replace("\r\n", "\n")
    assert "border-radius: inherit;" in new
    assert ("\r\n" in new) == ("\r\n" in old) and new.count("\n") - new.count("\r\n") == (0 if "\r\n" in old else new.count("\n"))
    assert su.upgrade_shell(new, system) == new, "nothing left to do"


@pytest.mark.parametrize("system", SYSTEMS)
def test_todays_boilerplate_is_left_alone(system):
    html = _boilerplate(system)
    assert su.upgrade_shell(html, system) == html


def test_helpers_changed_by_hand_and_additions_stay():
    old = _old_overlay("queue_v1.14.0.html").replace("\r\n", "\n")
    mine = "function sporeSetText(id, value) { shout(id, value); } // mine"
    start = old.index("function sporeSetText(")
    old = old[:start] + mine + old[old.index("\n        }\n", start) + len("\n        }"):]
    extra = "        /* my clock */\n        var myClock = setInterval(function () { tock('}'); }, 1000)\n"
    old = old.replace("        function sporeProcessNext()", extra + "        function sporeProcessNext()")
    new = su.upgrade_shell(old, "queue")
    assert mine.split(" //")[0] in new and "el.textContent = (value == null" not in new
    assert new.count("function sporeSetText(") == 1
    assert "/* my clock */" in new and new.count("var myClock = setInterval(") == 1
    assert "function sporeRunAlert(" in new and "media.loop" in new, "everything else is today's"
    assert su.upgrade_shell(new, "queue") == new
    node_ok(new)


def node_ok(html: str) -> None:
    """Both shell parts are still readable scripts."""
    for part in _parts(html):
        assert su.split_statements(part)


@pytest.mark.parametrize("broken", [
    "function (", "var a = 'x\n", "}", "/* open", "foo(", "`open",
])
def test_a_shell_that_cannot_be_read_is_left_alone(broken):
    old = _old_overlay("queue_v1.14.0.html").replace("function sporeSetText(", broken + "\nfunction sporeSetText(")
    assert su.upgrade_shell(old, "queue") == old


def test_other_pages_are_left_alone(monkeypatch):
    assert su.upgrade_shell("no markers", "queue") == "no markers"
    old = _old_overlay("instant_v1.9.0.html")
    assert su.upgrade_shell(old, None) == old
    nameless = old.replace("data-mycelian-template", "data-x")
    assert su.upgrade_shell(nameless, "instant") == nameless
    monkeypatch.setattr(su, "current_boilerplate", lambda system: (_ for _ in ()).throw(OSError()))
    assert su.upgrade_shell(old, "instant") == old


def test_changed_base_styles_stay():
    old = _old_overlay("queue_v1.14.0.html")
    mine = old.replace("font-family: Arial, sans-serif;", "font-family: Papyrus;", 1)
    assert "font-family: Papyrus;" in su.upgrade_shell(mine, "queue")
    assert "font-family: Papyrus;" not in su.upgrade_shell(old, "queue")


def test_statements_are_split_and_named():
    js = """
        // first
        var a = { x: '}' }, re = /[}/]"/;
        async function go() { return `}${1}`; }
        socket.on('next_alert', function () { if (a) { b(); } else { c(); } });
        try { x(); } catch (e) { y(); }
        client = make()
        foo.bar = 1;;
    """
    rows = su.split_statements(js)
    assert [r.key for r in rows[:3]] == ["a", "go", "on:next_alert"]
    assert rows[4].key == "=client" and len(rows) == 6
    assert "// first" in rows[0].text
    same = su.split_statements("var a={x:'}'},re=/[}/]\"/;")[0]
    assert same.mark == rows[0].mark, "spacing and comments don't matter"
    one, two = (su.split_statements(f"console.log('[{n}] hi'); if (name === '{n}') {{ r(); }}") for n in ("a", "B 2"))
    assert [s.mark for s in one] == [s.mark for s in two], "the overlay's own name doesn't matter"


def test_a_save_upgrades_the_shell():
    model = {"template_name": "My Raid_1", "alert_system": "queue", "elements": []}
    html, _config = tc.compile_model(model, existing_html=_old_overlay("queue_v1.12.9.html"))
    assert "function sporeRunAlert(" in html and "sporeHideShownNow" in html and "media.loop" in html
    assert "hi(m);" in html, "Advanced JS is kept"


if __name__ == "__main__":
    marks = set(su.KNOWN).union(*(_marks(_boilerplate(s)) for s in SYSTEMS))
    if "--history" in sys.argv:
        for system in SYSTEMS:
            path = f"templates/_boilerplates/{system}_alert.html"
            commits = subprocess.run(["git", "log", "--format=%H", "--", path], cwd=ROOT, check=True,
                                     capture_output=True, text=True).stdout.split()
            for commit in commits:
                old = subprocess.run(["git", "show", f"{commit}:{path}"], cwd=ROOT, check=True,
                                     capture_output=True).stdout.decode("utf-8")
                marks |= _marks(old)
    rows = sorted(marks)
    body = "\n".join(" ".join(rows[i:i + 9]) for i in range(0, len(rows), 9))
    source = MODULE.read_bytes().decode("utf-8")
    source = re.sub(r'KNOWN = frozenset\("""\n.*?"""', lambda _m: f'KNOWN = frozenset("""\n{body}\n"""', source, flags=re.DOTALL)
    MODULE.write_bytes(source.encode("utf-8"))
    print(f"{len(rows)} fingerprints")
