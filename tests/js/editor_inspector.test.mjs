// Copyright (c) 2024-2026 Mycelian
// SPDX-License-Identifier: MIT
//
// Spore Studio's Design and Motion tabs: settings that do nothing aren't offered, and what the
// fields say and do (editor.js).
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import { fire } from "./helpers/env.mjs";
import { bootEditor, blankModel, API } from "./helpers/editor_env.mjs";

const keys = (s, type) => s.win.SporeStudioEditor.propSchema(type).map((e) => e.key);
const boot = (opts = {}) => bootEditor(Object.assign({ template: "zz", models: { zz: blankModel("zz") } }, opts));

test("text settings the exporter calls inert are left out of the Design tab and the toolbar", async () => {
    const rules = Object.assign({}, API.style_rules, { inert_keys: { subathon_timer: ["font_weight"], nothing: ["x"] } });
    const s = await boot({ routes: [["/api/spore-studio/style-rules", rules]] });
    assert.ok(!keys(s, "subathon_timer").includes("font_weight"));
    assert.ok(keys(s, "subathon_timer").includes("font_style"));
    assert.ok(keys(s, "text").includes("font_weight"));
    await s.add("subathon_timer", 10, 10);
    s.win.SporeStudioFloatbar.update();
    assert.equal(s.$('#ss-floatbar button[aria-label="Bold"]'), null);
    assert.ok(s.$('#ss-floatbar button[aria-label="Italic"]'));
});

test("the Game panel switch and the Custom code box have a name for screen readers", async () => {
    const s = await boot();
    await s.add("game_panel", 10, 10);
    assert.ok(s.$('#ss-properties-host .ss-game-picker input[aria-label="Only games with goals"]'));
    assert.ok(s.$("#ss-advanced-js").getAttribute("aria-label"));
});

test("searching blocks keeps rows as tall as the cards, and badges take a text colour that reads on the accent", () => {
    const css = (f) => fs.readFileSync(new URL("../../assets/default_assets/spore_studio/" + f, import.meta.url), "utf8");
    const rule = /#ss-blocks-list\.is-searching \{([^}]*)\}/.exec(css("editor.css"))[1];
    assert.match(rule, /grid-auto-rows: max-content/);
    assert.match(/\.ss-hm-card__badge \{([^}]*)\}/.exec(css("studio_home.css"))[1], /color: var\(--ss-on-accent\)/);
});

/* ------------------------------------------------------------ settings that do nothing right now */

test("settings another one makes pointless are hidden, and come back with it", async () => {
    const s = await boot();
    await s.add("counter", 10, 10);
    const row = (key) => s.$('#ss-properties-host [data-prop="' + key + '"]');
    for (const key of ["speed", "direction", "gap"]) { assert.equal(row(key), null, key); }
    const scroll = row("scroll").querySelector("input.ss-toggle__input") || row("scroll").querySelector("input");
    scroll.checked = true;
    fire(s.win, scroll, "change");
    for (const key of ["speed", "direction", "gap"]) { assert.ok(row(key), key); }
    const shown = s.E.schemaEntryShown;
    const entry = (type, key) => s.win.SporeStudioEditor.propSchema(type).find((e) => e.key === key);
    assert.equal(shown({ type: "wheel", props: { click_sound: false } }, entry("wheel", "click_volume")), false);
    assert.equal(shown({ type: "poll", props: { rotator_enabled: false } }, entry("poll", "rotator_seconds") || entry("poll", "rotator_show_seconds")), false);
});

test("the four blocks that fill their box offer the vertical places they can really take", async () => {
    const s = await boot();
    for (const type of ["subathon_timer", "ad_countdown", "train_meter", "qa_card"]) {
        const e = s.win.SporeStudioEditor.propSchema(type).find((x) => x.key === "vertical_align");
        assert.equal(e.options.map((o) => o.value).sort().join(), "bottom,center,start", type);
    }
});

/* ------------------------------------------------------------ Motion */

