// Copyright (c) 2024-2026 Mycelian
// SPDX-License-Identifier: MIT
//
// Spore Studio canvas tools (assets/default_assets/spore_studio/canvas_tools.js): resize-handle
// math, snapping, guide lines and drawing the guides on a stage. The script is pure geometry
// plus a little DOM, so it loads alone in a small window (no editor boot). The editor's use of
// it is covered in editor_canvas.test.mjs.

import test from "node:test";
import assert from "node:assert/strict";
import { makeWindow, loadScript, plain, xfail } from "./helpers/env.mjs";

const SRC = "assets/default_assets/spore_studio/canvas_tools.js";

function load() {
    const win = makeWindow();
    loadScript(win, SRC, { expose: false });
    return { win, T: win.SporeCanvasTools, doc: win.document };
}

const { T } = load();
const O = { x: 100, y: 50, w: 200, h: 100 };
const resize = (dir, dx, dy, opts, orig = O) => plain(T.resizeBox(orig, dir, dx, dy, opts));
const CANVAS = { x: 0, y: 0, w: 800, h: 400, kind: "canvas" };

/* ------------------------------------------------------------------ constants */

test("handles: eight, bottom-right first, each with a label", () => {
    assert.equal(T.HANDLES.length, 8);
    assert.equal(T.HANDLES[0], "se");
    assert.deepEqual(plain(T.HANDLES).slice().sort(), ["e", "n", "ne", "nw", "s", "se", "sw", "w"]);
    for (const h of T.HANDLES) { assert.ok(T.HANDLE_LABELS[h], h); }
    assert.equal(T.HANDLE_LABELS.nw, "top-left corner");
    assert.equal(T.HANDLE_LABELS.s, "bottom edge");
    assert.equal(T.SNAP_SCREEN_PX, 6);
});

/* ------------------------------------------------------------------ resizeBox */

test("resizeBox: no handle, an unknown one or no movement leaves the box as it was", () => {
    for (const dir of ["", null, undefined, "zz", "x"]) { assert.deepEqual(resize(dir, 40, 40), O, String(dir)); }
    assert.deepEqual(resize("se", 0, 0), O);
    assert.deepEqual(resize("se", NaN, "abc"), O, "moves that aren't numbers count as 0");
});

test("resizeBox: string and broken numbers are read safely", () => {
    assert.deepEqual(resize("se", "10", "5", undefined, { x: "100", y: "50", w: "200", h: "100" }), { x: 100, y: 50, w: 210, h: 105 });
    assert.deepEqual(resize("", 0, 0, undefined, { x: "abc", y: null, w: 0, h: -5 }), { x: 0, y: 0, w: 1, h: 1 }, "sizes are at least 1");
    assert.deepEqual(resize("se", 5, 5, undefined, {}), { x: 0, y: 0, w: 6, h: 6 });
});

test("resizeBox: minimums can be strings; nothing goes below 1px", () => {
    assert.deepEqual(resize("e", -1000, 0, { min: { w: "30", h: "x" } }), { x: 100, y: 50, w: 30, h: 100 });
    assert.deepEqual(resize("se", -1000, -1000, { min: { w: 0, h: -4 } }), { x: 100, y: 50, w: 1, h: 1 });
    assert.deepEqual(resize("nw", 1000, 1000), { x: 299, y: 149, w: 1, h: 1 }, "the bottom-right corner stays put");
});

test("resizeBox: keepRatio on a corner follows the axis given as lead", () => {
    assert.deepEqual(resize("se", 100, 10, { keepRatio: true, lead: "y" }), { x: 100, y: 50, w: 220, h: 110 });
    assert.deepEqual(resize("se", 10, 100, { keepRatio: true, lead: "x" }), { x: 100, y: 50, w: 210, h: 105 });
    // Without a lead the axis that changed more (relative to its size) decides.
    assert.deepEqual(resize("se", 40, 30, { keepRatio: true }), { x: 100, y: 50, w: 260, h: 130 }, "+30% height beats +20% width");
    assert.deepEqual(resize("sw", -40, 0, { keepRatio: true }), { x: 60, y: 50, w: 240, h: 120 }, "the right edge stays put");
});

