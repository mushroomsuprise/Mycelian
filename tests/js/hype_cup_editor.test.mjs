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

test("modifiers: add a recipe, change a condition and an effect, fold, reorder and remove", async () => {
    const t = await cup();
    const M = t.s.win.SporeHypeCupMods;
    const box = () => t.prop("hc_mods");
    const list = () => JSON.parse(t.el.props.hc_mods);
    assert.deepEqual(list(), []);
    const recipes = () => box().querySelector(".ss-hc-mods__foot select");
    setValue(t.s.win, recipes(), String(M.RECIPES.findIndex((r) => r.name === "Gift bomb")), ["change"]);
    setValue(t.s.win, recipes(), String(M.RECIPES.findIndex((r) => r.name === "Meteor raid")), ["change"]);
    assert.deepEqual(list().map((m) => m.name), ["Gift bomb", "Meteor raid"]);
    const card = (i) => box().querySelectorAll(".ss-hc-mod")[i];
    assert.ok(card(1).querySelector(".ss-hc-mod__part"), "a new one opens");

    // The first condition of the meteor: an event, picked with chips.
    const chips = () => card(1).querySelectorAll(".ss-hc-kind");
    chips().find((c) => c.textContent === "Follow").click();
    assert.equal(list()[1].when[0].kinds, "raid, follow");
    const ifSelect = card(1).querySelector(".ss-hc-mod__line select");
    setValue(t.s.win, ifSelect, "tier", ["change"]);
    assert.deepEqual(list()[1].when[0], { if: "tier", tier: "2" });

    // An effect: its moment limits what it can do; a new effect gets its defaults.
    const thenPart = () => card(1).querySelectorAll(".ss-hc-mod__part")[1];
    buttonByText(thenPart(), "+ Effect").click();
    assert.deepEqual(list()[1].then.at(-1), { at: "drop", do: "glow", c: "#facc15" });
    const lines = () => thenPart().querySelectorAll(".ss-hc-mod__line");
    const last = () => lines()[lines().length - 1];
    setValue(t.s.win, last().querySelectorAll("select")[0], "after", ["change"]);
    assert.equal(list()[1].then.at(-1).at, "after");
    assert.equal(list()[1].then.at(-1).secs, 5);
    const doSelect = last().querySelectorAll("select")[1];
    const offered = doSelect.querySelectorAll("option").map((o) => o.value);
    assert.ok(offered.includes("pop") && !offered.includes("meteor") && !offered.includes("survive"));
    setValue(t.s.win, doSelect, "explode", ["change"]);
    assert.deepEqual(list()[1].then.at(-1), { at: "after", do: "explode", n: 6, size: 45, levels: "0", secs: 5 });

    // Fold, move up, switch off, remove.
    const head = (i) => card(i).querySelector(".ss-hc-mod__head");
    head(1).querySelector('[aria-label="Fold"]').click();
    assert.ok(!card(1).querySelector(".ss-hc-mod__part"));
    assert.match(card(1).querySelector(".ss-hc-note").textContent, /^When Sub tier is and/);
    head(1).querySelector('[aria-label="Move up"]').click();
    assert.deepEqual(list().map((m) => m.name), ["Meteor raid", "Gift bomb"]);
    const on = head(0).querySelector("input[type=checkbox]");
    on.checked = false;
    fire(t.s.win, on, "change");
    assert.equal(list()[0].on, false);
    head(1).querySelector('[aria-label="Remove this modifier"]').click();
    assert.deepEqual(list().map((m) => m.name), ["Meteor raid"]);
});

test("channel point rewards: pick a reward, its action shows its own settings", async () => {
    const t = await cup();
    const box = () => t.prop("hc_rewards");
    buttonByText(box(), "+ Add a reward").click();
    const row = () => box().querySelector(".ss-hc-table__row");
    const typed = row().querySelector("input[type=text]");
    setValue(t.s.win, typed, "Smash it", ["change"]);
    assert.equal(t.el.props.hc_rewards, "Smash it |  | smash | random |  |  |");
    const selects = () => row().querySelectorAll("select");
    setValue(t.s.win, selects()[1], "quake", ["change"]);
    assert.ok(!row().textContent.includes("Style"));
    setValue(t.s.win, row().querySelector("input[type=number]"), "4", ["change"]);
    assert.equal(t.HC.rewardRows(t.HC.config((k) => t.el.props[k]))[0].amount, 4);
    assert.equal(t.HC.rewardRows(t.HC.config((k) => t.el.props[k]))[0].action, "quake");
});

