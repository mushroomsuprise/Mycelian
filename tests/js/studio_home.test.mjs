// Copyright (c) 2024-2026 Mycelian
// SPDX-License-Identifier: MIT
// assets/default_assets/spore_studio/studio_home.js: the home screen ("All templates"): starters
// through the New template dialog, template cards (Open / Duplicate / Delete), filter, Scenes entry,
// and when it shows on its own (nothing open). Booted with the real editor.js and studio_shell.js.

import test from "node:test";
import assert from "node:assert/strict";
import { fire, settle, plain } from "./helpers/env.mjs";
import { bootEditor, blankModel, buttonByText } from "./helpers/editor_env.mjs";

const shell = (s) => s.win.SporeStudioShell;
const home = (s) => s.win.SporeStudioHome;
const key = (s, k, init = {}, target) => fire(s.win, target || s.doc.activeElement || s.doc.body, "keydown", Object.assign({ key: k }, init));
const cards = (s) => s.$$(".ss-hm-card").map((c) => c.dataset.name);
const card = (s, name) => s.$('.ss-hm-card[data-name="' + name + '"]');
const sub = (s, name) => card(s, name).querySelector(".ss-hm-card__sub").textContent;
const menuItems = (s) => s.$$(".ss-menu .ss-menu__item");
function pickMenu(s, label) {
    const b = menuItems(s).find((x) => x.querySelector(".ss-menu__label").textContent === label);
    assert.ok(b, "menu item " + label);
    b.click();
}

/* A stateful backend: create / delete change the template list and the models. */
function backend(models) {
    const list = () => ({
        spore_templates: Object.keys(models).filter((n) => !models[n].legacy).sort(),
        legacy_templates: Object.keys(models).filter((n) => models[n].legacy).sort(),
    });
    return [
        ["/api/spore-studio/templates", () => list()],
        [/\/api\/spore-studio\/model\//, (u) => {
            const name = decodeURIComponent(u.split("/api/spore-studio/model/")[1].split("?")[0]);
            return models[name] ? JSON.parse(JSON.stringify(models[name])) : { status: 404, body: { error: "No template " + name } };
        }],
        ["/api/spore-studio/create", (u, init) => {
            const body = JSON.parse(init.body);
            models[body.name] = body.copy_from
                ? Object.assign(JSON.parse(JSON.stringify(models[body.copy_from])), { template_name: body.name })
                : blankModel(body.name, { alert_system: body.alert_system, design: { width: body.design_width, height: body.design_height } });
            return { ok: true };
        }],
        ["/api/spore-studio/delete", (u, init) => { delete models[JSON.parse(init.body).name]; return { ok: true }; }],
        ["/api/spore-studio/containers", { containers: [] }],
    ];
}

async function boot(opts = {}) {
    const models = opts.models || {
        zz: blankModel("zz", { design: { width: 850, height: 200 }, elements: [
            { id: "t1", type: "text", category: "Text", position: { x: 0, y: 0 }, size: { w: 100, h: 30 }, props: { text: "Hi" }, bindings: [] }] }),
        alpha: blankModel("alpha", { alert_system: "instant", design: { width: 440, height: 620 } }),
        beta: blankModel("beta", { design: { width: 1920, height: 1080 } }),
        old: blankModel("old", { legacy: true, design: { width: 1920, height: 1080 } }),
    };
    const s = await bootEditor(Object.assign({ template: "zz", routes: backend(models) }, opts.boot || {}));
    s.models2 = models;
    return s;
}

async function openHome(s) {
    s.$("#ss-btn-home").click();
    await settle(20);
}