test("resizeBox: keepRatio on a top or bottom edge grows the width around the middle", () => {
    assert.deepEqual(resize("n", 0, -50, { keepRatio: true }), { x: 50, y: 0, w: 300, h: 150 });
    assert.deepEqual(resize("s", 999, 50, { keepRatio: true }), { x: 50, y: 50, w: 300, h: 150 }, "dx is ignored on the bottom edge");
});

test("resizeBox: keepRatio never goes under either minimum", () => {
    assert.deepEqual(resize("se", -195, -95, { keepRatio: true, min: { w: 10, h: 40 } }), { x: 100, y: 50, w: 80, h: 40 });
});

test("resizeBox: bounds stop the top and left edges only", () => {
    assert.deepEqual(resize("n", 0, -100, { bounds: { x: 0, y: 40 } }), { x: 100, y: 40, w: 200, h: 110 });
    assert.deepEqual(resize("se", 1000, 1000, { bounds: { x: 0, y: 0 } }), { x: 100, y: 50, w: 1200, h: 1100 }, "right/bottom drags are free");
    assert.deepEqual(resize("w", -500, 0, { bounds: { x: null, y: 0 } }), { x: -400, y: 50, w: 700, h: 100 }, "a null bound is no bound");
    assert.deepEqual(resize("w", -500, 0, { bounds: { x: -20 } }), { x: -20, y: 50, w: 320, h: 100 }, "a negative bound (inside a container) works too");
    // With keepRatio the following side can't push the other edge out either.
    assert.deepEqual(resize("w", -300, 0, { keepRatio: true, bounds: { x: 0, y: 0 } }), { x: 0, y: 25, w: 300, h: 150 });
    assert.deepEqual(resize("n", 0, -300, { keepRatio: true, bounds: { y: 0 } }), { x: 50, y: 0, w: 300, h: 150 });
});

test("resizeBox: keepRatio on a side handle keeps the edges it grows around inside the bounds", () => {
    assert.deepEqual(resize("w", -300, 0, { keepRatio: true, bounds: { x: 0, y: 30 } }), { x: 0, y: 30, w: 300, h: 150 });
    assert.deepEqual(resize("e", 200, 0, { keepRatio: true, bounds: { x: 0, y: 40 } }), { x: 100, y: 40, w: 400, h: 200 });
    assert.deepEqual(resize("s", 0, 200, { keepRatio: true, bounds: { x: 90, y: 0 } }), { x: 90, y: 50, w: 600, h: 300 });
});

test("resizeBox: fractional drags round to whole pixels and keep the opposite edge exact", () => {
    for (const d of [0.4, 0.5, 0.6, 3.3, -7.7]) {
        const w = resize("w", d, 0);
        const n = resize("n", 0, d);
        const e = resize("e", d, 0);
        for (const b of [w, n, e]) {
            for (const k of ["x", "y", "w", "h"]) { assert.ok(Number.isInteger(b[k]), `${d} ${k}`); }
        }
        assert.equal(w.x + w.w, 300, `w ${d}`);
        assert.equal(n.y + n.h, 150, `n ${d}`);
        assert.equal(e.x, 100, `e ${d}`);
    }
});

test("resizeBox: does not change the box it was given", () => {
    const orig = { x: 1, y: 2, w: 3, h: 4 };
    T.resizeBox(orig, "nw", -10, -10, { keepRatio: true });
    assert.deepEqual(orig, { x: 1, y: 2, w: 3, h: 4 });
});

/* ------------------------------------------------------------------ snapTargets / bestSnap */

test("snapTargets: frame kind, element ids and edges plus centres on both axes", () => {
    const tg = T.snapTargets({ x: 10, y: 20, w: 100, h: 50, kind: "parent" }, [{ id: "a", x: 0, y: 0, w: 10, h: 10 }]);
    assert.deepEqual(plain(tg.x.map((t) => [t.v, t.kind, t.id])), [[10, "parent", ""], [60, "parent", ""], [110, "parent", ""], [0, "element", "a"], [5, "element", "a"], [10, "element", "a"]]);
    assert.deepEqual(plain(tg.y.map((t) => t.v)), [20, 45, 70, 0, 5, 10]);
    assert.deepEqual(plain(tg.x[0].box), { x: 10, y: 20, w: 100, h: 50 }, "the box is kept so guides can span it");
});

