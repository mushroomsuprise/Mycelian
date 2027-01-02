// Copyright (c) 2024-2026 Mycelian
// SPDX-License-Identifier: MIT
// assets/default_assets/spore_studio/studio_floatbar.js: the floating toolbar above the selected
// canvas block (which controls show per block type, when it hides, where it goes, and that its
// edits take the inspector's path: history, dirty state, inspector redraw), with the real editor.js.

import test from "node:test";
import assert from "node:assert/strict";
import { fire, plain } from "./helpers/env.mjs";
import { bootEditor, blankModel } from "./helpers/editor_env.mjs";

const TEXT_CONTROLS = ["Font", "Size", "Color", "Bold", "Italic", "Align left", "Align center", "Align right"];
const COMMON = ["Animate", "React to…", "Duplicate", "More actions"];

async function boot(opts = {}) {
    const s = await bootEditor(Object.assign({ template: "zz", models: { zz: blankModel("zz") } }, opts));
    const wrap = s.$("#ss-canvas-wrap");
    wrap._rect = { left: 0, top: 0, width: 1000, height: 600 };
    return s;
}
const F = (s) => s.win.SporeStudioFloatbar;
const bar = (s) => s.$("#ss-floatbar");
const labels = (s) => bar(s).querySelectorAll("[aria-label]").map((n) => n.getAttribute("aria-label"));
const ctl = (s, label) => bar(s).querySelector('[aria-label="' + label + '"]');
const nodeOf = (s, id) => s.$('#ss-stage .ss-element[data-spore-id="' + id + '"]');

/* Give the selected block a place on screen (the fake DOM has no layout) and update the bar. */
function place(s, rect = { left: 300, top: 200, width: 300, height: 60 }) {
    const el = s.E.selectedElement();
    const node = el && nodeOf(s, el.id);
    if (node) { node._rect = rect; }
    F(s).update();
    return node;
}

async function withText(opts) {
    const s = await boot(opts);
    const el = await s.add("text", 40, 40);
    place(s);
    return { s, el };
}

test("hidden with nothing selected; a text block gets the text controls and the common actions", async () => {
    const s = await boot();
    F(s).update();
    assert.equal(bar(s).hidden, true);
    assert.equal(F(s).hiddenReason(), "no-selection");
    s.E.state.defaultFonts[0].name = "Pretty Name Bold";  // what the server read from the font file
    const el = await s.add("text", 40, 40);
    place(s);
    assert.equal(bar(s).hidden, false, F(s).hiddenReason());
    assert.deepEqual(labels(s), TEXT_CONTROLS.concat(COMMON));
    assert.equal(bar(s).getAttribute("role"), "toolbar");
    // Every control has a tooltip and an accessible name.
    for (const n of bar(s).querySelectorAll("button, select, input")) {
        assert.ok(n.getAttribute("aria-label"), n.outerHTML);
        assert.ok(n.getAttribute("data-ss-tip"), n.getAttribute("aria-label"));
    }
    // The font list is the inspector's (/api/spore-studio/fonts).
    const fonts = s.E.state.defaultFonts.map((f) => f.filename);
    const opts = ctl(s, "Font").options.map((o) => o.value);
    for (const f of fonts) { assert.ok(opts.includes(f), f); }
    // Each shows the font's own name when the server read one, else its label.
    const want = s.E.state.defaultFonts.map((f) => String(f.name || f.label || f.filename));
    assert.equal(want[0], "Pretty Name Bold");
    assert.deepEqual(ctl(s, "Font").options.filter((o) => fonts.includes(o.value)).map((o) => o.textContent), want);
    assert.equal(ctl(s, "Size").value, String(el.props.font_size));
});

test("which controls show per block type: text-like blocks vs the rest", async () => {
    const s = await boot();
    const cases = { counter: true, marquee: true, data_display: true, clock: true, progress_bar: false, image: false, shape: false, divider: false, container: false };
    for (const [type, textLike] of Object.entries(cases)) {
        await s.add(type, 20, 20);
        place(s);
        assert.equal(bar(s).hidden, false, type + " " + F(s).hiddenReason());
        const got = labels(s);
        if (textLike) {
            assert.ok(got.includes("Font") && got.includes("Size"), type + ": " + got);
        } else {
            assert.deepEqual(got, COMMON, type);
        }
    }
    // A block without Align in its schema gets no align buttons (train_meter drops it).
    await s.add("train_meter", 20, 20);
    place(s);
    assert.ok(labels(s).includes("Font"));
    assert.ok(!labels(s).includes("Align left"), labels(s).join());
});