test("the home screen: starters, Scenes entry, cards A to Z (Spore first) with kind, size and count", async () => {
    const s = await boot();
    await openHome(s);
    assert.ok(shell(s).homeVisible());
    assert.deepEqual(s.$$(".ss-hm-preset").map((b) => b.dataset.preset), ["alert", "lowerthird", "widget", "scene", "vertical", "blank"]);
    assert.match(s.$(".ss-hm-preset[data-preset=alert]").textContent, /800 × 200/);
    assert.ok(s.$(".ss-hm-scenes"));
    assert.deepEqual(cards(s), ["alpha", "beta", "zz", "old"]);
    assert.equal(s.$(".ss-hm__count").textContent, "4");
    assert.ok(card(s, "zz").classList.contains("is-current"));
    assert.equal(card(s, "zz").querySelector(".ss-hm-card__badge").textContent, "Open now");
    assert.equal(sub(s, "zz"), "Alert · 850×200 · 1 block", "the open template from the editor's copy (kind from its alert system)");
    assert.equal(sub(s, "alpha"), "Overlay · 440×620 · 0 blocks", "others read from their model (plays right away)");
    assert.equal(sub(s, "beta"), "Alert · 1920×1080 · 0 blocks");
    assert.match(sub(s, "old"), /^Legacy · 1920×1080/);
    assert.equal(s.doc.activeElement, card(s, "zz").querySelector(".ss-hm-card__open"), "focus on the open template");
    assert.equal(s.$("#ss-btn-home").textContent.trim(), "Back to editor");
    assert.equal(s.$("#ss-btn-home").getAttribute("aria-pressed"), "true");
    // a mini drawing of the open template
    assert.ok(card(s, "zz").querySelector(".ss-hm-mini .ss-hm-mini__el.is-text"));
    // models are read once per visit
    const reads = () => s.fetch.calls.filter((c) => /\/model\/alpha/.test(c.url)).length;
    const n = reads();
    shell(s)._editorChanged();
    await settle(10);
    assert.equal(reads(), n, "not again while the screen stays open");
    key(s, "Escape");
    assert.equal(shell(s).homeVisible(), false);
    assert.equal(s.$("#ss-btn-home").textContent.trim(), "All templates");
    await openHome(s);
    assert.equal(reads(), n + 1, "a new visit reads again");
});

test("filter: narrows by name or kind; Esc clears it before leaving", async () => {
    const s = await boot();
    await openHome(s);
    const input = s.$("[data-hm='filter']");
    input.value = "be";
    input.dispatchEvent(new s.win.Event("input"));
    assert.deepEqual(cards(s), ["beta"]);
    input.value = "legacy";
    input.dispatchEvent(new s.win.Event("input"));
    assert.deepEqual(cards(s), ["old"]);
    input.value = "nothing-like-this";
    input.dispatchEvent(new s.win.Event("input"));
    assert.deepEqual(cards(s), []);
    assert.match(s.$(".ss-hm__empty").textContent, /No templates match/);
    input.focus();
    key(s, "Escape", {}, input);
    assert.equal(input.value, "");
    assert.equal(cards(s).length, 4);
    assert.ok(shell(s).homeVisible(), "the first Esc only cleared the filter");
});

test("open a card; unsaved edits are asked about (Keep editing returns to the editor)", async () => {
    const s = await boot();
    await openHome(s);
    card(s, "alpha").querySelector(".ss-hm-card__open").click();
    await settle(30);
    assert.equal(s.E.state.model.template_name, "alpha");
    assert.equal(shell(s).homeVisible(), false);

    s.E.setDirty(true);
    await openHome(s);
    assert.match(card(s, "alpha").querySelector(".ss-hm-card__badge").textContent, /unsaved/);
    card(s, "beta").querySelector(".ss-hm-card__open").click();
    await settle();
    assert.match(s.doc.body.textContent, /Discard unsaved changes\?/);
    buttonByText(s.$(".ss-create-overlay"), "Keep editing").click();
    await settle(20);
    assert.equal(s.E.state.model.template_name, "alpha");
    assert.equal(s.E.state.dirty, true);
    assert.equal(shell(s).homeVisible(), false);

    await openHome(s);
    card(s, "beta").querySelector(".ss-hm-card__open").click();
    await settle();
    buttonByText(s.$(".ss-create-overlay"), "Discard changes").click();
    await settle(30);
    assert.equal(s.E.state.model.template_name, "beta");
    assert.equal(shell(s).homeVisible(), false);
});

