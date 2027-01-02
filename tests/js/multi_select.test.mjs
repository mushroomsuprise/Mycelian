// Copyright (c) 2024-2026 Mycelian
// SPDX-License-Identifier: MIT
//
// Spore Studio, several blocks selected (assets/default_assets/spore_studio/multi_select.js) in
// the real editor: picking them on the canvas and in Layers, the selection box, moving, aligning,
// ordering, hiding, deleting and wrapping them together, each as one undo step.

import test from "node:test";
import assert from "node:assert/strict";
import { fire, plain } from "./helpers/env.mjs";
import { bootEditor, blankModel } from "./helpers/editor_env.mjs";

const shape = (id, x, y, w = 50, h = 30, extra = {}) => Object.assign({
    id, type: "shape", category: "Shape", position: { x, y }, size: { w, h }, props: { opacity: 1 }, bindings: [], data_feed: [],
}, extra);
const box = (id, x, y, w, h, extra = {}) => shape(id, x, y, w, h, Object.assign({ type: "container", props: {} }, extra));

async function boot(elements, opts = {}) {
    const s = await bootEditor(Object.assign({ template: "zz", models: { zz: blankModel("zz", { elements }) } }, opts));
    s.M = s.win.SporeMultiSelect;
    s.node = (id) => s.$('.ss-element[data-spore-id="' + id + '"]');
    s.row = (id) => s.$('.ss-outline-row[data-layer-id="' + id + '"]');
    s.el = (id) => s.E.state.model.elements.find((e) => e.id === id);
    s.at = (...ids) => ids.map((id) => [s.el(id).position.x, s.el(id).position.y]);
    s.order = () => s.E.state.model.elements.map((e) => e.id).join(" ");
    s.mod = s.E.LAYER_IS_MAC ? { metaKey: true } : { ctrlKey: true };
    s.press = (target, x, y, more = {}) => fire(s.win, typeof target === "string" ? s.node(target) : target, "mousedown",
        Object.assign({ button: 0, buttons: 1, clientX: x, clientY: y }, more));
    s.move = (x, y, more = {}) => fire(s.win, s.doc, "mousemove", Object.assign({ buttons: 1, clientX: x, clientY: y }, more));
    s.up = (x, y, more = {}) => fire(s.win, s.doc, "mouseup", Object.assign({ clientX: x, clientY: y }, more));
    s.click = (id, more = {}) => { s.press(id, 5, 5, more); s.up(5, 5, more); };
    s.key = (key, more = {}, target) => fire(s.win, target || s.$("#ss-stage"), "keydown", Object.assign({ key }, more));
    s.steps = () => s.E.state.history.length;
    return s;
}
const three = () => [shape("a", 10, 10), shape("b", 100, 40), shape("c", 300, 100)];
const ids = (s) => plain(s.M.ids());
const painted = (s) => s.$$(".ss-element.selected").map((n) => n.dataset.sporeId);

test("Shift+click and Ctrl/Cmd+click add a block and take it out; a plain click is one block again", async () => {
    const s = await boot(three());
    s.click("a");
    assert.deepEqual(ids(s), ["a"]);
    s.click("c", { shiftKey: true });
    assert.deepEqual(ids(s), ["a", "c"]);
    assert.equal(s.E.state.selectedId, "c", "the main block is the last one picked");
    assert.deepEqual(painted(s), ["a", "c"]);
    assert.ok(s.$("#ss-stage").classList.contains("ss-stage--several"), "handles are hidden");
    s.click("b", s.mod);
    assert.deepEqual(ids(s), ["a", "b", "c"]);
    assert.equal(s.$("#ss-selection-live").textContent, "3 blocks selected");
    s.click("b", s.mod);
    s.click("a", { shiftKey: true });
    assert.deepEqual(ids(s), ["c"]);
    assert.ok(!s.$("#ss-stage").classList.contains("ss-stage--several"));
    s.click("a", { shiftKey: true });
    s.click("a");
    assert.deepEqual(ids(s), ["a"], "a click on one of them picks just that one");
    assert.equal(s.steps(), 1, "selecting is no undo step");
    s.click("a", { shiftKey: true });
    assert.deepEqual(ids(s), []);
});

