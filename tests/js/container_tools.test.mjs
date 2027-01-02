// Copyright (c) 2024-2026 Mycelian
// SPDX-License-Identifier: MIT
// assets/default_assets/spore_studio/container_tools.js: the Scenes editor's sums (boxes on top of
// each other, boxes outside the scene, a scene and its boxes at another resolution).

import test from "node:test";
import assert from "node:assert/strict";
import { makeWindow, loadScript, plain } from "./helpers/env.mjs";

const win = makeWindow();
loadScript(win, "assets/default_assets/spore_studio/container_tools.js");
const T = win.MycelianContainerTools;
const SCENE = { width: 1920, height: 1080 };
const box = (x, y, w, h, over = {}) => Object.assign({ x, y, w, h, padding: { t: 0, r: 0, b: 0, l: 0 }, link: null, fit: "native", design_width: null, design_height: null }, over);

test("onTopOfEachOther: a box on a background, not two boxes that only touch or overlap a bit", () => {
    assert.equal(T.onTopOfEachOther(box(0, 0, 1920, 1080), box(100, 100, 300, 200)), true);
    assert.equal(T.onTopOfEachOther(box(0, 0, 300, 200), box(0, 200, 300, 200)), false);
    assert.equal(T.onTopOfEachOther(box(0, 0, 300, 200), box(0, 180, 300, 200)), false);
});

test("outside and inside: only a box with nothing in the scene counts, and it comes back by the shortest way", () => {
    assert.equal(T.outside(box(1920, 0, 100, 100), SCENE), true);
    assert.equal(T.outside(box(1919, 0, 100, 100), SCENE), false);
    assert.equal(T.outside(box(0, -100, 100, 100), SCENE), true);
    assert.deepEqual(plain(T.inside(box(2500, 300, 400, 300), SCENE)), { x: 1520, y: 300 });
    assert.deepEqual(plain(T.inside(box(-900, 2000, 400, 300), SCENE)), { x: 0, y: 780 });
    assert.deepEqual(plain(T.inside(box(50, 50, 4000, 300), SCENE)), { x: 0, y: 50 }, "bigger than the scene: from its left edge");
    assert.deepEqual(plain(T.centered(box(0, 0, 400, 301), SCENE)), { x: 760, y: 390 });
});

test("resizeScene: same shape scales everything; boxes that touched still touch", () => {
    const m = Object.assign({ spacing: 15, slots: [
        box(0, 0, 1920, 1080),
        box(33, 100, 401, 301, { padding: { t: 9, r: 0, b: 0, l: 3 } }),
        box(434, 100, 401, 301, { link: { min_px: 90, max_px: 300 } }),
        box(0, 0, 1, 1, { link: { min_px: 0, max_px: null } }),
    ] }, SCENE);
    T.resizeScene(m, 1280, 720);
    assert.deepEqual([m.width, m.height, m.spacing], [1280, 720, 10]);
    const [bg, a, b, dot] = m.slots;
    assert.deepEqual([bg.x, bg.y, bg.w, bg.h], [0, 0, 1280, 720]);
    assert.equal(a.x + a.w, b.x);
    assert.deepEqual(plain(a.padding), { t: 6, r: 0, b: 0, l: 2 });
    assert.deepEqual(plain(b.link), { min_px: 60, max_px: 200 });
    assert.deepEqual([dot.w, dot.h, dot.link.max_px], [1, 1, null], "never smaller than a pixel");
});

test("resizeScene: another shape keeps the boxes' proportions, in the middle; a background fills it", () => {
    const m = Object.assign({ spacing: 0, slots: [box(0, 0, 1920, 1080), box(960, 540, 400, 200)] }, SCENE);
    T.resizeScene(m, 1080, 1920);
    assert.deepEqual([m.slots[0].w, m.slots[0].h], [1080, 1920]);
    const b = m.slots[1];
    assert.deepEqual([b.x, b.y, b.w, b.h], [540, 960, 225, 113]);
});

test("resizeScene: what is in a box shrinks with it; shared spaces and a background in another shape don't", () => {
    const fits = (m) => plain(m.slots.map((o) => [o.fit, o.design_width, o.design_height]));
    const make = () => Object.assign({ spacing: 0, slots: [
        box(0, 0, 1920, 1080),
        box(100, 100, 400, 300, { padding: { t: 10, r: 0, b: 0, l: 20 } }),
        box(600, 100, 400, 300, { link: { min_px: 0, max_px: null } }),
        box(600, 500, 400, 300, { fit: "scale", design_width: 800, design_height: 600 }),
    ] }, SCENE);
    const same = make();
    T.resizeScene(same, 1280, 720);
    assert.deepEqual(fits(same), [["scale", 1920, 1080], ["scale", 380, 290], ["native", null, null], ["scale", 800, 600]]);
    const other = make();
    T.resizeScene(other, 1080, 1920);
    assert.deepEqual(fits(other)[0], ["native", null, null], "a background fills the new shape itself");
    assert.equal(other.slots[1].fit, "scale");
    const kept = make();
    T.resizeScene(kept, 1920, 1200);
    assert.deepEqual(fits(kept)[1], ["native", null, null], "nothing gets smaller or bigger");
});