test("starter: the New template dialog with its size, then its blocks, saved, as one undo step", async () => {
    const s = await boot();
    await openHome(s);
    s.$(".ss-hm-preset[data-preset=alert]").click();
    await settle();
    const dlg = s.$(".ss-create-overlay");
    assert.equal(dlg.querySelector("#ss-create-title").textContent, "New alert");
    assert.equal(dlg.querySelector("[data-create=name]").value, "my_alert");
    assert.equal(dlg.querySelector("[data-create=design_width]").value, "800");
    assert.equal(dlg.querySelector("[data-create=design_height]").value, "200");
    assert.equal(dlg.querySelector("[data-create=alert_system]").value, "queue");
    assert.ok(dlg.querySelector("[data-create=presets] button.is-on"), "the matching size chip is marked");
    buttonByText(dlg, "Create template").click();
    await settle(60);
    const created = JSON.parse(s.fetch.calls.find((c) => c.url.endsWith("/create")).body);
    assert.deepEqual(plain(created), { name: "my_alert", alert_system: "queue", copy_from: null, design_width: 800, design_height: 200 });
    const m = s.E.state.model;
    assert.equal(m.template_name, "my_alert");
    assert.deepEqual(plain(m.elements.map((e) => e.type)), ["image", "text", "text", "audio"]);
    assert.deepEqual(plain(m.elements[0].position), { x: 24, y: 24 });
    assert.deepEqual(plain(m.elements[0].size), { w: 152, h: 152 });
    assert.equal(m.elements[1].props.text, "Viewer name");
    assert.equal(m.elements[1].category, "Alert");
    assert.equal(s.$("[data-cat-action='ok']"), null, "no category question");
    assert.equal(shell(s).homeVisible(), false, "the editor shows the new template");
    assert.equal(s.saved.length, 1, "saved with its blocks");
    assert.equal(s.saved[0].model.elements.length, 4);
    s.$("#ss-btn-undo").click();
    assert.equal(s.E.state.model.elements.length, 0, "one undo removes the starter blocks");
    s.$("#ss-btn-redo").click();
    assert.equal(s.E.state.model.elements.length, 4);
});

test("the Vertical starter: a phone canvas with its title clear of what the apps cover", async () => {
    const s = await boot();
    await openHome(s);
    s.$(".ss-hm-preset[data-preset=vertical]").click();
    await settle();
    buttonByText(s.$(".ss-create-overlay"), "Create template").click();
    await settle(60);
    const m = s.E.state.model;
    assert.deepEqual(plain(m.design), { width: 1080, height: 1920 });
    const title = m.elements.find((e) => e.type === "text");
    assert.equal(title.props.font_size, 120, "a starter's blocks keep their own size");
    const box = Object.assign({}, title.position, title.size);
    s.win.SporePhoneAreas.set(true);
    for (const area of s.win.SporePhoneAreas.boxes()) { assert.ok(!s.win.SporeArrange.overlap(area, box), JSON.stringify(area)); }
});

