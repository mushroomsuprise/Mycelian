// Copyright (c) 2024-2026 Mycelian
// SPDX-License-Identifier: MIT
// assets/default_assets/spore_studio/studio_shell.js: the Spore Studio shell (icon rail and side
// panel, inspector tabs, Template settings sheet, nothing-selected summary, topbar ⋯ menu,
// Scenes mode from the rail) and window.SporeStudioShell, booted with the real editor.js.

import test from "node:test";
import assert from "node:assert/strict";
import { fire, settle } from "./helpers/env.mjs";
import { bootEditor, blankModel } from "./helpers/editor_env.mjs";

async function blank(opts = {}) {
    return bootEditor(Object.assign({ template: "zz", models: { zz: blankModel("zz") } }, opts));
}
const key = (s, k, init = {}, target) => fire(s.win, target || s.doc.body, "keydown", Object.assign({ key: k }, init));
const shell = (s) => s.win.SporeStudioShell;
const root = (s) => s.$("#ss-root");
const activePanels = (s) => s.$$(".ss-shell-panel.is-active").map((p) => p.dataset.panel);
const rail = (s, name) => s.$('.ss-rail__item[data-rail="' + name + '"]');
const menuLabels = (s) => s.$$(".ss-menu .ss-menu__item").map((b) => b.querySelector(".ss-menu__label").textContent);

/* Stand-ins for container_editor.js's mode switch: toggle the root class and announce it. */
function fakeModes(s) {
    const set = (mode) => {
        root(s).classList.toggle("ss-root--containers", mode === "containers");
        s.doc.dispatchEvent(new s.win.CustomEvent("spore-studio:mode", { detail: { mode } }));
    };
    s.$("#ss-mode-templates").addEventListener("click", () => set("templates"));
    s.$("#ss-mode-containers").addEventListener("click", () => set("containers"));
}

test("the API matches the spec", async () => {
    const s = await blank();
    const api = shell(s);
    for (const k of ["openPanel", "collapsePanel", "activePanel", "openSettings", "closeSettings", "settingsOpen",
        "settingsSection", "showInspectorTab", "activeInspectorTab", "showHome", "hideHome", "homeVisible", "menu",
        "closeMenu", "menuOpen", "showTab", "reveal", "openHelp", "TAB_COMPAT"]) {
        assert.ok(k in api, k);
    }
});

test("below 1366px the panel starts collapsed and floats; rail clicks open, switch and toggle it", async () => {
    const s = await blank();
    assert.ok(root(s).classList.contains("ss-root--narrow"));
    assert.ok(root(s).classList.contains("ss-root--panel-collapsed"));
    assert.equal(shell(s).activePanel(), null);
    rail(s, "layers").click();
    assert.equal(shell(s).activePanel(), "layers");
    assert.deepEqual(activePanels(s), ["layers"]);
    assert.equal(rail(s, "layers").getAttribute("aria-pressed"), "true");
    assert.equal(rail(s, "add").getAttribute("aria-pressed"), "false");
    rail(s, "media").click();
    assert.deepEqual(activePanels(s), ["media"]);
    rail(s, "media").click();
    assert.equal(shell(s).activePanel(), null, "a second click on the open panel collapses it");
    // floating panel: Esc and a press outside close it, a press inside does not
    rail(s, "add").click();
    fire(s.win, s.$("#ss-block-search"), "mousedown");
    assert.equal(shell(s).activePanel(), "add");
    key(s, "Escape");
    assert.equal(shell(s).activePanel(), null);
    rail(s, "add").click();
    fire(s.win, s.$("#ss-stage"), "mousedown");
    assert.equal(shell(s).activePanel(), null);
    rail(s, "add").click();
    s.$('#ss-panel-add [data-panel-close]').click();
    assert.ok(root(s).classList.contains("ss-root--panel-collapsed"));
});

