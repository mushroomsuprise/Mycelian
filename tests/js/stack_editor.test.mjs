// Copyright (c) 2024-2026 Mycelian
// SPDX-License-Identifier: MIT
//
// assets/default_assets/spore_studio/stack_editor.js in the editor: Arrange in a container's
// Content, the order of its blocks (Layers, arrow keys, dragging), sizes that follow the content,
// backgrounds, and back to Free. The test page has no real layout, so line() below places the
// blocks of a row the way a browser does; real browsers were checked by hand.

import test from "node:test";
import assert from "node:assert/strict";
import { fire, plain } from "./helpers/env.mjs";
import { bootEditor, blankModel, control, setValue, buttonByText } from "./helpers/editor_env.mjs";

const at = (x, y) => ({ anchor_h: "left", anchor_v: "top", offset_x: x, offset_y: y });
const el = (id, type, x, y, w, h, props = {}, parent) => Object.assign(
    { id, type, border_inside: true, position: { x, y }, size: { w, h }, props, category: "Elements" },
    parent ? { parent_id: parent, placement: at(x, y) } : {});

/* Back to front: a background, then msg, who and icon; they lie icon, who, msg from left to right. */
const alert = (box = {}) => [
    el("box", "container", 200, 100, 400, 60, Object.assign({ background_color: "#123456" }, box)),
    el("bg", "shape", 0, 0, 400, 60, { background_color: "#222222" }, "box"),
    el("msg", "text", 200, 10, 180, 30, { text: "subscribed" }, "box"),
    el("who", "text", 70, 10, 120, 30, { text: "Alex" }, "box"),
    el("icon", "image", 10, 10, 40, 40, { src: "" }, "box"),
    el("lone", "text", 10, 300, 100, 30, { text: "x" }),
];
const WIDTHS = { icon: 40, who: 60, msg: 100 };

async function boot(elements = alert()) {
    const s = await bootEditor({ template: "zz", models: { zz: blankModel("zz", { elements }) } });
    s.by = (id) => s.E.state.model.elements.find((e) => e.id === id);
    s.node = (id) => s.$('.ss-element[data-spore-id="' + id + '"]');
    s.order = () => s.E.state.model.elements.map((e) => e.id).join(" ");
    s.panel = () => s.$("#ss-properties-host");
    s.pick = (id, label, value) => {
        s.select(id);
        setValue(s.win, control(s.panel(), label), value, ["change"]);
        s.clock.tick(1000);
    };
    s.copy = () => JSON.stringify(s.E.state.model.elements);
    return s;
}

/* A browser's answer for a row in #box: padding, then each block after the one before it. */
function line(s, pad = 12, gap = 8) {
    let proto = Object.getPrototypeOf(s.node("who"));
    while (!Object.getOwnPropertyDescriptor(proto, "offsetLeft")) { proto = Object.getPrototypeOf(proto); }
    const inRow = (n) => n.style.position === "relative" && !n.classList.contains("ss-stack-gone");
    const kids = () => s.node("box").children.filter((n) => WIDTHS[n.dataset.sporeId] && inRow(n))
        .sort((a, b) => Number(a.style.order) - Number(b.style.order));
    const total = () => kids().reduce((sum, n) => sum + WIDTHS[n.dataset.sporeId] + gap, pad * 2 - gap);
    const was = {};
    const answers = {
        offsetLeft(n) {
            if (n.dataset.sporeId === "box") { return 200; }
            if (!WIDTHS[n.dataset.sporeId] || !inRow(n)) { return null; }
            let x = pad;
            for (const k of kids()) { if (k === n) { break; } x += WIDTHS[k.dataset.sporeId] + gap; }
            return x + (parseFloat(n.style.left) || 0);
        },
        offsetTop(n) { return WIDTHS[n.dataset.sporeId] && inRow(n) ? pad + (parseFloat(n.style.top) || 0) : null; },
        offsetWidth(n) { return n.dataset.sporeId === "box" ? total() : WIDTHS[n.dataset.sporeId] && inRow(n) ? WIDTHS[n.dataset.sporeId] : null; },
        offsetHeight(n) { return n.dataset.sporeId === "box" ? 54 : WIDTHS[n.dataset.sporeId] && inRow(n) ? 30 : null; },
    };
    for (const key of Object.keys(answers)) {
        was[key] = Object.getOwnPropertyDescriptor(proto, key);
        Object.defineProperty(proto, key, { configurable: true, get() {
            const v = this.dataset && this.dataset.sporeId ? answers[key](this) : null;
            return v === null ? was[key].get.call(this) : v;
        } });
    }
    return () => { for (const key of Object.keys(was)) { Object.defineProperty(proto, key, was[key]); } };
}

