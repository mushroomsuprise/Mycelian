// Copyright (c) 2024-2026 Mycelian
// SPDX-License-Identifier: MIT
//
// assets/default_assets/spore_studio/bar_shapes.js: how the canvas draws the shapes of a progress
// bar and which box a bar gets with another shape. In the editor: new and old bars, undo.

import fs from "node:fs";
import path from "node:path";
import test from "node:test";
import assert from "node:assert/strict";
import { makeWindow, loadScript, plain, ROOT } from "./helpers/env.mjs";
import { bootEditor, blankModel, control, setValue } from "./helpers/editor_env.mjs";

const win = makeWindow();
loadScript(win, "assets/default_assets/spore_studio/bar_shapes.js", { expose: false });
const B = win.SporeBarShapes;

test("the shapes are the ones the exporter knows", () => {
    const py = fs.readFileSync(path.join(ROOT, "modules", "spore_studio", "bar_shapes.py"), "utf8");
    const names = /BAR_SHAPES = \(([^)]*)\)/.exec(py)[1].match(/\w+/g);
    assert.deepEqual(plain(B.OPTIONS).map((o) => o.value), names);
    assert.equal(B.RING_THICKNESS, Number(/DEFAULT_RING_THICKNESS = (\d+)/.exec(py)[1]));
    assert.equal(B.shapeOf({}), "right");
    assert.equal(B.shapeOf({ bar_shape: "star" }), "right");
});

function paint(props, pct = 40) {
    const track = win.document.createElement("div");
    const fill = win.document.createElement("div");
    fill.style.width = pct + "%";
    fill.style.height = "100%";
    track.appendChild(fill);
    B.paint(track, fill, props, pct);
    return { track, fill };
}

test("straight bars fill from their own side", () => {
    assert.equal(paint({}).fill.style.width, "40%");
    const left = paint({ bar_shape: "left" }).fill.style;
    assert.deepEqual([left.left, left.right, left.width], ["auto", "0", "40%"]);
    const up = paint({ bar_shape: "up" }).fill.style;
    assert.deepEqual([up.width, up.height, up.top, up.bottom], ["100%", "40%", "auto", "0"]);
    const down = paint({ bar_shape: "down" }).fill.style;
    assert.deepEqual([down.width, down.height, down.top || ""], ["100%", "40%", ""]);
});

test("a ring is cut out with masks old browsers know, and draws its border on both edges", () => {
    const { track, fill } = paint({ bar_shape: "ring", thickness: 20, border_width: 2, border_color: "#fff" });
    assert.match(fill.style.webkitMaskImage, /^conic-gradient\(#000 40%, transparent 40%\)$/);
    assert.match(track.style.webkitMaskImage, /calc\(100% - 20px/);
    assert.equal(track.children.length, 2);
    assert.equal(paint({ bar_shape: "ring", border_width: 0, border_color: "#fff" }).track.children.length, 1);
});

test("another shape gets a box of its own form around the same middle, and back again", () => {
    const el = { position: { x: 100, y: 200 }, size: { w: 400, h: 28 } };
    const apply = (from, to) => {
        const box = plain(B.boxFor(el, from, to));
        if (box) { el.position = { x: box.x, y: box.y }; el.size = { w: box.w, h: box.h }; }
        return box;
    };
    assert.equal(apply(undefined, "left"), null, "the same form");
    assert.deepEqual(apply("left", "up"), { x: 286, y: 14, w: 28, h: 400 });
    assert.equal(apply("up", "down"), null);
    assert.deepEqual(apply("down", "ring"), { x: 220, y: 134, w: 160, h: 160 });
    assert.deepEqual(apply("ring", "right"), { x: 100, y: 200, w: 400, h: 28 }, "its old length and height");
    assert.equal(el.bar_box, undefined);
    assert.equal(B.boxFor({ size: {} }, "right", "up"), null);
});

test("in the editor: an old bar stays as it is until a shape is picked; one undo puts it back", async () => {
    const bar = { id: "goal", type: "progress_bar", category: "Elements", position: { x: 100, y: 200 }, size: { w: 400, h: 28 }, props: {} };
    const s = await bootEditor({ template: "zz", models: { zz: blankModel("zz", { elements: [bar] }) } });
    const goal = () => s.E.state.model.elements.find((e) => e.id === "goal");
    s.select("goal");
    const host = () => s.$("#ss-properties-host");
    const shape = host().querySelector('[data-prop="bar_shape"] select') || control(host(), "Shape");
    assert.equal(shape.value, "right", "shown as left to right");
    assert.equal(goal().props.bar_shape, undefined, "and nothing is written");
    setValue(s.win, shape, "ring", ["change"]);
    s.clock.tick(1000);
    assert.equal(goal().props.bar_shape, "ring");
    assert.deepEqual(plain(goal().size), { w: 160, h: 160 });
    s.E.undo();
    assert.equal(goal().props.bar_shape, undefined);
    assert.deepEqual(plain(goal().size), { w: 400, h: 28 });
    const fresh = await s.add("progress_bar");
    assert.equal(fresh.props.bar_shape, "right", "new bars say which way they go");
});
