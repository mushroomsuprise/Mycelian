// Copyright (c) 2024-2026 Mycelian
// SPDX-License-Identifier: MIT
// assets/default_assets/spore_studio/rotate_tool.js: a block's own rotation on the canvas, with the
// real editor: the field, the round handle (mouse and keys), and dragging, snapping, resizing and
// moving between containers with turned blocks.

import test from "node:test";
import assert from "node:assert/strict";
import { bootEditor, blankModel, control, setValue } from "./helpers/editor_env.mjs";
import { plain } from "./helpers/env.mjs";

const rad = (d) => d * Math.PI / 180;
const near = (a, b, by = 1.01) => assert.ok(Math.abs(a - b) <= by, a + " is not " + b);

// 2D stand-ins for what the editor asks the browser: transforms written as rotate(), scale() and translate(px).
class DOMPoint { constructor(x, y) { this.x = x; this.y = y; } }
class DOMMatrix {
    constructor(css) {
        Object.assign(this, { a: 1, b: 0, c: 0, d: 1, e: 0, f: 0 });
        for (const [, fn, arg] of String(css || "").matchAll(/(\w+)\(([^)]*)\)/g)) {
            const v = arg.split(",").map(parseFloat);
            const c = Math.cos(rad(v[0])), s = Math.sin(rad(v[0]));
            this.times(fn === "rotate" ? [c, s, -s, c, 0, 0] : fn === "scale" ? [v[0], 0, 0, v[v.length - 1], 0, 0] : [1, 0, 0, 1, v[0], v[1] || 0]);
        }
    }
    times([a, b, c, d, e, f]) {
        const m = this;
        Object.assign(this, { a: m.a * a + m.c * b, b: m.b * a + m.d * b, c: m.a * c + m.c * d, d: m.b * c + m.d * d, e: m.a * e + m.c * f + m.e, f: m.b * e + m.d * f + m.f });
    }
    get isIdentity() { return Math.abs(this.a - 1) + Math.abs(this.b) + Math.abs(this.c) + Math.abs(this.d - 1) + Math.abs(this.e) + Math.abs(this.f) < 1e-9; }
    inverse() {
        const k = this.a * this.d - this.b * this.c, m = new DOMMatrix();
        Object.assign(m, { a: this.d / k, b: -this.b / k, c: -this.c / k, d: this.a / k });
        m.e = -(m.a * this.e + m.c * this.f);
        m.f = -(m.b * this.e + m.d * this.f);
        return m;
    }
    transformPoint(p) { return new DOMPoint(this.a * p.x + this.c * p.y + this.e, this.b * p.x + this.d * p.y + this.f); }
}

const block = (id, type, x, y, w, h, more = {}) => Object.assign({ id, type, position: { x, y }, size: { w, h }, props: type === "text" ? { text: id } : {}, bindings: [] }, more);

async function boot(elements) {
    const s = await bootEditor({ template: "zz", models: { zz: blankModel("zz", { design: { width: 1000, height: 700 }, elements }) } });
    Object.assign(s.win, { DOMMatrix, DOMPoint });
    s.$("#ss-canvas-wrap")._rect = { left: 0, top: 0, width: 1200, height: 900 };
    s.$(".ss-panel-canvas")._rect = { left: 0, top: 0, width: 1200, height: 900 };
    const real = s.win.getComputedStyle;
    s.win.getComputedStyle = (n) => {
        const el = n.dataset && n.dataset.sporeId && s.E.state.model.elements.find((e) => e.id === n.dataset.sporeId);
        if (!el) { return real(n); }
        return new Proxy(real(n), { get: (t, k) => k === "transform" ? (n.style.transform || "none") : k === "transformOrigin" ? el.size.w / 2 + "px " + el.size.h / 2 + "px" : t[k] });
    };
    s.T = s.win.SporeRotateTool;
    s.model = (id) => s.E.state.model.elements.find((e) => e.id === id);
    s.node = (id) => s.$('#ss-stage .ss-element[data-spore-id="' + id + '"]');
    // The middle of a block on screen (canvas at 0,0 and 100%), with the turned containers around it.
    s.middle = (id) => {
        const el = s.model(id);
        let p = { x: el.position.x + el.size.w / 2, y: el.position.y + el.size.h / 2 };
        for (let up = s.model(el.parent_id); up; up = s.model(up.parent_id)) {
            const cx = up.size.w / 2, cy = up.size.h / 2, t = rad(up.rotation || 0);
            p = { x: up.position.x + cx + (p.x - cx) * Math.cos(t) - (p.y - cy) * Math.sin(t), y: up.position.y + cy + (p.x - cx) * Math.sin(t) + (p.y - cy) * Math.cos(t) };
        }
        return p;
    };
    s.lay = () => s.E.state.model.elements.forEach((el) => {
        const c = s.middle(el.id);
        const o = s.T.outerBox({ x: c.x - el.size.w / 2, y: c.y - el.size.h / 2, w: el.size.w, h: el.size.h }, el.rotation || 0);
        s.node(el.id)._rect = { left: o.x, top: o.y, width: o.w, height: o.h };
    });
    s.pick = (id) => { const el = s.select(id); s.lay(); s.win.SporeStudioFloatbar.update(); return el; };
    s.handle = () => s.$("#ss-turn-handle");
    s.mouse = (target, type, x, y, more = {}) => target.dispatchEvent(new s.win.MouseEvent(type, Object.assign({ bubbles: true, cancelable: true, button: 0, buttons: type === "mouseup" ? 0 : 1, clientX: x, clientY: y }, more)));
    return s;
}