test("code that only sets state.selectedId is back to one block", async () => {
    const s = await boot(three());
    s.M.set(["a", "b"], "b");
    s.E.state.selectedId = "c";
    assert.deepEqual(ids(s), ["c"]);
    s.select("a");
    assert.deepEqual([ids(s), painted(s)], [["a"], ["a"]]);
});

test("a block and the container it sits in are never both selected", async () => {
    const s = await boot([box("box", 0, 0, 200, 200), shape("in", 10, 10, 20, 20, { parent_id: "box" }), shape("out", 300, 0)]);
    s.M.set(["in", "out"], "in");
    s.M.toggle("box");
    assert.deepEqual(ids(s), ["box", "out"]);
    s.M.toggle("in");
    assert.deepEqual(ids(s), ["in", "out"]);
    s.M.set(["box", "in", "out"]);
    assert.deepEqual(ids(s), ["box", "out"]);
});

test("Ctrl/Cmd+A selects what a click could pick, Esc selects nothing", async () => {
    const s = await boot(three().concat([shape("hid", 0, 0), shape("lock", 0, 0)]));
    s.E.setEditorHidden("hid", true);
    s.E.setLocked("lock", true);
    const ev = s.key("a", s.mod);
    assert.ok(ev.defaultPrevented);
    assert.deepEqual(ids(s), ["a", "b", "c"]);
    s.key("Escape");
    assert.deepEqual([ids(s), painted(s)], [[], []]);
    // In a text field it selects the field's own text.
    s.click("a");
    const field = s.doc.createElement("input");
    s.$("#ss-properties-host").appendChild(field);
    assert.ok(!s.key("a", s.mod, field).defaultPrevented);
    assert.deepEqual(ids(s), ["a"]);
});

test("Shift+drag on empty canvas draws a selection box; without Shift it still pans", async () => {
    const s = await boot(three().concat([shape("lock", 20, 60)]));
    s.E.setLocked("lock", true);
    const stage = s.$("#ss-stage");
    s.press(stage, 2, 2, { shiftKey: true });
    s.move(120, 60, { shiftKey: true });
    const drawn = s.$(".ss-select-box");
    assert.deepEqual([drawn.style.left, drawn.style.top, drawn.style.width, drawn.style.height], ["2px", "2px", "118px", "58px"]);
    assert.deepEqual(painted(s), ["a", "b"], "shown while drawing");
    assert.equal(s.E.canvasGesture.kind, "select");
    s.up(120, 60);
    assert.equal(s.$(".ss-select-box"), null);
    assert.deepEqual(ids(s), ["a", "b"]);
    // It adds to what was selected; Esc calls it off.
    s.press(stage, 290, 90, { shiftKey: true });
    s.move(310, 110, { shiftKey: true });
    assert.deepEqual(painted(s), ["a", "b", "c"]);
    s.key("Escape");
    assert.deepEqual([ids(s), painted(s)], [["a", "b"], ["a", "b"]]);
    // A still Shift+click on empty canvas keeps the selection, a plain one clears it.
    s.press(stage, 700, 300, { shiftKey: true });
    s.up(700, 300, { shiftKey: true });
    assert.deepEqual(ids(s), ["a", "b"]);
    s.press(stage, 700, 300);
    s.move(600, 300);
    assert.equal(s.$(".ss-select-box"), null);
    s.up(600, 300);
    assert.deepEqual(ids(s), ["a", "b"], "a pan keeps it");
    s.press(stage, 700, 300);
    s.up(700, 300);
    assert.deepEqual(ids(s), []);
});

test("a block that fills the canvas is a background: Shift+drag on it draws the box, Shift+click adds it", async () => {
    const s = await boot([shape("bg", 0, 0, 800, 400)].concat(three()));
    s.press("bg", 2, 2, { shiftKey: true });
    s.move(120, 60, { shiftKey: true });
    s.up(120, 60, { shiftKey: true });
    assert.deepEqual(ids(s), ["a", "b"]);
    assert.deepEqual(s.at("bg"), [[0, 0]]);
    s.click("bg", { shiftKey: true });
    assert.deepEqual(ids(s), ["bg", "a", "b"]);
});

