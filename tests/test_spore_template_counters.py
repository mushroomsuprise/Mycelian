# Copyright (c) 2024-2026 Mycelian
# SPDX-License-Identifier: MIT
"""The Spore "bitcounter" (shipped) and "subcounter" (not shipped) templates: v2 Data feeds on
instant_alert only, persisted counters with their own database paths, and compiled feed rows.

Runtime behaviour with real alert payloads is covered by tests/js/spore_template_counters.test.mjs.
"""

from __future__ import annotations

import importlib.util
import json
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from modules.spore_studio import data_feed_registry as dfr  # noqa: E402
from modules.spore_studio import feed_formula  # noqa: E402

# instant_alert "type" values Mycelian sends for bits: Twitch cheer / Power-up, Kick Kicks, and
# "bit" from previews and payloads that carry alert_type.
BIT_KINDS = {"bit", "cheer", "bits_use", "bits"}


def _sidecar(name):
    return json.loads((ROOT / f"templates/_spore/{name}.spore.json").read_text(encoding="utf-8"))


def _html(name):
    return (ROOT / f"templates/{name}.html").read_text(encoding="utf-8")


def _element(model, eid):
    (el,) = [e for e in model["elements"] if e.get("id") == eid]
    return el


def _compiled_feeds(name):
    match = re.search(r"^window\.__sporeFeeds = (\[.*\]);$", _html(name), re.M)
    assert match, name
    return json.loads(match.group(1))


def _compiled_counter_meta(name, counter_id):
    pattern = r'^window\.__sporeCounterMeta\["' + re.escape(counter_id) + r'"\] = Object\.assign\((\{.*?\}), \{"format"'
    match = re.search(pattern, _html(name), re.M)
    assert match, name
    return json.loads(match.group(1))


@pytest.mark.parametrize("name", ["bitcounter", "subcounter"])
def test_feeds_are_v2_clean_and_instant_only(name):
    model = _sidecar(name)
    assert dfr.feed_problems(model) == []
    for el in model["elements"]:
        assert "text_mode" not in el, el["id"]
        for feed in el.get("data_feed") or []:
            assert feed["v"] == 2 and "mapping" not in feed and "target" not in feed, el["id"]
            # Instant alerts only: listening to next_alert too would count each alert twice.
            assert feed["source"]["kind"] == "event" and feed["source"]["events"] == ["instant_alert"]
            assert [a["target"] for a in feed["actions"]] == ["counter_increment"]


@pytest.mark.parametrize("name", ["bitcounter", "subcounter"])
def test_compiled_html_carries_the_feed_rows(name):
    model = _sidecar(name)
    sidecar_rows = [
        (el["id"], feed["id"], feed["filters"]["alert_types"], feed["value"]["number"])
        for el in model["elements"] for feed in el.get("data_feed") or []
    ]
    compiled_rows = [(r["elementId"], r["id"], r["filters"]["alert_types"], r["value"]["number"])
                     for r in _compiled_feeds(name)]
    assert compiled_rows == sidecar_rows and compiled_rows
    html = _html(name)
    assert "window.__sporeFeedsCompiled = true;" in html
    assert "sporeCounterAdjust(__cid" not in html  # old per-rule listeners are gone
    # Source Settings saves still reload the overlay, outside the user block that advanced_js owns.
    reload_at = html.index("socket.on('template_config_updated'")
    assert reload_at < html.index("// SPORE_STUDIO:user-begin")
    assert f"if (name === '{name}') location.reload();" in html


def test_bitcounter_counts_bits_and_keeps_its_total():
    model = _sidecar("bitcounter")
    el = _element(model, "bit_counter")
    assert el["type"] == "counter" and el["start_hidden"] is True  # the number stays hidden
    counter = el["counter"]
    assert counter["rules"] == []
    assert counter["persist"] is True
    assert (counter["counter_id"], counter["database_path"], counter["database_key"]) == (
        "bit_count", "bitcounter/counters", "bit_count")
    (feed,) = el["data_feed"]
    assert set(feed["filters"]["alert_types"]) == BIT_KINDS
    formula = feed["value"]["number"]
    assert feed_formula.run_number(formula, {"type": "cheer", "amt_cheered": 500}) == 500  # Twitch
    assert feed_formula.run_number(formula, {"type": "bits", "amount": 250}) == 250  # Kick
    meta = _compiled_counter_meta("bitcounter", "bit_count")
    assert (meta["persist"], meta["database_path"], meta["database_key"]) == (True, "bitcounter/counters", "bit_count")
    assert 'data-spore-hidden="true"' in _html("bitcounter").split('id="bit_counter"', 1)[1].split(">", 1)[0]


def test_subcounter_counts_each_gifted_sub_once_and_keeps_the_cap():
    model = _sidecar("subcounter")
    el = _element(model, "counter1")
    assert el["type"] == "counter"
    counter = el["counter"]
    assert counter["rules"] == []
    assert counter["persist"] is True  # was false, so every reload reset the count
    assert (counter["min"], counter["max"]) == (0, 75)
    assert (counter["database_path"], counter["database_key"]) == ("subcounter/counters", "counter1")
    feeds = {tuple(f["filters"]["alert_types"]): f for f in el["data_feed"]}
    assert set(feeds) == {("giftsub",), ("sub",), ("resub",)}
    gift = feeds[("giftsub",)]
    assert gift["value"]["number"] == "{gift_qty}" and gift["actions"][0]["amount"] == "result"
    assert feed_formula.run_number(gift["value"]["number"], {"type": "giftsub", "gift_qty": 5}) == 5
    for kind in ("sub", "resub"):
        (action,) = feeds[(kind,)]["actions"]
        assert (action["amount"], action["fixed"]) == ("fixed", 1)
    bar = _element(model, "progress_bar3")
    assert bar["progress_source"] == {"counter_id": "counter1", "max": 75, "max_kind": "fixed"}
    meta = _compiled_counter_meta("subcounter", "counter1")
    assert (meta["persist"], meta["min"], meta["max"]) == (True, 0, 75)
    assert (meta["database_path"], meta["database_key"]) == ("subcounter/counters", "counter1")


def test_subcounter_stays_unshipped_and_bitcounter_ships():
    spec = importlib.util.spec_from_file_location("mycelian_payload_counters", ROOT / "packaging" / "payload.py")
    payload = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(payload)
    assert "subcounter" not in payload.TEMPLATE_STEMS and "subcounter" not in payload.SPORE_SIDECARS
    assert "bitcounter" in payload.TEMPLATE_STEMS and "bitcounter" in payload.SPORE_SIDECARS
