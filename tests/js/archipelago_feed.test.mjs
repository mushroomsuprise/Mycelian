// Copyright (c) 2024-2026 Mycelian
// SPDX-License-Identifier: MIT
//
// Spore Studio Archipelago feed (assets/default_assets/spore_studio/archipelago_feed.js): options
// from props/attributes, message filters, line formats, rows (order, max lines, stripes, lifetime,
// animations), CSS variables, and the editor's canvas preview and Look picker.

import test from "node:test";
import assert from "node:assert/strict";
import { makeWindow, loadScript, plain, readSource } from "./helpers/env.mjs";
import { bootEditor, blankModel, field, setValue } from "./helpers/editor_env.mjs";

const SRC = "assets/default_assets/spore_studio/archipelago_feed.js";

function load() {
    const win = makeWindow();
    loadScript(win, SRC, { expose: false });
    return { win, A: win.SporeArchipelagoFeed, doc: win.document };
}

const { A, win: W } = load();
const cfgOf = (props = {}) => A.config((k) => props[k]);
const DEFAULT = cfgOf();

function feedEl(doc = W.document) {
    const el = doc.createElement("div");
    el.className = "spore-archipelago_feed";
    doc.body.appendChild(el);
    return el;
}

const SEND = { id: 1, type: "ItemSend", category: "item", sender: "Mossling", receiver: "Brightcap", item: "Glowberry Tonic",
    item_class: "filler", item_flags: 0, location: "Mossy Hollow Chest", sender_self: true, receiver_self: false,
    involves_self: true, text: "Mossling sent Glowberry Tonic to Brightcap (Mossy Hollow Chest)" };
const OWN = { id: 2, type: "ItemSend", category: "self_item", sender: "Inkcap", receiver: "Inkcap", item: "Lantern Shard",
    item_class: "progression", item_flags: 1, location: "Tidepool Cave Ledge", self_find: true, involves_self: false };
const TRAP = Object.assign({}, SEND, { id: 3, item: "Sleepy Spore Trap", item_class: "trap", item_flags: 4 });
const PROG_TRAP = Object.assign({}, SEND, { id: 4, item: "Weird", item_class: "progression", item_flags: 5 });
const CHAT = { id: 5, type: "Chat", category: "chat", segments: [{ text: "Mossling: hi", kind: "text" }] };

const lines = (el) => el.querySelectorAll(".spore-ap-row").map((r) => r.textContent);

/* ------------------------------------------------------------------ loading and options */

test("loading publishes the API and adds the stylesheet once", () => {
    const { win, A: api } = load();
    assert.equal(typeof api.push, "function");
    assert.equal(win.document.querySelectorAll("#spore-archipelago-feed-css").length, 1);
    api.ensureStyles(win.document);
    assert.equal(win.document.querySelectorAll("#spore-archipelago-feed-css").length, 1);
    loadScript(win, SRC, { expose: false }); // a second copy keeps the first
    assert.equal(win.SporeArchipelagoFeed, api);
});

test("attrName maps props to data-spore-ap-* attributes", () => {
    assert.equal(A.attrName("ap_show_items"), "data-spore-ap-show-items");
    assert.equal(A.attrName("ap_line_lifetime_s"), "data-spore-ap-line-lifetime-s");
});

test("config: defaults look like the Text Client", () => {
    assert.deepEqual(plain(DEFAULT.show), { item: true, self_item: true, hint: true, goal: true, countdown: true,
        chat: false, join: false, server: false, cheat: false });
    assert.equal(DEFAULT.newest, "bottom");
    assert.equal(DEFAULT.maxLines, 10);
    assert.equal(DEFAULT.format, "client");
    assert.equal(DEFAULT.colors.self, "#ee00ee");
    assert.equal(DEFAULT.colors.progression, "#af99ef");
    assert.equal(DEFAULT.separator, true);
});

