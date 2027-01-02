// Copyright (c) 2024-2026 Mycelian
// SPDX-License-Identifier: MIT
// assets/default_assets/spore_studio/editor.js: a template that was saved, renamed or deleted
// somewhere else while it is open here. Nothing may be overwritten or brought back unasked.

import test from "node:test";
import assert from "node:assert/strict";
import { settle, makeIo } from "./helpers/env.mjs";
import { bootEditor, blankModel, buttonByText, setValue } from "./helpers/editor_env.mjs";

const overlays = (s) => s.$$(".ss-create-overlay");
const follows = (s) => s.fetch.calls.filter((c) => String(c.url || c[0]).includes("/follow-rename"));

async function open(opts = {}) {
    const models = opts.models || { zz: blankModel("zz", { loaded_revision: "rev1" }) };
    const s = await bootEditor(Object.assign({ template: "zz", models }, opts));
    // The server's answer: every occurrence of the old name in the layout becomes the new one.
    s.fetch.on("/api/spore-studio/follow-rename", (u, init) => {
        const body = JSON.parse(init.body);
        const text = JSON.stringify(body.model);
        const next = text.split(body.old).join(body.new);
        return { ok: true, model: JSON.parse(next), changed: next !== text, loaded_revision: "rev9" };
    });
    return s;
}
async function conflict(s, body) {
    let first = true;
    s.fetch.on("/api/spore-studio/save", (u, init) => {
        s.saved.push(JSON.parse(init.body));
        if (first) { first = false; return { status: 409, body: Object.assign({ ok: false, error: "changed" }, body) }; }
        return { ok: true, loaded_revision: "rev3" };
    });
    await s.add("text");
    s.E.saveCurrent();
    await settle();
}

test("a save sends the version that was loaded and remembers the new one", async () => {
    const s = await open({ saveReply: { ok: true, loaded_revision: "rev2" } });
    assert.ok(!("loaded_revision" in s.E.state.model), "kept beside the model, so Undo can't bring an old one back");
    await s.add("text");
    s.E.saveCurrent();
    await settle();
    assert.deepEqual([s.saved[0].loaded_revision, s.saved[0].overwrite], ["rev1", false]);
    s.E.modelTouch();
    s.E.saveCurrent();
    await settle();
    assert.equal(s.saved[1].loaded_revision, "rev2");
});

test("changed in another window: Keep editing leaves everything as it is", async () => {
    const s = await open();
    await conflict(s, { conflict: "changed" });
    const box = overlays(s)[0];
    assert.match(box.textContent, /“zz” was changed in another window/);
    buttonByText(box, "Keep editing").click();
    await settle();
    assert.equal(s.saved.length, 1);
    assert.equal(s.E.state.dirty, true);
    assert.equal(s.E.state.model.elements.length, 1);
    assert.equal(s.E.state.saving, false);
});

test("changed in another window: Save mine anyway saves over it", async () => {
    const s = await open();
    await conflict(s, { conflict: "changed" });
    buttonByText(overlays(s)[0], "Save mine anyway").click();
    await settle();
    assert.equal(s.saved[1].overwrite, true);
    assert.equal(s.E.state.dirty, false);
    assert.equal(s.E.state.loadedRevision, "rev3");
});

test("changed in another window: Load theirs opens the saved version", async () => {
    const s = await open();
    s.models.zz = blankModel("zz", { loaded_revision: "rev2", duration_seconds: 33 });
    await conflict(s, { conflict: "changed" });
    buttonByText(overlays(s)[0], "Load theirs").click();
    await settle();
    assert.equal(s.saved.length, 1);
    assert.equal(s.E.state.model.duration_seconds, 33);
    assert.equal(s.E.state.model.elements.length, 0);
    assert.equal(s.E.state.loadedRevision, "rev2");
    assert.equal(s.E.state.dirty, false);
});