test("wide windows remember the panel and its collapsed state on the server", async () => {
    const s = await blank({ innerWidth: 1920 });
    assert.ok(!root(s).classList.contains("ss-root--narrow"));
    assert.equal(shell(s).activePanel(), "add", "open by default when wide");
    shell(s).openPanel("layers");
    s.clock.tick(600);
    await settle();
    assert.equal(s.uiPrefs["mycelian-spore-shell-panel"], "layers");
    assert.equal(s.uiPrefs["mycelian-spore-shell-collapsed"], "0");
    shell(s).collapsePanel();
    s.clock.tick(600);
    await settle();
    assert.equal(s.uiPrefs["mycelian-spore-shell-collapsed"], "1");
    assert.equal(shell(s).openPanel("nope"), false, "unknown panels are ignored");

    const b = await blank({ innerWidth: 1920, uiPrefs: { "mycelian-spore-shell-panel": "media", "mycelian-spore-shell-collapsed": "0" } });
    assert.equal(shell(b).activePanel(), "media");
    const c = await blank({ innerWidth: 1920, uiPrefs: { "mycelian-spore-shell-panel": "media", "mycelian-spore-shell-collapsed": "1" } });
    assert.equal(shell(c).activePanel(), null);
    // shrinking below 1366 collapses; growing back restores the remembered state
    c.win.innerWidth = 1200;
    c.win.dispatchEvent(new c.win.Event("resize"));
    assert.ok(root(c).classList.contains("ss-root--narrow"));
    shell(c).openPanel("layers");
    c.win.innerWidth = 1600;
    c.win.dispatchEvent(new c.win.Event("resize"));
    assert.ok(!root(c).classList.contains("ss-root--narrow"));
    assert.equal(shell(c).activePanel(), null, "collapsed, as remembered for wide windows");
});

test("old tab names land on the new inspector tabs or Template settings sections", async () => {
    const s = await blank();
    const api = shell(s);
    const inspector = { properties: "design", design: "design", bindings: "behavior", behavior: "behavior", motion: "motion", animations: "motion" };
    for (const [name, where] of Object.entries(inspector)) {
        assert.equal(api.showTab(name), true, name);
        assert.equal(api.activeInspectorTab(), where, name);
        assert.equal(api.settingsOpen(), false, name);
    }
    const settings = { canvas: "general", general: "general", streamdeck: "streamdeck", sourcecontrols: "sourcecontrols", advanced: "code", code: "code", share: "share" };
    for (const [name, where] of Object.entries(settings)) {
        assert.equal(api.showTab(name), true, name);
        assert.ok(api.settingsOpen(), name);
        assert.equal(api.settingsSection(), where, name);
        assert.equal(s.$("#ss-settings-" + where).hidden, false, name);
    }
    assert.equal(api.showTab("nonsense"), false);
    // an inspector tab closes the sheet
    api.showInspectorTab("motion");
    assert.equal(api.settingsOpen(), false);
    assert.ok(s.$('.ss-tab[data-tab="motion"]').classList.contains("active"));
    assert.equal(s.$("#ss-pane-motion").hidden, false);
});

test("the settings sheet: rail opens General, nav and arrow keys switch, Esc and Done close", async () => {
    const s = await blank();
    rail(s, "settings").click();
    const sheet = s.$("#ss-settings");
    assert.equal(sheet.hidden, false);
    assert.equal(shell(s).settingsSection(), "general");
    assert.ok(s.win.SporeUI.modalOpen(), "the sheet is a modal for the shortcut guard");
    assert.equal(s.$("#ss-pane-canvas").closest("#ss-settings-general") != null, true);
    s.$('.ss-sheet__navitem[data-section="streamdeck"]').click();
    assert.equal(shell(s).settingsSection(), "streamdeck");
    assert.equal(s.$("#ss-settings-general").hidden, true);
    assert.equal(s.$('.ss-sheet__navitem[data-section="streamdeck"]').getAttribute("aria-selected"), "true");
    fire(s.win, s.$('.ss-sheet__navitem[data-section="streamdeck"]'), "keydown", { key: "ArrowDown" });
    assert.equal(shell(s).settingsSection(), "sourcecontrols");
    fire(s.win, s.$('.ss-sheet__navitem[data-section="sourcecontrols"]'), "keydown", { key: "End" });
    assert.equal(shell(s).settingsSection(), "share");
    assert.match(s.$("#ss-share-url").value || s.$("#ss-share-url").textContent, /\/zz$/);
    key(s, "Escape");
    assert.equal(shell(s).settingsOpen(), false);
    assert.equal(sheet.hidden, true);
    assert.ok(!s.win.SporeUI.modalOpen());
    shell(s).openSettings("code");
    assert.equal(shell(s).settingsSection(), "code");
    assert.ok(s.$("#ss-pane-advanced").closest("#ss-settings-code"));
    s.$("#ss-settings-done").click();
    assert.equal(shell(s).settingsOpen(), false);
    // a bogus section opens the last one used
    shell(s).openSettings("bogus");
    assert.equal(shell(s).settingsSection(), "code");
    shell(s).closeSettings();
});