test("config: attribute strings, clamps and unknown values fall back", () => {
    const cfg = cfgOf({ ap_show_chat: "true", ap_show_items: "false", ap_max_lines: "999", ap_newest: "TOP",
        ap_min_class: "bogus", ap_animation: "spin", ap_row_padding: "-3", ap_self_color: "", ap_line_lifetime_s: "x" });
    assert.equal(cfg.show.chat, true);
    assert.equal(cfg.show.item, false);
    assert.equal(cfg.maxLines, 200);
    assert.equal(cfg.newest, "top");
    assert.equal(cfg.minClass, "all");
    assert.equal(cfg.animation, "slide");
    assert.equal(cfg.rowPadding, 0);
    assert.equal(cfg.colors.self, "#ee00ee");
    assert.equal(cfg.lifetime, 0);
});

test("DEFAULTS match the editor's and the overlay compiler's", () => {
    const py = readSource("modules/spore_studio/template_codegen.py");
    const table = py.slice(py.indexOf("_AP_FIELDS: Tuple"), py.indexOf("_AP_EDITOR_ONLY"));
    const rows = [...table.matchAll(/\("(ap_[a-z_]+)", "(\w+)", ([^,)]+)/g)];
    assert.equal(rows.length, Object.keys(A.DEFAULTS).length);
    for (const [, key, , raw] of rows) {
        const value = raw === "True" ? true : raw === "False" ? false : JSON.parse(raw);
        assert.deepEqual(A.DEFAULTS[key], value, key);
    }
});

/* ------------------------------------------------------------------ filters */

test("passes: message toggles by category", () => {
    assert.ok(A.passes(SEND, DEFAULT));
    assert.ok(A.passes(OWN, DEFAULT));
    assert.ok(!A.passes(CHAT, DEFAULT));
    assert.ok(A.passes(CHAT, cfgOf({ ap_show_chat: true })));
    assert.ok(!A.passes(OWN, cfgOf({ ap_show_self_items: false })));
    assert.ok(!A.passes({ category: "weird" }, DEFAULT), "unknown categories count as server messages");
    assert.ok(A.passes({ category: "weird" }, cfgOf({ ap_show_server: true })));
    assert.ok(!A.passes(null, DEFAULT));
});

test("passes: only mine, item class and traps", () => {
    const mine = cfgOf({ ap_only_mine: true });
    assert.ok(A.passes(SEND, mine) && !A.passes(OWN, mine));
    const useful = cfgOf({ ap_min_class: "useful" });
    assert.ok(!A.passes(SEND, useful) && A.passes(OWN, useful) && !A.passes(TRAP, useful));
    const prog = cfgOf({ ap_min_class: "progression" });
    assert.ok(A.passes(OWN, prog) && !A.passes(Object.assign({}, OWN, { item_class: "useful" }), prog));
    const noTraps = cfgOf({ ap_hide_traps: true });
    assert.ok(!A.passes(TRAP, noTraps) && !A.passes(PROG_TRAP, noTraps) && A.passes(SEND, noTraps));
});

/* ------------------------------------------------------------------ lines */

test("segmentsFor: the three item line formats, self finds and the location", () => {
    const text = (msg, props) => A.segmentsFor(msg, cfgOf(props)).map((s) => s.text).join("");
    assert.equal(text(SEND), "Mossling sent Glowberry Tonic to Brightcap (Mossy Hollow Chest)");
    assert.equal(text(OWN), "Inkcap found their Lantern Shard (Tidepool Cave Ledge)");
    assert.equal(text(SEND, { ap_line_format: "arrow" }), "Mossling \u2192 Glowberry Tonic \u2192 Brightcap  \u00b7 Mossy Hollow Chest");
    assert.equal(text(OWN, { ap_line_format: "arrow", ap_show_location: false }), "Inkcap \u2192 Lantern Shard");
    assert.equal(text(SEND, { ap_line_format: "receiver" }), "Brightcap got Glowberry Tonic from Mossling (Mossy Hollow Chest)");
    assert.equal(text(OWN, { ap_line_format: "receiver" }), "Inkcap found their Lantern Shard (Tidepool Cave Ledge)");
    assert.equal(text(SEND, { ap_show_location: false }), "Mossling sent Glowberry Tonic to Brightcap");
    assert.equal(text(CHAT), "Mossling: hi");
    assert.equal(text({ type: "Text", text: "plain" }), "plain");
});

