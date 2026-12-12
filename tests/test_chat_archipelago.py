"""Chat overlay: Archipelago room messages as event lines (Source Settings -> Archipelago Messages).

Runs the overlay's own Archipelago code in node with a tiny fake DOM: filters, the item / own
item / hint formats, colors, the line look, and that nothing shows until the setting is on.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest
from jinja2 import Environment

ROOT = Path(__file__).resolve().parents[1]
CHAT_HTML = ROOT / "templates" / "chat.html"
CHAT_JSON = ROOT / "templates" / "template_configs" / "chat.json"

needs_node = pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")


def _block() -> str:
    src = CHAT_HTML.read_text(encoding="utf-8")
    start = src.index("        var apChat = null;")
    end = src.index("        socket.on('archipelago_message'")
    return src[start:end]


def _config_values() -> dict:
    cfg = json.loads(CHAT_JSON.read_text(encoding="utf-8"))
    return {e["id"]: e.get("value") for e in cfg["elements"] if isinstance(e, dict) and e.get("id")}


HARNESS = r"""
function node(tag) {
  return { tag: tag, className: '', id: '', style: {}, textContent: '', childNodes: [],
           appendChild: function (c) { this.childNodes.push(c); return c; } };
}
var styles = {};
var document = {
  head: { appendChild: function (el) { styles[el.id] = el; } },
  createElement: node,
  getElementById: function (id) { return styles[id] || null; }
};
var appended = [];
function appendChatMessageElement(el) { appended.push(el); }
%BLOCK%
var base = %CONFIG%;
function lines() {
  return appended.map(function (li) {
    return { cls: li.className, spans: li.childNodes[0].childNodes.map(function (s) {
      return [s.className, s.textContent, s.style.color || '', s.style.fontWeight || ''];
    }) };
  });
}
var results = {};
var cases = %CASES%;
cases.forEach(function (c) {
  appended = [];
  var cfg = Object.assign({}, base, c.config || {});
  if (c.noConfig) { apChat = null; } else { applyArchipelagoChatConfig(cfg); }
  (c.messages || []).forEach(addArchipelagoMessage);
  results[c.name] = { lines: lines(), css: styles['mycelian-chat-archipelago']
    ? styles['mycelian-chat-archipelago'].textContent : null };
});
process.stdout.write(JSON.stringify(results));
"""

SEND = {"id": 1, "type": "ItemSend", "category": "item", "text": "Mossling sent Glowberry Tonic to Brightcap (Mossy Hollow Chest)",
        "sender": "Mossling", "receiver": "Brightcap", "item": "Glowberry Tonic", "item_class": "filler",
        "item_flags": 0, "location": "Mossy Hollow Chest", "sender_self": True, "receiver_self": False,
        "self_find": False, "involves_self": True, "segments": []}
OWN = dict(SEND, category="self_item", sender="Inkcap", receiver="Inkcap", item="Lantern Shard",
           item_class="progression", item_flags=1, location="", sender_self=False, self_find=True,
           involves_self=False)
HINT = dict(SEND, type="Hint", category="hint", item="Sunstone Key", item_class="progression", item_flags=1,
            location="Old Mill Cellar", sender="Brightcap", receiver="Mossling", sender_self=False,
            receiver_self=True, found=False)
TRAP = dict(SEND, item="Sleepy Spore Trap", item_class="trap", item_flags=4, involves_self=False, sender_self=False)
CHAT = {"id": 5, "type": "Chat", "category": "chat", "text": "Inkcap: hi", "sender": "Inkcap",
        "segments": [{"text": "Inkcap: hi", "kind": "text"}]}
GOAL = {"id": 6, "type": "Goal", "category": "goal", "text": "Inkcap has completed their goal.",
        "segments": [{"text": "Inkcap", "kind": "player", "self": False},
                     {"text": " has completed their goal.", "kind": "text", "color": "bold;green"}]}

ON = {"ArchipelagoEnable": True}


def _run(cases: list) -> dict:
    script = (HARNESS.replace("%BLOCK%", _block())
              .replace("%CONFIG%", json.dumps(_config_values()))
              .replace("%CASES%", json.dumps(cases)))
    proc = subprocess.run(["node", "-e", script], capture_output=True, text=True, timeout=30)
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout)


def _texts(line: dict) -> str:
    return "".join(s[1] for s in line["spans"])


def test_settings_section_is_off_by_default_and_matches_the_overlay_defaults():
    cfg = json.loads(CHAT_JSON.read_text(encoding="utf-8"))
    els = cfg["elements"]
    labels = [e.get("label") for e in els if e.get("type") == "separator"]
    at = labels.index("Archipelago Messages")
    assert labels[at - 1] == "Platform Sources"
    assert labels[at + 1:at + 4] == ["Archipelago Message Format", "Archipelago Message Colors", "Archipelago Message Look"]
    values = _config_values()
    assert values["ArchipelagoEnable"] is False
    src = _block()
    keys = [k for k in values if k.startswith("Archipelago")]
    assert len(keys) == 32
    for key in keys:
        m = re.search(r"\b%s: ('(?:[^'\\]|\\.)*'|\"[^\"]*\"|true|false|-?[\d.]+)" % key, src)
        assert m, f"{key} missing from AP_CHAT_DEFAULTS"
        literal = m.group(1)
        js = literal[1:-1] if literal[0] in "'\"" else json.loads(literal)
        assert js == values[key], key
    assert any(m.get("event") == "archipelago_message" for m in cfg["preview_mocks"])


def test_chat_json_keeps_crlf_and_the_template_still_parses():
    raw = CHAT_JSON.read_bytes()
    assert raw.count(b"\r\n") == raw.count(b"\n")
    html = CHAT_HTML.read_bytes()
    assert html.count(b"\r\n") == html.count(b"\n")
    Environment().parse(CHAT_HTML.read_text(encoding="utf-8"))


@needs_node
def test_nothing_shows_until_turned_on_or_before_the_config_loads():
    out = _run([
        {"name": "off", "messages": [SEND]},
        {"name": "unloaded", "noConfig": True, "messages": [SEND]},
    ])
    assert out["off"]["lines"] == [] and out["unloaded"]["lines"] == []


@needs_node
def test_item_lines_use_the_formats_and_text_client_colors():
    out = _run([{"name": "on", "config": ON, "messages": [SEND, OWN, HINT]}])
    send, own, hint = out["on"]["lines"]
    assert send["cls"] == "chat-message event-message archipelago-message ap-cat-item"
    assert send["spans"] == [
        ["ap-player is-self", "Mossling", "", ""], ["ap-text", " sent ", "", ""],
        ["ap-item is-filler", "Glowberry Tonic", "", ""], ["ap-text", " to ", "", ""],
        ["ap-player", "Brightcap", "", ""], ["ap-text", " (", "", ""],
        ["ap-location", "Mossy Hollow Chest", "", ""], ["ap-text", ")", "", ""],
    ]
    assert _texts(own) == "Inkcap found their Lantern Shard"  # no location: the brackets go too
    assert own["cls"].endswith("ap-cat-self_item")
    assert _texts(hint) == "[Hint] Mossling's Sunstone Key is at Old Mill Cellar in Brightcap's world (not found)"
    assert ["ap-status is-not_found", "not found", "", ""] in hint["spans"]
    css = out["on"]["css"]
    assert ".archipelago-message .ap-player.is-self { color: #ee00ee; }" in css
    assert ".archipelago-message .ap-item.is-progression { color: #af99ef; }" in css
    assert "archipelago-message { background-color" not in css  # looks like the other event lines


@needs_node
def test_custom_formats_prefix_and_own_look():
    out = _run([{"name": "custom", "config": dict(
        ON, ArchipelagoItemFormat="{receiver} got {item} from {sender}", ArchipelagoPrefix="[AP] ",
        ArchipelagoCustomStyle=True, ArchipelagoBG="#112233", ArchipelagoFontStyle="italic",
        ArchipelagoProgressionBold=True, ArchipelagoUseColors=False), "messages": [SEND, dict(SEND, item_class="progression")]}])
    first = out["custom"]["lines"][0]
    assert _texts(first) == "[AP] Brightcap got Glowberry Tonic from Mossling"
    css = out["custom"]["css"]
    assert ".chat-message.event-message.archipelago-message { background-color: #112233;" in css
    assert "font-style: italic;" in css and "font-weight: bold" in css
    assert ".ap-player { color" not in css


@needs_node
def test_empty_format_falls_back_to_the_default_wording():
    out = _run([{"name": "blank", "config": dict(ON, ArchipelagoItemFormat=""), "messages": [SEND]}])
    assert _texts(out["blank"]["lines"][0]) == "Mossling sent Glowberry Tonic to Brightcap (Mossy Hollow Chest)"


@needs_node
def test_filters():
    msgs = [SEND, OWN, HINT, TRAP, CHAT, GOAL]
    out = _run([
        {"name": "defaults", "config": ON, "messages": msgs},
        {"name": "mine", "config": dict(ON, ArchipelagoOnlyMine=True), "messages": msgs},
        {"name": "prog", "config": dict(ON, ArchipelagoMinItemClass="progression"), "messages": msgs},
        {"name": "notraps", "config": dict(ON, ArchipelagoHideTraps=True), "messages": msgs},
        {"name": "chat", "config": dict(ON, ArchipelagoShowChat=True, ArchipelagoShowItems=False), "messages": msgs},
    ])

    def cats(name):
        return [line["cls"].rsplit("ap-cat-", 1)[1] for line in out[name]["lines"]]

    assert cats("defaults") == ["item", "self_item", "hint", "item", "goal"]  # chat is off by default
    assert cats("mine") == ["item", "hint", "goal"]
    assert cats("prog") == ["self_item", "hint", "goal"]
    assert cats("notraps") == ["item", "self_item", "hint", "goal"]
    assert cats("chat") == ["self_item", "hint", "chat", "goal"]


@needs_node
def test_server_words_keep_their_color_codes_only_when_coloring_is_on():
    out = _run([
        {"name": "colors", "config": ON, "messages": [GOAL]},
        {"name": "plain", "config": dict(ON, ArchipelagoUseColors=False), "messages": [GOAL]},
    ])
    assert out["colors"]["lines"][0]["spans"][1] == ["ap-text", " has completed their goal.", "green", "bold"]
    assert out["plain"]["lines"][0]["spans"][1] == ["ap-text", " has completed their goal.", "", "bold"]