test("while the sheet is open Delete and Ctrl+D do nothing, Ctrl+S still saves", async () => {
    const s = await blank();
    const t = await s.add("text", 10, 10);
    const n = s.E.state.model.elements.length;
    shell(s).openSettings("general");
    key(s, "Delete");
    key(s, "d", { ctrlKey: true });
    assert.equal(s.E.state.model.elements.length, n, "editing keys belong to the sheet");
    assert.ok(s.E.selectedElement() && s.E.selectedElement().id === t.id);
    const saves = s.saved.length;
    const ev = key(s, "s", { metaKey: true });
    await settle(20);
    assert.ok(ev.defaultPrevented);
    assert.equal(s.saved.length, saves + 1, "Cmd+S saves from the sheet");
    shell(s).closeSettings();
    key(s, "Delete");
    assert.equal(s.E.state.model.elements.length, n - 1, "Delete works again once the sheet is closed");
});

test("the ⋯ menu: aria-expanded, arrow keys skip disabled items, Esc returns focus, outside press closes", async () => {
    const s = await blank();
    const more = s.$("#ss-btn-more");
    more.click();
    assert.ok(shell(s).menuOpen());
    assert.equal(more.getAttribute("aria-expanded"), "true");
    // Reload and Open in browser sit in the top bar itself, not in ⋯.
    assert.deepEqual(menuLabels(s), ["New template", "Duplicate template", "Rename template…", "Add to OBS", "Template settings",
        "How do I…?", "Take the tour", "Delete template"]);
    const items = s.$$(".ss-menu .ss-menu__item");
    assert.equal(s.doc.activeElement, items[0]);
    key(s, "ArrowDown", {}, items[0]);
    assert.equal(s.doc.activeElement, items[1]);
    key(s, "End", {}, items[1]);
    assert.equal(s.doc.activeElement, items[items.length - 1]);
    key(s, "Home", {}, s.doc.activeElement);
    assert.equal(s.doc.activeElement, items[0]);
    // keys do not reach the editor while the menu is open
    const t = await s.add("text", 10, 10);
    more.click();
    const n = s.E.state.model.elements.length;
    key(s, "Delete", {}, s.doc.activeElement);
    assert.equal(s.E.state.model.elements.length, n);
    assert.ok(t);
    key(s, "Escape", {}, s.doc.activeElement);
    assert.equal(shell(s).menuOpen(), false);
    assert.equal(more.getAttribute("aria-expanded"), "false");
    assert.equal(s.doc.activeElement, more, "focus goes back to the button");
    assert.equal(s.E.state.selectedId, t.id, "Esc closed the menu, not the selection");
    more.click();
    fire(s.win, s.$("#ss-stage"), "mousedown");
    assert.equal(shell(s).menuOpen(), false);
    // Enter picks: Template settings opens the sheet
    more.click();
    const settingsItem = s.$$(".ss-menu .ss-menu__item").find((b) => b.textContent.includes("Template settings"));
    settingsItem.focus();
    key(s, "Enter", {}, settingsItem);
    assert.ok(shell(s).settingsOpen());
    assert.equal(shell(s).menuOpen(), false);
    shell(s).closeSettings();

    // a menu at a point with a disabled item and a separator
    let picked = "";
    shell(s).menu({ x: 40, y: 40 }, [{ label: "One", onSelect: () => { picked = "one"; } }, "-",
        { label: "Off", disabled: true }, { label: "Two", shortcut: "Mod+K", onSelect: () => { picked = "two"; } }]);
    assert.equal(s.$$(".ss-menu [role=separator]").length, 1);
    key(s, "ArrowDown", {}, s.doc.activeElement);
    assert.equal(s.doc.activeElement.textContent.includes("Two"), true, "the disabled item is skipped");
    key(s, " ", {}, s.doc.activeElement);
    assert.equal(picked, "two");
    assert.equal(shell(s).menuOpen(), false);

    // an item with a description shows it under its name (touch and keyboard see no tooltips)
    shell(s).menu({ x: 40, y: 40 }, [{ label: "Recent followers", description: "Adds a row for each follow.", onSelect() {} },
        { label: "Plain", onSelect() {} }]);
    const [withDesc, plainItem] = s.$$(".ss-menu .ss-menu__item");
    assert.equal(withDesc.querySelector(".ss-menu__label").textContent, "Recent followers");
    assert.equal(withDesc.querySelector(".ss-menu__desc").textContent, "Adds a row for each follow.");
    assert.ok(withDesc.classList.contains("has-desc"));
    assert.equal(plainItem.querySelector(".ss-menu__desc"), null);
    assert.ok(!plainItem.classList.contains("has-desc"));
    shell(s).closeMenu();
});