test("opening a template with containers changes nothing and there is nothing to save", async () => {
    const before = JSON.stringify(alert().map((e) => [e.id, e.position, e.size, e.props.stack]));
    const s = await boot();
    assert.equal(JSON.stringify(s.E.state.model.elements.map((e) => [e.id, e.position, e.size, e.props.stack])), before);
    assert.equal(s.node("who").style.position || "", "", "blocks in a free container are drawn as before");
    assert.equal(s.E.state.dirty, false);
});

test("Arrange lines the blocks up in the order they lay in, keeps the background, and one undo takes it back", async () => {
    const mixed = alert();
    mixed.splice(2, 3, mixed[4], mixed[2], mixed[3]); // icon, msg, who
    const s = await boot(mixed);
    const before = s.copy();
    s.pick("box", "Arrange", "row");
    assert.equal(s.order(), "box bg msg who icon lone", "first in Layers = most to the left");
    assert.equal(s.by("bg").props.stack_place, "fill");
    assert.equal(s.by("box").props.stack_padding, 12, "a box with a color gets room around its blocks");
    assert.deepEqual(["icon", "who", "msg"].map((id) => s.node(id).style.order), ["0", "1", "2"]);
    s.E.undo();
    assert.equal(s.copy(), before);
});

test("back to Free puts blocks, sizes, anchors and layers where they were", async () => {
    const elements = alert();
    elements[3].placement = { anchor_h: "right", anchor_v: "top", offset_x: -210, offset_y: 10 };
    const s = await boot(elements);
    const look = () => JSON.stringify(s.E.state.model.elements.map((e) => [e.id, e.position, e.size, e.placement, e.stack_free, e.props.stack_place]));
    const before = look();
    const undo = line(s);
    try {
        s.pick("box", "Arrange", "row");
        s.select("box");
        const fits = s.panel().querySelectorAll(".ss-form-row--inline").find((r) => r.textContent.trim() === "Box fits its content");
        setValue(s.win, fits.querySelector(".ss-toggle__input"), true, ["change"]);
        s.clock.tick(1000);
        assert.equal(s.by("box").size.w, 240, "the box is as wide as what is in it");
        s.pick("box", "Arrange", "column");
        s.pick("box", "Arrange", "");
    } finally { undo(); }
    assert.equal(look(), before);
});

test("places and sizes the browser worked out end up in the model; a right anchored box keeps its right side", async () => {
    const elements = alert({ stack: "row", stack_fit: true, stack_padding: 12, stack_anchor_h: "right", stack_anchor_v: "top" });
    elements[1].props.stack_place = "fill";
    const s = await boot(elements);
    const undo = line(s);
    try {
        s.E.renderStage();
        assert.deepEqual(plain(s.by("box").size), { w: 240, h: 54 });
        assert.equal(s.by("box").position.x + 240, 600, "the right side stayed at 600");
        assert.deepEqual(["icon", "who", "msg"].map((id) => s.by(id).position.x), [12, 60, 128]);
        assert.equal(s.by("who").size.w, 60, "a text is as wide as what it says");
        // A font that loads late changes sizes: that alone is not an unsaved change.
        const saved = () => s.E.modelSignature(s.E.state.model) === s.E.state.savedSignature;
        assert.equal(saved(), true);
        s.by("box").position.x += 5;
        assert.equal(saved(), false, "moving the box is one");
    } finally { undo(); }
});

test("arrow keys and Earlier / Later change the order, one step each", async () => {
    const s = await boot(alert({ stack: "row" }));
    s.by("bg").props.stack_place = "fill";
    s.select("icon");
    s.E.nudgeSelected(1, 0);
    assert.equal(s.order(), "box bg msg icon who lone");
    s.E.nudgeSelected(0, 5);
    assert.equal(s.order(), "box bg msg icon who lone", "up and down do nothing in a row");
    s.clock.tick(1000);
    s.select("icon");
    buttonByText(s.panel(), "Later").click();
    assert.equal(s.order(), "box bg icon msg who lone");
    s.select("icon");
    const later = buttonByText(s.panel(), "Later");
    assert.ok(later.disabled || later.getAttribute("aria-disabled") === "true", "it is the last one");
    buttonByText(s.panel(), "Earlier").click();
    assert.equal(s.order(), "box bg msg icon who lone");
    assert.equal(control(s.panel(), "X"), null, "the container decides the place");
});