function turnBy(s, id, degrees, more = {}) {
    const c = s.middle(id);
    s.mouse(s.handle(), "mousedown", c.x, c.y + 100);
    for (let i = 1; i <= 8; i++) {
        const a = rad(90 + degrees * i / 8);
        s.mouse(s.doc, "mousemove", c.x + 100 * Math.cos(a), c.y + 100 * Math.sin(a), more);
    }
}

test("the box around a turned block, and how close to the corner it may go", async () => {
    const { T } = await boot([]);
    assert.deepEqual(plain(T.outerBox({ x: 10, y: 20, w: 100, h: 40 }, 0)), { x: 10, y: 20, w: 100, h: 40 });
    assert.deepEqual(plain(T.outerBox({ id: "a", x: 0, y: 100, w: 300, h: 40 }, 90)), { id: "a", x: 130, y: -30, w: 40, h: 300 });
    assert.deepEqual(plain(T.minPosition({ size: { w: 300, h: 40 }, rotation: 90 })), { x: -130, y: 0 });
    assert.deepEqual(plain(T.minPosition({ size: { w: 300, h: 40 } })), { x: 0, y: 0 });
});

test("a free turn takes whole degrees and clicks in place when straight; Shift takes steps of 15", async () => {
    const { T } = await boot([]);
    assert.equal(T.settle(20.4, false, true), 20);
    assert.equal(T.settle(88, false, true), 90);
    assert.equal(T.settle(88, false, false), 88);
    assert.equal(T.settle(98, true, true), 105);
    assert.equal(T.settle(350, false, false), -10);
    assert.equal(T.settle(180, true, true), 180);
});

test("resizing a turned block keeps the opposite corner where it is", async () => {
    const { T } = await boot([]);
    const orig = { x: 100, y: 100, w: 200, h: 80 }, box = { x: 100, y: 100, w: 260, h: 140 };
    for (const deg of [30, 90, -135]) {
        const c = Math.cos(rad(deg)), si = Math.sin(rad(deg));
        const at = T.resizedPosition(orig, box, { a: c, b: si, c: -si, d: c });
        const corner = (b) => ({ x: b.x + b.w / 2 - b.w / 2 * c + b.h / 2 * si, y: b.y + b.h / 2 - b.w / 2 * si - b.h / 2 * c });
        const was = corner(orig), is = corner(Object.assign({}, box, at));
        near(is.x, was.x);
        near(is.y, was.y);
    }
});

test("the Rotation field turns the block; 0 leaves no trace; one undo step", async () => {
    const s = await boot([block("a", "text", 100, 100, 200, 60)]);
    const el = s.pick("a");
    const host = s.$("#ss-properties-host");
    setValue(s.win, control(host, "Rotation (°)"), "30", ["change"]);
    assert.equal(el.rotation, 30);
    assert.equal(s.node("a").style.transform, "rotate(30deg)");
    setValue(s.win, control(host, "Rotation (°)"), "270", ["change"]);
    assert.equal(control(host, "Rotation (°)").value, "-90");
    setValue(s.win, control(host, "Rotation (°)"), "words", ["change"]);
    assert.equal(el.rotation, -90);
    setValue(s.win, control(host, "Rotation (°)"), "0", ["change"]);
    assert.ok(!("rotation" in el));
    assert.equal(s.node("a").style.transform, "");
    s.clock.tick(1000);
    setValue(s.win, control(host, "Rotation (°)"), "45", ["change"]);
    s.clock.tick(1000);
    s.E.undo();
    assert.equal(s.model("a").rotation, undefined);
});

test("dragging the handle turns the block around its middle, in one undo step", async () => {
    const s = await boot([block("a", "text", 100, 100, 200, 60)]);
    s.pick("a");
    assert.equal(s.handle().hidden, false);
    assert.equal(s.handle().getAttribute("role"), "slider");
    assert.equal(s.handle().style.left, "200px");
    assert.equal(s.handle().style.top, "180px", "under the block");
    turnBy(s, "a", 30);
    assert.equal(s.model("a").rotation, 30);
    assert.equal(s.handle().getAttribute("aria-valuetext"), "30 degrees");
    assert.equal(s.$("#ss-floatbar").hidden, true, "out of the way while it turns");
    s.mouse(s.doc, "mouseup", 0, 0);
    assert.deepEqual(plain(s.model("a").position), { x: 100, y: 100 });
    s.E.undo();
    assert.equal(s.model("a").rotation, undefined);
    s.E.redo();
    assert.equal(s.model("a").rotation, 30);
});