test("durability: each way to break the cup shows its own settings; off hides them all", async () => {
    const t = await cup();
    t.group("Durability").querySelector(".ss-prop-group__head, summary, button").click();
    const by = () => t.prop("hc_break_by").querySelector("select");
    assert.ok(t.prop("hc_tip_break") && !t.prop("hc_hp") && !t.prop("hc_break_weight"));
    setValue(t.s.win, by(), "weight", ["change"]);
    assert.ok(t.prop("hc_break_weight") && t.prop("hc_crack_weight") && t.prop("hc_cracks_to_break") && !t.prop("hc_break_strength"));
    setValue(t.s.win, by(), "hp", ["change"]);
    assert.ok(t.prop("hc_hp") && t.prop("hc_hp_damage") && t.prop("hc_hp_bar") && t.prop("hc_heal") && !t.prop("hc_cracks_to_break"));
    assert.equal(t.el.props.hc_break_by, "hp");
    const off = t.prop("hc_break").querySelectorAll("input[type=checkbox]").at(-1);
    off.checked = false;
    fire(t.s.win, off, "change");
    assert.ok(!t.prop("hc_hp") && !t.prop("hc_break_by"));
});

test("a reward can run several modifiers; a modifier can stop the ones below it", async () => {
    const t = await cup();
    const M = t.s.win.SporeHypeCupMods;
    const mods = () => t.prop("hc_mods");
    for (const name of ["Gift bomb", "Meteor raid"]) {
        setValue(t.s.win, mods().querySelector(".ss-hc-mods__foot select"), String(M.RECIPES.findIndex((r) => r.name === name)), ["change"]);
    }
    assert.ok(/they stack/.test(mods().textContent));
    const stop = mods().querySelectorAll(".ss-hc-mod__stop input")[0];
    stop.checked = true;
    fire(t.s.win, stop, "change");
    assert.equal(JSON.parse(t.el.props.hc_mods)[0].stop, true);
    const box = () => t.prop("hc_rewards");
    buttonByText(box(), "+ Add a reward").click();
    const row = () => box().querySelector(".ss-hc-table__row");
    setValue(t.s.win, row().querySelector("input[type=text]"), "Chaos", ["change"]);
    setValue(t.s.win, row().querySelectorAll("select")[1], "mod", ["change"]);
    for (const n of ["Gift bomb", "Meteor raid"]) { row().querySelectorAll(".ss-hc-kind").find((c) => c.textContent === n).click(); }
    assert.equal(t.el.props.hc_rewards, "Chaos |  | mod | Gift bomb, Meteor raid |  |  |");
    setValue(t.s.win, row().querySelectorAll("select")[1], "damage", ["change"]);
    assert.ok(/When it breaks/.test(row().textContent) && /Damage/.test(row().textContent));
});

/* A cup with these modifiers and one reward that runs `option`. */
async function rewardCup(names, option) {
    const t = await cup();
    const M = t.s.win.SporeHypeCupMods;
    t.el.props.hc_mods = M.serialize(names.map((name) => ({ name, on: true, match: "all", when: [], then: [M.blank("do", "glow")] })));
    t.el.props.hc_rewards = "Shake |  | shake |  | 2 |  |\nBoom | r1 | mod | " + option + " |  | 5 | yes";
    t.s.select(t.el.id);
    t.mod = (i) => t.prop("hc_mods").querySelectorAll(".ss-hc-mod")[i];
    t.chips = () => [...t.prop("hc_rewards").querySelectorAll(".ss-hc-kind")].map((c) => c.textContent + (c.getAttribute("aria-pressed") === "true" ? "*" : ""));
    // What a redeem runs, by the overlay's own code.
    t.runs = () => {
        const list = M.parse(t.el.props.hc_mods);
        let ran = [];
        t.HC.Cup.prototype.runMod.call({ mods: { list }, dropWithMod: (ev, at) => { ran = plain(at).map((i) => list[i].name); } }, t.HC.parseRows(t.el.props.hc_rewards)[1][3], {});
        return [...ran];
    };
    t.rename = (i, name) => setValue(t.s.win, t.mod(i).querySelector(".ss-hc-mod__name"), name, ["change"]);
    return t;
}

