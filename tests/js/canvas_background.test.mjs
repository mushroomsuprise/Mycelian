// Copyright (c) 2024-2026 Mycelian
// SPDX-License-Identifier: MIT
// assets/default_assets/spore_studio/canvas_background.js: what stands behind the canvas and Preview, and Preview's
// own zoom (editor.js): fitted when the page is bigger than the window, and remembered once someone picks one.

import test from "node:test";
import assert from "node:assert/strict";
import { fire, settle } from "./helpers/env.mjs";
import { bootEditor, blankModel } from "./helpers/editor_env.mjs";

const PICTURE = "/api/spore-studio/backdrop/picture";
const OBS = "/api/spore-studio/backdrop/obs";

async function boot(opts = {}, model = {}) {
    const s = await bootEditor(Object.assign({ template: "zz", models: { zz: blankModel("zz", model) } }, opts));
    let n = 0;
    s.freed = [];
    s.win.URL.createObjectURL = () => "blob:" + (++n);
    s.win.URL.revokeObjectURL = (u) => s.freed.push(u);
    return s;
}
const blobReply = () => ({ status: 200, blob: {} });
const back = (s) => [s.$("#ss-stage"), s.$("#ss-preview-viewport")].map((n) => n.getAttribute("data-backdrop"));
const items = (s) => s.$$(".ss-menu .ss-menu__item");
async function pick(s, name) {
    s.$("#ss-zoom-background").click();
    items(s).find((b) => b.querySelector(".ss-menu__label").textContent === name).click();
    await settle();
}

test("dark and light show behind the canvas and Preview, are kept for next time and never reach the template", async () => {
    const s = await boot();
    assert.deepEqual(back(s), [null, null]);
    const before = JSON.stringify(s.E.state.model);
    await pick(s, "Dark");
    assert.deepEqual(back(s), ["dark", "dark"]);
    assert.equal(JSON.stringify(s.E.state.model), before);
    assert.equal(s.E.state.dirty, false);
    s.clock.tick(700);
    await settle();
    assert.equal(s.uiPrefs["mycelian-spore-backdrop"], "dark");
    s.$("#ss-preview-background").click();
    const now = items(s).find((b) => b.getAttribute("aria-checked") === "true");
    assert.equal(now.querySelector(".ss-menu__label").textContent, "Dark");
    assert.equal(now.getAttribute("role"), "menuitemradio");
    s.win.SporeStudioShell.closeMenu();
    await pick(s, "Checkerboard");
    assert.deepEqual(back(s), [null, null]);

    const again = await boot({ uiPrefs: { "mycelian-spore-backdrop": "light" } });
    assert.deepEqual(back(again), ["light", "light"]);
    assert.match(again.$("#ss-zoom-background").getAttribute("aria-label"), /Background: Light/);
});

test("the OBS scene: a new picture each time, and a message when there is none", async () => {
    const s = await boot();
    s.fetch.on(OBS, { status: 400, body: { error: "OBS isn't connected. Open OBS, then try again." } });
    await pick(s, "Current OBS scene");
    assert.deepEqual(back(s), [null, null]);
    assert.match(s.toast(), /OBS isn't connected/);
    s.win.SporeCanvasBackground.previewOpened();
    s.fetch.on(OBS, blobReply);
    await pick(s, "Current OBS scene");
    assert.deepEqual(back(s), ["image", "image"]);
    assert.equal(s.$("#ss-stage").style.getPropertyValue("--ss-backdrop"), 'url("blob:1")');
    s.E.openPreviewDialog();
    await settle();
    assert.equal(s.$("#ss-stage").style.getPropertyValue("--ss-backdrop"), 'url("blob:2")', "Preview opens with the scene as it is now");
    assert.deepEqual(s.freed, ["blob:1"]);
});

test("your own picture: asked for when there is none, sent to Mycelian, shown", async () => {
    const s = await boot();
    let have = false;
    s.fetch.on(PICTURE, (u, init) => {
        if (init && init.method === "POST") { have = true; return { ok: true }; }
        return have ? blobReply() : { status: 404, body: {} };
    });
    await pick(s, "Your picture");
    const input = s.$$("input[type=file]").find((i) => /\.bmp/.test(i.accept || i.getAttribute("accept") || ""));
    assert.ok(input, "the file question opens");
    await s.win.SporeCanvasBackground.send(new File(["x"], "game.png"));
    await settle();
    assert.deepEqual(back(s), ["image", "image"]);
    s.fetch.on(PICTURE, { status: 400, body: { error: "That isn't a picture." } });
    await s.win.SporeCanvasBackground.send(new File(["x"], "x.svg"));
    assert.match(s.toast(), /That isn't a picture/);
});

/* ------------------------------------------------------------------ Preview's zoom */

function room(s, w, h) {
    const body = s.$("#ss-preview-dialog .ss-preview-dialog__body");
    Object.defineProperty(body, "clientWidth", { value: w, configurable: true });
    Object.defineProperty(body, "clientHeight", { value: h, configurable: true });
}

test("Preview opens with the whole page in view when it is bigger than the window, else at 100%", async () => {
    let s = await boot({}, { design: { width: 1920, height: 1080 } });
    room(s, 488, 278);
    s.E.openPreviewDialog();
    assert.deepEqual([s.E.state.previewZoomFit, s.E.state.previewZoomPct], [true, 25]);
    s = await boot({}, { design: { width: 300, height: 100 } });
    room(s, 488, 278);
    s.E.openPreviewDialog();
    assert.deepEqual([s.E.state.previewZoomFit, s.E.state.previewZoomPct], [false, 100]);
});

test("the zoom someone picked comes back after a restart", async () => {
    const big = { design: { width: 1920, height: 1080 } };
    let s = await boot({}, big);
    room(s, 488, 278);
    s.E.openPreviewDialog();
    s.$("#ss-preview-zoom-reset").click();
    assert.equal(s.E.state.previewZoomPct, 100);
    s.clock.tick(700);
    await settle();
    assert.equal(s.uiPrefs["mycelian-spore-preview-zoom"], "100");
    s = await boot({ uiPrefs: s.uiPrefs }, big);
    room(s, 488, 278);
    s.E.openPreviewDialog();
    assert.deepEqual([s.E.state.previewZoomFit, s.E.state.previewZoomPct], [false, 100]);
    s.$("#ss-preview-zoom-fit").click();
    s.E.togglePreviewDialog();
    s.E.togglePreviewDialog();
    assert.deepEqual([s.E.state.previewZoomFit, s.E.state.previewZoomPct], [true, 25]);
});