test("Bold, Italic, Align, font and size go through the inspector's path: history, dirty, inspector, canvas", async () => {
    const { s, el } = await withText({ innerWidth: 1920 });
    s.E.markSavedState();
    s.E.syncDirtyWithSaved();
    assert.equal(s.E.state.dirty, false);
    const before = s.E.state.history.length;

    ctl(s, "Bold").click();
    assert.equal(el.props.font_weight, "bold");
    assert.equal(s.E.state.dirty, true, "Unsaved changes");
    assert.equal(nodeOf(s, el.id).style.fontWeight, "bold", "canvas redrawn");
    const insBold = s.$("#ss-properties-host input[aria-label=Bold]");
    assert.equal(insBold.checked, true, "inspector redrawn");
    place(s);
    assert.equal(ctl(s, "Bold").getAttribute("aria-pressed"), "true");

    ctl(s, "Italic").click();
    ctl(s, "Align right").click();
    assert.equal(el.props.font_style, "italic");
    assert.equal(el.props.text_align, "right");
    place(s);
    assert.equal(ctl(s, "Align right").getAttribute("aria-pressed"), "true");
    assert.equal(ctl(s, "Align left").getAttribute("aria-pressed"), "false");

    const size = ctl(s, "Size");
    size.value = "72";
    fire(s.win, size, "change");
    assert.equal(el.props.font_size, 72);
    const font = ctl(s, "Font");
    const pick = s.E.state.defaultFonts[1].filename;
    font.value = pick;
    fire(s.win, font, "change");
    assert.equal(el.props.font_family, pick);

    s.clock.tick(300);   // pushHistoryDebounced, like the inspector fields
    assert.ok(s.E.state.history.length > before, "recorded in history");

    // Each click was its own action: undo takes them back one by one, and the bar follows.
    while (s.E.state.history.length > before) { s.E.undo(); }
    const now = s.E.selectedElement();
    assert.ok(!now.props.font_weight || now.props.font_weight === "normal", String(now.props.font_weight));
    assert.ok(now.props.font_size !== 72);
    place(s);
    assert.equal(ctl(s, "Bold").getAttribute("aria-pressed"), "false");
    assert.equal(ctl(s, "Size").value, String(now.props.font_size));
});

test("Bold toggles off again; an empty size clears it, like the inspector", async () => {
    const { s, el } = await withText();
    ctl(s, "Bold").click();
    place(s);
    ctl(s, "Bold").click();
    assert.equal(el.props.font_weight, "normal");
    const size = ctl(s, "Size");
    size.value = "";
    fire(s.win, size, "change");
    assert.equal(el.props.font_size, null, "empty clears it, as in the inspector");
});

test("a value changed elsewhere (inspector, undo) shows in the bar; a font not in the list is listed", async () => {
    const { s, el } = await withText();
    el.props.font_family = "Comic Sans MS";
    el.props.color = "#ff0000";
    s.E.renderStage();
    place(s);
    assert.equal(ctl(s, "Font").value, "Comic Sans MS");
    assert.equal(bar(s).querySelector(".ss-floatbar__color").__value, "#ff0000");
});