test("rows: spans per part, safe text, hint statuses and colour parts", () => {
    const row = A.rowNode(W.document, SEND, DEFAULT);
    const spans = row.querySelectorAll("span");
    assert.equal(spans[0].className, "spore-ap-player is-self");
    assert.equal(spans[2].className, "spore-ap-item is-filler");
    assert.equal(spans[4].className, "spore-ap-player");
    assert.equal(spans[6].className, "spore-ap-location");
    assert.ok(row.classList.contains("ap-cat-item"));

    const evil = A.rowNode(W.document, { category: "chat", segments: [{ text: "<img src=x onerror=1>", kind: "text" }] }, DEFAULT);
    assert.equal(evil.querySelectorAll("img").length, 0);
    assert.equal(evil.textContent, "<img src=x onerror=1>");

    const hint = A.rowNode(W.document, A.SAMPLES[4], DEFAULT);
    assert.ok(hint.querySelector(".spore-ap-hint.is-priority"));
    assert.ok(hint.querySelector(".spore-ap-item.is-progression"));
    const colored = A.rowNode(W.document, { segments: [{ text: "x", kind: "text", color: "red;bold" },
        { text: "y", kind: "text", color: "url(evil)" }, { text: "z", kind: "entrance" }, { text: "", kind: "text" }] }, DEFAULT);
    const [x, y, z] = colored.querySelectorAll("span");
    assert.equal(x.style.color, "red");
    assert.equal(x.style.fontWeight, "bold");
    assert.equal(y.style.color, "");
    assert.equal(z.className, "spore-ap-entrance");
    assert.equal(colored.querySelectorAll("span").length, 3, "empty parts are skipped");
});

test("rows: the time prefix", () => {
    const row = A.rowNode(W.document, Object.assign({ ts: 1700000000 }, SEND), cfgOf({ ap_show_time: true }));
    assert.match(row.querySelector(".spore-ap-time").textContent, /^\d\d:\d\d$/);
    assert.equal(A.rowNode(W.document, SEND, DEFAULT).querySelector(".spore-ap-time"), null);
});

/* ------------------------------------------------------------------ the feed */

test("push: newest at the bottom, max lines, stripes and animation", () => {
    const el = feedEl();
    const cfg = cfgOf({ ap_max_lines: 2, ap_row_alt_background: "#111" });
    A.push(el, SEND, cfg);
    A.push(el, OWN, cfg);
    const third = A.push(el, Object.assign({}, SEND, { receiver: "Third" }), cfg);
    assert.ok(third.classList.contains("ap-in-slide"));
    W.__clock.tick(400); // the dropped row's fade-out
    assert.deepEqual(lines(el), ["Inkcap found their Lantern Shard (Tidepool Cave Ledge)",
        "Mossling sent Glowberry Tonic to Third (Mossy Hollow Chest)"]);
    const rows = el.querySelectorAll(".spore-ap-row");
    assert.ok(!rows[1].classList.contains("is-alt") && rows[0].classList.contains("is-alt"), "striped from the newest");
    assert.equal(A.push(el, CHAT, cfg), null, "filtered out");
});

test("push: newest at the top, quiet rows and no animation", () => {
    const el = feedEl();
    const cfg = cfgOf({ ap_newest: "top", ap_max_lines: 2, ap_animation: "none" });
    A.push(el, SEND, cfg);
    A.push(el, OWN, cfg);
    A.push(el, TRAP, cfg);
    assert.deepEqual(lines(el).map((t) => t.split(" ")[2]), ["Sleepy", "their"]);
    assert.ok(!el.querySelector(".ap-in-none"));
    const quiet = A.push(el, SEND, cfgOf({ ap_newest: "top" }), { quiet: true });
    assert.ok(!quiet.className.includes("ap-in-"));
});