test("Shift+drag on a block that wasn't selected still moves just that block, straight", async () => {
    const s = await boot(three());
    s.click("a");
    s.press("c", 310, 110, { shiftKey: true });
    s.move(340, 114, { shiftKey: true, altKey: true });
    s.up(340, 114, { shiftKey: true });
    assert.deepEqual(s.at("a", "c"), [[10, 10], [330, 100]]);
    assert.deepEqual(ids(s), ["c"]);
});

test("dragging one of them moves them all by the same distance, as one undo step", async () => {
    const s = await boot(three().concat([shape("lock", 200, 200)]));
    s.E.setLocked("lock", true);
    const steps = s.steps();
    s.M.set(["a", "b", "lock"], "a");
    s.press("b", 110, 50);
    s.move(130, 90, { altKey: true });
    assert.deepEqual(s.at("a", "b"), [[30, 50], [120, 80]]);
    // They stop together at the edge instead of sliding into each other.
    s.move(20, 90, { altKey: true });
    assert.deepEqual(s.at("a", "b"), [[0, 50], [90, 80]]);
    s.up(130, 90);
    assert.deepEqual(s.at("lock"), [[200, 200]], "a locked block stays");
    assert.equal(s.steps(), steps + 1);
    assert.deepEqual(ids(s), ["a", "b", "lock"]);
    s.E.undo();
    assert.deepEqual(s.at("a", "b"), [[10, 10], [100, 40]]);
    assert.deepEqual(ids(s), ["a", "b", "lock"], "Undo keeps the selection");
    // Esc mid-drag: everything goes back.
    s.press("b", 110, 50);
    s.move(150, 90, { altKey: true });
    s.key("Escape");
    assert.deepEqual(s.at("a", "b"), [[10, 10], [100, 40]]);
    assert.equal(s.node("a").style.left, "10px");
    assert.ok(!s.$(".ss-element--dragging"));
});

test("a group dropped on a container goes in together; out of different containers each stays in its own", async () => {
    const s = await boot([box("box", 400, 0, 300, 300), shape("a", 10, 10), shape("b", 100, 40), shape("in", 10, 10, 20, 20, { parent_id: "box" })]);
    const stage = s.$("#ss-stage");
    s.node("box")._rect = { left: 400, top: 0, width: 300, height: 300 };
    s.doc.elementFromPoint = () => stage;
    s.M.set(["a", "b"], "a");
    s.press("a", 20, 20);
    s.move(450, 60, { altKey: true });
    assert.ok(s.node("box").classList.contains("ss-drop-target"));
    s.up(450, 60);
    assert.deepEqual([s.el("a").parent_id, s.el("b").parent_id], ["box", "box"]);
    assert.deepEqual(s.at("a", "b"), [[40, 50], [130, 80]], "where they were dropped, inside the box");
    assert.deepEqual(ids(s), ["a", "b"]);
    s.E.undo();
    assert.deepEqual([s.el("a").parent_id, s.at("a", "b")], [undefined, [[10, 10], [100, 40]]]);
    // From two places: the same move, no change of container.
    s.M.set(["a", "in"], "a");
    s.press("a", 20, 20);
    s.move(450, 60, { altKey: true });
    s.up(450, 60);
    assert.deepEqual([s.el("a").parent_id, s.el("in").parent_id], [undefined, "box"]);
    assert.deepEqual(s.at("a", "in"), [[440, 50], [440, 50]]);
});

test("arrow keys move them together; locked ones stay, and all locked says so", async () => {
    const s = await boot([shape("a", 3, 10), shape("b", 100, 40), box("box", 200, 0, 100, 100), shape("in", 5, 5, 9, 9, { parent_id: "box" })]);
    s.M.set(["a", "b", "in"], "a");
    s.key("ArrowLeft", { shiftKey: true });
    assert.deepEqual(s.at("a", "b", "in"), [[0, 10], [97, 40], [2, 5]]);
    s.key("ArrowDown");
    s.clock.tick(300);
    assert.deepEqual(s.at("a", "b", "in"), [[0, 11], [97, 41], [2, 6]]);
    s.E.renderAll();
    assert.deepEqual(s.at("in"), [[2, 6]], "its place in the container is saved too");
    assert.equal(s.steps(), 2, "a burst is one step");
    s.E.setLocked("a", true);
    s.key("ArrowRight");
    assert.deepEqual(s.at("a", "b"), [[0, 11], [98, 41]]);
    s.M.set(["a"], "a");
    s.E.setLocked("b", true);
    s.M.set(["a", "b"], "a");
    s.key("ArrowRight");
    assert.deepEqual(s.at("a", "b"), [[0, 11], [98, 41]]);
});