test("hidden while dragging, resizing or panning, in Scenes, under the settings sheet and other menus", async () => {
    const { s, el } = await withText();
    const node = nodeOf(s, el.id);
    const wrap = s.$("#ss-canvas-wrap");

    node.classList.add("ss-element--dragging");
    F(s).update();
    assert.equal(F(s).hiddenReason(), "interacting");
    node.classList.remove("ss-element--dragging");
    place(s);
    assert.equal(bar(s).hidden, false);

    wrap.classList.add("ss-canvas-wrap--panning");
    F(s).update();
    assert.equal(F(s).hiddenReason(), "interacting");
    wrap.classList.remove("ss-canvas-wrap--panning");

    // A primary press on the block that moves (any resize handle or drag) hides it until mouseup.
    fire(s.win, node, "mousedown", { button: 0, buttons: 1, clientX: 310, clientY: 210 });
    fire(s.win, s.doc, "mousemove", { buttons: 1, clientX: 330, clientY: 220 });
    assert.equal(bar(s).hidden, true);
    assert.equal(F(s).hiddenReason(), "interacting");
    fire(s.win, s.doc, "mouseup", { clientX: 330, clientY: 220 });
    place(s);
    assert.equal(bar(s).hidden, false, F(s).hiddenReason());

    // A plain click (no movement) never hides it.
    fire(s.win, node, "mousedown", { button: 0, buttons: 1, clientX: 310, clientY: 210 });
    fire(s.win, s.doc, "mousemove", { buttons: 1, clientX: 311, clientY: 211 });
    assert.equal(bar(s).hidden, false);
    fire(s.win, s.doc, "mouseup", {});

    s.win.SporeStudioShell.openSettings("general");
    place(s);
    assert.equal(F(s).hiddenReason(), "blocked");
    s.win.SporeStudioShell.closeSettings();
    place(s);
    assert.equal(bar(s).hidden, false);

    // Another menu (the topbar ⋯) hides it; the bar's own ⋯ menu does not.
    s.win.SporeStudioShell.menu(s.$("#ss-btn-more"), [{ label: "x", onSelect() {} }]);
    place(s);
    assert.equal(F(s).hiddenReason(), "blocked");
    s.win.SporeStudioShell.closeMenu();
    place(s);
    ctl(s, "More actions").click();
    assert.ok(s.win.SporeStudioShell.menuOpen());
    place(s);
    assert.equal(bar(s).hidden, false, F(s).hiddenReason());
    s.win.SporeStudioShell.closeMenu();

    s.win.SporeStudioShell.showHome();
    place(s);
    assert.equal(F(s).hiddenReason(), "blocked");
    s.win.SporeStudioShell.hideHome();

    s.$("#ss-root").classList.add("ss-root--containers");
    place(s);
    assert.equal(F(s).hiddenReason(), "scenes");
    s.$("#ss-root").classList.remove("ss-root--containers");
    place(s);
    assert.equal(bar(s).hidden, false);

    s.E.deselectAll();
    F(s).update();
    assert.equal(F(s).hiddenReason(), "no-selection");
});

test("placement: above, flipped below near the top, hidden off-screen or with no room", async () => {
    const { s } = await withText();
    const P = F(s)._placement;
    const area = { left: 0, top: 0, right: 1000, bottom: 600 };
    const r = (left, top, width, height) => ({ left, top, width, height, right: left + width, bottom: top + height });
    let at = P(r(300, 200, 300, 60), area, 400, 36);
    assert.equal(at.side, "above");
    assert.equal(at.top, 200 - 8 - 36);
    assert.equal(at.left, 450 - 200, "centred over the block");
    at = P(r(300, 20, 300, 60), area, 400, 36);
    assert.equal(at.side, "below");
    assert.equal(at.top, 88);
    // Kept inside the visible canvas.
    at = P(r(-100, 200, 150, 60), area, 400, 36);
    assert.equal(at.left, 6);
    at = P(r(950, 200, 150, 60), area, 400, 36);
    assert.equal(at.left, 1000 - 6 - 400);
    // Off-screen: hidden.
    assert.equal(P(r(300, 700, 100, 40), area, 400, 36), null);
    assert.equal(P(r(1200, 200, 100, 40), area, 400, 36), null);
    // Fills the view (CV12): pinned inside the top of the visible canvas rather than lost.
    at = P(r(0, 10, 1000, 580), area, 400, 36);
    assert.deepEqual(plain(at), { left: 300, top: 6, side: "inside" });
    // A canvas too short for the bar at all: hidden.
    assert.equal(P(r(0, 0, 1000, 40), { left: 0, top: 0, right: 1000, bottom: 40 }, 400, 36), null);

    // The real bar follows its block (zoom / scroll move the block's rect).
    bar(s)._rect = { left: 0, top: 0, width: 400, height: 36 };
    place(s, r(300, 20, 300, 60));
    assert.equal(F(s).side(), "below");
    place(s, r(300, 300, 300, 60));
    assert.equal(F(s).side(), "above");
    place(s, r(300, 900, 300, 60));
    assert.equal(F(s).hiddenReason(), "off-screen");
});

