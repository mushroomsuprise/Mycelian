// Copyright (c) 2024-2026 Mycelian
// SPDX-License-Identifier: MIT
// assets/default_assets/spore_studio/template_export.js: window.SporeTemplateExport, the template
// export every Spore Studio surface shares (save first, POST /api/spore-studio/export, or ask the
// Mycelian window for a folder).

import test from "node:test";
import assert from "node:assert/strict";
import { makeWindow, makeFetch, loadScript, settle } from "./helpers/env.mjs";

/* A fake editor: one open template, optionally dirty, with a save that can fail. */
function setup({ embedded = false, dirty = false, saveWorks = true, reply, url } = {}) {
    const fetch = makeFetch([["/api/spore-studio/export", (u, init) => reply || {
        ok: true, path: "/d/neon.mycelian", file: "neon.mycelian", folder: "/d" }]]);
    const win = makeWindow({ fetch, url });
    const parentPosts = [];
    if (embedded) {
        win.top = {};
        win.parent = { postMessage: (data, origin) => parentPosts.push([data, origin]) };
    }
    const notices = [];
    const editor = {
        isDirty: dirty,
        saves: 0,
        model: () => ({ template_name: "neon" }),
        dirty: () => editor.isDirty,
        saveNow: () => { editor.saves += 1; if (saveWorks) { editor.isDirty = false; } return Promise.resolve(); },
        notify: (n) => notices.push(n),
    };
    win.SporeStudioEditor = editor;
    loadScript(win, "assets/default_assets/spore_studio/template_export.js", { expose: false });
    return { win, X: win.SporeTemplateExport, fetch, editor, notices, parentPosts };
}

const exports = (fetch) => fetch.calls.filter((c) => c.url.includes("/api/spore-studio/export"));

test("check() allows saved Spore Studio templates only", () => {
    const { X } = setup();
    assert.equal(X.check(null).ok, false);
    assert.match(X.check(null).reason, /Open a template/);
    assert.equal(X.check({ template_name: "old", legacy: true }).ok, false);
    assert.match(X.check({ template_name: "old", legacy: true }).reason, /Source Settings/);
    assert.deepEqual({ ...X.check({ template_name: "neon" }) }, { ok: true, reason: "" });
});

test("toDownloads posts the name and, in a browser tab, says where the file went", async () => {
    const { X, fetch, notices } = setup();
    const out = await X.toDownloads("neon");
    assert.deepEqual({ ...out }, { ok: true, file: "neon.mycelian", folder: "/d" });
    const [call] = exports(fetch);
    assert.equal(call.method, "POST");
    assert.deepEqual(JSON.parse(call.body), { name: "neon" });
    assert.equal(notices.length, 1);
    assert.equal(notices[0].type, "success");
    assert.match(notices[0].message, /neon\.mycelian in \/d/);
    assert.equal(await X.toDownloads(""), null);
    assert.equal(exports(fetch).length, 1);
});

test("inside the app Mycelian reports the result, so the editor stays quiet", async () => {
    const { X, notices } = setup({ embedded: true });
    assert.ok((await X.toDownloads("neon")).ok);
    assert.equal(notices.length, 0);
});

test("unsaved changes are saved first; a save that fails stops the export", async () => {
    let s = setup({ dirty: true });
    assert.ok((await s.X.toDownloads("neon")).ok);
    assert.equal(s.editor.saves, 1);
    assert.equal(exports(s.fetch).length, 1);

    s = setup({ dirty: true, saveWorks: false });
    assert.equal(await s.X.toDownloads("neon"), null);
    assert.equal(exports(s.fetch).length, 0);
    assert.equal(s.notices[0].type, "warning");
    assert.match(s.notices[0].hint, /Save the template/);

    // Another template than the open one is exported as it is on disk.
    s = setup({ dirty: true });
    assert.ok((await s.X.toDownloads("other")).ok);
    assert.equal(s.editor.saves, 0);
});

test("a refusal shows the server's reason in a browser tab and nothing extra in the app", async () => {
    const reply = { status: 400, body: { error: "“old” isn't a Spore Studio template." } };
    let s = setup({ reply });
    assert.equal(await s.X.toDownloads("old"), null);
    assert.equal(s.notices[0].type, "warning");
    assert.equal(s.notices[0].message, "“old” isn't a Spore Studio template.");
    s = setup({ reply, embedded: true });
    assert.equal(await s.X.toDownloads("old"), null);
    assert.equal(s.notices.length, 0);
    // A server fault or no server is always reported, in the app too
    s = setup({ reply: { status: 500, body: { error: "boom" } }, embedded: true });
    assert.equal(await s.X.toDownloads("neon"), null);
    assert.equal(s.notices[0].type, "error");
    assert.match(s.notices[0].details, /boom/);
});

test("toFolder asks the Mycelian window, and only there", async () => {
    let s = setup();
    assert.equal(s.X.canChooseFolder(), false);
    assert.equal(await s.X.toFolder("neon"), false);

    s = setup({ embedded: true, dirty: true });
    assert.equal(s.X.canChooseFolder(), true);
    assert.equal(await s.X.toFolder("neon"), true);
    assert.equal(s.editor.saves, 1);
    assert.deepEqual(s.parentPosts.map(([d]) => ({ ...d })), [{ type: "mycelian-spore-host", action: "export-to", template: "neon" }]);
    assert.equal(exports(s.fetch).length, 0, "the app writes the file, not the server route");

    s = setup({ embedded: true, dirty: true, saveWorks: false });
    assert.equal(await s.X.toFolder("neon"), false);
    assert.equal(s.parentPosts.length, 0);
    await settle();
});

test("?external=1 is a browser tab even inside a frame", () => {
    const s = setup({ embedded: true, url: "http://127.0.0.1:5000/_spore_studio_editor?external=1" });
    assert.equal(s.X.canChooseFolder(), false);
});