test("Delete, Duplicate, hide and lock act on all of them in one undo step", async () => {
    const s = await boot([shape("a1", 10, 10), box("box", 100, 0, 100, 100), shape("in", 5, 5, 9, 9, { parent_id: "box" }), shape("c", 300, 100)]);
    s.M.set(["a1", "box"], "a1");
    s.key("d", s.mod);
    assert.deepEqual(ids(s), ["a2", "box2"]);
    assert.equal(s.el("in2").parent_id, "box2");
    assert.deepEqual(s.at("a2", "box2", "in2"), [[26, 26], [116, 16], [5, 5]]);
    assert.equal(s.steps(), 2);
    s.E.undo();
    assert.deepEqual([s.order(), ids(s)], ["a1 box in c", ["a1", "box"]]);

    s.E.setLocked("a1", true);
    const steps = s.steps();
    s.key("Delete");
    assert.deepEqual([s.order(), ids(s), s.steps()], ["c", [], steps + 1]);
    s.E.undo();
    assert.deepEqual([s.order(), ids(s)], ["a1 box in c", ["a1", "box"]], "back, and selected again");
    assert.ok(s.E.isLocked("a1"), "locked as it was");
    s.E.redo();
    assert.equal(s.order(), "c");
    s.E.undo();

    s.M.toggleMark("l");
    assert.deepEqual([s.E.isLocked("a1"), s.E.isLocked("box")], [true, true], "one was locked: now all are");
    s.M.toggleMark("h");
    assert.deepEqual([s.E.isEditorHidden("a1"), s.E.isEditorHidden("box")], [true, true]);
    s.E.undo();
    assert.deepEqual([s.E.isEditorHidden("a1"), s.E.isEditorHidden("box")], [false, false]);
    s.E.undo();
    assert.deepEqual([s.E.isLocked("a1"), s.E.isLocked("box")], [true, false], "only what this step locked");
});

test("order: one step past the next block that isn't selected, keeping their own order", async () => {
    const s = await boot(["a", "b", "c", "d", "e"].map((id, i) => shape(id, i * 60, 0)));
    s.M.set(["a", "c"], "a");
    s.key("]", Object.assign({ code: "BracketRight" }, s.mod));
    assert.equal(s.order(), "b a d c e");
    s.M.order("forward");
    s.M.order("forward");
    s.M.order("front");
    assert.equal(s.order(), "b d e a c");
    assert.ok(!s.M.canOrder("forward") && !s.M.canOrder("front") && s.M.canOrder("back"));
    s.M.order("back");
    assert.equal(s.order(), "a c b d e");
    assert.equal(s.M.order("backward"), false);
    const steps = s.steps();
    s.E.undo();
    assert.equal(s.order(), "b d e a c");
    assert.equal(s.steps(), steps - 1);
});

test("Put in a container: nothing moves on the canvas, one undo step, also for blocks from two places", async () => {
    const s = await boot([shape("a", 10, 10), shape("mid", 0, 0), shape("b", 100, 40), box("box", 200, 100, 200, 100),
        shape("in", 20, 20, 30, 30, { parent_id: "box", placement: { anchor_h: "right", anchor_v: "top", offset_x: 0, offset_y: 0 } })]);
    const stagePoint = (id) => plain(s.E.layoutPointOnStage(s.el(id)));
    s.M.set(["a", "b"], "a");
    const steps = s.steps();
    assert.equal(s.M.wrap(), "container1");
    const c = s.el("container1");
    assert.deepEqual([plain(c.position), plain(c.size), c.props.background_color], [{ x: 10, y: 10 }, { w: 140, h: 60 }, "transparent"]);
    assert.equal(s.order(), "mid container1 a b box in");
    assert.deepEqual([stagePoint("a"), stagePoint("b")], [{ x: 10, y: 10 }, { x: 100, y: 40 }]);
    assert.deepEqual([ids(s), s.steps()], [["container1"], steps + 1]);
    s.E.undo();
    assert.deepEqual([s.order(), ids(s), s.el("a").parent_id], ["a mid b box in", ["a", "b"], undefined]);
    // One of them sits in another container: the new one goes on the canvas.
    const before = stagePoint("in");
    s.M.set(["a", "in"], "a");
    s.M.wrap();
    assert.deepEqual([s.el("in").parent_id, s.el("container1").parent_id, stagePoint("in")], ["container1", undefined, before]);
    // Inside a container: it stays there.
    s.E.undo();
    s.M.set(["in"], "in");
    s.M.wrap();
    assert.deepEqual([s.el("container1").parent_id, s.el("in").parent_id, stagePoint("in")], ["box", "container1", before]);
    s.E.renderAll();
    assert.deepEqual(stagePoint("in"), before);
});