test("Animate and React to open the Motion and Behavior tabs; Duplicate copies and stays focused", async () => {
    const { s, el } = await withText();
    ctl(s, "Animate").click();
    assert.equal(s.win.SporeStudioShell.activeInspectorTab(), "motion");
    ctl(s, "React to…").click();
    assert.equal(s.win.SporeStudioShell.activeInspectorTab(), "behavior");
    const n = s.E.state.model.elements.length;
    const dup = ctl(s, "Duplicate");
    dup.focus();
    dup.click();
    assert.equal(s.E.state.model.elements.length, n + 1);
    assert.notEqual(s.E.state.selectedId, el.id);
    place(s);
    assert.equal(s.doc.activeElement && s.doc.activeElement.getAttribute("aria-label"), "Duplicate");
});

test("React to… lands on the first rule's Edit button, else + New rule", async () => {
    const { s, el } = await withText();
    ctl(s, "React to…").click();
    assert.equal(s.win.SporeStudioShell.activeInspectorTab(), "behavior");
    assert.equal(s.doc.activeElement.textContent, "New rule", "no rules yet: + New rule");
    el.data_feed = [{ id: "r1", source: { kind: "event", events: ["next_alert"] }, actions: [{ target: "set_text" }] }];
    s.E.renderBindings();
    s.win.SporeStudioShell.showInspectorTab("design");
    ctl(s, "React to…").click();
    assert.equal(s.win.SporeStudioShell.activeInspectorTab(), "behavior");
    assert.equal(s.doc.activeElement.closest("[data-feed-id]").getAttribute("data-feed-id"), "r1");
    assert.match(s.doc.activeElement.getAttribute("aria-label"), /^Edit/);
});

test("⋯ opens the editor's element menu when there is one, else Duplicate and Delete", async () => {
    const { s, el } = await withText();
    ctl(s, "More actions").click();
    // The real layer menu (Layers panel) is what the bar's menu button shows.
    assert.ok(s.$$(".ss-menu .ss-menu__label").map((n) => n.textContent).includes("Bring to front"));
    s.win.SporeStudioShell.closeMenu();
    // Without it, a fallback with Duplicate and Delete.
    s.win.SporeStudioEditor.elementMenuItems = undefined;
    s.select(el.id);
    place(s);
    ctl(s, "More actions").click();
    const items = s.$$(".ss-menu .ss-menu__label").map((n) => n.textContent);
    assert.deepEqual(items, ["Duplicate", "Delete"]);
    s.$$(".ss-menu .ss-menu__item")[1].click();
    assert.equal(s.E.state.model.elements.length, 0, "deleted");
    assert.equal(s.E.state.selectedId, null);
    s.E.undo();
    assert.equal(s.E.state.model.elements.length, 1, "undo brings it back");

    let asked = null;
    s.win.SporeStudioEditor.elementMenuItems = (id) => { asked = id; return [{ label: "Lock", onSelect() {} }]; };
    s.select(el.id);
    place(s);
    ctl(s, "More actions").click();
    assert.equal(asked, el.id);
    assert.deepEqual(s.$$(".ss-menu .ss-menu__label").map((n) => n.textContent), ["Lock"]);
});

test("Esc in the bar returns focus to the canvas and keeps the selection", async () => {
    const { s, el } = await withText();
    const b = ctl(s, "Bold");
    b.focus();
    fire(s.win, b, "keydown", { key: "Escape" });
    assert.equal(s.doc.activeElement, s.$("#ss-stage"));
    assert.equal(s.E.state.selectedId, el.id);
});

test("below 1366px the labels go (icon-only); wide windows show Animate and React to labels", async () => {
    const narrow = await withText({ innerWidth: 1280 });
    assert.ok(bar(narrow.s).classList.contains("ss-floatbar--compact"));
    assert.ok(bar(narrow.s).querySelectorAll(".ss-floatbar__label").every((l) => l.hidden));
    const wide = await withText({ innerWidth: 1920 });
    assert.ok(!bar(wide.s).classList.contains("ss-floatbar--compact"));
    assert.deepEqual(bar(wide.s).querySelectorAll(".ss-floatbar__label").filter((l) => !l.hidden).map((l) => l.textContent),
        ["Animate", "React to…"]);
});