test("the parked buttons keep working through the menu", async () => {
    const s = await blank();
    let tours = 0;
    s.$("#ss-btn-tour").addEventListener("click", () => { tours++; });
    s.$("#ss-btn-more").click();
    s.$$(".ss-menu .ss-menu__item").find((b) => b.textContent.includes("Take the tour")).click();
    assert.equal(tours, 1);
    s.$("#ss-btn-more").click();
    s.$$(".ss-menu .ss-menu__item").find((b) => b.textContent.includes("New template")).click();
    await settle();
    assert.ok(s.$(".ss-create-overlay"), "New template opens the create dialog");
});

test("Duplicate template opens the create dialog copying this template; legacy templates cannot", async () => {
    const s = await blank();
    s.$("#ss-btn-more").click();
    s.$$(".ss-menu .ss-menu__item").find((b) => b.textContent.includes("Duplicate template")).click();
    await settle();
    const dlg = s.$(".ss-create-overlay");
    assert.ok(dlg);
    assert.match(dlg.textContent, /Duplicate “zz”/);
    assert.equal(s.$("[data-create='copy_from']").value, "zz");
    assert.equal(s.$("[data-create='name']").value, "zz_copy");

    const legacy = await bootEditor({ template: "old", models: { old: Object.assign(blankModel("old"), { legacy: true }) } });
    legacy.$("#ss-btn-more").click();
    const dup = legacy.$$(".ss-menu .ss-menu__item").find((b) => b.textContent.includes("Duplicate template"));
    assert.equal(dup.disabled, true);
});

test("Share & export: Export to Downloads saves unsaved edits first, then exports; legacy templates cannot", async () => {
    const s = await blank();
    shell(s).openSettings("share");
    const exp = s.$("#ss-share-export");
    assert.equal(exp.disabled, false);
    assert.equal(s.$("#ss-share-export-to").hidden, true, "a browser tab has no folder picker");
    assert.equal(s.$("#ss-share-export-unsaved").hidden, true);
    await s.add("text", 10, 10);
    shell(s).openSettings("share");
    assert.equal(s.$("#ss-share-export-unsaved").hidden, false, "says unsaved edits are saved first");
    const saves = s.saved.length;
    exp.click();
    assert.equal(exp.disabled, true, "off while it runs");
    await settle(40);
    assert.equal(s.saved.length, saves + 1);
    const posts = s.fetch.calls.filter((c) => c.url.includes("/api/spore-studio/export"));
    assert.equal(posts.length, 1);
    assert.deepEqual(JSON.parse(posts[0].body), { name: "zz" });
    const saveAt = s.fetch.calls.findIndex((c) => c.url.includes("/api/spore-studio/save"));
    assert.ok(saveAt >= 0 && saveAt < s.fetch.calls.indexOf(posts[0]), "saved before exporting");
    assert.equal(exp.disabled, false);
    assert.equal(s.$("#ss-share-export-unsaved").hidden, true);
    shell(s).closeSettings();

    const legacy = await bootEditor({ template: "old", models: { old: Object.assign(blankModel("old"), { legacy: true }) } });
    shell(legacy).openSettings("share");
    assert.equal(legacy.$("#ss-share-export").disabled, true);
    assert.match(legacy.$("#ss-share-export").title, /Source Settings/);
    legacy.$("#ss-share-export").click();
    await settle();
    assert.equal(legacy.fetch.calls.filter((c) => c.url.includes("/api/spore-studio/export")).length, 0);
});