test("deleted meanwhile: a save asks before it makes the template again", async () => {
    const s = await open();
    await conflict(s, { conflict: "gone" });
    const box = overlays(s)[0];
    assert.match(box.textContent, /doesn't exist anymore/);
    assert.equal(buttonByText(box, "Load theirs"), null, "there is no other version to load");
    buttonByText(box, "Save it again").click();
    await settle();
    assert.equal(s.saved[1].overwrite, true);
});

test("renamed meanwhile without news: the save goes to the new name", async () => {
    const s = await open();
    await conflict(s, { conflict: "renamed", new_name: "fresh" });
    assert.equal(overlays(s).length, 0, "nothing to ask");
    assert.equal(s.saved[1].model.template_name, "fresh");
    assert.equal(s.saved[1].loaded_revision, "rev9");
    assert.equal(s.E.state.dirty, false);
});

test("a rename takes the open template and its unsaved changes along", async () => {
    const io = makeIo();
    const s = await open({ extra: { MycelianOverlay: { connect: io } } });
    const t = await s.add("image");
    t.props.src = "/assets/zz/logo.png";
    s.E.pushHistory();
    s.E.state.socket._recv("spore_template_renamed", { old: "zz", new: "fresh" });
    await settle();
    assert.equal(s.E.state.model.template_name, "fresh");
    assert.equal(s.E.elementByIdFromModel(t.id).props.src, "/assets/fresh/logo.png");
    assert.equal(s.E.state.selectedId, t.id);
    assert.equal(s.E.state.dirty, true, "still unsaved");
    assert.match(s.toast(), /is now called “fresh”/);
    s.E.undo();
    assert.equal(s.E.state.model.template_name, "fresh", "Undo doesn't bring the old name back");
    s.E.saveCurrent();
    await settle();
    assert.equal(s.saved[0].model.template_name, "fresh");
    // The app window tells it as well: once is enough.
    s.E.onTemplateNews("spore_template_renamed", { old: "zz", new: "fresh" });
    await settle();
    assert.equal(follows(s).length, 1);
});

test("a rename without unsaved changes leaves nothing to save", async () => {
    const s = await open();
    s.E.onTemplateNews("spore_template_renamed", { old: "zz", new: "fresh" });
    await settle();
    assert.equal(s.E.state.model.template_name, "fresh");
    assert.equal(s.E.state.dirty, false);
    assert.match(s.win.history._stack.at(-1)[2], /template=fresh/, "a page reload opens the new name");
});

test("another template's rename only updates what the open one uses of it", async () => {
    const s = await open({ models: { zz: blankModel("zz", { loaded_revision: "rev1", elements: [
        { id: "pic", type: "image", props: { src: "/assets/other/a.png" }, position: { x: 0, y: 0 }, size: { w: 50, h: 50 } }] }) } });
    s.E.onTemplateNews("spore_template_renamed", { old: "other", new: "fresh" });
    await settle();
    assert.equal(s.E.state.model.template_name, "zz");
    assert.equal(s.E.elementByIdFromModel("pic").props.src, "/assets/fresh/a.png");
    assert.equal(s.E.state.loadedRevision, "rev9");
    assert.equal(s.E.state.dirty, false);
});

test("a rename that can't be followed says so and keeps the work", async () => {
    const s = await open();
    await s.add("text");
    s.fetch.on("/api/spore-studio/follow-rename", { status: 500, body: { error: "boom" } });
    s.E.onTemplateNews("spore_template_renamed", { old: "zz", new: "fresh" });
    await settle();
    assert.equal(s.E.state.model.elements.length, 1);
    assert.match(s.toast(), /couldn't update what is open here/);
});

test("the open template is deleted elsewhere: closed when saved, kept when there is unsaved work", async () => {
    let s = await open();
    await s.add("text");
    s.E.onTemplateNews("spore_template_deleted", { name: "zz" });
    await settle();
    assert.equal(s.E.state.model.elements.length, 1);
    assert.match(s.toast(), /Your unsaved changes are still here/);

    s = await open();
    s.E.onTemplateNews("spore_template_deleted", { name: "someone_else" });
    await settle();
    assert.ok(s.E.state.model);
    s.E.onTemplateNews("spore_template_deleted", { name: "zz" });
    await settle();
    assert.equal(s.E.state.model, null);
    assert.match(s.toast(), /“zz” was deleted/);
});

test("a template with two boxes for one setting is opened again after a save", async () => {
    const s = await open({ saveReply: { ok: true, loaded_revision: "rev2", reload: true } });
    const t = await s.add("text");
    s.models.zz = Object.assign(blankModel("zz"), { loaded_revision: "rev2", duration_seconds: 44, elements: [JSON.parse(JSON.stringify(t))] });
    s.E.saveCurrent();
    await settle();
    assert.equal(s.E.state.model.duration_seconds, 44);
    assert.equal(s.E.state.selectedId, t.id);
});

test("text still being typed counts as unsaved", async () => {
    const s = await open();
    const t = await s.add("text");
    s.E.saveCurrent();
    await settle();
    s.select(t.id);
    const box = s.$('#ss-properties-host .ss-form-prop[data-prop="text"] textarea');
    box.focus();
    assert.equal(s.E.typingUnsaved(), false);
    box.value = "Half a sen";
    assert.equal(s.E.state.dirty, false);
    assert.equal(s.E.typingUnsaved(), true, "the app window hears about it");
    const leave = new s.win.Event("beforeunload", { bubbles: false, cancelable: true });
    s.win.dispatchEvent(leave);
    assert.equal(leave.defaultPrevented, true, "closing asks first");
});

test("a file replaced on disk is shown, without changing the saved address", async () => {
    const s = await open();
    const t = await s.add("image");
    t.props.src = "/assets/zz/my%20pic.png";
    const file = (mtime) => ({ template: "zz", files: [{ name: "my pic.png", rel_path: "my pic.png", url: "/assets/zz/my%20pic.png", kind: "image", size: 1, mtime }] });
    s.E.renderAssets(file(100));
    s.E.renderStage();
    assert.equal(s.$("#ss-stage img").getAttribute("src"), "/assets/zz/my%20pic.png");
    s.E.renderAssets(file(200.5));
    assert.equal(s.$("#ss-stage img").getAttribute("src"), "/assets/zz/my%20pic.png?v=200.5");
    assert.equal(s.$(".ss-asset img").getAttribute("src"), "/assets/zz/my%20pic.png?v=200.5");
    assert.equal(t.props.src, "/assets/zz/my%20pic.png");
    assert.equal(s.E.currentFileUrl("/assets/zz/my pic.png?a=1#t=0.1"), "/assets/zz/my pic.png?a=1&v=200.5#t=0.1");
    assert.equal(s.E.currentFileUrl("/assets/zz/other.png"), "/assets/zz/other.png");
});

test("opening a template while Mycelian isn't running says so", async () => {
    const s = await open();
    s.fetch.on(/\/api\/spore-studio\/model\//, () => new Error("offline"));
    await s.E.loadTemplate("other");
    await settle();
    assert.match(s.toast(), /couldn't reach Mycelian/);
    s.fetch.on(/\/api\/spore-studio\/model\//, { status: 500, body: { error: "x" } });
    await s.E.loadTemplate("broken");
    await settle();
    assert.match(s.toast(), /files may be damaged/);
    assert.match(s.toast(), /click Reload at the top/);
});

test("an emptied Stream Deck event name goes back to the key's own", async () => {
    const s = await open();
    s.win.SporeStudioShell.openSettings("streamdeck");
    s.$("#ss-streamdeck-host [data-ss-fkey='sd-add']").click();
    await settle();
    const id = Object.keys(s.E.state.model.streamdeck_options.actions)[0];
    const own = s.E.streamdeckDefaultEvent(id);
    const input = s.$$("#ss-streamdeck-host input").find((i) => i.value === own);
    assert.ok(input, "the Event name field");
    setValue(s.win, input, "", ["input", "change"]);
    assert.equal(s.E.state.model.streamdeck_options.actions[id].event, own);
});