test("snapTargets: a frame without kind is the canvas; no frame, null boxes and bad numbers are fine", () => {
    assert.equal(T.snapTargets({ x: 0, y: 0, w: 10, h: 10 }, []).x[0].kind, "canvas");
    const tg = T.snapTargets(null, [null, { x: "5", y: "abc", w: -10, h: 4 }, undefined]);
    assert.deepEqual(plain(tg.x.map((t) => t.v)), [5, 5, 5], "a negative width counts as 0");
    assert.deepEqual(plain(tg.y.map((t) => t.v)), [0, 2, 4]);
    assert.equal(tg.x[0].id, "", "a box without id gets an empty one");
    assert.deepEqual(plain(T.snapTargets(null, null)), { x: [], y: [] });
});

test("bestSnap: the smallest move within the threshold, 0 when nothing is close", () => {
    const tg = [{ v: 100 }, { v: 205 }];
    assert.equal(T.bestSnap([97], tg, 6), 3);
    assert.equal(T.bestSnap([94], tg, 6), 6, "the threshold itself still snaps");
    assert.equal(T.bestSnap([93], tg, 6), 0);
    assert.equal(T.bestSnap([97, 204], tg, 6), 1, "the closest of several edges wins");
    assert.equal(T.bestSnap([102], tg, 6), -2, "moves can go either way");
    assert.equal(T.bestSnap([100], tg, 6), 0, "already lined up: no move");
    assert.equal(T.bestSnap([150], [{ v: 145 }, { v: 155 }], 5), -5, "a tie keeps the first target");
    assert.equal(T.bestSnap([1], null, 6), 0);
    assert.equal(T.bestSnap([1], [], 6), 0);
});

/* ------------------------------------------------------------------ findGuides */

test("findGuides: one line per lined-up value, merged over every box on it", () => {
    const tg = T.snapTargets(null, [{ id: "a", x: 100, y: 0, w: 50, h: 20 }, { id: "b", x: 100, y: 300, w: 80, h: 20 }]);
    const g = T.findGuides({ x: 100, y: 100, w: 30, h: 30 }, tg);
    const xs = plain(g.lines.filter((l) => l.axis === "x"));
    assert.deepEqual(xs, [{ axis: "x", v: 100, from: 0, to: 320 }], "both boxes share the left edge: one line over all three");
    assert.equal(g.labels.length, 1);
    assert.deepEqual(plain(g.labels[0]), { axis: "x", x: 100, y: 60, from: 20, to: 100, gap: 80, text: "80 px" }, "the nearer box's gap");
});

test("findGuides: half a pixel either way still counts as lined up", () => {
    const tg = T.snapTargets(null, [{ id: "a", x: 0, y: 0, w: 101, h: 10 }]);
    assert.ok(T.findGuides({ x: 50, y: 40, w: 0, h: 10 }, tg).lines.some((l) => l.axis === "x" && l.v === 50.5));
    assert.ok(!T.findGuides({ x: 49.9, y: 40, w: 0, h: 10 }, tg).lines.some((l) => l.axis === "x" && l.v === 50.5));
});

test("findGuides: horizontal lines and gaps to the left and right", () => {
    const tg = T.snapTargets(null, [{ id: "a", x: 0, y: 10, w: 40, h: 20 }, { id: "b", x: 300, y: 10, w: 40, h: 20 }]);
    const g = T.findGuides({ x: 100, y: 10, w: 50, h: 20 }, tg);
    const ys = plain(g.lines.filter((l) => l.axis === "y").map((l) => [l.v, l.from, l.to]));
    assert.deepEqual(ys, [[10, 0, 340], [20, 0, 340], [30, 0, 340]]);
    const label = plain(g.labels.find((l) => l.axis === "y"));
    assert.deepEqual(label, { axis: "y", x: 70, y: 10, from: 40, to: 100, gap: 60, text: "60 px" }, "60px to a beats 150px to b");
});

test("findGuides: `which` limits the edges checked; no targets means no guides", () => {
    const tg = T.snapTargets(CANVAS, []);
    const box = { x: 0, y: 0, w: 400, h: 200 };
    assert.equal(T.findGuides(box, tg).lines.length, 4, "left, x centre, top, y centre");
    const only = plain(T.findGuides(box, tg, { x: [400] }).lines);
    assert.deepEqual(only, [{ axis: "x", v: 400, from: 0, to: 400 }], "just the right edge on the canvas centre");
    assert.deepEqual(plain(T.findGuides(box, null)), { lines: [], labels: [] });
    assert.deepEqual(plain(T.findGuides(box, {})), { lines: [], labels: [] });
});