test("renaming a modifier keeps the rewards that run it", async () => {
    const t = await rewardCup(["Alpha", "Beta"], "beta, Alpha");
    t.rename(0, "Gold");
    assert.equal(t.el.props.hc_rewards, "Shake |  | shake |  | 2 |  |\nBoom | r1 | mod | Beta, Gold |  | 5 | yes");
    assert.deepEqual(t.runs(), ["Beta", "Gold"]);
    assert.deepEqual(t.chips(), ["Gold*", "Beta*"], "the open Rewards list follows");
    t.prop("hc_rewards").querySelectorAll(".ss-hc-kind")[1].click();
    assert.deepEqual(t.runs(), ["Gold"], "and saves the new name");
    t.rename(0, "Big, heavy | gold");
    assert.deepEqual(t.runs(), ["Big, heavy | gold"]);
    assert.deepEqual(t.chips(), ["Big, heavy | gold*", "Beta"]);
    t.s.clock.tick(500);
    t.s.E.undo();
    assert.equal(t.s.E.selectedElement().props.hc_rewards.includes("Big"), false, "one undo step for both");
});

test("a reward left with an old modifier name drops it at the next pick; new modifiers show at once", async () => {
    const t = await rewardCup(["Gold", "Beta"], "Alpha");
    assert.deepEqual(t.runs(), []);
    t.prop("hc_rewards").querySelectorAll(".ss-hc-kind")[0].click();
    assert.deepEqual(t.runs(), ["Gold"]);
    buttonByText(t.prop("hc_mods"), "+ New modifier").click();
    assert.deepEqual(t.chips(), ["Gold*", "Beta", "Modifier 3"]);
    t.mod(0).querySelector('[aria-label="Move down"]').click();
    assert.deepEqual(t.chips(), ["Beta", "Gold*", "Modifier 3"]);
    assert.deepEqual(t.runs(), ["Gold"]);
});

test("a reward that runs a modifier which is gone says so, until another is picked", async () => {
    const t = await rewardCup(["Gold", "Big, heavy"], "gold, Alpha, big, heavy");
    const notes = () => plain(t.prop("hc_rewards").querySelectorAll(".ss-hc-note").map((n) => n.textContent)).filter((n) => n.includes("exist"));
    assert.deepEqual(plain(t.s.win.SporeHypeCupEditor.lostModifiers(t.el.props)), [{ reward: "Boom", modifier: "Alpha" }]);
    assert.equal(notes().length, 1);
    t.prop("hc_rewards").querySelectorAll(".ss-hc-kind")[0].click();
    assert.deepEqual(notes(), []);
    assert.deepEqual(plain(t.s.win.SporeHypeCupEditor.lostModifiers(t.el.props)), []);
});

test("an unfolded modifier stays open when modifiers move, are copied or removed", async () => {
    const t = await rewardCup(["Alpha", "Beta", "Gamma"], "Alpha");
    const open = () => [0, 1, 2, 3].map(t.mod).filter((m) => m && m.querySelector(".ss-hc-mod__part")).map((m) => m.querySelector(".ss-hc-mod__name").value);
    const press = (i, label) => t.mod(i).querySelector('[aria-label="' + label + '"]').click();
    press(0, "Unfold");
    press(0, "Move down");
    assert.deepEqual(open(), ["Alpha"]);
    press(1, "Move up");
    assert.deepEqual(open(), ["Alpha"]);
    press(1, "Remove this modifier");
    assert.deepEqual(open(), ["Alpha"]);
    press(1, "Duplicate");
    assert.deepEqual(open(), ["Alpha", "Gamma (copy)"]);
    press(0, "Fold");
    assert.deepEqual(open(), ["Gamma (copy)"]);
});

test("added, copied and renamed modifiers get a name of their own (KITCUP-23)", async () => {
    const t = await rewardCup(["Alpha", "Beta"], "Alpha");
    const names = () => JSON.parse(t.el.props.hc_mods).map((m) => m.name);
    const M = t.s.win.SporeHypeCupMods, golden = String(M.RECIPES.findIndex((r) => r.name === "Golden 100th"));
    for (let i = 0; i < 2; i++) { setValue(t.s.win, t.prop("hc_mods").querySelector(".ss-hc-mods__foot select"), golden, ["change"]); }
    assert.deepEqual(names(), ["Alpha", "Beta", "Golden 100th", "Golden 100th 2"]);
    t.prop("hc_rewards").querySelectorAll(".ss-hc-kind")[3].click();
    t.s.select(t.el.id);
    assert.deepEqual(t.chips(), ["Alpha*", "Beta", "Golden 100th", "Golden 100th 2*"], "the one that was clicked");
    t.rename(1, "alpha");
    assert.equal(t.mod(1).querySelector(".ss-hc-mod__name").value, "alpha 2", "the box shows the name it got");
    assert.deepEqual(names().slice(0, 2), ["Alpha", "alpha 2"]);
    t.rename(0, "ALPHA");
    assert.equal(names()[0], "ALPHA", "its own name in other letters is fine");
    for (let i = 0; i < 2; i++) { t.mod(0).querySelector('[aria-label="Duplicate"]').click(); }
    assert.equal(new Set(names().map((n) => n.toLowerCase())).size, 6);
});