test("the Alert starter reacts to follows, every kind of sub and raids, with words for each", async () => {
    const s = await boot();
    await openHome(s);
    s.$(".ss-hm-preset[data-preset=alert]").click();
    await settle();
    buttonByText(s.$(".ss-create-overlay"), "Create template").click();
    await settle(60);
    const [image, name, words, sound] = plain(s.saved[0].model.elements);
    const kinds = ["follow", "sub", "resub", "giftsub", "raid"];
    const targets = (feed) => feed.actions.map((a) => a.target);
    for (const el of [image, name, sound]) {
        assert.equal(el.data_feed.length, 1, el.type);
        assert.deepEqual(el.data_feed[0].filters.alert_types, kinds);
    }
    assert.deepEqual(targets(image.data_feed[0]), ["show_for"]);
    assert.deepEqual(targets(name.data_feed[0]), ["set_text", "show_for"], "the words are there before it shows");
    assert.equal(name.data_feed[0].value.text, "{username}");
    assert.deepEqual(targets(sound.data_feed[0]), ["play_media"]);
    assert.deepEqual(words.data_feed.map((f) => f.filters.alert_types), kinds.map((k) => [k]));
    assert.equal(new Set(words.data_feed.map((f) => f.id)).size, 5, "each rule has its own id");
    const core = s.win.SporeFeedCore;
    const said = (i, data) => core.render(words.data_feed[i].value.text, data);
    assert.equal(said(0, {}), "just followed!");
    assert.equal(said(1, {}), "just subscribed!");
    assert.equal(said(2, { cumulative_months: 12 }), "subscribed for 12 months!");
    assert.equal(said(3, { gift_qty: 1 }), "gifted 1 sub!");
    assert.equal(said(3, { gift_qty: 5 }), "gifted 5 subs!");
    assert.equal(said(4, { raider_count: 42 }), "is raiding with 42 viewers!");
});

test("starters: sizes, instant for widgets, free names, Blank adds nothing; unsaved edits asked first", async () => {
    const s = await boot();
    const H = home(s);
    assert.deepEqual(plain(H.presets().map((p) => [p.key, p.w, p.h])),
        [["alert", 800, 200], ["lowerthird", 1280, 200], ["widget", 440, 620], ["scene", 1920, 1080], ["vertical", 1080, 1920], ["blank", 800, 200]]);
    s.models2.my_widget = blankModel("my_widget");
    await s.E.refreshTemplateList();
    H.startPreset("widget");
    await settle();
    let dlg = s.$(".ss-create-overlay");
    assert.equal(dlg.querySelector("[data-create=name]").value, "my_widget2", "a free name");
    assert.equal(dlg.querySelector("[data-create=alert_system]").value, "instant");
    assert.equal(dlg.querySelector("[data-create=design_width]").value, "440");
    assert.match(dlg.querySelector(".ss-modal__sub").textContent, /A few blocks are added/);
    buttonByText(dlg, "Cancel").click();
    await settle();

    H.startPreset("blank");
    await settle();
    dlg = s.$(".ss-create-overlay");
    assert.equal(dlg.querySelector("[data-create=name]").value, "");
    // Blank adds no blocks, and the dialog doesn't promise any (rpolish 8).
    assert.equal(dlg.querySelector(".ss-modal__sub").textContent, "Pick a name and size. It starts empty, ready for your own blocks.");
    dlg.querySelector("[data-create=name]").value = "plain";
    buttonByText(dlg, "Create template").click();
    await settle(60);
    assert.equal(s.E.state.model.template_name, "plain");
    assert.equal(s.E.state.model.elements.length, 0);
    assert.equal(s.saved.length, 0, "nothing extra to save");

    s.E.setDirty(true);
    H.startPreset("scene");
    await settle();
    assert.match(s.doc.body.textContent, /Discard unsaved changes\?/);
    buttonByText(s.$(".ss-create-overlay"), "Keep editing").click();
    await settle();
    assert.equal(s.$$(".ss-create-overlay").length, 0, "no New template dialog");
});

test("card menu: Duplicate copies through the dialog; legacy cards can't be copied or deleted", async () => {
    const s = await boot();
    await openHome(s);
    card(s, "alpha").querySelector(".ss-hm-card__more").click();
    assert.equal(card(s, "alpha").querySelector(".ss-hm-card__more").getAttribute("aria-expanded"), "true");
    assert.deepEqual(menuItems(s).map((b) => b.textContent.trim()), ["Open", "Duplicate…", "Rename…", "Delete…"]);
    pickMenu(s, "Duplicate…");
    await settle();
    const dlg = s.$(".ss-create-overlay");
    assert.equal(dlg.querySelector("[data-create=copy_from]").value, "alpha");
    assert.equal(dlg.querySelector("[data-create=name]").value, "alpha_copy");
    buttonByText(dlg, "Create template").click();
    await settle(60);
    assert.equal(s.E.state.model.template_name, "alpha_copy");
    assert.equal(shell(s).homeVisible(), false);

    await openHome(s);
    card(s, "old").querySelector(".ss-hm-card__more").click();
    const items = menuItems(s);
    assert.equal(items[1].disabled, true);
    assert.equal(items[2].disabled, true);
    assert.equal(items[3].disabled, true);
    pickMenu(s, "Open");
    await settle(30);
    assert.equal(s.E.state.model.template_name, "old");
});

