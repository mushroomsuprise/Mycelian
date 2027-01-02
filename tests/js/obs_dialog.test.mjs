// Copyright (c) 2024-2026 Mycelian
// SPDX-License-Identifier: MIT
// assets/default_assets/spore_studio/obs_dialog.js: "Add to OBS" for a scene or a template: pick an
// OBS scene, save first when needed, or the address to paste when OBS isn't connected.

import test from "node:test";
import assert from "node:assert/strict";
import { makeFetch, fire, settle, plain } from "./helpers/env.mjs";
import { makeStudioWindow } from "./helpers/studio.mjs";

const READY = { connected: true, enabled: true, scenes: ["Live", "Break"], current: "Break", in_scenes: [], url: "http://127.0.0.1:5000/main", width: 1280, height: 720 };

async function setup(status, opts = {}, post = { ok: true, message: "Added" }) {
    const posts = [];
    let answer = status;
    const fetch = makeFetch([["/api/spore-studio/obs-link", (u, init) => {
        if (init && init.method === "POST") { posts.push(JSON.parse(init.body)); return post; }
        return plain(answer);
    }]]);
    const { win } = makeStudioWindow({ scripts: ["obs_dialog.js"], body: "<button id='from'>x</button>", fetch });
    const done = win.SporeObsDialog.open(Object.assign({ title: "Main scene", name: "main", width: 1920, height: 1080 }, opts));
    await settle();
    const doc = win.document;
    return {
        win, doc, fetch, posts, done,
        answer: (next) => { answer = next; },
        box: () => doc.querySelector(".ss-obs"),
        add: () => doc.querySelector("[data-obs=add]"),
        close: () => doc.querySelectorAll(".ss-obs .ss-modal__foot button")[0],
        text: () => doc.querySelector(".ss-obs .ss-modal__body").textContent,
        click: async (b) => { b.click(); await settle(); },
    };
}

test("adds the page to the picked OBS scene: the live one first, and not twice", async () => {
    const s = await setup(READY);
    const sel = s.box().querySelector("select");
    assert.equal(s.box().querySelector("label").textContent, "OBS scene");
    assert.equal(sel.value, "Break", "the scene that is live now");
    assert.match(s.fetch.calls[0].url, /obs-link\?name=main$/);
    sel.value = "Live";
    fire(s.win, sel, "change");
    await s.click(s.add());
    assert.deepEqual(s.posts, [{ name: "main", scene: "Live" }]);
    assert.match(s.box().querySelector("[role=status]").textContent, /in “Live” now/);
    assert.equal(s.add().disabled, true);
    assert.equal(s.add().textContent, "Already there");
    assert.equal(s.close().textContent, "Done");
    await s.click(s.close());
    assert.equal(await s.done, true);
    assert.equal(s.box(), null);
});

test("a scene that shows it already is marked; another one can still get it", async () => {
    const s = await setup(Object.assign({}, READY, { in_scenes: ["Break"] }));
    const sel = s.box().querySelector("select");
    assert.deepEqual(sel.options.map((o) => o.textContent), ["Live", "Break (already there)"]);
    assert.equal(s.add().disabled, true);
    sel.value = "Live";
    fire(s.win, sel, "change");
    assert.equal(s.add().disabled, false);
    await s.click(s.close());
    assert.equal(await s.done, false);
});

test("unsaved changes are saved first; a failed save adds nothing", async () => {
    let dirty = true;
    let ok = false;
    const s = await setup(READY, { dirty: () => dirty, save: async () => { if (ok) { dirty = false; } return ok; } });
    assert.equal(s.add().textContent, "Save and add");
    await s.click(s.add());
    assert.deepEqual(s.posts, []);
    assert.match(s.text(), /wasn't saved/);
    ok = true;
    await s.click(s.add());
    assert.equal(s.posts.length, 1);
});

test("OBS refuses: its reason shows and the button works again", async () => {
    const s = await setup(READY, {}, { ok: false, message: "A source with this name exists." });
    await s.click(s.add());
    assert.match(s.text(), /A source with this name exists/);
    assert.equal(s.add().disabled, false);
});

test("not connected: the address, the size and Copy; Try again finds OBS", async () => {
    const s = await setup(Object.assign({}, READY, { connected: false, scenes: [] }));
    assert.match(s.text(), /isn't connected to OBS/);
    assert.match(s.text(), /Width to 1280 and Height to 720/);
    const url = s.box().querySelector("input");
    assert.equal(url.value, "http://127.0.0.1:5000/main");
    assert.equal(s.add().hidden, true);
    const copied = [];
    s.win.navigator.clipboard = { writeText: async (t) => { copied.push(t); } };
    const copy = s.box().querySelector(".ss-obs__copy button");
    await s.click(copy);
    assert.deepEqual(copied, ["http://127.0.0.1:5000/main"]);
    assert.equal(copy.textContent, "Copied");
    s.answer(READY);
    await s.click(s.box().querySelector(".ss-obs__again"));
    assert.ok(s.box().querySelector("select"));
});

test("a page that can't be added as it is: the reason, and saving when that may be all it needs", async () => {
    const off = { status: 400, body: { error: "This scene is off." } };
    const s = await setup(off);
    assert.match(s.text(), /This scene is off/);
    assert.equal(s.box().querySelector("input"), null, "adding it by hand wouldn't work either");
    assert.equal(s.box().querySelector(".ss-obs__again").textContent, "Try again");
    const t = await setup(off, { dirty: () => true, save: async () => { t.answer(READY); return true; } });
    const again = t.box().querySelector(".ss-obs__again");
    assert.equal(again.textContent, "Save and try again");
    await t.click(again);
    assert.ok(t.box().querySelector("select"));
});

test("the server can't say: by hand still works; only one dialog at a time; Escape closes", async () => {
    const s = await setup({ status: 500, body: { error: "OBS didn't answer. Try again in a moment." } }, { name: () => "my page" });
    assert.match(s.text(), /OBS didn't answer/);
    assert.equal(s.box().querySelector("input").value, "http://127.0.0.1:5000/my%20page");
    assert.match(s.text(), /Width to 1920/);
    assert.equal(await s.win.SporeObsDialog.open({ name: "x" }), false);
    assert.equal(s.doc.querySelectorAll(".ss-obs").length, 1);
    fire(s.win, s.doc, "keydown", { key: "Escape" });
    assert.equal(await s.done, false);
});