test("dragging a block along the row swaps it; Esc and letting go in place change nothing", async () => {
    const elements = alert({ stack: "row", stack_padding: 12 });
    elements[1].props.stack_place = "fill";
    const s = await boot(elements);
    const undo = line(s);
    const drag = (to, end) => {
        s.node("box")._rect = { left: 200, top: 100, width: 400, height: 60 };
        s.doc._elementFromPoint = s.node("box");
        fire(s.win, s.node("icon"), "mousedown", { button: 0, clientX: 230, clientY: 120 });
        for (const x of [(230 + to) / 2, to]) { fire(s.win, s.doc, "mousemove", { clientX: x, clientY: 120 }); }
        end();
    };
    const drop = (x) => () => fire(s.win, s.doc, "mouseup", { button: 0, clientX: x, clientY: 120 });
    try {
        s.select("icon");
        drag(300, drop(300));
        assert.equal(s.order(), "box bg msg icon who lone", "past the middle of its neighbour");
        s.E.undo();
        assert.equal(s.order(), "box bg msg who icon lone");
        s.select("icon");
        const before = s.copy();
        drag(238, drop(238));
        assert.equal(s.copy(), before, "a small move stays in its place");
        drag(300, () => fire(s.win, s.doc, "keydown", { key: "Escape", bubbles: true }));
        fire(s.win, s.doc, "mouseup", { button: 0, clientX: 300, clientY: 120 });
        assert.equal(s.copy(), before, "Esc puts it back");
    } finally { undo(); }
});

test("a size set by hand counts from then on", async () => {
    const elements = alert({ stack: "row", stack_fit: true });
    elements[1].props.stack_place = "fill";
    const s = await boot(elements);
    s.select("who");
    setValue(s.win, control(s.panel(), "W"), 150, ["change"]);
    s.clock.tick(1000);
    assert.equal(s.by("who").props.stack_text_fit, false);
    assert.equal(s.by("who").size.w, 150);
    s.select("bg");
    setValue(s.win, control(s.panel(), "W"), 90, ["change"]);
    s.clock.tick(1000);
    assert.equal(s.by("bg").props.stack_place, "own");
    s.select("box");
    setValue(s.win, control(s.panel(), "W"), 500, ["change"]);
    s.clock.tick(1000);
    assert.equal(s.by("box").props.stack_fit, false);
});

test("a background moves with its container and can go back in the row", async () => {
    const elements = alert({ stack: "row" });
    elements[1].props.stack_place = "fill";
    const s = await boot(elements);
    s.select("bg");
    s.E.nudgeSelected(5, 0);
    assert.equal(s.by("box").position.x, 205);
    assert.deepEqual(plain(s.by("bg").position), { x: 0, y: 0 });
    assert.equal(control(s.panel(), "X"), null);
    setValue(s.win, control(s.panel(), "Place"), "", ["change"]);
    assert.equal(s.by("bg").props.stack_place, undefined);
    assert.equal(s.node("bg").style.order, "3", "the last one: it is at the bottom of Layers");
    s.select("who");
    const choices = control(s.panel(), "Place").querySelectorAll("option").map((o) => o.value);
    assert.deepEqual(choices, ["", "own"], "a text is never a background");
});

test("a copy comes right after its original, and a new block in the row gets a place in it", async () => {
    const elements = alert({ stack: "row" });
    elements[1].props.stack_place = "fill";
    const s = await boot(elements);
    s.select("icon");
    s.E.duplicateSelected();
    assert.equal(s.order(), "box bg msg who icon2 icon lone");
    const added = await s.add("text", 1000, 10, undefined, "box");
    assert.equal(added.parent_id, "box");
    assert.equal(s.node(added.id).style.position, "relative");
});

test("hidden in the editor: the rest closes up", async () => {
    const elements = alert({ stack: "row" });
    elements[1].props.stack_place = "fill";
    const s = await boot(elements);
    const undo = line(s);
    try {
        s.E.renderStage();
        assert.equal(s.by("msg").position.x, 12 + 40 + 8 + 60 + 8);
        s.E.setLayerFlags({ h: ["who"], l: [] }, true);
        s.E.renderStage();
        assert.ok(s.node("who").classList.contains("ss-stack-gone"));
        assert.equal(s.by("msg").position.x, 12 + 40 + 8);
    } finally { undo(); }
});