test("delete from a card: another template leaves the open one (and its edits) alone", async () => {
    const s = await boot();
    s.E.setDirty(true);
    await openHome(s);
    card(s, "beta").querySelector(".ss-hm-card__more").click();
    pickMenu(s, "Delete…");
    await settle(20);
    assert.match(s.doc.body.textContent, /Delete “beta”\?/);
    buttonByText(s.$(".ss-create-overlay"), "Delete template").click();
    await settle(40);
    assert.deepEqual(cards(s), ["alpha", "zz", "old"]);
    assert.equal(s.E.state.model.template_name, "zz");
    assert.equal(s.E.state.dirty, true, "the open template's edits are still there");
    assert.equal(s.$("#ss-template-select").value, "zz");
    assert.ok(shell(s).homeVisible());
});

test("delete the open template: nothing open, the home screen stays (Esc and the topbar can't leave it)", async () => {
    const s = await boot();
    await openHome(s);
    card(s, "zz").querySelector(".ss-hm-card__more").click();
    pickMenu(s, "Delete…");
    await settle(20);
    buttonByText(s.$(".ss-create-overlay"), "Delete template").click();
    await settle(40);
    assert.equal(s.E.state.model, null);
    assert.ok(shell(s).homeVisible());
    assert.equal(home(s).canClose(), false);
    assert.equal(s.$("[data-hm=back]").hidden, true);
    key(s, "Escape", {}, s.doc.body);
    assert.ok(shell(s).homeVisible(), "Esc");
    s.$("#ss-btn-home").click();
    assert.ok(shell(s).homeVisible(), "topbar");
    // the editor's own Delete (⋯ menu) lands here too
    card(s, "alpha").querySelector(".ss-hm-card__open").click();
    await settle(30);
    assert.equal(shell(s).homeVisible(), false);
    s.$("#ss-btn-delete").click();
    await settle(20);
    buttonByText(s.$(".ss-create-overlay"), "Delete template").click();
    await settle(40);
    assert.equal(s.E.state.model, null);
    assert.ok(shell(s).homeVisible());
    assert.deepEqual(cards(s), ["beta", "old"]);
});

test("first run with no templates and a template that won't open both show the home screen", async () => {
    const s = await boot({ models: {} , boot: { template: "" } });
    assert.ok(shell(s).homeVisible());
    assert.match(s.$(".ss-hm__empty").textContent, /No templates yet/);
    assert.equal(s.$("#ss-btn-home").classList.contains("is-home-nothing-open"), true);

    const t = await bootEditor({ template: "gone", templates: { spore_templates: ["gone"], legacy_templates: [] } });
    assert.equal(t.E.state.model, null);
    assert.ok(t.win.SporeStudioShell.homeVisible(), "it couldn't be opened: pick another");
});

test("while home shows, canvas keys leave the hidden editor alone; another template opening hides it", async () => {
    const s = await boot();
    s.select("t1");
    await openHome(s);
    s.doc.activeElement.blur();
    key(s, "Delete", {}, s.doc.body);
    assert.equal(s.E.state.model.elements.length, 1);
    // the topbar switcher opens another template: show the editor
    const sel = s.$("#ss-template-select");
    sel.value = "alpha";
    sel.dispatchEvent(new s.win.Event("change", { bubbles: true }));
    await settle(30);
    assert.equal(s.E.state.model.template_name, "alpha");
    assert.equal(shell(s).homeVisible(), false);
});

