// Copyright (c) 2024-2026 Mycelian
// SPDX-License-Identifier: MIT
// Spore Studio Layers panel (editor.js renderOutline + the "Layers panel (Studio)" block):
// stacking order (z-order) operations, drag to reorder / nest, editor-only hide and lock
// (kept in ui-prefs, never in the model), inline rename, the element context menu and its
// keyboard shortcuts.

import test from "node:test";
import assert from "node:assert/strict";
import { fire, plain, settle } from "./helpers/env.mjs";
import { bootEditor, blankModel } from "./helpers/editor_env.mjs";

const LAYER_KEY = "mycelian-spore-layer-state";

// box (container) holding a and b, then a top-level shape "top". Model order = back to front.
function stackModel(name = "zz", extra = {}) {
    return blankModel(name, Object.assign({
        elements: [
            { id: "box", type: "container", category: "Main", position: { x: 10, y: 10 }, size: { w: 300, h: 200 }, props: {}, bindings: [] },
            { id: "a", type: "text", category: "Main", parent_id: "box", position: { x: 5, y: 5 }, size: { w: 100, h: 30 }, props: { text: "A" }, bindings: [] },
            { id: "b", type: "text", category: "Main", parent_id: "box", position: { x: 5, y: 50 }, size: { w: 100, h: 30 }, props: { text: "B" }, bindings: [] },
            { id: "top", type: "shape", category: "Deco", position: { x: 400, y: 10 }, size: { w: 50, h: 50 }, props: {}, bindings: [] },
        ],
    }, extra));
}

async function boot(opts = {}) {
    const models = Object.assign({ zz: stackModel() }, opts.models || {});
    return bootEditor(Object.assign({ template: "zz" }, opts, { models }));
}

// Copied into this realm: the editor's arrays come from the fake window's realm.
const ids = (s) => [...s.E.state.model.elements.map((e) => e.id)];
const rows = (s) => [...s.$$("#ss-outline-list .ss-outline-row").map((r) => r.getAttribute("data-layer-id"))];
const childIds = (n) => [...n.children].filter((c) => c.classList.contains("ss-element")).map((c) => c.dataset.sporeId);
const row = (s, id) => s.$('#ss-outline-list .ss-outline-row[data-layer-id="' + id + '"]');
const node = (s, id) => s.$('#ss-stage .ss-element[data-spore-id="' + id + '"]');
const key = (s, k, init = {}, target) => fire(s.win, target || s.doc.body, "keydown", Object.assign({ key: k }, init));

function menuItems(s) {
    return s.$$(".ss-menu .ss-menu__item").map((b) => (b.disabled ? "-" : "+") + b.querySelector(".ss-menu__label").textContent);
}

/* ------------------------------------------------------------------ z-order */

test("Layers lists the true stacking order, front first, with a layer-group chip; children under their container", async () => {
    const s = await boot();
    // top is the front-most top-level block, then box with its children front-most first (b then a).
    assert.deepEqual(rows(s), ["top", "box", "b", "a"]);
    assert.equal(s.$$("#ss-outline-list .ss-outline-group__head").length, 0, "no group headings");
    assert.equal(row(s, "top").querySelector(".ss-outline-row__group").textContent, "Deco");
    assert.equal(row(s, "box").querySelector(".ss-outline-row__group").textContent, "Main");
    assert.equal(row(s, "a").querySelector(".ss-outline-row__group"), null, "nested rows go with their container");
    assert.equal(row(s, "a").getAttribute("data-layer-depth"), "1");
    assert.match(s.$("#ss-outline-list .ss-layers-hint").textContent, /Higher in the list is in front/);
    // Bring to front puts the row at the top (L1: it used to drop to the bottom with its group).
    s.E.bringToFront("box");
    assert.deepEqual(rows(s), ["box", "b", "a", "top"]);
    s.E.sendToBack("box");
    assert.deepEqual(rows(s), ["top", "box", "b", "a"]);
});

test("Group by layer group: a remembered switch; groups go front to back and the hint says what order means", async () => {
    const s = await boot();
    const toggle = s.$("#ss-layers-grouped");
    assert.ok(toggle && !toggle.checked);
    toggle.checked = true;
    fire(s.win, toggle, "change");
    assert.equal(s.win.SporeUiPrefs.get("mycelian-spore-layers-grouped"), "1");
    assert.ok(s.$("#ss-layers-grouped").checked);
    assert.ok(s.doc.activeElement === s.$("#ss-layers-grouped"), "focus stays on the switch");
    // Deco holds the front-most block, so it comes first.
    assert.deepEqual(s.$$("#ss-outline-list .ss-outline-group__name").map((h) => h.textContent), ["Deco", "Main"]);
    assert.deepEqual(rows(s), ["top", "box", "b", "a"]);
    assert.match(s.$("#ss-outline-list .ss-layers-hint").textContent, /Within a group, higher is in front/);
    assert.equal(row(s, "box").querySelector(".ss-outline-row__type").textContent, "Container");
    s.E.bringToFront("box");
    assert.deepEqual(s.$$("#ss-outline-list .ss-outline-group__name").map((h) => h.textContent), ["Main", "Deco"]);
    assert.deepEqual(rows(s), ["box", "b", "a", "top"]);
    s.clock.tick(1000);
    await settle();
    assert.equal(s.uiPrefs["mycelian-spore-layers-grouped"], "1", "kept in the server's ui-prefs");
    // it comes back from the server copy
    const s2 = await boot({ uiPrefs: { "mycelian-spore-layers-grouped": "1" } });
    assert.equal(s2.$$("#ss-outline-list .ss-outline-group__head").length, 2);
    s.E.setLayersGrouped(false);
    assert.equal(s.win.SporeUiPrefs.get("mycelian-spore-layers-grouped"), null);
    assert.equal(s.$$("#ss-outline-list .ss-outline-group__head").length, 0);
});