test("nothing selected: the inspector shows the template summary, updated live; rows open the sheet", async () => {
    const s = await blank();
    const sum = s.$("#ss-template-summary");
    assert.equal(sum.hidden, false);
    assert.ok(root(s).classList.contains("ss-root--nothing-selected"));
    assert.equal(sum.querySelector('[data-tsum="name"]').textContent, "zz");
    assert.match(sum.querySelector('[data-tsum="sub"]').textContent, /0 elements/);
    assert.deepEqual(sum.querySelectorAll("[data-tsum-row]").map((r) => r.dataset.tsumRow),
        ["canvas", "plays", "streamdeck", "sourcecontrols", "code"]);
    const t = await s.add("text", 10, 10);
    assert.equal(sum.hidden, true, "a selection hides the summary");
    assert.ok(!root(s).classList.contains("ss-root--nothing-selected"));
    s.select(null);
    assert.equal(sum.hidden, false);
    assert.match(sum.querySelector('[data-tsum="sub"]').textContent, /1 element\b/);
    assert.ok(t);
    sum.querySelector('[data-tsum-row="streamdeck"]').click();
    assert.equal(shell(s).settingsSection(), "streamdeck");
    shell(s).closeSettings();
    sum.querySelector(".ss-tsum__all").click();
    assert.equal(shell(s).settingsSection(), "general");
    shell(s).closeSettings();
});

test("Scenes from the rail switches mode; a panel or settings asked for from Scenes waits for the switch", async () => {
    const s = await blank({ innerWidth: 1920 });
    fakeModes(s);
    rail(s, "scenes").click();
    assert.ok(root(s).classList.contains("ss-root--containers"));
    assert.equal(rail(s, "scenes").getAttribute("aria-pressed"), "true");
    assert.deepEqual(activePanels(s), ["scenes"]);
    assert.equal(shell(s).activePanel(), null);
    assert.equal(s.$("#ss-template-summary").hidden, true, "no template summary in Scenes");
    s.$("#ss-btn-more").click();
    assert.deepEqual(menuLabels(s), ["New scene", "Duplicate scene", "Add to OBS", "How do I…?", "Take the tour", "Delete scene"]);
    shell(s).closeMenu();
    // a second click on Scenes toggles its library panel
    rail(s, "scenes").click();
    assert.ok(root(s).classList.contains("ss-root--panel-collapsed"));
    rail(s, "scenes").click();
    assert.ok(!root(s).classList.contains("ss-root--panel-collapsed"));
    rail(s, "layers").click();
    assert.ok(!root(s).classList.contains("ss-root--containers"));
    assert.equal(shell(s).activePanel(), "layers");
    rail(s, "scenes").click();
    rail(s, "settings").click();
    assert.ok(!root(s).classList.contains("ss-root--containers"));
    assert.ok(shell(s).settingsOpen());
    shell(s).closeSettings();
    // if leaving Scenes is cancelled (no mode event), nothing opens later by surprise
    rail(s, "scenes").click();
    const cancelled = s.$("#ss-mode-templates").cloneNode(true);
    s.$("#ss-mode-templates").replaceWith(cancelled);
    shell(s).openPanel("media");
    assert.ok(root(s).classList.contains("ss-root--containers"));
    s.doc.dispatchEvent(new s.win.CustomEvent("spore-studio:mode", { detail: { mode: "containers" } }));
    root(s).classList.remove("ss-root--containers");
    s.doc.dispatchEvent(new s.win.CustomEvent("spore-studio:mode", { detail: { mode: "templates" } }));
    assert.equal(shell(s).activePanel(), "layers", "the old pending panel was dropped");
});

test("the topbar: switcher shows kind and size, search asks for the command palette, home placeholder", async () => {
    const s = await blank();
    assert.equal(s.$("#ss-switcher-name").textContent, "zz");
    assert.match(s.$("#ss-switcher-meta").textContent, /\d+×\d+/);
    let asked = null;
    s.doc.addEventListener("spore-studio:cmdk", (ev) => { asked = ev.detail; });
    s.$("#ss-cmdk-open").click();
    assert.deepEqual(asked && { source: asked.source }, { source: "topbar" });
    s.$("#ss-btn-home").click();
    assert.ok(shell(s).homeVisible());
    assert.equal(s.$("#ss-home").hidden, false);
    shell(s).hideHome();
    assert.equal(s.$("#ss-home").hidden, true);
});

