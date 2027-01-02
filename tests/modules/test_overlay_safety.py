# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""modules/overlay_safety.py: what overlay pages may save, and the repair of old chat overlays."""

import ast
import json
import re
from pathlib import Path

import pytest

from modules.overlay_safety import APP_DATA_ROOTS, overlay_may_save, repair_typed_tags

ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize("path", [
    "connectors", "/connectors", "//connectors/abc", "Connectors/GlobalVariables", "CONNECTORS/x", "\\connectors",
    " connectors /x", "BotData/Commands", "TwitchData", "AppSettings", "App/PhoneRemote", "Alerts/Settings/rules",
    "connectors/counters/x", "", "/", " ", None, 5, ["connectors"],
])
def test_app_data_is_off_limits(path):
    assert not overlay_may_save(path)


@pytest.mark.parametrize("path", [
    "BitBoss/state", "RaidGame", "bitcounter/counters", "archipelago/counters", "spotify/counters",
    "my overlay/counters", "/goal/counters", "a/b", "connectors game/state",
])
def test_overlays_keep_their_own_data(path):
    assert overlay_may_save(path)


def _saved_roots():
    """First part of every path constant and literal the app saves to or loads from."""
    calls = {"set_data", "update_data", "delete_data", "get_data", "get_data_checked"}
    found = {}
    for file in (ROOT / "modules").rglob("*.py"):
        tree = ast.parse(file.read_text(encoding="utf-8"))
        names = {}
        for node in tree.body:
            if isinstance(node, ast.Assign) and isinstance(node.value, ast.Constant) and isinstance(node.value.value, str):
                names.update({t.id: node.value.value for t in node.targets if isinstance(t, ast.Name)})
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call) or not node.args:
                continue
            name = node.func.attr if isinstance(node.func, ast.Attribute) else getattr(node.func, "id", "")
            if name not in calls:
                continue
            arg = node.args[0]
            if isinstance(arg, ast.JoinedStr) and arg.values:
                arg = arg.values[0].value if isinstance(arg.values[0], ast.FormattedValue) else arg.values[0]
            text = arg.value if isinstance(arg, ast.Constant) else names.get(getattr(arg, "id", ""))
            if isinstance(text, str) and text.strip("/"):
                found.setdefault(text.strip("/").split("/")[0], file.name)
    return found


def test_every_path_the_app_saves_is_listed():
    from modules.dataobjects import StateManager

    roots = _saved_roots()
    assert "connectors" in roots and "Connectors" in roots  # the scan works
    missing = {r: f for r, f in roots.items() if r.casefold() not in APP_DATA_ROOTS}
    missing.update({r: "dataobjects.py" for r in StateManager()._paths.values() if r.casefold() not in APP_DATA_ROOTS})
    assert not missing, "add these to APP_DATA_ROOTS in modules/overlay_safety.py"


def test_shipped_overlays_can_save_their_state():
    """Every path a shipped overlay writes stays allowed."""
    for file in (ROOT / "templates").glob("*.html"):
        for path in re.findall(r"""emit\('set_data', \{\s*path: '([^']+)'""", file.read_text(encoding="utf-8")):
            assert overlay_may_save(path), (file.name, path)


OLD_CHAT = """
if (part.startsWith('<img') && part.includes('emote-img')) {
if (part.startsWith('<img') && part.indexOf('emote-img') !== -1) {
if (previousWord.startsWith('<img') && previousWord.includes('emote-img')) {
if (prevPart.startsWith('<img') && prevPart.includes('emote-img')) {
"""


def test_old_copies_of_the_chat_overlay_are_repaired():
    fixed = repair_typed_tags(OLD_CHAT).strip().splitlines()
    assert "!/on[a-z]+" in fixed[0] and "!/on[a-z]+" in fixed[1]
    assert fixed[2] == "if (false) {"
    assert fixed[3] == OLD_CHAT.strip().splitlines()[3]


def test_other_pages_are_left_alone():
    for name in ("chat", "alerts", "counter"):
        html = (ROOT / "templates" / f"{name}.html").read_text(encoding="utf-8")
        assert repair_typed_tags(html) == html


def test_the_repair_tells_our_pictures_from_typed_tags():
    """The condition it adds, run as JavaScript."""
    import shutil
    import subprocess

    if not shutil.which("node"):
        pytest.skip("node is not installed")
    condition = repair_typed_tags(OLD_CHAT).strip().splitlines()[0][len("if ("):-len(") {")]
    parts = {
        '<img src="https://static-cdn.jtvnw.net/emoticons/v2/25/default/light/1.0" class="emote-img" '
        'data-emote-fallback="Kappa" alt="" onerror="handleEmoteImageError(this)">': True,
        '<img src="https://x/1.0" class="emote-img" alt="emote" onerror="this.style.display=\'none\';">': True,
        "<img src=x onerror=PWNED(1) class=emote-img>": False,
        "<img src=x ONERROR\n=PWNED(1) class=emote-img>": False,
        '<img/src=x/onload=PWNED(1) class=emote-img onerror="handleEmoteImageError(this)">': False,
    }
    script = f"console.log(JSON.stringify({json.dumps(list(parts))}.map((part) => Boolean({condition}))))"
    out = subprocess.run(["node", "-e", script], capture_output=True, text=True, timeout=30, check=True)
    assert json.loads(out.stdout) == list(parts.values())
