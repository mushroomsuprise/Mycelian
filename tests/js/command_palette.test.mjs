// Copyright (c) 2024-2026 Mycelian
// SPDX-License-Identifier: MIT
// assets/default_assets/spore_studio/command_palette.js: the Ctrl/⌘+K palette (actions, blocks,
// elements, settings, templates; Scenes mode), booted with the real editor.js and studio_shell.js.

import test from "node:test";
import assert from "node:assert/strict";
import { fire, settle, plain } from "./helpers/env.mjs";
import { bootEditor, blankModel, buttonByText } from "./helpers/editor_env.mjs";

const pal = (s) => s.win.SporeCommandPalette;
const I = (s) => pal(s)._internals;
const shell = (s) => s.win.SporeStudioShell;
const key = (s, k, init = {}, target) => fire(s.win, target || s.doc.activeElement || s.doc.body, "keydown", Object.assign({ key: k }, init));
const ctrlK = (s, target, init = {}) => key(s, "k", Object.assign({ ctrlKey: true, code: "KeyK" }, init), target);
const input = (s) => s.$(".ss-pal__input");
const rows = (s) => s.$$(".ss-pal__item").map((o) => ({
    label: o.querySelector(".ss-pal__label").textContent,
    section: o.closest(".ss-pal__group").querySelector(".ss-pal__section").textContent,
    active: o.classList.contains("is-active"),
    disabled: o.classList.contains("is-disabled"),
}));
async function typeQuery(s, text) {
    const i = input(s);
    i.value = text;
    i.dispatchEvent(new s.win.Event("input"));
    await settle();
}
async function run(s) {
    key(s, "Enter", {}, input(s));
    s.clock.tick(1);
    await settle(20);
}

function withElements() {
    return blankModel("zz", {
        elements: [
            { id: "headline", type: "text", category: "Text", position: { x: 10, y: 10 }, size: { w: 200, h: 40 }, props: { text: "Hi" }, bindings: [] },
            { id: "goal_bar", type: "progress_bar", category: "Goal", position: { x: 10, y: 60 }, size: { w: 200, h: 20 }, props: {}, bindings: [] },
        ],
    });
}
async function boot(opts = {}) {
    return bootEditor(Object.assign({ template: "zz", models: { zz: withElements(), other: blankModel("other") } }, opts));
}

test("fuzzy match: substrings at word starts win, letters in order count, scatters don't", async () => {
    const s = await boot();
    const { matchWord, matchItem, mergeRanges } = I(s);
    const a = matchWord("Zoom to fit", "fit");
    const b = matchWord("Outfits", "fit");
    assert.ok(a.score > b.score, "word start beats mid-word");
    assert.deepEqual(plain(a.ranges), [[8, 11]]);
    const acro = matchWord("Zoom to fit", "ztf");
    assert.ok(acro, "initials match");
    assert.deepEqual(plain(acro.ranges), [[0, 1], [5, 6], [8, 9]]);
    assert.ok(acro.strong, "initials are a real match");
    assert.ok(matchWord("Template settings", "tempset").strong, "word starts and runs");
    assert.equal(matchWord("Template settings", "tmpl"), null, "short words don't letter-match inside a word");
    assert.equal(matchWord("Ad countdown", "undo"), null, "A1: “undo” is not in “countdown”");
    assert.equal(matchWord("Prediction", "redo"), null, "A1: nor “redo” in “Prediction”");
    assert.equal(matchWord("Outfits", "fit").strong, false, "three letters inside a word: listed, not picked");
    assert.equal(matchWord("Save", "xyz"), null);
    assert.equal(matchWord("Reload from disk", "rk"), null, "two letters far apart are too loose");
    // several words: each must match the label or the small print
    const item = { label: "Duplicate template", detail: "", keywords: "copy clone" };
    assert.ok(matchItem(item, "dup tem"));
    assert.ok(matchItem(item, "clone"), "keywords match");
    assert.equal(matchItem(item, "dup zebra"), null);
    assert.deepEqual(plain(mergeRanges([[3, 5], [0, 2], [4, 7]])), [[0, 2], [3, 7]]);
});

test("Ctrl+K and ⌘K open it (also on non-Latin layouts by key position); again or Esc closes", async () => {
    const s = await boot();
    ctrlK(s, s.doc.body);
    assert.ok(pal(s).isOpen());
    const i = input(s);
    assert.equal(i.getAttribute("role"), "combobox");
    assert.equal(i.getAttribute("aria-controls"), "ss-pal-list");
    assert.equal(s.$("#ss-pal-list").getAttribute("role"), "listbox");
    const active = s.$(".ss-pal__item.is-active");
    assert.equal(active.getAttribute("role"), "option");
    assert.equal(active.getAttribute("aria-selected"), "true");
    assert.equal(i.getAttribute("aria-activedescendant"), active.id);
    ctrlK(s, i);
    assert.equal(pal(s).isOpen(), false, "the shortcut toggles");

    key(s, "k", { metaKey: true, code: "KeyK" }, s.doc.body);
    assert.ok(pal(s).isOpen(), "⌘K");
    key(s, "Escape", {}, input(s));
    assert.equal(pal(s).isOpen(), false, "Esc");
    assert.equal(s.$$(".ss-pal-overlay").length, 0);

    key(s, "л", { ctrlKey: true, code: "KeyK" }, s.doc.body);
    assert.ok(pal(s).isOpen(), "Cyrillic layout: by the key's place");
    pal(s).close();
    key(s, "K", { ctrlKey: true, code: "KeyK", shiftKey: true }, s.doc.body);
    key(s, "k", { ctrlKey: true, code: "KeyK", altKey: true }, s.doc.body);
    key(s, "k", { code: "KeyK" }, s.doc.body);
    assert.equal(pal(s).isOpen(), false, "Shift, Alt or no modifier: not the palette");
});