test("help from the rail asks the host window when embedded, otherwise says where help lives", async () => {
    const s = await blank();
    const posted = [];
    s.win.parent = { postMessage: (msg, origin) => posted.push([msg, origin]) };
    s.win.top = s.win.parent;
    rail(s, "help").click();
    assert.equal(posted.length, 1);
    assert.deepEqual([posted[0][0].type, posted[0][0].source, posted[0][0].topic],
        ["mycelian-open-help", "mycelian-spore-editor", "spore_studio_overview"]);

    const alone = await blank();
    alone.win.top = alone.win;
    alone.win.parent = alone.win;
    assert.equal(alone.win.SporeStudioShell.openHelp(), false);
    await settle();
    assert.match(alone.doc.body.textContent, /Help is in the Mycelian app/);
});

test("narrow windows: Scenes opens with its library showing, a press on the canvas closes it, templates float closed again", async () => {
    const s = await blank();
    fakeModes(s);
    rail(s, "scenes").click();
    assert.ok(!root(s).classList.contains("ss-root--panel-collapsed"), "the scene library shows");
    assert.equal(shell(s).reveal("#mc-template-search"), true);
    fire(s.win, s.$("#mc-stage-wrap") || s.$("#ss-stage"), "mousedown");
    assert.ok(root(s).classList.contains("ss-root--panel-collapsed"));
    assert.equal(shell(s).reveal(s.$("#mc-template-search")), true, "the tour can bring it back");
    assert.ok(!root(s).classList.contains("ss-root--panel-collapsed"));
    // With a box selected, Esc first clears the selection (the scene editor's job)...
    let selected = true;
    const before = s.win.MycelianContainerEditor;
    s.win.MycelianContainerEditor = Object.assign({}, before, { hasSelection: () => selected });
    key(s, "Escape");
    assert.ok(!root(s).classList.contains("ss-root--panel-collapsed"), "Esc clears the box selection first");
    // ...then, with nothing selected, it closes the floating library (focus back to the Scenes rail button).
    selected = false;
    s.$("#mc-template-search").focus();
    key(s, "Escape", {}, s.$("#mc-template-search"));
    assert.ok(root(s).classList.contains("ss-root--panel-collapsed"), "Esc closes the scene library");
    assert.equal(s.doc.activeElement.id, "ss-rail-scenes");
    s.win.MycelianContainerEditor = before;
    shell(s).reveal("#mc-template-search");
    s.$("#ss-mode-templates").click();
    assert.ok(root(s).classList.contains("ss-root--panel-collapsed"));
    assert.equal(shell(s).activePanel(), null);
});

/* ------------------------------------------------------------------ QA fixes (home bundle) */

test("SH4: with nothing open, Template settings is off (and says why) and can't open an empty sheet", async () => {
    const s = await bootEditor({ template: "", templates: { spore_templates: [], legacy_templates: [] } });
    assert.equal(s.E.state.model, null);
    assert.ok(shell(s).homeVisible());
    s.$("#ss-btn-more").click();
    const item = s.$$(".ss-menu .ss-menu__item").find((b) => b.textContent.includes("Template settings"));
    assert.equal(item.disabled, true);
    const why = s.doc.getElementById(item.getAttribute("aria-describedby"));
    assert.equal(why.textContent, "Open a template first", "the reason is in the menu, not only on hover");
    shell(s).closeMenu();
    assert.equal(shell(s).openSettings("general"), false);
    rail(s, "settings").click();
    assert.equal(shell(s).settingsOpen(), false);
    assert.ok(shell(s).homeVisible(), "the home screen stays");
    assert.equal(rail(s, "settings").getAttribute("aria-disabled"), "true");
});

test("SH5: a second click on ⋯ closes its menu (the press closed it; the click must not reopen it)", async () => {
    const s = await blank();
    const more = s.$("#ss-btn-more");
    more.click();
    assert.ok(shell(s).menuOpen());
    fire(s.win, more, "mousedown");
    assert.equal(shell(s).menuOpen(), false);
    more.click();
    assert.equal(shell(s).menuOpen(), false, "stays closed");
    more.__ssMenuClosedAt = 0;
    more.click();
    assert.ok(shell(s).menuOpen(), "a later click opens it again");
});