test("align one block: to the canvas, or to its container with the anchor following", async () => {
    const s = await boot([shape("a", 10, 10), box("box", 200, 100, 200, 100), shape("in", 20, 20, 30, 30, { parent_id: "box" })]);
    s.click("a");
    const row = s.$('#ss-properties-host .ss-align');
    assert.equal(row.getAttribute("aria-label"), "Align on the canvas");
    const press = (label) => s.$('#ss-properties-host .ss-align [aria-label="' + label + '"]').click();
    press("Align center");
    press("Align bottom");
    assert.deepEqual(s.at("a"), [[375, 370]]);
    assert.equal(s.steps(), 3);
    press("Align bottom");
    assert.equal(s.steps(), 3, "already there: no undo step");
    s.click("in");
    assert.match(s.$('#ss-properties-host .ss-align').getAttribute("aria-label"), /in “box”/);
    press("Align right");
    assert.deepEqual([plain(s.el("in").placement), s.at("in")], [{ anchor_h: "right", anchor_v: "top", offset_x: 0, offset_y: 20 }, [[170, 20]]]);
    press("Align middle");
    assert.deepEqual(s.at("in"), [[170, 35]]);
});

test("align and distribute several: with each other, across containers; locked ones stay", async () => {
    const s = await boot([shape("a", 10, 10), shape("b", 100, 40), box("box", 300, 100, 200, 100), shape("in", 20, 20, 30, 30, { parent_id: "box" })]);
    s.M.set(["a", "b", "in"], "a");
    assert.ok(s.M.align("top"));
    assert.deepEqual(s.at("a", "b", "in"), [[10, 10], [100, 10], [20, -90]]);
    s.E.undo();
    assert.ok(s.M.distribute("x"));
    assert.deepEqual(s.at("a", "b", "in"), [[10, 10], [165, 40], [20, 20]]);
    s.E.undo();
    s.E.setLocked("b", true);
    s.M.align("left");
    assert.deepEqual(s.at("a", "b", "in"), [[10, 10], [100, 40], [-290, 20]]);
    s.M.set(["a", "b"], "a");
    assert.equal(s.M.distribute("x"), false, "two blocks have nothing to spread");
});

test("the inspector says how many, and offers what works for all of them", async () => {
    const s = await boot([shape("a", 10, 10), shape("b", 100, 40, 50, 30, { props: { opacity: 0.5 } }),
        { id: "t", type: "audio", position: { x: 0, y: 90 }, size: { w: 50, h: 20 }, props: {}, bindings: [], data_feed: [] }]);
    const host = s.$("#ss-properties-host");
    s.M.set(["a", "b"], "a");
    assert.equal(host.querySelector(".ss-elhead__id").textContent, "2 blocks selected");
    assert.equal(host.querySelector(".ss-elhead__sub").textContent, "2 Shape");
    assert.match(s.$("#ss-motion-host").textContent, /Select one block/);
    assert.match(s.$("#ss-bindings-host").textContent, /Select one block/);
    const spread = host.querySelector('[aria-label="Distribute sideways"]');
    assert.equal(spread.getAttribute("aria-disabled"), "true");
    const opacity = host.querySelector('input[type="number"]');
    assert.deepEqual([opacity.value, opacity.placeholder], ["", "Mixed"]);
    opacity.value = "0.25";
    fire(s.win, opacity, "change");
    assert.deepEqual([s.el("a").props.opacity, s.el("b").props.opacity, s.steps()], [0.25, 0.25, 2]);
    const load = host.querySelector("select");
    load.value = "hidden";
    fire(s.win, load, "change");
    assert.deepEqual([s.el("a").start_hidden, s.el("b").start_hidden], [true, true]);
    s.M.set(["a", "b", "t"], "a");
    assert.equal(host.querySelector(".ss-elhead__sub").textContent, "2 Shape, 1 Audio");
    assert.ok(!host.querySelector('input[type="number"]'), "a sound has no opacity setting");
    assert.equal(host.querySelector('[aria-label="Distribute sideways"]').getAttribute("aria-disabled"), null);
    s.E.setLocked("t", true);
    assert.match(host.textContent, /One of them is locked/);
    s.click("a");
    assert.equal(host.querySelector(".ss-elhead__id").textContent, "a");
});

