// Copyright (c) 2024-2026 Mycelian
// SPDX-License-Identifier: MIT
//
// Spore Studio arranging math (assets/default_assets/spore_studio/arrange_tools.js): align,
// distribute, the selection box, and where a new block goes. What the editor does with it is in
// multi_select.test.mjs.

import test from "node:test";
import assert from "node:assert/strict";
import { makeWindow, loadScript, plain } from "./helpers/env.mjs";

const win = makeWindow();
loadScript(win, "assets/default_assets/spore_studio/arrange_tools.js", { expose: false });
const A = win.SporeArrange;
const box = (id, x, y, w, h) => ({ id, x, y, w, h });
const moved = (boxes, moves) => plain(moves).map((m) => {
    const b = boxes.find((x) => x.id === m.id);
    return [m.id, b.x + m.dx, b.y + m.dy];
});

test("align: with each other, by the box around them", () => {
    const b = [box("a", 10, 20, 100, 40), box("b", 50, 100, 60, 20)];
    assert.deepEqual(moved(b, A.align(b, "left")), [["a", 10, 20], ["b", 10, 100]]);
    assert.deepEqual(moved(b, A.align(b, "right")), [["a", 10, 20], ["b", 50, 100]]);
    assert.deepEqual(moved(b, A.align(b, "center")), [["a", 10, 20], ["b", 30, 100]]);
    assert.deepEqual(moved(b, A.align(b, "top")), [["a", 10, 20], ["b", 50, 20]]);
    assert.deepEqual(moved(b, A.align(b, "middle")), [["a", 10, 50], ["b", 50, 60]]);
    assert.deepEqual(moved(b, A.align(b, "bottom")), [["a", 10, 80], ["b", 50, 100]]);
    assert.deepEqual(plain(A.align(b, "sideways")), []);
    assert.deepEqual(plain(A.align([], "left")), []);
});

test("align: inside a frame, rounded to whole pixels", () => {
    const b = [box("a", 3, 3, 101, 51)];
    const f = { x: 0, y: 0, w: 800, h: 200 };
    assert.deepEqual(moved(b, A.align(b, "center", f)), [["a", 350, 3]]);
    assert.deepEqual(moved(b, A.align(b, "bottom", f)), [["a", 3, 149]]);
});

test("distribute: the same gap, the outer two stay, also when they overlap", () => {
    const b = [box("c", 300, 0, 100, 10), box("a", 0, 5, 50, 10), box("b", 60, 9, 50, 10)];
    assert.deepEqual(moved(b, A.distribute(b, "x")), [["a", 0, 5], ["b", 150, 9], ["c", 300, 0]]);
    const t = [box("a", 0, 0, 10, 40), box("b", 0, 10, 10, 40), box("c", 0, 50, 10, 40)];
    assert.deepEqual(moved(t, A.distribute(t, "y")), [["a", 0, 0], ["b", 0, 25], ["c", 0, 50]]);
    assert.deepEqual(plain(A.distribute(b.slice(0, 2), "x")), []);
});

test("the selection box catches what it touches, and looks inside what it was drawn in", () => {
    const nodes = [
        { id: "bg", box: box("", 0, 0, 800, 400), kids: [] },
        { id: "panel", box: box("", 100, 100, 400, 200), kids: [
            { id: "in1", box: box("", 120, 120, 50, 20), kids: [] }, { id: "in2", box: box("", 120, 200, 50, 20), kids: [] }] },
        { id: "line", box: box("", 20, 50, 200, 0), kids: [] },
    ];
    assert.deepEqual(plain(A.caught({ x: 110, y: 110, w: 30, h: 40 }, nodes)), ["in1"]);
    assert.deepEqual(plain(A.caught({ x: 50, y: 40, w: 100, h: 100 }, nodes)), ["panel", "line"]);
    assert.deepEqual(plain(A.caught({ x: 600, y: 10, w: 20, h: 20 }, nodes)), []);
    assert.deepEqual(plain(A.boxBetween({ x: 9, y: 2 }, { x: 4, y: 8 })), { x: 4, y: 2, w: 5, h: 6 });
});

test("keepInside: a group stops together at the top and left edge", () => {
    const b = [box("a", 5, 30, 10, 10), box("b", 50, 8, 10, 10)];
    assert.deepEqual(plain(A.keepInside(b, -20, -20)), { dx: -5, dy: -8 });
    assert.deepEqual(plain(A.keepInside(b, 20, -3)), { dx: 20, dy: -3 });
    assert.deepEqual(plain(A.keepInside([box("a", -9, 0, 5, 5)], -4, 0)), { dx: 0, dy: 0 }, "already outside: no jump back");
    assert.deepEqual(plain(A.keepInside([], -4, 2)), { dx: -4, dy: 2 });
});

test("freeSpot: the middle when free, else the nearest free place, else a step aside", () => {
    const area = { x: 0, y: 0, w: 800, h: 400 };
    const want = box("", 300, 170, 200, 60);
    assert.deepEqual(plain(A.freeSpot(want, [], area)), { x: 300, y: 170 });
    const first = box("", 300, 170, 200, 60);
    assert.deepEqual(plain(A.freeSpot(want, [first], area)), { x: 300, y: 246 }, "right below it");
    const second = box("", 300, 246, 200, 60);
    assert.deepEqual(plain(A.freeSpot(want, [first, second], area)), { x: 300, y: 94 }, "then above");
    // A background doesn't count as taken.
    assert.deepEqual(plain(A.freeSpot(want, [box("", 0, 0, 800, 400)], area)), { x: 300, y: 170 });
    // Nothing free: never exactly on top.
    const big = box("", 50, 50, 700, 300);
    const used = [box("", 50, 50, 450, 300)];
    for (let n = 0; n < 6; n++) {
        const at = plain(A.freeSpot(big, used, area));
        assert.ok(!used.some((o) => Math.abs(o.x - at.x) < 5 && Math.abs(o.y - at.y) < 5), JSON.stringify([n, at, used]));
        assert.ok(at.x >= 0 && at.y >= 0 && at.x + big.w <= 800 && at.y + big.h <= 400);
        used.push(box("", at.x, at.y, big.w, big.h));
    }
});

test("newBlockScale: 1 up to 720p, 2 on 1080p and on a phone canvas, never more than 60% of it", () => {
    const text = { w: 320, h: 60 };
    const k = (w, h, size = text) => A.newBlockScale(size, { w, h });
    assert.equal(k(800, 200), 1);
    assert.equal(k(1280, 720), 1);
    assert.equal(k(1920, 1080), 2);
    assert.equal(k(1080, 1920), 2);
    assert.equal(k(3840, 2160), 4);
    assert.equal(k(1920, 1080, { w: 1280, h: 720 }), 1);
    assert.equal(k(1920, 1080, { w: 640, h: 360 }), 1.5);
    assert.equal(A.newBlockScale(text, { w: 1920, h: 1080 }, { w: 300, h: 200 }), 1, "a small container");
    assert.equal(A.newBlockScale(text, null), 1);
});