test("legacy templates: nothing that can't apply (no text controls, Animate, React to or Duplicate)", async () => {
    const s = await boot({ template: "follow" });
    const el = s.E.state.model.elements.find((e) => e.position && e.position.x != null);
    assert.ok(el, "the legacy fixture has a block on the canvas");
    s.select(el.id);
    place(s);
    const got = bar(s).hidden ? [] : labels(s);
    for (const l of ["Font", "Animate", "React to…", "Duplicate"]) { assert.ok(!got.includes(l), l); }
    // The editor refuses prop edits on legacy elements.
    assert.equal(s.win.SporeStudioEditor.setElementProp(el.id, "font_weight", "bold"), false);
    // CV17: ⋯ lists only what applies, under a line that says why the rest isn't there.
    assert.equal(bar(s).hidden, false, F(s).hiddenReason());
    ctl(s, "More actions").click();
    const note = s.$(".ss-menu .ss-menu__note");
    assert.match(note.textContent, /wasn't made in Spore Studio/);
    assert.equal(s.$(".ss-menu").getAttribute("aria-describedby"), note.id);
    assert.deepEqual(s.$$(".ss-menu .ss-menu__item").map((b) => b.textContent.trim()), ["Hide in editor", "Lock"]);
});

test("CV11: with no alignment set, no align button is pressed (the inspector says \"(default)\")", async () => {
    const { s, el } = await withText();
    delete el.props.text_align;
    place(s);
    assert.deepEqual(["Align left", "Align center", "Align right"].map((l) => ctl(s, l).getAttribute("aria-pressed")),
        ["false", "false", "false"]);
    ctl(s, "Align center").click();
    place(s);
    assert.equal(ctl(s, "Align center").getAttribute("aria-pressed"), "true");
});

test("CV13: the canvas size pill hides while the bar sits on it", async () => {
    const { s } = await withText();
    const pill = s.$("#ss-stage-dims");
    pill._rect = { left: 300, top: 150, width: 80, height: 20 };
    bar(s)._rect = { left: 0, top: 0, width: 400, height: 36 };
    place(s, { left: 300, top: 200, width: 300, height: 60 });   // bar above: 156..192, over the pill
    assert.equal(F(s).side(), "above");
    assert.ok(pill.classList.contains("ss-stage-dims--covered"));
    place(s, { left: 300, top: 400, width: 300, height: 60 });
    assert.ok(!pill.classList.contains("ss-stage-dims--covered"));
    place(s, { left: 300, top: 200, width: 300, height: 60 });
    s.select(null);
    F(s).update();
    assert.ok(!pill.classList.contains("ss-stage-dims--covered"), "shows again when the bar goes");
});

/* Type in a field without leaving it; a browser fires change when it then loses focus. */
function typeIn(s, field, value) {
    let typed = true;
    field.addEventListener("blur", () => { if (typed) { typed = false; field.dispatchEvent(new s.win.Event("change", { bubbles: true })); } });
    field.focus();
    field.value = value;
    field.dispatchEvent(new s.win.Event("input", { bubbles: true }));
}

test("a typed size goes to the block it was typed for, also when another block is clicked next", async () => {
    const { s, el: a } = await withText();
    const b = await s.add("text", 400, 40);
    s.select(a.id);
    place(s);
    const before = b.props.font_size;
    typeIn(s, ctl(s, "Size"), "80");
    fire(s.win, nodeOf(s, b.id), "mousedown", { button: 0, buttons: 1, clientX: 410, clientY: 50 });
    fire(s.win, s.doc, "mouseup", { button: 0, clientX: 410, clientY: 50 });
    assert.equal(s.E.state.selectedId, b.id);
    assert.deepEqual([a.props.font_size, b.props.font_size], [80, before]);
    // The selection can also change without a press (a file dropped on the canvas).
    place(s);
    typeIn(s, ctl(s, "Size"), "44");
    s.E.state.selectedId = a.id;
    ctl(s, "Size").dispatchEvent(new s.win.Event("change", { bubbles: true }));
    assert.deepEqual([a.props.font_size, b.props.font_size], [80, 44]);
});

test("a toolbar button first saves what is being typed in the inspector or the size box", async () => {
    const { s, el } = await withText();
    const click = (label) => { const n = ctl(s, label); fire(s.win, n, "mousedown", { button: 0 }); n.click(); };
    typeIn(s, s.$("#ss-properties-host textarea"), "Typed");
    click("Bold");
    assert.deepEqual([el.props.text, el.props.font_weight], ["Typed", "bold"]);
    place(s);
    typeIn(s, ctl(s, "Size"), "72");
    click("Duplicate");
    const copy = s.E.selectedElement();
    assert.notEqual(copy.id, el.id);
    assert.deepEqual([el.props.font_size, copy.props.font_size], [72, 72]);
});
