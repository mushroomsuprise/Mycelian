// Copyright (c) 2024-2026 Mycelian
// SPDX-License-Identifier: MIT
//
// assets/default_assets/spore_studio/stack_layout.js: the CSS of arranged blocks (the same cases as
// the exporter, tests/js/fixtures/stack_cases.json) and making the blocks of a container smaller.

import fs from "node:fs";
import path from "node:path";
import test from "node:test";
import assert from "node:assert/strict";
import { makeWindow, loadScript, plain, ROOT } from "./helpers/env.mjs";

const SRC = "assets/default_assets/spore_studio/stack_layout.js";
const { cases } = JSON.parse(fs.readFileSync(path.join(ROOT, "tests", "js", "fixtures", "stack_cases.json"), "utf8"));

function load() {
    const win = makeWindow();
    loadScript(win, SRC, { expose: false });
    return { win, L: win.SporeStackLayout, doc: win.document };
}
const { L } = load();

for (const c of cases) {
    test("the canvas lays out like the overlay: " + c.name, () => {
        const slot = c.slot ? { order: c.slot[0], z: c.slot[1] } : null;
        assert.deepEqual(plain(L.css(c.element, c.parent, slot)), c.css);
    });
}

test("the first row in Layers comes first; blocks out of the row keep only their depth", () => {
    const box = { type: "container", props: { stack: "row" } };
    const kids = [{ type: "shape", props: { stack_place: "fill" } }, { type: "text" }, { type: "audio" },
        { type: "image", props: { stack_place: "own" } }, { type: "text" }];
    assert.deepEqual(plain(L.childSlots(box, kids)), [[0, 0], [1, 1], [0, 2], [0, 3], [0, 4]].map(([order, z]) => ({ order, z })));
    assert.deepEqual(plain(L.childSlots({ type: "container", props: {} }, kids)), [null, null, null, null, null]);
});

test("only pictures, shapes, gradients and videos can be a background", () => {
    const yes = ["shape", "gradient", "image", "video"];
    for (const type of yes.concat(["text", "counter", "container", "progress_bar", "audio"])) {
        assert.equal(L.canFill({ type }), yes.includes(type), type);
    }
});

/* A row of blocks with these widths; a zoomed block takes that much less room. */
function row(widths, opts = {}) {
    const { win, L: lay, doc } = load();
    const box = doc.createElement("div");
    const kids = widths.map((w) => {
        const kid = doc.createElement("div");
        kid.dataset.w = w;
        box.appendChild(kid);
        return kid;
    });
    doc.body.appendChild(box);
    if (opts.fit) { box.setAttribute("data-spore-stack-fit", "true"); }
    const gap = 10;
    const style = { paddingLeft: "0px", paddingRight: "0px", columnGap: gap + "px", flexDirection: "row", position: "static",
        display: "flex", maxWidth: opts.max || "none", boxSizing: opts.borderBox ? "border-box" : "content-box",
        borderLeftWidth: "3px", borderRightWidth: "3px" };
    win.getComputedStyle = (n) => (n === box ? style : { position: n.dataset.own ? "absolute" : "static", display: "block" });
    const content = () => kids.filter((k) => !k.dataset.own)
        .reduce((sum, k) => sum + Number(k.dataset.w) * (Number(k.style.zoom) || 1), gap * (kids.filter((k) => !k.dataset.own).length - 1));
    Object.defineProperty(box, "offsetWidth", { get: () => (opts.gone ? 0 : 100) });
    Object.defineProperty(box, "offsetHeight", { get: () => (opts.gone ? 0 : 20) });
    Object.defineProperty(box, "clientWidth", { get: () => (box.style.width === "max-content" ? content() : opts.width || 0) });
    Object.defineProperty(box, "clientHeight", { get: () => 20 });
    return { lay, box, kids, content };
}

test("blocks that fit keep their size", () => {
    const r = row([100, 50], { width: 200 });
    assert.equal(r.lay.shrink(r.box), 1);
    assert.deepEqual(r.kids.map((k) => k.style.zoom || ""), ["", ""]);
});

test("blocks that don't fit get smaller together, just enough, and bigger again when there is room", () => {
    const r = row([300, 100], { width: 210 });
    const k = r.lay.shrink(r.box);
    assert.ok(k > 0.48 && k <= 0.5, "k = " + k);
    assert.ok(r.content() <= 210);
    assert.equal(r.box.style.width, "", "the box's own style is put back");
    r.kids[0].dataset.w = 20;
    assert.equal(r.lay.shrink(r.box), 1);
});

test("a box that fits its content is held to its widest size, border included", () => {
    const r = row([300, 100], { fit: true, max: "216px", borderBox: true });
    assert.ok(r.lay.shrink(r.box) <= 0.5 && r.content() <= 210);
    const nested = row([300, 100], { fit: true, max: "min(210px, 100%)" });
    assert.ok(nested.lay.shrink(nested.box) <= 0.5 && nested.content() <= 210);
    const free = row([300, 100], { fit: true, max: "100%" });
    assert.equal(free.lay.shrink(free.box), 1, "no widest size of its own");
});

test("blocks with their own place don't get smaller, a hidden box is left alone, and text stays readable", () => {
    const r = row([300, 100, 900], { width: 210 });
    r.kids[2].dataset.own = "1";
    assert.ok(r.lay.shrink(r.box) > 0.48);
    assert.equal(r.kids[2].style.zoom || "", "");
    const gone = row([300], { width: 10, gone: true });
    assert.equal(gone.lay.shrink(gone.box), 1);
    const tiny = row([100000], { width: 10 });
    assert.ok(tiny.lay.shrink(tiny.box) >= 0.15, "never too small to read");
});