test("dragging a row to the top of the stacking list brings it to the front, in one undo step", async () => {
    const s = await boot();
    layoutRows(s);
    // rows: top 40, box 70, b 100, a 130 (no headings)
    const h = s.E.state.history.length;
    fire(s.win, row(s, "box"), "mousedown", { button: 0, buttons: 1, clientX: 50, clientY: 85 });
    fire(s.win, s.doc, "mousemove", { buttons: 1, clientX: 50, clientY: 60 });
    fire(s.win, s.doc, "mousemove", { buttons: 1, clientX: 50, clientY: 42 });
    fire(s.win, s.doc, "mouseup", { clientX: 50, clientY: 42 });
    s.clock.tick(0);
    assert.deepEqual(ids(s), ["top", "box", "a", "b"], "box is now in front of top");
    assert.deepEqual(rows(s), ["box", "b", "a", "top"]);
    assert.equal(s.E.elementByIdFromModel("box").category, "Main", "its layer group stays");
    assert.equal(s.E.state.history.length, h + 1);
    s.E.undo();
    assert.deepEqual(ids(s), ["box", "a", "b", "top"]);
});

test("bring forward / send backward / to front / to back reorder siblings only, with undo", async () => {
    const s = await boot();
    const E = s.E;
    assert.equal(E.bringForward("a"), true);
    assert.deepEqual(ids(s), ["box", "b", "a", "top"]);
    assert.equal(E.bringForward("a"), false, "already the front-most child of box");
    assert.equal(E.bringToFront("a"), false);
    assert.equal(E.sendToBack("a"), true);
    assert.deepEqual(ids(s), ["box", "a", "b", "top"]);
    assert.equal(E.sendBackward("a"), false);
    // a top-level element moves among the top-level ones and takes its subtree along
    assert.equal(E.bringToFront("box"), true);
    assert.deepEqual(ids(s), ["top", "box", "a", "b"]);
    assert.equal(E.sendBackward("box"), true);
    assert.deepEqual(ids(s), ["box", "a", "b", "top"]);
    // canvas stacking (DOM order) follows
    assert.deepEqual(childIds(s.$("#ss-stage")), ["box", "top"]);
    E.bringForward("a");
    assert.deepEqual(childIds(node(s, "box")), ["b", "a"]);
    assert.ok(E.state.dirty);
    E.undo();
    assert.deepEqual(ids(s), ["box", "a", "b", "top"]);
    E.redo();
    assert.deepEqual(ids(s), ["box", "b", "a", "top"]);
    // the save sends the new order
    s.$("#ss-btn-save").click();
    await settle();
    assert.deepEqual(s.saved.at(-1).model.elements.map((e) => e.id), ["box", "b", "a", "top"]);
});

test("legacy templates keep their order: z-order refuses and says why", async () => {
    const s = await bootEditor({ template: "follow" });
    const before = ids(s);
    assert.equal(s.E.bringToFront(before[0]), false);
    assert.deepEqual(ids(s), before);
    assert.match(s.toast(), /keep their own order/);
});

/* ------------------------------------------------------------------ moving / drag */

test("moveLayer nests (keeping the canvas spot), un-nests into a category, refuses cycles", async () => {
    const s = await boot();
    const E = s.E;
    const topBefore = plain(E.layoutPointOnStage(E.elementByIdFromModel("top")));
    assert.equal(E.moveLayer("top", { parent: "box", ref: null, where: "front" }), true);
    const top = E.elementByIdFromModel("top");
    assert.equal(top.parent_id, "box");
    assert.deepEqual(ids(s), ["box", "a", "b", "top"]);
    assert.deepEqual(plain(E.layoutPointOnStage(top)), topBefore, "same place on the canvas");
    assert.equal(E.state.selectedId, "top");
    // behind a, back at the top level of category "Elsewhere"
    assert.equal(E.moveLayer("top", { parent: null, ref: "box", where: "behind", cat: "Elsewhere" }), true);
    assert.equal(top.parent_id, undefined);
    assert.equal(top.category, "Elsewhere");
    assert.deepEqual(ids(s), ["top", "box", "a", "b"]);
    // into its own subtree / next to itself: nothing happens
    assert.equal(E.moveLayer("box", { parent: "box" }), false);
    assert.equal(E.moveLayer("box", { parent: null, ref: "a", where: "front" }), false);
    // a no-op move adds no history entry
    const h = E.state.history.length;
    assert.equal(E.moveLayer("top", { parent: null, ref: "box", where: "behind", cat: "Elsewhere" }), false);
    assert.equal(E.state.history.length, h);
    E.undo();
    assert.deepEqual(ids(s), ["box", "a", "b", "top"]);
    assert.equal(E.elementByIdFromModel("top").parent_id, "box");
});