test("Layers: Ctrl/Cmd and Shift pick rows, with the mouse and the keyboard", async () => {
    const s = await boot(["a", "b", "c", "d"].map((id, i) => shape(id, i * 60, 0)));
    const click = (id, more = {}) => fire(s.win, s.row(id), "click", Object.assign({ detail: 1 }, more));
    click("d");
    click("b", { shiftKey: true });
    assert.deepEqual(ids(s), ["b", "c", "d"]);
    click("c", { shiftKey: true });
    assert.deepEqual(ids(s), ["c", "d"], "the range is counted from the first row again");
    click("a", s.mod);
    assert.deepEqual(ids(s), ["a", "c", "d"]);
    assert.deepEqual(["a", "b", "c", "d"].map((id) => s.row(id).getAttribute("aria-pressed")), ["true", "false", "true", "true"]);
    click("b");
    assert.deepEqual(ids(s), ["b"]);
    s.row("b").focus();
    s.key("ArrowDown", { shiftKey: true }, s.row("b"));
    assert.deepEqual(ids(s), ["a", "b"], "the row under it in the list");
    assert.equal(s.doc.activeElement, s.row("a"));
    s.key("ArrowUp", { shiftKey: true }, s.row("a"));
    assert.deepEqual(ids(s), ["b"]);
    s.row("d").focus();
    s.key("Enter", s.mod, s.row("d"));
    assert.deepEqual(ids(s), ["b", "d"]);
    s.key("H", { shiftKey: true }, s.row("d"));
    assert.deepEqual([s.E.isEditorHidden("b"), s.E.isEditorHidden("d")], [true, true]);
    s.key("Delete", {}, s.row("d"));
    assert.equal(s.order(), "a c");
});

test("Layers: dragging one of several rows brings the others along, in their order", async () => {
    const s = await boot(["a", "b", "c", "d"].map((id, i) => shape(id, i * 60, 0)).concat([box("box", 0, 100, 300, 200)]));
    s.M.set(["a", "c"], "a");
    assert.ok(s.E.moveLayer(["a", "c"], { parent: null, ref: "d", where: "front" }));
    assert.equal(s.order(), "b d a c box");
    assert.deepEqual(ids(s), ["a", "c"]);
    assert.ok(s.E.moveLayer(["a", "c"], { parent: "box", ref: null, where: "front" }));
    assert.deepEqual([s.order(), s.el("a").parent_id, s.el("c").parent_id], ["b d box a c", "box", "box"]);
    assert.equal(s.E.moveLayer(["a", "box"], { parent: "box" }), false, "never into itself");
});

test("the block menu is about all of them, and a right click on one keeps the selection", async () => {
    const s = await boot(three());
    s.M.set(["a", "b"], "a");
    s.press("b", 5, 5, { button: 2, buttons: 2 });
    fire(s.win, s.node("b"), "contextmenu", { clientX: 5, clientY: 5 });
    assert.deepEqual(ids(s), ["a", "b"]);
    const menu = s.$(".ss-menu");
    assert.equal(menu.getAttribute("aria-label"), "Actions for the selected blocks");
    assert.match(menu.querySelector(".ss-menu__note").textContent, /^2 blocks selected$/);
    const labels = menu.querySelectorAll(".ss-menu__label").map((n) => n.textContent);
    for (const want of ["Duplicate", "Put in a container", "Bring to front", "Hide in editor", "Lock", "Delete"]) { assert.ok(labels.includes(want), want); }
    assert.ok(!labels.includes("Rename…"));
    s.win.SporeStudioShell.closeMenu && s.win.SporeStudioShell.closeMenu();
    s.press("c", 5, 5, { button: 2, buttons: 2 });
    assert.deepEqual(ids(s), ["c"], "another block: just that one");
});

