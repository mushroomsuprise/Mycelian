// Copyright (c) 2024-2026 Mycelian
// SPDX-License-Identifier: MIT
// assets/default_assets/spore_studio/unsaved_work.js: unsaved work is kept while you edit, offered after a
// crash and only put back when the user says so; for templates and for scenes.

import test from "node:test";
import assert from "node:assert/strict";
import { makeFetch, settle } from "./helpers/env.mjs";
import { makeStudioWindow, fireDomReady } from "./helpers/studio.mjs";
import { bootEditor, blankModel, buttonByText } from "./helpers/editor_env.mjs";

/* A stand-in for the server's drafts: {"template/zz": draft}. */
function drafts(start = {}) {
    const kept = Object.assign({}, start);
    const log = [];
    const route = [/\/api\/spore-studio\/draft\//, (u, init) => {
        const [kind, name, drop] = u.split("/draft/")[1].split("?")[0].split("/").map(decodeURIComponent);
        const key = kind + "/" + name;
        if (!init || init.method !== "POST") { return { draft: kept[key] || null, now: 1000 }; }
        const body = JSON.parse(init.body);
        log.push([drop ? "drop" : "keep", key, body]);
        if (drop) { if (!body.owner || !kept[key] || kept[key].owner === body.owner) { delete kept[key]; } return { ok: true }; }
        kept[key] = { saved_at: 999, older: false, owner: body.owner, model: body.model };
        return { ok: true };
    }];
    return { kept, log, route };
}

function fakePage(win, over = {}) {
    const page = Object.assign({ dirty: false, open: "a", layout: { n: 1 }, put_: [] }, over);
    page.work = win.SporeUnsavedWork.track("template", {
        name: () => page.open, model: () => page.layout, revision: () => "r1", busy: () => page.dirty, put: (m) => page.put_.push(m),
    });
    page.edit = (n) => { page.dirty = true; page.layout = { n }; page.work.changed(); };
    page.save = () => { page.dirty = false; return page.work.clean(); };
    return page;
}

function unit(start) {
    const server = drafts(start);
    const { win } = makeStudioWindow({ scripts: ["unsaved_work.js"], body: "<div></div>", fetch: makeFetch([server.route]) });
    const tick = async (ms) => { win.__clock.tick(ms); await settle(); };
    const answer = async (label) => { buttonByText(win.document.querySelector(".ss-create-overlay"), label).click(); await settle(); };
    return { win, server, tick, answer, box: () => win.document.querySelector(".ss-create-overlay") };
}

test("kept a few seconds after the last change, and now and then while changes keep coming", async () => {
    const s = unit();
    const page = fakePage(s.win);
    page.edit(2);
    await s.tick(2000);
    page.edit(3);
    await s.tick(2000);
    assert.equal(s.server.log.length, 0);
    await s.tick(1100);
    assert.deepEqual(s.server.log.map(([a, , b]) => [a, b.model.n, b.loaded_revision, b.keep_other]), [["keep", 3, "r1", false]]);
    for (let i = 0; i < 24; i++) { page.edit(10 + i); await s.tick(1000); }
    assert.ok(s.server.log.length >= 2, "one that is never quiet is kept too");
});

test("a save drops it, also when the copy was still on its way", async () => {
    const s = unit();
    const page = fakePage(s.win);
    page.edit(2);
    await s.tick(3000);
    page.edit(3);
    await s.tick(2900);
    await page.save();
    await s.tick(60000);
    assert.deepEqual(s.server.kept, {});
    assert.deepEqual(s.server.log.map((l) => l[0]), ["keep", "drop"]);
});

test("opening asks; Restore, Discard them and Not now do what they say", async () => {
    const draft = { saved_at: 900, older: false, owner: "other", model: { n: 9 } };
    for (const [label, put, left] of [["Restore", 1, true], ["Discard them", 0, false], ["Not now", 0, true]]) {
        const s = unit({ "template/a": draft });
        const page = fakePage(s.win);
        const asked = page.work.offer();
        await settle();
        assert.match(s.box().textContent, /never saved/);
        await s.answer(label);
        assert.equal(await asked, label === "Restore");
        assert.equal(page.put_.length, put, label);
        assert.equal("template/a" in s.server.kept, left, label);
        if (label === "Not now") {
            page.work.offer();
            await settle();
            assert.equal(s.box(), null, "not asked again in this window");
            page.edit(5);
            await s.tick(3000);
            assert.equal(s.server.log.at(-1)[2].keep_other, true, "what wasn't put back isn't lost to newer work");
            page.edit(6);
            await s.tick(3000);
            assert.equal(s.server.log.at(-1)[2].keep_other, false);
        }
    }
});