function layoutRows(s) {
    const host = s.$("#ss-outline-list");
    host._rect = { left: 0, top: 0, width: 300, height: 600 };
    let y = 40;
    for (const n of s.$$("#ss-outline-list .ss-outline-group__head, #ss-outline-list .ss-outline-row")) {
        n._rect = { left: 0, top: y, width: 300, height: 30 };
        y += 30;
    }
}

test("dragging a row with the mouse shows a drop line and reorders on release", async () => {
    const s = await boot();
    layoutRows(s);
    // rows: head Main 40, box 70, b 100, a 130, head Deco 160, top 190
    fire(s.win, row(s, "a"), "mousedown", { button: 0, buttons: 1, clientX: 50, clientY: 145 });
    fire(s.win, s.doc, "mousemove", { buttons: 1, clientX: 50, clientY: 120 });
    fire(s.win, s.doc, "mousemove", { buttons: 1, clientX: 50, clientY: 103 });
    const line = s.$("#ss-outline-list .ss-layers-drop-line");
    assert.ok(line && !line.hidden, "drop indicator shows");
    assert.ok(row(s, "a").classList.contains("is-dragging"));
    fire(s.win, s.doc, "mouseup", { clientX: 50, clientY: 103 });
    s.clock.tick(0);
    // above b = in front of b
    assert.deepEqual(ids(s), ["box", "b", "a", "top"]);
    assert.equal(s.$("#ss-outline-list .ss-layers-drop-line"), null);

    // over the middle of the container row: nests
    layoutRows(s);
    fire(s.win, row(s, "top"), "mousedown", { button: 0, buttons: 1, clientX: 50, clientY: 205 });
    fire(s.win, s.doc, "mousemove", { buttons: 1, clientX: 50, clientY: 150 });
    fire(s.win, s.doc, "mousemove", { buttons: 1, clientX: 50, clientY: 85 });
    assert.ok(row(s, "box").classList.contains("is-drop-into"));
    fire(s.win, s.doc, "mouseup", { clientX: 50, clientY: 85 });
    s.clock.tick(0);
    assert.equal(s.E.elementByIdFromModel("top").parent_id, "box");

    // Esc cancels; a press that doesn't move is just a click (selects)
    layoutRows(s);
    const before = ids(s);
    fire(s.win, row(s, "a"), "mousedown", { button: 0, buttons: 1, clientX: 50, clientY: 0 });
    fire(s.win, s.doc, "mousemove", { buttons: 1, clientX: 50, clientY: 300 });
    key(s, "Escape");
    fire(s.win, s.doc, "mouseup", { clientX: 50, clientY: 300 });
    assert.deepEqual(ids(s), before);
});

/* ------------------------------------------------------------------ hide / lock */

test("hide and lock are editor-only: canvas classes, ui-prefs, never the saved model", async () => {
    const s = await boot();
    const E = s.E;
    assert.equal(E.setLocked("box", true), true);
    assert.equal(E.isLocked("box"), true);
    assert.equal(E.isLocked("a"), false, "own flag only");
    assert.ok(node(s, "box").classList.contains("ss-element--locked"));
    assert.ok(node(s, "a").classList.contains("ss-element--locked"), "a locked container locks what is inside");
    assert.ok(!node(s, "top").classList.contains("ss-element--locked"));
    E.setEditorHidden("top", true);
    assert.ok(node(s, "top").classList.contains("ss-element--editor-hidden"));
    assert.ok(row(s, "top").classList.contains("is-editor-hidden"));
    assert.ok(row(s, "a").classList.contains("is-locked-inherited"));
    assert.equal(row(s, "box").querySelector(".ss-layer-btn--lock").getAttribute("aria-pressed"), "true");
    assert.equal(E.state.dirty, false, "not a template change");
    assert.deepEqual(JSON.parse(s.win.SporeUiPrefs.get(LAYER_KEY)), { zz: { l: ["box"], h: ["top"] } });
    s.clock.tick(1000);
    await settle();
    assert.deepEqual(JSON.parse(s.uiPrefs[LAYER_KEY]), { zz: { l: ["box"], h: ["top"] } }, "sent to the server copy");
    // nothing of it in the model or the save
    E.state.model.title = "x";
    E.setDirty(true);
    s.$("#ss-btn-save").click();
    await settle();
    const sent = JSON.stringify(s.saved.at(-1));
    assert.ok(!/locked|editor.hidden|layer-state/.test(sent), sent.slice(0, 200));
    // arrow keys don't move a locked block
    s.select("a");
    const pos = plain(E.elementByIdFromModel("a").position);
    key(s, "ArrowRight");
    assert.deepEqual(plain(E.elementByIdFromModel("a").position), pos);
    assert.match(s.toast(), /locked/);
    // the eye / lock buttons toggle
    row(s, "top").querySelector(".ss-layer-btn--hide").click();
    assert.equal(E.isEditorHidden("top"), false);
    row(s, "box").querySelector(".ss-layer-btn--lock").click();
    assert.equal(E.isLocked("box"), false);
    assert.equal(s.win.SporeUiPrefs.get(LAYER_KEY), null, "empty state removes the pref");
    assert.equal(s.$$("#ss-stage .ss-element--locked, #ss-stage .ss-element--editor-hidden").length, 0);
});

