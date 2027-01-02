// Copyright (c) 2024-2026 Mycelian
// SPDX-License-Identifier: MIT
// assets/default_assets/spore_studio/template_rename.js: rename from Spore Studio and the address in OBS afterwards.

import test from "node:test";
import assert from "node:assert/strict";
import { makeFetch, settle } from "./helpers/env.mjs";
import { makeStudioWindow } from "./helpers/studio.mjs";
import { bootEditor, blankModel, buttonByText } from "./helpers/editor_env.mjs";

function unit(routes = {}) {
    const fetch = makeFetch(Object.entries(Object.assign({
        "/api/spore-studio/rename": (u, init) => ({ ok: true, name: JSON.parse(init.body).new_name }),
        "/api/spore-studio/obs-link": { connected: true, sources: [] },
    }, routes)));
    const { win } = makeStudioWindow({ scripts: ["template_rename.js"], body: "<div></div>", fetch });
    const notes = [];
    win.sporeNotify = (n) => notes.push(n);
    const box = () => win.document.querySelector(".ss-create-overlay");
    const type = (value) => { const i = box().querySelector("input"); i.value = value; i.dispatchEvent(new win.Event("input")); };
    const press = async (label) => { buttonByText(box(), label).click(); await settle(); };
    const posts = (part) => fetch.calls.filter((c) => c.url.includes(part)).map((c) => JSON.parse(c.body));
    return { win, fetch, notes, box, type, press, posts, open: (o = {}) => win.SporeTemplateRename.open(Object.assign({ name: "goals" }, o)) };
}

test("the name is checked while typing; Rename sends it once and tells the editor", async () => {
    const s = unit();
    const told = [];
    const answer = s.open({ problem: (n) => (n === "taken" ? "Taken." : ""), renamed: (a, b) => told.push([a, b]) });
    const ok = buttonByText(s.box(), "Rename");
    assert.equal(ok.disabled, true, "still the same name");
    assert.equal(s.box().querySelector("[role=alert]").textContent, "", "no complaint before typing");
    s.type("taken");
    assert.equal(s.box().querySelector("[role=alert]").textContent, "Taken.");
    assert.equal(s.box().querySelector("input").getAttribute("aria-invalid"), "true");
    s.type("  sub goals ");
    assert.equal(ok.disabled, false);
    assert.match(s.box().textContent, /\/sub%20goals/);
    assert.equal(await s.win.SporeTemplateRename.open({ name: "other" }), "", "one dialog at a time");
    await s.press("Rename");
    assert.equal(await answer, "sub goals");
    assert.deepEqual(s.posts("/rename"), [{ name: "goals", new_name: "sub goals" }]);
    assert.deepEqual(told, [["goals", "sub goals"]]);
    assert.equal(s.box(), null);
    assert.match(s.notes[0].title, /Renamed “goals” to “sub goals”/);
});

test("a refusal stays in the dialog and it can be tried again; Cancel renames nothing", async () => {
    let reply = { status: 409, body: { error: "There is a template with that name." } };
    const s = unit({ "/api/spore-studio/rename": () => reply });
    const answer = s.open({ hasKeys: true });
    assert.match(s.box().textContent, /Stream Deck/);
    s.type("x");
    await s.press("Rename");
    assert.match(s.box().querySelector("[role=alert]").textContent, /There is a template with that name/);
    reply = { status: 500, body: { error: "secret path" } };
    await s.press("Rename");
    assert.match(s.box().querySelector("[role=alert]").textContent, /couldn't be renamed/);
    await s.press("Cancel");
    assert.equal(await answer, "");
    assert.equal(s.notes.length, 0);
});

test("OBS: asks before it changes the address; not connected tells what to do by hand", async () => {
    let s = unit({ "/api/spore-studio/obs-link": { connected: true, sources: ["Goals"] } });
    s.open();
    s.type("new");
    await s.press("Rename");
    assert.match(s.box().textContent, /“Goals” still opens the old address \/goals/);
    assert.deepEqual(s.posts("/obs-link"), [{ op: "move", from: "goals", name: "new", apply: false }]);
    await s.press("Change it in OBS");
    assert.equal(s.posts("/obs-link")[1].apply, true);
    assert.match(s.notes.at(-1).title, /OBS opens \/new now/);

    s = unit({ "/api/spore-studio/obs-link": { connected: false } });
    s.open();
    s.type("new");
    await s.press("Rename");
    assert.equal(s.box(), null);
    assert.match(s.notes.at(-1).message, /change the address to .*\/new\./);
});

test("in the editor: the open template follows with its unsaved changes", async () => {
    const s = await bootEditor({ models: { zz: blankModel("zz") }, template: "zz", early: ["template_rename.js"] });
    s.fetch.on("/api/spore-studio/rename", { ok: true, name: "yy" });
    s.fetch.on("/api/spore-studio/obs-link", { connected: true, sources: [] });
    s.fetch.on("/api/spore-studio/follow-rename", (u, init) => {
        const body = JSON.parse(init.body);
        return { changed: true, loaded_revision: "r2", model: Object.assign(body.model, { template_name: body.new }) };
    });
    s.E.state.model.template_title = "Mine";
    s.E.setDirty(true);
    s.$("#ss-gen-rename").click();
    await settle();
    const box = s.$(".ss-create-overlay");
    const input = box.querySelector("input");
    input.value = "yy";
    input.dispatchEvent(new s.win.Event("input"));
    buttonByText(box, "Rename").click();
    await settle(40);
    assert.equal(s.E.state.model.template_name, "yy");
    assert.equal(s.E.state.model.template_title, "Mine");
    assert.equal(s.E.state.dirty, true);
});