test("effects change places with the arrows, in one undo step each, and focus follows the row", async () => {
    const s = await boot();
    await s.add("text", 10, 10);
    const el = s.E.selectedElement();
    el.animations = Object.assign({}, el.animations, { anim_chain: [{ effect: "pulse", ms: 100 }, { effect: "shake", ms: 200 }, { effect: "bounce", ms: 300 }] });
    s.E.renderInspector();
    s.E.pushHistory();
    const names = () => s.E.selectedElement().animations.anim_chain.map((r) => r.ms).join();
    const btn = (label) => s.$('.ss-anim-chain-row button[aria-label="' + label + '"]');
    assert.ok(btn("Move effect 1 up").disabled);
    assert.ok(btn("Move effect 3 down").disabled);
    btn("Move effect 1 down").click();
    assert.equal(names(), "200,100,300");
    assert.equal(s.doc.activeElement.getAttribute("aria-label"), "Move effect 2 down");
    btn("Move effect 2 down").click();
    assert.equal(names(), "200,300,100");
    assert.equal(s.doc.activeElement.getAttribute("aria-label"), "Move effect 3 up");
    s.E.undo();
    assert.equal(names(), "200,100,300");
    // Removing still lands on the next ×, not on an arrow.
    s.$('.ss-anim-chain-row button[aria-label="Remove effect 1"]').click();
    assert.equal(s.doc.activeElement.getAttribute("aria-label"), "Remove effect 1");
});

test("an Entrance nothing plays says so, until something shows the block", async () => {
    const s = await boot();
    await s.add("text", 10, 10);
    const hint = () => s.$(".ss-entrance-hint");
    const redraw = () => s.E.renderInspector();
    assert.ok(hint().hidden, "no entrance, no hint");
    s.E.selectedElement().animations.anim_in = "fade";
    redraw();
    assert.equal(hint().hidden, false);
    for (const [target, enabled, hidden] of [["show", true, true], ["toggle", true, true], ["show", false, false], ["set_text", true, false]]) {
        s.E.selectedElement().data_feed = [{ id: "r", enabled, source: { kind: "event", events: ["x"] }, actions: [{ target, options: {} }] }];
        redraw();
        assert.equal(hint().hidden, hidden, target + " " + enabled);
    }
    s.E.selectedElement().data_feed = [];
    s.E.state.model.dynamic_controls = { elements: [{ id: "c", action: "element_show", element_id: s.E.selectedElement().id }] };
    redraw();
    assert.ok(hint().hidden, "a button shows it");
    s.E.state.model.dynamic_controls = { elements: [] };
    s.E.state.model.advanced_js = "sporeShow('x')";
    redraw();
    assert.ok(hint().hidden, "the overlay's own code may show it");
});

/* ------------------------------------------------------------ colors */

test("a mistyped color is marked and the last good one stays", async () => {
    const s = await boot();
    s.win.CSS.supports = (prop, v) => /^(red|blue|#[0-9a-f]{6})$/i.test(v) || (prop === "background" && /gradient\(/.test(v));
    await s.add("text", 10, 10);
    const box = () => s.$('#ss-properties-host [data-prop="color"] .ss-color__text');
    const type = (v) => { box().value = v; fire(s.win, box(), "change"); };
    type("#112233");
    type("bananas");
    assert.equal(s.E.selectedElement().props.color, "#112233");
    assert.equal(box().getAttribute("aria-invalid"), "true");
    assert.match(s.$('#ss-properties-host [data-prop="color"] .ss-color__error').textContent, /Not a color/);
    type("red");
    assert.equal(s.E.selectedElement().props.color, "red");
    assert.equal(box().getAttribute("aria-invalid"), null);
    assert.equal(s.$(".ss-color__error"), null);
    type("bananas");
    type("red");
    assert.equal(box().getAttribute("aria-invalid"), null, "the same good color typed again clears the mark");
    type("");
    assert.equal(s.E.selectedElement().props.color, "");
});