test("SH7 / SH12 / SC17: home closes the Live preview; one kind word; help follows Scenes", async () => {
    const s = await bootEditor({ template: "zz", models: { zz: blankModel("zz", { alert_system: "instant", design: { width: 850, height: 200 } }) } });
    let closed = 0;
    s.doc.addEventListener("spore-studio:close-preview", () => { closed++; });
    shell(s).showHome();
    assert.equal(closed, 1);
    shell(s).hideHome();
    assert.equal(s.$("#ss-switcher-meta").textContent, "· Overlay · 850×200");
    assert.match(s.$('[data-tsum="sub"]').textContent, /^Overlay · 0 elements/);
    assert.equal(shell(s).templateKind({ alert_system: "queue" }), "Alert");
    assert.equal(shell(s).templateKind({ legacy: true, alert_system: "queue" }), "Legacy");

    const posted = [];
    s.win.parent = { postMessage: (msg) => posted.push(msg) };
    s.win.top = s.win.parent;
    fakeModes(s);
    rail(s, "scenes").click();
    rail(s, "help").click();
    assert.equal(posted[0].topic, "spore_studio_containers", "Scenes help in Scenes");
});

test("SH10: a turned-off menu item shows its reason as text under it", async () => {
    const s = await blank();
    shell(s).menu({ x: 10, y: 10 }, [{ label: "On" }, { label: "Off", disabled: true, title: "Because reasons" }]);
    const items = s.$$(".ss-menu .ss-menu__item");
    assert.equal(items[1].disabled, true);
    assert.equal(items[1].title, "", "no hover-only tooltip");
    const why = s.$(".ss-menu .ss-menu__why");
    assert.equal(why.textContent, "Because reasons");
    assert.equal(items[1].getAttribute("aria-describedby"), why.id);
    assert.equal(why.previousElementSibling, items[1]);
});

test("SC17 / SH16: Open editor in browser keeps the open scene and says unsaved edits stay here; Page title marks Unsaved while typing", async () => {
    const s = await blank();
    const opened = [];
    s.win.open = (u) => { opened.push(u); return null; };
    s.E.setDirty(true);
    s.$("#ss-btn-open-external").click();
    await settle();
    assert.match(opened[0], /\?external=1&template=zz$/);
    assert.match(s.doc.body.textContent, /The browser shows the saved version/);

    root(s).classList.add("ss-root--containers");
    s.win.MycelianContainerEditor = { isDirty: () => false, currentRoute: () => "main scene" };
    s.$("#ss-btn-open-external").click();
    assert.match(opened[1], /&scene=main%20scene$/);
    root(s).classList.remove("ss-root--containers");

    const t = await blank();
    const title = t.$("#ss-template-title");
    title.value = "Hel";
    title.dispatchEvent(new t.win.Event("input", { bubbles: true }));
    assert.equal(t.E.state.model.title, "Hel");
    assert.equal(t.E.state.dirty, true, "Unsaved while typing, not only after leaving the field");
});

test("SH6: a ⋯ menu pick hands focus to ⋯ first, so the dialog it opens returns there when it closes", async () => {
    const s = await blank();
    const more = s.$("#ss-btn-more");
    more.click();
    const settingsItem = s.$$(".ss-menu .ss-menu__item").find((b) => b.textContent.includes("Template settings"));
    settingsItem.focus();
    key(s, "Enter", {}, settingsItem);
    assert.ok(shell(s).settingsOpen());
    key(s, "Escape");
    assert.equal(shell(s).settingsOpen(), false);
    assert.equal(s.doc.activeElement, more, "back on ⋯, not on <body>");
    // the action runs with focus already on the anchor (a dialog records it as its opener)
    let focusedDuringPick = null;
    shell(s).menu(more, [{ label: "Pick", onSelect: () => { focusedDuringPick = s.doc.activeElement; } }]);
    s.$(".ss-menu .ss-menu__item").click();
    assert.equal(focusedDuringPick, more);
});

test("A10: a menu at a point gives focus back on Esc; Tab closes a menu from its opener", async () => {
    const s = await blank();
    const stage = s.$("#ss-stage");
    stage.focus();
    shell(s).menu({ x: 40, y: 40 }, [{ label: "One", onSelect: () => {} }]);
    assert.ok(s.doc.activeElement.classList.contains("ss-menu__item"));
    key(s, "Escape", {}, s.doc.activeElement);
    assert.equal(s.doc.activeElement, stage, "back on the canvas (Shift+F10 menu), not <body>");
    const more = s.$("#ss-btn-more");
    more.click();
    key(s, "Tab", {}, s.doc.activeElement);
    assert.equal(shell(s).menuOpen(), false);
    assert.equal(s.doc.activeElement, more, "Tab moves on from ⋯ (the browser does the move)");
});

