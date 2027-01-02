// Copyright (c) 2024-2026 Mycelian
// SPDX-License-Identifier: MIT
//
// Spore Studio: one undo per action, and what can't get mixed up with a drag (editor.js,
// studio_floatbar.js).
import test from "node:test";
import assert from "node:assert/strict";
import { fire, plain } from "./helpers/env.mjs";
import { bootEditor, blankModel } from "./helpers/editor_env.mjs";

const blank = (extra = {}, opts = {}) =>
    bootEditor(Object.assign({ template: "zz", models: { zz: blankModel("zz", extra) } }, opts));
const node = (s, id) => s.$('.ss-element[data-spore-id="' + id + '"]');
const byId = (s, id) => s.E.state.model.elements.find((e) => e.id === id);
const ids = (s) => plain(s.E.state.model.elements.map((e) => e.id));
const steps = (s) => s.E.state.history.length;
const key = (s, k, init = {}) => fire(s.win, s.$("#ss-stage"), "keydown", Object.assign({ key: k }, init));
const type = (s, el, k, value) => { el.props[k] = value; s.E.renderStage(); s.E.pushHistoryDebounced(); s.E.modelTouch(); };
const layout = (s, name) => s.$('#ss-properties-host input[data-ss-layout="' + name + '"]');

/* Press on a block and move: points in canvas pixels (the test window has no zoom). */
function drag(s, id, from, to, opts = {}) {
    fire(s.win, node(s, id), "mousedown", { button: 0, buttons: 1, clientX: from[0], clientY: from[1] });
    if (to) { fire(s.win, s.doc, "mousemove", Object.assign({ buttons: 1, clientX: to[0], clientY: to[1], altKey: true }, opts)); }
    if (opts.hold) { return; }
    const at = to || from;
    fire(s.win, s.doc, "mouseup", { clientX: at[0], clientY: at[1] });
}

test("typing a value and clicking a button right after are two undo steps", async () => {
    const s = await blank();
    const t = await s.add("text", 100, 100, { font_size: 30 });
    const before = steps(s);
    layout(s, "x").value = "60";
    fire(s.win, layout(s, "x"), "change");
    s.win.SporeStudioFloatbar.update();
    s.$('#ss-floatbar button[aria-label="Duplicate"]').click();
    assert.equal(steps(s), before + 2);
    s.E.undo();
    assert.deepEqual([ids(s), byId(s, t.id).position.x], [[t.id], 60], "only the copy goes");
    s.E.undo();
    assert.equal(byId(s, t.id).position.x, 100);
    s.E.redo();
    s.E.redo();
    assert.deepEqual([ids(s).length, byId(s, t.id).position.x], [2, 60]);
});

test("a shortcut right after an edit gets its own step; arrow keys in a row stay one", async () => {
    const s = await blank();
    const a = await s.add("shape", 100, 100);
    const before = steps(s);
    key(s, "ArrowRight");
    key(s, "Shift");
    key(s, "ArrowRight", { shiftKey: true });
    key(s, "ArrowDown");
    assert.equal(steps(s), before, "still waiting");
    key(s, "Delete");
    assert.equal(steps(s), before + 2);
    s.E.undo();
    assert.deepEqual(plain(byId(s, a.id).position), { x: 111, y: 101 });
    s.E.undo();
    assert.deepEqual(plain(byId(s, a.id).position), { x: 100, y: 100 });
});

test("an edit, then a drag at once: the drag is its own step and no step is made half way", async () => {
    const s = await blank();
    const a = await s.add("shape", 100, 100);
    const before = steps(s);
    type(s, a, "opacity", 0.5);
    drag(s, a.id, [110, 110], [150, 130], { hold: true });
    s.clock.tick(1000);
    assert.equal(steps(s), before + 1, "nothing recorded while the block is held");
    fire(s.win, s.doc, "mouseup", { clientX: 150, clientY: 130 });
    assert.equal(steps(s), before + 2);
    s.E.undo();
    assert.deepEqual([byId(s, a.id).position.x, byId(s, a.id).props.opacity], [100, 0.5]);
});

test("Redo right after a new edit doesn't drop that edit from the history", async () => {
    const s = await blank();
    const a = await s.add("text", 0, 0, { font_size: 30 });
    type(s, a, "font_size", 40);
    s.E.undo();
    const back = byId(s, a.id);
    type(s, back, "font_size", 50);
    s.E.redo();
    assert.equal(byId(s, a.id).props.font_size, 50, "nothing to redo");
    s.E.undo();
    assert.equal(byId(s, a.id).props.font_size, 30);
});

test("new preview examples from the server are no undo step", async () => {
    const s = await blank();
    await s.add("text");
    const before = steps(s);
    s.E.state.model.preview_mocks = [{ label: "New", event: "y" }];
    s.E.pushHistory();
    assert.equal(steps(s), before);
});

