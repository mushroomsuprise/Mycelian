// Copyright (c) 2024-2026 Mycelian
// SPDX-License-Identifier: MIT
//
// Spore Studio's vertical canvas: the "Phone areas" switch (assets/default_assets/spore_studio/
// phone_areas.js), the size choices and the starter, in the real editor.

import test from "node:test";
import assert from "node:assert/strict";
import { plain } from "./helpers/env.mjs";
import { bootEditor, blankModel } from "./helpers/editor_env.mjs";

const boot = (width, height, opts = {}) => bootEditor(Object.assign({ template: "zz", models: { zz: blankModel("zz", { design: { width, height } }) } }, opts));
const button = (s) => s.$("#ss-zoom-phone");
const areas = (s) => s.$("#ss-phone-areas");

test("the switch is there on a tall canvas only, off at first, and remembered", async () => {
    const wide = await boot(1920, 1080);
    assert.equal(button(wide).hidden, true);
    const s = await boot(1080, 1920);
    assert.equal(button(s).hidden, false);
    assert.equal(button(s).getAttribute("aria-pressed"), "false");
    assert.equal(areas(s), null);
    button(s).click();
    assert.equal(button(s).getAttribute("aria-pressed"), "true");
    assert.equal(s.$$(".ss-phone-areas__part").length, 3);
    assert.equal(areas(s).getAttribute("aria-hidden"), "true");
    await s.settle();
    assert.equal(s.uiPrefs["mycelian-spore-phone-areas"] || s.win.localStorage.getItem("mycelian-spore-phone-areas"), "1");
    const again = await boot(1080, 1920, { uiPrefs: { "mycelian-spore-phone-areas": "1" } });
    assert.ok(areas(again));
    button(again).click();
    assert.equal(areas(again), null);
});

test("it is no edit, and follows the canvas size", async () => {
    const s = await boot(1080, 1920);
    const before = JSON.stringify(s.E.state.model);
    button(s).click();
    assert.equal(JSON.stringify(s.E.state.model), before);
    assert.equal(s.E.state.history.length, 1);
    assert.ok(!s.E.state.dirty);
    s.E.setCanvasSize(1920, 1080);
    assert.equal(areas(s), null);
    assert.equal(button(s).hidden, true);
    s.E.undo();
    assert.ok(areas(s), "back with the tall canvas");
    assert.equal(s.$$("#ss-phone-areas").length, 1);
    assert.ok(!areas(s).closest("#ss-stage"), "beside the blocks, never one of them");
});

test("the areas stay on the canvas and leave the middle free", async () => {
    const s = await boot(1080, 1920);
    for (const a of plain(s.win.SporePhoneAreas.AREAS)) {
        assert.ok(a.x >= 0 && a.y >= 0 && a.x + a.w <= 100 && a.y + a.h <= 100, a.key);
        assert.ok(!(a.x < 50 && a.x + a.w > 50 && a.y < 50 && a.y + a.h > 50), a.key);
    }
});

test("Vertical in Template settings and the New template dialog", async () => {
    const s = await boot(800, 200);
    s.$$(".ss-gen-preset").find((b) => b.dataset.preset === "vertical").click();
    assert.deepEqual(plain(s.E.state.model.design), { width: 1080, height: 1920 });
    const fresh = await boot(800, 200);
    fresh.win.SporeStudioHome.startPreset("blank");
    await fresh.settle();
    const dlg = fresh.$(".ss-create-overlay");
    dlg.querySelector('[data-w="1080"]').click();
    assert.deepEqual(["design_width", "design_height"].map((k) => dlg.querySelector("[data-create=" + k + "]").value), ["1080", "1920"]);
});

test("a clicked block stays out of the shaded areas while they show", async () => {
    const s = await boot(1080, 1920);
    s.$("#ss-stage")._rect = s.$("#ss-canvas-wrap")._rect = { left: 0, top: 0, width: 1080, height: 1920 };
    assert.deepEqual(plain(s.win.SporePhoneAreas.boxes()), []);
    button(s).click();
    assert.equal(s.win.SporePhoneAreas.boxes().length, 3);
    for (let i = 0; i < 5; i++) {
        s.E.addBlockFromPalette("stat_card");
        await s.settle();
        const el = s.E.selectedElement();
        const box = { x: el.position.x, y: el.position.y, w: el.size.w, h: el.size.h };
        for (const a of s.win.SporePhoneAreas.boxes()) { assert.ok(!s.win.SporeArrange.overlap(a, box), i + JSON.stringify(box)); }
    }
});