/* ------------------------------------------------------------------ snapMove / snapResize */

test("snapMove: without targets it only rounds", () => {
    const m = plain(T.snapMove({ x: 10.4, y: 20.6, w: 5, h: 5 }, null, 6));
    assert.deepEqual(m, { x: 10, y: 21, snappedX: false, snappedY: false, guides: { lines: [], labels: [] } });
});

test("snapMove: snaps each axis on its own and reports guides for the final spot", () => {
    const tg = T.snapTargets(CANVAS, [{ id: "a", x: 500, y: 300, w: 100, h: 50 }]);
    const m = T.snapMove({ x: 497, y: 183, w: 20, h: 20 }, tg, 6);
    assert.deepEqual([m.x, m.y, m.snappedX, m.snappedY], [500, 180, true, true], "left on a's left; bottom on the canvas centre");
    assert.ok(m.guides.lines.some((l) => l.axis === "x" && l.v === 500));
    assert.ok(m.guides.lines.some((l) => l.axis === "y" && l.v === 200));
    const label = m.guides.labels.find((l) => l.axis === "x");
    assert.equal(label.text, "100 px", "gap from the box's bottom (200) to a's top (300)");
    // Already lined up: guides, but no snap reported.
    const still = T.snapMove({ x: 500, y: 180, w: 20, h: 20 }, tg, 6);
    assert.deepEqual([still.snappedX, still.snappedY], [false, false]);
    assert.ok(still.guides.lines.length >= 2);
});

test("snapResize: without targets it is resizeBox with no guides", () => {
    const r = plain(T.snapResize(O, "se", 13, 7, {}, null, 6));
    assert.deepEqual(r, { box: resize("se", 13, 7), guides: { lines: [], labels: [] } });
    assert.deepEqual(plain(T.snapResize(O, "se", 13, 7, undefined, null, 6)).box, resize("se", 13, 7));
});

test("snapResize: only the dragged edge snaps", () => {
    const tg = T.snapTargets(null, [{ id: "a", x: 320, y: 0, w: 10, h: 10 }]);
    const e = T.snapResize(O, "e", 17, 0, {}, tg, 6);
    assert.deepEqual(plain(e.box), { x: 100, y: 50, w: 220, h: 100 }, "right edge 317 -> 320");
    assert.deepEqual(plain(e.guides.lines.map((l) => [l.axis, l.v])), [["x", 320]]);
    // The left edge is at 100, nowhere near; the west handle at 103 isn't near 320 either.
    const w = T.snapResize(O, "w", 3, 0, {}, tg, 6);
    assert.deepEqual(plain(w.box), resize("w", 3, 0));
    assert.equal(w.guides.lines.length, 0, "the edges that weren't dragged are not checked");
});

test("snapResize: top and left edges snap onto targets too", () => {
    const tg = T.snapTargets(null, [{ id: "a", x: 0, y: 0, w: 90, h: 40 }]);
    const nw = plain(T.snapResize(O, "nw", -8, -12, {}, tg, 6).box);
    assert.deepEqual(nw, { x: 90, y: 40, w: 210, h: 110 }, "left 92 -> 90, top 38 -> 40; bottom-right stays");
});

test("snapResize: with keepRatio on a corner the closer snap leads and the other follows the ratio", () => {
    // A Shift drag of (10, 0) alone gives 210 x 105: right edge 310, bottom 155.
    assert.deepEqual(resize("se", 10, 0, { keepRatio: true }), { x: 100, y: 50, w: 210, h: 105 });
    // Right edge 3 from 313, bottom 5 from 160: x is closer, so it leads and the height follows.
    const tg = T.snapTargets(null, [{ id: "a", x: 0, y: 0, w: 313, h: 160 }]);
    const r = T.snapResize(O, "se", 10, 0, { keepRatio: true }, tg, 6);
    assert.deepEqual(plain(r.box), { x: 100, y: 50, w: 213, h: 107 });
    assert.deepEqual(plain(r.guides.lines.map((l) => [l.axis, l.v])), [["x", 313]], "only the snapped edge gets a guide");
});