test("the topbar search asks for it; focus goes back where it was", async () => {
    const s = await boot();
    const btn = s.$("#ss-cmdk-open");
    btn.focus();
    btn.click();
    assert.ok(pal(s).isOpen());
    assert.equal(btn.getAttribute("aria-expanded"), "true");
    key(s, "Escape", {}, input(s));
    assert.equal(btn.getAttribute("aria-expanded"), "false");
    assert.equal(s.doc.activeElement, btn);

    // from a field: the shortcut works while typing, and focus returns to the field
    s.select("headline");
    const field = s.$("#ss-properties-host input, #ss-properties-host textarea");
    field.focus();
    ctrlK(s, field);
    assert.ok(pal(s).isOpen());
    key(s, "Escape", {}, input(s));
    assert.equal(s.doc.activeElement, field);
});

test("not over other dialogs, the tour or the Advanced JS editor; fine over Template settings", async () => {
    const s = await boot();
    s.win.SporeUI.confirm({ title: "x" });
    ctrlK(s, s.doc.body);
    assert.equal(pal(s).isOpen(), false, "confirm open");
    buttonByText(s.$(".ss-create-overlay"), "Cancel").click();
    await settle();

    s.doc.body.classList.add("ss-tour-running");
    ctrlK(s, s.doc.body);
    assert.equal(pal(s).isOpen(), false, "tour");
    s.doc.body.classList.remove("ss-tour-running");

    const real = s.win.SporeJsEditor.isOpen;
    s.win.SporeJsEditor.isOpen = () => true;
    const ev = ctrlK(s, s.doc.body);
    assert.equal(pal(s).isOpen(), false, "Advanced JS editor");
    assert.equal(ev.defaultPrevented, false, "the key stays with the code editor");
    s.win.SporeJsEditor.isOpen = real;

    shell(s).openSettings("general");
    ctrlK(s, s.doc.body);
    assert.ok(pal(s).isOpen(), "over the settings sheet");
    pal(s).close();
});

test("an action runs after the palette closes and lands in Recent", async () => {
    const s = await boot();
    const bounds = s.$("#ss-zoom-bounds");
    const before = bounds.getAttribute("aria-pressed");
    ctrlK(s, s.doc.body);
    await typeQuery(s, "outl");
    assert.match(rows(s)[0].label, /outlines/);
    assert.ok(s.$(".ss-pal__item.is-active mark"), "the match is highlighted");
    await run(s);
    assert.equal(pal(s).isOpen(), false);
    assert.notEqual(bounds.getAttribute("aria-pressed"), before);
    assert.deepEqual(JSON.parse(s.win.SporeUiPrefs.get("mycelian-spore-cmdk-recent")), ["action:outlines"]);

    ctrlK(s, s.doc.body);
    const r = rows(s);
    assert.equal(r[0].section, "Recent");
    assert.match(r[0].label, /outlines/);
    assert.equal(r.filter((x) => /outlines/.test(x.label)).length, 1, "not listed twice");
    pal(s).close();
});

test("keyboard: arrows skip disabled rows and wrap, Home/End, Tab stays in the list, Enter on nothing is safe", async () => {
    const s = await boot();
    ctrlK(s, s.doc.body);
    let r = rows(s);
    assert.equal(r[0].label, "Save");
    assert.ok(r.find((x) => x.label === "Undo").disabled, "nothing to undo yet");
    key(s, "ArrowDown", {}, input(s));
    assert.equal(rows(s).find((x) => x.active).label, "Preview");
    key(s, "ArrowDown", {}, input(s));
    assert.notEqual(rows(s).find((x) => x.active).label, "Undo", "disabled rows are skipped");
    key(s, "ArrowUp", {}, input(s));
    key(s, "ArrowUp", {}, input(s));
    key(s, "ArrowUp", {}, input(s));
    r = rows(s);
    assert.equal(r.findIndex((x) => x.active), r.length - 1, "wraps to the end");
    key(s, "Home", {}, input(s));
    assert.equal(rows(s)[0].active, true);
    key(s, "End", {}, input(s));
    assert.equal(rows(s).findIndex((x) => x.active), rows(s).length - 1);
    const tab = key(s, "Tab", {}, input(s));
    assert.ok(tab.defaultPrevented);
    assert.equal(rows(s)[0].active, true, "Tab moves on (and wraps)");
    await typeQuery(s, "qqqzzz");
    assert.ok(s.$(".ss-pal__empty"));
    await run(s);
    assert.ok(pal(s).isOpen(), "nothing to run");
    pal(s).close();
});