test("SH6: Esc leaving home focuses All templates; the panel's Close button hands focus to its rail item", async () => {
    const s = await blank();
    shell(s).showHome();
    assert.ok(shell(s).homeVisible());
    s.doc.activeElement.blur();
    key(s, "Escape");
    assert.equal(shell(s).homeVisible(), false);
    assert.equal(s.doc.activeElement, s.$("#ss-btn-home"));
    shell(s).openPanel("layers");
    s.$("#ss-panel-layers [data-panel-close]").click();
    assert.equal(shell(s).activePanel(), null);
    assert.equal(s.doc.activeElement, rail(s, "layers"));
});

test("A8: F1 opens help (not while the tour runs)", async () => {
    const s = await blank();
    const posted = [];
    s.win.parent = { postMessage: (msg) => posted.push(msg) };
    s.win.top = s.win.parent;
    const ev = key(s, "F1");
    assert.equal(ev.defaultPrevented, true, "never the browser's own help");
    assert.deepEqual(posted.map((m) => m.type), ["mycelian-open-help"]);
    key(s, "F1", { ctrlKey: true });
    assert.equal(posted.length, 1, "Ctrl+F1 is left alone");
    s.doc.body.classList.add("ss-tour-running");
    key(s, "F1");
    assert.equal(posted.length, 1);
});

test("A14: sheet nav items are named without the count glued on", async () => {
    const s = await blank();
    shell(s).openSettings("general");
    const item = (k) => s.$('.ss-sheet__navitem[data-section="' + k + '"]');
    assert.equal(item("streamdeck").getAttribute("aria-label"), "Stream Deck, 0 keys");
    assert.equal(item("sourcecontrols").getAttribute("aria-label"), "Source Controls, 0 controls");
    assert.equal(item("code").getAttribute("aria-label"), "Custom code, empty");
    assert.equal(item("general").getAttribute("aria-label"), "General");
    assert.equal(item("code").querySelector(".ss-sheet__count").getAttribute("aria-hidden"), "true");
    shell(s).closeSettings();
    s.E.state.model.advanced_js = "a();\nb();";
    shell(s).openSettings("code");
    assert.equal(item("code").getAttribute("aria-label"), "Custom code, 2 lines");
    shell(s).closeSettings();
});

test("Keep editing in Scenes forgets the panel or settings that were asked for", async () => {
    const scene = { name: "Main", route: "main", width: 1920, height: 1080, background: "transparent", spacing: 0, snap: 0, enabled: true, slots: [] };
    const s = await blank({
        scripts: ["container_measure.js", "container_tools.js", "container_editor.js"],
        routes: [["/api/spore-studio/container-templates", { spore: [], builtin: [], legacy: [] }],
            [/\/api\/spore-studio\/containers\/[^/]+$/, scene],
            ["/api/spore-studio/containers", { containers: [{ name: "Main", route: "main" }] }]],
    });
    const C = s.win.__internals_container_editor;
    const inScenes = () => root(s).classList.contains("ss-root--containers");
    const answer = async (i) => { await settle(); s.$(".ss-create-overlay").querySelectorAll(".ss-modal__foot button")[i].click(); await settle(); };
    for (const ask of ["settings", "media"]) {
        rail(s, "scenes").click();
        await settle();
        C.state.model.name = "Changed";
        C.markDirty();
        rail(s, ask).click();
        await answer(0);
        assert.ok(inScenes(), "Keep editing");
        C.discardContainerEdits();
        s.$("#ss-mode-templates").click();
        await settle();
        assert.ok(!inScenes());
        assert.equal(shell(s).settingsOpen(), false);
        assert.notEqual(shell(s).activePanel(), "media");
    }
    // Discarding goes on to what was asked for.
    rail(s, "scenes").click();
    await settle();
    C.state.model.name = "Changed";
    C.markDirty();
    rail(s, "settings").click();
    await answer(1);
    assert.ok(!inScenes());
    assert.ok(shell(s).settingsOpen());
});
