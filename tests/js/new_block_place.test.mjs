// Copyright (c) 2024-2026 Mycelian
// SPDX-License-Identifier: MIT
//
// Spore Studio: how big a new block is on a big canvas, and where it lands when other blocks are
// in the way (addElement in assets/default_assets/spore_studio/editor.js, with arrange_tools.js).

import test from "node:test";
import assert from "node:assert/strict";
import { bootEditor, blankModel } from "./helpers/editor_env.mjs";

async function boot(width, height, elements = []) {
    const s = await bootEditor({ template: "zz", models: { zz: blankModel("zz", { design: { width, height }, elements }) } });
    s.$("#ss-stage")._rect = { left: 0, top: 0, width, height };
    s.$("#ss-canvas-wrap")._rect = { left: 0, top: 0, width, height };
    s.click = async (type) => { s.E.addBlockFromPalette(type); await s.settle(); return s.E.selectedElement(); };
    s.box = (el) => ({ x: el.position.x, y: el.position.y, w: el.size.w, h: el.size.h });
    return s;
}

test("on a small canvas a new block is as big as always", async () => {
    const s = await boot(1280, 720);
    const t = await s.click("timer");
    assert.deepEqual([t.size.w, t.size.h, t.props.font_size], [160, 48, 32]);
    assert.ok(!("ui_scale" in t));
    assert.deepEqual([t.position.x, t.position.y], [560, 336], "in the middle");
});

test("on a big canvas its box and its text are bigger, and Scale… calls that 100%", async () => {
    for (const [w, h] of [[1920, 1080], [1080, 1920]]) {
        const s = await boot(w, h);
        const t = await s.click("timer");
        assert.deepEqual([t.size.w, t.size.h, t.props.font_size], [320, 96, 64]);
        assert.ok(!("ui_scale" in t) && !("ui_exact" in t));
        assert.equal(s.E.elementScale(t), 1);
        assert.equal(s.E.state.history.length, 2, "one undo step");
        const card = await s.click("stat_card");
        assert.equal(card.ui_scale, 2, "a widget's own paddings follow its scale");
        const art = await s.click("emote_rain");
        assert.ok(art.size.w <= w && art.size.h <= h);
        assert.equal((await s.click("audio")).size.w, 120);
    }
});

test("clicked blocks don't land on each other; a background doesn't count", async () => {
    const s = await boot(1920, 1080, [{ id: "bg", type: "gradient", category: "B", position: { x: 0, y: 0 }, size: { w: 1920, h: 1080 }, props: {}, bindings: [], data_feed: [] }]);
    const made = [];
    for (const type of ["text", "text", "timer", "image", "counter"]) { made.push(s.box(await s.click(type))); }
    assert.ok(Math.abs(made[0].x + made[0].w / 2 - 960) < 2, "the first one is in the middle");
    made.forEach((a, i) => made.slice(i + 1).forEach((b) => assert.ok(!s.win.SporeArrange.overlap(a, b), JSON.stringify([a, b]))));
    made.forEach((b) => assert.ok(b.x >= 0 && b.y >= 0 && b.x + b.w <= 1920 && b.y + b.h <= 1080));
});

test("with no room left it steps aside instead of hiding the other block", async () => {
    const s = await boot(400, 110);
    const a = await s.click("text"), b = await s.click("text");
    assert.notDeepEqual(s.box(a), s.box(b));
});

test("a place that is asked for is kept: a drop, a guide, a starter", async () => {
    const s = await boot(1920, 1080);
    const id = s.win.SporeStudioEditor.addBlock("text", { x: 100, y: 50 });
    const el = s.E.elementByIdFromModel(id);
    assert.deepEqual(s.box(el), { x: 100, y: 50, w: 320, h: 60 });
    const [two] = await s.E.addBlocksQuietly([{ type: "text", x: 100, y: 50, w: 300, h: 40, props: { font_size: 20 } }]);
    assert.deepEqual(s.box(two), { x: 100, y: 50, w: 300, h: 40 });
    assert.equal(two.props.font_size, 20);
});

test("dropped into a container it grows only as far as the container has room", async () => {
    const s = await boot(1920, 1080, [{ id: "box", type: "container", category: "B", position: { x: 0, y: 0 }, size: { w: 400, h: 200 }, props: {}, bindings: [], data_feed: [] }]);
    await s.E.addElement("timer", 200, 100, {}, "box", { centered: true, grow: true });
    const t = s.E.selectedElement();
    assert.equal(t.parent_id, "box");
    assert.ok(t.size.w <= 240 && t.size.w >= 160, String(t.size.w));
});