test("elements: pick one to select it; then element actions and inspector sections appear", async () => {
    const s = await boot();
    ctrlK(s, s.doc.body);
    await typeQuery(s, "goal_bar");
    const r = rows(s);
    assert.equal(r[0].section, "Elements on canvas");
    assert.equal(r[0].label, "goal_bar");
    await run(s);
    assert.equal(s.E.state.selectedId, "goal_bar");

    ctrlK(s, s.doc.body);
    await typeQuery(s, "anim");
    assert.equal(rows(s)[0].label, "Animate “goal_bar”");
    await run(s);
    assert.equal(shell(s).activeInspectorTab(), "motion");

    ctrlK(s, s.doc.body);
    await typeQuery(s, "position");
    const sec = rows(s).find((x) => x.section === "Settings" && x.label === "Position");
    assert.ok(sec, "the Position section of the selected element");
    while (!rows(s).find((x) => x.active && x.label === "Position" && x.section === "Settings")) { key(s, "ArrowDown", {}, input(s)); }
    await run(s);
    assert.equal(shell(s).activeInspectorTab(), "design");
    const summary = s.$$("#ss-properties-host summary.ss-collapse__summary").find((x) => x.dataset.section === "Position");
    assert.equal(summary.parentNode.open, true);

    // delete through the palette, then undo
    ctrlK(s, s.doc.body);
    await typeQuery(s, "delete goal");
    assert.equal(rows(s)[0].label, "Delete “goal_bar”");
    await run(s);
    assert.ok(!s.E.state.model.elements.some((e) => e.id === "goal_bar"));
    ctrlK(s, s.doc.body);
    await typeQuery(s, "undo");
    await run(s);
    assert.ok(s.E.state.model.elements.some((e) => e.id === "goal_bar"));
});

test("Settings: openPropertySection is used when the editor offers it", async () => {
    const s = await boot();
    s.select("headline");
    const asked = [];
    s.win.SporeStudioEditor.openPropertySection = (name) => { asked.push(name); return true; };
    ctrlK(s, s.doc.body);
    await typeQuery(s, "visibility");
    while (!rows(s).find((x) => x.active && x.section === "Settings")) { key(s, "ArrowDown", {}, input(s)); }
    await run(s);
    assert.deepEqual(asked, ["Visibility"]);
});

test("Template settings sections and named fields open the sheet there", async () => {
    const s = await boot();
    ctrlK(s, s.doc.body);
    await typeQuery(s, "how long");
    assert.equal(rows(s)[0].label, "How long it stays on screen");
    await run(s);
    assert.ok(shell(s).settingsOpen());
    assert.equal(shell(s).settingsSection(), "general");
    s.clock.tick(200);
    assert.equal(s.doc.activeElement.id, "ss-duration-seconds");

    ctrlK(s, s.doc.body);
    await typeQuery(s, "custom code");
    assert.equal(rows(s)[0].label, "Custom code");
    assert.equal(rows(s)[0].section, "Settings");
    await run(s);
    assert.equal(shell(s).settingsSection(), "code");
    shell(s).closeSettings();
});

test("blocks: from the editor's palette, or the Add panel's catalog when there is one", async () => {
    const s = await boot();
    const types = I(s).blockList().map((b) => b.type);
    assert.ok(types.includes("ad_countdown") && types.includes("text") && types.length >= 39);
    ctrlK(s, s.doc.body);
    await typeQuery(s, "confetti");
    assert.deepEqual([rows(s)[0].label, rows(s)[0].section], ["Confetti", "Add a block"]);
    const n = s.E.state.model.elements.length;
    await run(s);
    const ok = s.$("[data-cat-action='ok']");
    if (ok) { ok.click(); await settle(); }
    assert.equal(s.E.state.model.elements.length, n + 1);

    const added = [];
    s.win.SporeStudioEditor.blockCatalog = () => [{ group: "Goals & meters", blocks: [{ type: "progress_bar", label: "Progress bar", description: "Fills toward a goal", synonyms: ["goal", "meter"] }] }];
    s.win.SporeStudioEditor.addBlock = (t) => { added.push(t); };
    ctrlK(s, s.doc.body);
    await typeQuery(s, "meter");
    const r = rows(s).filter((x) => x.section === "Add a block");
    assert.deepEqual(r.map((x) => x.label), ["Progress bar"], "synonyms from the catalog");
    while (!rows(s).find((x) => x.active && x.section === "Add a block")) { key(s, "ArrowDown", {}, input(s)); }
    await run(s);
    assert.deepEqual(added, ["progress_bar"]);
});