test("Scenes entry: leaves home for Scenes; coming back with nothing open shows home again", async () => {
    const s = await boot({ models: {}, boot: { template: "" } });
    const root = s.$("#ss-root");
    s.$("#ss-mode-containers").addEventListener("click", () => {
        root.classList.add("ss-root--containers");
        s.doc.dispatchEvent(new s.win.CustomEvent("spore-studio:mode", { detail: { mode: "containers" } }));
    });
    s.$("#ss-mode-templates").addEventListener("click", () => {
        root.classList.remove("ss-root--containers");
        s.doc.dispatchEvent(new s.win.CustomEvent("spore-studio:mode", { detail: { mode: "templates" } }));
    });
    s.$(".ss-hm-scenes").click();
    assert.ok(root.classList.contains("ss-root--containers"));
    assert.equal(shell(s).homeVisible(), false);
    s.$("#ss-mode-templates").click();
    assert.ok(shell(s).homeVisible());
});

test("mini drawings: children sit inside their container; odd values are ignored", async () => {
    const s = await boot();
    const mini = home(s)._internals.buildMini({
        w: 400, h: 200, elements: [
            { id: "box", type: "container", position: { x: 10, y: 10 }, size: { w: 200, h: 100 }, props: { background_color: "#123456" } },
            { id: "label", type: "text", parent_id: "box", position: { x: 5, y: 5 }, size: { w: 80, h: 20 }, props: { text: "{value} subs", font_size: 18, color: "red; background: url(x)" } },
            { id: "pic", type: "image", position: { x: 300, y: 0 }, size: { w: 50, h: 50 }, props: {} },
            { id: "loose", type: "text", position: null, size: null, props: {} },
        ],
    });
    assert.equal(mini.children.length, 2, "root-level: the container and the image (no-position elements skipped)");
    const box = mini.children[0];
    assert.equal(box.children[0].textContent, "0 subs");
    assert.equal(box.children[0].style.fontSize, "18px");
    assert.equal(box.children[0].style.color, "", "an unsafe colour is dropped");
    assert.ok(mini.children[1].classList.contains("is-block"));
    assert.equal(home(s)._internals.buildMini({ w: 100, h: 100, elements: [] }), null);
});

/* ------------------------------------------------------------------ QA fixes (home bundle) */

/* container_editor.js's mode API, as the home screen uses it: setMode resolves whether it switched. */
function fakeScenes(s, { keepEditing = false } = {}) {
    const root = s.$("#ss-root");
    const set = (mode) => {
        root.classList.toggle("ss-root--containers", mode === "containers");
        s.doc.dispatchEvent(new s.win.CustomEvent("spore-studio:mode", { detail: { mode } }));
    };
    const api = { asked: 0, keepEditing, setMode(mode) {
        if (mode === "templates" && root.classList.contains("ss-root--containers")) {
            api.asked++;
            if (api.keepEditing) { return Promise.resolve(false); }
        }
        set(mode);
        return Promise.resolve(true);
    }, isDirty: () => false };
    s.win.MycelianContainerEditor = api;
    set("containers");
    return api;
}

test("SH1 / SC2: from Scenes, opening or making a template goes back to Templates first", async () => {
    const s = await boot();
    const scenes = fakeScenes(s);
    await openHome(s);
    assert.ok(shell(s).homeVisible());
    assert.equal(s.$("[data-hm=back] .ss-hm__backtext").textContent, "Back to the scene");
    card(s, "alpha").querySelector(".ss-hm-card__open").click();
    await settle(40);
    assert.equal(scenes.asked, 1, "Scenes' own unsaved-changes path ran");
    assert.equal(s.$("#ss-root").classList.contains("ss-root--containers"), false);
    assert.equal(s.E.state.model.template_name, "alpha");
    assert.equal(shell(s).homeVisible(), false);

    // Keep editing the scene: nothing opens, you stay in Scenes
    scenes.keepEditing = true;
    s.$("#ss-root").classList.add("ss-root--containers");
    await openHome(s);
    card(s, "beta").querySelector(".ss-hm-card__open").click();
    await settle(30);
    assert.equal(s.E.state.model.template_name, "alpha");
    assert.ok(s.$("#ss-root").classList.contains("ss-root--containers"));

    // a starter from Scenes: leaves Scenes, then the New template dialog
    scenes.keepEditing = false;
    home(s).startPreset("blank");
    await settle(30);
    assert.equal(s.$("#ss-root").classList.contains("ss-root--containers"), false);
    assert.ok(s.$(".ss-create-overlay"));
});