test("hide / lock come back from the server prefs on load, per template, and follow a rename", async () => {
    const s = await boot({ uiPrefs: { [LAYER_KEY]: JSON.stringify({ zz: { l: ["a"], h: ["top", "gone"] }, other: { l: ["x"] } }) } });
    assert.ok(node(s, "a").classList.contains("ss-element--locked"));
    assert.ok(node(s, "top").classList.contains("ss-element--editor-hidden"));
    assert.ok(!node(s, "b").classList.contains("ss-element--locked"));
    // a rename keeps the flags; deleted ids are dropped on the next write; other templates stay
    s.E.renameElementId(s.E.elementByIdFromModel("a"), "alpha");
    const st = JSON.parse(s.win.SporeUiPrefs.get(LAYER_KEY));
    assert.deepEqual(st.zz, { l: ["alpha"], h: ["top"] });
    assert.deepEqual(st.other, { l: ["x"] });
    assert.ok(s.E.isLocked("alpha"));
});

test("the layer state stays under the server's 2000-character limit (oldest templates go first)", async () => {
    const big = {};
    for (let i = 0; i < 40; i++) { big["template_" + i] = { h: ["element_number_" + i, "another_element_" + i] }; }
    const s = await boot({ uiPrefs: { [LAYER_KEY]: JSON.stringify(big) } });
    s.E.setLocked("box", true);
    const raw = s.win.SporeUiPrefs.get(LAYER_KEY);
    assert.ok(JSON.stringify(raw).length <= 2000, String(JSON.stringify(raw).length));
    const st = JSON.parse(raw);
    assert.deepEqual(st.zz, { l: ["box"] });
    assert.ok(!("template_0" in st) && "template_39" in st);
});

/* ------------------------------------------------------------------ rename */

test("rename from Layers: double-click, Enter renames with refs; duplicates keep the field open; Esc cancels", async () => {
    const s = await boot();
    const E = s.E;
    // something that refers to b by id
    E.elementByIdFromModel("a").bindings = [{ event: "x", actions: [{ type: "show", element_id: "b" }] }];
    row(s, "b").focus(); // a real press focuses the row first
    fire(s.win, row(s, "b"), "dblclick");
    let input = s.$("#ss-outline-list .ss-layer-rename");
    assert.ok(input, "rename field");
    assert.ok(s.doc.activeElement === input);
    assert.equal(input.value, "b");
    input.value = "goal bar";
    fire(s.win, input, "input");
    fire(s.win, input, "keydown", { key: "Enter" });
    assert.ok(E.elementByIdFromModel("goal_bar"));
    assert.equal(E.elementByIdFromModel("a").bindings[0].actions[0].element_id, "goal_bar");
    assert.equal(s.$("#ss-outline-list .ss-layer-rename"), null);
    assert.match(s.toast(), /goal_bar/);
    assert.ok(s.doc.activeElement === row(s, "goal_bar"), "back on its row");
    // duplicate: refused, the field stays open with what was typed
    E.beginRename("top");
    input = s.$("#ss-outline-list .ss-layer-rename");
    input.value = "box";
    fire(s.win, input, "input");
    fire(s.win, input, "keydown", { key: "Enter" });
    assert.ok(E.elementByIdFromModel("top"));
    assert.match(s.toast(), /already taken/);
    input = s.$("#ss-outline-list .ss-layer-rename");
    assert.ok(input && input.value === "box");
    // a re-render keeps the field and what was typed
    E.renderOutline();
    assert.equal(s.$("#ss-outline-list .ss-layer-rename").value, "box");
    fire(s.win, s.$("#ss-outline-list .ss-layer-rename"), "keydown", { key: "Escape" });
    assert.equal(s.$("#ss-outline-list .ss-layer-rename"), null);
    assert.ok(E.elementByIdFromModel("top"));
    // undo brings the old id back
    E.undo();
    assert.ok(E.elementByIdFromModel("b"));
    // the inspector ID field uses the same rename
    s.select("top");
    const idInput = s.$$("#ss-properties-host input").find((i) => i.value === "top");
    idInput.value = "box";
    fire(s.win, idInput, "change");
    assert.ok(E.elementByIdFromModel("top"), "inspector refuses the duplicate too");
    // legacy: rename refused
    const l = await bootEditor({ template: "follow" });
    assert.equal(l.E.beginRename(l.E.state.model.elements[0].id), false);
});

/* ------------------------------------------------------------------ context menu */

