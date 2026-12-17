// Copyright (c) 2024-2026 Mycelian
// SPDX-License-Identifier: MIT
//
// Hype Cup in the Spore Studio editor (hype_cup_editor.js and its hooks in editor.js): settings in
// groups that open and close, fields that depend on others, the cup picker, tables, All on / All off.

import test from "node:test";
import assert from "node:assert/strict";
import { fire, plain } from "./helpers/env.mjs";
import { bootEditor, blankModel, buttonByText, setValue } from "./helpers/editor_env.mjs";

async function cup() {
    const s = await bootEditor({ models: { zz_hc: blankModel("zz_hc") }, template: "zz_hc" });
    const el = await s.add("hype_cup");
    const host = () => s.$("#ss-properties-host");
    return { s, el, HC: s.win.SporeHypeCup, host,
        prop: (key) => host().querySelector('[data-prop="' + key + '"]'),
        group: (name) => host().querySelectorAll(".ss-prop-group").find((g) => g.dataset.group === name) };
}

test("starts with the default settings, one rule and sample marbles on a see-through block", async () => {
    const { s, el, HC } = await cup();
    for (const [key, value] of Object.entries(HC.DEFAULTS)) { assert.deepEqual(el.props[key], value, key); }
    assert.equal(el.props.background_color, undefined);
    assert.ok(Math.abs(el.size.w / el.size.h - 480 / 630) < 0.01, "cup shaped, fitted to a small page");
    assert.equal(el.data_feed.length, 1);
    const node = s.$('.ss-element[data-spore-id="' + el.id + '"]');
    assert.ok(node.querySelector("canvas"), "drawn by the same script as the overlay");
});

test("the cup and its marbles follow a resize while the handle is still held", async () => {
    const { s, el } = await cup();
    s.select(el.id);
    const node = () => s.$('.ss-element[data-spore-id="' + el.id + '"]');
    const host = () => node().children.find((c) => c.classList.contains("ss-hc-host"));
    const width = () => host().querySelector("canvas").width;
    const w0 = el.size.w, before = width(), drawn = host().__sporeHcPreview;
    const handle = node().querySelector('[data-handle="se"]');
    fire(s.win, handle, "mousedown", { button: 0, clientX: 100, clientY: 100 });
    fire(s.win, s.doc, "mousemove", { clientX: 160, clientY: 180, buttons: 1 });
    fire(s.win, s.doc, "mousemove", { clientX: 200, clientY: 230, buttons: 1 });
    s.clock.tick(20);
    assert.ok(el.size.w > w0, "resized");
    assert.ok(width() > before, "the cup is drawn at the new size before the handle is let go");
    assert.ok(drawn.dead, "the cup drawn before is let go");
    assert.ok(node().querySelector('[data-handle="se"]'), "the handles stay");
    fire(s.win, s.doc, "mouseup", { clientX: 200, clientY: 230 });
    assert.ok(host().querySelector("canvas"));
});

test("every setting has one field, and every group name is used once", async () => {
    const { s, HC } = await cup();
    const E = s.win.SporeHypeCupEditor;
    assert.deepEqual(plain(E.SCHEMA.map((e) => e.key)).sort(), Object.keys(HC.DEFAULTS).sort());
    const names = plain(E.SETTINGS.concat(E.GROUPS).map((g) => g[0]));
    assert.equal(new Set(names).size, names.length);
});

test("groups open and close, stay open when the panel redraws, and say when they are off", async () => {
    const t = await cup();
    const bits = t.group("Bits");
    assert.equal(bits.tagName, "DETAILS");
    assert.equal(bits.open, false);
    bits.open = true;
    bits.dispatchEvent(new t.s.win.Event("toggle"));
    buttonByText(t.group("What drops marbles"), "All off").click();
    assert.ok(t.HC.EVENTS.every((e) => t.el.props["hc_" + e + "_on"] === false));
    assert.equal(t.el.props.hc_from_twitch, true, "services keep their own switches");
    assert.equal(t.group("Bits").open, true);
    assert.ok(t.group("Bits").querySelector(".ss-prop-group__off"));
    buttonByText(t.group("What drops marbles"), "All on").click();
    assert.ok(t.HC.EVENTS.every((e) => t.el.props["hc_" + e + "_on"] === true));
    assert.equal(t.group("Bits").querySelector(".ss-prop-group__off"), null);
});