test("after a button of the floating toolbar the keyboard is on the canvas, and the size box writes nothing twice", async () => {
    const s = await blank();
    const t = await s.add("text", 0, 0, { font_size: 32 });
    s.win.SporeStudioFloatbar.update();
    const size = s.$("#ss-floatbar .ss-floatbar__size");
    size.focus();
    size.value = "77";
    fire(s.win, size, "input");
    const dup = s.$('#ss-floatbar button[aria-label="Duplicate"]');
    size.addEventListener("blur", () => { if (size.value !== "32") { fire(s.win, size, "change"); } });   // as a browser does
    fire(s.win, dup, "mousedown", { button: 0 });
    dup.click();
    assert.ok(s.doc.activeElement === s.$("#ss-stage"), "focus on the canvas: " + s.doc.activeElement.tagName + s.doc.activeElement.id);
    assert.deepEqual(plain(s.E.state.model.elements.map((e) => e.props.font_size)), [77, 77]);
    const made = steps(s);
    assert.equal(s.win.SporeStudioEditor.setElementProp(t.id, "font_size", 77), true);
    s.clock.tick(300);
    assert.equal(steps(s), made, "the same value again is no step");
    key(s, "z", { ctrlKey: true });
    assert.deepEqual(ids(s), [t.id]);
});

test("the text size stays between 1 and 2000, in the floating toolbar and the inspector", async () => {
    const s = await blank();
    const t = await s.add("text", 0, 0, { font_size: 32 });
    s.win.SporeStudioFloatbar.update();
    const size = s.$("#ss-floatbar .ss-floatbar__size");
    for (const [typed, want] of [["0", 1], ["-5", 1], ["99999", 2000], ["48", 48]]) {
        size.value = typed;
        fire(s.win, size, "change");
        assert.equal(byId(s, t.id).props.font_size, want, typed);
    }
});

/* ------------------------------------------------------------------ hide / lock marks */

test("a new block never starts hidden or locked because a deleted one had its name; Undo brings the marks back", async () => {
    const s = await blank();
    await s.add("shape");
    const two = await s.add("shape");
    const api = s.win.SporeStudioEditor;
    api.setEditorHidden(two.id, true);
    api.setLocked(two.id, true);
    s.select(two.id);
    key(s, "Delete");
    const again = await s.add("shape");
    assert.equal(again.id, two.id, "the free name is used again");
    assert.deepEqual([api.isEditorHidden(two.id), api.isLocked(two.id)], [false, false]);
    assert.ok(!node(s, two.id).classList.contains("ss-element--editor-hidden"));
    s.E.undo();
    s.E.undo();
    assert.deepEqual([api.isEditorHidden(two.id), api.isLocked(two.id)], [true, true], "the deleted block comes back as it was");
    s.E.redo();
    s.E.redo();
    assert.deepEqual([api.isEditorHidden(two.id), api.isLocked(two.id)], [false, false]);
});

test("marks an older version left behind aren't taken over by a new block or a copy", async () => {
    const s = await blank({}, { uiPrefs: { "mycelian-spore-layer-state": JSON.stringify({ zz: { h: ["text1", "text2"] } }) } });
    await s.settle();
    const t = await s.add("text");
    s.E.duplicateSelected();
    assert.deepEqual(ids(s), ["text1", "text2"]);
    assert.deepEqual(["text1", "text2"].map((id) => s.win.SporeStudioEditor.isEditorHidden(id)), [false, false]);
    assert.ok(t);
});

test("deleting a template forgets what was hidden or locked in it", async () => {
    const s = await blank({}, {
        uiPrefs: { "mycelian-spore-layer-state": JSON.stringify({ zz: { h: ["text1"] }, other: { l: ["a"] } }) },
        routes: [["/api/spore-studio/delete", { ok: true }], ["/api/spore-studio/containers", { containers: [] }]],
    });
    await s.settle();
    s.E.deleteTemplateNow("zz");
    await s.settle();
    s.clock.tick(700);
    await s.settle();
    assert.deepEqual(JSON.parse(s.uiPrefs["mycelian-spore-layer-state"]), { other: { l: ["a"] } });
});

/* ------------------------------------------------------------------ dragging */

test("keys wait while the mouse holds a block; only Esc works", async () => {
    const s = await blank();
    const a = await s.add("shape", 100, 100);
    const before = steps(s);
    for (const at of [null, [150, 130]]) {
        drag(s, a.id, [110, 110], at, { hold: true });
        for (const [k, init] of [["ArrowRight"], ["d", { ctrlKey: true }], ["z", { ctrlKey: true }], ["Delete"], ["]", { ctrlKey: true, code: "BracketRight" }]]) {
            assert.equal(key(s, k, init).defaultPrevented, true, k);
        }
        assert.ok(node(s, a.id), "not redrawn or deleted");
        if (at) { key(s, "Escape"); } else { fire(s.win, s.doc, "mouseup", { clientX: 110, clientY: 110 }); }
        assert.deepEqual([plain(byId(s, a.id).position), ids(s), steps(s)], [{ x: 100, y: 100 }, [a.id], before]);
    }
    key(s, "ArrowRight");
    assert.equal(byId(s, a.id).position.x, 101, "and work again after");
});