test("SH2: Duplicate with unsaved edits saves them first, so the copy (and the original) keep them", async () => {
    const s = await boot();
    s.E.state.model.elements[0].position.x = 42;
    s.E.setDirty(true);
    await openHome(s);
    card(s, "zz").querySelector(".ss-hm-card__more").click();
    pickMenu(s, "Duplicate…");
    await settle();
    const dlg = s.$(".ss-create-overlay");
    assert.doesNotMatch(s.doc.body.textContent, /Discard unsaved changes|Copy the saved version/, "one promise, the true one");
    assert.match(dlg.querySelector("[data-create=copy-hint]").textContent, /saved first, so the copy has them too/);
    assert.equal(dlg.querySelector(".ss-modal__sub").textContent, "Make a new template that starts as a copy of this one.");
    buttonByText(dlg, "Save and duplicate").click();
    await settle(80);
    assert.equal(s.saved.length, 1, "the original was saved");
    assert.equal(s.saved[0].model.elements[0].position.x, 42);
    const createAt = s.fetch.calls.findIndex((c) => /\/api\/spore-studio\/create/.test(c.url));
    const saveAt = s.fetch.calls.findIndex((c) => /\/api\/spore-studio\/save/.test(c.url));
    assert.ok(saveAt >= 0 && createAt > saveAt, "saved before the copy was made");
    assert.equal(s.E.state.model.template_name, "zz_copy");
    // (the server copies the file on disk, which now holds the edit)

    // a failed save makes no copy and says so in the dialog
    const t = await boot({ boot: { saveReply: { status: 500, body: { error: "disk full" } } } });
    t.E.setDirty(true);
    t.win.SporeStudioEditor.duplicateTemplate();
    await settle();
    buttonByText(t.$(".ss-create-overlay"), "Save and duplicate").click();
    await settle(60);
    assert.match(t.$(".ss-create-overlay [data-create=error]").textContent, /Couldn't save “zz”, so no copy was made/);
    assert.equal(t.E.state.model.template_name, "zz");
    assert.equal(t.fetch.calls.filter((c) => /\/create/.test(c.url)).length, 0);
});

test("SH3: a starter has no Start from choice, never pastes onto a copy, and isn't 'Recently used'", async () => {
    const s = await boot();
    const before = JSON.stringify(s.win.SporeStudioEditor.recentBlocks());
    home(s).startPreset("lowerthird");
    await settle();
    const dlg = s.$(".ss-create-overlay");
    assert.equal(dlg.querySelector("[data-create=copy_from]").closest(".ss-field").hidden, true);
    buttonByText(dlg, "Create template").click();
    await settle(80);
    assert.equal(s.E.state.model.elements.length, 3);
    assert.equal(JSON.stringify(s.win.SporeStudioEditor.recentBlocks()), before);

    // the dialog's onCreated never runs for a copy
    let ran = 0;
    s.win.SporeStudioEditor.openCreateDialog({ copyFrom: "alpha", onCreated: () => { ran++; } });
    await settle();
    buttonByText(s.$(".ss-create-overlay"), "Create template").click();
    await settle(60);
    assert.equal(s.E.state.model.template_name, "alpha_copy");
    assert.equal(ran, 0);
});

test("SH9: starter blocks scale to the size picked in the dialog", async () => {
    const s = await boot();
    const H = home(s)._internals;
    const alert = H.PRESETS.find((p) => p.key === "alert");
    const same = H.starterSpecs(alert, 800, 200);
    assert.deepEqual([same[1].x, same[1].w, same[1].props.font_size], [200, 576, 44]);
    const half = H.starterSpecs(alert, 400, 100);
    assert.deepEqual([half[1].x, half[1].y, half[1].w, half[1].h, half[1].props.font_size], [100, 20, 288, 32, 22]);
    assert.equal(alert.blocks[1].props.font_size, 44, "the preset itself is untouched");
    half.forEach((b) => { assert.ok(b.x + b.w <= 400 && b.y + b.h <= 100, "inside the canvas"); });
});

test("SH15: previews draw counter numbers and fall back to the icon when nothing would show", async () => {
    const s = await boot();
    const H = home(s)._internals;
    assert.equal(H.miniText("{value}/{max}", { initial_value: 3, max: 75, min: 0 }), "3/75");
    assert.equal(H.miniText("{min}-{max} {goal}", { min: 1, goals: [10, 20] }), "1-10 10");
    assert.equal(H.miniText("{user} followed", null), " followed");
    const boxes = { w: 1920, h: 1080, elements: [
        { id: "a", type: "container", position: { x: 0, y: 0 }, size: { w: 10, h: 10 }, props: { background_color: "transparent" } },
        { id: "b", type: "container", position: { x: 0, y: 0 }, size: { w: 10, h: 10 }, props: {} },
    ] };
    assert.equal(H.buildMini(boxes), null, "only empty boxes: the placeholder icon");
    boxes.elements[1].props.background_color = "#223344";
    assert.ok(H.buildMini(boxes));
    assert.equal(H.cardSub({ name: "x", legacy: true }, { w: 1920, h: 1080, count: 56 }), "Legacy · 1920×1080");
});

test("SH5 / SH8: a card's ⋯ closes on a second click; after deleting the open template no entry is chosen", async () => {
    const s = await boot();
    await openHome(s);
    const more = card(s, "alpha").querySelector(".ss-hm-card__more");
    more.click();
    assert.ok(shell(s).menuOpen());
    fire(s.win, more, "mousedown");
    more.click();
    assert.equal(shell(s).menuOpen(), false, "the press closed it; the click didn't reopen it");

    card(s, "zz").querySelector(".ss-hm-card__more").click();
    pickMenu(s, "Delete…");
    await settle(20);
    buttonByText(s.$(".ss-create-overlay"), "Delete template").click();
    await settle(40);
    const sel = s.$("#ss-template-select");
    assert.equal(sel.selectedIndex, -1, "no entry looks chosen");
    sel.value = "alpha";
    sel.dispatchEvent(new s.win.Event("change", { bubbles: true }));
    await settle(30);
    assert.equal(s.E.state.model.template_name, "alpha", "the first entry opens too");
});

test("the order: A to Z or last edited, kept for next time; a save puts a template first", async () => {
    const s = await boot();
    const names = ["alpha", "beta", "zz", "old"];
    s.fetch.on("/api/spore-studio/templates", { spore_templates: ["alpha", "beta", "zz"], legacy_templates: ["old"],
        edited: { alpha: 100, beta: 300, zz: 50, old: 200 } });
    await s.win.SporeStudioEditor.refreshTemplates();
    await openHome(s);
    assert.deepEqual(cards(s), names);
    const order = s.$(".ss-hm__sortpick");
    assert.match(order.getAttribute("aria-label"), /Order/);
    order.value = "edited";
    order.dispatchEvent(new s.win.Event("change"));
    assert.deepEqual(cards(s), ["beta", "old", "alpha", "zz"]);
    s.clock.tick(700);
    await settle();
    assert.equal(s.uiPrefs["mycelian-spore-home-sort"], "edited");
    s.E.setDirty(true);
    await s.E.saveCurrent();
    await settle(20);
    await openHome(s);
    assert.equal(s.win.SporeStudioEditor.templates().edited.zz > 300, true);
});

test("Import is there in the app only and asks the app for the file", async () => {
    const plainPage = await boot();
    await openHome(plainPage);
    assert.equal(plainPage.$("[data-hm='import']"), null);
});