test("templates: open another; unsaved edits are asked about first", async () => {
    const s = await boot();
    ctrlK(s, s.doc.body);
    await typeQuery(s, "other");
    assert.deepEqual([rows(s)[0].label, rows(s)[0].section], ["other", "Templates"]);
    assert.ok(!rows(s).some((x) => x.section === "Templates" && x.label === "zz"), "not the open one");
    s.E.setDirty(true);
    await run(s);
    assert.match(s.doc.body.textContent, /Discard unsaved changes\?/);
    buttonByText(s.$(".ss-create-overlay"), "Keep editing").click();
    await settle(20);
    assert.equal(s.E.state.model.template_name, "zz");
    ctrlK(s, s.doc.body);
    await typeQuery(s, "other");
    await run(s);
    buttonByText(s.$(".ss-create-overlay"), "Discard changes").click();
    await settle(30);
    assert.equal(s.E.state.model.template_name, "other");
});

test("legacy templates: block rows are off with the reason", async () => {
    const s = await boot();
    s.E.state.model.legacy = true;
    ctrlK(s, s.doc.body);
    await typeQuery(s, "text");
    const block = s.$$(".ss-pal__item").find((o) => o.closest(".ss-pal__group").querySelector(".ss-pal__section").textContent === "Add a block");
    assert.ok(block.classList.contains("is-disabled"));
    assert.match(block.textContent, /Legacy templates can't take new blocks/);
    block.click();
    assert.ok(pal(s).isOpen(), "a disabled row does nothing");
    pal(s).close();
});

test("Scenes mode: scene actions, scenes and templates; no blocks or elements", async () => {
    const s = await boot();
    const root = s.$("#ss-root");
    root.classList.add("ss-root--containers");
    const sel = s.$("#mc-container-select");
    sel.innerHTML = '<option value="main">Main scene /main</option><option value="side">Side scene /side</option>';
    sel.value = "main";
    let changed = null;
    sel.addEventListener("change", () => { changed = sel.value; });
    ctrlK(s, s.doc.body);
    const r = rows(s);
    const sections = [...new Set(r.map((x) => x.section))];
    assert.ok(!sections.includes("Add a block") && !sections.includes("Elements on canvas"), sections.join());
    assert.ok(r.some((x) => x.label === "Save scene"));
    assert.ok(r.some((x) => x.label === "Switch to Templates"));
    assert.deepEqual(r.filter((x) => x.section === "Scenes").map((x) => x.label), ["Side scene"], "not the open scene");
    await typeQuery(s, "side");
    await run(s);
    assert.equal(changed, "side", "through the scene picker (its own unsaved-changes check)");

    // a template from Scenes: leave Scenes first, then open it
    let left = 0;
    s.$("#ss-mode-templates").addEventListener("click", () => {
        left++;
        root.classList.remove("ss-root--containers");
        s.doc.dispatchEvent(new s.win.CustomEvent("spore-studio:mode", { detail: { mode: "templates" } }));
    });
    ctrlK(s, s.doc.body);
    await typeQuery(s, "other");
    await run(s);
    await settle(30);
    assert.equal(left, 1);
    assert.equal(s.E.state.model.template_name, "other");
});

test("VS2: Switch to Scenes / Switch to Templates put focus in the new mode, not on <body>", async () => {
    const s = await boot();
    const root = s.$("#ss-root");
    // Stand-in for container_editor.js: the mode buttons flip the root class and announce it.
    const to = (mode) => () => {
        root.classList.toggle("ss-root--containers", mode === "containers");
        s.doc.dispatchEvent(new s.win.CustomEvent("spore-studio:mode", { detail: { mode } }));
    };
    s.$("#ss-mode-containers").addEventListener("click", to("containers"));
    s.$("#ss-mode-templates").addEventListener("click", to("templates"));
    for (let round = 0; round < 2; round++) {
        s.E.focusCanvas();
        ctrlK(s, s.doc.activeElement);
        await typeQuery(s, "switch to scenes");
        await run(s);
        assert.ok(root.classList.contains("ss-root--containers"));
        assert.ok(s.doc.activeElement === s.$("#ss-rail-scenes"), "the rail's Scenes item");
        ctrlK(s, s.doc.activeElement);
        await typeQuery(s, "switch to templates");
        await run(s);
        await settle(30);
        assert.ok(!root.classList.contains("ss-root--containers"));
        assert.ok(s.doc.activeElement === s.$("#ss-stage"), "the template canvas");
    }
});

test("VS10: counter rows show the numbers the canvas shows, not the raw {value}/{max} format", async () => {
    const s = await boot({ models: { zz: blankModel("zz", { elements: [
        { id: "subs", type: "counter", position: { x: 0, y: 0 }, size: { w: 100, h: 40 }, props: { text: "{value}/{max}" },
            counter: { initial_value: 3, max: 75 }, bindings: [] },
        { id: "hello", type: "text", position: { x: 0, y: 50 }, size: { w: 100, h: 40 }, props: { text: "Hi {user}" }, bindings: [] },
    ] }) } });
    const items = I(s).collect();
    assert.match(items.find((x) => x.id === "element:subs").detail, /“3\/75”/);
    assert.match(items.find((x) => x.id === "element:hello").detail, /“Hi \{user\}”/, "other text keeps its placeholders");
});

test("arrange: sections with the best match first, at most eight rows each", async () => {
    const s = await boot();
    const items = [];
    for (let i = 0; i < 12; i++) { items.push({ id: "block:" + i, section: "blocks", label: "Text " + i }); }
    items.push({ id: "action:text", section: "actions", label: "Text tools" });
    items.push({ id: "template:x", section: "templates", label: "context" });
    const groups = I(s).arrange(items, "text");
    assert.equal(groups[0].section, "actions", "an exact word-start match ranks its section first");
    assert.equal(groups.find((g) => g.section === "blocks").rows.length, 8);
    const empty = I(s).arrange(items, "");
    assert.deepEqual(plain(empty.map((g) => g.section)), ["actions", "blocks", "templates"]);
});

/* ------------------------------------------------------------------ QA fix round (palette bundle) */

const activeRow = (s) => rows(s).find((x) => x.active) || null;

test("A1: Enter never runs a weak or unrelated match; a disabled best match says why instead", async () => {
    const s = await boot();
    const n = s.E.state.model.elements.length;
    for (const q of ["undo", "redo"]) {
        ctrlK(s, s.doc.body);
        await typeQuery(s, q);
        const r = rows(s);
        assert.equal(r[0].label, q === "undo" ? "Undo" : "Redo");
        assert.ok(r[0].disabled && r[0].active, q + ": the best row stays active although it can't run");
        assert.ok(!r.some((x) => x.section === "Add a block"), q + ": no block letter-matches");
        await run(s);
        assert.ok(pal(s).isOpen(), q + ": nothing ran");
        assert.match(s.$(".ss-pal__note").textContent, q === "undo" ? /Nothing to undo/ : /Nothing to redo/);
        pal(s).close();
    }
    assert.equal(s.E.state.model.elements.length, n, "no Ad countdown or Prediction block added");

    ctrlK(s, s.doc.body);
    await typeQuery(s, "move");
    assert.ok(!rows(s).some((x) => x.label === "Delete template"), "“move” is not “remove”");
    await run(s);
    assert.ok(!/Delete “zz”\?/.test(s.doc.body.textContent), "no delete question");
    pal(s).close();

    // only weak (letters inside a word) rows: listed, never picked for you
    const groups = I(s).arrange([{ id: "x", section: "actions", label: "Outfits" }], "fit");
    assert.equal(groups[0].rows[0].strong, false);
});

test("A4: commands for the canvas or inspector close Template settings (and All templates) first", async () => {
    const s = await boot();
    shell(s).openSettings("general");
    ctrlK(s, s.doc.body);
    await typeQuery(s, "text");
    while (!(activeRow(s) && activeRow(s).section === "Add a block")) { key(s, "ArrowDown", {}, input(s)); }
    const n = s.E.state.model.elements.length;
    await run(s);
    const ok = s.$("[data-cat-action='ok']");
    if (ok) { ok.click(); await settle(); }
    assert.equal(s.E.state.model.elements.length, n + 1);
    assert.equal(shell(s).settingsOpen(), false, "the new block is in view");

    shell(s).openSettings("general");
    ctrlK(s, s.doc.body);
    await typeQuery(s, "goal_bar");
    await run(s);
    assert.equal(s.E.state.selectedId, "goal_bar");
    assert.equal(shell(s).settingsOpen(), false, "jumping to an element closes the sheet");
});

test("Undo and Redo are off while All templates covers the canvas", async () => {
    const s = await boot();
    await s.add("text");
    const undo = async () => {
        ctrlK(s, s.doc.body);
        await typeQuery(s, "undo");
        const row = rows(s).find((r) => r.label === "Undo");
        key(s, "Escape", {}, input(s));
        await settle();
        return row;
    };
    assert.equal((await undo()).disabled, false);
    shell(s).showHome();
    assert.equal(shell(s).homeVisible(), true);
    assert.equal((await undo()).disabled, true);
    shell(s).hideHome();
    assert.equal((await undo()).disabled, false);
});

test("A5 / SC6: Pretend content sizes targets the visible Live / Empty / Half / Full segment", async () => {
    const s = await boot();
    s.$("#ss-root").classList.add("ss-root--containers");
    const seg = s.$$("#mc-simulate-seg [data-sim]");
    seg.forEach((b) => { b.disabled = true; });
    ctrlK(s, s.doc.body);
    await typeQuery(s, "pretend");
    assert.ok(rows(s)[0].disabled, "off without a Fits-its-content box");
    assert.match(s.$(".ss-pal__item").textContent, /Fits its content/);
    pal(s).close();

    seg.forEach((b) => { b.disabled = false; });
    let clicked = null;
    seg.forEach((b) => b.addEventListener("click", () => { clicked = b.getAttribute("data-sim"); }));
    ctrlK(s, s.doc.body);
    await typeQuery(s, "pretend content");
    assert.equal(rows(s)[0].label, "Pretend content is…");
    await run(s);
    assert.equal(s.doc.activeElement.getAttribute("data-sim"), "live", "focus on the checked choice");

    ctrlK(s, s.doc.body);
    await typeQuery(s, "pretend full");
    assert.equal(rows(s)[0].label, "Pretend content is: Full");
    await run(s);
    assert.equal(clicked, "full");
});

test("A6: synonyms beat description text, like the Add panel", async () => {
    const s = await boot();
    ctrlK(s, s.doc.body);
    await typeQuery(s, "goal");
    const blocks = rows(s).filter((x) => x.section === "Add a block").map((x) => x.label);
    assert.equal(blocks[0], "Progress bar", blocks.join());
    assert.equal(s.win.SporeBlockCatalog.search(s.win.SporeStudioEditor.blockCatalog(), "goal")[0].type, "progress_bar", "the Add panel agrees");
    pal(s).close();
});

test("A6: style words find the selected block's Design fields and put the keyboard on them", async () => {
    const s = await boot();
    s.select("headline");
    for (const [q, label] of [["color", "Color"], ["colour", "Color"], ["font", "Font"], ["bold", "Bold"], ["align", "Align"]]) {
        ctrlK(s, s.doc.body);
        await typeQuery(s, q);
        const hit = rows(s).find((x) => x.section === "Settings" && x.label === label);
        assert.ok(hit, q + " -> " + label + " in " + rows(s).map((x) => x.label).join());
        pal(s).close();
    }
    ctrlK(s, s.doc.body);
    await typeQuery(s, "color");
    assert.equal(activeRow(s).label, "Color", "the field is the best match");
    await run(s);
    assert.equal(shell(s).activeInspectorTab(), "design");
    const prop = s.doc.activeElement.closest(".ss-form-prop");
    assert.ok(prop, "focus is on a Design field");
    assert.equal(prop.querySelector(".ss-form-prop__label").textContent.trim(), "Color");
});

test("A6: snap, hand tool and the layer menu's actions are in the palette", async () => {
    const s = await boot();
    const API = s.win.SporeStudioEditor;
    const snapBefore = API.canvasSnap();
    ctrlK(s, s.doc.body);
    await typeQuery(s, "snap");
    assert.match(activeRow(s).label, /snapping/);
    await run(s);
    assert.equal(API.canvasSnap(), !snapBefore);

    ctrlK(s, s.doc.body);
    await typeQuery(s, "hand");
    assert.match(activeRow(s).label, /Hand tool/);
    await run(s);
    assert.equal(API.canvasHand(), true);
    API.canvasHand(false);

    s.select("headline");
    const order = () => s.E.state.model.elements.map((e) => e.id).join();
    const before = order();
    ctrlK(s, s.doc.body);
    await typeQuery(s, "front");
    assert.equal(activeRow(s).label, "Bring to front “headline”");
    await run(s);
    assert.notEqual(order(), before, "moved in front");
    ctrlK(s, s.doc.body);
    await typeQuery(s, "front");
    const again = rows(s).find((x) => x.label === "Bring to front “headline”");
    assert.ok(again.disabled, "already in front: off, with the reason");
    pal(s).close();

    ctrlK(s, s.doc.body);
    await typeQuery(s, "lock");
    assert.equal(activeRow(s).label, "Lock “headline”");
    await run(s);
    assert.equal(API.isLocked("headline"), true);

    ctrlK(s, s.doc.body);
    await typeQuery(s, "hide");
    assert.equal(activeRow(s).label, "Hide in editor “headline”");
    await run(s);
    assert.equal(API.isEditorHidden("headline"), true);

    ctrlK(s, s.doc.body);
    await typeQuery(s, "rename");
    assert.equal(activeRow(s).label, "Rename “headline”");
    pal(s).close();
});

test("A9: PageDown / PageUp stop at the last and first rows", async () => {
    const s = await boot();
    ctrlK(s, s.doc.body);
    key(s, "End", {}, input(s));
    const last = rows(s).findIndex((x) => x.active);
    key(s, "PageDown", {}, input(s));
    assert.equal(rows(s).findIndex((x) => x.active), last, "no wrap");
    key(s, "Home", {}, input(s));
    key(s, "PageUp", {}, input(s));
    assert.equal(rows(s).findIndex((x) => x.active), 0);
    key(s, "PageDown", {}, input(s));
    assert.ok(rows(s).findIndex((x) => x.active) > 0);
    pal(s).close();
});

test("A11: Ctrl/⌘+S with the palette open closes it and saves", async () => {
    const s = await boot();
    let saves = 0;
    s.$("#ss-btn-save").addEventListener("click", () => { saves++; });
    ctrlK(s, s.doc.body);
    const ev = key(s, "s", { ctrlKey: true, code: "KeyS" }, input(s));
    assert.ok(ev.defaultPrevented, "never the browser's Save page");
    assert.equal(pal(s).isOpen(), false);
    assert.equal(saves, 1);
});

test("A12: one shortcut helper: Ctrl on Windows / Linux, ⌘ and ⌫ on a Mac", async () => {
    const s = await boot();
    const sc = s.win.SporeUI.shortcut;
    assert.equal(sc("Ctrl+Shift+Z", true), "⇧⌘Z");
    assert.equal(sc("Ctrl+Alt+]", true), "⌥⌘]");
    assert.equal(sc("Del", true), "⌫");
    assert.equal(sc("Zoom in (Ctrl++)", true), "Zoom in (⌘+)");
    assert.equal(sc("Zoom in (or Ctrl+scroll)", true), "Zoom in (or ⌘+scroll)");
    assert.equal(sc("Delete template", true), "Delete template", "words stay words");
    assert.equal(sc("Ctrl+Shift+Z", false), "Ctrl+Shift+Z");
    assert.equal(sc("Del", false), "Del");
    const tipOf = (n) => n.getAttribute("data-ss-tip") || n.getAttribute("title") || "";
    // tooltips follow this computer (the test window says it is a Mac)
    const mac = s.win.SporeUI.isMac;
    assert.equal(tipOf(s.$("#ss-zoom-in")), mac ? "Zoom in (⌘+)" : "Zoom in (Ctrl++)");
    assert.equal(tipOf(s.$("#ss-zoom-out")), mac ? "Zoom out (⌘-)" : "Zoom out (Ctrl+-)");
    assert.equal(tipOf(s.$("#mc-zoom-in")), mac ? "Zoom in (⌘+ or ⌘+scroll)" : "Zoom in (Ctrl++ or Ctrl+scroll)");
    assert.equal(sc("Ctrl+Z"), mac ? "⌘Z" : "Ctrl+Z", "the platform is the default");
});

test("A18: element rows show the type once, the layer group only when it adds something, and the text", async () => {
    const s = await boot();
    ctrlK(s, s.doc.body);
    const detail = (label) => s.$$(".ss-pal__item").find((o) => o.querySelector(".ss-pal__label").textContent === label).querySelector(".ss-pal__detail").textContent;
    await typeQuery(s, "headline");
    assert.equal(detail("headline"), "Text · “Hi”");
    await typeQuery(s, "goal_bar");
    assert.equal(detail("goal_bar"), "Progress bar · Goal");
    pal(s).close();
});

test("T6: “When an alert is already playing” puts focus on the checked card, “Page title” on the title", async () => {
    const s = await boot();
    ctrlK(s, s.doc.body);
    await typeQuery(s, "already playing");
    assert.equal(rows(s)[0].label, "When an alert is already playing");
    await run(s);
    s.clock.tick(200);
    const a = s.doc.activeElement;
    assert.equal(a.getAttribute("role"), "radio");
    assert.ok(a.closest("#ss-gen-alert-cards"));
    assert.equal(a.getAttribute("aria-checked"), "true");
    shell(s).closeSettings();

    ctrlK(s, s.doc.body);
    await typeQuery(s, "page title");
    assert.equal(rows(s)[0].label, "Page title");
    assert.ok(!rows(s).some((x) => x.label === "Template title"));
    pal(s).close();
});

test("SC18: in Scenes the palette finds the scene's boxes and its settings", async () => {
    const s = await boot();
    s.$("#ss-root").classList.add("ss-root--containers");
    const calls = [];
    s.win.MycelianContainerEditor = {
        isDirty: () => false,
        boxes: () => [{ id: "s1", name: "alerts", sizing: "Fixed size", selected: false }, { id: "s2", name: "chat_box", sizing: "Fits its content", selected: false }],
        selectBox: (id) => calls.push(["box", id]),
        openSection: (k, field) => calls.push(["section", k, field || ""]),
    };
    ctrlK(s, s.doc.body);
    await typeQuery(s, "chat");
    assert.deepEqual([rows(s)[0].label, rows(s)[0].section], ["chat_box", "Boxes in this scene"]);
    await run(s);
    ctrlK(s, s.doc.body);
    await typeQuery(s, "background");
    assert.deepEqual([rows(s)[0].label, rows(s)[0].section], ["Scene background", "Settings"]);
    await run(s);
    ctrlK(s, s.doc.body);
    await typeQuery(s, "snap grid");
    await run(s);
    assert.deepEqual(plain(calls), [["box", "s2"], ["section", "canvas", "Background"], ["section", "canvas", "Snap grid (px)"]]);
});

test("VN6: template rows use the scene library's kind word (Alert / Overlay template) once it is known", async () => {
    const s = await boot();
    s.$("#ss-root").classList.add("ss-root--containers");
    const detail = (label) => {
        const row = s.$$(".ss-pal__item").find((o) => o.querySelector(".ss-pal__label").textContent === label);
        const d = row && row.querySelector(".ss-pal__detail");
        return d ? d.textContent : "";
    };
    ctrlK(s, s.doc.body);
    await typeQuery(s, "other");
    assert.equal(detail("other"), "Spore template", "not known yet");
    pal(s).close();
    s.win.MycelianContainerEditor = { isDirty: () => false, kindWord: (name) => (name === "other" ? "Alert" : "Template") };
    ctrlK(s, s.doc.body);
    await typeQuery(s, "other");
    assert.equal(detail("other"), "Alert template");
    pal(s).close();
    s.win.MycelianContainerEditor.kindWord = () => "Overlay";
    ctrlK(s, s.doc.body);
    await typeQuery(s, "overlay");
    assert.equal(detail("other"), "Overlay template", "the kind word finds it too");
    pal(s).close();
});

test("rules: New rule…, the Rules entry and the selected block's recipes open the Behavior tab", async () => {
    const s = await boot();
    s.select("headline");
    // Live data has left the Design tab: no section entry for it.
    ctrlK(s, s.doc.body);
    await typeQuery(s, "live data");
    assert.ok(!rows(s).some((x) => x.label === "Live data"), "no Design section called Live data");
    const rulesLabel = "Rules: make “headline” react to events";
    assert.equal(rows(s).filter((x) => x.label === rulesLabel).length, 1, "live data finds Rules");
    pal(s).close();
    // One Rules entry, not a second near-identical one going somewhere else (L20).
    ctrlK(s, s.doc.body);
    await typeQuery(s, "react");
    assert.equal(rows(s).filter((x) => /^Rules\b|react to events/.test(x.label)).length, 1);
    pal(s).close();
    // New rule… opens the rule window for the selected block.
    ctrlK(s, s.doc.body);
    await typeQuery(s, "new rule");
    assert.equal(rows(s)[0].label, "New rule…");
    await run(s);
    assert.equal(shell(s).activeInspectorTab(), "behavior");
    assert.ok(s.E.feedDialog && s.E.feedDialog.isNew && s.E.feedDialog.elId === "headline");
    s.E.closeFeedDialog();
    // The Rules entry lands on + New rule (no rules yet).
    shell(s).showInspectorTab("design");
    ctrlK(s, s.doc.body);
    await typeQuery(s, "rules");
    // VList-1: the row whose label starts with the typed word comes first, even though
    // "New rule…" was just used (a recent use) and has "rule" in its words.
    assert.equal(rows(s)[0].label, rulesLabel);
    assert.ok(rows(s)[0].active, "Enter runs the Rules row");
    await run(s);
    assert.equal(shell(s).activeInspectorTab(), "behavior");
    assert.equal(s.E.feedDialog, null, "no blank New rule window");
    assert.equal(s.doc.activeElement.textContent, "New rule");
    // New rule… then Cancel: focus goes back to the Behavior tab, never <body> (L1).
    ctrlK(s, s.doc.body);
    await typeQuery(s, "new rule");
    await run(s);
    assert.ok(s.E.feedDialog);
    s.E.requestCloseFeedDialog();
    await settle();
    assert.equal(s.E.feedDialog, null);
    assert.ok(s.doc.activeElement !== s.doc.body, "not <body>");
    assert.equal(s.doc.activeElement.textContent, "New rule");
    // Recipes are searchable by name and open filled in.
    shell(s).showInspectorTab("design");
    ctrlK(s, s.doc.body);
    await typeQuery(s, "latest follower");
    assert.ok(rows(s).find((x) => x.label === "Latest follower" && x.section === "Rule recipes"), "the text block's recipe, in its own section");
    while (!rows(s).find((x) => x.active && x.label === "Latest follower")) { key(s, "ArrowDown", {}, input(s)); }
    await run(s);
    assert.equal(shell(s).activeInspectorTab(), "behavior");
    assert.equal(s.E.feedDialog.work.label, "Latest follower");
    assert.equal(s.E.feedDialog.isNew, true);
    s.E.requestCloseFeedDialog();
    await settle();
    assert.ok(s.doc.activeElement !== s.doc.body, "a recipe's window closes back onto the Behavior tab");
    assert.equal(s.win.SporeStudioEditor.startRuleRecipe("nope"), false);
    // Nothing selected: "rules" / "live data" / "new rule" explain and lead to picking a block (L20/U8).
    s.E.deselectAll();
    for (const q of ["rules", "live data", "new rule"]) {
        ctrlK(s, s.doc.body);
        await typeQuery(s, q);
        assert.ok(rows(s).find((x) => x.label === "Rules: pick a block first"), q + " finds the hint");
        pal(s).close();
    }
    ctrlK(s, s.doc.body);
    await typeQuery(s, "rules");
    while (!rows(s).find((x) => x.active && x.label === "Rules: pick a block first")) { key(s, "ArrowDown", {}, input(s)); }
    await run(s);
    assert.ok(s.$("#ss-panel-layers").contains(s.doc.activeElement), "Layers opened to pick a block");
    // Legacy templates: no new rules and no recipes.
    const legacy = await bootEditor({ template: "follow" });
    assert.deepEqual(plain(legacy.win.SporeStudioEditor.ruleRecipes()), []);
    assert.equal(legacy.win.SporeStudioEditor.newRule(), false);
    const legacyRules = pal(legacy)._internals.collect().find((x) => x.id === "action:sel-behavior");
    assert.ok(!legacyRules || legacyRules.disabled, "a legacy block's Rules entry is off");
});