test("fields only show while they matter", async () => {
    const t = await cup();
    assert.ok(t.prop("hc_bits_max_at") && !t.prop("hc_bits_per"));
    setValue(t.s.win, t.prop("hc_bits_mode").querySelector("select"), "many", ["change"]);
    assert.ok(!t.prop("hc_bits_max_at") && t.prop("hc_bits_per"));
    assert.ok(t.prop("hc_tip_break") && !t.prop("hc_custom_back"));
    t.prop("hc_cup").querySelectorAll(".ss-hc-cup").find((b) => /My own/.test(b.textContent)).click();
    assert.equal(t.el.props.hc_cup, "custom");
    assert.ok(t.prop("hc_custom_back") && !t.prop("hc_tint"));
});

test("name popup settings: their own group, a text per event, and a sample on the canvas that follows them", async () => {
    const t = await cup();
    const E = t.s.win.SporeHypeCupEditor;
    const names = plain(E.GROUPS.map((g) => g[0]));
    assert.ok(names.includes("Name popup") && names.includes("Counters"));
    for (const e of t.HC.EVENTS) { assert.ok(E.SCHEMA.some((r) => r.key === "hc_" + e + "_text"), e); }
    const sample = () => t.s.$('.ss-element[data-spore-id="' + t.el.id + '"] .spore-hc-popups');
    assert.match(sample().textContent, /Mossling \+100 bits/);
    const before = parseFloat(sample().style.fontSize);
    assert.ok(before > 0);
    t.el.props.hc_popup_size = 21;
    t.el.props.hc_popup_text = "{username} says {message}";
    t.s.E.renderStage();
    assert.ok(Math.abs(parseFloat(sample().style.fontSize) / before - 0.5) < 0.01, "half the size");
    assert.equal(sample().textContent, "Mossling says Let's go!");
    t.el.props.hc_popup = false;
    t.s.E.renderStage();
    assert.equal(sample().children.length, 0);
});

test("a table edits its text: change a box, add and remove rows", async () => {
    const t = await cup();
    const rows = () => t.HC.parseRows(t.el.props.hc_tip_tiers);
    const table = () => t.prop("hc_tip_tiers");
    const before = rows().length;
    setValue(t.s.win, table().querySelectorAll("input[type=number]")[0], "3", ["change"]);
    assert.equal(rows()[0][0], "3");
    buttonByText(table(), "+ Add a row").click();
    setValue(t.s.win, table().querySelectorAll(".ss-hc-table__row")[before].querySelector("input"), "500", ["change"]);
    assert.equal(rows().length, before + 1);
    table().querySelectorAll(".ss-hc-table__remove")[0].click();
    assert.equal(rows().length, before);
    assert.equal(rows()[before - 1][0], "500");
    assert.equal(t.prop("hc_sub_tiers").querySelectorAll(".ss-hc-table__remove").length, 0, "sub tiers are fixed rows");
});

test("preview buttons that name a group get a row of their own", async () => {
    const { s } = await cup();
    s.E.state.model.preview_mocks = [{ event: "instant_alert", label: "Follow", alert_type: "follow" },
        { event: "instant_alert", label: "$5", group: "Amounts", data: { type: "donation", donation_amount: 5 } },
        { event: "hype_cup_preview", label: "Shake", group: "Cup", data: { action: "shake" } }];
    s.E.renderPreviewMockToolbar();
    assert.match(s.$("#ss-preview-mocks").textContent, /Alerts:.*Follow.*Amounts:.*\$5.*Cup:.*Shake/s);
});