xfail(test, "snapResize: with keepRatio, a closer snap on the following axis lands that edge on the target",
    "BUG: canvas_tools.js snapResize adds the y snap (measured from the ratio-derived bottom edge) to the raw dy, so a mostly horizontal Shift drag snapped by its bottom edge shrinks to 204x102 and misses the target",
    () => {
        // Right edge 6 from 316, bottom 2 from 157: y is closer and should lead to h 107.
        const tg = T.snapTargets(null, [{ id: "a", x: 0, y: 0, w: 316, h: 157 }]);
        const r = T.snapResize(O, "se", 10, 0, { keepRatio: true }, tg, 6);
        assert.equal(r.box.y + r.box.h, 157);
    });

test("snapResize: does not change the options it was given", () => {
    const opts = { keepRatio: true };
    T.snapResize(O, "se", 0, 6, opts, T.snapTargets(null, [{ x: 0, y: 0, w: 10, h: 158 }]), 6);
    assert.deepEqual(opts, { keepRatio: true });
});

/* ------------------------------------------------------------------ renderGuides / clearGuides */

function stage() {
    const s = load();
    const el = s.doc.createElement("div");
    el.appendChild(s.doc.createElement("div"));
    s.doc.body.appendChild(el);
    return Object.assign(s, { stage: el, layers: () => el.querySelectorAll(".ss-snap-layer") });
}

const GUIDES = {
    lines: [{ axis: "x", v: 100, from: 10, to: 60 }, { axis: "y", v: 40, from: 5, to: 5 }],
    labels: [{ axis: "x", x: 100, y: 35, from: 20, to: 50, gap: 30, text: "30 px" }, { axis: "y", x: 70, y: 40, from: 60, to: 80, gap: 20, text: "20 px" }],
};

test("renderGuides: a hidden layer on top of the stage with one div per line, gap and label", () => {
    const s = stage();
    T.renderGuides(s.stage, GUIDES);
    const layer = s.stage.lastChild;
    assert.ok(layer.classList.contains("ss-snap-layer"));
    assert.equal(layer.getAttribute("aria-hidden"), "true");
    const kids = Array.from(layer.children).map((c) => c.className);
    assert.deepEqual(kids, ["ss-snap-guide ss-snap-guide--v", "ss-snap-guide ss-snap-guide--h",
        "ss-snap-gap ss-snap-gap--v", "ss-snap-label", "ss-snap-gap ss-snap-gap--h", "ss-snap-label"]);
    const [v, h, gv, lv, gh, lh] = Array.from(layer.children);
    assert.deepEqual([v.style.left, v.style.top, v.style.height], ["100px", "10px", "50px"]);
    assert.deepEqual([h.style.top, h.style.left, h.style.width], ["40px", "5px", "0px"]);
    assert.deepEqual([gv.style.left, gv.style.top, gv.style.height], ["100px", "20px", "30px"]);
    assert.deepEqual([lv.style.left, lv.style.top, lv.textContent], ["100px", "35px", "30 px"]);
    assert.deepEqual([gh.style.top, gh.style.left, gh.style.width], ["40px", "60px", "20px"]);
    assert.equal(lh.textContent, "20 px");
});

test("renderGuides: the origin shifts everything (blocks inside a container)", () => {
    const s = stage();
    T.renderGuides(s.stage, GUIDES, { x: 15, y: 25 });
    const [v, h, gv, lv] = Array.from(s.stage.lastChild.children);
    assert.deepEqual([v.style.left, v.style.top], ["115px", "35px"]);
    assert.deepEqual([h.style.top, h.style.left], ["65px", "20px"]);
    assert.deepEqual([gv.style.left, gv.style.top], ["115px", "45px"]);
    assert.deepEqual([lv.style.left, lv.style.top], ["115px", "60px"]);
});

test("renderGuides: drawing again reuses one layer, replaces its content and keeps it last", () => {
    const s = stage();
    T.renderGuides(s.stage, GUIDES);
    const layer = s.stage.lastChild;
    s.stage.appendChild(s.doc.createElement("span"));
    T.renderGuides(s.stage, { lines: [{ axis: "x", v: 1, from: 0, to: 1 }] });
    assert.equal(s.layers().length, 1);
    assert.equal(s.stage.lastChild, layer, "moved back over the block added after it");
    assert.equal(layer.children.length, 1);
    assert.equal(s.stage.children.length, 3);
});