test("says when the template was saved after it", async () => {
    const s = unit({ "template/a": { saved_at: 900, older: true, file_saved_at: 950, owner: "x", model: {} } });
    fakePage(s.win).work.offer();
    await settle();
    assert.match(s.box().textContent, /saved again after these changes were started/);
});

test("nothing is asked about another template than the open one, or over new edits", async () => {
    const s = unit({ "template/a": { saved_at: 900, owner: "x", model: {} } });
    const page = fakePage(s.win);
    page.work.offer();
    page.open = "b";
    await settle();
    assert.equal(s.box(), null);
    page.open = "a";
    page.work.offer();
    page.edit(2);
    await settle();
    assert.equal(s.box(), null);
});

test("a server that is away doesn't get in the way", async () => {
    const { win } = makeStudioWindow({ scripts: ["unsaved_work.js"], body: "<div></div>", fetch: makeFetch([[/draft/, () => new Error("down")]]) });
    const page = fakePage(win);
    assert.equal(await page.work.offer(), false);
    page.edit(2);
    win.__clock.tick(3000);
    await settle();
    await page.save();
});

test("template editor: an edit is kept, a save drops it, a crash brings it back as one undoable edit", async () => {
    const server = drafts();
    const first = await bootEditor({ template: "zz", models: { zz: blankModel("zz", { loaded_revision: "rev1" }) }, early: ["unsaved_work.js"], routes: [server.route] });
    await first.add("text");
    first.clock.tick(3000);
    await settle();
    assert.equal(server.kept["template/zz"].model.elements.length, 1);

    const s = await bootEditor({ template: "zz", models: { zz: blankModel("zz", { loaded_revision: "rev1" }) }, early: ["unsaved_work.js"], routes: [server.route] });
    await settle(30);
    assert.equal(s.E.state.model.elements.length, 0, "never put back unasked");
    buttonByText(s.$(".ss-create-overlay"), "Restore").click();
    await settle();
    assert.equal(s.E.state.model.elements.length, 1);
    assert.equal(s.E.state.dirty, true);
    s.E.undo();
    assert.equal(s.E.state.model.elements.length, 0);
    assert.equal(s.E.state.dirty, false);
    s.E.redo();
    s.E.saveCurrent();
    await settle(30);
    assert.equal(s.saved[0].draft_owner, s.win.SporeUnsavedWork.owner);
    assert.equal(s.E.state.dirty, false);
    assert.equal("template/zz" in server.kept, false);
});

test("template editor: discarding for another template drops it", async () => {
    const server = drafts();
    const s = await bootEditor({ template: "zz", models: { zz: blankModel("zz"), yy: blankModel("yy") }, early: ["unsaved_work.js"], routes: [server.route] });
    await s.add("text");
    s.clock.tick(3000);
    await settle();
    assert.ok(server.kept["template/zz"]);
    await s.E.loadTemplate("yy");
    await settle(30);
    assert.deepEqual(server.kept, {});
});

test("scene editor: the same for a scene", async () => {
    const scene = { name: "Main", route: "main", width: 1920, height: 1080, background: "transparent", spacing: 0, snap: 10, enabled: true, slots: [] };
    const server = drafts({ "scene/main": { saved_at: 900, older: false, owner: "x", model: Object.assign({}, scene, { name: "Better" }) } });
    const fetch = makeFetch([server.route,
        ["/api/spore-studio/container-templates", { spore: [], builtin: [], legacy: [] }],
        ["/api/spore-studio/containers/save", (u, init) => ({ container: JSON.parse(init.body).container })],
        ["/api/spore-studio/containers/main", scene],
        ["/api/spore-studio/containers", { containers: [{ name: "Main", route: "main" }] }]]);
    const { win, internals } = makeStudioWindow({ scripts: ["unsaved_work.js", "container_layout.js", "container_measure.js", "container_tools.js", "container_editor.js"], fetch });
    win.sporeNotify = () => {};
    fireDomReady(win);
    win.document.getElementById("ss-mode-containers").click();
    await settle(30);
    const C = internals.container_editor;
    buttonByText(win.document.querySelector(".ss-create-overlay"), "Restore").click();
    await settle();
    assert.equal(C.__eval("state.model.name"), "Better");
    assert.equal(win.MycelianContainerEditor.isDirty(), true);
    await win.MycelianContainerEditor.save();
    await settle(30);
    assert.deepEqual(server.kept, {});
});