test("cup sounds: pick one from the assets, a link, or the built-in one, and hear it (KITCUP-GAP-1)", async () => {
    const t = await cup();
    const w = t.s.win, Fake = w.__audio, INNER = t.HC.INNER, built = [];
    INNER.clink = (v) => built.push(["clink", v]);
    INNER.crash = (v) => built.push(["crash", v]);
    t.s.E.state.assetSnapshot = { files: [
        { name: "a b.mp3", rel_path: "a b.mp3", url: "/assets/zz_hc/a%20b.mp3", kind: "audio" },
        { name: "pic.png", rel_path: "pic.png", url: "/assets/zz_hc/pic.png", kind: "image" },
    ] };
    t.el.props.hc_drop_sound = t.el.props.hc_break_sound = true;
    t.s.select(t.el.id);
    const row = (key) => t.prop(key), pick = (key) => row(key).querySelector("select"), play = (key) => row(key).querySelector(".ss-hc-sound button");
    assert.deepEqual(plain(pick("hc_drop_file").querySelectorAll("option").map((o) => o.textContent)), ["(built-in clink)", "a b.mp3", "Another file or link…"]);
    play("hc_drop_file").click();
    play("hc_break_file").click();
    assert.deepEqual(built, [["clink", t.el.props.hc_drop_volume], ["crash", t.el.props.hc_break_volume]]);
    setValue(w, pick("hc_drop_file"), "/assets/zz_hc/a%20b.mp3", ["change"]);
    assert.equal(t.el.props.hc_drop_file, "/assets/zz_hc/a%20b.mp3");
    t.el.props.hc_drop_volume = 50;
    play("hc_drop_file").click();
    const first = Fake.instances.at(-1);
    assert.deepEqual([first.src, first.volume, first.played], ["/assets/zz_hc/a%20b.mp3", 0.5, 1]);
    play("hc_drop_file").click();
    assert.equal(first.paused, true, "not two at once");
    t.el.props.hc_break_file = "https://example.com/none.mp3";
    t.s.select(t.el.id);
    const own = row("hc_break_file").querySelector("input[type=text]");
    assert.equal(own.value, "https://example.com/none.mp3");
    assert.equal(own.hidden, false);
    Fake.playResult = () => Promise.reject(new Error("404"));
    play("hc_break_file").click();
    await new Promise((r) => setTimeout(r, 0));
    Fake.playResult = null;
    assert.match(row("hc_break_file").querySelector(".ss-hc-note").textContent, /can't be played/);
    setValue(w, own, "", ["change"]);
    assert.equal(t.el.props.hc_break_file, "");
});

test("the modifier effect Play a sound has the same picker (KITCUP-GAP-1)", async () => {
    const t = await cup();
    const M = t.s.win.SporeHypeCupMods;
    t.el.props.hc_mods = M.serialize([{ name: "Ding", when: [], then: [Object.assign(M.blank("do", "sound"), { at: "land", v: 30 })] }]);
    t.s.E.state.assetSnapshot = { files: [{ name: "d.mp3", url: "/assets/zz_hc/d.mp3", kind: "audio" }] };
    t.s.select(t.el.id);
    t.prop("hc_mods").querySelector('[aria-label="Unfold"]').click();
    const line = t.prop("hc_mods").querySelector(".ss-hc-sound");
    setValue(t.s.win, line.querySelector("select"), "/assets/zz_hc/d.mp3", ["change"]);
    assert.equal(JSON.parse(t.el.props.hc_mods)[0].then[0].file, "/assets/zz_hc/d.mp3");
    line.querySelector("button").click();
    assert.equal(t.s.win.__audio.instances.at(-1).volume, 0.3);
});