test("renderGuides: nothing to draw removes the layer; clearGuides removes it too", () => {
    const s = stage();
    T.renderGuides(s.stage, GUIDES);
    T.renderGuides(s.stage, { lines: [], labels: [] });
    assert.equal(s.layers().length, 0);
    T.renderGuides(s.stage, GUIDES);
    T.renderGuides(s.stage, null);
    assert.equal(s.layers().length, 0);
    T.renderGuides(s.stage, { labels: [GUIDES.labels[0]] });
    assert.equal(s.layers().length, 1, "labels alone are enough");
    T.clearGuides(s.stage);
    assert.equal(s.layers().length, 0);
    assert.equal(s.stage.children.length, 1, "the stage's own children stay");
    T.clearGuides(s.stage);
});

test("renderGuides / clearGuides: a missing stage is ignored", () => {
    T.renderGuides(null, GUIDES);
    T.renderGuides(undefined, null);
    T.clearGuides(null);
});

/* ------------------------------------------------------------------ scaling */

test("scaleCssPx: scales lengths, leaves addresses, colors and other units alone", () => {
    assert.equal(T.scaleCssPx("0 2px 4px #000", 2), "0 4px 8px #000");
    assert.equal(T.scaleCssPx("margin:-1.5px .5px 1em 50%", 2), "margin:-3px 1px 1em 50%");
    assert.equal(T.scaleCssPx("background: url('/a/icon-10px.png') 10px 0", 3), "background: url('/a/icon-10px.png') 30px 0");
    assert.equal(T.scaleCssPx("minmax(60px,22%)", 1.5), "minmax(90px,22%)");
});

test("scaleElement: box and pixel settings scale; counts, times and text don't", () => {
    const el = {
        type: "list", size: { w: 200, h: 100 }, position: { x: 7, y: 9 },
        props: { font_size: 18, row_gap: 4, max_items: 8, row_lifetime_s: 3, border_width: "2", text: "18", opacity: 0.5, box_shadow: "0 1px 2px red" },
        transforms: [{ property: "translate_x", out_min: 0, out_max: 40 }, { property: "scale", out_min: 1, out_max: 2 }],
        data_feed: [{ actions: [
            { target: "set_style", options: { property: "font_size", fixed: "20" } },
            { target: "set_style", options: { property: "opacity", fixed: "1" } },
            { target: "set_transform", options: { translate_x: 10, translate_y: "", scale: 2 } },
            { target: "transform_jitter", options: { translate_range: 10, rotate_range: 8 } },
            { target: "randomize_position", options: { x_min: 100, x_max: -1 } },
        ] }],
    };
    T.scaleElement(el, 1.5, { min: { w: 20, h: 12 } });
    assert.deepEqual(plain(el.size), { w: 300, h: 150 });
    assert.deepEqual(plain(el.position), { x: 7, y: 9 }, "where it sits is up to the caller");
    assert.deepEqual(plain(el.props), { font_size: 27, row_gap: 6, max_items: 8, row_lifetime_s: 3, border_width: "3", text: "18", opacity: 0.5, box_shadow: "0 1.5px 3px red" });
    assert.deepEqual(plain(el.transforms.map((t) => t.out_max)), [60, 2]);
    assert.deepEqual(plain(el.data_feed[0].actions.map((a) => a.options)), [
        { property: "font_size", fixed: "30" }, { property: "opacity", fixed: "1" },
        { translate_x: 15, translate_y: "", scale: 2 }, { translate_range: 15, rotate_range: 8 }, { x_min: 100, x_max: -1 },
    ]);
    assert.equal(el.ui_scale, 1.5);
    T.scaleElement(el, 2, { canvas: true });
    assert.equal(el.ui_scale, 3);
    assert.deepEqual(plain(el.data_feed[0].actions[4].options), { x_min: 200, x_max: -1 });
    // Back to where it started.
    T.scaleElement(el, 1 / 3);
    assert.deepEqual([el.props.font_size, el.size.w, el.ui_scale], [18, 200, 1]);
});