test("element menu items and disabled states", async () => {
    const s = await boot();
    const labels = (id) => [...s.E.elementMenuItems(id).filter((i) => i !== "-").map((i) => (i.disabled ? "-" : "+") + i.label)];
    assert.deepEqual(labels("a"), ["+Duplicate", "+Copy", "+Cut", "+Copy style", "+Scale…", "+Put in a container", "+Bring forward", "-Send backward", "+Bring to front", "-Send to back",
        "+Hide in editor", "+Lock", "+Rename…", "+Delete"]);
    assert.deepEqual(labels("b").slice(6, 10), ["-Bring forward", "+Send backward", "-Bring to front", "+Send to back"]);
    s.E.setLocked("b", true);
    s.E.setEditorHidden("b", true);
    assert.ok(labels("b").includes("+Unlock") && labels("b").includes("+Show in editor"));
    const del = s.E.elementMenuItems("a").find((i) => i && i.label === "Delete");
    assert.equal(del.danger, true);
    assert.equal(s.E.elementMenuItems("nope").length, 0);
    // a container with one child: nothing to move past
    const one = s.E.elementMenuItems("box").find((i) => i && i.label === "Bring forward");
    assert.equal(one.disabled, false);
    const l = await bootEditor({ template: "follow" });
    // Legacy (CV17): only what applies, under a note saying why the rest isn't there.
    const ll = l.E.elementMenuItems(l.E.state.model.elements[0].id);
    assert.match(ll[0].note, /wasn't made in Spore Studio/);
    assert.deepEqual([...ll.slice(1).map((i) => i.label)], ["Hide in editor", "Lock"]);
});

test("right-click on a layer row or a canvas block opens the menu; picking runs the action", async () => {
    const s = await boot();
    const ev = fire(s.win, row(s, "a"), "contextmenu", { clientX: 20, clientY: 20 });
    assert.ok(ev.defaultPrevented, "no browser menu");
    assert.equal(s.E.state.selectedId, "a");
    assert.equal(menuItems(s).length, 14);
    assert.equal(row(s, "a").getAttribute("aria-expanded"), "true", "anchored on the row");
    s.$$(".ss-menu .ss-menu__item").find((b) => b.textContent.includes("Bring to front")).click();
    assert.deepEqual(ids(s), ["box", "b", "a", "top"]);
    assert.equal(s.$(".ss-menu"), null);
    s.clock.tick(500);
    // canvas
    const cev = fire(s.win, node(s, "top"), "contextmenu", { clientX: 420, clientY: 30 });
    assert.ok(cev.defaultPrevented);
    assert.equal(s.E.state.selectedId, "top");
    s.$$(".ss-menu .ss-menu__item").find((b) => b.textContent.includes("Lock")).click();
    assert.ok(s.E.isLocked("top"));
    s.clock.tick(500);
    // empty canvas: a small canvas menu instead of the browser's own
    const sev = fire(s.win, s.$("#ss-stage"), "contextmenu", { clientX: 700, clientY: 300 });
    assert.ok(sev.defaultPrevented);
    assert.deepEqual(menuItems(s), ["+Add a block…", "+Scale template…", "+Zoom to fit", "+Zoom to 100%"]);
    s.$$(".ss-menu .ss-menu__item").find((b) => b.textContent.includes("Add a block")).click();
    assert.equal(window_shell(s).activePanel(), "add");
    assert.equal(s.$(".ss-menu"), null);
    s.clock.tick(500);
    // the grey area around the canvas too
    const wev = fire(s.win, s.$("#ss-canvas-wrap"), "contextmenu", { clientX: 5, clientY: 5 });
    assert.ok(wev.defaultPrevented);
    s.$$(".ss-menu .ss-menu__item").find((b) => b.textContent.includes("Zoom to 100%")).click();
    assert.equal(s.E.canvasZoom(), 1);
    assert.ok(s.doc.activeElement !== s.doc.body, "focus goes to the canvas, not nowhere");
    s.clock.tick(500);
    // Rename… opens the rename field; Delete removes
    fire(s.win, row(s, "b"), "contextmenu", {});
    s.$$(".ss-menu .ss-menu__item").find((b) => b.textContent.includes("Rename")).click();
    assert.ok(s.$("#ss-outline-list .ss-layer-rename"));
    fire(s.win, s.$("#ss-outline-list .ss-layer-rename"), "keydown", { key: "Escape" });
    s.clock.tick(500);
    fire(s.win, row(s, "b"), "contextmenu", {});
    s.$$(".ss-menu .ss-menu__item").find((b) => b.textContent.includes("Delete")).click();
    assert.ok(!s.E.elementByIdFromModel("b"));
    assert.equal(s.E.state.selectedId, "a", "from a row, the next row is selected, like the Delete key");
    s.E.undo();
    assert.ok(s.E.elementByIdFromModel("b"));
});

/* ------------------------------------------------------------------ shortcuts */

test("Ctrl/Cmd+] [ (Alt: front/back) by physical key, F2, Shift+F10; ignored while typing or with a menu open", async () => {
    const s = await boot();
    s.select("a");
    assert.ok(key(s, "]", { code: "BracketRight", ctrlKey: true }).defaultPrevented);
    assert.deepEqual(ids(s), ["box", "b", "a", "top"]);
    key(s, "[", { code: "BracketLeft", metaKey: true });
    assert.deepEqual(ids(s), ["box", "a", "b", "top"]);
    // macOS: Option changes ev.key (“ and ‘), the code stays
    s.select("box");
    key(s, "‘", { code: "BracketRight", metaKey: true, altKey: true });
    assert.deepEqual(ids(s), ["top", "box", "a", "b"]);
    key(s, "“", { code: "BracketLeft", ctrlKey: true, altKey: true });
    assert.deepEqual(ids(s), ["box", "a", "b", "top"]);
    // typing: nothing
    const inp = s.doc.createElement("input");
    s.$("#ss-properties-host").appendChild(inp);
    inp.focus();
    key(s, "]", { code: "BracketRight", ctrlKey: true }, inp);
    key(s, "F2", {}, inp);
    assert.deepEqual(ids(s), ["box", "a", "b", "top"]);
    assert.equal(s.$("#ss-outline-list .ss-layer-rename"), null);
    inp.remove();
    // F2 renames the selection in Layers (and opens the panel)
    window_shell(s).openPanel("add");
    key(s, "F2");
    assert.ok(s.$("#ss-outline-list .ss-layer-rename"));
    assert.equal(window_shell(s).activePanel(), "layers");
    fire(s.win, s.$("#ss-outline-list .ss-layer-rename"), "keydown", { key: "Escape" });
    // Shift+F10 on the canvas opens the menu; while it is open the layer keys do nothing
    s.doc.activeElement.blur && s.doc.activeElement.blur();
    assert.ok(key(s, "F10", { shiftKey: true }).defaultPrevented);
    assert.ok(s.$(".ss-menu"));
    const before = ids(s);
    key(s, "]", { code: "BracketRight", ctrlKey: true });
    assert.deepEqual(ids(s), before);
    key(s, "Escape", {}, s.doc.activeElement);
    assert.equal(s.$(".ss-menu"), null);
    // no selection: nothing
    s.select(null);
    key(s, "]", { code: "BracketRight", ctrlKey: true });
    key(s, "F2");
    assert.deepEqual(ids(s), before);
    assert.equal(s.$("#ss-outline-list .ss-layer-rename"), null);
});

test("keys on a focused layer row act on that row: menu key, F2, Ctrl+], Delete, Ctrl+D", async () => {
    const s = await boot();
    s.select("top");
    const r = row(s, "a");
    r.focus();
    key(s, "]", { code: "BracketRight", ctrlKey: true }, r);
    assert.deepEqual(ids(s), ["box", "b", "a", "top"], "the row's element, not the selection");
    assert.ok(s.doc.activeElement === row(s, "a"), "focus stays on the row");
    key(s, "ContextMenu", {}, row(s, "a"));
    assert.ok(s.$(".ss-menu"));
    assert.equal(s.E.state.selectedId, "a");
    key(s, "Escape", {}, s.doc.activeElement);
    assert.ok(s.doc.activeElement === row(s, "a"), "Esc returns to the row");
    key(s, "F2", {}, row(s, "a"));
    assert.ok(s.$('#ss-outline-list .ss-outline-row[data-layer-id="a"] .ss-layer-rename'));
    fire(s.win, s.$("#ss-outline-list .ss-layer-rename"), "keydown", { key: "Escape" });
    const n = ids(s).length;
    key(s, "d", { ctrlKey: true }, row(s, "a"));
    assert.equal(ids(s).length, n + 1);
    const copy = s.E.state.selectedId;
    key(s, "Delete", {}, row(s, copy));
    assert.equal(ids(s).length, n);
    assert.ok(s.E.state.selectedId, "a neighbour is selected next");
    // Space / Enter still select
    key(s, "Enter", {}, row(s, "top"));
    assert.equal(s.E.state.selectedId, "top");
});

test("the + on a layer group opens the Add panel with that group next; the facade exposes the layer API", async () => {
    const s = await boot();
    window_shell(s).openPanel("layers");
    s.E.setLayersGrouped(true);
    s.$('#ss-outline-list .ss-outline-group[data-layer-cat="Deco"] .ss-outline-group__add').click();
    assert.equal(window_shell(s).activePanel(), "add");
    assert.equal(s.E.state.pendingCategory, "Deco");
    assert.match(s.$(".ss-addp-hint").textContent, /add it to “Deco”/);
    const api = s.win.SporeStudioEditor;
    for (const k of ["elementMenuItems", "bringForward", "sendBackward", "bringToFront", "sendToBack",
        "setLocked", "isLocked", "setEditorHidden", "isEditorHidden", "beginRename"]) {
        assert.equal(typeof api[k], "function", k);
    }
    // the next block lands in that group, whatever is selected (L2), and only that one
    s.select("a");
    s.win.SporeStudioEditor.addBlock("text");
    assert.equal(s.E.selectedElement().category, "Deco");
    assert.equal(s.E.state.pendingCategory, null);
    assert.match(s.$(".ss-addp-hint").textContent, /^Click a block to add it, or drag/);
    s.win.SporeStudioEditor.addBlock("counter");
    assert.equal(s.E.selectedElement().category, "Counter");
    // leaving the Add panel forgets an unused +
    window_shell(s).openPanel("layers");
    s.$('#ss-outline-list .ss-outline-group[data-layer-cat="Main"] .ss-outline-group__add').click();
    assert.equal(s.E.state.pendingCategory, "Main");
    window_shell(s).openPanel("media");
    assert.equal(s.E.state.pendingCategory, null);
});

/* ------------------------------------------------------------------ QA fixes */

test("hide and lock are undo steps that never make the template unsaved (L8)", async () => {
    const s = await boot();
    const E = s.E;
    E.bringForward("a");
    const h = E.state.history.length;
    E.setEditorHidden("top", true);
    assert.equal(E.state.history.length, h + 1);
    assert.ok(E.isEditorHidden("top"));
    E.undo();
    assert.equal(E.isEditorHidden("top"), false, "Undo shows it again");
    assert.deepEqual(ids(s), ["box", "b", "a", "top"], "the earlier move is kept");
    E.redo();
    assert.ok(E.isEditorHidden("top"));
    E.undo();
    E.setLocked("box", true);
    key(s, "z", { ctrlKey: true });
    assert.equal(E.isLocked("box"), false);
    key(s, "z", { ctrlKey: true, shiftKey: true });
    assert.ok(E.isLocked("box"));
    E.undo();
    E.undo();
    assert.deepEqual(ids(s), ["box", "a", "b", "top"], "then the move");
    E.state.dirty = false;
    E.setEditorHidden("b", true);
    E.undo();
    assert.equal(E.state.dirty, false);
});

test("keyboard: one Tab stop, arrows move between rows, Shift+H / Shift+L and → reach hide and lock (A15)", async () => {
    const s = await boot();
    s.select("box");
    assert.deepEqual(s.$$("#ss-outline-list .ss-outline-row").map((r) => r.tabIndex), [-1, 0, -1, -1]);
    row(s, "box").focus();
    assert.ok(key(s, "ArrowDown", {}, row(s, "box")).defaultPrevented);
    assert.ok(s.doc.activeElement === row(s, "b"));
    assert.equal(row(s, "b").tabIndex, 0);
    key(s, "Home", {}, row(s, "b"));
    assert.ok(s.doc.activeElement === row(s, "top"));
    key(s, "End", {}, row(s, "top"));
    assert.ok(s.doc.activeElement === row(s, "a"));
    key(s, "ArrowUp", {}, row(s, "a"));
    assert.ok(s.doc.activeElement === row(s, "b"));
    assert.equal(s.E.state.selectedId, "box", "moving focus doesn't select");
    key(s, "H", { shiftKey: true, code: "KeyH" }, row(s, "b"));
    assert.ok(s.E.isEditorHidden("b"));
    assert.ok(s.doc.activeElement === row(s, "b"), "still on the row");
    key(s, "L", { shiftKey: true, code: "KeyL" }, row(s, "b"));
    assert.ok(s.E.isLocked("b"));
    // → to the eye, → to the lock, Enter presses it, ← ← back to the row
    key(s, "ArrowRight", {}, row(s, "b"));
    assert.ok(s.doc.activeElement === row(s, "b").querySelector(".ss-layer-btn--hide"));
    key(s, "ArrowRight", {}, s.doc.activeElement);
    const lockBtn = row(s, "b").querySelector(".ss-layer-btn--lock");
    assert.ok(s.doc.activeElement === lockBtn);
    lockBtn.click();
    assert.equal(s.E.isLocked("b"), false);
    assert.ok(s.doc.activeElement === row(s, "b").querySelector(".ss-layer-btn--lock"), "the redrawn button keeps focus");
    key(s, "ArrowLeft", {}, s.doc.activeElement);
    key(s, "ArrowLeft", {}, s.doc.activeElement);
    assert.ok(s.doc.activeElement === row(s, "b"));
    assert.match(row(s, "b").title, /Shift\+H hide · Shift\+L lock/);
});

test("after a layer-menu action the keyboard stays in Layers (L6)", async () => {
    const s = await boot();
    const pick = (id, label) => {
        row(s, id).focus();
        key(s, "ContextMenu", {}, row(s, id));
        s.$$(".ss-menu .ss-menu__item").find((b) => b.textContent.includes(label)).click();
        s.clock.tick(500);
    };
    pick("a", "Bring forward");
    assert.ok(s.doc.activeElement === row(s, "a"));
    pick("a", "Hide in editor");
    assert.ok(s.doc.activeElement === row(s, "a"));
    pick("a", "Duplicate");
    const copy = s.E.state.selectedId;
    assert.equal(copy, "a2", "the copy is named after the original (L10)");
    assert.ok(s.doc.activeElement === row(s, copy));
    pick(copy, "Delete");
    assert.ok(!s.E.elementByIdFromModel(copy));
    assert.ok(s.E.state.selectedId, "the next row is selected, like the Delete key");
    assert.ok(s.doc.activeElement === row(s, s.E.state.selectedId));
    pick("top", "Rename…");
    fire(s.win, s.$("#ss-outline-list .ss-layer-rename"), "keydown", { key: "Escape" });
    assert.ok(s.doc.activeElement === row(s, "top"), "Esc from Rename… goes back to the row");
});

test("rename: a name with no letters or numbers says why and stays open; names are capped (L13, L16)", async () => {
    const s = await boot();
    s.E.beginRename("top");
    let input = s.$("#ss-outline-list .ss-layer-rename");
    input.value = "🎉🎉";
    fire(s.win, input, "input");
    fire(s.win, input, "keydown", { key: "Enter" });
    assert.match(s.toast(), /need at least one letter or number/);
    input = s.$("#ss-outline-list .ss-layer-rename");
    assert.ok(input && input.value === "🎉🎉", "the field stays open");
    input.value = "x".repeat(120);
    fire(s.win, input, "input");
    fire(s.win, input, "keydown", { key: "Enter" });
    assert.ok(s.E.elementByIdFromModel("x".repeat(64)));
    assert.match(s.toast(), /Name changed to/);
    s.E.renameElementId(s.E.elementByIdFromModel("box"), "top2");
    s.E.renameElementId(s.E.elementByIdFromModel("b"), "top2");
    assert.match(s.toast(), /That name is already taken/);
});

test("new blocks: per-type numbering, fitted inside the container they land in (L4, L10)", async () => {
    const s = await boot();
    const api = s.win.SporeStudioEditor;
    const made = [];
    for (let i = 0; i < 3; i++) { made.push(api.addBlock("shape")); }
    assert.deepEqual(made, ["shape1", "shape2", "shape3"]);
    assert.equal(api.addBlock("image"), "image1");
    // a 320x60 text dropped near the bottom-right corner of the 300x200 box stays inside it
    const t = await s.E.addElement("text", 297, 197, {}, "box");
    assert.equal(t.parent_id, "box");
    assert.ok(t.position.x >= 0 && t.position.x + t.size.w <= 300, JSON.stringify(t.position) + JSON.stringify(t.size));
    assert.ok(t.position.y >= 0 && t.position.y + t.size.h <= 200);
    // dropped from the Add panel: centred on the pointer, like a click-add
    const stage = s.$("#ss-stage");
    stage._rect = { left: 0, top: 0, width: 800, height: 400 };
    const dt = { _data: { "text/spore-block": "shape" }, getData(k) { return this._data[k] || ""; }, types: ["text/spore-block"], files: [] };
    s.doc._elementFromPoint = stage;
    fire(s.win, stage, "drop", { dataTransfer: dt, clientX: 600, clientY: 300 });
    const sh = s.E.selectedElement();
    assert.equal(sh.type, "shape");
    assert.deepEqual(plain(sh.position), { x: Math.round(600 - sh.size.w / 2), y: Math.round(300 - sh.size.h / 2) });
});

test("legacy: the Add panel says up front why nothing can be added (L7)", async () => {
    const s = await bootEditor({ template: "follow" });
    assert.match(s.$(".ss-addp-hint").textContent, /can't be added/);
    assert.ok(s.$(".ss-addp-hint").classList.contains("is-legacy"));
});

test("a nested block's Layer group shows its container's, read-only (L14)", async () => {
    const s = await boot();
    s.select("a");
    const rowEl = s.$$("#ss-properties-host .ss-form-row").find((r) => r.querySelector("label") && r.querySelector("label").textContent === "Layer group");
    const input = rowEl.querySelector("input");
    assert.equal(input.value, "Main");
    assert.equal(input.readOnly, true);
    assert.match(rowEl.textContent, /Goes with its container “box”/);
});

function window_shell(s) { return s.win.SporeStudioShell; }

test("VC5: in the grouped view Bring forward / Send backward step within the block's layer group", async () => {
    const s = await boot({ models: { zz: blankModel("zz", { elements: [
        { id: "bg", type: "shape", category: "Back", position: { x: 0, y: 0 }, size: { w: 50, h: 50 }, props: {}, bindings: [] },
        { id: "title", type: "text", category: "Text", position: { x: 0, y: 0 }, size: { w: 50, h: 50 }, props: { text: "T" }, bindings: [] },
        { id: "countdown", type: "text", category: "Back", position: { x: 0, y: 0 }, size: { w: 50, h: 50 }, props: { text: "C" }, bindings: [] },
        { id: "sub", type: "text", category: "Text", position: { x: 0, y: 0 }, size: { w: 50, h: 50 }, props: { text: "S" }, bindings: [] },
    ] }) } });
    const item = (id, label) => s.E.elementMenuItems(id).find((i) => i && i.label === label);
    // Flat view: one place along the true order.
    s.E.setLayersGrouped(false);
    assert.equal(s.E.bringForward("title"), true);
    assert.deepEqual(ids(s), ["bg", "countdown", "title", "sub"]);
    s.E.undo();
    // Grouped: title steps past "sub" (its own group), so its row moves up within "Text".
    s.E.setLayersGrouped(true);
    assert.deepEqual(rows(s), ["sub", "title", "countdown", "bg"]);
    assert.equal(s.E.bringForward("title"), true);
    assert.deepEqual(ids(s), ["bg", "countdown", "sub", "title"]);
    assert.deepEqual(rows(s), ["title", "sub", "countdown", "bg"]);
    // At the top of its group: Bring forward is off (and says why); Bring to front still works.
    assert.equal(item("countdown", "Bring forward").disabled, true, "already in front of the rest of its group");
    assert.match(item("countdown", "Bring forward").title, /layer group/);
    assert.equal(s.E.bringForward("countdown"), false);
    assert.equal(item("countdown", "Bring to front").disabled, false);
    // Send backward: past "bg", the next block of the "Back" group.
    assert.equal(s.E.sendBackward("countdown"), true);
    assert.deepEqual(ids(s), ["countdown", "bg", "sub", "title"]);
    assert.deepEqual(rows(s), ["title", "sub", "bg", "countdown"]);
    s.E.setLayersGrouped(false);
});

test("Undo and Redo of a rename keep the block locked and hidden in the editor", async () => {
    const s = await boot();
    const el = await s.add("text", 10, 10);
    const old = el.id;
    s.E.setLocked(old, true);
    s.E.setEditorHidden(old, true);
    s.E.renameElementId(s.E.selectedElement(), "title");
    s.clock.tick(500);
    const flags = (id) => [s.E.isLocked(id), s.E.isEditorHidden(id)];
    assert.deepEqual(flags("title"), [true, true]);
    s.E.undo();
    assert.deepEqual(flags(old), [true, true]);
    s.E.redo();
    assert.deepEqual(flags("title"), [true, true]);
    s.E.undo();
    s.E.undo();
    assert.deepEqual(flags(old), [true, false], "the hide step is undone on its own");
});