test("all the way round; with Shift in steps of 15", async () => {
    const s = await boot([block("a", "text", 300, 300, 200, 60)]);
    s.pick("a");
    turnBy(s, "a", 200, { altKey: true });
    assert.equal(s.model("a").rotation, -160);
    s.mouse(s.doc, "mouseup", 0, 0);
    s.model("a").rotation = undefined;
    s.pick("a");
    turnBy(s, "a", 50, { shiftKey: true });
    assert.equal(s.model("a").rotation, 45);
    s.mouse(s.doc, "mouseup", 0, 0);
});

test("Esc calls a turn off; a double click makes the block straight", async () => {
    const s = await boot([block("a", "text", 300, 300, 200, 60, { rotation: 20 })]);
    s.pick("a");
    turnBy(s, "a", 50);
    assert.equal(s.model("a").rotation, 70);
    s.doc.dispatchEvent(new s.win.KeyboardEvent("keydown", { key: "Escape", bubbles: true, cancelable: true }));
    assert.equal(s.model("a").rotation, 20);
    assert.equal(s.T.turning(), false);
    s.handle().dispatchEvent(new s.win.MouseEvent("dblclick", { bubbles: true }));
    assert.ok(!("rotation" in s.model("a")));
});

test("the handle works with the keyboard", async () => {
    const s = await boot([block("a", "text", 300, 300, 200, 60)]);
    s.pick("a");
    const key = (k, more = {}) => s.handle().dispatchEvent(new s.win.KeyboardEvent("keydown", Object.assign({ key: k, bubbles: true, cancelable: true }, more)));
    key("ArrowRight");
    assert.equal(s.model("a").rotation, 1);
    key("ArrowRight", { shiftKey: true });
    assert.equal(s.model("a").rotation, 15);
    key("ArrowLeft", { shiftKey: true });
    key("ArrowLeft", { shiftKey: true });
    assert.equal(s.model("a").rotation, -15);
    assert.deepEqual(plain(s.model("a").position), { x: 300, y: 300 }, "the arrows don't move the block too");
    key("Home");
    assert.ok(!("rotation" in s.model("a")));
});

test("no handle for a sound, a locked block or nothing selected", async () => {
    const s = await boot([block("a", "audio", 300, 300, 120, 32), block("b", "text", 300, 400, 120, 32)]);
    s.pick("a");
    assert.equal(s.handle().hidden, true);
    assert.equal(control(s.$("#ss-properties-host"), "Rotation (°)"), null);
    s.pick("b");
    assert.equal(s.handle().hidden, false);
    s.E.state.selectedId = null;
    s.win.SporeStudioFloatbar.update();
    assert.equal(s.handle().hidden, true);
});

test("a turned block can be dragged to the edge you see, and snaps with the box you see", async () => {
    const s = await boot([block("a", "text", 300, 300, 300, 40, { rotation: 90 })]);
    s.pick("a");
    const n = s.node("a");
    s.mouse(n, "mousedown", 450, 320);
    s.mouse(s.doc, "mousemove", 300, 320);
    s.mouse(s.doc, "mousemove", 24, 320);
    assert.equal(s.model("a").position.x, -130, "its left side at the edge of the canvas");
    s.mouse(s.doc, "mousemove", -60, 320);
    assert.equal(s.model("a").position.x, -130, "and not further");
    s.mouse(s.doc, "mouseup", -60, 320);
});

test("a block keeps its place and turn on screen when it leaves a turned container", async () => {
    const s = await boot([block("box", "container", 200, 200, 300, 200, { rotation: 30 }), block("in", "text", 40, 40, 100, 30, { parent_id: "box", rotation: 10 })]);
    s.pick("in");
    const was = s.middle("in");
    s.E.moveLayer("in", { parent: null });
    const el = s.model("in");
    assert.ok(!el.parent_id);
    assert.equal(el.rotation, 40);
    near(s.middle("in").x, was.x);
    near(s.middle("in").y, was.y);
    s.lay();
    s.E.moveLayer("in", { parent: "box" });
    assert.equal(s.model("in").rotation, 10);
    near(s.middle("in").x, was.x, 2);
    near(s.middle("in").y, was.y, 2);
});

test("a turned block counts as outside the canvas by what you see of it", async () => {
    // 300 wide and 40 high, standing up: it takes x 980 to 1020, or from 1030 on.
    const s = await boot([block("a", "text", 850, 300, 300, 40, { rotation: 90 }), block("b", "text", 900, 300, 300, 40, { rotation: 90 })]);
    assert.deepEqual(plain(s.E.outsideCanvasIds()), ["b"]);
    s.E.bringBackOntoCanvas("b");
    assert.equal(s.model("b").position.x, 830);
});

test("a rule's transform and the block's own rotation are drawn together", async () => {
    const s = await boot([block("a", "text", 100, 100, 200, 60, { rotation: 15, transforms: [{ id: "t", enabled: true, property: "scale", in_min: 0, in_max: 1, out_min: 2, out_max: 2, source: { kind: "value", value: { kind: "fixed", value: 1 } } }] })]);
    assert.match(s.node("a").style.transform, /^scale\(2\).*rotate\(15deg\)/);
});