test("scaleElement / scalePlace: down and back up is exactly what it was, whatever rounding and limits did", () => {
    const make = () => ({
        type: "progress_bar", size: { w: 300, h: 28 }, position: { x: 33, y: 41 },
        placement: { anchor_h: "left", anchor_v: "top", offset_x: 33, offset_y: 41 },
        props: { font_size: 13, border_radius: 8, border_width: 1, letter_spacing: "1.25", box_shadow: "0 1px 3px #000" },
        transforms: [{ property: "translate_x", out_min: 0, out_max: 7 }],
        data_feed: [{ actions: [{ target: "set_transform", options: { translate_x: 5, translate_y: 3 } }] }],
    });
    const limits = { border_width: { min: 1 }, font_size: { min: 4 } };
    for (const steps of [[0.25], [0.1], [0.3333, 2, 0.77], [10], [0.1, 0.1, 50]]) {
        const el = make();
        let total = 1;
        for (const k of steps) {
            const used = T.scaleAfter(el, k) / (el.ui_scale || 1);
            T.scaleElement(el, used, { min: { w: 20, h: 12 }, limits });
            T.scalePlace(el, used);
            total *= used;
        }
        assert.ok(el.size.w >= 20 && el.size.h >= 12 && el.props.border_width >= 1, String(steps));
        T.scaleElement(el, 1 / total, { min: { w: 20, h: 12 }, limits });
        T.scalePlace(el, 1 / total);
        assert.deepEqual(plain(el), Object.assign(make(), { ui_scale: 1 }), String(steps));
    }
});

test("scaleElement: a setting changed by hand while the block is scaled counts from there", () => {
    const el = { type: "text", size: { w: 30, h: 30 }, props: { font_size: 20 } };
    T.scaleElement(el, 0.25, { min: { w: 20, h: 12 } });
    assert.deepEqual(plain(el.size), { w: 20, h: 12 });
    el.size = { w: 50, h: 12 };
    el.props.font_size = 10;
    T.scaleElement(el, 4, { min: { w: 20, h: 12 } });
    assert.deepEqual([plain(el.size), el.props.font_size], [{ w: 200, h: 30 }, 40]);
    // opts.box: the size a drag ended on, kept as it is.
    const dragged = { type: "text", size: { w: 100, h: 33 }, props: {} };
    T.scaleElement(dragged, 0.5, { box: { w: 50, h: 17 } });
    assert.deepEqual(plain(dragged.size), { w: 50, h: 17 });
    T.scaleElement(dragged, 2, {});
    assert.deepEqual(plain(dragged.size), { w: 100, h: 33 });
});

test("scaleElement: the smallest box and the inspector's limits hold; an embed scales its page", () => {
    const el = { type: "divider", size: { w: 100, h: 2 }, props: { thickness: 40 } };
    T.scaleElement(el, 0.1, { min: { w: 20, h: 12 } });
    assert.deepEqual(plain(el.size), { w: 20, h: 12 });
    assert.equal(plain(T.scaleProps("divider", { thickness: 40 }, 2, { thickness: { min: 1, max: 64 } })).thickness, 64);
    assert.equal(plain(T.scaleProps("divider", { thickness: 1 }, 0.5, { thickness: { min: 1, max: 64 } })).thickness, 1);
    assert.equal(plain(T.scaleProps("divider", { thickness: 90 }, 2, { thickness: { max: 64 } })).thickness, 90, "already past the limit: left alone");
    assert.equal(plain(T.scaleProps("embed", {}, 2)).scale, 2);
    assert.equal(plain(T.scaleProps("text", { scale: 3 }, 2)).scale, 3);
});

test("scaleShift: a design keeps its corner or its middle on a canvas that stays the same", () => {
    const canvas = { w: 1000, h: 500 };
    const at = (b, k) => { const s = T.scaleShift(b, canvas, k); return [b.x * k + s.x, b.y * k + s.y, s.fits]; };
    assert.deepEqual(at({ x: 0, y: 0, w: 200, h: 100 }, 2), [0, 0, true]);
    assert.deepEqual(at({ x: 800, y: 400, w: 200, h: 100 }, 2), [600, 300, true]);
    assert.deepEqual(at({ x: 400, y: 200, w: 200, h: 100 }, 2), [300, 150, true]);
    assert.deepEqual(at({ x: 0, y: 0, w: 1000, h: 500 }, 0.5), [250, 125, true]);
    assert.deepEqual(at({ x: 0, y: 0, w: 1000, h: 500 }, 2), [0, 0, false], "too big: starts at the top left");
    assert.equal(T.boundsOf([]), null);
    assert.deepEqual(plain(T.boundsOf([{ x: 10, y: 20, w: 30, h: 40 }, { x: 0, y: 50, w: 5, h: 50 }])), { x: 0, y: 20, w: 40, h: 80 });
});
