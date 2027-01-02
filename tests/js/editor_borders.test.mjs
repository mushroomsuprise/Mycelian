// Copyright (c) 2024-2026 Mycelian
// SPDX-License-Identifier: MIT
//
// Spore Studio: new blocks count their border inside W and H, older blocks keep their look (editor.js).
import test from "node:test";
import assert from "node:assert/strict";
import { plain } from "./helpers/env.mjs";
import { bootEditor, blankModel } from "./helpers/editor_env.mjs";

const node = (s, id) => s.$('.ss-element[data-spore-id="' + id + '"]');
const byId = (s, id) => s.E.state.model.elements.find((e) => e.id === id);
const old = (id, type, extra = {}) => Object.assign({
    id, type, category: "Old", position: { x: 0, y: 0 }, size: { w: 200, h: 100 },
    props: { border_width: 10, border_color: "#ffffff" }, bindings: [], data_feed: []
}, extra);
const boot = (elements = []) =>
    bootEditor({ template: "zz", models: { zz: blankModel("zz", { elements }) } });

test("a new block's border is inside W and H, an older block's is not", async () => {
    const s = await boot([old("shape_old", "shape")]);
    const el = await s.add("shape", 100, 100, { border_width: 10 });
    assert.equal(el.border_inside, true);
    assert.equal(node(s, el.id).style.boxSizing, "border-box");
    assert.equal(byId(s, "shape_old").border_inside, undefined, "opening a template doesn't mark its blocks");
    assert.ok(!node(s, "shape_old").style.boxSizing);
});

test("a duplicate keeps how the block counts its border", async () => {
    const s = await boot([old("shape_old", "shape")]);
    await s.add("shape", 100, 100, { border_width: 10 });
    s.E.duplicateSelected();
    assert.equal(s.E.state.model.elements.length, 3);
    assert.equal(s.E.state.model.elements[2].border_inside, true);
    s.E.state.selectedId = "shape_old";
    s.E.duplicateSelected();
    assert.equal(s.E.state.model.elements.filter((e) => e.border_inside).length, 2);
});

test("blocks anchored to the right edge stop at the border of a new container", async () => {
    const child = (id, parent) => ({
        id, type: "shape", category: "Old", parent_id: parent, position: { x: 0, y: 0 }, size: { w: 50, h: 20 },
        placement: { anchor_h: "right", anchor_v: "center", offset_x: 0, offset_y: 0 }, props: {}, bindings: [], data_feed: []
    });
    const s = await boot([
        old("box_old", "container"), child("a", "box_old"),
        old("box_new", "container", { border_inside: true }), child("b", "box_new"),
        old("box_none", "container", { border_inside: true, props: { border_width: 10, border_style: "none" } }), child("c", "box_none")
    ]);
    s.E.renderStage();
    assert.deepEqual(plain(byId(s, "a").position), { x: 150, y: 40 });
    assert.deepEqual(plain(byId(s, "b").position), { x: 130, y: 30 });
    assert.deepEqual(plain(byId(s, "c").position), { x: 150, y: 40 });
});

test("fitting the canvas to an older container takes its border in", async () => {
    for (const [inside, want] of [[undefined, [220, 120]], [true, [200, 100]]]) {
        const s = await boot([old("box", "container", inside ? { border_inside: true } : {})]);
        s.$("#ss-canvas-match-root").click();
        assert.deepEqual([s.E.state.model.design.width, s.E.state.model.design.height], want);
    }
});