test("Shift keeps a drag straight, along the axis that moved most", async () => {
    const s = await blank();
    const a = await s.add("shape", 100, 100);
    drag(s, a.id, [110, 110], [170, 125], { shiftKey: true });
    assert.deepEqual(plain(byId(s, a.id).position), { x: 160, y: 100 });
    drag(s, a.id, [170, 110], [160, 150], { shiftKey: true });
    assert.deepEqual(plain(byId(s, a.id).position), { x: 160, y: 140 });
    // Snapping works on that axis only.
    const b = await s.add("shape", 400, 137);
    s.select(a.id);
    drag(s, a.id, [170, 150], [230, 151], { shiftKey: true, altKey: false });
    assert.equal(byId(s, a.id).position.y, 140, "not pulled to the other block's top edge");
    assert.ok(b);
});

test("a drag moves the selected block under another one; a plain click picks the one on top", async () => {
    const s = await blank();
    const box = await s.add("container", 100, 100);
    const bg = await s.add("shape", 0, 0, {}, box.id);
    const at = { x: bg.position.x, y: bg.position.y };
    s.doc.elementsFromPoint = () => [node(s, bg.id), node(s, box.id), s.$("#ss-stage")];
    s.select(box.id);
    drag(s, bg.id, [120, 120], [180, 150]);
    assert.deepEqual([plain(byId(s, box.id).position), plain(byId(s, bg.id).position)], [{ x: 160, y: 130 }, at], "everything in it moved along");
    assert.equal(s.E.state.selectedId, box.id);
    drag(s, bg.id, [120, 120], null);
    assert.equal(s.E.state.selectedId, bg.id, "a click still picks it");
    // Esc calls the drag off without picking anything else.
    s.select(box.id);
    drag(s, bg.id, [120, 120], [220, 200], { hold: true });
    key(s, "Escape");
    assert.deepEqual([s.E.state.selectedId, byId(s, box.id).position.x], [box.id, 160]);
    // Pressed where the selected block isn't: the pressed block moves.
    s.doc.elementsFromPoint = () => [node(s, bg.id), s.$("#ss-stage")];
    drag(s, bg.id, [120, 120], [130, 126]);
    assert.equal(s.E.state.selectedId, bg.id);
});

/* ------------------------------------------------------------------ keyboard, zoom, scale */

test("Ctrl+Page Up / Page Down change what is in front, for keyboards whose ] key zooms", async () => {
    const s = await blank();
    const [a, b, c] = [await s.add("text"), await s.add("shape"), await s.add("image")].map((e) => e.id);
    s.select(a);
    key(s, "PageUp", { ctrlKey: true, code: "PageUp" });
    assert.deepEqual(ids(s), [b, a, c]);
    key(s, "PageUp", { ctrlKey: true, altKey: true, code: "PageUp" });
    assert.deepEqual(ids(s), [b, c, a]);
    key(s, "PageDown", { metaKey: true, code: "PageDown" });
    assert.deepEqual(ids(s), [b, a, c]);
    key(s, "PageDown", { metaKey: true, altKey: true, code: "PageDown" });
    assert.deepEqual(ids(s), [a, b, c]);
    key(s, "PageDown");
    assert.deepEqual(ids(s), [a, b, c], "alone it scrolls, as ever");
});

test("Fit puts the canvas in the middle of the view, not the area around blocks that stick out", async () => {
    const s = await blank();
    const wrap = s.$("#ss-canvas-wrap");
    wrap._rect = { left: 300, top: 50, width: 900, height: 600 };
    wrap.clientWidth = 900;
    wrap.clientHeight = 600;
    wrap.scrollWidth = 3000;
    wrap.scrollLeft = 700;
    wrap.scrollTop = 0;
    s.$("#ss-stage-zoom")._rect = { left: -350, top: 250, width: 800, height: 200 };
    s.E.centerCanvasScroll();
    assert.equal(wrap.scrollLeft, 0, "scrolled back so the canvas middle (50) meets the view middle (750)");
});

test("100% in the Scale field brings every block in a container back exactly", async () => {
    const el = (id, type, x, y, w, h, props = {}) => ({
        id, type, position: { x, y }, size: { w, h }, props, category: "Elements",
        parent_id: id === "box" ? undefined : "box",
        placement: id === "box" ? undefined : { anchor_h: "left", anchor_v: "top", offset_x: x, offset_y: y },
    });
    const s = await blank({ elements: [el("box", "container", 80, 100, 400, 300), el("dot", "shape", 302, 201, 30, 30),
        el("bar", "progress_bar", 30, 40, 300, 28), el("t", "text", 30, 100, 200, 40, { text: "Hi", font_size: 25 })] });
    const shape = () => plain(s.E.state.model.elements.map((e) => [e.id, e.position, e.size, e.placement, e.props, e.ui_exact]));
    const before = shape();
    const api = s.win.SporeStudioEditor;
    for (const pct of [25, 10, 33.3, 330]) {
        api.scaleElementTo("box", pct);
        api.scaleElementTo("box", 100);
        assert.deepEqual(shape(), before, pct + "%");
    }
});