test("push: lines leave after their lifetime; old backlog lines don't show", () => {
    const el = feedEl();
    const cfg = cfgOf({ ap_line_lifetime_s: 5 });
    A.push(el, SEND, cfg);
    W.__clock.tick(4000);
    assert.equal(lines(el).length, 1);
    W.__clock.tick(1500);
    assert.equal(el.querySelectorAll(".spore-ap-row:not(.ap-leaving)").length, 0);
    W.__clock.tick(400);
    assert.equal(lines(el).length, 0);
    const now = W.Date.now() / 1000;
    assert.equal(A.push(el, Object.assign({ ts: now - 60 }, SEND), cfg), null);
    assert.ok(A.push(el, Object.assign({ ts: now - 2 }, SEND), cfg));
});

test("fill replaces every line without animations", () => {
    const el = feedEl();
    A.push(el, CHAT, cfgOf({ ap_show_chat: true }));
    A.fill(el, [SEND, OWN, CHAT], DEFAULT);
    assert.equal(lines(el).length, 2);
    assert.ok(!el.querySelector('[class*="ap-in-"]'));
    A.fill(el, null, DEFAULT);
    assert.equal(lines(el).length, 0);
});

test("applyVars: colours, spacing and look classes", () => {
    const el = feedEl();
    A.applyVars(el, cfgOf({ ap_self_color: "#123456", ap_row_gap: 6, ap_separator: false, ap_wrap: false,
        ap_text_effect: "outline", ap_progression_bold: true, ap_newest: "top" }));
    assert.equal(el.style.getPropertyValue("--ap-self"), "#123456");
    assert.equal(el.style.getPropertyValue("--ap-row-gap"), "6px");
    assert.equal(el.style.getPropertyValue("--ap-row-bg"), "transparent");
    assert.ok(!el.classList.contains("ap-sep"));
    assert.ok(el.classList.contains("ap-nowrap") && el.classList.contains("ap-fx-outline") && el.classList.contains("ap-prog-bold"));
    assert.equal(el.getAttribute("data-spore-ap-newest"), "top");
    A.applyVars(el, DEFAULT);
    assert.ok(el.classList.contains("ap-sep") && !el.classList.contains("ap-fx-outline"));
});

test("presets only set known props", () => {
    for (const [name, preset] of Object.entries(A.PRESETS)) {
        assert.ok(preset.label, name);
        for (const key of Object.keys(preset.props)) {
            assert.ok(key in A.DEFAULTS || key === "background_color", name + ": " + key);
        }
    }
});

/* ------------------------------------------------------------------ the editor */

test("editor: defaults, sample preview and the Look picker", async () => {
    const s = await bootEditor({ models: { zz_ap: blankModel("zz_ap") }, template: "zz_ap" });
    const E = s.E;
    for (const [key, value] of Object.entries(A.DEFAULTS)) {
        assert.deepEqual(E.DEFAULT_PROPS.archipelago_feed[key], value, key);
    }
    const el = await s.add("archipelago_feed");
    assert.equal(el.data_feed.length, 1, "starts with the Show the room's messages rule");
    const node = s.$('.ss-element[data-spore-id="' + el.id + '"]');
    assert.ok(node.classList.contains("spore-archipelago_feed"));
    assert.equal(node.querySelectorAll(".spore-ap-row").length, 6);
    assert.match(node.textContent, /Mossling sent Glowberry Tonic to Brightcap/);

    const look = field(s.win.document, "Look");
    assert.ok(look, "Look picker");
    setValue(s.win, look, "cards", ["change"]);
    assert.equal(el.props.ap_preset, "cards");
    assert.equal(el.props.ap_row_radius, 14);
    assert.equal(el.props.ap_separator, false);

    el.props.ap_show_items = false;
    el.props.ap_show_self_items = false;
    el.props.ap_show_hints = false;
    el.props.ap_show_goals = false;
    const box = s.win.document.createElement("div");
    E.paintWidgetPreview(box, el);
    assert.match(box.textContent, /No sample lines match/);
});
