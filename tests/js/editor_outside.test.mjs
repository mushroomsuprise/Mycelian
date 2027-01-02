// Copyright (c) 2024-2026 Mycelian
// SPDX-License-Identifier: MIT
//
// Spore Studio's canvas: blocks left outside it, and double-click to edit a block's text (editor.js).
import test from "node:test";
import assert from "node:assert/strict";
import { fire, plain } from "./helpers/env.mjs";
import { bootEditor, blankModel } from "./helpers/editor_env.mjs";

const blank = (opts = {}) => bootEditor(Object.assign({ template: "zz", models: { zz: blankModel("zz") } }, opts));
const node = (s, id) => s.$('.ss-element[data-spore-id="' + id + '"]');
const mark = (s, id) => s.$('.ss-outline-row[data-layer-id="' + id + '"] .ss-layer-btn--outside');
const at = (s, id) => plain(s.E.elementByIdFromModel(id).position);
const labels = (s, id) => s.E.elementMenuItems(id).map((i) => i.label);

test("a block outside the canvas is marked in Layers, and one click brings it back", async () => {
    const s = await blank();
    const size = s.E.canvasDesignSize();
    const t = await s.add("text", 100, 100);
    assert.equal(mark(s, t.id), null);
    assert.ok(!labels(s, t.id).includes("Bring back onto the canvas"));
    t.position.x = size.w + 50;
    s.E.pushHistory();
    assert.ok(mark(s, t.id), "marked as soon as the change is a step");
    assert.match(mark(s, t.id).getAttribute("aria-label"), /outside the canvas/);
    assert.ok(labels(s, t.id).includes("Bring back onto the canvas"));
    const steps = s.E.state.history.length;
    mark(s, t.id).click();
    assert.deepEqual(at(s, t.id), { x: size.w - t.size.w, y: 100 });
    assert.equal(s.E.state.history.length, steps + 1);
    assert.equal(mark(s, t.id), null);
    s.E.undo();
    assert.equal(at(s, t.id).x, size.w + 50);
    assert.ok(mark(s, t.id));
});

test("partly visible, moved by a transform, or a sound: no mark; inside a container only the container", async () => {
    const s = await blank();
    const size = s.E.canvasDesignSize();
    const t = await s.add("text", 10, 10);
    t.position.x = size.w - 1;
    assert.equal(s.E.outsideCanvas(t), false);
    t.position.x = size.w;
    assert.equal(s.E.outsideCanvas(t), true);
    t.transforms = [{ property: "x" }];
    assert.equal(s.E.outsideCanvas(t), false);
    const a = await s.add("audio", 10, 10);
    a.position.x = size.w + 10;
    assert.equal(s.E.outsideCanvas(a), false);
    const c = await s.add("container", 10, 10);
    const kid = await s.add("text", 5, 5, undefined, c.id);
    c.position.x = size.w + 10;
    assert.deepEqual([s.E.outsideCanvas(c), s.E.outsideCanvas(kid)], [true, false]);
    c.position.x = 10;
    kid.position.x = size.w;
    s.E.syncPlacementFromPosition(kid, c);
    assert.deepEqual([s.E.outsideCanvas(c), s.E.outsideCanvas(kid)], [false, true]);
    s.E.bringBackOntoCanvas(kid.id);
    s.E.renderStage();
    assert.equal(at(s, kid.id).x, size.w - kid.size.w - 10, "its place in the container follows");
});

test("making the canvas smaller says which block was left behind", async () => {
    const s = await blank();
    const t = await s.add("text", 600, 10);
    s.E.setCanvasSize(300, null);
    assert.match(s.toast(), new RegExp(t.id + " is now outside the canvas"));
    assert.ok(mark(s, t.id));
});

test("double-clicking a block puts the cursor in its text, or in its first setting", async () => {
    const s = await blank();
    const t = await s.add("text", 10, 10);
    fire(s.win, node(s, t.id), "dblclick", { button: 0 });
    const on = s.doc.activeElement;
    assert.ok(on.closest('#ss-properties-host [data-prop="text"]') && /^(INPUT|TEXTAREA)$/.test(on.tagName));
    const p = await s.add("poll", 10, 10);
    fire(s.win, node(s, p.id), "dblclick", { button: 0 });
    assert.ok(s.doc.activeElement.closest("#ss-properties-host details.ss-collapse"));
    assert.ok(!s.doc.activeElement.closest(".ss-form-prop__expose"));
    // A handle is for resizing, and an empty spot is nobody's text.
    s.select(t.id);
    s.$("#ss-stage").focus && s.$("#ss-stage").focus();
    fire(s.win, node(s, t.id).querySelector(".ss-element__handle"), "dblclick", { button: 0 });
    fire(s.win, s.$("#ss-stage"), "dblclick", { button: 0 });
    assert.ok(!s.doc.activeElement.closest || !s.doc.activeElement.closest("#ss-properties-host"));
});