test("the floating toolbar and the command palette know about several blocks", async () => {
    const s = await boot(three());
    s.M.set(["a", "b", "c"], "a");
    const p = plain(s.win.SporeStudioFloatbar._plan(s.E.selectedElement()));
    assert.deepEqual([p.several, p.animate, p.react, p.duplicate, p.more], [true, false, false, true, true]);
    const E = s.win.SporeStudioEditor;
    assert.deepEqual(plain(E.selectedIds()), ["a", "b", "c"]);
    assert.ok(E.canDistribute() && E.canAlign());
    assert.ok(E.align("left") && E.putInContainer());
    assert.deepEqual(plain(E.selectedIds()), ["container1"]);
});

test("a template made outside Spore Studio keeps one block at a time", async () => {
    const legacy = blankModel("old", { legacy: true, elements: three() });
    const s = await boot([], { template: "old", models: { old: legacy } });
    s.click("a");
    s.click("b", { shiftKey: true });
    assert.deepEqual(ids(s), ["b"]);
    s.key("a", s.mod);
    assert.deepEqual(ids(s), ["b"]);
    assert.equal(s.M.toggle("a").length, 1);
});

/* ------------------------------------------------------------ in a container that arranges its blocks */

const row = () => [box("bar", 100, 50, 300, 60, { props: { stack: "row" } }),
    shape("two", 60, 5, 50, 30, { parent_id: "bar" }), shape("one", 5, 5, 50, 30, { parent_id: "bar" }), shape("free", 400, 150), shape("other", 500, 20)];

test("blocks that their container arranges stay in it: nudge, align and drag say so or move only the others", async () => {
    const s = await boot(row());
    const said = () => s.$$("#ss-toast").map((n) => n.textContent).join(" ");
    s.M.set(["one", "two"]);
    const before = JSON.stringify(s.E.state.model.elements);
    s.key("ArrowRight");
    assert.equal(JSON.stringify(s.E.state.model.elements), before);
    assert.match(said(), /container arranges them/);
    assert.equal(s.M.canAlign(), false);
    assert.equal(s.M.align("left"), false);
    s.press("one", 120, 60);
    s.move(200, 90);
    s.up(200, 90);
    assert.equal(JSON.stringify(s.E.state.model.elements), before);
    assert.equal(s.steps(), 1);
    s.M.set(["one", "free"]);
    assert.match(s.$("#ss-properties-host").textContent, /One of them is arranged by its container, so it stays where it is/);
    s.key("ArrowRight");
    s.clock.tick(1000);
    assert.deepEqual(s.at("one", "free"), [[5, 5], [401, 150]]);
});

test("a copy of arranged blocks comes right after each original, and they can go in a container of their own", async () => {
    const s = await boot(row());
    const inRow = () => s.E.state.model.elements.filter((e) => e.parent_id === "bar").map((e) => e.id).reverse();
    assert.deepEqual(plain(inRow()), ["one", "two"]);
    s.M.set(["one", "two"]);
    s.E.duplicateSelected();
    assert.equal(inRow().length, 4);
    assert.deepEqual(plain(inRow().map((id) => id === "one" || id === "two")), [true, false, true, false]);
    s.E.undo();
    s.M.set(["one", "two"]);
    const id = s.M.wrap();
    assert.equal(s.el(id).parent_id, "bar");
    assert.deepEqual([s.el("one").parent_id, s.el("two").parent_id], [id, id]);
    assert.deepEqual(plain(inRow()), [id]);
});

// 100 x 20 turned a quarter: on screen it is 20 x 100 around the same middle.
const turned = (id, x, y, extra = {}) => shape(id, x, y, 100, 20, Object.assign({ rotation: 90 }, extra));

test("turned blocks are aligned and distributed by the box you see", async () => {
    const s = await boot([turned("a", 100, 100), shape("b", 300, 10), shape("c", 500, 200), box("box", 400, 250, 200, 100), turned("in", 0, 40, { parent_id: "box" })]);
    assert.deepEqual(plain(s.M.stageBox(s.el("a"))), { id: "a", x: 140, y: 60, w: 20, h: 100 });
    s.M.set(["a"]);
    s.M.align("left");
    s.M.align("bottom");
    assert.deepEqual(s.at("a"), [[-40, 340]], "its visible edge is at the edge of the canvas");
    assert.equal(s.M.align("left"), false, "already there");
    s.M.align("top");
    assert.deepEqual(s.at("a"), [[-40, 40]]);
    s.M.set(["in"]);
    s.M.align("right");
    assert.deepEqual([s.at("in"), s.el("in").placement.anchor_h], [[[140, 40]], "right"]);
    s.M.set(["a", "b", "c"], "a");
    s.M.align("top");
    assert.deepEqual(s.at("a", "b", "c"), [[-40, 40], [300, 0], [500, 0]]);
    s.M.distribute("x");
    assert.deepEqual(s.at("a", "b", "c"), [[-40, 40], [235, 0], [500, 0]]);
});

test("turned blocks: arrow keys and a drag stop where their visible edge meets the canvas", async () => {
    const s = await boot([turned("a", 0, 100), shape("b", 300, 100)]);
    s.M.set(["a", "b"], "a");
    s.M.nudge(-10, 0);
    assert.deepEqual(s.at("a", "b"), [[-10, 100], [290, 100]]);
    s.M.nudge(-100, 0);
    assert.deepEqual(s.at("a", "b"), [[-40, 100], [260, 100]]);
    s.press("a", 100, 100);
    s.move(150, 100, { altKey: true });
    s.move(20, 100, { altKey: true });
    s.up(20, 100);
    assert.deepEqual(s.at("a", "b"), [[-40, 100], [260, 100]]);
    s.press("a", 100, 100);
    s.move(130, 100, { altKey: true });
    s.up(130, 100);
    assert.deepEqual(s.at("a", "b"), [[-10, 100], [290, 100]]);
});

test("blocks in a turned container go the way you see, and keep their turn in a new container", async () => {
    const s = await boot([shape("a", 10, 10), box("box", 300, 100, 200, 100, { rotation: 90 }), shape("in", 0, 0, 20, 20, { parent_id: "box" })]);
    const b = s.M.stageBox(s.el("in"));
    assert.deepEqual([b.x, b.y, b.w, b.h].map(Math.round), [430, 50, 20, 20]);
    s.M.set(["a", "in"], "a");
    s.M.align("top");
    assert.deepEqual(s.at("a", "in"), [[10, 10], [-40, 0]]);
    const id = s.M.wrap();
    assert.deepEqual([s.at(id), plain(s.el(id).size)], [[[10, 10]], { w: 440, h: 30 }]);
    assert.deepEqual([s.at("in"), s.el("in").rotation, s.el("a").rotation], [[[420, 0]], 90, undefined]);
});

test("Put in a container fits around turned blocks without moving them", async () => {
    const s = await boot([turned("a", 100, 100), shape("b", 200, 80)]);
    s.M.set(["a", "b"], "a");
    const id = s.M.wrap();
    assert.deepEqual([s.at(id), plain(s.el(id).size)], [[[140, 60]], { w: 110, h: 100 }]);
    assert.deepEqual([s.at("a", "b"), s.el("a").rotation], [[[-40, 40], [60, 20]], 90]);
});

test("the handle that turns a block is only there for one block", async () => {
    const s = await boot([turned("a", 100, 100), shape("b", 300, 100)]);
    const el = s.el("a");
    const area = { left: -1000, top: -1000, right: 3000, bottom: 3000 };
    s.M.set(["a"]);
    assert.ok(s.win.SporeRotateTool.place(el, area));
    s.M.set(["a", "b"], "a");
    assert.equal(s.win.SporeRotateTool.place(el, area), null);
    assert.equal(s.$("#ss-turn-handle").hidden, true);
});
